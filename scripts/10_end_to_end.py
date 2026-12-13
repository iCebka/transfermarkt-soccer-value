"""Run the PSet-4 project from source ingestion to the human review in Kestra."""

import argparse
from contextlib import closing
import fcntl
import gzip
import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time

from dotenv import dotenv_values, load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import RAIZ
from src.ingesta_kestra import NAMESPACE, cliente_kestra
from src.servicios import PUERTOS, archivos_congelados, comando, esperar_http, importar_flujos, restaurar_si_falta
from src.validacion import ARCHIVO, PROTOCOLO, SPLIT, sha256


ciclo = import_module("10_ejecutar_ciclo")
snowflake = import_module("05_replay_snowflake")
referencia = import_module("06_preparar_referencia")


def preparar_referencia(preparado, assets, monitor, entrenamiento):
    p = ciclo.leer_json(preparado / PROTOCOLO.name)
    f = ciclo.leer_json(RAIZ / "tests/fixtures/referencia.json")
    historico = p["sha256_dataset"] == f["dataset_sha256"] and p["sha256_split"] == f["split_sha256"]
    if historico:
        fuente = preparado
    else:
        fuente = assets / "data/processed"
        if not fuente.is_dir():
            archive = archivos_congelados(assets, "processed.tar.gz")
            with ciclo.etapa_temporal(fuente.parent) as stage, tarfile.open(archive) as tar:
                nombres = [f"data/processed/{n.name}" for n in (ARCHIVO, SPLIT, PROTOCOLO)]
                tar.extractall(stage.parent, members=[tar.getmember(nombre) for nombre in nombres], filter="data")
        print("La OBT actual generó un dataset distinto. La simulación del champion usa su referencia congelada.", flush=True)
    destino = monitor / "referencia_v1.json.gz"
    if not destino.exists():
        temporal = destino.with_suffix(".tmp")
        referencia.preparar(fuente, RAIZ / "outputs/csvs/pset3/14_folds_champion.csv", temporal)
        temporal.replace(destino)
    with gzip.open(destino, "rt", encoding="utf-8") as stream:
        monitor_guardado = json.load(stream)
    if (monitor_guardado["dataset"], monitor_guardado["split"], monitor_guardado["run_id"]) != (
        f["dataset_sha256"], f["split_sha256"], f["run_id"],
    ):
        raise ValueError("La referencia guardada no corresponde al champion congelado")
    for nombre in (ARCHIVO.name, PROTOCOLO.name):
        salida = entrenamiento / nombre
        if not salida.exists():
            temporal = salida.with_suffix(".tmp")
            shutil.copyfile(fuente / nombre, temporal)
            temporal.replace(salida)
        if sha256(salida) != sha256(fuente / nombre):
            raise ValueError(f"El insumo de reentrenamiento guardado no coincide: {salida.name}")
    return fuente, historico


def compose_args(args):
    proyecto = "pset4-e2e-" + hashlib.sha256(str(args.salida).encode()).hexdigest()[:10]
    configuracion = [
        "--project-name", proyecto, "--env-file", str(args.env_file),
        "-f", "docker-compose.yml", "-f", "config/compose.e2e.yml",
    ]
    env = {
        **os.environ, "PSET4_E2E_PROJECT": proyecto, "MLFLOW_WORKERS": "1",
        "PSET4_E2E_MONITOREO": str(args.salida / "monitoreo"),
        "PSET4_E2E_ENTRENAMIENTO": str(args.salida / "reentrenamiento"),
    }
    return configuracion, env


def docker(args, *orden, **kwargs):
    opciones, env = compose_args(args)
    return comando("docker", "compose", *opciones, *orden, env=env, **kwargs)


def direcciones(args, nombres):
    return {
        nombre: "http://" + docker(args, "port", nombre, str(PUERTOS[nombre]), stdout=subprocess.PIPE).stdout.strip()
        for nombre in nombres
    }


