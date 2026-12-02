# Schema — passive-zeiterfassung

Datei-Kontrakt (P2) für [`executor.py`](../executor.py). Kein Netzwerkzugriff,
keine Datenbank — Dateien rein, JSON-Report (und im Modus `export` zwei
Export-Dateien) raus. Der Executor **liest** Metadaten-Abzüge und
`kontext/mandate/*.md`, **schreibt** aber nie in eine Zeiterfassung oder
Kanzleisoftware.

Module im Skill-Ordner: `zeiterfassung_config.py` (Phase 1),
`zeiterfassung_quellen.py` (Phase 2), `zeiterfassung_phasen.py` (Phasen 3–7),
`zeiterfassung_export.py` (Phase 8). Generische Zeitrechnung liegt in
[`core/calc/zeit`](../../../core/calc/zeit/) (`intervalle.py`: Zeitzone,
Tagesfenster, Intervall-Vereinigung), die Akten-Zuordnung in
[`core/calc/zuordnung`](../../../core/calc/zuordnung/) (inkl.
`unbekannte_az_angaben()`). Abnehmer des Texts ist
[`taetigkeitstext-rvg`](../../taetigkeitstext-rvg/schema/README.md).

## CLI

| Flag | Modus | Bedeutung |
|---|---|---|
| `--modus` | — | `vorschlagen` (Default) oder `export`. |
| `--termine`, `--mails`, `--chats`, `--anrufe`, `--dokumente`, `--aktivitaeten` | vorschlagen | Quellen; mindestens eine ist Pflicht. |
| `--kontext` | vorschlagen | Pflicht: `kontext/`-Verzeichnis. |
| `--config-kanzlei`, `--config-team`, `--config-person` | beide | Config-Ebenen, alle optional. `--config` = Alias für `--config-kanzlei` (beide zugleich = Fehler). |
| `--von`, `--bis` | vorschlagen | Zeitfenster, Tage `JJJJ-MM-TT`, inklusive. |
| `--bis-stufe` | vorschlagen | `erfassung` \| `bereinigung` \| `einheiten` \| `zuordnung` \| `zeiten` — Report enthält dann nur `meta` und die Stufen bis dort. |
| `--bestaetigt`, `--ausgabe-verzeichnis` | export | Pflicht im Modus `export`. |
| `--report` | export | optional: der Vorschlags-Report; weichen `minuten`/`abrechenbar_minuten` eines bestätigten Eintrags vom Vorschlag derselben Einheit ab → Warnung `abweichung_vom_vorschlag` (kein Abbruch). |
| `--output` | beide | Report-Datei (Default: stdout). |

Exit 0 = Report erzeugt, Exit 2 = Eingabefehler (`Fehler: …` auf stderr, kein
Traceback).

## Phase 1 · einrichtung (Config)

Drei Ebenen, Zusammenführung **Person > Team > Kanzlei**, flach je Schlüssel
(ein höher gesetzter Schlüssel ersetzt den Wert ganz — auch Objekte wie
`pauschale_minuten` oder `verwerfen`). Ausnahme `mandate`: je Aktenzeichen und
je Vorgabe-Feld zusammengeführt. `meta.config_herkunft` nennt für jeden
wirksamen Schlüssel die Ebene (`kanzlei` / `team` / `person` / `default`;
Mandats-Vorgaben als `mandate.<az>.<feld>`). `meta.config` ist die wirksame
Config. Ein unbekannter Schlüssel oder ein falscher Typ ist ein Eingabefehler.
`null` bedeutet „nicht gesetzt".

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `zeitzone` | Text | IANA-Zone, Default `Europe/Berlin`. Tagesgrenzen und Zeitstempel ohne Offset. |
| `pauschale_minuten` | Objekt `mail`/`chat`/`dokument` → int > 0 | Zeitansatz je Spur ohne Dauer. Fehlt der Typ → Einheit in `ohne_zeitwert`. |
| `mail_pauschale_minuten` | int > 0 | Alt-Schlüssel = `pauschale_minuten.mail`; beide in derselben Datei = Fehler. |
| `zeichen_pro_stunde` | int > 0 | Textbudget `text_max_zeichen = max(40, ⌈minuten / 60 × wert⌉)`. |
| `tageshoechstminuten` | int > 0 | Default 1440. |
| `verwerfen` | Objekt | `absender_muster`, `betreff_praefixe`, `benachrichtigung_absender` (Listen), `mindestminuten` (int > 0, Default 1), `stichworte` (Liste). |
| `intern_stichworte` | Liste Text | Betreff-Stichwörter (ganzes Wort, Groß-/Kleinschreibung egal) für die Klasse `intern`. |
| `intern_az` | Text | Sammelakte für interne Zeit; ohne Wert bleiben interne Einträge ohne Az. |
| `sperrwoerter_mandant` | Liste Text | Wörter, die aus den Stichworten mandantensichtbarer Einträge entfernt werden (`hinweise[]`). |
| `taetigkeitsarten` | Liste Text | erlaubte Tätigkeitsarten (Actaport `taetigkeitsart`). |
| `taetigkeitsart_regeln` | Liste `{quelle_typ?, stichwort?, taetigkeitsart}` | erste passende Regel gewinnt; Ergebnis muss in `taetigkeitsarten` stehen, sonst Lücke. |
| `actaport_benutzer_id` | UUID | nur für den Actaport-Export nötig. |
| `mandate` | Objekt `az → Vorgaben` | `abrechnung` (`stunden` \| `pauschal` \| `rvg` \| `kulanz`, Default `stunden`), `sammelzeit_verboten` (bool), `stundensatz` (int > 0, Euro), `actaport_akte` (`{laufendeNummer, bezugsJahr}`), `actaport_mandant_id` (int). |

