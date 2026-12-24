"""Porten for 283: ny ansatt — sjekklista når noen begynner.

  1. Sjekklista regnes av reglene: forsikring og opplæring første dag,
     arbeidsavtale innen sju dager, a-meldingen den 5. i måneden etter, og
     prøvetiden avklart to uker før den går ut.
  2. Hvert steg står i Frister (M-21) og følger lista: kvittert ut når
     steget er gjort, bortfalt når lista arkiveres.
  3. Bare administratoren ser lista; en ansatt gjør det ikke, og et annet
     firma verken ser eller rører den.
  4. Samme trykk to ganger er én ansatt og ett sett frister.

MUTASJONER SOM DREPER DENNE: regn sju dager som en uke fra mandag, bruk
«fredag uken etter» for a-meldingen, la en ansatt lese lista, la fristene
stå åpne etter arkivering, legg fristene inn to ganger.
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
D = datetime.date


def test_sjekklista_regnes_av_reglene():
    from api.ansatte import _pluss_mnd, sjekkliste

    def liste(start, mnd=6):
        return [(s["kode"], s["frist"]) for s in sjekkliste(start, mnd)]

    # En vanlig start midt i måneden.
    assert liste(D(2027, 3, 15)) == [
        ("forsikring", D(2027, 3, 15)), ("opplaering", D(2027, 3, 15)),
        ("arbeidsavtale", D(2027, 3, 22)),          # sju dager
        ("a_melding", D(2027, 4, 5)),               # 5. i måneden etter
        ("provetid", D(2027, 9, 1))]                # 15/9 minus fjorten dager
    # Start i desember: a-meldingen er i januar året etter.
    assert dict(liste(D(2026, 12, 28)))["a_melding"] == D(2027, 1, 5)
    # Start den 31.: seks måneder senere finnes ikke alltid den 31.
    assert _pluss_mnd(D(2027, 8, 31), 6) == D(2028, 2, 29)
    assert _pluss_mnd(D(2026, 8, 31), 6) == D(2027, 2, 28)
    assert dict(liste(D(2027, 1, 31), 3))["provetid"] == D(2027, 4, 16)
    # Uten prøvetid: fire steg, ikke fem.
    assert [k for k, _ in liste(D(2027, 3, 15), 0)] == [
        "forsikring", "opplaering", "arbeidsavtale", "a_melding"]


def _frister(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "ansattetest")
        return m.execute(
            "SELECT tittel, status, (frist_ts AT TIME ZONE 'Europe/Oslo')"
            "::date::text FROM plikt WHERE tenant=%s"
            " ORDER BY frist_ts, tittel", (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
@dekker("ansatte_arkivert")
def test_sjekklista_hele_veien_med_fristene_i_frister(klient, app):
    from api.ansatte import sjekkliste
    tenant, c, h = _kunde()
    start = _idag() + datetime.timedelta(days=3)

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    def ansatt(aid):
        return next(a for a in klient.get(
            "/v1/ansatte", cookies=c).json()["ansatte"]
            if a["ansatt_id"] == aid)

    r0 = klient.get("/v1/ansatte", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["ansatte"] == []
    assert r0.json()["sammendrag"] == {"aktive": 0, "gjenstaar": 0,
                                       "over_fristen": 0}

    # FORMEN.
    god = {"navn": "Ola Lærling", "stilling": "Lærling",
           "startdato": start.isoformat(), "provetid_mnd": 6}
    for feil in ({**god, "navn": " "}, {**god, "startdato": "snart"},
                 {**god, "startdato": "2010-01-01"},
                 {**god, "provetid_mnd": 7}, {**god, "provetid_mnd": "seks"},
                 {**god, "stilling": "x" * 201}):
        assert post("/v1/ansatte", feil).status_code == 400, feil

    # NY ANSATT. Samme trykk to ganger er én.
    nokkel = secrets.token_hex(16)
    r = post("/v1/ansatte", god, idem=nokkel)
    assert r.status_code == 200, r.text
    aid = r.json()["ansatt_id"]
    assert (r.json()["ny"], r.json()["paaminnelse"]) == (True, True)
    r2 = post("/v1/ansatte", god, idem=nokkel)
    assert (r2.status_code, r2.json()["ansatt_id"], r2.json()["ny"]) == (
        200, aid, False), r2.text
    a = ansatt(aid)
    ventet = sjekkliste(start, 6)
    assert [(s["kode"], s["frist"], s["ferdig_dato"], s["dogn_til_frist"])
            for s in a["steg"]] == [
        (s["kode"], s["frist"].isoformat(), None,
         (s["frist"] - _idag()).days) for s in ventet]
    assert (a["navn"], a["stilling"], a["aktiv"], a["gjenstaar"]) == (
        "Ola Lærling", "Lærling", True, 5)
    assert a["provetid_slutt"] == (
        ventet[-1]["frist"] + datetime.timedelta(days=14)).isoformat()
    assert klient.get("/v1/ansatte", cookies=c).json()["sammendrag"] == {
        "aktive": 1, "gjenstaar": 5, "over_fristen": 0}
    # FRISTENE STÅR I FRISTER — fem, én per steg.
    f = _frister(tenant)
    assert sorted(x[0] for x in f) == sorted([
        "Yrkesskadeforsikring – Ola Lærling",
        "Opplæring i sikkerhet og rutiner – Ola Lærling",
        "Skriftlig arbeidsavtale – Ola Lærling",
        "Med i a-meldingen – Ola Lærling",
        "Avklar prøvetiden – Ola Lærling"]), f
    assert {x[1] for x in f} == {"apen"}
    assert dict((x[0], x[2]) for x in f)[
        "Skriftlig arbeidsavtale – Ola Lærling"] == (
        start + datetime.timedelta(days=7)).isoformat()

    # EN ANSATT ser ikke lista.
    _bid, ac, ah = _ansatt(tenant)
    assert klient.get("/v1/ansatte", cookies=ac).status_code == 403
    assert post("/v1/ansatte", god, ac, ah).status_code == 403
    # ET ANNET FIRMA ser den ikke og kan ikke røre den.
    nabo, c2, h2 = _kunde()
    assert klient.get("/v1/ansatte", cookies=c2).json()["ansatte"] == []
    assert post(f"/v1/ansatte/{aid}/steg",
                {"kode": "arbeidsavtale", "ferdig": True},
                c2, h2).status_code == 404
    assert post(f"/v1/ansatte/{aid}/arkiver", {}, c2, h2).status_code == 404
    assert ansatt(aid)["gjenstaar"] == 5 and _frister(nabo) == []

    # ET STEG ER GJORT: fristen kvitteres ut.
    for galt in ({"kode": "kaffe", "ferdig": True},
                 {"kode": "arbeidsavtale", "ferdig": "ja"}):
        assert post(f"/v1/ansatte/{aid}/steg", galt).status_code == 400
    r = post(f"/v1/ansatte/{aid}/steg",
             {"kode": "arbeidsavtale", "ferdig": True})
    assert r.status_code == 200, r.text
    s = next(x for x in ansatt(aid)["steg"] if x["kode"] == "arbeidsavtale")
    assert (s["ferdig_dato"], s["dogn_til_frist"]) == (
        _idag().isoformat(), None)
    assert r.json()["sammendrag"]["gjenstaar"] == 4
    status = dict((x[0], x[1]) for x in _frister(tenant))
    assert status["Skriftlig arbeidsavtale – Ola Lærling"] == "lukket"
    assert sum(1 for v in status.values() if v == "apen") == 4
    # ANGRE: steget står åpent på lista igjen.
    r = post(f"/v1/ansatte/{aid}/steg",
             {"kode": "arbeidsavtale", "ferdig": False})
    assert r.status_code == 200 and r.json()["sammendrag"]["gjenstaar"] == 5

    # ARKIVER: fristene som sto igjen, faller bort.
    r = post(f"/v1/ansatte/{aid}/arkiver", {})
    assert r.status_code == 200, r.text
    assert ansatt(aid)["aktiv"] is False
    assert r.json()["sammendrag"] == {"aktive": 0, "gjenstaar": 0,
                                      "over_fristen": 0}
    assert sorted(x[1] for x in _frister(tenant)) == [
        "bortfalt"] * 4 + ["lukket"]
    # En arkivert liste tar ikke imot mer.
    r = post(f"/v1/ansatte/{aid}/steg", {"kode": "forsikring",
                                         "ferdig": True})
    assert (r.status_code, r.json()["feil"]) == (409, "ansatte_arkivert")
    assert post(f"/v1/ansatte/{aid}/arkiver", {}).status_code == 404

    # EN SOM ALT HAR BEGYNT: det som er over fristen, telles for seg.
    r = post("/v1/ansatte", {"navn": "Kari Svenn",
                             "startdato": (_idag() - datetime.timedelta(
                                 days=20)).isoformat(), "provetid_mnd": 0})
    assert r.status_code == 200, r.text
    assert len(ansatt(r.json()["ansatt_id"])["steg"]) == 4
    assert r.json()["sammendrag"]["over_fristen"] >= 3


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    from api import ansatte, tjenester
    assert "ansatte" in tjenester.KATALOG
    assert tjenester.PREFIKS["ansatte"] == {"ansatte"}
    assert set(ansatte.FRISTTITTEL) == set(ansatte.KODER)
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.ansatte", "ui.start.ansatte",
                  "ui.start.steg_gjenstaar", "ui.start.alt_gjort"):
            assert n in tekster, (sprak, n)
        for k in ansatte.KODER:
            assert f"ui.ansatte.steg.{k}" in tekster, (sprak, k)
            assert f"ui.ansatte.hvorfor.{k}" in tekster, (sprak, k)
    # Regelen som IKKE gjelder lenger, står ikke i teksten.
    nb = (ROT / "locales/nb.json").read_text(encoding="utf-8")
    assert "fredag uken etter" not in nb.lower()


def test_sluttlista_regnes_av_reglene():
    from api.ansatte import sluttliste
    assert [(s["kode"], s["frist"]) for s in sluttliste(D(2027, 3, 15))] == [
        ("sluttoppgjor", D(2027, 3, 15)), ("sluttattest", D(2027, 3, 15)),
        ("utstyr", D(2027, 3, 15)),
        ("a_melding_slutt", D(2027, 4, 5)),          # 5. i måneden etter
        ("epost", D(2027, 4, 14))]                   # tretti dager
    assert dict((s["kode"], s["frist"]) for s in sluttliste(
        D(2026, 12, 31)))["a_melding_slutt"] == D(2027, 1, 5)


@pg
def test_en_som_slutter_faar_sluttlista_og_fristene(klient, app):
    """284: samme side, en annen liste. `startdato` er siste arbeidsdag."""
    from api.ansatte import sluttliste
    tenant, c, h = _kunde()
    slutt = _idag() + datetime.timedelta(days=10)

    def post(sti, kropp):
        return klient.post(sti, cookies=c, headers=_idem(h), json=kropp)

    assert post("/v1/ansatte", {"navn": "Per Slutter", "type": "permisjon",
                                "startdato": slutt.isoformat()}
                ).status_code == 400
    r = post("/v1/ansatte", {"navn": "Per Slutter", "type": "slutt",
                             "stilling": "Rørlegger",
                             "startdato": slutt.isoformat()})
    assert r.status_code == 200 and r.json()["paaminnelse"] is True, r.text
    a = r.json()["ansatte"][0]
    assert (a["type"], a["startdato"], a["provetid_slutt"],
            a["gjenstaar"]) == ("slutt", slutt.isoformat(), None, 5)
    assert [(s["kode"], s["frist"]) for s in a["steg"]] == [
        (s["kode"], s["frist"].isoformat()) for s in sluttliste(slutt)]
    f = _frister(tenant)
    assert sorted(x[0] for x in f) == sorted([
        "Lønn og feriepenger utbetalt – Per Slutter",
        "Sluttattest – Per Slutter",
        "Nøkler, utstyr og tilganger – Per Slutter",
        "Sluttdato i a-meldingen – Per Slutter",
        "E-postkontoen avsluttet – Per Slutter"]), f
    # En som begynner i samme firma, er fortsatt en startliste.
    r = post("/v1/ansatte", {"navn": "Ola Lærling",
                             "startdato": _idag().isoformat()})
    typer = {x["navn"]: x["type"] for x in r.json()["ansatte"]}
    assert typer == {"Per Slutter": "slutt", "Ola Lærling": "start"}
    # Et steg på sluttlista kvitterer ut fristen sin; arkivering tar resten.
    aid = a["ansatt_id"]
    assert post(f"/v1/ansatte/{aid}/steg",
                {"kode": "sluttattest", "ferdig": True}).status_code == 200
    assert post(f"/v1/ansatte/{aid}/arkiver", {}).status_code == 200
    mine = [x for x in _frister(tenant) if x[0].endswith("Per Slutter")]
    assert sorted(x[1] for x in mine) == ["bortfalt"] * 4 + ["lukket"]
