"""Prepare the approved training dataset from the extended OBT CSV."""

import csv
from io import StringIO
from pathlib import Path

import pandas as pd

from src.config import OBJETIVO
from src.depuracion import mascaras
from src.ingenieria import CAT, KEY, derivar
from src.seleccion import CATEGORICAS, COLUMNAS_DATASET, NUMERICAS_COMPLETAS, PRINCIPALES, YA_LISTAS


CATALOGOS = Path(__file__).resolve().parents[1] / "spark"

# The original aggregations wrote these counts as floats in the PSet 3 CSV.
CONTEOS_DECIMALES = [
    "N_TRANSFER_730D", "N_VALORACIONES_730D", "CLUB_N_JUGADORES_VALORADOS",
    "PARTIDOS_REGISTRADOS_365D", "N_CLUBES_DESTINO_HIST", "N_TRANSFER_HIST",
    "N_PARTIDOS_CON_EVENTOS_365D", "SUST_SALIDA_365D", "N_SUST_MOTIVO_CONOCIDO_365D",
    "SUST_LESION_730D", "CLUB_PARTIDOS_365D", "N_TRANSFER_365D", "SUST_TACTICA_365D",
    "SUST_ENTRADA_365D", "PARTIDOS_REGISTRADOS_180D", "N_TRANSFER_SIN_COSTO_HIST",
    "N_TRANSFER_FEE_CONOCIDO_730D", "N_TRANSFER_FEE_CONOCIDO_HIST", "N_VALORACIONES_365D",
    "SUST_LESION_365D", "SUST_LESION_180D",
]


def leer_catalogo(nombre):
    with (CATALOGOS / nombre).open(encoding="utf-8-sig", newline="") as archivo:
        return list(csv.DictReader(archivo))


def esquema_obt():
    base = [fila["columna"] for fila in leer_catalogo("05_catalogo_columnas.csv")]
    insumos = {fila["columna"]: fila["entrada_07"] for fila in leer_catalogo("05_insumos_ml.csv")}
    textos = set(CAT) | {columna for columna in base if columna.startswith(("FECHA_", "ESTADO_"))}
    textos.update(("VALUATION_DATE", "DATE_OF_BIRTH", "FUT_FECHA"))
    return base, insumos, dict.fromkeys(textos, pd.StringDtype(storage="python"))


def etapas_obt(ruta, *, tamano=25_000):
    base, insumos, tipos = esquema_obt()
    if pd.read_csv(ruta, nrows=0).columns.tolist() != [*base, *insumos]:
        raise ValueError("El CSV no coincide con el catálogo de la OBT ampliada")
    anterior = None
    with pd.read_csv(ruta, dtype=tipos, chunksize=tamano, low_memory=False) as lector:
        for bloque in lector:
            if bloque.empty:
                continue
            original = bloque[base]
            claves = pd.MultiIndex.from_frame(original[KEY])
            if original[KEY].isna().any().any() or claves.has_duplicates or not claves.is_monotonic_increasing:
                raise ValueError("La OBT debe tener claves jugador-fecha únicas, completas y ordenadas")
            if anterior is not None and claves[0] <= anterior:
                raise ValueError("Las claves jugador-fecha se repiten o se desordenan entre bloques")
            anterior = claves[-1]
            altura, edad = mascaras(original)
            excluir = altura | edad
            limpia = original.loc[~excluir]
            excluidas = original.loc[excluir, KEY + ["HEIGHT_IN_CM", "EDAD"]].assign(
                altura_invalida=altura.loc[excluir], edad_fuera_rango=edad.loc[excluir],
            )
            historia = bloque.loc[limpia.index, list(insumos)].rename(columns=insumos)
            derivadas, catalogo = derivar(limpia, historia)
            features = pd.concat([limpia, derivadas], axis=1)
            yield original, limpia, excluidas, features, catalogo


