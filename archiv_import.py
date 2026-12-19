#!/usr/bin/env python3
"""Importiert Flüge aus dem Tagesarchiv von adsb.lol (github.com/adsblol/globe_history_2026).

Aufruf: python3 archiv_import.py ORDNER [ORDNER ...]
Jeder ORDNER enthält die für einen Tag ausgepackten Dateien traces/XX/trace_full_<hex>.json
(der Workflow nachholen.yml lädt das Archiv und packt nur diese Dateien aus).
Flüge, die schon in flights.db stehen, werden zusammengeführt, nicht verdoppelt.
"""
import glob, gzip, json, os, sys, time

import tracker
import trace_import as ti


def lade(pfad):
    raw = open(pfad, "rb").read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def main(ordner):
    rows = [r for r in ti.read_list() if r[1]]
    c = tracker.db()
    status = ti.lade_status()
    now = time.time()
    for o in ordner:
        tag = os.path.basename(os.path.normpath(o))
        for reg, hx in rows:
            treffer = glob.glob(os.path.join(o, "**", f"trace_full_{hx}.json"), recursive=True)
            if not treffer:
                print(f"{reg} ({hx}) {tag}: kein Flugweg im Archiv")
                continue
            d = lade(treffer[0])
            if d.get("trace"):
                ti.verarbeite(c, status, reg, hx, d, now, f" {tag}")
    ti.schreibe_status(status, ti.read_list())
    tracker.export_csv(c)


if __name__ == "__main__":
    main(sys.argv[1:])
