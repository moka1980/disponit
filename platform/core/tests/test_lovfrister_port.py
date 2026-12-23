"""Porten for 237: lovpålagte frister — fra org.nr. til varslede plikter.

  1. Enhetsregisterets svar tolkes riktig (ren funksjon), og et oppslag
     som feiler, sier det (503), uten å lagre noe.
  2. Kunden lagrer profilen, og NETTOPP de pliktene katalogen sier gjelder
     for den profilen, registreres i M-21 med henne som eier — et AS med
     MVA og ansatte får MVA, a-melding, aksjonærregisteroppgave …; et ENK
     uten MVA får ikke MVA-terminer.
  3. Et nytt trykk legger ikke til noe to ganger. En frist eieren legger
     til i katalogen, kommer med ved neste trykk.
  4. Uten plattformfullmakt: 403 på katalogen.

RYDDER ETTER SEG: katalogen er plattformens egen og delt av hele basen.

MUTASJONER SOM DREPER DENNE: dropp `orgformer`-sjekken i `gjelder` (2),
registrer med tilfeldig plikt-id (3), fjern `plattform_krev_eier` fra
fristdøra (4).
"""
import datetime
import secrets

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, dekker, klient, miljo  # noqa: F401
from .test_plattform_http import (_browsersesjon, _bruker,  # noqa: F401
                                  _rydd_plattformeiere, pg)

I_DAG = datetime.date(2026, 11, 27)


@pytest.fixture
def fast_dag(monkeypatch):
    from api import lovfrister
    monkeypatch.setattr(lovfrister, "i_dag", lambda: I_DAG)


@pytest.fixture
def ren_katalog():
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        maler = m.execute("SELECT * FROM plattform_pliktmal").fetchall()
        frister = m.execute("SELECT * FROM plattform_pliktfrist").fetchall()
        veil = m.execute("SELECT * FROM plattform_pliktveiledning").fetchall()
        m.rollback()
        yield
        m.execute("DELETE FROM plattform_pliktfrist")
        m.execute("DELETE FROM plattform_pliktveiledning")
        m.execute("DELETE FROM plattform_pliktmal")
        for r in maler:
            m.execute("INSERT INTO plattform_pliktmal VALUES ("
                      + ",".join(["%s"] * len(r)) + ")", r)
        for r in frister:
            m.execute("INSERT INTO plattform_pliktfrist VALUES"
                      " (%s,%s,%s,%s,%s)", r)
        for r in veil:
            m.execute("INSERT INTO plattform_pliktveiledning VALUES"
                      " (%s,%s,%s,%s,%s,%s)", r)
        m.commit()
    finally:
        m.close()


def _idag():
    """Dagen i OSLO — den produktet regner med. `date.today()` er
    UTC-dagen på CI og på serveren, og mellom midnatt i Oslo og midnatt
    UTC er de to forskjellige dager: da feilet rapporten og oppstarten."""
    from zoneinfo import ZoneInfo
    return datetime.datetime.now(ZoneInfo("Europe/Oslo")).date()


def _kunde():
    """En admin i et eget, nytt firma, med en ekte browserøkt."""
    from api import sesjon as sesjonmodul
    from db.pg import koble, sett_kontekst
    tenant = "t-lovf-" + secrets.token_hex(3)
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "lovfrister")
        bid = m.execute(
            "INSERT INTO brukeridentitet (issuer, sub) VALUES (%s,%s)"
            " RETURNING bruker_id",
            ("https://idp.example", f"{tenant}-admin")).fetchone()[0]
        m.execute("INSERT INTO brukermedlemskap (tenant,bruker_id,roller)"
                  " VALUES (%s,%s,ARRAY['admin'])", (tenant, bid))
        ver = m.execute("SELECT authz_version FROM brukermedlemskap"
                        " WHERE tenant=%s AND bruker_id=%s",
                        (tenant, bid)).fetchone()[0]
        cookie, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        m.execute(
            "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
            " authz_snapshot, csrf_hash, utloper) VALUES"
            " (%s,%s,%s,%s,%s, now() + interval '2 hours')",
            (sesjonmodul._hash(cookie), tenant, bid, ver,
             sesjonmodul._hash(csrf)))
        m.commit()
    finally:
        m.close()
    return tenant, {sesjonmodul.C_SESJON: cookie}, {
        "x-disponit-csrf": csrf, "Idempotency-Key": secrets.token_hex(16)}


def test_enhetsregisterets_svar_tolkes():
    from api.lovfrister import tolk_enhet
    f = tolk_enhet({"organisasjonsnummer": "923609016", "navn": "Akme AS",
                    "organisasjonsform": {"kode": "AS",
                                          "beskrivelse": "Aksjeselskap"},
                    "registrertIMvaregisteret": True,
                    "harRegistrertAntallAnsatte": False, "antallAnsatte": 0})
    assert (f["orgform"], f["mva"], f["ansatte"]) == ("AS", True, False)
    assert tolk_enhet({"organisasjonsform": {"kode": "ENK"}})["mva"] is False


@pg
@dekker("register_utilgjengelig")
def test_oppslaget_som_feiler_sier_det(klient, monkeypatch):
    from api import lovfrister
    _t, c, h = _kunde()

    def nede(_orgnr):
        raise lovfrister.OppslagFeil("utilgjengelig")
    monkeypatch.setattr(lovfrister, "slaa_opp", nede)
    r = klient.post("/v1/lovfrister/oppslag", cookies=c, headers=h,
                    json={"orgnummer": "923609016"})
    assert r.status_code == 503 and r.json()["feil"] == "register_utilgjengelig"
    r = klient.post("/v1/lovfrister/oppslag", cookies=c, headers=h,
                    json={"orgnummer": "123"})
    assert r.status_code == 400
    monkeypatch.setattr(lovfrister, "slaa_opp", lambda o: {
        "orgnummer": o, "orgform": "AS", "mva": True, "ansatte": True})
    r = klient.post("/v1/lovfrister/oppslag", cookies=c, headers=h,
                    json={"orgnummer": "923 609 016"})
    assert r.status_code == 200 and r.json()["forslag"]["orgform"] == "AS"


@pg
def test_profilen_gir_nettopp_de_riktige_pliktene(klient, fast_dag,
                                                   ren_katalog):
    tenant, c, h = _kunde()
    assert klient.get("/v1/lovfrister", cookies=c).json()["profil"] is None

    r = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgnummer": "923609016", "orgform": "AS", "mva": True,
        "ansatte": True, "kilde": "brreg"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["nye"] > 0
    nokler = {f["nokkel"] for f in d["frister"]}
    assert {"mva_termin", "a_melding", "aga_forskuddstrekk",
            "aksjonaerregisteroppgave", "skattemelding_selskap",
            "arsregnskap", "forskuddsskatt_selskap"} <= nokler
    assert not nokler & {"forskuddsskatt_enk", "skattemelding_enk"}
    # BASEN REGISTRERER FRA DEN EKTE DATOEN (238), mens flaten her regner
    # fra `fast_dag`. En katalogfrist mellom de to står på lista, men er
    # alt forbi og blir ikke lagt inn — porten gjelder de som ligger foran.
    foran = [f for f in d["frister"] if f["frist"] >= _idag().isoformat()]
    assert foran
    assert all(f["registrert"] and f["status"] == "apen" for f in foran)
    # Fristene står i M-21 — der varslene og kvitteringen bor.
    plikter = klient.get("/v1/plikt", cookies=c).json()["plikter"]
    assert len(plikter) == d["nye"]
    assert any("MVA-melding" in p["tittel"] and "1. termin 2027" in p["tittel"]
               for p in plikter)
    mva = next(p for p in plikter if "1. termin 2027" in p["tittel"])
    assert mva["frist"].startswith("2027-04-12")
    assert "§ 8-3-10" in mva["kilde"]

    # 3. Et nytt trykk legger ikke til noe.
    r = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgnummer": "923609016", "orgform": "AS", "mva": True,
        "ansatte": True, "kilde": "brreg"})
    assert r.json()["nye"] == 0
    assert len(klient.get("/v1/plikt", cookies=c).json()["plikter"]) == len(
        plikter)

    # … men en ny frist i katalogen kommer med. Telleren måles som ØKNING:
    # frister mellom `fast_dag` og den ekte datoen står alt som «nye» på
    # flaten uten at basen legger dem inn (se over).
    for_ = klient.get("/v1/lovfrister", cookies=c).json()["nye_i_katalogen"]
    ec, eh = _eier()
    r = klient.post("/v1/plattform/pliktkatalog/frist", cookies=ec,
                    headers=eh, json={"nokkel": "mva_termin",
                                      "periode": "6. termin 2027",
                                      "frist": "2027-12-20"})
    assert r.status_code == 200, r.text
    assert klient.get("/v1/lovfrister", cookies=c).json()[
        "nye_i_katalogen"] == for_ + 1
    r = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgnummer": "923609016", "orgform": "AS", "mva": True,
        "ansatte": True, "kilde": "brreg"})
    assert r.json()["nye"] == 1


@pg
def test_et_enk_uten_mva_og_ansatte(klient, fast_dag, ren_katalog):
    _t, c, h = _kunde()
    r = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "ENK", "mva": False, "ansatte": False})
    assert r.status_code == 200, r.text
    nokler = {f["nokkel"] for f in r.json()["frister"]}
    assert nokler == {"forskuddsskatt_enk", "skattemelding_enk"}, nokler
    for kropp in ({"orgform": "x", "mva": False, "ansatte": False},
                  {"orgform": "ENK", "mva": "ja", "ansatte": False},
                  {"orgform": "ENK", "mva": False, "ansatte": False,
                   "orgnummer": "12"}):
        assert klient.post("/v1/lovfrister", cookies=c, headers=h,
                           json=kropp).status_code == 400, kropp


def _eier():
    from api import sesjon as sesjonmodul
    bid = _bruker("lovf-eier", plattformeier=True)
    cookie, csrf = _browsersesjon(bid)
    return {sesjonmodul.C_SESJON: cookie}, {"x-disponit-csrf": csrf}


