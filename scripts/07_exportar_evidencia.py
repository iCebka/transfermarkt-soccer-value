"""Export the decision and chronological events of one verified request."""

import argparse
from importlib import import_module
import json
from pathlib import Path

import pandas as pd

replay = import_module('05_replay_snowflake')


def exportar(c, solicitud, salida):
    c.execute("""SELECT EVENTO, TO_CHAR(FECHA_UTC,'YYYY-MM-DD"T"HH24:MI:SS.FF3"Z"'), TO_JSON(DETALLE)
        FROM SIMULACION.EVENTOS_REENTRENAMIENTO WHERE SOLICITUD=%s ORDER BY FECHA_UTC,EVENTO""", (solicitud,))
    filas = [(evento, fecha, json.loads(dato)) for evento, fecha, dato in c.fetchall()]
    eventos = {evento: detalle for evento, _, detalle in filas}
    if 'VERIFICADO' not in eventos:
        raise ValueError('The request has no verified resolution')
    contexto = eventos['DETECTADO']
    informe = eventos['COMPARADO']['informe']
    resolucion = eventos['VERIFICADO']
    base = {
        'solicitud': solicitud, 'campana': contexto['campana'], 'escenario': contexto['escenario'],
        'cierre_simulado': contexto['corte'], 'cohorte_reservada': contexto['reserva'],
    }
    tabla = [dict(**base, evento=evento, fecha_utc=fecha,
                  ejecucion=detalle.get('ejecucion') or detalle.get('ejecucion_origen'),
                  version=detalle.get('version'), run_id=detalle.get('run_id'),
                  estado=detalle.get('estado'))
             for evento, fecha, detalle in filas]
    m = informe['metrics']
    modelos = [
        dict(**base, rol=rol, version=informe[rol]['version'], run_id=informe[rol]['run_id'],
             etiquetas=m['n'], roc_auc=m[rol]['roc_auc'], perdida_no_alertada=m[rol]['loss'],
             revisiones=m[rol]['alerts'], reduccion_vs_heuristica=informe['decision'][f'{rol}_reduction'],
             elegible=informe['decision']['eligible'], resolucion=resolucion['estado'],
             version_en_servicio=resolucion['api']['version'])
        for rol in ('champion','challenger')
    ]
    modelos.append(dict(**base, rol='heuristica', etiquetas=m['n'], perdida_no_alertada=m['heuristic_loss'],
                        revisiones=m['heuristic_alerts'], reduccion_vs_heuristica=0,
                        resolucion=resolucion['estado'], version_en_servicio=resolucion['api']['version']))
    salida.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(tabla).to_csv(salida / '07_eventos_demo.csv', index=False)
    pd.DataFrame(modelos).to_csv(salida / '07_comparacion_demo.csv', index=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, default=Path('.env'))
    parser.add_argument('--solicitud', required=True)
    parser.add_argument('--salida', type=Path, default=Path('outputs/csvs'))
    args = parser.parse_args()
    with replay.connect(replay.settings(args.env_file)) as db, db.cursor() as c:
        exportar(c, args.solicitud, args.salida)
