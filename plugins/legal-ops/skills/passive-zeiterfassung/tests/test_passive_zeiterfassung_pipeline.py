"""Phasen 4–7 · einheiten, zuordnung, zeiten, vorschläge — Thread-Gruppierung,
Routen, Sammelzeit-Aufteilung, eingefrorene Stufen, Intervall-Vereinigung,
Tageskürzung, Sperrwörter, Tätigkeitsarten.

Eindeutiger Testdateiname (mehrere Skills heißen `executor.py`).
"""
from __future__ import annotations

from pathlib import Path

from conftest import BEISPIEL_KONTEXT, report, schreibe  # noqa: E402

SKILL = Path(__file__).resolve().parents[1]
EXECUTOR = SKILL / "executor.py"
SCHEMA = SKILL / "schema"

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


def _mail(**o) -> dict:
    b = {"zeitstempel": "2026-07-06T13:15:00", "betreff": "Az. 2026-001 Rückfrage",
         "absender": "Kanzlei", "empfaenger": [], "richtung": "ausgehend"}
    b.update(o)
    return b


def _termin(**o) -> dict:
    b = {"betreff": "Az. 2026-001 Besprechung", "start": "2026-07-06T09:00:00",
         "ende": "2026-07-06T09:30:00"}
    b.update(o)
    return b


def _aktivitaet(start: str, ende: str, titel: str = "Az. 2026-001 Recherche") -> dict:
    return {"start": start, "ende": ende, "titel": titel}


def _zuordnung(r: dict, einheit: str) -> dict:
    return next(z for z in r["stufen"]["zuordnung"] if z["einheit"] == einheit)


def _zeit(r: dict, einheit: str) -> dict:
    return next(z for z in r["stufen"]["zeiten"] if z["einheit"] == einheit)


PAUSCHALEN = {"pauschale_minuten": {"mail": 6, "chat": 3, "dokument": 10}}


# --------------------------------------------------------------------------
# Phase 4 · einheiten
# --------------------------------------------------------------------------

def test_thread_gruppierung_gleicher_tag_gleicher_betreff(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, mails=[
        _mail(),
        _mail(betreff="AW: Az. 2026-001 Rückfrage", absender="Muster AG",
              zeitstempel="2026-07-06T15:00:00", richtung="eingehend"),
        _mail(betreff="WG: RE: az. 2026-001  rückfrage", zeitstempel="2026-07-06T16:00:00"),
        _mail(zeitstempel="2026-07-07T09:00:00"),                # anderer Tag
        _mail(betreff="Az. 2026-001 Anderes Thema", zeitstempel="2026-07-06T17:00:00"),
    ], chats=[{"zeitstempel": "2026-07-06T18:00:00", "teilnehmer": ["Beispiel GmbH"],
               "betreff": "Az. 2026-001 Rückfrage", "anzahl_nachrichten": 3}])
    einheiten = r["stufen"]["einheiten"]
    assert [(e["id"], e["spuren"]) for e in einheiten] == [
        ("E1", ["mail-0", "mail-1", "mail-2", "chat-0"]),
        ("E2", ["mail-3"]),
        ("E3", ["mail-4"]),
    ]
    assert einheiten[0]["quelle_typen"] == ["chat", "mail"]
    assert einheiten[0]["datum"] == "2026-07-06"
    # 3 Mails × 6 + 1 Chat × 3 Minuten Pauschale.
    assert _zeit(r, "E1")["minuten"] == 21


def test_termine_anrufe_dokumente_aktivitaeten_je_spur_eine_einheit(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN,
                termine=[_termin(), _termin(start="2026-07-06T10:00:00",
                                            ende="2026-07-06T10:30:00")],
                dokumente=[{"zeitstempel": "2026-07-06T11:00:00", "dateiname": "Az. 2026-001.docx"},
                           {"zeitstempel": "2026-07-06T11:05:00", "dateiname": "Az. 2026-001.docx"}])
    assert [e["spuren"] for e in r["stufen"]["einheiten"]] == [
        ["kalender-0"], ["kalender-1"], ["dokument-0"], ["dokument-1"]]


def test_mail_ohne_betreff_wird_nicht_gruppiert(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, mails=[
        _mail(betreff="", anhaenge=1), _mail(betreff="", anhaenge=1, absender="X")])
    assert len(r["stufen"]["einheiten"]) == 2


