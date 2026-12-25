"""Refresh data.json and caleb.ics from the FIS and Bates sites. Standard library only.

If a source fails or looks wrong, the last good data is kept and the run exits 1.
"""
import concurrent.futures, csv, datetime as dt, html, io, json, pathlib, re, statistics, sys, urllib.error, urllib.request
import zoneinfo

import forecast, livefeed

HERE = pathlib.Path(__file__).parent
FIS_ID, FIS_CODE = "263517", "6533896"
FIS = "https://www.fis-ski.com/DB/general/"
BIO = FIS + f"athlete-biography.html?sectorcode=AL&competitorid={FIS_ID}&type="
BATES = "https://gobatesbobcats.com/sports/alpine-skiing/schedule/2027"
LIVE = "https://bullitttiming.com/live"
SEASON_START = "2026-07-01"
DISC = {"Slalom": "SL", "Giant Slalom": "GS", "Downhill": "DH", "Super G": "SG"}
NAMES = {"SL": "slalom", "GS": "giant slalom", "DH": "downhill", "SG": "super-G"}
# 2026/27 rule: a list uses this many of the season's best results, if better than the base list.
BEST_OF = {"SL": 3, "GS": 3}
# FIS calendar entries for this season's carnivals.
EVENTS = {"Bates": "63734", "Saint Michael's": "63720", "Dartmouth": "63430", "UVM": "63663",
          "Middlebury": "63632", "Colby": "63731"}
# Last season's race whose field stands in until the start list is out (dates of races Caleb entered).
STAND_IN = {("Bates", "GS"): "2026-01-17", ("Bates", "SL"): "2026-01-16",
            ("Saint Michael's", "GS"): "2026-01-22", ("Saint Michael's", "SL"): "2026-01-23",
            ("Dartmouth", "GS"): "2026-01-30", ("Dartmouth", "SL"): "2026-01-31",
            ("UVM", "GS"): "2026-02-05", ("UVM", "SL"): "2026-02-06",
            ("Middlebury", "GS"): "2026-02-20", ("Middlebury", "SL"): "2026-02-21",
            ("Colby", "GS"): "2026-02-20", ("Colby", "SL"): "2026-02-21"}
# Recent fields that stand in for other races' start lists (dates of races Caleb entered).
OPEN_STAND_IN = {"SL": "2026-12-22", "GS": "2026-12-20"}
# New England and New York hills, as the FIS calendar spells them.
HILLS = re.compile("Proctor|Burke|Waterville|Okemo|Sunday River|Sugarloaf|Stowe|Smugg|Sugarbush|Stratton|Killington|Pico"
                   "|Cannon|Cranmore|Attitash|Wildcat|Loon|Gunstock|Sunapee|Pats Peak|Dartmouth|Saskadena|Suicide|Whaleback"
                   "|Middlebury|Bromley|Mount Snow|Mad River|Cochran|Jiminy|Berkshire East|Wachusett|Whiteface|Gore|West Mountain"
                   "|Titcomb|Black Mountain|Shawnee Peak|Pleasant Mountain|Mount Abram|Mt\\.? Abram")
LEVELS = {"FIS": "FIS race", "UNI": "College race", "CHL": "FIS Challenge League", "NAC": "NorAm Cup",
          "ENL": "Entry League", "NJR": "Junior race"}
LIKELY = ("FIS", "UNI", "CHL")
FLOOR = {"FIS Challenge League": 40.0}    # minimum race penalty where it isn't the usual 23
SOON = 21                                 # days ahead that unconfirmed races enter the calendar feed
EASTERN = zoneinfo.ZoneInfo("America/New_York")


def get(url, raw=False):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; race-tracker)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
        return data if raw else data.decode("utf-8", "replace")


def cells(row):
    """Text of each innermost div, in order."""
    row = re.sub(r"(?s)<!--.*?-->", "", row)
    return [html.unescape(c).strip() for c in re.findall(r"<div[^>]*>([^<]*)</div>", row)]