@pg
def test_katalogen_er_plattformeierens(klient, ren_katalog):
    from api import sesjon as sesjonmodul
    ec, eh = _eier()
    r = klient.post("/v1/plattform/pliktkatalog/mal", cookies=ec, headers=eh,
                    json={"nokkel": "mva_aarlig", "tittel": "MVA årstermin",
                          "myndighet": "skatteetaten",
                          "hjemmel": "Skatteforvaltningsforskriften",
                          "kilde_url": "https://www.skatteetaten.no/",
                          "orgformer": [], "krever_mva": True,
                          "krever_ansatte": False, "aktiv": False})
    assert r.status_code == 200, r.text
    mal = next(m for m in r.json()["maler"] if m["nokkel"] == "mva_aarlig")
    assert mal["aktiv"] is False and mal["frister"] == []
    for kropp in ({"nokkel": "X", "tittel": "t"},
                  {**{"nokkel": "abc_d", "tittel": "t", "hjemmel": "h",
                      "myndighet": "skatteetaten"},
                   "kilde_url": "http://usikker.example"}):
        assert klient.post("/v1/plattform/pliktkatalog/mal", cookies=ec,
                           headers=eh, json=kropp).status_code == 400
    r = klient.post("/v1/plattform/pliktkatalog/frist/slett", cookies=ec,
                    headers=eh, json={"nokkel": "arsregnskap",
                                      "frist": "2027-07-31"})
    assert r.status_code == 200
    ars = next(m for m in r.json()["maler"] if m["nokkel"] == "arsregnskap")
    assert ars["frister"] == []

    bid = _bruker("lovf-uten", plattformeier=False)
    cookie, csrf = _browsersesjon(bid)
    for sti in ("/v1/plattform/pliktkatalog/frist",
                "/v1/plattform/pliktkatalog/frist/slett"):
        r = klient.post(sti, cookies={sesjonmodul.C_SESJON: cookie},
                        headers={"x-disponit-csrf": csrf},
                        json={"nokkel": "mva_termin", "periode": "x",
                              "frist": "2027-01-01"})
        assert r.status_code == 403, (sti, r.text)


@pg
def test_plikt_id_er_basens(migrator_lf):
    """Python viser fristene med samme id som basen registrerer dem med."""
    import datetime as dt

    from api.lovfrister import plikt_id
    for tenant, nokkel, frist in (("akme", "mva_termin", dt.date(2027, 4, 12)),
                                  ("t-æøå", "a_melding", dt.date(2026, 12, 7))):
        basens = migrator_lf.execute(
            "SELECT lovfrister_plikt_id(%s,%s,%s)",
            (tenant, nokkel, frist)).fetchone()[0]
        assert plikt_id(tenant, nokkel, frist) == basens
    migrator_lf.rollback()


@pytest.fixture
def migrator_lf():
    from db.pg import koble
    m = koble(DSN)
    yield m
    m.close()


@pg
def test_fristvakten_legger_inn_nye_frister_av_seg_selv(klient, ren_katalog,
                                                         migrator_lf):
    """DRIFTSVEIEN, ikke døra: `evidensreaper.kjor` — samme funksjon
    timeren kaller — legger katalogens nye frist inn hos et firma som
    ALDRI trykker på noe. Uten dette er fristvakten en liste."""
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    r = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False})
    assert r.status_code == 200, r.text
    foer = len(klient.get("/v1/plikt", cookies=c).json()["plikter"])
    assert foer > 0

    # Eieren legger en ny frist i katalogen …
    ec, eh = _eier()
    frist = (datetime.date.today() + datetime.timedelta(days=200)).isoformat()
    assert klient.post("/v1/plattform/pliktkatalog/frist", cookies=ec,
                       headers=eh, json={"nokkel": "mva_termin",
                                         "periode": "Ekstra termin",
                                         "frist": frist}).status_code == 200
    # … og timeren gjør resten.
    rp, _rolle = _reaperkobling()
    try:
        res = evidensreaper.kjor(rp)
        assert not res.lovfrister_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert (tenant, 1) in res.lovfrister, res.lovfrister
        # Samme kjøring igjen: ingenting nytt, og firmaet er ikke for tur.
        assert tenant not in {t for t, _n in evidensreaper.kjor(rp).lovfrister}
    finally:
        rp.close()
    plikter = klient.get("/v1/plikt", cookies=c).json()["plikter"]
    assert len(plikter) == foer + 1
    assert any("Ekstra termin" in p["tittel"] for p in plikter)


# ---------------------------------------------------------------------------
# 239: egne frister og kalenderlenken
# ---------------------------------------------------------------------------

def _idem(h):
    return {**h, "Idempotency-Key": secrets.token_hex(16)}


@pg
def test_egen_frist_staar_sammen_med_de_lovpaalagte(klient, fast_dag,
                                                    ren_katalog):
    _t, c, h = _kunde()
    # Uten profil: en egen frist virker likevel — hun trenger ikke et
    # org.nr. for å huske leieavtalen.
    r = klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                    json={"tittel": "Leieavtale lokaler – si opp eller forny",
                          "frist": "2027-03-01", "gjentakelse": "aarlig",
                          "notat": "Avtale med Gårdeier AS, punkt 7"})
    assert r.status_code == 200, r.text
    egne = [f for f in r.json()["frister"] if f["egen"]]
    assert len(egne) == 1
    assert egne[0]["frist"] == "2027-03-01", "fristen er en Oslo-dato"
    assert egne[0]["gjentakelse"] == "aarlig"
    assert egne[0]["hjemmel"] == "Avtale med Gårdeier AS, punkt 7"

    # Med profil: i samme liste, sortert på dato, og de lovpålagte er
    # IKKE «egne».
    r = klient.post("/v1/lovfrister", cookies=c, headers=_idem(h), json={
        "orgform": "ENK", "mva": False, "ansatte": False})
    frister = r.json()["frister"]
    assert [f["frist"] for f in frister] == sorted(f["frist"] for f in frister)
    assert sum(1 for f in frister if f["egen"]) == 1
    assert any(not f["egen"] and f["nokkel"] == "skattemelding_enk"
               for f in frister)

    for kropp in ({"tittel": "", "frist": "2027-03-01"},
                  {"tittel": "x", "frist": "i morgen"},
                  {"tittel": "x", "frist": "2027-03-01",
                   "gjentakelse": "ukentlig"}):
        assert klient.post("/v1/lovfrister/egen", cookies=c,
                           headers=_idem(h), json=kropp).status_code == 400


@pg
def test_kalenderlenken_er_noekkelen_og_kan_byttes(klient, fast_dag,
                                                   ren_katalog):
    from db.pg import koble
    tenant, c, h = _kunde()
    klient.post("/v1/lovfrister", cookies=c, headers=_idem(h), json={
        "orgform": "AS", "mva": True, "ansatte": False})
    klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                json={"tittel": "Forsikring; fornyes, årlig",
                      "frist": "2027-01-20"})
    assert klient.get("/v1/lovfrister", cookies=c).json()["kalender"] == {
        "aktiv": False, "opprettet": None}

    r = klient.post("/v1/lovfrister/kalender", cookies=c, headers=_idem(h))
    assert r.status_code == 200, r.text
    sti = r.json()["sti"]
    assert sti.startswith("/kalender/") and sti.endswith(".ics")
    assert r.json()["kalender"]["aktiv"] is True
    # BARE HASHEN ER LAGRET.
    from db.pg import sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "kalendertest")
        rad = m.execute("SELECT token_hash FROM firma_kalenderlenke"
                        " WHERE tenant=%s", (tenant,)).fetchone()
        m.rollback()
    finally:
        m.close()
    token = sti[len("/kalender/"):-4]
    assert rad[0] != token and token not in rad[0]

    # Kalenderprogrammet henter UTEN økt.
    k = klient.get(sti)
    assert k.status_code == 200, k.text
    assert k.headers["content-type"].startswith("text/calendar")
    tekst = k.text
    assert tekst.startswith("BEGIN:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20270412" in tekst, "MVA 1. termin 2027"
    assert "SUMMARY:Forsikring\; fornyes\\, årlig" in tekst
    assert "DTSTART;VALUE=DATE:20270120" in tekst
    assert all(len(l.encode("utf-8")) <= 75 for l in tekst.split("\r\n"))

    # En gjettet lenke, og en feilformet, er 404 — likt.
    assert klient.get("/kalender/" + "a" * 43 + ".ics").status_code == 404
    assert klient.get("/kalender/x.ics").status_code == 404
    assert klient.get(sti[:-4]).status_code == 404

    # NY LENKE: den gamle slutter å virke i samme øyeblikk.
    ny = klient.post("/v1/lovfrister/kalender", cookies=c,
                     headers=_idem(h)).json()["sti"]
    assert ny != sti
    assert klient.get(sti).status_code == 404
    assert klient.get(ny).status_code == 200
    # SLÅTT AV: ingenting virker.
    r = klient.post("/v1/lovfrister/kalender/slett", cookies=c,
                    headers=_idem(h))
    assert r.status_code == 200 and r.json()["kalender"]["aktiv"] is False
    assert klient.get(ny).status_code == 404


@pg
def test_kalenderen_viser_bare_firmaets_egne_frister(klient, fast_dag,
                                                     ren_katalog):
    _a, ca, ha = _kunde()
    _b, cb, hb = _kunde()
    klient.post("/v1/lovfrister/egen", cookies=ca, headers=_idem(ha),
                json={"tittel": "Hemmelig avtale A", "frist": "2027-02-02"})
    klient.post("/v1/lovfrister/egen", cookies=cb, headers=_idem(hb),
                json={"tittel": "Avtale B", "frist": "2027-02-03"})
    sti_b = klient.post("/v1/lovfrister/kalender", cookies=cb,
                        headers=_idem(hb)).json()["sti"]
    tekst = klient.get(sti_b).text
    assert "Avtale B" in tekst and "Hemmelig avtale A" not in tekst


# ---------------------------------------------------------------------------
# 240: «Slik gjør du det»
#
# MUTASJONER SOM DREPER DISSE: dropp `plattform_krev_eier` fra
# veiledningsdøra (403-kravet), send veiledningen med for ALLE plikter
# (ENK-kravet), la en halv lenke (tekst uten adresse) slippe gjennom.
# ---------------------------------------------------------------------------

@pg
def test_slik_gjor_du_det_folger_fristen(klient, fast_dag, ren_katalog):
    _tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgnummer": "923609016", "orgform": "AS", "mva": True,
        "ansatte": True, "kilde": "brreg"}).json()
    v = d["veiledning"]
    # Startteksten: hver plikt kunden HAR, og bare dem.
    assert set(v) == {f["nokkel"] for f in d["frister"]}
    assert "forskuddsskatt_enk" not in v
    assert len(v["a_melding"]["steg"]) >= 2
    assert v["a_melding"]["skjema_url"].startswith("https://")
    assert v["generalforsamling"]["skjema_url"] is None

    # Eieren retter teksten i plattformadmin, og kunden ser den nye.
    ec, eh = _eier()
    r = klient.post("/v1/plattform/pliktkatalog/veiledning", cookies=ec,
                    headers=eh, json={
                        "nokkel": "a_melding",
                        "steg": ["  Kjør lønn.  ", "", "Send fra lønnssystemet."],
                        "skjema_navn": "Altinn", "skjema_url":
                            "https://info.altinn.no/"})
    assert r.status_code == 200, r.text
    mal = next(m for m in r.json()["maler"] if m["nokkel"] == "a_melding")
    assert mal["veiledning"] == {
        "steg": ["Kjør lønn.", "Send fra lønnssystemet."],
        "skjema_navn": "Altinn", "skjema_url": "https://info.altinn.no/"}
    assert klient.get("/v1/lovfrister", cookies=c).json()[
        "veiledning"]["a_melding"]["steg"][0] == "Kjør lønn."

    # Tomt = veiledningen fjernes, og knappen forsvinner hos kunden.
    r = klient.post("/v1/plattform/pliktkatalog/veiledning", cookies=ec,
                    headers=eh, json={"nokkel": "a_melding", "steg": []})
    assert r.status_code == 200, r.text
    assert "a_melding" not in klient.get(
        "/v1/lovfrister", cookies=c).json()["veiledning"]


