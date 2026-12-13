"""Audit coverage, error and review rates for the frozen champion."""

import argparse
from importlib import import_module
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

import mlflow.sklearn
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

replay = import_module('07_evaluar_disparadores')
KEY, Y, V, F = replay.KEY, replay.Y, replay.V, replay.F
CLUB = 'CLUB_VALOR_MEDIANO_EUR'
REGION = {'europa': 'Europe', 'amerika': 'Americas', 'asien': 'Asia', 'afrika': 'Africa'}


def vocabulario(fixtures):
    ref = json.loads((fixtures / 'referencia.json').read_text())
    archivo = fixtures / 'champion-v1.tar.gz'
    assert replay.evaluacion.digest(archivo) == ref['model_archive_sha256']
    with TemporaryDirectory() as temp:
        with tarfile.open(archivo) as paquete:
            paquete.extractall(temp, filter='data')
        modelo = mlflow.sklearn.load_model(str(Path(temp) / 'champion'))
    preparacion = modelo.named_steps['preparacion']
    encoder = preparacion.named_transformers_['categoricas'].named_steps['codificar']
    columnas = next(cols for nombre, _, cols in preparacion.transformers_ if nombre == 'categoricas')
    return ref, dict(zip(columnas, encoder.categories_, strict=True))


def segmentos(datos, q25, q75):
    datos = datos.copy()
    datos['region'] = datos['CONFEDERATION'].map(REGION).fillna('Unknown')
    datos['region_amplia'] = datos['region'].replace(['Americas', 'Asia', 'Africa'], 'Outside Europe')
    datos['valor'] = pd.cut(datos[V], [0, 500_000, 2_000_000, np.inf],
                            labels=['<500k', '500k–<2m', '>=2m'], right=False)
    datos['club'] = pd.cut(datos[CLUB], [0, q25, q75, np.inf], labels=['Low', 'Middle', 'High'],
                           include_lowest=True).cat.add_categories(['Unknown']).fillna('Unknown')
    datos['edad'] = np.where(datos['EDAD'].gt(30), '>30', '<=30')
    return datos


def resumen(datos):
    pred = datos.loc[~datos['rechazo']]
    eval_ = pred.loc[pred[Y].notna()]
    revisa = eval_['revision_prioritaria'].eq(1)
    heuristica = eval_['alerta_heuristica'].eq(1)
    positivo = eval_[Y].eq(1)
    positivos = int(positivo.sum())
    negativos = len(eval_) - positivos
    fn, fp = int((positivo & ~revisa).sum()), int((~positivo & revisa).sum())
    perdida = (eval_[V] - eval_[F]).clip(lower=0) * positivo
    omitida = float(perdida[~revisa].sum())
    omitida_base = float(perdida[~heuristica].sum())
    ratio = replay.evaluacion.ratio
    return {
        'fichas': len(datos), 'jugadores': datos['PLAYER_ID'].nunique(),
        'clubes': datos['CLUB_ID'].nunique(), 'minutos_conocidos': datos['MINUTOS_180D'].notna().mean(),
        'rechazos': len(datos) - len(pred), 'predicciones': len(pred),
        'etiquetas': datos[Y].notna().sum(), 'evaluadas': len(eval_), 'positivas': positivos,
        'negativas': negativos, 'prevalencia': ratio(positivos, len(eval_)),
        'roc_auc': roc_auc_score(positivo, eval_['probabilidad']) if positivos and negativos else np.nan,
        'tasa_clase_riesgo': pred['clase_predicha'].mean(), 'tasa_prioridad': pred['revision_prioritaria'].mean(),
        'tasa_seguimiento': 1 - pred['revision_prioritaria'].mean(), 'prioridades': int(pred['revision_prioritaria'].sum()),
        'tasa_heuristica': pred['alerta_heuristica'].mean(), 'prioridades_heuristica': int(pred['alerta_heuristica'].sum()),
        'fn_revision': fn, 'fp_revision': fp, 'tasa_fn': ratio(fn, positivos), 'tasa_fp': ratio(fp, negativos),
        'tasa_fn_heuristica': ratio((positivo & ~heuristica).sum(), positivos),
        'tasa_fp_heuristica': ratio((~positivo & heuristica).sum(), negativos),
        'perdida_no_alertada': omitida, 'perdida_no_alertada_heuristica': omitida_base,
        'reduccion_no_alertada': 1 - ratio(omitida, omitida_base),
        'exposicion_no_alertada_valor': ratio(omitida, eval_[V].sum()),
    }


def agrupar(datos, grupos, funcion):
    return pd.DataFrame([
        {'segmentacion': '+'.join(cols), 'grupo': ' / '.join(map(str, niveles)), **funcion(filas)}
        for cols in grupos
        for niveles, filas in datos.groupby(list(cols), observed=True, dropna=False)
    ])


