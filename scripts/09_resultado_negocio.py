"""Reconstruct the historical business comparison and render its figures."""

import argparse
from importlib import import_module
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np
import pandas as pd

auditoria = import_module('08_auditar_subgrupos')
KEY, Y, V, F = auditoria.KEY, auditoria.Y, auditoria.V, auditoria.F
ESCENARIOS = {
    'modelo_eur': ('Modelo', '#0a766c', 'o'),
    'heuristica_eur': ('Heurística', '#355fa0', 's'),
    'sin_revision_eur': ('Sin revisión', '#6a7683', '^'),
}
TINTA = '#172433'
SECUNDARIO = '#4b5968'
EXCESO = '#a34724'


def resultado(pset, data, inventario):
    referencia, vocabulario = auditoria.vocabulario(Path('tests/fixtures'))
    origen = pset / 'data/processed/08_dataset_modelo.csv'
    assert auditoria.replay.evaluacion.digest(origen) == referencia['dataset_sha256']
    meta = pd.read_csv(origen, usecols=KEY + list(vocabulario), low_memory=False)
    historico, cierres = auditoria.replay.cargar(data, 'historico')
    d = historico.merge(meta, on=KEY, how='left', validate='one_to_one', indicator=True)
    assert d['_merge'].eq('both').all()
    rechazo = pd.concat([d[c].notna() & ~d[c].isin(cat) for c, cat in vocabulario.items()], axis=1).any(axis=1)
    validas = d.loc[~rechazo].copy()
    lotes = d.groupby('lote').size().to_frame('fichas')
    lotes['predicciones'] = validas.groupby('lote').size().reindex(lotes.index, fill_value=0)
    lotes['rechazos'] = lotes.fichas - lotes.predicciones
    lotes['madurez'] = d.groupby('lote')['FECHA_ESPERADA'].max()
    for origen, destino in (('revision_prioritaria', 'revisiones_modelo'), ('alerta_heuristica', 'revisiones_heuristica')):
        lotes[destino] = validas.groupby('lote')[origen].sum().reindex(lotes.index, fill_value=0).astype(int)

    evaluadas = validas.loc[validas[Y].notna()].copy()
    perdida = (evaluadas[V] - evaluadas[F]).clip(lower=0) * evaluadas[Y]
    evaluadas['sin_revision_eur'] = perdida
    evaluadas['modelo_eur'] = perdida.where(evaluadas.revision_prioritaria.eq(0), 0)
    evaluadas['heuristica_eur'] = perdida.where(evaluadas.alerta_heuristica.eq(0), 0)
    por_lote = evaluadas.groupby('lote')
    lotes = lotes.join(por_lote[list(ESCENARIOS)].sum())
    lotes['evaluadas'] = por_lote.size().reindex(lotes.index, fill_value=0).astype(int)
    lotes['estado_etiquetas'] = np.select(
        [lotes.madurez.le(cierres.max()), lotes.evaluadas.gt(0)], ['completa', 'parcial'], default='sin etiquetas',
    )
    lotes['reduccion_vs_heuristica'] = 1 - lotes.modelo_eur / lotes.heuristica_eur.replace(0, np.nan)
    lotes['reduccion_vs_sin_revision'] = 1 - lotes.modelo_eur / lotes.sin_revision_eur.replace(0, np.nan)
    lotes['diferencia_revisiones'] = lotes.revisiones_modelo - lotes.revisiones_heuristica

    esperado = pd.read_csv(inventario).query('escenario == "historico"').set_index('lote')
    assert esperado['campana'].nunique() == esperado['run_id'].nunique() == esperado['version'].nunique() == 1
    assert esperado['run_id'].iat[0] == referencia['run_id'] and esperado['version'].iat[0] == referencia['version']
    for c, k in (('fichas', 'solicitudes'), ('predicciones', 'predicciones'), ('rechazos', 'rechazos')):
        assert lotes[c].equals(esperado[k]), c
    ultimo = data / f"kestra_{esperado['campana'].iat[0]}" / f'{lotes.index[-1]}.json'
    informe = json.loads(ultimo.read_text())
    medidas = pd.DataFrame(informe['desempeno_por_cohorte']).set_index('lote')
    pd.testing.assert_index_equal(lotes.loc[lotes.evaluadas.gt(0)].index, medidas.index)
    comparables = lotes.loc[medidas.index]
    assert comparables.evaluadas.equals(medidas.n)
    for c, k in (('modelo_eur', 'perdida_modelo'), ('heuristica_eur', 'perdida_heuristica')):
        np.testing.assert_allclose(comparables[c], medidas[k], rtol=0, atol=.01)
    lotes.insert(0, 'version', referencia['version'])
    lotes.insert(1, 'run_id', referencia['run_id'])
    return lotes


