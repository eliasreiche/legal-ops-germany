"""zuordnung.az — Aktenzeichen-Normalisierung und -Suche (P3-Bibliothek).

Stufe Z0 der E-Mail-Akten-Zuordnung (siehe `zuordnung.py`, sicherste Stufe):
Das eigene Aktenzeichen eines Mandats kommt wörtlich (nach Normalisierung)
im Betreff oder Textauszug vor bzw. als Ordner in `Dokument.pfade`. Der
Absender geht nur in Z1–Z4 ein, nie in Z0.

## Normalisierung

Mehrfach-Whitespace wird zu einem einzigen Leerzeichen kollabiert,
führende/folgende Leerzeichen entfernt. Groß-/Kleinschreibung bleibt
erhalten — Aktenzeichen sind i. d. R. schreibweisentreu (z. B. "2026-001",
"12 O 345/26 K01").

## Token-Grenze (`az_gefunden_in_text`)

Das Aktenzeichen zählt nur an einer **Token-Grenze**, vorn und hinten
gleich: Direkt davor oder dahinter darf kein Buchstabe und keine Ziffer
stehen (der Unterstrich ist ein Trenner), und ein Verbindungszeichen (`-`,
`/`, `.`, `\\`; `–` und `‑` gelten als `-`) mit einer Ziffer auf der anderen
Seite setzt das Aktenzeichen fort. **Einzige Ausnahme ist ein Datum**
`JJJJ-MM-TT`, `JJJJMMTT` oder `TT.MM.JJJJ` (gültige Monats-/Tagesbereiche)
auf der anderen Seite des Verbindungszeichens — vorn wie hinten.
Treffer für „2026-001": „Az. 2026-001, Frist", „(2026-001).",
„Klage-2026-001.pdf", „2026-001-Klageschrift.docx", „2026-001.docx",
„Entwurf_2026-001_v2", „2026-07-06-2026-001-Klage.docx",
„20260706-2026-001.docx", „2026-001-2026-07-06 Schreiben.pdf",
„06.07.2026-2026-001 Klage.docx", „2026-001.06.07.2026". **Kein
Treffer** (fällt auf schwächere Stufen bzw. offen zurück): „2026-0012",
„X2026-001", „2026-001v2.docx" (Buchstabe direkt dahinter; ebenso
„123/26K01" für „123/26"), ungültige Daten („32.07.2026-2026-001"),
Unterakten wie „2026-001-2", „2026-001/26", „2026-001.2", „AW: 2026-001/1 Rückfrage", verkettete Aktenzeichen wie
„2026-001/2026-002" oder „2026-001-2026-002" (für **beide** Akten kein
Treffer — nie falsch eindeutig) sowie Zahlenfolgen wie „1-2026-001",
„06/12/2026" (für „12/2026") und Zahlen-Ordner im Fließtext
(„Mandate/2026/2026-001"). Buchstaben-Zusätze („2026-001-A", „2026-001/A",
„A-2026-001") treffen das Stamm-Aktenzeichen; sind Stamm und Unterakte beide
als Mandat angelegt, ergibt das zwei Treffer = mehrdeutig.

## Pfade (`az_gefunden_in_pfad`)

**Ablagepfade** (`Dokument.pfade`, `az_gefunden_in_pfad`) werden an `/` und
`\\` in Segmente geteilt: Ein Segment trifft, wenn es dem Aktenzeichen genau
gleich ist oder die Token-Regel trifft
(„/drive/root:/Mandate/2026/2026-001/01 Schriftsätze" und
„Akten\\2026-001\\01 Schriftsätze" gleichermaßen). Ein Aktenzeichen mit
eigenem `/` („123/26") wird über aufeinanderfolgende Segmente gesucht; ein
solches Fenster zählt nicht, wenn direkt davor oder dahinter ein rein
numerisches Segment steht („…/2025/12/26" ist kein „12/26"). Ein Ordner
„2026-001-2026-002" trifft keine der beiden Akten. Windows-Ordner können
kein `/` enthalten; „123_26" trifft „123/26" bewusst nicht.

`unbekannte_az_angaben`: Eine Angabe nach „Az."/„Aktenzeichen" gilt nur als
bekannt, wenn sie nach dieser Regel ein bekanntes Aktenzeichen enthält.
Verkettete Angaben („Az. 2026-001/2026-002", „Az. 2026/2026-001") werden
deshalb als unbekannte Angabe gemeldet — die Kanzlei klärt sie.

## Wiederverwendungs-Entscheidung (Az-Regex)

`plugins/legal-ops/skills/aktenkopf-extraktor/executor.py` normalisiert
Aktenzeichen für seinen Provenienz-Abgleich bereits mit demselben Muster
(dortige `_kanon_ziel(wert, "aktenzeichen")` → `_ws_collapse`: Whitespace
kollabieren). Diese Funktion wird hier **bewusst nicht importiert**,
sondern eigenständig nachgebildet: `core/calc/` darf nicht von
`plugins/legal-ops/skills/*` abhängen (umgekehrte Abhängigkeitsrichtung,
siehe `core/calc/README.md` — Rechner liegen unterhalb der Skills, nie
umgekehrt) und `_ws_collapse` ist dort eine private, nicht für
Fremdnutzung vorgesehene Modulfunktion eines Skill-Executors, kein Teil
einer wiederverwendbaren Bibliothek. Das Muster selbst (Whitespace-
Kollabierung) ist mit zwei Codezeilen trivial und wird hier 1:1
übernommen — siehe Abschlussbericht der Implementierung für die
Begründung dieser Entscheidung.
"""
from __future__ import annotations

