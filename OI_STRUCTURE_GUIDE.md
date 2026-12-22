# OI Structure tab + RSLEVEL Gann Levels indicator

Do videos ke rules code me utar diye hain:

- **Video 1** — 1:05:05 (`youtu.be/uQeQQyVCVbo`) — chhat/farsh, scorecard, over/run table,
  100-level par trade, retracement, SL 25, Gann trailing, sideways exit
- **Video 2** — 41:38 (`youtu.be/dpLNNVjCzaE`) — dashboard ka layout, theme/timeframe,
  back-date practice, dot ball / 1-4-6, individual strike support-resistance

Dono ka nichod ek hi table me hai; jahan video 1 zyada specific thi (confirmation counts,
level gate, retracement) wahan video 1 follow kiya gaya hai.

---

## 1. Naya tab: **OI Structure**

`webpage.html` me do tab hain: **Option Chain** (purana, jaisa tha) aur **OI Structure** (naya).

| Card | Kya hota hai |
| --- | --- |
| **Theme switch** | DARK / REGULAR / CLASSIC — choice localStorage me yaad rehti hai |
| **Indices strip** | NIFTY 50 aur NIFTY BANK ka last + % change (screenshot ka top strip) |
| **PCR strip** | PCR, support strike, resistance strike, ATM, expiry ek line me |
| **Spot / ATM** | spot, ATM, day high, day low, prev close, source, session |
| **Market structure (50 stocks)** | NSE ki 50-stock breadth: donut (rising/falling/flat), verdict, per-stock % change grid, `Bias held for 36m` |
| **Key levels (OI based)** | chhat (call writer = resistance) aur farsh (put writer = support) ke levels |
| **R/S bands** | R1/R2/R3 aur S1/S2/S3 chips + "x points to the ceiling · y to the floor" |
| **Trade plan** | direction (CALL/PUT/NO TRADE), reason, entry level, SL, Gann targets, exit warnings |
| **Checklist** | video ke 6 rules ✓ / ! ke saath |
| **Three strike range** | per strike Call OI chg, Put OI chg, Difference, **Call IV, Put IV, PCR**, Verdict + Total row |
| **Change in OI — intraday** | har bucket = ek over; Difference, **Change in difference**, **Runs (confirmation ke saath)**, Rev signal |
| **Strike ladder** | Net OI chg, Net OI, Call/Put volume, Net OI chg bar heatmap, **IV / PCR columns**, verdict |
| **Chart levels** | 100-interval + Gann levels, prev day high/low, gap in points |
| **How to use** | accordion — 6-step flow, settings, do's/don'ts |

### Controls
- Index: NIFTY / BANKNIFTY / FINNIFTY / SENSEX
- **Bucket (over)**: 1 / 2 / 3 / 5 / 10 min — video: **3 min** (1 min me noise)
- **Three strikes**: ATM (ATM + 2) ya koi bhi center strike
- **Numbers**: Lakh/Crore ya full digits (video: "260 = 2 crore 60 lakh")
- **Practice date + time** (back-test), **Back to live**

---

## 2. Formulas — exactly video ke hisaab se

```
Chhat  = call writer  = resistance = LAAL
Farsh  = put writer   = support    = HARA

Difference            = Put OI change − Call OI change        ("scorecard")
                        +ve → farsh aage (bullish), −ve → chhat aage (bearish)

Change in difference  = is over ka Difference − pichhle over ka Difference
                        ("ek over me kitne naye aaye / nikal gaye")

Run scoring (|change in difference|, aur colour same hona chahiye):
    < 1,00,000        → dot ball  → skip
    1L – 5L           → 1 run     → 3 baar lagatar chahiye
    5L – 15L          → 4 runs    → 2 baar chahiye
    > 15L             → 6 runs    → 1 baar bhi chalta hai
    14.5L+ (tolerance 50k) → 6 runs   (video: 14.61L ko 6 runs maana)

Examples jo test me lock kiye hain:
    3L, 2L, 4L      → 1 run × 3        → confirmed
    8L, 9L          → 4 runs × 2       → confirmed
    17L             → 6 runs × 1       → confirmed
    6L, 10L         → 4 runs (2 baar)  → confirmed   (video ka sawaal)
    14.61L          → 6 runs           → confirmed   (concession)

Verdict (per strike):
    Put chg − Call chg ≥ +10L → Strong Support      +ve → Support
    −ve → Resistance            ≤ −10L → Strong Resistance
    |delta| < 1L → Neutral
```

