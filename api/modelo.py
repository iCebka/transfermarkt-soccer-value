import logging
import os
from dataclasses import dataclass, replace
from threading import Lock
from time import monotonic

import numpy as np
import pandas as pd

from .esquemas import Core
from .politica import ALIAS, NOMBRE_MODELO, Politica, PoliticaAusente, leer_politica

NOMBRE = os.getenv("MODEL_NAME", NOMBRE_MODELO)
CORE = list(Core.model_fields)
CATEGORIAS = ["COUNTRY_OF_BIRTH", "COMPETITION_ID"]


@dataclass(frozen=True)
class Modelo:
    pipeline: object
    version: int
    run_id: str
    vocabulario: dict
    politica: Politica
    positiva: int


def cargar(anterior):
    import mlflow.sklearn
    from mlflow import MlflowClient

    cliente = MlflowClient()
    ref = cliente.get_model_version_by_alias(NOMBRE, ALIAS)
    version = int(ref.version)
    pol, _ = leer_politica(ref, NOMBRE)
    if anterior and anterior.version == version and anterior.run_id == ref.run_id:
        if anterior.politica == pol:
            return anterior
        return replace(anterior, politica=pol)
    # Pin the resolved version across concurrent alias changes.
    uri = f"models:/{NOMBRE}/{version}"
    info = mlflow.models.get_model_info(uri)
    if info.run_id and info.run_id != ref.run_id:
        raise ValueError("Run del artefacto incompatible")
    firma = info.signature
    if not firma or not firma.inputs or firma.inputs.input_names() != CORE:
        raise ValueError("Firma incompatible con CORE")
    for campo in firma.inputs.inputs:
        tipos = {"string"} if campo.name in CATEGORIAS else {"integer", "long", "float", "double", "boolean"}
        if campo.type.name not in tipos:
            raise ValueError(f"Tipo incompatible en {campo.name}")
    pipeline = mlflow.sklearn.load_model(uri)
    if sorted(pipeline.classes_) != [0, 1] or not callable(getattr(pipeline, "predict_proba", None)):
        raise ValueError("Clases incompatibles")
    prep = pipeline.named_steps["preparacion"]
    encoder = prep.named_transformers_["categoricas"].named_steps["codificar"]
    vocab = {k: set(v) for k, v in zip(CATEGORIAS, encoder.categories_, strict=True)}
    return Modelo(pipeline, version, ref.run_id, vocab, pol, list(pipeline.classes_).index(1))


class Registro:
    def __init__(self):
        self.lock = Lock()
        self.modelo = None
        self.error = None
        self.proxima = 0
        self.intervalo = max(0, int(os.getenv("REFRESH_SECONDS", "30")))

    def obtener(self):
        if os.getenv("FORCE_FALLBACK", "false").lower() in ("1", "true", "yes"):
            return None, "respaldo_manual"
        with self.lock:
            if monotonic() >= self.proxima:
                try:
                    self.modelo = cargar(self.modelo)
                    self.error = None
                except Exception as exc:
                    logging.warning("Respaldo activo por %s", type(exc).__name__)
                    self.error = "politica_ausente" if isinstance(exc, PoliticaAusente) else "carga_fallida"
                self.proxima = monotonic() + self.intervalo
            return (None if self.error else self.modelo), self.error


def regla(j):
    a, b = j.MINUTOS_180D, j.MINUTOS_180D_ANTERIORES
    return j.EDAD > 30 or (a is not None and b is not None and b > 0 and 3*a < 2*b)


def matriz(filas):
    x = pd.DataFrame([j.model_dump() for j in filas], columns=CORE)
    for k in CORE:
        if k in CATEGORIAS:
            x[k] = x[k].astype(object).where(x[k].notna(), np.nan)
        else:
            x[k] = x[k].astype(float)
    return x
