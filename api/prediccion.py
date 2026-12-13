import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

import numpy as np

from .esquemas import Resultado
from .modelo import NOMBRE, matriz, regla
from .politica import evaluar_decision


def errores_de_entrada(filas, modelo, lote):
    errores = []
    vistos = set()
    vocabulario = modelo.vocabulario if modelo else {}
    for indice, jugador in enumerate(filas):
        loc = ["body", indice] if lote else ["body"]
        clave = (jugador.PLAYER_ID, jugador.VALUATION_DATE)
        if clave in vistos:
            errores.append({"loc": loc + ["PLAYER_ID"], "msg": "Valoracion duplicada"})
        vistos.add(clave)
        for campo, categorias in vocabulario.items():
            valor = getattr(jugador, campo)
            if valor is not None and valor not in categorias:
                errores.append({"loc": loc + [campo], "msg": "Categoria desconocida"})
    return errores


def probabilidades(filas, modelo):
    salida = np.asarray(modelo.pipeline.predict_proba(matriz(filas)))
    if salida.shape != (len(filas), 2):
        raise ValueError("Forma de probabilidades invalida")
    positivas = salida[:, modelo.positiva]
    if not np.all(np.isfinite(positivas) & (positivas >= 0) & (positivas <= 1)):
        raise ValueError("Probabilidades invalidas")
    return positivas


def construir_resultados(filas, probabilidades_positivas, modelo, motivo):
    grupo = str(uuid4())
    fecha = datetime.now(timezone.utc).isoformat()
    respaldo = modelo is None
    politica = modelo.politica if modelo else None
    resultados = []
    for jugador, valor in zip(filas, probabilidades_positivas, strict=True):
        if respaldo:
            probabilidad = clase = score = None
            revisar = regla(jugador)
        else:
            probabilidad = float(valor)
            positiva, score, revisar = evaluar_decision(
                probabilidad, jugador.MARKET_VALUE_IN_EUR,
                politica.probability_threshold, politica.economic_threshold_eur,
            )
            clase = int(positiva)

        entrada = json.dumps(jugador.model_dump(mode="json", exclude_unset=True),
                             sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        resultados.append(Resultado(
            id_prediccion=str(uuid4()),
            id_lote=grupo,
            timestamp_utc=fecha,
            PLAYER_ID=jugador.PLAYER_ID,
            VALUATION_DATE=jugador.VALUATION_DATE,
            MARKET_VALUE_IN_EUR=jugador.MARKET_VALUE_IN_EUR,
            obt_snapshot=jugador.obt_snapshot,
            entrada_sha256=hashlib.sha256(entrada.encode()).hexdigest(),
            nombre_modelo="regla_pset1" if respaldo else NOMBRE,
            probabilidad=probabilidad,
            score_economico=score,
            clase_predicha=clase,
            revision_prioritaria=revisar,
            decision="priorizar_revision" if revisar else "mantener_seguimiento",
            version_modelo=modelo.version if modelo else None,
            run_id=modelo.run_id if modelo else None,
            policy_hash=politica.policy_hash if politica else None,
            probability_threshold=politica.probability_threshold if politica else None,
            economic_threshold_eur=politica.economic_threshold_eur if politica else None,
            respaldo=respaldo,
            modo="heuristica" if respaldo else "modelo",
            estado="respaldo" if respaldo else "ok",
            error=motivo,
            latencia_ms=0,
        ))
    return resultados
