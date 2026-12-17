# ShotRack aus Hyper-V testen

Nach dem erfolgreichen Demotest geht es mit der [Freigabe eigener Projekte und dem Medienimport aus der VM](VM-PROJEKTE.md) weiter.

Der Host stellt ein isoliertes Testprojekt über HTTPS bereit. Die Datenbank und die Medien bleiben auf dem Host. Der Gast nutzt Python 3.12 oder neuer mit Standardbibliothek. Ein eigener Gastzugang zu GitHub oder ein installiertes ShotRack im Gast ist dafür unnötig.

## 1. IP des Gasts ermitteln

Im Windows-Gast PowerShell öffnen und `ipconfig` ausführen. Unter Linux `ip -4 addr` verwenden. Die Adresse am virtuellen Netz muss zu `192.168.250.0/24` gehören. Die Adresse `192.168.250.1` gehört dem Host. Das Beispiel verwendet **192.168.250.42** für den Gast. Diese Beispieladresse durch die tatsächliche Gast-IP ersetzen.

## 2. Host starten

In PowerShell im ShotRack-Quellordner ausführen. Die vorhandene Projektumgebung enthält die Pakete bereits. Bei einem neuen Checkout einmal `.\setup_shotrack.ps1 -WithMcp` verwenden.

```powershell
.\run_vm_demo.ps1 -GuestIP 192.168.250.42
```

Der Server läuft im Vordergrund. Zum Beenden im Hostfenster Strg+C drücken. Der Start erstellt bei Bedarf unter `.local\vm` ein Demo-Projekt, einen Testschlüssel und ein Zertifikat mit 90 Tagen Laufzeit. Den Ordner privat halten. Bestehende Dateien bleiben beim Neustart erhalten.

Der Server lauscht nur auf `192.168.250.1:8765` und akzeptiert die angegebene Gast-IP sowie den zugehörigen Bearer-Token. Am Host werden weder Firewallregeln noch Dienste oder Freigaben eingerichtet. Eine eventuelle Windows-Firewall-Abfrage nicht pauschal für alle Netze bestätigen.

## 3. Gastdateien übertragen

1. Nur den Inhalt von `.local\vm\guest\` über einen vertrauten Weg in ein eigenes Gastverzeichnis übertragen. Darin liegen `vm_client.py` und `ca.pem`.
2. Das Geheimnis aus `.local\vm\token.txt` getrennt und vertraulich übergeben. Niemals in einen Chat, ein Repository oder die Befehlszeile kopieren. Der private Schlüssel `server.key` bleibt auf dem Host.
3. Das Gastskript verwendet das mitgelieferte Zertifikat ausschließlich für diese Verbindung. Systemweite Zertifikatsänderungen entfallen.

## 4. Verbindung und Lesezugriff testen

Auf einem Windows-Gast im Verzeichnis der übertragenen Dateien ausführen.

```powershell
Test-NetConnection 192.168.250.1 -Port 8765
python -B .\vm_client.py
```

Unter Linux `python3 -B ./vm_client.py` ausführen. Den Token bei der verdeckten Eingabe einfügen. Erwartet werden sieben Werkzeuge, das Projekt `demo` mit `write=false`, Szene 1 mit Shot 10 „Demo“, `integrity: ["ok"]` und leere Fehlerlisten. Die Prüfung sendet keine Schreibbefehle.

| Beobachtung | Prüfen |
| --- | --- |
| TCP-Verbindung fehlgeschlagen | Hostprozess läuft, korrekter vSwitch, Gast-IP und Port. Bei gesperrtem Eingang nur eine autorisierte Regel für TCP 8765 an 192.168.250.1 vom konkreten Gast und Adapter AI-Agent-NAT verwenden. |
| HTTP 401 | Vom Host gesehene Gast-IP und Token prüfen. Bei geänderter Gast-IP Dienst passend neu starten. |
| Zertifikatsfehler | Uhrzeiten, Laufzeit und passende ca.pem prüfen. Zertifikatsprüfung eingeschaltet lassen. |
| Werkzeuge fehlen | Gestarteten Modus, Projektfreigabe und Neustart von Server und Codex prüfen. |
| Projekt belegt | Kopier- oder Exportvorgang abwarten. Vor erneuten Schreibversuchen den aktuellen Stand lesen. |

## 5. Codex in der VM verbinden

Für den Test mit privatem Zertifikat den mitgelieferten Adapter als lokalen MCP-Server im Gast nutzen. Er übersetzt stdio in das stateless HTTPS-Protokoll von ShotRack. Er liest den Token nur aus der Prozessumgebung. Die folgenden Werte sind Beispiele für die **Gastkonfiguration**. Hostpfade gehören hier nicht hinein.

```toml
[mcp_servers.shotrack]
command = 'C:\Pfad\zum\python.exe'
args = ['-B', 'C:\ShotRack-Test\vm_client.py', '--stdio']
env_vars = ['SHOTRACK_TOKEN']
tool_timeout_sec = 120
```

Für die Codex CLI kann die Gast-PowerShell den Token verdeckt für die Dauer der Sitzung einlesen.

```powershell
$secret = Read-Host 'ShotRack token' -AsSecureString
$env:SHOTRACK_TOKEN = [System.Net.NetworkCredential]::new('', $secret).Password
try { codex } finally { Remove-Item Env:SHOTRACK_TOKEN }
```

Unter Linux den Pfad zum Python-Interpreter und zum Gastskript anpassen und den Token als geschützte Prozessvariable bereitstellen. Alternativ unterstützt Codex Streamable HTTP direkt über `https://192.168.250.1:8765/mcp` mit `bearer_token_env_var = "SHOTRACK_TOKEN"`, wenn der Client dem Serverzertifikat vertraut. [MCP-Konfiguration bei OpenAI](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

In Codex mit `/mcp` die verfügbaren Werkzeuge kontrollieren. Danach „Liste in ShotRack alle Shots aus Projekt demo, Szene 1. Prüfe fehlende Medien.“ eingeben.

## 6. Optionaler Schreibtest am Demo-Projekt

Erst nach erfolgreichem Lesetest am Host mit Strg+C beenden und mit derselben Gast-IP neu starten.

```powershell
.\run_vm_demo.ps1 -GuestIP 192.168.250.42 -AllowWrite
```

In Codex eine neue Sitzung starten. Als Test „Lege in ShotRack im Projekt demo in der vorhandenen Szene 1 den Shot 25 mit Beschreibung VM-Test an. Gib mir ID und Nummer zurück.“ eingeben. Den Auftrag wiederholen. Die zweite Anlage muss als Duplikat scheitern, und `list_shots` darf nur einen Shot 25 enthalten. Optional `sample.png` aus der Demo-Inbox als Take für Shot 25 importieren. Bei geöffneter Demo in der neuen Oberfläche sollte die Änderung nach etwa 1,5 Sekunden sichtbar werden.

Zum Abschluss den Dienst mit Strg+C beenden. Im Zweifel die demo-Daten behalten. Für neue Zugangsdaten bei gestopptem Server das private Testverzeichnis gesichert umbenennen und das Startskript erneut aufrufen. Das neue Gastpaket und den neuen Token separat übertragen.
