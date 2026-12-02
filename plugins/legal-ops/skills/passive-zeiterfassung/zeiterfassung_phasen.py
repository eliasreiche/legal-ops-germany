"""Phasen 3–7 der Zeiterfassungs-Pipeline (deterministisch, P3).

    3 bereinigung  Spuren behalten oder mit genau einem Grundcode verwerfen
    4 einheiten    behaltene Spuren zu Arbeitseinheiten gruppieren
    5 zuordnung    Einheit -> Akte + Route (ggf. Sammelzeit-Aufteilung)
    6 zeiten       Minuten je Einheit genau einmal festlegen, Tagesprüfung
    7 vorschläge   Report-Kanäle (vorschlaege/offen/unbekanntes_az/ohne_zeitwert)

Jede Phase liefert neue, JSON-fähige Strukturen und verändert ihre Eingaben
nie; spätere Phasen referenzieren frühere nur per ID.
"""
from __future__ import annotations

import datetime as _dt
import fnmatch
import math
import re
from dataclasses import asdict
from typing import Any

from zeit.intervalle import im_fenster, ueberlappen, vereinigte_minuten
from zeit.rechner import ZeitEingabeFehler, ZeitEintrag, dauer_minuten, summe_je_az
from zeiterfassung_config import mandat_vorgaben, verwerfen_regeln
from zuordnung import STUFE_TREFFER, Dokument, finde_kandidaten, unbekannte_az_angaben

GRUNDCODES = ("ausserhalb_zeitfenster", "privat", "dublette", "newsletter", "automatisch",
              "benachrichtigung", "kein_inhalt", "kurz", "beilaeufig")
ROUTEN = ("abrechenbar", "mandat_erfasst", "intern", "unbekanntes_az", "offen")
VORSCHLAG_ROUTEN = ("abrechenbar", "mandat_erfasst", "intern")
TEXT_MIN_ZEICHEN = 40

OHNE_ZEITWERT_HINWEIS = (
    "Kein Zeitwert konfiguriert (config.pauschale_minuten fehlt für {typen}) — "
    "Minuten manuell nachtragen; es wird kein Wert erfunden.")
NICHT_ZUORDENBAR_HINWEIS = (
    "Kein Mandat zugeordnet — Akte manuell wählen; es wird kein Aktenzeichen erfunden.")
MEHRDEUTIG_HINWEIS = (
    "Mehr als eine Akte kommt in Frage — die Kanzlei entscheidet, keine automatische "
    "Zuordnung.")
UNBEKANNTES_AZ_HINWEIS = (
    "Aktenzeichen-Angabe ohne passendes Mandat in kontext/mandate/ — neues Mandat "
    "anlegen? Es wird keine Akte geraten.")
UEBERLAPPUNG_HINWEIS = (
    "Zeitliche Überlappung — nicht beide Zeiträume in voller Länge abrechnen; die "
    "Kanzlei löst die Doppelerfassung auf.")

_PRAEFIX_RE = re.compile(r"^\s*(?:(?:aw|re|wg|fw|fwd)\s*:\s*)+", re.IGNORECASE)


# --------------------------------------------------------------------------
# Text-Helfer
# --------------------------------------------------------------------------

def norm_betreff(text: str) -> str:
    """Thread-Schlüssel: Antwort-/Weiterleitungs-Präfixe weg, Whitespace
    kollabiert, casefold."""
    return " ".join(_PRAEFIX_RE.sub("", text or "").split()).casefold()


def _wort_re(wort: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(wort.strip()) + r"(?!\w)", re.IGNORECASE)


def wort_trifft(wort: str, text: str) -> bool:
    """Stichwort als ganzes Wort (Wortgrenze, Groß-/Kleinschreibung egal)."""
    return bool(_wort_re(wort).search(text or ""))


def muster_trifft(muster: list[str], wert: str) -> str | None:
    """Erstes passende Muster (`*`/`?`-Platzhalter, Groß-/Kleinschreibung
    egal) oder `None`."""
    for m in muster:
        if wert and fnmatch.fnmatchcase(wert.casefold(), m.casefold()):
            return m
    return None


