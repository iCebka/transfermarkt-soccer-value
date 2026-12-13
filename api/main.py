import logging
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Annotated

from fastapi import Body, FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool

from .esquemas import Jugador, Resultado
from .modelo import NOMBRE, Registro
from .politica import ALIAS
from .prediccion import construir_resultados, errores_de_entrada, probabilidades
from .snowflake_db import guardar

registro = Registro()


@asynccontextmanager
async def inicio(app):
    await run_in_threadpool(registro.obtener)
    yield


app = FastAPI(title="Riesgo de depreciacion", lifespan=inicio)


@app.get("/salud")
def salud():
    m, causa = registro.obtener()
    activo = m is not None
    return {"estado": "ok" if activo else "respaldo", "modelo_cargado": activo, "motivo": causa}


@app.get("/modelo")
def modelo():
    m, causa = registro.obtener()
    return {"nombre": NOMBRE if m else "regla_pset1", "alias": ALIAS if m else None,
            "version": m.version if m else None, "run_id": m.run_id if m else None,
            "respaldo": m is None, "motivo": causa,
            "probability_threshold": m.politica.probability_threshold if m else None,
            "economic_threshold_eur": m.politica.economic_threshold_eur if m else None,
            "policy_hash": m.politica.policy_hash if m else None}


def procesar(filas, lote):
    inicio = perf_counter()
    modelo, causa = registro.obtener()
    errores = errores_de_entrada(filas, modelo, lote)
    if errores:
        raise HTTPException(422, errores)

    positivas = [None] * len(filas)
    if modelo:
        try:
            positivas = probabilidades(filas, modelo)
        except Exception as exc:
            logging.warning("Fallo de inferencia: %s", type(exc).__name__)
            modelo, causa = None, "inferencia_fallida"

    resultados = construir_resultados(filas, positivas, modelo, causa)
    duracion = round((perf_counter() - inicio)*1000, 3)
    for r in resultados:
        r.latencia_ms = duracion
    try:
        guardar(filas, resultados)
    except Exception as exc:
        logging.error("Registro fallido: %s", type(exc).__name__)
        raise HTTPException(503, "No se pudo confirmar el registro de predicciones") from None
    return resultados


@app.post("/predecir")
def predecir(jugador: Jugador) -> Resultado:
    return procesar([jugador], False)[0]


@app.post("/predecir/lote")
def plantilla(jugadores: Annotated[list[Jugador], Body(min_length=1, max_length=5000)]) -> list[Resultado]:
    return procesar(jugadores, True)
