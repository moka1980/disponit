"""Porten for 253: kundevakten — sjekk et firma, følg med, og si ifra.

  1. Registersvaret tolkes riktig (rene funksjoner): tilstanden, rollene,
     regnskapet, hva som er en ENDRING, og hva hun bør vite.
  2. «Sjekk et firma» registrerer motparten i M-48, gjør ETT logget
     oppslag med formål og hjemmel, og svarer med tilstanden. Et nytt
     trykk samme dag gir ikke en ny utgående forespørsel.
  3. DRIFTSVEIEN: nattarbeideren slår opp de fulgte motpartene, og en
     konkurs blir en hendelse og et varsel til administratoren — én gang.
  4. Registeret nede: ingen hendelse, og motparten prøves i morgen.
  5. Et annet firma ser ingenting.

MUTASJONER SOM DREPER DENNE: varsle på første lesing (alt er «nytt»),
sammenlign navn når rollene ikke ble lest (et nettverksbrudd blir et
lederskifte), slå opp uten M-48s reservasjon (ingen logg), la sveipen ta
motparter som ikke følges, dropp `ON CONFLICT` (to varsler).
"""
import datetime
import secrets

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_lovfrister_port import _idem, _kunde
from .test_plattform_http import pg

IDAG = datetime.date(2026, 11, 30)
ENHET = {
    "organisasjonsnummer": "923609016", "navn": "FJORDLYS ELEKTRO AS",
    "organisasjonsform": {"kode": "AS", "beskrivelse": "Aksjeselskap"},
    "registreringsdatoEnhetsregisteret": "2019-09-10",
    "stiftelsesdato": "2019-08-01", "registrertIMvaregisteret": True,
    "antallAnsatte": 4, "sisteInnsendteAarsregnskap": "2025",
    "konkurs": False, "underAvvikling": False,
    "underTvangsavviklingEllerTvangsopplosning": False,
    "forretningsadresse": {"adresse": ["Storgata 1"], "postnummer": "9008",
                           "poststed": "TROMSØ"},
    "naeringskode1": {"kode": "43.210",
                      "beskrivelse": "Elektrisk installasjonsarbeid"}}
ROLLER = {"rollegrupper": [
    {"type": {"kode": "DAGL"}, "roller": [
        {"type": {"kode": "DAGL"}, "fratraadt": False, "avregistrert": False,
         "person": {"navn": {"fornavn": "Kari", "etternavn": "Hansen"}}}]},
    {"type": {"kode": "STYR"}, "roller": [
        {"type": {"kode": "LEDE"}, "fratraadt": True,
         "person": {"navn": {"fornavn": "Gammel", "etternavn": "Leder"}}},
        {"type": {"kode": "LEDE"}, "fratraadt": False,
         "person": {"navn": {"fornavn": "Ola", "mellomnavn": "B",
                             "etternavn": "Nordmann"}}}]}]}


def test_registersvaret_tolkes():
    from api import kundevakt as kv
    roller = kv.tolk_roller(ROLLER)
    assert roller == {"daglig_leder": "Kari Hansen",
                      "styreleder": "Ola B Nordmann"}
    t = kv.tolk_tilstand(ENHET, roller)
    assert (t["navn"], t["orgform"], t["mva"], t["ansatte"]) == (
        "FJORDLYS ELEKTRO AS", "AS", True, 4)
    assert t["adresse"] == "Storgata 1, 9008 TROMSØ"
    assert t["siste_aarsregnskap"] == "2025" and t["roller_lest"] is True
    assert kv.tolk_tilstand(ENHET, None)["roller_lest"] is False
    r = kv.tolk_regnskap([
        {"regnskapstype": "KONSERN",
         "regnskapsperiode": {"tilDato": "2025-12-31"},
         "egenkapitalGjeld": {"egenkapital": {"sumEgenkapital": 9.0}}},
        {"regnskapstype": "SELSKAP", "valuta": "NOK",
         "regnskapsperiode": {"tilDato": "2025-12-31"},
         "egenkapitalGjeld": {"egenkapital": {"sumEgenkapital": -120000.0}},
         "resultatregnskapResultat": {
             "aarsresultat": -80000.0, "driftsresultat": {
                 "driftsinntekter": {"sumDriftsinntekter": 2400000.0}}}}])
    assert r == {"aar": "2025", "valuta": "NOK", "driftsinntekter": 2400000,
                 "aarsresultat": -80000, "egenkapital": -120000}
    assert kv.tolk_regnskap([]) is None and kv.tolk_regnskap({}) is None


