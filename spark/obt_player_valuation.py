"""Build the PSet 3 target and base dataset from Gold."""

import argparse
import csv
import hashlib
import json
import os
import tempfile
from bisect import bisect_left, insort
from contextlib import ExitStack
from itertools import groupby
from pathlib import Path

from pyspark import StorageLevel
from pyspark.sql import SparkSession, Window, functions as F, types as T


KEY = ["PLAYER_ID", "VALUATION_DATE"]
VALUE = "MARKET_VALUE_IN_EUR"
TARGET = "TARGET_CAIDA30_12M"
MAX_MARKET_VALUE = (2**63 - 1) // 100 - 1
VALUATION = KEY + ["VALUATION_DATE_KEY", "CLUB_ID", "COMPETITION_ID", VALUE]
STAGE_04 = VALUATION + [
    "FECHA_OBJETIVO", "FUT_FECHA", "FUT_VALOR_EUR", "ESTADO_VENTANA",
    "ESTADO_ETIQUETA", TARGET, "FECHA_MADUREZ", "FUT_DESV_DIAS",
]
PROFILE = [
    "DATE_OF_BIRTH", "HEIGHT_IN_CM", "FOOT", "POSITION", "SUB_POSITION",
    "COUNTRY_OF_CITIZENSHIP", "COUNTRY_OF_BIRTH",
]
CATEGORIES = {
    "LIGA": "domestic_league", "COPA_DOMESTICA": "domestic_cup",
    "INTERNACIONAL": "international_cup", "SELECCION": "national_team_competition",
}
VALID_MATCH_FIELDS = {
    "MINUTOS": "MINUTES_PLAYED", "GOLES": "GOALS", "ASISTENCIAS": "ASSISTS",
    "TITULARIDAD": "IS_STARTER", "CAPITANIA": "IS_CAPTAIN",
    "AMARILLAS": "YELLOW_CARDS", "ROJAS": "RED_CARDS",
}
RATE_FIELDS = {
    "GOLES": ("GOALS",), "ASISTENCIAS": ("ASSISTS",), "GA": ("GOALS", "ASSISTS"),
    "AMARILLAS": ("YELLOW_CARDS",), "ROJAS": ("RED_CARDS",),
}
COMPETITION = {
    "COUNTRY_NAME": "PAIS_COMPETICION", "TYPE": "TIPO_COMPETICION",
    "SUB_TYPE": "SUBTIPO_COMPETICION", "CONFEDERATION": "CONFEDERACION",
}
TRANSFER_ATTRS = {
    "TRANSFER_FEE": "ULT_TRANSFER_FEE", VALUE: "ULT_TRANSFER_VALOR_EUR",
    "FROM_CLUB_ID": "ULT_TRANSFER_FROM_CLUB_ID", "TO_CLUB_ID": "ULT_TRANSFER_TO_CLUB_ID",
}
DATE = "date"
INTEGER = "long"
MONEY = "decimal(24,2)"
STRING = "string"
BOOLEAN = "boolean"
GOLD = {
    "fact_player_valuation": dict(zip(VALUATION, (INTEGER, DATE, INTEGER, INTEGER, STRING, MONEY))),
    "dim_player": {
        "PLAYER_ID": INTEGER, "DATE_OF_BIRTH": DATE, "HEIGHT_IN_CM": INTEGER,
        **dict.fromkeys(PROFILE[2:], STRING),
    },
    "dim_competition": dict.fromkeys(["COMPETITION_ID", *COMPETITION], STRING),
    "dim_club": {"CLUB_ID": INTEGER},
    "fact_player_match": {
        "GAME_DATE": DATE, "COMPETITION_ID": STRING,
        **dict.fromkeys(["GAME_ID", "PLAYER_ID", "CLUB_ID", "MINUTES_PLAYED", "GOALS", "ASSISTS",
                         "YELLOW_CARDS", "RED_CARDS"], INTEGER),
        **dict.fromkeys(["IS_WIN", "IS_STARTER", "IS_CAPTAIN"], BOOLEAN),
    },
    "fact_match_event": {
        "EVENT_DATE": DATE, "GAME_EVENT_ID": STRING, "EVENT_TYPE": STRING, "DESCRIPTION": STRING,
        **dict.fromkeys(["PLAYER_ID", "PLAYER_IN_ID", "PLAYER_ASSIST_ID", "GAME_ID"], INTEGER),
    },
    "fact_transfer": {
        "TRANSFER_DATE": DATE, "TRANSFER_FEE": MONEY, VALUE: MONEY,
        **dict.fromkeys(["PLAYER_ID", "FROM_CLUB_ID", "TO_CLUB_ID"], INTEGER),
    },
}


