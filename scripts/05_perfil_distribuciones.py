"""Describe natural input shift before defining monitoring alarms."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitoreo.deriva import counts, fit_bins, numeric, psi

KEY = ['PLAYER_ID', 'VALUATION_DATE']
V = 'MARKET_VALUE_IN_EUR'
CATS = {'COUNTRY_OF_BIRTH', 'COMPETITION_ID'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def describe(s):
    a = numeric(s); a = a[np.isfinite(a)]
    if not len(a):
        return dict(mean=None, p10=None, median=None, p90=None)
    p10, med, p90 = np.quantile(a, [.1,.5,.9])
    return dict(mean=float(a.mean()), p10=float(p10), median=float(med), p90=float(p90))


def main(args):
    source = json.loads(args.source.read_text()); pred = json.loads(args.predictions.read_text())
    require(source['escenario']==pred['scenario']=='historico' and digest(args.source)==pred['source_manifest_sha256'], 'Campaign mismatch')
    cols = source['request_columns']; features = [c for c in cols if c not in KEY]
    require(len(cols)==len(set(cols))==54 and len(features)==52, 'Unexpected request contract')
    root = args.reference/'data/processed'; protocol = json.loads((root/'09_protocolo.json').read_text())
    dataset = root/'08_dataset_modelo.csv'; splitpath = root/'09_split_manifest.csv'
    require(digest(dataset)==protocol['sha256_dataset']==source['dataset_sha256'] and digest(splitpath)==protocol['sha256_split'], 'Reference hash mismatch')
    require(protocol['corte']==source['inicio'], 'Cutoff mismatch')
    d = pd.read_csv(dataset,usecols=cols,dtype={c:'string' for c in CATS},float_precision='round_trip',low_memory=False)
    split = pd.read_csv(splitpath,usecols=KEY+['split'])
    require(d[KEY].equals(split[KEY]) and not d.duplicated(KEY).any(), 'Split key mismatch')
    dates = pd.to_datetime(d.VALUATION_DATE); cutoff = pd.Timestamp(protocol['corte']); start = pd.Timestamp(protocol['inicio'])
    train = d.loc[split.split.eq('train')].copy()
    traffic = d.loc[dates.ge(start)&dates.lt(cutoff)].copy()
    require(len(train)>0 and len(traffic)>0 and pd.to_datetime(train.VALUATION_DATE).lt(cutoff).all(), 'Invalid reference populations')
    tq = pd.to_datetime(train.VALUATION_DATE).dt.quarter; hq = pd.to_datetime(traffic.VALUATION_DATE).dt.quarter
    specs = {c:fit_bins(train[c],c in CATS) for c in features}
    refs = {'train_global':train}
    for q in range(1,5):
        refs[f'train_Q{q}'] = train.loc[tq.eq(q)]
        refs[f'traffic_Q{q}'] = traffic.loc[hq.eq(q)]
    refcounts = {name:{c:counts(frame[c],specs[c]) for c in features} for name,frame in refs.items()}
    rows=[]; summary=[]
    require(len(source['lotes'])==len(pred['periods']), 'Incomplete predictions')
    for s,p in zip(source['lotes'],pred['periods']):
        require(s['lote']==p['lote'], 'Period mismatch')
        path=args.source.parent/s['entradas']; pp=args.predictions.parent/p['predicciones']
        require(digest(path)==s['entradas_sha256'] and digest(pp)==p['predicciones_sha256'], 'Artifact hash mismatch')
        # JSON parsing keeps categorical strings and nulls exactly as delivered.
        with path.open() as f:
            requests=[json.loads(line) for line in f]
        require(all(set(r)==set(cols) for r in requests), 'Request schema mismatch')
        x=pd.DataFrame(requests,columns=cols)
        z=pd.read_csv(pp,usecols=KEY+['probabilidad','score_economico','revision_prioritaria','alerta_heuristica'],float_precision='round_trip')
        require(len(x)==len(z)==p['n'] and x[KEY].equals(z[KEY]) and not x.duplicated(KEY).any(), 'Prediction key mismatch')
        require(np.allclose(z.score_economico,z.probabilidad*x[V],rtol=1e-12,atol=1e-8), 'Score mismatch')
        q=pd.Period(s['lote'],freq='Q').quarter
        for c in features:
            observed=counts(x[c],specs[c]);
            for name in ['train_global',f'train_Q{q}',f'traffic_Q{q}']:
                base=refcounts[name][c]
                rows.append(dict(lote=s['lote'],feature=c,referencia=name,n=len(x),n_ref=int(base.sum()),psi=psi(base,observed),missing_rate=float(observed[0]/len(x)),missing_ref=float(base[0]/base.sum())))
        sm=dict(lote=s['lote'],n=len(x),edad_mayor30=float(x.EDAD.gt(30).mean()),probabilidad_media=float(z.probabilidad.mean()),score_medio_eur=float(z.score_economico.mean()),tasa_revision=float(z.revision_prioritaria.mean()),tasa_heuristica=float(z.alerta_heuristica.mean()))
        for c,prefix in [(V,'valor'),('EDAD','edad'),('MINUTOS_180D','minutos')]:
            sm.update({f'{prefix}_{k}':v for k,v in describe(x[c]).items()}); sm[f'{prefix}_missing']=float(x[c].isna().mean())
        summary.append(sm)
    args.out.mkdir(parents=True,exist_ok=True)
    detail=pd.DataFrame(rows); stats=pd.DataFrame(summary)
    detail.to_csv(args.out/'05_psi_exploratorio.csv',index=False)
    stats.to_csv(args.out/'05_perfil_trimestral.csv',index=False)
    top=detail.sort_values(['lote','referencia','psi'],ascending=[True,True,False]).groupby(['lote','referencia'],sort=False).head(5)
    top.to_csv(args.out/'05_psi_top5.csv',index=False)
    meta=dict(schema_version=1,dataset_sha256=digest(dataset),split_sha256=digest(splitpath),source_manifest_sha256=digest(args.source),prediction_manifest_sha256=digest(args.predictions),epsilon=1e-4,features=specs,references={name:{c:a.tolist() for c,a in v.items()} for name,v in refcounts.items()},reference_sizes={name:len(v) for name,v in refs.items()},note='Exploratory only: no threshold or alert, no target accessed; seasonal comparisons use pooled pre-cutoff observations.')
    (args.out/'05_referencia_distribuciones.json').write_text(json.dumps(meta,indent=2,allow_nan=False)+'\n')
    print(stats[['lote','n','edad_mayor30','valor_median','valor_p90','probabilidad_media','tasa_revision','tasa_heuristica']].to_string(index=False))
    print('\nMaximum PSI per reference:')
    print(detail.groupby(['lote','referencia']).psi.max().unstack().to_string())
    print('No labels read, thresholds calibrated or Registry changes.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    parser.add_argument('--source',type=Path,default=Path('data/simulacion/historico/manifest.json'))
    parser.add_argument('--predictions',type=Path,default=Path('data/simulacion/predicciones_historico/manifest.json'))
    parser.add_argument('--out',type=Path,default=Path('outputs/csvs'))
    main(parser.parse_args())
