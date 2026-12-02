"""core/calc/zeit — Dauer-Berechnung und Aggregation für Zeitwerte (P3).

Öffentliche API:

    from zeit.rechner import (
        dauer_minuten,          # start+ende ODER minuten -> Minuten (int)
        runde_auf_takt,         # Minuten -> auf Abrechnungstakt aufgerundet
        ZeitEintrag,            # (az, datum, minuten) für die Aggregation
        summe_je_az,            # Summen je Aktenzeichen
        summe_je_az_und_datum,  # Summen je (Aktenzeichen, Datum)
        ZeitEingabeFehler,      # ungültige Eingabe
    )
    from zeit.intervalle import (
        zone, zeitpunkt, ortsdatum,       # IANA-Zone, Zeitstempel, Ortsdatum
        tagesfenster_utc, im_fenster,     # Kalendertage -> UTC-Intervall
        vereinigte_minuten, ueberlappen,  # Intervall-Vereinigung / -Schnitt
        utc, plus_minuten,                # UTC-Normalform, echte Minuten addieren
        ortszeit_hinweis,                 # Ortszeit in Umstellungslücke/-doppelung
    )

Reine Funktionen, nur Standardbibliothek, kein Datei-I/O. Genutzt von
`taetigkeitstext-rvg` und `passive-zeiterfassung` (dort zusätzlich
Intervall-Vereinigung und Tagesgrenzen je Zeitzone).
"""
from .rechner import (  # noqa: F401
    ZeitEingabeFehler,
    ZeitEintrag,
    dauer_minuten,
    runde_auf_takt,
    summe_je_az,
    summe_je_az_und_datum,
)
from .intervalle import (  # noqa: F401
    im_fenster,
    ortsdatum,
    ortszeit_hinweis,
    plus_minuten,
    tagesfenster_utc,
    ueberlappen,
    utc,
    vereinigte_minuten,
    zeitpunkt,
    zone,
)
