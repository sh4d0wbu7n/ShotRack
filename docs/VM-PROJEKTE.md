# Eigene ShotRack-Projekte in Codex für Hyper-V

Der Host stellt einzelne Projekte über HTTPS bereit. Codex sieht die Aliasnamen, Berechtigungen und freigegebenen Metadaten einschließlich Prompts. Die VM braucht keinen Zugriff auf das NAS. Als Übergabeordner dient eine bestehende Windows-Freigabe, die in der VM als `S:\` verfügbar ist.

## Vorbereitung am Host

1. Im Quellordner die lokale `.venv` mit MCP verwenden. Bei einer Erstinstallation `.\setup_shotrack.ps1 -WithMcp` ausführen und die [Verbindung mit der VM testen](HYPER-V.md). Der Manager verwendet die vorhandenen Zertifikate und den Token aus `.local\vm`. Nur eine vertrauenswürdige VM mit vertraulich verwahrtem Token zulassen. Jeder berechtigte Client in dieser VM hat dieselbe Projektliste.
2. Einen noch laufenden Demoserver mit Strg+C beenden. Beide Server nutzen `192.168.250.1:8765`.
3. Ein bestehendes Projekt benötigt eine gültige `project.db`. Ein neues Projekt zuerst über `START_SHOTRACK.cmd` und **New Project** in einem eigenen Ordner anlegen. Szene und Zielshot vorbereiten. Nach einem Backup sehr alte Projekte, für die eine Aktualisierung nötig ist, einmal mit der aktuellen Desktop-Anwendung öffnen.
4. **NAS** – Für wichtige Projekte ist eine lokale Arbeitskopie mit gesicherter Rückübertragung bei geschlossenem Projekt die zuverlässigere Wahl. Beim direkten Zugriff auf eine SQLite-Datei über SMB können Fehler bei Dateisperren oder der Synchronisierung Daten beschädigen. Vor dem ersten Schreibzugriff den vollständigen Projektordner sichern, mit einer Kopie testen und während der VM-Arbeit andere Zugriffe auf das Projekt beenden. [Hinweise von SQLite zum Netzwerkbetrieb](https://www.sqlite.org/useovernet.html)

## Projektliste verwalten

`START_SHOTRACK_SERVER.cmd` im Quellordner als der Windows-Benutzer starten, der das NAS-Laufwerk verbunden hat. Der Manager startet zunächst offline. Die portable Ausgabe v0.2.0 enthält den Manager und die Anpassung für [SQLite-Pfade](https://sqlite.org/uri.html) auf Netzlaufwerken noch nicht.

1. Im Feld **VM-IP** die Gastadresse aus `ipconfig` prüfen. Unter **Hostordner für S:** den lokalen Ordner auswählen, den die vorhandene Freigabe auf das Stammlaufwerk `S:\` der VM abbildet. Beispiel für den Host ist `D:\VM-Austausch`. Nur der Import braucht diesen Ordner. Projekt-, Schlüssel- und Konfigurationsdateien außerhalb der Freigabe aufbewahren.
2. **Projekt hinzufügen** anklicken, z. B. `Z:\Produktion\Film_A\ShotRack\project.db` auswählen und einen eindeutigen Alias wie `film_a` vergeben. Die Prüfung öffnet das Projekt lesend. Windows kann den aufgelösten NAS-Pfad anstelle des Laufwerksbuchstabens anzeigen. Für jedes weitere Projekt wiederholen.
3. Pro Zeile die gewünschten Rechte einstellen. Mit **Server starten** die Auswahl aktivieren. Vor jedem Start mit Schreibrechten erfolgt eine Rückfrage. Erreichbarkeit und Projektschema werden bei jedem Start für alle aktiven Einträge geprüft. Ist eines offline, die Zeile auf **Aus** stellen und erneut starten.

| Zugriff | Was Codex über MCP tun kann |
| --- | --- |
| Aus | Der Eintrag bleibt lokal gespeichert und ist in der VM unsichtbar. |
| Nur lesen | Szenen, Shots, Takes und Prompts lesen, Medien und Datenbank prüfen. Vorgabe für neue Projekte. |
| Schreiben | Zusätzlich Shots und Kommentare anlegen und freigegebene Takes exportieren. |
| Schreiben + Import | Zusätzlich Medien aus dem Ordner des Alias als Takes importieren. |

Zum Ändern der Liste **Server stoppen**, Einträge bearbeiten und erneut starten. **Aus Liste entfernen** löscht nur den Eintrag. Der Projektordner und frühere Importdateien bleiben erhalten. Die Liste liegt privat in `.local\shares.json`. Der Manager ändert die Demoliste, Windows-Freigaben und Firewallregeln nicht. Schließen des Fensters beendet den laufenden Server.

## Erst lesen, dann einmal importieren

Im verbundenen Codex Desktop in der VM zunächst mit **Nur lesen** prüfen. Die bestehende Verbindung über `vm_client.py --stdio` kann weiterverwendet werden. Der manuelle Aufruf ohne `--stdio` erwartet weiterhin das Projekt `demo`.

> Rufe in ShotRack list_projects auf. Zeige mir alle sichtbaren Aliasse und Rechte. Liste für film_a die Szenen und Shots der Szene 1 auf und führe diagnose aus. Ändere nichts.

Erst nach Prüfung der Ergebnisse den Server stoppen, beim Testprojekt **Schreiben + Import** wählen und neu starten. Fehlt das Werkzeug `import_take` in Codex, die MCP-Verbindung neu herstellen oder Codex in der VM neu starten.

| Ort | Beispiel |
| --- | --- |
| Host | `D:\VM-Austausch\ShotRack-Inbox\film_a\bild_001.png` |
| VM | `S:\ShotRack-Inbox\film_a\bild_001.png` |
| MCP-Argument | `media="bild_001.png"` |

Der Host legt beim bestätigten Importstart den Unterordner für den Alias an. `list_projects` liefert den VM-Pfad als `guest_inbox`. Codex braucht in der VM Dateizugriff auf Quelle und Ziel. Bei Bedarf die Datei per Explorer oder PowerShell in den angezeigten Unterordner kopieren. Der MCP-Aufruf selbst überträgt keine Dateibytes aus der VM. Die folgenden Beispielwerte passend ersetzen. Szene und Shot sind Nummern, keine Datenbank-IDs.

> Prüfe mit list_projects, dass film_a Importe erlaubt. Prüfe Szene 1, Shot 25 und die vorhandenen Takes. Kopiere C:\Render\bild_001.png aus der VM vollständig in den gemeldeten guest_inbox-Ordner. Überschreibe nichts. Falls die Datei oder ein Take mit diesem Originalnamen schon existiert, halte an. Rufe import_take genau einmal mit project="film_a", scene=1, shot=25 und media="bild_001.png" auf. Prüfe danach list_takes und diagnose. Bei einem Verbindungsfehler nur nachsehen, ob der Take schon existiert.

Für Video mit Workflow-PNG beide Dateien vollständig bereitstellen und gemeinsam mit `media="clip.mp4"` und `workflow="clip.png"` importieren. Die Quelldateien bleiben erhalten. **Ein zweiter erfolgreicher Import erzeugt einen weiteren Take.** Der Duplikatschutz für Shotnummern gilt für die Shotanlage. Ein automatisches Beobachten des Ordners findet nicht statt.

Die Unterordner trennen die Importquellen auf MCP-Ebene. Die Windows-Rechte für die gesamte Freigabe bleiben unverändert. Bei einem Aliaswechsel die vorhandenen Dateien prüfen. Wenn eine Diagnose offene Dateivorgänge meldet, vor weiteren Schreibzugriffen die [Wiederherstellungshinweise](CODEX.md) beachten. Bei aktiven Dateivorgängen oder WAL-Modus verweigert die Verwaltung einen Start mit Schreibrechten für das betroffene Projekt.
