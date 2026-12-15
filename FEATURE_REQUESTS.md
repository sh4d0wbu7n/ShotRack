# Feature-Wünsche

## Shots durch Codex ohne Computer-Use anlegen

- Erfasst: 2026-10-08
- Status: Vorgemerkt; Umsetzung noch nicht beauftragt.
- GitHub: [Issue #6](https://github.com/sh4d0wbu7n/ShotRack/issues/6)

### Wunsch

Codex soll auf Anweisung Shots in einem ShotRack-Projekt anlegen können,
ohne die Desktop-Oberfläche über Computer-Use zu bedienen. Projekt,
Zielszene, Shotbeschreibung und bei Bedarf eine gewünschte Shotnummer
sollen ausdrücklich übergeben werden können.

### Vorhandene Grundlage

ShotRack 0.0.8 speichert Projekte in einer SQLite-Datei (`project.db`).
`shotrack/db.py` enthält bereits `Database.create_shot(scene_id)`,
`Database.update_shot(...)` und `Database.create_scene()`. Der Add-Shot-Button
verwendet dieselbe Funktion zum Anlegen. Das Datenbankmodul lässt sich mit
Python ohne Qt-Oberfläche importieren.

Damit ist eine Ausführung über Python bereits grundsätzlich möglich.
Eine dafür vorgesehene CLI-, HTTP- oder MCP-Schnittstelle existiert bisher
nicht. Die laufende Oberfläche aktualisiert den Szenen-/Shotbaum bei
externen Datenbankänderungen nicht automatisch.

### Mögliche Umsetzung

Eine kleine CLI-Schnittstelle könnte die vorhandene Datenbanklogik nutzen.
Optional könnte später ein lokales MCP-Tool dieselben Aktionen für Codex
bereitstellen. Die konkrete Schnittstelle ist noch offen.

### Anforderungen für eine spätere Umsetzung

- Projektpfad und Zielszene eindeutig auswählen und vor dem Schreiben prüfen.
- Shots mit Beschreibung und automatischer oder gewünschter Nummer anlegen;
  die bestehenden Nummerierungsregeln und eindeutigen Nummern je Szene beachten.
- Bei fehlender Zielszene einen verständlichen Fehler melden; eine neue Szene
  nur auf ausdrückliche Anweisung anlegen.
- Das Ergebnis mit angelegter Shot-ID, Szene und Shotnummer zurückgeben.
- Fehler und doppelte Nummern ohne unbeabsichtigte Teiländerungen behandeln.
- Den Umgang mit einer laufenden ShotRack-Instanz festlegen: zunächst ein
  geschlossenes Projekt voraussetzen oder eine Aktualisierung und koordinierte
  Schreibzugriffe ergänzen.

Die bisherige Prüfung war ausschließlich lesend. Es wurden keine Shots
angelegt und keine Integration implementiert.