def read_gold(spark, table, gold_dir, connection, snapshot_ms):
    if gold_dir:
        path = gold_dir / f"{table}.csv"
        with path.open(encoding="utf-8-sig", newline="") as file:
            names = next(csv.reader(file))
        source = spark.read.schema(T.StructType([T.StructField(name, T.StringType()) for name in names]))
        frame = source.options(header=True, escape='"', multiLine=True, mode="FAILFAST").csv(path.resolve().as_posix())
    else:
        query = f"SELECT * FROM {table} AT (TIMESTAMP => TO_TIMESTAMP_TZ({snapshot_ms}, 3))"
        frame = spark.read.format("net.snowflake.spark.snowflake").options(**connection).option("query", query).load()
    return frame.select(*(F.col(name).cast(kind).alias(name) for name, kind in GOLD[table].items()))


def valuation_candidates(values):
    current = values.select(*KEY).alias("v")
    other = values.select(*KEY, VALUE).alias("other")
    date = F.col("v.VALUATION_DATE")
    observed = F.col("other.VALUATION_DATE")
    goal = F.add_months(date, 12)
    future = (observed > date) & observed.between(F.date_sub(goal, 90), F.date_add(goal, 90))
    amount = F.col(f"other.{VALUE}")
    aggregates = [F.max(F.when(future, F.struct(observed.alias("date"), amount.alias("amount")))).alias("future")]
    for months in (6, 12, 18):
        difference = F.abs(F.datediff(observed, F.add_months(date, -months)))
        candidate = F.struct(difference.alias("distance"), observed.alias("date"), amount.alias("amount"))
        aggregates.append(F.min(F.when((observed < date) & (difference <= 90), candidate)).alias(f"past_{months}"))
    return (
        current.join(other, (F.col("v.PLAYER_ID") == F.col("other.PLAYER_ID")) &
                     observed.between(F.date_sub(F.add_months(date, -18), 90), F.date_add(goal, 90)), "left")
        .groupBy(F.col("v.PLAYER_ID"), date).agg(*aggregates)
    )


def build_target(values, candidates, cutoff):
    closing = F.col("FECHA_MADUREZ") <= F.lit(cutoff)
    available = F.col("FUT_FECHA").isNotNull()
    result = (
        values.where(F.col(VALUE) > 0)
        .join(candidates.select(*KEY, F.col("future.date").alias("FUT_FECHA"),
                                F.col("future.amount").alias("FUT_VALOR_EUR")), KEY, "left")
        .withColumn("FECHA_OBJETIVO", F.add_months("VALUATION_DATE", 12))
        .withColumn("FECHA_MADUREZ", F.date_add("FECHA_OBJETIVO", 90))
        .withColumn("FUT_DESV_DIAS", F.datediff("FUT_FECHA", "FECHA_OBJETIVO"))
        .withColumn("ESTADO_VENTANA",
                    F.when(~closing & available, "inmadura_con_candidata")
                    .when(~closing, "inmadura_sin_candidata")
                    .when(available, "madura_con_candidata")
                    .when(F.col("_LAST_VALUATION") < F.date_sub("FECHA_OBJETIVO", 90), "madura_serie_terminada")
                    .otherwise("madura_hueco"))
        .withColumn("ESTADO_ETIQUETA", F.when(F.col("ESTADO_VENTANA") == "madura_con_candidata", "etiquetada")
                    .when(F.col("ESTADO_VENTANA") == "madura_serie_terminada", "desconocida_serie_terminada")
                    .when(F.col("ESTADO_VENTANA") == "madura_hueco", "desconocida_hueco")
                    .otherwise(F.col("ESTADO_VENTANA")))
        .withColumn(TARGET, F.when(available, (100 * F.col("FUT_VALOR_EUR") <= 70 * F.col(VALUE)).cast("byte")))
    )
    return result.select(*STAGE_04)


def valuation_history(values, candidates):
    order = Window.partitionBy("PLAYER_ID").orderBy("VALUATION_DATE")
    past = order.rowsBetween(Window.unboundedPreceding, Window.currentRow)
    days = Window.partitionBy("PLAYER_ID").orderBy(F.unix_date("VALUATION_DATE"))
    history = values.select(
        *KEY, VALUE, F.lag(VALUE).over(order).alias("VALOR_ANTERIOR_EUR"),
        F.lag("VALUATION_DATE").over(order).alias("FECHA_VALOR_ANTERIOR"),
        F.max(VALUE).over(past).alias("VALOR_PICO_HISTORICO_EUR"),
        F.min("VALUATION_DATE").over(past).alias("FECHA_PRIMERA_VALORACION"),
        F.count("*").over(past).alias("N_VALORACIONES_HIST"),
        *(F.count("*").over(days.rangeBetween(-w, -1)).alias(f"N_VALORACIONES_{w}D") for w in (180, 365, 730)),
        F.lag("CLUB_ID").over(order).alias("CLUB_ID_ANTERIOR"),
    ).withColumns({
        "FECHA_PICO_HISTORICO": F.max(
            F.when(F.col(VALUE) == F.col("VALOR_PICO_HISTORICO_EUR"), F.col("VALUATION_DATE"))).over(past),
        "FECHA_ULT_CAMBIO_VALOR": F.max(
            F.when(F.col(VALUE) != F.col("VALOR_ANTERIOR_EUR"), F.col("VALUATION_DATE"))).over(past),
    })
    history = valuation_returns(history, order).join(candidates.select(*KEY, "past_6", "past_12", "past_18"), KEY)
    previous = [
        F.col(f"past_{m}.{field}").alias(name)
        for m in (6, 12, 18)
        for field, name in (("amount", f"VALOR_PREVIO_{m}M_EUR"), ("date", f"FECHA_VALOR_PREVIO_{m}M"))
    ]
    return history.select(
        *KEY, "VALOR_ANTERIOR_EUR", "FECHA_VALOR_ANTERIOR", *previous, "VALOR_PICO_HISTORICO_EUR",
        "FECHA_PICO_HISTORICO", "FECHA_PRIMERA_VALORACION", "N_VALORACIONES_HIST",
        "N_VALORACIONES_180D", "N_VALORACIONES_365D", "N_VALORACIONES_730D",
        "FECHA_ULT_CAMBIO_VALOR", "CLUB_ID_ANTERIOR", "VOLATILIDAD_4_RET", "RACHA_VALOR",
    )


