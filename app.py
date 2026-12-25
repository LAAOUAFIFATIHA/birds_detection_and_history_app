"""Page web pour l'agriculteur : a quelles heures viennent les oiseaux ?

    python app.py                     ouvre la page ; les 2 jours precedents sont simules
    python app.py --sans-simulation   uniquement les vraies detections
    python app.py --demo              aujourd'hui est simule aussi, sans toucher a detections.db
    python app.py --reseau            accessible aussi depuis un telephone sur le meme Wi-Fi

Un jour ou la camera a vraiment marche n'est jamais remplace par une simulation.

Aucune bibliotheque a installer et aucun acces Internet necessaire.
"""
import argparse
import json
import random
import socket
import tempfile
import threading
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import journal

PAGE = Path(__file__).resolve().parent / "web" / "index.html"


# Nombre moyen de visites inventees par heure : surtout tot le matin et en fin d'apres-midi
SIMULATED_VISITS = {5: 1, 6: 4, 7: 5, 8: 2, 9: 1, 12: 1, 15: 1, 16: 2, 17: 3, 18: 3, 19: 1}


def simulate_day(db, day):
    """Invente une journee, camera allumee de 5 h a 21 h, et la note dans "simulated"."""
    rng = random.Random(day.isoformat())    # la meme journee donne toujours les memes oiseaux
    now = datetime.now()
    db.execute("INSERT INTO simulated VALUES (?)", (day.isoformat(),))
    for m in range(5 * 60, 21 * 60):
        t = datetime.combine(day, datetime.min.time()) + timedelta(minutes=m)
        if t > now:
            break
        db.execute("INSERT INTO camera VALUES (?)", (t.strftime("%Y-%m-%d %H:%M"),))
        if rng.random() < SIMULATED_VISITS.get(t.hour, 0) / 60:
            stamp = t.strftime("%Y-%m-%d %H:%M:%S")
            db.execute("INSERT INTO visits (start, end, birds, conf) VALUES (?, ?, ?, ?)",
                       (stamp, stamp, rng.randint(1, 4), 0.9))


def keep_simulated(db, wanted):
    """Garde simules seulement les jours demandes. Les vraies detections ne sont jamais touchees."""
    with db:
        existing = {date.fromisoformat(d) for (d,) in db.execute("SELECT day FROM simulated")}
        for day in existing - wanted:
            limits = (day.isoformat(), (day + timedelta(days=1)).isoformat())
            db.execute("DELETE FROM visits WHERE start >= ? AND start < ?", limits)
            db.execute("DELETE FROM camera WHERE minute >= ? AND minute < ?", limits)
            db.execute("DELETE FROM simulated WHERE day = ?", limits[:1])
        for day in wanted - existing:
            real = db.execute("SELECT 1 FROM camera WHERE minute LIKE ?", (f"{day}%",)).fetchone()
            if not real:
                simulate_day(db, day)


class Handler(BaseHTTPRequestHandler):
    db_path = journal.DB

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            self.reply(200, "text/html; charset=utf-8", PAGE.read_bytes())
        elif url.path == "/api/oiseaux":
            back = parse_qs(url.query).get("il_y_a", ["0"])[0]
            if back not in ("0", "1", "2"):     # aujourd'hui, hier, avant-hier
                return self.reply(400, "text/plain; charset=utf-8", b"jour invalide")
            self.reply(200, "application/json", json.dumps(self.data(int(back))).encode())
        else:
            self.reply(404, "text/plain; charset=utf-8", b"introuvable")

    def data(self, back):
        now = datetime.now()
        day = now.date() - timedelta(days=back)
        db = journal.connect(self.db_path)
        try:
            return {
                "day": day.isoformat(),
                "now": now.hour * 60 + now.minute if back == 0 else None,
                "status": journal.camera_status(db, now),
                **journal.summary(db, day),
            }
        finally:
            db.close()

    def reply(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass    # pas de ligne dans le terminal a chaque visite de la page


def local_ip():
    """Adresse de ce PC sur le Wi-Fi (aucune donnee n'est envoyee)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="simule aussi aujourd'hui")
    parser.add_argument("--sans-simulation", action="store_true", help="retire les jours simules")
    parser.add_argument("--sans-navigateur", action="store_true", help="n'ouvre pas la page")
    parser.add_argument("--reseau", action="store_true", help="ouvrir aux telephones du meme Wi-Fi")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        if args.demo:
            Handler.db_path = Path(tmp) / "demo.db"
            back = [0, 1, 2]
        else:
            back = [] if args.sans_simulation else [1, 2]    # hier et avant-hier
        db = journal.connect(Handler.db_path)
        keep_simulated(db, {date.today() - timedelta(days=n) for n in back})
        db.close()

        server = ThreadingHTTPServer(("0.0.0.0" if args.reseau else "127.0.0.1", args.port), Handler)
        print(f"Page ouverte sur http://localhost:{args.port}", flush=True)
        print("Laissez ce terminal ouvert : la page s'arrete avec lui (Ctrl + C).", flush=True)
        if args.reseau and local_ip():
            print(f"Depuis un telephone : http://{local_ip()}:{args.port}", flush=True)
        if not args.sans_navigateur:
            threading.Timer(0.5, webbrowser.open, [f"http://localhost:{args.port}"]).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
