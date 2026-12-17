# Feature-Wünsche

## Shots durch Codex ohne Computer-Use anlegen

- Erfasst: 2026-10-08
- Status in 0.2.0 am 17.12.2026 – Codex Desktop in der Hyper-V-VM hat Shot 25 angelegt. Die Oberfläche auf dem Host hat den Shot automatisch angezeigt. ShotRack hat die erneute Anlage mit derselben Nummer abgelehnt. Die Prüfung auf dem Host bestätigte, dass Shot und Take unverändert blieben.
- GitHub: [Issue #6](https://github.com/sh4d0wbu7n/ShotRack/issues/6)

### Wunsch

Codex soll auf Anweisung Shots in einem ShotRack-Projekt anlegen können,
ohne die Desktop-Oberfläche über Computer-Use zu bedienen. Projekt,
Zielszene, Shotbeschreibung und bei Bedarf eine gewünschte Shotnummer
sollen ausdrücklich übergeben werden können.

### Umsetzung

CLI und MCP nutzen dieselben Projektfunktionen. Der JSON-Befehl `create-shot` und das Werkzeug `create_shot` legen einen vollständigen Shot direkt in der Zielszene an. Der Stapelmodus prüft alle Einträge in einer gemeinsamen Transaktion. Siehe [Codex-Anleitung](docs/CODEX.md) und [VM-Test](docs/HYPER-V.md).

### Abnahmekriterien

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

Automatisierte Schreibtests verwenden ausschließlich isolierte Testprojekte.
