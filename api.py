"""
DRW Trading Simulator HTTP / client API calls.
"""
from __future__ import annotations

import asyncio
import json
import logging
import ssl
from typing import Any, Coroutine, TypeVar

import aiohttp
import certifi
from trading_client import APIError, Client

from config import BASE_URL, FORWARD_NAME_MAP, GAME_ID, REVERSE_NAME_MAP, TOKEN

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

T = TypeVar("T")


def _ssl_context() -> ssl.SSLContext:
    """Return an SSL context using the certifi CA bundle."""
    return ssl.create_default_context(cafile=certifi.where())


async def place_limit_order(
    dashboard_symbol: str, direction: str, price: float, quantity: int
) -> dict[str, Any]:
    """Submit a limit order, mapping dashboard team names to API display symbols."""
    api_symbol = REVERSE_NAME_MAP.get(dashboard_symbol, dashboard_symbol)
    url = f"{BASE_URL}/api/games/trading-simulator/{GAME_ID}/order/place"

    qty = int(quantity)
    if direction == "SELL":
        qty = -qty

    payload = {
        "display_symbol": api_symbol,
        "quantity": qty,
        "price": float(price),
        "order_type": "LIMIT",
    }

    ssl_context = _ssl_context()
    async with aiohttp.ClientSession() as session:
        session.headers["Authorization"] = f"Bearer {TOKEN}"
        async with session.post(url, json=payload, ssl=ssl_context) as resp:
            try:
                data = await resp.json(content_type=None)
            except (aiohttp.ContentTypeError, json.JSONDecodeError) as exc:
                logger.error("Order response not JSON: status=%s err=%s", resp.status, exc)
                raise RuntimeError(f"Invalid order response: {exc}") from exc
            if resp.status >= 400:
                logger.warning("Order rejected: status=%s data=%s", resp.status, data)
                raise RuntimeError(f"Order error: {data}")
            logger.info(
                "Limit order placed: %s %s qty=%s price=%s",
                direction,
                api_symbol,
                qty,
                price,
            )
            return data


async def fetch_orderbooks_json() -> dict[str, Any]:
    """Fetch raw order book JSON for all symbols from the DRW API."""
    ssl_context = _ssl_context()
    connector = aiohttp.TCPConnector(ssl=ssl_context)
    url = f"{BASE_URL}/api/games/trading-simulator/{GAME_ID}/orderbooks"
    async with aiohttp.ClientSession(connector=connector) as session:
        session.headers["Authorization"] = f"Bearer {TOKEN}"
        async with session.get(url, ssl=ssl_context) as response:
            try:
                data = await response.json(content_type=None)
            except (aiohttp.ContentTypeError, json.JSONDecodeError) as exc:
                logger.error(
                    "Orderbooks response not JSON: status=%s err=%s",
                    response.status,
                    exc,
                )
                raise RuntimeError(f"Invalid orderbooks response: {exc}") from exc
            if response.status >= 400:
                logger.warning("Orderbooks HTTP %s: %s", response.status, data)
                raise RuntimeError(f"Orderbooks error (HTTP {response.status}): {data}")
            return data


def prices_from_orderbooks(
    data: dict[str, Any], name_map: dict[str, str]
) -> dict[str, dict[str, Any]]:
    """Convert API order book payloads to best bid/ask/mid records by dashboard name."""
    prices: dict[str, dict[str, Any]] = {}
    for symbol, book in data.items():
        try:
            if not isinstance(book, dict):
                logger.warning("Skipping orderbook %r: expected dict, got %s", symbol, type(book))
                continue
            bids_raw = book.get("bids") or {}
            asks_raw = book.get("asks") or {}
            bids = {float(k): v for k, v in bids_raw.items() if v}
            asks = {float(k): v for k, v in asks_raw.items() if v}
            best_bid = max(bids.keys()) if bids else None
            best_ask = min(asks.keys()) if asks else None
            best_bid_qty = bids.get(best_bid) if best_bid is not None else None
            best_ask_qty = asks.get(best_ask) if best_ask is not None else None
            mid = (
                round((best_bid + best_ask) / 2, 2)
                if best_bid is not None and best_ask is not None
                else None
            )
            mapped_name = name_map.get(symbol, symbol)
            prices[mapped_name] = {
                "bid": best_bid,
                "ask": best_ask,
                "mid": mid,
                "bid_qty": best_bid_qty,
                "ask_qty": best_ask_qty,
            }
        except (TypeError, ValueError, KeyError) as exc:
            logger.warning("Skipping malformed orderbook for %r: %s", symbol, exc)
            continue
    return prices


async def fetch_live_prices_snapshot() -> dict[str, dict[str, Any]]:
    """Download order books and return a mapped price snapshot for ``live_prices.json``."""
    data = await fetch_orderbooks_json()
    return prices_from_orderbooks(data, FORWARD_NAME_MAP)


