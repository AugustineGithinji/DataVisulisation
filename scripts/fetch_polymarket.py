"""Download Polymarket price history for the 2024/25 Champions League.

Outputs (repository root):
  polymarket_winner_prices.csv   outright "Will X win the UCL?" price for every team
  polymarket_match_prices.csv    home-win / draw / away-win price for each knockout match
  polymarket_advance_prices.csv  "which team will advance" price for R16, QF and SF ties

Prices are the Yes price (0-1), read as the market's implied probability.

API notes (checked Dec 2026):
  * market metadata: https://gamma-api.polymarket.com/events?slug=...
  * price history:   https://data-api.polymarket.com/v2/prices-history
    (the old clob.polymarket.com/prices-history endpoint is retired)
  * For markets this old only 3-hour and 12-hour buckets are retained, so these
    series cannot show in-match movement. Kalshi 1-minute data is used for that
    (see fetch_kalshi.py).

Run:  python3 scripts/fetch_polymarket.py   (after fetch_matches_goals.py)
"""
import csv
import json
import re
from datetime import datetime, timezone

from common import ROOT, canon, get_json

GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com/v2/prices-history"
WINNER_SLUG = "champions-league-winner-2025"
ADVANCE_SLUGS = {
    "champions-league-round-of-16-which-team-will-advance": "Round of 16",
    "champions-league-quarterfinals-which-team-will-advance": "Quarter-final",
    "champions-league-inter-milan-vs-barcelona": "Semi-final",
    "champions-league-arsenal-vs-psg-to-advance": "Semi-final",
}
DAY = 86400
KO_START = int(datetime(2025, 1, 29, tzinfo=timezone.utc).timestamp())
KO_END = int(datetime(2025, 6, 2, tzinfo=timezone.utc).timestamp())


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def event(slug):
    return get_json(f"{GAMMA}/events?slug={slug}", f"pm_event_{slug}.json")[0]


def yes_token(market):
    return json.loads(market["clobTokenIds"])[0]


def history(token, start=None, end=None, bucket=None):
    """Return {timestamp: (price, resolution)}; 3h buckets inside [start,end) else full 12h history."""
    out = {}
    if start is None:
        url = f"{DATA}?token_id={token}&interval=max"
        for p in get_json(url, f"pm_hist_{token[:20]}_max.json")["data"]:
            out[p["timestamp"]] = (p["price"], p["resolution_seconds"])
        return clean(out)
    t = start
    while t < end:  # the API allows at most 15 days per request
        e = min(t + 15 * DAY, end)
        url = f"{DATA}?token_id={token}&start={t}&end={e}&bucket_seconds={bucket}"
        for p in get_json(url, f"pm_hist_{token[:20]}_{t}_{e}_{bucket}.json")["data"]:
            out[p["timestamp"]] = (p["price"], p["resolution_seconds"])
        t = e
    return clean(out)


def clean(h):
    """Drop exact ticks (resolution 0) that the API adds at each window edge;
    they are often a spurious 0.0. Keep only the last one (settlement)."""
    if not h:
        return h
    last = max(h)
    return {t: v for t, v in h.items() if v[1] != 0 or t == last}


def write(name, rows):
    with open(ROOT / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(name, len(rows), "rows")


def winner():
    rows = []
    for m in event(WINNER_SLUG)["markets"]:
        team_raw = re.search(r"Will (.*?) win", m["question"]).group(1).strip()
        team = canon(team_raw) or team_raw
        tok = yes_token(m)
        h = history(tok)                                # 12h, whole season
        h.update(history(tok, KO_START, KO_END, 10800))  # 3h during the knockouts
        h = clean(h)
        for ts in sorted(h):
            price, res = h[ts]
            rows.append({"timestamp_utc": iso(ts), "team": team,
                         "price": price, "bucket_hours": res / 3600 if res else 0})
    write("polymarket_winner_prices.csv", rows)


def matches_lookup():
    with open(ROOT / "matches.csv") as f:
        ms = list(csv.DictReader(f))
    return {(m["kickoff_utc"][:10], frozenset([m["home"], m["away"]])): m for m in ms}


def match_markets():
    lookup = matches_lookup()
    # list every UCL game event in the knockout window (gzip needed for big pages)
    slugs = []
    for off in range(0, 400, 50):
        page = get_json(f"{GAMMA}/events?tag_slug=ucl&closed=true&limit=50&offset={off}"
                        "&start_date_min=2025-01-20T00:00:00Z&start_date_max=2025-06-01T00:00:00Z",
                        f"pm_ucl_events_{off}.json")
        if not page:
            break
        slugs += [e["slug"] for e in page if re.match(r"ucl-[a-z0-9]+-[a-z0-9]+-2025-", e["slug"])]
    rows = []
    for slug in sorted(set(slugs)):
        ev = event(slug)
        teams = {}
        for m in ev["markets"]:
            q = m["question"]
            mt = re.match(r"Will (.*?) win on", q)
            teams[m["id"]] = ("draw", None) if "draw" in q else ("win", canon(mt.group(1)))
        named = frozenset(t for kind, t in teams.values() if t)
        key = (ev["startTime"][:10], named)
        if key not in lookup:
            continue  # league-phase or non-matching game
        mrow = lookup[key]
        ko = int(datetime.strptime(mrow["kickoff_utc"], "%Y-%m-%dT%H:%M:%SZ")
                 .replace(tzinfo=timezone.utc).timestamp())
        for m in ev["markets"]:
            kind, team = teams[m["id"]]
            outcome = "draw" if kind == "draw" else ("home" if team == mrow["home"] else "away")
            h = history(yes_token(m), ko - 14 * DAY, ko + 2 * DAY, 10800)
            for ts in sorted(h):
                rows.append({"match_id": mrow["match_id"], "polymarket_slug": slug,
                             "outcome": outcome, "team": team or "",
                             "timestamp_utc": iso(ts), "price": h[ts][0]})
    write("polymarket_match_prices.csv", rows)


def advance():
    rows = []
    for slug, stage in ADVANCE_SLUGS.items():
        for m in event(slug)["markets"]:
            outcomes = json.loads(m["outcomes"])
            toks = json.loads(m["clobTokenIds"])
            a, b = canon(outcomes[0]), canon(outcomes[1])
            for team, opp, tok in ((a, b, toks[0]), (b, a, toks[1])):
                h = history(tok, KO_START, KO_END, 10800)
                for ts in sorted(h):
                    rows.append({"stage": stage, "tie": " v ".join(sorted([a, b])),
                                 "team": team, "opponent": opp,
                                 "timestamp_utc": iso(ts), "price": h[ts][0]})
    write("polymarket_advance_prices.csv", rows)


if __name__ == "__main__":
    winner()
    match_markets()
    advance()