def valuation_returns(history, order):
    current, previous = F.col(VALUE), F.col("VALOR_ANTERIOR_EUR")
    returns = history.withColumn("_RETURN", F.when((current > 0) & (previous > 0), F.log(current) - F.log(previous)))
    signed = returns.withColumns({
        "_SIGN": F.coalesce(F.signum("_RETURN").cast(INTEGER), F.lit(0)),
        "_POSITION": F.row_number().over(order),
    })
    past = order.rowsBetween(Window.unboundedPreceding, Window.currentRow)
    changed = F.col("_SIGN") != F.lag("_SIGN", 1, 0).over(order)
    started = signed.withColumn("_START", F.when(changed, F.col("_POSITION")))
    run_length = F.col("_POSITION") - F.coalesce(F.max("_START").over(past), F.lit(1)) + 1
    return started.withColumns({
        "VOLATILIDAD_4_RET": F.stddev_samp("_RETURN").over(order.rowsBetween(-3, 0)),
        "RACHA_VALOR": F.when(F.col("_RETURN").isNotNull(), F.col("_SIGN") * run_length),
    })


def day_frame(keys, date, events, *measures):
    return events.groupBy(*keys, date).agg(*measures).withColumnRenamed(date, "VALUATION_DATE")


def timeline(base, events, keys):
    # Collapse history before adding observation dates to the timeline.
    identity = [*keys, "VALUATION_DATE"]
    observations = base.select(*identity).distinct().withColumn("_OBSERVATION", F.lit(True))
    joined = observations.join(events, identity, "full")
    return joined, Window.partitionBy(*keys).orderBy(F.unix_date("VALUATION_DATE"))


def measures_at_observation(track, keys, expressions):
    return track.select(*keys, "VALUATION_DATE", "_OBSERVATION", *expressions).where("_OBSERVATION").drop("_OBSERVATION")


def totals(mapping):
    return [F.sum(expression).alias(name) for name, expression in mapping.items()]


def window_total(name, frame, alias=None, zero=False):
    amount = F.sum(name).over(frame)
    return (F.coalesce(amount, F.lit(0)) if zero else amount).alias(alias or name)


def match_inputs():
    counts = {f"N_{name}_VALIDOS": F.col(raw).isNotNull().cast(INTEGER) for name, raw in VALID_MATCH_FIELDS.items()}
    metrics = {}
    minutes = F.col("MINUTES_PLAYED")
    for name, columns in RATE_FIELDS.items():
        measure = F.col(columns[0])
        for column in columns[1:]:
            measure = measure + F.col(column)
        known = measure.isNotNull() & minutes.isNotNull()
        metrics[f"{name}_CON_MINUTOS_VALIDOS"] = F.when(known, measure)
        metrics[f"MINUTOS_CON_{name}_VALIDOS"] = F.when(known, minutes)
    return counts, metrics


