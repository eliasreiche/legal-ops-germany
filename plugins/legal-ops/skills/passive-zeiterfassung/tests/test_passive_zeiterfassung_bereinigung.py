"""Phasen 2–3 · erfassung + bereinigung — Quellen, IDs, Grundcodes,
Dubletten, Invariante „nichts verschwindet stumm".

Eindeutiger Testdateiname (mehrere Skills heißen `executor.py`).
"""
from __future__ import annotations

from pathlib import Path

from conftest import BEISPIEL_KONTEXT, lauf, report, schreibe  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
EXECUTOR = SKILL / "executor.py"

FLAGS = {"termine": "--termine", "mails": "--mails", "chats": "--chats",
         "anrufe": "--anrufe", "dokumente": "--dokumente", "aktivitaeten": "--aktivitaeten"}


def _args(tmp_path: Path, config=None, extra=(), **quellen) -> list:
    args = ["--kontext", BEISPIEL_KONTEXT, *extra]
    for name, liste in quellen.items():
        args += [FLAGS[name], schreibe(tmp_path / f"{name}.json", {name: liste})]
    if config is not None:
        args += ["--config-kanzlei", schreibe(tmp_path / "kanzlei.json", config)]
    return args


def _report(tmp_path: Path, **kw) -> dict:
    return report(EXECUTOR, *_args(tmp_path, **kw))


def _grund(r: dict, spur_id: str) -> str | None:
    return next((v["grund"] for v in r["verworfen"] if v["id"] == spur_id), None)


def _mail(**o) -> dict:
    b = {"zeitstempel": "2026-07-06T13:15:00", "betreff": "Az. 2026-001 Rückfrage",
         "absender": "Kanzlei", "empfaenger": ["kontakt@muster-ag.example"],
         "richtung": "ausgehend"}
    b.update(o)
    return b


def _termin(**o) -> dict:
    b = {"betreff": "Az. 2026-001 Besprechung", "start": "2026-07-06T09:00:00",
         "ende": "2026-07-06T09:30:00"}
    b.update(o)
    return b


# --------------------------------------------------------------------------
# Erfassung: alle Quellen, stabile IDs, keine Inhalte
# --------------------------------------------------------------------------

def test_alle_quellen_mit_stabilen_ids(tmp_path):
    r = _report(tmp_path,
                termine=[_termin(), _termin(betreff="Az. 2026-002 Termin")],
                mails=[_mail()],
                chats=[{"zeitstempel": "2026-07-06T10:00:00", "teilnehmer": ["Beispiel GmbH"],
                        "betreff": "Az. 2026-001 Vertrag", "anzahl_nachrichten": 2}],
                anrufe=[{"start": "2026-07-06T11:00:00", "ende": "2026-07-06T11:10:00",
                         "gegenstelle": "Muster AG", "richtung": "eingehend"}],
                dokumente=[{"zeitstempel": "2026-07-06T12:00:00",
                            "dateiname": "Schriftsatz_2026-001.docx"}],
                aktivitaeten=[{"start": "2026-07-06T14:00:00", "ende": "2026-07-06T14:20:00",
                               "titel": "Az. 2026-001 Recherche"}])
    ids = [s["id"] for s in r["stufen"]["erfassung"]["spuren"]]
    assert ids == ["kalender-0", "kalender-1", "mail-0", "chat-0", "anruf-0",
                   "dokument-0", "aktivitaet-0"]
    assert r["zaehler"]["anzahl_roh_je_quelle"] == {
        "kalender": 2, "mail": 1, "chat": 1, "anruf": 1, "dokument": 1, "aktivitaet": 1}


def test_mindestens_eine_quelle_pflicht(tmp_path):
    e = lauf(EXECUTOR, "--kontext", BEISPIEL_KONTEXT)
    assert e.returncode == 2
    for flag in FLAGS.values():
        assert flag in e.stderr


def test_inhaltsfelder_sind_eingabefehler(tmp_path):
    """Es gibt keine Felder für Inhalte — Bodies, Chattexte, Dateiinhalte."""
    faelle = {
        "mails": [dict(_mail(), body="Sehr geehrte …")],
        "chats": [{"zeitstempel": "2026-07-06T10:00:00", "teilnehmer": ["A"],
                   "nachrichten": ["Hallo"]}],
        "dokumente": [{"zeitstempel": "2026-07-06T10:00:00", "dateiname": "a.docx",
                       "inhalt": "…"}],
        "anrufe": [{"start": "2026-07-06T10:00:00", "ende": "2026-07-06T10:05:00",
                    "gegenstelle": "X", "richtung": "eingehend", "transkript": "…"}],
        "aktivitaeten": [{"start": "2026-07-06T10:00:00", "ende": "2026-07-06T10:05:00",
                          "titel": "X", "bildschirmtext": "…"}],
        "termine": [dict(_termin(), beschreibung="…")],
    }
    for name, liste in faelle.items():
        e = lauf(EXECUTOR, *_args(tmp_path, **{name: liste}))
        assert e.returncode == 2, name
        assert "unbekanntes Feld" in e.stderr and "Traceback" not in e.stderr, name