def test_bare_det_som_endret_seg_er_en_hendelse():
    from api import kundevakt as kv
    t = kv.tolk_tilstand(ENHET, kv.tolk_roller(ROLLER))
    assert kv.endringer(None, t) == [], "første lesing er ingen endring"
    assert kv.endringer(t, dict(t)) == []
    konkurs = {**t, "konkurs": True}
    assert kv.endringer(t, konkurs) == [
        {"art": "konkurs", "alvor": "kritisk", "fra": None, "til": None}]
    # Konkursen står fortsatt neste natt: ingen ny hendelse.
    assert kv.endringer(konkurs, dict(konkurs)) == []
    assert [h["art"] for h in kv.endringer(konkurs, t)] == ["friskmeldt"]
    ny_leder = {**t, "daglig_leder": "Per Olsen"}
    assert kv.endringer(t, ny_leder) == [
        {"art": "daglig_leder", "alvor": "viktig", "fra": "Kari Hansen",
         "til": "Per Olsen"}]
    # Rollene ble IKKE lest denne gangen: et tomt navn er ikke et skifte.
    ulest = {**t, "roller_lest": False, "daglig_leder": None,
             "styreleder": None}
    assert kv.endringer(t, ulest) == []
    assert kv.endringer(ulest, t) == []
    arter = {h["art"]: h["alvor"] for h in kv.endringer(t, {
        **t, "navn": "NYTT NAVN AS", "adresse": "Havnegata 2, 9008 TROMSØ",
        "mva": False, "siste_aarsregnskap": "2026", "avvikling": True})}
    assert arter == {"avvikling": "viktig", "navn": "viktig",
                     "adresse": "info", "aarsregnskap": "info",
                     "mva": "viktig"}


def test_det_hun_bor_vite():
    from api import kundevakt as kv
    t = kv.tolk_tilstand(ENHET, None)
    assert kv.flagg(t, IDAG) == []
    assert kv.flagg(None, IDAG) == []
    assert kv.flagg({**t, "konkurs": True, "avvikling": True}, IDAG) == [
        {"niva": "rod", "kode": "konkurs"},
        {"niva": "rod", "kode": "avvikling"}]
    assert kv.flagg({**t, "stiftet": "2026-06-01"}, IDAG) == [
        {"niva": "gul", "kode": "ungt"}]
    # Ikke levert årsregnskap for 2025, og vi er forbi september 2026.
    assert kv.flagg({**t, "siste_aarsregnskap": "2024"}, IDAG) == [
        {"niva": "gul", "kode": "aarsregnskap_mangler", "aar": "2025"}]
    # I mai er det 2024-regnskapet som skal være inne — og det er det.
    assert kv.flagg({**t, "siste_aarsregnskap": "2024"},
                    datetime.date(2026, 5, 1)) == []
    # Et enkeltpersonforetak leverer ikke årsregnskap til registeret. Det
    # er ikke en mangel («ikke levert») — men det skal SIES, for uten
    # regnskap kan ikke økonomien vurderes, og eieren hefter personlig.
    assert kv.flagg({**t, "orgform": "ENK", "siste_aarsregnskap": None},
                    IDAG) == [{"niva": "gul", "kode": "enk_uten_regnskap"}]
    # Konkurs i et ENK er rødt som for alle andre, og står først.
    assert kv.flagg({**t, "orgform": "ENK", "siste_aarsregnskap": None,
                     "konkurs": True}, IDAG) == [
        {"niva": "rod", "kode": "konkurs"},
        {"niva": "gul", "kode": "enk_uten_regnskap"}]
    # Har et ENK likevel levert regnskap, er det ingenting å si om det.
    assert kv.flagg({**t, "orgform": "ENK", "siste_aarsregnskap": "2025",
                     "regnskap": {"egenkapital": 10}}, IDAG) == []
    assert kv.flagg({**t, "regnskap": {"egenkapital": -5}}, IDAG) == [
        {"niva": "gul", "kode": "negativ_egenkapital"}]


