"""Load the replay inputs and run one simulated quarter through the API."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
from queue import SimpleQueue
import re
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import snowflake.connector
from snowflake.connector.errors import ProgrammingError

SCHEMA = "SIMULACION"
BATCH = 800
SOLICITUDES_SIMULTANEAS = 4
DDL = (
    "LOTES (CAMPANA VARCHAR, ESCENARIO VARCHAR, LOTE VARCHAR, INICIO DATE, CIERRE DATE, SNAPSHOT VARCHAR, INTERVENCION VARIANT)",
    "ENTRADAS (CAMPANA VARCHAR, ESCENARIO VARCHAR, LOTE VARCHAR, PLAYER_ID NUMBER, VALUATION_DATE DATE, FICHA VARIANT)",
    "ETIQUETAS (CAMPANA VARCHAR, ESCENARIO VARCHAR, PLAYER_ID NUMBER, VALUATION_DATE DATE, FECHA_MADUREZ DATE, TARGET NUMBER, FUTURO FLOAT)",
    "RECHAZOS (CAMPANA VARCHAR, ESCENARIO VARCHAR, LOTE VARCHAR, PLAYER_ID NUMBER, VALUATION_DATE DATE, CAMPOS ARRAY)",
)
DDL_HTTP = f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.SOLICITUDES_HTTP (
    CAMPANA VARCHAR, ESCENARIO VARCHAR, LOTE VARCHAR, VERSION_MODELO NUMBER, RUN_ID VARCHAR,
    REGISTRADA_EN TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP(), ESTADO_HTTP NUMBER, DURACION_MS FLOAT, FICHAS NUMBER
)"""
REGLA_HEURISTICA = """E.FICHA:EDAD::FLOAT > 30 OR COALESCE(E.FICHA:MINUTOS_180D_ANTERIORES::FLOAT > 0
    AND 3*E.FICHA:MINUTOS_180D::FLOAT < 2*E.FICHA:MINUTOS_180D_ANTERIORES::FLOAT, FALSE)"""


def settings(path):
    if path is not None:
        from dotenv import dotenv_values

        return dotenv_values(path)
    return {key.removeprefix("ENV_"): value for key, value in os.environ.items() if key.startswith("ENV_SNOWFLAKE_")}


def connect(config):
    keys = ("ACCOUNT", "USER", "PASSWORD", "ROLE", "WAREHOUSE", "DATABASE")
    return snowflake.connector.connect(
        **{k.lower(): config[f"SNOWFLAKE_{k}"] for k in keys}, login_timeout=15, network_timeout=90,
        enable_server_session_keep_alive_auto_detection=False,
    )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archivo(root, lote, field):
    path = root / lote[field]
    if digest(path) != lote[f"{field}_sha256"]:
        raise ValueError(f"Checksum mismatch for {field} of {lote['lote']}")
    return path


def registros(path, campana):
    m = json.loads(path.read_text())
    cambio = m.get("intervention")
    base = {"campana": campana, "escenario": m["escenario"]}
    keys = set()
    for periodo in m["lotes"]:
        lote = periodo["lote"]
        if (cambio or {}).get("period", lote) != lote:
            continue
        yield {**base, "tipo": "lote", "lote": lote, "inicio": periodo["inicio"], "cierre": periodo["cierre"],
               "snapshot": m["dataset_sha256"], "intervencion": cambio}
        with archivo(path.parent, periodo, "entradas").open() as source:
            for line in source:
                row = json.loads(line)
                key = row["PLAYER_ID"], row["VALUATION_DATE"]
                if (key in keys or set(row) != set(m["request_columns"])
                        or not periodo["inicio"] <= key[1] <= periodo["cierre"]):
                    raise ValueError(f"Invalid input for {lote}")
                keys.add(key)
                yield {**base, "tipo": "entrada", "lote": lote, "ficha": row}
    for periodo in m["lotes"]:
        with archivo(path.parent, periodo, "resultados").open(newline="") as source:
            for row in csv.DictReader(source):
                key = int(row["PLAYER_ID"]), row["VALUATION_DATE"]
                if key in keys:
                    target = row["TARGET_CAIDA30_12M"]
                    yield {**base, "tipo": "etiqueta", "player": key[0], "fecha": key[1],
                           "madurez": row["FECHA_MADUREZ"], "target": int(float(target)) if target else None,
                           "futuro": float(row["FUT_VALOR_EUR"]) if target else None}


