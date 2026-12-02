#!/usr/bin/env python3
"""passive-zeiterfassung — deterministische Phasen-Pipeline (P2/P3).

Macht aus den digitalen Arbeitsspuren eines Berufsträgers (Kalender, Mails,
Chats, Anrufe, Dokumente, Aktivitäten — nur **Metadaten**) bestätigungsfähige
Zeiteinträge je Akte und gibt bestätigte Einträge als CSV und
Actaport-Import-Datei aus. Die Kanzlei erfasst nicht mehr, sie bestätigt.

## Phasen (jede schreibt ihre eigene, eingefrorene Stufe in den Report)

    1 einrichtung  Config Kanzlei < Team < Person, Zeitfenster, Zeitzone
    2 erfassung    Spuren je Quelle, stabile ID `<quelle_typ>-<index>`
    3 bereinigung  behalten oder verwerfen (genau ein Grundcode)
    4 einheiten    Threads/Spuren zu Arbeitseinheiten
    5 zuordnung    Einheit -> Akte + Route (core/calc/zuordnung)
    6 zeiten       Minuten je Einheit genau einmal (core/calc/zeit)
    7 vorschläge   Report zum Bestätigen (Modus `vorschlagen`, Default)
    8 export       bestätigte Einträge -> CSV + Actaport (Modus `export`)

## Deterministik-Grenze (P3)

Jede Minute kommt aus `start`/`ende` (Intervall-Vereinigung) oder aus einer
Kanzlei-Pauschale je Quelle; fehlt die Pauschale, bleibt die Einheit ohne
Zeitwert (Lücke). Kein Aktenzeichen, kein Datum, keine Minute wird geraten.
Der Executor schreibt nie eine Zeiterfassung in eine Kanzleisoftware — der
Export erzeugt nur Dateien, kein Netzwerkzugriff.

## CLI

    python3 executor.py [--modus vorschlagen] --kontext <dir>
        [--termine f] [--mails f] [--chats f] [--anrufe f] [--dokumente f]
        [--aktivitaeten f] [--config-kanzlei f] [--config-team f]
        [--config-person f] [--config f (= --config-kanzlei)]
        [--von JJJJ-MM-TT] [--bis JJJJ-MM-TT] [--bis-stufe <stufe>]
        [--output report.json]

    python3 executor.py --modus export --bestaetigt bestaetigt.json
        --ausgabe-verzeichnis <dir> [--config-* …] [--output report.json]

Feldkontrakt: schema/README.md. Exit-Codes: 0 = Report erzeugt,
2 = Eingabefehler (kein Traceback).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

# Plugin-Wurzel: skills/<skill>/executor.py -> <plugin>/core.
_SKILL = Path(__file__).resolve().parent
_CORE = _SKILL.parents[1] / "core"
sys.path[:0] = [str(p) for p in (_SKILL, _CORE, _CORE / "calc", _CORE / "adapters")
                if str(p) not in sys.path]

from cli import CliFehler, schreibe_report  # noqa: E402
from context.schema import KontextEingabeFehler, lese_kontext_mandate  # noqa: E402
from zeit.intervalle import tagesfenster_utc, zone  # noqa: E402
from zeit.rechner import ZeitEingabeFehler  # noqa: E402
from zeiterfassung_config import EingabeFehler, lade_config  # noqa: E402
from zeiterfassung_export import (  # noqa: E402
    baue_export,
    lese_bestaetigt,
    lese_vorschlag_report,
    schreibe_export,
)
from zeiterfassung_phasen import (  # noqa: E402
    bereinigung,
    einheiten,
    summen,
    vorschlaege,
    zeiten,
    zuordnung,
)
from zeiterfassung_quellen import QUELLEN, lese_quelle, spur_stufe  # noqa: E402

ERZEUGT_VON = "passive-zeiterfassung/executor.py"
STUFEN = ("erfassung", "bereinigung", "einheiten", "zuordnung", "zeiten")

DETERMINISTIK = ("Alle Minuten-, Datums- und Zuordnungswerte in diesem Report "
                 "sind Executor-Ergebnisse (P3), nicht modellgeneriert.")


def _einfrieren(daten: Any) -> Any:
    """Unabhängige JSON-Kopie: eine eingefrorene Stufe teilt keine Objekte
    mit späteren Phasen und kann von ihnen nicht verändert werden."""
    return json.loads(json.dumps(daten, ensure_ascii=False))


def _datum(wert: str | None, flag: str) -> _dt.date | None:
    if wert is None:
        return None
    try:
        return _dt.date.fromisoformat(wert)
    except ValueError as exc:
        raise EingabeFehler(f"{flag}: muss ein Datum JJJJ-MM-TT sein, ist: {wert!r}") from exc


def fuehre_pipeline(spuren: list[dict[str, Any]], mandate: list, config: dict[str, Any],
                    fenster: tuple, bis_stufe: str | None = None) -> dict[str, Any]:
    """Phasen 2–7. Liefert {"stufen": …} und — bei vollem Lauf — die
    Report-Kanäle. Jede Stufe wird beim Abschluss ihrer Phase eingefroren;
    spätere Phasen bekommen nur Kopien davon."""
    nach_id = {s["id"]: s for s in spuren}
    stufen: dict[str, Any] = {}
    ergebnis: dict[str, Any] = {"stufen": stufen}

    stufen["erfassung"] = _einfrieren({"spuren": [spur_stufe(s) for s in spuren]})
    if bis_stufe == "erfassung":
        return ergebnis
    stufen["bereinigung"] = _einfrieren(bereinigung(spuren, config, fenster))
    if bis_stufe == "bereinigung":
        return ergebnis
    stufen["einheiten"] = _einfrieren(
        einheiten(spuren, list(stufen["bereinigung"]["behalten"]), config))
    if bis_stufe == "einheiten":
        return ergebnis
    stufen["zuordnung"] = _einfrieren(
        zuordnung(_einfrieren(stufen["einheiten"]), nach_id, mandate, config))
    if bis_stufe == "zuordnung":
        return ergebnis
    zeiten_stufe, warnungen, hinweise = zeiten(_einfrieren(stufen["zuordnung"]), nach_id, config)
    stufen["zeiten"] = _einfrieren(zeiten_stufe)
    if bis_stufe == "zeiten":
        return ergebnis

    kanaele = vorschlaege(_einfrieren(stufen["zuordnung"]), _einfrieren(stufen["zeiten"]),
                          nach_id)
    anzahl_in_einheiten = sum(len(e["spuren"]) for e in stufen["einheiten"])
    anzahl_verworfen = len(stufen["bereinigung"]["verworfen"])
    je_quelle: dict[str, int] = {}
    for s in spuren:
        je_quelle[s["quelle_typ"]] = je_quelle.get(s["quelle_typ"], 0) + 1
    ergebnis.update(kanaele)
    ergebnis.update({
        "verworfen": _einfrieren(stufen["bereinigung"]["verworfen"]),
        "warnungen": warnungen,
        "hinweise": [h for s in spuren for h in s.get("ortszeit_hinweise", [])] + hinweise,
        "summen": summen(kanaele, stufen["zeiten"]),
        "zaehler": {
            "anzahl_roh": len(spuren),
            "anzahl_roh_je_quelle": je_quelle,
            "anzahl_in_einheiten": anzahl_in_einheiten,
            "anzahl_verworfen": anzahl_verworfen,
            "invariante_roh_gleich_einheiten_plus_verworfen":
                len(spuren) == anzahl_in_einheiten + anzahl_verworfen,
            "anzahl_einheiten": len(stufen["einheiten"]),
            "anzahl_zuordnungseinheiten": len(stufen["zuordnung"]),
            **{f"anzahl_{k}": len(v) for k, v in kanaele.items()},
        },
    })
    return ergebnis


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modus", choices=("vorschlagen", "export"), default="vorschlagen")
    for quelle_typ, (flag, wurzel, _f, _p) in QUELLEN.items():
        parser.add_argument(flag, help=f"{quelle_typ}-Metadaten (JSON, {{\"{wurzel}\": [...]}})")
    parser.add_argument("--kontext", help="kontext/-Verzeichnis (Mandate) — Pflicht im "
                                          "Modus vorschlagen")
    parser.add_argument("--config-kanzlei", help="Config-Ebene Kanzlei (JSON)")
    parser.add_argument("--config", dest="config_alt",
                        help="Alias für --config-kanzlei (rückwärtskompatibel)")
    parser.add_argument("--config-team", help="Config-Ebene Team (JSON)")
    parser.add_argument("--config-person", help="Config-Ebene Person (JSON)")
    parser.add_argument("--von", help="Zeitfenster ab Tag JJJJ-MM-TT (inklusive)")
    parser.add_argument("--bis", help="Zeitfenster bis Tag JJJJ-MM-TT (inklusive)")
    parser.add_argument("--bis-stufe", choices=STUFEN,
                        help="Pipeline nach dieser Stufe anhalten (nur meta + stufen)")
    parser.add_argument("--bestaetigt", help="bestätigte Einträge (JSON) — Modus export")
    parser.add_argument("--report", dest="vorschlag_report",
                        help="Vorschlags-Report (JSON) — Modus export, optional: "
                             "Abweichungen der bestätigten Minuten werden gewarnt")
    parser.add_argument("--ausgabe-verzeichnis", help="Zielverzeichnis der Exporte — Modus export")
    parser.add_argument("--output", help="Zieldatei für den JSON-Report (Default: stdout)")
    return parser


def _config_pfade(args: argparse.Namespace) -> dict[str, Path | None]:
    if args.config_kanzlei and args.config_alt:
        raise EingabeFehler("--config ist ein Alias für --config-kanzlei — nur eines angeben")
    kanzlei = args.config_kanzlei or args.config_alt
    return {"kanzlei": Path(kanzlei) if kanzlei else None,
            "team": Path(args.config_team) if args.config_team else None,
            "person": Path(args.config_person) if args.config_person else None}


def _vorschlagen(args: argparse.Namespace) -> dict[str, Any]:
    quellen = {t: getattr(args, flag[2:]) for t, (flag, *_r) in QUELLEN.items()}
    if not any(quellen.values()):
        raise EingabeFehler("mindestens eine Quelle ist erforderlich ("
                            + ", ".join(f[0] for f in QUELLEN.values()) + ")")
    if not args.kontext:
        raise EingabeFehler("--kontext ist im Modus vorschlagen erforderlich")
    kontext_dir = Path(args.kontext)
    if not kontext_dir.is_dir():
        raise EingabeFehler(f"kontext-Verzeichnis nicht gefunden: {kontext_dir}")

    config_pfade = _config_pfade(args)
    config, herkunft = lade_config(config_pfade)
    tz = zone(config["zeitzone"])
    von, bis = _datum(args.von, "--von"), _datum(args.bis, "--bis")
    try:
        fenster = tagesfenster_utc(von, bis, tz)
    except ZeitEingabeFehler as exc:
        raise EingabeFehler(f"Zeitfenster: {exc}") from exc

    spuren: list[dict[str, Any]] = []
    for quelle_typ, pfad in quellen.items():
        if pfad:
            spuren.extend(lese_quelle(quelle_typ, Path(pfad), tz))
    mandate, mandat_warnungen = lese_kontext_mandate(kontext_dir)

    meta = {
        "erzeugt_von": ERZEUGT_VON,
        "modus": "vorschlagen",
        "quellen": {t: (str(p) if p else None) for t, p in quellen.items()},
        "kontext_verzeichnis": str(kontext_dir),
        "config_dateien": {k: (str(p) if p else None) for k, p in config_pfade.items()},
        "config": config,
        "config_herkunft": herkunft,
        "zeitfenster": {"von": args.von, "bis": args.bis, "zeitzone": config["zeitzone"],
                        "utc_start": fenster[0].isoformat() if fenster[0] else None,
                        "utc_ende": fenster[1].isoformat() if fenster[1] else None},
        "mandat_warnungen": mandat_warnungen,
        "deterministik": DETERMINISTIK,
    }
    ergebnis = fuehre_pipeline(spuren, mandate, config, fenster, args.bis_stufe)
    return {"meta": meta, **ergebnis}


def _export(args: argparse.Namespace) -> dict[str, Any]:
    if not args.bestaetigt or not args.ausgabe_verzeichnis:
        raise EingabeFehler("Modus export braucht --bestaetigt und --ausgabe-verzeichnis")
    config_pfade = _config_pfade(args)
    config, herkunft = lade_config(config_pfade)
    tz = zone(config["zeitzone"])
    eintraege = lese_bestaetigt(Path(args.bestaetigt), tz)
    vorschlag = (lese_vorschlag_report(Path(args.vorschlag_report))
                 if args.vorschlag_report else None)
    csv_text, actaport, warnungen, hinweise = baue_export(eintraege, config, tz, vorschlag)
    dateien = schreibe_export(Path(args.ausgabe_verzeichnis), csv_text, actaport)
    return {
        "meta": {"erzeugt_von": ERZEUGT_VON, "modus": "export",
                 "bestaetigt": str(args.bestaetigt),
                 "vorschlag_report": (str(args.vorschlag_report)
                                      if args.vorschlag_report else None),
                 "ausgabe_verzeichnis": str(args.ausgabe_verzeichnis),
                 "config_dateien": {k: (str(p) if p else None) for k, p in config_pfade.items()},
                 "config_herkunft": herkunft,
                 "deterministik": DETERMINISTIK,
                 "hinweis": "Kein Upload: die Übertragung nach Actaport übernimmt die "
                            "Kanzlei über ihren eigenen Actaport-Zugang nach Freigabe."},
        "dateien": dateien,
        "anzahl_eintraege": len(eintraege),
        "anzahl_actaport_aufwaende": len(actaport["aufwaende"]),
        "luecken": actaport["luecken"],
        "warnungen": warnungen,
        "hinweise": hinweise,
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = _export(args) if args.modus == "export" else _vorschlagen(args)
        schreibe_report(report, args.output)
    except (EingabeFehler, KontextEingabeFehler, CliFehler, ZeitEingabeFehler) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
