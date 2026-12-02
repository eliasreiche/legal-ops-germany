"""Phase 8 · export — CSV (BOM, Trennzeichen, Kopf) und Actaport-Datei
(Pflichtfelder, Akte aus Vorgabe/Az, Lücken, Offsets), Eingabeprüfung.

Eindeutiger Testdateiname (mehrere Skills heißen `executor.py`).
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from conftest import lauf, report, schreibe  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
EXECUTOR = SKILL / "executor.py"
BENUTZER = "3f2b8c1e-0000-4000-8000-000000000001"


def _eintrag(**o) -> dict:
    b = {"einheit": "E1", "az": "12/2026", "datum": "2026-07-06", "minuten": 45,
         "abrechenbar_minuten": 45, "taetigkeitsart": "Besprechung",
         "text": "Besprechung mit der Mandantin"}
    b.update(o)
    return b


def _export(tmp_path: Path, eintraege: list, config: dict | None = None):
    args = ["--modus", "export",
            "--bestaetigt", schreibe(tmp_path / "bestaetigt.json", {"eintraege": eintraege}),
            "--ausgabe-verzeichnis", tmp_path / "out"]
    if config is not None:
        args += ["--config-kanzlei", schreibe(tmp_path / "kanzlei.json", config)]
    return lauf(EXECUTOR, *args)


def _ok(tmp_path: Path, eintraege: list, config: dict | None = None):
    e = _export(tmp_path, eintraege, config)
    assert e.returncode == 0, e.stderr
    rep = json.loads(e.stdout)
    acta = json.loads((tmp_path / "out" / "actaport-aufwaende.json").read_text(encoding="utf-8"))
    return rep, acta


# --------------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------------

def test_csv_bom_trennzeichen_kopf(tmp_path):
    _ok(tmp_path, [_eintrag(text="Text; mit \"Zeichen\""),
                   _eintrag(einheit="E2", az=None, taetigkeitsart=None, minuten=6,
                            abrechenbar_minuten=0, text="Intern")])
    roh = (tmp_path / "out" / "zeiterfassung.csv").read_bytes()
    assert roh.startswith(b"\xef\xbb\xbf")
    text = roh.decode("utf-8-sig")
    assert text.splitlines()[0] == ("datum;az;minuten;abrechenbar_minuten;"
                                    "taetigkeitsart;text;einheit")
    assert "\r\n" in text
    zeilen = list(csv.reader(io.StringIO(text), delimiter=";"))
    assert zeilen[1] == ["2026-07-06", "12/2026", "45", "45", "Besprechung",
                         "Text; mit \"Zeichen\"", "E1"]
    assert zeilen[2] == ["2026-07-06", "", "6", "0", "", "Intern", "E2"]


def test_csv_entsteht_auch_ohne_benutzer_id(tmp_path):
    rep, acta = _ok(tmp_path, [_eintrag()])
    assert (tmp_path / "out" / "zeiterfassung.csv").is_file()
    assert acta["aufwaende"] == []
    assert acta["luecken"] == [{"einheit": "E1", "az": "12/2026",
                                "grund": "actaport_benutzer_id fehlt in der Config"}]
    assert rep["luecken"] == acta["luecken"]


# --------------------------------------------------------------------------
# Actaport
# --------------------------------------------------------------------------

def test_actaport_request_pflichtfelder_und_akte_aus_az(tmp_path):
    rep, acta = _ok(tmp_path, [_eintrag()], {"actaport_benutzer_id": BENUTZER})
    assert acta["luecken"] == []
    a = acta["aufwaende"][0]
    assert a["akte"] == {"laufendeNummer": 12, "bezugsJahr": 2026}
    req = a["request"]
    assert {"start", "ende", "benutzer"} <= set(req)
    assert req["benutzer"] == {"id": BENUTZER}
    assert req["start"] == "2026-07-06T09:00:00+02:00"   # datum 09:00 Ortszeit (MESZ)
    assert req["ende"] == "2026-07-06T09:45:00+02:00"
    assert (req["erfasst"], req["abrechenbar"]) == (45, 45)
    assert req["taetigkeit"] == "Besprechung mit der Mandantin"
    assert req["taetigkeitsart"] == "Besprechung"
    assert "stundensatz" not in req and "mandant" not in req
    assert rep["anzahl_actaport_aufwaende"] == 1
    assert "Kein Upload" in rep["meta"]["hinweis"]


def test_actaport_akte_aus_vorgabe_mit_stundensatz_und_mandant(tmp_path):
    _, acta = _ok(tmp_path, [_eintrag(az="2026-001", abrechenbar_minuten=30)],
                  {"actaport_benutzer_id": BENUTZER,
                   "mandate": {"2026-001": {"actaport_akte": {"laufendeNummer": 7,
                                                              "bezugsJahr": 2025},
                                            "stundensatz": 250, "actaport_mandant_id": 42}}})
    a = acta["aufwaende"][0]
    assert a["akte"] == {"laufendeNummer": 7, "bezugsJahr": 2025}
    assert a["request"]["stundensatz"] == 250
    assert a["request"]["mandant"] == {"id": 42}
    assert (a["request"]["erfasst"], a["request"]["abrechenbar"]) == (45, 30)


def test_actaport_unparsbares_az_und_ohne_az_sind_luecken(tmp_path):
    _, acta = _ok(tmp_path, [_eintrag(az="2026-001"), _eintrag(einheit="E2", az=None),
                             _eintrag(einheit="E3", az="12 O 345/26")],
                  {"actaport_benutzer_id": BENUTZER})
    assert acta["aufwaende"] == []
    assert [x["einheit"] for x in acta["luecken"]] == ["E1", "E2", "E3"]


def test_actaport_start_mit_offset_und_zeitumstellung(tmp_path):
    _, acta = _ok(tmp_path, [
        _eintrag(start="2026-07-06T14:00:00"),                                   # MESZ
        _eintrag(einheit="E2", datum="2026-12-01", start="2026-12-01T10:00:00Z"),  # UTC-Angabe
        _eintrag(einheit="E3", datum="2026-10-25", minuten=120,
                 abrechenbar_minuten=120, start="2026-10-25T01:30:00"),          # über die Umstellung
        _eintrag(einheit="E4", datum="2026-01-15"),                              # MEZ, Default 09:00
    ], {"actaport_benutzer_id": BENUTZER})
    req = {a["einheit"]: a["request"] for a in acta["aufwaende"]}
    assert (req["E1"]["start"], req["E1"]["ende"]) == ("2026-07-06T14:00:00+02:00",
                                                       "2026-07-06T14:45:00+02:00")
    assert (req["E2"]["start"], req["E2"]["ende"]) == ("2026-12-01T10:00:00+00:00",
                                                       "2026-12-01T10:45:00+00:00")
    assert req["E3"]["start"] == "2026-10-25T01:30:00+02:00"
    assert req["E4"]["start"] == "2026-01-15T09:00:00+01:00"
    for r in req.values():
        assert r["start"][-6] in "+-" and r["ende"][-6] in "+-"


def test_text_zu_lang_ist_warnung_kein_abbruch(tmp_path):
    rep, acta = _ok(tmp_path, [_eintrag(text="x" * 41, text_max_zeichen=40)],
                    {"actaport_benutzer_id": BENUTZER})
    assert [w["typ"] for w in rep["warnungen"]] == ["text_zu_lang"]
    assert rep["warnungen"][0]["zeichen"] == 41
    assert len(acta["aufwaende"]) == 1


def test_start_auf_anderem_tag_ist_warnung(tmp_path):
    rep, _ = _ok(tmp_path, [_eintrag(start="2026-07-07T09:00:00")])
    assert [w["typ"] for w in rep["warnungen"]] == ["start_datum_abweichend"]


# --------------------------------------------------------------------------
# Eingabeprüfung (Exit 2, kein Traceback)
# --------------------------------------------------------------------------

def test_export_eingabefehler(tmp_path):
    faelle = [
        [_eintrag(minuten=0)],
        [_eintrag(minuten=4.5)],
        [_eintrag(abrechenbar_minuten=46)],
        [_eintrag(abrechenbar_minuten=-1)],
        [_eintrag(text="  ")],
        [_eintrag(datum="06.07.2026")],
        [_eintrag(start="morgen")],
        [dict(_eintrag(), kommentar="x")],
        [{k: v for k, v in _eintrag().items() if k != "taetigkeitsart"}],
    ]
    for eintraege in faelle:
        e = _export(tmp_path, eintraege)
        assert e.returncode == 2, eintraege
        assert e.stderr.startswith("Fehler:") and "Traceback" not in e.stderr, eintraege


def test_export_braucht_bestaetigt_und_verzeichnis(tmp_path):
    e = lauf(EXECUTOR, "--modus", "export", "--ausgabe-verzeichnis", tmp_path)
    assert e.returncode == 2 and "--bestaetigt" in e.stderr


def test_export_braucht_keinen_kontext(tmp_path):
    rep, _ = _ok(tmp_path, [_eintrag()])
    assert rep["meta"]["modus"] == "export"
    assert rep["dateien"] == ["zeiterfassung.csv", "actaport-aufwaende.json"]


def test_export_aus_vorschlag_round_trip(tmp_path):
    """Vorschlag → bestätigter Eintrag → Export: Minuten und Akte kommen
    unverändert aus dem Executor-Report (P3)."""
    from conftest import BEISPIEL_KONTEXT
    termine = schreibe(tmp_path / "termine.json", {"termine": [
        {"betreff": "Az. 2026-001 Besprechung", "start": "2026-07-06T10:00:00",
         "ende": "2026-07-06T10:50:00"}]})
    cfg = schreibe(tmp_path / "kanzlei.json", {
        "actaport_benutzer_id": BENUTZER, "zeichen_pro_stunde": 600,
        "mandate": {"2026-001": {"actaport_akte": {"laufendeNummer": 1, "bezugsJahr": 2026}}}})
    v = report(EXECUTOR, "--termine", termine, "--kontext", BEISPIEL_KONTEXT,
               "--config-kanzlei", cfg)["vorschlaege"][0]
    bestaetigt = {"einheit": v["einheit"], "az": v["az"], "datum": v["leistung"]["datum"],
                  "minuten": v["minuten"], "abrechenbar_minuten": v["abrechenbar_minuten"],
                  "taetigkeitsart": v["taetigkeitsart"], "text": "Besprechung",
                  "start": v["leistung"]["start"], "text_max_zeichen": v["text_max_zeichen"]}
    report(EXECUTOR, "--modus", "export",
           "--bestaetigt", schreibe(tmp_path / "b.json", {"eintraege": [bestaetigt]}),
           "--ausgabe-verzeichnis", tmp_path / "out", "--config-kanzlei", cfg)
    acta = json.loads((tmp_path / "out" / "actaport-aufwaende.json").read_text(encoding="utf-8"))
    req = acta["aufwaende"][0]["request"]
    assert (req["start"], req["ende"], req["erfasst"]) == (
        "2026-07-06T10:00:00+02:00", "2026-07-06T10:50:00+02:00", 50)


# --------------------------------------------------------------------------
# Zeitumstellung: Ende = Start + echte Minuten
# --------------------------------------------------------------------------

def _echte_minuten(start: str, ende: str) -> int:
    import datetime as dt
    return int((dt.datetime.fromisoformat(ende) - dt.datetime.fromisoformat(start))
               .total_seconds() // 60)


def test_actaport_ende_an_beiden_umstellungstagen(tmp_path):
    rep, acta = _ok(tmp_path, [
        _eintrag(einheit="F1", datum="2026-03-29", minuten=120, abrechenbar_minuten=120,
                 start="2026-03-29T01:30:00"),
        _eintrag(einheit="F2", datum="2026-03-29", minuten=120, abrechenbar_minuten=120,
                 start="2026-03-29T01:30:00+01:00"),
        _eintrag(einheit="H1", datum="2026-10-25", minuten=120, abrechenbar_minuten=120,
                 start="2026-10-25T01:30:00"),
        _eintrag(einheit="H2", datum="2026-10-25", minuten=120, abrechenbar_minuten=120,
                 start="2026-10-25T01:30:00+02:00"),
    ], {"actaport_benutzer_id": BENUTZER})
    req = {a["einheit"]: a["request"] for a in acta["aufwaende"]}
    assert (req["F1"]["start"], req["F1"]["ende"]) == ("2026-03-29T01:30:00+01:00",
                                                       "2026-03-29T04:30:00+02:00")
    assert (req["F2"]["start"], req["F2"]["ende"]) == ("2026-03-29T01:30:00+01:00",
                                                       "2026-03-29T03:30:00+01:00")
    assert (req["H1"]["start"], req["H1"]["ende"]) == ("2026-10-25T01:30:00+02:00",
                                                       "2026-10-25T02:30:00+01:00")
    assert (req["H2"]["start"], req["H2"]["ende"]) == ("2026-10-25T01:30:00+02:00",
                                                       "2026-10-25T03:30:00+02:00")
    for r in req.values():
        assert _echte_minuten(r["start"], r["ende"]) == r["erfasst"] == 120
    assert rep["hinweise"] == []


def test_export_start_in_luecke_oder_doppelt_gibt_hinweis(tmp_path):
    rep, acta = _ok(tmp_path, [
        _eintrag(einheit="L", datum="2026-03-29", start="2026-03-29T02:30:00"),
        _eintrag(einheit="D", datum="2026-10-25", start="2026-10-25T02:30:00"),
    ], {"actaport_benutzer_id": BENUTZER})
    assert [(h["typ"], h["einheit"], h["feld"]) for h in rep["hinweise"]] == [
        ("ortszeit_nicht_vorhanden", "L", "start"), ("ortszeit_mehrdeutig", "D", "start")]
    req = {a["einheit"]: a["request"] for a in acta["aufwaende"]}
    assert req["L"]["start"] == "2026-03-29T03:30:00+02:00"   # = 01:30 UTC (fold=0)
    assert req["D"]["start"] == "2026-10-25T02:30:00+02:00"   # erstes Vorkommen
    for r in req.values():
        assert _echte_minuten(r["start"], r["ende"]) == r["erfasst"]


# --------------------------------------------------------------------------
# start_vorgabe, Abweichung vom Vorschlag, CSV-Formel-Injection
# --------------------------------------------------------------------------

def test_start_vorgabe_markiert_fehlenden_start(tmp_path):
    _, acta = _ok(tmp_path, [_eintrag(), _eintrag(einheit="E2", start="2026-07-06T14:00:00")],
                  {"actaport_benutzer_id": BENUTZER})
    vorgabe = {a["einheit"]: a["start_vorgabe"] for a in acta["aufwaende"]}
    assert vorgabe == {"E1": True, "E2": False}
    assert all("start_vorgabe" not in a["request"] for a in acta["aufwaende"])


def _vorschlag_report(tmp_path: Path) -> Path:
    return schreibe(tmp_path / "vorschlag.json", {
        "meta": {"modus": "vorschlagen"},
        "vorschlaege": [{"einheit": "E1", "minuten": 45, "abrechenbar_minuten": 30}],
        "offen": [{"einheit": "E2", "minuten": 12}],
        "unbekanntes_az": []})


def test_abweichung_vom_vorschlag_ist_warnung_kein_abbruch(tmp_path):
    e = lauf(EXECUTOR, "--modus", "export",
             "--bestaetigt", schreibe(tmp_path / "b.json", {"eintraege": [
                 _eintrag(minuten=45, abrechenbar_minuten=45),
                 _eintrag(einheit="E2", minuten=12, abrechenbar_minuten=12),
                 _eintrag(einheit="E9")]}),
             "--report", _vorschlag_report(tmp_path),
             "--ausgabe-verzeichnis", tmp_path / "out")
    assert e.returncode == 0, e.stderr
    rep = json.loads(e.stdout)
    abw = [(w["typ"], w["einheit"], w.get("feld"), w.get("vorher"), w.get("nachher"))
           for w in rep["warnungen"]]
    assert abw == [("abweichung_vom_vorschlag", "E1", "abrechenbar_minuten", 30, 45),
                   ("einheit_nicht_im_vorschlag", "E9", None, None, None)]
    assert rep["anzahl_eintraege"] == 3


def test_ohne_report_keine_abweichungspruefung(tmp_path):
    rep, _ = _ok(tmp_path, [_eintrag(einheit="E9")])
    assert rep["warnungen"] == []
    assert rep["meta"]["vorschlag_report"] is None


def test_report_muss_vorschlags_report_sein(tmp_path):
    e = lauf(EXECUTOR, "--modus", "export",
             "--bestaetigt", schreibe(tmp_path / "b.json", {"eintraege": [_eintrag()]}),
             "--report", schreibe(tmp_path / "r.json", {"meta": {"modus": "export"}}),
             "--ausgabe-verzeichnis", tmp_path / "out")
    assert e.returncode == 2
    assert "Vorschlags-Report" in e.stderr


def test_csv_formel_injection_entschaerft(tmp_path):
    _ok(tmp_path, [_eintrag(text="=SUMME(A1:A9)", taetigkeitsart="+Telefonat"),
                   _eintrag(einheit="@E2", az="-7/2026", text="\tTab"),
                   _eintrag(einheit="E3", text="\rCR"),
                   _eintrag(einheit="E4", text="Normal - mit Bindestrich")])
    text = (tmp_path / "out" / "zeiterfassung.csv").read_bytes().decode("utf-8-sig")
    zeilen = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
    assert zeilen[1][4:6] == ["'+Telefonat", "'=SUMME(A1:A9)"]
    assert (zeilen[2][1], zeilen[2][5], zeilen[2][6]) == ("'-7/2026", "'\tTab", "'@E2")
    assert zeilen[3][5] == "'\rCR"
    assert zeilen[4][5] == "Normal - mit Bindestrich"
    # Die Actaport-Datei bleibt unverändert (kein Tabellen-Import).