@pg
def test_veiledningen_er_plattformeierens(klient, ren_katalog):
    from api import sesjon as sesjonmodul
    ec, eh = _eier()
    god = {"nokkel": "mva_termin", "steg": ["Send meldingen."]}
    for kropp in ({**god, "steg": ["x"] * 9},
                  {**god, "steg": ["x" * 301]},
                  {**god, "steg": "ikke en liste"},
                  {**god, "skjema_navn": "Bare tekst"},
                  {**god, "skjema_url": "https://bare.adresse.example/"},
                  {**god, "skjema_navn": "n",
                   "skjema_url": "http://usikker.example/"},
                  {**god, "nokkel": "finnes_ikke"}):
        r = klient.post("/v1/plattform/pliktkatalog/veiledning", cookies=ec,
                        headers=eh, json=kropp)
        assert r.status_code == 400, (kropp, r.text)
    bid = _bruker("lovf-veil-uten", plattformeier=False)
    cookie, csrf = _browsersesjon(bid)
    r = klient.post("/v1/plattform/pliktkatalog/veiledning",
                    cookies={sesjonmodul.C_SESJON: cookie},
                    headers={"x-disponit-csrf": csrf}, json=god)
    assert r.status_code == 403, r.text


# ---------------------------------------------------------------------------
# 241: fristene overlever at eieren slutter
#
# MUTASJONER SOM DREPER DISSE: la sveipen svare -1 uten å lete etter en
# administrator (A), flytt også lukkede plikter (B), dropp kravet om at
# den nye eieren er et aktivt medlem (C), la `varsler` kalle en sluttet
# eier aktiv (A).
# ---------------------------------------------------------------------------

def _kollega(tenant, navn="kollega", rolle="admin"):
    """Enda et medlem i firmaet, med sin egen browserøkt."""
    from api import sesjon as sesjonmodul
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "lovfrister")
        bid = m.execute(
            "INSERT INTO brukeridentitet (issuer, sub, profil) VALUES"
            " (%s,%s,%s::jsonb) RETURNING bruker_id",
            ("https://idp.example", f"{tenant}-{navn}",
             '{"visningsnavn": "Kari Kollega"}')).fetchone()[0]
        m.execute("INSERT INTO brukermedlemskap (tenant,bruker_id,roller)"
                  " VALUES (%s,%s,ARRAY[%s])", (tenant, bid, rolle))
        ver = m.execute("SELECT authz_version FROM brukermedlemskap"
                        " WHERE tenant=%s AND bruker_id=%s",
                        (tenant, bid)).fetchone()[0]
        cookie, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        m.execute(
            "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
            " authz_snapshot, csrf_hash, utloper) VALUES"
            " (%s,%s,%s,%s,%s, now() + interval '2 hours')",
            (sesjonmodul._hash(cookie), tenant, bid, ver,
             sesjonmodul._hash(csrf)))
        m.commit()
    finally:
        m.close()
    return {sesjonmodul.C_SESJON: cookie}, {
        "x-disponit-csrf": csrf, "Idempotency-Key": secrets.token_hex(16)}


def _grunnleggeren_slutter(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "lovfrister")
        n = m.execute(
            "UPDATE brukermedlemskap SET aktiv = false WHERE tenant = %s"
            " AND bruker_id = (SELECT bruker_id FROM brukeridentitet"
            "                   WHERE sub = %s)",
            (tenant, f"{tenant}-admin")).rowcount
        assert n == 1
        m.commit()
    finally:
        m.close()


@pg
def test_eieren_slutter_og_fristene_finner_en_ny(klient, ren_katalog):
    """DRIFTSVEIEN: timeren flytter fristene til en aktiv administrator
    når den som satte opp fristvakten, ikke lenger er med."""
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    assert klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).status_code == 200
    aapne = len(klient.get("/v1/plikt", cookies=c).json()["plikter"])
    kc, _kh = _kollega(tenant)
    _grunnleggeren_slutter(tenant)

    # Kollegaen ser det på siden, FØR timeren har gått.
    v = klient.get("/v1/lovfrister", cookies=kc).json()["varsler"]
    assert v["uten_mottaker"] == aapne
    assert [(m["meg"], m["aktiv"], m["antall"]) for m in v["mottakere"]] == [
        (False, False, aapne)]

    # En ny frist i katalogen gjør firmaet til sveipens neste.
    ec, eh = _eier()
    frist = (datetime.date.today() + datetime.timedelta(days=210)).isoformat()
    assert klient.post("/v1/plattform/pliktkatalog/frist", cookies=ec,
                       headers=eh, json={"nokkel": "mva_termin",
                                         "periode": "Ekstra termin",
                                         "frist": frist}).status_code == 200
    rp, _rolle = _reaperkobling()
    try:
        res = evidensreaper.kjor(rp)
        assert not res.lovfrister_feilet
        assert (tenant, 1) in res.lovfrister, res.lovfrister
    finally:
        rp.close()
    v = klient.get("/v1/lovfrister", cookies=kc).json()["varsler"]
    assert v["uten_mottaker"] == 0
    assert [(m["meg"], m["aktiv"], m["antall"]) for m in v["mottakere"]] == [
        (True, True, aapne + 1)]
    assert v["mottakere"][0]["navn"] == "Kari Kollega"


@pg
def test_ingen_aa_gi_fristene_til_staar_over(klient, ren_katalog):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    assert klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).status_code == 200
    # En kollega UTEN administratorrollen er ikke en sveipen velger selv.
    kc, kh = _kollega(tenant, rolle="saksbehandler")
    _grunnleggeren_slutter(tenant)
    ec, eh = _eier()
    frist = (datetime.date.today() + datetime.timedelta(days=211)).isoformat()
    assert klient.post("/v1/plattform/pliktkatalog/frist", cookies=ec,
                       headers=eh, json={"nokkel": "mva_termin",
                                         "periode": "Ekstra termin",
                                         "frist": frist}).status_code == 200
    rp, _rolle = _reaperkobling()
    try:
        res = evidensreaper.kjor(rp)
        assert (tenant, -1) in res.lovfrister, res.lovfrister
    finally:
        rp.close()


@pg
def test_send_varslene_til_meg(klient, ren_katalog, migrator_lf):
    from db.pg import sett_kontekst
    tenant, c, h = _kunde()
    assert klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).status_code == 200
    plikter = klient.get("/v1/plikt", cookies=c).json()["plikter"]
    # Én er levert: den er historie og skal bli hos den som leverte den.
    r = klient.post(f"/v1/plikt/{plikter[0]['plikt_id']}/lukk", cookies=c,
                    headers=_idem(h), json={"kvittering_ref": "AR-1"})
    assert r.status_code == 200, r.text
    kc, kh = _kollega(tenant)
    v = klient.get("/v1/lovfrister", cookies=kc).json()["varsler"]
    assert v["uten_mottaker"] == 0
    assert [(m["meg"], m["aktiv"]) for m in v["mottakere"]] == [(False, True)]

    r = klient.post("/v1/lovfrister/overta", cookies=kc, headers=kh, json={})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["flyttet"] == len(plikter) - 1
    assert [(m["meg"], m["antall"]) for m in d["varsler"]["mottakere"]] == [
        (True, len(plikter) - 1)]
    # Et nytt trykk flytter ingenting.
    assert klient.post("/v1/lovfrister/overta", cookies=kc,
                       headers=_idem(kh), json={}).json()["flyttet"] == 0
    # Grunnleggeren ser at de går til kollegaen — med navn.
    v = klient.get("/v1/lovfrister", cookies=c).json()["varsler"]
    assert [(m["meg"], m["navn"]) for m in v["mottakere"]] == [
        (False, "Kari Kollega")]
    # Evidensen sier hvem som flyttet hva.
    sett_kontekst(migrator_lf, tenant, "sys", "overtatest")
    n = migrator_lf.execute(
        "SELECT count(*) FROM revisjonslogg WHERE tenant = %s"
        " AND handling = 'plikt.eier_byttet'", (tenant,)).fetchone()[0]
    migrator_lf.rollback()
    assert n == len(plikter) - 1


# ---------------------------------------------------------------------------
# 242: plikter etter bransje og ansatte
#
# MUTASJONER SOM DREPER DISSE: dropp næringsleddet i `lovfrister_registrer`
# (elektrikeren får personalliste), la en mal med koder gjelde firmaer
# UTEN kjent kode, sammenlign koden eksakt i stedet for som prefiks.
# ---------------------------------------------------------------------------

def test_naeringskoden_tolkes_fra_enhetsregisteret():
    from api.lovfrister import gjelder, tolk_enhet
    f = tolk_enhet({"organisasjonsform": {"kode": "AS"}, "naeringskode1": {
        "kode": "43.210", "beskrivelse": "Elektrisk installasjonsarbeid"}})
    assert (f["naeringskode"], f["naering_navn"]) == (
        "43.210", "Elektrisk installasjonsarbeid")
    assert tolk_enhet({"naeringskode1": {"kode": "rart"}})["naeringskode"] \
        is None
    mal = {"aktiv": True, "orgformer": [], "krever_mva": False,
           "krever_ansatte": False, "naeringskoder": ["43", "56.1"]}
    profil = {"orgform": "AS", "mva": False, "ansatte": False}
    assert gjelder(mal, {**profil, "naeringskode": "43.210"})
    assert gjelder(mal, {**profil, "naeringskode": "56.101"})
    assert not gjelder(mal, {**profil, "naeringskode": "56.210"})
    assert not gjelder(mal, {**profil, "naeringskode": None})
    assert gjelder({**mal, "naeringskoder": []}, profil)


