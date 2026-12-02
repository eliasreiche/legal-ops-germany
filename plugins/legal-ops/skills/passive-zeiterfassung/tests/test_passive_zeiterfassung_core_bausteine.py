"""Unit-Tests der neuen generischen Bausteine in `core/calc/`:
`zeit/intervalle.py` (Zone, Zeitpunkt, Tagesfenster, Vereinigung) und
`zuordnung/az.py:unbekannte_az_angaben()`.

Eindeutiger Testdateiname (mehrere Skills heißen `executor.py`).
"""
from __future__ import annotations

import datetime as dt

import pytest

from zeit.intervalle import (  # noqa: E402  (Pfad aus plugins/conftest.py)
    im_fenster,
    ortsdatum,
    ortszeit_hinweis,
    plus_minuten,
    tagesfenster_utc,
    ueberlappen,
    vereinigte_minuten,
    zeitpunkt,
    zone,
)
from zeit.rechner import ZeitEingabeFehler  # noqa: E402
from zuordnung import unbekannte_az_angaben  # noqa: E402
from zuordnung.az import az_gefunden_in_pfad, az_gefunden_in_text, normalisiere_az  # noqa: E402

BERLIN = zone("Europe/Berlin")
UTC = dt.timezone.utc


def test_zone_unbekannt_ist_eingabefehler():
    for name in ("Mond/Krater", "", None, "../etc"):
        with pytest.raises(ZeitEingabeFehler):
            zone(name)


def test_zeitpunkt_ohne_offset_gilt_als_ortszeit():
    sommer = zeitpunkt("2026-07-06T09:00:00", BERLIN)
    winter = zeitpunkt("2026-01-06T09:00:00", BERLIN)
    assert sommer.astimezone(UTC).hour == 7
    assert winter.astimezone(UTC).hour == 8
    assert zeitpunkt("2026-07-06T09:00:00Z", BERLIN).astimezone(UTC).hour == 9
    with pytest.raises(ZeitEingabeFehler):
        zeitpunkt("06.07.2026", BERLIN)


def test_tagesfenster_normal_und_zeitumstellung():
    tag = dt.date(2026, 7, 6)
    start, ende = tagesfenster_utc(tag, tag, BERLIN)
    assert (ende - start) == dt.timedelta(hours=24)
    m = dt.date(2026, 3, 29)
    start, ende = tagesfenster_utc(m, m, BERLIN)
    assert (start.isoformat(), ende.isoformat()) == ("2026-03-28T23:00:00+00:00",
                                                     "2026-03-29T22:00:00+00:00")
    assert ende - start == dt.timedelta(hours=23)
    o = dt.date(2026, 10, 25)
    start, ende = tagesfenster_utc(o, o, BERLIN)
    assert (start.isoformat(), ende.isoformat()) == ("2026-10-24T22:00:00+00:00",
                                                     "2026-10-25T23:00:00+00:00")
    assert ende - start == dt.timedelta(hours=25)


def test_tagesfenster_offen_und_verkehrt():
    assert tagesfenster_utc(None, None, BERLIN) == (None, None)
    start, ende = tagesfenster_utc(dt.date(2026, 7, 6), None, BERLIN)
    assert ende is None and im_fenster(dt.datetime(2030, 1, 1, tzinfo=UTC), (start, ende))
    with pytest.raises(ZeitEingabeFehler):
        tagesfenster_utc(dt.date(2026, 7, 8), dt.date(2026, 7, 6), BERLIN)


def test_im_fenster_halboffen():
    fenster = tagesfenster_utc(dt.date(2026, 7, 6), dt.date(2026, 7, 6), BERLIN)
    assert im_fenster(fenster[0], fenster)
    assert not im_fenster(fenster[1], fenster)


def test_ortsdatum():
    assert ortsdatum(dt.datetime(2026, 7, 6, 22, 30, tzinfo=UTC), BERLIN) == "2026-07-07"


def test_vereinigte_minuten_und_ueberlappen():
    t = lambda h, m=0, s=0: dt.datetime(2026, 7, 6, h, m, s, tzinfo=UTC)  # noqa: E731
    assert vereinigte_minuten([(t(9), t(10)), (t(9, 30), t(11)), (t(12), t(12, 15))]) == 135
    assert vereinigte_minuten([(t(9), t(9, 0, 30))]) == 1  # angebrochene Minute aufgerundet
    with pytest.raises(ZeitEingabeFehler):
        vereinigte_minuten([(t(10), t(9))])
    assert ueberlappen((t(9), t(10)), (t(9, 59), t(11)))
    assert not ueberlappen((t(9), t(10)), (t(10), t(11)))


