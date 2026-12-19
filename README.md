# Flugtracker

Verfolgt Flugzeuge per Kennzeichen über die freie ADS-B-API von [adsb.lol](https://adsb.lol)
und dokumentiert jeden Flug: Start, Landung, Dauer, Strecke, maximale Höhe und Flugweg.

## Flugzeuge
Ein Kennzeichen pro Zeile in `flugzeuge.txt`.

## Wie es läuft
GitHub Actions startet `tracker.py` etwa alle 5 Minuten (`.github/workflows/tracker.yml`).
Jeder Lauf fragt gut 4 Minuten lang alle 30 Sekunden ab und speichert die Daten im Repository.
GitHub startet geplante Läufe oft verspätet; längere Pausen können einen Flug in zwei Teile zerlegen.

## Daten
- `flights.csv`: ein Flug pro Zeile
- `flights.db`: SQLite mit allen Positionen
- `tracks/`: Flugwege als GeoJSON
- `docs/`: Kartenseite (`index.html`, `flights.json`, `countries.json`), veröffentlicht über GitHub Pages:
  https://randomarch1234.github.io/flugtracker/

## Lokal ausführen
    python3 tracker.py                 # Dauerbetrieb
    DAUER=300 python3 tracker.py       # 5 Minuten, dann Ende
    python3 export_karte.py            # Kartendaten aktualisieren

Positionsdaten: adsb.lol (ODbL). Flughäfen: OurAirports. Ländergrenzen: Natural Earth über world-atlas.
