import json
from math import log, log1p
from pathlib import Path

from api.esquemas import Jugador
from api.modelo import matriz

FICHA = json.loads((Path(__file__).resolve().parents[1] / "examples/jugador.json").read_text())


def con_historial(anterior, previo_6m, racha):
    actual = FICHA["MARKET_VALUE_IN_EUR"]
    pico = max(actual, previo_6m)
    return Jugador(**(FICHA | {
        "DRAWDOWN": 1 - actual / pico,
        "MESES_DESDE_PICO": 0 if pico == actual else 6,
        "RACHA_VALOR": racha,
        "LOG_VALOR_PICO_HISTORICO_EUR": log1p(pico),
        "LOG_VALOR_ANTERIOR_EUR": log1p(anterior),
        "LOG_VALOR_PREVIO_6M_EUR": log1p(previo_6m),
        "LOG_RET_ULTIMA": log(actual / anterior),
        "LOG_RET_6M": log(actual / previo_6m),
    }))


def test_deterioro_de_valor_eleva_riesgo_en_la_ficha(champion_exportado):
    actual = FICHA["MARKET_VALUE_IN_EUR"]
    estable = con_historial(actual, actual, 0)
    deterioro = con_historial(actual * 1.25, actual * 1.55, -2)
    positiva = list(champion_exportado.classes_).index(1)
    riesgo_estable, riesgo_deterioro = champion_exportado.predict_proba(matriz([estable, deterioro]))[:, positiva]

    assert riesgo_deterioro > riesgo_estable


def test_mayor_edad_eleva_riesgo_en_la_ficha(champion_exportado):
    joven = Jugador(**(FICHA | {"EDAD": 23, "EDAD_CUADRADA": 23**2}))
    veterano = Jugador(**(FICHA | {"EDAD": 33, "EDAD_CUADRADA": 33**2}))
    positiva = list(champion_exportado.classes_).index(1)
    riesgo_joven, riesgo_veterano = champion_exportado.predict_proba(matriz([joven, veterano]))[:, positiva]

    assert riesgo_veterano > riesgo_joven