# --------------------------------------------------------------------------
# Phase 3 · bereinigung
# --------------------------------------------------------------------------

def _dubletten_schluessel(spur: dict[str, Any]) -> tuple:
    minute = spur["zeitpunkt"].astimezone(_dt.timezone.utc).replace(second=0, microsecond=0)
    gegenseite = tuple(sorted(" ".join(g.split()).casefold() for g in spur["gegenseite"]))
    return (spur["quelle_typ"], minute.isoformat(), norm_betreff(spur["betreff"]), gegenseite)


def bereinigung(spuren: list[dict[str, Any]], config: dict[str, Any],
                fenster: tuple) -> dict[str, Any]:
    """Prüfreihenfolge fest (GRUNDCODES); die erste zutreffende Prüfung
    bestimmt den Grundcode. Jede Spur landet in genau einer Liste."""
    regeln = verwerfen_regeln(config)
    behalten: list[str] = []
    verworfen: list[dict[str, Any]] = []
    erste: dict[tuple, str] = {}

    for s in spuren:
        typ, betreff = s["quelle_typ"], s["betreff"]
        eintrag: dict[str, Any] | None = None
        if not im_fenster(s["zeitpunkt"], fenster):
            eintrag = {"grund": "ausserhalb_zeitfenster",
                       "detail": f"Zeitpunkt {s['zeitpunkt'].isoformat()} liegt außerhalb "
                                 f"des Zeitfensters"}
        elif typ == "kalender" and s["privat"]:
            eintrag = {"grund": "privat", "detail": "Termin ist als privat markiert"}
        else:
            schluessel = _dubletten_schluessel(s)
            if schluessel in erste:
                eintrag = {"grund": "dublette", "dublette_von": erste[schluessel],
                           "detail": "gleiche Quelle, gleiche Minute, gleicher Betreff, "
                                     "gleiche Gegenseite"}
            else:
                erste[schluessel] = s["id"]
        if eintrag is None and typ == "mail":
            if s["newsletter"]:
                eintrag = {"grund": "newsletter", "detail": "Mail als Newsletter markiert"}
            elif (m := muster_trifft(regeln["absender_muster"], s["absender"])):
                eintrag = {"grund": "newsletter",
                           "detail": f"Absender passt verwerfen.absender_muster '{m}'"}
        if eintrag is None:
            praefix = next((p for p in regeln["betreff_praefixe"]
                            if betreff.strip().casefold().startswith(p.casefold())), None)
            if typ == "mail" and s["automatisch"]:
                eintrag = {"grund": "automatisch", "detail": "Mail als automatisch markiert"}
            elif praefix is not None:
                eintrag = {"grund": "automatisch",
                           "detail": f"Betreff beginnt mit '{praefix}'"}
        if eintrag is None and typ == "mail":
            if (m := muster_trifft(regeln["benachrichtigung_absender"], s["absender"])):
                eintrag = {"grund": "benachrichtigung",
                           "detail": f"Absender passt verwerfen.benachrichtigung_absender '{m}'"}
        if eintrag is None:
            if typ == "mail" and not betreff.strip() and not s["anhaenge"]:
                eintrag = {"grund": "kein_inhalt", "detail": "Betreff leer und keine Anhänge"}
            elif typ == "chat" and s["anzahl_nachrichten"] == 0:
                eintrag = {"grund": "kein_inhalt", "detail": "Chat ohne Nachrichten"}
        if eintrag is None and s["intervall"] is not None \
                and s["dauer_minuten"] < regeln["mindestminuten"]:
            eintrag = {"grund": "kurz",
                       "detail": f"{s['dauer_minuten']} Minute(n) < verwerfen.mindestminuten "
                                 f"{regeln['mindestminuten']}"}
        if eintrag is None:
            wort = next((w for w in regeln["stichworte"] if wort_trifft(w, betreff)), None)
            if wort is not None:
                eintrag = {"grund": "beilaeufig",
                           "detail": f"Betreff enthält verwerfen.stichworte '{wort}'"}

        if eintrag is None:
            behalten.append(s["id"])
        else:
            verworfen.append({"id": s["id"], **eintrag})
    return {"behalten": behalten, "verworfen": verworfen}


