"""
Stake.com — Smart Money Rankings
Fetches highroller bets and ranks bettors by total USD wagered.
No API token required.

Requires: pip install aiohttp
Usage:    python smart_money.py [--limit 100]

Telegram bot: https://t.me/stakecontrolbot
"""

import asyncio
import aiohttp
import argparse
from collections import defaultdict

STAKE_URL  = "https://stake.com/_api/graphql"
PRICES_URL = "https://api.binance.com/api/v3/ticker/price"
STABLE     = {"USDT", "USDC", "BUSD", "DAI", "USD"}

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "*/*",
    "x-language": "en",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}

QUERY = """
query SmartMoney($limit: Int) {
  highrollerSportBets(limit: $limit) {
    id
    bet {
      ... on SportBet {
        id
        amount
        currency
        potentialMultiplier
        active
        user {
          name
          preferenceHideBets
        }
        outcomes {
          odds
          fixtureName
          outcome { name }
          fixture {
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


async def get_prices(session: aiohttp.ClientSession) -> dict:
    prices = {s: 1.0 for s in STABLE}
    try:
        async with session.get(PRICES_URL, timeout=aiohttp.ClientTimeout(total=8)) as r:
            data = await r.json()
        for item in data:
            sym = item["symbol"]
            if sym.endswith("USDT"):
                prices[sym[:-4]] = float(item["price"])
    except Exception:
        pass
    return prices


def to_usd(amount: float, currency: str, prices: dict) -> float:
    cur = currency.upper()
    if cur in STABLE:
        return amount
    return amount * prices.get(cur, 0.0)


async def fetch_highrollers(session: aiohttp.ClientSession, limit: int) -> list:
    async with session.post(
        STAKE_URL,
        json={"query": QUERY, "variables": {"limit": limit}},
        headers=HEADERS,
        timeout=aiohttp.ClientTimeout(total=20),
    ) as resp:
        data = await resp.json()
    return (data.get("data") or {}).get("highrollerSportBets") or []


async def run(limit: int):
    async with aiohttp.ClientSession() as session:
        print(f"Fetching {limit} highroller bets...")
        items, prices = await asyncio.gather(
            fetch_highrollers(session, limit),
            get_prices(session),
        )

    # Aggregate by player
    # {name: {"usd": float, "bets": int, "sports": {sport: float}}}
    players: dict[str, dict] = {}
    total_usd = 0.0

    for item in items:
        bet = item.get("bet") or {}
        amount   = float(bet.get("amount") or 0)
        currency = (bet.get("currency") or "usdt").upper()
        usd      = to_usd(amount, currency, prices)
        total_usd += usd

        user = bet.get("user") or {}
        if user.get("preferenceHideBets"):
            name = "***hidden***"
        else:
            name = user.get("name") or "unknown"

        outcomes = bet.get("outcomes") or []
        sport = "unknown"
        if outcomes:
            sport = (
                ((outcomes[0].get("fixture") or {}).get("tournament") or {})
                .get("category", {})
                .get("sport", {})
                .get("name") or "unknown"
            )

        if name not in players:
            players[name] = {"usd": 0.0, "bets": 0, "sports": {}}
        players[name]["usd"]   += usd
        players[name]["bets"]  += 1
        sports: dict[str, float] = players[name]["sports"]
        sports[sport] = sports.get(sport, 0.0) + usd

    # Sort by USD wagered
    ranked = sorted(players.items(), key=lambda x: float(x[1]["usd"]), reverse=True)

    print(f"\nSmart Money Rankings — last {len(items)} highroller bets")
    print(f"Total volume: ${total_usd:,.0f}")
    print(f"Telegram alerts: https://t.me/stakecontrolbot")
    print("─" * 65)
    print(f"{'#':<4} {'Player':<22} {'USD Volume':>12}  {'Bets':>5}  {'Avg Bet':>10}  Top Sport")
    print("─" * 65)

    for i, (name, d) in enumerate(ranked[:20], 1):
        avg      = d["usd"] / d["bets"] if d["bets"] else 0
        top_sport = max(d["sports"], key=d["sports"].get) if d["sports"] else "?"
        print(
            f"{i:<4} {name:<22} ${d['usd']:>11,.0f}  {d['bets']:>5}  ${avg:>9,.0f}  {top_sport}"
        )

    print("─" * 65)
    print(f"\nWant this as Telegram alerts? → https://t.me/stakecontrolbot")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stake.com Smart Money Rankings")
    parser.add_argument("--limit", type=int, default=100, help="Number of bets to analyse (default 100)")
    args = parser.parse_args()
    asyncio.run(run(args.limit))
