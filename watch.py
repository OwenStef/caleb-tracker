"""Where to follow each race: video and live timing links. Standard library only.

No host had announced a stream when this was written (December 2026), so every place below is marked unconfirmed.
Links become confirmed by themselves when a school adds one to that race's line on its schedule page, or when FIS
live timing opens for the race. Checked by hand: each address is linked from the host's own site.
"""
import datetime as dt
import html
import re

SCHEDULES = ("https://athletics.middlebury.edu/sports/alpine-skiing/schedule/2027",)   # besides the Bates one
NSN = "https://www.nsnsports.net/colleges/"
VIDEO = {
    "Bates": [("Bates on NSN", NSN + "bates/"), ("Bates on YouTube", "https://www.youtube.com/@batessports")],
    "Saint Michael's": [("Saint Michael's on FloCollege", "https://go.flocollege.com/teams/ne10-saint-michaels"),
                        ("NSN", "https://www.nsnsports.net/")],
    "Dartmouth": [("Dartmouth video page", "https://dartmouthsports.com/watch"),
                  ("Dartmouth on YouTube", "https://www.youtube.com/channel/UCoYzGP4230LE-8wRHk5Z6Ug")],
    "UVM": [("UVM skiing on X, for announcements", "https://x.com/UVMskiing")],
    "Middlebury": [("Middlebury on NSN", NSN + "middlebury/"),
                   ("Middlebury on YouTube", "https://www.youtube.com/channel/UCaVMg-d-l2Dh8h5CR1AG8zw")],
    "Colby": [("Colby on NSN", NSN + "colby/"), ("Colby live events", "https://colbyathletics.com/coverage")],
}
BULLITT = ("Bullitt live timing", "https://www.bullitttiming.com/live")
US_NORAM = ("U.S. Ski & Snowboard on Outside TV", "https://watch.outsideonline.com/live-events/usss")
US_CLUBS = ("Live-Timing.com", "https://www.live-timing.com/races.php")


def announced(page, base):
    """Watch and live timing links a school has put on its schedule page: [{date, name, url, kind}]."""
    out = []
    for tag in re.findall(r"<a\b[^>]*>", page):
        label = re.search(r'aria-label="([^"]*)"', tag)
        link = re.search(r'href="([^"]+)"', tag)
        m = label and re.match(r"(.*?) (?:for|of) .*? on (\w+ \d{1,2}, \d{4})", html.unescape(label[1]))
        if not m or not link or not re.search(r"\b(watch|video|stream|live)", m[1], re.I) or re.search("audio|listen", m[1], re.I):
            continue
        url = html.unescape(link[1])
        x = {"date": str(dt.datetime.strptime(m[2], "%B %d, %Y").date()), "name": m[1].strip(),
             "url": url if url.startswith("http") else base + url,
             "kind": "timing" if re.search("stat|timing|result|scor", m[1], re.I) else "video"}
        if x["url"].startswith("http") and x not in out:
            out.append(x)
    return out


def links(race, host, found, on_fis):
    """host: the school running a carnival, if known. on_fis: whether FIS live timing has this race already."""
    carnival = "level" not in race
    out = [{"name": x["name"], "url": x["url"], "kind": x["kind"], "confirmed": True}
           for x in found if carnival and x["date"] == race["date"]]
    if race.get("codex") and (on_fis or not carnival):
        out.append({"name": "FIS live timing", "url": "https://live.fis-ski.com/al/" + race["codex"], "kind": "timing",
                    "confirmed": on_fis})
    if carnival:
        maybe = [("video", v) for v in VIDEO.get(host, [])] + [("timing", BULLITT)]
    elif race["level"] == "NAC":
        maybe = [("video", US_NORAM)] if race["nation"] == "USA" else []
    else:
        maybe = [("timing", US_CLUBS)] if race["nation"] == "USA" else []
    have = {x["url"] for x in out}
    # Once a stream is announced, the guesses would only distract.
    return out + [{"name": n, "url": u, "kind": k, "confirmed": False} for k, (n, u) in maybe
                  if u not in have and not (k == "video" and any(x["kind"] == "video" for x in out))]
