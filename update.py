"""Refresh every racer's data and calendar from the FIS and Bates sites. Standard library only.

racers.json says who is followed. Each racer gets racers/<slug>.json and racers/<slug>.ics, index.json lists
them all, and season.json keeps the shared race schedule. Predictions, comparisons and benchmark racers go to
locked/, encrypted by vault.py, and never into the public files or the log. If a source fails or looks wrong, the last good
data is kept and the run exits 1.
"""
import concurrent.futures, csv, datetime as dt, html, io, json, pathlib, re, statistics, sys, time, unicodedata, urllib.error, urllib.request
import zoneinfo

import benchmarks, college, forecast, livefeed, trends, vault, watch

HERE = pathlib.Path(__file__).parent
RACERS = json.loads((HERE / "racers.json").read_text())   # main() adds the benchmark racers, whose list is locked
VAULT = None
FIS = "https://www.fis-ski.com/DB/general/"
BIO = FIS + "athlete-biography.html?sectorcode=AL&competitorid={}&type="
RACE = FIS + "results.html?sectorcode=AL&raceid="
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
# FIS race ids whose fields stand in until the start list is out: last season's carnivals, and recent
# FIS and NorAm races for everything else.
STAND_IN = {
    "M": {("Bates", "GS"): "128592", ("Bates", "SL"): "128594", ("Saint Michael's", "GS"): "129608",
          ("Saint Michael's", "SL"): "129610", ("Dartmouth", "GS"): "129350", ("Dartmouth", "SL"): "129352",
          ("UVM", "GS"): "128618", ("UVM", "SL"): "128620", ("Middlebury", "GS"): "128296",
          ("Middlebury", "SL"): "128294", ("Colby", "GS"): "128296", ("Colby", "SL"): "128294",
          ("FIS", "GS"): "133452", ("FIS", "SL"): "135925", ("NAC", "GS"): "131109", ("NAC", "SL"): "131112"},
    "W": {("Bates", "GS"): "128593", ("Bates", "SL"): "128595", ("Saint Michael's", "GS"): "129609",
          ("Saint Michael's", "SL"): "129611", ("Dartmouth", "GS"): "129351", ("Dartmouth", "SL"): "129353",
          ("UVM", "GS"): "128619", ("UVM", "SL"): "128621", ("Middlebury", "GS"): "128295",
          ("Middlebury", "SL"): "128293", ("Colby", "GS"): "128295", ("Colby", "SL"): "128293",
          ("FIS", "GS"): "135927", ("FIS", "SL"): "132570"}}
# Hills in New England, New York, Quebec and nearby that the college teams use, as the FIS calendar spells them.
HILLS = re.compile("Proctor|Burke|Waterville|Okemo|Sunday River|Sugarloaf|Stowe|Smugg|Sugarbush|Stratton|Killington|Pico"
                   "|Cannon|Cranmore|Attitash|Wildcat|Loon|Gunstock|Sunapee|Pats Peak|Dartmouth|Saskadena|Suicide|Whaleback"
                   "|Middlebury|Bromley|Mount Snow|Mad River|Cochran|Jiminy|Berkshire East|Wachusett|Whiteface|Gore|West Mountain"
                   "|Camp Fortune|Stoneham|Ste-Marie|Le Relais|Tremblant|Saint-Sauveur|Massif|Sainte-Anne|Val St|Val Saint"
                   "|Owl|Bromont|Orford|Sutton|Garceau|Titcomb|Black Mountain|Shawnee Peak|Pleasant Mountain|Crabbe|Georgian|Mount Abram|Mt\\.? Abram")
FAR = re.compile("Crabbe|Georgian")   # a long trip, so likely only for someone who has raced there lately
LEVELS = {"FIS": "FIS race", "UNI": "College race", "CHL": "FIS Challenge League", "NAC": "NorAm Cup",
          "ENL": "Entry League", "NJR": "Junior race", "NC": "National Championships"}
USUAL = ("FIS", "UNI", "CHL")
# Minimum race penalty and the points added afterwards, where they aren't the usual 23 and 8.
RULES = {"CHL": (40.0, 8.0), "NAC": (15.0, 0.0)}
RULE = (forecast.MIN_PENALTY, forecast.ADDER)
SOON = 21                                 # days ahead that unconfirmed races enter the calendar feed
EASTERN = zoneinfo.ZoneInfo("America/New_York")


def get(url, raw=False):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; race-tracker)"})
    for wait in (5, 20, None):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return data if raw else data.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 429 or wait is None:
                raise
            time.sleep(wait)  # asked to slow down


def cells(row):
    """Text of each innermost div, in order."""
    row = re.sub(r"(?s)<!--.*?-->", "", row)
    return [html.unescape(c).strip() for c in re.findall(r"<div[^>]*>([^<]*)</div>", row)]


def rows(page):
    return re.findall(r'(?s)<a class="table-row[^"]*".*?</a>', page)


