"""Breakout rider for the stocks-race-24h 1-minute xStocks replay.

Strategy (tuned on the published dev window; see the numbers in the run log):
a multi-hour Donchian breakout rider. It buys when a symbol closes above its
240-bar high with a positive 60-bar return, a non-negative 15-bar return and a
non-negative 240-bar return; it scales in up to four tranches (an initial buy,
a confirmation or pullback add, then pullback adds toward the breakout level);
it exits in five partial take-profit stages (120/200/280/380/550 bps above the
average cost) or in full on a stop-loss (-150 bps), a 150 bps trailing stop,
a breakdown below the 120-bar low, or after 360 bars. A fresh entry within
240 bars of a full exit is half size. New buys are blocked while equity is
more than 4% below its peak.

Only the standard library is used, plus the kit's Python shim vendored under
vendor/. No network, no wall clock, no files, no unseeded randomness: the bot
is a pure function of the bars it is sent, so two runs on the same data give
the same orders.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- tuned parameters (quote units are micro-USDC; 1 USDC = 1,000,000) ---
DONCH = 240            # breakout lookback, bars
BD_LOW = 120           # breakdown lookback, bars
RET60_MIN = 40         # min 60-bar return for entry, bps
RET240_MIN = 0         # min 240-bar return for entry, bps
ADD_GAP = 20           # min bars between entry and a scale-in
ADD_BAND = 60          # pullback band around the breakout level, bps
CONF_BPS = 60          # confirmation-add trigger above average cost, bps
T1A = 175_000_000      # first tranche, quote units ($175)
T1B = 125_000_000      # second tranche
T2 = 125_000_000       # third tranche
T3 = 75_000_000        # fourth tranche
TP = (120, 200, 280, 380, 550)   # partial take-profit ladder, bps
SL_BPS = 150           # stop-loss, bps below average cost
TRAIL_BPS = 150        # trailing stop from the peak since entry, bps
TRAIL_MIN_PROFIT = 50  # trailing stop only arms above this profit, bps
COOLDOWN = 10          # bars to wait after a full exit before re-entering
MAX_HOLD = 360         # bars; then the position is sold in full
DD_BLOCK = 0.04        # block new buys while equity is this far below its peak
CASH_BUFFER = 100_000_000   # keep $100 cash unspent when sizing buys
MIN_ENTRY = 50_000_000      # smallest first-tranche notional ($50)
MAX_SLIPPAGE_BPS = 300
REENTRY_HALF_WINDOW = 240   # bars after an exit during which entries are half size

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")


class Rider:
    """Per-symbol state for the breakout rider."""

    def __init__(self):
        self.hist = {s: [] for s in SYMBOLS}
        self.st = {
            s: {
                "tranches": 0,
                "entry_bar": -1,
                "peak": None,
                "tp_stage": 0,
                "cool_until": -1,
                "break_level": None,
                "exit_bar": -10**9,
            }
            for s in SYMBOLS
        }
        self.equity_peak = 1_000_000_000

    def on_batch(self, state, batch):
        k = state.seq
        # Observe this batch's closes (a symbol with no bar keeps its latest
        # close, so a gap reads as a flat bar, exactly as the replay marks it).
        for s in SYMBOLS:
            c = state.close(s)
            if c is not None:
                self.hist[s].append(math.log(c))
        if state.warming_up:
            return []
        eq = state.equity
        if eq > self.equity_peak:
            self.equity_peak = eq
        dd_block = (self.equity_peak - eq) / self.equity_peak > DD_BLOCK
        orders = []
        spent = 0  # buys accepted so far in this reply, quote units
        cash0 = state.cash
        for s in SYMBOLS:
            h = self.hist[s]
            if len(h) < DONCH + 5:
                continue
            c = state.close(s)
            if c is None:
                continue
            lc = math.log(c)
            st = self.st[s]
            pos = state.positions.get(s)
            hi = max(h[-DONCH - 1:-1])
            lo = min(h[-BD_LOW:]) if len(h) >= BD_LOW else min(h)
            ret15 = (lc - h[-16]) * 10000 if len(h) >= 16 else 0.0
            ret60 = (lc - h[-61]) * 10000 if len(h) >= 61 else 0.0
            ret240 = (lc - h[-241]) * 10000 if len(h) >= 241 else 0.0
            if pos is None:
                if k < st["cool_until"] or dd_block:
                    continue
                if lc > hi and ret60 >= RET60_MIN and ret15 >= 0 and ret240 >= RET240_MIN:
                    size = T1A
                    if k - st["exit_bar"] < REENTRY_HALF_WINDOW:
                        size //= 2
                    notional = min(size, cash0 - CASH_BUFFER)
                    if notional < MIN_ENTRY:
                        continue
                    if notional > state.weight_room(s):
                        continue
                    if spent + notional > cash0:
                        continue
                    spent += notional
                    orders.append(
                        {
                            "side": "buy",
                            "symbol": s,
                            "notional_quote_units": notional,
                            "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        }
                    )
                    st["tranches"] = 1
                    st["entry_bar"] = k
                    st["peak"] = lc
                    st["tp_stage"] = 0
                    st["break_level"] = hi
            else:
                qty = pos.qty
                cost = pos.cost
                avg_price = cost * 10**9 // qty
                ret_bps = (c - avg_price) * 10000 // avg_price
                if lc > (st["peak"] if st["peak"] is not None else lc):
                    st["peak"] = lc
                trail_bps = (st["peak"] - lc) * 10000
                # Scale in: a pullback toward the breakout level, or a
                # confirmation push above the average cost, while the 4h
                # trend is still up.
                sizes = (T1B, T2, T3)
                pullback_add = (
                    ret240 > 0
                    and st["break_level"] is not None
                    and lc <= st["break_level"] + ADD_BAND / 10000.0
                    and lc >= st["break_level"] - ADD_BAND / 10000.0
                )
                confirm_add = (
                    ret_bps >= CONF_BPS and st["tranches"] == 1 and ret240 > 0
                )
                if (
                    st["tranches"] < 4
                    and k - st["entry_bar"] >= ADD_GAP
                    and (pullback_add or confirm_add)
                ):
                    size = sizes[st["tranches"] - 1]
                    if cash0 > size + 50_000_000:
                        notional = min(size, cash0 - CASH_BUFFER)
                        if (
                            notional > 0
                            and notional <= state.weight_room(s)
                            and spent + notional <= cash0
                        ):
                            spent += notional
                            orders.append(
                                {
                                    "side": "buy",
                                    "symbol": s,
                                    "notional_quote_units": notional,
                                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                                }
                            )
                            st["tranches"] += 1
                # Exits: the take-profit ladder, then the full exits.
                sell_qty = 0
                sell_all = False
                if ret_bps >= TP[4]:
                    sell_all = True
                elif ret_bps >= TP[3] and st["tp_stage"] < 4:
                    sell_qty = qty // 2
                    st["tp_stage"] = 4
                elif ret_bps >= TP[2] and st["tp_stage"] < 3:
                    sell_qty = qty // 3
                    st["tp_stage"] = 3
                elif ret_bps >= TP[1] and st["tp_stage"] < 2:
                    sell_qty = qty // 4
                    st["tp_stage"] = 2
                elif ret_bps >= TP[0] and st["tp_stage"] < 1:
                    sell_qty = qty // 5
                    st["tp_stage"] = 1
                elif ret_bps <= -SL_BPS:
                    sell_all = True
                elif trail_bps >= TRAIL_BPS and ret_bps > TRAIL_MIN_PROFIT:
                    sell_all = True
                elif lc < lo:
                    sell_all = True
                elif k - st["entry_bar"] >= MAX_HOLD:
                    sell_all = True
                if sell_all:
                    orders.append(
                        {
                            "side": "sell",
                            "symbol": s,
                            "qty": qty,
                            "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        }
                    )
                    st["tranches"] = 0
                    st["exit_bar"] = k
                    st["cool_until"] = k + COOLDOWN
                elif sell_qty > 0:
                    orders.append(
                        {
                            "side": "sell",
                            "symbol": s,
                            "qty": sell_qty,
                            "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        }
                    )
        return orders


RIDER = Rider()


def on_batch(state, batch):
    return RIDER.on_batch(state, batch)


makefun_bars.run(on_batch)
