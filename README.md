# DRW March Madness Trading Bot

This project is a **Flask dashboard and trading helper** for the DRW March Madness trading simulator. It combines **HAL-derived team probabilities** (exported from the modeling notebook) with **live bid/ask prices** from the DRW API to compute **LONG** and **SHORT** signals, size suggested positions with a **Kelly-style** rule, and **place limit orders** while exposing **positions** and **open orders** via JSON endpoints—all driven by your game credentials in `.env`.

---

## How it works

### HAL ML probability model

Team-level survival and championship probabilities come from **HAL** (machine-learning forecasts), provided as `hal probabilities.csv`. The notebook `March_Madness_Model_2026.ipynb` loads those probabilities, aligns them with the tournament **bracket and rounds**, and builds per-team probabilities for each exit stage. That feeds the **expected value (EV)** pipeline. The running web app does **not** train the model; it reads precomputed fair values from **`ev_output.csv`** (produced when you export from the notebook).

### EV calculation formula

For each team, **EV** is the **expected payout** of the tournament contract under the probability model: a **weighted sum** of the probability of reaching each payout stage multiplied by the **incremental settlement value** for that stage (see the `SETTLEMENT` schedule and EV aggregation in `March_Madness_Model_2026.ipynb`). The result is a single **EV** per team in `ev_output.csv`, which the dashboard uses as fair value when comparing to market prices.

### Kelly criterion sizing

The dashboard uses a **practical Kelly-inspired scaler** on the active edge (default Kelly factor **0.25**, adjustable in the UI):

- Let \(f = |{\text{edge}}| / \text{EV}\) (with a guard when EV is zero).
- **Suggested contracts** = `round(f * kelly_factor * 100)`, then clamped to **`[0, 100]`**.

So larger edges relative to EV produce larger suggested sizes, scaled by the Kelly factor, with a hard cap at 100 contracts.

### Live price feed from the DRW API

The script **`fetch_prices.py`** polls the DRW **order books** endpoint, derives **best bid**, **best ask**, **mid**, and sizes, maps API **display symbols** to dashboard team names (see `config.py`), and writes **`live_prices.json`**. The Flask app reads that file on each request so the signal grid stays aligned with the simulator without blocking the UI on every refresh.

---

## Tech stack

- **Python** — runtime and notebooks  
- **Flask** — web UI and JSON routes (`/trade`, `/positions`, `/orders`)  
- **aiohttp** — async HTTP to the DRW REST API (order books, orders, portfolio helpers)  
- **pandas** — loading `ev_output.csv` and EV lookups  
- **numpy** — used in the **March Madness model notebook** and listed in `requirements.txt` as part of the scientific stack  

---

## Project structure (main modules)

| File | Role |
|------|------|
| **`config.py`** | **Environment variables** (`TOKEN`, `GAME_ID`, `BASE_URL`), **paths** (`ev_output.csv`, `live_prices.json`), and **dashboard ↔ API name maps** for team symbols. |
| **`api.py`** | **DRW HTTP helpers**: order books, live price snapshots, **place limit orders**, **portfolio summary**, **open orders**; async helpers and `run_async` for Flask. |
| **`app.py`** | **Flask routes** and **dashboard logic**: load EV and live prices, compute signals and suggested contracts, serve `/` and JSON endpoints. |
| **`fetch_prices.py`** | **Standalone** loop that refreshes **`live_prices.json`** from the API (run alongside the web app). |

Supporting pieces include `templates/` (HTML UI), `trading_client.py` (simulator client), `ev_output.csv` (model output), and notebooks for research and HAL/EV generation.

---

## Setup

1. **Clone** this repository and `cd` into the project directory.

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Configure credentials**

   ```bash
   cp .env.example .env
   ```

   Edit **`.env`** and set **`TOKEN`** (Bearer JWT), **`GAME_ID`**, and **`BASE_URL`** (e.g. `https://games.drw.com`).

4. **Run two processes** (in separate terminals):

   - Terminal 1 — live price polling (updates `live_prices.json` about every 60 seconds):

     ```bash
     python3 fetch_prices.py
     ```

   - Terminal 2 — web app:

     ```bash
     python3 app.py
     ```

5. Open the dashboard in your browser: **http://127.0.0.1:5000**

6. Ensure **`ev_output.csv`** is present and current (export from `March_Madness_Model_2026.ipynb` or your pipeline after updating HAL probabilities).

---

## Trading strategy

**EV** for each team comes from **`ev_output.csv`** (model fair value in contract units). The app compares EV to **executable** prices from **`live_prices.json`**:

- **LONG edge** = `EV − ask` (buying below fair value).  
- **SHORT edge** = `bid − EV` (selling above fair value).

**Signal rules:**

- **LONG** if `long_edge > 0.5` and (`short_edge` is missing **or** `long_edge >= short_edge`).  
- **SHORT** else if `short_edge > 0.5`.

So both directions require a **minimum edge of 0.5** in the same units as EV. When both edges qualify, the LONG branch wins if it is at least as large as the short edge.

**Kelly sizing** (when a signal is active and edge is set):

- \(f = |\text{edge}| / \text{EV}\)  
- **contracts** = `round(f * kelly_factor * 100)`, clamped to **0–100** (default `kelly_factor = 0.25` in the UI).

---

## Screenshots

Add images under `docs/screenshots/` (or the repo root) and point these links at your files:

![Dashboard — signals table](docs/screenshots/dashboard.png)

![Portfolio or positions view](docs/screenshots/positions.png)

![Orders / API sample](docs/screenshots/orders.png)
