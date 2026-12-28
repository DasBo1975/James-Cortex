# James Cortex · 0.4.0-beta1 · Release candidate

DE · Lokaler Betrieb mit SQLite, optionales PostgreSQL, Benutzerkonten, Geräte, Konversationen, Gedächtnis, Modelle und Sprachdienste. Neu im Paketentwurf sind geprüfte Installationsdateien, manuelle GitHub-Prüfung und lokaler Versionsvergleich und eine Sicherung vor dem Update. Bereits konfigurierte ioBroker-Pfade bleiben erhalten. Neue Vorschläge verwenden 0_userdata.0.Home-Services.JamesCortex. Gelegentlich unvollständige Spracherkennung bleibt offen.

EN · Local SQLite operation, optional PostgreSQL, accounts, devices, conversations, memory, models and speech services. Packaging adds verified installer files, manual GitHub checks, local version comparison and a pre-upgrade backup. Configured ioBroker paths remain unchanged. The new suggested path is 0_userdata.0.Home-Services.JamesCortex. Occasional incomplete speech recognition remains under investigation.

## Rechte / Rights

[GNU AGPL-3.0-only](LICENSE) · [Drittanbieter / Third parties](THIRD_PARTY_NOTICES.md)

Systemabhängigkeiten aus Debian / Dependencies installed separately from Debian. Python 3.13 (PSF), SQLite (public domain), psycopg 3 (LGPL-3 and PostgreSQL notices), websockets 15 (BSD-3-Clause), OpenSSL 3 (Apache-2.0), curl (curl), ca-certificates (GPL and MPL notices), systemd, util-linux, passwd, coreutils, hostname, tar and gzip. See /usr/share/doc/<package>/copyright for exact package notices. No external models or adapter code packaged.

## Hinweise zur Ausgabe / Release notes

**DE** Die unabhängige Installation aus dem öffentlichen Release und die Updateprüfung mit realen öffentlichen Daten stehen noch aus. Automatisches Lernen aus gewöhnlichen Gesprächen und eine automatische Migration bestehender Installationen sind kein Bestandteil dieser Ausgabe.

**EN** Independent installation from the public release and update checks against live public release data are pending. This release does not provide automatic learning from ordinary conversations or automatic migration of existing installations.
