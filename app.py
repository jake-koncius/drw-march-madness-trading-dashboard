"""Flask dashboard: Signals + Portfolio; delegates DRW calls to api.py."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp
import pandas as pd
from flask import Flask, abort, jsonify, render_template, request
from werkzeug.exceptions import BadRequest
from trading_client import APIError

import api
from config import DATA_PATH, LIVE_PRICES_PATH

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# Tournament contract limit prices (settlement scale 0–64)
TRADE_PRICE_MIN = 0.0
TRADE_PRICE_MAX = 64.0
TRADE_CONTRACTS_MIN = 1
TRADE_CONTRACTS_MAX = 100


def load_team_data() -> pd.DataFrame:
    """Load EV table from disk and drop rows missing team or EV."""
    df = pd.read_csv(DATA_PATH)
    df = df.copy()
    df["EV"] = pd.to_numeric(df["EV"], errors="coerce")
    df = df.dropna(subset=["team", "EV"])
    df.reset_index(drop=True, inplace=True)
    return df


def load_ev_lookup() -> dict[str, float]:
    """Build a mapping from team name to model EV."""
    df = load_team_data()
    return {str(row["team"]): float(row["EV"]) for _, row in df.iterrows()}


def compute_metrics(
    df: pd.DataFrame,
    market_prices: dict[Any, float],
    live_prices: dict[str, dict[str, Any]],
    kelly_factor: float,
) -> list[dict[str, Any]]:
    """Compute signals, edges, spreads, and Kelly-sized contract counts per team."""
    rows = []
    for idx, row in df.iterrows():
        team = row["team"]
        ev = float(row["EV"])

        mp = market_prices.get(idx)
        market_price = mp if mp is not None else ""

        live = live_prices.get(team, {}) or {}
        bid = live.get("bid")
        ask = live.get("ask")
        bid_qty = live.get("bid_qty")
        ask_qty = live.get("ask_qty")

        edge = None
        signal = ""
        contracts = 0
        spread = None

        long_edge = ev - ask if ask is not None else None
        short_edge = bid - ev if bid is not None else None

        if long_edge is not None and long_edge > 0.5 and (
            short_edge is None or long_edge >= short_edge
        ):
            signal = "LONG"
            edge = long_edge
        elif short_edge is not None and short_edge > 0.5:
            signal = "SHORT"
            edge = short_edge

        if signal and edge is not None:
            try:
                edge_fraction = abs(edge) / ev if ev != 0 else 0.0
            except ZeroDivisionError:
                edge_fraction = 0.0
            raw_contracts = round(edge_fraction * kelly_factor * 100)
            contracts = max(0, min(raw_contracts, 100))
        else:
            contracts = 0

        if bid is not None and ask is not None:
            spread = round(ask - bid, 2)

        rows.append(
            {
                "index": idx,
                "team": team,
                "ev": ev,
                "market_price": market_price,
                "bid": bid,
                "ask": ask,
                "bid_qty": bid_qty,
                "ask_qty": ask_qty,
                "spread": spread,
                "edge": edge,
                "signal": signal,
                "contracts": min(int(contracts), 100),
            }
        )

    return rows


def load_live_prices() -> dict[str, dict[str, Any]]:
    """Load bid/ask/mid snapshot from ``live_prices.json`` if present."""
    if not LIVE_PRICES_PATH.exists():
        return {}
    try:
        with LIVE_PRICES_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError as exc:
        logger.warning("Could not read live prices file: %s", exc)
        return {}
    except json.JSONDecodeError as exc:
        logger.warning("Invalid JSON in live prices file: %s", exc)
        return {}

    out = {}
    if isinstance(data, dict):
        for team, v in data.items():
            bid = ask = mid = bid_qty = ask_qty = None
            if isinstance(v, dict):
                bid = v.get("bid")
                ask = v.get("ask")
                mid = v.get("mid")
                bid_qty = v.get("bid_qty")
                ask_qty = v.get("ask_qty")
            else:
                mid = v
            try:
                if mid is not None:
                    mid = float(mid)
                if bid is not None:
                    bid = float(bid)
                if ask is not None:
                    ask = float(ask)
                if bid_qty is not None:
                    bid_qty = int(bid_qty)
                if ask_qty is not None:
                    ask_qty = int(ask_qty)
                out[str(team)] = {
                    "bid": bid,
                    "ask": ask,
                    "mid": mid,
                    "bid_qty": bid_qty,
                    "ask_qty": ask_qty,
                }
            except (TypeError, ValueError):
                continue
    return out


@app.route("/", methods=["GET", "POST"])
def index() -> Any:
    """Render the main signals dashboard (form sort, view, Kelly factor, prices)."""
    try:
        df = load_team_data()
    except (OSError, pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
        logger.exception("Failed to load EV data from %s", DATA_PATH)
        abort(
            500,
            description=f"Could not load EV data ({DATA_PATH}): {exc}",
        )
    live_prices = load_live_prices()

    view = "all"
    kelly_factor = 0.25
    sort_by = "edge"
    sort_dir = "desc"
    market_prices = {}

    for idx, row in df.iterrows():
        team = row["team"]
        lp = live_prices.get(team)
        if lp and lp.get("mid") is not None:
            market_prices[idx] = float(lp["mid"])

    if request.method == "POST":
        current_sort_by = request.form.get("current_sort_by") or sort_by
        current_sort_dir = request.form.get("current_sort_dir") or sort_dir

        view = request.form.get("view", "all")
        raw_kelly = request.form.get("kelly_factor", "").strip()
        if raw_kelly:
            try:
                kelly_factor = float(raw_kelly)
            except ValueError:
                kelly_factor = 0.25

        requested_sort_by = request.form.get("sort_by")
        if requested_sort_by:
            if requested_sort_by == current_sort_by:
                sort_by = current_sort_by
                sort_dir = "asc" if current_sort_dir == "desc" else "desc"
            else:
                sort_by = requested_sort_by
                sort_dir = "asc" if sort_by in ["team", "signal"] else "desc"
        else:
            sort_by = current_sort_by
            sort_dir = current_sort_dir

        for idx in range(len(df)):
            field_name = f"market_price_{idx}"
            raw_value = request.form.get(field_name, "").strip()
            if raw_value:
                try:
                    market_prices[idx] = float(raw_value)
                except ValueError:
                    continue

    rows = compute_metrics(df, market_prices, live_prices, kelly_factor)

    def sort_key(row: dict[str, Any]) -> tuple[Any, ...]:
        """Return a comparison key for the active ``sort_by`` / ``sort_dir`` columns."""
        if sort_by == "team":
            return (row["team"] is None, str(row["team"]).casefold())
        if sort_by == "ev":
            return (row["ev"] is None, row["ev"])
        if sort_by == "market_price":
            return (
                row["market_price"] in ("", None),
                row["market_price"] if row["market_price"] not in ("", None) else 0.0,
            )
        if sort_by == "edge":
            return (
                row["edge"] is None,
                row["edge"] if row["edge"] is not None else 0.0,
            )
        if sort_by == "signal":
            return (row["signal"] == "", row["signal"])
        if sort_by == "contracts":
            return (False, int(row.get("contracts") or 0))
        if sort_by == "spread":
            return (row.get("spread") is None, row.get("spread") or 0.0)
        if sort_by == "rank":
            return (
                row["edge"] is None,
                row["edge"] if row["edge"] is not None else 0.0,
            )
        return (
            row["edge"] is None,
            row["edge"] if row["edge"] is not None else 0.0,
        )

    rows.sort(key=sort_key, reverse=(sort_dir == "desc"))

    rank = 1
    for signal_row in rows:
        if signal_row["edge"] is None:
            signal_row["rank"] = ""
            continue
        signal_row["rank"] = rank
        rank += 1

    if view == "signals":
        rows = [r for r in rows if r["signal"]]

    long_contracts = sum(
        int(r.get("contracts") or 0) for r in rows if r["signal"] == "LONG"
    )
    short_contracts = sum(
        int(r.get("contracts") or 0) for r in rows if r["signal"] == "SHORT"
    )
    max_positions = sum(1 for r in rows if int(r.get("contracts") or 0) == 100)

    best_edge_row = max(
        (r for r in rows if r["edge"] is not None),
        key=lambda r: r["edge"],
        default=None,
    )
    best_edge_team = best_edge_row["team"] if best_edge_row else ""
    best_edge_value = float(best_edge_row["edge"]) if best_edge_row else None

    return render_template(
        "index.html",
        rows=rows,
        view=view,
        kelly_factor=kelly_factor,
        sort_by=sort_by,
        sort_dir=sort_dir,
        long_contracts=long_contracts,
        short_contracts=short_contracts,
        max_positions=max_positions,
        best_edge_team=best_edge_team,
        best_edge_value=best_edge_value,
        trade_status=request.args.get("trade_status"),
        trade_message=request.args.get("trade_message"),
        trade_symbol=request.args.get("trade_symbol"),
    )


def _validate_trade_inputs(
    price: float, contracts: int
) -> tuple[bool, str | None]:
    """Validate price (0–64] and contracts [1,100]; return success flag and error message."""
    if price <= TRADE_PRICE_MIN or price > TRADE_PRICE_MAX:
        return (
            False,
            f"Price must be greater than {TRADE_PRICE_MIN} and at most {TRADE_PRICE_MAX}.",
        )
    if contracts < TRADE_CONTRACTS_MIN or contracts > TRADE_CONTRACTS_MAX:
        return (
            False,
            f"Contracts must be between {TRADE_CONTRACTS_MIN} and {TRADE_CONTRACTS_MAX} inclusive.",
        )
    return True, None


@app.route("/trade", methods=["POST"])
def trade() -> Any:
    """Accept JSON trade requests and submit a limit order via the DRW API."""
    try:
        payload = request.get_json(force=True, silent=False)
    except BadRequest as exc:
        logger.info("Trade request: invalid JSON: %s", exc)
        detail = getattr(exc, "description", None) or str(exc)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid JSON payload.",
                    "detail": detail,
                }
            ),
            400,
        )

    if not isinstance(payload, dict):
        return (
            jsonify({"status": "error", "message": "Request body must be a JSON object."}),
            400,
        )

    symbol = str(payload.get("symbol", "")).strip()
    direction = str(payload.get("direction", "")).strip().upper()
    price_raw = payload.get("price")
    contracts_raw = payload.get("contracts")

    if not symbol or direction not in ("BUY", "SELL"):
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid trade parameters: symbol and direction (BUY or SELL) are required.",
                }
            ),
            400,
        )

    try:
        price = float(price_raw)
        contracts = int(contracts_raw)
    except (TypeError, ValueError):
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid price or contracts: expected numeric price and integer contracts.",
                }
            ),
            400,
        )

    ok, err_msg = _validate_trade_inputs(price, contracts)
    if not ok:
        logger.info("Trade validation failed: %s", err_msg)
        return jsonify({"status": "error", "message": err_msg}), 400

    try:
        api.run_async(api.place_limit_order(symbol, direction, price, contracts))
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        logger.exception("Trade failed (network/transport): %s", symbol)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Could not reach the trading API. Try again later.",
                    "symbol": symbol,
                    "detail": str(exc),
                }
            ),
            502,
        )
    except RuntimeError as exc:
        logger.warning("Trade rejected by API: %s", exc)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": str(exc),
                    "symbol": symbol,
                }
            ),
            502,
        )

    logger.info("Trade submitted: %s %s %s @ %s", direction, contracts, symbol, price)
    return jsonify(
        {
            "status": "success",
            "message": f"{direction} {contracts} {symbol} @ {price:.2f} sent.",
            "symbol": symbol,
        }
    )


@app.route("/positions", methods=["GET"])
def positions() -> Any:
    """Return portfolio summary and position rows as JSON."""
    try:
        data = api.run_async(
            api.fetch_portfolio_summary(load_live_prices(), load_ev_lookup())
        )
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, APIError) as exc:
        logger.exception("Failed to load positions (network/transport/API)")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Could not load positions from the trading API.",
                    "detail": str(exc),
                }
            ),
            502,
        )
    except RuntimeError as exc:
        logger.warning("Portfolio summary failed: %s", exc)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": str(exc),
                }
            ),
            502,
        )
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        logger.exception("Failed to parse portfolio data")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Unexpected data while building portfolio summary.",
                    "detail": str(exc),
                }
            ),
            500,
        )
    return jsonify({"status": "success", **data})


@app.route("/orders", methods=["GET"])
def orders() -> Any:
    """Return open orders formatted for the order log UI."""
    try:
        rows = api.run_async(api.fetch_open_orders_display())
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, APIError) as exc:
        logger.exception("Failed to load orders (network/transport/API)")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Could not load orders from the trading API.",
                    "detail": str(exc),
                }
            ),
            502,
        )
    except RuntimeError as exc:
        logger.warning("Open orders failed: %s", exc)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": str(exc),
                }
            ),
            502,
        )
    except (TypeError, ValueError, AttributeError) as exc:
        logger.exception("Failed to parse open orders")
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Unexpected data while loading open orders.",
                    "detail": str(exc),
                }
            ),
            500,
        )
    return jsonify({"status": "success", "orders": rows})


if __name__ == "__main__":
    app.run(debug=True)
