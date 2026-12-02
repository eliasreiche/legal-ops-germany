"""Phase 1 · einrichtung — Config-Ebenen, Herkunft, Alt-Alias, Zeitfenster.

Eindeutiger Testdateiname (mehrere Skills heißen `executor.py`).
"""
from __future__ import annotations

from pathlib import Path

from conftest import BEISPIEL_KONTEXT, lauf, report, schreibe  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
EXECUTOR = SKILL / "executor.py"


def _mail(**overrides) -> dict:
    basis = {"zeitstempel": "2026-07-06T13:15:00", "betreff": "Az. 2026-001 Rückfrage",
             "absender": "Kanzlei", "empfaenger": [], "richtung": "ausgehend"}
    basis.update(overrides)
    return basis


def _termin(**overrides) -> dict:
    basis = {"betreff": "Az. 2026-001 Besprechung", "start": "2026-07-06T09:00:00",
             "ende": "2026-07-06T09:30:00"}
    basis.update(overrides)
    return basis


def _args(tmp_path: Path, *, termine=None, mails=None, kanzlei=None, team=None,
          person=None, alt=None, extra=()) -> list:
    args = ["--kontext", BEISPIEL_KONTEXT, *extra]
    for flag, daten in (("--termine", termine), ("--mails", mails),
                        ("--config-kanzlei", kanzlei), ("--config-team", team),
                        ("--config-person", person), ("--config", alt)):
        if daten is not None:
            args += [flag, schreibe(tmp_path / f"{flag[2:]}.json", daten)]
    return args


# --------------------------------------------------------------------------
# Config-Ebenen + Herkunft
# --------------------------------------------------------------------------

def test_ebenen_person_vor_team_vor_kanzlei(tmp_path):
    r = report(EXECUTOR, *_args(
        tmp_path, mails={"mails": [_mail()]},
        kanzlei={"pauschale_minuten": {"mail": 6}, "zeichen_pro_stunde": 300,
                 "tageshoechstminuten": 600},
        team={"pauschale_minuten": {"mail": 10}, "zeichen_pro_stunde": 400},
        person={"zeichen_pro_stunde": 900}))
    cfg, herkunft = r["meta"]["config"], r["meta"]["config_herkunft"]
    assert cfg["pauschale_minuten"] == {"mail": 10}
    assert cfg["zeichen_pro_stunde"] == 900
    assert cfg["tageshoechstminuten"] == 600
    assert herkunft["pauschale_minuten"] == "team"
    assert herkunft["zeichen_pro_stunde"] == "person"
    assert herkunft["tageshoechstminuten"] == "kanzlei"
    assert herkunft["zeitzone"] == "default"
    # Die wirksame Pauschale (Team) bestimmt die Minuten.
    assert r["vorschlaege"][0]["minuten"] == 10


def test_ebenen_flach_je_schluessel(tmp_path):
    """Ein höher gesetztes Objekt ersetzt den Wert ganz (flach je Schlüssel)."""
    r = report(EXECUTOR, *_args(
        tmp_path, mails={"mails": [_mail()]},
        kanzlei={"pauschale_minuten": {"mail": 6, "chat": 3}},
        person={"pauschale_minuten": {"chat": 2}}))
    assert r["meta"]["config"]["pauschale_minuten"] == {"chat": 2}
    assert r["vorschlaege"] == []
    assert r["ohne_zeitwert"][0]["fehlende_pauschale"] == ["mail"]


def test_mandate_je_az_und_feld_zusammengefuehrt(tmp_path):
    r = report(EXECUTOR, *_args(
        tmp_path, termine={"termine": [_termin()]},
        kanzlei={"mandate": {"2026-001": {"abrechnung": "stunden", "stundensatz": 250},
                             "2026-002": {"abrechnung": "rvg"}}},
        team={"mandate": {"2026-001": {"stundensatz": 280}}},
        person={"mandate": {"2026-001": {"sammelzeit_verboten": True}}}))
    m = r["meta"]["config"]["mandate"]
    assert m["2026-001"] == {"abrechnung": "stunden", "stundensatz": 280,
                             "sammelzeit_verboten": True}
    assert m["2026-002"] == {"abrechnung": "rvg"}
    h = r["meta"]["config_herkunft"]
    assert h["mandate.2026-001.abrechnung"] == "kanzlei"
    assert h["mandate.2026-001.stundensatz"] == "team"
    assert h["mandate.2026-001.sammelzeit_verboten"] == "person"


