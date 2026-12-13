from datetime import date
from io import BytesIO
import json
from queue import SimpleQueue
from urllib.error import HTTPError

import pandas as pd
import pytest

from monitoreo import eventos, lote
from monitoreo.deriva import counts, fit_bins, perfil


def test_perfil_incluye_rechazadas_y_avisa_solo_por_edad():
    edades = pd.Series([20, 22, 24, 26, 28, 30] * 20)
    paises = pd.Series(['España', 'Ecuador'] * 60)
    num, cat = fit_bins(edades, False), fit_bins(paises, True)
    ref = {'variables': {
        'EDAD': {'bins': num, 'conteos': counts(edades, num).tolist(), 'rango': [20, 30],
                 'muestra_ks': edades.tolist()},
        'COUNTRY_OF_BIRTH': {'bins': cat, 'conteos': counts(paises, cat).tolist()},
    }, 'psi_alerta': {'EDAD': 0.25}}
    filas = [{'EDAD': 34, 'COUNTRY_OF_BIRTH': 'Canadá'}] * 30 + [{'EDAD': None, 'COUNTRY_OF_BIRTH': None}]
    detalle = perfil(filas, ref)
    assert detalle[0]['fuera_rango'] == 30 and detalle[0]['faltantes'] == 1
    assert detalle[1]['desconocidas'] == 30
    sistema = {'errores_5xx': None, 'sin_respuesta': None}
    avisos = lote.avisos_lote(detalle, {}, sistema, ref, '2024Q2', False)
    assert [a['codigo'] for a in avisos] == ['DERIVA_EDAD']


def test_alerta_auc_solo_al_cerrar_la_cohorte(monkeypatch):
    madurez = date(2025, 9, 28)

    class Cursor:
        def execute(self, consulta, parametros):
            assert 'DATEADD' in consulta

        def fetchall(self):
            return [('2024Q2', madurez)]

    monkeypatch.setattr(lote.replay, 'metricas', lambda *args: [
        {'lote': '2024Q2', 'n': 1000, 'positivos': 200, 'roc_auc': .73}])
    monkeypatch.setattr(lote, 'fichas', lambda *args: [{'EDAD': 23}])
    bin_age = fit_bins(pd.Series([23]), False)
    ref = {'desempeno': {'min_etiquetas': 500, 'min_por_clase': 50, 'limite_auc': .756},
           'psi_descriptivo': .25, 'variables': {'EDAD': {'bins': bin_age, 'conteos': [0,0,0,10]}}}
    key = ('campana','historico','2025Q3')
    cursor = Cursor()
    filas, avisos = lote.evaluar_cohortes(cursor, 'PREDICCIONES', key, 'marca', date(2025, 6, 30), None, ref)
    assert filas[0]['estado'] == 'parcial' and avisos == []
    filas, avisos = lote.evaluar_cohortes(cursor, 'PREDICCIONES', key, 'marca', date(2025, 9, 30), None, ref)
    assert filas[0]['estado'] == 'evaluable'
    assert avisos[0]['diagnostico'] == 'posible_deriva_conceptual'
    _, avisos = lote.evaluar_cohortes(cursor, 'PREDICCIONES', key, 'marca', date(2025, 12, 31), date(2025, 9, 30), ref)
    assert avisos == []


def test_reentrenamiento_exige_racha_y_espera_la_madurez():
    def cohorte(lote, auc, estado='evaluable'):
        return dict(lote=lote, roc_auc=auc, estado=estado, n=1000, positivos=150)

    resultado = dict(completo=True, estado_lote='SUCCESS', campana='demo', escenario='deriva_concepto',
                    lote='2025Q1', corte='2025-03-31', version=1, run_id='v1',
                    referencia=dict(dataset='snapshot', desempeno={'limite_auc':.756367}),
                    alertas=[dict(codigo='AUC_BAJO', ventana='2023Q4')])
    a, b, c = cohorte('2023Q3',.656), cohorte('2023Q4',.651), cohorte('2024Q1',.65,'parcial')
    assert eventos.solicitud_desempeno(dict(resultado, cohortes=[a,c]), 'id') is None
    assert eventos.solicitud_desempeno(dict(resultado, cohortes=[a,b,c]), 'id')['reserva']=='2023Q4'
    assert eventos.solicitud_desempeno(dict(resultado, cohortes=[cohorte('2023Q2',.65), a,b,c]), 'id') is None
    assert eventos.solicitud_desempeno(dict(resultado, cohortes=[a, dict(b, estado='insuficiente'),c]), 'id') is None


def test_replay_permite_lote_anterior_de_otra_version_y_rechaza_lotes_mezclados():
    fecha = date(2025, 1, 2)
    key = ('demo', 'deriva_concepto', '2025Q1')

    class Cursor:
        def __init__(self, predicciones):
            self.resultados = iter([predicciones, []])

        def execute(self, query, params):
            pass

        def fetchall(self):
            return next(self.resultados)

    filas = [(4, fecha, 1, 'v1', False), (5, fecha, 1, 'v1', False)]
    ok, _ = lote.replay.existentes(Cursor(filas), 'PREDICCIONES', key, 'marca', (fecha, fecha))
    assert ok == {(4, '2025-01-02'), (5, '2025-01-02')}
    with pytest.raises(ValueError, match='provenance'):
        lote.replay.existentes(Cursor(filas), 'PREDICCIONES', key, 'marca', (fecha, fecha), 3, 'v3')
    with pytest.raises(ValueError, match='provenance'):
        lote.replay.existentes(Cursor(filas + [(6, fecha, 3, 'v3', False)]), 'PREDICCIONES', key, 'marca', (fecha, fecha))


def test_422_cuenta_una_solicitud_http(monkeypatch):
    fichas = [{'COUNTRY_OF_BIRTH': 'Ecuador'}, {'COUNTRY_OF_BIRTH': 'Canadá'}]
    payload = json.dumps({'detail': [{'loc': ['body',1,'COUNTRY_OF_BIRTH'], 'msg': 'Categoria desconocida'}]}).encode()

    def falla(*args, **kwargs):
        raise HTTPError('http://api/predecir/lote',422,'Unprocessable Content', {}, BytesIO(payload))

    monkeypatch.setattr(lote.replay, 'urlopen', falla)
    solicitudes = SimpleQueue()
    assert lote.replay.api('http://api/predecir/lote', fichas, solicitudes) == {1:['COUNTRY_OF_BIRTH']}
    estado, duracion, n = solicitudes.get_nowait()
    assert estado == 422 and duracion >= 0 and n == 2 and solicitudes.empty()


def test_reintento_actualiza_lote_sin_reemitir_alerta():
    registro = dict(campana='p5', escenario='historico', lote='2024Q2', version=1, run_id='rf', corte='2024-06-30',
                    alertas=[{'codigo': 'CAPACIDAD', 'ventana': '2024Q2'}])

    class Cursor:
        anterior = None

        def execute(self, consulta, parametros=None):
            if 'MERGE INTO' in consulta:
                assert parametros[:5] == ('p5', 'historico', '2024Q2', 1, 'rf')
                self.anterior = (json.dumps(json.loads(parametros[-1])['alertas']),)

        def fetchone(self):
            return self.anterior

    c = Cursor()
    assert lote.guardar(c, registro) == registro['alertas']
    assert lote.guardar(c, registro) == []