def games_features(base, games, competition):
    definitions = competition.select("COMPETITION_ID", "TYPE", "SUB_TYPE")
    category = (
        F.when(F.col("SUB_TYPE") == "domestic_super_cup", "domestic_cup")
        .when(F.col("SUB_TYPE").startswith("uefa_") & (F.col("TYPE") != "national_team_competition"),
              "international_cup").otherwise(F.col("TYPE"))
    )
    games = games.join(definitions, "COMPETITION_ID", "left").withColumn("_CATEGORY", category)
    played = (F.col("MINUTES_PLAYED") > 0).cast(INTEGER)
    fields = {
        "PARTIDOS_REGISTRADOS": F.lit(1), "PARTIDOS_JUGADOS": played, "MINUTOS": F.col("MINUTES_PLAYED"),
        "GOLES": F.col("GOALS"), "ASISTENCIAS": F.col("ASSISTS"), "TITULARIDADES": F.col("IS_STARTER").cast(INTEGER),
        "CAPITANIAS": F.col("IS_CAPTAIN").cast(INTEGER), "AMARILLAS": F.col("YELLOW_CARDS"),
        "ROJAS": F.col("RED_CARDS"), "VICTORIAS": F.when(played == 0, 0).when(played == 1, F.col("IS_WIN").cast(INTEGER)),
    }
    for name, code in CATEGORIES.items():
        matches = F.col("_CATEGORY") == code
        fields[f"MINUTOS_{name}"] = F.when(matches, F.col("MINUTES_PLAYED"))
        fields[f"PARTIDOS_{name}"] = F.when(F.col("_CATEGORY").isNotNull(), F.when(matches, played).otherwise(0))
    human_game_date = F.when(played == 1, F.col("GAME_DATE"))
    counts, paired = match_inputs()
    daily = day_frame(["PLAYER_ID"], "GAME_DATE", games, *totals({**fields, **counts, **paired}),
                      F.max(human_game_date).alias("_PLAYED_DATE"))
    track, window = timeline(base, daily, ["PLAYER_ID"])
    metrics = []
    for days in (180, 365):
        recent = window.rangeBetween(-days, -1)
        previous = window.rangeBetween(-2 * days, -days - 1)
        metrics.extend(window_total(name, recent, f"{name}_{days}D", name == "PARTIDOS_REGISTRADOS") for name in fields)
        metrics.extend((window_total("MINUTOS", previous, f"MINUTOS_{days}D_ANTERIORES"),
                        window_total("PARTIDOS_JUGADOS", previous, f"PARTIDOS_{days}D_ANTERIORES")))
        metrics.extend(window_total(name, recent, f"{name}_{days}D", name in counts) for name in (*counts, *paired))
    history = window.rangeBetween(Window.unboundedPreceding, -1)
    return measures_at_observation(track, ["PLAYER_ID"], [
        *metrics, window_total("PARTIDOS_JUGADOS", history, "PARTIDOS_JUGADOS_HIST"),
        window_total("MINUTOS", history, "MINUTOS_HIST"),
        F.max("_PLAYED_DATE").over(history).alias("FECHA_ULT_PARTIDO"),
        F.min("_PLAYED_DATE").over(history).alias("FECHA_PRIMER_PARTIDO"),
    ])


def consistent(frame, keys, names, label):
    groups = frame.groupBy(*keys).agg(*[F.countDistinct(name).alias(name) for name in names])
    condition = " OR ".join(f"`{name}` > 1" for name in names)
    if groups.where(condition).limit(1).count():
        raise ValueError(f"Inconsistent {label}: {keys} disagree on {names}")


def events_features(base, events):
    roles = events.select(
        "GAME_EVENT_ID", "GAME_ID", "EVENT_DATE",
        F.explode(F.array_distinct(F.array("PLAYER_ID", "PLAYER_IN_ID", "PLAYER_ASSIST_ID"))).alias("PLAYER_ID"),
    ).where("PLAYER_ID IS NOT NULL")
    consistent(roles, ["PLAYER_ID", "GAME_ID"], ["EVENT_DATE"], "event dates")
    all_events = day_frame(["PLAYER_ID"], "EVENT_DATE", roles, F.count("*").alias("N_EVENTOS"))
    event_games = day_frame(["PLAYER_ID"], "EVENT_DATE", roles, F.countDistinct("GAME_ID").alias("N_PARTIDOS_CON_EVENTOS"))
    substitutes = events.where(F.col("EVENT_TYPE") == "substitutions")
    motive = F.trim(F.element_at(F.split("DESCRIPTION", ","), -1))
    names = {
        "SUST_SALIDA": F.lit(1), "SUST_LESION": (motive == "Injury").cast(INTEGER),
        "SUST_TACTICA": (motive == "Tactical").cast(INTEGER), "SUST_DESCANSO": (motive == "Resting").cast(INTEGER),
        "N_SUST_MOTIVO_CONOCIDO": (motive.isNotNull() & (motive != "Not reported")).cast(INTEGER),
    }
    outs = day_frame(["PLAYER_ID"], "EVENT_DATE", substitutes.where("PLAYER_ID IS NOT NULL"),
                     *totals(names), F.max(F.when(motive == "Injury", F.col("EVENT_DATE"))).alias("_INJURY_DATE"))
    ins = day_frame(["PLAYER_ID"], "EVENT_DATE", substitutes.where("PLAYER_IN_ID IS NOT NULL")
                    .drop("PLAYER_ID").withColumnRenamed("PLAYER_IN_ID", "PLAYER_ID"), F.count("*").alias("SUST_ENTRADA"))
    daily = all_events.join(event_games, KEY, "left").join(outs, KEY, "left").join(ins, KEY, "left")
    track, window = timeline(base, daily, ["PLAYER_ID"])
    year = window.rangeBetween(-365, -1)
    return measures_at_observation(track, ["PLAYER_ID"], [
        *(window_total(name, year, f"{name}_365D", True) for name in ("N_EVENTOS", "N_PARTIDOS_CON_EVENTOS", *names)),
        *(window_total("SUST_LESION", window.rangeBetween(-w, -1), f"SUST_LESION_{w}D", True) for w in (180, 730)),
        window_total("SUST_ENTRADA", year, "SUST_ENTRADA_365D", True),
        F.max("_INJURY_DATE").over(window.rangeBetween(Window.unboundedPreceding, -1)).alias("FECHA_ULT_SUST_LESION"),
    ])