def test_klasse_vorlaeufig_intern_per_stichwort(tmp_path):
    r = _report(tmp_path, config={"intern_stichworte": ["Fortbildung"]},
                termine=[_termin(betreff="Fortbildung Datenschutz"),
                         _termin(betreff="Fortbildungsplanung", start="2026-07-06T10:00:00",
                                 ende="2026-07-06T10:30:00")])
    assert [e["klasse_vorlaeufig"] for e in r["stufen"]["einheiten"]] == ["intern", "mandat"]


# --------------------------------------------------------------------------
# Phase 5 · zuordnung: jede Route
# --------------------------------------------------------------------------

def test_jede_route(tmp_path):
    r = _report(tmp_path,
                config={"intern_stichworte": ["Teambesprechung"], "intern_az": "INTERN",
                        "mandate": {"2026-002": {"abrechnung": "kulanz"}}},
                termine=[
                    _termin(betreff="Az. 2026-001 Besprechung"),                 # abrechenbar
                    _termin(betreff="Az. 2026-002 Besprechung",
                            start="2026-07-06T10:00:00", ende="2026-07-06T10:30:00"),
                    _termin(betreff="Teambesprechung", start="2026-07-06T11:00:00",
                            ende="2026-07-06T11:30:00"),                          # intern
                    _termin(betreff="Erstgespräch Az. 2026-099", start="2026-07-06T12:00:00",
                            ende="2026-07-06T12:30:00"),                          # unbekanntes_az
                    _termin(betreff="Az. 2026-001 und Az. 2026-002",
                            start="2026-07-06T13:00:00", ende="2026-07-06T13:30:00"),  # offen
                    _termin(betreff="Telefonnotiz", start="2026-07-06T14:00:00",
                            ende="2026-07-06T14:30:00"),                          # offen
                ])
    routen = [(z["einheit"], z["route"], z["az"]) for z in r["stufen"]["zuordnung"]]
    assert routen == [("E1", "abrechenbar", "2026-001"), ("E2", "mandat_erfasst", "2026-002"),
                      ("E3", "intern", "INTERN"), ("E4", "unbekanntes_az", None),
                      ("E5", "offen", None), ("E6", "offen", None)]
    v = {x["einheit"]: x for x in r["vorschlaege"]}
    assert set(v) == {"E1", "E2", "E3"}
    assert (v["E1"]["abrechenbar_minuten"], v["E2"]["abrechenbar_minuten"],
            v["E3"]["abrechenbar_minuten"]) == (30, 0, 0)
    assert (v["E1"]["sichtbarkeit"], v["E2"]["sichtbarkeit"], v["E3"]["sichtbarkeit"]) == (
        "mandant", "mandant", "intern")
    assert r["unbekanntes_az"][0]["az_angaben"] == ["2026-099"]
    assert "neues Mandat" in r["unbekanntes_az"][0]["hinweis"]
    assert {o["einheit"]: o["zuordnung_status"] for o in r["offen"]} == {
        "E5": "mehrdeutig", "E6": "nicht_zuordenbar"}
    assert r["summen"]["je_route"] == {"abrechenbar": 30, "mandat_erfasst": 30, "intern": 30,
                                       "unbekanntes_az": 30, "offen": 60}
    assert r["summen"]["abrechenbar_je_az"] == {"2026-001": 30, "2026-002": 0, "INTERN": 0}


def test_intern_ohne_intern_az_bleibt_ohne_az(tmp_path):
    r = _report(tmp_path, config={"intern_stichworte": ["Teambesprechung"]},
                termine=[_termin(betreff="Teambesprechung")])
    v = r["vorschlaege"][0]
    assert v["route"] == "intern" and v["az"] is None and v["leistung"]["az"] is None
    assert r["summen"]["je_az"] == {}


def test_intern_stichwort_bei_eindeutiger_akte_bleibt_mandat(tmp_path):
    r = _report(tmp_path, config={"intern_stichworte": ["Teambesprechung"]},
                termine=[_termin(betreff="Teambesprechung Az. 2026-001")])
    assert r["stufen"]["zuordnung"][0]["route"] == "abrechenbar"


def test_mehrdeutig_mit_intern_stichwort_bleibt_offen(tmp_path):
    r = _report(tmp_path, config={"intern_stichworte": ["Teambesprechung"]},
                termine=[_termin(betreff="Teambesprechung Az. 2026-001 und Az. 2026-002")])
    assert r["stufen"]["zuordnung"][0]["route"] == "offen"


