"""Build a versioned reference from the fixed PSet 3 training split."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
from statistics import mean, stdev
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from monitoreo.deriva import counts, fit_bins, numeric, psi
from src.seleccion import CATEGORICAS, columnas_X

KEY = ['PLAYER_ID', 'VALUATION_DATE']
INPUTS = columnas_X(False) + ['MARKET_VALUE_IN_EUR', 'MINUTOS_180D', 'MINUTOS_180D_ANTERIORES']
ID_CV = 'random_forest_CORE_023_sin_balanceo'
RUN_ID = 'f988a574d9204765bbd1e7432ac5810f'


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def distribuciones(train):
    sample = train.sample(n=min(8192, len(train)), random_state=42)
    variables = {}
    for col in INPUTS:
        serie = train[col]
        bins = fit_bins(serie, col in CATEGORICAS)
        ref = {'bins': bins, 'conteos': counts(serie, bins).tolist()}
        if col not in CATEGORICAS:
            valores = numeric(serie.dropna())
            ref['rango'] = [float(valores.min()), float(valores.max())] if len(valores) else None
            ref['muestra_ks'] = numeric(sample[col].dropna()).tolist()
        variables[col] = ref
    return variables


def preparar(data, cv_path, out):
    origen = data / '08_dataset_modelo.csv'
    split_file = data / '09_split_manifest.csv'
    protocolo = json.loads((data / '09_protocolo.json').read_text())
    if sha256(origen) != protocolo['sha256_dataset'] or sha256(split_file) != protocolo['sha256_split']:
        raise ValueError('Unexpected PSet 3 dataset or split')
    d = pd.read_csv(origen, usecols=KEY+INPUTS, dtype=dict.fromkeys(CATEGORICAS, 'string'), low_memory=False)
    split = pd.read_csv(split_file, usecols=KEY+['split'])
    if not d[KEY].equals(split[KEY]):
        raise ValueError('Training split misaligned with input rows')
    train = d.loc[split.split.eq('train'), INPUTS]
    variables = distribuciones(train)

    cv = pd.read_csv(cv_path, usecols=['id','fold','roc_auc']).query('id == @ID_CV')
    if sorted(cv.fold.tolist()) != [2018, 2019, 2020, 2021]:
        raise ValueError('Unexpected champion folds')
    auc = cv.roc_auc.tolist()
    edad = variables['EDAD']
    previos = d.loc[d.VALUATION_DATE.ge(protocolo['inicio']) & d.VALUATION_DATE.lt(protocolo['corte'])]
    previos = previos.loc[previos.VALUATION_DATE.str[:4].isin([str(y) for y in range(2018, 2023)])]
    ventanas = {str(q): psi(np.asarray(edad['conteos']), counts(x, edad['bins']))
                for q,x in previos.EDAD.groupby(pd.PeriodIndex(previos.VALUATION_DATE, freq='Q'))}
    umbral_edad = max(0.25, float(np.quantile(list(ventanas.values()), 0.95)))
    referencia = {
        'version_modelo': 1, 'run_id': RUN_ID, 'dataset': protocolo['sha256_dataset'],
        'split': protocolo['sha256_split'], 'n_train': len(train), 'semilla_ks': 42,
        'variables': variables, 'psi_alerta': {'EDAD': umbral_edad}, 'psi_descriptivo': 0.25,
        'calibracion_edad': ventanas,
        'desempeno': {'cv_sha256': sha256(cv_path), 'media': mean(auc), 'sd': stdev(auc),
                      'limite_auc': mean(auc)-2*stdev(auc), 'min_etiquetas': 500, 'min_por_clase': 50},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, 'wt', encoding='utf-8') as f:
        json.dump(referencia, f, allow_nan=False, separators=(',', ':'))
    print(json.dumps({'referencia': str(out), 'n_train': len(train), 'variables': len(variables),
                      'max_psi_edad_previo': max(ventanas.values()), 'umbral_edad': umbral_edad,
                      'limite_auc': referencia['desempeno']['limite_auc']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    origen = parser.add_mutually_exclusive_group(required=True)
    origen.add_argument('pset3', type=Path, nargs='?')
    origen.add_argument('--procesados', type=Path)
    parser.add_argument('--pliegues', type=Path)
    parser.add_argument('--out', type=Path, default=Path('data/monitoreo/referencia_v1.json.gz'))
    args = parser.parse_args()
    if args.procesados and not args.pliegues:
        parser.error('--procesados requiere --pliegues')
    data = args.procesados or args.pset3 / 'data/processed'
    cv_path = args.pliegues or args.pset3 / 'outputs/csvs/14_folds.csv'
    preparar(data, cv_path, args.out)