def parse_results(page, fis_id):
    """Every race on an athlete's results page, newest first, without downhill and super-G training runs."""
    out = []
    for row in rows(page):
        rid, c = re.search(r"raceid=(\d+)", row), cells(row)
        date = next((x for x in c if re.fullmatch(r"\d\d-\d\d-\d{4}", x)), None)
        disc = next((DISC[x] for x in c if x in DISC), None)
        if not (rid and date and disc):
            continue
        d, m, y = date.split("-")
        k = [i for i, x in enumerate(c) if x in DISC]
        after, cat = c[k[-1] + 1:], c[k[0] + 1] if len(c) > k[0] + 1 else ""
        if cat == "TRA":
            continue
        nation = re.search(r'country__name-short">\s*(\w+)', row)
        pts = next((float(x) for x in after[1:] if re.fullmatch(r"\d+\.\d\d", x)), None)
        out.append({"id": rid[1], "date": f"{y}-{m}-{d}", "place": c[c.index(date) + 1], "nation": nation[1] if nation else "",
                    "cat": cat, "disc": disc, "pos": after[0] if after else "", "points": pts, "bio": pts,
                    "url": FIS + f"results.html?sectorcode=AL&competitorid={fis_id}&raceid={rid[1]}"})
    return out


def seconds(text):
    return sum(float(x) * 60 ** k for k, x in enumerate(reversed(text.split(":"))))


def parse_race(page, points, disc, codes):
    """What one results page says about each racer in codes: {code: {of, penalty, par, behind, points, run1, run2, ...}}.

    The last number in a row is the points that count for the list. It includes the category adder (8 for
    college and FIS races), which the athlete page leaves out for 2025/26. The penalty is the winner's
    points. par is how far above their list points the field scored, at the median.
    """
    done, over, penalty, mine = [], [], None, {}
    for row in rows(page):
        c = cells(row)
        times = [x for x in c if re.fullmatch(r"(\d+:)?\d+\.\d\d", x)]
        if "competitorid=" not in row or not c or not c[0].isdigit() or not times:
            continue
        code = next((x for x in c if re.fullmatch(r"\d{5,8}", x)), None)
        scored = float(times[-1]) if ":" not in times[-1] and len(times) > 1 else None
        if scored is not None and points.get(code, {}).get(disc):
            over.append((code, scored - points[code][disc]))
        if c[0] == "1" and penalty is None:
            penalty = scored
        runs = [seconds(t) for t in times[:2]] if len(times) > 3 or len(times) == 3 and ":" in times[2] else None
        done.append(runs)
        if code in codes:
            mine[code] = {"behind": next((x for x in c if x.startswith("+")), None), "points": scored, "runs": runs}
    split = [r for r in done if r]
    out = {}
    for code in codes:
        m = mine.get(code, {})
        rest = [x for k, x in over if k != code]
        out[code] = {"of": len(done), "penalty": penalty, "par": round(statistics.median(rest), 1) if len(rest) > 9 else None,
                     "behind": m.get("behind"), "points": m.get("points")}
        if m.get("runs"):
            out[code].update(run1=1 + sum(r[0] < m["runs"][0] - 1e-6 for r in split),
                             run2=1 + sum(r[1] < m["runs"][1] - 1e-6 for r in split), split=len(split))
    return out


def entrants(page):
    """Everyone who started, in page order: {code: (place or None, name, competitor id, birth year)}.
    Racers who skipped the first run are listed on the page too, and are left out."""
    out = {}
    page = re.sub(r"(?s)<!--.*?-->", "", page)
    for part in re.split(r"(?=Did not \w+(?: for)? (?:1st|2nd) run|Did not (?:start|finish)|Disqualified)", page):
        if re.match(r"Did not start(?! 2nd)", part):
            continue
        for row in rows(part):
            c = cells(row)
            k = next((k for k, x in enumerate(c) if re.fullmatch(r"\d{5,8}", x)), None)
            who = re.search(r"competitorid=(\d+)", row)
            if who and k is not None and c[k] not in out:
                year = next((int(x) for x in c[k + 2:] if re.fullmatch(r"(19|20)\d\d", x)), None)
                ranked = not part.startswith("Di") and c[0].isdigit() and k > 0
                out[c[k]] = (int(c[0]) if ranked else None, c[k + 1] if len(c) > k + 1 else "", who[1], year)
    return out


def clock(hhmm):
    return dt.time.fromisoformat(hhmm).strftime("%-I:%M %p")


def parse_event(page):
    """Races of one FIS event: [{date, disc, codex, id, sex, level}]"""
    page = re.sub(r"(?s)<!--.*?-->", "", page)
    page = page[page.index('id="eventdetailscontent"'):]
    out = []
    for row in re.split(r'<div class="table-row reset-padding', page)[1:]:
        date, rid = re.search(r'data-date="(\d{4}-\d\d-\d\d)"', row), re.search(r"raceid=(\d+)", row)
        words = [w.strip() for w in re.sub(r"<[^>]+>", "|", row).split("|") if w.strip()]
        disc, codex = next((DISC[w] for w in words if w in DISC), None), next((w for w in words if re.fullmatch(r"\d{4}", w)), None)
        sex = next((w for w in words if w in ("M", "W")), None)
        if date and rid and disc and codex and sex:
            race = {"date": date[1], "disc": disc, "codex": codex, "id": rid[1], "sex": sex,
                    "level": next((w for w in words if w in LEVELS or w == "TRA"), "")}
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


def points_file(list_id):
    raw = get("https://www.fis-ski.com/DB/fis_athletes/ajax/fispointslistfunctions/export_fispointslist.html"
              f"?export_csv=true&sectorcode=AL&seasoncode=2027&listid={list_id}")
    return list(csv.DictReader(io.StringIO(raw.lstrip("\ufeff"))))