@pg
def test_bransjen_avgjor_pliktene(klient, fast_dag, ren_katalog):
    def nokler(naering, ansatte):
        _tenant, c, h = _kunde()
        r = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
            "orgform": "AS", "mva": False, "ansatte": ansatte,
            "naeringskode": naering, "naering_navn": "x"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["profil"]["naeringskode"] == naering
        # Det flaten viser, er det basen registrerte — fra den ekte
        # datoen og framover (238; flaten regner her fra `fast_dag`).
        assert all(f["registrert"] for f in d["frister"]
                   if f["frist"] >= _idag().isoformat())
        return {f["nokkel"] for f in d["frister"]}

    elektriker = nokler("43.210", True)
    assert {"hms_kort_bygg", "stoffkartotek", "yrkesskadeforsikring",
            "tjenestepensjon_otp", "feriepenger",
            "hms_gjennomgang"} <= elektriker
    assert not elektriker & {"personalliste", "ik_mat"}

    restaurant = nokler("56.101", False)
    assert {"personalliste", "ik_mat"} <= restaurant
    assert not restaurant & {"hms_kort_bygg", "stoffkartotek",
                             "yrkesskadeforsikring", "feriepenger"}

    ukjent = nokler(None, False)
    assert not ukjent & {"personalliste", "ik_mat", "hms_kort_bygg",
                         "stoffkartotek"}

    _t, c, h = _kunde()
    assert klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": False, "ansatte": False,
        "naeringskode": "bygg"}).status_code == 400


@pg
def test_eieren_styrer_bransjene_i_katalogen(klient, fast_dag, ren_katalog):
    ec, eh = _eier()
    mal = next(m for m in klient.get("/v1/plattform/pliktkatalog",
                                     cookies=ec).json()["maler"]
               if m["nokkel"] == "ik_mat")
    assert mal["naeringskoder"] == ["56"]
    kropp = {k: mal[k] for k in ("nokkel", "tittel", "myndighet", "hjemmel",
                                 "kilde_url", "orgformer", "krever_mva",
                                 "krever_ansatte", "aktiv")}
    r = klient.post("/v1/plattform/pliktkatalog/mal", cookies=ec, headers=eh,
                    json={**kropp, "naeringskoder": ["10", "56", "10"]})
    assert r.status_code == 200, r.text
    assert next(m for m in r.json()["maler"]
                if m["nokkel"] == "ik_mat")["naeringskoder"] == ["10", "56"]
    assert klient.post("/v1/plattform/pliktkatalog/mal", cookies=ec,
                       headers=eh, json={**kropp, "naeringskoder": ["mat"]}
                       ).status_code == 400
    # Bakeriet (10.710) får den nå.
    _t, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": False, "ansatte": False,
        "naeringskode": "10.710"}).json()
    assert "ik_mat" in {f["nokkel"] for f in d["frister"]}


# ---------------------------------------------------------------------------
# 243: ukesbrevet
#
# MUTASJONER SOM DREPER DISSE: dropp ukedagsjekken (brev på en tirsdag),
# send brev uten innhold, dropp `ON CONFLICT` (to brev samme uke), send
# til en eier som har sluttet.
# ---------------------------------------------------------------------------

def _mandag_morgen(uker_fram=1):
    """En mandag kl. 08 norsk tid, minst en uke fram."""
    from zoneinfo import ZoneInfo
    idag = datetime.datetime.now(ZoneInfo("Europe/Oslo")).date()
    mandag = idag + datetime.timedelta(days=(7 - idag.weekday()) % 7
                                       + 7 * uker_fram)
    return datetime.datetime.combine(mandag, datetime.time(8, 0),
                                     tzinfo=ZoneInfo("Europe/Oslo"))


def _brev(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "ukesbrevtest")
        return m.execute(
            "SELECT hendelse, parametre, epost_status FROM varsel"
            " WHERE tenant = %s AND art = 'fristoversikt' ORDER BY id",
            (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
def test_ukesbrevet_kommer_mandag_og_bare_en_gang(klient):
    """DRIFTSVEIEN: `evidensreaper.kjor`, samme funksjon timeren kaller."""
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    mandag = _mandag_morgen()
    tenant, c, h = _kunde()
    for tittel, dager in (("Forsikring fornyes", 3), ("Leieavtale", 10),
                          ("Glemt i fjor", -40), ("Langt fram", 60)):
        r = klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                        json={"tittel": tittel, "frist": (
                            mandag.date() + datetime.timedelta(days=dager)
                        ).isoformat()})
        assert r.status_code == 200, r.text
    # Et firma UTEN noe som forfaller: ikke noe brev.
    stille, c2, h2 = _kunde()
    assert klient.post("/v1/lovfrister/egen", cookies=c2, headers=_idem(h2),
                       json={"tittel": "Langt fram", "frist": (
                           mandag.date() + datetime.timedelta(days=90)
                       ).isoformat()}).status_code == 200

    rp, _rolle = _reaperkobling()
    try:
        # Tirsdag, og mandag kveld: ingenting.
        for naa in (mandag + datetime.timedelta(days=1),
                    mandag + datetime.timedelta(hours=6)):
            res = evidensreaper.kjor(rp, ukesbrev_naa=naa)
            assert not res.ukesbrev_feilet
            assert _brev(tenant) == []
        res = evidensreaper.kjor(rp, ukesbrev_naa=mandag)
        assert not res.ukesbrev_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert res.ukesbrev >= 1
        # Fem minutter senere: samme uke, ingen nye brev til firmaet.
        evidensreaper.kjor(rp, ukesbrev_naa=mandag
                           + datetime.timedelta(minutes=5))
        brev = _brev(tenant)
        assert len(brev) == 1, brev
        hendelse, p, epost = brev[0]
        assert hendelse == mandag.strftime("%G-W%V")
        assert (p["kommer"], p["forfalt"]) == (2, 1)
        assert "Forsikring fornyes" in p["liste"]
        assert "Glemt i fjor" in p["liste"]
        assert "Langt fram" not in p["liste"]
        assert epost == "koet"
        assert _brev(stille) == []
        # Neste mandag: et nytt brev.
        evidensreaper.kjor(rp, ukesbrev_naa=mandag
                           + datetime.timedelta(days=7))
        assert len(_brev(tenant)) == 2
    finally:
        rp.close()


@pg
def test_ukesbrevet_gaar_ikke_til_en_som_har_sluttet(klient):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    mandag = _mandag_morgen(2)
    tenant, c, h = _kunde()
    assert klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                       json={"tittel": "Forsikring", "frist": (
                           mandag.date() + datetime.timedelta(days=2)
                       ).isoformat()}).status_code == 200
    _grunnleggeren_slutter(tenant)
    rp, _rolle = _reaperkobling()
    try:
        evidensreaper.kjor(rp, ukesbrev_naa=mandag)
    finally:
        rp.close()
    assert _brev(tenant) == []


def test_ukesbrevets_tekst_kan_rendres():
    """Senderen rendrer nøkkel + parametre — alle tre plassholderne må
    finnes i teksten, ellers går et halvt brev ut."""
    import json
    import pathlib
    rot = pathlib.Path(__file__).resolve().parents[3]
    for sprak in ("nb", "en"):
        tekst = json.loads((rot / "locales" / f"{sprak}.json").read_text(
            encoding="utf-8"))["varsel.fristoversikt"]
        for felt in ("{kommer}", "{forfalt}", "{liste}"):
            assert felt in tekst, (sprak, felt)


# ---------------------------------------------------------------------------
# 244: hvem gjør hva
#
# MUTASJONER SOM DREPER DISSE: flytt bare dagens frister og glem valget
# (den nye fristen havner hos grunnleggeren), dropp medlemskravet i
# `m21_sett_eier` (en fremmed kan få fristene), flytt også leverte.
# ---------------------------------------------------------------------------

@pg
def test_regnskapsforeren_faar_sine_plikter_ogsaa_de_som_kommer(
        klient, ren_katalog):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).json()
    mva = [f for f in d["frister"] if f["nokkel"] == "mva_termin"]
    andre = [f for f in d["frister"] if f["nokkel"] != "mva_termin"]
    assert mva and andre
    assert d["meg"] and all(f["eier"] == d["meg"] for f in d["frister"])
    # Én MVA-frist er alt levert: den blir hos den som leverte den.
    assert klient.post(f"/v1/plikt/{mva[0]['plikt_id']}/lukk", cookies=c,
                       headers=_idem(h), json={"kvittering_ref": "AR-1"}
                       ).status_code == 200
    kc, kh = _kollega(tenant)
    kari = next(m["bruker_id"] for m in klient.get(
        "/v1/lovfrister", cookies=c).json()["medlemmer"]
        if m["navn"] == "Kari Kollega")

    r = klient.post("/v1/lovfrister/ansvar", cookies=c, headers=_idem(h),
                    json={"nokkel": "mva_termin", "bruker_id": kari})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["flyttet"] == len(mva) - 1
    assert d["ansvar"] == {"mva_termin": kari}
    for f in d["frister"]:
        if f["nokkel"] != "mva_termin":
            assert f["eier"] == d["meg"], f
        elif f["status"] == "apen":
            assert (f["eier"], f["eier_navn"]) == (kari, "Kari Kollega")
        else:
            assert f["eier"] == d["meg"], "en levert frist flyttes ikke"
    # Varslene går nå til to.
    assert sorted(m["antall"] for m in d["varsler"]["mottakere"]) == sorted(
        [len(mva) - 1, len(andre)])

    # En NY MVA-frist i katalogen havner hos Kari — også via timeren.
    ec, eh = _eier()
    frist = (datetime.date.today() + datetime.timedelta(days=220)).isoformat()
    assert klient.post("/v1/plattform/pliktkatalog/frist", cookies=ec,
                       headers=eh, json={"nokkel": "mva_termin",
                                         "periode": "Ekstra termin",
                                         "frist": frist}).status_code == 200
    rp, _rolle = _reaperkobling()
    try:
        assert (tenant, 1) in evidensreaper.kjor(rp).lovfrister
    finally:
        rp.close()
    ny = next(f for f in klient.get("/v1/lovfrister", cookies=c).json()[
        "frister"] if f["periode"] == "Ekstra termin")
    assert ny["eier"] == kari

    # Kari leverer, og grunnleggeren ser HVEM.
    assert klient.post(f"/v1/plikt/{ny['plikt_id']}/lukk", cookies=kc,
                       headers=_idem(kh), json={"kvittering_ref": "AR-2"}
                       ).status_code == 200
    ny = next(f for f in klient.get("/v1/lovfrister", cookies=c).json()[
        "frister"] if f["periode"] == "Ekstra termin")
    assert (ny["status"], ny["levert_av"]) == ("lukket", "Kari Kollega")


