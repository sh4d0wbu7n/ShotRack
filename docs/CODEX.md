# ShotRack mit Codex und CLI verwenden

Für den Zugriff aus Hyper-V gibt es eine [Projektverwaltung mit getrennten Importordnern](VM-PROJEKTE.md).

Die Automatisierung läuft aus dem Quellordner mit dessen Python-Umgebung. Die portable Desktop-Anwendung funktioniert eigenständig. Die nachfolgenden Befehle setzen im Host-Projektordner an. Für die virtuelle Maschine gibt es eine [eigene Testanleitung](HYPER-V.md).

## Ohne Benutzeroberfläche lesen

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$tool = (Resolve-Path .\shotrack_tool.py).Path
$project = (Resolve-Path .\.local\vm\demo).Path
& $python -B $tool --project $project diagnose
& $python -B $tool --project $project list-scenes
& $python -B $tool --project $project list-shots --scene 1
& $python -B $tool --project $project list-takes --scene 1 --shot 10
& $python -B $tool --project $project get-prompt --take-id 1
& $python -B $tool --project $project find-missing-media
```

Mit absoluten Pfaden funktionieren diese Aufrufe aus jedem berechtigten Arbeitsverzeichnis. Bei einem frischen Checkout erstellt `& $python -B -m shotrack.demo` einmalig die Beispieldaten nach Installation der MCP-Pakete. Jede Leseoperation nutzt eine SQLite-Verbindung mit `mode=ro` und `query_only`. Ergebnisse sind JSON auf stdout. Fehler ergeben einen Exitcode ungleich null und eine Meldung auf stderr.

## Gezielt schreiben

```powershell
& $python -B $tool --project $project --write create-shot --scene 1 --number 35 --description "Einfahrt"
& $python -B $tool --project $project --write import-take --scene 1 --shot 35 --inbox .\.local\vm\inbox --media sample.png
& $python -B $tool --project $project --write add-comment --take-id 1 --body "Geprüft"
& $python -B $tool --project $project --write export-approved --mode skip
```

Für `create-shots --scene 1 --file shots.json` eine UTF-8-Datei mit höchstens 500 Einträgen übergeben. Eine ungültige Zeile oder doppelte Nummer verwirft den gesamten Stapel.

```json
[{"description": "Totale", "number": 45}, {"description": "Nahaufnahme"}]
```

Szenen und Shots werden über sichtbare Nummern adressiert, Takes über ihre Datenbank-ID. Eine Szene muss existieren. Ohne explizite Nummer folgt der bisher höchste Shot plus 10, maximal 9999. Beschreibungen für die Automatisierung sind auf 160 Zeichen begrenzt. Medien werden aus der Inbox kopiert, ein Video kann mit `--workflow datei.png` ergänzt werden. Exporte unterstützen `skip` und `rename`.

## Lokaler MCP-Server über stdio

In Codex einen lokalen MCP-Server konfigurieren. Die folgenden Werte sind Platzhalter für absolute Pfade. Die benutzerweite Einstellung gilt projektübergreifend, die projektbezogene Einstellung nur für das jeweilige vertrauenswürdige Projekt. [OpenAI-Dokumentation](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.shotrack]
command = 'C:\ShotRack\.venv\Scripts\python.exe'
args = ['-B', 'C:\ShotRack\shotrack_tool.py', 'mcp', '--config', 'C:\ShotRack\.local\vm\projects.json']
tool_timeout_sec = 120
```

Für eigene Projekte eine separate private JSON-Datei unter `.local` verwenden. Relative Pfade beziehen sich auf den Ordner der JSON-Datei. Ausschließlich vertrauenswürdige, lokal gespeicherte ShotRack-Projekte und eine dedizierte Inbox freigeben. Ein Alias berechtigt zum Lesen der Metadaten einschließlich Prompts. Für getrennte Benutzergruppen separate Konfigurationen und Prozesse verwenden.

```json
{
  "projects": {
    "schnitt": {"root": "D:/ShotRack/Film-A", "write": false},
    "test": {"root": "D:/ShotRack/Test", "write": true, "inbox": "D:/ShotRack/Inbox"}
  }
}
```

Der Server startet lesend. Für Schreibzugriffe müssen sowohl `--allow-write` im Startbefehl als auch `"write": true` beim Zielprojekt gesetzt sein. Für Import ist zusätzlich eine Inbox nötig. Es gibt keine Werkzeuge zum Löschen, für freie SQL-Anweisungen oder für beliebige Hostpfade. CLI-Prozesse greifen mit ihren eigenen Dateirechten zu. Die Projektliste beschränkt nur MCP-Zugriffe.

## Betrieb und Fehlerfälle

- SQLite und Medien auf dem Host belassen. Keine Datenbank über SMB gemeinsam bearbeiten. [SQLite zum Netzwerkbetrieb](https://www.sqlite.org/useovernet.html)
- Vor der ersten Nutzung eine Sicherung des Projekts erstellen. Alte Versionen während der Bearbeitung schließen. Die neue Oberfläche prüft externe Änderungen regelmäßig. Für Dateioperationen wird eine Schreibsperre gehalten. Große Kopien können andere Schreibvorgänge verzögern.
- Bei Verbindungsabbruch vor dem Wiederholen nachsehen, ob der Shot, Kommentar oder Take bereits existiert. Eine automatisch nummerierte Anlage kann bei Wiederholung einen weiteren Shot erzeugen.
- Bei normalen Fehlern werden Dateibewegungen zurückgenommen. Ein Stromausfall oder ein Prozessabbruch kann ein Verzeichnis unter `.shotrack-work` zurücklassen. Bei einem entsprechenden Diagnoseergebnis erst laufende Kopiervorgänge ausschließen. Alle Schreibzugriffe beenden und den vollständigen Projektordner einschließlich `.shotrack-work` sichern. Die relativen Quell- und Zielpfade in `operations.jsonl` mit den Datenbankpfaden und den tatsächlich vorhandenen Dateien abgleichen. Keine pauschale Bereinigung. Es gibt keine automatische Wiederherstellung nach Stromausfall.