def seleccionar_dataset(features, tipos):
    seleccion = features[COLUMNAS_DATASET]
    if seleccion[NUMERICAS_COMPLETAS + YA_LISTAS].isna().any().any():
        raise ValueError("Faltan valores en columnas obligatorias del dataset de modelo")
    # Stage 08 read the CSV written by stage 07 with pandas' default float parser.
    # Keep that boundary in memory so the intermediate features file is optional.
    buffer = StringIO()
    seleccion.to_csv(buffer, index=False)
    buffer.seek(0)
    return pd.read_csv(buffer, dtype={**tipos, **dict.fromkeys(CONTEOS_DECIMALES, float)}, low_memory=False)


def preparar_obt(ruta, salida, *, intermedios=False):
    _, _, tipos = esquema_obt()
    archivos = {
        "excluidas": salida / "06_filas_excluidas.csv",
        "modelo": salida / "08_dataset_modelo.csv",
    }
    if intermedios:
        archivos.update(depurada=salida / "06_dataset_depurado.csv", features=salida / "07_dataset_features.csv")
    totales = {"filas_obt": 0, "filas_excluidas": 0, "filas_modelo": 0}
    encabezados = set()
    nulos = pd.Series(dtype="int64")
    for original, limpia, excluidas, features, catalogo in etapas_obt(ruta):
        totales["filas_obt"] += len(original)
        totales["filas_excluidas"] += len(excluidas)
        totales["filas_modelo"] += len(limpia)
        nulos = nulos.add(limpia.isna().sum(), fill_value=0)
        etapas = dict(excluidas=excluidas, modelo=seleccionar_dataset(features, tipos), depurada=limpia, features=features)
        for etapa, destino in archivos.items():
            etapas[etapa].to_csv(destino, mode="a", header=etapa not in encabezados, index=False)
            encabezados.add(etapa)
    if not totales["filas_modelo"]:
        raise ValueError("La OBT no contiene valoraciones elegibles después de depurar")
    if totales["filas_modelo"] + totales["filas_excluidas"] != totales["filas_obt"]:
        raise ValueError("La depuración no concilia con el tamaño de la OBT")
    pd.DataFrame([totales]).to_csv(salida / "06_depuracion_resumen.csv", index=False)
    cobertura = nulos.astype(int).rename_axis("columna").reset_index(name="nulos")
    cobertura["nulos_pct"] = cobertura.nulos / totales["filas_modelo"] * 100
    cobertura.to_csv(salida / "06_nulos_depurado.csv", index=False)
    catalogo.to_csv(salida / "07_diccionario_derivadas.csv", index=False)
    return totales


def perfilar_desarrollo(dataset, split, salida):
    columnas = list(dict.fromkeys([*PRINCIPALES, "VALUATION_DATE", "MARKET_VALUE_IN_EUR", OBJETIVO]))
    datos = pd.read_csv(dataset, usecols=columnas, dtype=dict.fromkeys(CATEGORICAS, str), low_memory=False)
    train = datos.loc[split.split.eq("train")]
    if train.empty:
        raise ValueError("El corte no deja valoraciones etiquetadas para el desarrollo")
    numericas = [columna for columna in PRINCIPALES if columna not in CATEGORICAS]
    perfil = train[numericas].describe(percentiles=[0.05, 0.5, 0.95]).T
    perfil["nulos_pct"] = 100 * train[numericas].isna().mean()
    perfil.to_csv(salida / "06_perfil_desarrollo.csv", index_label="variable")
    segmentos = {
        "anio": train.VALUATION_DATE.str[:4],
        "edad": pd.cut(train.EDAD, [15, 18, 21, 24, 27, 30, 33, 36, float("inf")], right=False),
        "liga": train.COMPETITION_ID,
    }
    grupos = []
    for nombre, valores in segmentos.items():
        grupo = train.groupby(valores.astype("string").rename("grupo"), dropna=False)[OBJETIVO].agg(
            filas="size", positivos="sum", prevalencia="mean",
        )
        grupos.append(grupo.reset_index().assign(variable=nombre))
    pd.concat(grupos, ignore_index=True).to_csv(salida / "06_segmentos_desarrollo.csv", index=False)
