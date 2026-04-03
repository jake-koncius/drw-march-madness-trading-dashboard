"""
Standalone script: poll DRW order books and write live_prices.json.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import aiohttp

import api
from config import LIVE_PRICES_PATH

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    prices = await api.fetch_live_prices_snapshot()
    with LIVE_PRICES_PATH.open("w", encoding="utf-8") as f:
        json.dump(prices, f, indent=2)

    logger.info("Saved %s price rows to %s", len(prices), LIVE_PRICES_PATH)
    for k, v in list(prices.items())[:5]:
        logger.debug("  %s: %s", k, v)
    print(f"Saved {len(prices)} prices")
    for k, v in list(prices.items())[:5]:
        print(f"  {k}: {v}")


if __name__ == "__main__":
    while True:
        try:
            asyncio.run(main())
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            logger.exception("Fetch failed (network/transport); retrying after delay: %s", exc)
        except (RuntimeError, ValueError, TypeError, KeyError) as exc:
            logger.exception("Fetch failed (data/API error); retrying after delay: %s", exc)
        time.sleep(60)
