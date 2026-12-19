#!/usr/bin/env python3
"""Flugtracker: verfolgt Flugzeuge per Kennzeichen über die freie adsb.lol-API
und dokumentiert jeden Flug (Start, Landung, Dauer, Höhe, Strecke).

Aufruf:  python3 tracker.py D-BETI [WEITERE-KENNZEICHEN ...]
Daten:   flights.db (SQLite), flights.csv, tracks/<kennz>_<flug-id>.geojson
"""
import csv, json, math, os, sqlite3, sys, time, urllib.request
from datetime import datetime, timezone

API = "https://api.adsb.lol/v2/reg/{}"
POLL_S = 30            # Abfrageintervall
GAP_END_S = 15 * 60    # so lange ohne Signal = Flug beendet
BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "flights.db")
CSV = os.path.join(BASE, "flights.csv")
TRACKS = os.path.join(BASE, "tracks")


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS positions(reg TEXT, hex TEXT, ts REAL, lat REAL, lon REAL,
        alt_ft INTEGER, gs_kt REAL, track REAL, callsign TEXT, squawk TEXT, on_ground INTEGER,
        flight_id INTEGER);
    CREATE TABLE IF NOT EXISTS flights(id INTEGER PRIMARY KEY, reg TEXT, hex TEXT, type TEXT,
        callsign TEXT, start_ts REAL, end_ts REAL, start_lat REAL, start_lon REAL,
        end_lat REAL, end_lon REAL, max_alt_ft INTEGER, dist_km REAL, points INTEGER,
        finished INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
    """)
    c.execute("INSERT OR IGNORE INTO meta VALUES('since', ?)", (str(time.time()),))
    c.commit()
    return c


def fetch(reg):
    req = urllib.request.Request(API.format(reg), headers={"User-Agent": "flugtracker/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def close_flight(c, fid):
    rows = c.execute("SELECT lat,lon,alt_ft,ts FROM positions WHERE flight_id=? AND lat IS NOT NULL ORDER BY ts",
                     (fid,)).fetchall()
    dist = sum(km(rows[i][:2], rows[i + 1][:2]) for i in range(len(rows) - 1)) if rows else 0
    maxalt = max((r[2] for r in rows if r[2] is not None), default=None)
    end = rows[-1] if rows else (None, None, None, None)
    c.execute("UPDATE flights SET finished=1,end_lat=?,end_lon=?,max_alt_ft=?,dist_km=?,points=? WHERE id=?",
              (end[0], end[1], maxalt, round(dist, 1), len(rows), fid))
    c.commit()
    f = c.execute("SELECT reg,callsign,start_ts,end_ts FROM flights WHERE id=?", (fid,)).fetchone()
    os.makedirs(TRACKS, exist_ok=True)
    gj = {"type": "Feature", "properties": {"reg": f[0], "callsign": f[1], "start": iso(f[2]), "end": iso(f[3])},
          "geometry": {"type": "LineString", "coordinates": [[r[1], r[0], r[2] or 0] for r in rows]}}
    with open(os.path.join(TRACKS, f"{f[0]}_{fid}.geojson"), "w") as fh:
        json.dump(gj, fh)
    export_csv(c)
    print(f"[{iso(time.time())}] Flug {fid} ({f[0]}) beendet: {iso(f[2])} -> {iso(f[3])}, "
          f"{round(dist)} km, max {maxalt} ft", flush=True)


def export_csv(c):
    with open(CSV, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "kennzeichen", "hex", "typ", "callsign", "start_utc", "ende_utc", "dauer_min",
                    "start_lat", "start_lon", "ende_lat", "ende_lon", "max_hoehe_ft", "strecke_km", "punkte",
                    "abgeschlossen"])
        for r in c.execute("SELECT id,reg,hex,type,callsign,start_ts,end_ts,start_lat,start_lon,end_lat,end_lon,"
                           "max_alt_ft,dist_km,points,finished FROM flights ORDER BY start_ts"):
            w.writerow([r[0], r[1], r[2], r[3], r[4], iso(r[5]), iso(r[6]), round((r[6] - r[5]) / 60),
                        *r[7:]])


def main(regs, dauer=None):
    c = db()
    stop = time.time() + dauer if dauer else None
    print(f"Tracke {', '.join(regs)} alle {POLL_S}s über adsb.lol", flush=True)
    while not stop or time.time() < stop:
        now = time.time()
        for reg in regs:
            try:
                data = fetch(reg)
            except Exception as e:
                print(f"[{iso(now)}] Fehler bei {reg}: {e}", flush=True)
                continue
            open_f = c.execute("SELECT id,end_ts FROM flights WHERE reg=? AND finished=0", (reg,)).fetchone()
            ac = (data.get("ac") or [None])[0]
            if ac and ac.get("lat") is not None:
                ts = data["now"] / 1000 - float(ac.get("seen_pos", 0))
                alt = ac.get("alt_baro")
                ground = alt == "ground"
                if not open_f:
                    c.execute("INSERT INTO flights(reg,hex,type,callsign,start_ts,end_ts,start_lat,start_lon) "
                              "VALUES(?,?,?,?,?,?,?,?)", (reg, ac.get("hex"), ac.get("t"),
                              (ac.get("flight") or "").strip(), ts, ts, ac["lat"], ac["lon"]))
                    fid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                    print(f"[{iso(now)}] {reg} gesichtet -> neuer Flug {fid} "
                          f"({ac.get('t')}, {(ac.get('flight') or '').strip()})", flush=True)
                else:
                    fid = open_f[0]
                    c.execute("UPDATE flights SET end_ts=?, callsign=COALESCE(NULLIF(?, ''), callsign) WHERE id=?",
                              (ts, (ac.get("flight") or "").strip(), fid))
                c.execute("INSERT INTO positions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (reg, ac.get("hex"), ts, ac["lat"], ac["lon"], None if ground else alt,
                           ac.get("gs"), ac.get("track"), (ac.get("flight") or "").strip(),
                           ac.get("squawk"), int(ground), fid))
                c.commit()
            elif open_f and now - open_f[1] > GAP_END_S:
                close_flight(c, open_f[0])
        time.sleep(max(0, min(POLL_S, stop - time.time())) if stop else POLL_S)


if __name__ == "__main__":
    # Kennzeichen als Argumente oder eins pro Zeile in flugzeuge.txt.
    # DAUER=Sekunden beendet den Lauf nach dieser Zeit (für GitHub Actions).
    regs = sys.argv[1:]
    liste = os.path.join(BASE, "flugzeuge.txt")
    if not regs and os.path.exists(liste):
        regs = [l.split("#")[0].split()[0] for l in open(liste) if l.split("#")[0].strip()]
    main([r.upper() for r in regs if r] or ["D-BETI"], float(os.environ.get("DAUER", 0)) or None)
