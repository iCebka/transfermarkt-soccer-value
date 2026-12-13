"""Prepare a chronological holdout and refit the active model without tuning."""

from datetime import date
import hashlib
import json

import pandas as pd

from src.config import OBJETIVO
from src.pipeline import crear_pipeline, entradas
from src.seleccion import CATEGORICAS, columnas_X

KEY = ['PLAYER_ID', 'VALUATION_DATE']
EXTRAS = ['MARKET_VALUE_IN_EUR', 'MINUTOS_180D', 'MINUTOS_180D_ANTERIORES']
METADATA = ['FECHA_MADUREZ', 'ESTADO_ETIQUETA', OBJETIVO, 'FUT_VALOR_EUR']
INPUTS = columnas_X(False) + EXTRAS


def limites(lote):
    periodo = pd.Period(lote, freq='Q')
    return periodo.start_time.date(), (periodo + 1).start_time.date()


def dataset(fuente, snapshot, reserva):
    ruta = fuente / '08_dataset_modelo.csv'
    protocolo = json.loads((fuente / '09_protocolo.json').read_text())
    with ruta.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    if digest != snapshot or digest != protocolo['sha256_dataset']:
        raise ValueError('Unexpected training snapshot')
    train = pd.read_csv(ruta, usecols=KEY+INPUTS+METADATA, parse_dates=['VALUATION_DATE','FECHA_MADUREZ'],
                        dtype=dict.fromkeys(CATEGORICAS, 'str'), low_memory=False)
    inicio, _ = limites(reserva)
    corte = pd.Timestamp(inicio)
    train = train.loc[train.VALUATION_DATE.lt(corte) & train.FECHA_MADUREZ.lt(corte) &
                      train.ESTADO_ETIQUETA.eq('etiquetada')].sort_values(KEY).reset_index(drop=True)
    if train.empty or train.duplicated(KEY).any() or set(train[OBJETIVO].unique()) != {0, 1}:
        raise ValueError('Invalid training partition')
    return train


def reserva(c, contexto):
    c.execute("""SELECT TO_JSON(E.FICHA), Y.FECHA_MADUREZ, Y.TARGET, Y.FUTURO
        FROM SIMULACION.ENTRADAS E LEFT JOIN SIMULACION.ETIQUETAS Y
          USING (CAMPANA, ESCENARIO, PLAYER_ID, VALUATION_DATE)
        WHERE E.CAMPANA=%s AND E.ESCENARIO=%s AND E.LOTE=%s
        ORDER BY E.VALUATION_DATE,E.PLAYER_ID""",
        tuple(contexto[k] for k in ('campana','escenario','reserva')))
    fin = date.fromisoformat(contexto['corte'])
    filas = []
    for ficha, madurez, objetivo, futuro in c.fetchall():
        if madurez is None or madurez > fin:
            raise ValueError('Held-out batch is not fully mature')
        filas.append({**json.loads(ficha), 'FECHA_MADUREZ': madurez, OBJETIVO: objetivo,
                      'FUT_VALOR_EUR': float(futuro) if futuro is not None else None,
                      'ESTADO_ETIQUETA': 'etiquetada' if objetivo is not None else 'desconocida'})
    frame = pd.DataFrame(filas)
    if frame.empty or frame.duplicated(KEY).any():
        raise ValueError('Invalid held-out batch')
    clases = frame[OBJETIVO].value_counts()
    if clases.sum() < 500 or min(clases.get(0, 0), clases.get(1, 0)) < 50:
        raise ValueError('Held-out batch has insufficient definitive labels')
    return frame


def ajustar(parent, train):
    modelo = crear_pipeline(parent.named_steps['modelo'], 'CORE')
    return modelo.fit(entradas(train), train[OBJETIVO].astype(int))