def rows(page):
    return re.findall(r'(?s)<a class="table-row[^"]*".*?</a>', page)


def parse_results(page):
    out = []
    for row in rows(page):
        rid, c = re.search(r"raceid=(\d+)", row), cells(row)
        date = next((x for x in c if re.fullmatch(r"\d\d-\d\d-\d{4}", x)), None)
        disc = next((DISC[x] for x in c if x in DISC), None)
        if not (rid and date and disc):
            continue
        d, m, y = date.split("-")
        after = c[len(c) - 1 - c[::-1].index(next(k for k, v in DISC.items() if v == disc)) + 1:]
        pos = after[0] if after else ""
        pts = next((float(x) for x in after[1:] if re.fullmatch(r"\d+\.\d\d", x)), None)
        out.append({"id": rid[1], "date": f"{y}-{m}-{d}", "place": c[c.index(date) + 1], "disc": disc,
                    "pos": pos, "points": pts,
                    "url": FIS + f"results.html?sectorcode=AL&competitorid={FIS_ID}&raceid={rid[1]}"})
    return out


def parse_race(page, points=None, disc=None):
    """Finishers, Caleb's gap and points, and the race penalty (the winner's points).

    The last number in a row is the points that count for the list. It includes the category
    adder (8 for college and FIS races), which the athlete page leaves out for 2025/26.
    """
    out = {"of": 0, "behind": None, "penalty": None, "points": None}
    over = []
    for row in rows(page):
        c = cells(row)
        times = [x for x in c if re.fullmatch(r"(\d+:)?\d+\.\d\d", x)]
        if "competitorid=" not in row or not c or not c[0].isdigit() or not times:
            continue
        out["of"] += 1
        code = next((x for x in c if points and re.fullmatch(r"\d{5,8}", x) and x in points), None)
        if code and code != FIS_CODE and points[code].get(disc) and ":" not in times[-1]:
            over.append(float(times[-1]) - points[code][disc])
        if c[0] == "1" and out["penalty"] is None and ":" not in times[-1]:
            out["penalty"] = float(times[-1])
        if FIS_CODE in c:
            out["behind"] = next((x for x in c if x.startswith("+")), None)
            out["points"] = float(times[-1]) if ":" not in times[-1] else None
    out["par"] = round(statistics.median(over), 1) if len(over) > 9 else None
    return out


def starters(page):
    """FIS codes of everyone on a results page, in page order."""
    codes = []
    for row in rows(page):
        code = next((x for x in cells(row) if re.fullmatch(r"\d{5,8}", x)), None)
        if "competitorid=" in row and code and code not in codes:
            codes.append(code)
    return codes


def clock(hhmm):
    return dt.time.fromisoformat(hhmm).strftime("%-I:%M %p")


def parse_event(page):
    """Men's races of one FIS event: [{date, disc, codex, id}]"""
    page = re.sub(r"(?s)<!--.*?-->", "", page)
    page = page[page.index('id="eventdetailscontent"'):]
    out = []
    for row in re.split(r'<div class="table-row reset-padding', page)[1:]:
        date, rid = re.search(r'data-date="(\d{4}-\d\d-\d\d)"', row), re.search(r"raceid=(\d+)", row)
        words = [w.strip() for w in re.sub(r"<[^>]+>", "|", row).split("|") if w.strip()]
        disc, codex = next((DISC[w] for w in words if w in DISC), None), next((w for w in words if re.fullmatch(r"\d{4}", w)), None)
        if date and rid and disc and codex and "M" in words:
            race = {"date": date[1], "disc": disc, "codex": codex, "id": rid[1],
                    "level": next((w for w in words if re.fullmatch(r"[A-Z]{3}", w) and w not in ("USA",)), "")}
            time = re.search(r'data-time="(\d\d:\d\d)', row)
            if time and time[1] != "00:00":
                race["time"] = clock(time[1])
            out.append(race)
    return out


