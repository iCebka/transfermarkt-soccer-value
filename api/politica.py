import hashlib
import json
import math
from dataclasses import dataclass

NOMBRE_MODELO = "transfermarkt-depreciacion-modelo"
ALIAS = "champion"
TAG = "pset4.individual_policy_v1"
FORMULA = "p * MARKET_VALUE_IN_EUR"


class PoliticaAusente(ValueError):
    pass


@dataclass(frozen=True)
class Politica:
    probability_threshold: float
    economic_threshold_eur: float
    policy_hash: str
    cv_reduction_sd: float | None = None


def leer_politica(ref, nombre):
    raw = ref.tags.get(TAG)
    if not raw:
        raise PoliticaAusente(f"Falta {TAG} en la version {ref.version}")

    datos = json.loads(raw)
    finalista = ref.tags.get("finalista_id")
    if (ref.name != nombre or ref.status != "READY" or not ref.run_id
            or datos["schema_version"] != 1 or datos["model_name"] != ref.name
            or str(datos["model_version"]) != str(ref.version) or datos["run_id"] != ref.run_id
            or datos["comparison"] != ">=" or datos["economic_score"] != FORMULA
            or (finalista and datos.get("model_id") != finalista)):
        raise ValueError("Identidad o formula de politica incompatible")

    prob = validar_umbral(datos["probability_threshold"], 1)
    euros = validar_umbral(datos["economic_threshold_eur"])
    margen = validar_umbral(datos["cv_reduction_sd"]) if "cv_reduction_sd" in datos else None
    return Politica(prob, euros, hashlib.sha256(raw.encode("utf-8")).hexdigest(), margen), datos


def validar_umbral(valor, maximo=math.inf):
    if type(valor) not in (float, int) or not math.isfinite(valor) or not 0 <= valor <= maximo:
        raise ValueError("Umbral invalido")
    return float(valor)


def evaluar_decision(probabilidad, valor_actual, umbral_probabilidad, umbral_economico):
    score = probabilidad * valor_actual
    return probabilidad >= umbral_probabilidad, score, score >= umbral_economico
