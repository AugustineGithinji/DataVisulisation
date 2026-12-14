"""Build the "territory map" data: each quarter-finalist owns a share of Europe's
land area equal to its (normalised) chance of winning the 2024/25 Champions League.

How the territories are made
----------------------------
* Europe's land (Natural Earth 1:50m countries, Russia and Turkey left out) is
  projected to ETRS89 Lambert Azimuthal Equal-Area (EPSG:3035), so map area on the
  page is proportional to real area.
* Every club grows out from its home city. Land belongs to the club whose
  "distance / strength" is smallest (a multiplicatively weighted Voronoi
  diagram). This keeps every club's home city inside its own territory, and the
  borders are smooth circular arcs.
* For each 12-hour time step the strengths are tuned until each club's share of
  the land equals its win probability (to within 0.2 percentage points).
  Strengths are warm-started from the previous step so borders move smoothly.

Inputs : polymarket_winner_prices.csv, matches.csv (repo root)
Outputs: data/territories.json   GeoJSON, one feature per (frame, team)
         data/europe_land.json   GeoJSON country outlines (projected, km)
         data/clubs.csv          home city of each club (projected, km) + colour
         data/frames.csv         one row per frame: time, latest result, probabilities
         data/club_probs.csv     one row per (frame, club still in) with home position

Run:  pip install shapely pyproj pandas && python scripts/build_territories.py
"""
import json
import math
import urllib.request
from pathlib import Path

import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point, Polygon, box, mapping, shape
from shapely.ops import transform, unary_union

from common import CACHE, ROOT, UA

NE_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/"
          "geojson/ne_50m_admin_0_countries.geojson")
OUT = ROOT / "data"
OUT.mkdir(exist_ok=True)

START = pd.Timestamp("2025-04-08T00:00:00Z")   # morning of the first QF first legs
END = pd.Timestamp("2025-06-01T00:00:00Z")     # morning after the final

# Home city (lon, lat) and a team colour. Change colours here only.
CLUBS = {
    "PSG":           ((2.253, 48.841), "#0055A4"),   # Parc des Princes, Paris
    "Inter":         ((9.124, 45.478), "#111111"),   # San Siro, Milan
    "Arsenal":       ((-0.108, 51.555), "#EF0107"),  # Emirates, London
    "Barcelona":     ((2.123, 41.381), "#A50044"),   # Barcelona
    "Real Madrid":   ((-3.688, 40.453), "#6A3D9A"),  # Bernabéu, Madrid
    "Bayern Munich": ((11.625, 48.219), "#F28E2B"),  # Allianz Arena, Munich
    "Dortmund":      ((7.452, 51.493), "#FDE100"),   # Westfalenstadion, Dortmund
    "Aston Villa":   ((-1.885, 52.509), "#95BFE5"),  # Villa Park, Birmingham
}

TO_LAEA = Transformer.from_crs("EPSG:4326", "EPSG:3035", always_xy=True)


def proj(x, y, z=None):
    """lon/lat -> LAEA Europe in kilometres."""
    X, Y = TO_LAEA.transform(x, y)
    if hasattr(X, "__len__"):
        return [v / 1000 for v in X], [v / 1000 for v in Y]
    return X / 1000, Y / 1000


# ---------------------------------------------------------------- land outline
def load_land():
    path = CACHE / "ne_50m_admin_0_countries.geojson"
    if not path.exists():
        req = urllib.request.Request(NE_URL, headers={"User-Agent": UA})
        path.write_bytes(urllib.request.urlopen(req, timeout=60).read())
    world = json.loads(path.read_text(encoding="utf-8"))
    clip = box(-25, 34, 42, 71.5)   # mainland Europe + Iceland, no Svalbard/overseas
    countries = []
    for f in world["features"]:
        p = f["properties"]
        if p["CONTINENT"] != "Europe" or p["NAME"] in ("Russia",):
            continue
        g = shape(f["geometry"]).intersection(clip)
        if g.is_empty:
            continue
        g = transform(proj, g).simplify(2.0)   # km tolerance
        g = g.buffer(0)
        # drop specks smaller than 50 km^2 (keeps the file light)
        parts = [q for q in getattr(g, "geoms", [g]) if q.area > 50]
        if parts:
            countries.append((p["NAME"], unary_union(parts)))
    land = unary_union([g for _, g in countries]).buffer(0)
    return countries, land