def servicios(args):
    opciones, env = compose_args(args)
    docker(args, "build", "kestra", "mlflow", "api", "tablero")
    docker(args, "create", "--no-build", "mlflow", "mlflow-demo")
    for servicio in ("mlflow", "mlflow-demo"):
        restaurar_si_falta(opciones, env, servicio, args.salida / "release", args.snapshot_mlflow)
    docker(args, "up", "-d", "--no-build", "--wait", "kestra", "mlflow", "mlflow-demo", "tablero")
    urls = direcciones(args, ("kestra", "mlflow", "mlflow-demo", "tablero"))
    for nombre in ("mlflow", "mlflow-demo"):
        # The model Registry exists before the HTTP process is ready.
        esperar_http(urls[nombre] + "/health", args.espera)
        comando(sys.executable, "scripts/04_publicar_politica.py", "--uri", urls[nombre], "--apply",
                stdout=subprocess.DEVNULL)
    docker(args, "up", "-d", "--no-build", "--wait", "api", "api-demo")
    urls.update(direcciones(args, ("api", "api-demo")))
    for nombre in ("api", "api-demo"):
        modelo = esperar_http(urls[nombre] + "/modelo", args.espera).json()
        if modelo["respaldo"] or modelo["run_id"] != referencia.RUN_ID:
            raise RuntimeError(f"{nombre} debe servir el champion v1 del snapshot congelado")
    ciclo.guardar_json(args.salida / "servicios.json", urls)
    for servicio, url in urls.items():
        print(f"{servicio}: {url}", flush=True)
    return urls


def guardar_pausa(args, urls, campana):
    plazo = time.monotonic() + args.espera
    with closing(snowflake.connect(snowflake.settings(args.env_file))) as db, db.cursor() as cursor:
        cursor.execute("""
            SELECT SOLICITUD FROM SIMULACION.EVENTOS_REENTRENAMIENTO WHERE EVENTO = 'DETECTADO'
            AND DETALLE:campana::STRING = %s AND DETALLE:escenario::STRING = 'deriva_concepto'
            ORDER BY FECHA_UTC LIMIT 1
        """, (campana,))
        fila = cursor.fetchone()
        if not fila:
            raise RuntimeError(f"La campaña {campana} terminó sin una solicitud de reentrenamiento")
        solicitud = fila[0]
        with cliente_kestra(urls["kestra"], args.env_file) as client:
            while time.monotonic() < plazo:
                cursor.execute("""
                    SELECT DETALLE:ejecucion::STRING FROM SIMULACION.EVENTOS_REENTRENAMIENTO
                    WHERE SOLICITUD = %s AND EVENTO = 'RECIBIDO'
                """, (solicitud,))
                fila = cursor.fetchone()
                if fila:
                    ejecucion = fila[0]
                    response = client.get(ejecucion)
                    response.raise_for_status()
                    estado = response.json()["state"]["current"]
                    if estado in {"PAUSED", "SUCCESS"}:
                        enlace = f"{urls['kestra']}/ui/main/executions/{NAMESPACE}/reentrenamiento/{ejecucion}"
                        resultado = {"campana": campana, "solicitud": solicitud, "ejecucion": ejecucion,
                                     "estado": estado, "kestra": enlace}
                        ciclo.guardar_json(args.salida / "revision.json", resultado)
                        cursor.execute("""
                            SELECT EVENTO, TO_JSON(DETALLE) FROM SIMULACION.EVENTOS_REENTRENAMIENTO
                            WHERE SOLICITUD = %s AND EVENTO IN ('COMPARADO', 'VERIFICADO')
                        """, (solicitud,))
                        for evento, detalle in cursor.fetchall():
                            registro = json.loads(detalle)
                            if evento == "COMPARADO":
                                ciclo.guardar_json(args.salida / "comparacion.json", registro["informe"])
                            else:
                                ciclo.guardar_json(args.salida / "resolucion.json", registro)
                        print(f"Reentrenamiento {estado}: {enlace}", flush=True)
                        return
                    if estado not in {"CREATED", "QUEUED", "RUNNING", "RESTARTED", "RETRYING", "RETRIED"}:
                        raise RuntimeError(f"El reentrenamiento {ejecucion} quedó en {estado}")
                time.sleep(5)
    raise TimeoutError(f"Revisa la solicitud {solicitud} en Kestra o repite el comando para consultar su estado")


