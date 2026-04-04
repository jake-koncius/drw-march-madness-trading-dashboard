# DRW March Madness Trading Bot

A trading dashboard and order execution tool built for DRW's 2026 March Madness 
futures simulation — a leaderboard-style market where contracts on each of the 
68 NCAA tournament teams settle between 0 (first round exit) and 64 (champion).

---

## How it works

### Probability model

Team advancement probabilities come from HAL, a machine-learning bracket 
predictor. I manually exported per-round probabilities for all 68 teams into 
`hal_probabilities.csv`. The notebook `March_Madness_Model_2026.ipynb` converts 
these from advancement rates into exit probabilities per round, then computes 
an expected value (EV) for each team's contract based on the tournament's 
settlement schedule. EVs are exported to `ev_output.csv` and treated as static 
fair values — they don't update as the tournament progresses.

### EV calculation

Each team's EV is a weighted sum of their probability of exiting in each round 
multiplied by that round's settlement value:

```math
EV = \sum_{r} P(\text{exit in round } r) \times \text{settlement}(r)
```

### Signal generation

The dashboard compares each team's EV against live bid/ask prices from the 
DRW API:

- **LONG edge** = EV − ask (contract is underpriced)
- **SHORT edge** = bid − EV (contract is overpriced)

A signal is generated when edge exceeds 0.5. If both directions qualify, 
the larger edge wins.

### Position sizing

Uses quarter Kelly to size positions:

```math
f = \frac{|\text{edge}|}{EV}
```
```math
\text{contracts} = \text{round}(f \times \text{kelly\_factor} \times 100), \quad \text{capped at } 100

```
<br>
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

| File | Role |
|------|------|
| `config.py` | Environment variables, file paths, API↔model name mappings |
| `api.py` | DRW API helpers: order books, place orders, positions, open orders |
| `app.py` | Flask routes, signal computation, dashboard logic |
| `fetch_prices.py` | Standalone price polling loop |

Also includes `templates/index.html` (dashboard UI), `trading_client.py` 
(DRW-provided websocket client), and the modeling notebook.

---

## Setup

1. Clone the repo and `cd` into it
2. Install dependencies: `pip install -r requirements.txt`
3. Copy credentials: `cp .env.example .env` and fill in `TOKEN`, `GAME_ID`, 
   `BASE_URL`
4. Run in two terminals:
```bash
   # Terminal 1 — price feed
   python3 fetch_prices.py
   
   # Terminal 2 — dashboard
   python3 app.py
```
5. Open `http://127.0.0.1:5000`

Make sure `ev_output.csv` is present — generate it by running 
`March_Madness_Model_2026.ipynb`.

---

## Trading strategy

The core thesis was that tournament markets systematically overprice favorites 
because casual participants pile into big-name teams. The model identified 
SHORT opportunities on overpriced favorites and LONG opportunities on 
undervalued mid-tier teams with realistic deep-run potential.

Position sizing uses quarter Kelly — conservative enough to account for model 
uncertainty while still scaling meaningfully with edge size.

---

## Screenshots

*Coming soon*