def parse_calendar(page):
    """Events of one calendar month: [(event id, dates, place, summary)]"""
    page, out = re.sub(r"(?s)<!--.*?-->", "", page), []
    for row in re.findall(r'(?s)<div class="table-row[^"]*".*?(?=<div class="table-row|<footer)', page):
        eid = re.search(r"eventid=(\d+)", row)
        words = [re.sub(r"\s+", " ", html.unescape(w)).strip() for w in re.sub(r"<[^>]+>", "|", row).split("|")]
        words = [w for w in words if w]
        when = next((k for k, w in enumerate(words) if re.search(r"\d\d .*\d{4}$", w)), None)
        if eid and when is not None and len(words) > when + 1:
            out.append((eid[1], words[when], words[when + 1], " ".join(words[when + 2:])))
    return out


def load_points(list_name, list_id):
    """Everyone's official slalom and giant slalom points, downloaded once per FIS list."""
    path = HERE / "points.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    if old.get("list") == list_name:
        return old["men"]
    raw = get(f"https://www.fis-ski.com/DB/fis_athletes/ajax/fispointslistfunctions/export_fispointslist.html"
              f"?export_csv=true&sectorcode=AL&seasoncode=2027&listid={list_id}")
    men = {}
    for row in csv.DictReader(io.StringIO(raw.lstrip("\ufeff"))):
        if row["Gender"] == "M" and (row["SLpoints"] or row["GSpoints"]):
            men[row["Fiscode"]] = {"name": f"{row['Firstname']} {row['Lastname'].title()}", "nation": row["Nationcode"],
                                   **{d: float(row[d + "points"]) for d in ("SL", "GS") if row[d + "points"]}}
    if len(men) < 3000:
        raise ValueError(f"only {len(men)} men in the points list")
    path.write_text(json.dumps({"list": list_name, "men": men}, ensure_ascii=False, separators=(",", ":")) + "\n")
    return men


def parse_points(page):
    body = page[page.index('id="fis-points-body"'):]
    c = cells(rows(body)[0])
    pts = {}
    for i, x in enumerate(c):
        if x in ("SL", "GS", "DH", "SG") and re.fullmatch(r"\d+\.\d\d", c[i + 1]):
            pts[x] = {"official": float(c[i + 1]), "rank": int(c[i + 2]) if c[i + 2].isdigit() else None}
    return c[0], pts, re.search(r"listid=(\d+)", rows(body)[0])[1]