def test_jede_einheit_in_genau_einem_kanal(tmp_path):
    r = _report(tmp_path, config={"pauschale_minuten": {"mail": 6}},
                termine=[_termin(), _termin(betreff="Unklar", start="2026-07-06T10:00:00",
                                            ende="2026-07-06T10:30:00")],
                mails=[_mail(betreff="Az. 2026-077 Anfrage")],
                dokumente=[{"zeitstempel": "2026-07-06T11:00:00",
                            "dateiname": "Az. 2026-001.docx"}])
    kanaele = [x["einheit"] for k in ("vorschlaege", "offen", "unbekanntes_az", "ohne_zeitwert")
               for x in r[k]]
    assert sorted(kanaele) == sorted(z["einheit"] for z in r["stufen"]["zuordnung"])
    assert len(kanaele) == len(set(kanaele))
    assert r["ohne_zeitwert"][0]["route"] == "abrechenbar"
    assert r["ohne_zeitwert"][0]["fehlende_pauschale"] == ["dokument"]


# --------------------------------------------------------------------------
# Sammelzeit-Verbot
# --------------------------------------------------------------------------

def _sammel_lauf(tmp_path: Path, verboten: bool, extra=()) -> dict:
    return _report(tmp_path, extra=extra,
                   config={"pauschale_minuten": {"mail": 6},
                           "mandate": {"2026-001": {"sammelzeit_verboten": verboten}}},
                   mails=[_mail(), _mail(betreff="AW: Az. 2026-001 Rückfrage",
                                         absender="Muster AG", richtung="eingehend",
                                         zeitstempel="2026-07-06T15:00:00")])


def test_sammelzeit_verboten_teilt_einheit(tmp_path):
    r = _sammel_lauf(tmp_path, True)
    assert r["stufen"]["einheiten"] == _sammel_lauf(tmp_path, False)["stufen"]["einheiten"]
    assert [e["spuren"] for e in r["stufen"]["einheiten"]] == [["mail-0", "mail-1"]]
    z = r["stufen"]["zuordnung"]
    assert [(x["einheit"], x["geteilt_aus"], x["spuren"]) for x in z] == [
        ("E1a", "E1", ["mail-0"]), ("E1b", "E1", ["mail-1"])]
    assert [(v["einheit"], v["minuten"]) for v in r["vorschlaege"]] == [("E1a", 6), ("E1b", 6)]
    assert [v["leistung"]["stichworte"][-1] for v in r["vorschlaege"]] == [
        "E-Mail ausgehend", "E-Mail eingehend"]


def test_ohne_sammelzeit_verbot_ein_eintrag(tmp_path):
    r = _sammel_lauf(tmp_path, False)
    assert [v["einheit"] for v in r["vorschlaege"]] == ["E1"]
    assert r["vorschlaege"][0]["minuten"] == 12
    assert "geteilt_aus" not in r["stufen"]["zuordnung"][0]


# --------------------------------------------------------------------------
# Prinzip 1: eingefrorene Stufen
# --------------------------------------------------------------------------

def test_stufen_identisch_bei_teil_und_volllauf(tmp_path):
    args = _args(tmp_path,
                 config={"pauschale_minuten": {"mail": 6}, "tageshoechstminuten": 60,
                         "intern_stichworte": ["Fortbildung"],
                         "sperrwoerter_mandant": ["Rückfrage"],
                         "mandate": {"2026-001": {"sammelzeit_verboten": True}}},
                 termine=[_termin(start="2026-07-06T08:00:00", ende="2026-07-06T09:00:00"),
                          _termin(betreff="Fortbildung", start="2026-07-06T10:00:00",
                                  ende="2026-07-06T11:00:00")],
                 mails=[_mail(), _mail(betreff="AW: Az. 2026-001 Rückfrage",
                                       zeitstempel="2026-07-06T15:00:00", absender="X")])
    voll = report(EXECUTOR, *args)
    stufen = ("erfassung", "bereinigung", "einheiten", "zuordnung", "zeiten")
    for i, stufe in enumerate(stufen):
        teil = report(EXECUTOR, *args, "--bis-stufe", stufe)
        assert list(teil["stufen"]) == list(stufen[:i + 1])
        assert "vorschlaege" not in teil
        for frueher in stufen[:i + 1]:
            assert teil["stufen"][frueher] == voll["stufen"][frueher], (stufe, frueher)
    # Die Kürzung (Phase zeiten) hat die Stufe zuordnung nicht berührt.
    assert any(z["kuerzung"] for z in voll["stufen"]["zeiten"])


