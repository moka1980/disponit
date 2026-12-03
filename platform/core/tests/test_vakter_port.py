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
           " sist_antall=0, nokkel_kryptert=NULL, nonce=NULL", hent=False)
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

    def kilde(fra, _ord=None):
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
    assert [k["vakt"] for k in r.json()["kilder"]] == [
        "anbud", "innsyn", "nyefirma"]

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


# ---------------------------------------------------------------------------
# 262: Innsynsvakt (søkedrevet, uten nøkkel) og Anbudsvakt (Doffin, nøkkel).
# ---------------------------------------------------------------------------

def test_journalposten_og_kunngjoringen_blir_poster():
    from drift.vakter import hent_innsyn, innsyn_post
    from plan.vaktkilder import anbud_post, hent_anbud
    j = {"id": "jp_01abc", "offentligTittel": "Asfaltering Borgarveien",
         "offentligTittelSensitiv": "Asfaltering hos Per Hansen",
         "journaldato": "2026-11-26", "publisertDato": "2026-11-30T10:00:00Z",
         "journalenhet": {"navn": "Fredrikstad kommune"}}
    p = innsyn_post(j, "asfaltering")
    assert p == {"ekstern_id": "jp_01abc", "tittel": "Asfaltering Borgarveien",
                 "tekst": "Søkeord: asfaltering",
                 "part": "Fredrikstad kommune", "sted": "Fredrikstad kommune",
                 "naering": "", "dato": "2026-11-26",
                 "url": "https://einnsyn.no/journalpost/jp_01abc"}
    # Den skjermede tittelen brukes ALDRI.
    assert "Per Hansen" not in json.dumps(p)
    assert innsyn_post({"id": "sm_1", "offentligTittel": "x"}, "o") is None
    assert innsyn_post({"id": "jp_1", "offentligTittel": " "}, "o") is None

    sett = []

    def les(url):
        sett.append(url)
        return {"items": [j]}
    poster = hent_innsyn(datetime.date(2026, 11, 25),
                         ["asfaltering", "brøyting"], les=les)
    assert len(sett) == 2 and len(poster) == 2
    assert "entity=Journalpost" in sett[0] and "query=asfaltering" in sett[0]
    assert "publisertDatoFrom=2026-11-25" in sett[0]
    assert poster[1]["tekst"] == "Søkeord: brøyting"
    # Tidsbudsjettet stopper løpet; resten tas neste gang.
    tid = iter([0.0, 0.0, 500.0, 500.0])
    assert len(hent_innsyn(datetime.date(2026, 11, 25), ["a1", "b2", "c3"],
                           les=les, klokke=lambda: next(tid))) == 1

    h = {"id": "2026-112233", "heading": "Rammeavtale rørleggertjenester",
         "description": "Kommunen skal inngå rammeavtale.",
         "buyer": [{"name": "Tromsø kommune"}, {"name": "Karlsøy kommune"}],
         "cpvCodes": ["45330000", "45332000"], "locationId": ["NO072"],
         "publicationDate": "2026-12-01", "deadline": "2027-01-15T11:00:00Z"}
    assert anbud_post(h) == {
        "ekstern_id": "2026-112233",
        "tittel": "Rammeavtale rørleggertjenester",
        "tekst": "Kommunen skal inngå rammeavtale.",
        "part": "Tromsø kommune, Karlsøy kommune",
        "sted": "Troms",
        "naering": "45330000,45332000", "dato": "2026-12-01",
        "frist": "2027-01-15T11:00:00Z",
        "url": "https://doffin.no/notices/2026-112233"}
    # STEDET er fylket Doffin oppgir (264), aldri oppdragsgiverens navn.
    from api.vakter import FYLKER
    from plan.vaktkilder import NUTS3, fylker_for
    assert {n for ns in NUTS3.values() for n in ns} == set(FYLKER), \
        "kunden krysser av i en liste innhentingen ikke skriver"
    assert fylker_for(["NO072", "NO073", "NO072"]) == "Troms, Finnmark"
    assert fylker_for(["NO074"]) == "Troms, Finnmark", "delt i 2024"
    assert fylker_for(["NO07"]) == "Nordland, Troms, Finnmark", "landsdel"
    # Hele landet = tomt sted, som passer ethvert fylkesvalg.
    for hele in (None, [], ["anyw"], ["NO072", "anyw"], ["NO0"], ["NO"],
                 ["anyw-eea"], ["XX999"], "NO072"):
        assert fylker_for(hele) == "", hele
    assert anbud_post({"id": "x y", "heading": "t"}) is None
    assert anbud_post({"id": "1", "heading": ""}) is None
    # Mange CPV-koder kuttes ved HELE koder.
    mange = anbud_post({**h, "cpvCodes": ["45330000"] * 40})["naering"]
    assert len(mange) <= 200 and all(len(k) == 8 for k in mange.split(","))

    kall = []

    # SIDETALLET kan være 0- eller 1-basert: begge spørres, og samme
    # kunngjøring på to sider blir ÉN post.
    pauser = []

    def doffin(url, nokkel):
        kall.append((url, nokkel))
        if "page=0" in url or "page=1" in url:
            return {"numHitsTotal": 2, "hits": [h, {**h, "id": "2026-9"}]}
        return {"hits": []}
    assert len(hent_anbud("NOKKEL", datetime.date(2026, 11, 30),
                          les=doffin, sov=pauser.append)) == 2
    assert [("page=0" in u, "page=1" in u) for u, _n in kall] == [
        (True, False), (False, True)]
    # Doffins grense er 30 kall i minuttet: pausen må holde oss under.
    assert pauser and all(60 / p <= 30 for p in pauser), pauser

    # Et 1-basert API som avviser side 0: side 1 hentes likevel.
    from plan.vaktkilder import Kildefeil

    def enbasert(url, nokkel):
        if "page=0" in url:
            raise Kildefeil("leverandor_feil")
        return {"hits": [h] if "page=1" in url else []}
    assert len(hent_anbud("N", datetime.date(2026, 11, 30), les=enbasert,
                          sov=lambda _s: None)) == 1
    # …men en avvist nøkkel er en avvist nøkkel, også på side 0.
    def avvist(url, nokkel):
        raise Kildefeil("nokkel_avvist")
    with pytest.raises(Kildefeil):
        hent_anbud("N", datetime.date(2026, 11, 30), les=avvist,
                   sov=lambda _s: None)
    # Nøkkelen går som eget argument (hodet), aldri i adressen.
    assert kall[0][1] == "NOKKEL" and "NOKKEL" not in kall[0][0]
    assert "status=ACTIVE" in kall[0][0]
    assert "issueDateFrom=2026-11-30" in kall[0][0]