import re

_WHITESPACE_RE = re.compile(r"\s+")
# Gedankenstrich (U+2013) und geschützter Bindestrich (U+2011) gelten als `-`.
_STRICH_TABELLE = str.maketrans({"\u2013": "-", "\u2011": "-"})
# Verbindungszeichen: mit einer Ziffer auf der anderen Seite setzen sie ein
# Aktenzeichen fort (`–`/`‑` sind vorher zu `-` normalisiert).
_VERBINDER = "-/.\\"
# Ein Datum auf der anderen Seite des Verbindungszeichens ist eine Grenze:
# `JJJJ-MM-TT`, `JJJJMMTT` oder `TT.MM.JJJJ`. Es wird vor der Fortsetzungs-
# regel geprüft („2026-001.06.07.2026" ist keine Unterakte „2026-001.06").
_DATUM = (r"\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
          r"|\d{4}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
          r"|(?:0[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])\.\d{4}")
_DATUM_DAVOR_RE = re.compile(r"(?<!\d)(?:" + _DATUM + r")$")
_PFAD_TRENNER_RE = re.compile(r"[/\\]")


def normalisiere_az(wert: str) -> str:
    """Kollabiert Mehrfach-Whitespace zu einem Leerzeichen, trimmt Ränder;
    `–` (U+2013) und `‑` (U+2011) werden zu `-`.

    Leere/`None`-Eingaben ergeben einen leeren String.
    """
    if not wert:
        return ""
    return _WHITESPACE_RE.sub(" ", wert.translate(_STRICH_TABELLE)).strip()


def _az_muster(az_norm: str) -> re.Pattern:
    """`az_norm` ohne Buchstabe/Ziffer direkt davor oder dahinter und ohne
    Fortsetzung hinten (Verbindungszeichen + Ziffer, außer Datum). Die
    vordere Fortsetzung prüft `_treffer` (variable Länge wegen Datum)."""
    # `[^\W_]` = Buchstabe oder Ziffer (der Unterstrich ist ein Trenner, z. B.
    # in Dateinamen wie „Entwurf_2026-001_v2.docx").
    verbinder = re.escape(_VERBINDER)
    return re.compile(r"(?<![^\W_])" + re.escape(az_norm) + r"(?![^\W_])(?![" + verbinder
                      + r"](?!(?:" + _DATUM + r")(?!\d))\d)")


def _vorn_fortgesetzt(text: str, start: int) -> bool:
    """Steht vor `start` Ziffer + Verbindungszeichen, das kein Datum abschließt?"""
    if start < 2 or text[start - 1] not in _VERBINDER or not text[start - 2].isdigit():
        return False
    return _DATUM_DAVOR_RE.search(text[:start - 1]) is None


def _treffer(muster: re.Pattern, text: str) -> bool:
    pos = 0
    while (m := muster.search(text, pos)) is not None:
        if not _vorn_fortgesetzt(text, m.start()):
            return True
        pos = m.start() + 1
    return False


