"""Orchestrate ingestion, OBT preparation, temporal validation and model fitting."""

import argparse
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import pandas as pd

from src.config import OBJETIVO, RAIZ
from src.entrenar_obt import entrenar, publicar, verificar_champion
from src.ingesta_kestra import cliente_kestra, descargar, esperar, lanzar
from src.preparar_obt import perfilar_desarrollo, preparar_obt
from src.validacion import ARCHIVO, CLAVES, CORTE, CV, PROTOCOLO, SPLIT, guardar_manifiestos, leer_datos, sha256


LINEAJE = "10_linaje.json"


def leer_json(ruta):
    return json.loads(ruta.read_text(encoding="utf-8"))


def guardar_json(ruta, contenido):
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(contenido, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporal.replace(ruta)


@contextmanager
def etapa_temporal(destino):
    with TemporaryDirectory(prefix=f".{destino.name}-", dir=destino.parent) as temporal:
        contenido = Path(temporal) / destino.name
        contenido.mkdir()
        yield contenido
        contenido.rename(destino)


def fuente_obt(args):
    if args.obt:
        return args.obt, leer_json(args.origen) if args.origen else {}

    marca = args.salida / "ingesta.json"
    ejecucion = leer_json(marca)["ejecucion"] if marca.is_file() else args.ejecucion
    if args.ejecucion and ejecucion != args.ejecucion:
        raise ValueError("La carpeta pertenece a otra ejecución de Kestra")
    with cliente_kestra(args.kestra_url, args.env_file) as cliente:
        if not ejecucion:
            ejecucion = lanzar(cliente)
            guardar_json(marca, {"ejecucion": ejecucion})
        print(f"Kestra: {ejecucion}", flush=True)
        flujo = esperar(cliente, ejecucion, espera=args.espera)
        outputs = flujo["outputs"]
        obt = args.salida / "05_dataset_base.csv"
        if not obt.is_file():
            descargar(cliente, ejecucion, outputs["dataset_base"], obt)
        origen = {"ejecucion_kestra": ejecucion, "revision_flujo": flujo["flowRevision"]}
        if "linaje_obt" in outputs:
            linaje = args.salida / "05_linaje_obt.json"
            if not linaje.is_file():
                descargar(cliente, ejecucion, outputs["linaje_obt"], linaje)
            origen.update(leer_json(linaje))
        return obt, origen


def preparar(args, destino):
    obt, origen = fuente_obt(args)
    snapshot = args.snapshot or origen.get("corte_datos")
    if snapshot is None:
        raise ValueError("Indica --snapshot o usa una OBT con un manifiesto de origen")
    if args.snapshot and origen.get("corte_datos", args.snapshot) != args.snapshot:
        raise ValueError("La fecha solicitada no coincide con el corte de la OBT")
    origen_hash = sha256(obt)
    if origen.get("sha256_obt", origen_hash) != origen_hash:
        raise ValueError("El SHA-256 de la OBT no coincide con su manifiesto de origen")
    corte = pd.Timestamp(args.corte)
    snapshot = pd.Timestamp(snapshot)
    if destino.exists():
        linaje = leer_json(destino / LINEAJE)
        protocolo = leer_json(destino / PROTOCOLO.name)
        if (linaje["sha256_obt"] != origen_hash or linaje["origen"] != origen
                or protocolo["snapshot"] != str(snapshot.date()) or protocolo["corte"] != str(corte.date())):
            raise ValueError("La corrida preparada usa otra OBT, origen o configuración temporal")
        if args.intermedios and not (destino / "07_dataset_features.csv").is_file():
            raise ValueError("Elige otra salida para guardar las etapas intermedias")
        return
    with etapa_temporal(destino) as temporal:
        totales = preparar_obt(obt, temporal, intermedios=args.intermedios)
        if sha256(obt) != origen_hash:
            raise ValueError("La OBT cambió durante la preparación")
        dataset = temporal / ARCHIVO.name
        columnas = CLAVES + ["FECHA_MADUREZ", "ESTADO_ETIQUETA", OBJETIVO]
        datos = leer_datos(dataset, usecols=columnas)
        split, _ = guardar_manifiestos(datos, dataset, directorio=temporal, corte=corte, snapshot=snapshot)
        datos.assign(split=split.split).groupby(
            ["split", "ESTADO_ETIQUETA"], dropna=False,
        )[OBJETIVO].agg(filas="size", etiquetas="count", positivos="sum").to_csv(temporal / "06_cohortes.csv")
        perfilar_desarrollo(dataset, split, temporal)
        protocolo = leer_json(temporal / PROTOCOLO.name)
        guardar_json(temporal / LINEAJE, {
            "sha256_obt": origen_hash, "origen": origen, **totales,
            "sha256_dataset": protocolo["sha256_dataset"], "sha256_protocolo": sha256(temporal / PROTOCOLO.name),
        })
        print(totales, flush=True)


def preparar_replay(preparado, destino):
    if destino.exists():
        return
    with etapa_temporal(destino) as temporal:
        subprocess.run([
            sys.executable, str(RAIZ / "scripts/05_preparar_lotes.py"), "--procesados", str(preparado),
            "--out", str(temporal / "historico"), "--report", str(temporal / "lotes.csv"),
        ], check=True)


def ejecutar_replay(args, destino):
    manifiestos = [destino / "historico/manifest.json", *args.escenario]
    datos = [leer_json(archivo) for archivo in manifiestos]
    if len({m["dataset_sha256"] for m in datos}) != 1 or len({m["escenario"] for m in datos}) != len(datos):
        raise ValueError("Los escenarios deben ser distintos y pertenecer a la misma OBT")
    detalle = destino / "ejecuciones"
    detalle.mkdir(exist_ok=True)
    real = {}
    for m in datos:
        escenario = m["escenario"]
        if escenario not in {"historico", "deriva_datos", "deriva_concepto"}:
            raise ValueError(f"Escenario desconocido: {escenario}")
        api = args.api_demo_url if escenario == "deriva_concepto" else args.api_url
        respuesta = httpx.get(f"{api.rstrip('/')}/modelo", timeout=30)
        respuesta.raise_for_status()
        modelo = respuesta.json()
        if modelo["respaldo"] or not modelo["run_id"]:
            raise ValueError(f"La API de {escenario} debe servir un champion")
        real[escenario] = {k: modelo[k] for k in ("version", "run_id")}
    lotes = [
        (m["escenario"], lote["lote"])
        for m in datos for lote in m["lotes"]
        if m.get("intervention", {}).get("period", lote["lote"]) == lote["lote"]
    ]
    if args.hasta_concepto:
        lotes = [(escenario, periodo) for escenario, periodo in lotes
                 if escenario != "deriva_concepto" or periodo <= args.hasta_concepto]
    if not lotes or len(set(lotes)) != len(lotes) or any(not re.fullmatch(r"[0-9]{4}Q[1-4]", p) for _, p in lotes):
        raise ValueError("Los manifiestos deben contener lotes trimestrales únicos")
    with cliente_kestra(args.kestra_url, args.env_file) as cliente:
        carga = subprocess.run([
            sys.executable, str(RAIZ / "scripts/05_replay_snowflake.py"), "--env-file", str(args.env_file),
            "cargar", *map(str, manifiestos), "--etiqueta", args.etiqueta_campana,
        ], check=True, stdout=subprocess.PIPE, text=True)
        campana = carga.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{20}", campana):
            raise ValueError("El cargador no devolvió un ID válido de campaña")
        metadata = destino / f"campana-{campana}.json"
        registro_campana = {"campana": campana, "modelos": real}
        if metadata.is_file() and leer_json(metadata) != registro_campana:
            raise ValueError("El champion cambió durante la campaña; elige otra etiqueta")
        guardar_json(metadata, registro_campana)
        for escenario, periodo in lotes:
            archivo = detalle / f"{campana}-{escenario}-{periodo}.json"
            inputs = {"campana": campana, "escenario": escenario, "lote": periodo, **real[escenario]}
            if archivo.is_file():
                registro = leer_json(archivo)
                if inputs != registro["inputs"]:
                    raise ValueError("El champion cambió durante la campaña; elige otra etiqueta")
                ejecucion = registro["ejecucion"]
            else:
                ejecucion = lanzar(cliente, "produccion_lotes", inputs=inputs)
                guardar_json(archivo, {"ejecucion": ejecucion, "inputs": inputs})
            print(f"Kestra {escenario} {periodo}: {ejecucion}", flush=True)
            esperar(cliente, ejecucion, flujo="produccion_lotes", espera=args.espera)
    return campana


def ejecutar(args):
    args.salida.mkdir(parents=True, exist_ok=True)
    with (args.salida / ".ejecucion.lock").open("a") as bloqueo:
        fcntl.flock(bloqueo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        preparado = args.salida / "preparado"
        preparar(args, preparado)
        protocolo = preparado / PROTOCOLO.name
        linaje = leer_json(preparado / LINEAJE)
        if sha256(protocolo) != linaje["sha256_protocolo"]:
            raise ValueError("El protocolo preparado cambió")
        datos_protocolo = leer_json(protocolo)
        for archivo, campo in [(ARCHIVO, "sha256_dataset"), (SPLIT, "sha256_split"), (CV, "sha256_cv")]:
            if sha256(preparado / archivo.name) != datos_protocolo[campo]:
                raise ValueError(f"Cambió un archivo preparado: {archivo.name}")
        if args.referencia and datos_protocolo != leer_json(args.referencia):
            raise ValueError("El protocolo regenerado difiere del protocolo de referencia")
        if args.verificar_champion:
            evidencia = verificar_champion(preparado, RAIZ / "tests/fixtures")
            guardar_json(args.salida / "champion_verificado.json", evidencia)
            print(evidencia, flush=True)
        if args.preparar_replay or args.ejecutar_replay:
            preparar_replay(preparado, args.salida / "replay")
        if args.solo_preparar:
            return
        modelado = args.salida / "modelado"
        if not modelado.exists():
            with etapa_temporal(modelado) as temporal:
                filas = entrenar(preparado, temporal, args.hilos)
                guardar_json(temporal / "modelos.json", {"sha256_protocolo": sha256(protocolo), "filas": filas})
        modelos = leer_json(modelado / "modelos.json")
        if modelos["sha256_protocolo"] != sha256(protocolo):
            raise ValueError("Los modelos existentes corresponden a otro protocolo")
        if args.mlflow_uri:
            resultado = publicar(preparado, modelado, modelos["filas"], args.mlflow_uri, args.registrar_como)
            guardar_json(args.salida / "registro.json", resultado)
            print(resultado, flush=True)
        if args.ejecutar_replay:
            ejecutar_replay(args, args.salida / "replay")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    origen = parser.add_mutually_exclusive_group(required=True)
    origen.add_argument("--obt", type=Path)
    origen.add_argument("--ejecucion", help="Usa la salida de una ejecución existente de Kestra")
    origen.add_argument("--lanzar-ingesta", action="store_true", help="Lanza o retoma un refresh en Kestra")
    parser.add_argument("--origen", type=Path, help="Manifiesto de origen del CSV local")
    parser.add_argument("--salida", type=Path, required=True)
    parser.add_argument("--snapshot", help="Fecha de corte de la fuente, AAAA-MM-DD")
    parser.add_argument("--corte", default=str(CORTE.date()), help="Inicio del holdout, AAAA-MM-DD")
    parser.add_argument("--kestra-url")
    parser.add_argument("--env-file", type=Path, default=RAIZ / ".env")
    parser.add_argument("--espera", type=int, default=3600)
    parser.add_argument("--intermedios", action="store_true", help="Guarda los CSV de las etapas 06 y 07")
    parser.add_argument("--referencia", type=Path, help="Protocolo congelado que se compara después de preparar")
    parser.add_argument("--verificar-champion", action="store_true")
    parser.add_argument("--solo-preparar", action="store_true")
    parser.add_argument("--hilos", type=int, default=4)
    parser.add_argument("--mlflow-uri")
    parser.add_argument("--registrar-como", help="Crea versiones sin mover alias")
    parser.add_argument("--preparar-replay", action="store_true", help="Genera los lotes sin cargar Snowflake")
    parser.add_argument("--ejecutar-replay", action="store_true", help="Carga y ejecuta la campaña en Kestra")
    parser.add_argument("--escenario", type=Path, action="append", default=[])
    parser.add_argument("--etiqueta-campana", default="")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-demo-url", default="http://127.0.0.1:8002")
    parser.add_argument("--hasta-concepto", help="Último trimestre del escenario conceptual (AAAAQn)")
    args = parser.parse_args()
    if args.hilos < 1 or args.espera < 1:
        parser.error("--hilos y --espera deben ser positivos")
    if args.origen and not args.obt:
        parser.error("--origen requiere --obt")
    if args.solo_preparar and (args.mlflow_uri or args.ejecutar_replay):
        parser.error("El registro y la ejecución de la campaña requieren el ciclo completo")
    if args.registrar_como and not args.mlflow_uri:
        parser.error("--registrar-como requiere --mlflow-uri")
    if args.escenario and not args.ejecutar_replay:
        parser.error("--escenario requiere --ejecutar-replay")
    if args.hasta_concepto and not re.fullmatch(r"[0-9]{4}Q[1-4]", args.hasta_concepto):
        parser.error("--hasta-concepto debe tener el formato AAAAQn")
    ejecutar(args)


if __name__ == "__main__":
    main()
