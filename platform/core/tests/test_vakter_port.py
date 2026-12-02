"""Porten for 261: vaktene — nye firmaer og tilskudd på én motor.

  1. Kilden: Enhetsregisterets enheter blir poster. ENKELTPERSONFORETAK
     OG SELSKAPER UNDER AVVIKLING KOMMER ALDRI MED.
  2. Innhentingen går høyst hver sjette time, og et nettverksbrudd er
     ikke en feil i kjøringen.
  3. Profilen er firmaets: lagres den, regnes treffene med en gang. En
     tom profil avvises. Treffene er firmaets egne.
  4. Motoren finner det som kom etterpå, og varsler administratoren ÉN
     gang per vakt per dag — ikke når hun har slått varselet av.
  5. Støtteordningene er plattformeierens, og et utkast gir ingen treff.

MUTASJONER SOM DREPER DENNE: slipp ENK gjennom, hent hver femte minutt,
godta en tom profil, vis et annet firmas treff, varsle to ganger samme
dag, la et utkast bli et treff.
"""
import datetime
import json
import pathlib
import secrets
import urllib.error

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_lovfrister_port import _eier, _idem, _kunde
from .test_plattform_http import pg


def _enhet(orgnr=None, navn="NORD BYGG AS", form="AS", kode="43.320",
           kommune="HARSTAD", **mer):
    return {"organisasjonsnummer": orgnr or "9" + secrets.token_hex(4)[:8]
            .translate(str.maketrans("abcdef", "123456")),
            "navn": navn,
            "organisasjonsform": {"kode": form, "beskrivelse": "Aksjeselskap"},
            "naeringskode1": {"kode": kode, "beskrivelse": "Snekkerarbeid"},
            "forretningsadresse": {"kommune": kommune, "postnummer": "9407",
                                   "poststed": kommune},
            "aktivitet": ["Montering av dører og vinduer"],
            "registreringsdatoEnhetsregisteret":
                datetime.date.today().isoformat(),
            "konkurs": False, "underAvvikling": False, **mer}


def test_enheten_blir_en_post_og_enk_kommer_aldri_med():
    from drift.vakter import ORGFORMER, brreg_post, hent_nye_firmaer
    assert "ENK" not in ORGFORMER
    p = brreg_post(_enhet(orgnr="938960593"))
    assert p == {
        "ekstern_id": "938960593", "tittel": "NORD BYGG AS",
        "tekst": "Snekkerarbeid — Montering av dører og vinduer",
        "part": "Aksjeselskap", "sted": "HARSTAD 9407 HARSTAD",
        "naering": "43.320", "dato": datetime.date.today().isoformat(),
        "url": "https://virksomhet.brreg.no/nb/oppslag/enheter/938960593"}
    assert brreg_post(_enhet(form="ENK")) is None
    assert brreg_post(_enhet(konkurs=True)) is None
    assert brreg_post(_enhet(underAvvikling=True)) is None
    assert brreg_post(_enhet(navn="  ")) is None
    assert brreg_post({"organisasjonsnummer": "12"}) is None

    # Spørringen ber BARE om selskapsformene, og blar til siste side.
    sett = []

    def les(url):
        sett.append(url)
        side = int(url.split("page=")[1])
        return {"_embedded": {"enheter": [_enhet(), _enhet(form="ENK")]},
                "page": {"totalPages": 2, "number": side}}
    poster = hent_nye_firmaer(datetime.date(2026, 12, 1), les=les)
    assert len(sett) == 2 and len(poster) == 2
    assert "organisasjonsform=AS%2CASA" in sett[0]
    assert "ENK" not in sett[0]
    assert "fraRegistreringsdatoEnhetsregisteret=2026-12-01" in sett[0]


def _m(sql, param=(), dsn=None, hent=True):
    from db.pg import koble
    m = koble(dsn or MIGRATOR_DSN)
    try:
        r = m.execute(sql, param)
        ut = r.fetchall() if hent else None
        m.commit()
        return ut
    finally:
        m.close()


@pytest.fixture()
def rene_vakter():
    def rydd():
        _m("DELETE FROM vakttreff WHERE tenant LIKE 't-lovf-%%'", hent=False)
        _m("DELETE FROM vaktprofil WHERE tenant LIKE 't-lovf-%%'", hent=False)
        _m("DELETE FROM vaktpost", hent=False)
        _m("UPDATE vaktkilde SET sist_hentet=NULL, sist_utfall=NULL,"
           " sist_antall=0", hent=False)
    rydd()
    yield
    rydd()


def _varsler(tenant):
    return _sett_kontekst_og(
        "SELECT tekstnokkel, parametre->>'antall', epost_status"
        "  FROM varsel WHERE tenant=%s AND art='vakt_treff' ORDER BY id",
        tenant, (tenant,))


def _sett_kontekst_og(sql, tenant, param):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "vakt")
        ut = m.execute(sql, param).fetchall()
        m.rollback()
        return ut
    finally:
        m.close()


