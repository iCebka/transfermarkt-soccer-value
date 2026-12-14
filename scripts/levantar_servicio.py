"""Arranca la API y sus servicios de apoyo."""

import argparse
import fcntl
import os
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values, load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.politica import ALIAS, NOMBRE_MODELO, TAG
from src.config import RAIZ
from src.servicios import PUERTOS, comando, esperar_http, importar_flujos, restaurar_si_falta


PROYECTO = "transfermarkt-servicio"
ESTADO = RAIZ / "data/processed/servicio"
SERVICIOS = ("kestra", "mlflow", "tablero", "api")


def publicar_politica_inicial(url):
    from mlflow import MlflowClient

    client = MlflowClient(tracking_uri=url)
    champion = client.get_model_version_by_alias(NOMBRE_MODELO, ALIAS)
    if str(champion.version) == "1" and not champion.tags.get(TAG):
        comando(sys.executable, "scripts/04_publicar_politica.py", "--uri", url, "--apply",
                stdout=subprocess.DEVNULL)


def ejecutar(args, backend):
    opciones = [
        "--project-name", PROYECTO, "--env-file", str(args.env_file),
        "-f", "docker-compose.yml", "-f", "config/compose.servicio.yml",
    ]
    env = {**os.environ, "AUDIT_BACKEND": backend, "MLFLOW_WORKERS": os.getenv("MLFLOW_WORKERS", "1")}
    puertos = {**PUERTOS, "frontend": 8080}

    def docker(*orden, **kwargs):
        return comando("docker", "compose", *opciones, *orden, env=env, **kwargs)

    def url(servicio):
        puerto = docker("port", servicio, str(puertos[servicio]), stdout=subprocess.PIPE).stdout.strip()
        return f"http://{puerto}"

    if args.detener:
        docker("--profile", "frontend", "stop")
        return

    servicios = (*SERVICIOS, "frontend") if args.frontend else SERVICIOS
    if not args.sin_build:
        docker("build", *servicios)
    docker("create", "--no-build", "--no-recreate", "mlflow")
    restaurar_si_falta(opciones, env, "mlflow", ESTADO / "release", args.snapshot_mlflow)
    docker("up", "-d", "--no-build", "--wait", "--wait-timeout", "300", "kestra", "mlflow", "tablero")
    urls = {servicio: url(servicio) for servicio in ("kestra", "mlflow", "tablero")}
    esperar_http(urls["mlflow"] + "/health", 120)
    publicar_politica_inicial(urls["mlflow"])
    importar_flujos(urls["kestra"], args.env_file, actualizar=False)
    esperar_http(urls["tablero"] + "/_stcore/health", 60)

    docker("up", "-d", "--no-build", "api")
    urls["api"] = url("api")
    modelo = esperar_http(urls["api"] + "/modelo", 180).json()
    if modelo["respaldo"]:
        raise RuntimeError(f"La API arrancó en respaldo. Motivo: {modelo['motivo']}")
    if args.frontend:
        docker("up", "-d", "--no-build", "--no-deps", "frontend")
        urls["frontend"] = url("frontend")
        esperar_http(urls["frontend"] + "/api/modelo", 60)
    print(f"Champion v{modelo['version']} ({modelo['run_id']}) · Auditoría {backend}")
    for servicio in servicios:
        print(f"{servicio}: {urls[servicio]}{'/docs' if servicio == 'api' else ''}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=RAIZ / ".env")
    parser.add_argument("--snapshot-mlflow", type=Path, help="Archivo de la release con su .sha256")
    parser.add_argument("--sin-build", action="store_true", help="Reutiliza las imágenes ya construidas")
    parser.add_argument("--frontend", action="store_true", help="Arranca también la interfaz de fichajes")
    parser.add_argument("--detener", action="store_true", help="Detiene el servicio y conserva sus volúmenes")
    args = parser.parse_args()
    args.env_file = args.env_file.resolve()
    if args.snapshot_mlflow is not None:
        args.snapshot_mlflow = args.snapshot_mlflow.resolve()
    if not args.env_file.is_file():
        parser.error(f"Falta {args.env_file}. Usa .env.example como plantilla.")
    cfg = dotenv_values(args.env_file)
    backend = cfg.get("AUDIT_BACKEND") or "sqlite"
    if backend not in ("sqlite", "snowflake"):
        parser.error("AUDIT_BACKEND debe ser sqlite o snowflake")
    if not args.detener:
        requeridas = ["K_USER", "K_PASSWORD", "K_POSTGRES_PASSWORD"]
        if backend == "snowflake":
            requeridas += [f"SNOWFLAKE_{k}" for k in ("ACCOUNT", "USER", "PASSWORD", "ROLE", "WAREHOUSE")]
            if not (cfg.get("SNOWFLAKE_DATABASE_PREDICTIONS") or cfg.get("SNOWFLAKE_DATABASE")):
                parser.error("Completa SNOWFLAKE_DATABASE_PREDICTIONS o SNOWFLAKE_DATABASE en .env")
        faltan = [clave for clave in requeridas if not cfg.get(clave)]
        if faltan:
            parser.error(f"Completa {args.env_file}: {', '.join(faltan)}")
    load_dotenv(args.env_file, override=True)
    ESTADO.mkdir(parents=True, exist_ok=True)
    with (ESTADO / ".servicio.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ejecutar(args, backend)


if __name__ == "__main__":
    main()
