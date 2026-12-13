import json
import tarfile
from pathlib import Path

import mlflow.sklearn
import pytest

from src.validacion import sha256

FIXTURES = Path(__file__).with_name("fixtures")


@pytest.fixture(scope="session")
def referencia_champion():
    return json.loads((FIXTURES / "referencia.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def champion_exportado(tmp_path_factory, referencia_champion):
    archivo = FIXTURES / "champion-v1.tar.gz"
    assert sha256(archivo) == referencia_champion["model_archive_sha256"]
    destino = tmp_path_factory.mktemp("champion")
    with tarfile.open(archivo, "r:gz") as comprimido:
        comprimido.extractall(destino, filter="data")
    return mlflow.sklearn.load_model(str(destino / "champion"))
