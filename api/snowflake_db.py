import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

DDL_PREDICCIONES = Path(__file__).resolve().parents[1] / "sql" / "predicciones.sql"
FILAS_POR_INSERT = 200
INSERT = """INSERT INTO PREDICCIONES
(ID_PREDICCION, ID_LOTE, FECHA_UTC, ENTRADAS, SALIDA, NOMBRE_MODELO,
 VERSION_MODELO, RUN_ID, RESPALDO, LATENCIA_MS)
SELECT f.value[0]::VARCHAR, f.value[1]::VARCHAR, TO_TIMESTAMP_TZ(f.value[2]::VARCHAR),
       PARSE_JSON(f.value[3]::VARCHAR), PARSE_JSON(f.value[4]::VARCHAR), f.value[5]::VARCHAR,
       NULLIF(f.value[6], PARSE_JSON('null'))::NUMBER,
       NULLIF(f.value[7], PARSE_JSON('null'))::VARCHAR, f.value[8]::BOOLEAN, f.value[9]::FLOAT
FROM TABLE(FLATTEN(INPUT => PARSE_JSON(%s))) f"""


def guardar(filas, resultados):
    datos = [(r.id_prediccion, r.id_lote, r.timestamp_utc, j.model_dump_json(exclude_unset=True),
              r.model_dump_json(), r.nombre_modelo,
              r.version_modelo, r.run_id, r.respaldo, r.latencia_ms)
             for j, r in zip(filas, resultados, strict=True)]
    backend = os.getenv("AUDIT_BACKEND", "sqlite")
    if backend == "sqlite":
        with closing(sqlite3.connect(os.getenv("SQLITE_PATH", "demo.db"))) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS PREDICCIONES
                (id_prediccion TEXT PRIMARY KEY, id_lote, fecha_utc, entradas, salida,
                 nombre_modelo, version_modelo, run_id, respaldo, latencia_ms)""")
            db.executemany("INSERT INTO PREDICCIONES VALUES (?,?,?,?,?,?,?,?,?,?)", datos)
        return
    if backend != "snowflake":
        raise ValueError("AUDIT_BACKEND debe ser sqlite o snowflake")
    import snowflake.connector
    from snowflake.connector.errors import ProgrammingError

    config = {k.lower(): os.environ["SNOWFLAKE_" + k] for k in
              ("ACCOUNT", "USER", "PASSWORD", "WAREHOUSE", "DATABASE", "SCHEMA")}
    if os.getenv("SNOWFLAKE_ROLE"):
        config["role"] = os.environ["SNOWFLAKE_ROLE"]
    with snowflake.connector.connect(**config, autocommit=False, login_timeout=10) as db:
        with db.cursor() as cursor:
            for inicio in range(0, len(datos), FILAS_POR_INSERT):
                bloque = (json.dumps(datos[inicio:inicio + FILAS_POR_INSERT], ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False),)
                try:
                    cursor.execute(INSERT, bloque)
                except ProgrammingError as exc:
                    if inicio != 0 or exc.errno != 2003:
                        raise
                    # DDL commits implicitly, so run it before any successful insert.
                    db.rollback()
                    cursor.execute(DDL_PREDICCIONES.read_text(encoding="utf-8"))
                    cursor.execute(INSERT, bloque)
