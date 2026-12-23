# Flugtracker

Verfolgt Flugzeuge per Kennzeichen über die freie ADS-B-API von [adsb.lol](https://adsb.lol)
und dokumentiert jeden Flug: Start, Landung, Dauer, Strecke, maximale Höhe und Flugweg.

## Flugzeuge
Ein Flugzeug pro Zeile in `flugzeuge.txt`: Kennzeichen und, falls bekannt, ICAO-Hex-Code.
Fehlt der Hex-Code, sucht der Workflow `hex-suche.yml` alle 30 Minuten, ob das Flugzeug gerade sendet,
und trägt den Code bei einem Fund ein. Sind alle Codes bekannt, fragt er nichts ab.

## Wie es läuft
GitHub Actions startet `trace_import.py` alle 3 Stunden (`.github/workflows/tracker.yml`).
Es holt bei adsb.lol den kompletten Flugweg der letzten 24 Stunden je Flugzeug (`/1/trace/full/{hex}`),
zerlegt ihn in Flüge und führt ihn mit früheren Läufen zusammen. Das sind nur wenige Abfragen am Tag
(ohne Schlüssel erlaubt adsb.lol 500 pro Tag), und Flüge gehen auch bei verspäteten Läufen nicht verloren.

## Auswertung
- **Flugplätze:** alle Plätze mit ICAO-Code (airportsdata, OurAirports), auch kleine. Am Boden oder direkt
  über einem Platz zählt der nächste; weiter weg in der Luft hat ein größerer Flughafen im Umkreis von 10 km Vorrang
  (im tiefen Endanflug 15 km).
- **Zwischenlandungen:** Fehlt das Signal mindestens 5 Minuten, und liegen der Punkt davor und danach unter
  4.000 ft und höchstens 8 km auseinander, war die Maschine kurz am Boden: Das ergibt zwei Flüge.
- **Abgerissener Empfang:** Endet ein Flug hoch in der Luft, wird der Landeplatz aus dem nächsten Start
  erschlossen (und umgekehrt; ebenso bei einem Endpunkt ohne Flugplatz, wenn der Nachbarflug höchstens
  30 km entfernt beginnt) und auf der Karte mit „?“ bzw. „vermutlich“ markiert.
- **Hex-Prüfung:** `hex_status.json` hält fest, ob adsb.lol den Code unter demselben Kennzeichen führt.
  Weicht er ab, werden die Flüge nicht übernommen und der Workflow öffnet ein GitHub-Issue.

## Vergangene Flüge nachholen
Der Workflow **Archiv nachholen** (Actions > Archiv nachholen > Run workflow) lädt für einen Zeitraum
die Tagesarchive von adsb.lol (rund 3,5 GB je Tag, github.com/adsblol/globe_history_2026), packt nur die
Flugwege der Flugzeuge aus `flugzeuge.txt` aus und importiert sie mit `archiv_import.py`.

## Daten
- `flights.csv`: ein Flug pro Zeile
- `flights.db`: SQLite mit allen Positionen
- `tracks/`: Flugwege als GeoJSON
- `docs/`: Kartenseite (`index.html`, `flights.json`, `countries.json`), veröffentlicht über GitHub Pages:
  https://randomarch1234.github.io/flugtracker/

## Lokal ausführen
    python3 trace_import.py            # Flugwege der letzten 24 Stunden holen
    python3 tracker.py                 # alternativ: Live-Abfrage alle 30 Sekunden
    DAUER=300 python3 tracker.py       # 5 Minuten, dann Ende
    python3 export_karte.py            # Kartendaten aktualisieren

Positionsdaten: adsb.lol (ODbL). Flughäfen: OurAirports. Städte: GeoNames (CC BY 4.0) über all-the-cities. Ländergrenzen: Natural Earth über world-atlas.