# ------------------------------------------------------- weighted Voronoi cells
def regions(sites, w, land, bigbox):
    """Multiplicatively weighted Voronoi cells clipped to land.

    Point x belongs to club i if d(x, s_i) / w_i is the smallest. For a weaker club
    a against a stronger club b (k = w_a / w_b < 1) the set where a wins is the
    Apollonius disk with centre (a - k^2 b)/(1 - k^2) and radius k|a-b|/(1 - k^2).
    """
    names = list(sites)
    win_disk = {}   # (weak, strong) -> disk where weak beats strong
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            weak, strong = (a, b) if w[a] < w[b] else (b, a)
            k = w[weak] / w[strong]
            k = min(k, 0.99999)
            (ax, ay), (bx, by) = sites[weak], sites[strong]
            k2 = k * k
            cx, cy = (ax - k2 * bx) / (1 - k2), (ay - k2 * by) / (1 - k2)
            r = k * math.hypot(ax - bx, ay - by) / (1 - k2)
            win_disk[(weak, strong)] = disk(cx, cy, r, bigbox)
    out = {}
    for n in names:
        g = land
        for (weak, strong), d in win_disk.items():
            if weak == n:
                g = g.intersection(d)
            elif strong == n:
                g = g.difference(d)
            if g.is_empty:
                break
        out[n] = g
    return out


def disk(cx, cy, r, bigbox):
    """Disk as a polygon, accurate inside bigbox even when r is huge.

    With nearly equal strengths the disk becomes a near half-plane with a centre
    thousands of km away; then only the arc that faces the map is drawn, as a
    thin sector from the centre, so the border stays precise."""
    bx0, by0, bx1, by1 = bigbox.bounds
    corners = [(bx0, by0), (bx0, by1), (bx1, by0), (bx1, by1)]
    if r < 5000 or bigbox.contains(Point(cx, cy)):
        return Point(cx, cy).buffer(r, quad_segs=64)
    angles = [math.atan2(y - cy, x - cx) for x, y in corners]
    mid = math.atan2((by0 + by1) / 2 - cy, (bx0 + bx1) / 2 - cx)
    rel = [(a - mid + math.pi) % (2 * math.pi) - math.pi for a in angles]
    lo, hi = min(rel) - 0.01, max(rel) + 0.01
    n = 720
    arc = [(cx + r * math.cos(mid + lo + (hi - lo) * i / n),
            cy + r * math.sin(mid + lo + (hi - lo) * i / n)) for i in range(n + 1)]
    return Polygon([(cx, cy)] + arc)


def fit(sites, target, land, w0, bigbox, tol=0.002, max_iter=300):
    """Tune strengths so each club's land share matches its target share.

    The club with the highest strength owns everything "outside" the others, so
    its share is very sensitive. Updates are therefore damped (alpha), and the
    damping is tightened whenever a step makes the fit worse.
    """
    total = land.area
    names = list(sites)
    if len(names) == 2:
        return fit_two(sites, target, land, bigbox, tol)
    w, alpha, best = dict(w0), 0.3, None
    for it in range(max_iter):
        reg = regions(sites, w, land, bigbox)
        share = {n: reg[n].area / total for n in names}
        err = max(abs(share[n] - target[n]) for n in names)
        if best is None or err < best[0]:
            best = (err, dict(w), reg, share)
        elif err > 1.5 * best[0]:
            alpha *= 0.7
            w = dict(best[1])
        if err < tol:
            break
        w = {n: w[n] * (target[n] / max(share[n], 1e-6)) ** alpha for n in names}
        m = max(w.values())
        w = {n: v / m for n, v in w.items()}
    err, w, reg, share = best
    return reg, share, w, err, it


def fit_two(sites, target, land, bigbox, tol):
    """Two clubs left: one strength ratio to find, so bisect on it."""
    a, b = list(sites)
    lo, hi = math.log(1e-3), math.log(1e3)
    for it in range(60):
        mid = (lo + hi) / 2
        w = {a: math.exp(mid), b: 1.0}
        reg = regions(sites, w, land, bigbox)
        share = {n: reg[n].area / land.area for n in sites}
        err = abs(share[a] - target[a])
        if err < tol / 4:
            break
        if share[a] < target[a]:
            lo = mid
        else:
            hi = mid
    return reg, share, w, err, it


# ---------------------------------------------------------------- probabilities
def load_probs():
    p = pd.read_csv(ROOT / "polymarket_winner_prices.csv", parse_dates=["timestamp_utc"])
    p = p[p.team.isin(CLUBS)]
    wide = p.pivot_table(index="timestamp_utc", columns="team", values="price")
    wide = wide[(wide.index >= START) & (wide.index <= END)]
    # a club with no price after its last listed time has been knocked out
    wide = wide.ffill()
    last_seen = p.groupby("team").timestamp_utc.max()
    for t in CLUBS:
        wide.loc[wide.index > last_seen[t], t] = 0.0
    # the market keeps a tiny price for a few hours after a club is out; use the
    # result instead: a club is out 2.5 hours after the kick-off of the match
    # that knocked it out (covers extra time and penalties)
    m = pd.read_csv(ROOT / "matches.csv", parse_dates=["kickoff_utc"])
    m = m[m.stage.isin(["Quarter-final", "Semi-final", "Final"])]
    for r in m.itertuples():
        if r.stage != "Final" and r.leg != 2:
            continue
        loser = r.away if r.tie_winner == r.home else r.home
        if loser in CLUBS:
            wide.loc[wide.index >= r.kickoff_utc + pd.Timedelta(hours=2.5), loser] = 0.0
    wide = wide.fillna(0.0).clip(lower=0)
    return wide.div(wide.sum(axis=1), axis=0)