def test_spaetere_phasen_referenzieren_nur_ids(tmp_path):
    r = _report(tmp_path, config={"pauschale_minuten": {"mail": 6}},
                termine=[_termin()], mails=[_mail()])
    spur_ids = {s["id"] for s in r["stufen"]["erfassung"]["spuren"]}
    einheit_ids = {e["id"] for e in r["stufen"]["einheiten"]}
    assert all(set(e["spuren"]) <= spur_ids for e in r["stufen"]["einheiten"])
    assert {z["einheit"] for z in r["stufen"]["zuordnung"]} == einheit_ids
    assert {z["einheit"] for z in r["stufen"]["zeiten"]} == einheit_ids
    assert all(set(v["belege"]["spuren"]) <= spur_ids for v in r["vorschlaege"])


# --------------------------------------------------------------------------
# Phase 6 · zeiten
# --------------------------------------------------------------------------

def test_intervall_vereinigung_innerhalb_einer_einheit():
    """Phase zeiten rechnet `minuten` über `core/calc/zeit.vereinigte_minuten`.
    Nach Phase 4 tragen Mehr-Spuren-Einheiten (Mail/Chat-Threads) keine
    Intervalle, deshalb wird die Vereinigung an der Bibliothek selbst geprüft:
    Überlappungen zählen einmal, Lücken nicht."""
    import datetime as dt

    from zeit.intervalle import vereinigte_minuten
    t = lambda h, m: dt.datetime(2026, 7, 6, h, m, tzinfo=dt.timezone.utc)  # noqa: E731
    assert vereinigte_minuten([(t(9, 0), t(10, 0)), (t(9, 30), t(10, 30))]) == 90
    assert vereinigte_minuten([(t(9, 0), t(10, 0)), (t(9, 15), t(9, 45))]) == 60
    assert vereinigte_minuten([(t(9, 0), t(9, 30)), (t(10, 0), t(10, 30))]) == 60
    assert vereinigte_minuten([(t(9, 0), t(9, 30)), (t(9, 30), t(10, 0))]) == 60
    assert vereinigte_minuten([]) == 0


def test_zeiten_felder_und_textbudget(tmp_path):
    r = _report(tmp_path, config={"pauschale_minuten": {"mail": 6}, "zeichen_pro_stunde": 600},
                termine=[_termin(start="2026-07-06T09:00:00", ende="2026-07-06T09:47:00")],
                mails=[_mail()])
    t, m = _zeit(r, "E1"), _zeit(r, "E2")
    assert (t["intervall_minuten"], t["pauschal_minuten"], t["minuten"]) == (47, 0, 47)
    assert (m["intervall_minuten"], m["pauschal_minuten"], m["minuten"]) == (0, 6, 6)
    assert t["text_max_zeichen"] == 470   # ⌈47/60 × 600⌉
    assert m["text_max_zeichen"] == 60    # ⌈6/60 × 600⌉
    v = {x["einheit"]: x for x in r["vorschlaege"]}
    assert v["E1"]["text_max_zeichen"] == 470


def test_textbudget_mindestens_40_und_nur_mit_config(tmp_path):
    r = _report(tmp_path, config={"pauschale_minuten": {"mail": 2}, "zeichen_pro_stunde": 300},
                mails=[_mail()])
    assert r["vorschlaege"][0]["text_max_zeichen"] == 40
    r = _report(tmp_path, config={"pauschale_minuten": {"mail": 2}}, mails=[_mail()])
    assert r["vorschlaege"][0]["text_max_zeichen"] is None