def transfers_features(base, transfers):
    fee = F.col("TRANSFER_FEE")
    dates = transfers.groupBy("PLAYER_ID", "TRANSFER_DATE").agg(
        F.count("*").alias("_COUNT"), F.sum((fee > 0).cast(INTEGER)).alias("_PAID"),
        F.sum((fee == 0).cast(INTEGER)).alias("_FREE"), F.count(fee).alias("_KNOWN"),
        F.max(fee).alias("_MAX_FEE"), F.sum(fee).alias("_SUM_FEE"),
        F.first(F.struct(*[F.col(field).alias(alias) for field, alias in TRANSFER_ATTRS.items()])).alias("_TRANSFER"),
    )
    dates = dates.withColumn("_LAST", F.struct(
        F.col("TRANSFER_DATE").alias("FECHA_ULT_TRANSFER"),
        *[F.when(F.col("_COUNT") == 1, F.col(f"_TRANSFER.{name}")).alias(name) for name in TRANSFER_ATTRS.values()],
    )).drop("_TRANSFER").withColumnRenamed("TRANSFER_DATE", "VALUATION_DATE")
    first_destinations = transfers.groupBy("PLAYER_ID", "TO_CLUB_ID").agg(F.min("TRANSFER_DATE").alias("TRANSFER_DATE"))
    destinations = day_frame(["PLAYER_ID"], "TRANSFER_DATE", first_destinations, F.count("*").alias("_DESTINATIONS"))
    track, window = timeline(base, dates.join(destinations, KEY, "left"), ["PLAYER_ID"])
    history = window.rangeBetween(Window.unboundedPreceding, -1)
    two_years = window.rangeBetween(-730, -1)
    result = measures_at_observation(track, ["PLAYER_ID"], [
        window_total("_COUNT", history, "N_TRANSFER_HIST", True),
        *(window_total("_COUNT", window.rangeBetween(-w, -1), f"N_TRANSFER_{w}D", True) for w in (180, 365, 730)),
        window_total("_PAID", history, "N_TRANSFER_PAGADAS_HIST", True),
        window_total("_FREE", history, "N_TRANSFER_SIN_COSTO_HIST", True),
        window_total("_KNOWN", history, "N_TRANSFER_FEE_CONOCIDO_HIST", True),
        window_total("_DESTINATIONS", history, "N_CLUBES_DESTINO_HIST", True),
        F.max("_LAST").over(history).alias("_LAST"),
        F.max("_MAX_FEE").over(history).alias("MAX_TRANSFER_FEE_HIST"),
        window_total("_SUM_FEE", history, "SUM_TRANSFER_FEE_HIST"),
        window_total("_SUM_FEE", two_years, "SUM_TRANSFER_FEE_730D"),
        window_total("_KNOWN", two_years, "N_TRANSFER_FEE_CONOCIDO_730D", True),
    ])
    columns = result.columns
    i = columns.index("_LAST")
    return result.select(*columns[:i], "_LAST.*", *columns[i + 1:])


def club_activity(base, games):
    games = games.where("CLUB_ID IS NOT NULL AND CLUB_ID >= 0")
    consistent(games, ["GAME_ID", "CLUB_ID"], ["GAME_DATE", "IS_WIN"], "club match facts")
    distinct_games = games.groupBy("GAME_ID", "CLUB_ID", "GAME_DATE").agg(F.max("IS_WIN").alias("IS_WIN"))
    teams = day_frame(["CLUB_ID"], "GAME_DATE", distinct_games, F.count("*").alias("_GAMES"),
                      F.sum(F.col("IS_WIN").cast(INTEGER)).alias("_WINS"), F.count("IS_WIN").alias("_KNOWN"))
    track, window = timeline(base.where("CLUB_ID >= 0"), teams, ["CLUB_ID"])
    year = window.rangeBetween(-365, -1)
    team = measures_at_observation(track, ["CLUB_ID"], [
        window_total("_GAMES", year, "CLUB_PARTIDOS_365D", True), window_total("_WINS", year, "CLUB_VICTORIAS_365D"),
        window_total("_KNOWN", year, "CLUB_PARTIDOS_RESULTADO_CONOCIDO_365D", True),
    ])
    player_keys = ["PLAYER_ID", "CLUB_ID"]
    player = day_frame(player_keys, "GAME_DATE", games, F.sum("MINUTES_PLAYED").alias("_MINUTES"),
                       F.sum((F.col("MINUTES_PLAYED") > 0).cast(INTEGER)).alias("_PLAYED"))
    track, window = timeline(base.where("CLUB_ID >= 0"), player, player_keys)
    year = window.rangeBetween(-365, -1)
    return team, measures_at_observation(track, player_keys, [
        window_total("_MINUTES", year, "MINUTOS_CON_CLUB_ACTUAL_365D"),
        window_total("_PLAYED", year, "PARTIDOS_CON_CLUB_ACTUAL_365D"),
    ])


