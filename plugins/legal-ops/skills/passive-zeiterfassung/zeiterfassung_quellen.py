"""Phase 2 · erfassung — Metadaten-Spuren aus bis zu sechs Quellen einlesen.

Jede Quelle ist eine eigene JSON-Datei mit genau einem Wurzelfeld
(`{"termine": [...]}` usw.). Nur Metadaten: Felder für Inhalte (Mail-Bodies,
Chattexte, Dateiinhalte) gibt es nicht — jedes unbekannte Feld ist ein
Eingabefehler (Exit 2).

Jede Spur erhält die stabile ID `<quelle_typ>-<index>` (Index in ihrer
Eingabedatei). Zeitstempel ohne Offset gelten als Ortszeit der Config-Zone.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from zeit.intervalle import ortsdatum, ortszeit_hinweis, utc, vereinigte_minuten, zeitpunkt
from zeit.rechner import ZeitEingabeFehler
from zeiterfassung_config import EingabeFehler, lade_json

RICHTUNG_WERTE = ("eingehend", "ausgehend")
ORDNER_WERTE = ("gesendet", "abgelegt", "posteingang")
AKTION_WERTE = ("erstellt", "bearbeitet")

# quelle_typ -> (CLI-Flag, Wurzelfeld, erlaubte Felder, Pflichtfelder)
QUELLEN: dict[str, tuple[str, str, set[str], set[str]]] = {
    "kalender": ("--termine", "termine",
                 {"betreff", "start", "ende", "teilnehmer", "ort", "privat"},
                 {"betreff", "start", "ende"}),
    "mail": ("--mails", "mails",
             {"zeitstempel", "betreff", "absender", "empfaenger", "richtung", "ordner",
              "automatisch", "newsletter", "anhaenge"},
             {"zeitstempel", "betreff", "richtung"}),
    "chat": ("--chats", "chats",
             {"zeitstempel", "teilnehmer", "betreff", "kanal", "anzahl_nachrichten"},
             {"zeitstempel", "teilnehmer"}),
    "anruf": ("--anrufe", "anrufe",
              {"start", "ende", "gegenstelle", "richtung"},
              {"start", "ende", "gegenstelle", "richtung"}),
    "dokument": ("--dokumente", "dokumente",
                 {"zeitstempel", "dateiname", "pfad", "aktion"},
                 {"zeitstempel", "dateiname"}),
    "aktivitaet": ("--aktivitaeten", "aktivitaeten",
                   {"start", "ende", "titel", "anwendung"},
                   {"start", "ende", "titel"}),
}


def _text(roh: dict, feld: str, pfad: str, *, leer_ok: bool = False) -> str:
    wert = roh.get(feld)
    if wert is not None and not isinstance(wert, str):
        raise EingabeFehler(f"{pfad}.{feld}: muss Text sein, ist: {wert!r}")
    if not leer_ok and feld in QUELLEN_PFLICHT_NICHT_LEER and not (wert or "").strip():
        raise EingabeFehler(f"{pfad}.{feld}: Pflichtfeld fehlt oder ist leer")
    return wert or ""


# Pflichtfelder, die zusätzlich nicht leer sein dürfen. Der Mail-Betreff darf
# leer sein (Phase bereinigung verwirft ihn dann als `kein_inhalt`).
QUELLEN_PFLICHT_NICHT_LEER = {"betreff", "start", "ende", "zeitstempel", "gegenstelle",
                              "dateiname", "titel"}


def _textliste(roh: dict, feld: str, pfad: str) -> list[str]:
    wert = roh.get(feld)
    if wert is None:
        return []
    if not isinstance(wert, list) or not all(isinstance(s, str) for s in wert):
        raise EingabeFehler(f"{pfad}.{feld}: muss eine Liste von Texten sein, ist: {wert!r}")
    return [s for s in wert if s.strip()]


def _bool(roh: dict, feld: str, pfad: str) -> bool:
    wert = roh.get(feld, False)
    if wert is None:
        return False
    if not isinstance(wert, bool):
        raise EingabeFehler(f"{pfad}.{feld}: muss true/false sein, ist: {wert!r}")
    return wert


def _zahl(roh: dict, feld: str, pfad: str) -> int | None:
    wert = roh.get(feld)
    if wert is None:
        return None
    if isinstance(wert, bool) or not isinstance(wert, int) or wert < 0:
        raise EingabeFehler(f"{pfad}.{feld}: muss eine ganze Zahl ≥ 0 sein, ist: {wert!r}")
    return wert


def _enum(roh: dict, feld: str, pfad: str, werte: tuple[str, ...], *, pflicht: bool) -> str | None:
    wert = roh.get(feld)
    if wert is None and not pflicht:
        return None
    if wert not in werte:
        raise EingabeFehler(f"{pfad}.{feld}: muss eine von {sorted(werte)} sein, ist: {wert!r}")
    return wert


ORTSZEIT_TEXT = {
    "ortszeit_nicht_vorhanden": "Ortszeit ohne Offset liegt in der Lücke der Zeitumstellung "
                                "(gibt es nicht) — gelesen mit dem Offset vor der Umstellung; "
                                "bitte prüfen.",
    "ortszeit_mehrdeutig": "Ortszeit ohne Offset kommt am Umstellungstag doppelt vor — "
                           "gelesen als erstes Vorkommen (Offset vor der Umstellung); "
                           "bitte prüfen.",
}


def ortszeit_eintrag(typ: str, **bezug: Any) -> dict[str, Any]:
    """`hinweise[]`-Eintrag für eine nicht vorhandene/mehrdeutige Ortszeit."""
    return {"typ": typ, **bezug, "hinweis": ORTSZEIT_TEXT[typ]}


def _ortszeit_hinweise(spur_id: str, roh: dict, felder: set, tz: ZoneInfo) -> list[dict]:
    hinweise = []
    for feld in ("start", "ende", "zeitstempel"):
        if feld in felder and isinstance(roh.get(feld), str):
            typ = ortszeit_hinweis(roh[feld], tz)
            if typ is not None:
                hinweise.append(ortszeit_eintrag(typ, spur=spur_id, feld=feld,
                                                 wert=roh[feld]))
    return hinweise


def _pruefe_spur(quelle_typ: str, roh: Any, index: int, tz: ZoneInfo) -> dict[str, Any]:
    _flag, wurzel, felder, pflicht = QUELLEN[quelle_typ]
    pfad = f"{wurzel}[{index}]"
    if not isinstance(roh, dict):
        raise EingabeFehler(f"{pfad}: muss ein JSON-Objekt sein")
    unbekannt = set(roh) - felder
    if unbekannt:
        raise EingabeFehler(f"{pfad}: unbekanntes Feld {sorted(unbekannt)!r} "
                            f"(nur Metadaten, keine Inhalte)")
    fehlend = pflicht - set(roh)
    if fehlend:
        raise EingabeFehler(f"{pfad}: Pflichtfeld(er) fehlen: {sorted(fehlend)!r}")

    spur: dict[str, Any] = {"id": f"{quelle_typ}-{index}", "quelle_typ": quelle_typ,
                            "start": None, "ende": None, "intervall": None,
                            "dauer_minuten": None, "absender": "", "personen": [],
                            "gegenseite": [], "betreff": ""}
    try:
        if "start" in felder:
            start = _text(roh, "start", pfad)
            ende = _text(roh, "ende", pfad)
            start_dt, ende_dt = zeitpunkt(start, tz), zeitpunkt(ende, tz)
            if utc(ende_dt) <= utc(start_dt):
                raise ZeitEingabeFehler(f"`ende` ({ende}) muss nach `start` ({start}) liegen")
            spur["dauer_minuten"] = vereinigte_minuten([(start_dt, ende_dt)])
            spur.update(start=start, ende=ende, intervall=(start_dt, ende_dt))
            spur["zeitpunkt"] = start_dt
        else:
            spur["zeitpunkt"] = zeitpunkt(_text(roh, "zeitstempel", pfad), tz)
    except ZeitEingabeFehler as exc:
        raise EingabeFehler(f"{pfad}: {exc}") from exc
    spur["ortszeit_hinweise"] = _ortszeit_hinweise(spur["id"], roh, felder, tz)
    spur["datum"] = ortsdatum(spur["zeitpunkt"], tz)

    if quelle_typ == "kalender":
        spur["betreff"] = _text(roh, "betreff", pfad)
        spur["personen"] = _textliste(roh, "teilnehmer", pfad)
        spur["gegenseite"] = spur["personen"]
        spur["ort"] = _text(roh, "ort", pfad)
        spur["privat"] = _bool(roh, "privat", pfad)
    elif quelle_typ == "mail":
        spur["betreff"] = _text(roh, "betreff", pfad, leer_ok=True)
        spur["absender"] = _text(roh, "absender", pfad)
        spur["personen"] = _textliste(roh, "empfaenger", pfad)
        spur["gegenseite"] = ([spur["absender"]] if spur["absender"] else []) + spur["personen"]
        spur["richtung"] = _enum(roh, "richtung", pfad, RICHTUNG_WERTE, pflicht=True)
        spur["ordner"] = _enum(roh, "ordner", pfad, ORDNER_WERTE, pflicht=False)
        spur["automatisch"] = _bool(roh, "automatisch", pfad)
        spur["newsletter"] = _bool(roh, "newsletter", pfad)
        spur["anhaenge"] = _zahl(roh, "anhaenge", pfad)
    elif quelle_typ == "chat":
        spur["personen"] = _textliste(roh, "teilnehmer", pfad)
        if not spur["personen"]:
            raise EingabeFehler(f"{pfad}.teilnehmer: Pflichtfeld fehlt oder ist leer")
        spur["gegenseite"] = spur["personen"]
        spur["betreff"] = _text(roh, "betreff", pfad, leer_ok=True) or _text(roh, "kanal", pfad)
        spur["anzahl_nachrichten"] = _zahl(roh, "anzahl_nachrichten", pfad)
    elif quelle_typ == "anruf":
        spur["gegenstelle"] = _text(roh, "gegenstelle", pfad)
        spur["personen"] = [spur["gegenstelle"]]
        spur["gegenseite"] = spur["personen"]
        spur["richtung"] = _enum(roh, "richtung", pfad, RICHTUNG_WERTE, pflicht=True)
    elif quelle_typ == "dokument":
        spur["betreff"] = _text(roh, "dateiname", pfad)
        pfad_wert = _text(roh, "pfad", pfad)
        spur["personen"] = [pfad_wert] if pfad_wert else []
        spur["gegenseite"] = spur["personen"]
        spur["pfad"] = pfad_wert
        spur["aktion"] = _enum(roh, "aktion", pfad, AKTION_WERTE, pflicht=False)
    elif quelle_typ == "aktivitaet":
        spur["betreff"] = _text(roh, "titel", pfad)
        spur["anwendung"] = _text(roh, "anwendung", pfad)
        spur["gegenseite"] = [spur["anwendung"]] if spur["anwendung"] else []
    return spur


def lese_quelle(quelle_typ: str, pfad: Path, tz: ZoneInfo) -> list[dict[str, Any]]:
    _flag, wurzel, _felder, _pflicht = QUELLEN[quelle_typ]
    daten = lade_json(pfad)
    if not isinstance(daten, dict):
        raise EingabeFehler(f"{pfad}: Wurzel muss ein JSON-Objekt sein")
    unbekannt = set(daten) - {wurzel}
    if unbekannt:
        raise EingabeFehler(f"{pfad}: unbekanntes Feld {sorted(unbekannt)!r}")
    if wurzel not in daten:
        raise EingabeFehler(f"{pfad}: Pflichtfeld `{wurzel}` fehlt")
    liste = daten[wurzel]
    if not isinstance(liste, list):
        raise EingabeFehler(f"{pfad}: `{wurzel}` muss eine Liste sein")
    return [_pruefe_spur(quelle_typ, roh, i, tz) for i, roh in enumerate(liste)]


def spur_stufe(spur: dict[str, Any]) -> dict[str, Any]:
    """Darstellung einer Spur in `stufen.erfassung` (JSON, eingefroren)."""
    eintrag = {"id": spur["id"], "quelle_typ": spur["quelle_typ"], "datum": spur["datum"],
               "zeitpunkt": spur["zeitpunkt"].isoformat(), "betreff": spur["betreff"]}
    if spur["intervall"] is not None:
        eintrag.update(start=spur["start"], ende=spur["ende"],
                       dauer_minuten=spur["dauer_minuten"])
    return eintrag