Muster (`absender_muster`, `benachrichtigung_absender`) verstehen `*` und `?`
als Platzhalter, Groß-/Kleinschreibung egal (z. B. `noreply@*`,
`*@newsletter.example`). Default von `betreff_praefixe`: „Automatische
Antwort:", „Lesebestätigung:", „Abwesenheitsnotiz:", „Zustellbestätigung:",
„Unzustellbar:" — eine gesetzte Liste ersetzt den Default.

**Zeitfenster.** `--von`/`--bis` sind Kalendertage in `zeitzone`; intern ein
halboffenes UTC-Intervall `[von 00:00, bis+1 00:00)`. Ein Tag hat dabei 23,
24 oder 25 Stunden (Zeitumstellung, sommerzeitfest über `zoneinfo`).
Maßgeblich ist `start` bzw. `zeitstempel` der Spur.

## Phase 2 · erfassung (Quellen)

Jede Datei hat genau ein Wurzelfeld. Jede Spur erhält die ID
`<quelle_typ>-<index>` (Index in ihrer Datei). Zeitstempel sind ISO 8601;
ohne Offset gelten sie als Ortszeit in `zeitzone`. `ende` ≤ `start` ist ein
Eingabefehler.

**Zeitumstellung.** Dauern, Vergleiche und Überlappungen werden in UTC
gerechnet — nie als Wanduhr-Differenz. Ein Termin 01:30–03:30 ohne Offset
dauert am Frühjahrs-Umstellungstag 60, am Herbst-Umstellungstag 180
Minuten. Eine Ortszeit ohne Offset, die es nicht gibt (Frühjahrslücke,
z. B. 02:30) oder die doppelt vorkommt (Herbst, 02:00–02:59), wird
deterministisch mit `fold=0` gelesen (Offset *vor* der Umstellung) und als
`hinweise[]`-Eintrag gemeldet: `{"typ": "ortszeit_nicht_vorhanden" |
"ortszeit_mehrdeutig", "spur", "feld", "wert", "hinweis"}`. Mit Offset gibt
es keine Mehrdeutigkeit und keinen Hinweis. Felder für Inhalte gibt es nicht — ein unbekanntes Feld ist ein
Eingabefehler (Exit 2).

| Flag / Wurzel | `quelle_typ` | Pflichtfelder | optional | Zeit |
|---|---|---|---|---|
| `--termine` / `termine` | `kalender` | `betreff`, `start`, `ende` | `teilnehmer` (Liste), `ort`, `privat` (bool) | start/ende |
| `--mails` / `mails` | `mail` | `zeitstempel`, `betreff` (darf leer sein), `richtung` (`eingehend` \| `ausgehend`) | `absender`, `empfaenger` (Liste), `ordner` (`gesendet` \| `abgelegt` \| `posteingang`), `automatisch` (bool), `newsletter` (bool), `anhaenge` (int ≥ 0) | Pauschale |
| `--chats` / `chats` | `chat` | `zeitstempel`, `teilnehmer` (Liste, nicht leer) | `betreff`, `kanal` (Ersatz-Betreff), `anzahl_nachrichten` (int ≥ 0) | Pauschale |
| `--anrufe` / `anrufe` | `anruf` | `start`, `ende`, `gegenstelle`, `richtung` | — | start/ende |
| `--dokumente` / `dokumente` | `dokument` | `zeitstempel`, `dateiname` | `pfad`, `aktion` (`erstellt` \| `bearbeitet`) | Pauschale |
| `--aktivitaeten` / `aktivitaeten` | `aktivitaet` | `start`, `ende`, `titel` | `anwendung` | start/ende |

Beispiele: [`beispiel-termine.json`](beispiel-termine.json),
[`beispiel-mails.json`](beispiel-mails.json),
[`beispiel-chats.json`](beispiel-chats.json),
[`beispiel-anrufe.json`](beispiel-anrufe.json),
[`beispiel-dokumente.json`](beispiel-dokumente.json),
[`beispiel-aktivitaeten.json`](beispiel-aktivitaeten.json).

