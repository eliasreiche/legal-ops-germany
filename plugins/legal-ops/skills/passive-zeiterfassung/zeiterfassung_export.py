"""Phase 8 · export — bestätigte Einträge als CSV und Actaport-Import-Datei.

Eingabe ist `bestaetigt.json` (von Claude nach Bestätigung durch die Kanzlei
geschrieben). Der Executor prüft nur die Form, rechnet `ende` aus `start` +
`minuten` und ordnet die Actaport-Akte zu — er lädt nichts hoch und hat
keinen Netzwerkzugriff. Was nicht sicher zugeordnet werden kann, landet in
`luecken` (nie geraten).
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from zeit.intervalle import ortszeit_hinweis, plus_minuten, zeitpunkt
from zeit.rechner import ZeitEingabeFehler
from zeiterfassung_config import EingabeFehler, lade_json, mandat_vorgaben
from zeiterfassung_quellen import ortszeit_eintrag

EINTRAG_FELDER = {"einheit", "az", "datum", "minuten", "abrechenbar_minuten",
                  "taetigkeitsart", "text", "start", "text_max_zeichen"}
EINTRAG_PFLICHT = {"einheit", "az", "datum", "minuten", "abrechenbar_minuten",
                   "taetigkeitsart", "text"}
CSV_KOPF = ["datum", "az", "minuten", "abrechenbar_minuten", "taetigkeitsart", "text", "einheit"]
CSV_DATEI = "zeiterfassung.csv"
ACTAPORT_DATEI = "actaport-aufwaende.json"
STANDARD_STARTZEIT = _dt.time(9, 0)

# Aktenzeichen im Actaport-Format „<laufende Nummer>/<Bezugsjahr>".
_ACTAPORT_AZ_RE = re.compile(r"^\s*(\d{1,9})\s*/\s*(\d{4})\s*$")

# Zellen, die eine Tabellenkalkulation als Formel lesen würde.
_FORMEL_ANFANG = ("=", "+", "-", "@", "\t", "\r")
VORSCHLAG_KANAELE = ("vorschlaege", "offen", "unbekanntes_az")


def _ganzzahl(wert: Any, pfad: str, minimum: int) -> int:
    if isinstance(wert, bool) or not isinstance(wert, int) or wert < minimum:
        raise EingabeFehler(f"{pfad}: muss eine ganze Zahl ≥ {minimum} sein, ist: {wert!r}")
    return wert


def _pruefe_eintrag(roh: Any, i: int, tz: ZoneInfo) -> dict[str, Any]:
    pfad = f"eintraege[{i}]"
    if not isinstance(roh, dict):
        raise EingabeFehler(f"{pfad}: muss ein JSON-Objekt sein")
    unbekannt = set(roh) - EINTRAG_FELDER
    if unbekannt:
        raise EingabeFehler(f"{pfad}: unbekanntes Feld {sorted(unbekannt)!r}")
    fehlend = EINTRAG_PFLICHT - set(roh)
    if fehlend:
        raise EingabeFehler(f"{pfad}: Pflichtfeld(er) fehlen: {sorted(fehlend)!r}")
    if not isinstance(roh["einheit"], str) or not roh["einheit"].strip():
        raise EingabeFehler(f"{pfad}.einheit: muss ein nicht-leerer Text sein")
    az = roh["az"]
    if az is not None and (not isinstance(az, str) or not az.strip()):
        raise EingabeFehler(f"{pfad}.az: muss Text oder null sein, ist: {az!r}")
    try:
        datum = _dt.date.fromisoformat(roh["datum"]) if isinstance(roh["datum"], str) else None
    except ValueError:
        datum = None
    if datum is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", roh["datum"]):
        raise EingabeFehler(f"{pfad}.datum: muss ISO-Datum JJJJ-MM-TT sein, ist: {roh['datum']!r}")
    minuten = _ganzzahl(roh["minuten"], f"{pfad}.minuten", 1)
    abrechenbar = _ganzzahl(roh["abrechenbar_minuten"], f"{pfad}.abrechenbar_minuten", 0)
    if abrechenbar > minuten:
        raise EingabeFehler(f"{pfad}.abrechenbar_minuten: darf nicht größer als minuten "
                            f"({minuten}) sein, ist: {abrechenbar}")
    art = roh["taetigkeitsart"]
    if art is not None and (not isinstance(art, str) or not art.strip()):
        raise EingabeFehler(f"{pfad}.taetigkeitsart: muss Text oder null sein, ist: {art!r}")
    text = roh["text"]
    if not isinstance(text, str) or not text.strip():
        raise EingabeFehler(f"{pfad}.text: darf nicht leer sein")
    start = None
    ortszeit = None
    if roh.get("start") is not None:
        try:
            start = zeitpunkt(roh["start"], tz)
        except ZeitEingabeFehler as exc:
            raise EingabeFehler(f"{pfad}.start: {exc}") from exc
        typ = ortszeit_hinweis(roh["start"], tz)
        if typ is not None:
            ortszeit = ortszeit_eintrag(typ, einheit=roh["einheit"], feld="start",
                                        wert=roh["start"])
    max_zeichen = roh.get("text_max_zeichen")
    if max_zeichen is not None:
        max_zeichen = _ganzzahl(max_zeichen, f"{pfad}.text_max_zeichen", 1)
    return {"einheit": roh["einheit"], "az": az, "datum": datum, "minuten": minuten,
            "abrechenbar_minuten": abrechenbar, "taetigkeitsart": art, "text": text,
            "start": start, "text_max_zeichen": max_zeichen, "ortszeit": ortszeit}


def lese_bestaetigt(pfad: Path, tz: ZoneInfo) -> list[dict[str, Any]]:
    daten = lade_json(pfad)
    if not isinstance(daten, dict) or set(daten) != {"eintraege"} \
            or not isinstance(daten["eintraege"], list):
        raise EingabeFehler(f"{pfad}: Wurzel muss genau {{\"eintraege\": [...]}} sein")
    return [_pruefe_eintrag(e, i, tz) for i, e in enumerate(daten["eintraege"])]


def entschaerfe_zelle(wert: str) -> str:
    """Schutz vor Formel-Injection: Textzellen, die mit `=`, `+`, `-`, `@`,
    Tab oder CR beginnen, bekommen ein vorangestelltes `'`."""
    return "'" + wert if wert.startswith(_FORMEL_ANFANG) else wert


def _csv_text(eintraege: list[dict[str, Any]]) -> str:
    puffer = io.StringIO()
    schreiber = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    schreiber.writerow(CSV_KOPF)
    for e in eintraege:
        schreiber.writerow([e["datum"].isoformat(), entschaerfe_zelle(e["az"] or ""),
                            e["minuten"], e["abrechenbar_minuten"],
                            entschaerfe_zelle(e["taetigkeitsart"] or ""),
                            entschaerfe_zelle(e["text"]), entschaerfe_zelle(e["einheit"])])
    return puffer.getvalue()


def _akte(az: str | None, config: dict[str, Any]) -> dict[str, int] | None:
    if az is None:
        return None
    vorgabe = mandat_vorgaben(config, az).get("actaport_akte")
    if vorgabe is not None:
        return dict(vorgabe)
    m = _ACTAPORT_AZ_RE.match(az)
    if m:
        return {"laufendeNummer": int(m.group(1)), "bezugsJahr": int(m.group(2))}
    return None


def lese_vorschlag_report(pfad: Path) -> dict[str, dict[str, Any]]:
    """Vorschlags-Report (Modus vorschlagen) → {einheit: {minuten,
    abrechenbar_minuten}} aus den Kanälen mit Minutenwert."""
    daten = lade_json(pfad)
    if not isinstance(daten, dict) or (daten.get("meta") or {}).get("modus") != "vorschlagen" \
            or not all(isinstance(daten.get(k), list) for k in VORSCHLAG_KANAELE):
        raise EingabeFehler(f"{pfad}: kein vollständiger Vorschlags-Report "
                            f"(meta.modus = vorschlagen, Kanäle {list(VORSCHLAG_KANAELE)})")
    vorschlag: dict[str, dict[str, Any]] = {}
    for kanal in VORSCHLAG_KANAELE:
        for v in daten[kanal]:
            if isinstance(v, dict) and isinstance(v.get("einheit"), str):
                vorschlag[v["einheit"]] = {"minuten": v.get("minuten"),
                                           "abrechenbar_minuten": v.get("abrechenbar_minuten")}
    return vorschlag


def _abweichungen(e: dict[str, Any], vorschlag: dict[str, dict[str, Any]] | None) -> list[dict]:
    if vorschlag is None:
        return []
    v = vorschlag.get(e["einheit"])
    if v is None:
        return [{"typ": "einheit_nicht_im_vorschlag", "einheit": e["einheit"],
                 "hinweis": "Einheit kommt im Vorschlags-Report nicht vor — bitte prüfen."}]
    return [{"typ": "abweichung_vom_vorschlag", "einheit": e["einheit"], "feld": feld,
             "vorher": v[feld], "nachher": e[feld],
             "hinweis": "Bestätigter Wert weicht vom Vorschlag ab — bewusste Korrektur "
                        "der Kanzlei? Kein Abbruch."}
            for feld in ("minuten", "abrechenbar_minuten")
            if v[feld] is not None and v[feld] != e[feld]]


def baue_export(eintraege: list[dict[str, Any]], config: dict[str, Any], tz: ZoneInfo,
                vorschlag: dict[str, dict[str, Any]] | None = None,
                ) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Liefert (CSV-Text, Actaport-Datei, Warnungen, Hinweise)."""
    warnungen: list[dict[str, Any]] = []
    hinweise: list[dict[str, Any]] = [e["ortszeit"] for e in eintraege if e["ortszeit"]]
    aufwaende: list[dict[str, Any]] = []
    luecken: list[dict[str, Any]] = []
    benutzer_id = config.get("actaport_benutzer_id")

    for e in eintraege:
        warnungen.extend(_abweichungen(e, vorschlag))
        if e["text_max_zeichen"] is not None and len(e["text"]) > e["text_max_zeichen"]:
            warnungen.append({"typ": "text_zu_lang", "einheit": e["einheit"],
                              "zeichen": len(e["text"]), "text_max_zeichen": e["text_max_zeichen"],
                              "hinweis": "Text länger als das Zeitbudget — kürzen oder "
                                         "bewusst so übernehmen."})
        start = e["start"] or _dt.datetime.combine(e["datum"], STANDARD_STARTZEIT, tzinfo=tz)
        if start.astimezone(tz).date() != e["datum"]:
            warnungen.append({"typ": "start_datum_abweichend", "einheit": e["einheit"],
                              "hinweis": "`start` liegt nicht auf `datum` — bitte prüfen."})
        if benutzer_id is None:
            luecken.append({"einheit": e["einheit"], "az": e["az"],
                            "grund": "actaport_benutzer_id fehlt in der Config"})
            continue
        akte = _akte(e["az"], config)
        if akte is None:
            luecken.append({"einheit": e["einheit"], "az": e["az"],
                            "grund": "keine Actaport-Akte: weder mandate[az].actaport_akte "
                                     "noch Aktenzeichen im Format <Nummer>/<Jahr>"})
            continue
        # Echte Minuten (in UTC gerechnet), Darstellung im Offset/in der Zone von `start`.
        ende = plus_minuten(start, e["minuten"], start.tzinfo)
        request: dict[str, Any] = {
            "start": start.isoformat(), "ende": ende.isoformat(),
            "benutzer": {"id": benutzer_id},
            "erfasst": e["minuten"], "abrechenbar": e["abrechenbar_minuten"],
            "taetigkeit": e["text"]}
        if e["taetigkeitsart"] is not None:
            request["taetigkeitsart"] = e["taetigkeitsart"]
        vorgaben = mandat_vorgaben(config, e["az"])
        if "stundensatz" in vorgaben:
            request["stundensatz"] = vorgaben["stundensatz"]
        if "actaport_mandant_id" in vorgaben:
            request["mandant"] = {"id": vorgaben["actaport_mandant_id"]}
        aufwaende.append({"einheit": e["einheit"], "akte": akte,
                          "start_vorgabe": e["start"] is None, "request": request})

    return (_csv_text(eintraege), {"aufwaende": aufwaende, "luecken": luecken},
            warnungen, hinweise)


def schreibe_export(verzeichnis: Path, csv_text: str, actaport: dict[str, Any]) -> list[str]:
    try:
        verzeichnis.mkdir(parents=True, exist_ok=True)
        csv_pfad = verzeichnis / CSV_DATEI
        csv_pfad.write_bytes(("﻿" + csv_text).encode("utf-8"))
        acta_pfad = verzeichnis / ACTAPORT_DATEI
        acta_pfad.write_text(json.dumps(actaport, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    except OSError as exc:
        raise EingabeFehler(f"{verzeichnis}: Export kann nicht geschrieben werden ({exc})") from exc
    return [CSV_DATEI, ACTAPORT_DATEI]