def cargar(db, paths, etiqueta=""):
    campana = hashlib.sha256(("".join(digest(p) for p in paths) + etiqueta).encode()).hexdigest()[:20]
    with db.cursor() as c:
        c.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        for ddl in DDL:
            c.execute(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{ddl}")
        c.execute(f"SELECT COUNT(*) FROM {SCHEMA}.LOTES WHERE CAMPANA=%s", (campana,))
        if c.fetchone()[0]:
            return campana
        c.execute(f"USE SCHEMA {SCHEMA}")
        c.execute("CREATE TEMP TABLE CARGA_REPLAY (DATO VARIANT)")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "campana.json.gz"
            with gzip.open(path, "wt", encoding="utf-8") as stream:
                for manifest in paths:
                    for row in registros(manifest, campana):
                        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            c.execute(f"PUT '{path.as_uri()}' @%CARGA_REPLAY AUTO_COMPRESS=FALSE")
            c.execute("COPY INTO CARGA_REPLAY FROM @%CARGA_REPLAY FILE_FORMAT=(TYPE=JSON)")
        c.execute("BEGIN")
        for tabla, tipo, campos in (
            ("ENTRADAS", "entrada", "DATO:lote::VARCHAR, DATO:ficha:PLAYER_ID::NUMBER, DATO:ficha:VALUATION_DATE::DATE, DATO:ficha"),
            ("ETIQUETAS", "etiqueta", "DATO:player::NUMBER, DATO:fecha::DATE, DATO:madurez::DATE, "
             "NULLIF(DATO:target,PARSE_JSON('null'))::NUMBER, NULLIF(DATO:futuro,PARSE_JSON('null'))::FLOAT"),
            ("LOTES", "lote", "DATO:lote::VARCHAR, DATO:inicio::DATE, DATO:cierre::DATE, DATO:snapshot::VARCHAR, DATO:intervencion"),
        ):
            c.execute(f"""INSERT INTO {tabla}
                SELECT DATO:campana::VARCHAR, DATO:escenario::VARCHAR, {campos}
                FROM CARGA_REPLAY WHERE DATO:tipo::VARCHAR=%s""", (tipo,))
        c.execute("COMMIT")
    return campana


def api(url, fichas=None, telemetria=None):
    data = None if fichas is None else json.dumps(fichas, ensure_ascii=False, allow_nan=False).encode()
    inicio = perf_counter()
    estado = None
    try:
        with urlopen(Request(url, data, {"Content-Type": "application/json"}), timeout=120) as response:
            estado = response.status
            return json.load(response)
    except HTTPError as exc:
        estado = exc.code
        if exc.code != 422 or fichas is None:
            raise RuntimeError(f"API returned HTTP {exc.code}") from None
        rechazadas = {}
        for error in json.load(exc)["detail"]:
            origen, fila, campo = error["loc"]
            if origen != "body" or error["msg"] != "Categoria desconocida" or not 0 <= fila < len(fichas):
                raise ValueError("Unexpected input rejection") from None
            rechazadas.setdefault(fila, []).append(campo)
        if not rechazadas:
            raise ValueError("Missing rejected row indices")
        return rechazadas
    finally:
        if telemetria is not None:
            telemetria.put((estado, (perf_counter() - inicio) * 1000, len(fichas)))


def inferir(url, fichas, version, run_id, telemetria):
    if not fichas:
        return []
    resultado = api(f"{url}/predecir/lote", fichas, telemetria)
    if isinstance(resultado, dict):
        errores = [(fichas[i]["PLAYER_ID"], fichas[i]["VALUATION_DATE"], sorted(set(campos)))
                   for i, campos in resultado.items()]
        validas = [f for i, f in enumerate(fichas) if i not in resultado]
        return errores + inferir(url, validas, version, run_id, telemetria)
    for ficha, pred in zip(fichas, resultado, strict=True):
        if (pred["respaldo"] or pred["version_modelo"] != version or pred["run_id"] != run_id
                or any(ficha[k] != pred[k] for k in ("PLAYER_ID", "VALUATION_DATE", "obt_snapshot"))):
            raise RuntimeError("API prediction differs from the pinned replay contract")
    return []


def tabla_predicciones(config):
    db = config.get("SNOWFLAKE_DATABASE_PREDICTIONS") or config["SNOWFLAKE_DATABASE"]
    schema = config.get("SNOWFLAKE_SCHEMA_PREDICTIONS") or config.get("SNOWFLAKE_SCHEMA") or "PUBLIC"
    if not all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9$]*", v) for v in (db, schema)):
        raise ValueError("Invalid prediction table identifier")
    return f"{db}.{schema}.PREDICCIONES"


