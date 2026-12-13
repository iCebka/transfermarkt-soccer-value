"""Refit the approved finalists and record their lineage without moving aliases."""

import hashlib
import json
import math
from pathlib import Path

import joblib
import pandas as pd
from threadpoolctl import threadpool_limits

from src.baselines import regla
from src.config import OBJETIVO, RAIZ
from src.metricas import evaluar_alertas, evaluar_scores, reduccion_no_alertada
from src.modelos import crear_modelo
from src.pipeline import crear_pipeline, entradas
from src.seleccion import CATEGORICAS, COLUMNAS_DATASET
from src.validacion import ARCHIVO, PROTOCOLO, leer_datos, leer_manifiestos, sha256


FINALISTAS = {
    "1": ("random_forest", {"max_depth": 12, "max_features": 0.1, "min_samples_leaf": 20, "n_estimators": 200}),
    "2": ("hgb", {}),
}
POLITICAS = RAIZ / "config" / "politica_inicial.json"


def particiones(preparado):
    ruta = preparado / ARCHIVO.name
    datos = leer_datos(ruta, usecols=COLUMNAS_DATASET, dtype=dict.fromkeys(CATEGORICAS, str))
    split, _ = leer_manifiestos(datos, ruta, directorio=preparado)
    train = datos.loc[split.split.eq("train")]
    test = datos.loc[split.split.eq("test")]
    if any(set(filas[OBJETIVO].unique()) != {0, 1} for filas in (train, test)):
        raise ValueError("Entrenamiento y holdout deben contener ambas clases definitivas")
    return train, test


def metricas_modelo(modelo, test, politica):
    y = test[OBJETIVO].astype(int)
    p = modelo.predict_proba(entradas(test))[:, 1]
    valor = test.MARKET_VALUE_IN_EUR
    futuro = test.FUT_VALOR_EUR
    base = evaluar_alertas(y, regla(test), valor, futuro)
    politica_individual = evaluar_alertas(y, p * valor >= politica["economic_threshold_eur"], valor, futuro)
    reduccion = reduccion_no_alertada(
        politica_individual["perdida_valor_no_alertada_eur"], base["perdida_valor_no_alertada_eur"],
    )
    return {
        **evaluar_scores(y, p), "n_revisiones": politica_individual["n_alertas"],
        "n_revisiones_heuristica": base["n_alertas"],
        "perdida_valor_no_alertada_eur": politica_individual["perdida_valor_no_alertada_eur"],
        "reduccion_no_alertada": reduccion if math.isfinite(reduccion) else None,
    }


def entrenar(preparado, salida, hilos):
    train, test = particiones(preparado)
    politicas = json.loads(POLITICAS.read_text(encoding="utf-8"))["versions"]
    filas = []
    for version, (familia, params) in FINALISTAS.items():
        politica = politicas[version]
        alias_historico = politica["model_id"]
        estimador = crear_modelo(familia, hilos).set_params(**params)
        modelo = crear_pipeline(estimador, "CORE")
        with threadpool_limits(limits=hilos):
            modelo.fit(entradas(train), train[OBJETIVO].astype(int))
            metricas = metricas_modelo(modelo, test, politica)
        artefacto = salida / f"{alias_historico}.joblib"
        joblib.dump(modelo, artefacto, compress=3)
        fila = dict(
            modelo=alias_historico, archivo=artefacto.name, sha256_modelo=sha256(artefacto),
            n_train=len(train), n_test=len(test), hiperparametros=estimador.get_params(), **metricas,
        )
        filas.append(fila)
        print(f"{alias_historico}: ROC-AUC {metricas['roc_auc']:.9f}", flush=True)
    return filas