@pg
def test_profilen_gir_treff_med_en_gang_og_motoren_varsler_en_gang(
        klient, rene_vakter):
    from drift import vakter

    from .test_outbox_bestilling import _reaperkobling
    harstad = _enhet(navn="NORD BYGG AS", kommune="HARSTAD")
    oslo = _enhet(navn="OSLO BYGG AS", kommune="OSLO")
    frisor = _enhet(navn="KLIPP OG KRØLL AS", kode="96.020",
                    kommune="HARSTAD")
    hentet = []

    def kilde(fra):
        hentet.append(fra)
        if kilde.nede:
            raise urllib.error.URLError("nede")
        return [vakter.brreg_post(e) for e in kilde.enheter]
    kilde.nede, kilde.enheter = False, [harstad, oslo, frisor]
    rp, _rolle = _reaperkobling()
    naa = datetime.datetime.now(datetime.timezone.utc)
    try:
        r = vakter.kjor(rp, kilder={"nyefirma": kilde}, naa=naa)
        assert not r.feilet, "timerrollen mangler en dør"
        # (Treff telles ikke her: profiler fra tidligere kjøringer i samme
        # base ligger bak RLS og kan ikke ryddes av porten.)
        assert (r.hentet, r.nye) == (3, 3)
        # Første henting går sju dager tilbake.
        assert hentet == [naa.date() - datetime.timedelta(days=7)]
        # Fem minutter senere: IKKE hentet på nytt.
        vakter.kjor(rp, kilder={"nyefirma": kilde},
                    naa=naa + datetime.timedelta(minutes=5))
        assert len(hentet) == 1

        tenant, c, h = _kunde()
        r0 = klient.get("/v1/firmavakt", cookies=c)
        assert r0.status_code == 200, r0.text
        assert r0.json()["profil"] is None and r0.json()["treff"] == []
        # En tom profil ville truffet alt.
        assert klient.post("/v1/firmavakt/profil", cookies=c,
                           headers=_idem(h), json={}).status_code == 400
        assert klient.post("/v1/firmavakt/profil", cookies=c,
                           headers=_idem(h),
                           json={"sokeord": ["%"]}).status_code == 400
        assert klient.post("/v1/firmavakt/profil", cookies=c,
                           headers=_idem(h),
                           json={"naeringer": ["bygg"]}).status_code == 400

        r1 = klient.post("/v1/firmavakt/profil", cookies=c, headers=_idem(h),
                         json={"steder": ["harstad"], "naeringer": ["43"]})
        assert r1.status_code == 200, r1.text
        assert r1.json()["nye"] == 1
        assert [x["tittel"] for x in r1.json()["treff"]] == ["NORD BYGG AS"]
        assert r1.json()["treff"][0]["status"] == "ny"
        # Det hun fant selv, varsles ikke.
        assert _varsler(tenant) == []

        # Et annet firma ser ikke treffene, og får sine egne.
        annen, ac, ah = _kunde()
        r2 = klient.post("/v1/firmavakt/profil", cookies=ac, headers=_idem(ah),
                         json={"sokeord": ["klipp"]})
        assert [x["tittel"] for x in r2.json()["treff"]] == [
            "KLIPP OG KRØLL AS"]
        assert [x["tittel"] for x in klient.get(
            "/v1/firmavakt", cookies=c).json()["treff"]] == ["NORD BYGG AS"]

        # Lagre og forkast.
        eid = r1.json()["treff"][0]["ekstern_id"]
        r3 = klient.post("/v1/firmavakt/status", cookies=c, headers=_idem(h),
                         json={"ekstern_id": eid, "status": "lagret"})
        assert r3.json()["treff"][0]["status"] == "lagret"
        assert klient.post("/v1/firmavakt/status", cookies=ac,
                           headers=_idem(ah), json={
                               "ekstern_id": eid, "status": "lagret"}
                           ).status_code == 404, "et annet firmas treff"
        assert klient.post("/v1/firmavakt/status", cookies=c, headers=_idem(h),
                           json={"ekstern_id": eid, "status": "slettet"}
                           ).status_code == 400

        # NESTE DAG: et nytt selskap i Harstad. Motoren finner det og
        # varsler administratoren — én gang.
        ny = _enhet(navn="HARSTAD TAK OG FASADE AS", kode="43.910",
                    kommune="HARSTAD")
        kilde.enheter = [ny]
        r = vakter.kjor(rp, kilder={"nyefirma": kilde},
                        naa=naa + datetime.timedelta(hours=7))
        assert (r.nye, r.feilet) == (1, False)
        assert r.treff >= 1 and r.varsler >= 1
        assert _varsler(tenant) == [("varsel.vakt.nyefirma", "1", "koet")]
        r = vakter.kjor(rp, kilder={"nyefirma": kilde},
                        naa=naa + datetime.timedelta(hours=14))
        assert len(_varsler(tenant)) == 1
        titler = [x["tittel"] for x in klient.get(
            "/v1/firmavakt", cookies=c).json()["treff"]]
        assert sorted(titler) == ["HARSTAD TAK OG FASADE AS", "NORD BYGG AS"]

        # Kilden er nede: bokført, og kjøringen er ikke rød.
        kilde.nede = True
        r = vakter.kjor(rp, kilder={"nyefirma": kilde},
                        naa=naa + datetime.timedelta(hours=21))
        assert r.feilet is False and r.hentet == 0
        assert _m("SELECT sist_utfall FROM vaktkilde WHERE vakt='nyefirma'"
                  ) == [("nett",)]
    finally:
        rp.close()


