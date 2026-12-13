"""Persist the lifecycle of each retraining request."""

from hashlib import sha256
import json

TABLA = 'SIMULACION.EVENTOS_REENTRENAMIENTO'


def identificador(*parts):
    return sha256(json.dumps(parts, separators=(',', ':')).encode()).hexdigest()[:24]


def preparar(c):
    c.execute(f"""CREATE TABLE IF NOT EXISTS {TABLA} (
        SOLICITUD VARCHAR NOT NULL, EVENTO VARCHAR NOT NULL,
        FECHA_UTC TIMESTAMP_NTZ NOT NULL, DETALLE VARIANT NOT NULL
    )""")


def registrar(c, solicitud, evento, detalle):
    c.execute(f"""MERGE INTO {TABLA} e USING
        (SELECT %s AS SOLICITUD, %s AS EVENTO, PARSE_JSON(%s) AS DETALLE) s
        ON e.SOLICITUD=s.SOLICITUD AND e.EVENTO=s.EVENTO
        WHEN NOT MATCHED THEN INSERT (SOLICITUD,EVENTO,FECHA_UTC,DETALLE)
        VALUES(s.SOLICITUD,s.EVENTO,CONVERT_TIMEZONE('UTC',CURRENT_TIMESTAMP())::TIMESTAMP_NTZ,s.DETALLE)""",
        (solicitud, evento, json.dumps(detalle, ensure_ascii=False, default=str, allow_nan=False)))
    return int(c.fetchone()[0]) > 0


def leer(c, solicitud, evento):
    c.execute(f"SELECT TO_JSON(DETALLE) FROM {TABLA} WHERE SOLICITUD=%s AND EVENTO=%s", (solicitud, evento))
    row = c.fetchone()
    return json.loads(row[0]) if row else None


def trimestre(lote):
    anio, q = lote.split('Q')
    return int(anio)*4 + int(q)


def solicitud_desempeno(resultado, ejecucion):
    filas = [fila for fila in resultado['cohortes'] if fila['estado'] in ('evaluable', 'insuficiente')]
    if not (resultado['completo'] and resultado['estado_lote'] == 'SUCCESS' and len(filas) >= 2):
        return None
    a, b = filas[-2:]
    limite = resultado['referencia']['desempeno']['limite_auc']

    def baja(fila):
        return fila['estado'] == 'evaluable' and fila['roc_auc'] < limite

    if not (baja(a) and baja(b) and trimestre(b['lote']) - trimestre(a['lote']) == 1):
        return None
    if len(filas) >= 3 and baja(filas[-3]) and trimestre(a['lote']) - trimestre(filas[-3]['lote']) == 1:
        return None
    if not any(x['codigo'] == 'AUC_BAJO' and x['ventana'] == b['lote'] for x in resultado['alertas']):
        return None
    return {
        **{k: resultado[k] for k in ('campana', 'escenario', 'lote', 'corte', 'version', 'run_id')},
        'motivo': 'desempeno', 'reserva': b['lote'], 'ejecucion_origen': ejecucion,
        'origen': 'company.team.monitoreo/calcular_y_registrar', 'umbral': limite,
        'cohortes': [{k: row[k] for k in ('lote', 'n', 'positivos', 'roc_auc')} for row in (a, b)],
        'snapshot': resultado['referencia']['dataset'],
    }


def publicar(c, solicitud, contexto, estado, resumen):
    detalle = dict(solicitud=solicitud, estado=estado, **resumen)
    c.execute("""MERGE INTO SIMULACION.MONITOREO m USING (
        SELECT %s AS CAMPANA, %s AS ESCENARIO, %s AS LOTE, %s AS VERSION_MODELO,
            %s AS RUN_ID, TO_DATE(%s) AS FECHA_CORTE, PARSE_JSON(%s) AS DETALLE
    ) s ON m.CAMPANA=s.CAMPANA AND m.ESCENARIO=s.ESCENARIO AND m.LOTE=s.LOTE
        AND m.VERSION_MODELO=s.VERSION_MODELO AND m.RUN_ID=s.RUN_ID AND m.TIPO='reentrenamiento'
        AND m.DETALLE:solicitud::VARCHAR=s.DETALLE:solicitud::VARCHAR
    WHEN MATCHED THEN UPDATE SET DETALLE=s.DETALLE, ACTUALIZADO_EN=CURRENT_TIMESTAMP()
    WHEN NOT MATCHED THEN INSERT (CAMPANA,ESCENARIO,LOTE,VERSION_MODELO,RUN_ID,TIPO,FECHA_CORTE,DETALLE,ACTUALIZADO_EN)
    VALUES (s.CAMPANA,s.ESCENARIO,s.LOTE,s.VERSION_MODELO,s.RUN_ID,'reentrenamiento',
        s.FECHA_CORTE,s.DETALLE,CURRENT_TIMESTAMP())""",
        (*(contexto[k] for k in ('campana','escenario','lote','version','run_id','corte')),
         json.dumps(detalle, ensure_ascii=False, allow_nan=False)))
