"""Train, compare and resolve a traced retraining request from Kestra."""

import argparse
from datetime import date
import gzip
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.error import URLError

import mlflow
from mlflow.models import infer_signature
from api.politica import TAG
from monitoreo import eventos
from src import reentrenar as datos
from src.pipeline import entradas

replay = import_module('05_replay_snowflake')
gestion = import_module('04_gestion_versiones')
referencia = import_module('06_preparar_referencia')
ROOT = Path('/workspace/project/data/reentrenamiento')
REFS = Path('/workspace/referencias')
ACTIVO = os.getenv('ENV_REENTRENAR_ACTIVO', 'false') == 'true'


def conexion(contexto):
    demo = contexto['escenario'] == 'deriva_concepto'
    if not demo and not ACTIVO:
        raise ValueError('Active Registry writes require REENTRENAR_ACTIVO=true')
    uri = 'http://mlflow-demo:5000' if demo else 'http://mlflow:5000'
    api = 'http://api-demo:8000' if demo else 'http://api:8000'
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    return mlflow.MlflowClient(), uri, api


def calendario(c, cierre, ejecucion):
    if not ACTIVO:
        return None, None
    fecha = date.fromisoformat(cierre[:10])
    if (fecha.month, fecha.day) != (6, 30):
        raise ValueError('The seasonal review closes on June 30')
    cliente, _, _ = conexion({'escenario':'historico'})
    champion = gestion.by_alias(cliente, 'champion')
    c.execute("""SELECT TO_JSON(DETALLE) FROM SIMULACION.MONITOREO WHERE TIPO='lote'
        AND ESCENARIO='historico' AND RUN_ID=%s AND VERSION_MODELO=%s AND FECHA_CORTE<=%s
        AND DETALLE:completo::BOOLEAN ORDER BY FECHA_CORTE DESC, ACTUALIZADO_EN DESC LIMIT 1""",
        (champion['run_id'], champion['version'], fecha))
    row = c.fetchone()
    if not row:
        return None, None
    resumen = json.loads(row[0])
    candidatas = [fila for fila in resumen['cohortes'] if fila['estado'] == 'evaluable'
                  and datos.limites(fila['lote'])[0] > date.fromisoformat(champion['training_cutoff'])]
    if not candidatas:
        return None, None
    reserva = candidatas[-1]['lote']
    contexto = {k: resumen[k] for k in ('campana', 'escenario', 'lote', 'version', 'run_id')}
    contexto.update(corte=str(fecha), motivo='calendario', reserva=reserva, ejecucion_origen=ejecucion,
                    origen='company.team.reentrenamiento/cierre_temporada', snapshot=resumen['referencia']['dataset'])
    return eventos.identificador(contexto['campana'], contexto['escenario'], contexto['run_id'], reserva), contexto


def salida(**resultados):
    print('::' + json.dumps({'outputs': resultados}, ensure_ascii=False) + '::', flush=True)