def competition_activity(base, games):
    keys = ["COMPETITION_ID"]
    distinct_games = games.select("GAME_ID", "GAME_DATE", *keys).dropna().dropDuplicates(["GAME_ID", *keys])
    daily = day_frame(keys, "GAME_DATE", distinct_games, F.count("*").alias("_GAMES"))
    track, window = timeline(base.where("COMPETITION_ID IS NOT NULL"), daily, keys)
    return measures_at_observation(track, keys, [
        window_total("_GAMES", window.rangeBetween(-365, -1), "LIGA_PARTIDOS_REGISTRADOS_365D", True),
    ])


def club_transfers(base, transfers, club_field, direction, amount):
    records = transfers.select("TRANSFER_DATE", "TRANSFER_FEE", F.col(club_field).alias("CLUB_ID")).where("CLUB_ID >= 0")
    daily = day_frame(["CLUB_ID"], "TRANSFER_DATE", records, F.count("*").alias("_COUNT"),
                      F.count("TRANSFER_FEE").alias("_KNOWN"), F.sum("TRANSFER_FEE").alias("_SUM"),
                      F.max("TRANSFER_FEE").alias("_MAX"))
    track, window = timeline(base.where("CLUB_ID >= 0"), daily, ["CLUB_ID"])
    year = window.rangeBetween(-365, -1)
    return measures_at_observation(track, ["CLUB_ID"], [
        window_total("_COUNT", year, f"CLUB_N_{direction}S_365D", True),
        window_total("_SUM", year, f"CLUB_{amount}_CONOCIDO_365D"),
        F.max("_MAX").over(year).alias(f"CLUB_MAX_{amount}_365D"),
        window_total("_KNOWN", year, f"CLUB_N_FEE_{direction}_CONOCIDO_365D", True),
    ])


def economic_history(records):
    # Apply expirations and all new valuations before answering a day's queries.
    ordered = sorted(records)
    active = []
    total = 0
    for _, events in groupby(ordered, key=lambda row: row[0]):
        queries = []
        for day, action, player, amount in events:
            if action == 0:
                active.pop(bisect_left(active, amount))
                total -= amount
            else:
                insort(active, amount)
                total += amount
                if amount > 0:
                    queries.append((day, player, amount))
        for day, player, amount in queries:
            count = len(active) - 1
            avg = median = None
            if count:
                pos = bisect_left(active, amount)
                low, high = (count - 1) // 2, count // 2
                avg = (total - amount) / count
                median = (active[low + (low >= pos)] + active[high + (high >= pos)]) / 2
            yield player, day, avg, median, count


def economic_features(spark, values, group, name):
    following = Window.partitionBy("PLAYER_ID").orderBy("VALUATION_DATE")
    intervals = values.select(
        *KEY, group, F.col(VALUE).cast(INTEGER).alias("_AMOUNT"),
        F.lead("VALUATION_DATE").over(following).alias("_NEXT"),
    ).where(F.col(group).isNotNull()).select(
        F.col(group).alias("_GROUP"), "PLAYER_ID", "_AMOUNT", "VALUATION_DATE",
        F.least(F.date_add("VALUATION_DATE", 366), "_NEXT").alias("_END"),
    )
    events = intervals.rdd.flatMap(lambda row: (
        (row._GROUP, (row.VALUATION_DATE, 1, row.PLAYER_ID, row._AMOUNT)),
        (row._GROUP, (row._END, 0, row.PLAYER_ID, row._AMOUNT)),
    ))
    fields = [T.StructField("PLAYER_ID", T.LongType()), T.StructField("VALUATION_DATE", T.DateType()),
              T.StructField(f"{name}_VALOR_MEDIO_EUR", T.DoubleType()),
              T.StructField(f"{name}_VALOR_MEDIANO_EUR", T.DoubleType()),
              T.StructField(f"{name}_N_JUGADORES_VALORADOS", T.LongType())]
    rows = events.groupByKey(int(spark.conf.get("spark.sql.shuffle.partitions"))).flatMap(
        lambda group_rows: economic_history(group_rows[1]))
    return spark.createDataFrame(rows, T.StructType(fields))


def check_count(frame, expected, label):
    count = frame.count()
    if count != expected:
        raise ValueError(f"{label}: expected {expected} rows, got {count}")
    print(f"{label}: {count} rows", flush=True)
    return frame


