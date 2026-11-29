"""Porten for 254: regelvakten — «dette er nytt for akkurat dere».

  1. Listen er plattformeierens: en vanlig admin kan ikke skrive.
  2. ET UTKAST VISES IKKE OG VARSLER INGEN. Startlisten er utkast.
  3. En publisert endring når firmaene den gjelder — næringskode som
     prefiks, ansatte, MVA, organisasjonsform — og bare dem.
  4. DRIFTSVEIEN: sveipen (`evidensreaper.kjor`, timerrollen) varsler
     administratoren én gang, på dagtid.
  5. Bare utkast kan slettes.

MUTASJONER SOM DREPER DENNE: vis utkast for kunden, varsle utkast, la
`43` treffe `4` (prefiks feil vei), dropp ansatt-kravet, varsle hver
kjøring (ingen `firma_regelendring_varslet`), slett en publisert endring.
"""
import datetime
import secrets
from zoneinfo import ZoneInfo

from .test_api import MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_lovfrister_port import _eier, _idem, _kunde
from .test_plattform_http import pg

NAA = datetime.datetime.now(ZoneInfo("Europe/Oslo")).replace(
    hour=10, minute=0, second=0, microsecond=0)


def _sql(tenant, sql, args=()):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "regelvakttest")
        rader = m.execute(sql, args)
        ut = rader.fetchall() if rader.description else None
        m.commit()
        return ut
    finally:
        m.close()


def _firma(klient, *, naering, ansatte=True, orgform="AS"):
    """Et firma med profil og firmarad — det sveipen går gjennom."""
    tenant, c, h = _kunde()
    r = klient.post("/v1/lovfrister", cookies=c, headers=_idem(h), json={
        "orgform": orgform, "mva": True, "ansatte": ansatte})
    assert r.status_code == 200, r.text
    _sql(tenant, "UPDATE firma_pliktprofil SET naeringskode = %s"
                 " WHERE tenant = %s", (naering, tenant))
    _sql(tenant, "INSERT INTO firma (tenant, navn, status, prove_utloper,"
                 " endret_av) VALUES (%s, %s, 'prove', current_date + 30,"
                 " 'test') ON CONFLICT DO NOTHING",
         (tenant, f"Firma {tenant}"))
    return tenant, c, h


def _endring(**o):
    return {"tittel": "Ny minstelønn i bygg " + secrets.token_hex(3),
            "tekst": "Fagarbeider 276,48 kr per time.",
            "hva_gjore": "Sjekk timelønnen til alle ansatte.",
            "gjelder_fra": "2026-11-06", "kilde_navn": "Arbeidstilsynet",
            "kilde_url": "https://www.arbeidstilsynet.no/",
            "orgformer": [], "naeringskoder": ["41", "43"],
            "krever_mva": False, "krever_ansatte": True,
            "publisert": False, **o}


def _varsler(tenant, tittel):
    return [r for r in _sql(
        tenant, "SELECT b.sub, v.parametre, v.epost_status FROM varsel v"
                " JOIN brukeridentitet b ON b.bruker_id = v.bruker_id"
                " WHERE v.tenant = %s AND v.art = 'regelendring'"
                " ORDER BY v.id", (tenant,)) if r[1]["tittel"] == tittel]


def _titler(klient, c):
    return [e["tittel"] for e in klient.get(
        "/v1/lovfrister", cookies=c).json()["regelendringer"]]


@pg
def test_startlisten_er_utkast_med_kilde(klient):
    ec, _eh = _eier()
    r = klient.get("/v1/plattform/regelendringer", cookies=ec)
    assert r.status_code == 200, r.text
    start = [e for e in r.json()["endringer"]
             if e["kilde_url"].startswith("https://www.arbeidstilsynet.no/")
             and e["gjelder_fra"] == "2026-11-06"]
    assert len(start) >= 5
    # Et tall som går ut til kunder, skal et menneske ha sett: UTKAST.
    assert all(e["publisert"] is None for e in start
               if "minstelønn" in e["tittel"] and " fra 6. " in e["tittel"])
    assert all(e["krever_ansatte"] and e["naeringskoder"] for e in start)
    assert klient.get("/v1/plattform/regelendringer").status_code == 401


@pg
def test_listen_er_plattformeierens(klient):
    _tenant, c, h = _kunde()
    r = klient.post("/v1/plattform/regelendringer", cookies=c,
                    headers=_idem(h), json=_endring())
    assert r.status_code == 403, r.text
    ec, eh = _eier()
    for galt in ({"tittel": ""}, {"tekst": " "}, {"gjelder_fra": "i går"},
                 {"kilde_url": "http://usikker.example"},
                 {"naeringskoder": ["bygg"]}, {"orgformer": ["as"]},
                 {"publisert": "ja"}, {"endring_id": "x"},
                 {"tekst": "x" * 1201}):
        assert klient.post("/v1/plattform/regelendringer", cookies=ec,
                           headers=_idem(eh), json=_endring(**galt)
                           ).status_code == 400, galt