def test_alt_config_ist_alias_fuer_kanzlei(tmp_path):
    r = report(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]},
                                alt={"mail_pauschale_minuten": 7}))
    assert r["meta"]["config"]["pauschale_minuten"] == {"mail": 7}
    assert r["meta"]["config_herkunft"]["pauschale_minuten"] == "kanzlei"
    assert r["meta"]["config_dateien"]["kanzlei"].endswith("config.json")
    assert r["vorschlaege"][0]["minuten"] == 7


def test_alt_config_und_config_kanzlei_zugleich_ist_fehler(tmp_path):
    e = lauf(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]},
                              alt={}, kanzlei={}))
    assert e.returncode == 2 and "Alias" in e.stderr


def test_mail_alias_und_pauschale_in_einer_datei_ist_fehler(tmp_path):
    e = lauf(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]},
                              kanzlei={"mail_pauschale_minuten": 6,
                                       "pauschale_minuten": {"mail": 6}}))
    assert e.returncode == 2 and "zugleich" in e.stderr


def test_mail_alias_in_anderer_ebene_als_pauschale_erlaubt(tmp_path):
    r = report(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]},
                                kanzlei={"mail_pauschale_minuten": 6},
                                team={"pauschale_minuten": {"mail": 4}}))
    assert r["meta"]["config"]["pauschale_minuten"] == {"mail": 4}


def test_unbekannter_config_schluessel_ist_fehler(tmp_path):
    for ebene in ("kanzlei", "team", "person"):
        e = lauf(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]},
                                  **{ebene: {"pauschale": 6}}))
        assert e.returncode == 2 and "unbekanntes Feld" in e.stderr
        assert "Traceback" not in e.stderr


def test_ungueltige_config_werte_sind_fehler(tmp_path):
    faelle = [
        {"zeitzone": "Mond/Krater"},
        {"pauschale_minuten": {"telefon": 5}},
        {"pauschale_minuten": {"mail": 0}},
        {"tageshoechstminuten": -1},
        {"actaport_benutzer_id": "keine-uuid"},
        {"mandate": {"2026-001": {"abrechnung": "frei"}}},
        {"mandate": {"2026-001": {"actaport_akte": {"laufendeNummer": 1}}}},
        {"taetigkeitsart_regeln": [{"quelle_typ": "fax", "taetigkeitsart": "X"}]},
        {"verwerfen": {"stichwort": ["x"]}},
    ]
    for cfg in faelle:
        e = lauf(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]}, kanzlei=cfg))
        assert e.returncode == 2, cfg
        assert e.stderr.startswith("Fehler:") and "Traceback" not in e.stderr, cfg


# --------------------------------------------------------------------------
# Zeitfenster über beide Zeitumstellungen (Europe/Berlin)
# --------------------------------------------------------------------------

def _fenster_ids(tmp_path: Path, tag: str, termine: list[dict]) -> tuple[list, list, dict]:
    # Eindeutige Betreffs, damit zeitgleiche Testtermine keine Dubletten sind.
    termine = [dict(t, betreff=f"Az. 2026-001 Termin {i}") for i, t in enumerate(termine)]
    r = report(EXECUTOR, *_args(tmp_path, termine={"termine": termine},
                                extra=("--von", tag, "--bis", tag)))
    drin = r["stufen"]["bereinigung"]["behalten"]
    draussen = [v["id"] for v in r["verworfen"] if v["grund"] == "ausserhalb_zeitfenster"]
    return drin, draussen, r["meta"]["zeitfenster"]


