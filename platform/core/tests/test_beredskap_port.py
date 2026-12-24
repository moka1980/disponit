"""Porten for 280: beredskapslista.

  1. Et punkt er «hva skjer – hvem ringer vi – hva gjør vi først», og
     lista står i den rekkefølgen den ble skrevet.
  2. Alle ansatte leser lista; bare den som kan bestille, endrer den.
  3. Lista er firmaets: et annet firma ser den ikke og kan ikke røre den.
  4. «Vi har sett over lista» krever at det finnes en liste, kan ikke
     dateres fram i tid, og legger en ÅRLIG frist i Frister — én, som
     kvitteres ut neste gang, ikke en ny hver gang.
  5. Samme trykk to ganger er ett punkt og én gjennomgang.

MUTASJONER SOM DREPER DENNE: la en leser skrive, la naboen slette, legg en
ny frist for hver gjennomgang, godta en gjennomgang av en tom liste.
"""
import datetime
import json
import pathlib
import secrets

from .test_api import (DSN, MIGRATOR_DSN, app, dekker,  # noqa: F401
                       klient, miljo)
from .test_avvik_port import _ansatt
from .test_lovfrister_port import _idag, _idem, _kunde
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]


def _om(dager: int) -> str:
    return (_idag() + datetime.timedelta(days=dager)).isoformat()