# --------------------------------------------------------------------------
# Phase 4 · einheiten
# --------------------------------------------------------------------------

def einheiten(spuren: list[dict[str, Any]], behalten: list[str],
              config: dict[str, Any]) -> list[dict[str, Any]]:
    """`mail`/`chat`: gleicher Ortstag + gleicher normalisierter Betreff = eine
    Einheit (Thread). Alle anderen Quellen: je Spur eine Einheit. Reihenfolge
    und IDs folgen der Eingabereihenfolge."""
    behalten_set = set(behalten)
    liste: list[dict[str, Any]] = []
    threads: dict[tuple[str, str], dict[str, Any]] = {}
    nach_id = {s["id"]: s for s in spuren}
    for s in spuren:
        if s["id"] not in behalten_set:
            continue
        schluessel = None
        if s["quelle_typ"] in ("mail", "chat") and norm_betreff(s["betreff"]):
            schluessel = (s["datum"], norm_betreff(s["betreff"]))
        if schluessel is not None and schluessel in threads:
            threads[schluessel]["spuren"].append(s["id"])
            continue
        einheit = {"id": f"E{len(liste) + 1}", "datum": s["datum"], "spuren": [s["id"]],
                   "betreff": s["betreff"]}
        liste.append(einheit)
        if schluessel is not None:
            threads[schluessel] = einheit

    intern_stichworte = config.get("intern_stichworte", [])
    for e in liste:
        betreffe = [nach_id[i]["betreff"] for i in e["spuren"]]
        e["quelle_typen"] = sorted({nach_id[i]["quelle_typ"] for i in e["spuren"]})
        intern = any(wort_trifft(w, b) for w in intern_stichworte for b in betreffe)
        e["klasse_vorlaeufig"] = "intern" if intern else "mandat"
    return liste


# --------------------------------------------------------------------------
# Phase 5 · zuordnung
# --------------------------------------------------------------------------

def _dokument(spuren: list[dict[str, Any]]) -> Dokument:
    def eindeutig(werte):
        aus: list[str] = []
        for w in werte:
            if w and w.strip() and w.strip() not in aus:
                aus.append(w.strip())
        return aus
    return Dokument(
        betreff=" | ".join(eindeutig(s["betreff"] for s in spuren)),
        absender_name=" ".join(eindeutig(s["absender"] for s in spuren)),
        textauszug=" ".join(eindeutig(p for s in spuren for p in s["personen"])),
        pfade=tuple(eindeutig(s.get("pfad", "") for s in spuren)))


def _suffix(i: int) -> str:
    """0 -> a, 25 -> z, 26 -> aa …"""
    text = ""
    i += 1
    while i:
        i, rest = divmod(i - 1, 26)
        text = chr(97 + rest) + text
    return text