class _Register:
    """Et register porten styrer: hva det svarer, og hvor ofte det ble
    spurt."""

    def __init__(self):
        self.enhet = dict(ENHET)
        self.roller = ROLLER
        self.nede = False
        self.kall = []

    def __call__(self, vert, orgnr, *, med_regnskap=False):
        from api import kundevakt as kv
        import json
        self.kall.append((vert, orgnr, med_regnskap))
        if self.nede:
            raise kv.Registerfeil("nede")
        if orgnr != self.enhet["organisasjonsnummer"]:
            return None
        doc = dict(self.enhet)
        roller = kv.tolk_roller(self.roller) if self.roller else None
        regnskap = {"aar": "2025", "valuta": "NOK", "driftsinntekter": 1,
                    "aarsresultat": 1, "egenkapital": 1} \
            if med_regnskap else None
        return json.dumps(doc).encode(), kv.tolk_tilstand(doc, roller), \
            regnskap


@pytest.fixture
def register(monkeypatch):
    from api import kundevakt as kv
    r = _Register()
    monkeypatch.setattr(kv, "les_register", r)
    return r


def _sql(tenant, sql, args=(), dsn=None):
    from db.pg import koble, sett_kontekst
    m = koble(dsn or MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "kundevakttest")
        rader = m.execute(sql, args)
        ut = rader.fetchall() if rader.description else None
        m.commit()
        return ut
    finally:
        m.close()


