# James Cortex

## Verbindlicher Entwicklungsstandard · Responsive Design

Gilt dauerhaft für jede neue oder geänderte Oberfläche von James Cortex, unabhängig vom Meilenstein. Zum Abschluss jeder betroffenen Änderung und vor jeder Testfreigabe prüfen und Befunde dokumentieren.

- Desktop, Tablet und Smartphone in Hoch- und Querformat berücksichtigen. Deutsche und englische Texte aus zentralen Sprachdateien verwenden. Lange Namen und Fehlermeldungen umbrechen. Texte, Eingaben und Schaltflächen dürfen sich nicht überdecken oder unzugänglich werden.
- Navigation auf kleinen Bildschirmen einklappen. Menü und Rückweg müssen erreichbar bleiben. Formulare, Dialoge und Einstellungsseiten auch bei geringer Höhe und eingeblendeter Bildschirmtastatur bedienbar halten.
- Nur eingerichtete Verbindungen im Status anzeigen. Bei Platzmangel zusammenfassen. Status immer als Text sowie visuell anzeigen und die Diagnose per Tastatur, Maus und Touch erreichbar halten.
- Hinweise dürfen nicht allein vom Überfahren mit der Maus abhängen. Kleine Symbole mit ausreichend großer Berührungsfläche versehen. Auf- und Zuklappen sowie Fokus prüfen.
- Reproduzierbare Mindestprüfung mit 320×640, 390×844, 844×390, 768×1024, 1024×768 und 1440×900 CSS-Pixeln, jeweils DE und EN. Bei neuen Ansichten die Prüfmatrix erweitern. Zusätzlich reale Geräte, Zoom, Touch, Fokus und Bildschirmtastatur bei persönlicher Freigabe berücksichtigen. Emulation getrennt von Hardwaretests ausweisen.
- Entwicklungsprüfung mit `node tests/responsive.cjs` in einer Prüfumgebung mit Playwright und Chromium. Optional Browserpfad über CHROME. Nur simulierte API-Antworten, keine Verbindung zum Haus. Kein Browserpaket in der Laufzeitinstallation erforderlich. Automatisierte Größen- und Kollisionsprüfungen durch Sichtprüfung ergänzen.

## Permanent responsive design requirements

Every UI change and release candidate must cover desktop, tablet and phone layouts in portrait and landscape, in German and English. Keep long translations readable, avoid overlap and clipping, collapse navigation on narrow screens and group connection indicators when space runs out. Keep status text and diagnostic links accessible. Support keyboard, mouse and touch for hints. Check settings, dialogs, forms, zoom and the on-screen keyboard. Run `node tests/responsive.cjs` with Playwright and Chromium in the development environment. Extend coverage as screens are added. Record emulation separately from physical device checks.

## Release review · Freigabeprüfung

- Developer / Entwickler · DasBo1975 · dasbo1975@outlook.de. JAMES CORTEX, Keep it simple. und LOCAL · INDEPENDENT · INTELLIGENT unverändert lassen. Keine Dachmarke.
- Vor Freigabe Quelltexte, Metadaten, Dokumentation, Dateien, Archive, Tags und die komplette vorgesehene Git-Historie einschließlich Autor und Committer auf private Daten und Geheimnisse prüfen. Interne Historie erhalten. Lizenz, Urheberrechte, Datenschutz, Haftung, Anbieterkennzeichnung und ggf. Zustellanschrift separat klären. Keine Spendenfunktion ohne Freigabe.
- Review sources, metadata, docs, files, release archives, tags and the entire history intended for publication, including author and committer fields. Exclude private information and secrets. Preserve internal history. Resolve licence, copyright, privacy, liability, publisher details and any required service address before release. No umbrella brand or donations without approval.
- Nach Veröffentlichung öffentliche Fehler und Wünsche über Issues melden. Sicherheitsmeldungen vertraulich per E-Mail. After publication use Issues for public bugs and suggestions. Report security issues privately by email.
