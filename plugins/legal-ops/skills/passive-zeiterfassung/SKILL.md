---
name: passive-zeiterfassung
description: "Macht aus den digitalen Arbeitsspuren eines Berufsträgers (Kalender, Mails, Chats, Anrufe, Dokumente, Aktivitäten — nur Metadaten) in einer deterministischen Phasen-Pipeline bestätigungsfähige Zeiteinträge je Akte und gibt bestätigte Einträge als Actaport-Import und CSV aus. Die Kanzlei erfasst nicht mehr, sie bestätigt. Triggert bei Zeiterfassung, Stunden rekonstruieren, Timesheet-Vorschlag, erfasste Zeiten je Akte, Zeiteinträge bestätigen, Zeiten nach Actaport exportieren."
status: beta
welle: 3
bereich: zeit-abrechnung
kontext_reads:
  - mandate/*.md
rdg_einordnung: "Interner Verwaltungsvorschlag zur Zeiterfassung; keine Rechtsdienstleistung. Der Output ordnet Metadaten Akten zu und schlägt Zeitwerte vor — keine rechtliche Bewertung, keine Abrechnungsentscheidung."
daten_hinweis: "Wertet ausschließlich METADATEN des Kanzlei-Tenants aus: Kalender (Betreff, Zeiten, Teilnehmer), Mails (Betreff, Zeitstempel, Absender/Empfänger, Richtung, Ordner), Chats (Zeitstempel, Teilnehmer, Betreff/Kanal, Nachrichtenzahl), Anrufliste (Zeiten, Gegenstelle, Richtung), Dateiaktivität (Zeitstempel, Dateiname, Pfad) und Anwendungs-Aktivität (Zeiten, Titel) — bewusst KEINE Mail-Bodies, Chattexte oder Dateiinhalte (§ 203 StGB / DSGVO-Minimierung). Die automatische Auswertung von Arbeitsspuren der Mitarbeitenden ist eine technische Einrichtung i. S. d. § 87 Abs. 1 Nr. 6 BetrVG: Mitbestimmung des Betriebsrats und Transparenz gegenüber den Betroffenen klärt die Kanzlei vor dem Einsatz. Der Skill macht keine Leistungs- oder Zielauswertung. BRAO-konformer Modellzugang vorausgesetzt."
haftung: "Vorschläge sind Schätzungen aus Metadaten (Dauer aus start/ende, sonst eine Kanzlei-Pauschale je Quelle) — nie eine erfundene Zeit. Abrechnungsrelevante Zeiten, Akten-Zuordnung und Tätigkeitstext bestätigt die Kanzlei vor jedem Export (Zweitkontrolle). Der Executor lädt nichts hoch; die Übertragung nach Actaport ist Kanzlei-Entscheidung. Der Skill ersetzt keine Zeiterfassungs-Sorgfalt der Kanzlei."
---

# passive-zeiterfassung

## Zweck

Macht aus den **Metadaten** digitaler Arbeitsspuren (Kalender, Mails, Chats,
Anrufe, Dokumente, Anwendungs-Aktivitäten) fertige, bestätigungsfähige
Zeiteinträge je Akte. Die Kanzlei erfasst nicht mehr — sie **bestätigt**.
Bestätigte Einträge gibt der Executor als Actaport-Import-Datei und als
generisches CSV aus.

Der Executor ist eine **deterministische Phasen-Pipeline**:

| Phase | Stufe im Report | Ergebnis |
|---|---|---|
| 1 einrichtung | `meta.config`, `meta.config_herkunft`, `meta.zeitfenster` | Config Kanzlei < Team < Person, Zeitzone, Zeitfenster |
| 2 erfassung | `stufen.erfassung` | jede Spur mit stabiler ID `<quelle_typ>-<index>` |
| 3 bereinigung | `stufen.bereinigung` | `behalten[]` oder `verworfen[]` mit genau einem Grundcode |
| 4 einheiten | `stufen.einheiten` | Arbeitseinheiten `E<n>` (Mail-/Chat-Threads je Tag zusammengefasst) |
| 5 zuordnung | `stufen.zuordnung` | Akte + Route je Einheit (ggf. Sammelzeit-Aufteilung `E3a`, `E3b`) |
| 6 zeiten | `stufen.zeiten` | Minuten je Einheit, Textbudget, Sichtbarkeit, Tätigkeitsart |
| 7 vorschläge | `vorschlaege[]` u. a. | Report zum Bestätigen |
| 8 export | `zeiterfassung.csv`, `actaport-aufwaende.json` | nur bestätigte Einträge |

Zahlen kommen aus [`core/calc/zeit`](../../core/calc/zeit/) (Dauer,
Intervall-Vereinigung, Tagesgrenzen je Zeitzone), die Akten-Zuordnung aus
[`core/calc/zuordnung`](../../core/calc/zuordnung/) gegen
`kontext/mandate/*.md`. Fehlt eine Zuordnung oder ein Zeitwert, wird das als
Lücke ausgewiesen, nie geraten (P3, Anti-Halluzination).

### Leitprinzipien (verbindlich, getestet)

1. **Eingefrorene Stufen.** Jede Phase schreibt ihr Ergebnis als eigene Stufe
   in den Report. Spätere Phasen referenzieren frühere nur per ID und ändern
   sie nie: eine Stufe ist identisch, ob die Pipeline bis dort
   (`--bis-stufe`) oder komplett läuft.
2. **Zeit vor Text.** Die Minuten je Einheit werden genau einmal festgelegt
   (Phase zeiten), bevor irgendein Text entsteht. Die Textlänge folgt der
   Zeit (`text_max_zeichen`), nie umgekehrt.
3. **Nichts verschwindet stumm.** Jede Rohspur endet in genau einer Einheit
   oder in `verworfen[]` mit genau einem Grundcode:
   `zaehler.anzahl_roh == anzahl_in_einheiten + anzahl_verworfen`.
4. **Asymmetrische Kürzung.** Übersteigt ein Tag `tageshoechstminuten`,
   werden nur interne Einheiten gekürzt, nie mandatsbezogene. Reicht das
   nicht, gibt es eine Warnung — abrechenbare Zeit wird nie gekürzt.
5. **Ein Eintrag, eine Tätigkeit** bei Mandaten mit `sammelzeit_verboten`:
   ein Mehr-Spuren-Thread wird in Einzeleinträge je Spur aufgeteilt.

## Eingaben (Datei-Kontrakt, P2)

Vollständige Feldtabellen, Grundcodes, Routen und das M365-Mapping:
[`schema/README.md`](schema/README.md).

| Flag | Pflicht | Inhalt |
|---|---|---|
| `--termine` / `--mails` / `--chats` / `--anrufe` / `--dokumente` / `--aktivitaeten` | mindestens eine Quelle | Metadaten je Quelle, Wurzel `{"termine": [...]}` usw. — **keine Inhalte** (unbekanntes Feld = Eingabefehler). |
| `--kontext` | ja (Modus `vorschlagen`) | `kontext/`-Verzeichnis mit `mandate/*.md`. |
| `--config-kanzlei` / `--config-team` / `--config-person` | nein | Config-Ebenen (JSON); `--config` ist Alias für `--config-kanzlei`. |
| `--von` / `--bis` | nein | Zeitfenster `JJJJ-MM-TT` (inklusive, Tagesgrenzen in `zeitzone`). |
| `--bis-stufe` | nein | Pipeline nach einer Stufe anhalten (Prüfung/Nachvollzug). |
| `--modus export --bestaetigt` + `--ausgabe-verzeichnis` | nur Export | bestätigte Einträge → CSV + Actaport-Datei. |
| `--report` | nein (nur Export) | Vorschlags-Report; abweichende bestätigte Minuten → Warnung `abweichung_vom_vorschlag`. |
| `--output` | nein | Report-Datei (Default: stdout). |

Die Metadaten-Dateien entstehen über [`kontext-sync`](../kontext-sync/SKILL.md)
(Microsoft-365-MCP-Konnektor) oder als manueller Export.

## Ablauf

1. **Dateien liegen vor** — Metadaten-Abzüge je Quelle plus Config-Ebenen
   (Kanzlei-Konventionen wie Pauschalen, Team-Vorgaben, persönliche Werte).
2. **Executor `vorschlagen`** (deterministisch):

   ```bash
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/passive-zeiterfassung/executor.py \
     --termine termine.json --mails mails.json --chats chats.json \
     --anrufe anrufe.json --dokumente dokumente.json --aktivitaeten aktivitaeten.json \
     --config-kanzlei kanzlei.json --config-team team.json --config-person person.json \
     --von 2026-07-06 --bis 2026-07-10 \
     --kontext <kontext-dir> --output report.json
   ```

3. **Claude zeigt je Akte und Route eine Tabelle** zum Bestätigen /
   Verwerfen — je Vorschlag: Datum, Akte (`az`), Route, Minuten,
   abrechenbare Minuten, Tätigkeitsart, Stichworte, Beleg (Spuren-IDs,
   Zuordnungsstufe). `offen[]`, `unbekanntes_az[]`, `ohne_zeitwert[]`,
   Tätigkeitsart-Lücken und Warnungen werden **immer als Fragen** gestellt
   (welche Akte? neues Mandat anlegen? welcher Zeitwert?), nie automatisch
   entschieden. `verworfen[]` wird auf Nachfrage gezeigt.
4. **Bestätigte Einträge → [`taetigkeitstext-rvg`](../taetigkeitstext-rvg/SKILL.md)
   für den Text**: die `leistung`-Objekte der bestätigten Vorschläge gehen als
   `leistungen.json` an dessen Executor; der formulierte Text bleibt
   höchstens `text_max_zeichen` lang.
5. **`bestaetigt.json` → Executor `export`**: Claude schreibt die von der
   Kanzlei bestätigten Einträge samt bestätigtem Text und ruft auf:

   ```bash
   python3 ${CLAUDE_PLUGIN_ROOT}/skills/passive-zeiterfassung/executor.py \
     --modus export --bestaetigt bestaetigt.json --report report.json \
     --ausgabe-verzeichnis export/ \
     --config-kanzlei kanzlei.json --config-team team.json --config-person person.json
   ```

6. **Die Kanzlei importiert.** Der Executor lädt nichts hoch und hat keinen
   Netzwerkzugriff. Die Übertragung nach Actaport macht die Kanzlei über
   ihren eigenen Actaport-Zugang (z. B. einen Actaport-MCP-Server, Werkzeug
   „Zeitaufwand anlegen") — nach eigener Freigabe je Eintrag. Das CSV dient
   jeder anderen Zeiterfassung.

## Output-Format

Report (`vorschlagen`):

- **`stufen.*`** — die eingefrorenen Phasen-Ergebnisse (siehe Tabelle oben).
- **`vorschlaege[]`** — Routen `abrechenbar` / `mandat_erfasst` / `intern`:
  `{einheit, az, route, sichtbarkeit, minuten, abrechenbar_minuten,
  text_max_zeichen, taetigkeitsart, leistung, belege, status:
  "zu_bestaetigen"}`; `leistung` ist ein fertiger `taetigkeitstext-rvg`-Eintrag.
- **`offen[]`** (mehrdeutig / nicht zuordenbar), **`unbekanntes_az[]`**
  (Aktenzeichen ohne Mandat), **`ohne_zeitwert[]`** (Pauschale fehlt),
  **`verworfen[]`** (Grundcode je Spur), **`warnungen[]`** (Überlappung
  zwischen Akten, Tageshöchstwert), **`hinweise[]`** (entfernte Sperrwörter,
  Tätigkeitsart-Lücken, Ortszeiten in der Lücke oder Doppelung der
  Zeitumstellung).
- **`summen`** (je Akte, abrechenbar je Akte, je Route, je Tag) und
  **`zaehler`** (Invariante aus Prinzip 3).

Jede Einheit (nach einer etwaigen Sammelzeit-Aufteilung) steht in genau
einem der Kanäle `vorschlaege`, `offen`, `unbekanntes_az`, `ohne_zeitwert`.

Export: `zeiterfassung.csv` (UTF-8 mit BOM, `;`-getrennt) und
`actaport-aufwaende.json` (`aufwaende[]` mit Akte + Request, `luecken[]`).

Deterministik-Grenze (P3): Jeder Zahlen-/Datums-/Zuordnungswert stammt aus
dem Executor — nie modellgeneriert. Der Tätigkeitstext ist der einzige
formulierte Wert; er kommt aus `taetigkeitstext-rvg` und wird von der Kanzlei
bestätigt.

## Beispiele

`schema/beispiel-*.json` (je Quelle eine Datei, drei Config-Ebenen) erzeugen
mit `--von 2026-07-06 --bis 2026-07-08` gegen `core/context/beispiel-kontext`
den Report `schema/beispiel-report.json`: alle neun Grundcodes, eine Dublette
gesendet/abgelegt, ein Mail-Thread mit Sammelzeit-Aufteilung (`E7a`/`E7b`),
alle Routen, eine Überlappungswarnung, ein entferntes Sperrwort und
Tätigkeitsart-Lücken. `schema/beispiel-leistungen.json` sind die Vorschläge
im `taetigkeitstext-rvg`-Format, `schema/beispiel-bestaetigt.json` die
bestätigten Einträge, `schema/beispiel-export/` die erzeugten Exporte (mit
Actaport-Lücken). Alle Golden Files werden per Executor erzeugt und von Tests
synchron gehalten; der Round-Trip-Test lässt die Vorschläge durch den echten
`taetigkeitstext-rvg`-Executor laufen.

## Grenzen

- **Zuordnung ist eine Heuristik** (Z0–Z4 sowie Z2N, siehe
  [`core/calc/zuordnung`](../../core/calc/zuordnung/)): Az-Treffer (Z0) sind
  sicher, Parteiname-Treffer (Z1–Z4) können bei kurzen/ähnlichen Namen falsch
  anschlagen — jede Unsicherheit landet in `offen[]`, nie in einem stillen
  Vorschlag. Z2N ist immer nur `moeglicher_treffer` und trägt nie allein einen
  Vorschlag.
- **Pauschalen sind Konventionen**, kein gemessener Aufwand — die Kanzlei
  setzt sie je Quelle und korrigiert je Eintrag bei Bedarf.
- **Der Skill entscheidet nie über Abrechnung** — er liefert Vorschläge; jede
  abrechnungsrelevante Zeit und jeder Text wird von der Kanzlei bestätigt.
- **Keine Leistungs- oder Zielauswertung** von Mitarbeitenden: der Report
  dient der Zeiterfassung je Akte, nicht der Bewertung von Personen.
