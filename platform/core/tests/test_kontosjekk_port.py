"""Porten for 282: kontosjekk — kundens enkle side oppå kontoregisteret.

  1. Et kontonummer føres inn med hvem som oppga det og hvordan — og
     kommer aldri ut igjen: svaret bærer masken.
  2. Et nummer som ikke er kontrollert, står først, og får en påminnelse
     i Frister (M-21) uten nummeret i tittelen. Den kvitteres ut når
     kontrollen er ført.
  3. Et BYTTET nummer sies som det: det er det sterkeste svindelsignalet.
  4. Den som oppga nummeret, kan ikke være den som bekrefter det.
  5. Kontonumrene er firmaets: en ansatt uten innsyn i økonomien ser dem
     ikke, og et annet firma verken ser eller kontrollerer dem.

MUTASJONER SOM DREPER DENNE: send nummeret tilbake i svaret, la den som
oppga nummeret bekrefte det, la fristen stå åpen etter kontrollen, la
naboen merke et nummer som kontrollert.
"""
import datetime
import json
import pathlib
import secrets

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt
from .test_lovfrister_port import _idag, _idem, _kunde
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]
KONTO_1 = "1503 40 12345"
KONTO_2 = "9710 05 99887"


def _frister(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "kontosjekktest")
        return m.execute(
            "SELECT tittel, status, (frist_ts AT TIME ZONE 'Europe/Oslo')"
            "::date::text FROM plikt WHERE tenant=%s"
            " ORDER BY (status = 'apen'), tittel", (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
def test_kontonummeret_hele_veien_fra_oppgitt_til_kontrollert(klient, app):
    tenant, c, h = _kunde()
    i_morgen = (_idag() + datetime.timedelta(days=1)).isoformat()

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    def lev(navn):
        return next(x for x in klient.get(
            "/v1/kontosjekk", cookies=c).json()["leverandorer"]
            if x["navn"] == navn)

    r0 = klient.get("/v1/kontosjekk", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["leverandorer"] == []
    assert r0.json()["sammendrag"] == {"leverandorer": 0,
                                       "ikke_kontrollert": 0, "byttet": 0}

    # FORMEN.
    god = {"leverandor": "Nordlys Elektro AS", "kontonummer": KONTO_1,
           "kanal": "faktura", "oppgitt_av": "Faktura nr. 1042"}
    for feil in ({**god, "leverandor": " "}, {**god, "kontonummer": ""},
                 {**god, "kontonummer": "12"}, {**god, "kanal": "sms"},
                 {**god, "oppgitt_av": ""},
                 {**god, "notat": "x" * 2001}):
        assert post("/v1/kontosjekk", feil).status_code in (400, 409), feil
    assert klient.get("/v1/kontosjekk",
                      cookies=c).json()["sammendrag"]["ikke_kontrollert"] == 0

    # FØRT INN. Nummeret kommer aldri ut igjen; samme trykk to ganger er
    # én føring.
    nokkel = secrets.token_hex(16)
    r = post("/v1/kontosjekk", god, idem=nokkel)
    assert r.status_code == 200, r.text
    oid = r.json()["oppgave_id"]
    assert (r.json()["ny"], r.json()["paaminnelse"]) == (True, True)
    for hemmelig in (KONTO_1, KONTO_1.replace(" ", "")):
        assert hemmelig not in r.text
    assert r.json()["konto_maske"] and r.json()["konto_maske"] != KONTO_1
    r2 = post("/v1/kontosjekk", god, idem=nokkel)
    assert r2.status_code == 200 and r2.json()["oppgave_id"] == oid, r2.text
    assert r2.json()["ny"] is False
    x = lev("Nordlys Elektro AS")
    assert (x["konto_maske"], x["oppgitt_av"], x["kanal"], x["oppgave_id"],
            x["kontrollert"], x["byttet"]) == (
        r.json()["konto_maske"], "Faktura nr. 1042", "faktura", oid, False,
        False)
    assert klient.get("/v1/kontosjekk", cookies=c).json()["sammendrag"] == {
        "leverandorer": 1, "ikke_kontrollert": 1, "byttet": 0}
    # PÅMINNELSEN STÅR I FRISTER — uten nummeret, én gang.
    f = _frister(tenant)
    assert f == [("Kontroller kontonummeret til Nordlys Elektro AS før dere"
                  " betaler", "apen", i_morgen)], f
    assert KONTO_1.replace(" ", "") not in json.dumps(f)

    # EN ANSATT uten innsyn i økonomien ser ikke kontonumrene.
    _bid, ac, ah = _ansatt(tenant)
    assert klient.get("/v1/kontosjekk", cookies=ac).status_code == 403
    assert post("/v1/kontosjekk", god, ac, ah).status_code == 403
    # ET ANNET FIRMA ser dem ikke og kan ikke merke dem som kontrollert.
    nabo, c2, h2 = _kunde()
    assert klient.get("/v1/kontosjekk",
                      cookies=c2).json()["leverandorer"] == []
    assert post(f"/v1/kontosjekk/{oid}/kontrollert",
                {"metode": "ringte_kjent_nummer", "av": "Kapret"},
                c2, h2).status_code in (404, 409)
    assert lev("Nordlys Elektro AS")["kontrollert"] is False
    assert _frister(nabo) == []

    # DEN SOM OPPGA NUMMERET KAN IKKE BEKREFTE DET.
    for galt in ({"metode": "gjettet", "av": "Kari"},
                 {"metode": "ringte_kjent_nummer", "av": " "}):
        assert post(f"/v1/kontosjekk/{oid}/kontrollert",
                    galt).status_code == 400, galt
    assert post(f"/v1/kontosjekk/{oid}/kontrollert",
                {"metode": "ringte_kjent_nummer",
                 "av": "Faktura nr. 1042"}).status_code in (400, 409)
    assert lev("Nordlys Elektro AS")["kontrollert"] is False

    # KONTROLLERT: hvem, hvordan — og påminnelsen er kvittert ut.
    r = post(f"/v1/kontosjekk/{oid}/kontrollert",
             {"metode": "ringte_kjent_nummer", "av": "Kari i regnskap",
              "notat": "Ringte sentralbordet."})
    assert r.status_code == 200, r.text
    x = lev("Nordlys Elektro AS")
    assert (x["kontrollert"], x["kontrollert_av"], x["metode"],
            x["kontrollert_dato"]) == (
        True, "Kari i regnskap", "ringte_kjent_nummer", _idag().isoformat())
    assert r.json()["sammendrag"] == {"leverandorer": 1,
                                      "ikke_kontrollert": 0, "byttet": 0}
    assert [y[1] for y in _frister(tenant)] == ["lukket"]

    # ET BYTTET NUMMER — samme leverandør, skrevet litt annerledes.
    r = post("/v1/kontosjekk", {"leverandor": "  nordlys  elektro as ",
                                "kontonummer": KONTO_2, "kanal": "epost",
                                "oppgitt_av": "ole@nordlys-elektro.example"})
    assert r.status_code == 200 and r.json()["ny"] is True, r.text
    alle = klient.get("/v1/kontosjekk", cookies=c).json()
    assert len(alle["leverandorer"]) == 1, "samme leverandør ble to"
    x = alle["leverandorer"][0]
    assert (x["byttet"], x["kontrollert"], x["oppgave_id"]) == (
        True, False, r.json()["oppgave_id"])
    assert alle["sammendrag"] == {"leverandorer": 1, "ikke_kontrollert": 1,
                                  "byttet": 1}
    assert [y[1] for y in _frister(tenant)] == ["lukket", "apen"]
    assert KONTO_2.replace(" ", "") not in klient.get(
        "/v1/kontosjekk", cookies=c).text

    # EN LEVERANDØR TIL: de som ikke er kontrollert, står først.
    r = post("/v1/kontosjekk", {"leverandor": "Akme Rør AS",
                                "kontonummer": "6011 05 44332",
                                "kanal": "telefon", "oppgitt_av": "Per"})
    oid3 = r.json()["oppgave_id"]
    assert post(f"/v1/kontosjekk/{oid3}/kontrollert",
                {"metode": "fysisk_mote", "av": "Anne"}).status_code == 200
    navn = [y["navn"] for y in klient.get(
        "/v1/kontosjekk", cookies=c).json()["leverandorer"]]
    assert navn == ["Nordlys Elektro AS", "Akme Rør AS"], navn


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    from api import kontosjekk, tjenester
    from api.kontovakt import KANALER, METODER
    assert "kontosjekk" in tjenester.KATALOG
    assert tjenester.PREFIKS["kontosjekk"] == {"kontosjekk"}
    # Den enkle siden åpner IKKE fagregisterets API.
    assert tjenester.PREFIKS["kontovakt"] == {"kontovakt"}
    # Samme navn, skrevet ulikt, er samme leverandør.
    assert kontosjekk._ref("Nordlys Elektro AS") \
        == kontosjekk._ref("  nordlys  ELEKTRO as ")
    assert kontosjekk._ref("Nordlys Elektro AS") \
        != kontosjekk._ref("Nordlys Elektro")
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.kontosjekk", "ui.start.kontosjekk",
                  "ui.start.ikke_kontrollert", "ui.start.alle_kontrollert"):
            assert n in tekster, (sprak, n)
        for k in KANALER:
            assert f"ui.kontosjekk.kanal.{k}" in tekster, (sprak, k)
        for m in METODER:
            assert f"ui.kontosjekk.metode.{m}" in tekster, (sprak, m)