@pg
def test_innsyn_soker_paa_firmaenes_ord_og_posten_beholder_ordene(
        klient, rene_vakter):
    from drift import vakter

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    # Uten et ord finnes det ingenting å søke på.
    assert klient.post("/v1/innsynsvakt/profil", cookies=c, headers=_idem(h),
                       json={"steder": ["Tromsø kommune"]}).status_code == 400
    r = klient.post("/v1/innsynsvakt/profil", cookies=c, headers=_idem(h),
                    json={"sokeord": ["Asfaltering"],
                          "steder": ["fredrikstad"]})
    assert r.status_code == 200, r.text
    annen, ac, ah = _kunde()
    assert klient.post("/v1/innsynsvakt/profil", cookies=ac,
                       headers=_idem(ah),
                       json={"sokeord": ["borgarveien"]}).status_code == 200
    sokt = []

    def kilde(fra, ordene):
        sokt.append(sorted(ordene))
        ut = []
        for o in ordene:
            if o in ("asfaltering", "borgarveien"):
                ut.append(vakter.innsyn_post({
                    "id": "jp_felles", "journaldato":
                    datetime.date.today().isoformat(),
                    "offentligTittel": "Vedlikehold av vei",
                    "journalenhet": {"navn": "Fredrikstad kommune"}}, o))
            if o == "asfaltering":
                ut.append(vakter.innsyn_post({
                    "id": "jp_oslo", "journaldato":
                    datetime.date.today().isoformat(),
                    "offentligTittel": "Gravetillatelse",
                    "journalenhet": {"navn": "Bymiljøetaten"}}, o))
        return ut
    rp, _rolle = _reaperkobling()
    try:
        r = vakter.kjor(rp, kilder={"innsyn": kilde})
        assert not r.feilet, "timerrollen mangler en dør"
    finally:
        rp.close()
    # Ordene er firmaenes, slått sammen og uten hvem som spurte.
    assert "asfaltering" in sokt[0] and "borgarveien" in sokt[0]
    # Posten ble funnet på TO ord og bærer begge.
    assert _m("SELECT tekst FROM vaktpost WHERE vakt='innsyn'"
              " AND ekstern_id='jp_felles'") in (
        [("Søkeord: asfaltering · Søkeord: borgarveien",)],
        [("Søkeord: borgarveien · Søkeord: asfaltering",)])
    # Firma 1 avgrenset til Fredrikstad: Oslo-posten er ikke et treff.
    t1 = klient.get("/v1/innsynsvakt", cookies=c).json()["treff"]
    assert [x["ekstern_id"] for x in t1] == ["jp_felles"]
    assert t1[0]["url"] == "https://einnsyn.no/journalpost/jp_felles"
    t2 = klient.get("/v1/innsynsvakt", cookies=ac).json()["treff"]
    assert [x["ekstern_id"] for x in t2] == ["jp_felles"]
    assert _varsler(tenant) == [("varsel.vakt.innsyn", "1", "koet")]