def _frister(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "beredskaptest")
        return m.execute(
            "SELECT tittel, status, (frist_ts AT TIME ZONE 'Europe/Oslo')"
            "::date::text, gjentakelse FROM plikt WHERE tenant=%s"
            " ORDER BY frist_ts", (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
@dekker("beredskap_tom_liste")
def test_lista_hele_veien_med_aarlig_paaminnelse(klient, app):
    tenant, c, h = _kunde()

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    r0 = klient.get("/v1/beredskap", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["punkter"] == [] and r0.json()["gjennomganger"] == []
    assert r0.json()["sammendrag"] == {
        "punkter": 0, "dogn_siden_gjennomgang": None,
        "boer_sees_over": False}

    # EN TOM LISTE kan ikke sees over.
    r = post("/v1/beredskap/gjennomgang", {"dato": _om(0)})
    assert (r.status_code, r.json()["feil"]) == (409, "beredskap_tom_liste")
    assert _frister(tenant) == []

    # FORMEN.
    god = {"hendelse": "Strømmen går", "kontakt": "Nordlys Elektro",
           "telefon": "+47 400 00 000",
           "tiltak": "Slå av hovedbryteren i gangen."}
    for feil in ({**god, "hendelse": " "}, {**god, "kontakt": ""},
                 {**god, "hendelse": "x" * 121},
                 {**god, "telefon": "ring meg"},
                 {**god, "telefon": "1" * 41},
                 {**god, "tiltak": "x" * 601},
                 {**god, "punkt_id": "ikke-en-id"}):
        assert post("/v1/beredskap", feil).status_code == 400, feil

    # TO PUNKTER, i den rekkefølgen de ble skrevet. Samme trykk to ganger
    # er ett punkt.
    nokkel = secrets.token_hex(16)
    r = post("/v1/beredskap", god, idem=nokkel)
    assert r.status_code == 200 and r.json()["ny"] is True, r.text
    pid = r.json()["punkt_id"]
    r2 = post("/v1/beredskap", god, idem=nokkel)
    assert (r2.json()["punkt_id"], r2.json()["ny"]) == (pid, False)
    r = post("/v1/beredskap", {"hendelse": "Datasystemet virker ikke",
                               "kontakt": "Kari hos IT-hjelpen"})
    assert r.status_code == 200, r.text
    p = r.json()["punkter"]
    assert [(x["hendelse"], x["kontakt"], x["telefon"], x["tiltak"])
            for x in p] == [
        ("Strømmen går", "Nordlys Elektro", "+47 400 00 000",
         "Slå av hovedbryteren i gangen."),
        ("Datasystemet virker ikke", "Kari hos IT-hjelpen", "", "")]
    # Lista finnes og er aldri sett over: da bør den sees over.
    assert r.json()["sammendrag"] == {
        "punkter": 2, "dogn_siden_gjennomgang": None,
        "boer_sees_over": True}

    # RETTING: samme punkt, nytt nummer. En id klienten fant på, blir
    # ikke et nytt punkt.
    r = post("/v1/beredskap", {**god, "punkt_id": pid,
                               "telefon": "400 11 222"})
    assert r.status_code == 200 and r.json()["ny"] is False, r.text
    assert r.json()["punkter"][0]["telefon"] == "400 11 222"
    assert len(r.json()["punkter"]) == 2
    assert post("/v1/beredskap", {
        **god, "punkt_id": "00000000-0000-4000-8000-000000000001"}
    ).status_code == 404

    # EN ANSATT leser lista, men endrer den ikke.
    _bid, ac, ah = _ansatt(tenant)
    r = klient.get("/v1/beredskap", cookies=ac)
    assert r.status_code == 200 and len(r.json()["punkter"]) == 2
    assert post("/v1/beredskap", god, ac, ah).status_code == 403
    assert post(f"/v1/beredskap/{pid}/slett", {}, ac, ah).status_code == 403
    assert post("/v1/beredskap/gjennomgang", {"dato": _om(0)}, ac,
                ah).status_code == 403
    # ET ANNET FIRMA ser den ikke og kan ikke røre den.
    nabo, c2, h2 = _kunde()
    assert klient.get("/v1/beredskap", cookies=c2).json()["punkter"] == []
    assert post(f"/v1/beredskap/{pid}/slett", {}, c2, h2).status_code == 404
    assert post("/v1/beredskap", {**god, "punkt_id": pid, "kontakt": "Kapret"},
                c2, h2).status_code == 404
    assert klient.get("/v1/beredskap",
                      cookies=c).json()["punkter"][0]["kontakt"] \
        == "Nordlys Elektro"

    # «VI HAR SETT OVER LISTA.»
    for galt in ({}, {"dato": "i dag"}, {"dato": _om(0), "notat": "x" * 601}):
        assert post("/v1/beredskap/gjennomgang", galt).status_code == 400
    assert post("/v1/beredskap/gjennomgang",
                {"dato": _om(1)}).status_code == 400
    nokkel = secrets.token_hex(16)
    r = post("/v1/beredskap/gjennomgang",
             {"dato": _om(-10), "notat": "Byttet nummer til elektrikeren"},
             idem=nokkel)
    assert r.status_code == 200, r.text
    assert (r.json()["ny"], r.json()["paaminnelse"]) == (True, True)
    assert r.json()["sammendrag"] == {
        "punkter": 2, "dogn_siden_gjennomgang": 10, "boer_sees_over": False}
    assert r.json()["gjennomganger"][0]["notat"] \
        == "Byttet nummer til elektrikeren"
    d = datetime.date.fromisoformat(_om(-10))
    om_et_aar = d.replace(year=d.year + 1).isoformat() \
        if (d.month, d.day) != (2, 29) else None
    f = _frister(tenant)
    assert [(x[0], x[1], x[3]) for x in f] == [
        ("Se over beredskapslista", "apen", "aarlig")], f
    if om_et_aar:
        assert f[0][2] == om_et_aar
    # Samme trykk igjen: ingen ny gjennomgang, og fristen står urørt.
    r = post("/v1/beredskap/gjennomgang", {"dato": _om(-10)}, idem=nokkel)
    assert r.status_code == 200 and r.json()["ny"] is False
    assert len(r.json()["gjennomganger"]) == 1 and _frister(tenant) == f
    # NESTE GJENNOMGANG kvitterer ut den samme fristen — ikke en til.
    r = post("/v1/beredskap/gjennomgang", {"dato": _om(0)})
    assert r.status_code == 200 and r.json()["paaminnelse"] is True, r.text
    assert len(r.json()["gjennomganger"]) == 2
    assert r.json()["sammendrag"]["dogn_siden_gjennomgang"] == 0
    f2 = _frister(tenant)
    assert len(f2) == 1 and f2[0][1] == "apen" and f2[0][2] > _om(300), f2
    assert _frister(nabo) == []

    # SLETT.
    r = post(f"/v1/beredskap/{pid}/slett", {})
    assert r.status_code == 200, r.text
    assert [x["hendelse"] for x in r.json()["punkter"]] == [
        "Datasystemet virker ikke"]
    assert post(f"/v1/beredskap/{pid}/slett", {}).status_code == 404


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    from api import tjenester
    assert "beredskap" in tjenester.KATALOG
    assert tjenester.PREFIKS["beredskap"] == {"beredskap"}
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.beredskap", "ui.start.beredskap",
                  "ui.start.boer_sees_over", "ui.start.sett_over"):
            assert n in tekster, (sprak, n)
