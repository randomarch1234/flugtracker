#!/usr/bin/env python3
"""Exportiert die Flüge aus flights.db nach docs/flights.json für die Kartenseite."""
import json, math, os, sqlite3, time

BASE = os.path.dirname(os.path.abspath(__file__))
AIRPORTS = json.load(open(os.path.join(BASE, "airports.json")))
STAEDTE = json.load(open(os.path.join(BASE, "staedte.json")))  # [Name, Land, lat, lon, Einwohner], ab 20.000
RICHTUNG = ["nördlich", "nordöstlich", "östlich", "südöstlich", "südlich", "südwestlich", "westlich", "nordwestlich"]


def km(la1, lo1, la2, lo2):
    la1, lo1, la2, lo2 = map(math.radians, (la1, lo1, la2, lo2))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def naechste_stadt(lat, lon):
    """Nächste Stadt ab 20.000 Einwohnern, mit Entfernung und Himmelsrichtung von der Stadt aus."""
    st = min(STAEDTE, key=lambda x: km(lat, lon, x[2], x[3]))
    d = km(lat, lon, st[2], st[3])
    if d > 150:
        return {}
    y = math.sin(math.radians(lon - st[3])) * math.cos(math.radians(lat))
    x = (math.cos(math.radians(st[2])) * math.sin(math.radians(lat))
         - math.sin(math.radians(st[2])) * math.cos(math.radians(lat)) * math.cos(math.radians(lon - st[3])))
    peil = (math.degrees(math.atan2(y, x)) + 360) % 360
    return {"town": st[0], "country": st[1], "townKm": round(d), "dir": RICHTUNG[round(peil / 45) % 8] if d >= 3 else ""}


def airport(lat, lon, alt=None):
    """Flugplatz zu einem Start- oder Endpunkt. AIRPORTS: [ICAO, IATA, Name, Ort, lat, lon, Höhe ft, groß].
    Am Boden, oder tiefer als 500 ft über einem Platz im Umkreis von 1 km, zählt der nächste, auch ein kleiner.
    Sonst (Steig- oder Sinkflug, Anflug über Nachbarplätze) hat ein mittlerer oder großer Flughafen
    im Umkreis von 10 km Vorrang."""
    if lat is None:
        return None
    near = sorted((km(lat, lon, a[4], a[5]), a) for a in AIRPORTS
                  if abs(a[4] - lat) < 0.2 and abs(a[5] - lon) < 0.4)
    near = [x for x in near if x[0] <= 15]
    pick = None
    if near:
        d0, a0 = near[0]
        if alt is None or (d0 < 1 and alt - a0[6] < 500):   # am Boden oder tief direkt über dem Platz
            pick = a0
        else:                                   # noch in der Luft: größere Flughäfen zuerst
            # Im Endanflug (unter 2.500 ft über dem Platz) reißt der Empfang oft 10-15 km vor der Bahn ab.
            big = [x for x in near if x[1][7] and (x[0] <= 10 or (x[0] <= 15 and alt - x[1][6] < 2500))]
            pick = big[0][1] if big else (near[0][1] if near[0][0] <= 8 else None)
    if not pick:
        out = {"name": None, "near": f"{lat:.3f}, {lon:.3f}"}
        out.update(naechste_stadt(lat, lon))
        return out
    return {"icao": pick[0], "iata": pick[1], "name": pick[2], "city": pick[3]}


def ort(p):
    """Start-/Endpunkt benennen. Liegt er hoch in der Luft, ist der Empfang abgerissen:
    dann kein Flughafen, sondern die nächste Stadt mit dem Hinweis 'lost'."""
    ts, lat, lon, alt = p[0], p[1], p[2], p[3]
    nah = airport(lat, lon, alt)
    if alt is not None and (alt > 10000 or (alt > 3000 and not nah.get("name"))):
        out = {"name": None, "lost": True, "alt": alt, "near": f"{lat:.3f}, {lon:.3f}"}
        out.update(naechste_stadt(lat, lon))
        return out
    return nah


