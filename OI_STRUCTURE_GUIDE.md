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
| **Gamma profile (GEX)** | Black-Scholes gamma × OI se total GEX, LONG/SHORT regime, **gamma flip level**, per-strike CE/PE/Net bar |
| **OI Pulse** | pichhle 2 buckets ka sabse bada Call build / Put build / Unwind, per strike, verdict ke saath |
| **Straddle** | ATM CE+PE premium, breakeven upar/neeche, % of spot |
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


## 4a. GEX, REVERSAL, OI Pulse — kaise nikalte hain

**Gamma (GEX)** — IV NSE/Upstox se aati hai, isliye gamma bhi calculate ho jata hai:

```
d1  = (ln(S/K) + 0.5·σ²·T) / (σ·√T)
Γ   = φ(d1) / (S·σ·√T)              # φ = standard normal pdf
CE GEX = Γ(CE) × CE OI × S² × 0.01 / 1e7   (crore me)
PE GEX = −Γ(PE) × PE OI × S² × 0.01 / 1e7
```
- Total GEX > 0 → **LONG GAMMA** (dealers ka hedging move dabata hai, range chhoti)
- Total GEX < 0 → **SHORT GAMMA** (hedging move badhati hai, bade dhamake)
- **Flip level** = sabse upar se cumulative GEX jab negative se positive ho — us level ke
  neeche/upar market ka behaviour badal jaata hai
- IV na mile to panel saaf likhta hai "IV nahi mili, isliye gamma calculate nahi ho paya"

**REVERSAL** — har strike par `put OI − call OI` dekhte hain. Spot ke **upar** pehli
PE-heavy strike = upper reversal; spot ke **neeche** pehli CE-heavy strike = lower reversal.
Wahan writer dominance palat jaati hai.

**Fresh writing** — OI change ka sign:
`CE+` = CE fresh writing · `PE+` = PE fresh writing · dono + = both building ·
dono − = unwind. Ladder aur three-strike dono me tag dikhta hai.

**OI Pulse** — sampler ke pichhle ~2 buckets (6 min) ka per-strike OI delta:
top 5 Call builds, top 5 Put builds, top 5 unwinds + verdict (PE writers / CE writers / mixed).

**Straddle** — ATM CE LTP + PE LTP = premium, breakeven = ATM ± premium, % of spot.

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
| Reversal (REV) column | ✅ bana | Ladder + three-strike me REV level (jahan writer dominance palatti hai) + key levels me REVERSAL band |
| GEX / Flip / fresh writing | ✅ bana | GEX + gamma flip IV se calculate (BS gamma), "fresh writing" tag = OI build/unwind. F-S / SFB ke exact portal formulas proprietary hain |
| Total CE/PE OI + total volume footer | ✅ bana | three-strike ka Total row |
| Practice date/time (back-test) | ✅ bana | Practice date + time + Back to live |
| Stocks / Straddle / OI Pulse / Dashboard tabs | ✅ bana (cards ke roop me) | Stocks = 50-stock score grid, Straddle = spot card me, OI Pulse = apna card, Dashboard = poora tab hi dashboard hai. Alag-alag page nahi banaye — ek hi page par sab |
| SENSEX breadth | ✅ bana | NSE par SENSEX ka stock feed nahi hota, isliye Yahoo (NSE prices) se 31 Sensex stocks ka breadth |

### Recheck me mila bug + fix (breadth feed)

- NSE ka `/api/equity-stockIndices` ab **404** deta hai (unhone hata diya) — pehle breadth
  hamesha "feed nahi mili" dikhata.
- Fix: NSE fail ho to **Yahoo spark** (`v8/finance/spark`, 20 symbols per call) se wahi
  stocks ka % change. Live test: **NIFTY 48/50 stocks**, **SENSEX 30/31**, cold call ~3 s,
  uske baad cache se 3 ms.
- Ek baar NSE fail hua to process ke baaki time seedha Yahoo — warna har call 5 s waste.
- `breadth.source` batata hai data kahan se aaya; `breadth.note` panel ke footer me dikhta hai.

### Naye payload keys (image round me jude)

```
bands          { resistance:[{label,strike,oi}...], support:[...], ceiling_points, floor_points, note }
breadth        { available, index, total, rising, falling, flat, bullish_pct, verdict, band,
                 stocks[], as_of, source, note, debug }
index_strip    [ {name, last, change, percent} ]
market_structure { bias, held_buckets, held_for }   # "held for 36m"
gex            { available, total_cr, regime, flip, flip_distance, days_to_expiry, rows[{strike,ce_gex,pe_gex,net_gex}] }
reversal       { upper, lower }                     # REVERSAL band
oi_pulse       { available, verdict, window_minutes, call_builds[], put_builds[], unwinds[], total_call_delta, total_put_delta }
straddle       { available, atm, premium, upper_breakeven, lower_breakeven, pct_of_spot }
ladder[].call_iv / put_iv / pcr
three_strike.rows[].call_iv / put_iv / pcr
```

