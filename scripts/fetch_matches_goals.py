"""Build matches.csv and goals.csv for the 2024/25 UCL knockout phase.

Source: the Wikipedia articles "2024–25 UEFA Champions League knockout phase"
and "2025 UEFA Champions League final" (raw wikitext). Each match box on those
pages links to the official UEFA match report, which is kept in the
`uefa_report` column so any row can be checked against UEFA.

Run:  python3 scripts/fetch_matches_goals.py
"""
import csv
import re
from datetime import datetime, timedelta, timezone

from common import ROOT, canon, get_text

WIKI = "https://en.wikipedia.org/w/index.php?title={}&action=raw"
KO = WIKI.format("2024%E2%80%9325_UEFA_Champions_League_knockout_phase")
FINAL = WIKI.format("2025_UEFA_Champions_League_final")

STAGES = [  # (heading text, stage label, order)
    ("Knockout phase play-offs", "Play-off", 1),
    ("Round of 16", "Round of 16", 2),
    ("Quarter-finals", "Quarter-final", 3),
    ("Semi-finals", "Semi-final", 4),
    ("Final", "Final", 5),
]


def strip_links(s: str) -> str:
    s = re.sub(r"\{\{fbaicon\|[^}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"<ref.*?(</ref>|/>)", "", s)
    return s.strip()


def boxes(text: str):
    """Yield (stage, box_text) for each {{Football box ...}} in order."""
    stage = None
    out = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = re.match(r"^==([^=].*?)==\s*$", ln)
        if m:
            h = m.group(1).strip()
            for head, label, _ in STAGES:
                if h == head:
                    stage = label
        if "{{Football box" in ln:
            j = i
            buf = []
            while True:
                buf.append(lines[j])
                if lines[j].startswith("}}"):
                    break
                j += 1
            out.append((stage, "\n".join(buf)))
            i = j
        i += 1
    return out


def field(box: str, name: str) -> str:
    m = re.search(r"^\|" + name + r"\s*=(.*)$", box, re.M)
    return m.group(1).strip() if m else ""


def goal_block(box: str, name: str) -> str:
    m = re.search(r"^\|" + name + r"\s*=(.*?)(?=^\|)", box, re.M | re.S)
    return m.group(1) if m else ""


def parse_goals(block: str):
    """Return list of (scorer, minute_str, note) from a goals1/goals2 block."""
    res = []
    for ln in block.split("\n"):
        ln = ln.strip()
        if not ln.startswith("*"):
            continue
        scorer = strip_links(re.sub(r"\{\{goal.*", "", ln.lstrip("*"))).strip()
        for tpl in re.findall(r"\{\{goal\|([^}]*)\}\}", ln):
            parts = tpl.split("|")
            # parameters alternate: minute, note, minute, note ...
            for k in range(0, len(parts), 2):
                minute = parts[k].strip()
                note = parts[k + 1].strip() if k + 1 < len(parts) else ""
                if minute:
                    res.append((scorer, minute, note))
    return res


def kickoff_utc(box: str) -> tuple[str, str]:
    d = re.search(r"Start date\|(\d+)\|(\d+)\|(\d+)", field(box, "date"))
    t = re.search(r"(\d{1,2}):(\d{2})", field(box, "time"))
    y, mo, da = map(int, d.groups())
    hh, mm = map(int, t.groups())
    local = datetime(y, mo, da, hh, mm)
    # UEFA times are CET (UTC+1) until 29 March 2025, CEST (UTC+2) after.
    offset = 1 if local < datetime(2025, 3, 30) else 2
    utc = (local - timedelta(hours=offset)).replace(tzinfo=timezone.utc)
    return local.strftime("%Y-%m-%d %H:%M"), utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def minute_parts(m: str):
    base, _, added = m.partition("+")
    return int(base), int(added) if added else 0


def main():
    all_boxes = [b for b in boxes(get_text(KO, "wiki_ko.txt")) if b[0]]
    final_text = get_text(FINAL, "wiki_final.txt")
    all_boxes += [("Final", b) for _, b in boxes(final_text)[:1]]

    matches, goals = [], []
    leg_count = {}
    for stage, box in all_boxes:
        home = canon(strip_links(field(box, "team1")))
        away = canon(strip_links(field(box, "team2")))
        assert home and away, (field(box, "team1"), field(box, "team2"))
        sh, sa = map(int, re.findall(r"\d+", field(box, "score"))[:2])
        tie = " v ".join(sorted([home, away]))
        leg_count[(stage, tie)] = leg_count.get((stage, tie), 0) + 1
        leg = leg_count[(stage, tie)] if stage != "Final" else 1
        local, utc = kickoff_utc(box)
        pens = re.findall(r"\d+", field(box, "penaltyscore"))
        report = field(box, "report")
        mid = re.search(r"/match/(\d+)", report)
        match_id = mid.group(1) if mid else f"{stage}-{tie}-{leg}"
        matches.append({
            "match_id": match_id, "stage": stage,
            "stage_order": [o for _, l, o in STAGES if l == stage][0],
            "tie": tie, "leg": leg,
            "kickoff_local_cet": local, "kickoff_utc": utc,
            "home": home, "away": away, "home_goals": sh, "away_goals": sa,
            "extra_time": "yes" if field(box, "aet").lower() == "yes" else "no",
            "home_pens": pens[0] if pens else "", "away_pens": pens[1] if pens else "",
            "uefa_report": report,
        })
        for side, team, opp in (("goals1", home, away), ("goals2", away, home)):
            for scorer, minute, note in parse_goals(goal_block(box, side)):
                base, added = minute_parts(minute)
                goals.append({
                    "match_id": match_id, "stage": stage, "leg": leg,
                    "kickoff_utc": utc, "team": team, "opponent": opp,
                    "scorer": scorer, "minute": minute,
                    "minute_base": base, "minute_added": added,
                    "penalty": "yes" if "pen" in note else "no",
                    "own_goal": "yes" if "o.g" in note else "no",
                })

    # tie-level results (who progressed, aggregate)
    by_tie = {}
    for m in matches:
        by_tie.setdefault((m["stage"], m["tie"]), []).append(m)
    for (stage, tie), ms in by_tie.items():
        agg = {}
        for m in ms:
            agg[m["home"]] = agg.get(m["home"], 0) + m["home_goals"]
            agg[m["away"]] = agg.get(m["away"], 0) + m["away_goals"]
        a, b = sorted(agg)
        if agg[a] != agg[b]:
            winner = max(agg, key=agg.get)
        else:
            last = ms[-1]
            winner = last["home"] if int(last["home_pens"]) > int(last["away_pens"]) else last["away"]
        for m in ms:
            m["tie_winner"] = winner
            m[f"agg_home"] = agg[m["home"]]
            m[f"agg_away"] = agg[m["away"]]

    # order goals within match and add running score
    goals.sort(key=lambda g: (g["kickoff_utc"], g["minute_base"], g["minute_added"]))
    score = {}
    for g in goals:
        s = score.setdefault(g["match_id"], {})
        s[g["team"]] = s.get(g["team"], 0) + 1
        g["team_score_after"] = s[g["team"]]
        g["opponent_score_after"] = s.get(g["opponent"], 0)

    matches.sort(key=lambda m: m["kickoff_utc"])
    with open(ROOT / "matches.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(matches[0].keys()))
        w.writeheader(); w.writerows(matches)
    with open(ROOT / "goals.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(goals[0].keys()))
        w.writeheader(); w.writerows(goals)

    # sanity check: goals per match equals final score
    for m in matches:
        gh = sum(1 for g in goals if g["match_id"] == m["match_id"] and g["team"] == m["home"])
        ga = sum(1 for g in goals if g["match_id"] == m["match_id"] and g["team"] == m["away"])
        if (gh, ga) != (m["home_goals"], m["away_goals"]):
            print("MISMATCH", m["match_id"], m["home"], m["away"], (gh, ga), (m["home_goals"], m["away_goals"]))
    print(len(matches), "matches,", len(goals), "goals")


if __name__ == "__main__":
    main()