---

## 3. Trade plan engine (video 1 ke rules)

`oi_structure._trade_plan()` har request par yeh checklist banata hai:

1. **Level par trade** — sirf **100-interval level** par, beech me nahi (gap ≤ 15 pts).
2. **3-min bucket data** — dot ball nahi hona chahiye.
3. **Run confirmation** — 1 run ×3 / 4 runs ×2 / 6 runs ×1.
4. **Candle ↔ data match** — spot ka move aur change-in-difference ki direction same.
   (Bearish trade ke liye laal candle + negative data, bullish ke liye green + positive.)
5. **Retracement 15–50 pts** — sirf upside (support) trade me, profit booking ke liye.
6. **Session** — video: best window 09:15–10:30; open ke pehle 10 min me data nahi.

Direction decide hone par:

- **SL** = 25 points (badi candle par swing + 5, jaise video me "800 ke upar")
- **Targets** = agle Gann levels (trailing ke liye), naked buy par pehla target 30 points
- **Exit warnings** = level par 3 buckets sideways, agla 100-level, expiry change

Yu hi dashboard batata hai: *"Level 25,800 ke neeche close + change in difference negative →
chhat aage"* ya *"Market level ke beech me hai — beech me trade nahi"*.

---

## 4. Naye endpoints

| Route | Kaam |
| --- | --- |
| `GET /oi/structure?index=NIFTY&bucket=3&center=25800&date=2026-12-22&time=10:30` | tab ka pura JSON (trade_plan sameth) |
| `GET /oi/history/NIFTY/2026-12-22` | us din ke saved samples |
| `GET /oi/levels/NIFTY` | chart levels (100 + Gann) + spot — Pine indicator ke same formula |


## 4b. Screenshot audit — jo dikha, jo bana, jo nahi ban sakta

User ke screenshot (NIFTY — ITS 50 STOCKS AND ITS OPTION CHAIN + full OI table) ke har panel ka status:

| Screenshot ka panel | Status | Kahan hai / kyun nahi |
| --- | --- | --- |
| Theme selector (REGULAR/dark) | ✅ bana | top-right 3 buttons |
| Top indices strip (NIFTY 50 / NIFTY BANK + %) | ✅ bana | `oi-index-strip` (NSE `equity-stockIndices`) |
| Refresh + last-updated clock | ✅ bana | status bar + auto refresh |
| Spot card + day H/L + prev close | ✅ bana | Spot / ATM card |
| 50-stock market breadth (rising/falling score + donut) | ✅ bana | Market structure card, ±0.25 % flat band |
| "Held for 43h 42m" (bias kitni der se same) | ✅ bana | `market_structure.held_for` (bucket × minutes se) |
| Ceiling / floor (chhat-farsh) with points | ✅ bana | Key levels + bands note |
| R1–R3 / S1–S3 strike bands | ✅ bana | R/S band chips |
| Option-chain table ke IV columns | ✅ bana | ladder + three-strike me `call_iv` / `put_iv` |
| SP & PCR column (per strike) | ✅ bana | ladder + three-strike me `pcr` |
| Reversal (REV) column | ⚠️ partial | Verdict (Support/Resistance/Neutral) + Rev signal hai; exact "REVERSAL" level column nahi |
| GEX / Flip / F-S / SFB fresh writing | ❌ nahi | Greeks + writer positioning ka data free feed me nahi aata |
| Total CE/PE OI + total volume footer | ✅ bana | three-strike ka Total row |
| Practice date/time (back-test) | ✅ bana | Practice date + time + Back to live |
| Stocks / Straddle / OI Pulse / Dashboard tabs | ❌ nahi | Alag pages ka kaam hai — bolo to OI Pulse (5-min spike list) bana du |
| SENSEX breadth | ❌ nahi | NSE ke 50-stock feed me SENSEX nahi hota; SENSEX par `available: false` + reason dikhta hai |

### Naye payload keys (image round me jude)

