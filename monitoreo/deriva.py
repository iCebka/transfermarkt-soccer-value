"""Shared training bins and input drift metrics."""

import numpy as np
import pandas as pd


def require(ok, message):
    if not ok:
        raise ValueError(message)


def numeric(s):
    a = pd.to_numeric(s, errors='raise').to_numpy(dtype=float, na_value=np.nan)
    require(not np.isinf(a).any(), f'Infinite values: {s.name}')
    return a


def fit_bins(s, categorical):
    if categorical:
        counts = s.dropna().astype(str).value_counts()
        # Pool rare categories; retain a distinct unseen category.
        seen = sorted(counts.index.tolist())
        frequent = sorted(counts[counts / len(s) >= .005].index.tolist())
        return dict(kind='categorical', seen=seen, frequent=frequent,
                    labels=['missing', 'other_seen', 'unseen'] + ['value:' + c for c in frequent])
    a = numeric(s)
    nz = a[np.isfinite(a) & (a != 0)]
    if len(nz):
        cuts = np.unique(np.quantile(nz, np.arange(1, 10)/10)).tolist()
    else:
        cuts = []
    unique = np.unique(nz)
    if len(unique) <= 10:
        values = unique.tolist()
        return dict(kind='discrete', values=values,
                    labels=['missing', 'zero', 'other_nonzero'] + [f'value:{v}' for v in values])
    return dict(kind='numeric', cuts=cuts,
                labels=['missing', 'zero'] + [f'nonzero_bin_{i}' for i in range(len(cuts)+1)])


def counts(s, spec):
    if spec['kind'] == 'categorical':
        valid = s.notna().to_numpy(); code = np.zeros(len(s), dtype=int)
        values = s[valid].astype(str)
        mapping = {c: i+3 for i,c in enumerate(spec['frequent'])}
        mapped = values.map(mapping)
        code[valid] = np.where(mapped.notna(), mapped.fillna(0), np.where(values.isin(spec['seen']), 1, 2)).astype(int)
    else:
        a = numeric(s); code = np.zeros(len(a), dtype=int)
        code[a == 0] = 1; nz = np.isfinite(a) & (a != 0)
        if spec['kind'] == 'discrete':
            mapping = {v: i+3 for i,v in enumerate(spec['values'])}
            code[nz] = pd.Series(a[nz]).map(mapping).fillna(2).astype(int).to_numpy()
        else:
            code[nz] = 2 + np.searchsorted(spec['cuts'], a[nz], side='right')
    return np.bincount(code, minlength=len(spec['labels']))


def psi(a, b):
    # Fixed symmetric floor and renormalization (independent of sample size).
    require(a.sum()>0 and b.sum()>0, 'Empty PSI population')
    p = np.maximum(a/a.sum(), 1e-4); p /= p.sum()
    q = np.maximum(b/b.sum(), 1e-4); q /= q.sum()
    return float(np.sum((q-p)*np.log(q/p)))


def prueba_categorica(train, actual):
    from scipy.stats import chi2_contingency

    tabla = np.vstack([train, actual])
    tabla = tabla[:, tabla.sum(axis=0) > 0]
    if tabla.shape[1] < 2 or np.any(tabla.sum(axis=1) == 0):
        return None, None
    esperadas = tabla.sum(axis=1)[:, None] * tabla.sum(axis=0) / tabla.sum()
    raras = (esperadas < 5).any(axis=0)
    if raras.any():
        tabla = np.column_stack([tabla[:, ~raras], tabla[:, raras].sum(axis=1)])
        minimo = tabla.sum(axis=1).min() * tabla[:, -1].sum() / tabla.sum()
        if minimo < 5 and tabla.shape[1] > 2:
            suplente = int(tabla[:, :-1].sum(axis=0).argmin())
            tabla[:, suplente] += tabla[:, -1]
            tabla = tabla[:, :-1]
    esperadas = tabla.sum(axis=1)[:, None] * tabla.sum(axis=0) / tabla.sum()
    if tabla.shape[1] < 2 or (esperadas < 5).any():
        return None, None
    estadistico, p, _, _ = chi2_contingency(tabla, correction=False)
    return float(estadistico), float(p)


def perfil(fichas, referencia):
    from scipy.stats import ks_2samp

    frame = pd.DataFrame.from_records(fichas)
    detalle = []
    for columna, ref in referencia['variables'].items():
        serie = frame[columna]
        actual = counts(serie, ref['bins'])
        registro = {
            'feature': columna, 'psi': psi(np.asarray(ref['conteos']), actual),
            'faltantes': int(actual[0]), 'fuera_rango': None, 'desconocidas': None,
            'estadistico': None, 'p': None, 'prueba': None,
        }
        if ref['bins']['kind'] == 'categorical':
            registro['desconocidas'] = int(actual[2])
            registro['prueba'] = 'chi-cuadrado'
            registro['estadistico'], registro['p'] = prueba_categorica(ref['conteos'], actual)
        else:
            valores = numeric(serie.dropna())
            if ref['rango'] is not None:
                minimo, maximo = ref['rango']
                registro['fuera_rango'] = int(((valores < minimo) | (valores > maximo)).sum())
            registro['prueba'] = 'KS'
            if len(valores) and ref['muestra_ks']:
                resultado = ks_2samp(ref['muestra_ks'], valores, method='asymp')
                if np.isfinite(resultado.pvalue):
                    registro['estadistico'] = float(resultado.statistic)
                    registro['p'] = float(resultado.pvalue)
        registro['porcentaje_faltantes'] = 100 * registro['faltantes'] / len(frame)
        detalle.append(registro)
    return detalle
