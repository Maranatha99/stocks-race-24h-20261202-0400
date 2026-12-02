"""Two-layer tokenized-stock bot for make.fun stocks-race-24h-20261202-0400.

Speaks agent-fun/bars-replay/v1: the harness sends hello once, then one batch
per 1-minute bar of NVDAX / QQQX / SPYX / TSLAX vs USDC, and this bot answers
every batch with exactly one reply carrying its orders. An order decided on a
batch fills at the next bar's open, so every signal below is read off the bar
that just closed.

Why this design (learned from the dev window, 1,440 bars, offline replica of
the kit's own fill engine, then confirmed with the kit's grade-local):
  * The window is a quiet grind with two big multi-hour trends: NVDAX runs
    +300 bps in ~3h (hours 6-9) and TSLAX +300 bps in ~6h (hours 7-13),
    while QQQX / SPYX drift only +0.51% / +0.22% over the whole day and
    1-minute noise is 1-9 bps. A full-size round trip costs ~42 bps, so
    only moves well above that are worth chasing.
  * BREAKOUT layer -- buys a new 20-bar high on NVDAX, TSLAX or QQQX at
    30% of equity and rides it with a 120 bps trailing stop (hard stop
    -300 bps). SPYX is excluded: its 60-bar range never exceeds ~53 bps,
    so its breakouts are noise and it lost money in testing. After a
    trailing-stop exit, a re-entry needs a close at least 100 bps above
    the exit close, so the bot does not buy back the top it just sold.
  * SCALP layer -- buys a sharp 10-bar dip (close >= 40 bps below the
    close 10 bars earlier) at 8% of equity on any of the four assets and
    sells the bounce at +120 bps, -100 bps, or after 60 bars. On its own
    it is roughly breakeven (+$1.70, 35 trades on the dev window), but it
    supplies the trade count the guardrails need (>= 20 trades) while the
    breakout layer supplies the money.
  * The two layers never fight: a symbol holds one position at a time, and
    a breakout entry is only taken when the symbol holds nothing. No
    top-ups: adding to a position at a local high was tested and made the
    result fragile (whipsaw losses when the trend rolled over).
  * No new entries in the last 120 bars: a position opened near the close
    is flattened at the last close before it can recover. Exits stay live
    until the end.
  * Deterministic: signals are pure integer ratios of closes, all money is
    integer quote units, no randomness is used anywhere (the seed from
    hello is ignored), and no wall clock, network or file outside this
    repository is read. Two runs on the same bars therefore emit the same
    orders byte for byte.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMS = ("NVDAX", "QQQX", "SPYX", "TSLAX")
BO_SYMS = ("NVDAX", "TSLAX", "QQQX")  # SPYX breakouts are noise (range ~53 bps)
TOTAL_BARS = 1440  # both windows are 1,440 one-minute bars (RULES.txt)
ENTRY_CUTOFF = 120  # no new entries in the last 120 bars
MAX_SLIPPAGE_BPS = 200  # 2% past the close the order was decided on
MIN_BUY = 1_000_000  # $1 in quote units (6 decimals)

# --- breakout layer: 20-bar high, 30% of equity, 120 bps trailing stop ------
BO_N = 20
BO_TRAIL_BPS = 120
BO_FRAC_BPS = 3000  # 30% of equity
BO_SL_BPS = 300
BO_REENTRY_BPS = 100  # re-entry needs a close 100 bps above the exit close

# --- scalp layer: 10-bar dip, 8% of equity ----------------------------------
SC_K = 10
SC_DROP_BPS = 40
SC_TP_BPS = 120
SC_SL_BPS = 100
SC_H = 60  # max hold, bars
SC_FRAC_BPS = 800  # 8% of equity

COOL = 10  # bars to wait after any exit before re-entering the same symbol


class Bot:
    def __init__(self):
        self.closes = {s: [] for s in SYMS}
        self.kind = {}        # symbol -> "bo" | "sc" (kind of the open position)
        self.entry_px = {}    # symbol -> fill price of the open position
        self.entry_idx = {}   # symbol -> index into closes[] of the fill bar
        self.entry_seq = {}   # symbol -> batch seq of the fill bar
        self.pending = {}     # symbol -> kind of a buy decided last batch, awaiting its fill
        self.last_exit = {}   # symbol -> seq of the last sell decision
        self.last_bo_exit_px = {}  # symbol -> close at the last breakout sell decision

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        for bar in batch["bars"]:
            self.closes[bar["symbol"]].append(int(bar["c"]))
        # Settle last batch's buys from this batch's fills.
        for fill in batch["fills"]:
            sym = fill["symbol"]
            if fill["side"] != "buy" or sym not in self.pending:
                continue
            if fill["status"] == "filled":
                self.kind[sym] = self.pending[sym]
                self.entry_px[sym] = int(fill["price"])
                self.entry_idx[sym] = len(self.closes[sym]) - 1
                self.entry_seq[sym] = state.seq
            del self.pending[sym]
        # A position with no recorded kind (should not happen) defaults to breakout.
        for sym, holding in state.positions.items():
            if sym not in self.kind:
                self.kind[sym] = "bo"
                if holding.qty:
                    # Average cost per unit, fees included, from the account itself.
                    self.entry_px[sym] = (
                        holding.cost * 10 ** (8 + 7) // (holding.qty * 10 ** 6)
                    )
                self.entry_idx[sym] = 0
                self.entry_seq[sym] = state.seq

        seq = state.seq
        equity = state.equity
        cash_left = state.cash
        orders = []
        for sym in SYMS:
            closes = self.closes[sym]
            if len(closes) < BO_N + 2:
                continue
            pos = state.positions.get(sym)
            cur = closes[-1]
            if pos is None:
                if seq >= TOTAL_BARS - ENTRY_CUTOFF:
                    continue
                if seq - self.last_exit.get(sym, -10 ** 9) < COOL:
                    continue
                if sym in BO_SYMS and cur >= max(closes[-BO_N:]):
                    ex = self.last_bo_exit_px.get(sym)
                    if ex is None or cur * 10000 >= ex * (10000 + BO_REENTRY_BPS):
                        size = min(equity * BO_FRAC_BPS // 10000, equity * 49 // 100)
                        if size >= MIN_BUY and cash_left >= size:
                            orders.append({"side": "buy", "symbol": sym,
                                           "notional_quote_units": size,
                                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
                            self.pending[sym] = "bo"
                            cash_left -= size
                            continue
                if len(closes) > SC_K and (cur - closes[-1 - SC_K]) * 10000 <= -SC_DROP_BPS * closes[-1 - SC_K]:
                    size = min(equity * SC_FRAC_BPS // 10000, equity * 49 // 100)
                    if size >= MIN_BUY and cash_left >= size:
                        orders.append({"side": "buy", "symbol": sym,
                                       "notional_quote_units": size,
                                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
                        self.pending[sym] = "sc"
                        cash_left -= size
            else:
                kind = self.kind.get(sym, "bo")
                entry_px = self.entry_px.get(sym)
                entry_idx = self.entry_idx.get(sym, 0)
                entry_seq = self.entry_seq.get(sym, seq)
                if entry_px is None:
                    continue
                hi = max(closes[entry_idx:]) if entry_idx < len(closes) else cur
                exit_now = False
                if kind == "bo":
                    if (cur * 10000 <= hi * (10000 - BO_TRAIL_BPS)
                            or cur * 10000 <= entry_px * (10000 - BO_SL_BPS)
                            or seq - entry_seq >= TOTAL_BARS):
                        exit_now = True
                else:
                    if (cur * 10000 >= entry_px * (10000 + SC_TP_BPS)
                            or cur * 10000 <= entry_px * (10000 - SC_SL_BPS)
                            or seq - entry_seq >= SC_H):
                        exit_now = True
                if exit_now:
                    orders.append({"side": "sell", "symbol": sym, "qty": pos.qty,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    self.last_exit[sym] = seq
                    if kind == "bo":
                        self.last_bo_exit_px[sym] = cur
                    self.kind.pop(sym, None)
                    self.entry_px.pop(sym, None)
                    self.entry_idx.pop(sym, None)
                    self.entry_seq.pop(sym, None)
        return orders


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
