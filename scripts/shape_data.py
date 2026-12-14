"""Derive analysis-ready tables from the downloaded CSVs.

Inputs (repository root): matches.csv, goals.csv, polymarket_*.csv, kalshi_*.csv
Outputs (repository root):
  ties.csv          one row per two-legged tie / final: pre-tie favourite and whether it went through (Q3)
  match_swings.csv  one row per team per match: Polymarket win-the-trophy probability
                    just before kickoff and after the match, and the change (Q1, Q4)
  goal_impact.csv   one row per goal: Kalshi win-the-trophy probability for the scoring
                    team just before and after the goal (Q2), with a data-quality flag

Method notes (worth repeating in the reflection, in your own words):
  * "before kickoff" = median of the Polymarket points in the 24h up to kickoff - 3h;
    "after" = first bucket starting at or after kickoff + 3h (so the match is fully priced in).
  * Goal clock time: Kalshi 1-minute candles are stamped at the END of each minute.
    Approximate elapsed real minutes from kickoff = goal minute (+ added time),
    + 17 for second-half goals (15 min half-time + ~2 min first-half stoppage),
    + 5 more for extra-time goals. The script then "snaps" to the largest
    one-minute move in the scoring team's favour within -3..+6 minutes of that
    estimate, and records both.
  * before = carried-forward mid price 2 minutes before the snapped minute;
    after = carried-forward mid price 5 minutes after it.
  * quality = "good" when there are trades on both sides of the goal within
    10 minutes, otherwise "thin" (the price may be stale; treat with care).
"""
import csv
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone, timedelta

from common import ROOT


def read(name):
    with open(ROOT / name) as fh:
        return list(csv.DictReader(fh))