def existentes(c, tabla, key, marca, fechas, version=None, run_id=None):
    try:
        c.execute(f"""SELECT SALIDA:PLAYER_ID::NUMBER, SALIDA:VALUATION_DATE::DATE,
                            VERSION_MODELO, RUN_ID, RESPALDO FROM {tabla}
            WHERE SALIDA:obt_snapshot::VARCHAR=%s AND SALIDA:VALUATION_DATE::DATE BETWEEN %s AND %s""",
                  (marca, *fechas))
        filas = c.fetchall()
    except ProgrammingError as exc:
        if exc.errno != 2003:
            raise
        filas = []
    puntuadas = set()
    modelos = set()
    for player, day, v, run, fallback in filas:
        row = player, day.isoformat()
        if fallback or row in puntuadas:
            raise ValueError("Incompatible or duplicate replay prediction")
        puntuadas.add(row)
        modelos.add((v, run))
    if len(modelos) > 1 or (version is not None and modelos and modelos != {(version, run_id)}):
        raise ValueError("Replay batch has inconsistent model provenance")
    c.execute(f"""SELECT PLAYER_ID, VALUATION_DATE FROM {SCHEMA}.RECHAZOS
                 WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s""", key)
    rechazadas = {(p, d.isoformat()) for p, d in c.fetchall()}
    if puntuadas & rechazadas:
        raise ValueError("Replay has overlapping predictions and rejections")
    return puntuadas, rechazadas


def metricas(c, tabla, key, marca, cierre, version=None, run_id=None):
    filtro_modelo = "AND P.VERSION_MODELO=%s AND P.RUN_ID=%s" if version is not None else ""
    parametros = (marca, *key[:2], cierre)
    if version is not None:
        parametros += (version, run_id)
    c.execute(f"""WITH cohorte AS (
        SELECT E.LOTE, Y.TARGET, P.SALIDA:probabilidad::FLOAT AS PROB,
               P.SALIDA:revision_prioritaria::BOOLEAN AS REVISION,
               {REGLA_HEURISTICA} AS HEURISTICA,
               IFF(Y.TARGET=1,GREATEST(E.FICHA:MARKET_VALUE_IN_EUR::FLOAT-Y.FUTURO,0),0) AS PERDIDA
        FROM {SCHEMA}.ETIQUETAS Y
        JOIN {SCHEMA}.ENTRADAS E USING (CAMPANA, ESCENARIO, PLAYER_ID, VALUATION_DATE)
        JOIN {tabla} P ON P.SALIDA:obt_snapshot::VARCHAR=%s
             AND P.SALIDA:PLAYER_ID::NUMBER=Y.PLAYER_ID AND P.SALIDA:VALUATION_DATE::DATE=Y.VALUATION_DATE
        WHERE Y.CAMPANA=%s AND Y.ESCENARIO=%s AND Y.FECHA_MADUREZ<=%s AND Y.TARGET IS NOT NULL
              AND NOT P.RESPALDO {filtro_modelo}
    ), orden AS (
        SELECT *, RANK() OVER (PARTITION BY LOTE ORDER BY PROB) AS RANGO,
                  COUNT(*) OVER (PARTITION BY LOTE, PROB) AS EMPATES FROM cohorte
    ), resumen AS (
        SELECT LOTE, COUNT(*) AS N, SUM(TARGET) AS POSITIVOS, SUM(IFF(TARGET=1,RANGO+(EMPATES-1)/2.0,0)) AS RANGOS,
               AVG(POWER(TARGET-PROB,2)) AS BRIER, COUNT_IF(REVISION) AS REVISIONES,
               COUNT_IF(HEURISTICA) AS REVISIONES_HEURISTICA, SUM(IFF(REVISION,0,PERDIDA)) AS PERDIDA_MODELO,
               SUM(IFF(HEURISTICA,0,PERDIDA)) AS PERDIDA_HEURISTICA
        FROM orden GROUP BY LOTE
    )
    SELECT LOTE, N, POSITIVOS, (RANGOS-POSITIVOS*(POSITIVOS+1)/2.0)/NULLIF(POSITIVOS*(N-POSITIVOS),0) AS ROC_AUC,
           BRIER, REVISIONES, REVISIONES_HEURISTICA, PERDIDA_MODELO, PERDIDA_HEURISTICA,
           1-PERDIDA_MODELO/NULLIF(PERDIDA_HEURISTICA,0) AS REDUCCION_NO_ALERTADA
    FROM resumen ORDER BY LOTE""", parametros)
    names = [col.name.lower() for col in c.description]
    return [dict(zip(names, row, strict=True)) for row in c.fetchall()]


