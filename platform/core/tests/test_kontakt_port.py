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
                        # Bare en e-postadresse (eier 30/12: «s» ble godtatt).
                        ("svar_til", "s"), ("svar_til", "97 12 34 56"),
                        ("svar_til", "kari@kunde"), ("svar_til", "@kunde.no"),
                        ("svar_til", "kari nordmann@kunde.no"),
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


# ---------------------------------------------------------------------------
# 290: plattformeieren varsles om en ny henvendelse — én gang per melding.
#
# MUTASJONER SOM DREPER DENNE: varsle om behandlede meldinger, varsle på
# nytt ved hver sveip, varsle en som ikke er plattformeier.
# ---------------------------------------------------------------------------

def _kontaktvarsler():
    from db.pg import koble, sett_kontekst

    from .test_plattform_http import TEN
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, TEN, "sys", "kontakttest")
        return m.execute(
            "SELECT b.sub, v.parametre, v.epost_status FROM varsel v"
            " JOIN brukeridentitet b ON b.bruker_id = v.bruker_id"
            " WHERE v.tekstnokkel = 'varsel.kontakt' ORDER BY v.id"
        ).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
def test_plattformeieren_varsles_om_en_ny_henvendelse(klient, ren_kontakt):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    c, h = _okt("kontakt-varsel-eier", True)
    _okt("kontakt-varsel-uten", False)

    def mine():
        return [v for v in _kontaktvarsler()
                if v[0].endswith("kontakt-varsel-eier")]

    def andres():
        return [v for v in _kontaktvarsler()
                if v[0].endswith("kontakt-varsel-uten")]
    foer = len(mine())
    rp, _rolle = _reaperkobling()
    try:
        # Ingen meldinger: ingenting å varsle om.
        res = evidensreaper.kjor(rp)
        assert not res.kontaktvarsel_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert len(mine()) == foer
        assert _send(klient, navn="Ola Hansen", firma=None).status_code == 200
        res = evidensreaper.kjor(rp)
        assert res.kontaktvarsel >= 1 and not res.kontaktvarsel_feilet
        nye = mine()
        assert len(nye) == foer + 1
        assert nye[-1][1]["navn"] == "Ola Hansen"
        assert nye[-1][2] == "koet"
        # Meldingens tekst står IKKE i varselet.
        assert "Passer dette for oss?" not in str(nye[-1][1])
        # Neste sveip: samme melding varsles ikke på nytt.
        evidensreaper.kjor(rp)
        assert len(mine()) == foer + 1, "én gang per melding"
        # En behandlet melding varsles ikke, heller ikke en ny eier senere.
        mid = klient.get("/v1/plattform/kontakt", cookies=c).json()[
            "meldinger"][0]["melding_id"]
        assert klient.post("/v1/plattform/kontakt/behandlet", cookies=c,
                           headers=h, json={"melding_id": mid,
                                            "behandlet": True}
                           ).status_code == 200
        assert _send(klient, ip="203.0.113.50",
                     navn="Per Berg").status_code == 200
        evidensreaper.kjor(rp)
        assert len(mine()) == foer + 2
        assert andres() == [], "en som ikke er plattformeier ble varslet"
    finally:
        rp.close()


# ---------------------------------------------------------------------------
# 291: henvendelsene slettes av seg selv — behandlede etter 90 døgn,
# ubehandlede etter ett år.
#
# MUTASJONER SOM DREPER DENNE: slett ubehandlede etter 90 døgn, slett
# ingenting, la runtime-rollen slippe til når timerrollen finnes.
# ---------------------------------------------------------------------------

@pg
def test_gamle_henvendelser_slettes_av_sveipen(klient, ren_kontakt):
    import datetime

    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    c, h = _okt("kontakt-rydd-eier", True)
    assert _send(klient, navn="Behandlet Berg").status_code == 200
    assert _send(klient, ip="203.0.113.60",
                 navn="Ubehandlet Dahl").status_code == 200
    alle = klient.get("/v1/plattform/kontakt", cookies=c).json()["meldinger"]
    behandlet = next(m for m in alle if m["navn"] == "Behandlet Berg")
    assert klient.post("/v1/plattform/kontakt/behandlet", cookies=c,
                       headers=h, json={"melding_id": behandlet["melding_id"],
                                        "behandlet": True}).status_code == 200

    def navn():
        return sorted(m["navn"] for m in klient.get(
            "/v1/plattform/kontakt", cookies=c).json()["meldinger"])
    naa = datetime.datetime.now(datetime.timezone.utc)
    rp, _rolle = _reaperkobling()
    try:
        # Sveipen i dag: ingenting er gammelt nok.
        res = evidensreaper.kjor(rp)
        assert not res.kontaktrydd_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert navn() == ["Behandlet Berg", "Ubehandlet Dahl"]

        def rydd(dager):
            n = rp.execute("SELECT plattform_kontakt_rydd(%s)",
                           (naa + datetime.timedelta(days=dager),)
                           ).fetchone()[0]
            rp.commit()
            return n
        # 89 døgn: den behandlede står ennå.
        assert rydd(89) == 0
        # 91 døgn: den behandlede er borte, den ubehandlede står.
        assert rydd(91) == 1
        assert navn() == ["Ubehandlet Dahl"]
        # Ett år: også den ubehandlede er borte.
        assert rydd(366) == 1
        assert navn() == []
    finally:
        rp.close()
