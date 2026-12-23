#!/usr/bin/env python3
"""Holt den kompletten Flugweg der letzten 24 Stunden je Flugzeug von adsb.lol
(/1/trace/full/{hex}), zerlegt ihn in Flüge und speichert sie in flights.db.

Läuft alle paar Stunden; Überschneidungen mit früheren Läufen werden zusammengeführt.
flugzeuge.txt: pro Zeile "KENNZEICHEN [HEX]". Fehlt der Hex-Code, wird er per
/v2/reg gesucht (klappt nur, wenn das Flugzeug gerade sendet) und eingetragen.
"""
import gzip, json, os, sys, time, urllib.error, urllib.request

import tracker  # db(), close_flight(), export_csv()

BASE = os.path.dirname(os.path.abspath(__file__))
LISTE = os.path.join(BASE, "flugzeuge.txt")
STATUS = os.path.join(BASE, "hex_status.json")       # je Kennzeichen: bestätigt / abweichend / offen
HINWEISE = os.path.join(BASE, "neue_hinweise.md")    # wird vom Workflow als GitHub-Issue gemeldet
API = "https://api.adsb.lol"
SPLIT_GAP_S = 20 * 60     # so lange ohne Position = neuer Flug
OPEN_S = 15 * 60          # letzte Position jünger als das = Flug läuft noch
STOP_GAP_S = 5 * 60       # Zwischenlandung: mindestens 5 min ohne Signal,
STOP_ALT = 4000           # davor und danach unter 4.000 ft
STOP_KM = 8               # und höchstens 8 km auseinander
MIN_AIR = 5               # Segmente mit weniger Luftpunkten ignorieren (Rollen, Bodentests)


def get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": "flugtracker/1.0", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def read_list():
    rows = []
    for line in open(LISTE):
        parts = line.split("#")[0].split()
        if parts:
            rows.append([parts[0].upper(), parts[1].lower() if len(parts) > 1 else None])
    return rows


def write_list(rows):
    with open(LISTE, "w") as fh:
        fh.write("# Kennzeichen [ICAO-Hex]. Fehlt der Hex-Code, sucht der Tracker ihn selbst.\n")
        for reg, hx in rows:
            fh.write(f"{reg} {hx}\n" if hx else f"{reg}\n")


def lade_status():
    try:
        return json.load(open(STATUS))
    except (OSError, ValueError):
        return {}


def pruefe(status, reg, hx, adsb_reg, now):
    """Vergleicht das Kennzeichen, unter dem adsb.lol den Hex-Code führt, mit unserem.
    Gibt False zurück, wenn der Code zu einem anderen Flugzeug gehört."""
    alt = status.get(reg, {})
    if not adsb_reg:
        return True
    ok = adsb_reg.upper() == reg
    neu = {"hex": hx, "status": "bestätigt" if ok else "abweichend", "adsb": adsb_reg.upper(), "seit": round(now)}
    if alt.get("hex") == hx and alt.get("status") == neu["status"]:
        return ok
    status[reg] = neu
    if ok:
        print(f"{reg} ({hx}): Hex-Code bestätigt")
    else:
        print(f"{reg} ({hx}): Achtung, adsb.lol führt diesen Hex-Code als {adsb_reg}. Flüge werden nicht übernommen.")
        with open(HINWEISE, "a") as fh:
            fh.write(f"- **{reg}**: Der eingetragene Hex-Code `{hx}` gehört laut adsb.lol zu **{adsb_reg.upper()}**. "
                     f"Flüge unter diesem Code werden nicht übernommen. Bitte den Code in `flugzeuge.txt` prüfen.\n")
    return ok


def tief(alt):
    return alt == "ground" or alt is None or alt <= STOP_ALT


def zwischenstopp(a, b):
    """Kurze Landung ohne Bodenempfang: eine Lücke von einigen Minuten, vorher und nachher tief
    und fast am selben Ort. a, b: (ts, lat, lon, alt)."""
    return (b[0] - a[0] >= STOP_GAP_S and tief(a[3]) and tief(b[3])
            and tracker.km((a[1], a[2]), (b[1], b[2])) <= STOP_KM)


def segments(trace, t0):
    """readsb-Trace -> Liste von Flügen (Listen von Punkten)."""
    segs, cur, last = [], [], None
    for p in trace:
        ts = t0 + p[0]
        new_leg = isinstance(p[6], int) and p[6] & 2
        stopp = cur and p[1] is not None and zwischenstopp((cur[-1][0], *cur[-1][1][1:4]), (ts, *p[1:4]))
        if cur and (new_leg or stopp or ts - last > SPLIT_GAP_S):
            segs.append(cur)
            cur = []
        if p[1] is not None:
            cur.append((ts, p))
        last = ts
    if cur:
        segs.append(cur)
    out = []
    for s in segs:
        air = [x for x in s if x[1][3] != "ground"]
        if len(air) < MIN_AIR:
            continue
        # Bodenpunkte vor dem Start und nach der Landung abschneiden, bis auf je einen
        i = next(k for k, x in enumerate(s) if x[1][3] != "ground")
        j = len(s) - next(k for k, x in enumerate(reversed(s)) if x[1][3] != "ground")
        out.append(s[max(0, i - 1):min(len(s), j + 1)])
    return out


