# James Cortex

*Keep it simple.* &nbsp; · &nbsp; **LOCAL · INDEPENDENT · INTELLIGENT**

[![Release](https://img.shields.io/github/v/release/DasBo1975/James-Cortex?include_prereleases&label=release&color=00796b)](https://github.com/DasBo1975/James-Cortex/releases)
[![Downloads](https://img.shields.io/github/downloads/DasBo1975/James-Cortex/total?label=downloads&color=12669c)](https://github.com/DasBo1975/James-Cortex/releases)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-444)](LICENSE)
[![Debian 13](https://img.shields.io/badge/Debian-13-A81D33)](OPERATIONS.md)
[![SQLite](https://img.shields.io/badge/storage-SQLite%20%7C%20PostgreSQL-335972)](GUIDE.md)

**[Deutsch](README.md) · [English](README.en.md)** &nbsp; | &nbsp; [Releases](https://github.com/DasBo1975/James-Cortex/releases) · [Changelog](CHANGELOG.md)

**James Cortex ist eine eigenständige, modular erweiterbare Assistentenplattform für Sprache und Smart Home auf deinem eigenen Server.** Die Grundinstallation bringt die Weboberfläche, Benutzerverwaltung und eine lokale SQLite-Datenbank mit. Du entscheidest, welche Geräte, Modelle, Sprachdienste und Informationsquellen du einbindest. Jede Anbindung lässt sich unabhängig von den anderen einrichten.

- **Heute verfügbar** · Geräte direkt über ioBroker verbinden. Über das Model Context Protocol (MCP) bindest du weitere kompatible Software ein, wahlweise über einzelne MCP-Server oder mehrere Hubs.
- **Geplant** · Direkte Geräteanbindungen für Home Assistant und Homematic CCU3.

„Ist das Licht im Studio noch an?“ beantwortet James bei eingerichteter Lampe direkt aus dem aktuellen Gerätezustand. Für „Wie passen die Messwerte im Studio zusammen?“ kann er die relevanten Werte zusammenstellen und deinem Modell zur Auswertung geben.

![James Cortex im Browser ohne eingerichtetes Sprachmodell](docs/de.png)

## 1 · Installieren

Du brauchst einen Rechner oder Container mit **Debian 13, systemd, einer erreichbaren IPv4-Adresse und einem aktuellen Browser**. Für den Hauptdienst hat sich eine Ausstattung mit 2 vCPU, 2 GiB RAM und 12 GiB Speicher bewährt. Die Installation benötigt Zugriff auf Debian-Paketquellen und GitHub. Die Grundinstallation startet mit SQLite. Weitere Dienste richtest du nach Bedarf im Browser ein.

Öffne die [Releases](https://github.com/DasBo1975/James-Cortex/releases). Wähle die im Befehl angegebene Version und vergleiche den Befehl mit **INSTALL.txt** dieser Ausgabe und prüfe die Paketprüfsumme über einen vertrauenswürdigen zweiten Weg. Führe die vollständige Zeile als **root** in der Debian-Konsole aus.

<!-- install:start -->
```bash
(set -eu; test "$(id -u)" = 0; . /etc/os-release; test "$ID-$VERSION_ID" = debian-13; test -d /run/systemd/system; d=$(mktemp -d); trap 'rm -f "$d/james.deb"; rmdir "$d"' EXIT; export DEBIAN_FRONTEND=noninteractive; apt-get update; apt-get install -y --no-install-recommends ca-certificates curl; curl -fsSL --proto '=https' --proto-redir '=https' 'https://github.com/DasBo1975/James-Cortex/releases/download/v0.4.0-beta2/james-cortex_0.4.0-beta2_all.deb' -o "$d/james.deb"; echo '566cf8040db101033788c81acbddc944329084dc667cc62c06815f40fa481452  '"$d/james.deb" | sha256sum -c -; chmod 755 "$d"; apt-get install --no-remove -y --no-install-recommends "$d/james.deb"; test "$(dpkg-query -W -f='${Version}' james-cortex)" = '0.4.0~beta2'; cd /usr/share/james-cortex; echo '9c294707089fbf9d1ea8cda718a9a9e210e105be57c2883a8125d1ca77a546a9  PAYLOAD.sha256' | sha256sum -c -; sha256sum --quiet -c PAYLOAD.sha256; bash install.sh)
```
<!-- install:end -->

Der Befehl lädt das Debian-Paket über HTTPS, prüft SHA-256, installiert die Abhängigkeiten und prüft die Installationsdateien vor dem Dienststart. Bei mehreren Netzwerkkarten oder einem belegten Port hilft die [Betriebsanleitung](OPERATIONS.md).

## 2 · Zum ersten Mal anmelden

1. Öffne auf PC, Tablet oder Smartphone die im Terminal ausgegebene Adresse `https://SERVER-IP:8443/`. Vergleiche bei der Zertifikatswarnung den SHA-256-Fingerabdruck mit der Terminalausgabe. Bei einer Abweichung brich ab.
2. **Das erste registrierte Konto wird Administrator.** Installiere nur in einem vertrauenswürdigen Netz, registriere dich sofort und gib den Dienst nicht direkt ins Internet frei. Wähle Benutzername und Passwort, bestätige das Passwort und melde dich an.
3. Behalte im Assistenten **SQLite**, wenn du deine Daten auf dem James-Server speichern möchtest. Für **PostgreSQL** brauchst du einen vorbereiteten, über TLS erreichbaren Server mit eigenem leerem Schema. Ein späterer Datenbankwechsel erfordert eine Migration.
4. Wähle Deutsch oder Englisch und lege den Namen des Assistenten fest. Du kannst die weitere Einrichtung überspringen, die Oberfläche erkunden und Erinnerungen verwalten. Für freie Gespräche verbindest du später einen Modellserver.

## 3 · Eine Verbindung einrichten

**Suchen → auswählen → verbinden → konfigurieren → testen.** Unter **Einstellungen** findest du die passenden Bereiche. Bei Modell- und Sprachservern kannst du gezielt in einem eigenen lokalen Netz suchen oder eine Adresse eingeben. Prüfe danach, ob der gewünschte Dienst tatsächlich antwortet. Eine erreichbare Adresse allein sagt noch nichts über die verfügbaren Modelle, Stimmen oder Werkzeuge aus.

![Verbindungen mit lokaler SQLite-Datenbank und noch ungeprüftem ioBroker-Beispiel](docs/connections.png)

### Beispiel mit ioBroker

1. Öffne **Aufzählungen** in ioBroker Admin. Lege eine Kategorie namens **James** an oder verwende eine vorhandene Aufzählung. Prüfe die tatsächliche Objekt-ID, beispielsweise `enum.james`.
2. Füge einzelne Datenpunkte als Mitglieder hinzu. Für eine dimmbare Lampe wählst du den Schaltzustand und die Helligkeit. Ein Geräteordner allein genügt nicht. Speichere die Auswahl in ioBroker.
3. Öffne **Einstellungen → Verbindungen → + Verbindung hinzufügen → ioBroker**. Wähle bevorzugt den eigenständigen **WebSocket**-Adapter oder den im Web-Adapter eingerichteten Modus **Pure WebSockets** bzw. **Socket.IO**. Alternativ wählst du **Simple-API** mit dem entsprechenden Adapter. Eine Schnittstelle genügt.
4. Gib die Adresse mit Protokoll und Port ein. Verwende möglichst HTTPS und ein eingeschränktes Konto. Bestätige eine Admin-Anmeldung oder einen Zugang ohne Anmeldung bewusst. Auch ohne Anmeldung können volle Administratorrechte gelten. Die Kategorie begrenzt nur Cortex. Klicke auf **Verbindung prüfen**. Das funktioniert auch ohne fertige Kategorie.
5. Öffne über den Pfeil am Kategoriefeld die Liste der sichtbaren Aufzählungen. Wähle deine Kategorie oder tippe die genaue ID ein. Klicke auf **Datenpunkte laden**, prüfe die Liste und wähle **Konfiguration speichern**. Fehlen Einträge, kontrolliere Mitgliedschaft und Leserechte in ioBroker.
6. Öffne **Geräte → Eingang**. Fasse passende Eigenschaften zu einem Gerät zusammen, gib ihm einen Namen und bei Bedarf alternative Namen. Weise einen Raum zu und speichere.
7. Aktiviere **Direktauskunft** für gewünschte Werte. Erlaube **Ein- und Ausschalten** und **Dimmen erlauben · 1–100 %** nur bei passenden Eigenschaften. Prüfe auch die Rechte des jeweiligen Kontos. Beginne mit einer Zustandsfrage und teste Schaltungen zunächst mit virtuellen Datenpunkten.

**Anwesenheit** lässt sich über geeignete Ja/Nein-Meldungen abbilden. Prüfe Quelle, Qualität und Alter. Eine Eingangsmeldung kann keine Schaltung bestätigen. Sie dient auch nicht dazu, eine sprechende Person zu identifizieren.

<details>
<summary>Optionales ioBroker-Begleitskript</summary>

Das Skript stellt Betriebsinformationen wie Heartbeat, Verarbeitungsweg, Laufzeiten und Verbindungsstatus in ioBroker bereit. Die Geräteanbindung funktioniert ohne Skript.

Klappe die eingerichtete ioBroker-Verbindung auf und öffne das Begleitskript. Prüfe den vorgeschlagenen Pfad `0_userdata.0.Home-Services.JamesCortex` oder behalte deinen eigenen bei. Erstelle das Skript und installiere es über die JavaScript-Instanz in ioBroker. Aktiviere die Übertragung erst nach der Einrichtung. [Anleitung und Rechte](GUIDE.md#optionales-statusskript--optional-status-script)

</details>

## 4 · Wie James eine Aufgabe bearbeitet

| Weg | Was James tut | Modellbedarf |
| --- | --- | --- |
| **A · Direkt** | Eindeutige Gerätefragen beantworten, erlaubte Schalt- oder Dimmbefehle ausführen und das Ergebnis zurücklesen. | Kein Sprachmodell. Die Gerätequelle muss erreichbar sein. |
| **B · Einordnen** | Passende Geräteinformationen und Messwerte für eine Frage auswählen und zur Interpretation bereitstellen. | Ein eingerichtetes Modell formuliert die Antwort. |
| **C · Recherchieren** | Freie Gespräche führen und bei Bedarf freigegebene Lesewerkzeuge aus den verbundenen Quellen verwenden. | Das Modell entscheidet über die Recherche und wertet die Ergebnisse aus. |

Auch wenn der Modellserver ausfällt, bleiben eindeutige direkte Geräteaufträge möglich. Bei mehreren passenden Geräten hilft eine Raumangabe. Prüfe bei wichtigen Aufgaben den Ausführungsnachweis und den tatsächlichen Gerätezustand.

## 5 · James erweitern und verwalten

- **Modelle.** Unter **Einstellungen → Modelle** kannst du mehrere kompatible Server prüfen, verfügbare Modelle abrufen, verständlich benennen, wechseln und ein Standardmodell wählen. Bei Streaming erscheint die Antwort bereits während der Generierung. Unterstützte Parameter findest du im Expertenbereich.
- **Informationsquellen.** Verbinde mehrere MCP-Hubs oder direkte MCP-Server parallel. Lies die Beschreibungen, gruppiere die Werkzeuge und gib sie einzeln frei. Neue Werkzeuge bleiben zunächst deaktiviert. Die Freigabe erweitert keine serverseitigen Rechte.
- **Konten und Persönlichkeit.** Administratoren verwalten Konten, Rollen, Registrierung und Gerätezugriff. Räume und Geräte können gemeinsam genutzt werden. Jedes Konto kann die Sprache der Oberfläche und ein persönliches Profil für Gespräche einstellen.
- **Gedächtnis.** Prüfe, für wen James eine Information speichern soll. Bestätige die vorgeschlagene Bedeutung, suche später nach dem Eintrag oder korrigiere und lösche ihn. Persönliche Erinnerungen und gemeinsames Hauswissen bleiben getrennt. Das Löschen eines Gesprächs löscht seine Erinnerungen nicht.
- **Sprache und Stimme.** Suche einen kompatiblen Sprachdienst, wähle Sprache und Stimme und höre eine Probe an. Erkennung und Ausgabe sind getrennt konfigurierbar. Ordne kompatiblen Sprachsatelliten Räume zu. In der Sprachdiagnose siehst du den erkannten Text, den Verarbeitungsweg und verfügbare Laufzeiten.

![Sprachdiagnose einer Zustandsfrage ohne Schaltung](docs/voice.png)

Alle Abbildungen zeigen die echte Oberfläche mit synthetischen Beispieldaten. Lokal gespeicherte Daten können je nach Auftrag an die von dir gewählten Dienste übermittelt werden. [Datenflüsse und Datenschutz](PRIVACY.md)

## Updates und Datensicherung

Als Administrator kannst du **Auf GitHub prüfen** wählen oder eine lokale `release.json` vergleichen.

Vor einem SQLite-Update mit `james-manage backup` sichern und Archiv, Begleitdateien sowie das passende Programm extern verschlüsselt aufbewahren. Verwende den Einzeiler der gewünschten neueren Ausgabe. Updates startest du selbst. Für eine Wiederherstellung benötigst du die passende Programmversion. PostgreSQL erfordert eine separate Sicherung und manuelle Aktualisierung. [Vollständiger Rückweg](OPERATIONS.md)

[Bedienung](GUIDE.md) · [Sprache](VOICE.md) · [Gedächtnis](MEMORY.md) · [Sicherheit](SECURITY.md) · [Lizenz](LEGAL.md) · [Haftung](DISCLAIMER.md) · [Drittanbieter](THIRD_PARTY_NOTICES.md) · [Mitwirken](CONTRIBUTING.md)

Entwicklung · **DasBo1975** · <dasbo1975@outlook.de>

Mit Unterstützung von ChatGPT und Codex entwickelt.