def verificar_champion(preparado, fixture):
    """Evaluate the exported champion on the regenerated holdout."""
    import tarfile
    from tempfile import TemporaryDirectory

    from mlflow.sklearn import load_model

    referencia = json.loads((fixture / "referencia.json").read_text(encoding="utf-8"))
    archivo = fixture / "champion-v1.tar.gz"
    protocolo = json.loads((preparado / PROTOCOLO.name).read_text(encoding="utf-8"))
    if (sha256(archivo) != referencia["model_archive_sha256"]
            or protocolo["sha256_dataset"] != referencia["dataset_sha256"]
            or protocolo["sha256_split"] != referencia["split_sha256"]):
        raise ValueError("El champion congelado se verifica con su dataset y split de origen")
    _, test = particiones(preparado)
    with TemporaryDirectory(prefix="champion-") as temporal:
        with tarfile.open(archivo) as comprimido:
            comprimido.extractall(temporal, filter="data")
        modelo = load_model(str(Path(temporal) / "champion"))
        p = modelo.predict_proba(entradas(test))[:, 1]
    auc = evaluar_scores(test[OBJETIVO].astype(int), p)["roc_auc"]
    if len(test) != referencia["rows"] or not math.isclose(
        auc, referencia["value"], rel_tol=0, abs_tol=referencia["absolute_tolerance"],
    ):
        raise ValueError(f"ROC-AUC de referencia no reproducido: {auc}")
    return {"run_id": referencia["run_id"], "filas": len(test), "roc_auc": auc}


def publicar(preparado, salida, filas, uri, nombre):
    import mlflow
    from mlflow.models import infer_signature

    protocolo = json.loads((preparado / PROTOCOLO.name).read_text(encoding="utf-8"))
    linaje = preparado / "10_linaje.json"
    obt_hash = json.loads(linaje.read_text(encoding="utf-8"))["sha256_obt"]
    linaje_hash = sha256(linaje)
    muestra = leer_datos(preparado / ARCHIVO.name, nrows=16, dtype=dict.fromkeys(CATEGORICAS, str))
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    experimento = mlflow.set_experiment("pset4-integracion")
    cliente = mlflow.MlflowClient()
    resultado = []
    for fila in filas:
        artefacto = salida / fila["archivo"]
        if sha256(artefacto) != fila["sha256_modelo"]:
            raise ValueError(f"Hash distinto para {artefacto.name}")
        identidad = hashlib.sha256(f"{linaje_hash}:{fila['modelo']}:{fila['sha256_modelo']}".encode()).hexdigest()
        tags = {
            "fase": "integracion", "obt_sha256": obt_hash, "dataset_sha256": protocolo["sha256_dataset"],
            "linaje_sha256": linaje_hash, "integracion_id": identidad,
        }
        corridas = cliente.search_runs(
            [experimento.experiment_id],
            filter_string=f"tags.integracion_id = '{identidad}' AND attributes.status = 'FINISHED'",
        )
        if corridas:
            run_id = corridas[0].info.run_id
            model_uri = corridas[0].data.tags["model_uri"]
        else:
            with mlflow.start_run(experiment_id=experimento.experiment_id, run_name=fila["modelo"]) as run:
                mlflow.set_tags(tags)
                mlflow.log_params(fila["hiperparametros"])
                mlflow.log_metrics({k: v for k, v in fila.items() if isinstance(v, (float, int))})
                mlflow.log_artifact(str(linaje))
                mlflow.log_artifact(str(preparado / PROTOCOLO.name))
                modelo = joblib.load(artefacto)
                x = entradas(muestra)
                cargado = mlflow.sklearn.log_model(
                    modelo, name="modelo", signature=infer_signature(x, modelo.predict_proba(x)),
                    input_example=x.head(3), serialization_format="cloudpickle", pyfunc_predict_fn="predict_proba",
                    code_paths=[str(RAIZ / "src")],
                )
                run_id, model_uri = run.info.run_id, cargado.model_uri
                mlflow.set_tag("model_uri", model_uri)
        version = None
        if nombre:
            versiones = cliente.search_model_versions(f"run_id = '{run_id}'")
            existente = next((v for v in versiones if v.name == nombre), None)
            version = int((existente or mlflow.register_model(model_uri, nombre, tags=tags)).version)
        resultado.append({"modelo": fila["modelo"], "run_id": run_id, "version": version})
    return resultado