@pg
def test_ansvar_gis_bare_til_et_medlem_og_en_kjent_plikt(klient, ren_katalog):
    tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).json()
    # En bruker i et ANNET firma er ikke et medlem her.
    _annet, c2, _h2 = _kunde()
    fremmed = klient.get("/v1/lovfrister", cookies=c2).json()["meg"]
    for kropp in ({"nokkel": "mva_termin", "bruker_id": fremmed},
                  {"nokkel": "finnes_ikke", "bruker_id": d["meg"]},
                  {"nokkel": "mva_termin"},
                  {"bruker_id": d["meg"]},
                  {"nokkel": "mva_termin", "plikt_id": d["frister"][0][
                      "plikt_id"], "bruker_id": d["meg"]},
                  {"plikt_id": "ikke-en-uuid", "bruker_id": d["meg"]}):
        r = klient.post("/v1/lovfrister/ansvar", cookies=c,
                        headers=_idem(h), json=kropp)
        assert r.status_code == 400, (kropp, r.text)
    assert klient.get("/v1/lovfrister", cookies=c).json()["ansvar"] == {}

    # En egen frist flyttes én og én.
    r = klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                    json={"tittel": "Leieavtale", "frist": (
                        datetime.date.today() + datetime.timedelta(days=30)
                    ).isoformat()})
    egen = next(f for f in r.json()["frister"] if f["egen"])
    _kc, _kh = _kollega(tenant)
    kari = next(m["bruker_id"] for m in klient.get(
        "/v1/lovfrister", cookies=c).json()["medlemmer"]
        if m["navn"] == "Kari Kollega")
    r = klient.post("/v1/lovfrister/ansvar", cookies=c, headers=_idem(h),
                    json={"plikt_id": egen["plikt_id"], "bruker_id": kari})
    assert r.status_code == 200 and r.json()["flyttet"] == 1, r.text
    assert next(f for f in r.json()["frister"]
                if f["egen"])["eier_navn"] == "Kari Kollega"
    # «Send varslene til meg» tar alt tilbake — også fordelingen.
    assert klient.post("/v1/lovfrister/ansvar", cookies=c, headers=_idem(h),
                       json={"nokkel": "mva_termin", "bruker_id": kari}
                       ).status_code == 200
    d = klient.post("/v1/lovfrister/overta", cookies=c, headers=_idem(h),
                    json={}).json()
    assert d["ansvar"] == {}
    assert all(f["eier"] == d["meg"] for f in d["frister"]
               if f["status"] == "apen")


# ---------------------------------------------------------------------------
# Årsrapporten
#
# MUTASJONER SOM DREPER DISSE: kall en frist levert etter fristen «levert»,
# ta med et annet års frister, vis kvitteringen på en frist som ikke er
# levert, la et annet firmas frister komme med.
# ---------------------------------------------------------------------------

@pg
def test_aarsrapporten_sier_hva_som_skjedde_med_hver_frist(klient,
                                                            monkeypatch):
    from api import lovfrister
    idag = _idag()
    tenant, c, h = _kunde()
    _annet, c2, h2 = _kunde()

    def egen(tittel, dager, cc=c, hh=h):
        r = klient.post("/v1/lovfrister/egen", cookies=cc, headers=_idem(hh),
                        json={"tittel": tittel, "frist": (
                            idag + datetime.timedelta(days=dager)).isoformat()})
        assert r.status_code == 200, r.text
        return next(f["plikt_id"] for f in r.json()["frister"]
                    if f["tittel"] == tittel)

    i_tide = egen("Levert i tide", 5)
    for_sent = egen("Levert for sent", -3)
    egen("Glemt", -2)
    egen("Kommer", 20)
    fjernet = egen("Gjelder ikke lenger", 9)
    egen("Naboens", 4, c2, h2)
    for pid, ref in ((i_tide, "AR-100"), (for_sent, "AR-101")):
        assert klient.post(f"/v1/plikt/{pid}/lukk", cookies=c,
                           headers=_idem(h), json={"kvittering_ref": ref}
                           ).status_code == 200
    assert klient.post(f"/v1/plikt/{fjernet}/bortfall", cookies=c,
                       headers=_idem(h), json={"begrunnelse": "Solgt"}
                       ).status_code == 200

    # Alle fristene ligger innen ±20 dager: mål året de fleste havner i.
    r = klient.get("/v1/lovfrister/rapport", cookies=c)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["aar"] == idag.year and idag.year in d["aar_valg"]
    rader = {}
    for aar in d["aar_valg"]:
        for x in klient.get(f"/v1/lovfrister/rapport?aar={aar}",
                            cookies=c).json()["rader"]:
            assert x["frist"].startswith(str(aar))
            rader[x["tittel"]] = x
    assert set(rader) == {"Levert i tide", "Levert for sent", "Glemt",
                          "Kommer", "Gjelder ikke lenger"}
    assert rader["Levert i tide"]["utfall"] == "levert"
    assert rader["Levert i tide"]["kvittering_ref"] == "AR-100"
    assert rader["Levert i tide"]["levert"] == idag.isoformat()
    assert rader["Levert for sent"]["utfall"] == "levert_sent"
    assert rader["Glemt"]["utfall"] == "forfalt"
    assert rader["Glemt"]["kvittering_ref"] is None
    assert rader["Kommer"]["utfall"] == "apen"
    assert rader["Gjelder ikke lenger"]["utfall"] == "bortfalt"
    assert rader["Gjelder ikke lenger"]["begrunnelse"] == "Solgt"
    # Tallene er radene, talt.
    for aar in d["aar_valg"]:
        x = klient.get(f"/v1/lovfrister/rapport?aar={aar}", cookies=c).json()
        assert sum(x["tall"].values()) == len(x["rader"])
    # Et år uten frister, og et som ikke er et år: inneværende år.
    assert klient.get("/v1/lovfrister/rapport?aar=1999",
                      cookies=c).json()["aar"] == idag.year
    assert klient.get("/v1/lovfrister/rapport?aar=abc",
                      cookies=c).json()["aar"] == idag.year
    assert klient.get("/v1/lovfrister/rapport").status_code == 401


# ---------------------------------------------------------------------------
# 245: regnskapsføreren
#
# MUTASJONER SOM DREPER DISSE: gi rollen `decisions:read` (hun når
# beslutningene), la `/v1/lovfrister/levert` kreve `bestilling:opprett`
# (hun kan ikke levere), la `/v1/lovfrister/egen` kreve `frist:lever` (hun
# kan styre), dropp raden i `rolle_scope` (invitasjonen avviser rollen).
# ---------------------------------------------------------------------------

def test_regnskapsforeren_har_bare_fristscopene():
    from api.autorisasjon import ROLLE_TIL_SCOPES
    assert ROLLE_TIL_SCOPES["regnskapsforer"] == {
        "firma:blimed", "frist:read", "frist:lever"}
    # Alle som leste fristene før, leser dem fortsatt.
    for rolle, scopes in ROLLE_TIL_SCOPES.items():
        if "decisions:read" in scopes:
            assert "frist:read" in scopes, rolle
    assert {r for r, s in ROLLE_TIL_SCOPES.items()
            if "frist:lever" in s} == {"admin", "regnskapsforer"}


@pg
def test_regnskapsforeren_leverer_men_styrer_ikke(klient, ren_katalog):
    tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).json()
    frist = d["frister"][0]
    rc, rh = _kollega(tenant, navn="regnskap", rolle="regnskapsforer")

    # Hun LESER fristene og årsrapporten …
    r = klient.get("/v1/lovfrister", cookies=rc)
    assert r.status_code == 200, r.text
    assert len(r.json()["frister"]) == len(d["frister"])
    assert klient.get("/v1/lovfrister/rapport", cookies=rc).status_code == 200
    # … og LEVERER.
    r = klient.post("/v1/lovfrister/levert", cookies=rc, headers=_idem(rh),
                    json={"plikt_id": frist["plikt_id"],
                          "kvittering_ref": "AR-777"})
    assert r.status_code == 200, r.text
    levert = next(f for f in r.json()["frister"]
                  if f["plikt_id"] == frist["plikt_id"])
    assert (levert["status"], levert["levert_av"]) == ("lukket",
                                                       "Kari Kollega")
    # Uten kvittering nekter basen, som for alle andre.
    assert klient.post("/v1/lovfrister/levert", cookies=rc,
                       headers=_idem(rh), json={
                           "plikt_id": d["frister"][1]["plikt_id"],
                           "kvittering_ref": "  "}).status_code in (400, 409)

    # Hun STYRER ikke fristvakten, og ser ikke resten av firmaet.
    for metode, sti, kropp in (
            ("post", "/v1/lovfrister/egen",
             {"tittel": "x", "frist": "2099-01-01"}),
            ("post", "/v1/lovfrister",
             {"orgform": "AS", "mva": False, "ansatte": False}),
            ("post", "/v1/lovfrister/overta", {}),
            ("post", "/v1/lovfrister/ansvar",
             {"nokkel": "mva_termin", "bruker_id": d["meg"]}),
            ("post", "/v1/lovfrister/kalender", {}),
            ("post", f"/v1/plikt/{d['frister'][1]['plikt_id']}/bortfall",
             {"begrunnelse": "x"}),
            ("get", "/v1/plikt", None),
            ("get", "/v1/firma/medlemmer", None),
            ("get", "/v1/firma/status", None)):
        if metode == "get":
            r = klient.get(sti, cookies=rc)
        else:
            r = klient.post(sti, cookies=rc, headers=_idem(rh), json=kropp)
        assert r.status_code == 403, (sti, r.status_code, r.text)

    # Administratoren leverer gjennom samme rute.
    assert klient.post("/v1/lovfrister/levert", cookies=c, headers=_idem(h),
                       json={"plikt_id": d["frister"][1]["plikt_id"],
                             "kvittering_ref": "AR-778"}).status_code == 200


@pg
def test_administratoren_kan_invitere_en_regnskapsforer(klient):
    _tenant, c, h = _kunde()
    r = klient.post("/v1/invitasjoner", cookies=c, headers=_idem(h),
                    json={"roller": ["regnskapsforer"]})
    assert r.status_code in (200, 201), r.text


# ---------------------------------------------------------------------------
# 247: firma under oppstart
#
# MUTASJONER SOM DREPER DISSE: gi et enkeltpersonforetak aksjeselskapets
# steg, legg stegene inn på nytt ved neste trykk, vis et steg som en
# navnløs «egen frist», la stegene komme uten at kunden krysset av.
# ---------------------------------------------------------------------------

