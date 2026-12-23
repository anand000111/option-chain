"""OI Structure engine ke unit tests (koi network call nahi)."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import dataparser as dp
import oi_structure as oi

IST = timezone(timedelta(hours=5, minutes=30))


class RunScoreTest(unittest.TestCase):

  def test_dot_ball(self):
    self.assertEqual(oi.run_score(0)["level"], "dot")
    self.assertEqual(oi.run_score(99_999)["label"], "dot ball")

  def test_one_run(self):
    self.assertEqual(oi.run_score(100_000)["label"], "1 run")
    self.assertEqual(oi.run_score(499_999)["runs"], 1)

  def test_four_runs(self):
    self.assertEqual(oi.run_score(500_000)["label"], "4 runs")

  def test_six_runs(self):
    self.assertEqual(oi.run_score(1_500_000)["label"], "6 runs")
    self.assertEqual(oi.run_score(-2_581_000)["label"], "6 runs")

  def test_sign_ignore(self):
    self.assertEqual(oi.run_score(-750_000)["runs"], oi.run_score(750_000)["runs"])


class VerdictTest(unittest.TestCase):
  """Numbers videoclip ke IndexOI sheet se liye gaye hain."""

  def test_support(self):
    # 25,800 : call 33,84,095 ; put 40,54,505 -> difference +6,70,410 -> Support
    info = oi.verdict(33_84_095, 40_54_505)
    self.assertEqual(info["text"], "Support")
    self.assertEqual(info["side"], "support")
    self.assertEqual(info["delta"], 670_410)

  def test_resistance(self):
    # 25,850 : difference -4,39,140 -> Resistance (strong nahi)
    self.assertEqual(oi.verdict(30_48_825, 26_09_685)["text"], "Resistance")

  def test_strong_resistance(self):
    # 25,900 : difference -18,37,420 -> Strong Resistance
    self.assertEqual(oi.verdict(32_48_440, 14_11_020)["text"], "Strong Resistance")

  def test_strong_support(self):
    # 25,700 : call -23,23,620 ; put 67,44,465 -> difference +90,68,085
    self.assertEqual(oi.verdict(-23_23_620, 67_44_465)["text"], "Strong Support")

  def test_neutral(self):
    self.assertEqual(oi.verdict(50_000, 60_000)["text"], "Neutral")


def _snapshot(spot, rows, stamp=None):
  # Default stamp = abhi ka IST time, warna test calendar date par depend karega
  # (raat 12 baje ke baad "aaj" badal jaata hai aur fixture stale ho jaati hai).
  return {
      "t": (stamp or datetime.now(IST)).isoformat(),
      "spot": spot,
      "source": "test",
      "strikes": {
          float(strike): {
              "call_oi": call_oi, "put_oi": put_oi,
              "call_chg": call_chg, "put_chg": put_chg,
              "call_vol": call_vol, "put_vol": put_vol,
              "call_ltp": 100.0, "put_ltp": 100.0,
          }
          for strike, (call_oi, put_oi, call_chg, put_chg, call_vol, put_vol) in rows.items()
      },
  }


BASE_ROWS = {
    25_750: (1_000_000, 200_000, -100_000, 400_000, 5_000, 6_000),
    25_800: (2_000_000, 3_000_000, 3_384_095, 4_054_505, 7_000, 8_000),
    25_850: (3_000_000, 1_500_000, 3_048_825, 2_609_685, 9_000, 10_000),
    25_900: (4_000_000, 900_000, 3_248_440, 1_411_020, 11_000, 12_000),
    25_950: (500_000, 400_000, 50_000, 60_000, 1_000, 2_000),
}


class HistoryTest(unittest.TestCase):

  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    self.patch = patch.object(oi, "HISTORY_DIR", Path(self.tmp.name))
    self.patch.start()
    self.addCleanup(self.patch.stop)
    oi._samples_cache.clear()

  FIXED = datetime(2026, 12, 22, 10, 0, tzinfo=IST)

  def _fixed(self):
    return _snapshot(25_787.0, BASE_ROWS, self.FIXED)

  def _write(self, snapshot):
    oi._append_sample("NIFTY", oi._compact_sample(snapshot))

  def test_append_and_load(self):
    self._write(self._fixed())
    loaded = oi._load_day("NIFTY", datetime(2026, 12, 22).date())
    self.assertEqual(len(loaded), 1)
    self.assertEqual(loaded[0]["spot"], 25_787.0)

  def test_bucket_change_in_difference(self):
    first = datetime(2026, 12, 22, 10, 0, tzinfo=IST)
    grow = {strike: (v[0], v[1], v[2], v[3] + 200_000, v[4], v[5])
            for strike, v in BASE_ROWS.items()}
    self._write(_snapshot(25_780.0, BASE_ROWS, first))
    self._write(_snapshot(25_790.0, grow, first + timedelta(minutes=3)))

    rows = oi._bucket_rows("NIFTY", first.date(), 3, [25_800.0, 25_850.0, 25_900.0])
    self.assertEqual(len(rows), 2)
    # Pehla bucket: 3 strikes ka put - call
    self.assertEqual(rows[0]["call_chg"], 33_84_095 + 30_48_825 + 32_48_440)
    self.assertEqual(rows[0]["put_chg"], 40_54_505 + 26_09_685 + 14_11_020)
    self.assertEqual(rows[0]["difference"], 80_75_210 - 96_81_360)
    # Doosre bucket me har put change +2,00,000 -> difference 6,00,000 badha
    self.assertEqual(rows[1]["change"], 600_000)
    self.assertEqual(rows[1]["runs"], 4)          # 5L-15L => 4 runs
    self.assertEqual(rows[1]["reversal"], "BULLISH")

  def test_available_dates(self):
    self._write(self._fixed())
    self.assertEqual(oi.available_dates("NIFTY"), ["2026-12-22"])

  def test_history_endpoint_shape(self):
    self._write(self._fixed())
    payload = oi.history("NIFTY", "2026-12-22")
    self.assertEqual(payload["samples"][0]["time"], "10:00:00")
    self.assertEqual(payload["samples"][0]["strikes"], 5)


def _sequence(increments, strike=25_800.0, start_spot=25_800.0):
  """Buckets banao jahan har bucket ka change in difference = increments[i].

  Pehla sample baseline (difference 0) hota hai, isliye har increment apne
  bucket me "change" ban ke aata hai.
  """
  samples = []
  base = datetime(2026, 12, 22, 9, 21, tzinfo=IST)
  cumulative = 0
  samples.append(_snapshot(start_spot,
                           {int(strike): (1_000_000, 1_000_000, 0, 0, 0, 0)}, base))
  for position, step in enumerate(increments):
    cumulative += step
    rows = {int(strike): (1_000_000, 1_000_000, 0, cumulative, 0, 0)}
    samples.append(_snapshot(start_spot, rows,
                             base + timedelta(minutes=3 * (position + 1))))
  return samples


class RunConfirmationTest(unittest.TestCase):
  """Video 1 ke examples: 1 run x3, 4 runs x2, 6 runs x1, tolerance."""

  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    patch.object(oi, "HISTORY_DIR", Path(self.tmp.name)).start()
    self.addCleanup(patch.stopall)
    oi._samples_cache.clear()

  def rows(self, increments):
    for sample in _sequence(increments):
      oi._append_sample("NIFTY", oi._compact_sample(sample))
    # baseline bucket (change 0) hata do
    return oi._bucket_rows("NIFTY", datetime(2026, 12, 22).date(), 3, [25_800.0])[1:]

  def test_one_run_needs_three(self):
    rows = self.rows([100_000, 200_000, 300_000])   # 3 lakh, 2 lakh, 4 lakh type
    self.assertEqual([row["runs_level"] for row in rows], ["one", "one", "one"])
    self.assertFalse(rows[0]["confirmed"])
    self.assertFalse(rows[1]["confirmed"])
    self.assertTrue(rows[2]["confirmed"])
    self.assertEqual(rows[2]["confirm_count"], 3)

  def test_four_runs_needs_two(self):
    rows = self.rows([800_000, 900_000])            # 8 lakh, 9 lakh
    self.assertEqual(rows[0]["runs_label"], "4 runs")
    self.assertFalse(rows[0]["confirmed"])
    self.assertTrue(rows[1]["confirmed"])
    self.assertEqual(rows[1]["confirm_count"], 2)

  def test_six_runs_needs_one(self):
    rows = self.rows([1_700_000])                   # 17 lakh
    self.assertEqual(rows[0]["runs_label"], "6 runs")
    self.assertTrue(rows[0]["confirmed"])

  def test_six_lakh_plus_ten_lakh_is_four_runs(self):
    rows = self.rows([600_000, 1_000_000])          # video ka sawaal
    self.assertEqual([row["runs_label"] for row in rows], ["4 runs", "4 runs"])
    self.assertTrue(rows[1]["confirmed"])

  def test_tolerance_six_runs(self):
    rows = self.rows([1_461_000])                   # 14.61 lakh -> 6 runs (concession)
    self.assertEqual(rows[0]["runs_label"], "6 runs")
    self.assertTrue(rows[0]["confirmed"])

  def test_opposite_colour_resets_streak(self):
    rows = self.rows([100_000, -200_000, -300_000])
    self.assertEqual(rows[0]["confirm_count"], 1)
    self.assertEqual(rows[1]["confirm_count"], 1)   # colour badla -> reset
    self.assertEqual(rows[2]["confirm_count"], 2)   # ab 2 negative
    self.assertFalse(rows[2]["confirmed"])

  def test_dot_ball_resets_streak(self):
    rows = self.rows([100_000, 200_000, 50_000, 300_000, 200_000])
    self.assertEqual(rows[2]["runs_level"], "dot")
    self.assertEqual(rows[3]["confirm_count"], 1)
    self.assertFalse(rows[3]["confirmed"])


def _row(spot, change, difference, confirmed, runs_level="six", signal="6 runs confirmed"):
  return {"spot": spot, "change": change, "difference": difference,
          "runs_level": runs_level, "signal": signal, "confirmed": confirmed,
          "has_previous": True}


class TradePlanTest(unittest.TestCase):
  """Video 1: sirf 100-level par, candle+data match, SL 25, Gann targets."""

  def setUp(self):
    self.hundred = oi.hundred_levels(25_780.0, above=5, below=5)
    self.gann = oi.gann_levels(25_780.0, above=6, below=6)
    self.market = {"open": True, "note": "live"}
    self.session = oi._session_info(datetime(2026, 12, 22, 9, 45, tzinfo=IST))

  def test_resistance_trade_at_level(self):
    rows = [
        _row(25_812.0, -100_000, -400_000, False, "one", "1 run 1/3"),
        _row(25_796.0, -900_000, -1_300_000, True),
    ]
    plan = oi._trade_plan(25_796.0, rows, self.hundred, self.gann, {}, self.market, self.session)
    self.assertEqual(plan["direction"], "PUT buy (resistance trade)")
    self.assertTrue(plan["trade_ready"])
    self.assertEqual(plan["stop_loss"]["price"], 25_821.0)
    self.assertTrue(plan["targets"])
    self.assertLess(plan["targets"][0]["price"], 25_796.0)

  def test_no_trade_between_levels(self):
    rows = [_row(25_850.0, -900_000, -1_300_000, True),
            _row(25_852.0, -900_000, -1_300_000, True)]
    plan = oi._trade_plan(25_852.0, rows, self.hundred, self.gann, {}, self.market, self.session)
    self.assertEqual(plan["direction"], "NO TRADE")
    self.assertFalse(plan["trade_ready"])
    self.assertIn("beech", plan["reason"])

  def test_dot_ball_blocks_trade(self):
    rows = [_row(25_808.0, -40_000, -40_000, False, "dot", "dot ball"),
            _row(25_796.0, -60_000, -100_000, False, "dot", "dot ball")]
    plan = oi._trade_plan(25_796.0, rows, self.hundred, self.gann, {}, self.market, self.session)
    self.assertEqual(plan["direction"], "NO TRADE")
    self.assertIn("bucket", plan["reason"].lower())

  def test_candle_data_mismatch_blocks(self):
    # spot upar gaya (+), par data negative -> match nahi
    rows = [_row(25_790.0, -900_000, -1_300_000, True),
            _row(25_798.0, -900_000, -1_300_000, True)]
    plan = oi._trade_plan(25_798.0, rows, self.hundred, self.gann, {}, self.market, self.session)
    self.assertEqual(plan["direction"], "NO TRADE")
    self.assertIn("direction", plan["reason"].lower())

  def test_support_trade_with_retracement(self):
    rows = [
        _row(25_796.0, 200_000, 500_000, True, "one", "1 run 3/3"),
        _row(25_812.0, 900_000, 1_400_000, True),
    ]
    plan = oi._trade_plan(25_812.0, rows, self.hundred, self.gann, {}, self.market, self.session)
    self.assertEqual(plan["direction"], "CALL buy (support trade)")
    self.assertEqual(plan["stop_loss"]["price"], 25_787.0)
    self.assertEqual(plan["data_sign"], "bullish")
    self.assertGreater(plan["targets"][0]["price"], 25_812.0)

  def test_sideways_exit_warning(self):
    rows = [_row(25_795.0, -900_000, -1_300_000, True),
            _row(25_796.0, -900_000, -1_300_000, True),
            _row(25_797.0, -900_000, -1_300_000, True)]
    plan = oi._trade_plan(25_797.0, rows, self.hundred, self.gann, {}, self.market, self.session)
    self.assertTrue(any("Sideways" in item for item in plan["exit_warnings"]))

  def test_session_window(self):
    evening = oi._session_info(datetime(2026, 12, 22, 18, 0, tzinfo=IST))
    self.assertFalse(evening["morning_window"])
    morning = oi._session_info(datetime(2026, 12, 22, 9, 20, tzinfo=IST))
    self.assertTrue(morning["morning_window"])
    self.assertTrue(morning["warmup"])


FAKE_BREADTH = {
    "data": [
        {"symbol": "NIFTY 50", "priority": 0, "pChange": 0.5, "lastPrice": 25_787.0},
        {"symbol": "AAA", "priority": 1, "pChange": 2.5, "lastPrice": 100.0},
        {"symbol": "BBB", "priority": 1, "pChange": 1.1, "lastPrice": 200.0},
        {"symbol": "CCC", "priority": 1, "pChange": 0.1, "lastPrice": 300.0},
        {"symbol": "DDD", "priority": 1, "pChange": -0.05, "lastPrice": 400.0},
        {"symbol": "EEE", "priority": 1, "pChange": -1.4, "lastPrice": 500.0},
    ]
}


class BreadthTest(unittest.TestCase):

  def setUp(self):
    oi._BREADTH_NSE_DEAD = False
    oi.dp._payload_cache.clear()

  def tearDown(self):
    oi._BREADTH_NSE_DEAD = False
    oi.dp._payload_cache.clear()

  def test_counts_and_verdict(self):
    with patch.object(dp, "_nse_json", lambda path, params=None: FAKE_BREADTH):
      oi.dp._payload_cache.clear()
      breadth = oi.market_breadth("NIFTY")
    self.assertTrue(breadth["available"])
    self.assertEqual(breadth["total"], 5)          # index row chhod di
    self.assertEqual(breadth["rising"], 2)         # > +0.25%
    self.assertEqual(breadth["falling"], 1)        # < -0.25%
    self.assertEqual(breadth["flat"], 2)           # ±0.25% ke andar
    self.assertEqual(breadth["verdict"], "BULLISH")
    self.assertEqual(breadth["stocks"][0]["symbol"], "AAA")

  def test_nse_down_uses_yahoo_fallback(self):
    """NSE ka equity-stockIndices 404 de raha hai -> Yahoo spark fallback chale."""
    def boom(path, params=None):
      raise AssertionError("NSE fail hona chahiye")
    fake = {"RELIANCE": (1.4, 2_900.0), "TCS": (-0.9, 3_400.0), "INFY": (0.1, 1_500.0)}
    with patch.object(dp, "_nse_json", boom), \
         patch.object(oi, "_yahoo_quote_changes", lambda syms: {k: fake[k] for k in syms if k in fake}):
      oi.dp._payload_cache.clear()
      breadth = oi.market_breadth("NIFTY")
    self.assertTrue(breadth["available"])
    self.assertEqual(breadth["total"], 3)           # sirf jinke data mile
    self.assertEqual(breadth["rising"], 1)
    self.assertEqual(breadth["falling"], 1)
    self.assertEqual(breadth["flat"], 1)
    self.assertEqual(breadth["verdict"], "NEUTRAL")
    self.assertIn("Yahoo", breadth["source"])

  def test_sensex_breadth_via_yahoo(self):
    def boom(path, params=None):
      raise AssertionError("SENSEX NSE par nahi jaana chahiye")
    with patch.object(dp, "_nse_json", boom), \
         patch.object(oi, "_yahoo_quote_changes", lambda syms: {s: (0.5, 100.0) for s in syms[:10]}):
      oi.dp._payload_cache.clear()
      breadth = oi.market_breadth("SENSEX")
    self.assertTrue(breadth["available"])
    self.assertEqual(breadth["total"], 10)
    self.assertEqual(breadth["verdict"], "BULLISH")

  def test_safe_wrappers_never_raise(self):
    def boom(index):
      raise RuntimeError("feed phat gaya")
    with patch.object(oi, "market_breadth", boom), patch.object(oi, "index_strip", boom):
      breadth = oi._safe_breadth("NIFTY")
      strip = oi._safe_strip()
    self.assertFalse(breadth["available"])
    self.assertIn("error", breadth["reason"].lower())
    self.assertEqual(strip, [])

  def test_nothing_available_returns_reason(self):
    def boom(path, params=None):
      raise AssertionError("NSE down")
    with patch.object(dp, "_nse_json", boom), \
         patch.object(oi, "_yahoo_quote_changes", lambda syms: {}):
      oi.dp._payload_cache.clear()
      breadth = oi.market_breadth("NIFTY")
    self.assertFalse(breadth["available"])
    self.assertIn("reason", breadth)

  def test_index_strip(self):
    fake = {"data": [
        {"index": "NIFTY 50", "last": 25_787.4, "variation": 128.4, "percentChange": 0.5},
        {"index": "NIFTY BANK", "last": 63_571.35, "variation": -510.4, "percentChange": -0.8},
        {"index": "NIFTY IT", "last": 1.0, "variation": 0.0, "percentChange": 0.0},
    ]}
    with patch.object(dp, "_nse_json", lambda path, params=None: fake):
      oi.dp._payload_cache.clear()
      strip = oi.index_strip()
    self.assertEqual([row["name"] for row in strip], ["NIFTY 50", "NIFTY BANK"])
    self.assertEqual(strip[1]["percent"], -0.8)


class BandTest(unittest.TestCase):

  def test_bands_and_ceiling_floor(self):
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    strikes = sorted(snapshot["strikes"])
    bands = oi._strike_bands(snapshot, strikes, 25_787.0)
    self.assertEqual(bands["resistance"][0]["label"], "R1")
    self.assertGreaterEqual(bands["resistance"][0]["strike"], 25_787.0)
    self.assertLessEqual(bands["support"][0]["strike"], 25_787.0)
    self.assertIn("ceiling", bands["note"])
    # R1 = sabse zyada call OI wali strike spot ke upar (25,900 -> 40L)
    self.assertEqual(bands["resistance"][0]["strike"], 25_900)


class BiasHoldTest(unittest.TestCase):

  def test_held_for_counts_same_bias(self):
    rows = [
        {"difference": -100},
        {"difference": 500},
        {"difference": 900},
        {"difference": 1_200},
    ]
    hold = oi._bias_hold(rows, 3)
    self.assertEqual(hold["held_buckets"], 3)
    self.assertEqual(hold["bias"], "BULLISH")
    self.assertEqual(hold["held_for"], "9m")

  def test_empty(self):
    self.assertIsNone(oi._bias_hold([], 3)["held_for"])


class GammaTest(unittest.TestCase):

  def test_expiry_parsing(self):
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)
    days = oi._days_to_expiry("24-Dec-2026", now)
    self.assertAlmostEqual(days, 2.23, places=1)
    self.assertEqual(oi._days_to_expiry("garbage", now), 7.0)
    # expiry beet gayi -> minimum 0.5 din (gamma blow-up se bachne ke liye)
    self.assertEqual(oi._days_to_expiry("20-Dec-2026", now), 0.5)

  def test_gamma_peaks_at_atm(self):
    atm = oi._bs_gamma(25_800, 25_800, 12.0, 7 / 365)
    far = oi._bs_gamma(25_800, 27_000, 12.0, 7 / 365)
    self.assertGreater(atm, far)
    self.assertGreater(atm, 0)
    self.assertEqual(oi._bs_gamma(25_800, 25_800, 0.0, 7 / 365), 0.0)

  def test_gex_profile_shape(self):
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    snapshot["expiry"] = "24-Dec-2026"
    for index, row in enumerate(snapshot["strikes"].values()):
      row["call_iv"] = 12.0 + (index % 3)
      row["put_iv"] = 13.0 + (index % 3)
    profile = oi.gex_profile(snapshot, sorted(snapshot["strikes"]), 25_787.0)
    self.assertTrue(profile["available"])
    self.assertIn(profile["regime"], ("LONG GAMMA", "SHORT GAMMA"))
    self.assertEqual(len(profile["rows"]), len(snapshot["strikes"]))
    for row in profile["rows"]:
      self.assertIn("net_gex", row)

  def test_gex_without_iv_says_why(self):
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    for row in snapshot["strikes"].values():
      row["call_iv"] = 0.0
      row["put_iv"] = 0.0
    profile = oi.gex_profile(snapshot, sorted(snapshot["strikes"]), 25_787.0)
    self.assertFalse(profile["available"])
    self.assertIn("IV", profile["reason"])


class ReversalTest(unittest.TestCase):

  def test_fresh_writing_labels(self):
    self.assertEqual(oi.fresh_writing(100, 50), "both building")
    self.assertEqual(oi.fresh_writing(-100, -50), "unwind")
    self.assertEqual(oi.fresh_writing(100, -50), "CE fresh writing")
    self.assertEqual(oi.fresh_writing(-100, 50), "PE fresh writing")
    self.assertEqual(oi.fresh_writing(0, 0), "flat")

  def test_reversal_levels(self):
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    strikes = sorted(snapshot["strikes"])
    meta = oi._reversal_levels(snapshot, strikes, 25_787.0)
    if meta["upper"] is not None:
      self.assertGreaterEqual(meta["upper"], 25_787.0)
    if meta["lower"] is not None:
      self.assertLessEqual(meta["lower"], 25_787.0)
    self.assertEqual(len(meta["rows"]), len(strikes))


class PulseTest(unittest.TestCase):

  def test_no_samples_returns_reason(self):
    with patch.object(oi, "_load_day", lambda index, day, limit=None: []):
      pulse = oi.oi_pulse("NIFTY")
    self.assertFalse(pulse["available"])
    self.assertIn("reason", pulse)

  def test_spikes_and_unwinds(self):
    stamps = ["2026-12-22T10:00:00", "2026-12-22T10:03:00"]
    samples = [
        {"t": stamps[0], "spot": 25_780.0, "src": "test", "strikes": {
            "25800": [1000, 2000, 100, 200, 50, 60],
            "25900": [1500, 900, 300, 10, 40, 20]}},
        {"t": stamps[1], "spot": 25_790.0, "src": "test", "strikes": {
            "25800": [1400, 2400, 500, 600, 80, 90],
            "25900": [1600, 800, 400, -60, 45, 15]}},
    ]
    with patch.object(oi, "_load_day", lambda index, day, limit=None: samples):
      pulse = oi.oi_pulse("NIFTY", 3, lookback=1)
    self.assertTrue(pulse["available"])
    self.assertEqual(pulse["call_builds"][0]["strike"], 25800)   # call +400
    self.assertEqual(pulse["call_builds"][0]["call_delta"], 400)
    self.assertEqual(pulse["put_builds"][0]["strike"], 25800)    # put +400
    self.assertEqual(pulse["unwinds"][0]["strike"], 25900)       # put -70
    self.assertEqual(pulse["unwinds"][0]["put_delta"], -70)
    self.assertIn("CE writers", pulse["verdict"])   # 500 vs 330 -> CE heavy


class StraddleTest(unittest.TestCase):

  def test_premium_and_breakeven(self):
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    atm = min(snapshot["strikes"], key=lambda value: abs(value - 25_787.0))
    snapshot["strikes"][atm]["call_ltp"] = 120.0
    snapshot["strikes"][atm]["put_ltp"] = 80.0
    straddle = oi._straddle(snapshot, 25_787.0)
    self.assertTrue(straddle["available"])
    self.assertEqual(straddle["premium"], 200.0)
    self.assertEqual(straddle["upper_breakeven"], atm + 200.0)
    self.assertEqual(straddle["lower_breakeven"], atm - 200.0)

  def test_missing_ltp_says_why(self):
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    for row in snapshot["strikes"].values():
      row["call_ltp"] = 0.0
      row["put_ltp"] = 0.0
    straddle = oi._straddle(snapshot, 25_787.0)
    self.assertFalse(straddle["available"])
    self.assertIn("LTP", straddle["reason"])


class LevelsTest(unittest.TestCase):

  def test_hundred_levels_bracket_price(self):
    levels = oi.hundred_levels(25_787.0, above=2, below=2)
    prices = [level["price"] for level in levels]
    self.assertIn(25_800, prices)
    self.assertIn(25_700, prices)
    self.assertEqual(prices, sorted(prices))

  def test_gann_levels_bracket_price(self):
    levels = oi.gann_levels(25_787.0, above=3, below=3)
    above = [l["price"] for l in levels if l["price"] > 25_787.0]
    below = [l["price"] for l in levels if l["price"] < 25_787.0]
    self.assertTrue(above and below)
    self.assertTrue(all(price < 26_400 for price in above))

  def test_gann_formula_matches_pine(self):
    # (sqrt(price) + n*0.25)^2, 5 par round — Pine script ka same formula
    price = 25_787.0
    import math
    expected = round((math.sqrt(price) + 0.25) ** 2 / 5) * 5
    levels = oi.gann_levels(price, above=1, below=0)
    self.assertEqual(levels[0]["price"], round(expected, 2))


class StructurePayloadTest(unittest.TestCase):

  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    patch.object(oi, "HISTORY_DIR", Path(self.tmp.name)).start()
    self.addCleanup(patch.stopall)
    oi._samples_cache.clear()
    snapshot = _snapshot(25_787.0, BASE_ROWS)
    patch.object(oi, "_latest_snapshot", lambda index: snapshot).start()
    patch.object(oi, "_index_meta", lambda index: {
        "day_high": 25_850.0, "day_low": 25_700.0, "prev_close": 25_760.0, "open": 25_765.0,
    }).start()
    patch.object(oi, "SAMPLER_ENABLED", False).start()
    patch.object(oi, "market_breadth", lambda index: {"available": False, "reason": "test"}).start()
    patch.object(oi, "index_strip", lambda: []).start()

  def test_payload_keys(self):
    payload = oi.structure("NIFTY")
    for key in ("spot", "atm", "three_strike", "ladder", "intraday", "levels",
                "setup", "market", "history", "key_levels"):
      self.assertIn(key, payload)
    self.assertEqual(payload["three_strike"]["totals"]["call_chg"], 96_81_360)
    self.assertEqual(payload["three_strike"]["totals"]["put_chg"], 80_75_210)
    self.assertEqual(len(payload["three_strike"]["rows"]), 3)
    self.assertEqual(len(payload["intraday"]["rows"]), 1)
    self.assertTrue(payload["ladder"])
    self.assertIn("verdict", payload["ladder"][0])

  def test_center_strike_selection(self):
    payload = oi.structure("NIFTY", center=25_850)
    self.assertEqual(payload["three_strike"]["center"], 25_850)
    self.assertEqual(payload["three_strike"]["rows"][0]["strike"], 25_850)

  def test_bad_index(self):
    with self.assertRaises(Exception):
      oi.structure("MIDCAP")


if __name__ == "__main__":
  unittest.main()
