"""Refresh data.json and caleb.ics from the FIS and Bates sites. Standard library only.

If a source fails or looks wrong, the last good data is kept and the run exits 1.
"""
import concurrent.futures, datetime as dt, html, json, pathlib, re, sys, urllib.request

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


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; race-tracker)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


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


def parse_race(page):
    """Finishers, Caleb's gap and points, and the race penalty (the winner's points).

    The last number in a row is the points that count for the list. It includes the category
    adder (8 for college and FIS races), which the athlete page leaves out for 2025/26.
    """
    out = {"of": 0, "behind": None, "penalty": None, "points": None}
    for row in rows(page):
        c = cells(row)
        times = [x for x in c if re.fullmatch(r"(\d+:)?\d+\.\d\d", x)]
        if "competitorid=" not in row or not c or not c[0].isdigit() or not times:
            continue
        out["of"] += 1
        if c[0] == "1" and out["penalty"] is None and ":" not in times[-1]:
            out["penalty"] = float(times[-1])
        if FIS_CODE in c:
            out["behind"] = next((x for x in c if x.startswith("+")), None)
            out["points"] = float(times[-1]) if ":" not in times[-1] else None
    return out


def parse_points(page):
    body = page[page.index('id="fis-points-body"'):]
    c = cells(rows(body)[0])
    pts = {}
    for i, x in enumerate(c):
        if x in ("SL", "GS", "DH", "SG") and re.fullmatch(r"\d+\.\d\d", c[i + 1]):
            pts[x] = {"official": float(c[i + 1]), "rank": int(c[i + 2]) if c[i + 2].isdigit() else None}
    return c[0], pts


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
                race["note"] = "UVM's site lists this a day earlier; Bates and Middlebury agree on this date."
            if time[:5] != "00:00":
                race["time"] = dt.time.fromisoformat(time[:5]).strftime("%-I:%M %p")
            out.append(race)
    return sorted(out, key=lambda r: r["date"])


def project(points, results):
    for d, p in points.items():
        season = sorted(r["points"] for r in results
                        if r["disc"] == d and r["points"] is not None and r["date"] >= SEASON_START)
        need, p["projected"] = BEST_OF.get(d, 2), p["official"]
        got = len(season)
        if got < need:
            left = need - got
            p["why"] = (f"{got} scoring result{'' if got == 1 else 's'} this season. The list can only improve after "
                        f"{need}, so {left} more {'is' if left == 1 else 'are'} needed.")
        else:
            avg = int(sum(season[:need]) / need * 100 + 0.5) / 100
            p["projected"] = min(avg, p["official"])
            p["why"] = (f"Best {need} results this season average {avg:.2f}, "
                        + ("which beats the current figure." if avg < p["official"]
                           else "which doesn't beat the current figure."))
        pens = [r["penalty"] for r in results if r["disc"] == d and r.get("penalty")][:5]
        if pens:
            p["penalty"] = round(sum(pens) / len(pens), 2)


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
    for r in data["schedule"]:
        day = dt.date.fromisoformat(r["date"])
        # Keyed on race, not date, so a moved race updates in place instead of duplicating.
        uid = re.sub(r"\W+", "-", f"{r['event']}-{r['disc']}-2027".lower()) + "@caleb-tracker"
        if r.get("time"):
            t = dt.datetime.combine(day, dt.datetime.strptime(r["time"], "%I:%M %p").time())
            when = [f"DTSTART;TZID=America/New_York:{t:%Y%m%dT%H%M%S}",
                    f"DTEND;TZID=America/New_York:{t + dt.timedelta(hours=4):%Y%m%dT%H%M%S}"]
        else:
            when = [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + dt.timedelta(1):%Y%m%d}"]
        note = f"Men's {NAMES[r['disc']]}. Live timing: {LIVE}\nCaleb's start is confirmed only when the start list is out."
        if r.get("note"):
            note += "\n" + r["note"]
        L += ["BEGIN:VEVENT", "UID:" + uid, "DTSTAMP:" + stamp, *when,
              "SUMMARY:" + esc(f"⛷️ Caleb: {r['event']} {r['disc']}"), "LOCATION:" + esc(r["place"]),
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
        known = {r["id"]: r for r in old.get("results", [])}
        today = dt.date.today()

        def detail(r):
            k, recent = known.get(r["id"]), (today - dt.date.fromisoformat(r["date"])).days < 10
            if k and not recent:
                return {x: k.get(x) for x in ("of", "behind", "penalty", "points")}
            return parse_race(get(r["url"]))

        rs = rs[:25]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for r, extra in zip(rs, pool.map(detail, rs)):
                r.update({x: v for x, v in extra.items() if x != "points" or v is not None})
        return rs

    def points():
        name, p = parse_points(get(BIO + "fispoints"))
        if not {"SL", "GS"} <= p.keys():
            raise ValueError("SL or GS missing")
        return [name, p]

    def schedule():
        s = parse_schedule(get(BATES))
        if len(s) < 8:
            raise ValueError(f"only {len(s)} races")
        return s

    res = attempt("results", results, old.get("results"))
    name, pts = attempt("points", points, [old["list"]["name"], old["points"]] if old else None)
    sched = attempt("schedule", schedule, old.get("schedule"))
    pts = {k: {"official": v["official"], "rank": v["rank"]} for k, v in pts.items()}
    project(pts, res)
    now = dt.datetime.now(dt.timezone.utc)
    data = {"updated": now.isoformat(timespec="seconds"), "list": {"name": name},
            "points": pts, "schedule": sched, "results": res}
    same = old and {k: v for k, v in old.items() if k != "updated"} == {k: v for k, v in data.items() if k != "updated"}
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