async def fetch_portfolio_summary(
    live_prices: dict[str, Any], ev_lookup: dict[str, float]
) -> dict[str, Any]:
    """Build positions, exposure, and PnL summary using the simulator client and fills."""
    ssl_context = _ssl_context()
    connector = aiohttp.TCPConnector(ssl=ssl_context)
    async with aiohttp.ClientSession(connector=connector) as session:
        client = Client(session, GAME_ID, TOKEN, base_url=BASE_URL)
        await client.update_positions()
        positions = client.positions or {}

        pos_rows: list[dict[str, Any]] = []
        total_long_exposure = 0.0
        total_short_exposure = 0.0
        net_pnl = 0.0

        avg_prices: dict[str, dict[str, float]] = {}
        try:
            raw_fills = await client._get("fills")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, APIError) as exc:
            logger.warning("Could not load fills (continuing without averages): %s", exc)
            raw_fills = None

        if isinstance(raw_fills, dict):
            fills_iter = raw_fills.values()
        elif isinstance(raw_fills, list):
            fills_iter = raw_fills
        else:
            fills_iter = []

        for fill_record in fills_iter:
            try:
                sym = str(
                    fill_record.get("display_symbol") or fill_record.get("symbol") or ""
                ).strip()
                px = float(fill_record.get("price"))
                qty = abs(
                    int(
                        fill_record.get("traded_quantity")
                        or fill_record.get("quantity")
                        or 0
                    )
                )
                side = str(fill_record.get("side", "")).upper()
            except (TypeError, ValueError, AttributeError):
                continue
            if not sym or qty <= 0:
                continue
            team_sym = FORWARD_NAME_MAP.get(sym, sym)
            rec = avg_prices.setdefault(
                team_sym,
                {
                    "buy_notional": 0.0,
                    "buy_qty": 0,
                    "sell_notional": 0.0,
                    "sell_qty": 0,
                },
            )
            if side in ("BID", "BUY"):
                rec["buy_notional"] += px * qty
                rec["buy_qty"] += qty
            elif side in ("ASK", "SELL"):
                rec["sell_notional"] += px * qty
                rec["sell_qty"] += qty

        for api_team, qty in positions.items():
            team = FORWARD_NAME_MAP.get(api_team, api_team)
            net_contracts = int(qty)
            if net_contracts == 0:
                continue

            ev = ev_lookup.get(team)
            current_ev = float(ev) if ev is not None else None

            buys = avg_prices.get(team, {})
            buy_qty = buys.get("buy_qty", 0) or 0
            sell_qty = buys.get("sell_qty", 0) or 0
            avg_buy = (buys.get("buy_notional", 0.0) / buy_qty) if buy_qty > 0 else None
            avg_sell = (
                buys.get("sell_notional", 0.0) / sell_qty if sell_qty > 0 else None
            )

            unreal = 0.0
            exposure = 0.0
            if current_ev is not None:
                exposure = abs(net_contracts) * current_ev
                if net_contracts > 0 and avg_buy is not None:
                    unreal = (current_ev - avg_buy) * net_contracts
                elif net_contracts < 0 and avg_sell is not None:
                    unreal = (avg_sell - current_ev) * abs(net_contracts)

            if net_contracts > 0:
                total_long_exposure += exposure
            elif net_contracts < 0:
                total_short_exposure += exposure

            net_pnl += unreal

            pos_rows.append(
                {
                    "team": team,
                    "avg_buy_price": avg_buy,
                    "avg_sell_price": avg_sell,
                    "net_contracts": net_contracts,
                    "current_ev": current_ev,
                    "unrealized_pnl": unreal,
                }
            )

        summary = {
            "total_positions": len(pos_rows),
            "net_pnl": round(net_pnl, 2),
            "total_long_exposure": round(total_long_exposure, 2),
            "total_short_exposure": round(total_short_exposure, 2),
        }

        return {"summary": summary, "positions": pos_rows}


async def fetch_open_orders_display() -> list[dict[str, Any]]:
    """Return open orders formatted for the dashboard order log."""
    ssl_context = _ssl_context()
    connector = aiohttp.TCPConnector(ssl=ssl_context)
    async with aiohttp.ClientSession(connector=connector) as session:
        client = Client(session, GAME_ID, TOKEN, base_url=BASE_URL)
        open_orders = await client.get_open_orders()
        order_rows: list[dict[str, Any]] = []
        for order in open_orders.values():
            direction = "BUY" if order.qty > 0 else "SELL"
            team = FORWARD_NAME_MAP.get(order.display_symbol, order.display_symbol)
            order_rows.append(
                {
                    "time": "",
                    "team": team,
                    "direction": direction,
                    "price": float(order.px),
                    "contracts": abs(int(order.qty)),
                    "status": "OPEN",
                }
            )
        return order_rows


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Run an async coroutine to completion from synchronous Flask handlers."""
    return asyncio.run(coro)
