"""
Stake.com Highroller Monitor
Real-time tracker for large sport bets on Stake.com.
No API token required — uses public feed.

Requires: pip install aiohttp
Usage:    python monitor.py

Telegram bot for alerts: https://t.me/stakecontrolbot
"""

import asyncio
import aiohttp
from datetime import datetime

# ── Config ────────────────────────────────────────────────────────────────────
STAKE_URL = "https://stake.com/_api/graphql"
INTERVAL  = 15      # seconds between polls
LIMIT     = 25      # bets per request
THRESHOLD = 1000.0  # minimum USD value to display (0 = show all)
SPORT     = ""      # filter by sport slug: "football", "basketball", "tennis", "" = all
# ─────────────────────────────────────────────────────────────────────────────

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "*/*",
    "x-language": "en",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
}

QUERY = """
query GetHighrollers($limit: Int) {
  highrollerSportBets(limit: $limit) {
    id
    bet {
      ... on SportBet {
        id
        amount
        currency
        status
        active
        potentialMultiplier
        createdAt
        user {
          name
          preferenceHideBets
        }
        outcomes {
          odds
          fixtureName
          outcome { name }
          fixture {
            name
            status
            tournament {
              category {
                sport { name slug }
              }
            }
          }
        }
      }
    }
  }
}
"""

PRICES_URL = "https://api.binance.com/api/v3/ticker/price"
STABLE = {"USDT", "USDC", "BUSD", "DAI", "USD"}

_prices: dict = {"USDT": 1.0, "USDC": 1.0}
_prices_ts: float = 0.0


async def refresh_prices(session: aiohttp.ClientSession) -> None:
    global _prices, _prices_ts
    now = asyncio.get_event_loop().time()
    if now - _prices_ts < 60:
        return
    try:
        async with session.get(PRICES_URL, timeout=aiohttp.ClientTimeout(total=8)) as r:
            data = await r.json()
        p = {s: 1.0 for s in STABLE}
        for item in data:
            sym = item["symbol"]
            if sym.endswith("USDT"):
                p[sym[:-4]] = float(item["price"])
        _prices = p
        _prices_ts = now
    except Exception:
        pass


def to_usd(amount: float, currency: str) -> float:
    cur = currency.upper()
    if cur in STABLE:
        return amount
    return amount * _prices.get(cur, 0.0)


def parse_bet(item: dict) -> dict | None:
    """Extract flat fields from a raw highroller item. Returns None if invalid."""
    bet = item.get("bet") or {}
    if not bet:
        return None

    amount   = float(bet.get("amount") or 0)
    currency = (bet.get("currency") or "?").upper()
    usd      = to_usd(amount, currency)

    outcomes = bet.get("outcomes") or []
    sport_slug   = ""
    sport_name   = ""
    fixture_name = ""
    outcome_name = ""
    odds         = 0.0

    if outcomes:
        oc = outcomes[0]
        fixture_name = oc.get("fixtureName") or (oc.get("fixture") or {}).get("name") or ""
        outcome_name = (oc.get("outcome") or {}).get("name") or ""
        odds         = float(oc.get("odds") or 0)
        sport        = (
            ((oc.get("fixture") or {}).get("tournament") or {})
            .get("category", {})
            .get("sport", {})
        )
        sport_slug = sport.get("slug") or ""
        sport_name = sport.get("name") or ""

    user = bet.get("user") or {}
    name = "***" if user.get("preferenceHideBets") else (user.get("name") or "hidden")

    return {
        "id":           (bet.get("id") or item.get("id") or ""),
        "name":         name,
        "amount":       amount,
        "currency":     currency,
        "usd":          usd,
        "mult":         float(bet.get("potentialMultiplier") or 0),
        "sport_slug":   sport_slug,
        "sport_name":   sport_name,
        "fixture":      fixture_name,
        "outcome":      outcome_name,
        "odds":         odds,
        "active":       bool(bet.get("active")),
    }


def should_show(b: dict) -> bool:
    if b["usd"] < THRESHOLD:
        return False
    if SPORT and b["sport_slug"] != SPORT:
        return False
    return True


def format_line(b: dict) -> str:
    ts     = datetime.now().strftime("%H:%M:%S")
    status = "LIVE" if b["active"] else "    "
    return (
        f"[{ts}] {status} {b['name']:<18} "
        f"{b['amount']:.4f} {b['currency']:<5} (~${b['usd']:>8,.0f}) "
        f"x{b['mult']:.2f}  |  {b['sport_name']:<12} "
        f"{b['fixture'][:30]:<30}  →  {b['outcome']}"
    )


async def run():
    seen: set = set()

    sport_label = f"sport={SPORT}" if SPORT else "all sports"
    print(f"Stake.com Highroller Monitor")
    print(f"threshold=${THRESHOLD:,.0f}  interval={INTERVAL}s  {sport_label}")
    print(f"Want Telegram alerts? → https://t.me/stakecontrolbot")
    print("─" * 90)

    async with aiohttp.ClientSession(headers=HEADERS) as session:
        while True:
            await refresh_prices(session)
            try:
                async with session.post(
                    STAKE_URL,
                    json={"query": QUERY, "variables": {"limit": LIMIT}},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    data = await resp.json()

                items = (data.get("data") or {}).get("highrollerSportBets") or []

                for item in items:
                    b = parse_bet(item)
                    if not b or b["id"] in seen:
                        continue
                    seen.add(b["id"])
                    if should_show(b):
                        print(format_line(b))

            except KeyboardInterrupt:
                print("\nStopped.")
                return
            except Exception as e:
                ts = datetime.now().strftime("%H:%M:%S")
                print(f"[{ts}] error: {e}")

            await asyncio.sleep(INTERVAL)


if __name__ == "__main__":
    asyncio.run(run())