def build(spark, gold_dir, connection, snapshot_ms=None):
    tables = {name: read_gold(spark, name, gold_dir, connection, snapshot_ms) for name in GOLD}
    values = tables["fact_player_valuation"].withColumn("_LAST_VALUATION", F.max("VALUATION_DATE").over(
        Window.partitionBy("PLAYER_ID"))).persist(StorageLevel.DISK_ONLY)
    summary = values.agg(
        F.count("*").alias("total"), F.countDistinct(F.struct(*KEY)).alias("distinct_keys"),
        F.count(F.when(F.col(VALUE) > 0, 1)).alias("eligible"), F.max("VALUATION_DATE").alias("cutoff"),
        F.count(F.when(F.col("PLAYER_ID").isNull() | F.col("VALUATION_DATE").isNull() |
                       F.col(VALUE).isNull() | ~F.col(VALUE).between(0, MAX_MARKET_VALUE) |
                       (F.col(VALUE) % 1 != 0), 1)).alias("invalid"),
    ).first()
    if summary.invalid or summary.total != summary.distinct_keys or not summary.eligible:
        raise ValueError(f"Invalid Gold valuations: {summary}")
    print(f"Gold valuations: {summary}", flush=True)
    candidates = valuation_candidates(values).persist(StorageLevel.DISK_ONLY)
    target = check_count(build_target(values, candidates, summary.cutoff).localCheckpoint(eager=True),
                         summary.eligible, "04 target")
    target.groupBy("ESTADO_VENTANA", "ESTADO_ETIQUETA", TARGET).count().orderBy("ESTADO_ETIQUETA", TARGET).show()
    players = tables["dim_player"].select("PLAYER_ID", *PROFILE)
    competitions = tables["dim_competition"]
    games = tables["fact_player_match"].persist(StorageLevel.DISK_ONLY)
    events = tables["fact_match_event"].persist(StorageLevel.DISK_ONLY)
    transfers = tables["fact_transfer"].persist(StorageLevel.DISK_ONLY)
    result = target

    def attach(block, label, keys=KEY):
        nonlocal result
        previous = result
        result = previous.join(block, keys, "left")
        order = [*previous.columns, *[c for c in block.columns if c not in keys]]
        # Cut the logical plan before the next block reuses these keys.
        result = result.select(*order).localCheckpoint(eager=True)
        check_count(result, summary.eligible, label)

    profile = players.columns.copy()
    profile.remove("PLAYER_ID")
    profile.insert(1, "EDAD")
    demographics = target.select(*KEY).join(players, "PLAYER_ID", "left").withColumn(
        "EDAD", F.datediff("VALUATION_DATE", "DATE_OF_BIRTH") / F.lit(365.2425))
    attach(demographics.select(*KEY, *profile), "A player profile")
    attach(valuation_history(values, candidates), "B valuation history")
    candidates.unpersist()
    attach(games_features(target, games, competitions), "C matches")
    attach(events_features(target, events), "D events")
    events.unpersist()
    attach(transfers_features(target, transfers), "E transfers")
    attach(competitions.select("COMPETITION_ID", *[F.col(c).alias(n) for c, n in COMPETITION.items()],
                               F.lit(1).alias("LIGA_CUBIERTA_DIM")),
           "F competition", ["COMPETITION_ID"])
    attach(economic_features(spark, values, "CLUB_ID", "CLUB"), "F club valuations")
    attach(economic_features(spark, values, "COMPETITION_ID", "LIGA"), "F league valuations")
    values.unpersist()
    team, member = club_activity(target, games)
    attach(team, "F club games", ["CLUB_ID", "VALUATION_DATE"])
    attach(member, "F matches for current club", ["PLAYER_ID", "CLUB_ID", "VALUATION_DATE"])
    attach(competition_activity(target, games), "F competition games", ["COMPETITION_ID", "VALUATION_DATE"])
    attach(tables["dim_club"].withColumn("CLUB_CUBIERTO_DIM", F.lit(1)), "F club coverage", ["CLUB_ID"])
    attach(club_transfers(target, transfers, "TO_CLUB_ID", "ENTRADA", "GASTO"), "F club arrivals", ["CLUB_ID", "VALUATION_DATE"])
    attach(club_transfers(target, transfers, "FROM_CLUB_ID", "SALIDA", "INGRESO"), "F club departures", ["CLUB_ID", "VALUATION_DATE"])
    games.unpersist()
    transfers.unpersist()
    result = result.withColumns({
        "MES_VALORACION": F.month("VALUATION_DATE"), "ANIO_VALORACION": F.year("VALUATION_DATE"),
        "LIGA_CUBIERTA_DIM": F.coalesce(F.col("LIGA_CUBIERTA_DIM"), F.lit(0)),
        "CLUB_CUBIERTO_DIM": F.coalesce(F.col("CLUB_CUBIERTO_DIM"), F.lit(0)),
    })
    check_count(result.select(*KEY).distinct(), summary.eligible, "05 unique player/date keys")
    return target, result, summary.cutoff


def export(frame, path, projection=None):
    # The driver owns Kestra's working directory. Stream the worker partitions to it.
    partitions = int(frame.sparkSession.conf.get("spark.sql.shuffle.partitions"))
    ordered = frame.repartitionByRange(partitions, *KEY).sortWithinPartitions(*KEY)
    selections = [(path, len(frame.columns))]
    if projection:
        selections.append(projection)
    with tempfile.TemporaryDirectory(prefix=".spark-", dir=path.parent) as staging:
        with ExitStack() as files:
            writers = []
            for destination, width in selections:
                temporary = Path(staging) / destination.name
                file = files.enter_context(temporary.open("w", encoding="utf-8", newline=""))
                writer = csv.writer(file, lineterminator="\n")
                writer.writerow(frame.columns[:width])
                writers.append((writer, width))
            for row in ordered.toLocalIterator():
                for writer, width in writers:
                    writer.writerow(row[:width])
        for destination, _ in selections:
            (Path(staging) / destination.name).replace(destination)