def test_unbekannte_az_angaben():
    bekannt = ["2026-001", "2026-002", "12 O 345/26"]
    assert unbekannte_az_angaben("Az. 2026-001 und Az. 2026-002", bekannt) == []
    assert unbekannte_az_angaben("Neue Anfrage Az. 2026-017, Frist", bekannt) == ["2026-017"]
    assert unbekannte_az_angaben("Aktenzeichen: 7/2026.", bekannt) == ["7/2026"]
    assert unbekannte_az_angaben("Az.: 12 O 345/26 Termin", bekannt) == []
    assert unbekannte_az_angaben("az 2026-099 / AZ. 2026-099", bekannt) == ["2026-099"]
    # Ohne Marker wird nichts als Aktenzeichen gedeutet.
    assert unbekannte_az_angaben("Termin 2026-07-06, Tel. 030 1234", bekannt) == []
    assert unbekannte_az_angaben("Azubi-Treffen 2026", bekannt) == []


# --------------------------------------------------------------------------
# Zeitumstellung: Dauer in echten Minuten (UTC), nie Wanduhr-Differenz
# --------------------------------------------------------------------------

@pytest.mark.parametrize("start, ende, minuten", [
    # Frühjahr 2026-03-29: 02:00 → 03:00, die Nacht ist eine Stunde kürzer.
    ("2026-03-29T01:30:00", "2026-03-29T03:30:00", 60),
    ("2026-03-29T01:30:00+01:00", "2026-03-29T03:30:00+02:00", 60),
    # Herbst 2026-10-25: 03:00 → 02:00, die Nacht ist eine Stunde länger.
    ("2026-10-25T01:30:00", "2026-10-25T03:30:00", 180),
    ("2026-10-25T01:30:00+02:00", "2026-10-25T03:30:00+01:00", 180),
    # Normaltag zur Kontrolle.
    ("2026-07-06T09:00:00", "2026-07-06T10:00:00", 60),
])
def test_vereinigte_minuten_ueber_zeitumstellung(start, ende, minuten):
    a, b = zeitpunkt(start, BERLIN), zeitpunkt(ende, BERLIN)
    assert vereinigte_minuten([(a, b)]) == minuten


def test_ueberlappen_ueber_zeitumstellung_in_echter_zeit():
    # Gleiche ZoneInfo, doppelte Herbststunde: a = erstes Vorkommen
    # (00:30–00:40 UTC), b = zweites Vorkommen (01:35–01:50 UTC). Auf der
    # Wanduhr schneiden sie sich, in echter Zeit nicht.
    w = lambda h, m, fold: dt.datetime(2026, 10, 25, h, m, tzinfo=BERLIN, fold=fold)  # noqa: E731
    a = (w(2, 30, 0), w(2, 40, 0))
    b = (w(2, 35, 1), w(2, 50, 1))
    assert not ueberlappen(a, b)
    assert vereinigte_minuten([a, b]) == 25


def test_ortszeit_hinweis_luecke_und_doppelung():
    assert ortszeit_hinweis("2026-03-29T02:30:00", BERLIN) == "ortszeit_nicht_vorhanden"
    assert ortszeit_hinweis("2026-10-25T02:30:00", BERLIN) == "ortszeit_mehrdeutig"
    assert ortszeit_hinweis("2026-10-25T02:30:00+01:00", BERLIN) is None
    assert ortszeit_hinweis("2026-03-29T01:30:00", BERLIN) is None
    assert ortszeit_hinweis("2026-07-06T09:00:00", BERLIN) is None


def test_ortszeit_mehrdeutig_und_luecke_deterministisch_fold0():
    # Doppelte Herbststunde: erstes Vorkommen (Offset vor der Umstellung, +02:00).
    assert zeitpunkt("2026-10-25T02:30:00", BERLIN).astimezone(UTC) \
        == dt.datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    # Frühjahrslücke: gelesen mit dem Offset vor der Umstellung (+01:00).
    assert zeitpunkt("2026-03-29T02:30:00", BERLIN).astimezone(UTC) \
        == dt.datetime(2026, 3, 29, 1, 30, tzinfo=UTC)


@pytest.mark.parametrize("start, minuten, ende_utc", [
    ("2026-03-29T01:30:00", 120, dt.datetime(2026, 3, 29, 2, 30, tzinfo=UTC)),
    ("2026-03-29T01:30:00+01:00", 120, dt.datetime(2026, 3, 29, 2, 30, tzinfo=UTC)),
    ("2026-10-25T01:30:00", 120, dt.datetime(2026, 10, 25, 1, 30, tzinfo=UTC)),
    ("2026-10-25T01:30:00+02:00", 120, dt.datetime(2026, 10, 25, 1, 30, tzinfo=UTC)),
])
def test_plus_minuten_echte_minuten(start, minuten, ende_utc):
    a = zeitpunkt(start, BERLIN)
    ende = plus_minuten(a, minuten, BERLIN)
    assert ende.astimezone(UTC) == ende_utc
    assert vereinigte_minuten([(a, ende)]) == minuten


