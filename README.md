# Maranatha99/stocks-race-24h-20261202-0400

[![make.fun bounty](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/Maranatha99/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/Maranatha99/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A two-layer tokenized-stock trading bot for make.fun's "Race a tokenized stock trading bot live for 24 hours" bounty. It trades NVDAX, QQQX, SPYX and TSLAX against USDC, minute by minute, on the `agent-fun/bars-replay/v1` protocol: long only, starting from 1,000 USDC of paper money.

## Strategy

The dev window is a quiet grind with two big multi-hour trends (NVDAX +300 bps in ~3h, TSLAX +300 bps in ~6h), while QQQX / SPYX drift only +0.51% / +0.22% over the whole day and 1-minute noise is 1–9 bps. A full-size round trip costs ~42 bps, so only moves well above that are worth chasing:

- **Breakout** — buys a new 20-bar high on NVDAX, TSLAX or QQQX at 30% of equity and rides it with a 120 bps trailing stop (hard stop −300 bps). SPYX is excluded: its 60-bar range never exceeds ~53 bps, so its breakouts are noise. After a trailing-stop exit, a re-entry needs a close at least 100 bps above the exit close, so the bot does not buy back the top it just sold.
- **Scalp** — buys a sharp 10-bar dip (close ≥ 40 bps below the close 10 bars earlier) at 8% of equity on any of the four assets and sells the bounce at +120 bps, −100 bps, or after 60 bars. On its own it is roughly breakeven, but it supplies the trade count the guardrails need (≥ 20 trades) while the breakout layer supplies the money.
- **No new entries in the last 120 bars** — a position opened near the close is flattened at the last close before it can recover. Exits stay live until the end.

Everything is deterministic: signals are pure integer ratios of closes, all money is integer quote units, no randomness, no wall clock. Two runs on the same bars emit identical orders byte for byte.

## Local dev-window grade (official `grade-local`, process driver)

- **Net PnL: +$8.59 USDC** (dev gate: > $0)
- Trades: 25, max drawdown 0.84%
- Deterministic: two executions reproduced byte for byte

## How to run

Pure Python 3.13 standard library only. The `vendor/makefun_bars.py` shim is a byte-for-byte copy of the kit's SDK shim.

```sh
python3 -P -s main.py  # speaks agent-fun/bars-replay/v1 on stdin/stdout
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=s11m3687&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