def store(c, reg, hx, typ, seg, now):
    start, end = seg[0][0], seg[-1][0]
    ex = c.execute("SELECT id FROM flights WHERE reg=? AND start_ts<=? AND end_ts>=? ORDER BY start_ts LIMIT 1",
                   (reg, end + 60, start - 120)).fetchone()
    if ex:
        fid = ex[0]
        c.execute("DELETE FROM positions WHERE flight_id=? AND ts BETWEEN ? AND ?", (fid, start - 1, end + 1))
    else:
        c.execute("INSERT INTO flights(reg,hex,type,callsign,start_ts,end_ts,start_lat,start_lon) VALUES(?,?,?,?,?,?,?,?)",
                  (reg, hx, typ, "", start, end, seg[0][1][1], seg[0][1][2]))
        fid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    callsign = ""
    for ts, p in seg:
        extra = p[8] if len(p) > 8 and isinstance(p[8], dict) else {}
        cs = (extra.get("flight") or "").strip()
        callsign = cs or callsign
        ground = p[3] == "ground"
        c.execute("INSERT INTO positions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (reg, hx, ts, p[1], p[2], None if ground or p[3] is None else int(p[3]), p[4], p[5], cs,
                   extra.get("squawk"), int(ground), fid))
    first = c.execute("SELECT ts,lat,lon FROM positions WHERE flight_id=? ORDER BY ts LIMIT 1", (fid,)).fetchone()
    lastp = c.execute("SELECT MAX(ts) FROM positions WHERE flight_id=?", (fid,)).fetchone()[0]
    finished = now - lastp > OPEN_S
    c.execute("UPDATE flights SET type=?, callsign=COALESCE(NULLIF(?, ''), callsign), start_ts=?, end_ts=?, "
              "start_lat=?, start_lon=?, finished=? WHERE id=?",
              (typ, callsign, first[0], lastp, first[1], first[2], int(finished), fid))
    c.commit()
    if finished:
        tracker.close_flight(c, fid)
    return ex is None


def teile_db(c):
    """Gespeicherte Flüge nachträglich an unbemerkten Zwischenlandungen auftrennen."""
    for fid, reg, hx, typ, cs in c.execute("SELECT id,reg,hex,type,callsign FROM flights WHERE finished=1").fetchall():
        pts = c.execute("SELECT ts,lat,lon,CASE WHEN on_ground=1 THEN 'ground' ELSE alt_ft END FROM positions "
                        "WHERE flight_id=? AND lat IS NOT NULL ORDER BY ts", (fid,)).fetchall()
        cuts = [i for i in range(1, len(pts)) if zwischenstopp(pts[i - 1], pts[i])]
        teile = [pts[i:j] for i, j in zip([0] + cuts, cuts + [len(pts)])]
        if len(teile) < 2 or any(sum(p[3] != "ground" for p in t) < MIN_AIR for t in teile):
            continue
        ids = [fid]
        for t in teile[1:]:
            c.execute("INSERT INTO flights(reg,hex,type,callsign,start_ts,end_ts,start_lat,start_lon,finished) "
                      "VALUES(?,?,?,?,?,?,?,?,1)", (reg, hx, typ, cs, t[0][0], t[-1][0], t[0][1], t[0][2]))
            nid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            c.execute("UPDATE positions SET flight_id=? WHERE flight_id=? AND ts>=?", (nid, ids[-1], t[0][0]))
            ids.append(nid)
        c.execute("UPDATE flights SET end_ts=? WHERE id=?", (teile[0][-1][0], fid))
        c.commit()
        print(f"{reg}: Flug {fid} an {len(cuts)} Zwischenlandung(en) getrennt -> {ids}")
        for i in ids:
            tracker.close_flight(c, i)


def verarbeite(c, status, reg, hx, d, now, tag=""):
    """Einen readsb-Trace (API oder Archiv) prüfen, in Flüge zerlegen und speichern."""
    if not pruefe(status, reg, hx, d.get("r"), now):
        return 0
    segs = segments(d["trace"], d["timestamp"])
    neu = sum(store(c, reg, hx, d.get("t"), s, now) for s in segs)
    print(f"{reg} ({hx}){tag}: {len(segs)} Flüge im Flugweg, davon {neu} neu")
    return neu


def schreibe_status(status, rows):
    status = {r: status[r] for r, _ in rows if r in status}
    with open(STATUS, "w") as fh:
        json.dump(status, fh, ensure_ascii=False, indent=1, sort_keys=True)


def main(nur_suche=False):
    rows = read_list()
    if nur_suche and all(hx for _, hx in rows):
        print("Alle Hex-Codes bekannt, nichts zu suchen")
        return
    c = tracker.db()
    now = time.time()
    changed_list = False
    status = lade_status()
    for reg, hx in rows:
        if reg not in status or status[reg].get("hex") != hx:
            status[reg] = {"hex": hx, "status": "offen"}
    for row in rows:
        reg, hx = row
        if nur_suche and hx:
            continue
        if not hx:
            live = get(f"/v2/reg/{reg}") or {}
            ac = (live.get("ac") or [None])[0]
            if not ac:
                print(f"{reg}: Hex-Code unbekannt, Flugzeug sendet gerade nicht")
                continue
            hx = row[1] = ac["hex"].lower()
            changed_list = True
            status[reg] = {"hex": hx, "status": "bestätigt", "adsb": reg, "seit": round(now)}
            print(f"{reg}: Hex-Code {hx} gefunden")
        d = get(f"/1/trace/full/{hx}")
        if not d or not d.get("trace"):
            print(f"{reg} ({hx}): kein Flugweg in den letzten 24 Stunden")
            continue
        verarbeite(c, status, reg, hx, d, now)
    if changed_list:
        write_list(rows)
    schreibe_status(status, rows)
    if not nur_suche:
        teile_db(c)
    tracker.export_csv(c)


if __name__ == "__main__":
    # --suche: nur Flugzeuge ohne Hex-Code nachschlagen (und bei Fund gleich ihren Flugweg holen)
    sys.exit(main("--suche" in sys.argv))