# --------------------------------------------------------------------------
# Az-Treffer nur an Token-Grenzen
# --------------------------------------------------------------------------

def test_az_treffer_nur_an_token_grenze():
    assert not az_gefunden_in_text("2026-001", "Az. 2026-0012 Rückfrage")
    assert not az_gefunden_in_text("2026-001", "Az. 2026-001-2")
    assert not az_gefunden_in_text("2026-001", "X2026-001")
    assert az_gefunden_in_text("2026-001", "Az. 2026-001, Rückfrage")
    assert az_gefunden_in_text("2026-001", "(2026-001)")
    assert az_gefunden_in_text("2026-001", "Rückfrage zu 2026-001.")
    assert az_gefunden_in_text("2026-001", "Klageerwiderung_2026-001_Entwurf.docx")
    assert az_gefunden_in_text("2026-001", "Az. 2026-001.docx")
    assert not az_gefunden_in_text("2026-001", "Az. 2026-001.2")
    assert unbekannte_az_angaben("Az. 2026-0012 Rückfrage", ["2026-001"]) == ["2026-0012"]


AZ_GRENZE_FAELLE = [
    # Hinten: Verbindungszeichen + Ziffer = Fortsetzung (Unterakte) → kein Treffer.
    ("2026-0012", False), ("2026-001/26", False), ("2026-001-2", False),
    ("2026-001\u20132", False), ("2026-001\u20112", False), ("2026-001.2", False),
    # Vorn: Buchstabe/Ziffer direkt davor → kein Treffer.
    ("X2026-001", False), ("Seite 32026-001", False),
    # Unterakten im Fließtext bleiben bewusst kein Treffer (dokumentierte Lücke).
    ("AW: 2026-001/1 Rückfrage", False), ("2026-001-2026-13-06", False),
    # Vorn symmetrisch: Ziffer + Verbindungszeichen davor setzt fort → kein
    # Treffer (verkettete Aktenzeichen, Zahlen-Ordner im Fließtext; Pfade
    # prüft `az_gefunden_in_pfad` segmentweise).
    ("1-2026-001", False), ("3/2026-001", False),
    ("Mandate/2026/2026-001/Klage.docx", False), ("/drive/root:/Akten/2026/2026-001", False),
    ("Akten\\2026\\2026-001\\Klage.docx", False),
    ("Az. 2026-001/2026-002 Verbindungsbeschluss", False),
    ("2026-001-2026-002 Vergleich.pdf", False), ("2026-07-06-2026-001-2026-002", False),
    # Buchstabe direkt hinter dem Az → kein Treffer.
    ("2026-001v2.docx", False),
    # Ausnahme vorn: Das Verbindungszeichen schließt ein Datum ab → Treffer.
    ("2026-07-06-2026-001-Klage.docx", True), ("20260706-2026-001.docx", True),
    ("2026-07-06_2026-001.docx", True),
    # Buchstabe, Unterstrich, Satzzeichen, Klammer = Grenze → Treffer.
    ("(2026-001).", True), ("2026-001.docx", True), ("Entwurf_2026-001_v2", True),
    ("Klage-2026-001.pdf", True), ("2026-001-Klageschrift.docx", True),
    ("Klageentwurf-2026-001.docx", True), ("Akte/2026-001/Schriftsatz", True),
    # Buchstaben-Zusätze treffen das Stamm-Az (beide angelegt → mehrdeutig).
    ("2026-001-A", True), ("2026-001/A", True), ("A-2026-001", True),
    # Datum direkt hinter dem Az ist eine Grenze.
    ("Mandate/2026-001/2026-07-06_Klage.docx", True),
    ("2026-001-2026-07-06 Schreiben Gegner.pdf", True), ("2026-001.2026-07-06.pdf", True),
    ("2026-001-20260706-Klage.docx", True), ("2026-001 - 2026-07-06.pdf", True),
    # Deutsches Datum TT.MM.JJJJ: vorn wie hinten eine Grenze, geprüft vor
    # der Fortsetzungsregel; ungültige Daten setzen fort.
    ("06.07.2026-2026-001 Klage.docx", True), ("06.07.2026_2026-001.docx", True),
    ("2026-001.06.07.2026", True), ("2026-001-06.07.2026 Schreiben.pdf", True),
    ("32.07.2026-2026-001", False), ("06.13.2026-2026-001", False),
    ("2026-001.32.07.2026", False),
    # Gedankenstrich/geschützter Bindestrich werden zu `-` normalisiert.
    ("Mandat 2026\u2013001", True), ("Mandat 2026\u2011001", True),
]