def entero(x):
    return f'{x:,.0f}'.replace(',', '.')


def preparar_figura(titulo, subtitulo, pie, area, coordenada='y'):
    fig = plt.figure(figsize=(12, 6.75), facecolor='white')
    fig.text(.085, .91, titulo, fontsize=25, fontweight='bold', color=TINTA)
    fig.text(.085, .85, subtitulo, fontsize=13.5, color=SECUNDARIO)
    fig.text(.085, .045, pie, fontsize=10.5, color=SECUNDARIO)
    ax = fig.add_axes(area)
    for borde in ax.spines.values():
        borde.set_visible(False)
    ax.tick_params(axis='both', length=0, labelsize=11, colors=SECUNDARIO)
    ax.grid(axis=coordenada, color='#dee5e9', linewidth=.8)
    ax.set_axisbelow(True)
    return fig, ax


def guardar(fig, ruta):
    fig.savefig(ruta, dpi=180, facecolor='white')
    plt.close(fig)


def acumulado(lotes, ruta):
    totales = lotes[list(ESCENARIOS)].sum() / 1_000_000
    fig, ax = preparar_figura(
        'Depreciación no alertada por procedimiento',
        'Campaña histórica · 63.011 fichas evaluadas al cierre simulado',
        'Millones de euros de valor de mercado · Fuente: replay histórico del champion v1',
        [.20, .19, .68, .57], coordenada='x',
    )
    for i, (col, (nombre, color, _)) in enumerate(ESCENARIOS.items()):
        valor = totales[col]
        ax.barh(i, valor, height=.53, color=color)
        ax.annotate(entero(valor), (valor, i), xytext=(10, 0), textcoords='offset points',
                    color=TINTA, va='center', fontsize=15, fontweight='bold')
    ax.set_yticks(range(3), [etiqueta for etiqueta, _, _ in ESCENARIOS.values()])
    ax.invert_yaxis()
    ax.set_xlim(0, totales.max() * 1.16)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: entero(x)))
    guardar(fig, ruta)


def por_cohorte(lotes, ruta):
    fig, ax = preparar_figura(
        'Exposición no alertada por trimestre',
        'Cohortes de predicción · Cierre simulado del 12 de junio de 2026',
        'Valoraciones de mercado del replay histórico · Los puntos huecos usan etiquetas parciales.',
        [.09, .22, .865, .55],
    )
    x = np.arange(len(lotes))
    completa = lotes.estado_etiquetas.eq('completa')
    parcial = lotes.estado_etiquetas.eq('parcial')
    pendientes = lotes.evaluadas.eq(0)
    for (col, (nombre, color, marca)), desplazamiento in zip(ESCENARIOS.items(), (-.15, 0, .15), strict=True):
        serie = lotes[col] / 1_000_000
        ax.plot(x, serie.where(completa), color=color, marker=marca, markersize=6, linewidth=2.4, label=nombre)
        ax.scatter(x[parcial]+desplazamiento, serie[parcial], marker=marca, facecolors='white',
                   edgecolors=color, s=48, linewidths=1.6, clip_on=False)
    for i in x[parcial]:
        ax.axvspan(i - .5, i + .5, color='#fff0cd', alpha=.67, zorder=0)
        ax.text(i, .92, 'Parcial', transform=ax.get_xaxis_transform(), ha='center', fontsize=10, color='#785422')
    if pendientes.any():
        ax.axvspan(x[pendientes][0] - .5, x[-1] + .5, color='#edf1f4', zorder=0)
        ax.text(.5 * (x[pendientes][0] + x[-1]), .48, 'Sin etiquetas definitivas',
                transform=ax.get_xaxis_transform(), ha='center', fontsize=12, color=SECUNDARIO)
    maximo = lotes.sin_revision_eur.max() / 1_000_000
    ax.set(xlim=(-.45, x[-1]+.55), ylim=(0, maximo * 1.10))
    ax.set_xticks(x, lotes.index, rotation=28, ha='right')
    ax.set_ylabel('Millones de euros', fontsize=11.5, color=SECUNDARIO)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda val, _: entero(val)))
    ax.legend(loc='upper left', ncol=3, frameon=False, labelcolor=TINTA, fontsize=10.5)
    guardar(fig, ruta)


