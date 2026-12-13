import runpy
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def decidir_promocion():
    script = Path(__file__).resolve().parents[1] / "scripts/04_gestion_versiones.py"
    return runpy.run_path(str(script))["decision"]


@pytest.mark.parametrize("perdida, alertas, falla", [
    (20, 8, None),
    (25, 8, "improvement_exceeds_cv_sd"),
    (20, 10, "within_heuristic_capacity"),
    (20, 9, "no_extra_reviews_vs_champion"),
])
def test_promocion_exige_mejora_y_capacidad(decidir_promocion, perdida, alertas, falla):
    comparacion = {
        "n": 100, "heuristic_alerts": 9, "heuristic_loss": 100.0,
        "champion": {"alerts": 8, "loss": 50.0},
        "challenger": {"alerts": alertas, "loss": perdida},
    }
    decision = decidir_promocion({"cv_reduction_sd": 0.25}, {}, comparacion)
    assert decision["eligible"] == (falla is None)
    if falla:
        assert not decision["checks"][falla]
