"""OI Structure engine for LOCa.

Yeh module wahi cheezein calculate karta hai jo video/IndexOI sheet me hain:

  * teen strike ka CALL OI CHG / PUT OI CHG / VERDICT (Strong Support ... Strong Resistance)
  * DIFFERENCE            = PUT OI CHG  -  CALL OI CHG      (put writer aage => +ve)
  * CHANGE IN DIFFERENCE  = is bucket ka difference - pichhle bucket ka difference
  * run scoring           = dot ball / 1 run / 4 runs / 6 runs
  * strike ladder         = NET OI CHANGE, NET OI, CALL VOLUME, PUT VOLUME
  * 100-interval aur Gann (square of 9) levels + previous day high/low
  * setup checklist       = video ke rules ke hisaab se trade valid hai ya nahi

Data NSE (ya Upstox jab connected ho) ke option chain se aata hai. "Change in
difference" ke liye purane buckets chahiye, isliye ek background sampler har
OI_SAMPLE_SECONDS (default 60s) par snapshot disk par likhta hai:

    data/oi_history/<INDEX>/<YYYY-MM-DD>.jsonl

Practice mode (purani date/time dekhna) usi history se chalta hai — jo din
record hue hain wahi dikhenge. Render ka disk ephemeral hai, isliye naya deploy
history mita deta hai; apne PC par chalane se history safe rehti hai.
"""

from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
import json
import math
import os
from threading import Event, Lock, Thread

try:
    import requests
except Exception:  # noqa: BLE001 - requests dataparser ke through bhi available hai
    requests = None  # type: ignore

import dataparser as dp

IST = timezone(timedelta(hours=5, minutes=30))
LOT_FREE = ("NIFTY", "BANKNIFTY", "FINNIFTY", "SENSEX")

SAMPLE_SECONDS = int(os.environ.get("OI_SAMPLE_SECONDS", "60") or 60)
HISTORY_DAYS = int(os.environ.get("OI_HISTORY_DAYS", "15") or 15)
TRACKED_INDEXES = [
    item.strip().upper()
    for item in (os.environ.get("OI_TRACK_INDEXES") or "NIFTY,BANKNIFTY").split(",")
    if item.strip().upper() in LOT_FREE
]
SAMPLER_ENABLED = (os.environ.get("OI_SAMPLER") or "0").strip() in {"1", "true", "yes", "on"}
HISTORY_DIR = Path(os.environ.get("OI_HISTORY_DIR") or
                   Path(__file__).resolve().parent / "data" / "oi_history")

MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)

# Run scoring (video 1 + video 2, ek hi table):
#   dot ball  : < 1 lakh                     -> skip
#   1 run     : 1L - 5L,   lagatar 3 baar     (same colour/direction)
#   4 runs    : 5L - 15L,  lagatar 2 baar
#   6 runs    : > 15L,     ek baar bhi chalta hai
DOT_MAX = float(os.environ.get("OI_DOT_MAX", 100_000))
ONE_MAX = float(os.environ.get("OI_ONE_MAX", 500_000))
FOUR_MAX = float(os.environ.get("OI_FOUR_MAX", 1_500_000))
# Video: "14.61 lakh" ko bhi 6 runs maan liya (thoda concession). Default 50k.
RUN_TOLERANCE = float(os.environ.get("OI_RUN_TOLERANCE", 50_000))
RUN_CONFIRM = {"one": 3, "four": 2, "six": 1}
# Trade rules (video 1)
STOP_LOSS_POINTS = float(os.environ.get("OI_STOP_LOSS_POINTS", 25))
NAKED_FIRST_TARGET = float(os.environ.get("OI_NAKED_FIRST_TARGET", 30))
RETRACE_MIN = float(os.environ.get("OI_RETRACE_MIN", 15))
RETRACE_MAX = float(os.environ.get("OI_RETRACE_MAX", 50))
LEVEL_TOLERANCE = float(os.environ.get("OI_LEVEL_TOLERANCE", 15))
MORNING_START = dtime(9, 15)
MORNING_END = dtime(10, 30)
SIDEWAYS_POINTS = float(os.environ.get("OI_SIDEWAYS_POINTS", 5))
SIDEWAYS_BUCKETS = int(os.environ.get("OI_SIDEWAYS_BUCKETS", 3))
# "Strong" verdict threshold on (put change - call change).
STRONG_DELTA = float(os.environ.get("OI_STRONG_DELTA", 1_000_000))

_samples_lock = Lock()
_samples_cache: dict[tuple[str, str], list[dict]] = {}
_sampler: Thread | None = None
_sampler_stop = Event()
_sampler_guard = Lock()


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _now_ist() -> datetime:
    return datetime.now(IST)


def _market_status(now: datetime | None = None) -> dict:
    now = now or _now_ist()
    trading_day = now.weekday() < 5
    open_now = trading_day and MARKET_OPEN <= now.time() <= MARKET_CLOSE
    return {
        "open": open_now,
        "state": "LIVE" if open_now else "MARKET CLOSED",
        "as_of": now.strftime("%d-%b-%Y %H:%M:%S"),
        "note": ("Live structure updates every %d seconds." % SAMPLE_SECONDS if open_now
                 else "MARKET CLOSED — showing the last recorded session."),
        "ist_time": now.strftime("%H:%M"),
    }


def _index_meta(index: str) -> dict:
    """Day high / low / previous close jab NSE ke allIndices se mil jayein."""
    meta = {"day_high": None, "day_low": None, "prev_close": None, "open": None}
    if index not in dp._NSE_INDEXES:  # SENSEX: NSE feed nahi hota
        return meta
    try:
        payload = dp._cached_payload("all-indices", lambda: dp._nse_json("/api/allIndices"))
    except Exception:  # noqa: BLE001 - meta optional hai
        return meta
    aliases = dp._INDEX_ALIASES[index]
    for item in payload.get("data", []):
        if item.get("index") in aliases or item.get("indexSymbol") in aliases:
            for key, source in (("day_high", "dayHigh"), ("day_low", "dayLow"),
                                ("prev_close", "previousClose"), ("open", "open")):
                try:
                    value = item.get(source)
                    meta[key] = float(value) if value is not None else None
                except (TypeError, ValueError):
                    meta[key] = None
            break
    return meta


