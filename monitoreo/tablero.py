"""Read the monitoring records from Snowflake and display the replay timeline."""

from importlib import import_module
import json

import altair as alt
import pandas as pd
from snowflake.connector.errors import Error
import streamlit as st

replay = import_module('scripts.05_replay_snowflake')


@st.cache_data(ttl=60, show_spinner=False)
def leer():
    config = replay.settings(None)
    if not all(config.get(f'SNOWFLAKE_{k}') for k in ('ACCOUNT','USER','PASSWORD','ROLE','WAREHOUSE','DATABASE')):
        return [], []
    with replay.connect(config) as db, db.cursor() as c:
        c.execute(f"""SELECT TIPO, TO_JSON(DETALLE), LOTE, FECHA_CORTE::VARCHAR, CAMPANA, ESCENARIO
            FROM {replay.SCHEMA}.MONITOREO ORDER BY CAMPANA, ESCENARIO, FECHA_CORTE, VERSION_MODELO""")
        registros, eventos = [], []
        for tipo, payload, lote, corte, campana, escenario in c.fetchall():
            fila = json.loads(payload)
            if tipo == 'lote':
                registros.append(fila)
            elif tipo == 'reentrenamiento':
                eventos.append({**fila, 'lote': lote, 'corte': corte, 'campana': campana, 'escenario': escenario})
    return registros, eventos


def series(filas, columnas):
    frame = pd.DataFrame(filas).set_index('corte')[columnas].apply(pd.to_numeric, errors='coerce')
    if not frame.dropna(how='all').empty:
        st.line_chart(frame)


def mostrar(registros, reentrenamientos):
    st.title('Monitoreo de depreciación')
    if not registros:
        st.info('Todavía no hay lotes disponibles en MONITOREO.')
        return
    campana = st.selectbox('Campaña', sorted({r['campana'] for r in registros}))
    candidatos = [r for r in registros if r['campana']==campana]
    escenario = st.selectbox('Escenario', sorted({r['escenario'] for r in candidatos}))
    casos = [r for r in candidatos if r['escenario']==escenario]
    version = st.selectbox('Versión', sorted({r['version'] for r in casos}))
    casos = [r for r in casos if r['version']==version]
    run = st.selectbox('Corrida', sorted({r['run_id'] for r in casos}))
    lotes = {r['lote']:r for r in sorted(casos, key=lambda r:r['corte']) if r['run_id']==run}
    seleccionado = st.selectbox('Lote', list(lotes), index=len(lotes)-1)
    fila = lotes[seleccionado]
    k1,k2,k3 = st.columns(3)
    k1.metric('Fichas', fila['entradas'])
    k2.metric('Predicciones', fila['modelo']['n_predicciones'])
    k3.metric('Rechazos', fila['rechazadas'])

    alertas = [dict(corte=r['corte'], tipo='Alerta', **a) for r in lotes.values() for a in r['alertas']]
    eventos = [dict(corte=r['corte'], tipo='Reentrenamiento', codigo=r.get('lote',''), **{
                   k:r[k] for k in ('solicitud','estado','champion','challenger','n','champion_loss','challenger_loss',
                                    'champion_reduction','challenger_reduction','mejora','margen',
                                    'champion_reviews','challenger_reviews','heuristic_reviews','elegible',
                                    'actor','motivo_decision','version_en_servicio') if k in r})
               for r in reentrenamientos if r['campana']==campana and r['escenario']==escenario]
    tabs = st.tabs(['Sistema','Modelo','Datos','Alertas y reentrenamiento'])

    with tabs[0]:
        http = [dict(corte=r['corte'], **r['sistema']) for r in lotes.values()]
        st.caption('Tiempo desde el cliente HTTP, incluida la escritura de la predicción.')
        series(http, ['p50_ms', 'p95_ms'])
        series(http, ['tasa_4xx','tasa_5xx'])
        st.dataframe(http, hide_index=True)

    with tabs[1]:
        tasas = [dict(corte=r['corte'], clase_positiva=r['modelo']['clase_positiva'],
                      **r['modelo']['tasas_decision']) for r in lotes.values()]
        st.write('Tasas de clasificación y decisión por lote')
        frame = pd.DataFrame(tasas).set_index('corte').reindex(
            columns=['clase_positiva', 'priorizar_revision', 'mantener_seguimiento'])
        if not frame.dropna(how='all').empty:
            st.line_chart(frame)
        hist = fila['modelo']['probabilidades']
        st.write(f'Distribución de probabilidades en {seleccionado}')
        st.bar_chart(pd.Series(hist['conteos'], index=[f'{x:.1f}' for x in hist['cortes'][:-1]],
                              name='Predicciones'))
        st.write(f'Desempeño por cohorte al cierre del {fila["corte"]}')
        if fila['cohortes']:
            st.dataframe(fila['cohortes'], hide_index=True)
        else:
            st.info('En este cierre todavía no hay etiquetas definitivas evaluables.')

    with tabs[2]:
        variable = st.selectbox('Variable', [x['feature'] for x in fila['datos']])
        detalle = [dict(corte=r['corte'], **x) for r in lotes.values() for x in r['datos']
                   if x['feature']==variable]
        chart = alt.Chart(pd.DataFrame(detalle)).mark_line(point=True).encode(
            x=alt.X('corte:T', title='Cierre simulado'), y=alt.Y('psi:Q', title='PSI'),
            tooltip=['corte','psi'])
        if alertas or eventos:
            marcas = pd.DataFrame([{'corte':x['corte'], 'tipo':x['tipo'], 'codigo':x['codigo']}
                                   for x in alertas+eventos])
            chart += alt.Chart(marcas).mark_rule(strokeDash=[4,3]).encode(
                x='corte:T', color=alt.Color('tipo:N', title='Evento'), tooltip=['corte','tipo','codigo'])
        st.altair_chart(chart, width='stretch')
        st.dataframe(fila['datos'], hide_index=True)

    with tabs[3]:
        if alertas:
            st.dataframe(alertas, hide_index=True)
        else:
            st.info('Esta selección no tiene alertas.')
        if eventos:
            st.dataframe(pd.DataFrame(eventos).rename(columns={
                'corte':'Cierre simulado', 'codigo':'Lote', 'estado':'Estado',
                'champion_loss':'Depreciación no alertada, champion (EUR)',
                'challenger_loss':'Depreciación no alertada, candidato (EUR)',
                'champion_reviews':'Revisiones, champion', 'challenger_reviews':'Revisiones, candidato',
                'heuristic_reviews':'Revisiones, heurística',
            }), hide_index=True)
        else:
            st.info('Esta campaña aún no registra reentrenamientos.')


def main():
    st.set_page_config(page_title='Monitoreo de depreciación', layout='wide')
    try:
        registros, eventos = leer()
    except Error:
        st.error('No se pudo consultar MONITOREO. Revisa la conexión y los permisos de lectura.')
        return
    mostrar(registros, eventos)


if __name__ == '__main__':
    main()