def export_dictionary(frame, catalog, path, projection):
    multiline = F.lit(False)
    for field in frame.schema:
        if isinstance(field.dataType, T.StringType):
            multiline = multiline | F.col(field.name).rlike(r"[\r\n]")
    audit = frame.agg(F.count("*").alias("_ROWS"), F.count(F.when(multiline, 1)).alias("_MULTILINE"),
                      *[F.count(name).alias(name) for name in frame.columns]).first()
    if audit["_MULTILINE"]:
        raise ValueError("The PSet 3 reader requires one physical CSV line per observation")
    rows = []
    count = audit["_ROWS"]
    for field in frame.schema:
        nulls = count - audit[field.name]
        rows.append(dict(catalog[field.name], dtype=field.dataType.simpleString(), n=count,
                         nulos=nulls, nulos_pct=100 * nulls / count))
    original_fields = ["bloque", "fuente", "columna", "descripcion", "dtype", "n", "nulos", "nulos_pct"]
    fields = [*original_fields, "disponibilidad", "regla_nulos", "uso", "entrada_07"]
    legacy_path, legacy_width = projection
    for destination, headers, records in ((path, fields, rows), (legacy_path, original_fields, rows[:legacy_width])):
        staging = destination.with_suffix(".tmp")
        with staging.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, headers, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
        staging.replace(destination)


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def origen_gold(spark, gold_dir, connection):
    if gold_dir:
        return None, {"tipo": "csv", "tablas": {table: sha256(gold_dir / f"{table}.csv") for table in GOLD}}
    query = "SELECT DATE_PART(epoch_millisecond, CURRENT_TIMESTAMP()) AS SNAPSHOT_MS"
    row = spark.read.format("net.snowflake.spark.snowflake").options(**connection).option("query", query).load().first()
    snapshot_ms = int(row["SNAPSHOT_MS"])
    schema = f'{connection["sfDatabase"]}.{connection["sfSchema"]}'
    return snapshot_ms, {
        "tipo": "snowflake", "timestamp_utc_ms": snapshot_ms,
        "tablas": [f"{schema}.{table.upper()}" for table in GOLD],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gold-dir", type=Path, help="Read the Gold inputs from exported CSVs")
    cli.add_argument("--output-dir", type=Path, required=True)
    args = cli.parse_args()
    if not args.gold_dir:
        connection = {f"sf{key.title()}": os.environ[f"ENV_SNOWFLAKE_{key.upper()}"]
                      for key in ("user", "password", "role", "warehouse", "database")}
        connection["sfURL"] = os.environ["ENV_SNOWFLAKE_ACCOUNT"] + ".snowflakecomputing.com"
        connection["sfSchema"] = os.environ["ENV_SNOWFLAKE_GOLD_SCHEMA"]
    else:
        connection = None

    args.output_dir.mkdir(parents=True, exist_ok=True)
    with Path(__file__).with_name("05_catalogo_columnas.csv").open(encoding="utf-8-sig", newline="") as file:
        catalog = {row["columna"]: row for row in csv.DictReader(file)}
    legacy_width = len(catalog)
    with Path(__file__).with_name("05_insumos_ml.csv").open(encoding="utf-8-sig", newline="") as file:
        catalog.update({row["columna"]: row for row in csv.DictReader(file)})
    spark = (SparkSession.builder.appName("Transfermarkt player valuation OBT")
             .config("spark.sql.maxPlanStringLength", "20000").getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    try:
        snapshot_ms, gold = origen_gold(spark, args.gold_dir, connection)
        target, base, cutoff = build(spark, args.gold_dir, connection, snapshot_ms)
        if len(base.columns) != len(catalog) or set(base.columns) != set(catalog) or list(catalog)[:14] != STAGE_04:
            raise ValueError(f"OBT columns differ from the published catalog: {base.columns}")
        base = base.select(*catalog)
        export_dictionary(base, catalog, args.output_dir / "05_diccionario_columnas.csv",
                          (args.output_dir / "05_diccionario_columnas_pset3.csv", legacy_width))
        export(target, args.output_dir / "04_dataset_objetivo.csv")
        obt = args.output_dir / "05_dataset_base.csv"
        export(base, obt,
               (args.output_dir / "05_dataset_base_pset3.csv", legacy_width))
        if connection:
            base.write.format("net.snowflake.spark.snowflake").options(**connection).option(
                "dbtable", "OBT_PLAYER_VALUATION").option("usestagingtable", "on").mode("overwrite").save()
        manifest = {
            "corte_datos": cutoff.isoformat(), "sha256_obt": sha256(obt), "gold": gold,
        }
        (args.output_dir / "05_linaje_obt.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
