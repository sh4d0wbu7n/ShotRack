# Eigene ShotRack-Projekte in Codex für Hyper-V

Der Host stellt einzelne Projekte über HTTPS bereit. Codex sieht die Aliasnamen, Berechtigungen und jeweils erlaubten Inhalte. Die VM braucht keinen Zugriff auf das NAS. Als Übergabeordner dient eine bestehende Windows-Freigabe, die in der VM als `S:\` verfügbar ist.

## Vorbereitung am Host

1. Im Quellordner die lokale `.venv` mit MCP verwenden. Bei einer Erstinstallation `.\setup_shotrack.ps1 -WithMcp` ausführen und die [Verbindung mit der VM testen](HYPER-V.md). Der Manager verwendet die vorhandenen Zertifikate und den Token aus `.local\vm`. Nur eine vertrauenswürdige VM mit vertraulich verwahrtem Token zulassen. Jeder berechtigte Client in dieser VM hat dieselbe Projektliste.
2. Einen noch laufenden Demoserver mit Strg+C beenden. Beide Server nutzen `192.168.250.1:8765`.
3. Ein bestehendes Projekt benötigt eine gültige `project.db`. Ein neues Projekt zuerst über `START_SHOTRACK.cmd` und **New Project** in einem eigenen Ordner anlegen. Szene und Zielshot vorbereiten. Nach einem Backup sehr alte Projekte, für die eine Aktualisierung nötig ist, einmal mit der aktuellen Desktop-Anwendung öffnen.
4. **NAS** – Für wichtige Projekte ist eine lokale Arbeitskopie mit gesicherter Rückübertragung bei geschlossenem Projekt die zuverlässigere Wahl. Beim direkten Zugriff auf eine SQLite-Datei über SMB können Fehler bei Dateisperren oder der Synchronisierung Daten beschädigen. Vor dem ersten Schreibzugriff den vollständigen Projektordner sichern, mit einer Kopie testen und während der VM-Arbeit andere Zugriffe auf das Projekt beenden. [Hinweise von SQLite zum Netzwerkbetrieb](https://www.sqlite.org/useovernet.html)

## Projektliste verwalten

`START_SHOTRACK_SERVER.cmd` im Quellordner als der Windows-Benutzer starten, der das NAS-Laufwerk verbunden hat. Der Manager startet zunächst offline. Die portable Ausgabe v0.2.0 enthält den Manager und die Anpassung für [SQLite-Pfade](https://sqlite.org/uri.html) auf Netzlaufwerken noch nicht.

1. Im Feld **VM-IP** die Gastadresse aus `ipconfig` prüfen. Unter **Hostordner für S:** den lokalen Ordner auswählen, den die vorhandene Freigabe auf das Stammlaufwerk `S:\` der VM abbildet. Beispiel für den Host ist `D:\VM-Austausch`. Import und Originalabruf benötigen diesen Ordner. Vorschaubilder kommen über die bestehende HTTPS-Verbindung. Projekt-, Schlüssel- und Konfigurationsdateien außerhalb der Freigabe aufbewahren.
2. **Projekt hinzufügen** anklicken, z. B. `Z:\Produktion\Film_A\ShotRack\project.db` auswählen und einen eindeutigen Alias wie `film_a` vergeben. Die Prüfung öffnet das Projekt lesend. Windows kann den aufgelösten NAS-Pfad anstelle des Laufwerksbuchstabens anzeigen. Für jedes weitere Projekt wiederholen.
3. Pro Zeile die gewünschten Rechte einstellen. Mit **Server starten** die Auswahl aktivieren. Vor jedem Start mit Originalabruf, Bearbeitung oder Import erfolgt eine Rückfrage. Erreichbarkeit und Projektschema werden bei jedem Start für alle aktiven Einträge geprüft. Ist eines offline, **Aktiv** in der Zeile abwählen und erneut starten.

| Schalter | Was Codex über MCP tun kann |
| --- | --- |
| Aktiv | Die gewählten Rechte gemeinsam ein- und ausschalten. Ausgeschaltete Einträge und Einträge ohne Rechte sind in der VM unsichtbar. |
| Metadaten | Szenen, Shots, Takes und Prompts lesen, Medien und Datenbank prüfen. Einziges voreingestelltes Recht für neue Einträge. |
| Vorschau | Thumbnails und verkleinerte Videobilder direkt als JPEG empfangen. |
| Originale | Kopien der Originaldateien, Workflow-PNGs und Videobilder in voller Auflösung über die Outbox erhalten. |
| Bearbeiten | Shots und Kommentare anlegen und freigegebene Takes im Projekt exportieren. |
| Import | Dateien aus dem Eingangsordner als neue Takes hinzufügen. |

Die fünf Rechte sind unabhängig. Für eine Bildbewertung reichen meist **Metadaten** und **Vorschau**. Für Importe kann **Bearbeiten** ausgeschaltet bleiben. Ohne Metadaten müssen die passenden Take-IDs beziehungsweise Szenen- und Shotnummern schon bekannt sein. Alte Einträge behalten ihre bisherige Berechtigung. Neue Abrufrechte bleiben ausgeschaltet.

Zum Ändern der Liste **Server stoppen**, Einträge bearbeiten und erneut starten. **Aus Liste entfernen** löscht nur den Eintrag. Der Projektordner und frühere Importdateien bleiben erhalten. Bereits bereitgestellte Outbox-Kopien behalten ihre Ablaufzeit. Die Liste liegt privat in `.local\shares.json`. Der Manager ändert die Demoliste, Windows-Freigaben und Firewallregeln nicht. Schließen des Fensters beendet den laufenden Server.

## Erst lesen, dann einmal importieren

Im verbundenen Codex Desktop in der VM zunächst nur mit **Aktiv** und **Metadaten** prüfen. Die bestehende Verbindung über `vm_client.py --stdio` kann weiterverwendet werden. Der manuelle Aufruf ohne `--stdio` erwartet weiterhin das Projekt `demo`.

> Rufe in ShotRack list_projects auf. Zeige mir alle sichtbaren Aliasse und Rechte. Liste für film_a die Szenen und Shots der Szene 1 auf und führe diagnose aus. Ändere nichts.

Erst nach Prüfung der Ergebnisse den Server stoppen, beim Testprojekt **Import** zusätzlich wählen und neu starten. Fehlen neue Werkzeuge in Codex, die MCP-Verbindung neu herstellen oder Codex in der VM neu starten.

| Ort | Beispiel |
| --- | --- |
| Host | `D:\VM-Austausch\ShotRack-Inbox\film_a\bild_001.png` |
| VM | `S:\ShotRack-Inbox\film_a\bild_001.png` |
| MCP-Argument | `media="bild_001.png"` |

Der Host legt beim bestätigten Importstart den Unterordner für den Alias an. `list_projects` liefert den VM-Pfad als `guest_inbox`. Codex braucht in der VM Dateizugriff auf Quelle und Ziel. Bei Bedarf die Datei per Explorer oder PowerShell in den angezeigten Unterordner kopieren. Der MCP-Aufruf selbst überträgt keine Dateibytes aus der VM. Die folgenden Beispielwerte passend ersetzen. Szene und Shot sind Nummern, keine Datenbank-IDs.

> Prüfe mit list_projects, dass film_a Importe erlaubt. Prüfe Szene 1, Shot 25 und die vorhandenen Takes. Kopiere C:\Render\bild_001.png aus der VM vollständig in den gemeldeten guest_inbox-Ordner. Überschreibe nichts. Falls die Datei oder ein Take mit diesem Originalnamen schon existiert, halte an. Rufe import_take genau einmal mit project="film_a", scene=1, shot=25 und media="bild_001.png" auf. Prüfe danach list_takes und diagnose. Bei einem Verbindungsfehler nur nachsehen, ob der Take schon existiert.

Für Video mit Workflow-PNG beide Dateien vollständig bereitstellen und gemeinsam mit `media="clip.mp4"` und `workflow="clip.png"` importieren. Die Quelldateien bleiben erhalten. **Ein zweiter erfolgreicher Import erzeugt einen weiteren Take.** Der Duplikatschutz für Shotnummern gilt für die Shotanlage. Ein automatisches Beobachten des Ordners findet nicht statt.

Die Unterordner trennen die Importquellen auf MCP-Ebene. Die Windows-Rechte für die gesamte Freigabe bleiben unverändert. Bei einem Aliaswechsel die vorhandenen Dateien prüfen. Wenn eine Diagnose offene Dateivorgänge meldet, vor weiteren Schreibzugriffen die [Wiederherstellungshinweise](CODEX.md) beachten. Bei aktiven Dateivorgängen oder WAL-Modus verweigert die Verwaltung einen Start mit Schreibrechten für das betroffene Projekt.

## Bilder, Videos und Audiodateien in der VM abrufen

Die Werkzeuge erwarten den Alias und die Datenbank-ID eines aktiven Takes aus `list_takes`. Die Nummer des Takes innerhalb des Shots kann von dieser ID abweichen. Ein Zugriff auf den Papierkorb oder die Auswahl beliebiger Hostpfade ist ausgeschlossen.

| MCP-Werkzeug | Recht | Ergebnis |
| --- | --- | --- |
| `get_thumbnail` | Vorschau | Das gespeicherte Vorschaubild als JPEG, maximal 320 × 180 Pixel |
| `get_media` | Originale | Eine Kopie des Bildes, Videos oder der Audiodatei |
| `get_workflow` | Originale | Eine Kopie der zugehörigen Workflow-PNG, sofern vorhanden |
| `get_video_frames` | Vorschau | Ein bis sechs Videobilder direkt als JPEG, maximal 640 × 360 Pixel |
| `get_video_frames` mit `full_resolution=true` | Originale | Videobilder als PNG in Originalauflösung in der Outbox |

Für Videobilder benötigt der Host FFmpeg. Mit `positions=["first", 1.5, "last"]` erhält Codex das erste Bild, ein Bild bei 1,5 Sekunden und das letzte Bild in dieser Reihenfolge. Ohne Angabe kommen das erste und das letzte Bild. Den Zeitstempel passend zur Länge des Clips wählen.

> Liste in film_a die Takes von Szene 1, Shot 25. Rufe für jedes Bild get_thumbnail auf. Zeige mir bei jedem Video mit get_video_frames das erste und das letzte Bild. Vergleiche die Bildkomposition. Ändere das Projekt nicht.

> Hole für den gewählten Video-Take den letzten Frame mit get_video_frames, positions=["last"] und full_resolution=true. Kopiere die PNG vom zurückgegebenen guest_path in mein VM-Arbeitsverzeichnis und prüfe die SHA-256-Prüfsumme.

### Outbox und automatische Bereinigung

Jeder Abruf einer Datei erzeugt einen eindeutigen Namen unter `S:\ShotRack-Outbox\film_a\`. Die Antwort enthält `guest_path`, `bytes`, `sha256` und die UTC-Ablaufzeit `expires_at`. Der Abruf verändert weder die Quelldatei noch den Exportstatus. Eine dauerhafte Arbeitskopie vor Ablauf in ein eigenes Verzeichnis der VM kopieren. Die Windows-Rechte der Freigabe gelten für alle dort abgelegten Kopien, auch nach Entzug eines MCP-Rechts.

- Die Vorgabe ist **24 Stunden**. Zur Wahl stehen auch 1 Minute für Tests, 1 Stunde und 7 Tage. Eine Änderung gilt für neue Kopien.
- Die Verwaltung prüft beim Öffnen und danach jede Minute, auch bei gestopptem Server. Bei geschlossenem Fenster erfolgt die nächste Bereinigung beim erneuten Öffnen. Es wird kein Windows-Dienst installiert.
- Die private Datei `.local\outbox.db` enthält die Zuordnung der eigenen Kopien. Sie muss außerhalb der Freigabe erhalten bleiben. Die Bereinigung prüft Dateikennung, Größe und Änderungszeit. Fremde, ersetzte oder erkennbar geänderte Dateien bleiben stehen. Gesperrte Kopien werden erneut geprüft. Es gibt keine automatische Bereinigung der Inbox oder der Projektmedien.

## Gemeinsamer Test mit einer Projektkopie

1. **Host** – In der Projektverwaltung nur **Aktiv**, **Metadaten** und **Vorschau** für eine Testkopie wählen. Server starten.
2. **VM** – In Codex `list_projects`, `list_takes`, `get_thumbnail` und für ein Video `get_video_frames` anfordern. Bei diesem Projekt müssen Originalabruf, Bearbeiten und Import gesperrt sein. Werkzeuge können ganz fehlen, wenn sie für kein Projekt freigegeben sind.
3. **Host** – Stoppen, **Originale** einschalten, **1 Minute (Test)** wählen, neu starten. Die Verwaltung offen lassen.
4. **VM** – Ein Bild und ein Video mit `get_media`, eine vorhandene Workflow-PNG mit `get_workflow` und den letzten Frame in voller Auflösung abrufen. Gastpfade und Prüfsummen kontrollieren. Nach spätestens etwa zwei Minuten sollten die ungesperrten Testkopien verschwunden sein. Die Originale in ShotRack bleiben erhalten.
5. **Host** – Stoppen, **24 Stunden** wiederherstellen, **Import** aktivieren und **Bearbeiten** ausgeschaltet lassen. Neu starten. **VM** – Den Importtest oben durchführen. Das Anlegen von Shots muss weiterhin gesperrt sein.
6. **Host** – Falls gewünscht auf der Testkopie **Bearbeiten** separat erlauben und **Import** abwählen. **VM** – Die Rechte in `list_projects` prüfen, einen Testshot anlegen, eine doppelte Shotnummer prüfen und mit `diagnose` abschließen. Anschließend die gewünschten Dauerrechte auf dem Host einstellen.
