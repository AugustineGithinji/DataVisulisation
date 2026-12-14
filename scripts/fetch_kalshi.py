"""Download Kalshi 1-minute prices for in-match detail (goal impact, Q2).

Polymarket only keeps 3-hour buckets for 2025, so in-match movement comes from
Kalshi's "Champions League Winner?" event KXUEFACL-25 (opened 31 Jan 2025, one
market per knockout team). For every knockout match it pulls 1-minute candles
for both teams' winner markets from 60 min before kickoff to 180 min after.
It also pulls the four semi-final game-winner events (KXUCLGAME-*), the only
2024/25 single-match markets Kalshi listed.

Outputs (repository root):
  kalshi_inmatch_winner_1min.csv  match_id, team, minute-level winner-market prices
  kalshi_semifinal_game_1min.csv  match_id, outcome (home/draw/away), minute prices
  kalshi_winner_hourly.csv        hourly winner-market prices for all 24 teams

Price columns: `last_price` is the last traded price in that minute (blank when
no trade), `mid` is the midpoint of the closing best bid and ask, `volume` is
contracts traded. All prices are 0-1.

Run:  python3 scripts/fetch_kalshi.py   (after fetch_matches_goals.py)
"""
import csv
from datetime import datetime, timezone

from common import ROOT, canon, get_json

K = "https://api.elections.kalshi.com/trade-api/v2"
WINNER_EVENT = "KXUEFACL-25"
SF_EVENTS = ["KXUCLGAME-25APR29ARSPSG", "KXUCLGAME-25APR30BARINT",
             "KXUCLGAME-25MAY06BARINT", "KXUCLGAME-25MAY07ARSPSG"]


def ts(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def f(x):
    return float(x) if x not in (None, "") else None


def markets(event):
    return get_json(f"{K}/historical/markets?event_ticker={event}&limit=100",
                    f"k_markets_{event}.json")["markets"]


def candles(ticker, start, end, period):
    out = []
    step = period * 60 * 4000  # stay well under the per-request candle cap
    t = start
    while t < end:
        e = min(t + step, end)
        url = (f"{K}/historical/markets/{ticker}/candlesticks"
               f"?start_ts={t}&end_ts={e}&period_interval={period}")
        out += get_json(url, f"k_c_{ticker}_{t}_{e}_{period}.json").get("candlesticks", [])
        t = e
    return out


def candle_row(c):
    bid, ask = f(c["yes_bid"]["close"]), f(c["yes_ask"]["close"])
    mid = round((bid + ask) / 2, 4) if bid is not None and ask is not None else None
    return {"timestamp_utc": iso(c["end_period_ts"]),
            "last_price": f(c["price"]["close"]), "mid": mid,
            "bid": bid, "ask": ask, "volume": f(c["volume"])}


def write(name, rows):
    with open(ROOT / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(name, len(rows), "rows")


def main():
    with open(ROOT / "matches.csv") as fh:
        matches = list(csv.DictReader(fh))
    team_ticker = {canon(m["yes_sub_title"]): m["ticker"] for m in markets(WINNER_EVENT)}
    assert None not in team_ticker, team_ticker

    rows = []
    for m in matches:
        ko = ts(m["kickoff_utc"])
        for team in (m["home"], m["away"]):
            for c in candles(team_ticker[team], ko - 3600, ko + 3 * 3600, 1):
                r = candle_row(c)
                r = {"match_id": m["match_id"], "team": team,
                     "minutes_from_kickoff": (c["end_period_ts"] - ko) // 60, **r}
                rows.append(r)
    write("kalshi_inmatch_winner_1min.csv", rows)

    rows = []
    for ev in SF_EVENTS:
        for mk in markets(ev):
            close = ts(mk["close_time"][:19] + "Z")
            match = next(x for x in matches if x["stage"] == "Semi-final"
                         and abs(ts(x["kickoff_utc"]) - close) < 6 * 3600)
            team = canon(mk["yes_sub_title"])
            outcome = "draw" if mk["yes_sub_title"] == "Tie" else (
                "home" if team == match["home"] else "away")
            ko = ts(match["kickoff_utc"])
            for c in candles(mk["ticker"], ko - 3600, ko + 3 * 3600, 1):
                rows.append({"match_id": match["match_id"], "outcome": outcome,
                             "team": team or "", "minutes_from_kickoff": (c["end_period_ts"] - ko) // 60,
                             **candle_row(c)})
    write("kalshi_semifinal_game_1min.csv", rows)

    rows = []
    start, end = ts("2025-01-31T15:00:00Z"), ts("2025-06-01T00:00:00Z")
    for team, tk in sorted(team_ticker.items()):
        for c in candles(tk, start, end, 60):
            rows.append({"team": team, **candle_row(c)})
    write("kalshi_winner_hourly.csv", rows)


if __name__ == "__main__":
    main()