def ergaenzen(flights):
    """Riss der Empfang ab, verrät oft der Nachbarflug den Flugplatz: Startet die Maschine
    danach in X, ist sie vermutlich in X gelandet (und umgekehrt für den Start)."""
    by = {}
    for f in sorted(flights, key=lambda f: f["start"]):
        by.setdefault(f["reg"], []).append(f)
    def nah(a, b):   # Endpunkt ohne Flughafen, aber nicht weit vom nächsten Start (bzw. letzten Ziel)
        p, q = a["track"][-1], b["track"][0]
        return km(p[1], p[0], q[1], q[0]) <= 30
    for fl in by.values():
        for a, b in zip(fl, fl[1:]):
            if a["to"] and not a["to"].get("icao") and not a["to"].get("lost") and b["from"].get("icao") and nah(a, b):
                a["to"] = {**b["from"], "inferred": True, "lostNear": a["to"]["near"]}
            if a["to"] and a["to"].get("icao") and not a["to"].get("inferred") and not b["from"].get("icao") \
                    and not b["from"].get("lost") and nah(a, b):
                b["from"] = {**a["to"], "inferred": True, "lostNear": b["from"]["near"]}
            if a["to"] and a["to"].get("lost") and b["from"].get("icao"):
                a["to"] = {**b["from"], "inferred": True, "lostAlt": a["to"]["alt"], "lostNear": a["to"]["near"]}
            if b["from"].get("lost") and a["to"] and a["to"].get("icao") and not a["to"].get("inferred"):
                b["from"] = {**a["to"], "inferred": True, "lostAlt": b["from"]["alt"], "lostNear": b["from"]["near"]}


def main(regs):
    c = sqlite3.connect(os.path.join(BASE, "flights.db"))
    flights = []
    for f in c.execute("SELECT id,reg,hex,type,callsign,start_ts,end_ts,start_lat,start_lon,max_alt_ft,dist_km,"
                       "finished FROM flights ORDER BY start_ts DESC"):
        pts = c.execute("SELECT ts,lat,lon,alt_ft,gs_kt FROM positions WHERE flight_id=? AND lat IS NOT NULL "
                        "ORDER BY ts", (f[0],)).fetchall()
        if not pts:
            continue
        dist = sum(km(pts[i][1], pts[i][2], pts[i + 1][1], pts[i + 1][2]) for i in range(len(pts) - 1))
        flights.append({
            "id": f[0], "reg": f[1], "hex": f[2], "type": f[3], "callsign": f[4],
            "start": f[5], "end": f[6], "finished": bool(f[11]),
            "from": ort(pts[0]), "to": ort(pts[-1]) if f[11] else None,
            "maxAlt": max((p[3] for p in pts if p[3] is not None), default=None),
            "distKm": round(dist, 1),
            "track": [[round(p[2], 4), round(p[1], 4), p[3], round(p[0])] for p in pts],
        })
    ergaenzen(flights)
    out = {"aircraft": regs, "updated": round(time.time()), "since": None, "flights": flights}
    try:
        out["checks"] = json.load(open(os.path.join(BASE, "hex_status.json")))
    except (OSError, ValueError):
        out["checks"] = {}
    row = c.execute("SELECT value FROM meta WHERE key='since'").fetchone() if c.execute(
        "SELECT name FROM sqlite_master WHERE name='meta'").fetchone() else None
    out["since"] = float(row[0]) if row else None
    os.makedirs(os.path.join(BASE, "docs"), exist_ok=True)
    ziel = os.path.join(BASE, "docs", "flights.json")
    try:
        alt = json.load(open(ziel))
        if {k: v for k, v in alt.items() if k != "updated"} == {k: v for k, v in out.items() if k != "updated"}:
            print("Keine neuen Daten")
            return
    except (OSError, ValueError):
        pass
    with open(ziel, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(flights)} Flüge exportiert")


if __name__ == "__main__":
    import sys
    regs = sys.argv[1:]
    liste = os.path.join(BASE, "flugzeuge.txt")
    if not regs and os.path.exists(liste):
        regs = [l.split("#")[0].split()[0] for l in open(liste) if l.split("#")[0].strip()]
    main([r.upper() for r in regs if r] or ["D-BETI"])
