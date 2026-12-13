"""Compare the extended OBT and its Gold-free projections against PSet 3 CSVs."""

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


KEY = ["PLAYER_ID", "VALUATION_DATE"]
CATALOG = Path(__file__).parent


def read_catalog(name):
    with (CATALOG / name).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def compare_chunk(actual, reference, text_columns, report):
    if actual.columns.tolist() != reference.columns.tolist() or len(actual) != len(reference):
        raise ValueError("The stage differs from the reference schema or row count")
    actual = actual.reset_index(drop=True)
    reference = reference.reset_index(drop=True)
    if not actual[KEY].equals(reference[KEY]):
        raise ValueError(f"Player/date keys differ at stage row {report['rows'] + 1}")
    if actual.empty:
        return
    first, last = tuple(actual[KEY].iloc[0]), tuple(actual[KEY].iloc[-1])
    if actual.duplicated(KEY).any() or not pd.MultiIndex.from_frame(actual[KEY]).is_monotonic_increasing:
        raise ValueError(f"Duplicate or unsorted key near {first}")
    if report["last_key"] is not None and first <= report["last_key"]:
        raise ValueError(f"Duplicate or unsorted key across chunks: {first}")
    report["last_key"] = last
    report["rows"] += len(actual)
    report["columns"] = len(actual.columns)
    changed = np.zeros(len(actual), dtype=bool)
    for name in actual.columns:
        left, right = actual[name], reference[name]
        if name in text_columns:
            equal = (left.eq(right) | (left.isna() & right.isna())).to_numpy(dtype=bool, na_value=False)
        else:
            a, b = left.to_numpy(dtype=float, na_value=np.nan), right.to_numpy(dtype=float, na_value=np.nan)
            equal = np.isclose(a, b, rtol=1e-12, atol=1e-12, equal_nan=True)
            if name == "VOLATILIDAD_4_RET":
                known = np.isfinite(a) & np.isfinite(b)
                if known.any():
                    error = float(np.max(np.abs(a[known] - b[known])))
                    report["max_volatility_error"] = max(report.get("max_volatility_error", 0), error)
        if not equal.all():
            mismatch = ~equal
            changed |= mismatch
            report["differences"][name] = report["differences"].get(name, 0) + int(mismatch.sum())
            if name not in report["examples"]:
                i = int(np.flatnonzero(mismatch)[0])
                report["examples"][name] = [str(actual["PLAYER_ID"].iat[i]), str(actual["VALUATION_DATE"].iat[i]),
                                            str(left.iat[i]), str(right.iat[i])]
    report["rows_with_differences"] += int(changed.sum())


def validate(actual, pset):
    sys.path.insert(0, str(pset.resolve()))
    from src.depuracion import mascaras
    from src.ingenieria import CAT, derivar
    from src.seleccion import COLUMNAS_DATASET, G2_OPCIONALES, PRINCIPALES

    base_columns = [row["columna"] for row in read_catalog("05_catalogo_columnas.csv")]
    support = {row["columna"]: row["entrada_07"] for row in read_catalog("05_insumos_ml.csv")}
    expected = [*base_columns, *support]
    header = pd.read_csv(actual, nrows=0).columns.tolist()
    if header != expected or (len(base_columns), len(support)) != (135, 40):
        raise ValueError("Unexpected extended OBT schema")

    manifest_path = pset / "docs" / "08_decisiones_columnas.csv"
    if not manifest_path.is_file():
        manifest_path = pset / "outputs" / "csvs" / "08_diccionario_seleccion.csv"
    manifest = pd.read_csv(manifest_path, keep_default_na=False)
    if (set(manifest.loc[manifest.rol_08.eq("principal"), "feature"]) != set(PRINCIPALES)
        or set(manifest.loc[manifest.rol_08.eq("opcional"), "feature"]) != set(G2_OPCIONALES)
        or set(manifest.loc[manifest.en_dataset, "feature"]) != set(COLUMNAS_DATASET)):
        raise ValueError("Frozen model selection differs from the manifest")

    filenames = {
        "05": "05_dataset_base.csv", "06": "06_dataset_depurado.csv",
        "07": "07_dataset_features.csv", "08": "08_dataset_modelo.csv",
    }
    text_columns = set(CAT) | {
        name for name in base_columns
        if name.startswith(("FECHA_", "ESTADO_")) or name in ("VALUATION_DATE", "DATE_OF_BIRTH", "FUT_FECHA")
    }
    dtypes = dict.fromkeys(text_columns, pd.StringDtype(storage="python"))
    reports = {stage: {"rows": 0, "columns": 0, "rows_with_differences": 0, "differences": {},
                       "examples": {}, "last_key": None} for stage in filenames}
    references = {stage: pd.read_csv(pset / "data" / "processed" / name, dtype=dtypes, iterator=True)
                  for stage, name in filenames.items()}
    try:
        for chunk in pd.read_csv(actual, dtype=dtypes, chunksize=25_000, low_memory=False):
            original = chunk[base_columns]
            compare_chunk(original, references["05"].get_chunk(len(original)), text_columns, reports["05"])
            height, age = mascaras(original)
            keep = ~(height | age)
            clean = original.loc[keep]
            if clean.empty:
                continue
            compare_chunk(clean, references["06"].get_chunk(len(clean)), text_columns, reports["06"])
            history = chunk.loc[keep, list(support)].rename(columns=support)
            derived, _ = derivar(clean, history)
            stage07 = pd.concat([clean, derived], axis=1)
            if len(derived.columns) != 108 or set(stage07) != set(manifest.feature):
                raise ValueError("Stage 07 differs from the frozen manifest")
            compare_chunk(stage07, references["07"].get_chunk(len(clean)), text_columns, reports["07"])
            stage08 = stage07[COLUMNAS_DATASET]
            compare_chunk(stage08, references["08"].get_chunk(len(clean)), text_columns, reports["08"])
        for stage, reader in references.items():
            if not next(reader, pd.DataFrame()).empty:
                raise ValueError(f"Reference stage {stage} has unmatched observations")
            reports[stage].pop("last_key")
    finally:
        for reader in references.values():
            reader.close()
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("actual", type=Path)
    parser.add_argument("pset3", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = validate(args.actual, args.pset3)
    report = json.dumps(result, ensure_ascii=False, indent=2)
    args.report.write_text(report + "\n", encoding="utf-8")
    print(report)
    if any(stage["rows_with_differences"] for stage in result.values()):
        raise SystemExit(1)