## 5. Env vars (sab optional)

| Key | Default | Kaam |
| --- | --- | --- |
| `OI_SAMPLE_SECONDS` | `60` | sampler interval (60s se 1/2/3/5/10 min sab bucket ban jaate hain) |
| `OI_TRACK_INDEXES` | `NIFTY,BANKNIFTY` | jin indices ka sampler chalega — inhi ka OI Pulse + backtest milega; jaise `NIFTY,BANKNIFTY,FINNIFTY,SENSEX` (har index = 1 extra fetch/min) |
| `OI_HISTORY_DAYS` | `15` | history retention (jsonl) |
| `OI_HISTORY_DIR` | `data/oi_history` | history path |
| `OI_SAMPLER` | `0` (band) | `1` karne par har `OI_SAMPLE_SECONDS` par snapshot record hota hai (OI Pulse + history backtest ke liye). **Render free par band hi rakho** jab tak NSE/Upstox fast na ho — yehi thread pehle app ko atka raha tha |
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
Short version: engine sahi chal raha hai (42 unit tests is module ke + backtest pass), par price-only rules
negative hain — isliye real OI history ke bina profitability claim nahi ki ja sakti.

## 9. Limits (honest)

- **Candle data** LOCa load nahi karta — "candle ↔ data match" check spot ke move se
  hota hai (proxy). Chart par 1-min candle TradingView se dekho; rule same hai.
- **Practice mode**: video wala July-se-aaj data paid vendor ka hai. Yahan sampler aaj se
  record karta hai (`data/oi_history/`), Render free plan par sleep/redeploy se reset.
- **NIFTY-50 stock breadth** NSE se aata hai; NSE ka endpoint down ho to Yahoo fallback
  (NSE prices). Feed dono fail ho to panel "feed nahi mili" + reason dikhata hai — jhooth nahi bolta.
- **GEX approximate hai** — real dealer positioning (jo portal dikhata hai) paid data hai.
  Yahan IV + retail OI se standard dealer assumption (call OI = long gamma, put OI = short)
  par gamma nikalta hai. Level aur regime useful hain, par ise gospel na maano.
- **F-S / SFB** ke exact portal formulas proprietary hain; hum "fresh writing" (CE/PE build,
  unwind) dikhate hain jo wahi cheez hai — naam alag.
- **OI Pulse** ko sampler ke chahiye kam se kam 2 buckets; naya deploy karte hi 6 min tak
  "samples kam hain" likha aayega, phir apne aap bhar jayega.
- Gann ka exact paid formula private hai — standard Square-of-9, `gannStep` se tunable.

## 10. Troubleshooting — "Unexpected token '<', <!DOCTYPE ... is not valid JSON"

Ye error page ka nahi, **server** ka hai: browser ne JSON maanga, par usko HTML mila.
HTML ka matlab — Render proxy ne **502/504** bheja kyunki app 60 s me jawab nahi de paya.

### Wajah
`dataparser` ka NSE timeout 20 s tha + 2 attempts + session priming, aur Upstox ke bhi 3-4
sequential call × 20 s. Feed block/slow hote hi ek request 60-100 s le leti thi → Render 502
HTML → browser me JSON parse error. Background sampler (default ON tha) same network lock
pakad ke rakhta tha, isliye baaki requests bhi atak jaati thin.

### Fix (ab code me hai)
1. `LOCA_NSE_TIMEOUT` / `LOCA_UPSTOX_TIMEOUT` — default **8 s** (pehle 20).
2. **Circuit breaker** — feed ek baar fail hui to `LOCA_PROVIDER_COOLDOWN` (default 45 s) tak
   network par hi nahi jaata, turant JSON `503 {"error": "..."}` milta hai. Isliye ab worst
   case 4-8 s hai, 60-100 s nahi.
3. Timeout par retry **band** (sirf cookie 401/403 par retry).
4. **Sampler ab default OFF** (`OI_SAMPLER=1` karne par ON).
5. Panel HTML mile to saaf message dikhata hai ("server ne HTML bheja, 30 s baad refresh").

### Check karne ke steps (deploy ke baad)
```
/diag          -> kaun sa feed cooldown me hai, sampler band/chalu, timeouts
/health        -> {"status":"ok"}
/upstox/status -> token configured hai ya nahi
```

### Agar phir bhi NIFTY na aaye
- `/diag` me `providers.nse.last_error` dekho — NSE Render ke IP ko block karta hai (common).
- Us case me Upstox token chahiye: Render → Environment → `UPSTOX_ACCESS_TOKEN` (1 saal valid,
  read-only). Token expire ho to `/diag` me `providers.upstox.last_error` me 401 dikhega.
- NSE par bharosa mat karo: Upstox token laga do, NIFTY/BANKNIFTY/FINNIFTY/SENSEX sab wahi se aayenge.

