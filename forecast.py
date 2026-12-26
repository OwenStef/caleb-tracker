"""Race and season forecasts by simulation. Standard library only.

Each racer's day is their list points plus random variation, or a failure to finish. The race points and
penalty then follow the FIS formula. The numbers below were back-tested on 471 races from November 2024 to
December 2026, using only the points list and results known before each race. They were chosen on 2024/25 and
kept only where they also did better on the races after it, then refitted on all of them.
"""
import math
import random

F = {"SL": 730, "GS": 1010}
SPREAD = {"SL": (5.0, 0.18), "GS": (5.0, 0.20)}   # day-to-day spread: a fixed part, plus a share of the racer's points
SKEW = 1.5                                        # bad days are further from normal than good ones
MAX = {"SL": 165.0, "GS": 220.0}
UNRANKED = 120.0                                  # typical day for a racer with no points in the event
ADDER, MIN_PENALTY = 8.0, 23.0                    # FIS and college races, 26th list 2026/27
STRETCH = {"UNI": 1.1, "NAC": 1.25}               # gaps to the winner run larger in college and NorAm races
# Racers get better against today's list as the season goes on: points gained a month or more ahead.
EASE = {"FIS": 3.5, "UNI": 1.5}
# Logistic model of not finishing, including not qualifying for the second run; see fail_rate for the terms.
MISS = [-1.486, 1.475, -0.561, -0.681, -0.203, -0.551, -0.409, 0.31, 0.364, 0.104, 0.382, 1.721, 0.584, 1.173, -0.321, -0.006]
# A followed racer's own record is pulled toward OWN_FAIL, with the weight of PRIOR starts, then joined with the model.
OWN_FAIL, PRIOR = {"M": {"SL": 0.48, "GS": 0.33}, "W": {"SL": 0.29, "GS": 0.25}}, 5
# How the two are joined, as log odds: constant, own record, model. A plain average gave racers who often miss too good a chance.
JOIN = (0.229, 0.734, 0.697)

# Logistic model of being in the top 30 after run 1, which start run 2 in reverse order; see flip for the terms.
FLIP = (-0.405, -1.663, 0.904, -0.313, -0.554, -0.266, -0.103)
SHORT = {2: 1.2, 1: 1.44}   # what the June base list multiplies the average by when there are fewer than 3 results
SWING = 0.11                # how much a racer's level can shift by June, as a share of the list points


def fail_rate(disc, pts, rank, sex="M", kind="FIS"):
    """Chance of not finishing. rank: place in the field by points, from 0 (best) to 1. kind: FIS, UNI or NAC."""
    x = min(pts, 120.0) / 50 if pts is not None else 2.6
    uni, nac, gs, w = kind == "UNI", kind == "NAC", disc == "GS", sex == "W"
    terms = (1, x, x * x, uni, nac, gs, w, gs * w, uni * gs, uni * w, nac * gs, rank, rank * uni, rank * nac, rank * gs, x * gs)
    return 1 / (1 + math.exp(-sum(a * b for a, b in zip(MISS, terms))))


def join(own, model):
    """Chance of not finishing for a racer with their own record."""
    odds = [math.log(p / (1 - p)) for p in (min(.95, max(.05, x)) for x in (own, model))]
    return 1 / (1 + math.exp(-(JOIN[0] + JOIN[1] * odds[0] + JOIN[2] * odds[1])))


def below(u):
    """For a day's skewed variation y: the chance that y < u, and the average of u - y when it is, else 0."""
    normal = lambda z: math.erfc(-z / math.sqrt(2)) / 2
    p = normal(u)
    chance = max(0.0, p - math.exp(min(700, .5 / SKEW ** 2 - u / SKEW)) * normal(u - 1 / SKEW))
    return chance, max(0.0, u * p + math.exp(-u * u / 2) / math.sqrt(2 * math.pi) - SKEW * chance)


