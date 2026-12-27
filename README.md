# James Cortex

*Keep it simple.* &nbsp; · &nbsp; **LOCAL · INDEPENDENT · INTELLIGENT**

[![Release](https://img.shields.io/github/v/release/DasBo1975/James-Cortex?include_prereleases&label=release&color=00796b)](https://github.com/DasBo1975/James-Cortex/releases)
[![Downloads](https://img.shields.io/github/downloads/DasBo1975/James-Cortex/total?label=downloads&color=12669c)](https://github.com/DasBo1975/James-Cortex/releases)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-444)](LICENSE)
[![Debian 13](https://img.shields.io/badge/Debian-13-A81D33)](OPERATIONS.md)
[![SQLite](https://img.shields.io/badge/storage-SQLite%20%7C%20PostgreSQL-335972)](GUIDE.md)

**[Deutsch](README.md) · [English](README.en.md)** &nbsp; | &nbsp; [Releases](https://github.com/DasBo1975/James-Cortex/releases) · [Changelog](CHANGELOG.md)

„Ist die Lampe im Studio noch an?“ Für diese Frage braucht James Cortex kein Sprachmodell. Er liest den freigegebenen Zustand direkt aus ioBroker. Für ein Gespräch über deinen Stromverbrauch kannst du zusätzlich ein Modell und passende Informationsquellen anbinden.

James Cortex läuft auf deinem eigenen Server. Du entscheidest, welche Geräte, Dienste und Personen Zugang bekommen. Den Assistenten kannst du umbenennen.

![Startseite im lokalen Betrieb ohne Sprachmodell](docs/de.png)

## Was passiert mit deiner Frage?

| Weg | Beispiel | Verarbeitung |
| --- | --- | --- |
| **A · Direkt** | „Dimme das Licht im Studio auf 40 Prozent.“ | Bei eindeutiger Zuordnung prüft James die Freigabe und liest das Ergebnis nach dem Schalten zurück. Kein Modellaufruf. |
| **B · Einordnen** | „Wie passen die Messwerte im Studio zusammen?“ | James stellt relevante Werte bereit. Das gewählte Modell erklärt den Zusammenhang. |
| **C · Recherchieren** | „Welche Unterlagen erklären diese Einstellung?“ | Das Modell kann freigegebene Lesewerkzeuge verwenden und die Ergebnisse zusammenfassen. |

Welche Fragen James beantworten kann, hängt von deinen Quellen ab. Ein Modell kann sich irren. Prüfe wichtige Aussagen und die Rückmeldung des Geräts.

## In kleinen Schritten einrichten

1. **Lokal starten.** Der Einrichtungsassistent bietet SQLite an. Du kannst einen eigenen PostgreSQL-Server wählen. Konten und lokale Einstellungen bleiben auf deinem Server. Freie Modellantworten erfordern einen kompatiblen Modellserver.
2. **Geräte verbinden.** Wähle im ioBroker-Web-Adapter WebSocket oder nutze Simple-API. Wähle die Kategorie, ordne im Posteingang Eigenschaften und Räume zu und erlaube Schalten oder Dimmen gezielt. Das optionale Statusskript ist separat einrichtbar.
3. **Wissen ergänzen.** Kombiniere direkte MCP-Server und MCP-Hubs. Prüfe die Werkzeuge vor der Freigabe. Benutzer können gemeinsame Geräte nach ihren Rechten bedienen und persönliche Gespräche und bestätigte Erinnerungen verwalten.
4. **Sprache hinzufügen.** Wähle kompatible Dienste für Erkennung und Ausgabe und ordne Sprachsatelliten Räume zu. Die Diagnose zeigt, was erkannt wurde und ob tatsächlich eine Aktion stattfand.

![Diagnose einer synthetischen Zustandsabfrage ohne Schaltung](docs/voice.png)

## Installation und Updates

Für Debian 13 mit systemd im vertrauenswürdigen LAN. Erprobter Ausgangspunkt sind 2 vCPU, 2 GiB RAM und 12 GiB Speicher für den Hauptdienst. Externe Dienste separat einplanen.

1. Öffne die [Releases](https://github.com/DasBo1975/James-Cortex/releases). Verwende nur eine freigegebene Version. Prüfe Paket und Hash wie in der [Betriebsanleitung](OPERATIONS.md) beschrieben.
2. Kopiere die **eine Zeile aus INSTALL.txt** in die Debian-Konsole und führe sie als root aus. Sie installiert auch die benötigten Pakete.
3. Öffne die angezeigte HTTPS-Adresse auf Port 8443, vergleiche den Zertifikatsfingerabdruck und lege sofort das erste Administratorkonto an.

Über **Auf GitHub prüfen** kannst du neue Versionen suchen. Alternativ lässt sich release.json offline vergleichen. Sichere vor Updates die Daten. Installiere bewusst über den Einzeiler der neuen Version. Automatische Updates sind deaktiviert. Die Badges berücksichtigen Vorabversionen und Downloads aller Release-Dateien. Sie zählen keine eindeutigen Installationen.

<details><summary>Englische Einstellungen ansehen</summary>

![Kontoeinstellungen mit synthetischem Beispielkonto](docs/en.png)

</details>

**Grenzen der Vorschau.** Die unabhängige Installation aus dem öffentlichen Release steht noch aus. Automatisches Lernen aus gewöhnlichen Gesprächen und eine automatische Migration bestehender Installationen sind nicht Bestandteil dieser Version. Alle Abbildungen zeigen künstliche Beispieldaten.

[Bedienung](GUIDE.md) · [Sprache](VOICE.md) · [Gedächtnis](MEMORY.md) · [Sicherung und Wiederherstellung](OPERATIONS.md) · [Datenschutz](PRIVACY.md) · [Sicherheit](SECURITY.md) · [Lizenz](LEGAL.md) · [Haftung](DISCLAIMER.md) · [Drittanbieter](THIRD_PARTY_NOTICES.md)

Entwicklung · **DasBo1975** · <dasbo1975@outlook.de>

Mit Unterstützung von ChatGPT und Codex entwickelt.
