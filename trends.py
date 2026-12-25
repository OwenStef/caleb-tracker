"""Patterns in the results, for each racer and for everyone followed here. Standard library only.

Points are compared without the 8 that FIS has added to college and FIS races since 2025/26, so seasons line
up. Within a season, a score counts as better or worse than that racer's own median in that event.
"""
import datetime as dt
import math
import re
import statistics

CUPS = {"WC", "WSC", "OWG", "WJC", "EC", "NAC", "SAC", "ANC", "FEC"}   # levels without the added 8
MIN = 5                                                                # results needed on each side


def season(date):
    return int(date[:4]) + (date[5:7] >= "07")


def plain(r):
    """Points without the category adder. The athlete page leaves the adder out up to 2025/26."""
    if r["bio"] is None:
        return None
    return round(r["bio"] - 8, 2) if season(r["date"]) >= 2027 and r["cat"] not in CUPS else r["bio"]


def starts(results):
    """Slalom and giant slalom starts, oldest first, with what the comparisons need."""
    out, last = [], None
    for r in reversed(results):
        if r["disc"] not in ("SL", "GS") or r["pos"].startswith("DNS"):
            continue
        day = dt.date.fromisoformat(r["date"])
        x = {**r, "s": season(r["date"]), "month": day.month, "score": plain(r), "ok": r["points"] is not None or r["pos"].isdigit(),
             "gap": (day - last["day"]).days if last else None, "after_miss": bool(last) and not last["ok"], "day": day}
        out.append(x)
        last = x
    for key in {(x["s"], x["disc"]) for x in out}:
        same = [x for x in out if (x["s"], x["disc"]) == key and x["score"] is not None]
        for x in same:
            x["rel"] = x["score"] - statistics.median(y["score"] for y in same) if len(same) > 3 else None
    pens = [x["penalty"] for x in out if x.get("penalty")]
    mid = statistics.median(pens) if pens else 0
    for x in out:
        x["strong"] = bool(x.get("penalty")) and x["penalty"] < mid
    return out


# name, which starts are in the group, and whether points can be compared (a strong field lowers them by itself)
SPLITS = [
    ("Early season, through December", lambda x: x["month"] > 6, True),
    ("January", lambda x: x["month"] == 1, True),
    ("February", lambda x: x["month"] == 2, True),
    ("March and April", lambda x: x["month"] in (3, 4), True),
    ("The day after another race", lambda x: x["gap"] in (0, 1), True),
    ("After a week or more off", lambda x: x["gap"] is not None and 7 <= x["gap"] < 120, True),
    ("Right after not finishing", lambda x: x["after_miss"], True),
    ("College races", lambda x: x["cat"] == "UNI", True),
    ("Strong fields", lambda x: x["strong"], False),
    ("Slalom rather than giant slalom", lambda x: x["disc"] == "SL", False),
]


def two_sided(z):
    return math.erfc(abs(z) / math.sqrt(2))


def compare(a, b):
    """Difference of means and its rough p value (Welch, with a small-sample allowance)."""
    if min(len(a), len(b)) < MIN:
        return None
    va, vb = statistics.variance(a) / len(a), statistics.variance(b) / len(b)
    if va + vb == 0:
        return None
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1) or 1e-9)
    z = (statistics.mean(a) - statistics.mean(b)) / math.sqrt(va + vb)
    return statistics.mean(a) - statistics.mean(b), two_sided(z * (1 - 1 / (4 * df)) / math.sqrt(1 + z * z / (2 * df)))


def strength(p):
    return "clear" if p < .01 else "possible" if p < .05 else "none"


