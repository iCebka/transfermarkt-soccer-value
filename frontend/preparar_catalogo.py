"""Build the demo catalog from the frozen model dataset and champion."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.esquemas import Jugador
from api.modelo import cargar
from api.politica import evaluar_decision
from api.prediccion import probabilidades, errores_de_entrada
from src.config import RAIZ
from src.validacion import sha256


lotes = import_module("scripts.05_preparar_lotes")
NOMBRES = (
    "Mateo Soler", "Bruno Vidal", "Elías Navarro", "Adrián Lago",
    "Nicolás Ferreyra", "Ivo Leiva", "Gabriel Montes", "Rafael Soria",
    "Martín Duarte", "Samuel Neri", "Tomás Salvat", "Leo Aranda",
)


def candidatos(dataset):
    d = pd.read_csv(dataset, usecols=lotes.INPUTS, parse_dates=["VALUATION_DATE"],
                    float_precision="round_trip", low_memory=False)
    d = (d[d.VALUATION_DATE.dt.year.eq(2024)]
         .sort_values(["VALUATION_DATE", "PLAYER_ID"])
         .drop_duplicates("PLAYER_ID", keep="last"))
    bandas = pd.cut(d.MARKET_VALUE_IN_EUR, [0, 600_000, 1_000_000, 3_000_000, 10_000_000, float("inf")])
    grupos = [g.sample(min(len(g), 400), random_state=42) for _, g in d.groupby(bandas, observed=True)]
    with TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "fichas.jsonl"
        lotes.write_requests(pd.concat(grupos), ruta)
        return [Jugador.model_validate_json(linea) for linea in ruta.read_text().splitlines()]


def preparar(dataset, modelo):
    fichas = [f for f in candidatos(dataset) if not errores_de_entrada([f], modelo, False)]
    filas = []
    for ficha, p in zip(fichas, probabilidades(fichas, modelo), strict=True):
        alta, puntaje, revision = evaluar_decision(
            p, ficha.MARKET_VALUE_IN_EUR, modelo.politica.probability_threshold, modelo.politica.economic_threshold_eur
        )
        filas.append((ficha, float(p), float(puntaje), bool(alta), bool(revision)))

    riesgo = sorted((f for f in filas if f[3] and f[4] and f[0].MARKET_VALUE_IN_EUR <= 3_000_000),
                    key=lambda f: f[1], reverse=True)[:4]
    exposicion = sorted((f for f in filas if not f[3] and f[4] and f[2] > max(r[2] for r in riesgo)),
                        key=lambda f: f[2], reverse=True)[:4]
    seguimiento = sorted((f for f in filas if not f[4]), key=lambda f: f[2])
    seguimiento = [seguimiento[i * (len(seguimiento) - 1) // 3] for i in range(4)]

    jugadores, resultados = [], []
    for indice, (nombre, ejemplo) in enumerate(zip(NOMBRES, [*riesgo, *exposicion, *seguimiento], strict=True), 1):
        ficha, probabilidad, puntaje, _, revision = ejemplo
        perfil = ficha.model_copy(update={"PLAYER_ID": 901_000 + indice, "obt_snapshot": "demo-catalogo-v1"})
        jugadores.append({"nombre": nombre, "ficha": perfil.model_dump(mode="json")})
        resultados.append((nombre, probabilidad, puntaje, revision))

    ids = [j["ficha"]["PLAYER_ID"] for j in jugadores]
    return {
        "version": 1,
        "dataset_sha256": sha256(dataset),
        "jugadores": jugadores,
        "selecciones": [
            {"nombre": "Riesgo y valor", "jugadores": [ids[0], ids[4], ids[10]]},
            {"nombre": "Todos los jugadores", "jugadores": ids},
        ],
    }, resultados


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=RAIZ / "data/reentrenamiento/08_dataset_modelo.csv")
    parser.add_argument("--mlflow-uri", default="http://127.0.0.1:5001")
    args = parser.parse_args()
    ref = json.loads((RAIZ / "tests/fixtures/referencia.json").read_text())
    if sha256(args.dataset) != ref["dataset_sha256"]:
        parser.error("El dataset debe ser el de referencia del PSet-3.")
    os.environ.update(MLFLOW_TRACKING_URI=args.mlflow_uri, MLFLOW_REGISTRY_URI=args.mlflow_uri)
    modelo = cargar(None)
    if modelo.version != ref["version"] or modelo.run_id != ref["run_id"]:
        parser.error("El alias champion debe apuntar a la versión de referencia del PSet-3.")
    catalogo, resultados = preparar(args.dataset, modelo)
    destino = RAIZ / "frontend/public/catalogo.json"
    destino.write_text(json.dumps(catalogo, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    for nombre, p, euros, revision in resultados:
        print(f"{nombre:20} {p:6.1%} {euros:>12,.0f} EUR {'priorizar' if revision else 'seguimiento'}")


if __name__ == "__main__":
    main()
