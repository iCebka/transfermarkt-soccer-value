"""Backtest retraining triggers on archived predictions and mature outcomes."""

import argparse
from importlib import import_module
import json
from pathlib import Path

import pandas as pd

evaluacion = import_module('05_evaluar_historico')
referencia = import_module('06_preparar_referencia')
KEY, Y, V, F = evaluacion.KEY, evaluacion.Y, evaluacion.V, evaluacion.F
SCENARIOS = ('historico', 'control_aleatorio', 'deriva_datos', 'deriva_concepto')
SIGNALS = ('roc_auc', 'average_precision', 'brier', 'reduccion_no_alertada')


def cargar(root, scenario):
    source_dir = root / ('historico' if scenario == 'historico' else f'escenarios/{scenario}')
    source_path = source_dir / 'manifest.json'
    source = json.loads(source_path.read_text())
    pred_dir = root / f'predicciones_{scenario}'
    pred = json.loads((pred_dir / 'manifest.json').read_text())
    assert pred['source_manifest_sha256'] == evaluacion.digest(source_path)
    assert pred['dataset_sha256'] == source['dataset_sha256']
    assert pred['scenario'] == source['escenario'] == scenario
    assert pred['model']['run_id'] == referencia.RUN_ID

    predicciones, etiquetas = [], []
    for lote, resultado in zip(source['lotes'], pred['periods'], strict=True):
        assert all(lote[k] == resultado[k] for k in ('lote', 'inicio', 'cierre'))
        x = evaluacion.read_csv(pred_dir / resultado['predicciones'], resultado['predicciones_sha256'])
        assert len(x) == resultado['n'] and x['lote'].eq(lote['lote']).all()
        assert x['run_id'].eq(referencia.RUN_ID).all() and x['estado'].eq('ok').all()
        assert x['policy_hash'].eq(pred['model']['policy_hash']).all()
        x['FECHA_ESPERADA'] = pd.to_datetime(x['VALUATION_DATE']) + pd.DateOffset(months=12) + pd.Timedelta(days=90)
        predicciones.append(x)
        y = evaluacion.read_csv(source_dir / lote['resultados'], lote['resultados_sha256'])
        evaluacion.validate_release(y, lote['inicio'], lote['cierre'])
        etiquetas.append(y)
    datos = pd.concat(predicciones, ignore_index=True).merge(
        pd.concat(etiquetas, ignore_index=True), on=KEY, how='outer', validate='one_to_one', indicator=True,
    )
    cierres = pd.to_datetime([lote['cierre'] for lote in source['lotes']])
    assert datos['_merge'].ne('right_only').all()
    assert datos['_merge'].eq('both').equals(datos['FECHA_ESPERADA'].le(cierres.max()))
    conocidas = datos['estado_resultado'].eq('etiquetada')
    assert datos.loc[conocidas, Y].eq(
        (100 * datos.loc[conocidas, F] <= 70 * datos.loc[conocidas, V]).astype(int),
    ).all()
    return datos.drop(columns='_merge'), cierres


def cohortes(datos, cierres):
    filas = []
    for lote, grupo in datos.groupby('lote'):
        madurez = grupo['FECHA_ESPERADA'].max()
        cierres_posibles = cierres[cierres >= madurez]
        if cierres_posibles.empty:
            continue
        assert grupo['FECHA_MADUREZ'].notna().all()
        fila = next(f for f in evaluacion.metrics(grupo) if f['politica'] == 'priorizacion')
        fila['evaluable'] = fila['n'] >= 500 and min(fila['positivos'], fila['n'] - fila['positivos']) >= 50
        filas.append(dict(lote=lote, cierre=cierres_posibles[0].date().isoformat(),
                          madurez=madurez.date().isoformat(), **fila))
    return pd.DataFrame(filas).set_index('lote')


def escenarios(root):
    datos = {scenario: cargar(root, scenario) for scenario in SCENARIOS}
    comparaciones = {nombre: cohortes(*contenido) for nombre, contenido in datos.items()}
    historico, cierres = datos['historico']
    concepto = datos['deriva_concepto'][0]
    campos_fijos = KEY + ['probabilidad', 'FECHA_MADUREZ', 'revision_prioritaria', 'alerta_heuristica']
    pd.testing.assert_frame_equal(historico[campos_fijos], concepto[campos_fijos], check_exact=False,
                                  rtol=0, atol=1e-12)
    cambio = concepto[F] - historico[F]
    for caida in (10, 20, 35, 50):
        for duracion, poblacion in (('persistente', historico[F].notna()), ('aislado', historico['lote'].eq('2023Q4'))):
            alterado = historico.copy()
            alterado[F] += (caida / 50) * cambio.where(poblacion, 0)
            validas = alterado['estado_resultado'].eq('etiquetada')
            alterado.loc[validas, Y] = (100 * alterado.loc[validas, F] <= 70 * alterado.loc[validas, V]).astype(int)
            resultado = cohortes(alterado, cierres)
            comparaciones[f'{duracion}_{caida}'] = resultado
            if caida == 50 and duracion == 'persistente':
                pd.testing.assert_frame_equal(resultado, comparaciones['deriva_concepto'], rtol=1e-10)
    return comparaciones, cierres