def _strike_step(strikes: list[float]) -> float:
    diffs = [b - a for a, b in zip(strikes, strikes[1:]) if b - a > 0]
    if not diffs:
        return 50.0
    diffs.sort()
    return float(diffs[len(diffs) // 2])


def _iv_map(json_obj: dict) -> dict:
    """Strike -> (call IV, put IV) — image ka "IV/A" column ke liye."""
    ivs = {}
    for row in (json_obj.get("records", {}) or {}).get("data", []) or []:
        try:
            strike = float(row.get("strikePrice"))
        except (TypeError, ValueError):
            continue
        call = row.get("CE") or {}
        put = row.get("PE") or {}
        try:
            call_iv = round(float(call.get("impliedVolatility") or 0), 2)
        except (TypeError, ValueError):
            call_iv = 0.0
        try:
            put_iv = round(float(put.get("impliedVolatility") or 0), 2)
        except (TypeError, ValueError):
            put_iv = 0.0
        ivs[strike] = (call_iv, put_iv)
    return ivs


def _latest_snapshot(index: str) -> dict:
    json_obj, source = dp._provider_option_chain_json(index)
    df = dp.raw_to_dataframe(json_obj)
    underlying = dp._underlying_value(json_obj, index)
    ivs = _iv_map(json_obj)

    rows = {}
    for record in df.to_dict("records"):
        try:
            strike = float(record["STRIKE"])
        except (KeyError, TypeError, ValueError):
            continue
        call_iv, put_iv = ivs.get(strike, (0.0, 0.0))
        rows[strike] = {
            "call_oi": float(record.get("openInterest_c") or 0),
            "put_oi": float(record.get("openInterest_p") or 0),
            "call_chg": float(record.get("CHNG_OI_c") or 0),
            "put_chg": float(record.get("CHNG_OI_p") or 0),
            "call_vol": float(record.get("VOLUME_c") or 0),
            "put_vol": float(record.get("VOLUME_p") or 0),
            "call_ltp": float(record.get("LTP_c") or 0),
            "put_ltp": float(record.get("LTP_p") or 0),
            "call_iv": call_iv,
            "put_iv": put_iv,
            "call_pct": float(record.get("%_c") or 0),
            "put_pct": float(record.get("%_p") or 0),
        }
    if not rows:
        raise dp.DataProviderError("The provider returned no usable option-chain rows.")

    return {
        "t": _now_ist().isoformat(timespec="seconds"),
        "spot": underlying,
        "source": source,
        "expiry": json_obj["records"].get("expiryDate"),
        "strikes": rows,
    }


# --------------------------------------------------------------------------- #
# history storage + background sampler
# --------------------------------------------------------------------------- #
def _day_key(day: date) -> str:
    return day.isoformat()


def _day_file(index: str, day: date) -> Path:
    return HISTORY_DIR / index / f"{_day_key(day)}.jsonl"


def _compact_sample(snapshot: dict) -> dict:
    strikes = {
        str(int(strike)): [
            int(round(row["call_oi"])), int(round(row["put_oi"])),
            int(round(row["call_chg"])), int(round(row["put_chg"])),
            int(round(row["call_vol"])), int(round(row["put_vol"])),
        ]
        for strike, row in snapshot["strikes"].items()
    }
    return {
        "t": snapshot["t"],
        "spot": round(float(snapshot["spot"]), 2),
        "src": snapshot["source"],
        "strikes": strikes,
    }


def _expand_sample(sample: dict) -> dict:
    rows = {}
    for strike, values in (sample.get("strikes") or {}).items():
        padded = list(values) + [0] * (6 - len(values))
        rows[float(strike)] = {
            "call_oi": float(padded[0]), "put_oi": float(padded[1]),
            "call_chg": float(padded[2]), "put_chg": float(padded[3]),
            "call_vol": float(padded[4]), "put_vol": float(padded[5]),
        }
    return {"t": sample["t"], "spot": float(sample.get("spot") or 0),
            "source": sample.get("src", "history"), "strikes": rows}


def _append_sample(index: str, sample: dict) -> None:
    day = datetime.fromisoformat(sample["t"]).astimezone(IST).date()
    path = _day_file(index, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _samples_lock:
        cached = _samples_cache.setdefault((index, _day_key(day)), [])
        same_minute = bool(cached and cached[-1]["t"][:16] == sample["t"][:16])
        if same_minute:
            cached[-1] = sample        # latest snapshot jeetta hai
        else:
            cached.append(sample)
    # File me ek minute ki sirf ek line — warna jsonl duplicate se bhar jaata hai.
    if same_minute:
        return
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(sample, separators=(",", ":")) + "\n")


def _load_day(index: str, day: date, limit: int | None = None) -> list[dict]:
    key = (index, _day_key(day))
    with _samples_lock:
        if key in _samples_cache:
            cached = list(_samples_cache[key])
        else:
            cached = None
    if cached is None:
        path = _day_file(index, day)
        cached = []
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    cached.append(json.loads(line))
                except ValueError:
                    continue
        with _samples_lock:
            _samples_cache[key] = list(cached)
    return cached[-limit:] if limit else cached


def _prune_history() -> None:
    if HISTORY_DAYS <= 0 or not HISTORY_DIR.exists():
        return
    cutoff = _now_ist().date() - timedelta(days=HISTORY_DAYS)
    for folder in HISTORY_DIR.iterdir():
        if not folder.is_dir():
            continue
        for path in folder.glob("*.jsonl"):
            try:
                day = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if day < cutoff:
                try:
                    path.unlink()
                except OSError:
                    pass


def record_sample(index: str) -> dict:
    """Ek live snapshot le kar history me likho (rollover-safe)."""
    snapshot = _latest_snapshot(index)
    _append_sample(index, _compact_sample(snapshot))
    return snapshot


def _sample_loop() -> None:
    while not _sampler_stop.is_set():
        try:
            if _market_status()["open"] or os.environ.get("OI_SAMPLE_OFFHOURS") == "1":
                for index in TRACKED_INDEXES:
                    try:
                        record_sample(index)
                    except Exception:  # noqa: BLE001 - sampler kabhi app na roke
                        pass
                _prune_history()
        except Exception:  # noqa: BLE001
            pass
        if _sampler_stop.wait(SAMPLE_SECONDS):
            break


def ensure_sampler() -> None:
    """Thread ko ek hi baar start karo (gunicorn 1 worker)."""
    global _sampler
    if not SAMPLER_ENABLED:
        return
    with _sampler_guard:
        if _sampler and _sampler.is_alive():
            return
        _sampler_stop.clear()
        _sampler = Thread(target=_sample_loop, name="loca-oi-sampler", daemon=True)
        _sampler.start()


# --------------------------------------------------------------------------- #
# index strip + stock breadth (image ka N Structure / THREE-STRIKE header)
# --------------------------------------------------------------------------- #
BREADTH_FLAT_BAND = 0.25          # image: "within ±0.25% of yesterday's close"
_BREADTH_SYMBOLS = {
    "NIFTY": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "FINNIFTY": "NIFTY FIN SERVICE",
}

# NSE ka /api/equity-stockIndices kabhi-kabhi 404 deta hai (unhone hata diya).
# Us case me Yahoo ke spark endpoint se wahi stocks ka % change le lete hain.
_BREADTH_CONSTITUENTS = {
    "NIFTY 50": ["RELIANCE", "HDFCBANK", "TCS", "INFY", "ICICIBANK", "SBIN", "BHARTIARTL", "ITC",
                 "LT", "KOTAKBANK", "AXISBANK", "HINDUNILVR", "BAJFINANCE", "MARUTI", "SUNPHARMA",
                 "ASIANPAINT", "TITAN", "ULTRACEMCO", "WIPRO", "NESTLEIND", "ONGC", "NTPC",
                 "POWERGRID", "TATAMOTORS", "TATASTEEL", "JSWSTEEL", "GRASIM", "CIPLA", "DRREDDY",
                 "TECHM", "HCLTECH", "ADANIENT", "ADANIPORTS", "COALINDIA", "BPCL", "EICHERMOT",
                 "HEROMOTOCO", "BAJAJ-AUTO", "BRITANNIA", "DIVISLAB", "APOLLOHOSP", "HINDALCO",
                 "INDUSINDBK", "SHRIRAMFIN", "M&M", "TATACONSUM", "SBILIFE", "HDFCLIFE",
                 "BAJAJFINSV", "LTIM"],
    "NIFTY BANK": ["HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "INDUSINDBK",
                   "BANKBARODA", "PNB", "AUBANK", "FEDERALBNK", "IDFCFIRSTB", "BANDHANBNK"],
    "NIFTY FIN SERVICE": ["HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "BAJFINANCE",
                          "BAJAJFINSV", "HDFCLIFE", "SBILIFE", "ICICIGI", "ICICIPRULI", "SBICARD",
                          "HDFCAMC", "CHOLAFIN", "MUTHOOTFIN", "SHRIRAMFIN", "LICHSGFIN", "PFC",
                          "RECLTD", "JIOFIN"],
    "BSE SENSEX": ["RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "SBIN",
                   "BHARTIARTL", "AXISBANK", "KOTAKBANK", "HINDUNILVR", "BAJFINANCE", "MARUTI",
                   "SUNPHARMA", "ASIANPAINT", "TITAN", "ULTRACEMCO", "WIPRO", "NESTLEIND", "NTPC",
                   "POWERGRID", "TATAMOTORS", "TATASTEEL", "JSWSTEEL", "TECHM", "HCLTECH",
                   "ADANIPORTS", "BAJAJFINSV", "INDUSINDBK", "M&M"],
}

# NSE ka breadth endpoint agar ek baar 404 de de to process ke baaki time
# seedha Yahoo par jaao (warna har cold call ~5 s waste karti hai).
_BREADTH_NSE_DEAD = False

YAHOO_SPARK_URL = "https://query1.finance.yahoo.com/v8/finance/spark"
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LOCa/1.0)"}
YAHOO_CHUNK = 20


def _yahoo_quote_changes(symbols: list[str]) -> dict:
    """Yahoo spark se ek call me kai symbols ka % change (chunks of 20)."""
    if requests is None:
        return {}
    changes = {}
    for start in range(0, len(symbols), YAHOO_CHUNK):
        batch = symbols[start:start + YAHOO_CHUNK]
        # requests khud & ko %26 me encode karta hai; yahan manual encode karne se double ho jata hai
        tickers = ",".join(s + ".NS" for s in batch)
        try:
            response = requests.get(
                YAHOO_SPARK_URL,
                params={"symbols": tickers, "range": "2d", "interval": "1d"},
                headers=YAHOO_HEADERS,
                timeout=12,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception:  # noqa: BLE001 - ek chunk fail ho to baaki chalta rahe
            continue
        if not isinstance(payload, dict):
            continue
        for symbol in batch:
            row = payload.get(symbol + ".NS") or {}
            percent = row.get("fulldayChangePercent")
            last = row.get("fulldayPrice")
            if percent is None:
                previous = row.get("previousClose")
                closes = [c for c in (row.get("close") or []) if c]
                if previous and closes:
                    percent = (closes[-1] - previous) / previous * 100.0
                    last = last or closes[-1]
            try:
                changes[symbol] = (float(percent), float(last or 0))
            except (TypeError, ValueError):
                continue
    return changes


def index_strip() -> list[dict]:
    """INDICES table: NIFTY 50 / NIFTY BANK — last, change, %."""
    def load():
        try:
            return dp._nse_json("/api/allIndices")
        except Exception:  # noqa: BLE001 - failure bhi cache ho, request na atke
            return {"__error__": True, "data": []}

    try:
        payload = dp._cached_payload("all-indices", load)
    except Exception:  # noqa: BLE001
        return []
    wanted = ("NIFTY 50", "NIFTY BANK")
    strip = []
    for item in payload.get("data", []) or []:
        name = item.get("index")
        if name not in wanted:
            continue
        try:
            strip.append({
                "name": name,
                "last": round(float(item["last"]), 2),
                "change": round(float(item.get("variation") or 0), 2),
                "percent": round(float(item.get("percentChange") or 0), 2),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return strip


def market_breadth(index: str) -> dict:
    """Breadth: rising / falling / flat (±0.25 %) + score breakdown.

    Pehle NSE ka 50-stock feed; wo 404/block ho jaye to Yahoo spark fallback
    (SENSEX ka breadth bhi isi tarah milta hai).
    """
    symbol = _BREADTH_SYMBOLS.get(index, "BSE SENSEX" if index == "SENSEX" else None)
    if not symbol:
        return {"available": False, "reason": "Is index ka breadth feed nahi hai."}

    stocks: list[dict] = []
    source = "NSE equity-stockIndices"

    def load():
        try:
            return dp._nse_json("/api/equity-stockIndices", {"index": symbol})
        except Exception as exc:  # noqa: BLE001
            return {"__error__": str(exc), "data": []}

    failure = ""
    used_fallback = False
    global _BREADTH_NSE_DEAD
    payload = {"__error__": "NSE breadth endpoint pehle hi fail ho chuka hai.", "data": []}
    if not _BREADTH_NSE_DEAD:
        try:
            payload = dp._cached_payload("breadth:" + symbol, load, ttl=60)
        except Exception as exc:  # noqa: BLE001
            payload = {"__error__": str(exc) or "NSE breadth feed fail hui.", "data": []}
        if payload.get("__error__"):
            _BREADTH_NSE_DEAD = True

    if payload.get("__error__"):
        failure = "NSE breadth feed nahi mili (%s)." % str(payload["__error__"])[:80]
    else:
        for item in payload.get("data", []) or []:
            if (item.get("priority") or 0) == 0 or item.get("symbol") == symbol:
                continue
            try:
                change = float(item.get("pChange") or 0)
            except (TypeError, ValueError):
                continue
            stocks.append({
                "symbol": item.get("symbol"),
                "change": round(change, 2),
                "last": round(float(item.get("lastPrice") or 0), 2),
            })

    if not stocks:
        constituents = _BREADTH_CONSTITUENTS.get(symbol) or []

        def load_yahoo():
            return _yahoo_quote_changes(constituents)

        try:
            changes = dp._cached_payload("yahoo-breadth:" + symbol, load_yahoo, ttl=60)
        except Exception:  # noqa: BLE001
            changes = {}
        for name in constituents:
            if name not in changes:
                continue
            percent, last = changes[name]
            stocks.append({"symbol": name, "change": round(percent, 2), "last": round(last, 2)})
        if stocks:
            source = "Yahoo Finance (NSE prices)"
            used_fallback = True

    if not stocks:
        return {"available": False,
                "reason": failure or "Breadth ke liye stocks nahi mile."}

    rising = [row for row in stocks if row["change"] > BREADTH_FLAT_BAND]
    falling = [row for row in stocks if row["change"] < -BREADTH_FLAT_BAND]
    flat = [row for row in stocks if abs(row["change"]) <= BREADTH_FLAT_BAND]
    total = len(stocks)
    verdict = ("BULLISH" if len(rising) > len(falling) else
               "BEARISH" if len(falling) > len(rising) else "NEUTRAL")
    return {
        "available": True,
        "index": symbol,
        "total": total,
        "rising": len(rising),
        "falling": len(falling),
        "flat": len(flat),
        "bullish_pct": round(100.0 * len(rising) / total, 1) if total else 0.0,
        "verdict": verdict,
        "band": BREADTH_FLAT_BAND,
        "stocks": sorted(stocks, key=lambda row: -row["change"]),
        "source": source,
        "as_of": datetime.now(IST).strftime("%d %b %H:%M"),
        "note": ("NSE breadth feed down hai, isliye Yahoo se data liya." if used_fallback else None),
        "debug": failure or None,
    }


# --------------------------------------------------------------------------- #
# Gamma / GEX (Black-Scholes gamma, IV NSE se) + reversal levels + fresh writing
# --------------------------------------------------------------------------- #
_EXPIRY_FORMATS = ("%d-%b-%Y", "%d-%b-%y", "%Y-%m-%d", "%d-%m-%Y", "%d %b %Y", "%b %d %Y")


def _days_to_expiry(expiry, now: datetime | None = None) -> float:
    """Expiry string se din (kam se kam 0.5 din, warna gamma blow up)."""
    moment = now or _now_ist()
    if not expiry:
        return 7.0
    text = str(expiry).strip()
    for fmt in _EXPIRY_FORMATS:
        try:
            day = datetime.strptime(text, fmt)
        except ValueError:
            continue
        expiry_dt = day.replace(hour=15, minute=30, tzinfo=IST)
        days = (expiry_dt - moment).total_seconds() / 86400.0
        return max(days, 0.5)
    return 7.0


def _bs_gamma(spot: float, strike: float, iv_pct: float, years: float) -> float:
    """Black-Scholes gamma (per 1 point move). IV percent me aati hai (12.4 = 12.4%)."""
    if spot <= 0 or strike <= 0 or iv_pct <= 0 or years <= 0:
        return 0.0
    sigma = iv_pct / 100.0
    vol_time = sigma * math.sqrt(years)
    if vol_time <= 0:
        return 0.0
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * years) / vol_time
    return math.exp(-0.5 * d1 * d1) / (math.sqrt(2 * math.pi) * spot * vol_time)


def gex_profile(snapshot: dict, strikes: list[float], spot: float) -> dict:
    """Dealer gamma exposure — IV + OI se approximate (free feed me yahi possible hai).

    Sign convention: call OI ko dealer-long gamma, put OI ko dealer-short gamma maana
    gaya hai (standard retail-OI assumption). Positive total = gamma dabata hai
    (market chhota range), negative = gamma badhata hai (bade moves).
    """
    rows = []
    if spot <= 0 or not strikes:
        return {"available": False, "reason": "Spot/strikes nahi mile.",
                "rows": [], "total": 0.0, "regime": None, "flip": None}
    days = _days_to_expiry(snapshot.get("expiry"))
    years = max(days, 0.4) / 365.0
    usable_iv = [row.get("call_iv") or 0 for row in snapshot["strikes"].values() if row.get("call_iv")]
    usable_iv += [row.get("put_iv") or 0 for row in snapshot["strikes"].values() if row.get("put_iv")]
    fallback_iv = sum(usable_iv) / len(usable_iv) if usable_iv else 0.0

    for strike in strikes:
        row = snapshot["strikes"].get(strike) or {}
        call_iv = row.get("call_iv") or fallback_iv
        put_iv = row.get("put_iv") or fallback_iv
        call_gamma = _bs_gamma(spot, strike, call_iv, years)
        put_gamma = _bs_gamma(spot, strike, put_iv, years)
        call_oi = row.get("call_oi", 0.0)
        put_oi = row.get("put_oi", 0.0)
        scale = spot * spot * 0.01 / 1e7            # crore me
        ce_gex = call_gamma * call_oi * scale
        pe_gex = -put_gamma * put_oi * scale
        rows.append({
            "strike": int(strike),
            "ce_gex": round(ce_gex, 2),
            "pe_gex": round(pe_gex, 2),
            "net_gex": round(ce_gex + pe_gex, 2),
        })

    total = sum(row["net_gex"] for row in rows)
    flip = None
    running = 0.0
    for row in sorted(rows, key=lambda item: -item["strike"]):
        previous = running
        running += row["net_gex"]
        if previous <= 0 < running:
            flip = row["strike"]
            break

    if not any(row["ce_gex"] or row["pe_gex"] for row in rows):
        return {"available": False,
                "reason": "IV nahi mili, isliye gamma calculate nahi ho paya.",
                "rows": [], "total": 0.0, "regime": None, "flip": None,
                "days_to_expiry": round(days, 2)}

    return {
        "available": True,
        "days_to_expiry": round(days, 2),
        "total": total,
        "total_cr": round(total, 2),
        "regime": "LONG GAMMA" if total > 0 else "SHORT GAMMA",
        "flip": flip,
        "flip_distance": round(flip - spot, 1) if flip else None,
        "rows": rows,
        "note": "IV + OI se approximate gamma; dealer positioning ka asli data free feed me nahi.",
    }


def _reversal_levels(snapshot: dict, strikes: list[float], spot: float) -> dict:
    """REVERSAL column: jis strike par writer dominance (call vs put OI) palat jaati hai."""
    if not strikes:
        return {"upper": None, "lower": None, "rows": {}}
    heavy = {}
    for strike in strikes:
        row = snapshot["strikes"].get(strike) or {}
        heavy[strike] = row.get("put_oi", 0.0) - row.get("call_oi", 0.0)  # + = PE heavy
    above = [s for s in strikes if s >= spot]
    below = [s for s in strikes if s <= spot]

    upper = None
    for strike in sorted(above):                    # spot ke upar PE-heavy = reversal
        if heavy[strike] > 0:
            upper = strike
            break
    lower = None
    for strike in sorted(below, reverse=True):      # spot ke neeche CE-heavy = reversal
        if heavy[strike] < 0:
            lower = strike
            break

    rows = {}
    for strike in strikes:
        if strike >= spot:
            level = upper
        else:
            level = lower
        rows[int(strike)] = {
            "rev_level": None if level is None else int(level),
            "rev_points": None if level is None else round(level - spot, 1),
        }
    return {"upper": None if upper is None else int(upper),
            "lower": None if lower is None else int(lower),
            "rows": rows}


def fresh_writing(call_chg: float, put_chg: float) -> str:
    """Screenshot ka 'fresh writing' — OI badh raha hai (naya likha ja raha hai) ya ghat raha."""
    if call_chg > 0 and put_chg > 0:
        return "both building"
    if call_chg < 0 and put_chg < 0:
        return "unwind"
    if call_chg > 0:
        return "CE fresh writing"
    if put_chg > 0:
        return "PE fresh writing"
    if call_chg < 0:
        return "CE unwind"
    if put_chg < 0:
        return "PE unwind"
    return "flat"


def oi_pulse(index: str, bucket_minutes: int = 3, lookback: int = 2,
             top: int = 5) -> dict:
    """OI Pulse — pichhle kuch buckets me sabse bada OI build / unwind per strike."""
    index = _validate_index(index)
    lookback = max(1, int(lookback))
    samples = _load_day(index, _now_ist().date())
    if len(samples) < 2:
        return {"available": False, "lookback": lookback,
                "reason": "Is index ke 2 se kam samples hain — ya to sampler chalne do, "
                          "ya Render par OI_TRACK_INDEXES me ye index add karo "
                          "(default: NIFTY,BANKNIFTY).",
                "call_builds": [], "put_builds": [], "unwinds": [], "verdict": None}

    latest = _expand_sample(samples[-1])
    span_minutes = lookback * max(1, int(bucket_minutes))
    earlier = samples[0]
    for candidate in reversed(samples[:-1]):
        try:
            stamp = datetime.fromisoformat(candidate["t"])
        except (KeyError, ValueError):
            continue
        if (datetime.fromisoformat(latest["t"]) - stamp).total_seconds() >= span_minutes * 60:
            earlier = candidate
            break
    base = _expand_sample(earlier)

    rows = []
    for strike, now_row in latest["strikes"].items():
        before = base["strikes"].get(strike) or {}
        call_delta = now_row["call_chg"] - before.get("call_chg", 0.0)
        put_delta = now_row["put_chg"] - before.get("put_chg", 0.0)
        if not call_delta and not put_delta:
            continue
        rows.append({
            "strike": int(strike),
            "call_delta": round(call_delta),
            "put_delta": round(put_delta),
            "call_oi": round(now_row["call_oi"]),
            "put_oi": round(now_row["put_oi"]),
        })

    if not rows:
        return {"available": False, "lookback": lookback,
                "reason": "Is window me koi OI movement nahi mili.",
                "call_builds": [], "put_builds": [], "unwinds": [], "verdict": None}

    call_builds = sorted([r for r in rows if r["call_delta"] > 0],
                         key=lambda r: -r["call_delta"])[:top]
    put_builds = sorted([r for r in rows if r["put_delta"] > 0],
                        key=lambda r: -r["put_delta"])[:top]
    unwinds = sorted([r for r in rows if r["call_delta"] < 0 or r["put_delta"] < 0],
                     key=lambda r: r["call_delta"] + r["put_delta"])[:top]

    total_call = sum(r["call_delta"] for r in rows)
    total_put = sum(r["put_delta"] for r in rows)
    if total_put > total_call * 1.2:
        verdict = "PE writers active (support build)"
    elif total_call > total_put * 1.2:
        verdict = "CE writers active (resistance build)"
    else:
        verdict = "Dono taraf barabar — mixed"

    return {
        "available": True,
        "lookback": lookback,
        "window_minutes": span_minutes,
        "as_of": latest["t"],
        "from": earlier["t"],
        "spot": round(latest.get("spot") or 0, 2),
        "call_builds": call_builds,
        "put_builds": put_builds,
        "unwinds": unwinds,
        "total_call_delta": total_call,
        "total_put_delta": total_put,
        "verdict": verdict,
    }


def _straddle(snapshot: dict, spot: float) -> dict:
    """Screenshot ka 'Straddle' tab: ATM CE + PE premium aur breakeven."""
    strikes = sorted(snapshot["strikes"])
    if not strikes or spot <= 0:
        return {"available": False, "reason": "ATM strike nahi mila."}
    atm = min(strikes, key=lambda value: abs(value - spot))
    row = snapshot["strikes"].get(atm) or {}
    call_ltp = row.get("call_ltp", 0.0)
    put_ltp = row.get("put_ltp", 0.0)
    premium = call_ltp + put_ltp
    if premium <= 0:
        return {"available": False, "reason": "LTP nahi mili (practice mode me LTP save nahi hota)."}
    return {
        "available": True,
        "atm": int(atm),
        "call_ltp": round(call_ltp, 2),
        "put_ltp": round(put_ltp, 2),
        "premium": round(premium, 2),
        "upper_breakeven": round(atm + premium, 2),
        "lower_breakeven": round(atm - premium, 2),
        "pct_of_spot": round(100.0 * premium / spot, 2),
    }


def _gex_payload(gex: dict, spot: float, step: float, span: int = 10) -> dict:
    """Payload me sirf spot ke aas-paas ke GEX rows bhejo (poora chain bhaari hota hai)."""
    if not gex.get("rows"):
        return gex
    limit = max(step, 0.01) * span
    trimmed = dict(gex)
    trimmed["rows"] = [row for row in gex["rows"]
                       if abs(row["strike"] - spot) <= limit]
    return trimmed


def _strike_bands(snapshot: dict, strikes: list[float], spot: float,
                  count: int = 3) -> dict:
    """Image ke R1-R3 / S1-S3 badges + "x to the ceiling · y to the floor"."""
    above = sorted([value for value in strikes if value >= spot],
                   key=lambda value: -snapshot["strikes"][value]["call_oi"])
    below = sorted([value for value in strikes if value <= spot],
                   key=lambda value: -snapshot["strikes"][value]["put_oi"])
    resistance = [{"label": "R" + str(position + 1), "strike": int(strike),
                   "oi": round(snapshot["strikes"][strike]["call_oi"])}
                  for position, strike in enumerate(above[:count])]
    support = [{"label": "S" + str(position + 1), "strike": int(strike),
                "oi": round(snapshot["strikes"][strike]["put_oi"])}
               for position, strike in enumerate(below[:count])]
    ceiling = round(resistance[0]["strike"] - spot, 2) if resistance else None
    floor = round(spot - support[0]["strike"], 2) if support else None
    return {
        "resistance": resistance,
        "support": support,
        "ceiling_points": ceiling,
        "floor_points": floor,
        "note": (("%s to the ceiling · %s to the floor" % (ceiling, floor))
                 if ceiling is not None and floor is not None else None),
    }


# --------------------------------------------------------------------------- #
# analytics
# --------------------------------------------------------------------------- #
def run_score(delta: float) -> dict:
    """Change in difference -> dot ball / 1 run / 4 runs / 6 runs.

    Confirmation counts video 1 se hain: 1 run 3 baar, 4 runs 2 baar,
    6 runs ek baar. `RUN_TOLERANCE` sirf 6-run boundary par lagta hai
    (video: 14.61 lakh ko bhi 6 runs maana gaya).
    """
    magnitude = abs(delta)
    if magnitude < DOT_MAX:
        return {"runs": 0, "label": "dot ball", "level": "dot", "need": 0}
    if magnitude < ONE_MAX:
        return {"runs": 1, "label": "1 run", "level": "one", "need": RUN_CONFIRM["one"]}
    if magnitude < max(FOUR_MAX - RUN_TOLERANCE, ONE_MAX):
        return {"runs": 4, "label": "4 runs", "level": "four", "need": RUN_CONFIRM["four"]}
    return {"runs": 6, "label": "6 runs", "level": "six", "need": RUN_CONFIRM["six"]}


def verdict(call_chg: float, put_chg: float) -> dict:
    """Teen-strike table ka VERDICT (put writer vs call writer)."""
    delta = put_chg - call_chg
    if abs(delta) < DOT_MAX:
        return {"text": "Neutral", "side": "neutral", "delta": delta}
    if delta > 0:
        strength = "Strong Support" if delta >= STRONG_DELTA else "Support"
        return {"text": strength, "side": "support", "delta": delta}
    strength = "Strong Resistance" if -delta >= STRONG_DELTA else "Resistance"
    return {"text": strength, "side": "resistance", "delta": delta}


def _bucket_key(stamp: datetime, minutes: int) -> datetime:
    local = stamp.astimezone(IST)
    minute = (local.minute // minutes) * minutes
    return local.replace(minute=minute, second=0, microsecond=0)


def _bucket_rows(index: str, day: date, minutes: int, window: list[float],
                 limit: int = 40) -> list[dict]:
    """limit=0 -> poore din ke buckets (backtest ke liye)."""
    samples = _load_day(index, day)
    if not samples:
        return []

    per_bucket: dict[datetime, dict] = {}
    for raw in samples:
        try:
            stamp = datetime.fromisoformat(raw["t"])
        except (KeyError, ValueError):
            continue
        per_bucket[_bucket_key(stamp, minutes)] = raw         # last sample jeetta hai

    rows = []
    previous_difference = None
    one_run_streak = 0
    streak_key = None
    streak = 0
    for key in sorted(per_bucket):
        sample = _expand_sample(per_bucket[key])
        call_total = sum(sample["strikes"].get(strike, {}).get("call_chg", 0.0)
                         for strike in window)
        put_total = sum(sample["strikes"].get(strike, {}).get("put_chg", 0.0)
                        for strike in window)
        difference = put_total - call_total
        if previous_difference is None:
            change = 0.0
        else:
            change = difference - previous_difference
        previous_difference = difference

        score = run_score(change)
        # Video 1: 1 run 3 baar, 4 runs 2 baar, 6 runs ek baar — aur colour
        # (direction) bhi same hona chahiye, warna count reset.
        if score["level"] == "dot":
            streak = 0
            streak_key = None
            one_run_streak = 0
        else:
            key_sign = (score["level"], 1 if change > 0 else -1)
            if key_sign == streak_key:
                streak += 1
            else:
                streak = 1
                streak_key = key_sign
            one_run_streak = streak if score["level"] == "one" else 0

        confirmed = score["need"] > 0 and streak >= score["need"]
        if score["level"] == "dot":
            signal = "dot ball"
        elif confirmed:
            signal = score["label"] + " confirmed"
        else:
            signal = score["label"] + " " + str(streak) + "/" + str(score["need"])

        reversal = ""
        if score["runs"] >= 4:
            reversal = "BULLISH" if change > 0 else "BEARISH"

        rows.append({
            "time": key.strftime("%H:%M"),
            "iso": sample["t"],
            "spot": round(sample["spot"], 2),
            "strikes": [
                {"strike": int(strike),
                 "call_chg": round(sample["strikes"].get(strike, {}).get("call_chg", 0.0)),
                 "put_chg": round(sample["strikes"].get(strike, {}).get("put_chg", 0.0))}
                for strike in window
            ],
            "call_chg": round(call_total),
            "put_chg": round(put_total),
            "difference": round(difference),
            "change": round(change),
            "has_previous": previous_difference is not None,
            "runs": score["runs"],
            "runs_label": score["label"],
            "runs_level": score["level"],
            "confirm_count": streak,
            "confirm_need": score["need"],
            "confirmed": confirmed,
            "signal": signal,
            "one_run_streak": one_run_streak,
            "reversal": reversal,
            "bias": ("BULLISH" if difference > 0 else
                     "BEARISH" if difference < 0 else "FLAT"),
        })
    return rows[-limit:]


def _window(spot: float, strikes: list[float], center: float | None,
            count: int = 3) -> list[float]:
    if not strikes:
        return []
    if center is not None:
        anchor = min(strikes, key=lambda value: abs(value - center))
    else:
        anchor = min(strikes, key=lambda value: abs(value - spot))
    start = strikes.index(anchor)
    start = max(0, min(start, max(0, len(strikes) - count)))
    return strikes[start:start + count]


def _strike_ladder(snapshot: dict, strikes: list[float], spot: float,
                   width: int = 10) -> list[dict]:
    if not strikes:
        return []
    anchor = min(strikes, key=lambda value: abs(value - spot))
    index = strikes.index(anchor)
    start = max(0, index - width)
    end = min(len(strikes), index + width + 1)
    rev_rows = _reversal_levels(snapshot, strikes, spot)["rows"]
    gex_rows = {row["strike"]: row["net_gex"] for row in
                gex_profile(snapshot, strikes, spot).get("rows", [])}
    rows = []
    for strike in reversed(strikes[start:end]):
        row = snapshot["strikes"].get(strike) or {}
        call_chg = row.get("call_chg", 0.0)
        put_chg = row.get("put_chg", 0.0)
        rows.append({
            "strike": int(strike),
            "net_oi_change": round(put_chg - call_chg),
            "net_oi": round(row.get("put_oi", 0.0) - row.get("call_oi", 0.0)),
            "call_vol": round(row.get("call_vol", 0.0)),
            "put_vol": round(row.get("put_vol", 0.0)),
            "call_chg": round(call_chg),
            "put_chg": round(put_chg),
            "call_iv": row.get("call_iv", 0.0),
            "put_iv": row.get("put_iv", 0.0),
            "pcr": round(row.get("put_oi", 0) / row.get("call_oi", 1), 2)
                   if row.get("call_oi") else 0.0,
            "verdict": verdict(call_chg, put_chg)["side"],
            "fresh": fresh_writing(call_chg, put_chg),
            "rev_level": rev_rows.get(int(strike), {}).get("rev_level"),
            "rev_points": rev_rows.get(int(strike), {}).get("rev_points"),
            "net_gex": round(gex_rows.get(int(strike), 0.0)),
            "atm": strike == anchor,
        })
    return rows


def _key_levels(snapshot: dict, strikes: list[float], spot: float) -> dict:
    call_oi = {s: snapshot["strikes"][s]["call_oi"] for s in strikes}
    put_oi = {s: snapshot["strikes"][s]["put_oi"] for s in strikes}
    below = [s for s in strikes if s <= spot] or strikes
    above = [s for s in strikes if s >= spot] or strikes
    # support = spot ke neeche sabse zyada put OI; resistance = upar sabse zyada call OI
    ranked_support = sorted(below, key=lambda s: put_oi[s], reverse=True)
    ranked_resistance = sorted(above, key=lambda s: call_oi[s], reverse=True)
    support = ranked_support[0]
    resistance = ranked_resistance[0]
    support_2 = ranked_support[1] if len(ranked_support) > 1 else support
    resistance_2 = ranked_resistance[1] if len(ranked_resistance) > 1 else resistance
    major_support = support
    major_resistance = resistance
    total_put = sum(put_oi.values())
    total_call = sum(call_oi.values())
    return {
        "support": int(support),
        "resistance": int(resistance),
        "major_support": int(major_support),
        "major_resistance": int(major_resistance),
        "support_2": int(support_2),
        "resistance_2": int(resistance_2),
        "pcr": round(total_put / total_call, 2) if total_call else 0.0,
    }


# --------------------------------------------------------------------------- #
# chart levels (Pine script ke saath same formula)
# --------------------------------------------------------------------------- #
def hundred_levels(price: float, above: int = 20, below: int = 20,
                   step: int = 100) -> list[dict]:
    base = math.floor(price / step) * step
    levels = []
    for i in range(1, above + 1):
        levels.append({"price": base + i * step, "kind": "above", "label": "100 LVL"})
    for i in range(0, below + 1):
        levels.append({"price": base - i * step, "kind": "below", "label": "100 LVL"})
    return sorted(levels, key=lambda item: item["price"])


def gann_levels(price: float, above: int = 20, below: int = 20,
                step: float = 0.25, round_to: float = 5.0) -> list[dict]:
    """Gann Square-of-9 style levels: (sqrt(price) +/- n*step)^2.

    Pine script `rslevel_gann_levels.pine` bilkul yahi formula use karta hai,
    isliye chart aur table ke levels match karte hain.
    """
    root = math.sqrt(max(price, 0.0))
    levels = []
    for i in range(1, above + 1):
        value = (root + i * step) ** 2
        if round_to:
            value = round(value / round_to) * round_to
        levels.append({"price": round(value, 2), "kind": "above",
                       "label": "GANN+%d" % i})
    for i in range(1, below + 1):
        value = (root - i * step) ** 2
        if value <= 0:
            break
        if round_to:
            value = round(value / round_to) * round_to
        levels.append({"price": round(value, 2), "kind": "below",
                       "label": "GANN-%d" % i})
    return sorted(levels, key=lambda item: item["price"])


def _levels_payload(spot: float, meta: dict) -> dict:
    hundred = hundred_levels(spot)
    gann = gann_levels(spot)
    prev_day = {"high": meta.get("day_high") or meta.get("prev_close"),
                "low": meta.get("day_low") or meta.get("prev_close")}
    nearest_100 = min(hundred, key=lambda item: abs(item["price"] - spot)) if hundred else None
    nearest_gann = min(gann, key=lambda item: abs(item["price"] - spot)) if gann else None
    return {
        "hundred": hundred,
        "gann": gann,
        "prev_day": prev_day,
        "nearest_100": nearest_100,
        "nearest_gann": nearest_gann,
    }


def _bias_hold(rows: list[dict], bucket_minutes: int) -> dict:
    """Image 1 ka "Held for 43h 42m" — bias kitne buckets se same direction me hai."""
    if not rows:
        return {"held_buckets": 0, "held_for": None, "bias": None}
    def sign(row):
        return 1 if row["difference"] > 0 else -1 if row["difference"] < 0 else 0
    latest = sign(rows[-1])
    count = 0
    for row in reversed(rows):
        if sign(row) != latest:
            break
        count += 1
    minutes = count * bucket_minutes
    held = ("%dh %02dm" % (minutes // 60, minutes % 60)) if minutes >= 60 else ("%dm" % minutes)
    return {"held_buckets": count, "held_for": held,
            "bias": "BULLISH" if latest > 0 else "BEARISH" if latest < 0 else "FLAT"}


def _safe_breadth(index: str) -> dict:
    """Breadth fail ho jaye to bhi baaki payload 500 na ho."""
    try:
        return market_breadth(index)
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": "Breadth feed error: %s" % str(exc)[:80]}


def _safe_strip() -> list:
    """INDICES strip fail ho to khaali list."""
    try:
        return index_strip()
    except Exception:  # noqa: BLE001
        return []


def _session_info(now: datetime | None = None) -> dict:
    """Video: trade window 09:15-10:30, aur shuru ke 10 minute me data nahi hota."""
    now = now or _now_ist()
    current = now.time()
    trading_day = now.weekday() < 5
    minutes = None
    if trading_day:
        minutes = (now.hour * 60 + now.minute) - (MORNING_START.hour * 60 + MORNING_START.minute)
        if minutes < 0:
            minutes = None
    morning = bool(minutes is not None and 0 <= minutes <=
                   (MORNING_END.hour * 60 + MORNING_END.minute) -
                   (MORNING_START.hour * 60 + MORNING_START.minute))
    return {
        "morning_window": morning,
        "window_label": "09:15–10:30",
        "minutes_since_open": minutes,
        "warmup": bool(minutes is not None and minutes < 10),
        "note": ("Morning session (09:15–10:30) — video ke hisaab se best window."
                 if morning else
                 "Morning window ke bahar. Video: zyada trades subah 09:15–10:30 me."
                 if minutes is not None else "Market band."),
    }


def _trade_plan(spot: float, rows: list[dict], hundred: list[dict], gann: list[dict],
                stale: dict, market: dict, session: dict) -> dict:
    """Video 1 ke exact rules par trade plan + checklist.

    Rules:
      * Trade sirf 100-interval level par (beech me nahi).
      * Level ke neeche candle close + change in difference negative  -> resistance (PUT)
      * Level ke upar breakout + 15–50 point retracement + difference positive -> support (CALL)
      * Candle aur 3-min data ki direction match honi chahiye.
      * SL 25 point (badi candle par zyada), trail Gann levels par.
      * Level par 2–3 baar sideways -> exit.
    """
    last = rows[-1] if rows else None
    previous = rows[-2] if len(rows) >= 2 else None
    checks = []

    def check(label, ok, detail, blocking=True):
        checks.append({"label": label, "ok": bool(ok), "detail": detail,
                       "blocking": blocking})

    hundred_levels_sorted = sorted(hundred, key=lambda item: item["price"])
    below = [item for item in hundred_levels_sorted if item["price"] <= spot]
    above = [item for item in hundred_levels_sorted if item["price"] >= spot]
    level_below = below[-1] if below else None
    level_above = above[0] if above else None
    nearest = min(hundred_levels_sorted,
                  key=lambda item: abs(item["price"] - spot)) if hundred_levels_sorted else None
    gap = round(spot - nearest["price"], 2) if nearest else None

    # --- 1. level par hai ya beech me
    at_level = nearest is not None and abs(gap) <= LEVEL_TOLERANCE
    check("Level par trade (100-interval)", at_level,
          ("100-level " + f"{nearest['price']:,.0f}" + " se gap " + f"{gap:+.0f}" + " pts")
          if nearest else "Koi 100-level nahi mila",
          blocking=True)

    # --- 2. bucket data
    has_data = bool(last and last.get("has_previous") and last["runs_level"] != "dot")
    check("3-min bucket data (dot ball nahi)", bool(last and last["runs_level"] != "dot"),
          (last["signal"] + " · change " + f"{last['change']:,.0f}") if last else
          "Abhi bucket record nahi hua", blocking=True)

    # --- 3. confirmation (1 run x3 / 4 runs x2 / 6 runs x1)
    confirmed = bool(last and last.get("confirmed"))
    check("Run confirmation (1×3 / 4×2 / 6×1)", confirmed,
          (last["signal"] if last else "No data"), blocking=True)

    # --- 4. direction: level cross + data sign + spot move sign
    crossed_level = None
    if previous:
        low, high = sorted([previous["spot"], spot])
        candidates = [item for item in hundred_levels_sorted
                      if low <= item["price"] <= high]
        if candidates:
            crossed_level = min(candidates, key=lambda item: abs(item["price"] - spot))
    crossed_below = bool(crossed_level and previous and spot < previous["spot"])
    crossed_above = bool(crossed_level and previous and spot > previous["spot"])
    spot_move = round(spot - previous["spot"], 2) if previous else 0.0
    data_sign = 0 if not last else (1 if last["change"] > 0 else -1 if last["change"] < 0 else 0)
    move_sign = 1 if spot_move > 0 else -1 if spot_move < 0 else 0
    candle_match = data_sign != 0 and move_sign != 0 and data_sign == move_sign
    check("Candle ↔ data direction match", candle_match,
          ("spot move " + f"{spot_move:+.0f}" + " · change in difference " +
           (f"{last['change']:+,.0f}" if last else "—") +
           ("" if candle_match else "  → match nahi, trade skip (video ka rule)")))

    # --- 5. retracement (sirf support/upside trade ke liye)
    recent = rows[-3:] if len(rows) >= 3 else rows
    swing_high = max((row["spot"] for row in recent), default=spot)
    swing_low = min((row["spot"] for row in recent), default=spot)
    pullback = round(swing_high - spot, 2)
    bounce = round(spot - swing_low, 2)
    retrace_ok = RETRACE_MIN <= pullback <= RETRACE_MAX
    check("Retracement 15–50 pts (upside trade)", retrace_ok,
          f"swing high {swing_high:,.0f} se pullback {pullback:.0f} pts" +
          ("" if retrace_ok else " → 15–50 pts ke beech chahiye (profit booking)"),
          blocking=False)

    # --- 6. session
    check("Session timing (" + session["window_label"] + ")", session["morning_window"],
          session["note"], blocking=False)

    # --- decide
    direction = "NO TRADE"
    reason = "Rules match nahi ho rahe — video kehta hai: sirf clear data par trade."
    if not at_level:
        reason = ("Market level ke beech me hai — video: beech me trade nahi, sirf "
                  "100-level par.")
    elif not has_data:
        reason = "Abhi 3-min bucket complete nahi hua (market open ke 10 min me data nahi aata)."
    elif not confirmed:
        reason = ("Run confirmation nahi hai" +
                  ((" (" + last["signal"] + ")") if last else "") +
                  " — 1 run 3 baar, 4 runs 2 baar, 6 runs 1 baar chahiye.")
    elif not candle_match:
        reason = "Candle aur OI data opposite direction me hain — skip."
    elif data_sign < 0 and (crossed_below or (at_level and gap is not None and gap <= 0)):
        direction = "PUT buy (resistance trade)"
        reason = ("Level " + f"{(crossed_level or nearest)['price']:,.0f}" +
                  " ke neeche close + change in difference negative → chhat (call writer) aage.")
    elif data_sign > 0 and (crossed_above or (at_level and gap is not None and gap >= 0)):
        if retrace_ok or pullback < RETRACE_MIN:
            direction = "CALL buy (support trade)"
            reason = ("Level " + f"{(crossed_level or nearest)['price']:,.0f}" +
                      " ke upar breakout + change in difference positive → farsh (put writer) aage.")
        else:
            reason = "Retracement 50 pts se zyada — video: itna deep pullback chhod do."

    # --- stop loss / targets (Gann trailing)
    sl_points = 25.0
    if len(recent) >= 2:
        swing = max(abs(row["spot"] - spot) for row in recent)
        sl_points = max(25.0, round(swing + 5))
    stop_price = None
    targets = []
    if direction.startswith("PUT"):
        stop_price = round(spot + sl_points, 2)
        for item in sorted([g for g in gann if g["price"] < spot], key=lambda g: -g["price"])[:3]:
            targets.append({"label": "Gann trail " + item["label"], "price": item["price"],
                            "points": round(spot - item["price"], 2)})
    elif direction.startswith("CALL"):
        stop_price = round(spot - sl_points, 2)
        for item in sorted([g for g in gann if g["price"] > spot], key=lambda g: g["price"])[:3]:
            targets.append({"label": "Gann trail " + item["label"], "price": item["price"],
                            "points": round(item["price"] - spot, 2)})

    # --- exit warnings
    exits = []
    if len(rows) >= SIDEWAYS_BUCKETS:
        window = rows[-SIDEWAYS_BUCKETS:]
        span = max(row["spot"] for row in window) - min(row["spot"] for row in window)
        if span <= SIDEWAYS_POINTS:
            exits.append("Sideways " + f"{span:.0f}" + " pts (" + str(SIDEWAYS_BUCKETS) +
                         " buckets) — video: yahan exit kar lo.")
    if direction.startswith("PUT") and level_below:
        exits.append("Agla 100-level " + f"{level_below['price']:,.0f}" +
                     " — wahan strong support ho to exit.")
    if direction.startswith("CALL") and level_above:
        exits.append("Agla 100-level " + f"{level_above['price']:,.0f}" +
                     " — wahan strong resistance ho to exit.")
    if stale.get("expiry_changed"):
        exits.append("Expiry badal gayi — purane levels/trades reset karo.")

    passed = sum(1 for item in checks if item["ok"])
    blocking_passed = all(item["ok"] for item in checks if item["blocking"])
    return {
        "direction": direction,
        "reason": reason,
        "trade_ready": blocking_passed and direction != "NO TRADE",
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "headline": ("TRADE READY" if blocking_passed and direction != "NO TRADE"
                     else "WAIT" if passed >= len(checks) - 2 else "NO TRADE"),
        "level": nearest,
        "level_below": level_below,
        "level_above": level_above,
        "crossed_level": crossed_level,
        "gap_to_level": gap,
        "stop_loss": {"points": sl_points, "price": stop_price},
        "targets": targets,
        "naked_buy": ("Naked option buy ho to pehla target " +
                      f"{NAKED_FIRST_TARGET:.0f}" + " points par book karo, phir "
                      "cost-to-cost SL — video ka rule."),
        "exit_warnings": exits,
        "data_sign": ("bearish" if data_sign < 0 else "bullish" if data_sign > 0 else "flat"),
        "spot_move": spot_move,
    }


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def _validate_index(index: str) -> str:
    index = (index or "").upper()
    if index not in LOT_FREE:
        raise dp.DataProviderError("Unsupported index: " + str(index))
    return index


def structure(index: str, center: float | None = None, bucket_minutes: int = 3,
              day: str | None = None, at: str | None = None) -> dict:
    index = _validate_index(index)
    ensure_sampler()
    bucket_minutes = bucket_minutes if bucket_minutes in (1, 2, 3, 5, 10) else 3

    history_note = None
    today = _now_ist().date()
    selected_day = today
    if day:
        try:
            selected_day = date.fromisoformat(day)
        except ValueError as exc:
            raise dp.DataProviderError("Invalid date, YYYY-MM-DD chahiye.") from exc
        if selected_day > today:
            raise dp.DataProviderError("Future date ka data nahi hota.")

    if selected_day == today:
        snapshot = record_sample(index)
    else:
        samples = _load_day(index, selected_day)
        if not samples:
            have = available_dates(index)
            history_note = ("%s ke liye koi sample saved nahi hai. Available: %s. "
                            "History us din se banti hai jab app chalta hai."
                            % (selected_day.isoformat(),
                               ", ".join(have[:5]) if have else "abhi koi nahi"))
            snapshot = record_sample(index)
        else:
            picked = samples[-1]
            if at:
                try:
                    wanted = datetime.strptime(at, "%H:%M").time()
                except ValueError as exc:
                    raise dp.DataProviderError("Invalid time, HH:MM chahiye.") from exc
                filtered = [s for s in samples
                            if datetime.fromisoformat(s["t"]).astimezone(IST).time() <= wanted]
                picked = filtered[-1] if filtered else samples[0]
            snapshot = _expand_sample(picked)
            snapshot["source"] = picked.get("src", "history")

    spot = float(snapshot["spot"])
    strikes = sorted(snapshot["strikes"])
    step = _strike_step(strikes)
    window = _window(spot, strikes, center if center else None)
    if len(window) < 3 and len(strikes) >= 3:
        start = max(0, strikes.index(window[0]) - (3 - len(window)))
        window = strikes[start:start + 3]

    rev_meta = _reversal_levels(snapshot, strikes, spot)
    rev_rows = rev_meta["rows"]
    gex = gex_profile(snapshot, strikes, spot)
    gex_rows = {row["strike"]: row["net_gex"] for row in gex.get("rows", [])}
    three_rows = []
    for strike in window:
        row = snapshot["strikes"][strike]
        info = verdict(row["call_chg"], row["put_chg"])
        three_rows.append({
            "strike": int(strike),
            "call_chg": round(row["call_chg"]),
            "put_chg": round(row["put_chg"]),
            "delta": round(info["delta"]),
            "verdict": info["text"],
            "side": info["side"],
            "call_iv": row.get("call_iv", 0.0),
            "put_iv": row.get("put_iv", 0.0),
            "call_oi": round(row.get("call_oi", 0)),
            "put_oi": round(row.get("put_oi", 0)),
            "pcr": round(row.get("put_oi", 0) / row.get("call_oi", 1), 2)
                   if row.get("call_oi") else 0.0,
            "fresh": fresh_writing(row["call_chg"], row["put_chg"]),
            "rev_level": rev_rows.get(int(strike), {}).get("rev_level"),
            "rev_points": rev_rows.get(int(strike), {}).get("rev_points"),
            "net_gex": round(gex_rows.get(int(strike), 0.0)),
        })
    totals = {
        "call_chg": sum(row["call_chg"] for row in three_rows),
        "put_chg": sum(row["put_chg"] for row in three_rows),
    }
    totals["delta"] = totals["put_chg"] - totals["call_chg"]
    totals["verdict_side"] = ("support" if totals["delta"] > 0 else
                              "resistance" if totals["delta"] < 0 else "neutral")

    meta = _index_meta(index)
    levels = _levels_payload(spot, meta)
    key_levels = _key_levels(snapshot, strikes, spot)
    intraday = _bucket_rows(index, selected_day, bucket_minutes, window)
    if at:
        wanted = datetime.strptime(at, "%H:%M").time()
        intraday = [row for row in intraday
                    if datetime.strptime(row["time"], "%H:%M").time() <= wanted]
    last_row = intraday[-1] if intraday else None
    market = _market_status()
    session = _session_info()
    trade_plan = _trade_plan(spot, intraday, levels["hundred"], levels["gann"],
                             {}, market, session)
    # Video: teen strike price spot ke aas-paas, ATM se shuru (ATM + 2 strikes).
    atm_strike = min(strikes, key=lambda value: abs(value - spot)) if strikes else None
    window_centered = bool(window and atm_strike is not None and window[0] == atm_strike)

    return {
        "index": index,
        "spot": round(spot, 2),
        "atm": int(min(strikes, key=lambda value: abs(value - spot))) if strikes else 0,
        "step": step,
        "source": snapshot.get("source", "NSE fallback"),
        "expiry": snapshot.get("expiry") or (snapshot.get("expiryDate")),
        "day_high": meta.get("day_high"),
        "day_low": meta.get("day_low"),
        "prev_close": meta.get("prev_close"),
        "key_levels": key_levels,
        "three_strike": {
            "rows": three_rows,
            "totals": totals,
            "center": int(window[0]) if window else 0,
            "choices": [int(value) for value in _window_choices(strikes, spot, step)],
        },
        "ladder": _strike_ladder(snapshot, strikes, spot),
        "intraday": {
            "bucket_minutes": bucket_minutes,
            "rows": list(reversed(intraday)),
            "latest": last_row,
        },
        "levels": levels,
        "bands": _strike_bands(snapshot, strikes, spot),
        "breadth": market_breadth(index),
        "index_strip": index_strip(),
        "gex": _gex_payload(gex, spot, step),
        "straddle": _straddle(snapshot, spot),
        "reversal": {"upper": rev_meta["upper"], "lower": rev_meta["lower"]},
        "oi_pulse": oi_pulse(index, bucket_minutes),
        "setup": {
            "headline": trade_plan["headline"],
            "passed": trade_plan["passed"],
            "total": trade_plan["total"],
            "items": [{"label": item["label"], "ok": item["ok"],
                       "detail": item["detail"]} for item in trade_plan["checks"]],
        },
        "trade_plan": trade_plan,
        "market_structure": _bias_hold(intraday, bucket_minutes),
        "session": session,
        "window_centered": window_centered,
        "market": market,
        "history": {
            "selected_date": selected_day.isoformat(),
            "dates": available_dates(index),
            "sample_seconds": SAMPLE_SECONDS,
            "retention_days": HISTORY_DAYS,
            "note": history_note,
            "samples_today": len(_load_day(index, today)),
        },
        "updated_at": _now_ist().isoformat(timespec="seconds"),
    }


def _window_choices(strikes: list[float], spot: float, step: float) -> list[float]:
    if not strikes:
        return []
    anchor = min(strikes, key=lambda value: abs(value - spot))
    index = strikes.index(anchor)
    start = max(0, index - 10)
    return strikes[start:index + 11]


def available_dates(index: str) -> list[str]:
    folder = HISTORY_DIR / _validate_index(index)
    if not folder.exists():
        return []
    days = []
    for path in folder.glob("*.jsonl"):
        try:
            days.append(date.fromisoformat(path.stem).isoformat())
        except ValueError:
            continue
    return sorted(days, reverse=True)


def history(index: str, day: str) -> dict:
    index = _validate_index(index)
    try:
        parsed = date.fromisoformat(day)
    except ValueError as exc:
        raise dp.DataProviderError("Invalid date, YYYY-MM-DD chahiye.") from exc
    samples = _load_day(index, parsed)
    return {
        "index": index,
        "date": day,
        "samples": [
            {"time": datetime.fromisoformat(sample["t"]).astimezone(IST).strftime("%H:%M:%S"),
             "spot": sample.get("spot"),
             "strikes": len(sample.get("strikes") or {})}
            for sample in samples
        ],
        "dates": available_dates(index),
        "sample_seconds": SAMPLE_SECONDS,
    }