@pg
def test_sjekk_et_firma_og_folg_med(klient, register):
    tenant, c, h = _kunde()
    assert klient.get("/v1/kundevakt", cookies=c).json()["motparter"] == []
    for galt in ("123", "", "abcdefghi"):
        assert klient.post("/v1/kundevakt/sjekk", cookies=c,
                           headers=_idem(h), json={"orgnummer": galt}
                           ).status_code == 400
    assert register.kall == [], "et ugyldig nummer går aldri ut av huset"

    r = klient.post("/v1/kundevakt/sjekk", cookies=c, headers=_idem(h),
                    json={"orgnummer": "923 609 016"})
    assert r.status_code == 200, r.text
    m = r.json()["motpart"]
    assert r.json()["oppslag"] == "treff"
    assert (m["navn"], m["fulgt"], m["flagg"]) == (
        "FJORDLYS ELEKTRO AS", False, [])
    assert m["tilstand"]["daglig_leder"] == "Kari Hansen"
    assert m["tilstand"]["regnskap"]["aar"] == "2025"
    assert register.kall == [("data.brreg.no", "923609016", True)]
    # M-48 har logget oppslaget, med formål og hjemmel, og en profil.
    logg = _sql(tenant, "SELECT formaal, svarstatus, length(hjemmel) > 8"
                        "  FROM foretaksoppslag WHERE tenant = %s", (tenant,))
    assert logg == [("onboarding", "treff", True)]
    assert _sql(tenant, "SELECT navn_registrert, registerstatus FROM"
                        " motpartsversjon WHERE tenant = %s", (tenant,)) == [
        ("FJORDLYS ELEKTRO AS", "aktiv")]
    # Første lesing er ingen hendelse.
    assert klient.get("/v1/kundevakt", cookies=c).json()["hendelser"] == []

    # Samme dag igjen: firmaets ferskhetsvindu sier nei — ingen ny
    # forespørsel, og svaret er det vi alt har.
    r = klient.post("/v1/kundevakt/sjekk", cookies=c, headers=_idem(h),
                    json={"orgnummer": "923609016"})
    assert r.status_code == 200 and r.json()["oppslag"] == "fersk", r.text
    assert r.json()["motpart"]["navn"] == "FJORDLYS ELEKTRO AS"
    assert len(register.kall) == 1

    # Et nummer som ikke finnes.
    r = klient.post("/v1/kundevakt/sjekk", cookies=c, headers=_idem(h),
                    json={"orgnummer": "999999999"})
    assert r.status_code == 404, r.text

    # Følg med — og slutt å følge.
    mid = m["motpart_id"]
    r = klient.post("/v1/kundevakt/folg", cookies=c, headers=_idem(h),
                    json={"motpart_id": mid, "fulgt": True,
                          "rolle": "leverandor"})
    assert r.status_code == 200, r.text
    rad = next(x for x in r.json()["motparter"] if x["motpart_id"] == mid)
    assert (rad["fulgt"], rad["rolle"]) == (True, "leverandor")
    for kropp in ({"motpart_id": mid, "fulgt": "ja"},
                  {"motpart_id": mid, "fulgt": True, "rolle": "venn"},
                  {"motpart_id": "x", "fulgt": True}):
        assert klient.post("/v1/kundevakt/folg", cookies=c,
                           headers=_idem(h), json=kropp).status_code == 400
    assert klient.post("/v1/kundevakt/folg", cookies=c, headers=_idem(h),
                       json={"motpart_id": "00000000-0000-0000-0000-"
                             "000000000001", "fulgt": True}
                       ).status_code == 404

    # Et ANNET firma ser ingenting, og kan ikke følge denne motparten.
    _annet, c2, h2 = _kunde()
    assert klient.get("/v1/kundevakt", cookies=c2).json()["motparter"] == []
    assert klient.post("/v1/kundevakt/folg", cookies=c2, headers=_idem(h2),
                       json={"motpart_id": mid, "fulgt": True}
                       ).status_code == 404
    assert klient.get("/v1/kundevakt").status_code == 401


def _gjor_forfalt(tenant):
    """I morgen: vaktens stempel og M-48s ferskhetsvindu er begge ute."""
    _sql(tenant, "UPDATE kundevakt_motpart SET sist_sjekket ="
                 " now() - interval '2 days' WHERE tenant = %s", (tenant,))
    _sql(tenant, "SELECT m48_sett_krav(%s, 0, 3650, 3650, 50000000,"
                 " ARRAY['foretaksregister','manuell_gjennomgang'], 'test')",
         (tenant,), dsn=DSN)   # døra er runtimes, ikke migratorens


def _varsler(tenant):
    return _sql(tenant, "SELECT b.sub, v.tekstnokkel, v.parametre,"
                        " v.epost_status FROM varsel v JOIN brukeridentitet b"
                        " ON b.bruker_id = v.bruker_id WHERE v.tenant = %s"
                        " AND v.art = 'motpart_endret' ORDER BY v.id",
                (tenant,))


