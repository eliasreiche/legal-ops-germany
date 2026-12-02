"""Beispiel-Sync- und Integrations-Tests (P4) für passive-zeiterfassung.

- `beispiel-report.json` muss exakt dem entsprechen, was der Executor aktuell
  aus allen Beispiel-Quellen und den drei Config-Ebenen gegen
  `core/context/beispiel-kontext/` (read-only) erzeugt.
- `beispiel-leistungen.json` muss exakt die `leistung`-Objekte der Vorschläge
  sein; `beispiel-bestaetigt.json` muss zu den Vorschlägen passen.
- `beispiel-export/` und `beispiel-export-report.json` müssen exakt dem
  aktuellen Export aus `beispiel-bestaetigt.json` entsprechen.
- **Integrations-Round-Trip**: die Vorschläge → `leistungen.json` → laufen
  durch den ECHTEN `taetigkeitstext-rvg`-Executor (subprocess) → Exit 0 und
  konsistente Minuten. Erzwingt die Format-Kompatibilität zwischen Zulieferer
  und Abnehmer maschinell.
"""
from __future__ import annotations

import json
from pathlib import Path

from conftest import BEISPIEL_KONTEXT, SKILLS, lauf, report, schreibe  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
EXECUTOR = SKILL / "executor.py"
SCHEMA = SKILL / "schema"
TT_EXECUTOR = SKILLS / "taetigkeitstext-rvg" / "executor.py"

CONFIG_ARGS = ("--config-kanzlei", SCHEMA / "beispiel-config-kanzlei.json",
               "--config-team", SCHEMA / "beispiel-config-team.json",
               "--config-person", SCHEMA / "beispiel-config-person.json")


def _erzeuge_report() -> dict:
    return report(EXECUTOR,
                  "--termine", SCHEMA / "beispiel-termine.json",
                  "--mails", SCHEMA / "beispiel-mails.json",
                  "--chats", SCHEMA / "beispiel-chats.json",
                  "--anrufe", SCHEMA / "beispiel-anrufe.json",
                  "--dokumente", SCHEMA / "beispiel-dokumente.json",
                  "--aktivitaeten", SCHEMA / "beispiel-aktivitaeten.json",
                  *CONFIG_ARGS, "--von", "2026-07-06", "--bis", "2026-07-08",
                  "--kontext", BEISPIEL_KONTEXT)


def _ohne_pfade(r: dict) -> dict:
    """Pfad-Felder des Aufrufs (absolut/relativ je cwd) auf Dateinamen
    reduzieren — alles andere muss exakt übereinstimmen."""
    r = json.loads(json.dumps(r))
    meta = r["meta"]
    for gruppe in ("quellen", "config_dateien"):
        if gruppe in meta:
            meta[gruppe] = {k: (Path(v).name if v else v) for k, v in meta[gruppe].items()}
    for feld in ("kontext_verzeichnis", "bestaetigt", "ausgabe_verzeichnis",
                 "vorschlag_report"):
        if meta.get(feld):
            meta[feld] = Path(meta[feld]).name
    return r


def test_beispiel_report_ist_aktuell():
    gespeichert = json.loads((SCHEMA / "beispiel-report.json").read_text(encoding="utf-8"))
    assert _ohne_pfade(_erzeuge_report()) == _ohne_pfade(gespeichert), (
        "schema/beispiel-report.json ist veraltet — neu erzeugen (Befehl in schema/README.md)")


def test_beispiel_leistungen_ist_aktuell():
    r = _erzeuge_report()
    gespeichert = json.loads((SCHEMA / "beispiel-leistungen.json").read_text(encoding="utf-8"))
    assert gespeichert["eintraege"] == [v["leistung"] for v in r["vorschlaege"]]
    # Kein Takt hier — die Taktung macht taetigkeitstext-rvg downstream.
    assert gespeichert["config"] == {"takt_minuten": None}


def test_beispiel_bestaetigt_passt_zu_den_vorschlaegen():
    """Zahlen und Akte jedes bestätigten Eintrags stammen aus dem Vorschlag
    (P3) — nur der Text ist formuliert."""
    vorschlaege = {v["einheit"]: v for v in _erzeuge_report()["vorschlaege"]}
    bestaetigt = json.loads((SCHEMA / "beispiel-bestaetigt.json").read_text(encoding="utf-8"))
    assert bestaetigt["eintraege"]
    for e in bestaetigt["eintraege"]:
        v = vorschlaege[e["einheit"]]
        assert e["az"] == v["az"]
        assert e["datum"] == v["leistung"]["datum"]
        assert e["minuten"] == v["minuten"]
        assert e["abrechenbar_minuten"] == v["abrechenbar_minuten"]
        assert e["taetigkeitsart"] == v["taetigkeitsart"]
        assert e["text_max_zeichen"] == v["text_max_zeichen"]
        assert e.get("start") == v["leistung"]["start"]


