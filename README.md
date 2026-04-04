# DRW March Madness Trading Dashboard (2026)

A trading dashboard and order execution tool built for DRW's 2026 March Madness 
futures simulation. DRW's Market Madness is a leaderboard-style futures market where contracts on each of the 68 NCAA tournament teams settle between 0 (first round exit) and 64 (champion). See event details [here.](https://www.drw.com/market-madness?utm_campaign=&utm_content=8a05e404-c103-4a0b-aef6-cf56e7999f86&utm_source=hootsuite&utm_medium=linkedin&utm_term=drw)

## Overview

Built a real-time trading dashboard for DRW’s Market Madness futures simulation that identifies mispriced contracts using model-derived probabilities and executes trades based on expected value.

The system integrates a machine learning probability model with live market data to generate trading signals and size positions using a Kelly-based framework.

---

## How it works

### Probability model

Team advancement probabilities come from HAL, a machine-learning bracket 
predictor. I manually exported per-round probabilities for all 68 teams into 
`hal_probabilities.csv`. The notebook `March_Madness_Model_2026.ipynb` converts 
these from advancement rates into exit probabilities per round, then computes 
an expected value (EV) for each team's contract based on the tournament's 
settlement schedule. EVs are exported to `ev_output.csv` and treated as static 
fair values. These values do not update as the tournament progresses. A natural 
extension would be re-running the model after each round with updated survival 
probabilities.

### EV calculation

Each team's EV is a weighted sum of their probability of exiting in each round 
multiplied by that round's settlement value:


| Round         | Settlement | Weight      |
| ------------- | ---------- | ----------- |
| R64 loss      | 0          | P(exit R64) |
| R32 loss      | 2          | P(exit R32) |
| Sweet 16 loss | 4          | P(exit S16) |
| Elite 8 loss  | 8          | P(exit E8)  |
| Final 4 loss  | 16         | P(exit F4)  |
| Runner up     | 32         | P(exit F2)  |
| Champion      | 64         | P(champion) |


### Signal generation

The dashboard compares each team's EV against live bid/ask prices from the 
DRW API:

- **LONG edge** = EV - ask
- **SHORT edge** = bid - EV

Trades are triggered when edge > 0.5. If both directions qualify, 
the larger edge wins.

### Position sizing

Uses a fractional Kelly framework:

- Position size scales with edge relative to fair value
- Default: quarter Kelly (k = 0.25)

```math
f = \frac{|\text{edge}|}{EV}
```

```math
\text{contracts} = \text{round}(f \times \text{kelly\_factor} \times 100), \quad \text{capped at } 100

```

  
Default kelly_factor is 0.25, adjustable in the UI.

### Live prices

`fetch_prices.py` polls the DRW order books endpoint every 60 seconds, 
maps API team symbols to model names, and writes `live_prices.json`. 
The Flask app reads this file on each request.

---

## Tech stack

- **Python** — core language
- **Flask** — web dashboard and trade execution endpoints
- **aiohttp** — async HTTP calls to the DRW API
- **pandas** — data loading and EV lookups
- **python-dotenv** — credential management

---

## Project structure


| File              | Role                                                               |
| ----------------- | ------------------------------------------------------------------ |
| `config.py`       | Environment variables, file paths, API↔model name mappings         |
| `api.py`          | DRW API helpers: order books, place orders, positions, open orders |
| `app.py`          | Flask routes, signal computation, dashboard logic                  |
| `fetch_prices.py` | Standalone price polling loop                                      |


Also includes `templates/index.html` (dashboard UI), `trading_client.py` 
(DRW-provided websocket client), and the modeling notebook.

---

## Trading Approach

The strategy exploits pricing inefficiencies driven by public bias toward well-known teams.

- SHORT: overpriced favorites  
- LONG: undervalued mid-tier teams with realistic upside

Signals are ranked by edge and filtered by position limits.

---

## Screenshots

### Signals

![test](images/signals.png)

### Portfolio

![test](images/positions.png)