def zuordnung(einheiten_stufe: list[dict[str, Any]], nach_id: dict[str, dict[str, Any]],
              mandate: list, config: dict[str, Any]) -> list[dict[str, Any]]:
    bekannte_az = [m.az for m in mandate]
    ergebnis: list[dict[str, Any]] = []
    for e in einheiten_stufe:
        spuren = [nach_id[i] for i in e["spuren"]]
        dokument = _dokument(spuren)
        kandidaten = finde_kandidaten(dokument, mandate)
        treffer = [k for k in kandidaten if k.kategorie == STUFE_TREFFER]
        if len(treffer) == 1:
            status = "eindeutig"
        elif kandidaten:
            status = "mehrdeutig"
        else:
            status = "nicht_zuordenbar"
        unbekannt = unbekannte_az_angaben(f"{dokument.betreff} | {dokument.textauszug}",
                                          bekannte_az)

        az = None
        vorgaben: dict[str, Any] = {}
        if status == "eindeutig":
            az = treffer[0].az
            vorgaben = mandat_vorgaben(config, az)
            route = "abrechenbar" if vorgaben["abrechnung"] == "stunden" else "mandat_erfasst"
        elif unbekannt:
            route = "unbekanntes_az"
        elif e["klasse_vorlaeufig"] == "intern" and status == "nicht_zuordenbar":
            route = "intern"
            az = config.get("intern_az")
        else:
            route = "offen"

        basis = {"einheit": e["id"], "datum": e["datum"], "spuren": list(e["spuren"]),
                 "betreff": e["betreff"], "zuordnung_status": status, "az": az,
                 "route": route,
                 "zuordnung": asdict(treffer[0]) if status == "eindeutig" else None,
                 "kandidaten": [asdict(k) for k in kandidaten],
                 "unbekannte_az": unbekannt}
        if status == "eindeutig":
            basis["abrechnung"] = vorgaben["abrechnung"]

        if status == "eindeutig" and vorgaben["sammelzeit_verboten"] and len(spuren) > 1:
            for i, s in enumerate(spuren):
                ergebnis.append({**basis, "einheit": f"{e['id']}{_suffix(i)}",
                                 "geteilt_aus": e["id"], "datum": s["datum"],
                                 "spuren": [s["id"]], "betreff": s["betreff"]})
        else:
            ergebnis.append(basis)
    return ergebnis


# --------------------------------------------------------------------------
# Phase 6 · zeiten
# --------------------------------------------------------------------------

def _spur_stichworte(s: dict[str, Any]) -> list[str]:
    """Nur Fakten aus den Metadaten — nichts Formuliertes, nichts Erfundenes."""
    typ = s["quelle_typ"]
    aus: list[str] = []
    if typ == "kalender":
        aus.append(s["betreff"].strip())
        if s["ort"].strip():
            aus.append(f"Ort: {s['ort'].strip()}")
        if s["personen"]:
            aus.append(f"Teilnehmerzahl: {len(s['personen'])}")
    elif typ == "mail":
        if s["betreff"].strip():
            aus.append(s["betreff"].strip())
        aus.append(f"E-Mail {s['richtung']}")
    elif typ == "chat":
        if s["betreff"].strip():
            aus.append(s["betreff"].strip())
        aus.append("Chat")
        aus.append(f"Teilnehmerzahl: {len(s['personen'])}")
    elif typ == "anruf":
        aus.append(f"Telefonat {s['richtung']}")
        aus.append(f"Gegenstelle: {s['gegenstelle'].strip()}")
    elif typ == "dokument":
        aktion = f" {s['aktion']}" if s["aktion"] else ""
        aus.append(f"Dokument{aktion}: {s['betreff'].strip()}")
    elif typ == "aktivitaet":
        aus.append(s["betreff"].strip())
        if s["anwendung"].strip():
            aus.append(f"Anwendung: {s['anwendung'].strip()}")
    return [a for a in aus if a]


def _ohne_sperrwoerter(stichworte: list[str], sperrwoerter: list[str]
                       ) -> tuple[list[str], list[str]]:
    entfernt: list[str] = []
    aus: list[str] = []
    for sw in stichworte:
        for wort in sperrwoerter:
            neu = _wort_re(wort).sub(" ", sw)
            if neu != sw:
                if wort not in entfernt:
                    entfernt.append(wort)
                sw = neu
        sw = " ".join(sw.split()).strip(" -–:,;")
        if sw:
            aus.append(sw)
    return aus, entfernt