### M365-Mapping (Microsoft Graph, ohne Vollständigkeitsanspruch)

Die Dateien sind ein **Metadaten-Abzug**, kein Voll-Export. Sie entstehen über
[`kontext-sync`](../../kontext-sync/SKILL.md) (Microsoft-365-MCP-Konnektor,
D11a) oder als manueller Export.

| Feld | MS-Graph-Quelle |
|---|---|
| `termine[].betreff` / `start` / `ende` | Event `subject` / `start.dateTime` / `end.dateTime` (mit `timeZone`) |
| `termine[].teilnehmer` / `ort` | Event `attendees[].emailAddress.name` / `location.displayName` |
| `termine[].privat` | Event `sensitivity` = `private` |
| `mails[].zeitstempel` | Message `sentDateTime` / `receivedDateTime` |
| `mails[].betreff` / `absender` / `empfaenger` | Message `subject` / `from.emailAddress.name` / `toRecipients[].emailAddress.address` |
| `mails[].richtung` | abgeleitet: eigener Tenant = `from` → `ausgehend`, sonst `eingehend` |
| `mails[].ordner` | Ordner der Message (`parentFolderId` → Gesendete Elemente / Ablage / Posteingang) |
| `mails[].anhaenge` | Anzahl `attachments` (nur Zahl, keine Anhänge selbst) |
| `mails[].automatisch` | abgeleitet aus Kopfzeilen wie `Auto-Submitted` |
| `chats[].zeitstempel` | Teams chatMessage `createdDateTime` (letzte Nachricht des Abschnitts) |
| `chats[].teilnehmer` / `betreff` | Teams chat `members[].displayName` / chat `topic` (bzw. Kanalname) |
| `chats[].anzahl_nachrichten` | Anzahl chatMessages im Abschnitt (nur Zahl, keine Texte) |
| `anrufe[].start` / `ende` | callRecord `startDateTime` / `endDateTime` |
| `anrufe[].gegenstelle` / `richtung` | callRecord `participants` (Anzeigename/Nummer der Gegenseite) / Organisator = eigener Tenant → `ausgehend` |
| `dokumente[].zeitstempel` / `dateiname` / `pfad` | OneDrive/SharePoint driveItem `lastModifiedDateTime` / `name` / `parentReference.path` |
| `dokumente[].aktion` | `createdDateTime` = `lastModifiedDateTime` → `erstellt`, sonst `bearbeitet` |
| `aktivitaeten[]` | keine Graph-Quelle; manueller Export oder lokales Werkzeug der Kanzlei |

**Bewusst KEINE Inhalte** (PII-Minimierung, § 203 StGB / DSGVO): keine
Mail-Bodies, keine Chattexte, keine Dateiinhalte. Ein Zeitwert wird nie aus
Inhalten geschätzt.

## Phase 3 · bereinigung

Feste Prüfreihenfolge; die erste zutreffende Prüfung bestimmt den Grundcode.
Ausgabe `stufen.bereinigung`: `behalten: [ids]`, `verworfen: [{id, grund,
detail}]` (bei Dubletten zusätzlich `dublette_von`). `verworfen[]` steht
zusätzlich auf oberster Ebene des Reports.

| # | Grundcode | gilt für | Bedingung |
|---|---|---|---|
| 1 | `ausserhalb_zeitfenster` | alle | Zeitpunkt außerhalb `--von`/`--bis` |
| 2 | `privat` | kalender | `privat: true` |
| 3 | `dublette` | alle | gleiche Quelle, gleiche Minute (UTC), gleicher normalisierter Betreff, gleiche Gegenseite — die erste Spur bleibt |
| 4 | `newsletter` | mail | `newsletter: true` oder Absender passt `verwerfen.absender_muster` |
| 5 | `automatisch` | mail / alle mit Betreff | `automatisch: true` (mail) oder Betreff beginnt mit `verwerfen.betreff_praefixe` |
| 6 | `benachrichtigung` | mail | Absender passt `verwerfen.benachrichtigung_absender` |
| 7 | `kein_inhalt` | mail, chat | Mail: Betreff leer und keine Anhänge; Chat: `anzahl_nachrichten: 0` |
| 8 | `kurz` | kalender, anruf, aktivitaet | aufgerundete Dauer < `verwerfen.mindestminuten` |
| 9 | `beilaeufig` | alle | Betreff enthält ein Wort aus `verwerfen.stichworte` |

Normalisierter Betreff: Präfixe `AW:`/`RE:`/`WG:`/`FW:`/`Fwd:` (auch
mehrfach) entfernt, Whitespace kollabiert, casefold. Gegenseite:
sortierte Teilnehmer (kalender, chat), Absender + Empfänger (mail),
Gegenstelle (anruf), Pfad (dokument), Anwendung (aktivitaet). Typischer
Dublettenfall: dieselbe Mail in `gesendet` und `abgelegt`.

