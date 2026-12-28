# James Cortex · 0.4.0-beta3

DE · Neue Sprachsatelliten verwenden das gemeinsame James-Profil ohne Kontozuordnung. Bestehende Kontobeschränkungen bleiben erhalten. Korrekturen zur Wiederverwendung einer fest gebundenen SSH-Modellverbindung und einer dienstverwalteten Supertonic-Clientidentität.

EN · New voice satellites share the James profile without requiring user accounts. Existing account restrictions remain in effect. Fixes for reusing a pinned SSH model connection and a service-managed Supertonic client identity.

# James Cortex · 0.4.0-beta2

DE · Direkte ioBroker-Anbindung über eigenständiges WS, integriertes Pure WebSocket oder Socket.IO und Simple-API. Bewusste Kontowahl. Eingangsmeldungen ohne Schaltbestätigung verhindern die Einrichtung nicht mehr. Die Rücklesekontrolle für Aktionen bleibt erhalten.

EN · Direct ioBroker connection via standalone WS, integrated Pure WebSocket or Socket.IO, and Simple-API. Explicit account choice. Input reports without a command acknowledgement no longer block setup. Commands still require verified readback.

# James Cortex · 0.4.0-beta1

DE · Lokaler Betrieb mit SQLite, optionales PostgreSQL, Benutzerkonten, Geräte, Konversationen, Gedächtnis, Modelle und Sprachdienste. Das Paket enthält geprüfte Installationsdateien und unterstützt die manuelle Versionsprüfung über GitHub, den lokalen Versionsvergleich und die Sicherung vor dem Update. Bereits konfigurierte ioBroker-Pfade bleiben erhalten. Neue Vorschläge verwenden 0_userdata.0.Home-Services.JamesCortex. Gelegentlich unvollständige Spracherkennung bleibt offen.

EN · Local SQLite operation, optional PostgreSQL, accounts, devices, conversations, memory, models and speech services. Packaging adds verified installer files, manual GitHub checks, local version comparison and a pre-upgrade backup. Configured ioBroker paths remain unchanged. The new suggested path is 0_userdata.0.Home-Services.JamesCortex. Occasional incomplete speech recognition remains under investigation.

## Rechte / Rights

[GNU AGPL-3.0-only](LICENSE) · [Drittanbieter / Third parties](THIRD_PARTY_NOTICES.md)

Systemabhängigkeiten aus Debian / Dependencies installed separately from Debian. Python 3.13 (PSF), SQLite (public domain), psycopg 3 (LGPL-3 and PostgreSQL notices), websockets 15 (BSD-3-Clause), OpenSSL 3 (Apache-2.0), curl (curl), ca-certificates (GPL and MPL notices), systemd, util-linux, passwd, coreutils, hostname, tar and gzip. See /usr/share/doc/<package>/copyright for exact package notices. No external models or adapter code packaged.

## Hinweise zur Ausgabe / Release notes

**DE** Automatisches Lernen aus gewöhnlichen Gesprächen und eine automatische Migration bestehender Installationen sind kein Bestandteil dieser Ausgabe.

**EN** This release does not provide automatic learning from ordinary conversations or automatic migration of existing installations.