def latest_results(times):
    m = pd.read_csv(ROOT / "matches.csv", parse_dates=["kickoff_utc"])
    m = m[m.stage.isin(["Quarter-final", "Semi-final", "Final"])].sort_values("kickoff_utc")
    labels = []
    for t in times:
        done = m[m.kickoff_utc + pd.Timedelta(hours=2) <= t]
        if done.empty:
            labels.append(("Before the quarter-finals", ""))
            continue
        day = done.kickoff_utc.max().normalize()
        same_day = done[done.kickoff_utc.dt.normalize() == day]
        r = same_day.iloc[-1]
        stage = r.stage + ("" if r.stage == "Final" else f" leg {r.leg}")
        scores = "; ".join(f"{x.home} {x.home_goals}-{x.away_goals} {x.away}"
                           for x in same_day.itertuples())
        labels.append((stage, scores))
    return labels


def main():
    countries, land = load_land()
    minx, miny, maxx, maxy = land.bounds
    bigbox = box(minx - 1e4, miny - 1e4, maxx + 1e4, maxy + 1e4)
    sites = {n: proj(*ll) for n, (ll, _) in CLUBS.items()}

    probs = load_probs()
    labels = latest_results(probs.index)

    features, frame_rows = [], []
    w = {n: math.sqrt(probs.iloc[0][n]) for n in CLUBS}   # cold start
    for f, (t, row) in enumerate(probs.iterrows()):
        alive = {n: sites[n] for n in CLUBS if row[n] > 0}
        target = {n: row[n] for n in alive}
        if len(alive) == 1:
            n = next(iter(alive))
            reg, share, err = {n: land}, {n: 1.0}, 0.0
        else:
            w_alive = {n: max(w.get(n, 1e-3), 1e-3) for n in alive}
            reg, share, w_new, err, it = fit(alive, target, land, w_alive, bigbox)
            w.update(w_new)
        stage, scores = labels[f]
        frame_rows.append({"frame": f, "timestamp_utc": t.strftime("%Y-%m-%dT%H:%MZ"),
                           "date": t.strftime("%a %d %b %H:%M"), "stage": stage,
                           "scores": scores, "max_error_pp": round(err * 100, 2),
                           **{n: round(row[n], 4) for n in CLUBS}})
        for n, g in reg.items():
            if g.is_empty:
                continue
            g = g.simplify(2.5)
            gj = mapping(g)
            features.append({"type": "Feature",
                             "properties": {"frame": f, "team": n,
                                            "prob": round(row[n], 4),
                                            "share": round(share[n], 4)},
                             "geometry": round_coords(gj)})
        print(f"frame {f:3d} {t:%d %b %H:%M} err {err * 100:.2f}pp  {stage}")

    dump(OUT / "territories.json", {"type": "FeatureCollection", "features": features})
    dump(OUT / "europe_land.json", {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": n},
         "geometry": round_coords(mapping(g.simplify(3)))} for n, g in countries]})
    pd.DataFrame([{"team": n, "x": round(sites[n][0], 1), "y": round(sites[n][1], 1),
                   "lon": ll[0], "lat": ll[1], "colour": c}
                  for n, (ll, c) in CLUBS.items()]).to_csv(OUT / "clubs.csv", index=False)
    pd.DataFrame(frame_rows).to_csv(OUT / "frames.csv", index=False)
    # long form: one row per (frame, club still in), with the home city position
    long = [{"frame": r["frame"], "team": n, "prob": r[n],
             "x": round(sites[n][0], 1), "y": round(sites[n][1], 1)}
            for r in frame_rows for n in CLUBS if r[n] > 0]
    pd.DataFrame(long).to_csv(OUT / "club_probs.csv", index=False)


def round_coords(gj):
    def r(c):
        if isinstance(c[0], (int, float)):
            return [round(c[0]), round(c[1])]
        return [r(x) for x in c]
    return {"type": gj["type"], "coordinates": r(gj["coordinates"])}


def dump(path, obj):
    path.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