def write(name, rows):
    with open(ROOT / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(name, len(rows), "rows")


def dt(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def series_lookup(rows, key, tcol="timestamp_utc", vcol="price"):
    s = defaultdict(list)
    for r in rows:
        if r[vcol] not in ("", None):
            s[r[key]].append((dt(r[tcol]), float(r[vcol])))
    for k in s:
        s[k].sort()
    return s


def at_or_before(series, t, window_hours=24):
    """Median of the points in the `window_hours` up to t. Using a median rather
    than the single last point stops one thin-market spike deciding the value."""
    i = bisect_right([x[0] for x in series], t)
    if not i:
        return None
    vals = sorted(v for ts, v in series[:i] if ts > t - timedelta(hours=window_hours)) or [series[i - 1][1]]
    return vals[len(vals) // 2] if len(vals) % 2 else round((vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2, 4)


def at_or_after(series, t):
    for ts, v in series:
        if ts >= t:
            return v
    return None


def main():
    matches = read("matches.csv")
    goals = read("goals.csv")
    winner = series_lookup(read("polymarket_winner_prices.csv"), "team")
    adv_rows = read("polymarket_advance_prices.csv")
    for r in adv_rows:
        r["key"] = r["stage"] + "|" + r["team"]
    adv = series_lookup(adv_rows, "key")

    # ---------- match_swings ----------
    swings = []
    for m in matches:
        ko = dt(m["kickoff_utc"])
        for team, opp, gf, ga in ((m["home"], m["away"], m["home_goals"], m["away_goals"]),
                                  (m["away"], m["home"], m["away_goals"], m["home_goals"])):
            before = at_or_before(winner[team], ko - timedelta(hours=3))
            after = at_or_after(winner[team], ko + timedelta(hours=3))
            swings.append({
                "match_id": m["match_id"], "stage": m["stage"], "stage_order": m["stage_order"],
                "leg": m["leg"], "kickoff_utc": m["kickoff_utc"], "team": team, "opponent": opp,
                "venue": "home" if team == m["home"] else "away",
                "goals_for": gf, "goals_against": ga,
                "result": "W" if int(gf) > int(ga) else ("L" if int(gf) < int(ga) else "D"),
                "progressed": "yes" if m["tie_winner"] == team else "no",
                "decides_tie": "yes" if (m["leg"] == "2" or m["stage"] == "Final") else "no",
                "win_ucl_before": before, "win_ucl_after": after,
                "change": round(after - before, 4) if before is not None and after is not None else "",
            })
    write("match_swings.csv", swings)

    # ---------- ties ----------
    ties = []
    by_tie = defaultdict(list)
    for m in matches:
        by_tie[(m["stage"], m["tie"])].append(m)
    for (stage, tie), ms in by_tie.items():
        ms.sort(key=lambda x: x["kickoff_utc"])
        first = dt(ms[0]["kickoff_utc"]) - timedelta(hours=3)
        teams = [ms[0]["home"], ms[0]["away"]]
        w = {t: at_or_before(winner[t], first) for t in teams}
        a = {t: at_or_before(adv[f"{stage}|{t}"], first) if adv.get(f"{stage}|{t}") else None
             for t in teams}
        # prefer the head-to-head advance market; fall back to the outright market
        if all(a[t] is not None for t in teams):
            fav, basis = max(teams, key=lambda t: a[t]), "advance market"
        else:
            fav, basis = max(teams, key=lambda t: w[t]), "outright winner market"
        dog = [t for t in teams if t != fav][0]
        if basis.startswith("outright") and w[fav] == w[dog]:
            basis = "level: outright prices equal, no clear favourite"
        ties.append({
            "stage": stage, "stage_order": ms[0]["stage_order"], "tie": tie,
            "first_leg_kickoff_utc": ms[0]["kickoff_utc"],
            "favourite": fav, "underdog": dog, "favourite_basis": basis,
            "fav_win_ucl_prob": w[fav], "dog_win_ucl_prob": w[dog],
            "fav_advance_prob": a[fav] if a[fav] is not None else "",
            "winner": ms[0]["tie_winner"],
            "favourite_progressed": "yes" if ms[0]["tie_winner"] == fav else "no",
            "agg_fav": ms[-1]["agg_home"] if ms[-1]["home"] == fav else ms[-1]["agg_away"],
            "agg_dog": ms[-1]["agg_home"] if ms[-1]["home"] == dog else ms[-1]["agg_away"],
            "penalties": "yes" if ms[-1]["home_pens"] else "no",
        })
    ties.sort(key=lambda t: t["first_leg_kickoff_utc"])
    write("ties.csv", ties)

    # ---------- goal_impact ----------
    k = defaultdict(dict)   # (match_id, team) -> {minute: (mid, last, volume)}
    for r in read("kalshi_inmatch_winner_1min.csv"):
        k[(r["match_id"], r["team"])][int(r["minutes_from_kickoff"])] = (
            float(r["mid"]) if r["mid"] else None,
            float(r["last_price"]) if r["last_price"] else None)

    def carried(d, minute):
        """mid (or last trade) at the latest candle at or before `minute`."""
        best = None
        for mm in sorted(d):
            if mm > minute:
                break
            mid, last = d[mm]
            v = mid if mid is not None else last
            if v is not None:
                best = v
        return best

    impact = []
    for g in goals:
        base, added = int(g["minute_base"]), int(g["minute_added"])
        est = base + added + 1
        if base > 45:
            est += 17
        if base > 90:
            est += 5
        d = k.get((g["match_id"], g["team"]), {})
        snapped, best_jump = est, None
        for mm in range(est - 3, est + 7):
            a, b = carried(d, mm - 1), carried(d, mm)
            if a is not None and b is not None and (best_jump is None or b - a > best_jump):
                best_jump, snapped = b - a, mm
        before, after = carried(d, snapped - 2), carried(d, snapped + 5)
        trades_before = any(snapped - 12 <= mm < snapped and d[mm][1] is not None for mm in d)
        trades_after = any(snapped <= mm <= snapped + 10 and d[mm][1] is not None for mm in d)
        impact.append({
            **{c: g[c] for c in ("match_id", "stage", "leg", "team", "opponent", "scorer",
                                 "minute", "penalty", "own_goal",
                                 "team_score_after", "opponent_score_after")},
            "est_minutes_from_kickoff": est, "snapped_minutes_from_kickoff": snapped,
            "win_ucl_before": before if before is not None else "",
            "win_ucl_after": after if after is not None else "",
            "change": round(after - before, 4) if before is not None and after is not None else "",
            "quality": "good" if trades_before and trades_after else ("thin" if d else "no data"),
        })
    write("goal_impact.csv", impact)


if __name__ == "__main__":
    main()
