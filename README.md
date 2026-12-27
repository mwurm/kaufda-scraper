# kaufda-scraper

Der Scraper sucht die in `kaufda.yaml` konfigurierten Produkte bei den dort ausgewählten Händlern rund um Holzkirchen. Er erstellt `docs/index.html` für die laufende Woche und `docs/index-nextweek.html` für die Folgewoche. In beiden Übersichten zählen alle Angebote, die an mindestens einem Tag der jeweiligen Woche gelten. Soweit ein Grundpreis vorliegt oder sich aus der Packungsmenge berechnen lässt, zeigt die Übersicht diesen Preis pro Einheit an.

## Ausführen

Im Projektverzeichnis mit Python ab Version 3.10 ausführen.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python kaufda.py
```

Der Abruf nutzt die kaufDA-Suche und bei fehlenden Treffern die regionalen Angebotsseiten. Für ALDI SÜD liest der Scraper zusätzlich die regionalen Prospekte aus. Einzelne Angebote, insbesondere für die Folgewoche, erscheinen erst, wenn kaufDA die Daten veröffentlicht hat. Antworten werden sechs Stunden zwischengespeichert. Falls der Abruf insgesamt fehlschlägt oder beide Wochen leer wären, bleiben die vorhandenen Übersichten erhalten.

Die lokalen Tests lassen sich mit `python -m unittest kaufda_test` ausführen.
