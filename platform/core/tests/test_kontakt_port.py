"""Porten for 289: kontaktskjemaet på de offentlige sidene.

Eier 28/12: «uten å skrive vår e-postadresse, kun at det fylles et skjema
fra kunden til oss».

  1. Hvem som helst sender — uten innlogging — og plattformeieren leser
     meldingen, merker den behandlet og sletter den.
  2. Uten plattformfullmakt: 403 på lesing og på begge skrivingene.
  3. Formen holdes: tomme felt og for lange felt er 400 med feltets navn.
  4. Feltet ingen ser (`nettside`) gir «takk» og ingenting lagret.
  5. Fjerde melding i timen fra samme avsender er 429.

RYDDER ETTER SEG: tabellen er plattformens egen og delt av hele basen.

MUTASJONER SOM DREPER DENNE: fjern `plattform_krev_eier` fra lesedøra (2),
dropp lengdekontrollen i ruten og CHECK-ene (3), lagre selv om `nettside`
er fylt ut (4), fjern tellingen i `plattform_kontakt_send` (5).
"""
import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_plattform_http import (_browsersesjon, _bruker,  # noqa: F401
                                  _rydd_plattformeiere, pg)


@pytest.fixture
def ren_kontakt():
    from db.pg import koble

    def tom():
        m = koble(MIGRATOR_DSN)
        try:
            m.execute("DELETE FROM plattform_kontaktmelding")
            m.commit()
        finally:
            m.close()
    tom()
    yield
    tom()


def _okt(navn, eier):
    from api import sesjon as sesjonmodul
    bid = _bruker(navn, plattformeier=eier)
    cookie, csrf = _browsersesjon(bid)
    return {sesjonmodul.C_SESJON: cookie}, {"x-disponit-csrf": csrf}


def _send(klient, ip="203.0.113.7", **felt):
    kropp = {"navn": "Kari Nordmann", "svar_til": "kari@kunde.example",
             "firma": "Akme Rør AS", "melding": "Passer dette for oss?"}
    kropp.update(felt)
    return klient.post("/v1/kontakt", json=kropp,
                       headers={"x-forwarded-for": ip})


@pg
def test_alle_kan_skrive_og_eieren_leser(klient, ren_kontakt):
    r = _send(klient)
    assert r.status_code == 200, r.text
    assert r.json()["mottatt"] is True

    c, h = _okt("kontakt-eier", True)
    d = klient.get("/v1/plattform/kontakt", cookies=c).json()
    assert len(d["meldinger"]) == 1, d
    m = d["meldinger"][0]
    assert (m["navn"], m["svar_til"], m["firma"], m["melding"]) == (
        "Kari Nordmann", "kari@kunde.example", "Akme Rør AS",
        "Passer dette for oss?")
    assert m["behandlet"] is None
    # Avsenderens adresse er ikke en del av det som lagres eller vises.
    assert "203.0.113.7" not in str(d)

    r = klient.post("/v1/plattform/kontakt/behandlet", cookies=c, headers=h,
                    json={"melding_id": m["melding_id"], "behandlet": True})
    assert r.status_code == 200, r.text
    assert r.json()["meldinger"][0]["behandlet"] is not None
    r = klient.post("/v1/plattform/kontakt/slett", cookies=c, headers=h,
                    json={"melding_id": m["melding_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["meldinger"] == []
    # En melding som ikke finnes: 404, ikke et stille ja.
    assert klient.post("/v1/plattform/kontakt/slett", cookies=c, headers=h,
                       json={"melding_id": m["melding_id"]}
                       ).status_code == 404


@pg
def test_uten_plattformfullmakt_er_det_403(klient, ren_kontakt):
    assert _send(klient).status_code == 200
    c, h = _okt("kontakt-eier-2", True)
    mid = klient.get("/v1/plattform/kontakt", cookies=c).json()[
        "meldinger"][0]["melding_id"]
    c2, h2 = _okt("kontakt-uten", False)
    assert klient.get("/v1/plattform/kontakt",
                      cookies=c2).status_code == 403
    assert klient.post("/v1/plattform/kontakt/behandlet", cookies=c2,
                       headers=h2, json={"melding_id": mid,
                                         "behandlet": True}
                       ).status_code == 403
    assert klient.post("/v1/plattform/kontakt/slett", cookies=c2, headers=h2,
                       json={"melding_id": mid}).status_code == 403
    # Uten innlogging i det hele tatt: lesingen er stengt.
    assert klient.get("/v1/plattform/kontakt").status_code in (401, 403)
    assert len(klient.get("/v1/plattform/kontakt", cookies=c).json()[
        "meldinger"]) == 1


@pg
def test_formen_holdes_og_roboten_faar_ingenting_lagret(klient, ren_kontakt):
    for felt, verdi in (("navn", ""), ("navn", "x" * 121),
                        ("svar_til", "   "), ("svar_til", "x" * 201),
                        ("firma", "x" * 161), ("melding", ""),
                        ("melding", "x" * 4001), ("melding", 7)):
        r = _send(klient, **{felt: verdi})
        assert r.status_code == 400, (felt, r.text)
        assert r.json().get("detalj") == felt, r.text
    # Firma er valgfritt.
    assert _send(klient, firma=None).status_code == 200
    # Feltet ingen ser: «takk», og ingenting lagret.
    r = _send(klient, ip="203.0.113.99", nettside="https://spam.example")
    assert r.status_code == 200 and r.json()["mottatt"] is True
    c, _h = _okt("kontakt-eier-3", True)
    meldinger = klient.get("/v1/plattform/kontakt", cookies=c).json()[
        "meldinger"]
    assert len(meldinger) == 1 and meldinger[0]["firma"] is None


@pg
def test_fjerde_melding_i_timen_fra_samme_avsender_nektes(klient,
                                                           ren_kontakt):
    for _ in range(3):
        assert _send(klient, ip="198.51.100.4").status_code == 200
    r = _send(klient, ip="198.51.100.4")
    assert r.status_code == 429, r.text
    assert r.json()["feil"] == "kontakt_for_mange"
    # En annen avsender slipper fortsatt til.
    assert _send(klient, ip="198.51.100.5").status_code == 200
