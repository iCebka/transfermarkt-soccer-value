"""Verify the normal alias commands against an isolated local registry and API."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from mlflow import MlflowClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.politica import ALIAS, NOMBRE_MODELO, evaluar_decision, leer_politica


def comprobar(client, api, datos, version):
    ref = client.get_model_version(NOMBRE_MODELO, str(version))
    politica, _ = leer_politica(ref, NOMBRE_MODELO)
    fin = monotonic() + 60
    while monotonic() < fin:
        with urlopen(api + "/modelo", timeout=60) as response:
            meta = json.load(response)
        if meta["version"] == version:
            break
        sleep(1)
    else:
        raise RuntimeError(f"La API no cargo la version {version}")

    peticion = Request(api + "/predecir", datos, {"Content-Type": "application/json"})
    with urlopen(peticion, timeout=60) as response:
        resultado = json.load(response)
    esperado = {
        "run_id": ref.run_id,
        "policy_hash": politica.policy_hash,
        "probability_threshold": politica.probability_threshold,
        "economic_threshold_eur": politica.economic_threshold_eur,
    }
    if (resultado["version_modelo"] != version or resultado["respaldo"]
            or any(meta[campo] != valor or resultado[campo] != valor for campo, valor in esperado.items())):
        raise RuntimeError(f"La version o la politica publicada difiere para {version}")
    clase, score, revisar = evaluar_decision(
        resultado["probabilidad"], resultado["MARKET_VALUE_IN_EUR"],
        politica.probability_threshold, politica.economic_threshold_eur,
    )
    observado = resultado["clase_predicha"], resultado["score_economico"], resultado["revision_prioritaria"]
    if observado != (int(clase), score, revisar):
        raise RuntimeError(f"La decision difiere para la version {version}")
    print(json.dumps(resultado), flush=True)


def cambiar_alias(args, comando, actual, destino, motivo):
    cli = Path(__file__).with_name("04_gestion_versiones.py")
    subprocess.run([
        sys.executable, str(cli), "--uri", args.uri, "--audit", args.audit, comando,
        "--expected-current", str(actual), "--to", str(destino),
        "--actor", "demo-local", "--reason", motivo, "--apply",
    ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", required=True)
    parser.add_argument("--uri", default="http://mlflow:5000")
    parser.add_argument("--api", default="http://api:8000")
    parser.add_argument("--audit", default="/mlflow/rollback-eventos.jsonl")
    args = parser.parse_args()
    for direccion, servicio in ((args.uri, "mlflow"), (args.api, "api")):
        url = urlsplit(direccion)
        if url.scheme != "http" or url.hostname not in {servicio, "localhost", "127.0.0.1", "::1"}:
            parser.error("La demo solo admite direcciones locales")
    client = MlflowClient(tracking_uri=args.uri, registry_uri=args.uri)
    aliases = client.get_registered_model(NOMBRE_MODELO).aliases
    if str(aliases.get(ALIAS)) != "1" or str(aliases.get("challenger")) != "2":
        parser.error("Se requiere champion=1 y challenger=2")

    datos = sys.stdin.buffer.read()
    comprobar(client, args.api, datos, 1)
    try:
        cambiar_alias(args, "demo-activate", 1, 2, "Activar challenger para demostrar rollback")
        comprobar(client, args.api, datos, 2)
    finally:
        actual = client.get_model_version_by_alias(NOMBRE_MODELO, ALIAS)
        if str(actual.version) == "2":
            cambiar_alias(args, "rollback", 2, 1, "Restaurar champion de la demo")
        comprobar(client, args.api, datos, 1)


if __name__ == "__main__":
    main()
