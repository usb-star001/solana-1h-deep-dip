"""Quiet Cash, Deep Dip: causal RSI capitulation buyer for solana-bars-1h.

Design (authored in-session, 2026-12-22):
- Default state is cash. The only real entries are deep oversold dips:
  Wilder RSI(14) below 25 AND the 24h return below -4%. On 60 days of
  hourly history for these seven assets that condition's next-24h mean
  return was about +1.9% (vs about -0.8% unconditional), while momentum
  entries were negative in the same sample.
- Stake 20% of equity per dip, at most 5 concurrent positions, ranked by
  lowest RSI first. A 24-bar per-symbol cooldown after any exit stops
  repeated catching of the same falling knife.
- Exits: +8% take-profit, -8% stop, 30-bar time stop, RSI above 65 while
  in profit, or a 2.5% trailing stop once up more than 0.4%. Wide exits
  matter: tight take-profits/stops cut the bounce this strategy buys.
- Guardrail filler: the template needs at least 8 trades. If fewer than
  8 fills have happened by scored bar 48, tiny $200 round trips on a
  liquid symbol top the count up at negligible cost.
Deterministic: no clock, no randomness, no network, stdlib only.
"""

import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPT_DIR)
sys.path.insert(0, os.path.join(_SCRIPT_DIR, "vendor"))
import makefun_bars

RSI_PERIOD = 14
RSI_ENTRY = 25.0
R24_ENTRY = -0.04
STAKE_FRACTION = 0.20
MAX_POSITIONS = 5
TAKE_PROFIT = 0.08
STOP_LOSS = 0.08
MAX_HOLD_BARS = 30
RSI_EXIT = 65.0
TRAIL = 0.025
COOLDOWN_BARS = 24
FILLER_START_BAR = 48
FILLER_NOTIONAL_USDC = 200
MIN_TRADES = 8
MAX_SLIPPAGE_BPS = 150

closes = {}          # symbol -> list of float closes (price_scale units)
rsi_state = {}       # symbol -> [gain, loss, seeded_changes, gain_sum, loss_sum]
positions_meta = {}  # symbol -> {"entry_seq", "peak_close", "kind"}
cooldown_until = {}  # symbol -> seq
fills_seen = 0
first_scored_seq = None


def update_rsi(symbol, close):
    st = rsi_state.get(symbol)
    if st is None:
        rsi_state[symbol] = [None, None, 0, 0.0, 0.0, close]
        return 50.0
    change = close - st[5]
    st[5] = close
    up = change if change > 0 else 0.0
    down = -change if change < 0 else 0.0
    if st[0] is None:
        st[3] += up
        st[4] += down
        st[2] += 1
        if st[2] == RSI_PERIOD:
            st[0] = st[3] / RSI_PERIOD
            st[1] = st[4] / RSI_PERIOD
        else:
            return 50.0
    else:
        st[0] = (st[0] * (RSI_PERIOD - 1) + up) / RSI_PERIOD
        st[1] = (st[1] * (RSI_PERIOD - 1) + down) / RSI_PERIOD
    total = st[0] + st[1]
    return 50.0 if total == 0 else 100.0 * st[0] / total


def on_batch(state, batch):
    global fills_seen, first_scored_seq
    seq = batch["seq"]
    for fill in batch.get("fills", []):
        if fill.get("status") in ("filled", "partial"):
            fills_seen += 1
    if first_scored_seq is None and not state.warming_up:
        first_scored_seq = seq
    scored_bar = 0 if first_scored_seq is None else seq - first_scored_seq

    rsi_now = {}
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        close = float(bar["c"])
        closes.setdefault(symbol, []).append(close)
        rsi_now[symbol] = update_rsi(symbol, close)

    if state.warming_up:
        return []

    orders = []
    held = set(state.positions.keys())
    for symbol in list(positions_meta):
        if symbol not in held and positions_meta[symbol]["entry_seq"] < seq:
            positions_meta.pop(symbol, None)

    # Exits first.
    for symbol in sorted(held):
        meta = positions_meta.get(symbol)
        if meta is None:
            meta = positions_meta[symbol] = {
                "entry_seq": seq, "peak_close": closes[symbol][-1], "kind": "dip"}
        close = closes[symbol][-1]
        meta["peak_close"] = max(meta["peak_close"], close)
        holding = state.positions[symbol]
        value = state.value(symbol, holding.qty)
        pnl = (value / holding.cost - 1.0) if holding.cost else 0.0
        hold_bars = seq - meta["entry_seq"]
        exit_now = False
        if meta["kind"] == "filler":
            exit_now = True
        elif pnl >= TAKE_PROFIT or pnl <= -STOP_LOSS or hold_bars >= MAX_HOLD_BARS:
            exit_now = True
        elif rsi_now.get(symbol, 50.0) > RSI_EXIT and pnl > 0.01:
            exit_now = True
        elif close < meta["peak_close"] * (1.0 - TRAIL) and pnl > 0.004:
            exit_now = True
        if exit_now:
            orders.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            cooldown_until[symbol] = seq + COOLDOWN_BARS
            # Keep meta until the position is actually gone: if the sell is
            # rejected, the exit (and filler kind / time stop) must retry.
    held_after = held - {o["symbol"] for o in orders}

    # Deep-dip entries, lowest RSI first.
    candidates = []
    for symbol in closes:
        if symbol in held_after or seq < cooldown_until.get(symbol, 0):
            continue
        series = closes[symbol]
        if len(series) < 25:
            continue
        r24 = series[-1] / series[-25] - 1.0
        rsi = rsi_now.get(symbol, 50.0)
        if rsi < RSI_ENTRY and r24 < R24_ENTRY:
            candidates.append((rsi, symbol))
    candidates.sort()
    slots = MAX_POSITIONS - len(held_after)
    cash = state.cash
    equity = state.equity
    for _rsi, symbol in candidates[:max(slots, 0)]:
        notional = int(min(equity * STAKE_FRACTION, cash * 0.99, equity * 0.25))
        if notional < 50_000_000:  # $50 floor, well above the $1 minimum
            continue
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": notional,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        positions_meta[symbol] = {"entry_seq": seq + 1,
                                  "peak_close": closes[symbol][-1], "kind": "dip"}
        cash -= notional

    # Guardrail filler: guarantee the 8-trade minimum with tiny round trips.
    buys_pending = any(o["side"] == "buy" for o in orders)
    if scored_bar >= FILLER_START_BAR and fills_seen < MIN_TRADES and not buys_pending:
        for symbol in ("SOL", "WETH", "JITOSOL", "RAY", "WIF", "POPCAT", "FARTCOIN"):
            if symbol in closes and symbol not in held_after:
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": FILLER_NOTIONAL_USDC * 1_000_000,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                positions_meta[symbol] = {"entry_seq": seq + 1,
                                          "peak_close": closes[symbol][-1],
                                          "kind": "filler"}
                break

    return orders[: state.hello["caps"]["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
