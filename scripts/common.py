"""Shared helpers for the UCL 2024/25 data scripts.

All output CSVs are written to the repository root, next to the litvis documents,
so that litvis/Vega-Lite can load them with a plain relative path.
"""
import json
import os
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(__file__).resolve().parent / "cache"
CACHE.mkdir(exist_ok=True)

UA = "ucl-datavis-coursework/1.0 (student project; python urllib)"

# Canonical short team names used in every CSV. Keys are lower-case variants
# seen in Wikipedia, Polymarket and Kalshi.
TEAM_ALIASES = {
    "paris saint-germain": "PSG", "paris saint germain": "PSG", "psg": "PSG",
    "inter milan": "Inter", "inter": "Inter", "inter milano": "Inter",
    "fc barcelona": "Barcelona", "barcelona": "Barcelona",
    "arsenal": "Arsenal", "arsenal fc": "Arsenal",
    "real madrid": "Real Madrid",
    "atlético madrid": "Atlético Madrid", "atletico madrid": "Atlético Madrid",
    "bayern munich": "Bayern Munich", "bayern münchen": "Bayern Munich",
    "borussia dortmund": "Dortmund", "dortmund": "Dortmund",
    "aston villa": "Aston Villa",
    "liverpool": "Liverpool",
    "lille": "Lille",
    "bayer leverkusen": "Leverkusen", "leverkusen": "Leverkusen",
    "feyenoord": "Feyenoord",
    "psv eindhoven": "PSV", "psv": "PSV",
    "benfica": "Benfica",
    "club brugge": "Club Brugge",
    "manchester city": "Man City", "man city": "Man City",
    "juventus": "Juventus",
    "monaco": "Monaco",
    "sporting cp": "Sporting CP",
    "celtic": "Celtic",
    "ac milan": "AC Milan", "milan": "AC Milan",
    "atalanta": "Atalanta",
    "brest": "Brest", "stade brestois": "Brest", "stade brestois 29": "Brest",
    "bayern": "Bayern Munich", "atlético de madrid": "Atlético Madrid",
    "fc bayern münchen": "Bayern Munich",
}


def canon(name: str) -> str | None:
    n = name.strip().lower()
    return TEAM_ALIASES.get(n)


def get_json(url: str, cache_name: str | None = None, sleep: float = 0.25):
    """GET a URL and parse JSON, caching the raw response under scripts/cache/."""
    if cache_name:
        p = CACHE / cache_name
        if p.exists():
            return json.loads(p.read_text())
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read().decode()
            break
        except Exception as e:  # network hiccup / rate limit
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
    time.sleep(sleep)
    if cache_name:
        (CACHE / cache_name).write_text(body)
    return json.loads(body)


def get_text(url: str, cache_name: str) -> str:
    p = CACHE / cache_name
    if p.exists():
        return p.read_text()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read().decode()
    p.write_text(body)
    return body
