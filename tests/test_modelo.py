from pathlib import Path

import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

from api.modelo import CORE
from src.config import OBJETIVO
from src.validacion import sha256


def test_champion_reproduce_roc_auc_registrado(champion_exportado, referencia_champion):
    archivo = Path(__file__).with_name("fixtures") / "holdout.csv.gz"
    assert sha256(archivo) == referencia_champion["holdout_sha256"]
    muestra = pd.read_csv(archivo, float_precision="round_trip")
    assert list(muestra.columns) == CORE + [OBJETIVO]
    assert len(muestra) == referencia_champion["rows"] == 63083
    assert referencia_champion["metric"] == "test_roc_auc"

    positiva = list(champion_exportado.classes_).index(1)
    probabilidades = champion_exportado.predict_proba(muestra[CORE])[:, positiva]
    assert roc_auc_score(muestra[OBJETIVO], probabilidades) == pytest.approx(
        referencia_champion["value"], abs=referencia_champion["absolute_tolerance"], rel=0,
    )
