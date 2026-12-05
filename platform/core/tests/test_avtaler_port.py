"""Avtaler (272) — kundens side oppå lisensregisteret (M-22).

Registerets egne dommer (eier, frosset identitet, idempotens, sveipens
ankre) er prøvd i `test_m22_lisens.py`. Denne porten prøver det som er
NYTT: at en vanlig kunde — med tjenesten «avtaler», uten modulen «lisens» —
kommer gjennom `/v1/lisens`, at siden sitt minste skjema er nok for
registeret, og at varselet om siste dag for oppsigelse faktisk køes til
den som la avtalen inn.

MUTASJONER SOM DREPER DISSE: ta `avtaler` ut av `PREFIKS["lisens"]`, ta
raden ut av katalogen, gjør tjenesten ikke-standard, la sveipen varsle
etter fornyelsesdatoen i stedet for siste oppsigelsesdag.
"""
from __future__ import annotations

import datetime
import json
import pathlib

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_kundetilbud_port import _idem
from .test_lovfrister_port import _kunde as _ny_kunde
from .test_m37 import _sett_kontekst

ROT = pathlib.Path(__file__).resolve().parents[3]
pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")


def _kunde(klient):
    """(tenant, kaker, hode, bruker_id) for en admin i et nytt firma."""
    tenant, c, h = _ny_kunde()
    return tenant, c, h, klient.get("/v1/sesjon",
                                    cookies=c).json()["bruker_id"]


@pg
def test_tjenesten_staar_i_katalogen_og_aapner_registeret(klient, app):
    from api import tjenester
    assert tjenester.PREFIKS["lisens"] == frozenset({"lisens", "avtaler"})
    assert "avtaler" in tjenester.KATALOG
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        rad = m.execute("SELECT klar, standard FROM plattform_tjeneste"
                        " WHERE nokkel='avtaler'").fetchone()
        gammel = m.execute("SELECT klar, standard FROM plattform_tjeneste"
                           " WHERE nokkel='lisens'").fetchone()
    finally:
        m.close()
    assert rad == (True, True)
    # Modulflaten er ikke åpnet: kunden får SIDEN, ikke modulen.
    assert gammel == (False, False)

    tenant, c, h, _bid = _kunde(klient)
    sesjon = klient.get("/v1/sesjon", cookies=c).json()
    assert "avtaler" in sesjon["tjenester"]
    assert "lisens" not in sesjon["tjenester"]
    # …og registeret svarer henne likevel.
    r = klient.get("/v1/lisens", cookies=c)
    assert r.status_code == 200 and r.json()["lisenser"] == []


@pg
def test_avtalen_hele_veien_til_varselet(klient, app):
    tenant, c, h, bid = _kunde(klient)
    i_dag = datetime.date.today()
    fornyes = i_dag + datetime.timedelta(days=120)

    def post(sti, kropp):
        return klient.post(sti, cookies=c, headers=_idem(h), json=kropp)

    def forste():
        return klient.get("/v1/lisens", cookies=c).json()["lisenser"][0]

    # SIDENS MINSTE SKJEMA: hva, hvem, dato, frist — og henne selv som
    # mottaker. Kilden er sidens standardtekst.
    r = post("/v1/lisens", {
        "produkt": "Leie av lokale", "leverandor": "Storgata Eiendom AS",
        "eier_bruker_id": bid, "fornyelsesdato": fornyes.isoformat(),
        "fornyelsestype": "automatisk", "oppsigelsesfrist_dogn": 90,
        "kilde": "Lagt inn i Disponit",
        "kostnad_aar": "216000.00", "valuta": "NOK"})
    assert r.status_code == 200, r.text
    lid = r.json()["lisens_id"]
    en = forste()
    assert (en["produkt"], en["status"], en["kostnad_aar"]) == (
        "Leie av lokale", "aktiv", "216000.00")
    # SISTE DAG FOR OPPSIGELSE er 90 dager før fornyelsen — om 30 dager.
    assert en["beslutningsdato"] == (
        fornyes - datetime.timedelta(days=90)).isoformat()
    assert en["dogn_til_beslutning"] == 30

    # SVEIPEN: 60- og 30-dagersvarselet er forfalt, 7-dagers er det ikke.
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        _sett_kontekst(m, tenant)
        m.execute("SET LOCAL ROLE disponit_lisens_eier")
        n = m.execute("SELECT m22_koe_for_tenant(%s, 100)",
                      (tenant,)).fetchone()[0]
        m.execute("RESET ROLE")
        m.commit()
        _sett_kontekst(m, tenant)
        varsler = m.execute(
            "SELECT bruker_id, art, tekstnokkel, parametre->>'dogn_for',"
            "       parametre->>'beslutningsdato' FROM varsel"
            " WHERE tenant=%s AND ressurs_id=%s ORDER BY 4",
            (tenant, lid)).fetchall()
        m.commit()
    finally:
        m.close()
    assert n == 2
    assert [(v[0], v[1], v[2], v[3]) for v in varsler] == [
        (bid, "lisensutlop", "varsel.lisensutlop", "30"),
        (bid, "lisensutlop", "varsel.lisensutlop", "60")]
    assert varsler[0][4] == en["beslutningsdato"]
    # Hun ser dem under Varsler.
    mine = klient.get("/v1/varsel", cookies=c).json()["varsler"]
    assert sum(1 for v in mine if v["art"] == "lisensutlop") == 2

    # «FORNYET»: ny dato, og fristen flytter seg med den.
    neste = fornyes + datetime.timedelta(days=365)
    r = post(f"/v1/lisens/{lid}/fornyelse",
             {"fornyelsesdato": neste.isoformat()})
    assert r.status_code == 200, r.text
    en = forste()
    assert en["fornyelsesdato"] == neste.isoformat()
    assert en["dogn_til_beslutning"] == 395
    # Bakover går ikke.
    assert post(f"/v1/lisens/{lid}/fornyelse",
                {"fornyelsesdato": i_dag.isoformat()}).status_code == 409

    # «AVSLUTT»: avtalen blir stående, som avsluttet, med grunnen.
    r = post(f"/v1/lisens/{lid}/avslutt",
             {"begrunnelse": "Vi har sagt den opp"})
    assert r.status_code == 200, r.text
    en = forste()
    assert (en["status"], en["avslutt_begrunnelse"]) == (
        "avsluttet", "Vi har sagt den opp")
    assert post(f"/v1/lisens/{lid}/avslutt",
                {"begrunnelse": "en gang til"}).status_code == 409


