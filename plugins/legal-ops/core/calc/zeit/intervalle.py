#!/usr/bin/env python3
"""zeit.intervalle — Zeitzonen, Tagesgrenzen und Intervall-Vereinigung (P3).

Generische Bausteine für Skills, die mit Zeitpunkten aus mehreren Quellen
rechnen (Kalender, Anrufliste, Aktivitäten). Keine skill-spezifischen
Annahmen; reine Funktionen, nur Standardbibliothek (`zoneinfo`).

- `zone(name)` — IANA-Zeitzone laden (Eingabefehler statt Traceback).
- `zeitpunkt(wert, tz)` — ISO-8601 parsen; ein Zeitstempel **ohne** Offset
  gilt als Ortszeit in `tz` (sommerzeitfest über `zoneinfo`). Eine Ortszeit,
  die es am Umstellungstag nicht gibt (Frühjahr) oder die doppelt vorkommt
  (Herbst), wird deterministisch mit `fold=0` aufgelöst (= die Lesart mit dem
  Offset *vor* der Umstellung); `ortszeit_hinweis` meldet solche Fälle.
- `plus_minuten(dt, minuten, tz)` — echte Minuten addieren (in UTC gerechnet,
  Ergebnis in `tz`); nie Wanduhr-Arithmetik.
- `tagesfenster_utc(von, bis, tz)` — Kalendertage `von`..`bis` (inklusive)
  als halboffenes UTC-Intervall `[start, ende)`. Ein Tag hat dabei 23, 24
  oder 25 Stunden, je nach Zeitumstellung.
- `vereinigte_minuten(intervalle)` — Länge der Vereinigung mehrerer
  Intervalle; Überlappungen zählen einmal. Eine angebrochene Minute wird —
  wie in `dauer_minuten` — aufgerundet.
- `ueberlappen(a, b)` — schneiden sich zwei halboffene Intervalle?

Wichtig: Python rechnet `ende - start` bei zwei `datetime` mit **derselben**
`ZoneInfo` als Wanduhr-Differenz (ohne Zeitumstellung). Alle Differenzen,
Vergleiche und Additionen hier laufen deshalb in UTC.
"""
from __future__ import annotations

import datetime as _dt
import math
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .rechner import ZeitEingabeFehler

Intervall = tuple[_dt.datetime, _dt.datetime]


def zone(name: str) -> ZoneInfo:
    """Lädt eine IANA-Zeitzone (z. B. `Europe/Berlin`)."""
    if not isinstance(name, str) or not name.strip():
        raise ZeitEingabeFehler(f"Zeitzone muss ein IANA-Name (Text) sein, ist: {name!r}")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ZeitEingabeFehler(f"unbekannte Zeitzone: {name!r}") from exc


def zeitpunkt(wert: str, tz: ZoneInfo) -> _dt.datetime:
    """ISO-8601-Zeitstempel als zeitzonenbewusstes `datetime`.

    Ohne Offset gilt der Wert als Ortszeit in `tz` (Lücke/Doppelung am
    Umstellungstag: `fold=0`, siehe `ortszeit_hinweis`). Mit Offset bleibt
    der Zeitpunkt unverändert (nur die Darstellung kann abweichen)."""
    if not isinstance(wert, str):
        raise ZeitEingabeFehler(f"Zeitstempel muss Text sein, ist: {wert!r}")
    try:
        dt = _dt.datetime.fromisoformat(wert)
    except ValueError as exc:
        raise ZeitEingabeFehler(f"kein gültiger ISO-8601-Zeitstempel: {wert!r}") from exc
    if dt.tzinfo is None:
        # fold=0, dann über UTC zurück: eine Ortszeit in der Frühjahrslücke
        # wird so als real existierende Wanduhrzeit dargestellt (02:30 → 03:30).
        dt = dt.replace(tzinfo=tz, fold=0).astimezone(_dt.timezone.utc).astimezone(tz)
    return dt


def utc(dt: _dt.datetime) -> _dt.datetime:
    """Derselbe Zeitpunkt in UTC (Grundlage jeder Differenz und jedes Vergleichs)."""
    return dt.astimezone(_dt.timezone.utc)