def test_tageskuerzung_nur_intern(tmp_path):
    r = _report(tmp_path,
                config={"tageshoechstminuten": 120, "intern_stichworte": ["Fortbildung",
                                                                          "Teambesprechung"]},
                termine=[_termin(start="2026-07-06T08:00:00", ende="2026-07-06T09:00:00"),
                         _termin(betreff="Fortbildung", start="2026-07-06T09:00:00",
                                 ende="2026-07-06T10:00:00"),
                         _termin(betreff="Teambesprechung", start="2026-07-06T10:00:00",
                                 ende="2026-07-06T10:30:00")])
    # Summe 150 > 120: die größte interne Einheit (Fortbildung, 60) wird um 30 gekürzt.
    assert _zeit(r, "E1")["minuten"] == 60 and _zeit(r, "E1")["kuerzung"] is None
    assert _zeit(r, "E2")["kuerzung"] == {"vorher": 60, "nachher": 30}
    assert _zeit(r, "E3")["kuerzung"] is None
    assert r["summen"]["je_tag"] == {"2026-07-06": 120}
    assert r["warnungen"] == []
    # Gekürzter Termin trägt Minuten statt start/ende (Abnehmer rechnet sonst 60).
    v = {x["einheit"]: x for x in r["vorschlaege"]}
    assert v["E2"]["leistung"]["minuten"] == 30 and v["E2"]["leistung"]["start"] is None
    assert v["E1"]["leistung"]["minuten"] is None and v["E1"]["leistung"]["start"]


def test_tageskuerzung_reicht_nicht_warnung_abrechenbar_unveraendert(tmp_path):
    r = _report(tmp_path,
                config={"tageshoechstminuten": 60, "intern_stichworte": ["Fortbildung"]},
                termine=[_termin(start="2026-07-06T08:00:00", ende="2026-07-06T09:30:00"),
                         _termin(betreff="Fortbildung", start="2026-07-06T10:00:00",
                                 ende="2026-07-06T10:20:00")])
    assert _zeit(r, "E1")["minuten"] == 90 and _zeit(r, "E1")["kuerzung"] is None
    assert _zeit(r, "E2")["kuerzung"] == {"vorher": 20, "nachher": 1}
    w = [x for x in r["warnungen"] if x["typ"] == "tageshoechstwert_ueberschritten"]
    assert w == [{"typ": "tageshoechstwert_ueberschritten", "datum": "2026-07-06",
                  "summe_minuten": 91, "grenze_minuten": 60, "hinweis": w[0]["hinweis"]}]
    assert r["summen"]["abrechenbar_je_az"] == {"2026-001": 90}


def test_ueberlappung_nur_zwischen_verschiedenen_akten(tmp_path):
    r = _report(tmp_path,
                termine=[_termin(start="2026-07-06T09:00:00", ende="2026-07-06T10:00:00")],
                aktivitaeten=[
                    _aktivitaet("2026-07-06T09:30:00", "2026-07-06T09:50:00"),      # gleiche Akte
                    _aktivitaet("2026-07-06T09:40:00", "2026-07-06T10:10:00",
                                "Az. 2026-002 Entwurf"),                            # andere Akte
                ])
    paare = [(w["einheit_a"]["einheit"], w["einheit_b"]["einheit"]) for w in r["warnungen"]]
    assert paare == [("E1", "E3"), ("E2", "E3")]


def test_sperrwoerter_nur_bei_mandantensichtbarkeit(tmp_path):
    r = _report(tmp_path,
                config={"sperrwoerter_mandant": ["Korrektur", "intern"],
                        "intern_stichworte": ["Fortbildung"]},
                termine=[_termin(betreff="Az. 2026-001 Korrektur Schriftsatz"),
                         _termin(betreff="Fortbildung Korrektur", start="2026-07-06T10:00:00",
                                 ende="2026-07-06T10:30:00")])
    v = {x["einheit"]: x for x in r["vorschlaege"]}
    assert v["E1"]["leistung"]["stichworte"] == ["Az. 2026-001 Schriftsatz"]
    assert v["E2"]["leistung"]["stichworte"] == ["Fortbildung Korrektur"]
    assert [(h["typ"], h["einheit"], h["wort"]) for h in r["hinweise"]] == [
        ("sperrwort_entfernt", "E1", "Korrektur")]


