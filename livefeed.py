"""Read the FIS live timing feed for one race: the start list, then times as they come in."""


def loads(b):
    """Decode the feed's PHP-serialized body."""
    def p(i):
        t = b[i:i + 1]
        if t == b"N":
            return None, i + 2
        if t in (b"i", b"d", b"b"):
            j = b.index(b";", i)
            return (float if t == b"d" else int)(b[i + 2:j]), j + 1
        if t == b"s":
            j = b.index(b":", i + 2)
            n = int(b[i + 2:j])
            return b[j + 2:j + 2 + n].decode("utf-8", "replace"), j + 4 + n
        if t == b"a":
            j = b.index(b":", i + 2)
            n, i, d = int(b[i + 2:j]), j + 2, {}
            for _ in range(n):
                k, i = p(i)
                d[k], i = p(i)
            return d, i + 1
        raise ValueError(f"unexpected feed data at {i}")
    return p(0)[0]


def parse(raw):
    """{'date', 'disc', 'starters': [code], 'names', 'runs': [{code: (status, ms or None)}]}"""
    raw = raw.strip()
    d = loads(raw[raw.index(b">") + 1:raw.rindex(b"</")])
    info = d["runinfo"][0][0]
    runs = []
    for r, entries in sorted((((d.get("startlist") or {}).get(0) or {}).get(0) or {}).items()):
        times, run = ((d.get("result") or {}).get(0) or {}).get(r) or {}, {}
        for i, e in (entries or {}).items():
            t = times.get(i)
            t = t.get(0) if isinstance(t, dict) else None
            # A disqualified racer keeps the status "finish" but gets text instead of a time.
            run[str(e[0])] = (e[2], t) if t is None or isinstance(t, int) else ("dsq", None)
        runs.append(run)
    return {"date": f"{info[2]}-{info[3]:02d}-{info[4]:02d}", "disc": d["raceinfo"][1],
            "starters": list(runs[0]) if runs else [], "runs": runs,
            "names": {str(r[0]): f"{r[2]} {r[1]}" for r in (d.get("racers") or {}).values()}}


def standing(feed, points, disc, floor, adder):
    """Order, race penalty and points so far, by the FIS formula. Needs two timed runs."""
    from forecast import F, MAX
    if len(feed["runs"]) < 2:
        return None
    done = sorted((t, c) for c, (s, t) in feed["runs"][1].items() if t and s == "finish")
    if len(done) < 10:
        return None
    cap = lambda c: min(points.get(c) or MAX[disc], MAX[disc])
    win = done[0][0]
    started = [c for c, (s, _) in feed["runs"][0].items() if s != "dns"]
    top = sorted((cap(c), t) for t, c in done if t <= done[9][0])[:5]
    pen = (sum(t[0] for t in top) + sum(sorted(map(cap, started))[:5])
           - sum((t / win - 1) * F[disc] for _, t in top)) / 10
    pen = max(pen, floor) + adder
    return {"penalty": round(pen, 2), "winner": win, "of": len(done),
            "place": {c: 1 + sum(x < t for x, _ in done) for t, c in done},
            "points": {c: round((t / win - 1) * F[disc] + pen, 2) for t, c in done}}