def primer_cierre(datos, evento, consecutivas):
    periodos = pd.PeriodIndex(datos.index, freq='Q')
    rango = pd.period_range(periodos.min(), periodos.max(), freq='Q')
    malas = (datos['evaluable'] & evento).set_axis(periodos).reindex(rango, fill_value=False)
    cumple = malas.rolling(consecutivas).sum().eq(consecutivas)
    primero = cumple[cumple].first_valid_index()
    return datos.at[str(primero), 'cierre'] if primero is not None else ''


def calendario(datos, cierres):
    filas = []
    previo = cierres.min()
    for anio in range(cierres.min().year + 1, cierres.max().year + 1):
        corte = pd.Timestamp(anio, 6, 30)
        ventana = pd.to_datetime(datos['cierre']).between(previo, corte, inclusive='right')
        nuevas = datos.index[ventana & datos['evaluable']].tolist()
        estado = 'fuera_del_snapshot' if corte > cierres.max() else 'revisar' if nuevas else 'sin_cohortes_nuevas'
        filas.append(dict(corte=corte.date().isoformat(), estado=estado,
                          cohortes_nuevas=';'.join(nuevas) if corte <= cierres.max() else ''))
        previo = corte
    return pd.DataFrame(filas)


def main(pset, root, out):
    cv = pd.read_csv(pset / 'outputs/csvs/14_folds.csv').query('id == @referencia.ID_CV').set_index('fold')
    negocio = pd.read_csv('outputs/csvs/04_umbrales_folds.csv').query(
        'modelo == @referencia.ID_CV and politica == "economica_oof"',
    ).set_index('fold')
    assert sorted(cv.index) == sorted(negocio.index) == [2018, 2019, 2020, 2021]
    cv = cv.join(negocio[['reduccion_no_alertada']])[list(SIGNALS)]
    umbrales = pd.DataFrame({'media': cv.mean(), 'sd': cv.std()})
    comparaciones, cierres = escenarios(root)
    filas = []
    for nombre, datos in comparaciones.items():
        for metrica, ref in umbrales.iterrows():
            for k in (1, 1.5, 2, 2.5, 3):
                umbral = ref['media'] + (k if metrica == 'brier' else -k) * ref['sd']
                evento = datos[metrica].gt(umbral) if metrica == 'brier' else datos[metrica].lt(umbral)
                for n in (1, 2, 3):
                    filas.append((nombre, metrica, k, umbral, n,
                                  int((datos['evaluable'] & evento).sum()), primer_cierre(datos, evento, n)))
        for metrica, umbral, evento in (
            ('reduccion_50', 0.50, datos['reduccion_no_alertada'].lt(0.5)),
            ('exceso_revision', 0, datos['n_alertas'].gt(datos['n_alertas_heuristica'])),
        ):
            for n in (1, 2, 3):
                filas.append((nombre, metrica, None, umbral, n,
                              int((datos['evaluable'] & evento).sum()), primer_cierre(datos, evento, n)))
    out.mkdir(parents=True, exist_ok=True)
    cv.to_csv(out / 'pliegues.csv')
    umbrales.to_csv(out / 'referencias.csv')
    pd.concat(comparaciones, names=['escenario']).to_csv(out / 'cohortes.csv')
    pd.DataFrame(filas, columns=['escenario', 'metrica', 'k_sd', 'umbral', 'consecutivas',
                                 'cohortes_fuera_de_rango', 'primer_cierre']).to_csv(out / 'disparos.csv', index=False)
    calendario(comparaciones['historico'], cierres).to_csv(out / 'calendario.csv', index=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pset3', type=Path)
    parser.add_argument('--datos', type=Path, default=Path('data/simulacion'))
    parser.add_argument('--out', type=Path, default=Path('data/simulacion/disparadores'))
    args = parser.parse_args()
    main(args.pset3, args.datos, args.out)
