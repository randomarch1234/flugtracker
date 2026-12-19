#!/usr/bin/env python3
"""Exportiert die Flüge aus flights.db nach docs/flights.json für die Kartenseite."""
import json, math, os, sqlite3, time

BASE = os.path.dirname(os.path.abspath(__file__))
AIRPORTS = json.load(open(os.path.join(BASE, "airports.json")))


def km(la1, lo1, la2, lo2):
    la1, lo1, la2, lo2 = map(math.radians, (la1, lo1, la2, lo2))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def airport(lat, lon):
    if lat is None:
        return None
    best = min(AIRPORTS, key=lambda a: km(lat, lon, a[4], a[5]))
    d = km(lat, lon, best[4], best[5])
    if d > 20:
        return {"name": None, "near": f"{lat:.3f}, {lon:.3f}"}
    return {"icao": best[0], "iata": best[1], "name": best[2], "city": best[3]}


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
            "from": airport(pts[0][1], pts[0][2]), "to": airport(pts[-1][1], pts[-1][2]) if f[11] else None,
            "maxAlt": max((p[3] for p in pts if p[3] is not None), default=None),
            "distKm": round(dist, 1),
            "track": [[round(p[2], 4), round(p[1], 4), p[3], round(p[0])] for p in pts],
        })
    out = {"aircraft": regs, "updated": round(time.time()), "since": None, "flights": flights}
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