@pg
def test_publisert_endring_naar_dem_den_gjelder_og_bare_dem(klient):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    bygg, cb, _hb = _firma(klient, naering="43.210")
    kafe, ck, _hk = _firma(klient, naering="56.101")
    uten, cu, _hu = _firma(klient, naering="41.200", ansatte=False)
    ec, eh = _eier()
    e = _endring()
    r = klient.post("/v1/plattform/regelendringer", cookies=ec,
                    headers=_idem(eh), json=e)
    assert r.status_code == 200, r.text
    rad = next(x for x in r.json()["endringer"] if x["tittel"] == e["tittel"])
    assert rad["publisert"] is None
    eid = rad["endring_id"]

    rp, _rolle = _reaperkobling()
    try:
        # UTKAST: ingen ser den, ingen varsles.
        res = evidensreaper.kjor(rp, regel_naa=NAA)
        assert not res.regelvarsel_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert e["tittel"] not in _titler(klient, cb)
        assert _varsler(bygg, e["tittel"]) == []

        r = klient.post("/v1/plattform/regelendringer", cookies=ec,
                        headers=_idem(eh),
                        json={**e, "endring_id": eid, "publisert": True})
        assert r.status_code == 200, r.text
        publisert = next(x for x in r.json()["endringer"]
                         if x["endring_id"] == eid)["publisert"]
        assert publisert is not None
        # Bygg med ansatte ser den. Kaféen (56) og bygg uten ansatte ikke.
        assert e["tittel"] in _titler(klient, cb)
        assert e["tittel"] not in _titler(klient, ck)
        assert e["tittel"] not in _titler(klient, cu)
        vist = next(x for x in klient.get("/v1/lovfrister", cookies=cb).json()
                    ["regelendringer"] if x["endring_id"] == eid)
        assert (vist["hva_gjore"], vist["gjelder_fra"], vist["kilde_url"]) \
            == (e["hva_gjore"], "2026-11-06", e["kilde_url"])

        # Om natten: ingenting. På dagtid: ett varsel til administratoren.
        evidensreaper.kjor(rp, regel_naa=NAA.replace(hour=3))
        assert _varsler(bygg, e["tittel"]) == []
        res = evidensreaper.kjor(rp, regel_naa=NAA)
        assert res.regelvarsel >= 1 and not res.regelvarsel_feilet
        v = _varsler(bygg, e["tittel"])
        assert [(s, st) for s, _p, st in v] == [(f"{bygg}-admin", "koet")]
        assert v[0][1]["dato"] == "06.11.2026"
        assert _varsler(kafe, e["tittel"]) == []
        assert _varsler(uten, e["tittel"]) == []
        # Neste kjøring: ikke en gang til.
        evidensreaper.kjor(rp, regel_naa=NAA)
        assert len(_varsler(bygg, e["tittel"])) == 1

        # En rettelse av teksten beholder publiseringstidspunktet og
        # varsler ikke på nytt.
        r = klient.post("/v1/plattform/regelendringer", cookies=ec,
                        headers=_idem(eh),
                        json={**e, "endring_id": eid, "publisert": True,
                              "tekst": "Rettet tekst."})
        assert next(x for x in r.json()["endringer"]
                    if x["endring_id"] == eid)["publisert"] == publisert
        evidensreaper.kjor(rp, regel_naa=NAA)
        assert len(_varsler(bygg, e["tittel"])) == 1
    finally:
        rp.close()

    # En publisert endring slettes ikke; et utkast gjør.
    r = klient.post("/v1/plattform/regelendringer/slett", cookies=ec,
                    headers=_idem(eh), json={"endring_id": eid})
    assert r.status_code == 409, r.text
    r = klient.post("/v1/plattform/regelendringer", cookies=ec,
                    headers=_idem(eh),
                    json={**e, "endring_id": eid, "publisert": False})
    assert e["tittel"] not in _titler(klient, cb), "trukket tilbake"
    _tenant, c, h = _kunde()
    assert klient.post("/v1/plattform/regelendringer/slett", cookies=c,
                       headers=_idem(h), json={"endring_id": eid}
                       ).status_code == 403
    r = klient.post("/v1/plattform/regelendringer/slett", cookies=ec,
                    headers=_idem(eh), json={"endring_id": eid})
    assert r.status_code == 200, r.text
    assert eid not in [x["endring_id"] for x in r.json()["endringer"]]


@pg
def test_firma_uten_profil_faar_bare_det_som_gjelder_alle(klient):
    _tenant, c, _h = _kunde()
    ec, eh = _eier()
    alle = _endring(naeringskoder=[], krever_ansatte=False, publisert=True)
    bygg = _endring(publisert=True)
    for e in (alle, bygg):
        assert klient.post("/v1/plattform/regelendringer", cookies=ec,
                           headers=_idem(eh), json=e).status_code == 200
    titler = _titler(klient, c)
    assert alle["tittel"] in titler and bygg["tittel"] not in titler
    # Rydd: publiserte testendringer skal ikke bli stående for andre
    # filers sveip.
    for x in klient.get("/v1/plattform/regelendringer",
                        cookies=ec).json()["endringer"]:
        if x["tittel"] in (alle["tittel"], bygg["tittel"]):
            klient.post("/v1/plattform/regelendringer", cookies=ec,
                        headers=_idem(eh),
                        json={**x, "publisert": False})
            klient.post("/v1/plattform/regelendringer/slett", cookies=ec,
                        headers=_idem(eh),
                        json={"endring_id": x["endring_id"]})