def parse_schedule(page):
    seen, out = set(), []
    for block in re.findall(r'(?s)<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page):
        data = json.loads(block)
        for e in data if isinstance(data, list) else [data]:
            m = re.fullmatch(r"\s*(?:At|Vs\.?)?\s*(.+?) \(((?:Wo)?[Mm]en's )?(Giant Slalom|Slalom)\)(.*)", e.get("name", ""))
            if not m or (m[2] or "").startswith("Wo"):
                continue
            date, time = e["startDate"].split("T")
            if (date, m[3]) in seen:
                continue
            seen.add((date, m[3]))
            race = {"date": date, "event": m[1].strip(), "disc": DISC[m[3]],
                    "place": e["location"]["name"].replace(" | ", ", ").strip()}
            if "Regional" in m[4] or "Colby" in m[1]:
                race["event"] = "Colby Carnival / EISA Championships"
            if "Middlebury" in m[1]:
                race["note"] = "UVM's site lists this a day earlier; Bates, Middlebury and FIS agree on this date."
            if time[:5] != "00:00":
                race["time"] = clock(time[:5])
            out.append(race)
    return sorted(out, key=lambda r: r["date"])


def scores(results, disc):
    return sorted(r["points"] for r in results
                  if r["disc"] == disc and r["points"] is not None and r["date"] >= SEASON_START)


def project(points, results):
    for d in ("SL", "GS"):
        p, s, need = points[d], scores(results, d), BEST_OF[d]
        got = len(s)
        p["projected"] = round(forecast.list_points(p["official"], s) + 1e-9, 2)
        p["scores"], p["needed"] = s[:need], forecast.needed(p["official"], s)
        if got < need:
            left = need - got
            p["why"] = (f"{got} scoring result{'' if got == 1 else 's'} this season. The list can only improve after "
                        f"{need}, so {left} more {'is' if left == 1 else 'are'} needed.")
        else:
            avg = sum(s[:need]) / need
            p["why"] = (f"Best {need} results this season average {avg:.2f}, "
                        + ("which beats the current figure." if avg < p["official"]
                           else "which doesn't beat the current figure."))
        pens = [r["penalty"] for r in results if r["disc"] == d and r.get("penalty")][:5]
        if pens:
            p["penalty"] = round(sum(pens) / len(pens), 2)


def form(results, disc, official):
    """How often Caleb fails to score, and how Caleb does against par, both pulled toward the field's average
    because a few races say little."""
    seen = [r for r in results if r["disc"] == disc and not r["pos"].startswith("DNS")
            and r["date"] >= str(dt.date.fromisoformat(results[0]["date"]) - dt.timedelta(365))]
    lost = sum(r["points"] is None for r in seen)
    fail = (lost + 10 * forecast.fail_rate(disc, official)) / (len(seen) + 10)
    vs = [r["points"] - official - r["par"] for r in results
          if r["disc"] == disc and r["points"] is not None and r.get("par") is not None and r["date"] >= SEASON_START]
    return round(fail, 3), round(sum(vs) / (len(vs) + 6), 1), len(seen), lost


def host(race):
    return next((k for k in EVENTS if k in race["event"]), None)


def feed_for(codex):
    try:
        return livefeed.parse(get(f"https://live.fis-ski.com/al{codex}/main.xml", raw=True))
    except urllib.error.HTTPError as e:
        if e.code == 404:  # not published yet
            return None
        raise


def ics(data):
    esc = lambda s: s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    def fold(line):
        out, cur = [], ""
        for ch in line:
            if len((cur + ch).encode()) > 73:
                out.append(cur); cur = " "
            cur += ch
        return "\r\n".join(out + [cur])
    stamp = dt.datetime.fromisoformat(data["updated"]).strftime("%Y%m%dT%H%M%SZ")
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//caleb-tracker//EN", "CALSCALE:GREGORIAN",
         "X-WR-CALNAME:Caleb Stefanakos races", "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H",
         "BEGIN:VTIMEZONE", "TZID:America/New_York",
         "BEGIN:STANDARD", "DTSTART:20261101T020000", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500",
         "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
         "BEGIN:DAYLIGHT", "DTSTART:20260308T020000", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400",
         "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT", "END:VTIMEZONE"]
    limit = str(dt.datetime.fromisoformat(data["updated"]).date() + dt.timedelta(SOON))
    maybe = [e for e in data["extras"] if e.get("entered")
             or (not e["other"] and e.get("entered") is not False and e["date"] <= limit)]
    for r in sorted(data["schedule"] + maybe, key=lambda r: r["date"]):
        extra = "level" in r
        day = dt.date.fromisoformat(r["date"])
        # Keyed on race, not date, so a moved race updates in place instead of duplicating.
        uid = re.sub(r"\W+", "-", f"{r['event']}-{r['disc']}-2027".lower()) + "@caleb-tracker"
        if extra:
            uid = f"fis-{r['codex']}-2027@caleb-tracker"
        if r.get("time"):
            t = dt.datetime.combine(day, dt.datetime.strptime(r["time"], "%I:%M %p").time())
            when = [f"DTSTART;TZID=America/New_York:{t:%Y%m%dT%H%M%S}",
                    f"DTEND;TZID=America/New_York:{t + dt.timedelta(hours=4):%Y%m%dT%H%M%S}"]
        else:
            when = [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + dt.timedelta(1):%Y%m%d}"]
        note = f"Men's {NAMES[r['disc']]}. Live timing: {LIVE}\nCaleb's start is confirmed only when the start list is out."
        title = f"⛷️ Caleb: {r['event']} {r['disc']}"
        if extra:
            title += "" if r.get("entered") else " (unconfirmed)"
            note = (f"{r['level']}, men's {NAMES[r['disc']]}. " + ("Caleb is on the start list." if r.get("entered")
                    else "It isn't known yet whether Caleb is entered.") + f"\nFIS page: {r['fis']}\n"
                    f"Live timing, if offered: https://live.fis-ski.com/al/{r['codex']}")
        if r.get("note"):
            note += "\n" + r["note"]
        L += ["BEGIN:VEVENT", "UID:" + uid, "DTSTAMP:" + stamp, *when,
              "SUMMARY:" + esc(title), "LOCATION:" + esc(r["place"]),
              "DESCRIPTION:" + esc(note), "TRANSP:TRANSPARENT", "END:VEVENT"]
    return "\r\n".join(fold(x) for x in L + ["END:VCALENDAR"]) + "\r\n"