@pytest.fixture
def rene_oppstartssteg():
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        rader = m.execute("SELECT * FROM plattform_oppstartssteg").fetchall()
        m.rollback()
        yield
        m.execute("DELETE FROM plattform_oppstartssteg")
        for r in rader:
            m.execute("INSERT INTO plattform_oppstartssteg VALUES ("
                      + ",".join(["%s"] * len(r)) + ")", r)
        m.commit()
    finally:
        m.close()


@pg
def test_oppstart_id_er_basens(migrator_lf):
    from api.lovfrister import oppstart_id
    for tenant, nokkel in (("akme", "registrering"), ("t-æøå", "stiftelse")):
        basens = migrator_lf.execute(
            "SELECT lovfrister_oppstart_id(%s,%s)",
            (tenant, nokkel)).fetchone()[0]
        assert oppstart_id(tenant, nokkel) == basens
    migrator_lf.rollback()


@pg
def test_firma_under_oppstart_faar_stegene_i_rekkefolge(klient, ren_katalog,
                                                        rene_oppstartssteg):
    idag = _idag()
    _tenant, c, h = _kunde()
    kropp = {"orgform": "AS", "mva": False, "ansatte": False,
             "naeringskode": "43"}
    # Uten krysset: ingen oppstartssteg.
    d = klient.post("/v1/lovfrister", cookies=c, headers=h,
                    json=kropp).json()
    assert d["profil"]["oppstart"] is False
    assert not [f for f in d["frister"] if f.get("oppstart")]
    foer = len(d["frister"])

    d = klient.post("/v1/lovfrister", cookies=c, headers=_idem(h),
                    json={**kropp, "oppstart": True}).json()
    steg = [f for f in d["frister"] if f.get("oppstart")]
    assert d["profil"]["oppstart"] is True
    assert d["nye"] == len(steg) == 7
    assert len(d["frister"]) == foer + 7
    assert [f["nokkel"] for f in steg][:3] == [
        "oppstart.stiftelse", "oppstart.aksjekapital",
        "oppstart.registrering"]
    forste = steg[0]
    assert forste["frist"] == (idag + datetime.timedelta(days=7)).isoformat()
    assert forste["egen"] is False and forste["hjemmel"] == "Aksjeloven § 2-1"
    assert forste["kilde_url"].startswith("https://")
    # Hvert steg har sin forklaring.
    for f in steg:
        v = d["veiledning"][f["nokkel"]]
        assert v["steg"] and v["skjema_url"].startswith("https://"), f
    # Et nytt trykk legger ikke til noe.
    d2 = klient.post("/v1/lovfrister", cookies=c, headers=_idem(h),
                     json={**kropp, "oppstart": True}).json()
    assert d2["nye"] == 0 and len(d2["frister"]) == len(d["frister"])
    # Stegene står i kalenderen og kan fjernes som ikke aktuelle.
    r = klient.post(f"/v1/plikt/{steg[-1]['plikt_id']}/bortfall", cookies=c,
                    headers=_idem(h), json={"begrunnelse": "Ikke aktuelt"})
    assert r.status_code == 200, r.text
    # Krysset av igjen: flagget slås av, stegene som står, blir stående.
    d3 = klient.post("/v1/lovfrister", cookies=c, headers=_idem(h),
                     json={**kropp, "oppstart": False}).json()
    assert d3["profil"]["oppstart"] is False
    assert len([f for f in d3["frister"] if f.get("oppstart")]) == 6

    # Et enkeltpersonforetak får ikke aksjeselskapets steg.
    _t2, c2, h2 = _kunde()
    enk = klient.post("/v1/lovfrister", cookies=c2, headers=h2, json={
        "orgform": "ENK", "mva": False, "ansatte": False,
        "oppstart": True}).json()
    nokler = {f["nokkel"] for f in enk["frister"] if f.get("oppstart")}
    assert nokler == {"oppstart.registrering", "oppstart.regnskap",
                      "oppstart.ansettelse", "oppstart.mva_grense"}


@pg
def test_oppstartsstegene_er_plattformeierens(klient, rene_oppstartssteg):
    from api import sesjon as sesjonmodul
    ec, eh = _eier()
    steg = klient.get("/v1/plattform/oppstartssteg",
                      cookies=ec).json()["steg"]
    assert [s["nokkel"] for s in steg][0] == "stiftelse"
    reg = next(s for s in steg if s["nokkel"] == "registrering")
    r = klient.post("/v1/plattform/oppstartssteg", cookies=ec, headers=eh,
                    json={**reg, "dager": 3, "steg": [" Først. ", "", "Så."]})
    assert r.status_code == 200, r.text
    ny = r.json()["steg"]
    assert ny[0]["nokkel"] == "registrering", "rekkefølgen følger dagene"
    assert ny[0]["steg"] == ["Først.", "Så."]
    for feil in ({"dager": 0}, {"dager": 366}, {"dager": True},
                 {"skjema_url": "http://usikker.example/"},
                 {"steg": ["x"] * 9}, {"nokkel": "X"}, {"tittel": " "},
                 {"orgformer": ["aksjeselskap"]}):
        assert klient.post("/v1/plattform/oppstartssteg", cookies=ec,
                           headers=eh, json={**reg, **feil}
                           ).status_code == 400, feil
    # Et nytt firma får eierens utgave.
    _t, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": False, "ansatte": False,
        "oppstart": True}).json()
    forste = [f for f in d["frister"] if f.get("oppstart")][0]
    assert forste["nokkel"] == "oppstart.registrering"
    assert d["veiledning"]["oppstart.registrering"]["steg"] == [
        "Først.", "Så."]
    bid = _bruker("lovf-oppstart-uten", plattformeier=False)
    cookie, csrf = _browsersesjon(bid)
    assert klient.post("/v1/plattform/oppstartssteg",
                       cookies={sesjonmodul.C_SESJON: cookie},
                       headers={"x-disponit-csrf": csrf}, json=reg
                       ).status_code == 403


# ---------------------------------------------------------------------------
# 248: kvitteringen som fil
#
# MUTASJONER SOM DREPER DISSE: stol på filnavnet for typen (et skript som
# heter .pdf slipper inn), server fila med sin egen innholdstype (rendres
# på appens origin), dropp sjekken av at fristen er firmaets (et annet
# firmas id tas imot), la en leser laste opp.
# ---------------------------------------------------------------------------

def _b64(b: bytes) -> str:
    import base64
    return base64.b64encode(b).decode("ascii")


PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


@pg
def test_kvitteringen_legges_ved_og_lastes_ned(klient, ren_katalog):
    tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).json()
    pid = d["frister"][0]["plikt_id"]
    assert d["frister"][0]["vedlegg"] is None
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c).status_code == 404
    assert klient.post("/v1/lovfrister/levert", cookies=c, headers=_idem(h),
                       json={"plikt_id": pid, "kvittering_ref": "AR-1"}
                       ).status_code == 200
    r = klient.post("/v1/lovfrister/kvittering", cookies=c, headers=_idem(h),
                    json={"plikt_id": pid,
                          "filnavn": "C:\\fakepath\\Kvittering æøå <1>.pdf",
                          "innhold_b64": _b64(PDF)})
    assert r.status_code == 200, r.text
    v = next(f for f in r.json()["frister"] if f["plikt_id"] == pid)["vedlegg"]
    assert v["storrelse"] == len(PDF)
    assert "/" not in v["filnavn"] and "<" not in v["filnavn"]
    assert v["filnavn"].endswith(".pdf")

    r = klient.get(f"/v1/lovfrister/kvittering/{pid}", cookies=c)
    assert r.status_code == 200 and r.content == PDF
    # ALLTID nedlasting, aldri rendring.
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment;")
    assert r.headers["x-content-type-options"] == "nosniff"
    # Årsrapporten sier at vedlegget finnes.
    rader = klient.get("/v1/lovfrister/rapport?aar="
                       + d["frister"][0]["frist"][:4], cookies=c).json()["rader"]
    assert next(x for x in rader if x["plikt_id"] == pid)["vedlegg"][
        "filnavn"] == v["filnavn"]

    # Typen leses av INNHOLDET.
    for navn, innhold in (("skript.pdf", b"<script>alert(1)</script>"),
                          ("tom.pdf", b""),
                          ("stor.pdf", b"%PDF-" + b"x" * 190_000)):
        r = klient.post("/v1/lovfrister/kvittering", cookies=c,
                        headers=_idem(h), json={
                            "plikt_id": pid, "filnavn": navn,
                            "innhold_b64": _b64(innhold)})
        assert r.status_code in (400, 413), (navn, r.status_code)
    assert klient.post("/v1/lovfrister/kvittering", cookies=c,
                       headers=_idem(h), json={
                           "plikt_id": pid, "filnavn": "x.pdf",
                           "innhold_b64": "ikke base64 !!"}
                       ).status_code == 400
    # Fila som sto, står fortsatt.
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c).content == PDF
    # PNG tas imot, og erstatter.
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    assert klient.post("/v1/lovfrister/kvittering", cookies=c,
                       headers=_idem(h), json={
                           "plikt_id": pid, "filnavn": "skjerm.png",
                           "innhold_b64": _b64(png)}).status_code == 200
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c).content == png


@pg
def test_kvitteringen_er_firmaets_egen(klient, ren_katalog):
    tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).json()
    pid = d["frister"][0]["plikt_id"]
    assert klient.post("/v1/lovfrister/kvittering", cookies=c,
                       headers=_idem(h), json={
                           "plikt_id": pid, "filnavn": "k.pdf",
                           "innhold_b64": _b64(PDF)}).status_code == 200
    # Et ANNET firma: verken lesing eller skriving på denne id-en.
    _annet, c2, h2 = _kunde()
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c2).status_code == 404
    assert klient.post("/v1/lovfrister/kvittering", cookies=c2,
                       headers=_idem(h2), json={
                           "plikt_id": pid, "filnavn": "k.pdf",
                           "innhold_b64": _b64(PDF)}).status_code == 404
    # Regnskapsføreren kan legge ved og laste ned; en leser bare laste ned.
    rc, rh = _kollega(tenant, navn="regnskap", rolle="regnskapsforer")
    assert klient.post("/v1/lovfrister/kvittering", cookies=rc,
                       headers=_idem(rh), json={
                           "plikt_id": pid, "filnavn": "ny.pdf",
                           "innhold_b64": _b64(PDF)}).status_code == 200
    lc, lh = _kollega(tenant, navn="leser", rolle="leser")
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=lc).status_code == 200
    assert klient.post("/v1/lovfrister/kvittering", cookies=lc,
                       headers=_idem(lh), json={
                           "plikt_id": pid, "filnavn": "k.pdf",
                           "innhold_b64": _b64(PDF)}).status_code == 403
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}").status_code == 401


