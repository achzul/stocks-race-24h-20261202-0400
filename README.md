![Rank](https://make.fun/rank.svg)
![Reward](https://make.fun/reward.svg)
![make.fun bounty](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)

# Stocks Race Bot — stocks-race-24h-20261202-0400

A trading bot that trades four tokenized US stocks and ETFs on Solana (NVDAX, QQQX, SPYX, TSLAX — the xStocks of NVDA, QQQ, SPY and TSLA) minute by minute on real on-chain prices, starting with $1,000 of paper money. Built for the [make.fun bounty](https://make.fun/bounty/stocks-race-24h-20261202-0400) ($100, 50 places paid, 1st place $20).

Simulation only: no real money is traded. The bot must make a net profit on the published 24-hour dev window to qualify for the live 24-hour race that starts 15 minutes after the deadline (Thursday 3 Dec 2026, 11:00 WIB).

## Strategy

Long-only multi-hour breakout rider on 1-minute bars: buy when a symbol closes above its 240-bar high with a positive 60-bar return (≥40 bps), non-negative 15-bar and 240-bar returns; scale in up to four tranches (initial $175, then confirmation/pullback adds of $125 + $125 + $75, max $500 per asset). Exit in five partial take-profit stages (+180/+300/+420/+550/+750 bps above average cost, selling 1/5, 1/4, 1/3, 1/2, then the rest) or in full on a stop-loss (−150 bps), a 100 bps trailing stop, a breakdown below the 120-bar low, or after 360 bars. New buys are blocked while equity is more than 4% below its peak.

## Dev window result (local replay, official fill rules)

- Net PnL: **+$21.28** (dev gate: above $0)
- Trades: **24** (race guardrail: at least 20)
- Max drawdown: **0.67%** (race guardrail: at most 25%)
- PnL by asset: NVDAX +$15.34, QQQX +$0.39, SPYX $0.00, TSLAX +$5.55