@pg
def test_firmaene_ser_ikke_hverandres_avtaler(klient, app):
    tenant, c, h, bid = _kunde(klient)
    fornyes = (datetime.date.today()
               + datetime.timedelta(days=200)).isoformat()
    kropp = {"produkt": "Forsikring", "leverandor": "Fjordtrygd",
             "eier_bruker_id": bid, "fornyelsesdato": fornyes,
             "kilde": "Lagt inn i Disponit"}
    r = klient.post("/v1/lisens", cookies=c, headers=_idem(h), json=kropp)
    assert r.status_code == 200, r.text
    # ET ANNET FIRMA ser ingenting av det, og kan ikke røre det.
    _t2, c2, h2, _b2 = _kunde(klient)
    assert klient.get("/v1/lisens", cookies=c2).json()["lisenser"] == []
    lid = r.json()["lisens_id"]
    assert klient.post(f"/v1/lisens/{lid}/avslutt", cookies=c2,
                       headers=_idem(h2),
                       json={"begrunnelse": "ikke min"}).status_code == 404
    # En mottaker fra et annet firma avvises av registeret.
    r = klient.post("/v1/lisens", cookies=c2, headers=_idem(h2),
                    json={**kropp, "eier_bruker_id": bid})
    assert r.status_code == 409, r.text
    # UTEN INNLOGGING: 401.
    klient.cookies.clear()
    assert klient.get("/v1/lisens").status_code == 401


def test_tekstene_finnes_paa_begge_spraak():
    import re
    kilde = (ROT / "platform/core/ui/static/js/flater/avtaler.js").read_text(
        encoding="utf-8")
    nb = json.loads((ROT / "locales/nb.json").read_text(encoding="utf-8"))
    en = json.loads((ROT / "locales/en.json").read_text(encoding="utf-8"))
    brukt = set(re.findall(r'"(ui\.(?:avtaler|nav|eier)\.[a-z0-9_.]+)"',
                           kilde))
    assert len(brukt) > 40
    for n in sorted(brukt):
        if n.endswith("."):
            continue
        assert n in nb, f"mangler i nb: {n}"
        assert n in en, f"mangler i en: {n}"
    # Nøklene siden bygger av deler.
    for del_ in ("merke.lopende", "merke.snart", "merke.for_sent",
                 "merke.utloper", "merke.utlopt", "t.si_opp", "t.fornyes",
                 "t.i_dag", "t.for_sent_auto", "t.for_sent", "t.utloper",
                 "t.utloper_i_dag", "t.utlopt", "type.automatisk",
                 "type.manuell", "type.engang", "valg.automatisk",
                 "valg.manuell", "valg.engang", "frist.ingen", "frist.14d",
                 "frist.1m", "frist.2m", "frist.3m", "frist.6m", "frist.12m",
                 "grunn.sagt_opp", "grunn.byttet", "grunn.ikke_i_bruk",
                 "grunn.feil", "hurtig.leie", "hurtig.forsikring",
                 "hurtig.leasing", "hurtig.strom", "hurtig.telefon",
                 "hurtig.program"):
        for sprak in (nb, en):
            assert f"ui.avtaler.{del_}" in sprak, del_
    for sprak in (nb, en):
        assert sprak["ui.avtaler.tittel"] == sprak["ui.nav.avtaler"]
        for n in ("ui.start.avtaler", "ui.start.frist_snart",
                  "ui.start.ingen_frist_snart"):
            assert n in sprak, n
        # Varselet snakker om AVTALEN og sier hvor den står.
        assert "{beslutningsdato}" in sprak["varsel.lisensutlop"]