def carga(lotes, ruta):
    diferencia = lotes.diferencia_revisiones
    extra = diferencia.sum() / lotes.revisiones_heuristica.sum()
    porcentaje = f'{extra:+.2%}'.replace('.', ',')
    fig, ax = preparar_figura(
        'Carga de revisión frente a la heurística',
        f'{entero(lotes.revisiones_modelo.sum())} revisiones con el modelo frente a '
        f'{entero(lotes.revisiones_heuristica.sum())} con la heurística · {porcentaje}',
        'Diferencia sobre todas las fichas puntuadas · La capacidad de referencia equivale a cero.',
        [.09, .22, .865, .55],
    )
    x = np.arange(len(lotes))
    ax.bar(x, diferencia, width=.58, color=np.where(diferencia.gt(0), EXCESO, '#0a766c'))
    ax.axhline(0, color='#425064', linewidth=1)
    for i, valor in enumerate(diferencia):
        ax.annotate(f'{valor:+d}', (i, valor), xytext=(0, 7 if valor >= 0 else -7),
                    textcoords='offset points', va='bottom' if valor >= 0 else 'top', ha='center',
                    color=TINTA, fontsize=9.5)
    ax.set_xticks(x, lotes.index, rotation=28, ha='right')
    ax.set_ylabel('Revisiones adicionales', fontsize=11.5, color=SECUNDARIO)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
    ax.set_ylim(diferencia.min()-135, diferencia.max()+170)
    guardar(fig, ruta)


def ensayo_reentrenamiento(csv, ruta):
    filas = pd.read_csv(csv).set_index('rol').loc[['heuristica','champion','challenger']]
    confirmado = filas.iloc[0]
    fig, ax = preparar_figura(
        'Comparación tras el reentrenamiento',
        f"Deriva conceptual inducida · Cohorte {confirmado.cohorte_reservada} · Cierre {confirmado.cierre_simulado}",
        f"{confirmado.resolucion.capitalize()} · Versión en servicio en la copia v{int(confirmado.version_en_servicio)}",
        [.18, .21, .32, .54], coordenada='x',
    )
    otra = fig.add_axes([.59, .21, .33, .54])
    for borde in otra.spines.values():
        borde.set_visible(False)
    otra.set_axisbelow(True)
    otra.grid(axis='x', color='#dee5e9', linewidth=.8)
    otra.tick_params(axis='both', length=0, labelsize=11, colors=SECUNDARIO)
    otra.set_yticks([])
    colores = ['#6a7683', '#0a766c', '#355fa0']
    nombres = ['Heurística', f"Champion v{int(filas.at['champion','version'])}",
               f"Challenger v{int(filas.at['challenger','version'])}"]
    ax.set_yticks(range(3), nombres)
    for eje, serie, etiqueta, decimales in (
        (ax, filas.perdida_no_alertada / 1_000_000, 'Depreciación sin alertar (M€)', 2),
        (otra, filas.revisiones, 'Revisiones en la cohorte reservada', 0),
    ):
        eje.barh(range(3), serie, height=.52, color=colores)
        eje.set(ylim=(2.6,-.6), xlim=(0,serie.max()*1.21))
        eje.xaxis.set_major_locator(MaxNLocator(nbins=4))
        eje.xaxis.set_major_formatter(FuncFormatter(lambda x, _: entero(x)))
        eje.set_xlabel(etiqueta, fontsize=11.5, color=SECUNDARIO)
        for i, valor in enumerate(serie):
            texto = f'{valor:,.{decimales}f}'.translate(str.maketrans(',.','.,'))
            eje.annotate(texto, (valor,i), xytext=(6,0), textcoords='offset points',
                         va='center', color=TINTA, fontsize=10.5)
    guardar(fig,ruta)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pset3', type=Path)
    parser.add_argument('--datos', type=Path, default=Path('data/simulacion'))
    parser.add_argument('--inventario', type=Path, default=Path('outputs/csvs/05_lotes_kestra.csv'))
    parser.add_argument('--salida', type=Path, default=Path('outputs'))
    parser.add_argument('--comparacion-demo', type=Path)
    args = parser.parse_args()
    lotes = resultado(args.pset3, args.datos, args.inventario)
    figuras, csvs = args.salida / 'figs', args.salida / 'csvs'
    figuras.mkdir(parents=True, exist_ok=True)
    csvs.mkdir(parents=True, exist_ok=True)
    lotes.to_csv(csvs / '09_resultado_negocio.csv')
    acumulado(lotes, figuras / '09_exposicion_total.png')
    por_cohorte(lotes, figuras / '09_exposicion_por_cohorte.png')
    carga(lotes, figuras / '09_carga_de_revision.png')
    if args.comparacion_demo:
        ensayo_reentrenamiento(args.comparacion_demo, figuras / '09_reentrenamiento_demo.png')