@pg
def test_stotteordningene_er_eierens_og_et_utkast_gir_ingen_treff(
        klient, rene_vakter):
    from drift import vakter

    from .test_outbox_bestilling import _reaperkobling
    ec, eh = _eier()
    tenant, c, h = _kunde()
    # En kunde er ikke plattformeier.
    assert klient.get("/v1/plattform/vakter", cookies=c).status_code == 403
    assert klient.post("/v1/plattform/vakter/tilskudd", cookies=c,
                       headers=_idem(h), json={
                           "tittel": "x", "part": "y",
                           "url": "https://x.example/"}).status_code == 403

    def sett(**kropp):
        return klient.post("/v1/plattform/vakter/tilskudd", cookies=ec,
                           headers=_idem(eh), json=kropp)
    for feil in ({"tittel": "", "part": "Enova", "url": "https://e.example/"},
                 {"tittel": "T", "part": "Enova", "url": "http://e.example/"},
                 {"tittel": "T", "part": "Enova", "url": "https://e.example/",
                  "naering": "bygg"},
                 {"tittel": "T", "part": "Enova", "url": "https://e.example/",
                  "frist": "i morgen"}):
        assert sett(**feil).status_code == 400, feil
    frist = (datetime.date.today() + datetime.timedelta(days=40)).isoformat()
    r = sett(tittel="Energitilskudd for håndverkere", part="Enova",
             url="https://www.enova.example/ordning", tekst="Støtte til "
             "energitiltak i egne bygg.", naering="43, 41.2", frist=frist)
    assert r.status_code == 200, r.text
    o = r.json()["tilskudd"][0]
    assert o["synlig"] is False and o["frist"] == frist
    assert [k["vakt"] for k in r.json()["kilder"]] == ["nyefirma"]

    # UTKAST: firmaet får ingen treff.
    r1 = klient.post("/v1/tilskuddsvakt/profil", cookies=c, headers=_idem(h),
                     json={"naeringer": ["43.2"]})
    assert r1.status_code == 200 and r1.json()["treff"] == []

    # Synlig: motoren finner den, og firmaet varsles.
    assert sett(ekstern_id=o["ekstern_id"], tittel=o["tittel"],
                part="Enova", url=o["url"], tekst=o["tekst"],
                naering="43, 41.2", frist=frist, synlig=True
                ).status_code == 200
    rp, _rolle = _reaperkobling()
    try:
        r = vakter.kjor(rp, kilder={})
        assert r.treff >= 1 and r.varsler >= 1 and r.feilet is False
    finally:
        rp.close()
    t = klient.get("/v1/tilskuddsvakt", cookies=c).json()["treff"]
    assert [x["tittel"] for x in t] == ["Energitilskudd for håndverkere"]
    assert t[0]["url"] == "https://www.enova.example/ordning"
    assert _varsler(tenant) == [("varsel.vakt.tilskudd", "1", "koet")]

    # En frisør (96) får den ikke; en ordning for ALLE bransjer får hun.
    annen, ac, ah = _kunde()
    r2 = klient.post("/v1/tilskuddsvakt/profil", cookies=ac,
                     headers=_idem(ah), json={"naeringer": ["96"]})
    assert r2.json()["treff"] == []
    assert sett(tittel="Tilskudd for alle", part="Kommunen",
                url="https://k.example/", synlig=True).status_code == 200
    r2 = klient.post("/v1/tilskuddsvakt/profil", cookies=ac,
                     headers=_idem(ah), json={"naeringer": ["96"]})
    assert [x["tittel"] for x in r2.json()["treff"]] == ["Tilskudd for alle"]

    # Slettes ordningen, er treffet borte.
    assert klient.post("/v1/plattform/vakter/tilskudd/slett", cookies=ec,
                       headers=_idem(eh),
                       json={"ekstern_id": o["ekstern_id"]}
                       ).status_code == 200
    assert klient.get("/v1/tilskuddsvakt", cookies=c).json()["treff"] == []


def test_varseltekstene_og_katalogen_henger_sammen():
    from api import tjenester, vakter
    rot = pathlib.Path(__file__).resolve().parents[3]
    for tj, vakt in vakter.VAKTER.items():
        assert tj in tjenester.KATALOG and tjenester.PREFIKS[tj] == {tj}
        for sprak in ("nb", "en"):
            tekster = json.loads((rot / "locales" / f"{sprak}.json")
                                 .read_text(encoding="utf-8"))
            assert f"varsel.vakt.{vakt}" in tekster, (sprak, vakt)
            assert f"ui.nav.{tj}" in tekster and f"ui.start.{tj}" in tekster
