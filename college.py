"""Compare each racer with similar college racers of the past. Standard library only.

locked/college holds a finished study of 1,363 college racers, so its averages stay fixed. A new result changes
only the racer's own current figure. Points are on the study's scale: what a world rank was worth in July 2025.
"""
import math
import statistics

STUDY = {}


def use(study):
    """The study is locked, so update.py hands it over once it is open."""
    STUDY.update(study)


def compare(key, before, now, season, code):
    """season: college year 1 to 4, or 0 for the season before college. key: sex and event, such as MSL."""
    if season:
        pairs = [(p[1], p[1 + season]) for p in STUDY["peers"][key]
                 if len(p) > 1 + season and p[1] and p[1 + season] and p[0] != code]
    else:
        pairs = STUDY["before_college_year"][key]
    gains = [b - n for b, n in pairs if abs(math.log(b / before)) < 0.15]
    out = {"before": before, "now": round(now, 1), "gain": round(before - now, 1), "similar": len(gains)}
    if len(gains) >= 20:
        out.update(typical=round(statistics.median(gains), 1),
                   better_than=round(100 * sum(g < before - now for g in gains) / len(gains)))
    return out


def racer(who, points, men_or_women):
    """The last full season as the study has it, and this season so far from the current estimated points."""
    done = STUDY["racers"].get(who["code"])
    if not done:
        return None
    out = {"seasons": done["college_seasons"], "basis": done["basis"], "reason": done.get("reason"), "last": {}, "so_far": {}}
    for d in ("SL", "GS"):
        old, p = done.get(d) or {}, points.get(d)
        if old.get("gain") is not None:
            out["last"][d] = {"before": old["before"], "now": old["now"], "gain": old["gain"], "similar": old["similar"],
                              "typical": old["typical_gain"], "better_than": old["improved_more_than_pct"]}
        # The first college season starts from last season's end; later ones still count from before college.
        years = done["college_seasons"] or 0
        season = years + 1 if who["carnivals"] or years else 0
        start = old.get("before") if years else old.get("now")
        if not p or not start or season > 4:
            continue
        scale = STUDY["scale"][who["sex"] + d]
        rank = 1 + sum(v[d] < p["projected"] for v in men_or_women.values() if d in v)
        out["so_far"][d] = {**compare(who["sex"] + d, start, scale[min(rank, len(scale)) - 1], season, who["code"]), "season": season}
    return out


def line(code):
    """Share of similar racers this one had improved more than at the end of last season, for the overview."""
    done = STUDY["racers"].get(code) or {}
    return {d: done[d]["improved_more_than_pct"] for d in ("SL", "GS")
            if done.get(d) and done[d].get("improved_more_than_pct") is not None}


def study():
    return {k: STUDY[k] for k in ("trends", "findings", "method")}