# ---------------------------------------------------------------------------
# 249: forfalt uten å være levert, og ukesbrevet av/på
#
# MUTASJONER SOM DREPER DISSE: varsle bare den ansvarlige (eieren får ikke
# vite det), varsle om en frist som er levert, dropp `ON CONFLICT` (ett
# varsel per kjøring), la sveipen gå om natten, les ikke firmaets valg i
# ukesbrevsveipen.
# ---------------------------------------------------------------------------

def _varsler(tenant, art):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "varseltest")
        return m.execute(
            "SELECT v.bruker_id, v.parametre, b.sub FROM varsel v"
            " JOIN brukeridentitet b ON b.bruker_id = v.bruker_id"
            " WHERE v.tenant = %s AND v.art = %s ORDER BY v.id",
            (tenant, art)).fetchall()
    finally:
        m.rollback()
        m.close()


def _klokka(time, dager=0):
    from zoneinfo import ZoneInfo
    idag = datetime.datetime.now(ZoneInfo("Europe/Oslo")).date()
    return datetime.datetime.combine(
        idag + datetime.timedelta(days=dager), datetime.time(time, 0),
        tzinfo=ZoneInfo("Europe/Oslo"))


@pg
def test_forfalt_frist_varsler_eieren_og_den_ansvarlige(klient):
    """DRIFTSVEIEN: `evidensreaper.kjor`, samme funksjon timeren kaller."""
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    idag = _idag()
    tenant, c, h = _kunde()

    def egen(tittel, dager):
        r = klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                        json={"tittel": tittel, "frist": (
                            idag + datetime.timedelta(days=dager)).isoformat()})
        assert r.status_code == 200, r.text
        return next(f["plikt_id"] for f in r.json()["frister"]
                    if f["tittel"] == tittel)

    glemt = egen("Glemt i går", -1)
    levert = egen("Levert i tide", -2)
    egen("Gammel", -30)
    egen("Kommer", 3)
    assert klient.post("/v1/lovfrister/levert", cookies=c, headers=_idem(h),
                       json={"plikt_id": levert, "kvittering_ref": "AR-1"}
                       ).status_code == 200
    # Regnskapsføreren har ansvaret for den glemte.
    rc, rh = _kollega(tenant, navn="regnskap", rolle="regnskapsforer")
    kari = next(m["bruker_id"] for m in klient.get(
        "/v1/lovfrister", cookies=c).json()["medlemmer"]
        if m["navn"] == "Kari Kollega")
    assert klient.post("/v1/lovfrister/ansvar", cookies=c, headers=_idem(h),
                       json={"plikt_id": glemt, "bruker_id": kari}
                       ).status_code == 200

    rp, _rolle = _reaperkobling()
    try:
        # Om natten: ingenting.
        res = evidensreaper.kjor(rp, forfalt_naa=_klokka(3))
        assert not res.forfalt_feilet
        assert _varsler(tenant, "frist_forfalt") == []
        res = evidensreaper.kjor(rp, forfalt_naa=_klokka(9))
        assert not res.forfalt_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert res.forfalt >= 2
        evidensreaper.kjor(rp, forfalt_naa=_klokka(10))
    finally:
        rp.close()
    v = _varsler(tenant, "frist_forfalt")
    # Én frist, to mottakere: eieren (admin) og den ansvarlige. Ikke den
    # leverte, ikke den som er en måned gammel, ikke den som kommer.
    assert {p["tittel"] for _b, p, _s in v} == {"Glemt i går"}
    assert sorted(s for _b, _p, s in v) == sorted(
        [f"{tenant}-admin", f"{tenant}-regnskap"])
    assert v[0][1]["ansvarlig"] == "Kari Kollega"
    assert v[0][1]["frist"] == (
        idag - datetime.timedelta(days=1)).strftime("%d.%m.%Y")

    # Regnskapsføreren ser varselet sitt på Frister-siden.
    mine = klient.get("/v1/lovfrister", cookies=rc).json()["mine_varsler"]
    assert [m["art"] for m in mine] == ["frist_forfalt"]
    assert mine[0]["tekstnokkel"] == "varsel.frist_forfalt"
    assert mine[0]["parametre"]["tittel"] == "Glemt i går"


@pg
def test_firmaet_slaar_av_ukesbrevet(klient):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    mandag = _mandag_morgen(3)
    tenant, c, h = _kunde()
    assert klient.post("/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                       json={"tittel": "Forsikring", "frist": (
                           mandag.date() + datetime.timedelta(days=2)
                       ).isoformat()}).status_code == 200
    assert klient.get("/v1/lovfrister", cookies=c).json()["ukesbrev"] is True
    r = klient.post("/v1/lovfrister/ukesbrev", cookies=c, headers=_idem(h),
                    json={"paa": False})
    assert r.status_code == 200 and r.json()["ukesbrev"] is False, r.text
    assert klient.post("/v1/lovfrister/ukesbrev", cookies=c,
                       headers=_idem(h), json={"paa": "nei"}
                       ).status_code == 400
    rc, rh = _kollega(tenant, navn="regnskap", rolle="regnskapsforer")
    assert klient.post("/v1/lovfrister/ukesbrev", cookies=rc,
                       headers=_idem(rh), json={"paa": True}
                       ).status_code == 403
    rp, _rolle = _reaperkobling()
    try:
        evidensreaper.kjor(rp, ukesbrev_naa=mandag)
        assert _brev(tenant) == []
        assert klient.post("/v1/lovfrister/ukesbrev", cookies=c,
                           headers=_idem(h), json={"paa": True}
                           ).status_code == 200
        evidensreaper.kjor(rp, ukesbrev_naa=mandag)
        assert len(_brev(tenant)) == 1
    finally:
        rp.close()


def test_forfaltvarselets_tekst_kan_rendres():
    import json
    import pathlib
    rot = pathlib.Path(__file__).resolve().parents[3]
    for sprak in ("nb", "en"):
        tekst = json.loads((rot / "locales" / f"{sprak}.json").read_text(
            encoding="utf-8"))["varsel.frist_forfalt"]
        for felt in ("{tittel}", "{frist}", "{ansvarlig}"):
            assert felt in tekst, (sprak, felt)


# ---------------------------------------------------------------------------
# 250: større kvitteringer, i deler
#
# MUTASJONER SOM DREPER DISSE: sett sammen delene i den rekkefølgen de kom
# (ikke etter nr), godta en ufullstendig opplasting, la delene ligge igjen
# etter sammensetting, stol på første del for typen uten å dømme den
# ferdige fila.
# ---------------------------------------------------------------------------

@pg
def test_stor_kvittering_sendes_i_deler(klient, ren_katalog):
    tenant, c, h = _kunde()
    d = klient.post("/v1/lovfrister", cookies=c, headers=h, json={
        "orgform": "AS", "mva": True, "ansatte": False}).json()
    pid = d["frister"][0]["plikt_id"]
    # 400 000 byte JPEG-lignende innhold: tre deler.
    fil = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 1562 + b"slutt"
    deler = [fil[i:i + 150_000] for i in range(0, len(fil), 150_000)]
    assert len(deler) == 3
    opp = secrets.token_hex(16)

    def del_(nr, innhold, opplasting=opp, plikt=pid, cc=c, hh=h):
        return klient.post("/v1/lovfrister/kvittering/del", cookies=cc,
                           headers=_idem(hh), json={
                               "plikt_id": plikt, "opplasting": opplasting,
                               "nr": nr, "innhold_b64": _b64(innhold)})

    def fullfor(antall, opplasting=opp):
        return klient.post("/v1/lovfrister/kvittering/fullfor", cookies=c,
                           headers=_idem(h), json={
                               "plikt_id": pid, "opplasting": opplasting,
                               "antall": antall, "filnavn": "bilde.jpg"})

    # Delene kommer i FEIL rekkefølge; nummeret avgjør.
    for nr in (2, 0):
        assert del_(nr, deler[nr]).status_code == 200
    # Ufullstendig: nektes, og ingenting er lagret.
    assert fullfor(3).status_code == 400
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c).status_code == 404
    assert del_(1, deler[1]).status_code == 200
    # Feil antall nektes også.
    assert fullfor(2).status_code == 400
    r = fullfor(3)
    assert r.status_code == 200, r.text
    v = next(f for f in r.json()["frister"] if f["plikt_id"] == pid)["vedlegg"]
    assert (v["filnavn"], v["storrelse"]) == ("bilde.jpg", len(fil))
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c).content == fil
    # Delene er ryddet: samme opplasting kan ikke fullføres en gang til.
    assert fullfor(3).status_code == 400

    # Feil type avvises på første del …
    assert del_(0, b"<html>ikke en kvittering</html>",
                opplasting=secrets.token_hex(16)).status_code == 400
    # … og den ferdige fila dømmes også: første del mangler signaturen
    # fordi den ble sendt som del 1.
    lur = secrets.token_hex(16)
    assert del_(1, b"\xff\xd8\xff" + b"x" * 50, opplasting=lur
                ).status_code == 200
    assert klient.post("/v1/lovfrister/kvittering/fullfor", cookies=c,
                       headers=_idem(h), json={
                           "plikt_id": pid, "opplasting": lur, "antall": 1,
                           "filnavn": "x.jpg"}).status_code == 400
    for kropp in ({"nr": 30}, {"nr": -1}, {"opplasting": "kort"},
                  {"innhold_b64": ""}):
        assert klient.post("/v1/lovfrister/kvittering/del", cookies=c,
                           headers=_idem(h), json={
                               "plikt_id": pid, "opplasting": opp, "nr": 0,
                               "innhold_b64": _b64(deler[0]), **kropp}
                           ).status_code == 400, kropp
    # Et annet firma kan ikke legge deler på denne fristen, og en leser
    # kan ikke laste opp.
    _annet, c2, h2 = _kunde()
    assert del_(0, deler[0], cc=c2, hh=h2).status_code == 404
    lc, lh = _kollega(tenant, navn="leser", rolle="leser")
    assert del_(0, deler[0], cc=lc, hh=lh).status_code == 403
    # Fila som sto, står.
    assert klient.get(f"/v1/lovfrister/kvittering/{pid}",
                      cookies=c).content == fil


