"""Compare two key-sorted OBT exports without loading them into memory."""

import argparse
import csv
import json
import math
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path


def keyed_rows(reader, path):
    previous = None
    for row in reader:
        identity = int(row[0]), row[1]
        if previous is not None and identity <= previous:
            raise ValueError(f"{path}: duplicate or unsorted key {identity}")
        previous = identity
        yield identity, row


def equal(column, actual, reference):
    if actual == reference:
        return True
    if not actual or not reference:
        return False
    if column in {
        "COMPETITION_ID", "FOOT", "POSITION", "SUB_POSITION", "COUNTRY_OF_CITIZENSHIP", "COUNTRY_OF_BIRTH",
        "PAIS_COMPETICION", "TIPO_COMPETICION", "SUBTIPO_COMPETICION", "CONFEDERACION",
        "ESTADO_ETIQUETA", "ESTADO_VENTANA",
    } or column.startswith("FECHA") or column.endswith("_DATE"):
        return False
    if column == "EDAD" or column.endswith(("_MEDIO_EUR", "_MEDIANO_EUR")):
        return math.isclose(float(actual), float(reference), rel_tol=1e-12, abs_tol=1e-12)
    try:
        return Decimal(actual) == Decimal(reference)
    except InvalidOperation:
        return False


def compare(actual_path, reference_path):
    with actual_path.open(encoding="utf-8-sig", newline="") as actual_file, reference_path.open(
        encoding="utf-8-sig", newline=""
    ) as reference_file:
        actual_reader = csv.reader(actual_file)
        reference_reader = csv.reader(reference_file)
        columns = next(actual_reader)
        if columns != next(reference_reader):
            raise ValueError(f"Column order differs between {actual_path} and {reference_path}")
        actual_rows = keyed_rows(actual_reader, actual_path)
        reference_rows = keyed_rows(reference_reader, reference_path)
        actual, reference = next(actual_rows, None), next(reference_rows, None)
        common = actual_only = reference_only = rows_with_differences = 0
        differences = Counter()
        examples = {}
        while actual is not None or reference is not None:
            if reference is None or (actual is not None and actual[0] < reference[0]):
                actual_only += 1
                actual = next(actual_rows, None)
            elif actual is None or reference[0] < actual[0]:
                reference_only += 1
                reference = next(reference_rows, None)
            else:
                common += 1
                row_differs = False
                for column, value, expected in zip(columns, actual[1], reference[1], strict=True):
                    if not equal(column, value, expected):
                        row_differs = True
                        differences[column] += 1
                        sample = examples.setdefault(column, [])
                        if len(sample) < 3:
                            sample.append((actual[0], value, expected))
                rows_with_differences += row_differs
                actual, reference = next(actual_rows, None), next(reference_rows, None)
    return {
        "columns": len(columns), "common_keys": common, "actual_only": actual_only,
        "reference_only": reference_only, "rows_with_differences": rows_with_differences,
        "differences_by_column": dict(differences), "examples": examples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("actual", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    result = compare(args.actual, args.reference)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(result[key] for key in ("actual_only", "reference_only", "rows_with_differences")):
        raise SystemExit(1)
