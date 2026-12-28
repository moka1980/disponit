"""Porten for 192: et firma kan registrere seg selv.

HAKEN SOM MÅTTE LØSES: en helt ny bruker har ingen medlemskap, og
`_opprett_sesjon` avviste henne med `ingen_tilgang` FØR hun rakk å
registrere noe — hun kunne ikke bli kunde fordi hun ikke var kunde.

Den dyreste fella i designet er ikke registreringen, men DET SOM SKJER
ETTERPÅ: registranten har et ekte medlemskap på `_registrering` (det er
det som gir henne scopet). Blir den stående, har hun TO medlemskap ved
neste innlogging, og `_firma_for_bruker` svarer `firma_ikke_valgt` — hun
ville blitt låst ute av firmaet hun nettopp opprettet, av en rad som hadde
gjort jobben sin. Feilen ville ikke vist seg ved registreringen, men ved
neste pålogging, langt fra åstedet.

MUTASJONENE SOM DREPER DISSE:
  * fjern DELETE-en av registrantraden i `firma_selvregistrer` → port 3
  * la døra godta enhver kontekst                                → port 2
  * fjern taket                                                  → port 4
  * la `firma_bootstrap_policy` skrive over en eksisterende serie → port 7
"""
import secrets

import psycopg
import pytest

from .test_api import (DSN, MIGRATOR_DSN, app, klient,  # noqa: F401
                       migrator, miljo, pg)
from .test_m37 import _sett_kontekst

REG = "_registrering"


def _bruker(c) -> str:
    _sett_kontekst(c, "t-selvreg-oppsett")
    bid = c.execute(
        "INSERT INTO brukeridentitet (issuer, sub) VALUES"
        " ('https://selvreg.test', %s) RETURNING bruker_id",
        ("s-" + secrets.token_hex(6),)).fetchone()[0]
    c.commit()
    return bid


def _slug() -> str:
    return "t-sreg-" + secrets.token_hex(3)


def _registrer(c, tenant, bid, navn="Nytt Firma AS", dogn=30):
    _sett_kontekst(c, REG)
    frist = c.execute("SELECT firma_selvregistrer(%s,%s,NULL,%s,%s)",
                      (tenant, navn, bid, dogn)).fetchone()[0]
    c.commit()
    return frist


def _koens_svar_fullmakt(tenant: str) -> bool:
    """Køens eget svar, lest som RUNTIME — døra `m17_kostatus` er runtimes,
    ikke migrators, og det er det et menneske ser i flaten."""
    from api.kundeservice import svar_for
    from db.pg import koble
    rt = koble(DSN)
    try:
        _sett_kontekst(rt, tenant)
        return svar_for(rt, tenant)["sammendrag"]["svar_fullmakt"]
    finally:
        rt.close()


def _medlemskap(c, bid) -> dict[str, list[str]]:
    """Alle medlemskap for en bruker, kryss-tenant.

    `brukermedlemskap` har FORCE RLS, så et enkelt SELECT uten kontekst gir
    null rader — også for migrator. Tenantene hentes derfor fra det RLS-frie
    speilet (189), og rollene leses per tenant med kontekst satt. Det er
    samme grunn til at speilet finnes i det hele tatt.
    """
    c.execute("SELECT set_config('disponit.tenant','',true)")
    tenanter = [r[0] for r in c.execute(
        "SELECT tenant FROM bruker_tenant WHERE bruker_id=%s",
        (bid,)).fetchall()]
    ut = {}
    for t in tenanter:
        _sett_kontekst(c, t)
        rad = c.execute("SELECT roller FROM brukermedlemskap"
                        " WHERE tenant=%s AND bruker_id=%s",
                        (t, bid)).fetchone()
        if rad:
            ut[t] = rad[0]
    return ut


# ---------------------------------------------------------------------------
# 1-2. Døra, og låsen som ikke er scopet.
# ---------------------------------------------------------------------------

@pg
def test_registrering_gir_firma_og_admin_i_samme_transaksjon(migrator):
    bid, t = _bruker(migrator), _slug()
    frist = _registrer(migrator, t, bid)
    assert frist is not None

    _sett_kontekst(migrator, t)
    rad = migrator.execute("SELECT navn, status FROM firma_hent(%s)",
                           (t,)).fetchone()
    assert rad == ("Nytt Firma AS", "prove")
    assert _medlemskap(migrator, bid).get(t) == ["admin", "policyforvalter"], (
        "et firma uten medlem er et firma ingen kommer inn i")


@pg
def test_doera_krever_registreringskonteksten_ikke_bare_scopet(migrator):
    """`krev_tenantkontekst` binder tenanten; dette binder FULLMAKTEN.

    En kundesesjon står aldri i `_registrering` — `firma_tenant_form` (190)
    forbyr understrek i et firmanavn — så konteksten er en lås scopet alene
    ikke kan åpne.
    """
    bid = _bruker(migrator)
    for kontekst in ("t-en-ekte-kunde", "", "_plattform"):
        _sett_kontekst(migrator, kontekst)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            migrator.execute("SELECT firma_selvregistrer(%s,'X',NULL,%s,30)",
                             (_slug(), bid))
        migrator.rollback()


# ---------------------------------------------------------------------------
# 3. Fella: registrantraden må dø, ellers låses hun ute ved NESTE innlogging.
# ---------------------------------------------------------------------------

