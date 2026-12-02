"""zuordnung.az — Aktenzeichen-Normalisierung und -Suche (P3-Bibliothek).

Stufe Z0 der E-Mail-Akten-Zuordnung (siehe `zuordnung.py`, sicherste Stufe):
Das eigene Aktenzeichen eines Mandats kommt wörtlich (nach Normalisierung)
im Betreff oder Textauszug einer E-Mail vor.

## Normalisierung

Mehrfach-Whitespace wird zu einem einzigen Leerzeichen kollabiert,
führende/folgende Leerzeichen entfernt. Groß-/Kleinschreibung bleibt
erhalten — Aktenzeichen sind i. d. R. schreibweisentreu (z. B. "2026-001",
"12 O 345/26 K01").

## Token-Grenze

Ein Treffer zählt nur an einer **Token-Grenze**: Das Aktenzeichen darf im
Text nicht von einem Buchstaben/einer Ziffer fortgesetzt oder eingeleitet
werden — auch nicht über ein Verbindungszeichen (`-`, `/`) hinweg und nicht
über einen Punkt, an den eine Ziffer anschließt. So ist „2026-001"
**nicht** in „2026-0012", „2026-001-2", „2026-001/26", „2026-001.2" oder
„X2026-001" enthalten. Satzzeichen, Klammern, Dateiendungen am Rand
und Unterstriche bleiben Grenzen: „2026-001,", „(2026-001)", „2026-001.",
„2026-001.docx" und „Entwurf_2026-001_v2" treffen weiterhin. Kein einfaches `\\b`, weil
Aktenzeichen selbst mit Nicht-Wortzeichen beginnen oder enden können.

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


def normalisiere_az(wert: str) -> str:
    """Kollabiert Mehrfach-Whitespace zu einem Leerzeichen, trimmt Ränder.

    Leere/`None`-Eingaben ergeben einen leeren String.
    """
    if not wert:
        return ""
    return _WHITESPACE_RE.sub(" ", wert).strip()


def _az_muster(az_norm: str) -> re.Pattern:
    """`az_norm` an einer Token-Grenze (siehe Modul-Doku)."""
    # `[^\W_]` = Buchstabe oder Ziffer (der Unterstrich ist ein Trenner, z. B.
    # in Dateinamen wie „Entwurf_2026-001_v2.docx").
    return re.compile(r"(?<![^\W_])(?<![^\W_][-/])(?<!\d\.)" + re.escape(az_norm)
                      + r"(?![^\W_])(?![-/][^\W_])(?!\.\d)")


def az_gefunden_in_text(az: str, text: str) -> bool:
    """True, wenn das normalisierte `az` im normalisierten `text` an einer
    Token-Grenze vorkommt (nicht als Teil eines längeren Aktenzeichens).

    Ein leeres `az` ergibt nie einen Treffer (kein Aktenzeichen ist kein
    Freibrief für "trifft auf alles zu") — ebenso ein leerer `text`.
    """
    az_norm = normalisiere_az(az)
    if not az_norm:
        return False
    return _az_muster(az_norm).search(normalisiere_az(text)) is not None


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
    ist also **nicht** das bekannte „2026-001"). Sonst wird das erste Token nach dem Marker (ohne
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
        if token and token not in gefunden:
            gefunden.append(token)
    return gefunden
