"""Racers Caleb should measure himself against. Standard library only.

Everyone who starts the same races is scored on how often they meet, how close their points are, and age. The
target is someone about 5 points better in both events. Anyone who was level a year ago and has pulled ahead gets
extra credit. The best few join the locked list of benchmarks, with the date in "benchmark", so they stay apart from
the favorites chosen by hand. locked/meets holds the shared races and a monthly copy of the points of everyone in them.
"""
import datetime as dt
import re

WHO = "caleb-stefanakos"
MOST, PER_RUN = 8, 2          # benchmarks at once, and how many can join in one update
ENOUGH, MEETINGS = 3.0, 8     # lowest score that qualifies, and fewest races together in a year


def level(points, code):
    """Average of slalom and giant slalom points."""
    p = points.get(code) or {}
    return (p["SL"] + p["GS"]) / 2 if "SL" in p and "GS" in p else None


def remember(meets, points, today):
    """Keep one copy a month of the points of everyone met, for a little over a year."""
    copies = meets.setdefault("lists", {})
    copies.setdefault(today[:7], {c: [p.get("SL"), p.get("GS")] for c in meets["people"] if (p := points.get(c))})
    for month in sorted(copies)[:-15]:
        del copies[month]


def year_ago(meets, today):
    aim = f"{int(today[:4]) - 1}{today[4:7]}"
    month = max((m for m in meets.get("lists", {}) if m <= aim), default=None)
    return {c: dict(zip(("SL", "GS"), v)) for c, v in meets["lists"][month].items() if None not in v} if month else {}


def rank(meets, points, me, born, today):
    """Everyone worth a look, best first. ahead is in points: positive means better than Caleb."""
    since = str(dt.date.fromisoformat(today) - dt.timedelta(365))
    races = [r for r in meets["races"].values() if r["date"] >= since and me in r["starts"]]
    before, mine, out = year_ago(meets, today), level(points, me), []
    if mine is None:
        return out
    for code, (name, fis_id, year) in meets["people"].items():
        theirs = level(points, code)
        # Adults only, within two years of the same age: nobody asked for a page here, so no juniors.
        if code == me or theirs is None or not year or abs(year - born) > 2 or int(today[:4]) - year < 19:
            continue
        met = [r for r in races if code in r["starts"]]
        ahead = mine - theirs
        if len(met) < MEETINGS or not -2 <= ahead <= 15:
            continue
        gaps = {d: round(points[me][d] - points[code][d], 1) for d in ("SL", "GS")}
        then = level(before, me) - level(before, code) if level(before, me) and level(before, code) else None
        climbed = then is not None and then <= 5 and ahead - then >= 5
        both = [r["places"] for r in met if me in r["places"] and code in r["places"]]
        out.append({"code": code, "id": fis_id, "name": name, "born": year, "met": len(met),
                    "college": sum(r["cat"] == "UNI" for r in met), "ahead": round(ahead, 1), "gaps": gaps,
                    "then": None if then is None else round(then, 1), "climbed": climbed,
                    "both": len(both), "beat": sum(p[me] < p[code] for p in both),
                    "score": round(min(len(met), 24) / 4 - abs(ahead - 5) / 1.5 - abs(gaps["SL"] - gaps["GS"]) / 6
                                   + 1 - abs(year - born) / 2 + 3 * climbed, 2)})
    return sorted(out, key=lambda x: -x["score"])


def choose(ranked, racers, today):
    """(racers to add, slugs to drop). When the list is full, a much better candidate replaces one that has faded."""
    have, score = {r["code"] for r in racers}, {x["code"]: x["score"] for x in ranked}
    current = sorted((r for r in racers if r.get("benchmark")), key=lambda r: score.get(r["code"], -99))
    add, drop = [], []
    for x in ranked:
        if len(add) == PER_RUN or x["score"] < ENOUGH:
            break
        if x["code"] in have:
            continue
        if len(current) - len(drop) + len(add) >= MOST:
            weakest = current[len(drop)] if len(drop) < len(current) else None
            if not weakest or score.get(weakest["code"], -99) > min(ENOUGH, x["score"] - 2):
                break
            drop.append(weakest["slug"])
        add.append(x)
    return add, drop


def tidy(name):
    """STEFANAKOS Caleb, as results pages write it, to Caleb Stefanakos."""
    words = name.split()
    last = [w for w in words if w == w.upper() and len(w) > 1]
    first = [w for w in words if w not in last]
    return " ".join(first + [w.title() for w in last])


def team(club):
    """The school in an athlete's club entry, or nothing if the club isn't one."""
    club = re.sub(r"\s*(Alpine )?(Ski Team|Skiing|Ski)$", "", club or "").strip()
    return club if re.search(r"College|University", club) else ""