def test_pflichtfelder_und_typen_neuer_quellen(tmp_path):
    faelle = [
        {"chats": [{"zeitstempel": "2026-07-06T10:00:00", "teilnehmer": []}]},
        {"anrufe": [{"start": "2026-07-06T10:00:00", "ende": "2026-07-06T10:05:00",
                     "gegenstelle": "X", "richtung": "intern"}]},
        {"anrufe": [{"start": "2026-07-06T10:05:00", "ende": "2026-07-06T10:00:00",
                     "gegenstelle": "X", "richtung": "eingehend"}]},
        {"dokumente": [{"zeitstempel": "2026-07-06T10:00:00", "dateiname": "a",
                        "aktion": "geloescht"}]},
        {"aktivitaeten": [{"start": "2026-07-06T10:00:00", "titel": "X"}]},
        {"mails": [_mail(anhaenge=-1)]},
        {"mails": [_mail(ordner="papierkorb")]},
        {"termine": [_termin(privat="ja")]},
        {"termine": [_termin(start=None)]},
    ]
    for quellen in faelle:
        e = lauf(EXECUTOR, *_args(tmp_path, **quellen))
        assert e.returncode == 2, quellen
        assert e.stderr.startswith("Fehler:") and "Traceback" not in e.stderr, quellen


def test_zeitstempel_mit_und_ohne_offset_gemischt(tmp_path):
    r = _report(tmp_path, termine=[_termin(start="2026-07-06T09:00:00+02:00",
                                           ende="2026-07-06T07:45:00Z")])
    assert r["stufen"]["zeiten"][0]["minuten"] == 45


# --------------------------------------------------------------------------
# Bereinigung: jeder Grundcode einzeln
# --------------------------------------------------------------------------

def test_grund_ausserhalb_zeitfenster(tmp_path):
    r = _report(tmp_path, termine=[_termin(start="2026-07-09T09:00:00",
                                           ende="2026-07-09T09:30:00")],
                extra=("--von", "2026-07-06", "--bis", "2026-07-08"))
    assert _grund(r, "kalender-0") == "ausserhalb_zeitfenster"


def test_grund_privat(tmp_path):
    r = _report(tmp_path, termine=[_termin(privat=True)])
    assert _grund(r, "kalender-0") == "privat"


def test_grund_dublette_gesendet_abgelegt(tmp_path):
    r = _report(tmp_path, mails=[_mail(ordner="gesendet"),
                                 _mail(ordner="abgelegt", zeitstempel="2026-07-06T13:15:40")],
                config={"mail_pauschale_minuten": 6})
    assert r["stufen"]["bereinigung"]["behalten"] == ["mail-0"]
    v = r["verworfen"][0]
    assert v["id"] == "mail-1" and v["grund"] == "dublette" and v["dublette_von"] == "mail-0"


def test_dublette_braucht_alle_vier_schluessel(tmp_path):
    r = _report(tmp_path, mails=[
        _mail(),
        _mail(zeitstempel="2026-07-06T13:16:00"),            # andere Minute
        _mail(betreff="Az. 2026-001 Andere Frage"),          # anderer Betreff
        _mail(empfaenger=["andere@example.org"]),            # andere Gegenseite
        _mail(betreff="AW:  az. 2026-001   rückfrage"),      # normalisiert gleich -> Dublette
    ])
    assert r["stufen"]["bereinigung"]["behalten"] == ["mail-0", "mail-1", "mail-2", "mail-3"]
    assert r["verworfen"] == [{"id": "mail-4", "grund": "dublette", "dublette_von": "mail-0",
                               "detail": r["verworfen"][0]["detail"]}]


def test_grund_newsletter(tmp_path):
    r = _report(tmp_path, mails=[_mail(newsletter=True),
                                 _mail(absender="info@verlag.example", betreff="Juli")],
                config={"verwerfen": {"absender_muster": ["*@verlag.example"]}})
    assert _grund(r, "mail-0") == "newsletter"
    assert _grund(r, "mail-1") == "newsletter"


def test_grund_automatisch(tmp_path):
    r = _report(tmp_path, mails=[_mail(automatisch=True),
                                 _mail(betreff="Abwesenheitsnotiz: Urlaub", absender="X"),
                                 _mail(betreff="Lesebestätigung: Az. 2026-001", absender="Y")])
    assert [_grund(r, f"mail-{i}") for i in range(3)] == ["automatisch"] * 3


def test_grund_automatisch_eigene_praefixe_ersetzen_default(tmp_path):
    r = _report(tmp_path, mails=[_mail(betreff="Abwesenheitsnotiz: Urlaub"),
                                 _mail(betreff="[System] Az. 2026-001", absender="X")],
                config={"verwerfen": {"betreff_praefixe": ["[System]"]}})
    assert _grund(r, "mail-0") is None
    assert _grund(r, "mail-1") == "automatisch"