def registrar_modelo(cliente, solicitud, contexto, champion, train, hash_entrenamiento):
    nombre = gestion.NAME
    exp = cliente.get_run(champion['run_id']).info.experiment_id
    corridas = cliente.search_runs([exp], filter_string=f"tags.solicitud = '{solicitud}'")
    completas = [r for r in corridas if r.info.status == 'FINISHED' and r.data.tags.get('model_uri')]
    gestion.require(len(completas) <= 1, 'Duplicated finished training runs')
    muestra = entradas(train.sample(min(128, len(train)), random_state=42))
    inicio, _ = datos.limites(contexto['reserva'])
    tags = {
        'fase':'reentrenamiento', 'solicitud':solicitud, 'motivo':contexto['motivo'],
        'champion_run_id':champion['run_id'], 'champion_version':champion['version'],
        'corte_simulado':contexto['corte'], 'reserva':contexto['reserva'], 'feature_set':'CORE',
        'entrenamiento_sha256':hash_entrenamiento, 'snapshot':contexto['snapshot'],
        'escenario':contexto['escenario'],
    }
    if completas:
        run = completas[0]
        gestion.require(all(run.data.tags.get(k) == v for k, v in tags.items()), 'Stored training provenance differs')
        run_id, artefacto = run.info.run_id, run.data.tags['model_uri']
    else:
        parent = mlflow.sklearn.load_model(f'models:/{nombre}/{champion["version"]}')
        modelo = datos.ajustar(parent, train)
        with mlflow.start_run(experiment_id=exp, run_name=f'reentrenamiento_{contexto["reserva"]}', tags=tags) as run:
            run_id = run.info.run_id
            mlflow.log_params(modelo.named_steps['modelo'].get_params())
            mlflow.log_metric('filas_entrenamiento', len(train))
            info = mlflow.sklearn.log_model(
                modelo, name='modelo', signature=infer_signature(muestra, modelo.predict(muestra)),
                code_paths=[str(Path(__file__).resolve().parents[1] / 'src')],
                pip_requirements=['mlflow==3.18.0','scikit-learn==1.9.1','pandas==3.0.5','numpy==2.5.3'],
                skops_trusted_types=['numpy.dtype', 'sklearn.tree._tree.Tree', 'src.pipeline.a_float32'],
            )
            artefacto = info.model_uri
            mlflow.set_tag('model_uri', artefacto)
    versiones = [v for v in cliente.search_model_versions(f"name = '{nombre}'")
                 if v.tags.get('pset4.solicitud') == solicitud]
    gestion.require(len(versiones) <= 1, 'Duplicated candidate versions')
    v = versiones[0] if versiones else mlflow.register_model(
        artefacto, nombre, tags={'pset4.solicitud':solicitud, 'feature_set':'CORE',
                                 'pset4.training_cutoff':str(inicio), 'pset4.snapshot':contexto['snapshot']})
    gestion.require(v.run_id == run_id and v.status == 'READY', 'Candidate not ready or wrong run')
    politica = {
        **{k: champion['policy'][k] for k in (
            'schema_version','model_name','comparison','economic_score','probability_threshold',
            'economic_threshold_eur','cv_reduction_sd',
        )},
        'model_version':str(v.version), 'run_id':run_id, 'policy_parent':champion['policy_hash'],
        'cv_source_run_id':champion['policy'].get('cv_source_run_id', champion['run_id']),
    }
    raw = json.dumps(politica, sort_keys=True, allow_nan=False)
    actual = cliente.get_model_version(nombre, v.version).tags.get(TAG)
    if actual is None:
        cliente.set_model_version_tag(nombre, v.version, TAG, raw)
    else:
        gestion.require(actual == raw, 'Existing candidate policy differs')
    gestion.model_info(cliente, v.version)
    info = mlflow.models.get_model_info(f'models:/{nombre}/{v.version}')
    gestion.require(info.signature.inputs.input_names() == list(muestra), 'Candidate feature signature differs')
    gestion.require(gestion.identity(gestion.by_alias(cliente,'champion')) == gestion.identity(champion),
                    'Champion changed during training')
    cliente.set_registered_model_alias(nombre, 'challenger', v.version)
    return run_id


def resumen(informe):
    m, d = informe['metrics'], informe['decision']
    return dict(
        n=m['n'], champion=informe['champion']['version'], challenger=informe['challenger']['version'],
        champion_loss=m['champion']['loss'], challenger_loss=m['challenger']['loss'],
        champion_reviews=m['champion']['alerts'], challenger_reviews=m['challenger']['alerts'],
        heuristic_reviews=m['heuristic_alerts'], mejora=d['improvement'], margen=d['required_margin'],
        champion_reduction=d['champion_reduction'], challenger_reduction=d['challenger_reduction'],
        controles=d['checks'], elegible=d['eligible'],
    )


def mostrar(informe, solicitud, hash_informe):
    r = resumen(informe)
    def porcentaje(x):
        return 'Indefinida' if x is None else f'{100*x:.2f} %'
    mejora = 'Indefinida' if r['mejora'] is None else f"{100*r['mejora']:+.4f} pp"
    controles = {'defined_business_metric':'métrica económica definida',
                 'improvement_exceeds_cv_sd':'supera el margen de CV',
                 'within_heuristic_capacity':'respeta la capacidad de la heurística',
                 'no_extra_reviews_vs_champion':'respeta la carga del champion'}
    conteo = f"{r['n']:,}".replace(',', '.')
    texto = f"""# Comparación de modelos

Solicitud `{solicitud}`. Cohorte reservada `{informe['contexto']['reserva']}` con {conteo} etiquetas definitivas.

| Modelo | Depreciación sin alertar (EUR) | Reducción frente a heurística | Revisiones |
| --- | ---: | ---: | ---: |
| Champion v{r['champion']} | {r['champion_loss']:.2f} | {porcentaje(r['champion_reduction'])} | {r['champion_reviews']} |
| Challenger v{r['challenger']} | {r['challenger_loss']:.2f} | {porcentaje(r['challenger_reduction'])} | {r['challenger_reviews']} |

Mejora del challenger {mejora}. Margen requerido {100*r['margen']:.2f} pp.
La heurística asignó {r['heuristic_reviews']} revisiones.

""" + '\n'.join(f"- {controles[k]}: {'sí' if v else 'no'}" for k,v in r['controles'].items())
    texto += '\n\n' + ('Candidato elegible para aprobación.' if r['elegible'] else 'Candidato fuera de la regla de promoción.') + '\n'
    Path('comparacion.md').write_text(texto)
    Path('comparacion.json').write_text(json.dumps(informe, ensure_ascii=False, indent=2, sort_keys=True)+'\n')
    gestion.require(gestion.digest(Path('comparacion.json')) == hash_informe, 'Report integrity check failed')
    print(texto, flush=True)
    salida(pendiente=True, solicitud=solicitud, elegible=r['elegible'])


