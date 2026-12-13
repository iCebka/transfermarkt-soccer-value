"""Export the delivery CSVs from selected campaigns and MLflow registries."""

import argparse
from contextlib import closing
import csv
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import mlflow
import pandas as pd


replay = import_module("05_replay_snowflake")
COLUMNAS_TRAZAS = [
    "run_id", "experiment_id", "status", "start_time", "end_time", "tags.mlflow.runName",
    "tags.fase", "tags.motivo", "tags.modelo", "tags.feature_set", "tags.pset4.solicitud",
    "tags.pset4.snapshot", "tags.dataset_sha256", "tags.obt_sha256", "tags.linaje_sha256",
]


def exportar_consulta(cursor, ruta, consulta, argumentos):
    cursor.execute(consulta, argumentos)
    with ruta.open("w", newline="", encoding="utf-8") as archivo:
        writer = csv.writer(archivo)
        writer.writerow([col.name for col in cursor.description])
        filas = 0
        while bloque := cursor.fetchmany(1000):
            writer.writerows(bloque)
            filas += len(bloque)
    print(f"{ruta.name}: {filas:,} filas", flush=True)


def snowflake(c, config, campanas, salida):
    valores = ", ".join(["%s"] * len(campanas))
    tabla = replay.tabla_predicciones(config)
    exportar_consulta(c, salida / "predicciones.csv", f"""
        SELECT ID_PREDICCION, ID_LOTE, FECHA_UTC, TO_JSON(ENTRADAS) AS ENTRADAS,
               TO_JSON(SALIDA) AS SALIDA, NOMBRE_MODELO, VERSION_MODELO, RUN_ID, RESPALDO, LATENCIA_MS
        FROM {tabla} WHERE SPLIT_PART(SALIDA:obt_snapshot::STRING, ':', 3) IN ({valores})
        ORDER BY FECHA_UTC, ID_PREDICCION
    """, campanas)
    exportar_consulta(c, salida / "monitoreo.csv", f"""
        SELECT CAMPANA, ESCENARIO, LOTE, VERSION_MODELO, RUN_ID, TIPO, FECHA_CORTE,
               TO_JSON(DETALLE) AS DETALLE, ACTUALIZADO_EN
        FROM SIMULACION.MONITOREO WHERE CAMPANA IN ({valores})
        ORDER BY CAMPANA, FECHA_CORTE, ESCENARIO, VERSION_MODELO, RUN_ID, TIPO
    """, campanas)
    exportar_consulta(c, salida / "alertas.csv", f"""
        SELECT M.CAMPANA, M.ESCENARIO, M.LOTE, M.VERSION_MODELO, M.RUN_ID, M.FECHA_CORTE,
               A.VALUE:codigo::STRING AS CODIGO, A.VALUE:ventana::STRING AS VENTANA,
               A.VALUE:metrica::STRING AS METRICA, A.VALUE:valor AS VALOR, A.VALUE:umbral AS UMBRAL,
               A.VALUE:severidad::STRING AS SEVERIDAD, A.VALUE:destinatario::STRING AS DESTINATARIO,
               A.VALUE:accion::STRING AS ACCION, TO_JSON(A.VALUE) AS DETALLE
        FROM SIMULACION.MONITOREO M, LATERAL FLATTEN(INPUT => M.DETALLE:alertas) A
        WHERE M.CAMPANA IN ({valores})
        ORDER BY M.CAMPANA, M.FECHA_CORTE, M.ESCENARIO, M.VERSION_MODELO, CODIGO, VENTANA
    """, campanas)


def corridas(uris, salida, experimentos):
    partes = []
    for uri in uris:
        mlflow.set_tracking_uri(uri)
        disponibles = [e.name for e in mlflow.search_experiments() if e.name in experimentos]
        if disponibles:
            partes.append(mlflow.search_runs(experiment_names=disponibles, max_results=100_000))
    if not partes or not any(not parte.empty for parte in partes):
        raise ValueError("No se encontraron corridas de los experimentos elegidos")
    registros = pd.concat(partes, ignore_index=True).drop_duplicates("run_id")
    metricas = sorted(col for col in registros if col.startswith(("metrics.", "params.")))
    registros = registros.reindex(columns=[*COLUMNAS_TRAZAS, *metricas]).sort_values(["start_time", "run_id"])
    reentrenamientos = registros.loc[registros["tags.fase"].eq("reentrenamiento")]
    for archivo, datos in [("corridas.csv", registros), ("reentrenamientos.csv", reentrenamientos)]:
        datos.to_csv(salida / archivo, index=False)
        print(f"{archivo}: {len(datos):,} filas", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--campana", required=True, action="append")
    parser.add_argument("--mlflow-uri", required=True, action="append")
    parser.add_argument("--experimento", action="append")
    parser.add_argument("--salida", type=Path, default=Path("docs"))
    args = parser.parse_args()
    config = replay.settings(args.env_file)
    args.salida.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".entrega-", dir=args.salida) as carpeta:
        temporal = Path(carpeta)
        with closing(replay.connect(config)) as db, db.cursor() as cursor:
            snowflake(cursor, config, args.campana, temporal)
        corridas(args.mlflow_uri, temporal, args.experimento or ["transfermarkt-depreciacion", "pset4-integracion"])
        for archivo in temporal.iterdir():
            archivo.replace(args.salida / archivo.name)


if __name__ == "__main__":
    main()