def az_gefunden_in_text(az: str, text: str) -> bool:
    """True, wenn das normalisierte `az` im normalisierten `text` an einer
    Token-Grenze vorkommt (nicht als Teil eines längeren Aktenzeichens,
    nicht verkettet mit einem zweiten Aktenzeichen).

    Ein leeres `az` ergibt nie einen Treffer (kein Aktenzeichen ist kein
    Freibrief für "trifft auf alles zu") — ebenso ein leerer `text`.
    """
    az_norm = normalisiere_az(az)
    if not az_norm:
        return False
    return _treffer(_az_muster(az_norm), normalisiere_az(text))


def _rein_numerisch(segment: str) -> bool:
    return segment.isdigit()


def az_gefunden_in_pfad(az: str, pfad: str) -> bool:
    """True, wenn ein Segment des Ablagepfads (Trenner `/` und `\\`) dem Az
    genau gleich ist oder es nach der Fließtext-Regel enthält. Ein Az mit
    eigenem `/` wird über ein Fenster aufeinanderfolgender Segmente gesucht;
    ein solches Fenster zählt nicht, wenn direkt davor oder dahinter ein rein
    numerisches Segment steht (`…/2025/12/26` ist kein Az „12/26")."""
    az_norm = normalisiere_az(az)
    if not az_norm or not pfad:
        return False
    segmente = [normalisiere_az(s) for s in _PFAD_TRENNER_RE.split(pfad)]
    laenge = az_norm.count("/") + 1
    muster = _az_muster(az_norm)
    for i in range(len(segmente) - laenge + 1):
        if laenge > 1 and ((i > 0 and _rein_numerisch(segmente[i - 1])) or
                           (i + laenge < len(segmente)
                            and _rein_numerisch(segmente[i + laenge]))):
            continue
        fenster = "/".join(segmente[i:i + laenge])
        if fenster == az_norm or _treffer(muster, fenster):
            return True
    return False


# --------------------------------------------------------------------------
# Az-Angaben ohne Mandat (Hinweis „neues Mandat anlegen?")
# --------------------------------------------------------------------------

# Eine Az-Angabe ist ein ausdrücklicher Marker („Az.", „Az:", „Aktenzeichen")
# mit nachfolgender Zeichenkette, die mit einer Ziffer beginnt. Bewusst eng:
# ohne Marker wird keine Ziffernfolge als Aktenzeichen gedeutet (ein Datum
# oder eine Telefonnummer ist kein Aktenzeichen).
_AZ_MARKER_RE = re.compile(r"(?<!\w)(?:Az\.?|Aktenzeichen)\s*:?\s*(?=\d)", re.IGNORECASE)
_AZ_TOKEN_RE = re.compile(r"[^\s,;()\[\]]+")


def unbekannte_az_angaben(text: str, bekannte_az: list[str]) -> list[str]:
    """Az-Angaben im `text`, auf die kein bekanntes Aktenzeichen folgt.

    Für jeden Marker wird geprüft, ob der Text direkt dahinter (nach
    Whitespace-Normalisierung) mit einem der `bekannte_az` beginnt und dort
    eine Token-Grenze folgt — dann ist die Angabe bekannt („Az. 2026-0012"
    ist also **nicht** das bekannte „2026-001"). Bekannt ist die Angabe auch,
    wenn das erste Token nach dem Marker nach der Fließtext-Regel ein
    bekanntes Az enthält. Verkettete Angaben („Az. 2026-001/2026-002",
    „Az. 2026/2026-001") enthalten keins und werden gemeldet — die Kanzlei
    klärt sie. Sonst wird dieses Token (ohne
    abschließende Satzzeichen) gemeldet. Reihenfolge wie im Text, ohne
    Dubletten. Es wird nie ein Mandat geraten — nur die Angabe gemeldet.
    """
    norm = normalisiere_az(text)
    bekannte = [_az_muster(normalisiere_az(a)) for a in bekannte_az if normalisiere_az(a)]
    gefunden: list[str] = []
    for m in _AZ_MARKER_RE.finditer(norm):
        rest = norm[m.end():]
        if any(a.match(rest) for a in bekannte):
            continue
        token_m = _AZ_TOKEN_RE.match(rest)
        token = token_m.group(0).rstrip(".:-") if token_m else ""
        # Bekannt nur, wenn die Angabe ein bekanntes Az nach der Fließtext-Regel
        # enthält; „Az. 2026-001/2026-002" (verkettet) bleibt eine Meldung.
        if any(_treffer(a, token) for a in bekannte):
            continue
        if token and token not in gefunden:
            gefunden.append(token)
    return gefunden
