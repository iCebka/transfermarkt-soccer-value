"""Calculate and persist the metrics available at a simulated close."""

import argparse
import gzip
from importlib import import_module
import json
from pathlib import Path

import numpy as np
import pandas as pd
from snowflake.connector.errors import ProgrammingError

from monitoreo.deriva import counts, perfil, psi
from monitoreo import eventos

replay = import_module('scripts.05_replay_snowflake')
SCHEMA = replay.SCHEMA
DDL = f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.MONITOREO (
    CAMPANA VARCHAR NOT NULL, ESCENARIO VARCHAR NOT NULL, LOTE VARCHAR NOT NULL,
    VERSION_MODELO NUMBER NOT NULL, RUN_ID VARCHAR NOT NULL, TIPO VARCHAR NOT NULL,
    FECHA_CORTE DATE NOT NULL, DETALLE VARIANT NOT NULL, ACTUALIZADO_EN TIMESTAMP_LTZ NOT NULL
)"""

ALERTAS = {
    'DERIVA_EDAD': ('media', 'Equipo de datos', 'Revisar la composición por edad y la cobertura de la fuente.'),
    'AUC_BAJO': ('alta', 'Equipo de modelado', 'Verificar etiquetas y deriva en la cohorte antes de evaluar el reentrenamiento.'),
    'CAPACIDAD': ('media', 'Equipo de fichajes', 'Revisar la carga y el presupuesto de revisión.'),
    'ERROR_HTTP': ('alta', 'Equipo de servicio', 'Revisar los errores del servicio y el registro de predicciones.'),
    'LOTE_FALLIDO': ('alta', 'Equipo de servicio', 'Revisar el log del lote y completar las fichas pendientes.'),
}


def alerta(codigo, ventana, metrica, valor, umbral, **detalle):
    severidad, destinatario, accion = ALERTAS[codigo]
    return dict(codigo=codigo, ventana=ventana, metrica=metrica, valor=valor, umbral=umbral,
                severidad=severidad, destinatario=destinatario, accion=accion, **detalle)


def sistema(c, key, version, run_id):
    try:
        c.execute(f"""SELECT COUNT(*), COALESCE(COUNT_IF(ESTADO_HTTP BETWEEN 400 AND 499),0),
                COALESCE(COUNT_IF(ESTADO_HTTP BETWEEN 500 AND 599),0), COALESCE(COUNT_IF(ESTADO_HTTP IS NULL),0),
                COALESCE(SUM(FICHAS),0), PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY DURACION_MS),
                PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY DURACION_MS)
            FROM {SCHEMA}.SOLICITUDES_HTTP WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s
                AND VERSION_MODELO=%s AND RUN_ID=%s""", (*key, version, run_id))
        n, e4, e5, red, fichas, p50, p95 = c.fetchone()
    except ProgrammingError as exc:
        if exc.errno != 2003:
            raise
        n = 0
    if not n:
        return dict(estado='sin_telemetria', solicitudes_http=None, intentos_fichas=None, p50_ms=None, p95_ms=None,
                    errores_4xx=None, errores_5xx=None, sin_respuesta=None, tasa_4xx=None, tasa_5xx=None)
    return dict(estado='medido', solicitudes_http=n, intentos_fichas=fichas,
                errores_4xx=e4, errores_5xx=e5, sin_respuesta=red,
                tasa_4xx=e4/n, tasa_5xx=e5/n, p50_ms=p50, p95_ms=p95)


def fichas(c, key):
    c.execute(f"""SELECT TO_JSON(FICHA) FROM {SCHEMA}.ENTRADAS
                 WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s""", key)
    return [json.loads(row[0]) for row in c.fetchall()]


def predicciones(c, tabla, key, marca, version, run_id):
    c.execute(f"""SELECT TO_JSON(P.SALIDA), {replay.REGLA_HEURISTICA}
        FROM {SCHEMA}.ENTRADAS E JOIN {tabla} P ON P.SALIDA:obt_snapshot::VARCHAR=%s
        AND P.SALIDA:PLAYER_ID::NUMBER=E.PLAYER_ID AND P.SALIDA:VALUATION_DATE::DATE=E.VALUATION_DATE
        WHERE E.CAMPANA=%s AND E.ESCENARIO=%s AND E.LOTE=%s
        AND P.VERSION_MODELO=%s AND P.RUN_ID=%s AND NOT P.RESPALDO""", (marca, *key, version, run_id))
    return [(json.loads(salida), heuristica) for salida, heuristica in c.fetchall()]


def resumen_predicciones(filas, n_entradas):
    n = len(filas)
    modelo = sum(p['revision_prioritaria'] for p, _ in filas)
    heuristica = sum(h for _, h in filas)
    clases = sum(p['clase_predicha'] == 1 for p, _ in filas)
    cortes = np.linspace(0, 1, 11)
    hist = np.histogram([p['probabilidad'] for p, _ in filas], cortes)[0]
    return dict(n_predicciones=n, cobertura=n/n_entradas, clase_positiva=clases/n if n else None,
                tasas_decision={'priorizar_revision': modelo/n, 'mantener_seguimiento': (n-modelo)/n} if n else {},
                revisiones=modelo, revisiones_heuristica=heuristica,
                probabilidades=dict(cortes=cortes.tolist(), conteos=hist.tolist()))


def accion_por_cohorte(estado_entradas, cae):
    if estado_entradas == 'cambian':
        return 'deriva_con_impacto' if cae else 'deriva_sin_impacto'
    return 'posible_deriva_conceptual' if cae else 'desempeno_estable'


def evaluar_cohortes(c, tabla, key, marca, cierre, anterior, referencia, version=None, run_id=None):
    c.execute(f"""SELECT LOTE, MAX(DATEADD(day,90,DATEADD(month,12,VALUATION_DATE)))
                 FROM {SCHEMA}.ENTRADAS WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE<=%s GROUP BY LOTE""", key)
    fechas = dict(c.fetchall())
    disponibles = {fila['lote']: fila for fila in replay.metricas(c, tabla, key, marca, cierre, version, run_id)}
    resultados = [disponibles.get(origen, dict(lote=origen, n=0, positivos=0, roc_auc=None))
                  for origen in sorted(fechas)]
    cfg = referencia['desempeno']
    avisos = []
    for fila in resultados:
        origen = fila['lote']
        madurez = fechas[origen]
        completa = madurez <= cierre
        n, pos = fila['n'], fila['positivos']
        evaluable = (completa and fila['roc_auc'] is not None and n >= cfg['min_etiquetas']
                     and min(pos, n-pos) >= cfg['min_por_clase'])
        fila['estado'] = ('evaluable' if evaluable else 'insuficiente') if completa else ('parcial' if n else 'pendiente')
        fila['madurez_completa'] = str(madurez)
        if not evaluable or (anterior is not None and madurez <= anterior):
            continue
        frame = pd.DataFrame.from_records(fichas(c, (*key[:2], origen)))
        cambia = any(psi(np.asarray(ref['conteos']), counts(frame[col], ref['bins'])) > referencia['psi_descriptivo']
                     for col, ref in referencia['variables'].items())
        cae = fila['roc_auc'] < cfg['limite_auc']
        fila['diagnostico'] = accion_por_cohorte('cambian' if cambia else 'estables', cae)
        if cae:
            avisos.append(alerta('AUC_BAJO', origen, 'ROC-AUC', fila['roc_auc'], cfg['limite_auc'],
                                 diagnostico=fila['diagnostico']))
    return resultados, avisos


def avisos_lote(datos, modelo, http, referencia, lote, completo):
    avisos = []
    for col in datos:
        umbral = referencia['psi_alerta'].get(col['feature'])
        if umbral is not None and col['psi'] > umbral:
            avisos.append(alerta('DERIVA_EDAD', lote, f"PSI {col['feature']}", col['psi'], umbral))
    if completo and modelo['revisiones'] > modelo['revisiones_heuristica']:
        avisos.append(alerta('CAPACIDAD', lote, 'revisiones', modelo['revisiones'], modelo['revisiones_heuristica']))
    fallos = (http['errores_5xx'] or 0) + (http['sin_respuesta'] or 0)
    if fallos:
        avisos.append(alerta('ERROR_HTTP', lote, '5xx o sin respuesta', fallos, 0))
    return avisos


def medir(c, config, args, referencia):
    key = (args.campana, args.escenario, args.lote)
    c.execute(f"""SELECT INICIO, CIERRE, SNAPSHOT FROM {SCHEMA}.LOTES
                 WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s""", key)
    lote = c.fetchone()
    if lote is None:
        raise ValueError('Unknown replay batch')
    _, cierre, snapshot = lote
    if (snapshot, args.version, args.run_id) != (
        referencia['dataset'], referencia['version_modelo'], referencia['run_id'],
    ):
        raise ValueError('The training reference does not match the snapshot and model')
    marca = f'pset3:{snapshot}:{args.campana}:{args.escenario}'
    entradas = fichas(c, key)
    if not entradas:
        raise ValueError('Empty replay batch')
    tabla = replay.tabla_predicciones(config)
    try:
        pred = predicciones(c, tabla, key, marca, args.version, args.run_id)
        evaluable = True
    except ProgrammingError as exc:
        if exc.errno != 2003 or args.estado_lote != 'FAILED':
            raise
        pred, evaluable = [], False
    datos = perfil(entradas, referencia)
    modelo = resumen_predicciones(pred, len(entradas))
    http = sistema(c, key, args.version, args.run_id)
    c.execute(f"""SELECT COUNT(*) FROM {SCHEMA}.RECHAZOS WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s""", key)
    rechazadas = c.fetchone()[0]
    completo = len(pred) + rechazadas == len(entradas)
    if args.estado_lote == 'SUCCESS' and not completo:
        raise ValueError('Successful replay has unaccounted valuation rows')
    avisos = avisos_lote(datos, modelo, http, referencia, args.lote, completo)
    if args.estado_lote == 'FAILED':
        avisos.append(alerta('LOTE_FALLIDO', args.lote, 'estado del lote', 'FAILED', 'SUCCESS'))
    c.execute(f"""SELECT MAX(CIERRE) FROM {SCHEMA}.LOTES WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE<%s""", key)
    anterior = c.fetchone()[0]
    cohortes, avisos_auc = evaluar_cohortes(
        c, tabla, key, marca, cierre, anterior, referencia, args.version, args.run_id,
    ) if evaluable else ([], [])
    return dict(campana=args.campana, escenario=args.escenario, lote=args.lote, corte=str(cierre),
                version=args.version, run_id=args.run_id, estado_lote=args.estado_lote, completo=completo,
                entradas=len(entradas), rechazadas=rechazadas,
                referencia={k: referencia[k] for k in ('dataset','split','n_train','psi_alerta','psi_descriptivo','desempeno')},
                sistema=http, modelo=modelo, datos=datos, cohortes=cohortes, alertas=avisos+avisos_auc)


def guardar(c, resultado):
    c.execute(DDL)
    identidad = tuple(resultado[k] for k in ('campana','escenario','lote','version','run_id'))
    c.execute(f"""SELECT TO_JSON(DETALLE:alertas) FROM {SCHEMA}.MONITOREO
                 WHERE CAMPANA=%s AND ESCENARIO=%s AND LOTE=%s AND VERSION_MODELO=%s
                    AND RUN_ID=%s AND TIPO='lote'""", identidad)
    anterior = c.fetchone()
    alertas_registradas = {(a['codigo'], a['ventana']) for a in json.loads(anterior[0])} if anterior and anterior[0] else set()
    c.execute(f"""MERGE INTO {SCHEMA}.MONITOREO M USING (
        SELECT %s AS CAMPANA,%s AS ESCENARIO,%s AS LOTE,%s AS VERSION_MODELO,%s AS RUN_ID,
               TO_DATE(%s) AS FECHA_CORTE,PARSE_JSON(%s) AS DETALLE
        ) S ON M.CAMPANA=S.CAMPANA AND M.ESCENARIO=S.ESCENARIO AND M.LOTE=S.LOTE
            AND M.VERSION_MODELO=S.VERSION_MODELO AND M.RUN_ID=S.RUN_ID AND M.TIPO='lote'
        WHEN MATCHED THEN UPDATE SET DETALLE=S.DETALLE, FECHA_CORTE=S.FECHA_CORTE, ACTUALIZADO_EN=CURRENT_TIMESTAMP()
        WHEN NOT MATCHED THEN INSERT (CAMPANA,ESCENARIO,LOTE,VERSION_MODELO,RUN_ID,TIPO,FECHA_CORTE,DETALLE,ACTUALIZADO_EN)
        VALUES(S.CAMPANA,S.ESCENARIO,S.LOTE,S.VERSION_MODELO,S.RUN_ID,'lote',S.FECHA_CORTE,S.DETALLE,CURRENT_TIMESTAMP())""",
        (*identidad, resultado['corte'], json.dumps(resultado, ensure_ascii=False, default=float, allow_nan=False)))
    return [a for a in resultado['alertas'] if (a['codigo'], a['ventana']) not in alertas_registradas]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('campana','escenario','lote','run-id'):
        p.add_argument(f'--{name}', required=True)
    p.add_argument('--ref', required=True, type=Path)
    p.add_argument('--version', required=True, type=int)
    p.add_argument('--estado-lote', choices=('SUCCESS','FAILED'), default='SUCCESS')
    p.add_argument('--env-file', type=Path)
    p.add_argument('--ejecucion')
    args = p.parse_args()
    with gzip.open(args.ref, 'rt', encoding='utf-8') as f:
        referencia = json.load(f)
    config = replay.settings(args.env_file)
    with replay.connect(config) as db, db.cursor() as c:
        resultado = medir(c, config, args, referencia)
        alertas_nuevas = guardar(c, resultado)
        solicitud = ''
        propuesta = eventos.solicitud_desempeno(resultado, args.ejecucion) if args.ejecucion else None
        if propuesta:
            solicitud = eventos.identificador(args.campana, args.escenario, args.run_id, propuesta['reserva'])
            eventos.preparar(c)
            nueva = eventos.registrar(c, solicitud, 'DETECTADO', propuesta)
            if not nueva and eventos.leer(c, solicitud, 'RECIBIDO'):
                solicitud = ''
    for aviso in alertas_nuevas:
        print(json.dumps(aviso, ensure_ascii=False, default=float, allow_nan=False), flush=True)
    print(f"MONITOREO {args.campana} {args.escenario} {args.lote} alertas={len(resultado['alertas'])}")
    print('::' + json.dumps({'outputs': {'solicitud': solicitud}}) + '::')


if __name__ == '__main__':
    main()
