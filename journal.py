"""Journal des oiseaux : enregistre les detections dans detections.db (SQLite).

Une ligne de "visits" = une visite : des oiseaux presents sans interruption de plus
de GAP secondes. Un oiseau qui reste 5 minutes compte donc une fois, pas a chaque image.
"camera" garde les minutes ou la camera marchait, pour distinguer "aucun oiseau"
de "camera eteinte".
"""
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

DB = Path(__file__).resolve().parent / "detections.db"
GAP = 30           # secondes sans oiseau avant de compter une nouvelle visite
CAMERA_GAP = 2     # minutes sans image avant de dire que la camera est eteinte
PEAK_SHARE = 0.5   # une heure est "chargee" a partir de 50 % de l'heure maximale

SCHEMA = """
CREATE TABLE IF NOT EXISTS visits (
    id INTEGER PRIMARY KEY,
    start TEXT NOT NULL,      -- heure locale, "2026-12-18 06:42:10"
    end TEXT NOT NULL,
    birds INTEGER NOT NULL,   -- plus grand nombre d'oiseaux vus en meme temps
    conf REAL NOT NULL        -- meilleure confiance du modele
);
CREATE INDEX IF NOT EXISTS visits_start ON visits(start);
CREATE TABLE IF NOT EXISTS camera (minute TEXT PRIMARY KEY);  -- "2026-12-18 06:42"
CREATE TABLE IF NOT EXISTS simulated (day TEXT PRIMARY KEY);   -- jours inventes, "2026-12-16"
"""


def connect(path=DB):
    db = sqlite3.connect(path, timeout=10)
    db.executescript(SCHEMA)
    return db


class Recorder:
    """A appeler une fois par image, meme quand il n'y a pas d'oiseau."""

    def __init__(self, path=DB):
        self.db = connect(path)
        self.visit = None       # id de la visite en cours
        self.hour = None        # heure de debut de cette visite
        self.last_seen = None
        self.minute = None

    def update(self, birds, conf=0.0, now=None):
        now = now or datetime.now()
        minute = now.strftime("%Y-%m-%d %H:%M")
        if minute != self.minute:
            self.minute = minute
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO camera VALUES (?)", (minute,))
        if not birds:
            return

        stamp = now.strftime("%Y-%m-%d %H:%M:%S")
        hour = stamp[:13]
        same_visit = (self.visit is not None and hour == self.hour
                      and now - self.last_seen <= timedelta(seconds=GAP))
        with self.db:
            if same_visit:
                self.db.execute(
                    "UPDATE visits SET end = ?, birds = max(birds, ?), conf = max(conf, ?) WHERE id = ?",
                    (stamp, birds, conf, self.visit))
            else:
                self.visit = self.db.execute(
                    "INSERT INTO visits (start, end, birds, conf) VALUES (?, ?, ?, ?)",
                    (stamp, stamp, birds, conf)).lastrowid
                self.hour = hour
        self.last_seen = now

    def close(self):
        self.db.close()


def find_peaks(values):
    """Regroupe les heures chargees qui se suivent : [{from, to, birds}], la plus forte d'abord."""
    top = max((v for v in values if v), default=0)
    peaks, run = [], None
    for h, v in enumerate(values + [None]):
        if top and v and v >= top * PEAK_SHARE:
            run = run or {"from": h, "birds": 0}
            run["to"] = h + 1
            run["birds"] += v
        elif run:
            peaks.append(run)
            run = None
    return sorted(peaks, key=lambda p: -p["birds"])


def camera_periods(db, day):
    """Periodes ou la camera marchait ce jour-la : [[debut, fin]] en minutes depuis minuit."""
    periods = []
    for (clock,) in db.execute("SELECT substr(minute, 12) FROM camera WHERE minute LIKE ? ORDER BY minute",
                               (f"{day}%",)):
        m = int(clock[:2]) * 60 + int(clock[3:])
        if periods and m - periods[-1][1] < CAMERA_GAP:
            periods[-1][1] = m + 1
        else:
            periods.append([m, m + 1])
    return periods


def camera_status(db, now):
    """Etat actuel, d'apres les vraies detections : {on, since}, ou None si elle n'a jamais marche."""
    rows = db.execute("SELECT minute FROM camera WHERE substr(minute, 1, 10) NOT IN (SELECT day FROM simulated)"
                      " AND minute <= ? ORDER BY minute DESC", (now.strftime("%Y-%m-%d %H:%M"),))
    minutes = (datetime.strptime(m, "%Y-%m-%d %H:%M") for (m,) in rows)
    last = next(minutes, None)
    if last is None:
        return None
    if now - last >= timedelta(minutes=CAMERA_GAP):
        return {"on": False, "since": (last + timedelta(minutes=1)).isoformat()}
    start = last
    for m in minutes:
        if start - m > timedelta(minutes=CAMERA_GAP):
            break
        start = m
    return {"on": True, "since": start.isoformat()}


def summary(db, day):
    """Statistiques d'une journee. Une heure vaut None quand la camera etait eteinte."""
    like = (f"{day}%",)
    birds = dict(db.execute(
        "SELECT CAST(substr(start, 12, 2) AS INTEGER), SUM(birds) FROM visits WHERE start LIKE ? GROUP BY 1", like))
    camera_on = {h for (h,) in db.execute(
        "SELECT DISTINCT CAST(substr(minute, 12, 2) AS INTEGER) FROM camera WHERE minute LIKE ?", like)}
    visits, last = db.execute("SELECT COUNT(*), substr(MAX(end), 12, 5) FROM visits WHERE start LIKE ?", like).fetchone()

    hours = [birds.get(h, 0) if h in camera_on else None for h in range(24)]
    return {
        "total": sum(birds.values()),
        "visits": visits,
        "last_bird": last,               # "18:42", ou None
        "hours": hours,
        "peaks": find_peaks(hours),
        "camera": camera_periods(db, day),
        "simulated": db.execute("SELECT 1 FROM simulated WHERE day = ?", (str(day),)).fetchone() is not None,
    }