def ortszeit_hinweis(wert: str, tz: ZoneInfo) -> str | None:
    """Für einen Zeitstempel **ohne** Offset: `ortszeit_nicht_vorhanden`
    (Frühjahrslücke), `ortszeit_mehrdeutig` (doppelte Herbststunde) oder
    `None`. Zeitstempel mit Offset sind immer eindeutig → `None`."""
    try:
        naiv = _dt.datetime.fromisoformat(wert)
    except (TypeError, ValueError):
        return None
    if naiv.tzinfo is not None:
        return None
    frueh = naiv.replace(tzinfo=tz, fold=0)
    spaet = naiv.replace(tzinfo=tz, fold=1)
    if frueh.utcoffset() == spaet.utcoffset():
        return None
    rueck = utc(frueh).astimezone(tz).replace(tzinfo=None)
    return "ortszeit_mehrdeutig" if rueck == naiv else "ortszeit_nicht_vorhanden"


def plus_minuten(dt: _dt.datetime, minuten: int, tz: _dt.tzinfo) -> _dt.datetime:
    """`dt` + `minuten` echte Minuten; Ergebnis dargestellt in `tz` (eine
    `ZoneInfo` oder ein fester Offset)."""
    return (utc(dt) + _dt.timedelta(minutes=minuten)).astimezone(tz)


def ortsdatum(dt: _dt.datetime, tz: ZoneInfo) -> str:
    """Kalenderdatum (`JJJJ-MM-TT`) eines Zeitpunkts in `tz`."""
    return dt.astimezone(tz).date().isoformat()


def tagesfenster_utc(von: _dt.date | None, bis: _dt.date | None,
                     tz: ZoneInfo) -> tuple[_dt.datetime | None, _dt.datetime | None]:
    """Tage `von`..`bis` (inklusive, Ortszeit `tz`) als UTC-Intervall
    `[start, ende)`. Fehlt eine Seite, bleibt sie offen (`None`)."""
    if von is not None and bis is not None and bis < von:
        raise ZeitEingabeFehler(f"`bis` ({bis}) liegt vor `von` ({von})")
    start = ende = None
    if von is not None:
        start = _dt.datetime.combine(von, _dt.time(0), tzinfo=tz).astimezone(_dt.timezone.utc)
    if bis is not None:
        folgetag = bis + _dt.timedelta(days=1)
        ende = _dt.datetime.combine(folgetag, _dt.time(0), tzinfo=tz).astimezone(_dt.timezone.utc)
    return start, ende


def im_fenster(dt: _dt.datetime, fenster: tuple[_dt.datetime | None, _dt.datetime | None]) -> bool:
    start, ende = fenster
    dt = utc(dt)
    if start is not None and dt < start:
        return False
    if ende is not None and dt >= ende:
        return False
    return True


def vereinigte_minuten(intervalle: list[Intervall]) -> int:
    """Minuten der Vereinigung der Intervalle (Überlappungen einmal gezählt,
    angebrochene Minute aufgerundet). Leere Liste → 0."""
    sortiert = sorted((utc(a), utc(b)) for a, b in intervalle)
    sekunden = 0.0
    lauf_start = lauf_ende = None
    for start, ende in sortiert:
        if ende <= start:
            raise ZeitEingabeFehler(f"Intervall-Ende ({ende}) muss nach dem Start ({start}) liegen")
        if lauf_ende is None or start > lauf_ende:
            if lauf_ende is not None:
                sekunden += (lauf_ende - lauf_start).total_seconds()
            lauf_start, lauf_ende = start, ende
        else:
            lauf_ende = max(lauf_ende, ende)
    if lauf_ende is not None:
        sekunden += (lauf_ende - lauf_start).total_seconds()
    return math.ceil(sekunden / 60)


def ueberlappen(a: Intervall, b: Intervall) -> bool:
    """Halboffene Intervalle `[start, ende)` schneiden sich."""
    return utc(a[0]) < utc(b[1]) and utc(b[0]) < utc(a[1])
