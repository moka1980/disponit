"""Porten for 236: prøveperioden og bransjemalene, i plattformadmin.

Eiers ordre 27/11: «alt må betjenes via dashboard både for kunden og admin
panel, ikke gjennom koden».

  1. Startverdiene er de som sto i koden (30 døgn, alle tre malene), og de
     står offentlig på `/v1/registrering/valg`.
  2. Plattformeieren endrer dem gjennom en ekte økt — og registreringen
     følger: en bransje som er tatt ut, nektes; prøvefristen er eierens tall.
  3. Uten plattformfullmakt: 403.
  4. Formen holdes i ruten og i basen (1-365, minst én kjent bransje).

RYDDER ETTER SEG: raden er plattformens EGEN og delt av hele basen — en
innsnevret bransjeliste ville felt hver registreringstest etter denne fila.

MUTASJONER SOM DREPER DENNE: la registreringen bruke `BRANSJEMALER` alene
(2), behold `PROVE_DOGN = 30` (2), fjern `plattform_krev_eier` fra
skrivedøra (3), dropp CHECK-ene (4).
"""
import datetime
import secrets

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_plattform_http import (_browsersesjon, _bruker,  # noqa: F401
                                  _rydd_plattformeiere, pg)
from .test_selvregistrering_port import _bruker as _ny_identitet
from .test_selvregistrering_port import _registrantokt

ALLE = ["tjenestebedrift", "handverk-bygg", "netthandel"]


@pytest.fixture
def ren_innstilling():
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        rad = m.execute("SELECT prove_dogn, bransjer, endret, endret_av,"
                        " registrering_aapen"
                        " FROM plattform_innstilling WHERE id = 1").fetchone()
        m.rollback()
        yield
        m.execute("DELETE FROM plattform_innstilling")
        if rad is not None:
            m.execute("INSERT INTO plattform_innstilling (id, prove_dogn,"
                      " bransjer, endret, endret_av, registrering_aapen)"
                      " VALUES (1,%s,%s,%s,%s,%s)", rad)
        m.commit()
    finally:
        m.close()


@pytest.fixture
def migrator():
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    yield m
    m.close()


def _okt(navn, eier):
    from api import sesjon as sesjonmodul
    bid = _bruker(navn, plattformeier=eier)
    cookie, csrf = _browsersesjon(bid)
    return {sesjonmodul.C_SESJON: cookie}, {"x-disponit-csrf": csrf}


def _registrer(klient, migrator, bransje):
    from api import sesjon as sesjonmodul
    bid = _ny_identitet(migrator)
    cookie, csrf = _registrantokt(migrator, bid)
    return klient.post(
        "/v1/firma/registrer",
        json={"navn": f"Innst {secrets.token_hex(3)} AS",
              "bransje": bransje, "fullmakter": []},
        cookies={sesjonmodul.C_SESJON: cookie, sesjonmodul.C_CSRF: csrf},
        headers={"X-Disponit-CSRF": csrf,
                 "Idempotency-Key": secrets.token_hex(16)})


@pg
def test_eieren_endrer_og_registreringen_folger(klient, migrator,
                                                 ren_innstilling):
    # 1. Startverdiene, offentlig.
    d = klient.get("/v1/registrering/valg").json()
    assert d["prove_dogn"] == 30 and d["bransjer"] == ALLE

    # 2. Eieren snevrer inn og korter ned.
    c, h = _okt("innst-eier", True)
    r = klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                    json={"prove_dogn": 14,
                          "bransjer": ["netthandel", "tjenestebedrift"]})
    assert r.status_code == 200, r.text
    # I malenes rekkefølge, ikke i rekkefølgen de ble sendt.
    assert r.json()["innstillinger"]["bransjer"] == ["tjenestebedrift",
                                                     "netthandel"]
    lest = klient.get("/v1/plattform/innstillinger", cookies=c).json()
    assert lest["innstillinger"]["prove_dogn"] == 14
    assert lest["alle_bransjer"] == ALLE
    d = klient.get("/v1/registrering/valg").json()
    assert (d["prove_dogn"], d["bransjer"]) == (14, ["tjenestebedrift",
                                                     "netthandel"])

    # Registreringen: bransjen som er tatt ut, nektes …
    r = _registrer(klient, migrator, "handverk-bygg")
    assert r.status_code == 400, r.text
    assert r.json().get("detalj") == "bransje"
    # … og prøvefristen er eierens tall.
    r = _registrer(klient, migrator, "netthandel")
    assert r.status_code in (200, 201), r.text
    frist = datetime.date.fromisoformat(r.json()["prove_utloper"][:10])
    dager = (frist - datetime.date.today()).days
    assert 13 <= dager <= 15, dager


@pg
def test_uten_plattformfullmakt_er_det_403(klient, ren_innstilling):
    c, h = _okt("innst-uten", False)
    r = klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                    json={"prove_dogn": 1, "bransjer": ["netthandel"]})
    assert r.status_code == 403, r.text
    assert r.json()["feil"] == "ikke_plattformeier"
    assert klient.get("/v1/registrering/valg").json()["prove_dogn"] == 30