# ---------------------------------------------------------------------------
# Alle firmaene: den samlede oversikten for den som er medlem av flere
#
# MUTASJONER SOM DREPER DISSE: ta med et firma hun ikke er medlem av, ta med
# et firma der rollen ikke gir `frist:read`, la konteksten stå på det siste
# firmaet etter kallet, ta med et firma der medlemskapet er avsluttet.
# ---------------------------------------------------------------------------

def _medlem_i(tenant, sub, rolle, aktiv=True):
    """En EKSISTERENDE identitet blir medlem i enda et firma."""
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "lovfrister")
        m.execute(
            "INSERT INTO brukermedlemskap (tenant, bruker_id, roller, aktiv)"
            " SELECT %s, bruker_id, ARRAY[%s], %s FROM brukeridentitet"
            "  WHERE sub = %s", (tenant, rolle, aktiv, sub))
        m.commit()
    finally:
        m.close()


@pg
def test_regnskapsforeren_ser_alle_klientene_samlet(klient):
    idag = _idag()

    def firma_med(frister):
        tenant, c, h = _kunde()
        for tittel, dager in frister:
            assert klient.post(
                "/v1/lovfrister/egen", cookies=c, headers=_idem(h),
                json={"tittel": tittel, "frist": (
                    idag + datetime.timedelta(days=dager)).isoformat()}
            ).status_code == 200
        return tenant

    a = firma_med([("A forfalt", -3), ("A snart", 5)])
    b = firma_med([("B snart", 2), ("B senere", 80)])
    c_ = firma_med([("C hemmelig", 1)])          # ikke medlem
    d = firma_med([("D uten rett", 1)])          # medlem, men feil rolle
    e = firma_med([("E sluttet", 1)])            # medlemskapet er avsluttet
    # Regnskapsføreren er hjemme i firma A …
    rc, _rh = _kollega(a, navn="regnskap", rolle="regnskapsforer")
    sub = f"{a}-regnskap"
    # … og medlem i B (regnskapsfører), D (registrant-rolle uten
    # frist:read) og E (ikke lenger aktiv).
    _medlem_i(b, sub, "regnskapsforer")
    _medlem_i(d, sub, "registrant")
    _medlem_i(e, sub, "regnskapsforer", aktiv=False)

    r = klient.get("/v1/lovfrister/mine-firmaer", cookies=rc)
    assert r.status_code == 200, r.text
    firmaer = r.json()["firmaer"]
    assert [f["tenant"] for f in firmaer] == [a, b], firmaer
    fa, fb = firmaer
    assert (fa["her"], fa["forfalt"], fa["snart"]) == (True, 1, 1)
    assert fa["neste"]["tittel"] == "A snart"
    assert (fb["her"], fb["forfalt"], fb["snart"]) == (False, 0, 1)
    assert fb["neste"]["tittel"] == "B snart"
    assert c_ not in str(firmaer) and "hemmelig" not in r.text
    assert "uten rett" not in r.text and "sluttet" not in r.text
    # Konteksten står på hennes eget firma etterpå: neste kall ser A.
    titler = {f["tittel"] for f in klient.get(
        "/v1/lovfrister", cookies=rc).json()["frister"]}
    assert titler == {"A forfalt", "A snart"}
    assert klient.get("/v1/lovfrister/mine-firmaer").status_code == 401


# ---------------------------------------------------------------------------
# 251: velkomsten dagen etter
#
# MUTASJONER SOM DREPER DISSE: send velkomsten med én gang firmaet er
# opprettet, send den hver kjøring, send den til et firma som er en uke
# gammelt, send den til en som ikke er administrator.
# ---------------------------------------------------------------------------

def _opprett_firma(tenant, opprettet):
    """Raden i `firma` for et testfirma, opprettet på et gitt tidspunkt."""
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "velkomsttest")
        m.execute(
            "INSERT INTO firma (tenant, navn, status, prove_utloper,"
            " opprettet, endret_av) VALUES (%s,%s,'prove',"
            " current_date + 30, %s, 'test')",
            (tenant, f"Firma {tenant}", opprettet))
        m.commit()
    finally:
        m.close()


def _velkomster(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "velkomsttest")
        return [r[0] for r in m.execute(
            "SELECT b.sub FROM varsel v JOIN brukeridentitet b"
            "   ON b.bruker_id = v.bruker_id"
            " WHERE v.tenant = %s AND v.tekstnokkel = 'varsel.velkomst'"
            " ORDER BY v.id", (tenant,)).fetchall()]
    finally:
        m.rollback()
        m.close()


@pg
def test_velkomsten_kommer_dagen_etter_og_bare_en_gang(klient):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    ny, _c, _h = _kunde()
    i_gaar, c, _h2 = _kunde()
    gammel, _c3, _h3 = _kunde()
    # Alderen regnes fra tidspunktet sveipen blir spurt om (i dag kl. 12
    # norsk tid), ikke fra når testen tilfeldigvis kjører.
    naa = _klokka(12)
    for tenant, timer in ((ny, 2), (i_gaar, 26), (gammel, 24 * 7)):
        _opprett_firma(tenant, naa - datetime.timedelta(hours=timer))
    _kollega(i_gaar, navn="leser", rolle="leser")
    rp, _rolle = _reaperkobling()
    try:
        # Om natten: ingenting.
        res = evidensreaper.kjor(rp, velkomst_naa=_klokka(3))
        assert not res.velkomst_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert _velkomster(i_gaar) == []
        res = evidensreaper.kjor(rp, velkomst_naa=naa)
        assert not res.velkomst_feilet and res.velkomst >= 1
        evidensreaper.kjor(rp, velkomst_naa=naa
                           + datetime.timedelta(minutes=5))
    finally:
        rp.close()
    assert _velkomster(i_gaar) == [f"{i_gaar}-admin"], "bare administratoren"
    assert _velkomster(ny) == [] and _velkomster(gammel) == []
    # Hun ser den som et varsel — også på Frister-siden.
    assert klient.get("/v1/lovfrister", cookies=c).json()["mine_varsler"][0][
        "tekstnokkel"] == "varsel.velkomst"


def test_velkomstens_tekst_finnes_i_begge_spraak():
    import json
    import pathlib
    rot = pathlib.Path(__file__).resolve().parents[3]
    for sprak in ("nb", "en"):
        tekst = json.loads((rot / "locales" / f"{sprak}.json").read_text(
            encoding="utf-8"))["varsel.velkomst"]
        assert "{" not in tekst and len(tekst) > 40


# ---------------------------------------------------------------------------
# 252: katalogen går tom for datoer
#
# MUTASJONER SOM DREPER DISSE: tell også inaktive plikter, varsle hver
# kjøring (ikke én gang i uka), varsle når ingenting går tomt, varsle
# en som ikke er plattformeier.
# ---------------------------------------------------------------------------

def _katalogvarsler():
    """Varslene i firmaet testens plattformeiere hører til (RLS: raden
    leses med firmaets kontekst)."""
    from db.pg import koble, sett_kontekst

    from .test_plattform_http import TEN
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, TEN, "sys", "katalogtest")
        return m.execute(
            "SELECT b.sub, v.parametre, v.hendelse FROM varsel v"
            " JOIN brukeridentitet b ON b.bruker_id = v.bruker_id"
            " WHERE v.tekstnokkel = 'varsel.katalog_tom' ORDER BY v.id"
        ).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
def test_plattformeieren_varsles_naar_katalogen_gaar_tom(klient, ren_katalog):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    ec, eh = _eier()
    _bruker("lovf-ikke-eier", plattformeier=False)

    # Andre testfiler kan ha lagt inn sine egne plattformeiere i samme
    # base — porten måler DENNE eieren, og at ikke-eieren aldri er med.
    def mine():
        return [v for v in _katalogvarsler() if v[0].endswith("lovf-eier")]
    foer = len(mine())
    # Startkatalogen går til 2027: «i dag» er satt så langt fram at
    # nettopp MVA og a-meldingen har under 90 dager igjen.
    from zoneinfo import ZoneInfo
    naa = datetime.datetime(2027, 10, 4, 10, 0, tzinfo=ZoneInfo("Europe/Oslo"))
    rp, _rolle = _reaperkobling()
    try:
        # Om natten: ingenting.
        res = evidensreaper.kjor(rp, katalog_naa=naa.replace(hour=3))
        assert not res.katalogvarsel_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert len(mine()) == foer
        res = evidensreaper.kjor(rp, katalog_naa=naa)
        assert res.katalogvarsel >= 1 and not res.katalogvarsel_feilet
        evidensreaper.kjor(rp, katalog_naa=naa + datetime.timedelta(hours=2))
        assert len(mine()) == foer + 1, "én gang i uka"
        evidensreaper.kjor(rp, katalog_naa=naa + datetime.timedelta(days=7))
        assert len(mine()) == foer + 2
    finally:
        rp.close()
    assert not [v for v in _katalogvarsler()
                if v[0].endswith("lovf-ikke-eier")]
    sub, p, hendelse = mine()[foer]
    assert hendelse == "2027-W40"
    assert "MVA-melding" in p["liste"] and "10.12.2027" in p["liste"]
    assert p["antall"] >= 2
    # En inaktiv plikt teller ikke.
    kropp = next(m for m in klient.get("/v1/plattform/pliktkatalog",
                                       cookies=ec).json()["maler"]
                 if m["nokkel"] == "generalforsamling")
    assert "Ordinær generalforsamling" in p["liste"]
    assert klient.post("/v1/plattform/pliktkatalog/mal", cookies=ec,
                       headers=eh, json={**{k: kropp[k] for k in (
                           "nokkel", "tittel", "myndighet", "hjemmel",
                           "kilde_url", "orgformer", "krever_mva",
                           "krever_ansatte", "naeringskoder")},
                           "aktiv": False}).status_code == 200
    rp, _rolle = _reaperkobling()
    try:
        evidensreaper.kjor(rp, katalog_naa=naa + datetime.timedelta(days=14))
    finally:
        rp.close()
    assert "Ordinær generalforsamling" not in mine()[-1][1]["liste"]


@pg
def test_katalogen_som_har_datoer_gir_ingen_varsler(klient, ren_katalog):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    foer = len(_katalogvarsler())
    from zoneinfo import ZoneInfo
    # Oktober 2026: hver plikt i startkatalogen har over 90 dager igjen
    # (den første som går tom, er personallisten 15.01.2027).
    naa = datetime.datetime(2026, 10, 1, 10, 0, tzinfo=ZoneInfo("Europe/Oslo"))
    rp, _rolle = _reaperkobling()
    try:
        res = evidensreaper.kjor(rp, katalog_naa=naa)
        assert res.katalogvarsel == 0 and not res.katalogvarsel_feilet
    finally:
        rp.close()
    assert len(_katalogvarsler()) == foer