def preparar(c, args):
    if args.solicitud:
        solicitud = args.solicitud
        gestion.require(len(solicitud)==24 and all(x in '0123456789abcdef' for x in solicitud), 'Invalid request identifier')
        ctx = eventos.leer(c, solicitud, 'DETECTADO')
        gestion.require(ctx is not None, 'Unknown retraining request')
        if ctx['escenario'] != 'deriva_concepto' and not ACTIVO:
            salida(pendiente=False)
            return
    else:
        solicitud, ctx = calendario(c, args.cierre, args.ejecucion)
        if ctx is None:
            salida(pendiente=False)
            return
        eventos.registrar(c, solicitud, 'DETECTADO', ctx)
    if eventos.leer(c, solicitud, 'VERIFICADO'):
        salida(pendiente=False)
        return
    eventos.registrar(c, solicitud, 'RECIBIDO', {'ejecucion':args.ejecucion, 'origen':ctx['ejecucion_origen']})
    previo = eventos.leer(c, solicitud, 'COMPARADO')
    if previo:
        eventos.publicar(c, solicitud, ctx, 'pendiente de aprobación', resumen(previo['informe']))
        mostrar(previo['informe'], solicitud, previo['sha256'])
        return
    cliente, uri, _ = conexion(ctx)
    champion = gestion.by_alias(cliente, 'champion')
    gestion.require(champion['run_id'] == ctx['run_id'] and int(champion['version']) == ctx['version'],
                    'The triggering model is no longer champion')
    inicio, fin = datos.limites(ctx['reserva'])
    gestion.require(inicio >= date.fromisoformat(champion['training_cutoff']), 'Champion saw the reserved quarter')
    holdout = datos.reserva(c, ctx)
    train = datos.dataset(ROOT, ctx['snapshot'], ctx['reserva'])
    gestion.require(train[datos.KEY].assign(VALUATION_DATE=train.VALUATION_DATE.dt.strftime('%Y-%m-%d'))
                    .merge(holdout[datos.KEY], on=datos.KEY).empty, 'Training and evaluation keys overlap')
    training_keys = sha256(train[datos.KEY].to_csv(index=False).encode()).hexdigest()
    eventos.registrar(c, solicitud, 'ENTRENANDO', dict(ejecucion=args.ejecucion, filas=len(train),
                     hasta=str(train.VALUATION_DATE.max().date()), madurez_max=str(train.FECHA_MADUREZ.max().date()),
                     sha256_claves=training_keys))
    run = registrar_modelo(cliente, solicitud, ctx, champion, train, training_keys)
    eventos.registrar(c, solicitud, 'CANDIDATO_REGISTRADO',
                      dict(ejecucion=args.ejecucion, version=gestion.by_alias(cliente,'challenger')['version'],run_id=run))
    holdout.to_csv('evaluacion.csv', index=False)
    informe = gestion.compare(cliente, uri, Path('evaluacion.csv'), str(inicio), str(fin), ctx['corte'])
    informe.update(contexto=ctx, filas_entrenamiento=len(train))
    if informe['decision']['eligible']:
        version = informe['challenger']['version']
        destino = REFS / ('demo' if ctx['escenario']=='deriva_concepto' else 'activo')
        ref_activa = destino / f"referencia_v{champion['version']}.json.gz"
        if not ref_activa.exists():
            ref_activa = Path(f"/workspace/project/data/monitoreo/referencia_v{champion['version']}.json.gz")
        with gzip.open(ref_activa, 'rt') as f:
            ref = json.load(f)
        ref.update(version_modelo=int(version), run_id=run, n_train=len(train),
                   split=training_keys, variables=referencia.distribuciones(train))
        destino.mkdir(exist_ok=True)
        temporal = destino / f'referencia_v{version}.tmp'
        with gzip.open(temporal, 'wt') as f:
            json.dump(ref,f,allow_nan=False)
        temporal.replace(destino / f'referencia_v{version}.json.gz')
    informe_txt = json.dumps(informe, ensure_ascii=False, indent=2, sort_keys=True)+'\n'
    sha = sha256(informe_txt.encode()).hexdigest()
    eventos.registrar(c, solicitud, 'COMPARADO', {'ejecucion':args.ejecucion,'sha256':sha,'informe':informe})
    eventos.publicar(c, solicitud, ctx, 'pendiente de aprobación', resumen(informe))
    mostrar(informe, solicitud, sha)