def lote(db, config, args):
    key = (args.campana, args.escenario, args.lote)
    with db.cursor() as c:
        c.execute(f"""SELECT INICIO, CIERRE, SNAPSHOT, TO_JSON(INTERVENCION) FROM {SCHEMA}.LOTES
                     WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s""", key)
        datos = c.fetchone()
        if datos is None:
            raise ValueError("Unknown replay batch")
        inicio, cierre, snapshot, cambio = datos
        marca = f"pset3:{snapshot}:{args.campana}:{args.escenario}"
        tabla = tabla_predicciones(config)
        modelo = api(f"{args.api}/modelo")
        if modelo["respaldo"] or modelo["version"] != args.version or modelo["run_id"] != args.run_id:
            raise ValueError("Unexpected active model")
        c.execute(f"""SELECT LOTE, INICIO, CIERRE FROM {SCHEMA}.LOTES WHERE CAMPANA=%s AND ESCENARIO=%s
                     AND LOTE<%s ORDER BY LOTE DESC LIMIT 1""", key)
        anterior = c.fetchone()
        if anterior:
            prev = (*key[:2], anterior[0])
            prev_ok, prev_no = existentes(c, tabla, prev, marca, anterior[1:])
            c.execute(f"SELECT COUNT(*) FROM {SCHEMA}.ENTRADAS WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s", prev)
            if len(prev_ok | prev_no) != c.fetchone()[0]:
                raise ValueError("Complete the preceding quarter first")
        c.execute(f"""SELECT TO_JSON(FICHA) FROM {SCHEMA}.ENTRADAS WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s
                     ORDER BY VALUATION_DATE, PLAYER_ID""", key)
        rows = [json.loads(ficha) for ficha, in c.fetchall()]
        if not rows:
            raise ValueError("Empty replay batch")
        puntuadas, rechazadas = existentes(c, tabla, key, marca, (inicio, cierre), args.version, args.run_id)
        ya_atendidas = puntuadas | rechazadas
        pendientes = [{**row, "obt_snapshot": marca} for row in rows
                      if (row["PLAYER_ID"], row["VALUATION_DATE"]) not in ya_atendidas]
        bloques = (pendientes[i:i+BATCH] for i in range(0, len(pendientes), BATCH))
        if pendientes:
            c.execute(DDL_HTTP)
        telemetria = SimpleQueue()
        try:
            with ThreadPoolExecutor(max_workers=SOLICITUDES_SIMULTANEAS) as pool:
                subtareas = pool.map(lambda fichas: inferir(args.api, fichas, args.version, args.run_id, telemetria), bloques)
                for errores in subtareas:
                    if errores:
                        c.execute(f"""INSERT INTO {SCHEMA}.RECHAZOS
                            SELECT %s, %s, %s, f.value[0]::NUMBER, f.value[1]::DATE, f.value[2]::ARRAY
                            FROM TABLE(FLATTEN(INPUT => PARSE_JSON(%s))) f""", (*key, json.dumps(errores)))
        finally:
            intentos = []
            while not telemetria.empty():
                intentos.append((*key, args.version, args.run_id, *telemetria.get_nowait()))
            if intentos:
                c.executemany(f"""INSERT INTO {SCHEMA}.SOLICITUDES_HTTP
                    (CAMPANA, ESCENARIO, LOTE, VERSION_MODELO, RUN_ID, ESTADO_HTTP, DURACION_MS, FICHAS)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", intentos)
        ok, no = existentes(c, tabla, key, marca, (inicio, cierre), args.version, args.run_id)
        if ok | no != {(r["PLAYER_ID"], r["VALUATION_DATE"]) for r in rows}:
            raise ValueError("Replay batch is incomplete")
        return {"campana": args.campana, "escenario": args.escenario, "lote": args.lote,
                "fecha_simulada": str(cierre), "version": args.version, "run_id": args.run_id,
                "solicitudes": len(rows), "predicciones": len(ok), "rechazos": len(no),
                "nuevas_predicciones": len(ok - puntuadas), "intervencion": json.loads(cambio),
                "desempeno_por_cohorte": metricas(c, tabla, key, marca, cierre)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    commands = parser.add_subparsers(dest="comando", required=True)
    carga = commands.add_parser("cargar")
    carga.add_argument("manifest", type=Path, nargs="+")
    carga.add_argument("--etiqueta", default="")
    pred = commands.add_parser("lote")
    for name in ("campana", "lote", "escenario", "run-id", "api"):
        pred.add_argument(f"--{name}", required=True)
    pred.add_argument("--version", required=True, type=int)
    pred.add_argument("--out", default="resumen.json", type=Path)
    args = parser.parse_args()
    config = settings(args.env_file)
    with connect(config) as db:
        if args.comando == "cargar":
            print(cargar(db, args.manifest, args.etiqueta))
        else:
            summary = json.dumps(lote(db, config, args), default=float, allow_nan=False, indent=2)
            args.out.write_text(summary + "\n")
            print(summary)


if __name__ == "__main__":
    main()