@pg
def test_doffin_nokkelen_kommer_inn_og_aldri_ut_og_planrunden_henter(
        klient, rene_vakter, monkeypatch):
    from api import vakter as vaktapi
    from plan import vaktkilder

    from .test_m6_inntak_port import _pa
    HEMMELIG = "doffin-" + secrets.token_hex(16)
    ec, eh = _eier()
    tenant, c, h = _kunde()
    assert klient.post("/v1/plattform/vakter/nokkel", cookies=c,
                       headers=_idem(h), json={
                           "vakt": "anbud", "nokkel": HEMMELIG}
                       ).status_code == 403
    for feil in ({"vakt": "nyefirma", "nokkel": HEMMELIG},
                 {"vakt": "anbud", "nokkel": "kort"},
                 {"vakt": "anbud", "nokkel": "med mellomrom i seg 123456"}):
        assert klient.post("/v1/plattform/vakter/nokkel", cookies=ec,
                           headers=_idem(eh), json=feil).status_code == 400

    def test():
        r = klient.post("/v1/plattform/vakter/test", cookies=ec,
                        headers=_idem(eh), json={"vakt": "anbud"})
        assert r.status_code == 200, r.text
        return r.json()
    assert test()["kode"] == "ikke_satt_opp"

    pa = _pa()
    try:
        # Uten nøkkel gjør planrunden ingenting.
        assert vaktkilder.kjor_en_runde(None, pa) == {"av": True}

        r = klient.post("/v1/plattform/vakter/nokkel", cookies=ec,
                        headers=_idem(eh),
                        json={"vakt": "anbud", "nokkel": HEMMELIG})
        assert r.status_code == 200, r.text
        assert HEMMELIG not in r.text
        k = {x["vakt"]: x for x in r.json()["kilder"]}
        assert k["anbud"]["har_nokkel"] is True
        assert k["anbud"]["trenger_nokkel"] is True
        assert k["nyefirma"]["trenger_nokkel"] is False
        assert HEMMELIG not in klient.get("/v1/plattform/vakter",
                                          cookies=ec).text
        ct, hele = _m("SELECT nokkel_kryptert, vaktkilde::text"
                      "  FROM vaktkilde WHERE vakt='anbud'")[0]
        assert HEMMELIG.encode() not in bytes(ct) and HEMMELIG not in hele

        # «Test»: nøkkelen dekrypteres riktig, og feil blir en kode.
        sett = []
        monkeypatch.setattr(vaktapi, "_prov_anbud",
                            lambda n: sett.append(n) or 5)
        assert test() == {**test(), "ok": True, "antall": 5}
        assert sett[0] == HEMMELIG

        def avvist(_n):
            raise vaktkilder.Kildefeil("nokkel_avvist")
        monkeypatch.setattr(vaktapi, "_prov_anbud", avvist)
        assert test()["kode"] == "nokkel_avvist"

        # PLANRUNDEN henter med nøkkelen, og firmaet får treffet.
        assert klient.post("/v1/anbudsvakt/profil", cookies=c,
                           headers=_idem(h), json={
                               "sokeord": ["rørlegger"], "naeringer": ["4533"]}
                           ).status_code == 200
        assert klient.post("/v1/anbudsvakt/profil", cookies=c,
                           headers=_idem(h), json={"naeringer": ["43.2"]}
                           ).status_code == 400, "CPV er bare sifre"
        # FYLKE (264): bare navn fra lista, og serveren sender lista ut.
        assert klient.post("/v1/anbudsvakt/profil", cookies=c,
                           headers=_idem(h), json={
                               "sokeord": ["rørlegger"], "steder": ["Tromsø"]}
                           ).status_code == 400, "en kommune er ikke et fylke"
        svar = klient.post("/v1/anbudsvakt/profil", cookies=c,
                           headers=_idem(h), json={
                               "sokeord": ["rørlegger"], "steder": ["troms"]})
        assert svar.status_code == 200
        assert svar.json()["profil"]["steder"] == ["Troms"]
        assert "Troms" in svar.json()["fylker"] \
            and len(svar.json()["fylker"]) == 15
        assert "fylker" not in klient.get("/v1/innsynsvakt",
                                          cookies=c).json()
        hentet = []
        om30 = (datetime.datetime.now(datetime.timezone.utc)
                + datetime.timedelta(days=30)).isoformat()

        def hent(nokkel, fra):
            hentet.append((nokkel, fra))
            andre = [vaktkilder.anbud_post({
                "id": i, "heading": f"Rørleggertjenester {i}",
                "description": "x", "buyer": [{"name": "Oppdragsgiver"}],
                "cpvCodes": ["45330000"], "locationId": lok,
                "publicationDate": datetime.date.today().isoformat(),
                "deadline": om30})
                for i, lok in (("2026-rogaland", ["NO0A1"]),
                               ("2026-landet", ["anyw"]))]
            return andre + [vaktkilder.anbud_post({
                "id": "2026-112233", "heading":
                "Rammeavtale rørleggertjenester", "description": "x",
                "buyer": [{"name": "Tromsø kommune"}],
                "cpvCodes": ["45330000"], "locationId": ["NO072"],
                "publicationDate": datetime.date.today().isoformat(),
                "deadline": (datetime.datetime.now(datetime.timezone.utc)
                             + datetime.timedelta(days=30)).isoformat()})]
        ut = vaktkilder.kjor_en_runde(None, pa, hent=hent)
        assert ut == {"utfall": "ok", "hentet": 3, "nye": 3}
        assert hentet[0][0] == HEMMELIG
        # Fem minutter senere: ikke hentet på nytt.
        assert vaktkilder.kjor_en_runde(None, pa, hent=hent) == {
            "venter": True}

        # En avvist nøkkel bokføres; runden er ikke rød.
        _m("UPDATE vaktkilde SET sist_hentet=NULL WHERE vakt='anbud'",
           hent=False)

        def nei(_n, _f):
            raise vaktkilder.Kildefeil("nokkel_avvist")
        assert vaktkilder.kjor_en_runde(None, pa, hent=nei)["utfall"] \
            == "nokkel_avvist"
        assert _m("SELECT sist_utfall FROM vaktkilde WHERE vakt='anbud'"
                  ) == [("nokkel_avvist",)]
    finally:
        pa.close()

    from drift import vakter

    from .test_outbox_bestilling import _reaperkobling
    rp, _rolle = _reaperkobling()
    try:
        vakter.kjor(rp, kilder={})
    finally:
        rp.close()
    t = klient.get("/v1/anbudsvakt", cookies=c).json()["treff"]
    # Troms er valgt: anbudet i Troms og det som gjelder hele landet kommer
    # med, det i Rogaland gjør ikke.
    assert sorted(x["ekstern_id"] for x in t) == ["2026-112233",
                                                  "2026-landet"]
    egen = next(x for x in t if x["ekstern_id"] == "2026-112233")
    assert egen["sted"] == "Troms"
    assert egen["url"] == "https://doffin.no/notices/2026-112233"
    assert egen["frist"] is not None