@pg
def test_natten_finner_konkursen_og_sier_ifra_en_gang(klient, register):
    """DRIFTSVEIEN: `drift.kundevakt.kjor`, samme funksjon timeren kaller."""
    from drift import kundevakt as arbeider

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    mid = klient.post("/v1/kundevakt/sjekk", cookies=c, headers=_idem(h),
                      json={"orgnummer": "923609016"}).json()[
        "motpart"]["motpart_id"]
    # En motpart som bare er SJEKKET, følges ikke — sveipen tar den ikke.
    _gjor_forfalt(tenant)
    rp, _rolle = _reaperkobling()
    try:
        r = arbeider.kjor(rp, les=register)
        assert not r.feilet, (
            "timerrollen har EXECUTE på vakten og M-48s dører — en nekt"
            " her er et rettighetshull")
        assert len(register.kall) == 1, "ufulgt motpart ble slått opp"
        assert klient.post("/v1/kundevakt/folg", cookies=c, headers=_idem(h),
                           json={"motpart_id": mid, "fulgt": True}
                           ).status_code == 200

        # Natt 1: ingenting er endret.
        r = arbeider.kjor(rp, les=register)
        assert (r.sjekket, r.endringer, r.feilet) == (1, 0, False)
        assert _varsler(tenant) == []
        # Samme natt igjen: ikke for tur.
        r = arbeider.kjor(rp, les=register)
        assert r.sjekket == 0 and len(register.kall) == 2

        # Natt 2: kunden er tatt under konkursbehandling.
        register.enhet["konkurs"] = True
        _gjor_forfalt(tenant)
        r = arbeider.kjor(rp, les=register)
        assert (r.sjekket, r.endringer, r.feilet) == (1, 1, False)
        v = _varsler(tenant)
        assert [(s, n, e) for s, n, _p, e in v] == [
            (f"{tenant}-admin", "varsel.motpart.konkurs", "koet")]
        assert v[0][2]["navn"] == "FJORDLYS ELEKTRO AS"

        # Natt 3: konkursen står. Ingen ny hendelse, intet nytt varsel.
        _gjor_forfalt(tenant)
        r = arbeider.kjor(rp, les=register)
        assert (r.sjekket, r.endringer) == (1, 0)
        assert len(_varsler(tenant)) == 1

        # Natt 4: registeret er nede. Ingen hendelse, og motparten
        # utsettes til i morgen i stedet for å prøves hvert femte minutt.
        register.nede = True
        _gjor_forfalt(tenant)
        r = arbeider.kjor(rp, les=register)
        assert (r.sjekket, r.utsatt, r.feilet) == (0, 1, False)
        n = len(register.kall)
        arbeider.kjor(rp, les=register)
        assert len(register.kall) == n
    finally:
        rp.close()

    d = klient.get("/v1/kundevakt", cookies=c).json()
    assert [(x["art"], x["alvor"], x["navn"]) for x in d["hendelser"]] == [
        ("konkurs", "kritisk", "FJORDLYS ELEKTRO AS")]
    assert d["motparter"][0]["flagg"] == [{"niva": "rod", "kode": "konkurs"}]
    # Hvert oppslag står i M-48s logg: ett ved sjekken, fire om natten.
    logg = _sql(tenant, "SELECT formaal, svarstatus FROM foretaksoppslag"
                        " WHERE tenant = %s ORDER BY reservert", (tenant,))
    assert [f for f, _s in logg] == ["onboarding"] + [
        "periodisk_kontroll"] * 4
    assert logg[-1][1] == "feil"
    # Profilen i M-48 fikk en ny versjon da konkursen kom — ikke hver natt.
    assert _sql(tenant, "SELECT konkurs FROM motpartsversjon WHERE"
                        " tenant = %s ORDER BY registrert", (tenant,)) == [
        (False,), (True,)]


def test_varseltekstene_finnes_for_hver_hendelse_som_varsles():
    """Senderen rendrer `varsel.motpart.<art>` — hver art som kan bli
    `kritisk` eller `viktig`, må ha en tekst i begge språk."""
    import json
    import pathlib

    from api import kundevakt as kv
    t = kv.tolk_tilstand(ENHET, kv.tolk_roller(ROLLER))
    alt = kv.endringer(t, {**t, "konkurs": True, "tvangsavvikling": True,
                           "avvikling": True, "slettet": True,
                           "navn": "X AS", "daglig_leder": "Y", "mva": False})
    varsles = {h["art"] for h in alt if h["alvor"] != "info"}
    assert varsles == {"konkurs", "tvangsavvikling", "avvikling", "slettet",
                       "navn", "daglig_leder", "mva"}
    rot = pathlib.Path(__file__).resolve().parents[3]
    for sprak in ("nb", "en"):
        tekster = json.loads((rot / "locales" / f"{sprak}.json").read_text(
            encoding="utf-8"))
        for art in varsles:
            assert f"varsel.motpart.{art}" in tekster, (sprak, art)
