"""LOCa OI Structure — backtest harness.

Do modes hain, dono ka apna matlab hai:

  1. `--source price`  (REAL DATA)
     Yahoo Finance se NIFTY 5-min bars (last ~30 din) le kar wahi rules chalate hain
     jinme option-chain OI ki zaroorat nahi padti:
        - 100-interval level cross + close beyond (video: "kandle level ke neeche close")
        - upside trade ke liye 15-50 point retracement
        - SL 25 pts (badi candle par bada), trailing Gann levels par
        - level par 2-3 baar sideways -> exit
     Historical *option chain OI* free me nahi milta, isliye is mode me OI confirmation
     filter OFF hai. Yeh strategy ke "chart half" ka real-data test hai.

  2. `--source engine` (FULL ENGINE, SYNTHETIC OI)
     Synthetic OI history banata hai aur bilkul wahi code path chalata hai jo live me
     chalta hai (oi._bucket_rows + oi._trade_plan), har bucket par sirf usi tak ka data
     de kar (koi lookahead nahi). Isme level gate, run confirmation, candle-data match,
     SL, Gann targets, sideways exit — sab lagta hai.
     Data synthetic hai, isliye yeh ENGINE VALIDATION hai, profitability ka proof nahi.

Chalane ka tarika:
    python backtest_oi.py                          # dono modes
    python backtest_oi.py --source price --days 30
    python backtest_oi.py --source engine --days 20 --trades-out trades.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import tempfile
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import oi_structure as oi

IST = ZoneInfo("Asia/Kolkata")
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "backtest"
YAHOO_CACHE = DATA_DIR / "nsei_5m.json"
SESSION_START = dtime(9, 20)
SESSION_END = dtime(15, 15)
MORNING_END = dtime(10, 30)


# --------------------------------------------------------------------------- #
# shared trade simulation (dono modes isi ko use karte hain)
# --------------------------------------------------------------------------- #
def simulate_trade(bars, start_index, direction, entry, sl_points, gann, cfg):
    """bars: [{'t','o','h','l','c'}]; trade agle bar se chalti hai."""
    long_side = direction == "CALL"
    stop = entry - sl_points if long_side else entry + sl_points
    initial_risk = sl_points

    gann_targets = sorted(
        [level["price"] for level in gann
         if (level["price"] > entry if long_side else level["price"] < entry)],
        reverse=not long_side,
    )[:3]
    if getattr(cfg, "first_target", "gann") == "points":
        # video: naked option buy -> pehla target 30 points, phir cost-to-cost
        first = entry + (cfg.first_target_points if long_side else -cfg.first_target_points)
        targets = [first] + [level for level in gann_targets
                            if (level > first if long_side else level < first)][:2]
    else:
        targets = gann_targets

    next_target = 0
    closes = []
    best = 0.0
    for index in range(start_index + 1, len(bars)):
        bar = bars[index]
        closes.append(bar["c"])
        best = max(best, (bar["h"] - entry) if long_side else (entry - bar["l"]))
        touched_target = None
        while next_target < len(targets):
            reached = (bar["h"] >= targets[next_target] if long_side
                       else bar["l"] <= targets[next_target])
            if not reached:
                break
            touched_target = targets[next_target]
            next_target += 1
            # video: pehla target -> cost to cost; uske baad trail
            if next_target == 1:
                stop = entry if getattr(cfg, "trail_mode", "entry") == "entry" else targets[0]
            else:
                stop = (targets[next_target - 2] if getattr(cfg, "trail_mode", "entry") == "entry"
                        else max(stop, targets[next_target - 2]) if long_side
                        else min(stop, targets[next_target - 2]))

        # SL pehle check (conservative)
        if (long_side and bar["l"] <= stop) or (not long_side and bar["h"] >= stop):
            points = (stop - entry) if long_side else (entry - stop)
            if next_target == 0:
                reason = "stop-loss"
            elif abs(stop - entry) < 0.01:
                reason = "cost-to-cost"
            else:
                reason = "gann-trail"
            return {"exit": round(stop, 2), "reason": reason,
                    "points": round(points, 2), "r": round(points / initial_risk, 2),
                    "bars": index - start_index, "mfe": round(best, 2)}

        # video: level par 2-3 baar sideways -> exit
        if len(closes) >= cfg.sideways_buckets:
            window = closes[-cfg.sideways_buckets:]
            if max(window) - min(window) <= cfg.sideways_points:
                points = (bar["c"] - entry) if long_side else (entry - bar["c"])
                return {"exit": round(bar["c"], 2), "reason": "sideways",
                        "points": round(points, 2), "r": round(points / initial_risk, 2),
                        "bars": index - start_index, "mfe": round(best, 2)}

    last = bars[-1]["c"]
    points = (last - entry) if long_side else (entry - last)
    return {"exit": round(last, 2), "reason": "time-exit",
            "points": round(points, 2), "r": round(points / initial_risk, 2),
            "bars": len(bars) - start_index - 1, "mfe": round(best, 2)}


# --------------------------------------------------------------------------- #
# mode 1: REAL price data (Yahoo, NIFTY 5-min)
# --------------------------------------------------------------------------- #
def fetch_price_bars(days: int, refresh: bool = False):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if YAHOO_CACHE.exists() and not refresh:
        raw = json.loads(YAHOO_CACHE.read_text())
    else:
        import requests
        response = requests.get(
            "https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI",
            params={"range": "%dd" % max(days + 5, 20), "interval": "5m"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30,
        )
        response.raise_for_status()
        raw = response.json()
        YAHOO_CACHE.write_text(json.dumps(raw))

    result = raw["chart"]["result"][0]
    stamps = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    bars = []
    for position, stamp in enumerate(stamps):
        close = quote["close"][position]
        if close is None:
            continue
        bars.append({
            "t": datetime.fromtimestamp(stamp, IST),
            "o": quote["open"][position] or close,
            "h": quote["high"][position] or close,
            "l": quote["low"][position] or close,
            "c": close,
        })
    return bars[-int(days * 75):] if days else bars


def group_by_day(bars):
    days = {}
    for bar in bars:
        days.setdefault(bar["t"].date(), []).append(bar)
    return dict(sorted(days.items()))


def run_price_backtest(bars, cfg):
    cfg.sideways_buckets = oi.SIDEWAYS_BUCKETS
    cfg.sideways_points = oi.SIDEWAYS_POINTS
    by_day = group_by_day(bars)
    days = list(by_day)
    trades = []

    for position in range(1, len(days)):
        previous_day, current_day = days[position - 1], days[position]
        anchor = by_day[previous_day][-1]["c"]           # video: anchor = prev close
        hundred = oi.hundred_levels(anchor, above=25, below=25)
        gann = oi.gann_levels(anchor, above=25, below=25)
        levels = sorted(level["price"] for level in hundred)

        session = [bar for bar in by_day[current_day]
                   if SESSION_START <= bar["t"].time() <= SESSION_END]
        if len(session) < 10:
            continue

        busy_until = -1
        peak_after_cross = None
        cross_level = None
        for index in range(1, len(session) - 1):
            if index <= busy_until:
                continue
            bar, previous = session[index], session[index - 1]
            crossed = [level for level in levels
                       if min(previous["c"], bar["c"]) <= level <= max(previous["c"], bar["c"])
                       and level != previous["c"]]
            if not crossed:
                continue
            level = min(crossed, key=lambda value: abs(value - bar["c"]))
            if cfg.morning_only and bar["t"].time() > MORNING_END:
                continue
            if bar["c"] < previous["c"]:
                # resistance trade: level ke neeche close
                direction = "PUT"
                entry = bar["c"]
                sl_points = max(cfg.sl_points, round(bar["h"] - bar["l"], 2))
                result = simulate_trade(session, index, direction, entry, sl_points, gann, cfg)
                trades.append(_trade_row(current_day, bar, direction, level, entry,
                                         sl_points, result, "cross-below"))
                busy_until = index + max(1, result["bars"])
                peak_after_cross = None
            else:
                # support trade: level ke upar cross, phir 15-50 pts retracement chahiye
                if cross_level != level:
                    cross_level, peak_after_cross = level, bar["h"]
                peak_after_cross = max(peak_after_cross or bar["h"], bar["h"])
                pullback = peak_after_cross - bar["c"]
                if not (oi.RETRACE_MIN <= pullback <= oi.RETRACE_MAX) or bar["c"] <= level:
                    continue
                direction = "CALL"
                entry = bar["c"]
                sl_points = max(cfg.sl_points, round(bar["h"] - bar["l"], 2))
                result = simulate_trade(session, index, direction, entry, sl_points, gann, cfg)
                trades.append(_trade_row(current_day, bar, direction, level, entry,
                                         sl_points, result, "cross-above+retrace"))
                busy_until = index + max(1, result["bars"])
                cross_level, peak_after_cross = None, None
    return trades


# --------------------------------------------------------------------------- #
# mode 2: FULL engine (synthetic OI history -> oi._trade_plan)
# --------------------------------------------------------------------------- #
def synthesise_history(days: int, seed: int = 11, coupled: bool = True):
    """Synthetic OI + spot, oi ke apne storage format me.

    `coupled=True`  -> OI ek hidden regime (smart money) ko follow karta hai aur spot
                       agle bucket me usi direction me jaata hai. Isse strategy ka
                       premise (OI pehle, price baad me) hold karta hai — pipeline
                       validation ke liye.
    `coupled=False` -> OI aur price independent; strategy ke gates kaam hi nahi karte,
                       jo dikhata hai ki OI confirmation kitna zaroori hai.
    """
    random.seed(seed)
    folder = Path(tempfile.mkdtemp(prefix="loca-bt-"))
    # samples oi ke apne storage me likho — repo ka data/ gandha na ho
    original_dir, original_cache = oi.HISTORY_DIR, dict(oi._samples_cache)
    oi.HISTORY_DIR = folder
    oi._samples_cache.clear()
    spot = 25_600.0
    strikes = [25_000 + 50 * i for i in range(41)]
    start = date(2026, 11, 2)
    cumulative = {strike: [0.0, 0.0] for strike in strikes}   # [call_chg, put_chg]
    trend = 0.0
    smart = 0.0

    for day_offset in range(days):
        day = start + timedelta(days=day_offset)
        if day.weekday() >= 5:
            continue
        trend = trend * 0.6 + random.uniform(-1, 1) * 400_000
        minute = 0
        while minute <= 360:
            smart = 0.75 * smart + random.gauss(0, 0.9) if coupled else 0.0
            spot += random.gauss(0, 9) + (smart * 8.0 if coupled else 0.0)
            stamp = datetime.combine(day, dtime(9, 18), tzinfo=IST) + timedelta(minutes=minute)
            rows = {}
            for strike in strikes:
                distance = (strike - spot) / 50.0
                rows[str(strike)] = [
                    int(1_500_000 + abs(distance) * 120_000),
                    int(1_800_000 + abs(distance) * 130_000),
                    int(cumulative[strike][0]),
                    int(cumulative[strike][1]),
                    int(9_000 + abs(distance) * 400),
                    int(8_000 + abs(distance) * 420),
                ]
            oi._append_sample("NIFTY", {"t": stamp.isoformat(timespec="seconds"),
                                        "spot": round(spot, 2), "src": "synthetic",
                                        "strikes": rows})
            # agle bucket ke liye OI change badhao — smart money ki direction me
            for strike in strikes:
                weight = 1.0 / (1.0 + abs(strike - spot) / 200.0)
                push = smart * 260_000 * weight
                noise = abs(random.gauss(0, 170_000))
                call_step = (noise - push) if coupled else random.gauss(0, 240_000)
                put_step = (-noise + push) if coupled else random.gauss(0, 240_000)
                cumulative[strike][0] += call_step
                cumulative[strike][1] += put_step
            minute += cfg_bucket
    oi.HISTORY_DIR = original_dir
    oi._samples_cache.clear()
    oi._samples_cache.update(original_cache)
    return folder


cfg_bucket = 3


def run_engine_backtest(days: int, cfg):
    return _replay_folder(synthesise_history(days), cfg)


def run_history_backtest(days: int, cfg):
    """Jo OI history app khud record karta hai (data/oi_history) usi par replay."""
    return _replay_folder(Path(oi.HISTORY_DIR), cfg)


def _replay_folder(folder: Path, cfg):
    original = oi.HISTORY_DIR
    oi.HISTORY_DIR = folder
    oi._samples_cache.clear()
    cfg.sideways_buckets = oi.SIDEWAYS_BUCKETS
    cfg.sideways_points = oi.SIDEWAYS_POINTS
    trades = []
    gates = {}
    evaluations = 0
    try:
        for path in sorted((folder / "NIFTY").glob("*.jsonl")):
            day = date.fromisoformat(path.stem)
            samples = oi._load_day("NIFTY", day)
            if len(samples) < 8:
                continue
            anchor = samples[0]["spot"]
            strikes = sorted(float(key) for key in samples[0]["strikes"])
            window = oi._window(anchor, strikes, None)
            hundred = oi.hundred_levels(anchor, above=25, below=25)
            gann = oi.gann_levels(anchor, above=25, below=25)
            rows = oi._bucket_rows("NIFTY", day, cfg_bucket, window, limit=0)
            if len(rows) < 4:
                continue
            # spot path (bucket ke hisaab se) — trade simulation ke liye bars banao
            bars = []
            for position, row in enumerate(rows):
                previous_spot = rows[position - 1]["spot"] if position else row["spot"]
                bars.append({
                    "t": datetime.combine(day, dtime(9, 18), tzinfo=IST) +
                         timedelta(minutes=cfg_bucket * position),
                    "o": previous_spot,
                    "h": max(previous_spot, row["spot"]) + 4.0,
                    "l": min(previous_spot, row["spot"]) - 4.0,
                    "c": row["spot"],
                })

            busy_until = -1
            for position in range(1, len(rows) - 1):
                if position <= busy_until:
                    continue
                session = oi._session_info(datetime.combine(
                    day, dtime(9, 18), tzinfo=IST) + timedelta(minutes=cfg_bucket * position))
                plan = oi._trade_plan(rows[position]["spot"], rows[:position + 1],
                                      hundred, gann, {}, {"open": True, "note": "bt"}, session)
                evaluations += 1
                for item in plan["checks"]:
                    if item["ok"]:
                        continue
                    key = item["label"].split("(")[0].strip()
                    gates[key] = gates.get(key, 0) + 1
                if not plan["trade_ready"]:
                    continue
                # engine mode me bhi SL/targets plan se hi aate hain
                direction = "PUT" if plan["direction"].startswith("PUT") else "CALL"
                sl_points = plan["stop_loss"]["points"]
                cfg.trail_mode = getattr(cfg, "trail_mode", "entry")
                result = simulate_trade(bars, position, direction, rows[position]["spot"],
                                        sl_points, gann, cfg)
                trades.append({
                    "date": day.isoformat(),
                    "time": rows[position]["time"],
                    "direction": direction,
                    "level": plan["level"]["price"] if plan["level"] else None,
                    "entry": round(rows[position]["spot"], 2),
                    "sl_points": sl_points,
                    "exit": result["exit"],
                    "reason": result["reason"],
                    "points": result["points"],
                    "r": result["r"],
                    "signal": rows[position]["signal"],
                    "setup": plan["direction"],
                })
                busy_until = position + max(1, result["bars"] // 1, 1)
    finally:
        oi.HISTORY_DIR = original
        oi._samples_cache.clear()
    trades.append({"__gates__": {"evaluations": evaluations,
                                 "blocked": gates}})
    return trades


# --------------------------------------------------------------------------- #
# reporting
# --------------------------------------------------------------------------- #
def _trade_row(day, bar, direction, level, entry, sl_points, result, setup):
    return {
        "date": day.isoformat(),
        "time": bar["t"].strftime("%H:%M"),
        "direction": direction,
        "level": round(level, 2),
        "entry": round(entry, 2),
        "sl_points": round(sl_points, 2),
        "exit": result["exit"],
        "reason": result["reason"],
        "points": result["points"],
        "r": result["r"],
        "signal": "price-only",
        "setup": setup,
    }


def summarise(trades, label):
    if not trades:
        return {"label": label, "trades": 0}
    points = [trade["points"] for trade in trades]
    wins = [value for value in points if value > 0]
    losses = [value for value in points if value <= 0]
    equity, peak, drawdown = 0.0, 0.0, 0.0
    for value in points:
        equity += value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity - peak)
    reasons = {}
    for trade in trades:
        reasons[trade["reason"]] = reasons.get(trade["reason"], 0) + 1
    return {
        "label": label,
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(100 * len(wins) / len(trades), 1),
        "total_points": round(sum(points), 1),
        "avg_points": round(statistics.fmean(points), 2),
        "avg_win": round(statistics.fmean(wins), 1) if wins else 0,
        "avg_loss": round(statistics.fmean(losses), 1) if losses else 0,
        "avg_r": round(statistics.fmean([trade["r"] for trade in trades]), 2),
        "best": round(max(points), 1),
        "worst": round(min(points), 1),
        "max_drawdown_points": round(drawdown, 1),
        "exit_reasons": reasons,
        "days": len({trade["date"] for trade in trades}),
        "trades_per_day": round(len(trades) / max(1, len({trade["date"] for trade in trades})), 2),
    }


def write_csv(trades, path):
    if not trades:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(trades[0]))
        writer.writeheader()
        writer.writerows(trades)


def main():
    parser = argparse.ArgumentParser(description="LOCa OI Structure backtest")
    parser.add_argument("--source",
                        choices=["price", "engine", "history", "both", "none"],
                        default="both",
                        help="history = jo OI data app ne khud record kiya hai")
    parser.add_argument("--days", type=int, default=25)
    parser.add_argument("--sl", type=float, default=25.0)
    parser.add_argument("--morning-only", action="store_true")
    parser.add_argument("--report", default=str(ROOT / "backtest_report.md"))
    parser.add_argument("--first-target", choices=["gann", "points"], default="gann")
    parser.add_argument("--first-target-points", type=float, default=30.0)
    parser.add_argument("--trail-mode", choices=["entry", "target"], default="entry",
                        help="first target ke baad SL kahan: entry (cost-to-cost) ya target")
    parser.add_argument("--sweep", action="store_true",
                        help="price mode par SL / first-target / morning-only sweep")
    args = parser.parse_args()

    class Cfg:
        sl_points = args.sl
        sideways_buckets = 3
        sideways_points = 5.0
        morning_only = args.morning_only
        first_target = args.first_target
        first_target_points = args.first_target_points
        trail_mode = args.trail_mode

    cfg = Cfg()
    summaries = []

    if args.source in ("price", "both"):
        bars = fetch_price_bars(args.days)
        trades = run_price_backtest(bars, cfg)
        write_csv(trades, ROOT / "backtest_trades_price.csv")
        summary = summarise(trades, "REAL price (NIFTY 5-min, no OI filter)")
        summary["bars"] = len(bars)
        summary["from"] = bars[0]["t"].strftime("%d-%b-%Y")
        summary["to"] = bars[-1]["t"].strftime("%d-%b-%Y")
        summaries.append(summary)

    if args.sweep:
        bars = fetch_price_bars(args.days)
        rows = []
        for sl in (15.0, 25.0, 40.0):
            for first_target in ("gann", "points"):
              for trail_mode in ("entry", "target"):
                for morning_only in (False, True):
                    variant = Cfg()
                    variant.trail_mode = trail_mode
                    variant.sl_points = sl
                    variant.sideways_buckets = 3
                    variant.sideways_points = 5.0
                    variant.morning_only = morning_only
                    variant.first_target = first_target
                    variant.first_target_points = args.first_target_points
                    variant_trades = run_price_backtest(bars, variant)
                    summary = summarise(variant_trades, "sl=%s target=%s trail=%s morning=%s" %
                                        (sl, first_target, trail_mode, morning_only))
                    rows.append((sl, first_target, trail_mode, morning_only, summary))
        lines = ["## Price-mode sweep (REAL NIFTY 5-min)", "",
                 "| SL | first target | trail | morning only | trades | win % | total pts | avg R | max DD |",
                 "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for sl, first_target, trail_mode, morning, summary in rows:
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                sl, first_target, trail_mode, morning, summary.get("trades", 0),
                summary.get("win_rate", 0), summary.get("total_points", 0),
                summary.get("avg_r", 0), summary.get("max_drawdown_points", 0)))
        Path(ROOT / "backtest_sweep.md").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))

    if args.source in ("engine", "both"):
        produced = run_engine_backtest(args.days, cfg)
        gates = produced.pop()["__gates__"] if produced and "__gates__" in produced[-1] else {}
        write_csv(produced, ROOT / "backtest_trades_engine.csv")
        summary = summarise(produced, "FULL engine (synthetic OI, coupled)")
        summary["gates"] = gates
        summaries.append(summary)

    if args.source == "history":
        produced = run_history_backtest(args.days, cfg)
        gates = produced.pop()["__gates__"] if produced and "__gates__" in produced[-1] else {}
        write_csv(produced, ROOT / "backtest_trades_history.csv")
        summary = summarise(produced, "REAL recorded OI history (data/oi_history)")
        summary["gates"] = gates
        summaries.append(summary)

    lines = ["# Backtest report", ""]
    for summary in summaries:
        lines.append("## " + summary["label"])
        if not summary.get("trades"):
            lines.append("_Koi trade nahi bana — filters ne sab block kar diya._")
            lines.append("")
            continue
        for key in ("trades", "wins", "losses", "win_rate", "total_points", "avg_points",
                    "avg_win", "avg_loss", "avg_r", "best", "worst",
                    "max_drawdown_points", "days", "trades_per_day"):
            lines.append("- **%s**: %s" % (key, summary[key]))
        lines.append("- **exit reasons**: %s" % summary["exit_reasons"])
        if summary.get("gates"):
            lines.append("- **gate failures**: %s" % summary["gates"])
        if summary.get("bars"):
            lines.append("- **data**: %s → %s, %d bars" %
                         (summary["from"], summary["to"], summary["bars"]))
        lines.append("")
    Path(args.report).write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