def effects(xs):
    out = []
    for name, pick, points in SPLITS:
        a, b = [x for x in xs if pick(x)], [x for x in xs if not pick(x)]
        for kind, value in (("points", lambda x: x.get("rel")), ("finish", lambda x: float(x["ok"]))):
            if kind == "points" and not points:
                continue
            va, vb = [[v for x in g if (v := value(x)) is not None] for g in (a, b)]
            c = compare(va, vb)
            if c:
                out.append({"name": name, "kind": kind, "diff": round(c[0], 3 if kind == "finish" else 1),
                            "with": round(statistics.mean(va), 2), "without": round(statistics.mean(vb), 2),
                            "n": len(va), "strength": strength(c[1])})
    runs = [x["run1"] - x["run2"] for x in xs if x.get("split")]
    if len(runs) >= 2 * MIN:
        up, down = sum(r > 0 for r in runs), sum(r < 0 for r in runs)
        p = two_sided((abs(up - down) - 1) / math.sqrt(up + down)) if up != down else 1
        out.append({"name": "Second run against first", "kind": "runs", "diff": round(statistics.mean(runs), 1), "up": up,
                    "down": down, "n": len(runs), "strength": strength(p)})
    return out


def table(xs):
    """One row per season and event."""
    out = []
    for s, d in sorted({(x["s"], x["disc"]) for x in xs}, key=lambda k: (-k[0], k[1] != "SL")):
        g = [x for x in xs if (x["s"], x["disc"]) == (s, d)]
        pts = sorted(x["score"] for x in g if x["score"] is not None)
        place = [int(x["pos"]) / x["of"] for x in g if x["pos"].isdigit() and x.get("of")]
        out.append({"season": f"{s - 1}/{s % 100:02d}", "disc": d, "starts": len(g), "finished": sum(x["ok"] for x in g),
                    "best3": round(sum(pts[:3]) / 3, 1) if len(pts) > 2 else None,
                    "median": round(statistics.median(pts), 1) if pts else None,
                    "place": round(statistics.median(place), 2) if place else None})
    return out


def venues(xs):
    out = {}
    for x in xs:
        name = x["place"].split("/")[0].replace("Mittersill ", "").replace("Canon Mountainr", "Cannon Mountain")
        name = re.sub(r" (Ski and Resort|Resort|Mountain|Ski Area|College Snow Bowl)\b", "", name)
        out.setdefault(name.strip(" 0123456789"), []).append(x)
    rows = []
    for name, g in out.items():
        rel = [x["rel"] for x in g if x.get("rel") is not None]
        if len(g) >= MIN:
            rows.append({"place": name, "starts": len(g), "finished": sum(x["ok"] for x in g),
                         "against": round(statistics.mean(rel), 1) if len(rel) > 2 else None})
    return sorted(rows, key=lambda v: (v["against"] is None, v["against"]))


def racer(results):
    xs = starts(results)
    return {"seasons": table(xs), "effects": effects(xs), "venues": venues(xs),
            "scores": [[x["date"], x["disc"], x["score"], x["place"], x["pos"], x.get("of")] for x in xs if x["score"] is not None]}


def season_line(results, since):
    xs = [x for x in starts(results) if x["date"] >= since]
    return {"starts": len(xs), "finished": sum(x["ok"] for x in xs)}


def group(everyone):
    """The same comparisons across all racers. Each racer counts once, so nobody's long history dominates."""
    mine = [effects(starts(r)) for r in everyone.values()]
    out = []
    for name, kind in dict.fromkeys((e["name"], e["kind"]) for es in mine for e in es):
        d = [e["diff"] for es in mine for e in es if (e["name"], e["kind"]) == (name, kind)]
        if len(d) < 8:
            continue
        t = statistics.mean(d) / (statistics.stdev(d) / math.sqrt(len(d)))
        p = two_sided(t * (1 - 1 / (4 * (len(d) - 1))) / math.sqrt(1 + t * t / (2 * (len(d) - 1))))
        out.append({"name": name, "kind": kind, "diff": round(statistics.mean(d), 3 if kind == "finish" else 1),
                    "racers": len(d), "agree": sum(v * statistics.mean(d) > 0 for v in d), "strength": strength(p)})
    return out