def _taetigkeitsart(spuren: list[dict[str, Any]], config: dict[str, Any]
                    ) -> tuple[str | None, str | None]:
    """(taetigkeitsart, lücken-grund). Erste passende Regel gewinnt."""
    regeln = config.get("taetigkeitsart_regeln", [])
    erlaubt = config.get("taetigkeitsarten", [])
    if not regeln and not erlaubt:
        return None, None  # Kanzlei nutzt keine Tätigkeitsarten
    typen = {s["quelle_typ"] for s in spuren}
    for r in regeln:
        if "quelle_typ" in r and r["quelle_typ"] not in typen:
            continue
        if "stichwort" in r and not any(wort_trifft(r["stichwort"], s["betreff"]) for s in spuren):
            continue
        if r["taetigkeitsart"] in erlaubt:
            return r["taetigkeitsart"], None
        return None, (f"Regel ergibt '{r['taetigkeitsart']}', das nicht in "
                      f"config.taetigkeitsarten steht")
    return None, "keine taetigkeitsart_regeln-Regel trifft"


def zeiten(zuordnung_stufe: list[dict[str, Any]], nach_id: dict[str, dict[str, Any]],
           config: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]],
                                            list[dict[str, Any]]]:
    """Liefert (zeiten-stufe, warnungen, hinweise)."""
    pauschalen = config.get("pauschale_minuten", {})
    zph = config.get("zeichen_pro_stunde")
    grenze = config["tageshoechstminuten"]
    sperrwoerter = config.get("sperrwoerter_mandant", [])
    warnungen: list[dict[str, Any]] = []
    hinweise: list[dict[str, Any]] = []
    stufe: list[dict[str, Any]] = []

    for z in zuordnung_stufe:
        spuren = [nach_id[i] for i in z["spuren"]]
        intervalle = [s["intervall"] for s in spuren if s["intervall"] is not None]
        pauschal = [s for s in spuren if s["intervall"] is None]
        fehlend = sorted({s["quelle_typ"] for s in pauschal} - set(pauschalen))
        intervall_minuten = vereinigte_minuten(intervalle)
        pauschal_minuten = sum(pauschalen.get(s["quelle_typ"], 0) for s in pauschal)
        minuten = None if fehlend else intervall_minuten + pauschal_minuten

        sichtbarkeit = "mandant" if z["route"] in ("abrechenbar", "mandat_erfasst") else "intern"
        stichworte: list[str] = []
        for s in spuren:
            for sw in _spur_stichworte(s):
                if sw not in stichworte:
                    stichworte.append(sw)
        if sichtbarkeit == "mandant" and sperrwoerter:
            stichworte, entfernt = _ohne_sperrwoerter(stichworte, sperrwoerter)
            for wort in entfernt:
                hinweise.append({"typ": "sperrwort_entfernt", "einheit": z["einheit"],
                                 "wort": wort,
                                 "hinweis": "Sperrwort aus den Stichworten eines "
                                            "mandantensichtbaren Eintrags entfernt."})
        if not stichworte:
            stichworte = [f"Tätigkeit ({', '.join(sorted({s['quelle_typ'] for s in spuren}))})"]

        art, luecke = _taetigkeitsart(spuren, config)
        if luecke is not None:
            hinweise.append({"typ": "taetigkeitsart_luecke", "einheit": z["einheit"],
                             "hinweis": f"Tätigkeitsart offen: {luecke} — die Kanzlei wählt."})

        stufe.append({"einheit": z["einheit"], "datum": z["datum"], "route": z["route"],
                      "az": z["az"], "minuten": minuten, "intervall_minuten": intervall_minuten,
                      "pauschal_minuten": pauschal_minuten, "fehlende_pauschale": fehlend,
                      "kuerzung": None, "sichtbarkeit": sichtbarkeit,
                      "stichworte": stichworte, "taetigkeitsart": art})

    # Tagesprüfung: nur interne Einheiten werden gekürzt, nie mandatsbezogene.
    for datum in sorted({e["datum"] for e in stufe}):
        tag = [e for e in stufe if e["datum"] == datum and e["minuten"] is not None]
        summe = sum(e["minuten"] for e in tag)
        if summe <= grenze:
            continue
        ueber = summe - grenze
        interne = sorted((e for e in tag if e["route"] == "intern"),
                         key=lambda e: -e["minuten"])  # stabil: Eingabereihenfolge bei Gleichstand
        for e in interne:
            kuerzung = min(ueber, e["minuten"] - 1)  # nie auf 0 — der Eintrag bleibt sichtbar
            if kuerzung <= 0:
                continue
            e["kuerzung"] = {"vorher": e["minuten"], "nachher": e["minuten"] - kuerzung}
            e["minuten"] -= kuerzung
            ueber -= kuerzung
            if ueber == 0:
                break
        if ueber > 0:
            warnungen.append({
                "typ": "tageshoechstwert_ueberschritten", "datum": datum,
                "summe_minuten": sum(e["minuten"] for e in tag), "grenze_minuten": grenze,
                "hinweis": "Tagessumme über config.tageshoechstminuten; abrechenbare "
                           "Zeit wird nicht gekürzt — die Kanzlei prüft den Tag."})

    # Text folgt der Zeit: Budget erst nach der endgültigen Minutenzahl.
    for e in stufe:
        e["abrechenbar_minuten"] = (e["minuten"] if e["route"] == "abrechenbar"
                                    else 0 if e["route"] in ("mandat_erfasst", "intern")
                                    else None)
        if e["minuten"] is None:
            e["abrechenbar_minuten"] = None
        e["text_max_zeichen"] = (max(TEXT_MIN_ZEICHEN, math.ceil(e["minuten"] * zph / 60))
                                 if zph and e["minuten"] is not None else None)

    warnungen.extend(_ueberlappungen(zuordnung_stufe, nach_id))
    return stufe, warnungen, hinweise