@pg
def test_registrantraden_ryddes_saa_hun_kommer_inn_igjen(migrator):
    from api.sesjon import _firma_for_bruker

    bid, t = _bruker(migrator), _slug()
    assert migrator.execute("SELECT registrant_medlemskap(%s)",
                            (bid,)).fetchone()[0] is True
    migrator.commit()
    assert list(_medlemskap(migrator, bid)) == [REG]

    _registrer(migrator, t, bid)
    etter = _medlemskap(migrator, bid)
    assert list(etter) == [t], (
        f"registrantraden står igjen: {sorted(etter)} — neste innlogging "
        "ville svart firma_ikke_valgt og låst henne ute av sitt eget firma")

    # Den avgjørende følgen, målt gjennom den ekte døra.
    migrator.execute("SELECT set_config('disponit.tenant','',true)")
    assert _firma_for_bruker(migrator, bid, _Ident()) == t


# ---------------------------------------------------------------------------
# 4-6. Taket, identiteten, og registrantdøras egen forutsetning.
# ---------------------------------------------------------------------------

@pg
def test_taket_teller_levende_firmaer(migrator):
    """Den som registrerer tre og stenger ett, skal kunne registrere igjen.
    Taket verner mot en fabrikk, ikke mot en som ombestemmer seg."""
    bid = _bruker(migrator)
    tak = migrator.execute("SELECT firma_registreringstak()").fetchone()[0]
    slugger = [_slug() for _ in range(tak)]
    for t in slugger:
        _registrer(migrator, t, bid)

    _sett_kontekst(migrator, REG)
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        migrator.execute("SELECT firma_selvregistrer(%s,'En til',NULL,%s,30)",
                         (_slug(), bid))
    migrator.rollback()

    # Steng ett — da skal det gå igjen.
    _sett_kontekst(migrator, slugger[0])
    migrator.execute("SELECT firma_sett_status(%s,'stengt','kari')",
                     (slugger[0],))
    migrator.commit()
    _registrer(migrator, _slug(), bid, navn="Etter stenging AS")


@pg
def test_ukjent_registrant_avvises(migrator):
    _sett_kontekst(migrator, REG)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        migrator.execute("SELECT firma_selvregistrer(%s,'X',NULL,%s,30)",
                         (_slug(), "bid_finnes_ikke"))
    migrator.rollback()


@pg
def test_registrantrad_oppstaar_aldri_for_en_som_har_firma(migrator):
    """Døras egen forutsetning, ikke kallerens ansvar: to medlemskap ville
    gitt `firma_ikke_valgt` ved neste innlogging."""
    bid, t = _bruker(migrator), _slug()
    _registrer(migrator, t, bid)
    assert migrator.execute("SELECT registrant_medlemskap(%s)",
                            (bid,)).fetchone()[0] is False
    migrator.commit()
    assert list(_medlemskap(migrator, bid)) == [t]


# ---------------------------------------------------------------------------
# 7. Bootstrap-policyen kan aldri røre en serie som er inne i lineagen.
# ---------------------------------------------------------------------------

@pg
def test_bootstrap_policy_nekter_naar_det_finnes_en_historikk(migrator):
    """Vernene i `policyregister.registrer` — advisory-låsene, prøven mot
    `policyaktivering` — finnes for tenanter som ALLEREDE har en historikk.
    Denne døra gjenskaper dem ikke; den nekter å komme i den situasjonen.
    """
    bid, t = _bruker(migrator), _slug()
    _registrer(migrator, t, bid)
    _sett_kontekst(migrator, t)
    migrator.execute(
        "SELECT firma_bootstrap_policy(%s,'p-test','1.0.0',"
        " repeat('a',64),'utkast','{}'::jsonb)", (t,))
    migrator.commit()

    _sett_kontekst(migrator, t)
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        migrator.execute(
            "SELECT firma_bootstrap_policy(%s,'p-annen','1.0.0',"
            " repeat('b',64),'utkast','{}'::jsonb)", (t,))
    migrator.rollback()


# ---------------------------------------------------------------------------
# 8. Plattformrollen kan ikke stå på en kunderad.
# ---------------------------------------------------------------------------

@pg
def test_plattformrollen_kan_ikke_staa_paa_en_kunderad(migrator):
    """En rolle som gjelder HELE plattformen skal ikke kunne ligge i en
    kundes medlemskapsrad. Ingen dør skriver `brukermedlemskap` i dag, så
    dette er forskjellen mellom «en feil noen gjør» og «en feil som ikke
    kan gjøres» — den dagen rolletildeling får en flate.
    """
    bid = _bruker(migrator)
    _sett_kontekst(migrator, "t-en-kunde")
    with pytest.raises(psycopg.errors.CheckViolation):
        migrator.execute(
            "INSERT INTO brukermedlemskap (tenant, bruker_id, roller)"
            " VALUES ('t-en-kunde',%s,ARRAY['plattformeier'])", (bid,))
    migrator.rollback()

    # Positiv kontroll: på plattformtenanten er den lovlig.
    _sett_kontekst(migrator, "_plattform")
    migrator.execute(
        "INSERT INTO brukermedlemskap (tenant, bruker_id, roller)"
        " VALUES ('_plattform',%s,ARRAY['plattformeier'])", (bid,))
    migrator.rollback()