@pytest.mark.parametrize("text, treffer", AZ_GRENZE_FAELLE)
def test_az_token_grenze_parametrisiert(text, treffer):
    assert az_gefunden_in_text("2026-001", text) is treffer


def test_unbekannte_az_angaben_mit_buchstaben_nach_bindestrich():
    assert unbekannte_az_angaben("Az. 2026-001-Klage.docx", ["2026-001"]) == []
    assert unbekannte_az_angaben("Az. 2026-001-2 Klage", ["2026-001"]) == ["2026-001-2"]
    # Verkettete Angaben enthalten nach der Fließtext-Regel kein bekanntes Az
    # → gemeldet, nicht verschluckt.
    assert unbekannte_az_angaben("Az. 2026/2026-001", ["2026-001"]) == ["2026/2026-001"]
    assert unbekannte_az_angaben("Az. 2026-001/2026-002 Verbindungsbeschluss",
                                 ["2026-001", "2026-002"]) == ["2026-001/2026-002"]
    assert unbekannte_az_angaben("Az. 2026/2026-0012", ["2026-001"]) == ["2026/2026-0012"]


def test_az_mit_schraegstrich_und_datum_dahinter():
    assert az_gefunden_in_text("123/26", "123/26/2026-07-06 Schreiben.pdf")
    assert not az_gefunden_in_text("123/26", "123/26/2")


def test_normalisiere_az_strichvarianten():
    assert normalisiere_az("2026\u2013001") == normalisiere_az("2026\u2011001") == "2026-001"
    assert az_gefunden_in_text("2026\u2013001", "Rückfrage 2026-001")


@pytest.mark.parametrize("az, pfad, treffer", [
    # SharePoint und Windows gleich; Unterordner mit Ziffer davor/dahinter.
    ("2026-001", "/drive/root:/Mandate/2026-001/01 Schriftsätze", True),
    ("2026-001", "Akten\\2026-001\\01 Schriftsätze", True),
    ("2026-001", "/drive/root:/Mandate/2026-001/Schriftsätze", True),
    ("2026-001", "/drive/root:/Mandate/2026-001/2026", True),
    ("2026-001", "/drive/root:/Akten/2026/2026-001", True),
    ("2026-001", "/drive/root:/Mandate/2026/2026-001/01 Schriftsätze", True),
    # Verkettete Aktenzeichen als Ordnername → kein Treffer für beide.
    ("2026-001", "/drive/root:/Mandate/2026-001-2026-002", False),
    ("2026-002", "/drive/root:/Mandate/2026-001-2026-002", False),
    # Mehr-Segment-Fenster neben rein numerischem Segment (Datumsordner) zählt nicht.
    ("12/26", "/drive/root:/Scans/2025/12/26", False),
    ("12/26", "C:\\Posteingang\\2025\\12\\26\\scan.pdf", False),
    ("12/26", "/drive/root:/Akten/12/26/Klage.docx", True),
    # Windows-Ordner können kein `/` enthalten; `123_26` ist bewusst nicht „123/26".
    ("123/26", "Akten\\123_26\\Klage.docx", False),
    ("2026-001", "Mandate/2026-001/2026-07-06_Klage.docx", True),
    # Az mit eigenem `/`: Segmentfenster.
    ("123/26", "Akten/123/26/Klage.docx", True),
    ("123/26", "Akten\\123\\26\\01 Klage.docx", True),
    ("12/2026", "/drive/root:/Mandate/12/2026/03 Schriftsätze", True),
    # Unterakte als Ordner, anderes Az, leere Eingaben → kein Treffer.
    ("2026-001", "Akten/2026-001-2/01 Schriftsätze", False),
    ("2026-001", "Akten/2026-0012/x.docx", False),
    ("123/26", "Akten/123/261/x.docx", False),
    ("12/2026", "Akten/1/12/2026x", False),
    ("2026-001", "", False), ("", "Akten/2026-001", False),
])
def test_az_gefunden_in_pfad(az, pfad, treffer):
    assert az_gefunden_in_pfad(az, pfad) is treffer


@pytest.mark.parametrize("az, text, treffer", [
    ("2026-002", "Az. 2026-001/2026-002 Verbindungsbeschluss", False),
    ("2026-002", "2026-001-2026-002 Vergleich.pdf", False),
    ("12/2026", "Datum 06/12/2026", False),
    ("12/2026", "Termin am 06.07.2026-12/2026", True),
    ("2026-002", "2026-001-2026-002", False),
    ("123/26", "123/26K01", False),
    ("123/26", "Unser Az. 123/26.", True),
])
def test_az_token_grenze_weitere_aktenzeichen(az, text, treffer):
    assert az_gefunden_in_text(az, text) is treffer
