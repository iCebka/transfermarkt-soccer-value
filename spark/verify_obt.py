from datetime import date, timedelta
from decimal import Decimal
from math import log
from statistics import stdev
import unittest

from pyspark.sql import SparkSession, Window, functions as F

from spark.obt_player_valuation import (
    build_target, competition_activity, economic_history, games_features, transfers_features,
    valuation_candidates, valuation_returns,
)


class ValuationOBTTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spark = (SparkSession.builder.master("local[2]").appName("OBT contract tests")
                     .config("spark.sql.shuffle.partitions", "4").config("spark.ui.enabled", "false").getOrCreate())

    @classmethod
    def tearDownClass(cls):
        cls.spark.stop()

    def test_inclusive_bounds_threshold_and_provisional_label(self):
        opening = date(2020, 2, 29)
        goal = date(2021, 2, 28)
        floor = goal - timedelta(days=90)
        ceiling = goal + timedelta(days=90)
        later = date(2021, 6, 1)
        observations = [
            (1, opening, 100), (1, goal, 80), (1, ceiling, 70), (1, ceiling + timedelta(days=1), 1),
            (2, opening, 100), (2, floor, 0),
            (3, opening, 100), (3, floor - timedelta(days=1), 50), (3, ceiling + timedelta(days=1), 50),
            (4, opening, 100), (5, later, 100), (5, date(2022, 6, 1), 60),
        ]
        rows = [(player, day, int(day.strftime("%Y%m%d")), 1, "X", Decimal(amount))
                for player, day, amount in observations]
        values = self.spark.createDataFrame(
            rows, "PLAYER_ID long, VALUATION_DATE date, VALUATION_DATE_KEY long, CLUB_ID long, COMPETITION_ID string, "
            "MARKET_VALUE_IN_EUR decimal(24,2)",
        ).withColumn("_LAST_VALUATION", F.max("VALUATION_DATE").over(Window.partitionBy("PLAYER_ID")))
        output = build_target(values, valuation_candidates(values), date(2022, 6, 1))
        result = {row.PLAYER_ID: row for row in output.where(F.col("VALUATION_DATE").isin(opening, later)).collect()}
        self.assertEqual((result[1].FUT_FECHA, result[1].TARGET_CAIDA30_12M), (ceiling, 1))
        self.assertEqual((result[2].FUT_FECHA, result[2].TARGET_CAIDA30_12M), (floor, 1))
        self.assertEqual((result[3].ESTADO_ETIQUETA, result[3].TARGET_CAIDA30_12M), ("desconocida_hueco", None))
        self.assertEqual(result[4].ESTADO_ETIQUETA, "desconocida_serie_terminada")
        self.assertEqual((result[5].ESTADO_ETIQUETA, result[5].TARGET_CAIDA30_12M), ("inmadura_con_candidata", 1))
        self.assertEqual(output.count(), len(observations) - 1)

    def test_match_window_excludes_observation_date(self):
        when = date(2023, 7, 1)
        base = self.spark.createDataFrame([(1, when), (2, when)], "PLAYER_ID long, VALUATION_DATE date")
        games = self.spark.createDataFrame(
            [(1, when - timedelta(days=days), "A", minutes, 0, 0, False, None, 0, 0, True)
             for days, minutes in [(365, 90), (181, 18), (180, 0), (1, 30), (0, 75)]],
            "PLAYER_ID long, GAME_DATE date, COMPETITION_ID string, MINUTES_PLAYED long, GOALS long, ASSISTS long, "
            "IS_STARTER boolean, IS_CAPTAIN boolean, YELLOW_CARDS long, RED_CARDS long, IS_WIN boolean",
        )
        competition = self.spark.createDataFrame(
            [("A", "domestic_league", "first_tier")], "COMPETITION_ID string, TYPE string, SUB_TYPE string",
        )
        rows = {row.PLAYER_ID: row for row in games_features(base, games, competition).collect()}
        self.assertEqual((rows[1].MINUTOS_180D, rows[1].MINUTOS_180D_ANTERIORES, rows[1].MINUTOS_365D), (30, 18, 138))
        self.assertEqual((rows[2].PARTIDOS_REGISTRADOS_180D, rows[2].MINUTOS_180D), (0, None))
        self.assertIsNone(rows[1].CAPITANIAS_180D)

    def test_ambiguous_transfer_keeps_date_and_known_zero(self):
        when = date(2023, 7, 1)
        previous = when - timedelta(days=1)
        base = self.spark.createDataFrame([(1, when)], "PLAYER_ID long, VALUATION_DATE date")
        transfers = self.spark.createDataFrame(
            [(1, previous, Decimal(0), Decimal(100), 10, 20), (1, previous, None, Decimal(200), 20, 30),
             (1, when, Decimal(10), Decimal(10), 30, 40)],
            "PLAYER_ID long, TRANSFER_DATE date, TRANSFER_FEE decimal(24,2), MARKET_VALUE_IN_EUR decimal(24,2), "
            "FROM_CLUB_ID long, TO_CLUB_ID long",
        )
        row = transfers_features(base, transfers).first()
        self.assertEqual(row.FECHA_ULT_TRANSFER, previous)
        self.assertIsNone(row.ULT_TRANSFER_FEE)
        self.assertIsNone(row.ULT_TRANSFER_TO_CLUB_ID)
        self.assertEqual((row.N_TRANSFER_HIST, row.N_TRANSFER_SIN_COSTO_HIST, row.SUM_TRANSFER_FEE_HIST), (2, 1, 0))

    def test_rate_inputs_share_the_same_known_appearances(self):
        when = date(2023, 7, 1)
        base = self.spark.createDataFrame([(1, when), (2, when)], "PLAYER_ID long, VALUATION_DATE date")
        games = self.spark.createDataFrame(
            [(1, when - timedelta(days=days), "A", minutes, goals, assists, False, None, 0, 0, True)
             for days, minutes, goals, assists in [(365, 40, 3, 1), (180, 80, 2, None), (3, None, 8, 9),
                                                    (1, 0, 0, 0), (0, 300, 20, 20)]],
            "PLAYER_ID long, GAME_DATE date, COMPETITION_ID string, MINUTES_PLAYED long, GOALS long, ASSISTS long, "
            "IS_STARTER boolean, IS_CAPTAIN boolean, YELLOW_CARDS long, RED_CARDS long, IS_WIN boolean",
        )
        competition = self.spark.createDataFrame(
            [("A", "domestic_league", "first_tier")], "COMPETITION_ID string, TYPE string, SUB_TYPE string",
        )
        rows = {row.PLAYER_ID: row for row in games_features(base, games, competition).collect()}
        played, absent = rows[1], rows[2]
        self.assertEqual((played.N_MINUTOS_VALIDOS_180D, played.N_GOLES_VALIDOS_180D, played.N_TITULARIDAD_VALIDOS_180D,
                          played.N_CAPITANIA_VALIDOS_180D), (2, 3, 3, 0))
        self.assertEqual((played.GOLES_CON_MINUTOS_VALIDOS_180D, played.MINUTOS_CON_GOLES_VALIDOS_180D), (2, 80))
        self.assertEqual((played.GA_CON_MINUTOS_VALIDOS_180D, played.MINUTOS_CON_GA_VALIDOS_180D), (0, 0))
        self.assertEqual((played.GA_CON_MINUTOS_VALIDOS_365D, played.MINUTOS_CON_GA_VALIDOS_365D), (4, 40))
        self.assertEqual((absent.N_GOLES_VALIDOS_180D, absent.GOLES_CON_MINUTOS_VALIDOS_180D), (0, None))

    def test_return_windows_follow_observations_across_nulls_and_flats(self):
        opening = date(2020, 1, 1)
        amounts = [100, 200, 400, 400, 0, 800, 1600, 400, 200]
        order = Window.partitionBy("PLAYER_ID").orderBy("VALUATION_DATE")
        values = self.spark.createDataFrame(
            [(1, opening + timedelta(days=day), value) for day, value in enumerate(amounts)],
            "PLAYER_ID long, VALUATION_DATE date, MARKET_VALUE_IN_EUR long",
        ).withColumn("VALOR_ANTERIOR_EUR", F.lag("MARKET_VALUE_IN_EUR").over(order))
        rows = valuation_returns(values, order).orderBy("VALUATION_DATE").collect()
        self.assertEqual([r.RACHA_VALOR for r in rows], [None, 1, 2, 0, None, None, 1, -1, -2])
        self.assertIsNone(rows[1].VOLATILIDAD_4_RET)
        self.assertAlmostEqual(rows[2].VOLATILIDAD_4_RET, 0)
        self.assertAlmostEqual(rows[7].VOLATILIDAD_4_RET, stdev([log(2), -log(4)]))

    def test_competition_counts_distinct_games_before_valuation(self):
        when = date(2023, 7, 1)
        base = self.spark.createDataFrame([("A", when), ("B", when), (None, when)],
                                          "COMPETITION_ID string, VALUATION_DATE date")
        games = self.spark.createDataFrame(
            [(1, when - timedelta(days=365), "A"), (1, when - timedelta(days=365), "A"),
             (2, when - timedelta(days=366), "A"), (3, when, "A")],
            "GAME_ID long, GAME_DATE date, COMPETITION_ID string",
        )
        rows = competition_activity(base, games).collect()
        self.assertEqual({r.COMPETITION_ID: r.LIGA_PARTIDOS_REGISTRADOS_365D for r in rows}, {"A": 1, "B": 0})

    def test_economic_context_updates_before_same_day_queries(self):
        records = [(1, 1, 1, 10), (1, 1, 2, 20), (2, 0, 1, 10), (2, 1, 3, 40), (2, 1, 4, 0)]
        result = {(player, day): (avg, median, count)
                  for player, day, avg, median, count in economic_history(records)}
        self.assertEqual(result[1, 1], (20, 20, 1))
        self.assertEqual(result[2, 1], (10, 10, 1))
        self.assertEqual(result[3, 2], (10, 10, 2))
        self.assertNotIn((4, 2), result)


if __name__ == "__main__":
    unittest.main()