def ejecutar(args):
    args.salida.mkdir(parents=True, exist_ok=True)
    for nombre in ("monitoreo", "reentrenamiento"):
        (args.salida / nombre).mkdir(exist_ok=True)
    marca = args.salida / "campana_lista.json"
    if marca.is_file():
        docker(args, "start", "--wait", "--wait-timeout", str(args.espera), *PUERTOS)
        urls = direcciones(args, PUERTOS)
        ciclo.guardar_json(args.salida / "servicios.json", urls)
        guardar_pausa(args, urls, ciclo.leer_json(marca)["campana"])
        return
    urls = servicios(args)
    importar_flujos(urls["kestra"], args.env_file)
    datos = args.salida / "ciclo"
    opciones = [
        sys.executable, str(RAIZ / "scripts/10_ejecutar_ciclo.py"), "--lanzar-ingesta",
        "--salida", str(datos), "--kestra-url", urls["kestra"], "--env-file", str(args.env_file),
        "--mlflow-uri", urls["mlflow"], "--registrar-como", "transfermarkt-integracion",
        "--hilos", str(args.hilos), "--espera", str(args.espera), "--preparar-replay",
    ]
    comando(*opciones)
    preparado, historico = preparar_referencia(datos / "preparado", args.salida / "release",
                                                args.salida / "monitoreo", args.salida / "reentrenamiento")
    replay = datos / "replay" if historico else args.salida / "replay_congelado"
    ciclo.preparar_replay(preparado, replay)
    escenarios = replay / "escenarios"
    if not escenarios.is_dir():
        comando(sys.executable, "scripts/05_preparar_escenarios.py",
                "--source", str(replay / "historico/manifest.json"), "--out", str(escenarios),
                "--reports", str(replay))
    args.api_url, args.api_demo_url = urls["api"], urls["api-demo"]
    args.kestra_url = urls["kestra"]
    args.escenario = [escenarios / nombre / "manifest.json" for nombre in ("deriva_datos", "deriva_concepto")]
    args.etiqueta_campana = compose_args(args)[1]["PSET4_E2E_PROJECT"]
    args.hasta_concepto = "2025Q1"
    campana = ciclo.ejecutar_replay(args, replay)
    ciclo.guardar_json(marca, {"campana": campana, "replay": str(replay)})
    guardar_pausa(args, urls, campana)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salida", type=Path, default=RAIZ / "data/processed/end_to_end")
    parser.add_argument("--env-file", type=Path, default=RAIZ / ".env")
    parser.add_argument("--snapshot-mlflow", type=Path, help="Usa una copia local de la release, con su archivo .sha256")
    parser.add_argument("--espera", type=int, default=3600)
    parser.add_argument("--hilos", type=int, default=4)
    args = parser.parse_args()
    args.env_file, args.salida = args.env_file.resolve(), args.salida.resolve()
    if args.espera < 1 or args.hilos < 1:
        parser.error("--espera y --hilos deben ser positivos")
    cfg = dotenv_values(args.env_file)
    requeridas = ["K_USER", "K_PASSWORD", "K_POSTGRES_PASSWORD"] + [
        f"SNOWFLAKE_{k}" for k in ("ACCOUNT", "USER", "PASSWORD", "ROLE", "WAREHOUSE", "DATABASE")
    ]
    faltan = [k for k in requeridas if not cfg.get(k)]
    if faltan:
        parser.error(f"Completa {args.env_file}: {', '.join(faltan)}")
    load_dotenv(args.env_file, override=True)
    args.salida.mkdir(parents=True, exist_ok=True)
    with (args.salida / ".end_to_end.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ejecutar(args)


if __name__ == "__main__":
    main()