def load_points(name, list_id):
    """The official list, downloaded once per FIS list: everyone's slalom and giant slalom points by sex, and
    all the figures and ranks of the racers followed here."""
    old = load_locked("points", {})
    codes = {r["code"] for r in RACERS}
    if old.get("list") == name and set(old.get("followed", [])) == codes:
        return old
    out = {"list": name, "followed": sorted(codes), "racers": {}, "M": {}, "W": {}}
    for row in points_file(list_id):
        if row["Gender"] in out and (row["SLpoints"] or row["GSpoints"]):
            out[row["Gender"]][row["Fiscode"]] = {
                "name": f"{row['Firstname']} {row['Lastname'].title()}",
                **{d: float(row[d + "points"]) for d in ("SL", "GS") if row[d + "points"]}}
        if row["Fiscode"] in codes:
            out["racers"][row["Fiscode"]] = {
                d: {"official": float(row[d + "points"]), "rank": int(row[d + "pos"]) if row[d + "pos"].isdigit() else None}
                for d in ("SL", "GS", "SG", "DH") if row[d + "points"]}
    if min(len(out["M"]), len(out["W"])) < 2000:
        raise ValueError(f"only {len(out['M'])} men and {len(out['W'])} women in the points list")
    save_locked("points", out)
    return out


def current_list():
    """Name and id of the newest published list, from any athlete's page."""
    page = get(BIO.format(next(r["id"] for r in RACERS if r["slug"] == "caleb-stefanakos")) + "fispoints")
    row = rows(page[page.index('id="fis-points-body"'):])[0]
    return cells(row)[0], re.search(r"listid=(\d+)", row)[1]


def parse_schedule(page):
    """Carnival races from the Bates schedule: [{date, event, disc, sexes, place}]"""
    out = {}
    for block in re.findall(r'(?s)<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page):
        data = json.loads(block)
        for e in data if isinstance(data, list) else [data]:
            m = re.fullmatch(r"\s*(?:At|Vs\.?)?\s*(.+?) \(((?:Wo)?[Mm]en's )?(Giant Slalom|Slalom)\)(.*)", e.get("name", ""))
            if not m:
                continue
            date, time = e["startDate"].split("T")
            sexes = {"M": "M", "W": "W"}.get((m[2] or "").strip()[:1], "MW")
            race = {"date": date, "event": m[1].strip(), "disc": DISC[m[3]], "sexes": sexes,
                    "place": e["location"]["name"].replace(" | ", ", ").strip()}
            if "Regional" in m[4] or "Colby" in m[1]:
                race["event"] = "Colby Carnival / EISA Championships"
            if time[:5] != "00:00":
                race["time"] = clock(time[:5])
            out.setdefault((date, m[3], sexes), race)
    return sorted(out.values(), key=lambda r: r["date"])


def scores(results, disc):
    return sorted(r["points"] for r in results
                  if r["disc"] == disc and r["points"] is not None and r["date"] >= SEASON_START)


def project(points, results):
    for d in ("SL", "GS"):
        if d not in points:
            continue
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


def form(results, disc, official, sex):
    """How often this racer fails to score, over their whole career, and how they do against par this season.
    Both are pulled toward the average, because a few races say little."""
    seen = [r for r in results if r["disc"] == disc and not r["pos"].startswith("DNS")]
    fail = (sum(r["points"] is None for r in seen) + forecast.PRIOR * forecast.OWN_FAIL[sex][disc]) / (len(seen) + forecast.PRIOR)
    vs = [r["points"] - official - r["par"] for r in results
          if r["disc"] == disc and r["points"] is not None and r.get("par") is not None and r["date"] >= SEASON_START]
    return round(fail, 3), round(sum(vs) / (len(vs) + 6), 1)


def starts_left(results, disc, today):
    """How many starts this racer made last season from this date until the June list."""
    since, until = (str(dt.date(today.year - 1, today.month, min(today.day, 28))), f"{int(SEASON_START[:4])}-06-30")
    return sum(r["disc"] == disc and since <= r["date"] <= until and not r["pos"].startswith("DNS") for r in results)


def suits(racer, results, race):
    """Whether a race outside the carnivals is one this racer plausibly enters: (likely, reason if not)."""
    year = str(dt.date.today() - dt.timedelta(365))
    past = [r for r in results if r["date"] >= year]
    levels, places = {r["cat"] for r in past}, [r["nation"] for r in past]
    if not any(r["disc"] == race["disc"] for r in past):
        return False, None
    if race["level"] == "NJR" and racer["born"] < 2006:
        return False, "Too old this season"
    if race["level"] == "UNI" and not racer["carnivals"]:
        return sum(r["cat"] == "UNI" for r in past) > 1, None
    if race["level"] not in USUAL and race["level"] not in levels:
        return False, None
    if race["level"] != "NAC" and (not race["near"] or race["nation"] != "USA" and race["nation"] not in places):
        return False, None
    if race["level"] != "NAC" and sum(bool(HILLS.search(r["place"])) for r in past) < len(past) / 2:
        return False, None
    return True, None


def host(race):
    return next((k for k in EVENTS if k in race["event"]), None)


def feed_for(codex):
    try:
        return livefeed.parse(get(f"https://live.fis-ski.com/al{codex}/main.xml", raw=True))
    except urllib.error.HTTPError as e:
        if e.code == 404:  # not published yet
            return None
        raise


def ics(races, racer, stamp):
    first = racer["name"].split()[0]
    esc = lambda s: s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    def fold(line):
        out, cur = [], ""
        for ch in line:
            if len((cur + ch).encode()) > 73:
                out.append(cur); cur = " "
            cur += ch
        return "\r\n".join(out + [cur])
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//caleb-tracker//EN", "CALSCALE:GREGORIAN",
         f"X-WR-CALNAME:{racer['name']} races", "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H",
         "BEGIN:VTIMEZONE", "TZID:America/New_York",
         "BEGIN:STANDARD", "DTSTART:20261101T020000", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500",
         "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
         "BEGIN:DAYLIGHT", "DTSTART:20260308T020000", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400",
         "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT", "END:VTIMEZONE"]
    # Caleb's feed came first, so its event ids carry no name.
    tail = "@caleb-tracker" if racer["slug"] == "caleb-stefanakos" else f"-{racer['slug']}@caleb-tracker"
    kind = {"M": "Men's", "W": "Women's"}[racer["sex"]]
    for r in sorted(races, key=lambda r: r["date"]):
        extra = "level" in r
        day = dt.date.fromisoformat(r["date"])
        # Keyed on race, not date, so a moved race updates in place instead of duplicating.
        uid = f"fis-{r['codex']}-2027" if extra else re.sub(r"\W+", "-", f"{r['event']}-{r['disc']}-2027".lower())
        if r.get("time"):
            t = dt.datetime.combine(day, dt.datetime.strptime(r["time"], "%I:%M %p").time())
            when = [f"DTSTART;TZID=America/New_York:{t:%Y%m%dT%H%M%S}",
                    f"DTEND;TZID=America/New_York:{t + dt.timedelta(hours=4):%Y%m%dT%H%M%S}"]
        else:
            when = [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + dt.timedelta(1):%Y%m%d}"]
        title = f"⛷️ {first}: {r['event']} {r['disc']}"
        note = f"{kind} {NAMES[r['disc']]}. Live timing: {LIVE}\n{first}'s start is confirmed only when the start list is out."
        if extra:
            title += "" if r.get("entered") else " (unconfirmed)"
            note = (f"{LEVELS[r['level']]}, {kind.lower()} {NAMES[r['disc']]}. " + (f"{first} is on the start list." if r.get("entered")
                    else f"It isn't known yet whether {first} is entered.") + f"\nFIS page: {r['fis']}\n"
                    f"Live timing, if offered: https://live.fis-ski.com/al/{r['codex']}")
        if r.get("note"):
            note += "\n" + r["note"]
        L += ["BEGIN:VEVENT", "UID:" + uid + tail, "DTSTAMP:" + stamp, *when,
              "SUMMARY:" + esc(title), "LOCATION:" + esc(r["place"]),
              "DESCRIPTION:" + esc(note), "TRANSP:TRANSPARENT", "END:VEVENT"]
    return "\r\n".join(fold(x) for x in L + ["END:VCALENDAR"]) + "\r\n"