@pg
def test_formen_holdes_i_ruten_og_i_basen(klient, ren_innstilling):
    import psycopg

    from db.pg import koble
    c, h = _okt("innst-form", True)
    for kropp in ({"prove_dogn": 0, "bransjer": ALLE},
                  {"prove_dogn": 366, "bransjer": ALLE},
                  {"prove_dogn": True, "bransjer": ALLE},
                  {"prove_dogn": "30", "bransjer": ALLE},
                  {"prove_dogn": 30, "bransjer": []},
                  {"prove_dogn": 30, "bransjer": ["fiske"]}):
        r = klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                        json=kropp)
        assert r.status_code == 400, (kropp, r.text)
    # Basen selv — forbi ruten.
    m = koble(MIGRATOR_DSN)
    try:
        for sql in ("UPDATE plattform_innstilling SET prove_dogn = 0",
                    "UPDATE plattform_innstilling SET bransjer = '{}'",
                    "UPDATE plattform_innstilling SET bransjer = '{fiske}'",
                    "INSERT INTO plattform_innstilling (id, bransjer,"
                    " endret_av) VALUES (2, '{netthandel}', 't')"):
            with pytest.raises(psycopg.errors.CheckViolation):
                m.execute(sql)
            m.rollback()
    finally:
        m.close()


# ---------------------------------------------------------------------------
# 246: registreringen åpnes og stenges i plattformadmin
#
# MUTASJONER SOM DREPER DENNE: la migrasjonen åpne som standard, dropp
# `plattform_krev_eier` fra bryterdøra, la et kall uten feltet stenge.
# ---------------------------------------------------------------------------

@pg
def test_registreringen_er_stengt_til_eieren_aapner(klient, ren_innstilling):
    # Testbasen holder registreringen åpen (conftest); her måles bryteren
    # fra stengt, som er migrasjonens standard.
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        m.execute("UPDATE plattform_innstilling SET registrering_aapen = false")
        m.commit()
    finally:
        m.close()
    assert klient.get("/v1/registrering/valg").json()[
        "registrering_aapen"] is False
    c, h = _okt("innst-aapner", True)
    kropp = {"prove_dogn": 30, "bransjer": ALLE}
    r = klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                    json={**kropp, "registrering_aapen": True})
    assert r.status_code == 200, r.text
    assert r.json()["innstillinger"]["registrering_aapen"] is True
    assert klient.get("/v1/registrering/valg").json()[
        "registrering_aapen"] is True
    # Et kall UTEN feltet (en eldre klient) rører ikke bryteren.
    assert klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                       json=kropp).status_code == 200
    assert klient.get("/v1/registrering/valg").json()[
        "registrering_aapen"] is True
    assert klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                       json={**kropp, "registrering_aapen": "ja"}
                       ).status_code == 400
    # Uten plattformfullmakt: 403, og bryteren står.
    c2, h2 = _okt("innst-uten-aapner", False)
    assert klient.post("/v1/plattform/innstillinger", cookies=c2, headers=h2,
                       json={**kropp, "registrering_aapen": False}
                       ).status_code == 403
    assert klient.get("/v1/registrering/valg").json()[
        "registrering_aapen"] is True
    assert klient.post("/v1/plattform/innstillinger", cookies=c, headers=h,
                       json={**kropp, "registrering_aapen": False}
                       ).status_code == 200
    assert klient.get("/v1/registrering/valg").json()[
        "registrering_aapen"] is False


# ---------------------------------------------------------------------------
# Testvarselet: plattformeieren sender ett varsel til seg selv
#
# MUTASJONER SOM DREPER DENNE: la hvem som helst sende, send til en annen
# enn kalleren, slå to trykk sammen til ett.
# ---------------------------------------------------------------------------

@pg
def test_plattformeieren_sender_et_testvarsel_til_seg_selv(klient, migrator):
    from db.pg import sett_kontekst
    c, h = _okt("innst-test-eier", True)
    for _ in range(2):
        r = klient.post("/v1/plattform/testvarsel", cookies=c, headers=h,
                        json={})
        assert r.status_code == 200, r.text
        assert r.json()["epost"] is True
        import time
        time.sleep(1.1)
    from .test_plattform_http import TEN
    sett_kontekst(migrator, TEN, "sys", "testvarsel")
    rader = migrator.execute(
        "SELECT b.sub, v.epost_status, v.parametre FROM varsel v"
        " JOIN brukeridentitet b ON b.bruker_id = v.bruker_id"
        " WHERE v.tenant = %s AND v.tekstnokkel = 'varsel.test'"
        "   AND b.sub LIKE %s", (TEN, "%innst-test-eier")).fetchall()
    migrator.rollback()
    assert len(rader) == 2, "to trykk er to tester"
    assert all(s == "koet" and "tid" in p for _sub, s, p in rader)
    c2, h2 = _okt("innst-test-uten", False)
    assert klient.post("/v1/plattform/testvarsel", cookies=c2, headers=h2,
                       json={}).status_code == 403