## Phase 4 · einheiten

`mail` und `chat`: gleicher Ortstag + gleicher normalisierter Betreff
(Thread) → eine Einheit. `kalender`, `anruf`, `aktivitaet`, `dokument`: je
Spur eine Einheit. Eine Mail/ein Chat ohne Betreff wird nie gruppiert.

```json
{ "id": "E7", "datum": "2026-07-06", "spuren": ["mail-0", "mail-4"],
  "betreff": "…", "quelle_typen": ["mail"], "klasse_vorlaeufig": "mandat" }
```

IDs `E1`, `E2`, … in Eingabereihenfolge (Quellen in der Reihenfolge der
Tabelle oben, darin nach Index). `klasse_vorlaeufig` = `intern`, wenn ein
`intern_stichworte`-Wort in einem Betreff der Einheit steht, sonst `mandat`.

## Phase 5 · zuordnung

Je Einheit `core/calc/zuordnung.finde_kandidaten()` gegen
`kontext/mandate/*.md`. Text: Betreffe (Feld `betreff`), Absender
(`absender_name`), Teilnehmer/Empfänger/Gegenstelle/Pfad (`textauszug`).
Zuordnungsstatus wie bisher: genau ein `treffer` → `eindeutig`; mehrere
`treffer` oder nur `moeglicher_treffer` (Z2N/Z3/Z4) → `mehrdeutig`; keiner →
`nicht_zuordenbar`. Z2N trägt nie allein einen Vorschlag. Z0 sucht nur in
`betreff`, `textauszug` und (Dokumente) `pfade`; `absender_name` geht nur in
Z1–Z4 ein. Ein Az-Treffer (Z0) zählt nur an einer Token-Grenze (symmetrisch,
Datum als Ausnahme); verkettete Aktenzeichen wie „2026-001-2026-002" treffen
keine der beiden Akten. Das Feld `pfad` der Dokumente geht für Z0
segmentweise ein (Ordner „…/2026-001/01 Schriftsätze" trifft), für die
übrigen Stufen unverändert als Text (Details: Entscheidung 17 und
`core/calc/zuordnung/az.py`).

Route je Einheit (genau eine, in dieser Reihenfolge geprüft):

| Route | Bedingung | `az` |
|---|---|---|
| `abrechenbar` | eindeutig, Vorgabe `abrechnung: stunden` (Default) | Treffer |
| `mandat_erfasst` | eindeutig, Vorgabe `pauschal` \| `rvg` \| `kulanz` (Zeit erfasst, abrechenbar 0) | Treffer |
| `unbekanntes_az` | nicht eindeutig und eine Az-Angabe im Text ohne passendes Mandat | `null` |
| `intern` | Klasse `intern` und `nicht_zuordenbar` | `intern_az` oder `null` |
| `offen` | sonst (mehrdeutig oder nicht zuordenbar) | `null` |

**Az-Angabe**: ein ausdrücklicher Marker „Az.", „Az:" oder „Aktenzeichen" mit
nachfolgender, mit einer Ziffer beginnender Zeichenkette
(`core/calc/zuordnung/az.py`, `unbekannte_az_angaben()`). Folgt auf den Marker
ein bekanntes Aktenzeichen, ist die Angabe bekannt. Ziffernfolgen ohne Marker
(Datum, Telefonnummer) gelten nie als Aktenzeichen.

**Sammelzeit-Verbot**: Hat das eindeutig zugeordnete Mandat
`sammelzeit_verboten: true`, wird eine Mehr-Spuren-Einheit hier in
Einzeleinheiten je Spur geteilt (`E7a`, `E7b`, … mit `geteilt_aus: "E7"`).
`stufen.einheiten` bleibt unverändert.

Eintrag in `stufen.zuordnung`: `{einheit, datum, spuren, betreff,
zuordnung_status, az, route, zuordnung, kandidaten, unbekannte_az,
abrechnung?, geteilt_aus?}`.

## Phase 6 · zeiten

Genau einmal je (ggf. geteilter) Einheit:

- `intervall_minuten` = Vereinigung der start/ende-Intervalle ihrer Spuren
  (Überlappungen innerhalb der Einheit zählen einmal; angebrochene Minute
  aufgerundet).
- `pauschal_minuten` = Summe der Pauschalen der Spuren ohne Dauer.
- `minuten` = Summe beider; fehlt eine nötige Pauschale, ist `minuten: null`
  und `fehlende_pauschale` nennt die Typen.
- **Tagesprüfung** (je Ortstag, über alle Einheiten mit Minuten): Summe >
  `tageshoechstminuten` → nur Einheiten der Route `intern` werden gekürzt,
  absteigend nach Minuten, je höchstens bis auf 1 Minute (`kuerzung:
  {vorher, nachher}`). Bleibt die Summe darüber → Warnung
  `tageshoechstwert_ueberschritten`; abrechenbare Zeit bleibt unverändert.
- `abrechenbar_minuten` = `minuten` bei `abrechenbar`, `0` bei
  `mandat_erfasst`/`intern`, sonst `null`.
- `text_max_zeichen` (nur mit `zeichen_pro_stunde`) — nach der Kürzung
  berechnet: der Text folgt der Zeit.
- `sichtbarkeit` = `mandant` bei `abrechenbar`/`mandat_erfasst`, sonst
  `intern`. Für `mandant` werden `sperrwoerter_mandant` aus den Stichworten
  entfernt (Hinweis `sperrwort_entfernt`).
- `stichworte` = Fakten aus den Metadaten (Betreff, Ort, Teilnehmerzahl,
  Richtung, Gegenstelle, Dateiname, Anwendung) — nichts Formuliertes.
- `taetigkeitsart` aus `taetigkeitsart_regeln`; kein Treffer oder nicht in
  `taetigkeitsarten` → `null` + Hinweis `taetigkeitsart_luecke`. Nutzt die
  Kanzlei keine Tätigkeitsarten (beide Schlüssel ungesetzt), bleibt das Feld
  `null` ohne Hinweis.
- **Überlappung**: schneiden sich Zeiträume zweier Einheiten, deren Akten
  verschieden oder (noch) unbekannt sind → Warnung `ueberlappung`.

## Phase 7 · Report (`vorschlagen`)

Vollständiges Beispiel: [`beispiel-report.json`](beispiel-report.json).

```json
{
  "meta": { "erzeugt_von": "…", "modus": "vorschlagen", "quellen": { … },
            "config": { … }, "config_herkunft": { … }, "zeitfenster": { … },
            "mandat_warnungen": [], "deterministik": "…" },
  "stufen": { "erfassung": { "spuren": [ … ] }, "bereinigung": { … },
              "einheiten": [ … ], "zuordnung": [ … ], "zeiten": [ … ] },
  "vorschlaege": [
    { "einheit": "E1", "az": "2026-001", "route": "abrechenbar",
      "sichtbarkeit": "mandant", "minuten": 45, "abrechenbar_minuten": 45,
      "text_max_zeichen": 450, "taetigkeitsart": "Besprechung",
      "leistung": { "datum": "2026-07-06", "az": "2026-001", "minuten": null,
                    "start": "…", "ende": "…", "stichworte": [ … ], "quelle": "kalender" },
      "belege": { "spuren": ["kalender-0"], "zuordnung": { "stufe": "Z0", … } },
      "status": "zu_bestaetigen" }
  ],
  "offen": [ { "einheit": "…", "zuordnung_status": "mehrdeutig", "kandidaten": [ … ], … } ],
  "unbekanntes_az": [ { "einheit": "…", "az_angaben": ["2026-017"], … } ],
  "ohne_zeitwert": [ { "einheit": "…", "route": "…", "fehlende_pauschale": ["dokument"], … } ],
  "verworfen": [ { "id": "mail-3", "grund": "dublette", "dublette_von": "mail-0", … } ],
  "warnungen": [ … ], "hinweise": [ … ],
  "summen": { "je_az": { … }, "abrechenbar_je_az": { … }, "je_route": { … },
              "je_tag": { … }, "minuten_gesamt": 0 },
  "zaehler": { "anzahl_roh": 0, "anzahl_in_einheiten": 0, "anzahl_verworfen": 0,
               "invariante_roh_gleich_einheiten_plus_verworfen": true, … }
}
```

Jede (ggf. geteilte) Einheit steht in genau einem Kanal: ohne Minuten →
`ohne_zeitwert`; sonst nach Route `vorschlaege` (abrechenbar / mandat_erfasst
/ intern), `unbekanntes_az` oder `offen`.

**`leistung`** ist ein fertiger `taetigkeitstext-rvg`-Eintrag. Ein Termin, der
allein eine Einheit bildet und nicht gekürzt wurde, trägt wie bisher
`start`/`ende` (`minuten: null`) — sofern der Abnehmer daraus exakt dieselbe
Minutenzahl errechnet; sonst trägt der Eintrag `minuten` (`start`/`ende:
null`). `quelle` ist der Typ der ersten Spur. Ein interner Eintrag ohne
`intern_az` hat `az: null` und landet beim Abnehmer in `ohne_az[]`.

**`summen`**: `je_az`/`abrechenbar_je_az` nur über Vorschläge mit `az`;
`je_route` und `je_tag` über alle Einheiten mit Minuten. Jeder Zahlen-/
Datums-/Zuordnungswert stammt aus dem Executor (P3).

## Phase 8 · export (`--modus export`)

Eingabe [`beispiel-bestaetigt.json`](beispiel-bestaetigt.json) — von Claude
nach Bestätigung durch die Kanzlei geschrieben:

```json
{ "eintraege": [
  { "einheit": "E1", "az": "2026-001", "datum": "2026-07-06", "minuten": 45,
    "abrechenbar_minuten": 45, "taetigkeitsart": "Besprechung",
    "text": "Besprechung mit der Mandantin zum Sachstand des Verfahrens",
    "start": "2026-07-06T09:00:00", "text_max_zeichen": 450 } ] }
```

| Feld | Pflicht | Prüfung |
|---|---|---|
| `einheit` | ja | nicht-leerer Text |
| `az` | ja | Text oder `null` |
| `datum` | ja | `JJJJ-MM-TT` |
| `minuten` | ja | int > 0 |
| `abrechenbar_minuten` | ja | int, 0 … `minuten` |
| `taetigkeitsart` | ja | Text oder `null` |
| `text` | ja | nicht leer; länger als `text_max_zeichen` → Warnung `text_zu_lang`, kein Abbruch |
| `start` | nein | ISO 8601 (ohne Offset = `zeitzone`); liegt er nicht auf `datum` → Warnung |
| `text_max_zeichen` | nein | int > 0 (aus dem Vorschlag übernommen) |

Ausgaben in `--ausgabe-verzeichnis` (wird angelegt):

- **`zeiterfassung.csv`** — UTF-8 mit BOM, Trennzeichen `;`, Zeilenende CRLF,
  Felder mit `;`, `"` oder Zeilenumbruch in `"…"` (verdoppelte `"`). Kopf:
  `datum;az;minuten;abrechenbar_minuten;taetigkeitsart;text;einheit`. Datum
  ISO `JJJJ-MM-TT`; Minuten als ganze Zahlen (keine Dezimalstellen, kein
  Tausendertrenner); `az`/`taetigkeitsart` ohne Wert = leeres Feld.
  Schutz vor Formel-Injection: Textzellen (`az`, `taetigkeitsart`, `text`,
  `einheit`), die mit `=`, `+`, `-`, `@`, Tab oder CR beginnen, bekommen ein
  vorangestelltes `'`.
- **`actaport-aufwaende.json`** — `{"aufwaende": [{"einheit", "akte":
  {"laufendeNummer", "bezugsJahr"}, "start_vorgabe", "request": {…}}],
  "luecken": [{"einheit",
  "az", "grund"}]}`. `request` folgt Actaport `VerguetungspositionAufwandRequest`:
  `start`, `ende` (ISO date-time mit Offset), `benutzer: {id}`, `erfasst`
  (= minuten), `abrechenbar` (= abrechenbar_minuten), `taetigkeit` (= text),
  `taetigkeitsart` (wenn gesetzt), `stundensatz` und `mandant: {id}` nur aus
  den Mandats-Vorgaben. `start` = mitgegebener Start, sonst `datum` 09:00
  Ortszeit — dann steht neben `request` `"start_vorgabe": true` (sonst
  `false`), damit die Kanzlei den gesetzten Standardstart erkennt; im
  Request selbst gibt es das Feld nicht. `ende` = `start` + `minuten` in
  echten Minuten (über die Zeitumstellung hinweg in UTC gerechnet),
  dargestellt im Offset bzw. in der Zone von `start`. Akte aus
  `mandate[az].actaport_akte`, sonst aus einem Az im Format `<Nummer>/<Jahr>`;
  sonst → `luecken` (nie geraten). Ohne `actaport_benutzer_id` landen alle
  Einträge in `luecken`; das CSV entsteht trotzdem.

Der Export-Report (stdout/`--output`, Beispiel
[`beispiel-export-report.json`](beispiel-export-report.json)) nennt die
Dateien, Anzahlen, Lücken, `warnungen[]` (`text_zu_lang`,
`start_datum_abweichend`, mit `--report` zusätzlich
`abweichung_vom_vorschlag` `{einheit, feld, vorher, nachher}` und
`einheit_nicht_im_vorschlag`) und `hinweise[]` (`ortszeit_*` für einen
`start` ohne Offset in Lücke/Doppelung, mit `einheit` statt `spur`).
**Kein Upload, kein Netzwerk.**

## Entscheidungen bei Lücken der Vorgabe

Wo der Auftrag offen oder widersprüchlich war, wurde konservativ entschieden:

1. **Mail-`absender` bleibt optional** — bisherige Validierung bleibt gültig
   (bestehende Dateien laufen weiter), obwohl die Quellen-Tabelle ihn als
   Pflicht führt.
2. **Mail-`betreff` darf leer sein** (bisher Eingabefehler) — sonst könnte der
   Grundcode `kein_inhalt` nie greifen. Das Feld selbst bleibt Pflicht.
3. **Az-Erkennung**: `core/calc/zuordnung/az.py` hatte nur den Abgleich
   bekannter Aktenzeichen, keine Mustererkennung. Neu ist
   `unbekannte_az_angaben()`, die nur Angaben mit ausdrücklichem Marker
   meldet (keine Deutung freier Ziffernfolgen).
4. **Routen-Vorrang**: eindeutig > `unbekanntes_az` > `intern` > `offen`.
   `intern` nur bei `nicht_zuordenbar`; eine mehrdeutige Einheit mit
   Intern-Stichwort bleibt `offen` (Rückfrage statt stiller Einordnung).
5. **`ohne_zeitwert` hat Vorrang** vor den Routen-Kanälen, damit jede Einheit
   in genau einem Kanal steht; die Route bleibt im Eintrag sichtbar.
6. **`mindestminuten`** wird gegen die aufgerundete Dauer geprüft; der
   Default 1 verwirft damit nichts (bisheriges Verhalten).
7. **`betreff_praefixe`** gelten für jede Spur mit Betreff, eine gesetzte
   Liste ersetzt den Default. `verwerfen.stichworte`, `absender_muster` und
   `benachrichtigung_absender` sind ohne Config leer (keine geratenen Regeln).
8. **Kürzung** nie unter 1 Minute — eine gekürzte interne Einheit bleibt
   sichtbar und für `taetigkeitstext-rvg` gültig.
9. **Tätigkeitsart-Lücke** nur, wenn die Kanzlei Tätigkeitsarten nutzt.
10. **Thread-Gruppierung** fasst `mail` und `chat` gemeinsam (gleicher Tag,
    gleicher Betreff); Chats ohne `betreff` nutzen `kanal`.
11. **Überlappung** warnt auch, wenn eine oder beide Akten unbekannt sind;
    der Typ heißt jetzt `ueberlappung` (bisher `termin_ueberlappung`), weil
    auch Anrufe und Aktivitäten Zeiträume haben.
12. **Report-Kanäle**: `mehrdeutig[]`/`nicht_zuordenbar[]` sind in `offen[]`
    aufgegangen (Feld `zuordnung_status`); `meta.mail_pauschale_minuten` ist
    durch `meta.config` ersetzt.
13. **Export**: `aufwaende[].einheit` zusätzlich (Rückverfolgbarkeit);
    `az: null` erlaubt (→ Lücke); optional `text_max_zeichen` im Eintrag;
    mehrere Einträge ohne `start` am selben Tag beginnen alle um 09:00.
14. **`--bis-stufe`** ist zusätzlich eingeführt, damit Prinzip 1
    (eingefrorene Stufen) über die CLI prüfbar ist.
15. **Ortszeit in Lücke/Doppelung** wird mit `fold=0` aufgelöst (Offset vor
    der Umstellung) und gemeldet, nicht als Fehler abgewiesen — die Kanzlei
    soll den Rest des Laufs sehen.
16. **`ende` im Export** steht im Offset von `start`: bei `start` mit festem
    Offset (z. B. `Z`) bleibt dieser, bei `start` ohne Offset die Zone.
17. **Az-Token-Grenze und Pfade** (Z0 und `unbekannte_az_angaben`). Das
    Aktenzeichen zählt nur an einer **Token-Grenze**, vorn und hinten gleich:
    Direkt davor oder dahinter darf kein Buchstabe und keine Ziffer stehen
    (der Unterstrich ist ein Trenner), und ein Verbindungszeichen (`-`, `/`,
    `.`, `\`; `–` und `‑` gelten als `-`) mit einer Ziffer auf der anderen
    Seite setzt das Aktenzeichen fort. **Einzige Ausnahme ist ein Datum**
    `JJJJ-MM-TT`, `JJJJMMTT` oder `TT.MM.JJJJ` (gültige Monats-/Tagesbereiche)
    auf der anderen Seite des Verbindungszeichens — vorn wie hinten; die
    Datumsprüfung geht der Fortsetzungsregel vor („2026-001.06.07.2026" ist
    keine Unterakte „2026-001.06"). Treffer für „2026-001": „Az. 2026-001,
    Frist", „(2026-001).", „Klage-2026-001.pdf", „2026-001-Klageschrift.docx",
    „2026-001.docx", „Entwurf_2026-001_v2", „2026-07-06-2026-001-Klage.docx",
    „20260706-2026-001.docx", „2026-001-2026-07-06 Schreiben.pdf",
    „06.07.2026-2026-001 Klage.docx", „06.07.2026_2026-001.docx",
    „2026-001-06.07.2026 Schreiben.pdf". **Kein Treffer** (fällt auf
    schwächere Stufen bzw. offen zurück): „2026-0012", „X2026-001",
    „2026-001v2.docx" (Buchstabe direkt dahinter; ebenso „123/26K01" für
    „123/26"), ungültige Daten („32.07.2026-2026-001", „06.13.2026-2026-001"),
    Unterakten wie „2026-001-2", „2026-001/26", „2026-001.2", „AW: 2026-001/1
    Rückfrage", verkettete Aktenzeichen wie „2026-001/2026-002" oder
    „2026-001-2026-002" (für **beide** Akten kein Treffer — nie falsch
    eindeutig) sowie Zahlenfolgen wie „1-2026-001", „06/12/2026" (für
    „12/2026") und Zahlen-Ordner im Fließtext („Mandate/2026/2026-001").
    Buchstaben-Zusätze („2026-001-A", „2026-001/A", „A-2026-001") treffen das
    Stamm-Aktenzeichen; sind Stamm und Unterakte beide als Mandat angelegt,
    ergibt das zwei Treffer = mehrdeutig. **Ablagepfade** (`Dokument.pfade`,
    `az_gefunden_in_pfad`) werden an `/` und `\` in Segmente geteilt: Ein
    Segment trifft, wenn es dem Aktenzeichen genau gleich ist oder die
    Token-Regel trifft („/drive/root:/Mandate/2026/2026-001/01 Schriftsätze"
    und „Akten\\2026-001\\01 Schriftsätze" gleichermaßen). Ein Aktenzeichen
    mit eigenem `/` („123/26") wird über aufeinanderfolgende Segmente gesucht;
    ein solches Fenster zählt nicht, wenn direkt davor oder dahinter ein rein
    numerisches Segment steht („…/2025/12/26" ist kein „12/26"). Ein Ordner
    „2026-001-2026-002" trifft keine der beiden Akten. Windows-Ordner können
    kein `/` enthalten; „123_26" trifft „123/26" bewusst nicht. Dokumente
    geben `pfad` für Z0 als Pfad weiter, für die übrigen Stufen unverändert
    als Text. `unbekannte_az_angaben`: Eine Angabe nach „Az."/„Aktenzeichen"
    gilt nur als bekannt, wenn sie nach dieser Regel ein bekanntes
    Aktenzeichen enthält. Verkettete Angaben („Az. 2026-001/2026-002", „Az.
    2026/2026-001") werden deshalb als unbekannte Angabe gemeldet — die
    Kanzlei klärt sie. Begründung: Die Grenze ist symmetrisch, weil verkettete
    Aktenzeichen sonst falsch eindeutig auf das hintere Aktenzeichen fielen;
    Datumsangaben sind die einzige Ausnahme, weil sie in Dateinamen üblich und
    nie Aktenzeichen sind; Ordner werden über die Pfadsegmente erkannt, nicht
    über den Fließtext.
18. **`--report`** vergleicht gegen die Kanäle `vorschlaege`, `offen` und
    `unbekanntes_az` (dort steht ein Minutenwert); eine bestätigte Einheit,
    die im Report fehlt, ergibt `einheit_nicht_im_vorschlag`.

## Beispieldateien (Golden Files, nie handeditiert)

`beispiel-report.json`, `beispiel-leistungen.json`, `beispiel-export/` und
`beispiel-export-report.json` werden per Executor erzeugt;
`beispiel-bestaetigt.json` enthält die Vorschläge mit erfundenen,
bestätigten Texten. Sync-Tests
(`tests/test_passive_zeiterfassung_beispiel_sync.py`) halten alles gegen den
aktuellen Code. Neu erzeugen (aus dem Repo-Wurzelverzeichnis):

```bash
S=plugins/legal-ops/skills/passive-zeiterfassung
python3 $S/executor.py \
  --termine $S/schema/beispiel-termine.json --mails $S/schema/beispiel-mails.json \
  --chats $S/schema/beispiel-chats.json --anrufe $S/schema/beispiel-anrufe.json \
  --dokumente $S/schema/beispiel-dokumente.json \
  --aktivitaeten $S/schema/beispiel-aktivitaeten.json \
  --config-kanzlei $S/schema/beispiel-config-kanzlei.json \
  --config-team $S/schema/beispiel-config-team.json \
  --config-person $S/schema/beispiel-config-person.json \
  --von 2026-07-06 --bis 2026-07-08 \
  --kontext plugins/legal-ops/core/context/beispiel-kontext \
  --output $S/schema/beispiel-report.json
python3 $S/executor.py --modus export --bestaetigt $S/schema/beispiel-bestaetigt.json \
  --report $S/schema/beispiel-report.json \
  --ausgabe-verzeichnis $S/schema/beispiel-export \
  --config-kanzlei $S/schema/beispiel-config-kanzlei.json \
  --config-team $S/schema/beispiel-config-team.json \
  --config-person $S/schema/beispiel-config-person.json \
  --output $S/schema/beispiel-export-report.json
```

`beispiel-leistungen.json` = `{"eintraege": [leistung je Vorschlag],
"config": {"takt_minuten": null}}`.