def test_beispiel_export_ist_aktuell(tmp_path):
    ziel = tmp_path / "beispiel-export"
    frisch = report(EXECUTOR, "--modus", "export",
                    "--bestaetigt", SCHEMA / "beispiel-bestaetigt.json",
                    "--report", SCHEMA / "beispiel-report.json",
                    "--ausgabe-verzeichnis", ziel, *CONFIG_ARGS)
    # Die Beispiel-Bestätigung übernimmt alle Minuten unverändert.
    assert not [w for w in frisch["warnungen"] if w["typ"] == "abweichung_vom_vorschlag"]
    gespeichert = json.loads((SCHEMA / "beispiel-export-report.json").read_text(encoding="utf-8"))
    assert _ohne_pfade(frisch) == _ohne_pfade(gespeichert)
    for name in ("zeiterfassung.csv", "actaport-aufwaende.json"):
        assert (ziel / name).read_bytes() == (SCHEMA / "beispiel-export" / name).read_bytes(), (
            f"schema/beispiel-export/{name} ist veraltet")


def test_beispiel_alle_kanaele_belegt():
    """Die Beispieldaten demonstrieren jeden Ausgabekanal, jeden Grundcode
    und jede Route."""
    r = _erzeuge_report()
    assert {v["grund"] for v in r["verworfen"]} == {
        "ausserhalb_zeitfenster", "privat", "dublette", "newsletter", "automatisch",
        "benachrichtigung", "kein_inhalt", "kurz", "beilaeufig"}
    assert {z["route"] for z in r["stufen"]["zuordnung"]} == {
        "abrechenbar", "mandat_erfasst", "intern", "unbekanntes_az", "offen"}
    assert {o["zuordnung_status"] for o in r["offen"]} == {"mehrdeutig", "nicht_zuordenbar"}
    assert r["unbekanntes_az"] and r["ohne_zeitwert"]
    assert any(z.get("geteilt_aus") for z in r["stufen"]["zuordnung"])
    assert {w["typ"] for w in r["warnungen"]} == {"ueberlappung"}
    assert {h["typ"] for h in r["hinweise"]} == {"sperrwort_entfernt", "taetigkeitsart_luecke"}
    assert r["zaehler"]["invariante_roh_gleich_einheiten_plus_verworfen"] is True
    assert set(r["zaehler"]["anzahl_roh_je_quelle"]) == {
        "kalender", "mail", "chat", "anruf", "dokument", "aktivitaet"}


def test_beispiel_config_herkunft_aus_drei_ebenen():
    herkunft = _erzeuge_report()["meta"]["config_herkunft"]
    assert {"kanzlei", "team", "person"} <= set(herkunft.values())
    assert herkunft["pauschale_minuten"] == "team"
    assert herkunft["zeichen_pro_stunde"] == "person"
    assert herkunft["mandate.2026-001.stundensatz"] == "team"
    assert herkunft["mandate.2026-001.sammelzeit_verboten"] == "kanzlei"


# --------------------------------------------------------------------------
# Integrations-Round-Trip: leistungen.json -> taetigkeitstext-rvg-Executor
# --------------------------------------------------------------------------

def test_round_trip_durch_taetigkeitstext_rvg(tmp_path):
    r = _erzeuge_report()
    leistungen = {"eintraege": [v["leistung"] for v in r["vorschlaege"]],
                  "config": {"takt_minuten": None}}
    leistungen_pfad = schreibe(tmp_path / "leistungen.json", leistungen)

    ergebnis = lauf(TT_EXECUTOR, "--input", leistungen_pfad)
    # Exit 0: das Format des Zulieferers ist für den Abnehmer gültig.
    assert ergebnis.returncode == 0, ergebnis.stderr
    tt_report = json.loads(ergebnis.stdout)

    # Keine Lücke: jeder Vorschlag trägt ein az (intern über intern_az).
    assert tt_report["zusammenfassung"]["anzahl_ohne_az"] == 0
    assert tt_report["zusammenfassung"]["anzahl_eintraege"] == len(r["vorschlaege"])

    # Konsistente Minuten: die az-Summen beider Executor stimmen überein
    # (ohne Taktung ist minuten == minuten_getaktet).
    assert tt_report["summen"]["je_az"] == r["summen"]["je_az"]
    # Neue Quellen sind für den Abnehmer gültige `quelle`-Werte.
    assert {e["quelle"] for e in tt_report["eintraege"]} >= {"kalender", "mail", "chat",
                                                             "aktivitaet"}


def test_round_trip_mit_beispiel_leistungen_datei():
    """Die eingecheckte beispiel-leistungen.json läuft direkt durch den
    Abnehmer-Executor (Golden-File-Kompatibilität)."""
    tt_report = report(TT_EXECUTOR, "--input", SCHEMA / "beispiel-leistungen.json")
    assert tt_report["zusammenfassung"]["anzahl_ohne_az"] == 0
    assert tt_report["summen"]["je_az"] == {"2026-001": 166, "2026-002": 45,
                                            "INTERN-2026": 120}
