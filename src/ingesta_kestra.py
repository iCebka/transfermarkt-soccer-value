"""Start or resume ingestion using the Kestra execution and file APIs."""

import os
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from dotenv import load_dotenv


NAMESPACE = "company.team"
FLUJO = "elt_football_it1"
ESTADOS_ACTIVOS = {"CREATED", "QUEUED", "RUNNING", "RESTARTED", "RETRYING", "RETRIED"}


def cliente_kestra(url, env_file):
    load_dotenv(env_file)
    url = url or f"http://127.0.0.1:{os.getenv('KESTRA_PORT', '8080')}"
    user, password = os.getenv("K_USER"), os.getenv("K_PASSWORD")
    if urlsplit(url).scheme not in {"http", "https"} or not user or not password:
        raise ValueError("Configura la URL de Kestra y K_USER/K_PASSWORD en .env")
    return httpx.Client(
        base_url=f"{url.rstrip('/')}/api/v1/main/executions/", auth=(user, password),
        timeout=httpx.Timeout(120, connect=10),
    )


def lanzar(cliente, flujo=FLUJO, *, inputs=None):
    datos = inputs if inputs is not None else {"mode": "refresh"}
    respuesta = cliente.post(f"{NAMESPACE}/{flujo}", files={k: (None, str(v)) for k, v in datos.items()})
    respuesta.raise_for_status()
    return respuesta.json()["id"]


def esperar(cliente, ejecucion, *, flujo=FLUJO, espera=3600, intervalo=5):
    limite = time.monotonic() + espera
    while True:
        respuesta = cliente.get(quote(ejecucion, safe=""))
        respuesta.raise_for_status()
        estado = respuesta.json()
        if (estado["namespace"], estado["flowId"]) != (NAMESPACE, flujo):
            raise ValueError(f"La ejecución {ejecucion} no corresponde a {flujo}")
        actual = estado["state"]["current"]
        if actual == "SUCCESS":
            return estado
        if actual not in ESTADOS_ACTIVOS:
            raise ValueError(f"La ejecución de Kestra {ejecucion} terminó en {actual}")
        restante = limite - time.monotonic()
        if restante <= 0:
            raise TimeoutError(f"Kestra sigue en {actual}. Retoma la ejecución {ejecucion} con --ejecucion")
        time.sleep(min(intervalo, restante))


def descargar(cliente, ejecucion, uri, destino: Path):
    if urlsplit(uri).scheme != "kestra":
        raise ValueError("La salida debe pertenecer al almacenamiento interno de Kestra")
    temporal = destino.with_suffix(destino.suffix + ".part")
    with cliente.stream("GET", f"{quote(ejecucion, safe='')}/file", params={"path": uri}) as respuesta:
        respuesta.raise_for_status()
        with temporal.open("wb") as archivo:
            for bloque in respuesta.iter_bytes(1024 * 1024):
                archivo.write(bloque)
    temporal.replace(destino)
