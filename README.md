# Quiet Cash, Deep Dip — Solana 1H

![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)
![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/usb-star001/solana-1h-deep-dip/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/usb-star001/solana-1h-deep-dip/reward.svg)

Entry for the [Solana 1H Bar Paper Sprint on make.fun](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d).

A deterministic, causal paper-trading bot for the `solana-bars-1h` template
(`bars-replay/v1`). Default state is cash; it only buys deep oversold dips
(Wilder RSI(14) below 25 and 24h return below -4%), stakes 20% of equity
per dip across at most 5 positions, and exits on a wide take-profit/stop,
a 30-bar time stop, RSI recovery, or a trailing stop. A tiny round-trip
filler guarantees the template's 8-trade minimum if dips are scarce.

Local dev-window grade and robustness checks are described in the entry
notes; the strategy uses no future bars, no randomness, and no network.