# ---------------------------------------------------------------------------
# 9. Slugen — navnet firmaet faktisk kjenner igjen.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("navn,forventet", [
    ("Fjordlys Elektro AS", "fjordlys-elektro-as"),
    ("Øre & Nese AS", "oere-nese-as"),
    ("Ærlig Ås Håndverk", "aerlig-aas-haandverk"),
    ("  Mange   mellomrom  ", "mange-mellomrom"),
    ("Tegn!!!Bare###Tegn", "tegn-bare-tegn"),
    ("Café Solberg", "cafe-solberg"),
    ("---", ""),
])
def test_slugen_beholder_navnet_firmaet_kjenner(navn, forventet):
    """Æ/Ø/Å translittereres FØR unicode-normaliseringen. `NFKD` splitter
    ikke Ø — den har ingen dekomponering — så «Øre AS» ville blitt «re-as»
    uten det, altså et navn firmaet ikke kjenner igjen."""
    from api.firmaregistrering import slug_av

    assert slug_av(navn) == forventet


def test_kollisjon_gir_neste_kandidat_ikke_en_feil():
    """To firmaer kan hete det samme, og den andre skal ikke måtte finne
    på et nytt navn."""
    from api.firmaregistrering import _kandidater

    k = list(_kandidater("fjordlys-as"))
    assert k[0] == "fjordlys-as" and k[1] == "fjordlys-as-2"
    assert len(set(k)) == len(k)
    assert all(len(s) <= 63 for s in k)


class _Ident:
    issuer = "https://selvreg.test"

    def __init__(self):
        self.sub = "brems-" + secrets.token_hex(8)


# ---------------------------------------------------------------------------
# 10. HELE VEIEN, gjennom HTTP-døra. Den som avgjør om målet er nådd.
# ---------------------------------------------------------------------------

def _registrantokt(migrator, bid):
    """En ekte browsersesjon på `_registrering`, slik callbacken lager den."""
    from api import sesjon as sesjonmodul

    migrator.execute("SELECT registrant_medlemskap(%s)", (bid,))
    migrator.commit()
    _sett_kontekst(migrator, REG)
    ver = migrator.execute(
        "SELECT authz_version FROM brukermedlemskap WHERE tenant=%s"
        " AND bruker_id=%s", (REG, bid)).fetchone()[0]
    cookie, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    migrator.execute(
        "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
        " authz_snapshot, csrf_hash, utloper)"
        " VALUES (%s,%s,%s,%s,%s, now() + interval '10 hours')",
        (sesjonmodul._hash(cookie), REG, bid, ver, sesjonmodul._hash(csrf)))
    migrator.commit()
    return cookie, csrf