def load(name):
    path = HERE / name
    return json.loads(path.read_text()) if path.exists() else {}


def load_locked(name, default):
    """A locked file, or the readable one from before anything was locked."""
    found = VAULT.load(name)
    return found if found is not None else load(name + ".json") or default


def save_locked(name, value):
    VAULT.save(name, value)
    (HERE / (name + ".json")).unlink(missing_ok=True)


def fetch_results(racer, old, lists, pages):
    """All of one racer's results, with race details. Details of races over ten days old are fetched once."""
    rs = parse_results(get(BIO.format(racer["id"]) + "result&limit=1000"), racer["id"])
    if len(rs) < 0.9 * len(old):
        raise ValueError(f"only {len(rs)} results, {len(old)} before")
    known, today = {r["id"]: r for r in old if "of" in r}, dt.date.today()
    for r in rs:
        k = known.get(r["id"])
        if k and (today - dt.date.fromisoformat(r["date"])).days >= 10:
            r.update({x: k[x] for x in ("of", "behind", "penalty", "points", "par", "run1", "run2", "split") if x in k})
        else:
            pages.setdefault((r["id"], r["disc"]), []).append((racer, r))
    return rs


def fill_details(pages, lists):
    """Read each race page once, for every followed racer in it."""
    def one(item):
        (rid, disc), entries = item
        sex = entries[0][0]["sex"]
        try:
            return entries, parse_race(get(RACE + rid), lists[sex], disc, {x["code"] for x, _ in entries}), None
        except Exception as e:
            return entries, {}, f"race {rid}: {type(e).__name__}: {e}"
    bad = []
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        for entries, found, error in pool.map(one, pages.items()):
            if error:
                bad.append(error)
            for racer, r in entries:
                d = found.get(racer["code"], {})
                if r["date"] < SEASON_START:
                    d.pop("par", None)  # today's list says nothing about an old field
                r.update({k: v for k, v in d.items() if k != "points" or v is not None})
    return bad