def race(disc, field, me, floor=MIN_PENALTY, adder=ADDER, sex="M", kind="FIS", ahead=0, sims=3000, seed=1):
    """field: {code: list points or None} for every starter. me: {code: (list points, own share of races not
    finished, shift from list points)} for the racers of interest, all of them in field. ahead: days until the race.
    Returns ({code: [(place, points, penalty)]}, {code: odds}). Place and points are None when that racer doesn't
    finish. odds holds the chance of scoring below the list points, and by how much on average, counting misses as 0.
    """
    rnd = random.Random(seed)
    gauss, chance, expo = rnd.gauss, rnd.random, rnd.expovariate
    codes = list(field)
    listed = [min(field[c], MAX[disc]) if field[c] is not None else MAX[disc] for c in codes]
    level = [me[c][0] + me[c][2] if c in me else min(field[c], 150.0) if field[c] is not None else UNRANKED for c in codes]
    a, share = SPREAD[disc]
    size = math.sqrt(1 + SKEW * SKEW)
    sig = [(a + share * x) / size for x in level]
    order = {c: k / len(codes) for k, c in enumerate(sorted(codes, key=lambda c: 999 if field[c] is None else field[c]))}
    fails = [fail_rate(disc, field[c], order[c], sex, kind) for c in codes]
    who = {i: c for i, c in enumerate(codes) if c in me}
    for i, c in who.items():
        fails[i] = join(me[c][1], fails[i])
    ease, stretch = EASE.get(kind, 0) * min(1, max(0, ahead) / 30), STRETCH.get(kind, 1.0)
    n, b, middle = len(codes), sum(sorted(listed)[:5]), SKEW * math.log(2)
    out, wins, gains, runs = {c: [] for c in me}, dict.fromkeys(me, 0.0), dict.fromkeys(me, 0.0), 0
    for _ in range(sims):
        day = sorted((level[i] + sig[i] * (gauss(0, 1) + SKEW * expo(1) - middle), i) for i in range(n) if chance() >= fails[i])
        if len(day) < 5:
            continue
        runs += 1
        best = day[0][0]
        top = sorted((listed[i], x) for x, i in day[:10])[:5]
        pen = max((sum(t[0] for t in top) + b - sum(x - best for _, x in top)) / 10, floor) + adder
        left = dict(who)
        for k, (x, i) in enumerate(day):
            if i in left:
                c = left.pop(i)
                points = max(0.0, x - ease - best) * stretch + pen
                out[c].append((k + 1, points, pen))
        if runs % 5 == 0:  # exact odds given how everyone else did, so races can be ranked without noise
            for i, c in who.items():
                others = day[1][0] if day[0][1] == i else best
                room = (me[c][0] - pen) / stretch
                if room > 0:
                    lo, hi = [(others + ease + r - level[i]) / sig[i] + middle for r in (0, room)]
                    wins[c] += (1 - fails[i]) * below(hi)[0]
                    gains[c] += (1 - fails[i]) * stretch * sig[i] * (below(hi)[1] - below(lo)[1])
        for c in left.values():
            out[c].append((None, None, pen))
    looks = max(1, runs // 5)
    return out, {c: (wins[c] / looks, gains[c] / looks) for c in me}


def pct(values, q):
    v = sorted(values)
    return v[min(len(v) - 1, int(q * len(v)))]


def summary(sim, odds, disc, official):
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
            "beat": round(odds[0], 4),
            # Points below the list figure this start is worth on average, counting starts that don't get there as 0.
            "worth": round(odds[1], 3),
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


def refill(field):
    """The field with everyone who has no points now given the points of a typical racer who has."""
    listed, gone = sorted(p for p in field.values() if p is not None), [c for c, p in field.items() if p is None]
    if not listed:
        return field
    return {**field, **{c: listed[int((k + .5) / len(gone) * len(listed))] for k, c in enumerate(gone)}}


def start(field, code, kind):
    """Place in the start order: [likeliest] or, for the group that is drawn or seeded by standings, [first, last].
    None for NorAm races, which are seeded by cup standings."""
    if kind == "NAC":
        return None
    mine, top = field[code], 20 if kind == "UNI" else 15
    place = 1 + sum(p is not None and p < mine for p in field.values())
    return [place] if place > top else [1, min(top, len(field))]


def flip(disc, field, code, own, sex="M", kind="FIS"):
    """Chance of being in the top 30 after run 1, counting not finishing as no. None for fields too small to tell."""
    if len(field) < 40:
        return None
    points = sorted(MAX["SL"] if p is None else min(p, MAX[disc]) for p in field.values())
    mine, line = min(field[code], 200.0), points[37]
    ahead = sum(p is not None and p < mine for p in field.values())
    miss = join(own, fail_rate(disc, mine, ahead / len(field), sex, kind))
    z = (mine - line) / (5 + .19 * line)
    terms = (1, z, min(0, z), math.log(min(ahead + 1, 150) / 35), math.log(miss / (1 - miss)), disc == "GS", sex == "W")
    return 1 / (1 + math.exp(-sum(a * b for a, b in zip(FLIP, terms))))


def base(scores):
    """Points on the next June base list, which counts only this season's results. None without any."""
    s = sorted(scores)[:3]
    return sum(s) / len(s) * SHORT.get(len(s), 1) if s else None


def june(official, scores, planned, others, starts, seed=3):
    """The June base list after a number of further starts. planned and others: one race() result per race on the
    schedule, and per race that might be entered. Planned races are used first."""
    rnd, finals, enough, runs = random.Random(seed), [], 0, 4000
    for _ in range(runs):
        races = rnd.sample(planned, min(starts, len(planned)))
        left = starts - len(races)
        races += rnd.sample(others, left) if left <= len(others) else rnd.choices(others or planned, k=left)
        shift = rnd.gauss(0, SWING) * official
        s = list(scores) + [max(0.0, p + shift) for x in races if (p := rnd.choice(x)[1]) is not None]
        enough += len(s) >= 3
        if s:
            finals.append(base(s))
    return {"enough": round(enough / runs, 3), "starts": starts,
            "range": [round(pct(finals, q), 1) for q in (.1, .5, .9)] if finals else None}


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
