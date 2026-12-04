"""Porten for 261–265: vaktene — nye firmaer, tilskudd, anbud og innsyn
på én motor.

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


def _oslo(time: int) -> datetime.datetime:
    """I dag kl. `time` norsk tid. Det daglige sammendraget (267) sendes
    fra kl. 07, og en port som kjøres om natten skal måle det samme."""
    import zoneinfo
    return datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Oslo")).replace(
        hour=time, minute=0, second=0, microsecond=0)


KL6, KL8 = _oslo(6), _oslo(8)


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
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={"nyefirma": kilde}, naa=naa)
        assert not r.feilet, "timerrollen mangler en dør"
        # (Treff telles ikke her: profiler fra tidligere kjøringer i samme
        # base ligger bak RLS og kan ikke ryddes av porten.)
        assert (r.hentet, r.nye) == (3, 3)
        # Første henting går sju dager tilbake.
        assert hentet == [naa.date() - datetime.timedelta(days=7)]
        # Fem minutter senere: IKKE hentet på nytt.
        vakter.kjor(rp, sammendrag_naa=KL8, kilder={"nyefirma": kilde},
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
        # FØR KL. 07 finner motoren treffet, men sier ingenting ennå.
        r = vakter.kjor(rp, sammendrag_naa=KL6, kilder={"nyefirma": kilde},
                        naa=naa + datetime.timedelta(hours=7))
        assert (r.nye, r.feilet) == (1, False)
        assert r.treff >= 1
        assert _varsler(tenant) == []
        # FRA KL. 07: ÉN melding, med tallet for hver vakt. Treffet hun
        # fant selv da hun lagret profilen, er ikke med — bare det nye.
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={})
        assert r.varsler >= 1
        assert _varsler(tenant) == [("varsel.vakt.samlet", "1", "koet")]
        assert _sett_kontekst_og(
            "SELECT parametre->>'nyefirma', parametre->>'anbud',"
            " parametre->>'tittel' FROM varsel WHERE tenant=%s"
            " AND art='vakt_treff'", tenant, (tenant,)) == [
            ("1", "0", "HARSTAD TAK OG FASADE AS")]
        # Samme dag, et treff til: det venter til i morgen — ikke en
        # melding nummer to, og ikke borte.
        kilde.enheter = [_enhet(navn="HARSTAD MUR AS", kode="43.990",
                                kommune="HARSTAD")]
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={"nyefirma": kilde},
                        naa=naa + datetime.timedelta(hours=14))
        assert r.nye == 1 and len(_varsler(tenant)) == 1
        i_morgen = KL8 + datetime.timedelta(days=1)
        r = vakter.kjor(rp, sammendrag_naa=i_morgen, kilder={})
        assert _varsler(tenant) == [("varsel.vakt.samlet", "1", "koet"),
                                    ("varsel.vakt.samlet", "1", "koet")]
        kilde.enheter = [ny]
        titler = [x["tittel"] for x in klient.get(
            "/v1/firmavakt", cookies=c).json()["treff"]]
        assert sorted(titler) == ["HARSTAD MUR AS",
                                  "HARSTAD TAK OG FASADE AS", "NORD BYGG AS"]

        # Kilden er nede: bokført, og kjøringen er ikke rød.
        kilde.nede = True
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={"nyefirma": kilde},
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
        "anbud", "innsyn", "nyefirma", "tilskudd"]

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
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={})
        assert r.treff >= 1 and r.varsler >= 1 and r.feilet is False
    finally:
        rp.close()
    t = klient.get("/v1/tilskuddsvakt", cookies=c).json()["treff"]
    assert [x["tittel"] for x in t] == ["Energitilskudd for håndverkere"]
    assert t[0]["url"] == "https://www.enova.example/ordning"
    assert _varsler(tenant) == [("varsel.vakt.samlet", "1", "koet")]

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
         "externalId": "http://journalpost.940039541.no/aa-11",
         "saksmappe": {"externalId": "http://saksmappe.940039541.no/bb 22"},
         "journalenhet": {"navn": "Fredrikstad kommune"}}
    p = innsyn_post(j, "asfaltering")
    assert p == {"ekstern_id": "jp_01abc", "tittel": "Asfaltering Borgarveien",
                 "tekst": "Søkeord: asfaltering",
                 "part": "Fredrikstad kommune", "sted": "Fredrikstad kommune",
                 # Datoen er når posten ble LAGT UT: det er da den er ny
                 # for firmaet, uansett når den ble journalført.
                 "naering": "", "dato": "2026-11-30",
                 # SLIK einnsyn.no SELV lenker: saksmappa og journalposten
                 # med sine EKSTERNE id-er. `/journalpost/jp_…` ga 404.
                 "url": "https://einnsyn.no/saksmappe"
                        "?id=http%3A%2F%2Fsaksmappe.940039541.no%2Fbb+22"
                        "&jid=http%3A%2F%2Fjournalpost.940039541.no%2Faa-11"}
    # Mangler saksmappa (ikke utvidet) eller den eksterne id-en: INGEN
    # lenke, heller enn en som gir 404.
    for mangler in ({"saksmappe": "sm_01"}, {"saksmappe": {}},
                    {"externalId": None}):
        assert innsyn_post({**j, **mangler}, "x")["url"] == "", mangler
    assert innsyn_post({**j, "publisertDato": None},
                       "asfaltering")["dato"] == "2026-11-26"
    # EIEREN STÅR MED I STEDET: Oslos etater har ikke «Oslo» i navnet.
    etat = innsyn_post({**j, "journalenhet": {
        "navn": "Helseetaten", "parent": {"navn": "Oslo kommune"}}}, "x")
    assert (etat["part"], etat["sted"]) == (
        "Helseetaten", "Helseetaten, Oslo kommune")
    # `parent` som bare en id (ikke utvidet) gir enheten alene.
    assert innsyn_post({**j, "journalenhet": {
        "navn": "Helseetaten", "parent": "enh_01"}}, "x")["sted"] \
        == "Helseetaten"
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
                    "externalId": "http://journalpost.x.example/f",
                    "saksmappe": {
                        "externalId": "http://saksmappe.x.example/s"},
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
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={"innsyn": kilde})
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
    # 266: Å LAGRE NYE ORD nullstiller klokka, så neste runde søker på dem
    # — ikke om seks timer.
    assert _m("SELECT sist_hentet IS NOT NULL FROM vaktkilde"
              " WHERE vakt='innsyn'") == [(True,)]
    assert klient.post("/v1/innsynsvakt/profil", cookies=ac,
                       headers=_idem(ah),
                       json={"sokeord": ["borgarveien"]}).status_code == 200
    assert _m("SELECT sist_hentet FROM vaktkilde WHERE vakt='innsyn'") \
        == [(None,)]
    # …men bare for den søkedrevne vakten.
    _m("UPDATE vaktkilde SET sist_hentet=now() WHERE vakt='nyefirma'",
       hent=False)
    assert klient.post("/v1/firmavakt/profil", cookies=ac, headers=_idem(ah),
                       json={"sokeord": ["bygg"]}).status_code == 200
    assert _m("SELECT sist_hentet IS NOT NULL FROM vaktkilde"
              " WHERE vakt='nyefirma'") == [(True,)]
    # Firma 1 avgrenset til Fredrikstad: Oslo-posten er ikke et treff.
    t1 = klient.get("/v1/innsynsvakt", cookies=c).json()["treff"]
    assert [x["ekstern_id"] for x in t1] == ["jp_felles"]
    assert t1[0]["url"] == (
        "https://einnsyn.no/saksmappe"
        "?id=http%3A%2F%2Fsaksmappe.x.example%2Fs"
        "&jid=http%3A%2F%2Fjournalpost.x.example%2Ff")
    t2 = klient.get("/v1/innsynsvakt", cookies=ac).json()["treff"]
    assert [x["ekstern_id"] for x in t2] == ["jp_felles"]
    assert _varsler(tenant) == [("varsel.vakt.samlet", "1", "koet")]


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
        vakter.kjor(rp, sammendrag_naa=KL8, kilder={})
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


# ---------------------------------------------------------------------------
# 265: Tilskudd fyller seg selv fra Støtteregisteret.
# ---------------------------------------------------------------------------

def _ordning(nr="1000415055", **o):
    return {"stoettetiltaksnummer": nr, "opprettet": "2026-12-03T08:39:01+01:00",
            "status": "stoettetiltaksstatus.registrert",
            "navn": [{"tekst": "Grant for social entrepreneurship",
                      "spraak": "ENG"},
                     {"tekst": "Tilskudd til sosialt entreprenørskap",
                      "spraak": "NOR"}],
            "stoerrelseStoettemottaker": ["foretakskategori.liteForetak",
                                          "foretakskategori.mellomstortForetak"],
            "gjelderAlleNaeringer": True, "naering": [],
            "stoetteinstrument": ["stoetteinstrumenttype.tilskudd"],
            "regionsnivaa": "spesifiktValgteRegioner", "region": ["42"],
            "varighet": {"fraDato": "2026-01-01", "tilDato": "2026-12-31"},
            "nettadresse": ["www.agderfk.example/tilskudd"],
            "stoetteordningstype": "ordinaer",
            "rolle": [{"type": "rolletype.stoettegiver",
                       "rolleinnehaver": {"navn": "AGDER FYLKESKOMMUNE"}}],
            "statsstoettegrunnlag": [{"eoesRettsligGrunnlag": {
                "primaerrettsligGrunnlag": {"formaal": [
                    "formaalstype.innovasjon", "formaalstype.ukjent"]},
                "artikkel": [{"formaal": "formaalstype.groennOmstilling"}]}}],
            **o}


_NAVN = {"stoetteinstrumenttype.tilskudd": "Tilskudd",
         "formaalstype.innovasjon": "Innovasjon",
         "formaalstype.groennOmstilling": "Grønn omstilling"}


def test_stotteordningen_blir_en_post_og_bare_det_noen_kan_soke_paa():
    from api.vakter import FYLKER
    from drift.vakter import ANTALL_FYLKER, FYLKESNUMMER, stotte_post
    i_dag = datetime.date(2026, 12, 3)
    p = stotte_post(_ordning(), i_dag, _NAVN)
    assert p == {
        "ekstern_id": "sr-1000415055",
        # Det norske navnet, selv om det engelske står først.
        "tittel": "Tilskudd til sosialt entreprenørskap",
        # Teksten er registerets egne koder med norske navn. En kode uten
        # navn («formaalstype.ukjent») vises ikke rå.
        "tekst": "Tilskudd. Formål: Innovasjon, Grønn omstilling."
                 " For små og mellomstore foretak.",
        # Giveren står med store bokstaver i registeret.
        "part": "Agder fylkeskommune", "sted": "Agder", "naering": "",
        "dato": "2026-12-03", "frist": "2026-12-31T23:59:59+01:00",
        # «www.x.no» uten skjema blir en https-lenke.
        "url": "https://www.agderfk.example/tilskudd"}
    # MANGE GIVERE blir tre navn og et tall; forkortelser står som de er.
    from drift.vakter import _formaal, _givere, _pent
    assert _pent("MØRE OG ROMSDAL FYLKESKOMMUNE") \
        == "Møre og Romsdal fylkeskommune"
    assert _pent("ENOVA SF") == "Enova SF"
    assert _pent("AUST-AGDER UTVIKLINGS- OG KOMPETANSEFOND") \
        == "Aust-Agder Utviklings- og Kompetansefond"
    assert _pent("Innovasjon Norge") == "Innovasjon Norge"
    assert _givere(["A KOMMUNE", "B KOMMUNE", "A KOMMUNE", "", "C KOMMUNE",
                    "D KOMMUNE", "E KOMMUNE"]) \
        == "A kommune, B kommune, C kommune og 2 andre"
    # Det felles forleddet sies én gang.
    assert _formaal(["Støtte til FoU - Grunnforskning", "Innovasjon",
                     "Støtte til FoU - Industriell forskning"]) \
        == "Støtte til FoU (grunnforskning, industriell forskning), Innovasjon"
    # Fylkene kunden krysser av, er de samme navnene.
    assert {f for fs in FYLKESNUMMER.values() for f in fs} == set(FYLKER)
    assert ANTALL_FYLKER == len(FYLKER)
    # Gamle fylkesnumre blir dagens fylker; hele landet er tom streng.
    assert stotte_post(_ordning(region=["54", "18", "99"]), i_dag)["sted"] \
        == "Troms, Finnmark, Nordland"
    assert stotte_post(_ordning(
        regionsnivaa="alleRegionerUtenomSvalbard", region=[]),
        i_dag)["sted"] == ""
    alle = [k for k, v in FYLKESNUMMER.items() if len(v) == 1
            and int(k) > 20 or k in ("03", "11", "15", "18")]
    assert stotte_post(_ordning(region=alle), i_dag)["sted"] == ""
    # Næring: gruppene slik registeret skriver dem; «00» er «uoppgitt».
    assert stotte_post(_ordning(gjelderAlleNaeringer=False,
                                naering=["43.2", "00.0", "41.1"]),
                       i_dag)["naering"] == "43.2,41.1"
    # For mange grupper for feltet: fall til næringene («43»), hele koder.
    mange = [f"{a:02d}.{b}" for a in range(1, 31) for b in range(1, 3)]
    assert stotte_post(_ordning(gjelderAlleNaeringer=False, naering=mange),
                       i_dag)["naering"] == ",".join(
        f"{a:02d}" for a in range(1, 31))
    # Fortsatt for mange: ordningen gjelder så bredt at den vises for alle.
    enda = [f"{a:02d}.1" for a in range(1, 90)]
    assert stotte_post(_ordning(gjelderAlleNaeringer=False, naering=enda),
                       i_dag)["naering"] == ""
    # Uten sluttdato: ingen frist. http blir https. Ingen lenke: tom.
    assert stotte_post(_ordning(varighet={"fraDato": "2026-01-01"}),
                       i_dag)["frist"] is None
    assert stotte_post(_ordning(nettadresse=["http://x.example/a b"]),
                       i_dag)["url"] == "https://x.example/a"
    assert stotte_post(_ordning(nettadresse=[]), i_dag)["url"] == ""

    # DET SOM IKKE KOMMER MED.
    for navn, o in (
            # Støtte til ett navngitt foretak er ikke en ordning å søke på.
            ("adhoc", _ordning(stoetteordningstype="adHoc")),
            ("utgått", _ordning(status="stoettetiltaksstatus.utgaatt")),
            ("slutt", _ordning(varighet={"fraDato": "2025-01-01",
                                         "tilDato": "2026-12-02"})),
            ("ikke startet", _ordning(varighet={"fraDato": "2027-01-01"})),
            ("uten navn", _ordning(navn=[])),
            ("rart nummer", _ordning(nr="12; DROP"))):
        assert stotte_post(o, i_dag, _NAVN) is None, navn
    # Siste dag er ordningen fortsatt åpen.
    assert stotte_post(_ordning(), datetime.date(2026, 12, 31)) is not None


def test_stotteregisteret_hentes_helt_eller_ikke_i_det_hele_tatt():
    from drift import vakter
    i_dag = datetime.date(2026, 12, 3)
    kall = []

    def les(url):
        kall.append(url)
        return [{"identifikator": k, "navn": v} for k, v in _NAVN.items()]

    def post(url, kropp):
        kall.append(url)
        assert kropp == []
        return {"stoetteordning": [_ordning(), _ordning("2"),
                                   _ordning("3", stoetteordningstype="adHoc")]}
    p = vakter.hent_stotteordninger(i_dag, les=les, post=post)
    assert [x["ekstern_id"] for x in p] == ["sr-1000415055", "sr-2"]
    assert p[0]["tekst"].startswith("Tilskudd. Formål: Innovasjon")
    assert sum("soek/stoetteordning" in u for u in kall) == 1
    assert all(u.startswith("https://stottetiltak-registerinfo-api"
                            ".app.brreg.no/api/v1/") for u in kall)

    # Flere sider leses til en side ikke er full.
    sider = []

    def post_sider(url, kropp):
        sider.append(url)
        n = vakter.STOTTE_PER_SIDE if len(sider) == 1 else 1
        return {"stoetteordning": [_ordning(str(len(sider) * 10000 + i))
                                   for i in range(n)]}
    assert len(vakter.hent_stotteordninger(i_dag, les=les, post=post_sider)) \
        == vakter.STOTTE_PER_SIDE + 1
    assert "page=1" in sider[0] and "page=2" in sider[1]

    # ET UVENTET SVAR ER EN FEIL, ikke en tom liste: lista er hele
    # sannheten, og en halv liste ville tatt ut den andre halvparten.
    with pytest.raises(ValueError):
        vakter.hent_stotteordninger(i_dag, les=les,
                                    post=lambda u, k: {"feil": "x"})

    def brutt(url, kropp):
        raise urllib.error.URLError("nede")
    with pytest.raises(urllib.error.URLError):
        vakter.hent_stotteordninger(i_dag, les=les, post=brutt)
    assert vakter.KILDER.keys() >= {"tilskudd", "nyefirma", "innsyn"}
    assert vakter.HELLISTE == {"tilskudd": "vakt_tilskudd_synk"}


@pg
def test_tilskudd_fyller_seg_selv_og_eierens_egne_ordninger_staar(
        klient, rene_vakter):
    from drift import vakter

    from .test_outbox_bestilling import _reaperkobling
    ec, eh = _eier()
    tenant, c, h = _kunde()
    i_dag = datetime.date.today()
    gammel = (i_dag - datetime.timedelta(days=400)).isoformat()

    def post(nr, **o):
        return vakter.stotte_post(_ordning(nr, **{
            "varighet": {"fraDato": "2020-01-01"}, **o}), i_dag, _NAVN)
    liste = [
        # Opprettet for over et år siden — og fortsatt åpen.
        post("101", navn=[{"tekst": "Næringsfond Agder", "spraak": "NOR"}],
             opprettet=gammel + "T10:00:00+01:00"),
        post("102", navn=[{"tekst": "Næringsfond Troms", "spraak": "NOR"}],
             region=["55"]),
        post("103", navn=[{"tekst": "Grønn plattform", "spraak": "NOR"}],
             regionsnivaa="alleRegionerUtenomSvalbard", region=[]),
        post("104", navn=[{"tekst": "Bare for bygg", "spraak": "NOR"}],
             gjelderAlleNaeringer=False, naering=["43.2"]),
        post("105", navn=[{"tekst": "Bare for fiske", "spraak": "NOR"}],
             gjelderAlleNaeringer=False, naering=["03.1"])]
    assert all(liste)

    # Eierens egen ordning, lagt inn for hånd.
    assert klient.post("/v1/plattform/vakter/tilskudd", cookies=ec,
                       headers=_idem(eh), json={
                           "tittel": "Kommunalt fond", "part": "Kommunen",
                           "sted": "Agder", "url": "https://k.example/",
                           "synlig": True}).status_code == 200

    def kjor(poster, timer=0):
        rp, _rolle = _reaperkobling()
        try:
            r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={"tilskudd": lambda f, o: poster},
                            naa=datetime.datetime.now(datetime.timezone.utc)
                            + datetime.timedelta(hours=timer))
            assert not r.feilet, "timerrollen mangler en dør"
            return r
        finally:
            rp.close()
    r = kjor(liste)
    assert (r.hentet, r.nye) == (5, 5)

    # Kunden krysser av fylke og bransje. Fritekst godtas ikke: «Arendal»
    # ville aldri gitt et treff, uten at noe sa hvorfor.
    assert klient.get("/v1/tilskuddsvakt", cookies=c).json()["fylker"][0] \
        == "Agder"
    assert klient.post("/v1/tilskuddsvakt/profil", cookies=c,
                       headers=_idem(h), json={"steder": ["Arendal"]}
                       ).status_code == 400
    r1 = klient.post("/v1/tilskuddsvakt/profil", cookies=c, headers=_idem(h),
                     json={"steder": ["agder"], "naeringer": ["43"]})
    assert r1.status_code == 200, r1.text
    assert r1.json()["profil"]["steder"] == ["Agder"]
    # Agder + hele landet + bygg. Ikke Troms, ikke fiske. Den over et år
    # gamle er med: en ordning er åpen til den stenger.
    assert sorted(x["tittel"] for x in r1.json()["treff"]) == [
        "Bare for bygg", "Grønn plattform", "Kommunalt fond",
        "Næringsfond Agder"]
    t = {x["tittel"]: x for x in r1.json()["treff"]}
    # Uten søkeord i profilen finnes det ingenting å telle per ord.
    assert "per_ord" not in r1.json()
    rp1 = klient.post("/v1/tilskuddsvakt/profil", cookies=c,
                      headers=_idem(h), json={
                          "sokeord": ["NÆRINGSFOND", "romfart", "bygg"],
                          "steder": ["Agder"]})
    # TREFF PER ORD: store og små bokstaver teller ikke. «Næringsfond
    # Troms» finnes, men ikke i Agder, så ordet teller én; «romfart»
    # finnes ikke — og det er nettopp null hun trenger å se.
    assert rp1.json()["per_ord"] == [
        {"ord": "NÆRINGSFOND", "antall": 1}, {"ord": "romfart", "antall": 0},
        {"ord": "bygg", "antall": 1}]
    assert klient.get("/v1/tilskuddsvakt", cookies=c).json()["per_ord"] \
        == rp1.json()["per_ord"]
    r1 = klient.post("/v1/tilskuddsvakt/profil", cookies=c, headers=_idem(h),
                     json={"steder": ["agder"], "naeringer": ["43"]})
    assert t["Næringsfond Agder"]["ekstern_id"] == "sr-101"
    assert t["Næringsfond Agder"]["dato"] == gammel
    assert t["Næringsfond Agder"]["part"] == "Agder fylkeskommune"

    # PLATTFORMEIEREN ser bare det hun selv har lagt inn — og kan ikke
    # skrive over eller slette registerets poster.
    pv = klient.get("/v1/plattform/vakter", cookies=ec).json()
    assert [x["tittel"] for x in pv["tilskudd"]] == ["Kommunalt fond"]
    kilde = [k for k in pv["kilder"] if k["vakt"] == "tilskudd"][0]
    assert kilde["sist_utfall"] == "ok" and kilde["sist_antall"] == 5 \
        and kilde["poster"] == 6 and kilde["trenger_nokkel"] is False
    assert klient.post("/v1/plattform/vakter/tilskudd", cookies=ec,
                       headers=_idem(eh), json={
                           "ekstern_id": "sr-101", "tittel": "Kapret",
                           "part": "x", "url": "https://x.example/"}
                       ).status_code == 400
    assert klient.post("/v1/plattform/vakter/tilskudd/slett", cookies=ec,
                       headers=_idem(eh), json={"ekstern_id": "sr-101"}
                       ).status_code == 400
    # Døra i basen holder også om API-et skulle glippe.
    import psycopg
    rp, _rolle = _reaperkobling()
    try:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            rp.execute("SELECT vakt_tilskudd_synk(%s::jsonb)", (json.dumps(
                [{"ekstern_id": "t-egen", "tittel": "x"}]),))
        rp.rollback()
    finally:
        rp.close()

    # INNEN SEKS TIMER hentes ikke kilden på nytt.
    assert kjor([], timer=1).hentet == 0
    assert _m("SELECT count(*) FROM vaktpost WHERE vakt='tilskudd'") == [(6,)]

    # NESTE HENTING: 101 er lagt ned, 106 er ny, 103 har fått nytt navn.
    liste2 = [liste[1], {**liste[2], "tittel": "Grønn plattform 2027"},
              liste[3], liste[4],
              post("106", navn=[{"tekst": "Ny i Agder", "spraak": "NOR"}])]
    r = kjor(liste2, timer=7)
    assert (r.hentet, r.nye) == (5, 1)
    assert r.treff >= 1 and r.varsler >= 1
    assert _varsler(tenant) == [("varsel.vakt.samlet", "1", "koet")]
    titler = sorted(x["tittel"] for x in klient.get(
        "/v1/tilskuddsvakt", cookies=c).json()["treff"])
    assert titler == ["Bare for bygg", "Grønn plattform 2027",
                      "Kommunalt fond", "Ny i Agder"]
    # Eierens egen sto urørt gjennom det hele.
    assert _m("SELECT ekstern_id LIKE 't-%%', synlig FROM vaktpost"
              " WHERE vakt='tilskudd' AND tittel='Kommunalt fond'") == [
        (True, True)]

    # SPERREN: en liste under halvparten ser ut som en feil hos kilden.
    # Den oppdaterer, men tar ingenting ut.
    kjor([liste2[0]], timer=14)
    assert _m("SELECT count(*) FROM vaktpost WHERE vakt='tilskudd'"
              " AND ekstern_id LIKE 'sr-%%'") == [(5,)]
    # Og et nettverksbrudd rører ingenting og er ikke en feil i kjøringen.

    def brutt(fra, ordene):
        raise urllib.error.URLError("nede")
    rp, _rolle = _reaperkobling()
    try:
        r = vakter.kjor(rp, sammendrag_naa=KL8, kilder={"tilskudd": brutt},
                        naa=datetime.datetime.now(datetime.timezone.utc)
                        + datetime.timedelta(hours=21))
        assert r.feilet is False
    finally:
        rp.close()
    assert _m("SELECT sist_utfall FROM vaktkilde WHERE vakt='tilskudd'") \
        == [("nett",)]
    assert _m("SELECT count(*) FROM vaktpost WHERE vakt='tilskudd'"
              " AND ekstern_id LIKE 'sr-%%'") == [(5,)]


# ---------------------------------------------------------------------------
# 268: korte søkeord må stå som hele ord.
# ---------------------------------------------------------------------------

#: (ord, tekst, skal treffe). Målt i produksjon 4/12/2026: «it» sto i 134
#: av 140 treff som delstreng, og som eget ord i 2.
KORTE_ORD = [
    ("IT", "NORD IT AS", True),
    ("it", "Aktivitet og utvikling", False),
    ("IT", "KAPITAL INVEST AS", False),
    ("IT", "IT-konsulent Tromsø", True),
    ("KI", "Rådgivning innen KI/AI", True),
    ("KI", "SKI OG FRITID AS", False),
    ("AS", "Bygg AS.", True),
    ("AS", "FASADE OG TAK", False),
    # TRE tegn er delstreng: «rør» skal finne «rørlegger».
    ("vvs", "vvsbutikken", True),
    # Lengre ord er delstrenger, som før: sammensatte ord skal treffes.
    ("bygg", "NYBYGG OG REHAB AS", True),
    ("rør", "rørlegger", True),
    ("teknolog", "Teknologiutvikling", True),
    # Et kort ord med tegn i seg er ikke «bare bokstaver og tall».
    ("c#", "Utvikling i C# og .NET", True),
]


def _som_claimer(sql, param):
    """`vakt_passer` er motorens egen; ingen andre har lov til å kalle den."""
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        m.execute("SET ROLE disponit_m37_claimer")
        return m.execute(sql, param).fetchall()
    finally:
        m.rollback()
        m.close()


def test_per_ord_bruker_samme_regel_som_basen_for_korte_ord():
    from api.vakter import ordet_treffer
    for ordet, tekst, skal in KORTE_ORD:
        assert ordet_treffer(ordet, tekst.lower()) is skal, (ordet, tekst)


@pg
def test_korte_ord_maa_staa_som_hele_ord_i_basen(klient, rene_vakter):
    for ordet, tekst, skal in KORTE_ORD:
        assert _som_claimer(
            "SELECT vakt_passer(ARRAY[%s], '{}', '{}', %s, '', '', '', '')",
            (ordet, tekst)) == [(skal,)], (ordet, tekst)
    # Gjennom hele veien: «IT» gir IT-firmaet, ikke «aktivitet».
    from drift import vakter

    from .test_outbox_bestilling import _reaperkobling
    rp, _rolle = _reaperkobling()
    try:
        vakter.kjor(rp, sammendrag_naa=KL8, kilder={"nyefirma": lambda f, o: [
            vakter.brreg_post(_enhet(navn="NORD IT AS")),
            vakter.brreg_post(_enhet(navn="AKTIVITET OG KAPITAL AS"))]})
    finally:
        rp.close()
    _tenant, c, h = _kunde()
    r = klient.post("/v1/firmavakt/profil", cookies=c, headers=_idem(h),
                    json={"sokeord": ["IT"]})
    assert [x["tittel"] for x in r.json()["treff"]] == ["NORD IT AS"]
    assert r.json()["per_ord"] == [{"ord": "IT", "antall": 1}]