def measure(racers, results, lists, today):
    """Look for racers Caleb should measure himself against, and add or retire them for the next run.
    Returns what his page says about each one, including favorites who would qualify."""
    meets = load_locked("meets", {"races": {}, "people": {}, "lists": {}})
    caleb = next(r for r in racers if r["slug"] == benchmarks.WHO)
    since = str(today - dt.timedelta(400))
    todo = [r for r in results if r["date"] >= since and r["disc"] in BEST_OF and not r["pos"].startswith("DNS")
            and (r["id"] not in meets["races"] or (today - dt.date.fromisoformat(r["date"])).days < 3)]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for r, found in zip(todo, pool.map(lambda r: entrants(get(RACE + r["id"])), todo)):
            if caleb["code"] not in found:
                continue
            meets["races"][r["id"]] = {"date": r["date"], "disc": r["disc"], "cat": r["cat"], "starts": list(found),
                                       "places": {c: x[0] for c, x in found.items() if x[0]}}
            meets["people"].update({c: [benchmarks.tidy(x[1]), x[2], x[3]] for c, x in found.items()})
    meets["races"] = {k: v for k, v in meets["races"].items() if v["date"] >= since}
    met = {c for r in meets["races"].values() for c in r["starts"]}
    meets["people"] = {c: v for c, v in meets["people"].items() if c in met}
    points = lists[caleb["sex"]]
    benchmarks.remember(meets, points, str(today))
    save_locked("meets", meets)

    ranked = benchmarks.rank(meets, points, caleb["code"], caleb["born"], str(today))
    add, drop = benchmarks.choose(ranked, racers, str(today))
    if add or drop:
        clubs = {r["Fiscode"]: r["Skiclub"] for r in points_file(current_list()[1])}
        keep = [r for r in racers if r["slug"] not in drop]
        for x in add:
            slug = re.sub(r"[^a-z]+", "-", unicodedata.normalize("NFKD", x["name"]).encode("ascii", "ignore").decode().lower()).strip("-")
            if any(r["slug"] == slug for r in keep):
                slug += "-" + x["code"]
            keep.append({"slug": slug, "name": x["name"], "code": x["code"], "id": x["id"], "sex": caleb["sex"], "born": x["born"],
                         "team": benchmarks.team(clubs.get(x["code"])), "carnivals": x["college"] > 5, "benchmark": str(today)})
        VAULT.save("benchmarks", [r for r in keep if r.get("benchmark")])
    slugs = {r["code"]: r for r in racers}
    return [{"slug": slugs[x["code"]]["slug"], "name": slugs[x["code"]]["name"], "team": slugs[x["code"]]["team"], "added": slugs[x["code"]].get("benchmark"),
             **{k: x[k] for k in ("met", "ahead", "gaps", "then", "climbed", "both", "beat")}}
            for x in ranked if x["code"] in slugs and (slugs[x["code"]].get("benchmark") or x["score"] >= benchmarks.ENOUGH - 1)]