def verificar(api, esperado):
    limite = monotonic()+95
    while monotonic() < limite:
        try:
            meta = replay.api(f'{api}/modelo')
            if (str(meta['version']), meta['run_id'], meta['policy_hash'], meta['respaldo']) == (
                esperado['version'], esperado['run_id'], esperado['policy_hash'], False):
                return {k: meta[k] for k in ('version','run_id','policy_hash','respaldo')}
        except (URLError, TimeoutError):
            pass
        sleep(3)
    raise RuntimeError('The API did not confirm the expected champion')


def resolver(c, args):
    solicitud = args.solicitud
    registrado = eventos.leer(c, solicitud, 'COMPARADO')
    ruta = Path('comparacion.json')
    gestion.require(registrado and registrado['sha256'] == gestion.digest(ruta), 'Review report does not match ledger')
    informe = json.loads(ruta.read_text())
    ctx = informe['contexto']
    cliente, _, api = conexion(ctx)
    gestion.require(args.actor.strip() and args.motivo.strip(), 'Reviewer name and reason are required')
    gestion.require(args.decision in ('aprobar','rechazar'), 'Invalid promotion decision')
    decision = {'actor':args.actor, 'cuenta_kestra':args.cuenta or None, 'hora_kestra':args.hora or None,
                'motivo':args.motivo, 'resolucion':args.decision, 'ejecucion':args.ejecucion,
                'comparacion_sha256':registrado['sha256']}
    anterior = eventos.leer(c, solicitud, 'DECIDIDO')
    gestion.require(anterior in (None,decision), 'Review already recorded with different inputs')
    eventos.registrar(c, solicitud, 'DECIDIDO', decision)
    anterior, candidato = informe['champion'], informe['challenger']
    activo = gestion.by_alias(cliente, 'champion')
    visto = gestion.model_info(cliente,candidato['version'])
    gestion.require(gestion.identity(visto)==candidato, 'Candidate policy changed after comparison')
    promover = args.decision=='aprobar' and informe['decision']['eligible']
    destino = candidato if promover else anterior
    if gestion.identity(activo)==anterior and promover:
        calculado = gestion.decision(activo,visto,informe['metrics'])
        gestion.require(calculado==informe['decision'] and calculado['eligible'], 'Promotion rule rejected candidate')
        gestion.move(cliente, SimpleNamespace(apply=True, actor=args.actor, reason=args.motivo,
                     audit=Path('alias.jsonl')), activo, visto, 'promote', registrado['sha256'])
    gestion.require(gestion.identity(gestion.by_alias(cliente,'champion'))==destino, 'Unexpected champion after decision')
    if promover:
        gestion.require(gestion.identity(gestion.by_alias(cliente,gestion.PREVIOUS))==anterior,
                        'Emergency rollback points to the wrong model')
    estado = 'promovido' if promover else 'rechazado' if args.decision=='rechazar' else 'promoción bloqueada'
    resultado = dict(estado=estado,champion_antes=anterior,champion_despues=destino,**decision)
    eventos.registrar(c, solicitud, 'ALIAS_RESUELTO', resultado)
    resultado['api'] = verificar(api,destino)
    eventos.registrar(c, solicitud, 'VERIFICADO', resultado)
    eventos.publicar(c, solicitud, ctx, estado, {**resumen(informe), 'actor':args.actor,
                     'motivo_decision':args.motivo, 'version_en_servicio':destino['version']})
    Path('resolucion.json').write_text(json.dumps(resultado,ensure_ascii=False,indent=2)+'\n')
    print(f"{estado}: champion v{destino['version']} verificado por HTTP", flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paso', choices=('preparar','resolver'))
    for k in ('solicitud','ejecucion','cierre','decision','actor','motivo','cuenta','hora'):
        parser.add_argument(f'--{k}', default='')
    args = parser.parse_args()
    with replay.connect(replay.settings(None)) as conn, conn.cursor() as cursor:
        eventos.preparar(cursor)
        try:
            (preparar if args.paso=='preparar' else resolver)(cursor,args)
        except (ValueError, RuntimeError, mlflow.exceptions.MlflowException) as exc:
            if args.solicitud and args.ejecucion:
                eventos.registrar(cursor, args.solicitud, f'FALLO_{args.paso}_{args.ejecucion}',
                                  {'ejecucion':args.ejecucion, 'paso':args.paso, 'tipo':type(exc).__name__})
            raise
