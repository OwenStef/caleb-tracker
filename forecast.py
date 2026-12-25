"""Race and season forecasts by simulation. Standard library only.

Each racer's day is their list points plus random variation, or a failure to finish. The race
points and penalty then follow the FIS formula. Spreads and finish rates were fitted to
December 2026 races in the Northeast. Over 14 races that
month the 80% ranges held for 84% of finishers' places and 76% of their points.
"""
import math
import random

F = {"SL": 730, "GS": 1010}
SIGMA = {"SL": 11.5, "GS": 14.0}          # day-to-day spread, in points
# Chance of not finishing, for list points under 50, under 80, above. Women finished far more slaloms.
FAIL = {"M": {"SL": (0.38, 0.55, 0.68), "GS": (0.16, 0.39, 0.47)},
        "W": {"SL": (0.20, 0.32, 0.42), "GS": (0.16, 0.34, 0.42)}}
MAX = {"SL": 165.0, "GS": 220.0}
# College carnivals: more racers miss the second run or don't finish, and giant slalom scores are closer together.
# Fitted to 20 carnival races from January and February 2026.
CARNIVAL_FAIL = {"M": {"SL": (0.44, 0.71, 0.90), "GS": (0.36, 0.74, 0.95)},
                 "W": {"SL": (0.38, 0.54, 0.80), "GS": (0.26, 0.46, 0.72)}}
CARNIVAL_SIGMA = {"SL": 11.5, "GS": 11.2}
# A followed racer's chance of not finishing starts from OWN_FAIL, with the weight of PRIOR starts, and moves with
# their whole record. On 2,233 starts since 2024/25 this predicted better than using only the past year.
OWN_FAIL, PRIOR = {"M": {"SL": 0.48, "GS": 0.33}, "W": {"SL": 0.29, "GS": 0.25}}, 5
UNRANKED = 120.0                          # typical day for a racer with no points in the event
ADDER, MIN_PENALTY = 8.0, 23.0            # FIS and college races, 26th list 2026/27


def fail_rate(disc, pts, sex="M", carnival=False):
    a, b, c = (CARNIVAL_FAIL if carnival else FAIL)[sex][disc]
    return a if pts < 50 else b if pts < 80 else c


def race(disc, field, me, floor=MIN_PENALTY, adder=ADDER, sex="M", carnival=False, sims=3000, seed=1):
    """field: {code: list points or None} for every starter. me: {code: (list points, chance of not finishing,
    shift from list points)} for the racers of interest, all of them in field.
    Returns {code: [(place, points, penalty)]}; place and points are None when that racer doesn't finish."""
    rnd = random.Random(seed)
    gauss = rnd.gauss
    codes = list(field)
    listed = [min(field[c], MAX[disc]) if field[c] is not None else MAX[disc] for c in codes]
    level = [me[c][0] + me[c][2] if c in me else min(field[c], 150.0) if field[c] is not None else UNRANKED for c in codes]
    spread = (CARNIVAL_SIGMA if carnival else SIGMA)[disc]
    sig = [spread * max(1.0, x / 65) for x in level]
    fails = [me[c][1] if c in me else fail_rate(disc, x, sex, carnival) for c, x in zip(codes, level)]
    n, b = len(codes), sum(sorted(listed)[:5])
    who = {codes.index(c): c for c in me}
    out = {c: [] for c in me}
    for _ in range(sims):
        day = sorted((level[i] + gauss(0, sig[i]), i) for i in range(n) if rnd.random() >= fails[i])
        if len(day) < 5:
            continue
        best = day[0][0]
        top = sorted((listed[i], x) for x, i in day[:10])[:5]
        pen = max((sum(t[0] for t in top) + b - sum(x - best for _, x in top)) / 10, floor) + adder
        left = dict(who)
        for k, (x, i) in enumerate(day):
            if i in left:
                out[left.pop(i)].append((k + 1, x - best + pen, pen))
        for c in left.values():
            out[c].append((None, None, pen))
    return out


def pct(values, q):
    v = sorted(values)
    return v[min(len(v) - 1, int(q * len(v)))]


def summary(sim, disc, official):
    done = [s for s in sim if s[0]]
    places, pts, pens = [s[0] for s in done], [s[1] for s in done], [s[2] for s in sim]
    pen = pct(pens, .5)
    groups = []
    for lo, hi in ((1, 5), (6, 10), (11, 15), (16, 20), (21, 30), (31, 45)):
        g = [p for k, p, _ in done if lo <= k <= hi]
        if len(g) >= 25:
            groups.append({"place": f"{lo}–{hi}", "chance": round(len(g) / len(sim), 3), "points": round(pct(g, .5), 1)})
    return {"finish": round(len(done) / len(sim), 2),
            "place": [pct(places, q) for q in (.1, .5, .9)],
            "points": [round(pct(pts, q), 1) for q in (.1, .5, .9)],
            "penalty": round(pen, 1),
            "beat": round(sum(p < official for p in pts) / len(sim), 3),
            # How far behind the winner still scores better than the current list figure, as a share of the winner's time.
            "gap": round(max(0.0, (official - pen) / F[disc]), 5),
            "groups": groups}


def list_points(official, scores, best_of=3):
    if len(scores) < best_of:
        return official
    return min(official, sum(sorted(scores)[:best_of]) / best_of)


def season(official, scores, sims, seed=2):
    """sims: one race() result per remaining race, in order. Chance the list has improved after each."""
    rnd, runs = random.Random(seed), 4000
    better, finals = [0] * len(sims), []
    for _ in range(runs):
        s = list(scores)
        for k, sim in enumerate(sims):
            p = rnd.choice(sim)[1]
            if p is not None:
                s.append(p)
            now = list_points(official, s)
            better[k] += now < official - 0.005
        finals.append(now if sims else list_points(official, s))
    return {"improve": [round(b / runs, 3) for b in better],
            "final": [round(pct(finals, q), 1) for q in (.1, .5, .9)]}


def needed(official, scores, best_of=3):
    """Average needed from the next 1, 2 or 3 scoring results to beat the current list figure."""
    s, out = sorted(scores), []
    for k in range(1, best_of + 1):
        keep = s[:best_of - k]
        if len(keep) + k < best_of:
            continue
        average = math.floor((official - 0.01) * 10 * best_of / k - sum(keep) * 10 / k) / 10
        if average >= MIN_PENALTY - ADDER:  # below the lowest penalty there is, no result can do it
            out.append({"races": k, "average": average})
    return out