def main():
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(EASTERN).date()
    global VAULT
    VAULT = vault.from_environment(HERE / "locked")
    for name in ("college", "points", "meets"):  # these were readable files before anything was locked
        if (HERE / (name + ".json")).exists():
            save_locked(name, load_locked(name, None))
    college.use(VAULT.load("college"))
    if VAULT.load("benchmarks") is None:  # they were in racers.json before anything was locked
        VAULT.save("benchmarks", [r for r in RACERS if r.get("benchmark")])
    chosen = [r for r in RACERS if not r.get("benchmark")]
    RACERS[:] = chosen + [r for r in VAULT.load("benchmarks") if r["code"] not in {c["code"] for c in chosen}]
    if any(r.get("benchmark") for r in load("racers.json")):
        (HERE / "racers.json").write_text("[\n" + ",\n".join(" " + json.dumps(r, ensure_ascii=False) for r in chosen) + "\n]\n")
    chosen = {r["slug"] for r in chosen}

    def stored(racer):
        """The name of a racer's locked file. A benchmark racer's doesn't show who it is."""
        return racer["slug"] if racer["slug"] in chosen else VAULT.hidden(racer["slug"])

    season, index = load("season.json"), load("index.json")
    old = {r["slug"]: (None if r["slug"] in chosen else VAULT.load(stored(r))) or load(f"racers/{r['slug']}.json") for r in RACERS}
    problems = []

    def attempt(name, fn, fallback):
        try:
            return fn()
        except Exception as e:  # keep the last good copy, and fail the run at the end
            problems.append(f"{name}: {type(e).__name__}: {e}")
            if fallback is None:
                raise
            return fallback

    lists = attempt("points", lambda: load_points(*current_list()), load_locked("points", None))
    pages, results = {}, {}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        jobs = {r["slug"]: pool.submit(fetch_results, r, old[r["slug"]].get("results", []), lists, pages) for r in RACERS}
        for slug, job in jobs.items():
            results[slug] = attempt("results of " + (slug if slug in chosen else "a benchmark racer"), job.result, old[slug].get("results", []))
    problems += fill_details(pages, lists)

    streams = season.get("streams", [])

    def schedule():
        page = get(BATES)
        s = parse_schedule(page)
        if len(s) < 8:
            raise ValueError(f"only {len(s)} races")
        streams[:] = watch.announced(page, "https://gobatesbobcats.com")
        for url in watch.SCHEDULES:
            streams.extend(attempt("streams", lambda: watch.announced(get(url), url[:url.index("/sports")]), []))
        return s

    def fis_races(eid):
        return parse_event(get(FIS + f"event-details.html?sectorcode=AL&eventid={eid}&seasoncode=2027"))

    raw = attempt("schedule", schedule, season.get("bates"))
    sched = [{**{k: v for k, v in r.items() if k != "sexes"}, "sex": x} for r in raw for x in r["sexes"]]

    def add_codes():
        need = sorted({host(r) for r in sched if host(r) and r["date"] >= str(today)})
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            return {f"{h} {x['date']} {x['disc']} {x['sex']}": x
                    for h, races in zip(need, pool.map(lambda h: fis_races(EVENTS[h]), need)) for x in races}

    codes = {**season.get("codes", {}), **attempt("FIS codes", add_codes, {})}
    for r in sched:
        x = codes.get(f"{host(r)} {r['date']} {r['disc']} {r['sex']}")
        if x:
            r["codex"], r["fis"] = x["codex"], RACE + x["id"]
            if "time" in x:
                r.setdefault("time", x["time"])

    def extras():
        """Every other race on the FIS calendar in the Northeast, and NorAm races anywhere in the US and Canada."""
        months = sorted({(today + dt.timedelta(d)).strftime("%m-%Y") for d in range(0, 130, 7)
                         if (today + dt.timedelta(d)).month in (1, 2, 3, 4, 11, 12)})
        url = "https://www.fis-ski.com/DB/alpine-skiing/calendar-results.html?sectorcode=AL&seasoncode=2027"
        asks = [(n, g, m) for n in ("USA", "CAN") for g in "MW" for m in months]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            found = pool.map(lambda a: parse_calendar(get(f"{url}&nationcode={a[0]}&gendercode={a[1]}&seasonmonth={a[2]}")), asks)
            events = {e[0]: (e[2], n) for (n, _, _), page in zip(asks, found) for e in page
                      if e[0] not in EVENTS.values() and (HILLS.search(e[2]) or "NAC" in e[3])}
            races = list(pool.map(fis_races, events))
        out = {}
        for (place, nation), rs in zip(events.values(), races):
            near = bool(HILLS.search(place))
            for x in rs:
                if x["date"] < str(today) or x["level"] not in LEVELS or not near and x["level"] != "NAC":
                    continue
                name = re.sub(r" (Resort|Ski Area|Mountain Resort|Ski Resort)?( / .*)?$", "", place).strip() or place
                out[x["codex"], x["date"]] = {
                    "date": x["date"], "event": name, "disc": x["disc"], "sex": x["sex"], "place": place, "nation": nation,
                    "near": near, "codex": x["codex"], "level": x["level"], **({"time": x["time"]} if "time" in x else {}),
                    "fis": RACE + x["id"]}
        if not events:
            raise ValueError("no events on the FIS calendar")
        return sorted(out.values(), key=lambda e: (e["date"], e["codex"]))

    checked, extra = season.get("checked"), season.get("extras", [])
    if not checked or (now - dt.datetime.fromisoformat(checked)).total_seconds() > 20 * 3600:
        fresh = attempt("extra races", extras, False)
        if fresh is not False:
            checked, extra = now.isoformat(timespec="seconds"), fresh
    extra = [e for e in extra if e["date"] >= str(today)]
    busy = {(r["date"], r["sex"]) for r in sched}

    # Start lists and running results from the FIS live feed, once per race.
    feeds = {}
    for r in sched + extra:
        if r.get("codex") and -2 <= (dt.date.fromisoformat(r["date"]) - today).days <= 2 and r["disc"] in BEST_OF:
            feed = attempt("live feed " + r["codex"], lambda: feed_for(r["codex"]), False)
            if feed and feed["starters"] and feed["date"] == r["date"]:
                feeds[r["codex"]] = feed

    def rule(r):
        return RULES.get(r.get("level"), RULE)

    def live_entry(r, code):
        feed = feeds[r["codex"]]
        table = {c: v.get(r["disc"]) for c, v in lists[r["sex"]].items()}
        st = livefeed.standing(feed, table, r["disc"], *rule(r))
        entry = {"date": r["date"], "event": r["event"], "disc": r["disc"], "url": "https://live.fis-ski.com/al/" + r["codex"]}
        size, first = len(entry), feed["runs"][0].get(code)
        if first and first[1]:
            times = [t for s, t in feed["runs"][0].values() if s == "finish" and t]
            entry["run1"] = {"place": 1 + sum(t < first[1] for t in times), "of": len(times)}
        if st and code in st["points"]:
            entry.update(place=st["place"][code], of=st["of"], points=st["points"][code], penalty=st["penalty"])
        elif any(run.get(code, ("",))[0] in ("dnf", "dsq", "dns") for run in feed["runs"]):
            entry["out"] = True
        return entry if len(entry) > size else None

    team = load("team.json")
    planned = {tuple(r.split(" ", 2)) for r in team["races"]}

    def on_team_calendar(racer, r):
        """Whether the racer's team has this race on its calendar, or None for teams whose calendar isn't known."""
        if (racer["team"], racer["sex"]) != (team["team"], team["sex"]):
            return None
        return any((r["date"], r["disc"]) == p[:2] and p[2] in r["event"] for p in planned)

    # What each racer's page shows.
    data = {}
    for racer in RACERS:
        res, code = results[racer["slug"]], racer["code"]
        mine, live = [], []
        for r in sched + extra:
            if r["sex"] != racer["sex"]:
                continue
            r = {k: v for k, v in r.items() if k not in ("sex", "nation", "near")} | {"_race": r}
            carnival = "level" not in r
            if carnival and not racer["carnivals"]:
                r["level"] = "UNI"
                r["other"] = not suits(racer, res, {**r, "level": "UNI", "near": True, "nation": "USA"})[0]
                if r["other"] or "fis" not in r:
                    continue
            elif not carnival:
                likely, why = suits(racer, res, r["_race"])
                on_plan = on_team_calendar(racer, r)
                if (r["date"], racer["sex"]) in busy and racer["carnivals"] and r["level"] != "NAC":
                    if not on_plan or r["level"] != "UNI":
                        continue
                    likely, why = False, "Same day as the carnival"
                elif on_plan is False and likely:
                    likely, why = False, "Not on the team's calendar"
                elif FAR.search(r["event"]) and not any(
                        FAR.search(r["event"]).group() in x["place"] and x["date"] >= str(today - dt.timedelta(730)) for x in res):
                    likely = False
                if r["date"] + r["disc"] in team["notes"] and "Whiteface" in r["event"]:
                    r["note"] = team["notes"][r["date"] + r["disc"]]
                r["other"] = not likely
                if why:
                    r["why"] = why
            if any(x["date"] == r["date"] and x["disc"] == r["disc"] for x in res) and r["date"] >= str(today - dt.timedelta(3)):
                r["done"] = True
            elif r.get("codex") in feeds:
                r["entered"] = code in feeds[r["codex"]]["starters"]
                if r["entered"] and r["date"] <= str(today):
                    e = live_entry(r["_race"], code)
                    if e:
                        live.append(e)
            if r["date"] >= str(today) and not r.get("other"):
                r["watch"] = watch.links(r["_race"], host(r), streams, r.get("codex") in feeds)
            mine.append(r)
        pts = {k: dict(v) for k, v in lists["racers"].get(code, {}).items()}
        counted = res + [{"date": e["date"], "disc": e["disc"], "points": e["points"], "penalty": e["penalty"]}
                         for e in live if e.get("points")]
        project(pts, counted)
        data[racer["slug"]] = {"racer": {k: racer[k] for k in ("slug", "name", "sex", "born", "team")} | {"fis_id": racer["id"]}
                               | ({"benchmark": racer["benchmark"]} if racer.get("benchmark") else {}),
                               "points": pts, "live": live, "races": mine, "results": res, "_counted": counted}

    fields = load("fields.json")

    # Races these racers have been in, latest first: the best guide to who turns up at the same hill again.
    held = {}
    for racer in RACERS:
        for r in results[racer["slug"]]:
            hill = HILLS.search(r["place"])
            if hill and r["date"] >= str(today - dt.timedelta(800)) and (r.get("of") or 0) >= 30:
                held[r["id"]] = (r["date"], r["id"], racer["sex"], r["disc"], r["cat"], hill.group())

    # This season's latest carnival in each event. Much the same teams race all of them, so it beats last year's field.
    carnival = {}
    for racer in RACERS:
        for r in results[racer["slug"]]:
            if racer["carnivals"] and r["cat"] == "UNI" and r["date"] >= SEASON_START and (r.get("of") or 0) >= 20:
                key = (racer["sex"], r["disc"])
                if key not in carnival or r["date"] > carnival[key][0]:
                    carnival[key] = (r["date"], r["id"])
    carnival = {k: v[1] for k, v in carnival.items()}

    def stand_in(r):
        """Who raced last time: this season's latest carnival, or the same one last year, or the same hill, event and
        level, or else a typical field."""
        if "level" in r:
            hill = HILLS.search(r["place"])
            same = max((h for h in held.values() if hill and h[2:] == (r["sex"], r["disc"], r["level"], hill.group())), default=None)
            key = same[1] if same else STAND_IN[r["sex"]].get(("NAC" if r["level"] == "NAC" else "FIS", r["disc"]))
        else:
            key = carnival.get((r["sex"], r["disc"])) or STAND_IN[r["sex"]].get((host(r), r["disc"]))
        if key and key not in fields:
            fields[key] = list(entrants(get(RACE + key)))
            (HERE / "fields.json").write_text(json.dumps(fields) + "\n")
        return fields.get(key)

    def forecasts():
        sims, maybe = {}, {}
        for r in sched + extra:
            if r["disc"] not in BEST_OF or r["date"] < str(today):
                continue
            d, table = r["disc"], lists[r["sex"]]
            entries = {}
            for racer in RACERS:
                m = next((x for x in data[racer["slug"]]["races"] if x["_race"] is r), None)
                p = data[racer["slug"]]["points"].get(d)
                if m and p and not m.get("other") and not m.get("done") and m.get("entered") is not False \
                        and not any(e["date"] == r["date"] for e in data[racer["slug"]]["live"]):
                    entries[racer["code"]] = (racer["slug"], m, p["official"])
            real = r.get("codex") in feeds
            codes = feeds[r["codex"]]["starters"] if real else entries and stand_in(r)
            if not entries or not codes:
                continue
            me = {}
            for code, (slug, _, off) in entries.items():
                fail, shift = form(results[slug], d, off, r["sex"])
                me[code] = (off, fail, shift)
            field = {c: table.get(c, {}).get(d) for c in [*codes, *(c for c in entries if c not in codes)]}
            kind = r.get("level", "UNI")
            kind = kind if kind in ("UNI", "NAC") else "FIS"
            # Many men in last year's carnival fields have left, and others with similar points start in their place.
            old = not real and kind == "UNI" and r["sex"] == "M" and (r["sex"], d) not in carnival
            crowd = forecast.refill(field) if old else field
            runs, odds = forecast.race(d, field, me, *rule(r), sex=r["sex"], kind=kind,
                                       ahead=(dt.date.fromisoformat(r["date"]) - today).days,
                                       seed=int(r["date"].replace("-", "")) + (d == "GS"))
            best = sorted((table[c][d], table[c]["name"]) for c in codes if d in table.get(c, {}))[:5]
            for code, (slug, m, off) in entries.items():
                m["forecast"] = forecast.summary(runs[code], odds[code], d, off)
                m["field"] = {"real": real, "size": len(field), "seed": 1 + sum(o is not None and o < off for o in field.values())}
                if real:
                    m["favorites"] = [{"name": n, "points": p} for p, n in best]
                m["forecast"]["start"] = forecast.start(crowd, code, kind)
                m["forecast"]["flip"] = forecast.flip(d, crowd, code, me[code][1], r["sex"], kind)
                if "level" not in m:
                    sims.setdefault((slug, d), []).append((m, runs[code]))
                else:
                    maybe.setdefault((slug, d), []).append(runs[code])
        for slug, x in data.items():
            for d in BEST_OF:
                p, runs = x["points"].get(d), sims.get((slug, d), [])
                if not p:
                    continue
                year = [r for r in results[slug] if r["disc"] == d and not r["pos"].startswith("DNS")
                        and r["date"] >= str(today - dt.timedelta(365))]
                p["form"] = {"starts": len(year), "scored": sum(r["points"] is not None for r in year)}
                out = forecast.season(p["official"], scores(x["_counted"], d), [s for _, s in runs])
                ranks = [v[d] for v in lists[x["racer"]["sex"]].values() if d in v]
                p["outlook"] = {"final": out["final"], "chance": out["improve"][-1] if runs else 0,
                                "rank": 1 + sum(v < out["final"][1] for v in ranks), "races": len(runs)}
                got, planned, others = scores(x["_counted"], d), [s for _, s in runs], maybe.get((slug, d), [])
                now, rest = forecast.base(got), starts_left(results[slug], d, today)
                p["june"] = {"now": now and round(now, 1), "scored": len(got), "last": rest}
                if rest and planned + others:
                    p["june"].update(forecast.june(p["official"], got, planned, others, rest))
                for (m, _), c in zip(runs, out["improve"]):
                    m["forecast"]["improved"] = c
        return True

    attempt("forecast", forecasts, True)

    data[benchmarks.WHO]["benchmarks"] = attempt(
        "benchmarks", lambda: measure(RACERS, results[benchmarks.WHO], lists, today), (VAULT.load(benchmarks.WHO) or {}).get("benchmarks", []))

    group = trends.group({s: x["results"] for s, x in data.items() if s in chosen})
    changed, stamp, limit = 0, now.strftime("%Y%m%dT%H%M%SZ"), str(today + dt.timedelta(SOON))
    (HERE / "racers").mkdir(exist_ok=True)
    for path in (HERE / "racers").iterdir():
        if path.stem not in chosen:
            path.unlink()
    for racer in RACERS:
        slug, x = racer["slug"], data[racer["slug"]]
        for r in x["races"]:
            r.pop("_race")
        x.pop("_counted")
        x["trends"] = trends.racer(x["results"])
        x["college"] = college.racer(racer, x["points"], lists[racer["sex"]])
        races = x.pop("races")
        x["schedule"], x["extras"] = [r for r in races if "level" not in r], [r for r in races if "level" in r]
        x = json.loads(json.dumps(x))
        if slug not in chosen:  # locked as a whole, so it can't be told that this racer is followed
            changed += VAULT.save(stored(racer), x)
            continue
        public, locked = vault.split_racer(x)
        changed += VAULT.save(slug, locked)
        if public == old[slug]:
            continue
        changed += 1
        (HERE / f"racers/{slug}.json").write_text(json.dumps(public, ensure_ascii=False, separators=(",", ":")) + "\n")
        feed = ics(x["schedule"] + [e for e in x["extras"] if e.get("entered") or
                                    not e["other"] and e.get("entered") is not False and e["date"] <= limit], racer, stamp)
        (HERE / f"racers/{slug}.ics").write_bytes(feed.encode())
        if slug == "caleb-stefanakos":  # the address people subscribed to first
            (HERE / "caleb.ics").write_bytes(feed.encode())
    known = {stored(r) for r in RACERS} | {"college", "points", "meets", "benchmarks", "index"}
    for path in VAULT.folder.glob("*.bin"):  # retired benchmarks
        if path.stem not in known:
            path.unlink()
    (HERE / "season.json").write_text(json.dumps({"checked": checked, "bates": raw, "codes": codes, "streams": streams, "extras": extra},
                                                 indent=1, ensure_ascii=False) + "\n")

    def line(racer):
        x = data[racer["slug"]]
        last = next((r for r in x["results"] if not r["pos"].startswith("DNS")), None)
        return {**x["racer"], "points": {d: {k: p.get(k) for k in ("official", "rank", "projected")}
                                         for d, p in x["points"].items() if d in BEST_OF},
                "last": last and {k: last.get(k) for k in ("date", "place", "disc", "pos", "of", "points")},
                "college": college.line(racer["code"]),
                "season": trends.season_line(x["results"], SEASON_START), "live": bool(x["live"])}

    lines = {r["slug"]: vault.split_line(line(r)) for r in RACERS if r["slug"] in chosen}
    changed += VAULT.save("index", {"racers": {s: x[1] for s, x in lines.items()}, "group": group, "college": college.study(),
                                    "benchmarks": [{**line(r), "file": stored(r)} for r in RACERS if r["slug"] not in chosen]})
    new = {"list": lists["list"], "racers": [x[0] for x in lines.values()]}
    # Unchanged data gets a new time stamp once a day, only to show the updater is alive.
    if changed or json.loads(json.dumps(new)) != {k: v for k, v in index.items() if k != "updated"} \
            or (now - dt.datetime.fromisoformat(index["updated"])).total_seconds() > 20 * 3600:
        (HERE / "index.json").write_text(json.dumps({"updated": now.isoformat(timespec="seconds"), **new},
                                                    indent=1, ensure_ascii=False) + "\n")
    print("files changed:", changed)
    if problems:
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main()
