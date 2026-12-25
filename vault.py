"""Encrypted storage for predictions and comparisons, which the site shows only with the password.

Everything here is public, so hiding a section on the page would hide nothing. Files in locked/ are JSON, gzipped,
then encrypted with AES-256-GCM. The key comes from the password with PBKDF2, and locked/lock.json holds the salt
and a known value that shows whether a password is right. common.js does the same steps in reverse.

The password is the TRACKER_PASSWORD secret in GitHub Actions. Without it nothing is written. To change it, save the
old one as TRACKER_OLD_PASSWORD, update TRACKER_PASSWORD, run the workflow once, and delete the old one.
"""
import base64
import gzip
import hashlib
import hmac
import json
import os
import pathlib
import secrets
import unicodedata

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROUNDS, SHORTEST, WORD = 600_000, 12, "caleb-tracker"


def clean(password):
    return unicodedata.normalize("NFKC", password or "").strip()


def derive(password, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", clean(password).encode(), salt, rounds, 32)


class Vault:
    def __init__(self, folder, password, old=None):
        self.folder, self.lock = pathlib.Path(folder), pathlib.Path(folder) / "lock.json"
        if len(clean(password)) < SHORTEST:
            raise SystemExit(f"Nothing was updated: TRACKER_PASSWORD is missing or shorter than {SHORTEST} characters. "
                             "Set it under Settings > Secrets and variables > Actions.")
        if not self.lock.exists():
            if self.folder.exists() and any(self.folder.iterdir()):
                raise SystemExit("Nothing was updated: locked/ has files but no lock.json.")
            return self.start(password)
        for candidate in (password, old):
            if candidate and self.open(candidate):
                break
        else:
            raise SystemExit("Nothing was updated: the password doesn't match the locked files. If you changed it, save the "
                             "old one as TRACKER_OLD_PASSWORD and run this again.")
        if candidate is not password and clean(candidate) != clean(password):
            plain = {p: self.decrypt(p.stem, p.read_bytes()) for p in self.folder.glob("*.bin")}
            named = {self.hidden(x["slug"]): x["slug"] for x in self.load("benchmarks") or []}
            self.start(password)
            for path, data in plain.items():
                path.unlink()
                name = self.hidden(named[path.stem]) if path.stem in named else path.stem
                (self.folder / f"{name}.bin").write_bytes(self.encrypt(name, data))

    def start(self, password):
        self.folder.mkdir(exist_ok=True)
        salt = secrets.token_bytes(16)
        self.key = derive(password, salt, ROUNDS)
        self.lock.write_text(json.dumps({"salt": base64.b64encode(salt).decode(), "rounds": ROUNDS,
                                         "check": base64.b64encode(self.encrypt("lock", WORD.encode())).decode()}) + "\n")

    def open(self, password):
        lock = json.loads(self.lock.read_text())
        self.key = derive(password, base64.b64decode(lock["salt"]), lock["rounds"])
        try:
            return self.decrypt("lock", base64.b64decode(lock["check"])) == WORD.encode()
        except InvalidTag:
            return False

    def encrypt(self, name, data):
        nonce = secrets.token_bytes(12)
        return nonce + AESGCM(self.key).encrypt(nonce, data, name.encode())

    def decrypt(self, name, data):
        return AESGCM(self.key).decrypt(data[:12], data[12:], name.encode())

    def hidden(self, slug):
        """A file name that doesn't say who it is about."""
        return hmac.new(self.key, slug.encode(), "sha256").hexdigest()[:20]

    def load(self, name):
        path = self.folder / f"{name}.bin"
        return json.loads(gzip.decompress(self.decrypt(name, path.read_bytes()))) if path.exists() else None

    def save(self, name, value):
        """Write only when the content changed, because encrypting the same thing twice looks different."""
        value = json.loads(json.dumps(value))
        if self.load(name) == value:
            return False
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        (self.folder / f"{name}.bin").write_bytes(self.encrypt(name, gzip.compress(text, mtime=0)))
        return True


def from_environment(folder):
    return Vault(folder, os.environ.get("TRACKER_PASSWORD"), os.environ.get("TRACKER_OLD_PASSWORD"))


# What stays public. Anything not named here is locked, so a new field can't slip out by accident.
RACER = ("slug", "name", "sex", "born", "team", "fis_id")
POINTS = ("official", "rank", "penalty")
RACE = ("date", "event", "disc", "place", "codex", "fis", "time", "note", "level", "other", "why", "entered", "done", "watch")
RESULT = ("id", "date", "place", "nation", "cat", "disc", "pos", "points", "bio", "url", "of", "penalty", "behind",
          "run1", "run2", "split", "par")
LIVE = ("date", "event", "disc", "url", "run1", "place", "of", "points", "penalty", "out")
LINE = ("slug", "name", "sex", "born", "team", "fis_id", "last", "season", "live")


def split(value, names):
    """(public part, locked part) of one dictionary."""
    return {k: v for k, v in value.items() if k in names}, {k: v for k, v in value.items() if k not in names}


def race_key(r):
    return "|".join((r["date"], r["event"], r["disc"], r.get("codex", "")))


def split_racer(x):
    """One racer's page data as (public, locked). common.js puts them back together."""
    public, locked = {}, {k: v for k, v in x.items() if k not in ("racer", "points", "live", "results", "schedule", "extras")}
    public["racer"], locked["racer"] = split(x["racer"], RACER)
    points = {d: split(p, POINTS) for d, p in x["points"].items()}
    public["points"], locked["points"] = {d: p[0] for d, p in points.items()}, {d: p[1] for d, p in points.items() if p[1]}
    public["live"] = [split(e, LIVE)[0] for e in x["live"]]
    public["results"] = [split(r, RESULT)[0] for r in x["results"]]
    locked["races"] = {}
    for part in ("schedule", "extras"):
        public[part] = []
        for r in x[part]:
            shown, rest = split(r, RACE)
            public[part].append(shown)
            if rest:
                locked["races"][race_key(r)] = rest
    return public, locked


def split_line(x):
    """One racer's row in index.json as (public, locked)."""
    public, locked = split(x, LINE + ("points",))
    points = {d: split(p, POINTS) for d, p in x["points"].items()}
    public["points"], locked["points"] = {d: p[0] for d, p in points.items()}, {d: p[1] for d, p in points.items()}
    return public, locked