def test_grund_benachrichtigung(tmp_path):
    r = _report(tmp_path, mails=[_mail(absender="noreply@portal.example",
                                       betreff="Neue Nachricht")],
                config={"verwerfen": {"benachrichtigung_absender": ["noreply@*"]}})
    assert _grund(r, "mail-0") == "benachrichtigung"


def test_grund_kein_inhalt(tmp_path):
    r = _report(tmp_path,
                mails=[_mail(betreff=""), _mail(betreff="  ", anhaenge=2, absender="Z")],
                chats=[{"zeitstempel": "2026-07-06T10:00:00", "teilnehmer": ["A"],
                        "anzahl_nachrichten": 0}])
    assert _grund(r, "mail-0") == "kein_inhalt"
    assert _grund(r, "mail-1") is None  # leerer Betreff, aber Anhänge
    assert _grund(r, "chat-0") == "kein_inhalt"


def test_grund_kurz(tmp_path):
    r = _report(tmp_path,
                termine=[_termin(ende="2026-07-06T09:01:00")],
                anrufe=[{"start": "2026-07-06T10:00:00", "ende": "2026-07-06T10:00:40",
                         "gegenstelle": "X", "richtung": "eingehend"}],
                aktivitaeten=[{"start": "2026-07-06T11:00:00", "ende": "2026-07-06T11:05:00",
                               "titel": "Az. 2026-001"}],
                config={"verwerfen": {"mindestminuten": 2}})
    assert _grund(r, "kalender-0") == "kurz"
    assert _grund(r, "anruf-0") == "kurz"
    assert _grund(r, "aktivitaet-0") is None


def test_default_mindestminuten_verwirft_nichts(tmp_path):
    r = _report(tmp_path, termine=[_termin(ende="2026-07-06T09:00:30")])
    assert r["verworfen"] == []


def test_grund_beilaeufig_nur_ganzes_wort(tmp_path):
    r = _report(tmp_path, termine=[_termin(betreff="Mittagessen"),
                                   _termin(betreff="Mittagessenplanung Az. 2026-001",
                                           start="2026-07-06T10:00:00",
                                           ende="2026-07-06T10:30:00")],
                config={"verwerfen": {"stichworte": ["mittagessen"]}})
    assert _grund(r, "kalender-0") == "beilaeufig"
    assert _grund(r, "kalender-1") is None


def test_erster_grund_gewinnt(tmp_path):
    """Feste Reihenfolge: ein privater Termin außerhalb des Fensters ist
    `ausserhalb_zeitfenster`, nicht `privat`."""
    r = _report(tmp_path, termine=[_termin(privat=True, betreff="Mittagessen",
                                           start="2026-07-10T12:00:00",
                                           ende="2026-07-10T13:00:00")],
                config={"verwerfen": {"stichworte": ["Mittagessen"]}},
                extra=("--bis", "2026-07-08"))
    assert r["verworfen"] == [{"id": "kalender-0", "grund": "ausserhalb_zeitfenster",
                               "detail": r["verworfen"][0]["detail"]}]


# --------------------------------------------------------------------------
# Invariante: roh = in Einheiten + verworfen
# --------------------------------------------------------------------------

def test_invariante_roh_gleich_einheiten_plus_verworfen(tmp_path):
    r = _report(tmp_path,
                termine=[_termin(), _termin(privat=True)],
                mails=[_mail(), _mail(ordner="abgelegt"), _mail(newsletter=True, absender="N"),
                       _mail(betreff="AW: Az. 2026-001 Rückfrage", absender="Muster AG",
                             zeitstempel="2026-07-06T15:00:00")],
                chats=[{"zeitstempel": "2026-07-06T10:00:00", "teilnehmer": ["A"],
                        "anzahl_nachrichten": 0}],
                config={"mail_pauschale_minuten": 6})
    z = r["zaehler"]
    assert z["anzahl_roh"] == 7
    assert z["anzahl_verworfen"] == 4     # privat, dublette, newsletter, kein_inhalt
    assert z["anzahl_in_einheiten"] == 3  # kalender-0, mail-0 + mail-3 (ein Thread)
    assert z["anzahl_einheiten"] == 2
    assert z["anzahl_roh"] == z["anzahl_in_einheiten"] + z["anzahl_verworfen"]
    assert z["invariante_roh_gleich_einheiten_plus_verworfen"] is True
    # Jede Rohspur genau einmal: behalten XOR verworfen, und behalten == in Einheiten.
    alle = [s["id"] for s in r["stufen"]["erfassung"]["spuren"]]
    behalten = r["stufen"]["bereinigung"]["behalten"]
    verworfen = [v["id"] for v in r["verworfen"]]
    assert sorted(behalten + verworfen) == sorted(alle)
    assert sorted(i for e in r["stufen"]["einheiten"] for i in e["spuren"]) == sorted(behalten)
    assert all(v["grund"] in {"privat", "dublette", "newsletter", "kein_inhalt"}
               for v in r["verworfen"])