def intervalo_region(datos):
    d = datos.loc[~datos['rechazo'] & datos[Y].notna() & datos['region_amplia'].ne('Unknown')]
    jugadores, ids = np.unique(d['PLAYER_ID'], return_inverse=True)
    es_europa = d['region_amplia'].eq('Europe').to_numpy()
    y, p = d[Y].astype(int).to_numpy(), d['probabilidad'].to_numpy()
    rng = np.random.default_rng(42)
    diferencias = []
    for _ in range(300):
        pesos = rng.poisson(1, len(jugadores))[ids]
        a, b = [roc_auc_score(y[g], p[g], sample_weight=pesos[g]) for g in (es_europa, ~es_europa)]
        diferencias.append(a - b)
    return np.quantile(diferencias, [0.025, 0.975]).tolist()


def main(pset, data, out):
    ref, vocab = vocabulario(Path('tests/fixtures'))
    p = pset / 'data/processed'
    datos_path, split_path = p / '08_dataset_modelo.csv', p / '09_split_manifest.csv'
    assert replay.evaluacion.digest(datos_path) == ref['dataset_sha256']
    assert replay.evaluacion.digest(split_path) == ref['split_sha256']
    comp = pd.read_csv(pset / 'data/gold/dim_competition.csv',
                       usecols=['COMPETITION_ID', 'CONFEDERATION', 'COUNTRY_NAME'])
    assert comp['COMPETITION_ID'].notna().all()
    columnas = [*KEY, 'CLUB_ID', 'EDAD', V, CLUB, 'MINUTOS_180D', *vocab]
    metadata = pd.read_csv(datos_path, usecols=columnas, low_memory=False)
    metadata = metadata.merge(comp, on='COMPETITION_ID', how='left', validate='many_to_one')
    split = pd.read_csv(split_path, usecols=[*KEY, 'split'])
    train = metadata.merge(split.loc[split['split'].eq('train'), KEY], on=KEY, validate='one_to_one')
    q25, q75 = train[CLUB].quantile([.25, .75]).tolist()
    archivo, cierres = replay.cargar(data, 'historico')
    archivo = archivo.merge(metadata.drop(columns=V), on=KEY, how='left', validate='one_to_one', indicator=True)
    assert archivo['_merge'].eq('both').all()
    archivo['rechazo'] = pd.concat([
        archivo[c].notna() & ~archivo[c].isin(vocab[c]) for c in vocab
    ], axis=1).any(axis=1)
    historico = segmentos(archivo, q25, q75)
    train = segmentos(train, q25, q75)
    grupos = [('region_amplia',), ('region',), ('COUNTRY_NAME',), ('valor',), ('club',), ('edad',)]
    out.mkdir(parents=True, exist_ok=True)
    cobertura = lambda x: {'fichas': len(x), 'competiciones': x['COMPETITION_ID'].nunique(),
                           'jugadores': x['PLAYER_ID'].nunique(), 'clubes': x['CLUB_ID'].nunique(),
                           'minutos_conocidos': x['MINUTOS_180D'].notna().mean()}
    agrupar(train, grupos, cobertura).to_csv(out / 'entrenamiento.csv', index=False)
    agrupar(historico, [*grupos, ('region_amplia', 'valor'), ('region_amplia', 'club')], resumen).to_csv(
        out / 'subgrupos.csv', index=False,
    )
    maduras = historico.groupby('lote')['FECHA_ESPERADA'].max().loc[lambda s: s.le(cierres.max())].index
    agrupar(historico.loc[historico.lote.isin(maduras)], [(g, 'lote') for g in ('region_amplia', 'valor', 'club')],
            resumen).to_csv(out / 'trimestres_maduros.csv', index=False)
    limite = json.loads((data / 'predicciones_historico/manifest.json').read_text())['model']['economic_threshold_eur']
    debajo = resumen(historico.loc[historico[V].lt(limite)])
    total = resumen(historico)
    negocio_maduro = {lote: resumen(filas) for lote, filas in historico.groupby('lote') if lote in maduras}
    resultado = dict(
        run_id=ref['run_id'], q25_club=q25, q75_club=q75, fichas_train=len(train),
        corte=cierres.max().date().isoformat(), total=total, limite_eur=limite, debajo_del_limite=debajo,
        intervalo_auc_europa_menos_otros=intervalo_region(historico),
        cohortes_maduras=negocio_maduro,
        capacidad_por_lote=historico.loc[~historico.rechazo].groupby('lote')[
            ['revision_prioritaria', 'alerta_heuristica']].sum().astype(int).to_dict('index'),
    )
    (out / 'resumen.json').write_text(json.dumps(resultado, indent=2, allow_nan=False, default=float) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pset3', type=Path)
    parser.add_argument('--datos', type=Path, default=Path('data/simulacion'))
    parser.add_argument('--out', type=Path, default=Path('data/simulacion/subgrupos'))
    args = parser.parse_args()
    main(args.pset3, args.datos, args.out)