def _ueberlappungen(zuordnung_stufe: list[dict[str, Any]],
                    nach_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Warnung für Einheiten verschiedener (oder unbekannter) Akten, deren
    Zeiträume sich schneiden."""
    mit_zeit = [(z, [nach_id[i] for i in z["spuren"] if nach_id[i]["intervall"] is not None])
                for z in zuordnung_stufe]
    mit_zeit = [(z, sp) for z, sp in mit_zeit if sp]
    warnungen: list[dict[str, Any]] = []
    for i in range(len(mit_zeit)):
        for j in range(i + 1, len(mit_zeit)):
            (za, spa), (zb, spb) = mit_zeit[i], mit_zeit[j]
            if za["az"] is not None and za["az"] == zb["az"]:
                continue
            paar = next(((a, b) for a in spa for b in spb
                         if ueberlappen(a["intervall"], b["intervall"])), None)
            if paar is None:
                continue
            a, b = paar
            warnungen.append({
                "typ": "ueberlappung",
                "einheit_a": {"einheit": za["einheit"], "az": za["az"], "betreff": a["betreff"],
                              "start": a["start"], "ende": a["ende"]},
                "einheit_b": {"einheit": zb["einheit"], "az": zb["az"], "betreff": b["betreff"],
                              "start": b["start"], "ende": b["ende"]},
                "hinweis": UEBERLAPPUNG_HINWEIS})
    return warnungen


# --------------------------------------------------------------------------
# Phase 7 · vorschläge
# --------------------------------------------------------------------------

def _leistung(z: dict[str, Any], zt: dict[str, Any], spuren: list[dict[str, Any]]) -> dict[str, Any]:
    """Fertiger `taetigkeitstext-rvg`-Eintrag. Einspur-Termine behalten wie
    bisher `start`/`ende` (dann `minuten: null`), sofern der Abnehmer daraus
    exakt dieselbe Minutenzahl errechnet; sonst trägt der Eintrag `minuten`."""
    leistung = {"datum": z["datum"], "az": z["az"], "minuten": zt["minuten"],
                "start": None, "ende": None, "stichworte": list(zt["stichworte"]),
                "quelle": spuren[0]["quelle_typ"]}
    if len(spuren) == 1 and spuren[0]["quelle_typ"] == "kalender" and zt["kuerzung"] is None:
        s = spuren[0]
        try:
            gleich = dauer_minuten(start=s["start"], ende=s["ende"], minuten=None) == zt["minuten"]
        except (ZeitEingabeFehler, TypeError):
            gleich = False
        if gleich:
            leistung.update(minuten=None, start=s["start"], ende=s["ende"])
    return leistung


def vorschlaege(zuordnung_stufe: list[dict[str, Any]], zeiten_stufe: list[dict[str, Any]],
                nach_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Jede (ggf. geteilte) Einheit landet in genau einem Kanal."""
    zeit_je = {e["einheit"]: e for e in zeiten_stufe}
    kanaele: dict[str, list[dict[str, Any]]] = {
        "vorschlaege": [], "offen": [], "unbekanntes_az": [], "ohne_zeitwert": []}
    for z in zuordnung_stufe:
        zt = zeit_je[z["einheit"]]
        spuren = [nach_id[i] for i in z["spuren"]]
        kopf = {"einheit": z["einheit"], "datum": z["datum"], "betreff": z["betreff"],
                "spuren": list(z["spuren"])}
        if zt["minuten"] is None:
            kanaele["ohne_zeitwert"].append({
                **kopf, "route": z["route"], "az": z["az"],
                "zuordnung_status": z["zuordnung_status"], "kandidaten": z["kandidaten"],
                "fehlende_pauschale": zt["fehlende_pauschale"],
                "hinweis": OHNE_ZEITWERT_HINWEIS.format(
                    typen=", ".join(zt["fehlende_pauschale"]))})
        elif z["route"] in VORSCHLAG_ROUTEN:
            kanaele["vorschlaege"].append({
                "einheit": z["einheit"], "az": z["az"], "route": z["route"],
                "sichtbarkeit": zt["sichtbarkeit"], "minuten": zt["minuten"],
                "abrechenbar_minuten": zt["abrechenbar_minuten"],
                "text_max_zeichen": zt["text_max_zeichen"],
                "taetigkeitsart": zt["taetigkeitsart"],
                "leistung": _leistung(z, zt, spuren),
                "belege": {"spuren": list(z["spuren"]), "zuordnung": z["zuordnung"]},
                "status": "zu_bestaetigen"})
        elif z["route"] == "unbekanntes_az":
            kanaele["unbekanntes_az"].append({
                **kopf, "az_angaben": z["unbekannte_az"], "minuten": zt["minuten"],
                "zuordnung_status": z["zuordnung_status"], "kandidaten": z["kandidaten"],
                "hinweis": UNBEKANNTES_AZ_HINWEIS})
        else:
            kanaele["offen"].append({
                **kopf, "minuten": zt["minuten"], "zuordnung_status": z["zuordnung_status"],
                "kandidaten": z["kandidaten"],
                "hinweis": MEHRDEUTIG_HINWEIS if z["zuordnung_status"] == "mehrdeutig"
                else NICHT_ZUORDENBAR_HINWEIS})
    return kanaele


def summen(kanaele: dict[str, Any], zeiten_stufe: list[dict[str, Any]]) -> dict[str, Any]:
    vs = [v for v in kanaele["vorschlaege"] if v["az"] is not None]
    je_az = summe_je_az([ZeitEintrag(az=v["az"], datum=v["leistung"]["datum"],
                                     minuten=v["minuten"]) for v in vs])
    abrechenbar = summe_je_az([ZeitEintrag(az=v["az"], datum=v["leistung"]["datum"],
                                           minuten=v["abrechenbar_minuten"]) for v in vs])
    je_route: dict[str, int] = {}
    je_tag: dict[str, int] = {}
    for e in zeiten_stufe:
        if e["minuten"] is None:
            continue
        je_route[e["route"]] = je_route.get(e["route"], 0) + e["minuten"]
        je_tag[e["datum"]] = je_tag.get(e["datum"], 0) + e["minuten"]
    return {
        "je_az": dict(sorted(je_az.items())),
        "abrechenbar_je_az": dict(sorted(abrechenbar.items())),
        "je_route": {r: je_route[r] for r in ROUTEN if r in je_route},
        "je_tag": dict(sorted(je_tag.items())),
        "minuten_gesamt": sum(v["minuten"] for v in kanaele["vorschlaege"]),
    }
