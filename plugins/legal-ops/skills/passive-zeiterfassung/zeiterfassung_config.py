"""Phase 1 · einrichtung — Config in drei Ebenen (Kanzlei, Team, Person).

Zusammenführung Person > Team > Kanzlei, flach je Schlüssel. Ausnahme
`mandate`: dort wird je Aktenzeichen und je Vorgabe-Feld zusammengeführt.
`meta.config_herkunft` nennt für jeden wirksamen Schlüssel die Ebene.

Jede Ebene wird für sich streng geprüft (unbekannter Schlüssel, falscher Typ
= Eingabefehler, Exit 2). Der Alt-Schlüssel `mail_pauschale_minuten` wird je
Ebene in `pauschale_minuten.mail` übersetzt; beide in derselben Datei sind
ein Fehler.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from zeit.intervalle import zone as lade_zone
from zeit.rechner import ZeitEingabeFehler

EBENEN = ("kanzlei", "team", "person")

PAUSCHAL_TYPEN = ("mail", "chat", "dokument")
QUELLE_TYPEN = ("kalender", "mail", "chat", "anruf", "dokument", "aktivitaet")
ABRECHNUNG_WERTE = ("stunden", "pauschal", "rvg", "kulanz")

STANDARD_BETREFF_PRAEFIXE = [
    "Automatische Antwort:", "Lesebestätigung:", "Abwesenheitsnotiz:",
    "Zustellbestätigung:", "Unzustellbar:",
]

DEFAULTS: dict[str, Any] = {
    "zeitzone": "Europe/Berlin",
    "tageshoechstminuten": 1440,
}

VERWERFEN_FELDER = ("absender_muster", "betreff_praefixe", "benachrichtigung_absender",
                    "mindestminuten", "stichworte")
MANDAT_FELDER = ("abrechnung", "sammelzeit_verboten", "stundensatz", "actaport_akte",
                 "actaport_mandant_id")
REGEL_FELDER = ("quelle_typ", "stichwort", "taetigkeitsart")

SCHLUESSEL = ("zeitzone", "pauschale_minuten", "mail_pauschale_minuten",
              "zeichen_pro_stunde", "tageshoechstminuten", "verwerfen",
              "intern_stichworte", "intern_az", "sperrwoerter_mandant",
              "taetigkeitsarten", "taetigkeitsart_regeln", "actaport_benutzer_id",
              "mandate")


class EingabeFehler(Exception):
    """Strukturell ungültige Eingabe — die CLI fängt sie ab (Exit 2)."""


def lade_json(pfad: Path) -> Any:
    if not pfad.is_file():
        raise EingabeFehler(f"{pfad}: Datei nicht gefunden")
    try:
        text = pfad.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EingabeFehler(f"{pfad}: keine gültige UTF-8-Datei ({exc})") from exc
    except OSError as exc:
        raise EingabeFehler(f"{pfad}: Datei nicht lesbar ({exc})") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise EingabeFehler(f"{pfad}: kein gültiges JSON: {exc}") from exc


# --------------------------------------------------------------------------
# Typ-Prüfungen
# --------------------------------------------------------------------------

def _ganzzahl(wert: Any, pfad: str, *, minimum: int = 1) -> int:
    if isinstance(wert, bool) or not isinstance(wert, int) or wert < minimum:
        raise EingabeFehler(f"{pfad}: muss eine ganze Zahl ≥ {minimum} sein, ist: {wert!r}")
    return wert


def _text(wert: Any, pfad: str) -> str:
    if not isinstance(wert, str) or not wert.strip():
        raise EingabeFehler(f"{pfad}: muss ein nicht-leerer Text sein, ist: {wert!r}")
    return wert


def _textliste(wert: Any, pfad: str) -> list[str]:
    if not isinstance(wert, list) or not all(isinstance(s, str) and s.strip() for s in wert):
        raise EingabeFehler(f"{pfad}: muss eine Liste nicht-leerer Texte sein, ist: {wert!r}")
    return list(wert)


def _objekt(wert: Any, pfad: str, erlaubt: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(wert, dict):
        raise EingabeFehler(f"{pfad}: muss ein JSON-Objekt sein, ist: {wert!r}")
    unbekannt = set(wert) - set(erlaubt)
    if unbekannt:
        raise EingabeFehler(f"{pfad}: unbekanntes Feld {sorted(unbekannt)!r}")
    return wert


def _pruefe_mandat(roh: Any, pfad: str) -> dict[str, Any]:
    roh = _objekt(roh, pfad, MANDAT_FELDER)
    aus: dict[str, Any] = {}
    if "abrechnung" in roh:
        if roh["abrechnung"] not in ABRECHNUNG_WERTE:
            raise EingabeFehler(f"{pfad}.abrechnung: muss eine von {list(ABRECHNUNG_WERTE)} "
                                f"sein, ist: {roh['abrechnung']!r}")
        aus["abrechnung"] = roh["abrechnung"]
    if "sammelzeit_verboten" in roh:
        if not isinstance(roh["sammelzeit_verboten"], bool):
            raise EingabeFehler(f"{pfad}.sammelzeit_verboten: muss true/false sein")
        aus["sammelzeit_verboten"] = roh["sammelzeit_verboten"]
    if "stundensatz" in roh:
        aus["stundensatz"] = _ganzzahl(roh["stundensatz"], f"{pfad}.stundensatz")
    if "actaport_akte" in roh:
        akte = _objekt(roh["actaport_akte"], f"{pfad}.actaport_akte",
                       ("laufendeNummer", "bezugsJahr"))
        if set(akte) != {"laufendeNummer", "bezugsJahr"}:
            raise EingabeFehler(f"{pfad}.actaport_akte: braucht laufendeNummer und bezugsJahr")
        aus["actaport_akte"] = {
            "laufendeNummer": _ganzzahl(akte["laufendeNummer"], f"{pfad}.actaport_akte.laufendeNummer"),
            "bezugsJahr": _ganzzahl(akte["bezugsJahr"], f"{pfad}.actaport_akte.bezugsJahr"),
        }
    if "actaport_mandant_id" in roh:
        aus["actaport_mandant_id"] = _ganzzahl(roh["actaport_mandant_id"],
                                               f"{pfad}.actaport_mandant_id")
    return aus


def pruefe_ebene(daten: Any, quelle: str) -> dict[str, Any]:
    """Prüft eine Config-Ebene und liefert sie normalisiert (Alias aufgelöst)."""
    daten = _objekt(daten, quelle, SCHLUESSEL)
    aus: dict[str, Any] = {}
    for schluessel, wert in daten.items():
        pfad = f"{quelle}.{schluessel}"
        if wert is None:
            # `null` heißt „nicht gesetzt" (Alt-Verhalten von mail_pauschale_minuten).
            continue
        if schluessel == "zeitzone":
            try:
                lade_zone(wert)
            except ZeitEingabeFehler as exc:
                raise EingabeFehler(f"{pfad}: {exc}") from exc
            aus[schluessel] = wert
        elif schluessel == "pauschale_minuten":
            obj = _objekt(wert, pfad, PAUSCHAL_TYPEN)
            aus[schluessel] = {t: _ganzzahl(v, f"{pfad}.{t}") for t, v in obj.items()}
        elif schluessel == "mail_pauschale_minuten":
            aus["_mail_alias"] = _ganzzahl(wert, pfad)
        elif schluessel in ("zeichen_pro_stunde", "tageshoechstminuten"):
            aus[schluessel] = _ganzzahl(wert, pfad)
        elif schluessel == "verwerfen":
            obj = _objekt(wert, pfad, VERWERFEN_FELDER)
            v: dict[str, Any] = {}
            for feld, w in obj.items():
                v[feld] = (_ganzzahl(w, f"{pfad}.{feld}") if feld == "mindestminuten"
                           else _textliste(w, f"{pfad}.{feld}"))
            aus[schluessel] = v
        elif schluessel in ("intern_stichworte", "sperrwoerter_mandant", "taetigkeitsarten"):
            aus[schluessel] = _textliste(wert, pfad)
        elif schluessel == "intern_az":
            aus[schluessel] = _text(wert, pfad)
        elif schluessel == "taetigkeitsart_regeln":
            if not isinstance(wert, list):
                raise EingabeFehler(f"{pfad}: muss eine Liste sein")
            regeln = []
            for i, r in enumerate(wert):
                rp = f"{pfad}[{i}]"
                r = _objekt(r, rp, REGEL_FELDER)
                regel = {"taetigkeitsart": _text(r.get("taetigkeitsart"), f"{rp}.taetigkeitsart")}
                if "quelle_typ" in r:
                    if r["quelle_typ"] not in QUELLE_TYPEN:
                        raise EingabeFehler(f"{rp}.quelle_typ: muss eine von "
                                            f"{list(QUELLE_TYPEN)} sein, ist: {r['quelle_typ']!r}")
                    regel["quelle_typ"] = r["quelle_typ"]
                if "stichwort" in r:
                    regel["stichwort"] = _text(r["stichwort"], f"{rp}.stichwort")
                regeln.append(regel)
            aus[schluessel] = regeln
        elif schluessel == "actaport_benutzer_id":
            try:
                uuid.UUID(_text(wert, pfad))
            except ValueError as exc:
                raise EingabeFehler(f"{pfad}: muss eine UUID sein, ist: {wert!r}") from exc
            aus[schluessel] = wert
        elif schluessel == "mandate":
            if not isinstance(wert, dict):
                raise EingabeFehler(f"{pfad}: muss ein JSON-Objekt (Aktenzeichen → Vorgaben) sein")
            obj = wert
            aus[schluessel] = {_text(az, f"{pfad} (Aktenzeichen)"): _pruefe_mandat(m, f"{pfad}.{az}")
                               for az, m in obj.items()}
    if "_mail_alias" in aus:
        if "pauschale_minuten" in daten and daten["pauschale_minuten"] is not None:
            raise EingabeFehler(f"{quelle}: `mail_pauschale_minuten` und `pauschale_minuten` "
                                f"zugleich gesetzt — nur einen Schlüssel verwenden")
        aus["pauschale_minuten"] = {"mail": aus.pop("_mail_alias")}
    return aus


def fuehre_zusammen(ebenen: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    """Person > Team > Kanzlei. Liefert (wirksame Config, Herkunft je Schlüssel)."""
    wirksam: dict[str, Any] = dict(DEFAULTS)
    herkunft: dict[str, str] = {k: "default" for k in DEFAULTS}
    mandate: dict[str, dict[str, Any]] = {}
    for ebene in EBENEN:
        cfg = ebenen.get(ebene) or {}
        for schluessel, wert in cfg.items():
            if schluessel == "mandate":
                for az, vorgaben in wert.items():
                    ziel = mandate.setdefault(az, {})
                    for feld, w in vorgaben.items():
                        ziel[feld] = w
                        herkunft[f"mandate.{az}.{feld}"] = ebene
            else:
                wirksam[schluessel] = wert
                herkunft[schluessel] = ebene
    if mandate:
        wirksam["mandate"] = mandate
    return wirksam, dict(sorted(herkunft.items()))


def lade_config(pfade: dict[str, Path | None]) -> tuple[dict[str, Any], dict[str, str]]:
    ebenen = {}
    for ebene in EBENEN:
        pfad = pfade.get(ebene)
        if pfad is not None:
            ebenen[ebene] = pruefe_ebene(lade_json(pfad), str(pfad))
    return fuehre_zusammen(ebenen)


def verwerfen_regeln(config: dict[str, Any]) -> dict[str, Any]:
    v = config.get("verwerfen", {})
    return {
        "absender_muster": v.get("absender_muster", []),
        "betreff_praefixe": v.get("betreff_praefixe", STANDARD_BETREFF_PRAEFIXE),
        "benachrichtigung_absender": v.get("benachrichtigung_absender", []),
        "mindestminuten": v.get("mindestminuten", 1),
        "stichworte": v.get("stichworte", []),
    }


def mandat_vorgaben(config: dict[str, Any], az: str | None) -> dict[str, Any]:
    vorgaben = dict(config.get("mandate", {}).get(az, {})) if az else {}
    vorgaben.setdefault("abrechnung", "stunden")
    vorgaben.setdefault("sammelzeit_verboten", False)
    return vorgaben