```
bands          { resistance:[{label,strike,oi}...], support:[...], ceiling_points, floor_points, note }
breadth        { available, index, total, rising, falling, flat, bullish_pct, verdict, band, stocks[], as_of, source }
index_strip    [ {name, last, change, percent} ]
market_structure { bias, held_buckets, held_for }   # "held for 36m"
ladder[].call_iv / put_iv / pcr
three_strike.rows[].call_iv / put_iv / pcr
```

## 5. Env vars (sab optional)

| Key | Default | Kaam |
| --- | --- | --- |
| `OI_SAMPLE_SECONDS` | `60` | sampler interval (60s se 1/2/3/5/10 min sab bucket ban jaate hain) |
| `OI_TRACK_INDEXES` | `NIFTY` | jaise `NIFTY,BANKNIFTY` |
| `OI_HISTORY_DAYS` | `15` | history retention (jsonl) |
| `OI_HISTORY_DIR` | `data/oi_history` | history path |
| `OI_SAMPLER` | `1` | `0` = sampler band |
| `OI_DOT_MAX` / `OI_ONE_MAX` / `OI_FOUR_MAX` | `100000` / `500000` / `1500000` | run bands |
| `OI_RUN_TOLERANCE` | `50000` | 6-run boundary par concession |
| `OI_LEVEL_TOLERANCE` | `15` | 100-level se kitne points tak "level par" mana jaye |
| `OI_RETRACE_MIN` / `OI_RETRACE_MAX` | `15` / `50` | retracement band |
| `OI_STOP_LOSS_POINTS` | `25` | SL |
| `OI_NAKED_FIRST_TARGET` | `30` | naked buy ka pehla target |
| `OI_SIDEWAYS_POINTS` / `OI_SIDEWAYS_BUCKETS` | `5` / `3` | sideways exit detection |
| `OI_STRONG_DELTA` | `1000000` | "Strong" verdict threshold |

---

## 6. RSLEVEL – Gann Levels (Pine Script)

File: `rslevel_gann_levels.pine` → TradingView Pine Editor → paste → Save → Add to chart.

- **Gann Levels**: show, levels above/below 20, color, width
- **100-Interval Levels**: show, 20, color, width (video: trade sirf in levels par)
- **Previous Day Levels**: high/low + colors (video: breakout trades ke liye)
- **Level Settings**: anchor (Prev Close / Session Open / Current Price), Gann step,
  rounding, interval step, labels, info table, **alert on level cross**

```
Gann level n = round_to_5( ( √anchor ± n · step )² )
100-level    = floor(anchor/100)·100 ± n·100
```

Dashboard ka `/oi/levels/NIFTY` bhi yahi formula deta hai — chart aur tab ke numbers
match karenge (anchor "Prev Close" rakho).

---

## 7. Chalana

```bash
cd loca
pip install -r requirements.txt
python main.py                       # http://127.0.0.1:8090
python -m unittest -v test_loca test_oi_structure     # 46 tests
node --test test_dashboard.cjs
```

Render: push karo, service auto-deploy. Koi naya secret nahi chahiye
(SENSEX ke liye wahi purana `UPSTOX_ACCESS_TOKEN`).

Verify: `/health`, `/oi/structure?index=NIFTY`, `/oi/levels/NIFTY`.

---

## 8. Backtest

`backtest_oi.py` — teen modes:

```bash
python backtest_oi.py --source price --days 25 --sweep   # REAL NIFTY 5-min bars
python backtest_oi.py --source engine --days 25          # full engine (synthetic OI)
python backtest_oi.py --source history --days 30         # jo OI khud record hua hai
```

Results aur tuning suggestions: **`BACKTEST_REPORT.md`**.
Short version: engine sahi chal raha hai (46 tests + backtest pass), par price-only rules
negative hain — isliye real OI history ke bina profitability claim nahi ki ja sakti.

## 9. Limits (honest)

- **Candle data** LOCa load nahi karta — "candle ↔ data match" check spot ke move se
  hota hai (proxy). Chart par 1-min candle TradingView se dekho; rule same hai.
- **Practice mode**: video wala July-se-aaj data paid vendor ka hai. Yahan sampler aaj se
  record karta hai (`data/oi_history/`), Render free plan par sleep/redeploy se reset.
- **NIFTY-50 stock breadth panel** (29/50 rising, score breakdown, heatmap) abhi nahi hai —
  50 stocks ka data chahiye.
- Gann ka exact paid formula private hai — standard Square-of-9, `gannStep` se tunable.