def test_taetigkeitsart_regeln_erste_gewinnt_und_luecken(tmp_path):
    r = _report(tmp_path,
                config={"pauschale_minuten": {"mail": 6},
                        "taetigkeitsarten": ["Besprechung", "Korrespondenz"],
                        "taetigkeitsart_regeln": [
                            {"quelle_typ": "mail", "stichwort": "Vergleich",
                             "taetigkeitsart": "Besprechung"},
                            {"quelle_typ": "mail", "taetigkeitsart": "Korrespondenz"},
                            {"stichwort": "Ortstermin", "taetigkeitsart": "Reise"}]},
                mails=[_mail(betreff="Az. 2026-001 Vergleich"), _mail(betreff="Az. 2026-001 X")],
                termine=[_termin(betreff="Az. 2026-001 Ortstermin"),
                         _termin(betreff="Az. 2026-001 Sonstiges", start="2026-07-06T11:00:00",
                                 ende="2026-07-06T11:30:00")])
    arten = {v["einheit"]: v["taetigkeitsart"] for v in r["vorschlaege"]}
    assert arten == {"E1": None, "E2": None, "E3": "Besprechung", "E4": "Korrespondenz"}
    luecken = {h["einheit"]: h["hinweis"] for h in r["hinweise"]
               if h["typ"] == "taetigkeitsart_luecke"}
    assert set(luecken) == {"E1", "E2"}
    assert "Reise" in luecken["E1"]
    assert "keine" in luecken["E2"]


def test_ohne_taetigkeitsarten_keine_luecke(tmp_path):
    r = _report(tmp_path, termine=[_termin()])
    assert r["vorschlaege"][0]["taetigkeitsart"] is None
    assert r["hinweise"] == []


def test_leistung_quellen_fuer_abnehmer(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN,
                chats=[{"zeitstempel": "2026-07-06T10:00:00", "teilnehmer": ["Beispiel GmbH"],
                        "anzahl_nachrichten": 2, "kanal": "Mandat"}],
                anrufe=[{"start": "2026-07-06T11:00:00", "ende": "2026-07-06T11:10:00",
                         "gegenstelle": "Muster AG", "richtung": "eingehend"}],
                dokumente=[{"zeitstempel": "2026-07-06T12:00:00",
                            "dateiname": "Az. 2026-001 Entwurf.docx", "aktion": "erstellt"}],
                aktivitaeten=[_aktivitaet("2026-07-06T14:00:00", "2026-07-06T14:20:00")])
    q = {v["leistung"]["quelle"]: v for v in r["vorschlaege"]}
    assert set(q) == {"chat", "anruf", "dokument", "aktivitaet"}
    assert q["anruf"]["leistung"]["stichworte"] == ["Telefonat eingehend",
                                                    "Gegenstelle: Muster AG"]
    assert q["dokument"]["leistung"]["stichworte"] == ["Dokument erstellt: Az. 2026-001 Entwurf.docx"]
    assert q["dokument"]["minuten"] == 10 and q["anruf"]["minuten"] == 10
    assert all(v["leistung"]["start"] is None for v in r["vorschlaege"])


# --------------------------------------------------------------------------
# Zeitumstellung: Spurdauer in echten Minuten, Ortszeit-Hinweise
# --------------------------------------------------------------------------

def test_spurdauer_an_beiden_umstellungstagen_mit_und_ohne_offset(tmp_path):
    r = _report(tmp_path, termine=[
        _termin(betreff="Az. 2026-001 Frühjahr ohne Offset",
                start="2026-03-29T01:30:00", ende="2026-03-29T03:30:00"),
        _termin(betreff="Az. 2026-001 Frühjahr mit Offset",
                start="2026-03-29T01:30:00+01:00", ende="2026-03-29T03:30:00+02:00"),
        _termin(betreff="Az. 2026-001 Herbst ohne Offset",
                start="2026-10-25T01:30:00", ende="2026-10-25T03:30:00"),
        _termin(betreff="Az. 2026-001 Herbst mit Offset",
                start="2026-10-25T01:30:00+02:00", ende="2026-10-25T03:30:00+01:00"),
    ])
    dauer = {s["betreff"]: s["dauer_minuten"] for s in r["stufen"]["erfassung"]["spuren"]}
    assert dauer == {"Az. 2026-001 Frühjahr ohne Offset": 60,
                     "Az. 2026-001 Frühjahr mit Offset": 60,
                     "Az. 2026-001 Herbst ohne Offset": 180,
                     "Az. 2026-001 Herbst mit Offset": 180}
    # Eindeutige Ortszeiten (01:30, 03:30) erzeugen keinen Hinweis.
    assert not [h for h in r["hinweise"] if h["typ"].startswith("ortszeit_")]


