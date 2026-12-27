# James Cortex · Datenschutz / Privacy

## Deutsch

Der Betreiber entscheidet über Konten, Räume, Zugänge und Dienste. Gespräche, bestätigte Erinnerungen, Diagnoseangaben und Gerätezustände können persönliche Informationen enthalten. SQLite speichert lokal. Eine externe PostgreSQL-Datenbank verlagert Daten zum gewählten Server. Konten, Schlüssel und Einstellungen bleiben teilweise lokal. Zugriffsrechte der Anwendung schützen nicht vor Personen mit Zugriff auf das Betriebssystem oder Sicherungen.

Direkte Geräteaufträge benötigen kein LLM. Die jeweilige Gerätequelle erhält die notwendigen Abfragen oder Befehle. Bei Modellnutzung können Gesprächsteile, relevante Erinnerungen, Werkzeugbeschreibungen und Messwerte zum gewählten Modellserver gelangen. MCP-Dienste sehen Werkzeugparameter. Spracherkennung erhält Audio, Sprachsynthese erhält Text. Das System kann Transkripte und Diagnosen speichern. Ein Raum beweist keine Identität. Prüfe Protokollierung und Speicherfristen aller angeschlossenen Dienste und informiere die betroffenen Personen.

Die manuelle Onlineprüfung ruft die öffentliche GitHub-API ohne Anmeldung auf. GitHub sieht Verbindungsdaten wie die IP-Adresse. Die Anfrage enthält keine Gespräche oder Geräteinformationen. Der lokale Dateivergleich funktioniert offline. Die README verwendet externe Badges von Shields.io. Installationsdownloads kontaktieren GitHub und Debian-Paketquellen. Beim Löschen von Gesprächen bleiben separat gespeicherte Erinnerungen bestehen. Prüfe auch Sicherungskopien und externe Protokolle.

## English

The operator selects accounts, rooms, access and services. Conversations, confirmed memories, diagnostics and device states may contain personal information. SQLite stores data locally. External PostgreSQL moves data to the chosen host. Some settings, credentials and accounts remain local. Application permissions cannot protect against access to the operating system or backups.

Direct commands require no LLM. Device services receive relevant queries or commands. Model servers may receive chat excerpts, selected memories, tool descriptions and readings. MCP services see tool arguments. Speech recognition receives audio and speech synthesis receives text. Transcripts and diagnostics may persist. Room assignment does not establish identity. Inform affected people and review logging and retention on every connected service.

The manual online check contacts GitHub’s public API anonymously. GitHub receives connection metadata such as an IP address. No conversations or device data are included. Local file comparison works offline. README badges use Shields.io. Installation contacts GitHub and Debian repositories. Deleting conversations retains separate memories. Consider backups and external logs too.