def test_zeitfenster_sommerzeitbeginn_23_stunden(tmp_path):
    """2026-03-29: 00:00 MEZ (+01:00) bis 24:00 MESZ (+02:00) = 23 Stunden."""
    drin, draussen, fenster = _fenster_ids(tmp_path, "2026-03-29", [
        _termin(start="2026-03-29T00:30:00", ende="2026-03-29T01:00:00"),        # 0 drin
        _termin(start="2026-03-29T23:30:00", ende="2026-03-29T23:45:00"),        # 1 drin (MESZ)
        _termin(start="2026-03-29T22:30:00Z", ende="2026-03-29T22:45:00Z"),      # 2 = 00:30 am 30.
        _termin(start="2026-03-28T23:30:00Z", ende="2026-03-28T23:45:00Z"),      # 3 = 00:30 am 29.
        _termin(start="2026-03-28T22:30:00Z", ende="2026-03-28T22:45:00Z"),      # 4 = 23:30 am 28.
    ])
    assert fenster["utc_start"] == "2026-03-28T23:00:00+00:00"
    assert fenster["utc_ende"] == "2026-03-29T22:00:00+00:00"
    assert drin == ["kalender-0", "kalender-1", "kalender-3"]
    assert draussen == ["kalender-2", "kalender-4"]


def test_zeitfenster_sommerzeitende_25_stunden(tmp_path):
    """2026-10-25: 00:00 MESZ (+02:00) bis 24:00 MEZ (+01:00) = 25 Stunden."""
    drin, draussen, fenster = _fenster_ids(tmp_path, "2026-10-25", [
        _termin(start="2026-10-24T22:30:00Z", ende="2026-10-24T22:45:00Z"),      # 0 = 00:30 am 25.
        _termin(start="2026-10-25T22:30:00Z", ende="2026-10-25T22:45:00Z"),      # 1 = 23:30 am 25.
        _termin(start="2026-10-25T23:30:00Z", ende="2026-10-25T23:45:00Z"),      # 2 = 00:30 am 26.
        _termin(start="2026-10-24T21:30:00Z", ende="2026-10-24T21:45:00Z"),      # 3 = 23:30 am 24.
        _termin(start="2026-10-25T23:59:00", ende="2026-10-26T00:10:00"),        # 4 drin (Ortszeit)
    ])
    assert fenster["utc_start"] == "2026-10-24T22:00:00+00:00"
    assert fenster["utc_ende"] == "2026-10-25T23:00:00+00:00"
    assert drin == ["kalender-0", "kalender-1", "kalender-4"]
    assert draussen == ["kalender-2", "kalender-3"]


def test_datum_der_spur_ist_ortsdatum(tmp_path):
    r = report(EXECUTOR, *_args(tmp_path, termine={"termine": [
        _termin(start="2026-10-25T23:30:00Z", ende="2026-10-25T23:45:00Z")]}))
    assert r["stufen"]["erfassung"]["spuren"][0]["datum"] == "2026-10-26"
    assert r["stufen"]["erfassung"]["spuren"][0]["zeitpunkt"] == "2026-10-25T23:30:00+00:00"


def test_zeitfenster_ungueltig_ist_fehler(tmp_path):
    for extra in (("--von", "06.07.2026"), ("--von", "2026-07-08", "--bis", "2026-07-06")):
        e = lauf(EXECUTOR, *_args(tmp_path, mails={"mails": [_mail()]}, extra=extra))
        assert e.returncode == 2 and "Traceback" not in e.stderr, extra


def test_andere_zeitzone_aus_config(tmp_path):
    r = report(EXECUTOR, *_args(
        tmp_path, termine={"termine": [_termin(start="2026-07-06T23:30:00Z",
                                                ende="2026-07-06T23:45:00Z")]},
        kanzlei={"zeitzone": "America/New_York"},
        extra=("--von", "2026-07-06", "--bis", "2026-07-06")))
    assert r["stufen"]["bereinigung"]["behalten"] == ["kalender-0"]
    assert r["stufen"]["erfassung"]["spuren"][0]["datum"] == "2026-07-06"
