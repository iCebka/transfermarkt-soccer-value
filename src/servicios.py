"""Bootstrap primitives shared by the service and the end-to-end run."""

import subprocess
import time

import httpx

from src.config import RAIZ
from src.ingesta_kestra import NAMESPACE, cliente_kestra
from src.validacion import sha256


RELEASE = "https://github.com/iCebka/pset-3/releases/download/pset3-v1.0.0"
ARCHIVOS = {
    "snapshot.tar.gz": "e730c0d8ad71d1708aff0d432c194127bac76c5fae67dabeb28aaeb6ac31509d",
    "processed.tar.gz": "347dd8a08f137329efc618fa3917b812503fdf6a349cfced14f403dc0347b7e0",
}
FLUJOS = {
    "elt_football_it1": "ingesta.yml", "backfill_football_it1": "backfill.yml",
    "reentrenamiento": "reentrenamiento.yml", "monitoreo": "monitoreo.yml",
    "produccion_lotes": "produccion_lotes.yml",
}
PUERTOS = {"kestra": 8080, "mlflow": 5000, "mlflow-demo": 5000, "tablero": 8501,
           "api": 8000, "api-demo": 8000}


def archivos_congelados(carpeta, nombre, origen=None):
    ruta = (origen or carpeta / nombre).resolve()
    hash_esperado = ARCHIVOS[nombre]
    if not ruta.exists() and origen is None:
        carpeta.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_suffix(".part")
        print(f"Descargando {nombre} de la release pset3-v1.0.0", flush=True)
        with httpx.stream("GET", f"{RELEASE}/{nombre}", timeout=120, follow_redirects=True) as response:
            response.raise_for_status()
            with temporal.open("wb") as stream:
                for bloque in response.iter_bytes(1024 * 1024):
                    stream.write(bloque)
        if sha256(temporal) != hash_esperado:
            raise ValueError(f"El SHA-256 descargado de {nombre} difiere de la release")
        temporal.replace(ruta)
    if not ruta.is_file() or sha256(ruta) != hash_esperado:
        raise ValueError(f"{ruta} no coincide con el artefacto congelado")
    return ruta



def comando(*args, **kwargs):
    return subprocess.run([*args], check=True, cwd=RAIZ, text=True, **kwargs)



def restaurar_si_falta(opciones, env, servicio, assets, origen=None):
    lectura = "from pathlib import Path; print(Path('/mlflow/tracking.db').is_file())"
    existe = comando("docker", "compose", *opciones, "run", "--rm", "--no-deps", "-T", "--entrypoint", "python", servicio,
                    "-c", lectura, stdout=subprocess.PIPE, env=env).stdout.strip()
    if existe == "False":
        snapshot = archivos_congelados(assets, "snapshot.tar.gz", origen)
        if origen is None:
            snapshot.with_suffix(".gz.sha256").write_text(f"{ARCHIVOS[snapshot.name]}  {snapshot.name}\n")
        comando("bash", "scripts/import_mlflow.sh", str(snapshot), servicio, *opciones, env=env)
    elif existe != "True":
        raise RuntimeError(f"No se pudo leer el estado de {servicio}")


def esperar_http(url, segundos):
    plazo = time.monotonic() + segundos
    with httpx.Client(timeout=10) as client:
        while time.monotonic() < plazo:
            try:
                response = client.get(url)
                if response.is_success:
                    return response
            except httpx.TransportError:
                pass
            time.sleep(2)
    raise TimeoutError(f"El servicio no respondió en {url}")


def importar_flujos(url, env_file, *, actualizar=True):
    with cliente_kestra(url, env_file) as client:
        endpoint = f"{url}/api/v1/main/flows"
        for id_flujo, archivo in FLUJOS.items():
            destino = f"{endpoint}/{NAMESPACE}/{id_flujo}"
            existente = client.get(destino, params={"source": "true"})
            fuente = (RAIZ / "kestra" / archivo).read_text(encoding="utf-8")
            campos = {"content": fuente.encode(), "headers": {"Content-Type": "application/x-yaml"}}
            if existente.status_code == 404:
                respuesta = client.post(endpoint, **campos)
            else:
                existente.raise_for_status()
                if not actualizar or (existente.json().get("source") or "").strip() == fuente.strip():
                    continue
                respuesta = client.put(destino, **campos)
            respuesta.raise_for_status()
            print(f"Flujo listo: {id_flujo}", flush=True)

