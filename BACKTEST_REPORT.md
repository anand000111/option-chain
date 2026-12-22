# Re-check + Backtest report — LOCa OI Structure

22-Dec-2026 · `oi_structure.py` · `backtest_oi.py` · **46 unit tests + 2 backtest modes pass**

---

## 1. Re-check: 5 bugs mile aur fix hue

| # | Bug | Asar | Fix |
|---|---|---|---|
| 1 | `has_previous` ka matlab `change != 0` tha | 0-change bucket "data nahi" jaisa treat hota tha | Ab "pichhla bucket maujood hai"; dot ball alag check |
| 2 | Practice date + time par filter sirf *aaj* lagta tha | Purani date chunne par us time ke **baad ke buckets** bhi aa jaate the (lookahead) | Filter har date par |
| 3 | Ek hi minute me do live request → jsonl duplicate lines | History file phoolti thi | Ek minute = ek line |
| 4 | `_bucket_rows` fixed 40-row cap | Backtest me din ke 120 buckets me se sirf 40 milte the | `limit` param, backtest `limit=0` |
| 5 | `window_centered` galat definition | "ATM ke aas-paas" warning galat | Video jaisa: window ATM se shuru (ATM + 2) |

Extra: exit reasons ab honest hain — `stop-loss`, **`cost-to-cost`** (target ke baad entry par SL),
`gann-trail`, `sideways`, `time-exit`; MFE ab pura trade track karta hai.

**Lookahead check:** har bucket par sirf `rows[:i+1]` diya jaata hai aur trade simulation
entry ke **agle** bar se shuru hoti hai.

---

## 2. Method

### Mode A — REAL data (chart half)
- **NIFTY 5-min bars**, Yahoo Finance, 17-Nov → 22-Dec-2026, **1875 bars / 23 sessions**
- Rules: 100-interval cross + close beyond, upside par 15–50 pt retracement, SL 25 (badi
  candle par bada), Gann trailing, sideways exit
- **Limitation:** historical option-chain **OI** free me nahi milta → **OI confirmation OFF**

### Mode B — FULL engine (synthetic OI)
- Synthetic 3-min OI history par **wahi code path**: `oi._bucket_rows` + `oi._trade_plan`
- Coupled data (OI price ko lead karta hai = strategy ka premise) — pipeline validation

---

## 3. Mode A results — REAL NIFTY 5-min (24 variants)

Poora sweep (SL × first-target × trail-mode × morning-only): `backtest_sweep.md`

Highlights:

| SL | first target | trail after T1 | morning only | trades | win % | total pts | avg R | max DD |
|---|---|---|---|---|---|---|---|---|
| 25 | Gann | **cost-to-cost** (video) | no | 79 | 21.5 | **−665** | −0.19 | −750 |
| 25 | 30 pts | cost-to-cost | no | 82 | 29.3 | −294 | −0.12 | −359 |
| 25 | Gann | **target** | no | 83 | 47.0 | −335 | −0.08 | −603 |
| 25 | 30 pts | target | no | 88 | 55.7 | **+71** | +0.04 | −270 |
| 40 | 30 pts | target | no | 84 | 61.9 | **+181** | +0.06 | −203 |
| 40 | 30 pts | target | yes | 27 | **70.4** | +73 | +0.12 | −198 |
| 15 | 30 pts | target | no | 90 | 53.3 | +23 | +0.03 | −266 |
| 40 | Gann | cost-to-cost | yes | 26 | 23.1 | −195 | +0.03 | −434 |

**Findings:**
1. Video ka **cost-to-cost** rule (pehla target → SL entry par) sample me sabse mehnga hai —
   PnL negative. SL ko **target par trail** karo to wahi setup break-even/slightly positive
   ho jaata hai.
2. **30-point first target** > Gann target (−294 → +181 at SL 40).
3. **Morning-only** trades 3× kam, win% sabse zyada (70.4), par total points kam.
4. Best variant bhi ~**+180 points / 23 din ≈ 7 pts/din** — brokerage + slippage ke baad
   yeh noise ke barabar hai. Yani chart-half akele kaafi nahi.

## 4. Mode B results — FULL engine (synthetic OI, 19 sessions)

| Targets | Trail after T1 | Trades | Win % | Total pts | Avg R | Max DD |
|---|---|---|---|---|---|---|
| Gann | cost-to-cost | 78 | 46.2 | **+3329** | **1.31** | −98 |
| Gann | target | 95 | 69.5 | +1513 | 0.47 | −100 |
| 30 pts | cost-to-cost | 80 | 51.2 | +3319 | 1.28 | −84 |

Gate stats (1478 bucket evaluations): level gate ne **1031 (70 %)** block kiye, run
confirmation 769, candle↔data match 514, session window 1156 (non-blocking).
Independent OI (bina coupling) par **0 trades** — gates kuch bhi pass nahi karte.

**Matlab:** jab OI price ko lead karta hai to engine profit deta hai (avg R 1.3) → **pipeline
sahi hai** (confirmation counting, gates, SL, trailing, exits). Data circular hai, isliye
yeh profitability ka proof nahi.

---

## 5. Tuning suggestions (backtest se nikle)

1. `OI_SIDEWAYS_POINTS` **5 → 8–10**: abhi 38–50 % trades sideways exit se nikalte hain.
2. **Trail after first target**: `cost-to-cost` ki jagah **target par SL** (ya half-book).
3. Naked option buy ho to **30-point first target** default rakho (`--first-target points`).
4. **Morning window** (09:15–10:30) ko default filter banao — trades kam, win% zyada.
5. **Level tolerance 15 pts** theek hai (70 % buckets block karta hai, video ka rule enforce).
6. **Asli validation** ke liye real OI history chahiye — sampler roz chalne do; 2–3 mahine
   baad `python backtest_oi.py --source history` real numbers dega.

---

## 6. Reproduce

```bash
cd loca
python backtest_oi.py --source price --days 25                     # baseline (video rules)
python backtest_oi.py --source price --days 25 --sweep             # 24 variants
python backtest_oi.py --source price --days 25 --first-target points --trail-mode target
python backtest_oi.py --source price --days 25 --morning-only
python backtest_oi.py --source engine --days 25                    # full engine (synthetic)
python backtest_oi.py --source history --days 30                   # jo OI khud record hua
python -m unittest -v test_loca test_oi_structure                  # 46 tests
```

Files: `backtest_report.md`, `backtest_sweep.md`, `backtest_trades_price.csv`,
`backtest_trades_engine.csv` (per trade: date, time, direction, level, entry, SL, exit,
reason, points, R).

---

## 7. Bottom line (seedhi baat)

- **Code sahi hai**: rules, confirmation counts, gates, SL/targets, trailing, exits — sab
  unit tests + backtest me consistent. Re-check me 5 bugs fix hue.
- **Chart-half akela paisa nahi banata** (real 23 din: −665 se +181 depending on settings;
  best bhi costs ke baad ~zero).
- **OI confirmation hi asli filter hai** — synthetic test me yahi difference dikha
  (independent OI = 0 trades; coupled = +1.3 R).
- **Isliye abhi koi profit claim nahi**: real historical OI ke bina verify nahi ho sakta.
  Aage: sampler roz chalao (ya paid OI history lo), phir `--source history` se sach pata chalega.
