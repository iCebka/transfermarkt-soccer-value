"""Export the registered champion and its fixed holdout for offline tests."""

import argparse
import json
import shutil
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import mlflow.sklearn
import pandas as pd
from mlflow import MlflowClient
from mlflow.models import Model
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.modelo import CORE
from api.politica import ALIAS, NOMBRE_MODELO
from src.config import OBJETIVO
from src.validacion import sha256

METRICA = "test_roc_auc"
TOLERANCIA = 1e-6


def exportar(procesados, registro, salida):
    protocolo = json.loads((procesados / "09_protocolo.json").read_text())
    dataset = procesados / "08_dataset_modelo.csv"
    particion = procesados / "09_split_manifest.csv"
    for path, clave in [(dataset, "sha256_dataset"), (particion, "sha256_split")]:
        if sha256(path) != protocolo[clave]:
            raise ValueError(f"El archivo {path.name} no corresponde al protocolo del PSet 3")

    claves = ["PLAYER_ID", "VALUATION_DATE"]
    split = pd.read_csv(particion)
    datos = pd.read_csv(dataset, usecols=CORE + claves + [OBJETIVO],
                        float_precision="round_trip", low_memory=False)
    if not datos[claves].equals(split[claves]):
        raise ValueError("Las claves del dataset y la partición no coinciden")
    muestra = datos.loc[split.split == "test", CORE + [OBJETIVO]]

    with TemporaryDirectory(dir=salida.parent) as temporal:
        trabajo = Path(temporal)
        db = trabajo / "tracking.db"
        shutil.copyfile(registro / "tracking.db", db)
        uri = f"sqlite:///{db}"
        cliente = MlflowClient(tracking_uri=uri, registry_uri=uri)
        ref = cliente.get_model_version_by_alias(NOMBRE_MODELO, ALIAS)
        if str(ref.version) != "1":
            raise ValueError("La fixture corresponde al champion v1 del PSet 3")
        modelo_registrado = cliente.get_logged_model(ref.source.removeprefix("models:/"))
        origen = modelo_registrado.artifact_location
        if not origen.startswith("mlflow-artifacts:/") or modelo_registrado.source_run_id != ref.run_id:
            raise ValueError("El artefacto no corresponde a la corrida registrada")
        artefacto = registro / "artifacts" / origen.removeprefix("mlflow-artifacts:/")
        firma = Model.load(str(artefacto / "MLmodel")).signature
        if firma.inputs.input_names() != CORE:
            raise ValueError("La firma exportada no coincide con CORE")
        modelo = mlflow.sklearn.load_model(str(artefacto))
        esperado = cliente.get_run(ref.run_id).data.metrics[METRICA]
        probabilidades = modelo.predict_proba(muestra[CORE])[:, list(modelo.classes_).index(1)]
        if abs(roc_auc_score(muestra[OBJETIVO], probabilidades) - esperado) > TOLERANCIA:
            raise ValueError("El modelo y el holdout no reproducen la métrica registrada")

        mlflow.sklearn.save_model(
            modelo, str(trabajo / "champion"), signature=firma, pyfunc_predict_fn="predict_proba",
            serialization_format=mlflow.sklearn.SERIALIZATION_FORMAT_CLOUDPICKLE,
            pip_requirements=str(artefacto / "requirements.txt"),
        )
        fixtures = trabajo / "fixtures"
        fixtures.mkdir()
        comprimido = fixtures / "champion-v1.tar.gz"
        with tarfile.open(comprimido, "w:gz") as archivo:
            archivo.add(trabajo / "champion", arcname="champion")
        csv = fixtures / "holdout.csv.gz"
        muestra.to_csv(csv, index=False, compression={"method": "gzip", "mtime": 0})
        referencia = {
            "version": int(ref.version), "run_id": ref.run_id, "metric": METRICA,
            "value": esperado, "absolute_tolerance": TOLERANCIA, "rows": len(muestra),
            "dataset_sha256": protocolo["sha256_dataset"], "split_sha256": protocolo["sha256_split"],
            "model_archive_sha256": sha256(comprimido), "holdout_sha256": sha256(csv),
        }
        (fixtures / "referencia.json").write_text(json.dumps(referencia, indent=2) + "\n", encoding="utf-8")
        fixtures.rename(salida)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--procesados", type=Path, required=True)
    parser.add_argument("--registro", type=Path, required=True)
    parser.add_argument("--salida", type=Path, default=Path("tests/fixtures"))
    args = parser.parse_args()
    if args.salida.exists():
        parser.error("La carpeta de salida ya existe. Elige una ruta nueva.")
    exportar(args.procesados.resolve(), args.registro.resolve(), args.salida.resolve())