def main():
    path = HERE / "data.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    problems = []

    def attempt(name, fn, fallback):
        try:
            return fn()
        except Exception as e:  # keep the last good copy, and fail the run at the end
            problems.append(f"{name}: {type(e).__name__}: {e}")
            if fallback is None:
                raise
            return fallback

    def results():
        rs = parse_results(get(BIO + "result"))
        if len(rs) < 10:
            raise ValueError(f"only {len(rs)} results")
        known = {r["id"]: r for r in old.get("results", []) if "par" in r}
        today = dt.date.today()

        def detail(r):
            k, recent = known.get(r["id"]), (today - dt.date.fromisoformat(r["date"])).days < 10
            if k and not recent:
                return {x: k.get(x) for x in ("of", "behind", "penalty", "points", "par")}
            return parse_race(get(r["url"]), men, r["disc"])

        rs, rest = rs[:25], rs[25:]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for r, extra in zip(rs, pool.map(detail, rs)):
                r.update({x: v for x, v in extra.items() if x != "points" or v is not None})
        return rs + rest

    def points():
        name, p, list_id = parse_points(get(BIO + "fispoints"))
        if not {"SL", "GS"} <= p.keys():
            raise ValueError("SL or GS missing")
        return [name, p, load_points(name, list_id)]

    def schedule():
        s = parse_schedule(get(BATES))
        if len(s) < 8:
            raise ValueError(f"only {len(s)} races")
        return s

    stored = HERE / "points.json"
    name, pts, men = attempt("points", points, [old["list"]["name"], old["points"],
                                                json.loads(stored.read_text())["men"]] if old and stored.exists() else None)
    res = attempt("results", results, old.get("results"))
    sched = attempt("schedule", schedule, old.get("schedule"))
    pts = {k: {"official": v["official"], "rank": v["rank"]} for k, v in pts.items()}
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(EASTERN).date()
    before = {(r["date"], r["disc"]): r for r in old.get("schedule", []) + old.get("extras", [])}

    def fis_races(eid):
        return parse_event(get(FIS + f"event-details.html?sectorcode=AL&eventid={eid}&seasoncode=2027"))

    def add_codes():
        need = {host(r) for r in sched if host(r) and r["date"] >= str(today)}
        got = {}
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            for h, races in zip(need, pool.map(lambda h: fis_races(EVENTS[h]), need)):
                got.update({(h, x["date"], x["disc"]): x for x in races})
        for r in sched:
            x = got.get((host(r), r["date"], r["disc"]))
            if x:
                r["codex"], r["fis"] = x["codex"], FIS + f"results.html?sectorcode=AL&raceid={x['id']}"
                if "time" in x:
                    r.setdefault("time", x["time"])
        return True

    def keep_codes():
        for r in sched:
            k = before.get((r["date"], r["disc"]), {})
            r.update({x: k[x] for x in ("codex", "fis", "time") if x in k and x not in r})

    attempt("FIS codes", add_codes, True)
    keep_codes()

    def extras():
        """Every other men's slalom and giant slalom on the FIS calendar in the Northeast.

        Marked "other", and left out of the calendar feed: NorAm and Entry League races, which Caleb hasn't
        entered in the past year, and junior races, which in 2026/27 are for those born in 2006 or later."""
        checked = old.get("extras_checked")
        if checked and (now - dt.datetime.fromisoformat(checked)).total_seconds() < 20 * 3600:
            return [checked, [e for e in old["extras"] if e["date"] >= str(today)]]
        busy = {r["date"] for r in sched}
        months = sorted({(today + dt.timedelta(d)).strftime("%m-%Y") for d in range(0, 130, 7)
                         if (today + dt.timedelta(d)).month in (1, 2, 3, 4, 11, 12)})
        url = ("https://www.fis-ski.com/DB/alpine-skiing/calendar-results.html?sectorcode=AL&seasoncode=2027"
               "&nationcode=USA&gendercode=M&seasonmonth=")
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            events = {e[0]: e for page in pool.map(lambda m: get(url + m), months) for e in parse_calendar(page)
                      if e[0] not in EVENTS.values() and HILLS.search(e[2]) and re.search(r"(SL|GS)\b", e[3])}
            races = list(pool.map(fis_races, events))
        found = {}
        for (_, _, place, _), rs in zip(events.values(), races):
            for x in rs:
                if x["disc"] not in BEST_OF or x["date"] < str(today) or x["date"] in busy or x["level"] not in LEVELS:
                    continue
                name = re.sub(r" (Resort|Ski Area|Mountain Resort|Ski Resort)?( / .*)?$", "", place).strip() or place
                found[x["codex"]] = {"date": x["date"], "event": name, "disc": x["disc"], "place": place, "codex": x["codex"],
                                     "level": LEVELS[x["level"]], "other": x["level"] not in LIKELY,
                                     **({"time": x["time"]} if "time" in x else {}),
                                     "fis": FIS + f"results.html?sectorcode=AL&raceid={x['id']}"}
        if not events:
            raise ValueError("no Northeast events on the FIS calendar")
        return [now.isoformat(timespec="seconds"), sorted(found.values(), key=lambda e: (e["date"], e["codex"]))]

    checked, extra = attempt("extra races", extras, [old.get("extras_checked"), old.get("extras", [])])

    # Start lists and running results from the FIS live feed.
    live = []
    for r in sched + extra:
        for x in ("entered", "field", "forecast", "favorites"):
            r.pop(x, None)
        days = (dt.date.fromisoformat(r["date"]) - today).days
        if not r.get("codex") or not -2 <= days <= 2 or r["disc"] not in BEST_OF:
            continue
        if any(x["date"] == r["date"] and x["disc"] == r["disc"] for x in res):
            continue
        feed = attempt("live feed " + r["codex"], lambda: feed_for(r["codex"]), False)
        if not feed or not feed["starters"] or feed["date"] != r["date"]:
            continue
        r["entered"], r["starters"] = FIS_CODE in feed["starters"], feed["starters"]
        first = feed["runs"][0].get(FIS_CODE)
        if not r["entered"] or days > 0:
            continue
        table = {c: v.get(r["disc"]) for c, v in men.items()}
        st = livefeed.standing(feed, table, r["disc"], FLOOR.get(r.get("level"), forecast.MIN_PENALTY))
        entry = {"date": r["date"], "event": r["event"], "disc": r["disc"], "url": "https://live.fis-ski.com/al/" + r["codex"]}
        if first and first[1]:
            times = [t for s, t in feed["runs"][0].values() if s == "finish" and t]
            entry["run1"] = {"place": 1 + sum(t < first[1] for t in times), "of": len(times)}
        if st and FIS_CODE in st["points"]:
            entry.update(place=st["place"][FIS_CODE], of=st["of"], points=st["points"][FIS_CODE], penalty=st["penalty"])
        elif any(run.get(FIS_CODE, ("",))[0] in ("dnf", "dsq", "dns") for run in feed["runs"]):
            entry["out"] = True
        if len(entry) > 4:
            live.append(entry)
    counted = res + [{"date": e["date"], "disc": e["disc"], "points": e["points"], "penalty": e["penalty"]}
                     for e in live if e.get("points")]
    project(pts, counted)

    fields_path = HERE / "fields.json"
    fields = json.loads(fields_path.read_text()) if fields_path.exists() else {}

    def stand_in(r):
        date = STAND_IN[host(r), r["disc"]] if host(r) and r in sched else OPEN_STAND_IN[r["disc"]]
        key = f"{date} {r['disc']}"
        if key not in fields:  # kept for good: old races drop off the FIS athlete page
            race = next(x for x in res if x["date"] == date and x["disc"] == r["disc"])
            fields[key] = starters(get(race["url"]))
            fields_path.write_text(json.dumps(fields) + "\n")
        return fields[key]

    def forecasts():
        sims = {"SL": [], "GS": []}
        for r in sched + extra:
            codes = r.pop("starters", None)
            if r["date"] < str(today) or r.get("entered") is False or any(e["date"] == r["date"] for e in live):
                continue
            real = codes is not None
            if not real:
                if r.get("other"):
                    continue
                codes = stand_in(r)
            d, off = r["disc"], pts[r["disc"]]["official"]
            others = [men.get(c, {}).get(d) for c in codes if c != FIS_CODE]
            fail, shift, _, _ = form(res, d, off)
            sim = forecast.race(d, others, off, fail, shift, floor=FLOOR.get(r.get("level"), forecast.MIN_PENALTY), seed=int(r["date"].replace("-", "")) + (r["disc"] == "GS"))
            r["forecast"] = forecast.summary(sim, d, off)
            r["field"] = {"real": real, "size": len(others) + 1, "seed": 1 + sum(o is not None and o < off for o in others)}
            if real:
                best = sorted((men[c][d], men[c]["name"]) for c in codes if c in men and d in men[c])[:5]
                r["favorites"] = [{"name": n, "points": p} for p, n in best]
            if r in sched:
                sims[d].append((r, sim))
        for d, runs in sims.items():
            p = pts[d]
            fail, shift, starts, lost = form(res, d, p["official"])
            p["form"] = {"starts": starts, "scored": starts - lost}
            out = forecast.season(p["official"], scores(counted, d), [s for _, s in runs])
            ranks = sorted(v[d] for v in men.values() if d in v)
            p["outlook"] = {"final": out["final"], "chance": out["improve"][-1] if runs else 0,
                            "rank": 1 + sum(x < out["final"][1] for x in ranks), "races": len(runs)}
            for (r, _), c in zip(runs, out["improve"]):
                r["forecast"]["improved"] = c
        return True

    attempt("forecast", forecasts, True)
    for r in sched + extra:
        r.pop("starters", None)
    data = {"updated": now.isoformat(timespec="seconds"), "list": {"name": name}, "points": pts, "live": live,
            "schedule": sched, "extras": extra, "extras_checked": checked, "results": res}
    core = lambda x: {k: v for k, v in x.items() if k not in ("updated", "extras_checked")}
    same = old and core(old) == json.loads(json.dumps(core(data)))
    # Unchanged data is rewritten once a day, only to show the updater is alive.
    if problems and same or same and (now - dt.datetime.fromisoformat(old["updated"])).total_seconds() < 20 * 3600:
        print("no change")
    else:
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
        (HERE / "caleb.ics").write_bytes(ics(data).encode())
        print("updated")
    if problems:
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main()