@pg
def test_hele_veien_en_bedrift_registrerer_seg_selv(miljo, migrator, klient):
    """EIERS MÅL, målt: «man kan lett registrere en bedrift og sette policy
    og resten skal skje automatisk.»

    Før denne ruten kostet det fem steg, tre av dem som root på verten.
    Her er alt som skjer: ett POST-kall.
    """
    from api import sesjon as sesjonmodul

    from api.firmaregistrering import slug_av

    bid = _bruker(migrator)
    cookie, csrf = _registrantokt(migrator, bid)
    # NAVNET MÅ VÆRE UNIKT PER KJØRING. Første utgave brukte «Øre & Nese AS»
    # fast, og andre kjøring fikk `oere-nese-as-2` — kollisjonshåndteringen
    # gjorde jobben sin, men porten målte en tom navneplass den ikke hadde
    # satt. Æ/Ø/Å-behandlingen måles av `test_slugen_beholder_navnet` som
    # ren funksjon; her måles at RUTEN bruker den.
    navn = f"Øre & Nese {secrets.token_hex(3)} AS"

    r = klient.post("/v1/firma/registrer",
                    json={"navn": navn, "orgnummer": "923609016",
                          "bransje": "tjenestebedrift",
                          "fullmakter": ["kundeservice-svar"]},
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code in (200, 201), r.text
    svar = r.json()
    tenant = svar["tenant"]
    assert tenant == slug_av(navn), f"slugen ble {tenant!r}"
    assert tenant.startswith("oere-nese-"), "Ø ble ikke translitterert"
    assert svar["prove_utloper"]

    # 1. Firmaet finnes, med prøveperiode.
    _sett_kontekst(migrator, tenant)
    rad = migrator.execute(
        "SELECT navn, orgnummer, status FROM firma_hent(%s)",
        (tenant,)).fetchone()
    assert rad == (navn, "923609016", "prove")

    # 2. Hun er admin OG policyforvalter der (207: hun ER firmaet), og
    #    registrantraden er borte.
    assert _medlemskap(migrator, bid) == {tenant: ["admin", "policyforvalter"]}
    assert svar["fullmakter"] == ["kundeservice-svar"]

    # 3. Nøkkelen finnes — uten den kan ingen modul kryptere noe.
    _sett_kontekst(migrator, tenant)
    assert migrator.execute(
        "SELECT count(*) FROM tenant_nokler WHERE tenant=%s AND"
        " wrapped_dek IS NOT NULL", (tenant,)).fetchone()[0] >= 1

    # 4. Bransjemalen er AKTIV. Det er dette «resten skjer automatisk» betyr:
    #    agenten har fullmakter uten at noen kjørte init-tenant.sh.
    _sett_kontekst(migrator, tenant)
    aktiv = migrator.execute(
        "SELECT policy_id, aktiv, aktiveringskilde FROM policyer"
        " WHERE tenant=%s AND aktiv", (tenant,)).fetchall()
    assert len(aktiv) == 1, f"ingen eller flere aktive policyer: {aktiv}"
    assert aktiv[0][0] == "tjenestebedrift-no"
    assert aktiv[0][2] == "bootstrap"

    # 5. FULLMAKTEN HUN VALGTE STÅR I POLICYEN (207): `kundeservice.svar.send`
    #    er der, med utvidelsens vitne — og køen sier det med ord. Det er
    #    dette planrunden spør om før den sender et godkjent svar; uten det
    #    bestilte den ingenting for wcagvakt, i stillhet (målt 16/9).
    import json as _json
    _sett_kontekst(migrator, tenant)
    innhold = migrator.execute(
        "SELECT innhold FROM policyer WHERE tenant=%s AND aktiv",
        (tenant,)).fetchone()[0]
    if isinstance(innhold, (str, bytes)):
        innhold = _json.loads(innhold)
    assert any(h["id"] == "kundeservice.svar.send"
               for h in innhold["handlinger"]), "fullmakten kom ikke inn"
    assert "v_kundeservice" in innhold["verifikatorer"]
    assert _koens_svar_fullmakt(tenant) is True


@pg
def test_en_kundesesjon_naar_aldri_registreringsruten(miljo, migrator, klient):
    """Scopet er lås 1, konteksten er lås 2. En kundesesjon har ikke scopet
    i det hele tatt — men porten måler at ruten sier nei, ikke at den
    tilfeldigvis feiler et annet sted."""
    from api import sesjon as sesjonmodul

    bid, t = _bruker(migrator), _slug()
    _registrer(migrator, t, bid)          # hun er nå admin i et ekte firma
    _sett_kontekst(migrator, t)
    ver = migrator.execute(
        "SELECT authz_version FROM brukermedlemskap WHERE tenant=%s"
        " AND bruker_id=%s", (t, bid)).fetchone()[0]
    cookie, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    migrator.execute(
        "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
        " authz_snapshot, csrf_hash, utloper)"
        " VALUES (%s,%s,%s,%s,%s, now() + interval '10 hours')",
        (sesjonmodul._hash(cookie), t, bid, ver, sesjonmodul._hash(csrf)))
    migrator.commit()

    r = klient.post("/v1/firma/registrer",
                    json={"navn": "Snik AS", "bransje": "netthandel"},
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code in (401, 403), r.text


@pg
def test_feil_orgnummer_sier_orgnummer_ikke_tak_naadd(miljo, migrator, klient):
    """CodeRabbits funn, og grunnen til at det ikke er kosmetikk.

    `firma_registrer` ville reist en CheckViolation på MOD-11 — altså samme
    unntaksklasse som taket — og ruten ville svart «taket på 3 firmaer er
    nådd» til en kunde som bare hadde skrevet organisasjonsnummeret feil.
    """
    from api import sesjon as sesjonmodul

    bid = _bruker(migrator)
    cookie, csrf = _registrantokt(migrator, bid)
    r = klient.post("/v1/firma/registrer",
                    json={"navn": f"Feil Orgnr {secrets.token_hex(3)} AS",
                          "orgnummer": "12345", "bransje": "netthandel"},
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code == 400, r.text
    assert "orgnummer" in r.json().get("detalj", ""), r.text


# ---------------------------------------------------------------------------
# 10. Kortnavnet kan VELGES — og et valg skal aldri bli stille om til noe annet.
#
# Eier, etter å ha registrert seg selv: «kortnavn feltet er ikke med i
# registrering når kunden selv registrerer seg». Flaten foreslår nå ett fra
# firmanavnet, og rører hun det, sendes det MED.
#
# Hvorfor skillet betyr noe: kortnavnet er PERMANENT. Det står som kolonne i
# 328 tabeller og er nøkkelen som holder kundene fra hverandre;
# `firma_oppdater` kan endre navn og orgnummer, ikke dette.
# ---------------------------------------------------------------------------

def test_formen_er_den_samme_som_basen_krever():
    """`FORM` speiler `firma_tenant_form` (190).

    Den finnes i Python fordi et valgt kortnavn skal avvises med
    `request_feilformet` og et tydelig felt — ikke som en CheckViolation,
    som er SAMME unntaksklasse som firmataket og derfor ville gitt henne
    «taket er nådd» for en bindestrek på feil plass.
    """
    from api.firmaregistrering import FORM

    for gyldig in ("wcagvakt", "a1", "bolig-nord-2", "x" * 63):
        assert FORM.match(gyldig), gyldig
    for ugyldig in ("", "a", "-start", "STORE", "med_understrek", "æøå",
                    "x" * 64, "med mellomrom"):
        assert not FORM.match(ugyldig), ugyldig


def test_reserverte_kontekster_avvises():
    """`_plattform`, `_registrering`, `_oidc` er plattformens egne.

    FORM-en avviser dem allerede — understrek er ikke i mønsteret — så dette
    er et belte til seler. Åpnes mønsteret en dag, skal ikke en kunde kunne
    registrere seg som en reservert kontekst i samme slengen.
    """
    from api.firmaregistrering import er_reservert

    assert er_reservert("_plattform")
    assert er_reservert("_registrering")
    assert not er_reservert("wcagvakt")


@pg
def test_et_VALGT_kortnavn_brukes_ordrett(migrator):  # noqa: F811
    """MUTASJON SOM FELLER: la `grunn` alltid være `slug_av(navn)`."""
    from api.firmaregistrering import slug_av

    valgt = _slug()
    # Navnet ville gitt en HELT annen slug — det er nettopp poenget.
    navn = "Helt Annet Navn AS"
    assert slug_av(navn) != valgt
    bid = _bruker(migrator)
    _registrer(migrator, valgt, bid, navn=navn)
    migrator.commit()
    _sett_kontekst(migrator, valgt)
    rad = migrator.execute("SELECT tenant, navn FROM firma WHERE tenant=%s",
                           (valgt,)).fetchone()
    assert rad == (valgt, navn), \
        "det valgte kortnavnet ble ikke brukt ordrett"
    migrator.execute("DELETE FROM firma WHERE tenant=%s", (valgt,))
    migrator.commit()


def test_et_valgt_kortnavn_faar_IKKE_en_stille_2():
    """SELVE SKILLET.

    Et UTLEDET kortnavn kan trygt bli `-2`: hun var likegyldig til det. Et
    VALGT skal aldri stille bli til noe annet — da får hun beskjed, og velger
    selv. Her måles at kandidatlista er ETT ledd lang når kortnavnet er valgt.

    MUTASJON SOM FELLER: bruk `_kandidater(grunn)` også for et valgt navn.
    """
    from api.firmaregistrering import _kandidater

    # Den utledede veien: tjue kandidater, `-2` og oppover.
    utledet = list(_kandidater("fjordlys-as"))
    assert len(utledet) > 1 and utledet[1].endswith("-2")
    # DEN EKTE FUNKSJONEN endepunktet bruker — ikke kilden lest som tekst.
    # Første utkast grep etter en linje i fila; det måler at en streng finnes,
    # ikke at koden oppfører seg. Og testen over gikk rett på basedøra, altså
    # forbi hele beslutningen: mutasjonen «ignorer det valgte kortnavnet»
    # sto GRØNN. Derfor er beslutningen nå en funksjon med et navn.
    from api.firmaregistrering import kandidater_for

    assert kandidater_for("Helt Annet Navn AS", "fjordlys") == ["fjordlys"], \
        "et valgt kortnavn går mer enn ETT forsøk"
    utledet2 = kandidater_for("Fjordlys AS", None)
    assert utledet2[0] == "fjordlys-as" and len(utledet2) > 1, \
        "den utledede veien mistet kandidatlista si"


@pg
def test_uten_valgte_fullmakter_er_policyen_malen_og_koen_sier_det(
        miljo, migrator, klient):
    """Ingen fullmakter valgt: policyen er bransjemalen slik den er, uten
    `kundeservice.svar.send` — og køens sammendrag sier `svar_fullmakt`
    usant. MUTASJONEN SOM DREPER DENNE: la `_policy_har_svar` returnere
    sant, eller flett inn kundesvaret uansett valg."""
    from api import sesjon as sesjonmodul

    bid = _bruker(migrator)
    cookie, csrf = _registrantokt(migrator, bid)
    r = klient.post("/v1/firma/registrer",
                    json={"navn": f"Stille {secrets.token_hex(3)} AS",
                          "bransje": "netthandel"},
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code in (200, 201), r.text
    tenant = r.json()["tenant"]
    assert r.json()["fullmakter"] == []
    assert _koens_svar_fullmakt(tenant) is False


@pg
def test_ukjent_fullmakt_er_feilformet_ikke_stille_hoppet_over(
        miljo, migrator, klient):
    """Et navn utenfor det lukkede settet er 400 med feltet navngitt — ellers
    tror hun at hun ga en fullmakt plattformen aldri fikk."""
    from api import sesjon as sesjonmodul

    bid = _bruker(migrator)
    cookie, csrf = _registrantokt(migrator, bid)
    r = klient.post("/v1/firma/registrer",
                    json={"navn": f"Feil {secrets.token_hex(3)} AS",
                          "bransje": "netthandel",
                          "fullmakter": ["kundeservice-svar", "alt"]},
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code == 400, r.text
    assert "fullmakter" in r.text


def test_bootstrap_policyen_er_malen_pluss_valgte_utvidelser():
    """Ren funksjon: malen urørt uten valg; med kundeservice-svar kommer
    handlingen OG vitnet; `tilbud-generer` ERSTATTER handlingen med samme
    id (RELEASE-M26) i stedet for å legge til en nummer to."""
    from api.firmaregistrering import FULLMAKTER, bygg_bootstrap_policy
    from policy_validator.schema import valider_ny_policy

    ren = bygg_bootstrap_policy("tjenestebedrift", [])
    assert not any(h["id"] == "kundeservice.svar.send" for h in ren["handlinger"])
    med = bygg_bootstrap_policy("tjenestebedrift", ["kundeservice-svar"])
    assert any(h["id"] == "kundeservice.svar.send" for h in med["handlinger"])
    assert "v_kundeservice" in med["verifikatorer"]
    assert valider_ny_policy(med) == []
    alle = bygg_bootstrap_policy("tjenestebedrift", sorted(FULLMAKTER))
    ider = [h["id"] for h in alle["handlinger"]]
    assert len(ider) == len(set(ider)), f"dobbel handling: {ider}"
    assert "tilbud.generer" in ider and ider.count("tilbud.generer") == 1
    assert valider_ny_policy(alle) == []
    # Rollen `bestiller` følger inkassovarselet inn (utvidelsen bærer den).
    assert any(r["id"] == "bestiller" for r in alle["roller"])
    # …og verifikatorenes tillit UTVIDES, den erstattes ikke: håndverks-
    # malens eget vilkår på `v_prisbok` overlever tilbudsutvidelsen.
    hv = bygg_bootstrap_policy("handverk-bygg", ["tilbud-generer"])
    assert "standard_forbehold_inkludert" in hv["verifikatorer"]["v_prisbok"]["betrodd_for"]
    assert valider_ny_policy(hv) == []


def test_fullmaktkartet_er_regnet_av_malene_og_flaten_baerer_det_samme():
    """Serverens kart er REGNET (en utvidelse som peker på et vitne malen
    ikke har, validerer ikke). Flaten bærer et håndskrevet kart — to
    lister som skal være like, så porten krever det. MUTASJONEN SOM DREPER
    DENNE: legg «kundeservice-svar» til netthandel i JS."""
    import json as _json
    import re
    from pathlib import Path

    from api.firmaregistrering import (FULLMAKTER, FULLMAKTER_FOR_BRANSJE,
                                       bygg_bootstrap_policy)
    from policy_validator.schema import valider_ny_policy

    # Kartet stemmer med valideringen, fullmakt for fullmakt.
    for bransje, lov in FULLMAKTER_FOR_BRANSJE.items():
        for navn in FULLMAKTER:
            gyldig = valider_ny_policy(bygg_bootstrap_policy(bransje, [navn])) == []
            assert gyldig == (navn in lov), (bransje, navn)
    assert FULLMAKTER_FOR_BRANSJE["tjenestebedrift"] == sorted(FULLMAKTER)
    assert "kundeservice-svar" not in FULLMAKTER_FOR_BRANSJE["netthandel"]

    js = (Path(__file__).resolve().parents[1]
          / "ui/static/js/flater/firmaregistrering.js").read_text(encoding="utf-8")
    m = re.search(r"FULLMAKTER_FOR_BRANSJE = (\{.*?\});", js, re.S)
    assert m, "flaten mangler kartet"
    tekst = re.sub(r",\s*([}\]])", r"\1", m.group(1))       # JS-haler → JSON
    assert _json.loads(tekst) == FULLMAKTER_FOR_BRANSJE


@pg
def test_en_fullmakt_bransjen_ikke_baerer_er_400_med_navnet(
        miljo, migrator, klient):
    """Netthandel kan ikke få kundesvaret (malen har ikke DLP-vitnet) — og
    svaret sier hvilken fullmakt og hvilken bransje, ikke bare 400."""
    from api import sesjon as sesjonmodul

    bid = _bruker(migrator)
    cookie, csrf = _registrantokt(migrator, bid)
    r = klient.post("/v1/firma/registrer",
                    json={"navn": f"Nett {secrets.token_hex(3)} AS",
                          "bransje": "netthandel",
                          "fullmakter": ["kundeservice-svar"]},
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code == 400, r.text
    assert "kundeservice-svar" in r.text and "netthandel" in r.text


def _tenantokt(migrator, bid, tenant):
    """En ekte browsersesjon i FIRMAET, slik innloggingen lager den etter
    registreringen — med rollene medlemskapet bærer."""
    from api import sesjon as sesjonmodul

    _sett_kontekst(migrator, tenant)
    ver = migrator.execute(
        "SELECT authz_version FROM brukermedlemskap WHERE tenant=%s"
        " AND bruker_id=%s", (tenant, bid)).fetchone()[0]
    cookie, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    migrator.execute(
        "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
        " authz_snapshot, csrf_hash, utloper)"
        " VALUES (%s,%s,%s,%s,%s, now() + interval '10 hours')",
        (sesjonmodul._hash(cookie), tenant, bid, ver, sesjonmodul._hash(csrf)))
    migrator.commit()
    return cookie, csrf


def _registrer_http(klient, migrator, bid, bransje="tjenestebedrift",
                    fullmakter=None):
    from api import sesjon as sesjonmodul
    cookie, csrf = _registrantokt(migrator, bid)
    kropp = {"navn": f"Gjenvalg {secrets.token_hex(3)} AS", "bransje": bransje}
    if fullmakter is not None:
        kropp["fullmakter"] = fullmakter
    r = klient.post("/v1/firma/registrer", json=kropp,
                    cookies={sesjonmodul.C_SESJON: cookie,
                             sesjonmodul.C_CSRF: csrf},
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code in (200, 201), r.text
    return r.json()["tenant"]


@pg
def test_gjenvalget_gir_fullmakten_saa_lenge_policyen_er_uroert(
        miljo, migrator, klient):
    """wcagvakt-tilfellet (208): registrert uten fullmakter, og valget
    gjøres om ETTERPÅ av grunnleggeren selv — gjennom bootstrap-døren,
    som fortsatt er den samme startraden ingen har attestert.

    MUTASJONEN SOM DREPER DENNE: la døren skrive uansett historikk (se
    porten under), eller la `_fullmakttilstand` alltid si `kan_velge_om`.
    """
    from api import sesjon as sesjonmodul

    bid = _bruker(migrator)
    tenant = _registrer_http(klient, migrator, bid)
    assert _koens_svar_fullmakt(tenant) is False
    cookie, csrf = _tenantokt(migrator, bid, tenant)
    c = {sesjonmodul.C_SESJON: cookie, sesjonmodul.C_CSRF: csrf}

    # Tilstanden: bransjen kjent, ingenting valgt, gjenvalget åpent.
    r = klient.get("/v1/firma/fullmakter", cookies=c)
    assert r.status_code == 200, r.text
    assert r.json()["bransje"] == "tjenestebedrift"
    assert r.json()["valgte"] == [] and r.json()["kan_velge_om"] is True
    assert "kundeservice-svar" in r.json()["lov"]

    r = klient.post("/v1/firma/fullmakter",
                    json={"fullmakter": ["kundeservice-svar"]}, cookies=c,
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code in (200, 201), r.text
    assert r.json()["fullmakter"] == ["kundeservice-svar"]
    # …og køen sier det er på plass — det planrunden spør om.
    assert _koens_svar_fullmakt(tenant) is True
    r = klient.get("/v1/firma/fullmakter", cookies=c)
    assert r.json()["valgte"] == ["kundeservice-svar"]
    # Raden er fortsatt ÉN, fortsatt bootstrap: gjenvalget lager ingen
    # historikk — det er det samme valget, tatt senere.
    _sett_kontekst(migrator, tenant)
    assert migrator.execute(
        "SELECT count(*), bool_and(aktiveringskilde = 'bootstrap')"
        " FROM policyer WHERE tenant=%s", (tenant,)).fetchone() == (1, True)
    # Et valg bransjen ikke bærer avvises med navnet — også her.
    r = klient.post("/v1/firma/fullmakter",
                    json={"fullmakter": ["alt"]}, cookies=c,
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code == 400, r.text


@pg
def test_gjenvalget_nekter_saa_snart_policyen_har_historikk(
        miljo, migrator, klient):
    """Ett utkast i den styrte veien, og døren er stengt: da gjelder V6.
    MUTASJONEN SOM DREPER DENNE: fjern utkast-/attestasjonssjekken i
    `firma_bootstrap_gjenvalg`."""
    import psycopg

    from api import sesjon as sesjonmodul
    from api.firmaregistrering import bygg_bootstrap_policy
    from api.policyregister import innholds_hash

    bid = _bruker(migrator)
    tenant = _registrer_http(klient, migrator, bid)
    cookie, csrf = _tenantokt(migrator, bid, tenant)
    c = {sesjonmodul.C_SESJON: cookie, sesjonmodul.C_CSRF: csrf}
    # Et utkast, som den styrte veien ville laget.
    _sett_kontekst(migrator, tenant)
    migrator.execute(
        "INSERT INTO policyutkast (tenant, utkast_id, policy_id, innhold,"
        " status, opprettet_av) VALUES (%s,%s,%s,%s,'utkast',%s)",
        (tenant, "u-" + secrets.token_hex(8), "tjenestebedrift-no",
         psycopg.types.json.Json(bygg_bootstrap_policy("tjenestebedrift", [])),
         bid))
    migrator.commit()
    r = klient.get("/v1/firma/fullmakter", cookies=c)
    assert r.status_code == 200 and r.json()["kan_velge_om"] is False
    r = klient.post("/v1/firma/fullmakter",
                    json={"fullmakter": ["kundeservice-svar"]}, cookies=c,
                    headers={"X-Disponit-CSRF": csrf,
                             "Idempotency-Key": secrets.token_hex(16)})
    assert r.status_code == 409, r.text
    assert "policy_har_historikk" in r.text
    # …og døren selv, kalt rett: samme nei.
    from db.pg import koble
    rt = koble(DSN)
    try:
        _sett_kontekst(rt, tenant)
        p = bygg_bootstrap_policy("tjenestebedrift", ["kundeservice-svar"])
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            rt.execute("SELECT firma_bootstrap_gjenvalg(%s,%s,%s::jsonb)",
                       (tenant, innholds_hash(p),
                        psycopg.types.json.Json(p)))
        rt.rollback()
    finally:
        rt.close()
    assert _koens_svar_fullmakt(tenant) is False


# ---------------------------------------------------------------------------
# ADR-013 (258): bransjemalen er gyldig policy fra registreringen.
# ---------------------------------------------------------------------------

def _policyrad(migrator, tenant):
    _sett_kontekst(migrator, tenant)
    r = migrator.execute(
        "SELECT status, innhold, innholds_hash, aktiveringskilde"
        " FROM policyer WHERE tenant=%s AND aktiv", (tenant,)).fetchone()
    migrator.rollback()
    return r


def _gammelt_firma(migrator):
    """Et firma slik registreringen laget det FØR ADR-013: urørt mal,
    merket `utkast` i både raden og dokumentet."""
    from api.firmaregistrering import bygg_bootstrap_policy
    from api.policyregister import innholds_hash
    bid, t = _bruker(migrator), _slug()
    _registrer(migrator, t, bid)
    p = bygg_bootstrap_policy("tjenestebedrift", [])
    p = {**p, "meta": {**p["meta"], "status": "utkast"}}
    _sett_kontekst(migrator, t)
    migrator.execute(
        "SELECT firma_bootstrap_policy(%s,%s,%s,%s,'utkast',%s::jsonb)",
        (t, p["meta"]["policy_id"], p["meta"]["versjon"], innholds_hash(p),
         psycopg.types.json.Json(p)))
    migrator.commit()
    return bid, t, p


@pg
def test_et_nytt_firma_faar_en_policy_som_gjelder_i_produksjon(
        miljo, migrator, klient, monkeypatch):
    """MUTASJONEN SOM DREPER DENNE: la `bygg_bootstrap_policy` gi malens
    egen status videre — da er raden `utkast`, produksjon laster den ikke,
    og klarsjekken stopper hver utrulling (funnet i drift 1.12.2026)."""
    from api import policyregister
    from api.policyregister import innholds_hash
    from db.pg import koble

    bid = _bruker(migrator)
    tenant = _registrer_http(klient, migrator, bid,
                             fullmakter=["kundeservice-svar"])
    status, innhold, lagret_hash, kilde = _policyrad(migrator, tenant)
    assert status == "produksjon" and kilde == "bootstrap"
    assert innhold["meta"]["status"] == "produksjon"
    assert innholds_hash(innhold) == lagret_hash
    monkeypatch.setenv("DISPONIT_MILJO", "produksjon")
    rt = koble(DSN)
    try:
        _sett_kontekst(rt, tenant)
        policy, h = policyregister.hent_aktiv(rt, tenant,
                                              innhold["meta"]["policy_id"])
        assert h == lagret_hash and policy == innhold
    finally:
        rt.rollback()
        rt.close()


@pg
def test_et_firma_paa_uroert_mal_loftes_naar_noen_aapner_appen(
        miljo, migrator, klient):
    """Firmaene fra FØR 258 står på `utkast`. Første `/v1/sesjon` løfter
    malen — samme innhold, bare statusen — og et firma som har gått den
    styrte veien, røres ikke. MUTASJONER: løft uansett historikk, bytt
    noe annet enn statusen, la hashen stå igjen fra det gamle dokumentet."""
    from api import sesjon as sesjonmodul
    from api.policyregister import innholds_hash

    bid, tenant, gammel = _gammelt_firma(migrator)
    assert _policyrad(migrator, tenant)[0] == "utkast"
    cookie, csrf = _tenantokt(migrator, bid, tenant)
    c = {sesjonmodul.C_SESJON: cookie, sesjonmodul.C_CSRF: csrf}
    r = klient.get("/v1/sesjon", cookies=c)
    assert r.status_code == 200, r.text
    status, innhold, lagret_hash, kilde = _policyrad(migrator, tenant)
    assert status == "produksjon" and kilde == "bootstrap"
    assert innhold == {**gammel,
                       "meta": {**gammel["meta"], "status": "produksjon"}}
    assert innholds_hash(innhold) == lagret_hash
    # En gang til: ingenting å gjøre, ingenting endres.
    assert klient.get("/v1/sesjon", cookies=c).status_code == 200
    assert _policyrad(migrator, tenant)[2] == lagret_hash

    # Den styrte veien er tatt i bruk: da er det den som gjelder.
    bid2, tenant2, gammel2 = _gammelt_firma(migrator)
    _sett_kontekst(migrator, tenant2)
    migrator.execute(
        "INSERT INTO policyutkast (tenant, utkast_id, policy_id, innhold,"
        " status, opprettet_av) VALUES (%s,%s,%s,%s,'utkast',%s)",
        (tenant2, "u-" + secrets.token_hex(8), gammel2["meta"]["policy_id"],
         psycopg.types.json.Json(gammel2), bid2))
    migrator.commit()
    cookie2, csrf2 = _tenantokt(migrator, bid2, tenant2)
    r = klient.get("/v1/sesjon", cookies={sesjonmodul.C_SESJON: cookie2,
                                          sesjonmodul.C_CSRF: csrf2})
    assert r.status_code == 200, r.text
    assert _policyrad(migrator, tenant2)[0] == "utkast"


@pg
def test_doeren_loefter_bare_til_produksjon(miljo, migrator):
    """Gjenvalgsdøren lar statusen følge dokumentet — men bare til
    `produksjon`. MUTASJONEN: skriv `meta.status` rett i raden."""
    from api.policyregister import innholds_hash
    from db.pg import koble

    _bid, tenant, gammel = _gammelt_firma(migrator)
    pilot = {**gammel, "meta": {**gammel["meta"], "status": "validert_pilot"}}
    rt = koble(DSN)
    try:
        _sett_kontekst(rt, tenant)
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            rt.execute("SELECT firma_bootstrap_gjenvalg(%s,%s,%s::jsonb)",
                       (tenant, innholds_hash(pilot),
                        psycopg.types.json.Json(pilot)))
        rt.rollback()
        # Samme status som raden: gjenvalget fra før 258 virker fortsatt.
        _sett_kontekst(rt, tenant)
        rt.execute("SELECT firma_bootstrap_gjenvalg(%s,%s,%s::jsonb)",
                   (tenant, innholds_hash(gammel),
                    psycopg.types.json.Json(gammel)))
        rt.commit()
    finally:
        rt.close()
    assert _policyrad(migrator, tenant)[0] == "utkast"


# ---------------------------------------------------------------------------
# 246-bryteren gjelder RUTEN, ikke bare menyen (28/12).
#
# MUTASJON SOM DREPER DENNE: fjern sjekken av
# `plattform_registrering_aapen()` i `registrer_firma`.
# ---------------------------------------------------------------------------

@pg
def test_stengt_registrering_nekter_et_nytt_firma(klient, migrator):
    migrator.execute(
        "UPDATE plattform_innstilling SET registrering_aapen = false")
    migrator.commit()
    try:
        from api import sesjon as sesjonmodul
        bid = _bruker(migrator)
        cookie, csrf = _registrantokt(migrator, bid)
        r = klient.post("/v1/firma/registrer",
                        json={"navn": f"Stengt {secrets.token_hex(3)} AS",
                              "bransje": "tjenestebedrift"},
                        cookies={sesjonmodul.C_SESJON: cookie,
                                 sesjonmodul.C_CSRF: csrf},
                        headers={"X-Disponit-CSRF": csrf,
                                 "Idempotency-Key": secrets.token_hex(16)})
        assert r.status_code == 403, r.text
        assert r.json()["feil"] == "registrering_stengt"
        # Ingenting ble opprettet: hun står fortsatt bare som registrant.
        migrator.rollback()
        assert list(_medlemskap(migrator, bid)) == ["_registrering"]
    finally:
        migrator.rollback()
        migrator.execute(
            "UPDATE plattform_innstilling SET registrering_aapen = true")
        migrator.commit()