def test_ortszeit_in_luecke_oder_doppelt_gibt_hinweis_mit_spur(tmp_path):
    r = _report(tmp_path, termine=[
        _termin(betreff="Az. 2026-001 Lücke", start="2026-03-29T02:30:00",
                ende="2026-03-29T04:00:00"),
        _termin(betreff="Az. 2026-001 doppelt", start="2026-10-25T01:00:00",
                ende="2026-10-25T02:30:00"),
    ], mails=[_mail(zeitstempel="2026-10-25T02:15:00")])
    ortszeit = [(h["typ"], h["spur"], h["feld"], h["wert"]) for h in r["hinweise"]
                if h["typ"].startswith("ortszeit_")]
    assert ortszeit == [
        ("ortszeit_nicht_vorhanden", "kalender-0", "start", "2026-03-29T02:30:00"),
        ("ortszeit_mehrdeutig", "kalender-1", "ende", "2026-10-25T02:30:00"),
        ("ortszeit_mehrdeutig", "mail-0", "zeitstempel", "2026-10-25T02:15:00"),
    ]
    dauer = {s["id"]: s.get("dauer_minuten") for s in r["stufen"]["erfassung"]["spuren"]}
    # fold=0: 02:30 (Lücke) = 01:30 UTC → bis 04:00+02:00 (02:00 UTC) = 30 Minuten;
    # 01:00+02:00 (23:00 UTC) bis 02:30 erstes Vorkommen (00:30 UTC) = 90 Minuten.
    assert dauer["kalender-0"] == 30
    assert dauer["kalender-1"] == 90


def test_dateiname_mit_bindestrich_vor_az_ist_z0_treffer(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, dokumente=[
        {"zeitstempel": "2026-07-06T11:00:00", "dateiname": "Klageentwurf-2026-001.docx"}])
    z = r["stufen"]["zuordnung"][0]
    assert (z["route"], z["az"], z["zuordnung"]["stufe"]) == ("abrechenbar", "2026-001", "Z0")


def test_dokument_im_sharepoint_ordner_der_akte_ist_z0_treffer(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, dokumente=[
        {"zeitstempel": "2026-07-06T11:00:00", "dateiname": "Klageerwiderung_Entwurf.docx",
         "pfad": "/drive/root:/Mandate/2026/2026-001"}])
    z = r["stufen"]["zuordnung"][0]
    assert (z["route"], z["az"], z["zuordnung"]["stufe"]) == ("abrechenbar", "2026-001", "Z0")
    assert [v["einheit"] for v in r["vorschlaege"]] == [z["einheit"]]


def test_dokument_im_unterordner_der_akte_sharepoint_und_windows(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, dokumente=[
        {"zeitstempel": "2026-07-06T11:00:00", "dateiname": "Klageerwiderung_Entwurf.docx",
         "pfad": "/drive/root:/Mandate/2026-001/01 Schriftsätze"},
        {"zeitstempel": "2026-07-06T14:00:00", "dateiname": "Klage.docx",
         "pfad": "Akten\\2026-001\\01 Schriftsätze"}])
    for z in r["stufen"]["zuordnung"]:
        assert (z["route"], z["az"], z["zuordnung"]["stufe"]) == ("abrechenbar", "2026-001", "Z0")


def test_verkettete_aktenzeichen_in_dateiname_oder_ordner_bleiben_offen(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, dokumente=[
        {"zeitstempel": "2026-07-06T11:00:00", "dateiname": "2026-001-2026-002 Vergleich.docx"},
        {"zeitstempel": "2026-07-06T12:00:00", "dateiname": "Vergleich.docx",
         "pfad": "/drive/root:/Mandate/2026-001-2026-002"}])
    for z in r["stufen"]["zuordnung"]:
        assert z["route"] != "abrechenbar" and z["zuordnung_status"] != "eindeutig", z
        assert not [k for k in z["kandidaten"] if k["stufe"] == "Z0"]
    assert sorted(o["einheit"] for o in r["offen"]) == sorted(
        z["einheit"] for z in r["stufen"]["zuordnung"])


def test_deutsches_datum_vor_dem_az_ist_z0_treffer(tmp_path):
    r = _report(tmp_path, config=PAUSCHALEN, dokumente=[
        {"zeitstempel": "2026-07-06T11:00:00", "dateiname": "06.07.2026-2026-001 Klage.docx"}])
    z = r["stufen"]["zuordnung"][0]
    assert (z["route"], z["az"], z["zuordnung"]["stufe"]) == ("abrechenbar", "2026-001", "Z0")
