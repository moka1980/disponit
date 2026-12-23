"""E-postsenderen — kopien av det som alt står i portalen.

Grensene som prøves her er de som gjør senderen trygg å la stå og gå:
  * den sender BARE til verifiserte adresser;
  * den KLAIMER raden før SMTP, aldri leste eller alt sendte;
  * to samtidige sendere kan ikke sende samme varsel to ganger — heller ikke
    når den ene starter mens den andre står midt i SMTP-kallet;
  * et klaim fra en kjøring som døde kommer tilbake i køen når leasen løper
    ut, og ikke ett minutt før;
  * én adresse som ikke tar imot stopper ikke resten av køen;
  * uten SMTP-oppsett rører den ikke køen — et manglende oppsett er en
    driftstilstand, ikke en egenskap ved varselet;
  * teksten rendres fra locale, ikke fra databasen.
"""
import re
import secrets
from pathlib import Path

import pytest

from api import varsel
from drift import varselsender

from .test_api import DSN, MIGRATOR_DSN

pg = pytest.mark.skipif(not MIGRATOR_DSN,
                        reason="DISPONIT_MIGRATOR_DSN ikke satt")
TEN = "t-sender-" + secrets.token_hex(3)


def _conn():
    from db.pg import koble, sett_kontekst
    c = koble(MIGRATOR_DSN)
    sett_kontekst(c, TEN, "test", "r0")
    return c


def _bruker(c, navn, epost, verifisert=True):
    import json
    bid = c.execute(
        "INSERT INTO brukeridentitet (issuer, sub, profil)"
        " VALUES (%s,%s,%s::jsonb)"
        " ON CONFLICT (issuer,sub) DO UPDATE SET profil=EXCLUDED.profil"
        " RETURNING bruker_id",
        ("https://idp.example", f"{TEN}-{navn}",
         json.dumps({"epost": epost, "epost_verifisert": verifisert}))
    ).fetchone()[0]
    c.execute("INSERT INTO brukermedlemskap (tenant,bruker_id,roller)"
              " VALUES (%s,%s,ARRAY['policyforvalter'])"
              " ON CONFLICT (tenant,bruker_id) DO UPDATE SET aktiv=true",
              (TEN, bid))
    return bid


def _ko(c, bid, ressurs):
    varsel.opprett(c, tenant=TEN, bruker_id=bid, art="attestering_venter",
                   ressurs_type="policyutkast", ressurs_id=ressurs,
                   hendelse="1", tekstnokkel="varsel.attestering_venter",
                   parametre={"policy_id": "p", "runde": 1,
                              "risikoklasse": "UTVIDER", "gjenstaar": 1})


def _kontekst(c):
    """Sett tenantkonteksten PÅ NYTT.

    `kjor()` committer per rad, og `sett_kontekst` bruker SET LOCAL — den dør
    med transaksjonen. Leser man etterpå uten å sette den igjen, filtrerer RLS
    bort alt, og assertions svarer «ingenting» uansett hva senderen gjorde.
    Tredje gang den fellen slår til i denne modulen; derfor en hjelper.
    """
    from db.pg import sett_kontekst
    sett_kontekst(c, TEN, "test", "r1")


def _samler():
    sendt = []
    return sendt, (lambda til, emne, tekst: sendt.append((til, emne, tekst)))


def _avslutt(c, rader):
    """Sett klaimede rader TERMINALT, gjennom fullføringsveien.

    Et klaim er ikke en opprydding (Codex P2 på #107). En rad som bare er
    klaimet står `under_sending` med et forsøkstall under taket, og det er
    nøyaktig tilstanden `varsel_rekoe` finnes for å redde: når leasen (30
    min) er passert, løftes den tilbake til `koet`. Da er «ryddet» søppel
    tilbake i den GLOBALE køen, og neste `kjor()` — i andre pytest-runde
    mot samme base, eller i en lokal rerun timer senere — klaimer det
    sammen med sine egne rader og bryter eksakte sendt-tellinger.

    `sendt` er den ene terminale utgangen: `varsel_rekoe` ser bare
    `feilet` og `under_sending`, så en `sendt`-rad kommer aldri tilbake.
    `feilet` ville ikke duget — den rekøes etter backoff, som er den
    samme feilen med en annen klokke.

    Veien er `varsel_sett_epoststatus`, ikke en UPDATE mot tabellen:
    ryddingen skal gå gjennom de samme portene som produksjonskoden, og
    da er en avvist rydding et rødt tall og ikke en stille rest.
    """
    for vid, klaim in rader:
        assert c.execute("SELECT varsel_sett_epoststatus(%s,%s,'sendt',NULL)",
                         (vid, klaim)).fetchone()[0] is True, (
            f"rydding av varsel {vid} ble avvist — raden blir stående "
            "under_sending og rekøes når leasen løper ut")
    c.commit()


def _toem_koen(c):
    """Tøm den globale køen gjennom klaimveien, og avslutt det som tas.

    Køen er global (klaimet er SECURITY DEFINER og eies av en
    BYPASSRLS-rolle), så alt som ligger igjen her er synlig for enhver
    annen test på tvers av tenanter. Draining alene flytter bare søppelet
    fra `koet` til `under_sending` — se `_avslutt` for hvorfor det ikke er
    en opprydding.
    """
    while True:
        rader = c.execute("SELECT id, klaim FROM varsel_klaim_epost(500)"
                          ).fetchall()
        c.commit()
        if not rader:
            return
        _avslutt(c, rader)


@pg
def test_sender_bare_til_verifiserte_adresser():
    """En uverifisert e-post i profilen er en PÅSTAND fra en IdP, ikke et
    bevis. Et varsel om en fullmaktsrunde skal ikke dit.

    Kontroll: fjern `epost_verifisert`-leddet i `varsel_klaim_epost`, så blir
    denne rød med to mottakere.
    """
    c = _conn()
    try:
        ok = _bruker(c, "ok", "ok@example.test", verifisert=True)
        nei = _bruker(c, "nei", "nei@example.test", verifisert=False)
        _ko(c, ok, "u-" + secrets.token_hex(4))
        _ko(c, nei, "u-" + secrets.token_hex(4))
        c.commit()
        sendt, send = _samler()
        res = varselsender.kjor(c, send=send)
        _kontekst(c)
        assert res["sendt"] == 1, res
        assert [t for t, _e, _x in sendt] == ["ok@example.test"]
    finally:
        c.close()


@pg
def test_samme_varsel_sendes_ikke_to_ganger():
    """Sekvensielt: en rad som er sendt er ute av køen for godt.

    Dette er den enkle halvdelen — «neste kjøring etter sendt». Den samtidige
    halvdelen, der kjøring nr. 2 starter mens nr. 1 står i SMTP-kallet, måles
    i `test_to_samtidige_sendere_sender_ikke_samme_epost_to_ganger`.
    """
    c = _conn()
    try:
        b = _bruker(c, "en", "en@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        sendt, send = _samler()
        assert varselsender.kjor(c, send=send)["sendt"] == 1
        _kontekst(c)
        assert varselsender.kjor(c, send=send)["sendt"] == 0, (
            "andre kjøring sendte på nytt")
        assert len(sendt) == 1
    finally:
        c.close()


@pg
def test_en_adresse_som_feiler_stopper_ikke_resten():
    c = _conn()
    try:
        d = _bruker(c, "daarlig", "daarlig@example.test")
        g = _bruker(c, "god", "god@example.test")
        _ko(c, d, "u-" + secrets.token_hex(4))
        _ko(c, g, "u-" + secrets.token_hex(4))
        c.commit()
        sendt = []

        def send(til, emne, tekst):
            if til == "daarlig@example.test":
                raise RuntimeError("mottaker avviste")
            sendt.append(til)

        res = varselsender.kjor(c, send=send)
        _kontekst(c)
        assert res["sendt"] == 1 and res["feilet"] == 1, res
        assert sendt == ["god@example.test"]
        # Den feilede raden står IGJEN i portalen — innboksen er sannheten.
        assert varsel.antall_uleste(c, tenant=TEN, bruker_id=d) == 1
    finally:
        c.close()


@pg
def test_uten_smtp_oppsett_roeres_koen_ikke(monkeypatch):
    """Et manglende oppsett er en DRIFTSTILSTAND, ikke en egenskap ved
    varselet. Å brenne forsøkstelleren på det ville stille kastet varsler som
    er helt i orden.
    """
    for k in ("VERT", "PORT", "BRUKER", "PASSORD", "AVSENDER"):
        monkeypatch.delenv(f"DISPONIT_SMTP_{k}", raising=False)
    c = _conn()
    try:
        b = _bruker(c, "urort", "urort@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        res = varselsender.kjor(c)
        _kontekst(c)
        assert res["grunn"] == "smtp_ikke_konfigurert", res
        st = c.execute("SELECT epost_status, epost_forsok FROM varsel"
                       " WHERE tenant=%s AND bruker_id=%s",
                       (TEN, b)).fetchone()
        assert st == ("koet", 0), f"køen ble rørt: {st}"
    finally:
        c.close()


@pg
def test_teksten_rendres_fra_locale_med_parametre():
    c = _conn()
    try:
        b = _bruker(c, "tekst", "tekst@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        _til, emne, tekst = sendt[0]
        assert "{policy_id}" not in tekst and "{gjenstaar}" not in tekst, (
            f"plassholdere står igjen: {tekst!r}")
        assert "UTVIDER" in tekst, f"parametrene kom ikke med: {tekst!r}"
        assert emne and not emne.startswith("varsel."), (
            f"emnet er en rå nøkkel: {emne!r}")
    finally:
        c.close()


def test_locale_finnes_uten_at_driftsstien_finnes(monkeypatch):
    """Senderen finner `locales/` fra SIN EGEN plassering, ikke fra en
    hardkodet driftssti.

    Roten var `/opt/disponit/aktiv` når `DISPONIT_REPO` manglet — sant på
    staging og ingen andre steder. I CI fantes ikke stien, og senderen kastet
    `FileNotFoundError` på hver eneste e-post: den kunne altså ikke prøves der
    den bygges. Modulen ligger i det samme repoet som `locales/`, så den vet
    selv hvor de er.

    Denne testen er med vilje uten `@pg`: den skal kjøre overalt, for det var
    nettopp «kjører bare ett sted» som var feilen.
    """
    monkeypatch.delenv("DISPONIT_REPO", raising=False)
    tekster = varselsender._locale("nb")
    assert tekster.get("varsel.attestering_venter"), \
        "locale-settet ble ikke funnet uten driftsstien"
    # Ukjent språk faller til nb i stedet for å kaste.
    assert varselsender._locale("zz").get("varsel.attestering_venter")
    # …og teksten er faktisk en setning, ikke nøkkelen som falt gjennom.
    tekst = varselsender.rendre(tekster, "varsel.attestering_venter",
                                {"policy_id": "p", "runde": 1,
                                 "risikoklasse": "UTVIDER", "gjenstaar": 2})
    assert "UTVIDER" in tekst and "{" not in tekst, f"uferdig tekst: {tekst!r}"


def test_rendre_viser_ukjent_nokkel_i_stedet_for_tomhet():
    """En manglende oversettelse skal være SYNLIG. En tom e-post forteller
    ingenting; en rå nøkkel forteller sannheten."""
    assert varselsender.rendre({}, "varsel.finnes.ikke", {}) \
        == "varsel.finnes.ikke"


def test_rendre_viser_datoer_som_i_portalen():
    """Eier 5/12: e-posten sa «2026-12-06», portalen «06.12.2026». Samme
    regel begge steder: en ren ISO-dato vises norsk, alt annet står urørt —
    også et tidsstempel og en dato inne i en lengre verdi."""
    tekster = {"k": "Frist {frist}, {n} dager, {ts}, {ref}"}
    assert varselsender.rendre(tekster, "k", {
        "frist": "2026-12-06", "n": 7, "ts": "2026-12-06T10:00:00Z",
        "ref": "sak 2026-12-06"}) \
        == "Frist 06.12.2026, 7 dager, 2026-12-06T10:00:00Z, sak 2026-12-06"
    # Den ekte fristteksten, med parametrene sveipen skriver (096).
    nb = varselsender._locale("nb")
    tekst = varselsender.rendre(nb, "varsel.pliktfrist", {
        "tittel": "MVA-melding", "dogn_for": 7, "frist": "2026-12-06"})
    assert "06.12.2026" in tekst and "2026-12-06" not in tekst, tekst


# ---------------------------------------------------------------------------
# SPRÅKET. Løftet er mottakerens språk der hun har valgt, og installasjonens
# der hun ikke har. Innboksen har alltid holdt den første halvdelen — den
# rendrer nøkkelen i nettleseren med leserens eget valg. E-posten kunne ikke
# før `varselvalg.sprak` (028) ga serveren noe å slå opp.
#
# Testene under måler BEGGE halvdelene, og grensen mellom dem. Den grensen er
# der feilen satt: så lenge «ikke valgt» ble lagret som 'nb', fikk senderen
# alltid en gyldig verdi og tok den for et valg — og installasjonens
# `DISPONIT_VARSEL_SPRAK` var virkningsløs for nettopp den gruppen den fantes
# for (Codex P2, migrasjon 031). Uten disse testene ville «det er sånn med
# vilje» og «det er en feil ingen har sett» sett helt like ut i koden.
# ---------------------------------------------------------------------------

def test_spraket_er_installasjonens_valg_og_ikke_en_konstant(monkeypatch):
    """`DISPONIT_VARSEL_SPRAK` velger språket; `nb` er standarden.

    Uten dette leddet var «nb» en standardverdi i signaturen til `kjor`, og en
    engelskspråklig installasjon måtte endre kode for å få engelsk e-post —
    eller finne den ene kalleren og gi den et argument. Testen er uten `@pg`:
    den måler valget, ikke køen.
    """
    import importlib

    monkeypatch.setenv("DISPONIT_VARSEL_SPRAK", "en")
    modul = importlib.reload(varselsender)
    try:
        assert modul.SPRAK == "en"
        monkeypatch.delenv("DISPONIT_VARSEL_SPRAK")
        assert importlib.reload(varselsender).SPRAK == "nb", \
            "standarden er ikke lenger plattformens reservespråk"
    finally:
        # Modulen er delt med de andre testene i denne filen; last den
        # tilbake til miljøet de kjører i.
        importlib.reload(varselsender)


@pg
def test_epost_rendres_paa_MOTTAKERENS_sprak():
    """Løftet var mottakerens språk; kjøringen brukte ETT (Codex P2).

    Forgjengeren av denne testen låste den motsatte oppførselen fast og sa
    eksplisitt at den skulle skrives om den dagen klaimet bar språket. Den
    dagen er nå: `varselvalg.sprak` (028) settes av flaten når valget lagres,
    klaimet returnerer det per rad, og senderen rendrer hver e-post riktig i
    én og samme kjøring.

    To mottakere: én med engelsk valgt, én uten valg i det hele tatt. Den
    engelske får engelsk emne og tekst; den uten valg får standardspråket —
    ikke ingenting, og ikke den andres.

    Kontroll: la senderen bruke ett locale for hele kjøringen igjen, så blir
    denne rød på det engelske emnet.
    """
    c = _conn()
    try:
        en = _bruker(c, "engelsk", "en@example.test")
        nb = _bruker(c, "norsk", "nb@example.test")
        varsel.sett_kanal(c, tenant=TEN, bruker_id=en,
                          kanal="epost_og_portal", sprak="en")
        _ko(c, en, "u-" + secrets.token_hex(4))
        _ko(c, nb, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        per = {til: (emne, tekst) for til, emne, tekst in sendt}
        assert "en@example.test" in per and "nb@example.test" in per, per.keys()
        emne_en, tekst_en = per["en@example.test"]
        emne_nb, _t = per["nb@example.test"]
        assert "waiting" in emne_en, f"engelsk mottaker fikk: {emne_en!r}"
        assert "venter" in emne_nb, f"norsk mottaker fikk: {emne_nb!r}"
        assert "attestation" in tekst_en, (
            f"kroppen fulgte ikke mottakerens språk: {tekst_en!r}")
    finally:
        c.close()


@pg
def test_uten_eget_valg_gjelder_INSTALLASJONENS_sprak():
    """Den som ikke har valgt, er ikke norsk (Codex P2).

    `varselvalg.sprak` var `NOT NULL DEFAULT 'nb'`, og klaimet avsluttet med
    `coalesce(…, 'nb')`. Senderen fikk derfor ALLTID en gyldig verdi, og
    `(sprak or SPRAK)` — installasjonens valg — var uoppnåelig. På en
    installasjon satt opp med `DISPONIT_VARSEL_SPRAK=en` fikk hver mottaker
    uten eget valg e-posten på norsk. Innstillingen var virkningsløs for
    nettopp den gruppen den fantes for.

    Tre mottakere, fordi funnet har tre utganger og bare den midterste var
    feil:
      * INGEN `varselvalg`-rad → installasjonens språk;
      * rad, men uten uttrykt språk (kanalvalg fra en klient som ikke sender
        det) → installasjonens språk. Det var her 'nb' ble skrevet som om
        brukeren hadde valgt;
      * rad med uttrykt 'nb' → norsk, selv om installasjonen er engelsk.
        Uten den siste kunne funnet «fikses» ved å la installasjonen
        overkjøre alle, og det ville vært samme feil speilvendt.

    `sprak="en"` sendes til `kjor` i stedet for å settes i miljøet: det er
    samme ledd (`sprak or SPRAK`), og modulkonstanten leses ved import.
    """
    c = _conn()
    try:
        ingen = _bruker(c, "ingenrad", "ingen@example.test")
        tom = _bruker(c, "tomtsprak", "tom@example.test")
        valgt = _bruker(c, "valgtnb", "valgt@example.test")
        # Ingen `sett_kanal` for `ingen` — den har ikke noen rad i det hele
        # tatt, som er tilstanden enhver bruker har før hun rører innboksen.
        varsel.sett_kanal(c, tenant=TEN, bruker_id=tom,
                          kanal="epost_og_portal")
        varsel.sett_kanal(c, tenant=TEN, bruker_id=valgt,
                          kanal="epost_og_portal", sprak="nb")
        lagret = c.execute(
            "SELECT sprak FROM varselvalg WHERE tenant=%s AND bruker_id=%s",
            (TEN, tom)).fetchone()[0]
        assert lagret is None, (
            f"kanalvalg uten språk ble lagret som {lagret!r} — da finnes ikke"
            " «ikke uttrykt» lenger, og driftens valg er uoppnåelig")
        for b in (ingen, tom, valgt):
            _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        sendt, send = _samler()
        varselsender.kjor(c, send=send, sprak="en")
        _kontekst(c)
        per = {til: emne for til, emne, _t in sendt}
        for adr in ("ingen@example.test", "tom@example.test",
                    "valgt@example.test"):
            assert adr in per, f"{adr} fikk ingen e-post: {sorted(per)}"
        assert "waiting" in per["ingen@example.test"], (
            f"uten rad fulgte ikke installasjonen: {per['ingen@example.test']!r}")
        assert "waiting" in per["tom@example.test"], (
            f"uten uttrykt språk fulgte ikke installasjonen:"
            f" {per['tom@example.test']!r}")
        assert "venter" in per["valgt@example.test"], (
            f"et uttrykt 'nb' ble overkjørt av installasjonen:"
            f" {per['valgt@example.test']!r}")
    finally:
        c.close()


def test_031_nuller_de_historiske_nb_ene_innenfor_RLS_vinduet():
    """Engangsnullingen i 031, målt på KILDEN — den kan ikke måles på basen.

    Migrasjonen kjører én gang, og etter den er en lagret 'nb' et EKTE
    uttrykk. En test som skrev 'nb' og så etter NULL ville altså måle noe
    annet enn det den later som. Det som derimot kan brekke stille, er
    REKKEFØLGEN, og den måles her (Codex P2 på #71):

    * FØR `DROP NOT NULL` ville UPDATE-en feilet — høyt, og altså ufarlig.
    * UTENFOR `NO FORCE ROW LEVEL SECURITY` ville den truffet NULL RADER:
      `varselvalg` står med FORCE (026), politikken `tenant_isolasjon`
      sammenligner mot `current_setting('disponit.tenant')`, og den er uset
      under migrering. Migrasjonen ville gått grønn uten å ha gjort noe, og
      funnet stått som lukket. Det er den utgangen denne testen finnes for.
    """
    sql = (Path(__file__).resolve().parents[1] / "db/migrations"
           / "031_varsel_sprak_ikke_uttrykt.sql").read_text(encoding="utf-8")
    # Bare den SKREVNE teksten her: `_setninger` gir også en maskert form og
    # «står setningen under en vakt», og begge er ACL-avspillingens spørsmål,
    # ikke rekkefølgens. Maskeringen ville dessuten strøket nettopp `'nb'`.
    setninger = [s for s, _maskert, _under_vakt in _setninger(sql)]

    def hvor(nal):
        traff = [i for i, s in enumerate(setninger) if nal in s]
        assert len(traff) == 1, f"{nal!r} forventet én gang, fikk {traff}"
        return traff[0]

    nulling = hvor("update varselvalg set sprak = null")
    assert "where sprak = 'nb'" in setninger[nulling], (
        "nullingen skal treffe 'nb' og bare 'nb' — en lagret 'en' kunne bare"
        " komme fra en klient som uttrykkelig sendte den")
    assert hvor("drop not null") < nulling, "NOT NULL må være borte først"
    assert (hvor("varselvalg no force row level security") < nulling
            < hvor("varselvalg force row level security")), (
        "nullingen står utenfor RLS-vinduet og ville truffet null rader —"
        " grønn migrasjon, uendret data")


@pg
def test_feilet_epost_prøves_igjen_etter_backoff():
    """En feilet sending er IKKE endelig.

    Klaimet tar bare `koet`, så uten re-køing var `feilet` en blindvei og
    forsøkstelleren død kode: ett forbigående SMTP-hikk mistet e-posten for
    godt. Re-køingen er et eget steg nettopp for å beholde garantien om at
    `koet` er den eneste tilstanden et klaim kan ta fra.

    Kontroll: fjern `varsel_rekoe`-kallet i `kjor`, så blir denne rød.
    """
    c = _conn()
    try:
        b = _bruker(c, "retry", "retry@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()

        def alltid_feil(til, emne, tekst):
            raise RuntimeError("midlertidig")

        assert varselsender.kjor(c, send=alltid_feil)["feilet"] == 1
        _kontekst(c)
        # Umiddelbart etterpå skal den IKKE prøves igjen — backoff.
        sendt, send = _samler()
        assert varselsender.kjor(c, send=send)["sendt"] == 0, "ingen backoff"
        _kontekst(c)
        # Skru tiden tilbake, og den skal komme tilbake i køen.
        c.execute("UPDATE varsel SET epost_ts = now() - interval '1 hour'"
                  " WHERE tenant=%s AND bruker_id=%s", (TEN, b))
        c.commit()
        _kontekst(c)
        assert varselsender.kjor(c, send=send)["sendt"] == 1, (
            "en feilet e-post ble aldri prøvd igjen")
    finally:
        c.close()


@pg
def test_retryen_stopper_eksakt_paa_maks_forsok(monkeypatch):
    """Den andre halvdelen av retry-løftet: den slutter å prøve.

    Testen over viser at en feilet e-post kommer TILBAKE i køen. Uten et tak
    målt like presist er det løftet like farlig som blindveien var: en adresse
    som aldri tar imot ville banket på hvert 15. minutt i evighet, og
    `MAKS_FORSOK` ville vært en konstant ingen test hadde sett virke.

    Backoffen skrus av ved å skru KLOKKA tilbake mellom rundene, ikke ved å
    sette den til null — da måles taket og backoffen hver for seg, og en
    runde som stoppet fordi backoffen bet ville ikke kunne forveksles med en
    runde som stoppet fordi taket bet.
    """
    monkeypatch.setattr(varselsender, "MAKS_FORSOK", 2)
    c = _conn()
    try:
        b = _bruker(c, "maks", "maks@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()

        forsokt = []

        def alltid_feil(til, emne, tekst):
            forsokt.append(til)
            raise RuntimeError("mottaker avviser alltid")

        for _ in range(5):
            varselsender.kjor(c, send=alltid_feil)
            _kontekst(c)
            c.execute("UPDATE varsel SET epost_ts = now() - interval '1 hour'"
                      " WHERE tenant=%s AND bruker_id=%s", (TEN, b))
            c.commit()
            _kontekst(c)

        assert len(forsokt) == 2, (
            f"{len(forsokt)} forsøk, ikke MAKS_FORSOK=2 — taket bet ikke der "
            "det skulle")
        st = c.execute("SELECT epost_status, epost_forsok FROM varsel"
                       " WHERE tenant=%s AND bruker_id=%s",
                       (TEN, b)).fetchone()
        assert st == ("feilet", 2), f"endetilstanden er ikke terminal: {st}"
        # Og raden står IGJEN i portalen. E-posten er kopien; innboksen er
        # sannheten, og den skal ikke kunne gå tapt med den siste sendingen.
        assert varsel.antall_uleste(c, tenant=TEN, bruker_id=b) == 1
    finally:
        c.close()


# ---------------------------------------------------------------------------
# Codex P1 (PR-068): plukket er et KLAIM, ikke en lesning.
#
# Testene over er sekvensielle og beviser bare «neste kjøring etter sendt».
# Funnet var det de ikke rørte: to kjøringer som OVERLAPPER. Timeren går hvert
# 5. minutt, en treg SMTP-server gjør en kjøring lengre enn det, og med et
# plukk som bare LESTE `koet` hentet begge samme rad, sendte begge e-posten og
# konkurrerte om statusen etterpå. At den andre UPDATE-en traff null rader er
# en opplysning som kommer for sent — SMTP er utført.
# ---------------------------------------------------------------------------

@pg
def test_to_samtidige_sendere_sender_ikke_samme_epost_to_ganger():
    """To forbindelser, og den andre starter INNE i den førstes SMTP-kall.

    Krysningen er hele poenget: kjører de etter hverandre, er selv det gamle
    plukket trygt. `send`-callbacken er nøyaktig det stedet der en ekte sender
    står og venter på en server, så en kjøring nr. 2 som starter der er den
    overlappen driften faktisk får.

    Kontroll: bytt `varsel_klaim_epost` tilbake til et plukk som bare SELECTer
    `koet`, og denne blir rød på at nr. 2 sendte den samme e-posten en gang
    til.

    Det assertes på MIN adresse og ikke på tellerne: senderen er kryss-tenant,
    så begge kjøringene tar med seg det andre tester har lagt i køen.
    """
    c1 = _conn()
    c2 = _conn()
    minadresse = "samtidig@example.test"
    try:
        b = _bruker(c1, "samtidig", minadresse)
        _ko(c1, b, "u-" + secrets.token_hex(4))
        c1.commit()

        en: list[str] = []
        to: list[str] = []
        krysset: list[str] = []

        def send_en(til, emne, tekst):
            en.append(til)
            if til != minadresse or krysset:
                return
            krysset.append(til)
            # Sett fra en ANNEN forbindelse, midt i sendingen: raden er alt
            # tatt ut av køen. Det er denne tilstanden `kjor` under lener seg
            # på — og den samme som lease-testen fabrikkerer.
            st = c2.execute("SELECT epost_status FROM varsel WHERE tenant=%s"
                            " AND bruker_id=%s", (TEN, b)).fetchone()
            assert st == ("under_sending",), (
                f"raden er {st} midt i sendingen — klaimet ble aldri "
                "committet, og nr. 2 ser den fortsatt som ledig")
            c2.commit()
            varselsender.kjor(c2, send=lambda t, _e, _x: to.append(t))

        res1 = varselsender.kjor(c1, send=send_en)
        _kontekst(c1)

        assert krysset, "krysningen skjedde aldri — testen målte ingenting"
        assert res1["mistet"] == 0, (
            "senderen mistet et klaim den holdt — returverdien fra "
            "statusoppdateringen sier ifra, og den skal leses")
        assert en.count(minadresse) == 1, en
        assert to.count(minadresse) == 0, (
            "den samtidige senderen sendte den samme e-posten en gang til")
        st = c1.execute("SELECT epost_status, epost_forsok FROM varsel"
                        " WHERE tenant=%s AND bruker_id=%s",
                        (TEN, b)).fetchone()
        assert st == ("sendt", 1), (
            f"{st} — ett forsøk, og det ble talt én gang")
    finally:
        c1.close()
        c2.close()


@pg
def test_klaim_fra_en_doed_kjoring_kommer_tilbake_naar_leasen_loper_ut():
    """Prisen for å ta raden ut av køen FØR sendingen: dør prosessen der, er
    raden klaimet av noen som ikke finnes.

    Uten en lease ville den blitt liggende `under_sending` for alltid — en
    stille tilstand ingen overvåker, og et varsel som aldri når frem. Med
    leasen kommer den tilbake, men først når den har løpt ut: en lease som
    utløper mens sendingen pågår ville gjenskapt nøyaktig den dobbeltsendingen
    klaimet finnes for å hindre. Begge halvdelene måles her.

    Krasjen fabrikkeres med en direkte UPDATE og ikke ved å drepe et ekte
    klaim, av én grunn: klaimet er kryss-tenant og kan ikke siktes på én rad,
    så et avbrutt ekte klaim ville etterlatt ANDRE testers rader låst til
    leasen løp ut. At tilstanden er den samme som klaimet skriver, er målt i
    testen over — fra en annen forbindelse, midt i sendingen.
    """
    c = _conn()
    try:
        b = _bruker(c, "krasj", "krasj@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        # …og RETURNING, ikke bare UPDATE: uten konteksten over filtrerer RLS
        # bort raden, krasjen blir aldri fabrikkert, og testen måler at en
        # helt vanlig `koet`-rad blir sendt — grønn på feil grunnlag hvis den
        # hadde stått uten lease, rød og forvirrende når leasen virker.
        assert c.execute("UPDATE varsel SET epost_status='under_sending',"
                         " epost_ts=now(), epost_forsok=1"
                         " WHERE tenant=%s AND bruker_id=%s RETURNING id",
                         (TEN, b)).fetchall(), "krasjen ble aldri fabrikkert"
        c.commit()
        _kontekst(c)

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt if t == "krasj@example.test"] == [], (
            "raden ble tatt tilbake mens sendingen kunne pågå — leasen bet "
            "ikke")

        # Skru klokka forbi leasen, og den skal komme tilbake i køen.
        c.execute("UPDATE varsel SET epost_ts = now() - interval '2 hours'"
                  " WHERE tenant=%s AND bruker_id=%s", (TEN, b))
        c.commit()
        _kontekst(c)
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt
                if t == "krasj@example.test"] == ["krasj@example.test"], (
            "et klaim fra en død kjøring ble aldri gjenopptatt")
        st = c.execute("SELECT epost_status, epost_forsok FROM varsel"
                       " WHERE tenant=%s AND bruker_id=%s",
                       (TEN, b)).fetchone()
        # Forsøket som døde er TALT: et forsøk er noe som er påbegynt, ellers
        # ville en krasjsløyfe aldri nådd taket.
        assert st == ("sendt", 2), st
    finally:
        c.close()


@pg
def test_et_utloept_klaim_kan_ikke_fullfoere_erstatterens_sending():
    """Codex P2: fullføringen må gjelde DETTE klaimet, ikke bare denne raden.

    Leasen gjør at én rad kan være klaimet to ganger etter hverandre, og med
    et gjerde på `id` + `under_sending` alene kunne den FØRSTE senderen
    fullføre den ANDRE sitt levende klaim: A pauses forbi leasen, re-køingen
    løfter raden tilbake, B klaimer og står i SMTP-kallet — og der er raden
    `under_sending` igjen, altså akkurat det A sin oppdatering spurte etter.
    A skrev da `sendt` over B sin sending, og B fant ingenting å skrive
    resultatet sitt på: en e-post som faktisk gikk ut, uten en rad som sier
    hva som skjedde med den.

    Krysningen ligger inne i `send`, som i samtidighetstesten: det er der en
    ekte sender står og venter på en server, og det eneste øyeblikket B sitt
    klaim er levende.

    Kontroll: fjern `AND epost_klaim = p_klaim` fra `varsel_sett_epoststatus`,
    og A sin sene fullføring blir sann — testen blir rød på at B sitt klaim
    ble skrevet over.
    """
    c1 = _conn()
    c2 = _conn()
    minadresse = "utloept@example.test"
    try:
        b = _bruker(c1, "utloept", minadresse)
        _ko(c1, b, "u-" + secrets.token_hex(4))
        c1.commit()
        _kontekst(c1)

        # A sitt klaim, fabrikkert med en direkte UPDATE av samme grunn som i
        # lease-testen: et ekte klaim er kryss-tenant og kan ikke siktes på én
        # rad. Tokenet er en fersk uuid — nøyaktig det klaimet selv skriver.
        # Klokka står alt forbi leasen, så re-køingen i `kjor` tar den.
        vid, tokena = c1.execute(
            "UPDATE varsel SET epost_status='under_sending', epost_forsok=1,"
            " epost_klaim=gen_random_uuid(),"
            " epost_ts=now() - interval '2 hours'"
            " WHERE tenant=%s AND bruker_id=%s"
            " RETURNING id, epost_klaim", (TEN, b)).fetchone()
        c1.commit()
        _kontekst(c1)

        krysset: list[str] = []
        sendt: list[str] = []

        def send_b(til, _emne, _tekst):
            sendt.append(til)
            if til != minadresse or krysset:
                return
            krysset.append(til)
            _kontekst(c1)
            # B holder raden NÅ. Tokenet er et annet enn A sitt — klaimet
            # skriver en fersk uuid hver gang, og re-køingen nullet A sin.
            st, tokenb = c1.execute(
                "SELECT epost_status, epost_klaim FROM varsel WHERE id=%s",
                (vid,)).fetchone()
            assert st == "under_sending", f"raden er {st}, ikke B sitt klaim"
            assert tokenb is not None and tokenb != tokena, (
                "klaimet gjenbrukte tokenet fra det utløpte klaimet — da "
                "skiller ingenting de to fra hverandre")
            # …og her våkner A, midt i B sin sending.
            assert c1.execute(
                "SELECT varsel_sett_epoststatus(%s,%s,'sendt',NULL)",
                (vid, tokena)).fetchone()[0] is False, (
                "et utløpt klaim fullførte erstatterens sending")
            c1.commit()
            _kontekst(c1)
            st, token = c1.execute(
                "SELECT epost_status, epost_klaim FROM varsel WHERE id=%s",
                (vid,)).fetchone()
            assert (st, token) == ("under_sending", tokenb), (
                f"({st}, {token}) — A rørte B sitt klaim likevel")
            c1.commit()

        res = varselsender.kjor(c2, send=send_b)
        _kontekst(c1)

        assert krysset, "krysningen skjedde aldri — testen målte ingenting"
        assert sendt.count(minadresse) == 1, sendt
        assert res["mistet"] == 0, (
            "B mistet sitt eget klaim — fullføringen krever tokenet, og B "
            "hadde det")
        st = c1.execute("SELECT epost_status, epost_klaim, epost_forsok"
                        " FROM varsel WHERE id=%s", (vid,)).fetchone()
        # `sendt`, av B, og tokenet er nullet: raden er ikke klaimet av noen.
        assert st == ("sendt", None, 2), st
    finally:
        c1.close()
        c2.close()


@pg
def test_avmelding_overlever_at_klaimet_kommer_tilbake_fra_en_lease():
    """Codex P2: en gjenopptatt rad arvet ikke avmeldingen.

    `sett_kanal` avlyser hele køen (`I_KO`), men lar en rad som er
    `under_sending` stå — med vilje: den er i et SMTP-kall, og en e-post som
    er ute kan ikke kalles hjem. Døde senderen FØR sendingen, løftet leasen
    raden blindt tilbake til `koet`, og avmeldingen var borte: den hadde alt
    kjørt, og ingen kjører den igjen. Mottakeren fikk e-posten hun sa nei til.

    Rekkefølgen her er nettopp den: krasjen fabrikkeres FØRST, avmeldingen
    kommer ETTERPÅ og ser derfor ikke raden — akkurat som i drift.

    Målt gjennom SENDEREN, ikke bare på kolonnen: det er re-køingen som er den
    ene halvdelen, og klaimet den andre.

    Kontroll: ta CASE-uttrykket ut av `varsel_rekoe`, og raden kommer tilbake
    som `koet` — da bet klaimets eget `varselvalg`-filter i stedet, og
    e-posten går fortsatt ikke ut, men statusen forteller ikke lenger hvorfor.
    """
    c = _conn()
    try:
        b = _bruker(c, "leaseav", "leaseav@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        # Klaimet som døde, med leasen alt utløpt.
        assert c.execute("UPDATE varsel SET epost_status='under_sending',"
                         " epost_ts=now() - interval '2 hours', epost_forsok=1"
                         " WHERE tenant=%s AND bruker_id=%s RETURNING id",
                         (TEN, b)).fetchall(), "krasjen ble aldri fabrikkert"
        c.commit()
        _kontekst(c)
        # Avmeldingen kommer nå — og skal IKKE røre den klaimede raden.
        varsel.sett_kanal(c, tenant=TEN, bruker_id=b, kanal="kun_portal")
        c.commit()
        _kontekst(c)
        assert c.execute("SELECT epost_status FROM varsel WHERE tenant=%s"
                         " AND bruker_id=%s", (TEN, b)).fetchone()[0] \
            == "under_sending", (
            "forutsetningen holder ikke: avmeldingen tok det aktive klaimet")

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt if t == "leaseav@example.test"] == [], (
            "en avmeldt rad ble sendt etter at leasen løftet den tilbake")
        assert c.execute("SELECT epost_status FROM varsel WHERE tenant=%s"
                         " AND bruker_id=%s", (TEN, b)).fetchone()[0] \
            == "ikke_aktuelt", (
            "raden kom tilbake i køen i stedet for å bli avlyst — den ville"
            " blitt liggende og bli forsøkt igjen ved hver kjøring")
    finally:
        c.close()


@pg
def test_kjoringen_stanser_paa_fristen_og_alltid_mellom_to_rader(monkeypatch):
    """Codex P2: `GRENSE` er et tak i ANTALL, uniten hadde et tak i TID.

    De to hang ikke sammen: 50 SMTP-kall à 20 s sokkeltimeout kan bruke langt
    mer enn `TimeoutStartSec`, så en legitim kjøring ble drept midt i bunken.
    Og det farlige var ikke avbruddet, men HVOR det landet — traff SIGTERM
    mellom et akseptert SMTP-kall og statusoppdateringen, sto raden
    `under_sending` med et dødt klaim, og leasen sendte e-posten om igjen.

    Det som måles er derfor ikke bare AT kjøringen gir seg, men HVOR: hver rad
    skal være enten ferdig eller aldri påbegynt. Ingen rad står igjen
    `under_sending` etter at fristen bet, og ingen rad ble sendt uten at
    resultatet ble skrevet.

    Fristen settes til 0 så den biter etter første runde, og `send` teller —
    ingen klokke å vente på.

    Kontroll: flytt fristsjekken ned etter klaimet, og raden som ble klaimet
    står igjen `under_sending`.
    """
    monkeypatch.setattr(varselsender, "FRIST_S", 0)
    c = _conn()
    try:
        b = _bruker(c, "frist", "frist@example.test")
        for _ in range(3):
            _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        sendt, send = _samler()
        res = varselsender.kjor(c, send=send)
        _kontekst(c)

        assert res["stanset"] == "frist", (
            f"kjøringen stanset på {res['stanset']!r}, ikke på fristen")
        assert res["sendt"] == 1 and len(sendt) == 1, (
            f"fristen bet ikke etter første rad: {res}")
        # Det avgjørende: ingenting står igjen halvveis.
        rester = c.execute(
            "SELECT epost_status, count(*) FROM varsel WHERE tenant=%s"
            " AND bruker_id=%s GROUP BY 1 ORDER BY 1", (TEN, b)).fetchall()
        assert dict(rester) == {"koet": 2, "sendt": 1}, (
            f"kjøringen stanset midt i en rad: {rester}")

        # Og resten tas av neste kjøring — køen er tilstanden.
        monkeypatch.setattr(varselsender, "FRIST_S", 240)
        res2 = varselsender.kjor(c, send=send)
        _kontekst(c)
        assert res2["sendt"] == 2 and res2["stanset"] == "tom", res2
        assert len(sendt) == 3
    finally:
        c.close()


@pg
def test_en_lest_rad_som_kommer_tilbake_fra_en_lease_blir_avlyst():
    """Codex P2: en gjenopptatt rad arvet heller ikke LESNINGEN.

    Samme hull som avmeldingen, men denne veien endte ikke i en unødig
    e-post — den endte i en rad som ble liggende for alltid.

    `merk_lest` (og `pensjoner_runde`, som setter `lest_ts` på samme vis)
    avlyser bare `I_KO` og lar `under_sending` stå: raden er i et SMTP-kall.
    Døde senderen før sendingen, løftet leasen den blindt til `koet` — og der
    stanset den. Klaimet krever `lest_ts IS NULL`, så det tok den aldri igjen,
    og re-køingen ser bare `feilet` og `under_sending`, så den kom aldri
    hit heller. Rad, indeksplass og køtall sto der i evighet for en e-post
    ingen skulle sendt.

    Målt over TO kjøringer, for det er nettopp den andre som var beviset:
    den første er der re-køingen skjer, og hadde raden bare blitt `koet`,
    ville den vært like klaimbar-og-avvist i hver eneste kjøring etter det.

    Kontroll: ta `lest_ts IS NOT NULL` ut av CASE-uttrykket i `varsel_rekoe`,
    så står raden `koet` etter begge kjøringene.
    """
    c = _conn()
    try:
        b = _bruker(c, "leaselest", "leaselest@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        vid = c.execute("SELECT id FROM varsel WHERE tenant=%s AND"
                        " bruker_id=%s", (TEN, b)).fetchone()[0]
        # Klaimet som døde, med leasen alt utløpt.
        assert c.execute("UPDATE varsel SET epost_status='under_sending',"
                         " epost_ts=now() - interval '2 hours', epost_forsok=1"
                         " WHERE id=%s RETURNING id", (vid,)).fetchall(), \
            "krasjen ble aldri fabrikkert"
        c.commit()
        _kontekst(c)
        # Lesningen kommer nå — og skal IKKE røre det klaimede varselet.
        assert varsel.merk_lest(c, tenant=TEN, bruker_id=b, varsel_id=vid)
        c.commit()
        _kontekst(c)
        assert c.execute("SELECT epost_status FROM varsel WHERE id=%s",
                         (vid,)).fetchone()[0] == "under_sending", (
            "forutsetningen holder ikke: lesningen tok det aktive klaimet")

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt if t == "leaselest@example.test"] \
            == [], "et lest varsel ble sendt etter at leasen løftet det tilbake"
        assert c.execute("SELECT epost_status FROM varsel WHERE id=%s",
                         (vid,)).fetchone()[0] == "ikke_aktuelt", (
            "raden kom tilbake som `koet` — der kan verken klaimet"
            " (`lest_ts IS NULL`) eller re-køingen nå den igjen, og den blir"
            " liggende som kø for alltid")

        # Andre kjøring: ingenting å gjøre, og ingenting som endrer seg.
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert sendt == [], "raden ble sendt ved en senere kjøring"
        assert c.execute("SELECT epost_status FROM varsel WHERE id=%s",
                         (vid,)).fetchone()[0] == "ikke_aktuelt"
    finally:
        c.close()


@pg
def test_klaimet_tar_aldri_en_avmeldt_rad_uansett_hvordan_den_kom_i_koen():
    """Den siste porten før SMTP spør om kanalvalget selv.

    Re-køingen avlyser de radene DEN slipper gjennom, men klaimet kan ikke
    lene seg på at det er den eneste veien inn i `koet`: en rad som havnet der
    på en måte ingen har tenkt på ennå, ville gått rett ut. Samme
    begrunnelse som `lest_ts IS NULL` i klaimets eget filter.

    Avmeldingen skrives her direkte i `varselvalg` og ikke gjennom
    `sett_kanal`, nettopp for å FORBIGÅ oppryddingen: det som måles er
    klaimet alene.

    Kontroll: fjern `NOT EXISTS … kun_portal` fra klaimet, så blir denne rød.
    """
    c = _conn()
    try:
        b = _bruker(c, "klaimav", "klaimav@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.execute("INSERT INTO varselvalg (tenant, bruker_id, kanal)"
                  " VALUES (%s,%s,'kun_portal') ON CONFLICT (tenant, bruker_id)"
                  " DO UPDATE SET kanal='kun_portal'", (TEN, b))
        c.commit()
        _kontekst(c)

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt if t == "klaimav@example.test"] == [], (
            "klaimet tok en rad mottakeren har meldt seg av")
        st = c.execute("SELECT epost_status, epost_forsok FROM varsel"
                       " WHERE tenant=%s AND bruker_id=%s",
                       (TEN, b)).fetchone()
        # Urørt: ikke klaimet, og forsøkstelleren ikke brent.
        assert st == ("koet", 0), st
    finally:
        c.close()


@pg
def test_avmelding_stopper_ogsaa_en_rad_som_venter_paa_nytt_forsok():
    """Køen er ikke `koet` alene lenger, og de som AVLYSER en sending må mene
    det samme som den som sender.

    En feilet rad ligger og venter på at backoffen skal løpe ut; da løfter
    `varsel_rekoe` den tilbake til `koet`. En avmelding som bare tok `koet`
    avlyste derfor bare det som tilfeldigvis ikke hadde feilet ennå — og
    e-posten hun nettopp sa nei til gikk ut ved neste timerkjøring likevel.
    Samme kobling som resten av denne runden: to steder som må si det samme,
    og ingenting som bandt dem sammen.

    Målt gjennom SENDEREN, ikke bare på kolonnen: det er re-køingen som er den
    andre halvdelen av koblingen, og en assert på `epost_status` rett etter
    avmeldingen ville stått uendret uansett hva `varsel_rekoe` gjør etterpå.

    Kontroll: sett `varsel.I_KO` tilbake til bare `('koet')`, og denne blir
    rød med en e-post til en avmeldt mottaker.
    """
    c = _conn()
    try:
        b = _bruker(c, "avmeldt", "avmeldt@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()

        def alltid_feil(til, emne, tekst):
            raise RuntimeError("midlertidig")

        varselsender.kjor(c, send=alltid_feil)
        _kontekst(c)
        # Hun melder seg av MENS raden ligger og venter på nytt forsøk.
        varsel.sett_kanal(c, tenant=TEN, bruker_id=b, kanal="kun_portal")
        c.commit()
        _kontekst(c)
        # …og så løper backoffen ut.
        c.execute("UPDATE varsel SET epost_ts = now() - interval '1 hour'"
                  " WHERE tenant=%s AND bruker_id=%s", (TEN, b))
        c.commit()
        _kontekst(c)

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt
                if t == "avmeldt@example.test"] == [], (
            "e-posten hun meldte seg av fra ble re-køet og sendt likevel")
        st = c.execute("SELECT epost_status FROM varsel WHERE tenant=%s"
                       " AND bruker_id=%s", (TEN, b)).fetchone()
        assert st == ("ikke_aktuelt",), st
        # Varselet står fortsatt i portalen: avmeldingen gjelder kanalen.
        assert varsel.antall_uleste(c, tenant=TEN, bruker_id=b) == 1
    finally:
        c.close()


@pg
def test_lest_i_portalen_gir_ingen_epost():
    """Det vanligste tilfellet: hun sitter i portalen når varselet kommer.

    Timeren går hvert 5. minutt, så vinduet mellom «varselet står i innboksen»
    og «e-posten går ut» er nettopp det vinduet en bruker som er innlogget
    bruker på å lese det. Før fikk hun e-posten likevel — `merk_lest` rørte
    bare `lest_ts`, og raden ble stående `koet`. En e-post om noe hun alt har
    kvittert ut er samme løgn som et varsel om en lukket runde, bare i den
    kanalen hun ikke kan lukke selv.

    Kontroll: ta `epost_status`-leddet ut av `merk_lest`, og denne blir rød på
    at e-posten gikk ut.
    """
    c = _conn()
    try:
        b = _bruker(c, "leser", "leser@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)   # `SET LOCAL` døde med committen; uten den ser RLS null
        rader = varsel.innboks(c, tenant=TEN, bruker_id=b)
        assert len(rader) == 1, rader
        vid = rader[0]["id"]
        assert varsel.merk_lest(c, tenant=TEN, bruker_id=b, varsel_id=vid)
        c.commit()
        _kontekst(c)

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt if t == "leser@example.test"] == [], (
            "e-post om et varsel hun alt hadde lest")
        st = c.execute("SELECT epost_status FROM varsel WHERE id=%s",
                       (vid,)).fetchone()
        assert st == ("ikke_aktuelt",), st
    finally:
        c.close()


@pg
def test_en_rad_bak_i_koen_klaimes_ikke_foer_den_skal_sendes():
    """Codex P2: et bunkeklaim tar radene ut av køen for tidlig.

    Klaimet hentet opptil `GRENSE` rader og committet HELE bunken til
    `under_sending` før det første SMTP-kallet. Rad nummer to lå da klaimet
    mens rad én ble sendt — og `merk_lest`, avmeldingen og pensjoneringen rører
    med vilje ikke `under_sending`, siden en e-post som er i luften ikke kan
    kalles hjem. For radene BAK den første var den premissen usann: de var ikke
    i noe SMTP-kall, bare bufret i Python, og de ble sendt likevel.

    Her leser mottakeren av rad to varselet sitt i portalen mens rad én er inne
    i `send()` — nøyaktig det vinduet timeren på fem minutter etterlater. Med
    ett klaim per rad står rad to fortsatt `koet` i det øyeblikket, og
    avlysningen når den.

    Testen sier ikke hvilken av de to som sendes først: begge radene skrives i
    samme transaksjon, så `opprettet` er identisk og FIFO-en er uavgjort. Den
    som kommer først avlyser den andre, og målet er at nøyaktig ÉN e-post går
    ut — det holder uansett hvem av dem det ble.

    Kontroll: bytt klaimet tilbake til `(GRENSE, MAKS_FORSOK)` med en
    `fetchall()` utenfor løkka, så blir denne rød med to sendte e-poster.
    """
    c = _conn()
    annen = _conn()
    try:
        en = _bruker(c, "bunke-en", "bunke-en@example.test")
        to = _bruker(c, "bunke-to", "bunke-to@example.test")
        _ko(c, en, "u-" + secrets.token_hex(4))
        _ko(c, to, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        vid = {b: varsel.innboks(c, tenant=TEN, bruker_id=b)[0]["id"]
               for b in (en, to)}
        andre = {"bunke-en@example.test": to, "bunke-to@example.test": en}

        sendt = []

        def send(til, _emne, _tekst):
            sendt.append(til)
            # Den ANDRE mottakeren leser varselet sitt i portalen mens denne
            # e-posten er inne i SMTP-kallet.
            b = andre[til]
            _kontekst(annen)
            varsel.merk_lest(annen, tenant=TEN, bruker_id=b,
                             varsel_id=vid[b])
            annen.commit()

        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert len(sendt) == 1, (
            "raden bak i køen var alt klaimet da hun leste den, og e-posten "
            f"gikk ut likevel: {sendt}")
        st = c.execute("SELECT epost_status FROM varsel WHERE id=%s",
                       (vid[andre[sendt[0]]],)).fetchone()
        assert st == ("ikke_aktuelt",), st
    finally:
        annen.close()
        c.close()


@pg
def test_klaimet_tar_aldri_en_rad_som_er_lest():
    """Den siste porten før SMTP, uavhengig av hvem som satte `lest_ts`.

    `merk_lest` avlyser sendingen selv, men den kan ikke være hele vernet: den
    når ikke en rad som er `under_sending` (den står i et SMTP-kall), og en rad
    som kommer tilbake fra en utløpt lease etter at den ble lest, ville ellers
    gått rett ut ved neste kjøring. Derfor spør KLAIMET selv.

    Tilstanden fabrikkeres direkte — en `koet`-rad som er lest — for det er
    nettopp den kombinasjonen `merk_lest` ikke lenger produserer. `RETURNING`
    asserter at fabrikkeringen landet: uten tenantkontekst filtrerer RLS bort
    UPDATE-en, og testen ville i stedet målt at en helt vanlig rad blir sendt.

    Kontroll: fjern `k.lest_ts IS NULL` fra `varsel_klaim_epost`, og denne blir
    rød.
    """
    c = _conn()
    try:
        b = _bruker(c, "lest_ko", "lest-ko@example.test")
        _ko(c, b, "u-" + secrets.token_hex(4))
        c.commit()
        _kontekst(c)
        truffet = c.execute(
            "UPDATE varsel SET lest_ts=now() WHERE tenant=%s AND bruker_id=%s"
            " AND epost_status='koet' RETURNING id", (TEN, b)).fetchall()
        assert len(truffet) == 1, "fabrikkeringen landet ikke"
        c.commit()
        _kontekst(c)

        sendt, send = _samler()
        varselsender.kjor(c, send=send)
        _kontekst(c)
        assert [t for t, _e, _x in sendt
                if t == "lest-ko@example.test"] == [], (
            "klaimet tok en rad som var lest")
        st = c.execute("SELECT epost_status, epost_forsok FROM varsel"
                       " WHERE tenant=%s AND bruker_id=%s",
                       (TEN, b)).fetchone()
        # Urørt: ikke klaimet, og forsøkstelleren ikke brent.
        assert st == ("koet", 0), st
    finally:
        c.close()


# ---------------------------------------------------------------------------
# TILLITSGRENSEN (eiers P1): hvem som får KALLE de tre funksjonene.
#
# Funksjonene er smale, men de er en KRYSS-TENANT-kapabilitet:
# `varsel_klaim_epost` er SECURITY DEFINER og returnerer tenant, verifisert
# e-postadresse, tekstnøkkel og parametre for alle tenanters køede varsler.
# RLS verner ikke mot den — omgåelsen er formålet. Da er «hvem kan kalle den»
# like mye av vernet som «hva returnerer den», og det er en egenskap ved
# ACL-en, ikke ved kroppen.
#
# Første utgave grantet alle tre til runtime-rollen `disponit`, fordi unitten
# koblet med runtime-DSN-en. Hele web-API-prosessen hadde dermed evnen for å
# betjene ett oneshot.
# ---------------------------------------------------------------------------

#: Signaturene skrives ut i stedet for å hentes fra katalogen: en test som
#: spør basen hvilke funksjoner 027 laget, ville godtatt at en av dem
#: forsvant.
SENDERFUNKSJONER = [
    "varsel_klaim_epost(int,int)",
    "varsel_sett_epoststatus(bigint,uuid,text,text)",
    "varsel_rekoe(interval,int,interval)",
]

SENDERROLLE = "disponit_varselsender"

EIERROLLE = "disponit_domene_eier"

#: Rollen migrasjonene kjøres SOM når ingen `SET LOCAL ROLE` er i kraft —
#: `db.kjorer.migrer`, CI og staging bruker alle den. Avspillingen trenger et
#: NAVN og ikke bare «ingen rolle», fordi eierskap sammenlignes med den
#: aktive rollen: en funksjon migrator selv har laget og beholdt, EIER den.
MIGRATORROLLE = "disponit_migrator"

#: DOLLARSITERING HAR EN TAGG (Codex P2 på #71). `$$` er bare det navnløse
#: tilfellet av `$tagg$ … $tagg$`, og taggen er ikke pynt: den er måten
#: PostgreSQL lar en dollarsitert tekst inneholde en annen. Kjente modellen
#: bare den bare formen, ble en `DO $acl$ … $acl$` hverken strøket som kropp
#: ELLER pakket ut som blokk — innmaten ble i stedet splittet som toppnivå,
#: uten gren å telle. En `IF … THEN RAISE …; REVOKE …;` inne i den leste
#: dermed som en ubetinget REVOKE, og gjerdet ble målt som lukket mens vakten
#: kunne være usann og PUBLIC stå igjen med EXECUTE.
#:
#: Åpningstaggen er en tilbakereferanse, ikke et nytt `$…$`: `$a$ … $b$ … $a$`
#: er ÉN tekst, og et uttrykk som avsluttet på hvilken som helst tagg ville
#: delt den i to.
_TAGG = r"\$([a-z_][a-z0-9_]*|)\$"

_KROPP = re.compile(_TAGG + r".*?\$\1\$", re.S | re.I)

#: En `DO $$ … $$`-blokk ser ut som en funksjonskropp og er noe helt annet:
#: den KJØRES av migrasjonen, og innholdet er ekte DDL og rettighetsutsagn.
#: 027, 030 og 031 legger alle den betingede granten til senderrollen der.
#: Ble blokken strøket sammen med kroppene, var en `GRANT … TO PUBLIC` med
#: feilskrevet mottaker inne i en slik blokk usynlig for porten.
_DO_BLOKK = re.compile(r"\bdo\s*" + _TAGG + r"(.*?)\$\1\$", re.S | re.I)

#: Setningene måles med SØK, ikke `startswith`: innmaten i en utpakket
#: DO-blokk kommer med plpgsql-innpakning foran («begin if exists (…) then
#: grant …»), og et krav om at setningen BEGYNNER med `grant` ville gjort
#: nettopp de blokkene usynlige igjen.
_LAGER = re.compile(r"\bcreate\b.*\bfunction\b")

#: PUBLIC som MOTTAKER, ikke som skjemanavn: `… ON FUNCTION public.f(…) TO
#: disponit` og `… ON ALL SEQUENCES IN SCHEMA public TO …` inneholder begge
#: delstrengen «public» uten å si noe om PUBLIC-ACL-en.
#:
#: PUBLIC KAN STÅ HVOR SOM HELST I MOTTAKERLISTEN (Codex P2 på #71). En GRANT
#: tar en LISTE av mottakere, og `… TO disponit_varselsender, PUBLIC` gir
#: PUBLIC EXECUTE like fullt som en enslig `TO PUBLIC` — men inneholder ikke
#: delstrengen «to public», så den gamle formen så den ikke. Mottakerlisten er
#: alt som står ETTER `TO`, og det er nettopp det som skiller de to
#: betydningene av ordet: skjemanavnet `public` står alltid FORAN `TO`
#: (`ON FUNCTION public.f(…)`, `IN SCHEMA public`), mottakeren alltid etter.
#: Motprøvene i kontrolltesten holder derfor fortsatt.
_TIL_PUBLIC = r"\bto\b.*\bpublic\b"
_GRANT_PUBLIC = re.compile(r"\bgrant\b.*" + _TIL_PUBLIC)

#: `GRANT … ON ALL FUNCTIONS IN SCHEMA … TO PUBLIC` åpner alle tre på én gang
#: og NEVNER INGEN AV DEM (Codex P2 på #71). Setningen slapp derfor gjennom
#: silen på basenavn før den rakk å bli målt — den eneste veien til PUBLIC som
#: ikke skriver navnet på det den åpner. `ROUTINES` er PostgreSQLs eget
#: synonym og må stå med, ellers er hullet bare stavet om.
#:
#: SKJEMANAVNET SJEKKES IKKE. Avspillingen sporer ikke hvilket skjema
#: funksjonene bor i, og en modell som gjetter «bare `public` teller» ville
#: vært stille den dagen de flyttes. Tvilen faller mot åpent, som ellers her:
#: en grant i et annet skjema gir en falsk alarm noen må se på, ikke et hull
#: ingen ser. Motprøven om `public` som skjemanavn gjelder ikke — her er PUBLIC
#: MOTTAKEREN, og det er utvetydig.
_GRANT_ALLE_PUBLIC = re.compile(
    r"\bgrant\b.*\bon all (?:functions|routines) in schema\b.*" + _TIL_PUBLIC)

#: ET MÅL ER ET OBJEKT, IKKE EN DELSTRENG (Codex P2 på #71). Et objektnavn i
#: SQL er `[skjema.]navn[(argumenter)]`, og hver av de tre delene skiller
#: funksjoner fra hverandre: `varsel_rekoe_helper(interval)` INNEHOLDER
#: `varsel_rekoe` uten å være den, og `annet_skjema.varsel_rekoe(…)` er et
#: annet objekt med samme navn. Med delstrengsjekk slapp begge inn — og
#: verre: fordi ingen av dem har en signatur som BEGYNNER på `varsel_rekoe(`,
#: falt de ned i «bart navn»-grenen og lukket gjerdet for den beskyttede
#: funksjonen på vegne av en helt annen.
_MAAL = re.compile(
    r"(?:(?P<skjema>[a-z_][a-z0-9_]*)\s*\.\s*)?"
    r"(?P<navn>[a-z_][a-z0-9_]*)\s*(?:\((?P<args>[^()]*)\))?")

#: SAMME TYPE, ULIK STAVEMÅTE (Codex P2 på #71). `DROP FUNCTION
#: varsel_klaim_epost(integer, integer)` fjerner nøyaktig den funksjonen
#: `SENDERFUNKSJONER` kaller `(int,int)`: PostgreSQL slår begge opp til samme
#: `pg_type` og kjenner ingen forskjell. Sammenlignes stavemåten bokstavelig,
#: leser modellen aliaset som en ANNEN overlast, lar forrige `True` stå — og
#: godtar at senderfunksjonen er borte.
#:
#: NØKLENE ER ALIASENE, VERDIEN ER DEN KANONISKE STAVEMÅTEN — som godt kan
#: være flere ord, fordi argumentlisten deles på KOMMA og ikke på mellomrom:
#: `varchar` og `character varying` blir begge det samme ene leddet. En ukjent
#: type får stå som den er skrevet; å gjette utover det basen faktisk regner
#: som synonymer, gjør ingen tvil mindre.
_TYPESYNONYM = {
    "integer": "int", "int4": "int",
    "int8": "bigint",
    "int2": "smallint",
    "bool": "boolean",
    "float4": "real",
    "varchar": "character varying",
    "decimal": "numeric",
    "timestamptz": "timestamp with time zone",
    "timetz": "time with time zone",
}

#: ET ARGUMENT ER MER ENN EN TYPE (Codex P2 på #71). PostgreSQL skriver et
#: argument som `[modus] [navn] type [DEFAULT uttrykk]`, og alle formene er
#: lovlige identiteter for den SAMME funksjonen: `DROP FUNCTION
#: varsel_klaim_epost(p_grense integer, p_maks integer)` treffer nøyaktig den
#: `(int,int)` beskytter. Ble `p_grense integer` lest som selve typen, traff
#: ikke `_rammer` — og en DROP av senderfunksjonen lot `True` fra forrige
#: REVOKE stå, som er nettopp utgangen DROP-grenen finnes for.
#:
#: Modus er en fast, kort liste, og `OUT` er den ene som betyr noe for
#: IDENTITETEN: PostgreSQL slår opp en funksjon på INN-typene alene, så
#: `f(int, OUT text)` og `f(int)` er samme funksjon og begge skrivemåtene er
#: lovlige i en DROP. NAVNET er derimot ikke gjenkjennelig i seg selv, så
#: skillet må gå på det som ER kjent: en type. Ordene under er ord som kan
#: BEGYNNE et typenavn, og formene med mellomrom er de eneste typene i
#: PostgreSQL som består av flere ord.
_MODUS = frozenset(("in", "out", "inout", "variadic"))

_FLERORDSTYPER = frozenset((
    "double precision", "character varying", "bit varying",
    "timestamp with time zone", "timestamp without time zone",
    "time with time zone", "time without time zone",
))

_TYPEORD = frozenset((
    "int", "integer", "int2", "int4", "int8", "smallint", "bigint",
    "serial", "smallserial", "bigserial", "serial4", "serial8",
    "numeric", "decimal", "real", "float4", "float8", "double", "money",
    "bool", "boolean", "bit", "text", "char", "character", "varchar",
    "name", "bytea", "uuid", "json", "jsonb", "xml",
    "date", "time", "timetz", "timestamp", "timestamptz", "interval",
    "inet", "cidr", "macaddr", "macaddr8", "tsvector", "tsquery",
    "oid", "regclass", "regproc", "regprocedure", "regtype", "regrole",
    "record", "void", "trigger", "internal", "cstring", "unknown",
    "anyelement", "anyarray", "anynonarray", "anyenum", "anycompatible",
))

#: MÅLKLAUSULEN, ikke hele setningen (Codex P2 på #71). En setning kan NEVNE
#: en signatur uten å virke på den — en vakt som
#: `IF to_regprocedure('varsel_klaim_epost(int,int)') IS NOT NULL THEN REVOKE
#: … varsel_klaim_epost(text) FROM PUBLIC` nevner den beskyttede signaturen og
#: revokerer overlasten. Leses hele setningen, lukker overlastens REVOKE
#: gjerdet for den kryss-tenante utgaven — nøyaktig det signaturkravet skulle
#: hindre. Klausulen er derfor det som står MELLOM verbet og mottakeren.
_REVOKE_MAL = re.compile(r"\brevoke\b(.*?)\bfrom\s+public\b")

#: EN REVOKE SOM IKKE TAR PRIVILEGIET (Codex P2 på #71). `REVOKE GRANT OPTION
#: FOR EXECUTE ON FUNCTION f(…) FROM PUBLIC` er en lovlig REVOKE som treffer
#: den beskyttede signaturen — og fjerner likevel ikke EXECUTE. Den tar bare
#: PUBLICs adgang til å GI privilegiet videre; PUBLIC beholder sitt eget.
#: Setningen leste derfor som et gjerde mens funksjonen sto like åpen, og
#: `deploy/staging/migrer.py`s opprydding ville skjult resten.
#:
#: Formen kan bare stå ETTER verbet — PostgreSQL skriver den som
#: `REVOKE [GRANT OPTION FOR] privilegier ON … FROM …` — så klausulen måles
#: fra begynnelsen. Den flytter INGENTING i denne modellen, i noen av
#: retningene: den kan ikke gi PUBLIC EXECUTE, og den kan ikke bevise at
#: EXECUTE er borte. Et gjerde som alt står, står derfor videre.
_GRANT_OPSJON = re.compile(r"^\s*grant\s+option\s+for\b")

#: `ROUTINE` ER SAMME SLETTING, STAVET OM (Codex P2 på #71). PostgreSQL godtar
#: `DROP ROUTINE f(int,int)` som en generisk form som treffer funksjonen like
#: godt som `DROP FUNCTION`. Kjente modellen bare den ene stavemåten, sto
#: `True` fra forrige REVOKE igjen etter at senderfunksjonen var borte — det
#: er nøyaktig utgangen `DROP`-grenen ble lagt inn for å hindre. Samme grunn
#: som `ALL ROUTINES` står i den skjemabrede granten: synonymet må med, ellers
#: er hullet bare skrevet på nytt.
_DROP_MAL = re.compile(
    r"\bdrop\s+(?:function|routine)\b(?:\s+if\s+exists\b)?(.*)")

#: Å FLYTTE ET NAVN ER Å FJERNE DET (Codex P2 på #71). `DROP` er ikke den
#: eneste veien ut: `ALTER FUNCTION f(int,int) RENAME TO …` og `ALTER FUNCTION
#: f(int,int) SET SCHEMA …` lar funksjonen leve, men `public.f(int,int)` —
#: navnet `varselsender.kjor` faktisk kaller, ukvalifisert — finnes ikke
#: lenger. Modellen kjente bare `DROP` som fjerning og lot `True` fra forrige
#: REVOKE stå: porten var grønn på et gjerde rundt et navn som var borte, og
#: den som kjører `db.kjorer.migrer` direkte satt igjen med en sender som ikke
#: virker.
#:
#: Identiteten som flyttes er den i MÅLKLAUSULEN, altså det som står mellom
#: `ALTER FUNCTION` og verbet — samme krav som for `DROP` og `REVOKE`, slik at
#: en omdøpt OVERLAST ikke fjerner den beskyttede.
#:
#: Vakten teller ikke her, av samme grunn som for `DROP`: skjedde flyttingen
#: likevel ikke, er svaret «finnes ikke», og det er en falsk alarm noen må se
#: på — ikke en sender ingen oppdager er borte.
_NAVNESKIFTE = re.compile(
    r"\balter\s+(?:function|routine)\b(.*?)\b(rename\s+to|set\s+schema)\b")

#: DET NYE NAVNET, altså det som står ETTER verbet: et bart navn for `RENAME
#: TO`, et skjemanavn for `SET SCHEMA`. Begge formene tar ett ord — PostgreSQL
#: godtar ikke `RENAME TO annet.f` — så det er nettopp ett ord som leses. Et
#: sitert navn (`"Tmp"`) treffer ikke, og da vet modellen ikke hvor funksjonen
#: tok veien: sporet slippes, og navnet blir stående som borte.
_ETTER_SKIFTET = re.compile(r"\s*([a-z_][a-z0-9_]*)")

#: EIERSKIFTET (Codex P2 på #71). `ALTER FUNCTION … OWNER TO x` er den ene
#: setningen som bestemmer hvem en senere `REVOKE … FROM PUBLIC` må kjøres
#: som. Uten den grenen satte modellen «kjører som `disponit_domene_eier`»
#: lik «eier funksjonen» — en gjenskaping som ved et uhell ble overført til
#: en annen eier, fulgt av den velkjente `SET LOCAL ROLE disponit_domene_eier;
#: REVOKE …`, ble da regnet som et gjerde, mens PostgreSQL bare advarer og
#: lar standard-ACL-en (EXECUTE for PUBLIC) stå.
_EIERSKIFTE = re.compile(
    r"\balter\s+(?:function|routine)\b(.*?)\bowner\s+to\s+([a-z_][a-z0-9_]*)")

#: EN VAKT FORAN SETNINGEN (Codex P2 på #71). Etter at DO-blokker pakkes ut,
#: kommer innmaten med plpgsql-innpakningen foran — og er den innpakningen en
#: BETINGELSE, vet ikke kilden om setningen kjørte i det hele tatt. Formen er
#: alt i bruk i 027/030/031 for den betingede senderrollegranten, så en
#: `IF … THEN REVOKE … FROM PUBLIC` er én redigering unna. Måles på teksten
#: FORAN verbet: en setning på toppnivå har ingenting foran seg.
_BETINGET = re.compile(r"\b(?:if|elsif|elseif|case|when)\b")

#: `SET LOCAL ROLE` ER ÉN AV FLERE FORMER (Codex P2 på #71). PostgreSQL
#: skriver rolleskiftet som `SET [LOCAL | SESSION] ROLE [TO] navn`, og
#: modellen kjente bare den ene. En `SET ROLE disponit_migrator` etter et
#: stykke arbeid som eier gikk derfor upåaktet hen, og en REVOKE etterpå ble
#: bokført på den GAMLE rollen — modellen leste et gjerde der klyngen kjørte
#: setningen som ikke-eier, advarte, og lot PUBLIC beholde EXECUTE.
#:
#: `NONE` er ikke et rollenavn, men PostgreSQLs egen måte å skrive «tilbake
#: til innloggingsrollen» på, og betyr det samme som `RESET ROLE`.
_ROLLESKIFTE = re.compile(
    r"^set\s+(?:(local|session)\s+)?role\s+(?:to\s+)?([a-z_][a-z0-9_]*)")

#: EN VAKT SOM STREKKER SEG OVER FLERE SETNINGER (Codex P2 på #71). Vakten
#: over måler bare teksten FORAN verbet i den SAMME setningen, og en
#: plpgsql-gren er ikke én setning: `IF … THEN RAISE NOTICE …; REVOKE …;
#: END IF;` splittes på semikolon, og da står REVOKE-en igjen med ingenting
#: foran seg. Modellen leste den som ubetinget og lukket gjerdet — mens
#: klyngen, med usann vakt, ikke revokerte noe som helst.
#:
#: Grenen må derfor telles, ikke bare søkes etter. `IF … THEN` åpner, `END IF`
#: lukker, og `ELSIF` gjør ingen av delene — det er samme blokk.
#: KRAVET OM `THEN` I SAMME SETNING er det som skiller plpgsql-grenen fra
#: `DROP FUNCTION IF EXISTS …`, der ordet `if` hører til en helt annen
#: setning. Går tellingen likevel i ulage, blir svaret «betinget», altså
#: «ikke bevist lukket» — tvilen faller mot åpent, som ellers her.
_AAPNER = re.compile(
    r"(?<!end )\bif\b(?=.*\bthen\b)|(?<!end )\bcase\b(?=.*\bwhen\b)")
_LUKKER = re.compile(r"\bend\s+(?:if|case)\b")


def _er_escapestreng(sql, i):
    """Er apostrofen på `i` starten på en `E'…'`, der `\\'` er ETT tegn?

    PREFIKSET HØRER TIL KONSTANTEN (Codex P2 på #74). PostgreSQL skriver
    tekstkonstanter på flere former, og `E'…'` er den ene der bakstreken er
    en escape. Prefikset er en bokstav rett foran apostrofen, og bare når
    den bokstaven ikke selv er slutten på et navn: `e'x'` er en
    escape-konstant, mens `verdie` fulgt av `'x'` er et navn og en vanlig
    konstant.
    """
    return (i > 0 and sql[i - 1] in "eE"
            and not (i > 1 and (sql[i - 2].isalnum() or sql[i - 2] in "_$")))


def _uten_kommentarer(sql):
    """SQL-en slik BASEN leser den: uten kommentarer av noe slag.

    EN KOMMENTAR ER IKKE EN SETNING (Codex P2 på #71). Modellen strøk bare
    `--`-kommentarer, og PostgreSQL har to former. Et `/* … */` som
    DOKUMENTERER den påkrevde eierrekkefølgen — nøyaktig den slags merknad
    disse migrasjonene er fulle av — ble derfor liggende igjen i strømmen, og
    `_REVOKE_MAL` leste den utkommenterte teksten som en utført REVOKE fra
    eieren. Verre: semikolonet inne i eksempelet delte setningen, så en
    etterfølgende `RESET ROLE` kunne bli borte og rollen stå igjen feil.

    Formen må leses, ikke søkes etter, av tre grunner:

    * `/* … */` NØSTER i PostgreSQL, i motsetning til C. Et ikke-grådig regex
      ville avsluttet på den første `*/` og sluppet resten av den ytre
      kommentaren inn igjen.
    * Hvilken form som gjelder, avgjøres av hvem som BEGYNNER først: en `/*`
      inne i en `--`-linje er tekst, og en `--` inne i en blokk likeså.
    * En apostrof åpner en STRENGKONSTANT, og der er `--` og `/*` bare tegn.
      Strengene beholdes ordrett — det er bare kommentarene som skal bort.
    * En `E'…'` slutter ikke på en `\\'`. Leses bakstreken som et vanlig tegn,
      slutter konstanten for tidlig, og halen — som godt kan inneholde en
      `--` — leses som kode.
    * EN `"…"` ER ET NAVN, og der er apostrofen bare et tegn (Codex P2 på
      #74). `"customer's"` er en fullt lovlig identifikator, og leses
      apostrofen i den som starten på en konstant, slutter den falske
      konstanten først på neste apostrof i filen — med alt som lå imellom.

    Blokken erstattes av ett mellomrom, ikke ingenting: `revoke/**/all` er to
    ord for basen, og skal være to ord her også.
    """
    ut, i, n = [], 0, len(sql)
    while i < n:
        if sql.startswith("--", i):
            slutt = sql.find("\n", i)
            # Nylinjen beholdes: den er skillet mellom to `--`-kommenterte
            # linjer, og uten den ville de to blitt limt sammen til én.
            i = n if slutt < 0 else slutt
        elif sql.startswith("/*", i):
            dybde, i = 1, i + 2
            while i < n and dybde:
                if sql.startswith("/*", i):
                    dybde, i = dybde + 1, i + 2
                elif sql.startswith("*/", i):
                    dybde, i = dybde - 1, i + 2
                else:
                    i += 1
            ut.append(" ")
        elif sql[i] == "'":
            escape = _er_escapestreng(sql, i)
            j = i + 1
            while j < n:
                if escape and sql[j] == "\\" and j + 1 < n:
                    j += 2          # `\'` er ETT tegn i en E-streng
                elif sql[j] != "'":
                    j += 1
                elif sql.startswith("''", j):
                    j += 2          # doblet apostrof er ETT tegn, ikke slutt
                else:
                    j += 1
                    break
            ut.append(sql[i:j])
            i = j
        elif sql[i] == '"':
            # En sitert IDENTIFIKATOR. Den beholdes ordrett som konstantene,
            # men av motsatt grunn: her er det ikke teksten som skal skånes,
            # det er apostrofen inni den som ikke skal få åpne noe.
            # `""` er en apostrof-doblingens tvilling — ETT tegn, ikke slutt.
            j = i + 1
            while j < n:
                if sql.startswith('""', j):
                    j += 2
                elif sql[j] != '"':
                    j += 1
                else:
                    j += 1
                    break
            ut.append(sql[i:j])
            i = j
        else:
            ut.append(sql[i])
            i += 1
    return "".join(ut)


#: En strengkonstant, med PostgreSQLs doblede apostrof som eneste unntak:
#: `'det''s'` er ÉN konstant, ikke to som støter mot hverandre.
#:
#: EN KONSTANT KAN HA ET PREFIKS (Codex P2 på #74). `E'…'` og `U&'…'` er
#: like gyldige skrivemåter som den bare, og modellen kjente bare den bare.
#: Prefikset ble derfor stående igjen UTENFOR markøren, og en
#: `EXECUTE E'GRANT EXECUTE … TO PUBLIC'` maskerte til `execute e<markør>`
#: — som `_DYNAMISK` ikke treffer. Den dynamiske granten falt dermed ut av
#: avspillingen, og gjerdet ble stående True mens PUBLIC fikk EXECUTE
#: tilbake. Prefikset er en DEL av konstanten, og går inn i markøren med
#: den.
#:
#: `E` er dessuten den ene formen der BAKSTREKEN er en escape: `\'` slutter
#: ikke konstanten. `U&` bruker bakstreken til unicode-punkter i stedet, og
#: dobler apostrofen som den bare formen — derfor to grener og ikke én.
#: Bokstaven må stå fritt: `verdie` fulgt av `'x'` er et navn og en vanlig
#: konstant, ikke en escape-konstant.
#:
#: EN SITERT IDENTIFIKATOR ER IKKE EN KONSTANT (Codex P2 på #74), og den
#: står FØRST i uttrykket nettopp derfor. `"customer's"` er et lovlig navn,
#: og apostrofen i det er et tegn i navnet — ikke starten på noe. Uten den
#: grenen leste modellen apostrofen som en åpning, og den falske konstanten
#: sluttet først på neste apostrof i filen: alt imellom — semikolonene, og
#: en `GRANT EXECUTE … TO PUBLIC` — forsvant inn i én markør, og gjerdet ble
#: stående True mens PUBLIC var åpnet igjen.
#:
#: Grenen treffer først fordi den regexmotoren skanner venstre mot høyre:
#: står identifikatoren foran, er apostrofene i den spist før en konstant
#: kan begynne på dem. `bytt` gir den tilbake urørt — den skal hverken
#: maskeres eller spilles av, bare passere.
_STRENG = re.compile(
    r'"(?:""|[^"])*"'
    r"|(?<![0-9a-z_$])e'(?:''|\\.|[^'\\])*'"
    r"|(?<![0-9a-z_$])u&'(?:''|[^'])*'"
    r"|'(?:''|[^'])*'",
    re.IGNORECASE | re.DOTALL)

#: Escape-sekvensene i en `E'…'`, redusert til det denne modellen trenger:
#: `''` og `\'` er en apostrof, `\b\f\n\r\t` er tomrom — og tomrom er
#: nettopp det normaliseringen uansett klapper sammen — og ellers er tegnet
#: etter bakstreken seg selv (`\\` er en bakstrek). De NUMERISKE formene
#: (`\101`, `\x41`, unicode-punktene) dekodes ikke: en ACL-setning skrevet slik
#: finnes ikke i disse migrasjonene, og et treff mistes heller enn å bli
#: diktet opp. Som for dynamisk SQL bygget av en variabel er det en grense,
#: ikke en fullstendighet.
_ESCAPE = re.compile(r"''|\\(.)", re.DOTALL)

#: Markøren bruker NUL, som ikke kan stå i SQL-tekst — og som ingen av
#: uttrykkene over kan forveksle med et navn eller et nøkkelord.
_MARKOER = "\x00{}\x00"
_MARKOER_MAL = re.compile(r"\x00(\d+)\x00")

#: DEN ENE STRENGEN SOM LIKEVEL KJØRER (Codex P2 på #71). plpgsql `EXECUTE`
#: tar en tekst og utfører den som SQL, og 003 bruker formen alt
#: (`EXECUTE format('ALTER TABLE %I …', t)`). Ble den maskert bort sammen med
#: logglinjene, hadde maskeringen laget et NYTT hull i den farlige retningen:
#: en `EXECUTE 'GRANT EXECUTE … TO PUBLIC'` ville blitt usynlig. Innholdet
#: spilles derfor av som egne setninger, i den samme grenen og rollen.
#:
#: `format(…)` regnes med fordi det er formen som faktisk brukes. Bygges
#: SQL-en derimot av en VARIABEL, ser ingen kildetest hva den blir — og en
#: `%I` eller `%s` i malen er samme sak i det små: den treffer ingen
#: signatur, og en REVOKE skrevet slik beviser derfor ingenting. Det er
#: riktig vei på tvilen, men verdt å vite om.
#:
#: `EXECUTE` TAR ET UTTRYKK, IKKE EN TEKST (Codex P2 på #74). Uttrykket kan
#: stå i parentes — `EXECUTE ('GRANT EXECUTE … TO PUBLIC')` er nøyaktig den
#: samme setningen som uten — og modellen krevde markøren RETT etter
#: `EXECUTE`, med `format(` som eneste unntak. En parentes foran var derfor
#: nok til at den dynamiske setningen aldri ble spilt av, og gjerdet ble
#: stående True mens PUBLIC fikk EXECUTE. Parentesene er en skrivemåte, ikke
#: en betydning, og telles som det: `EXECUTE ((format('…')))` er den samme
#: teksten som kjøres.
#:
#: Mellomrommet er `\s*` og ikke `\s+`: `EXECUTE'…'` er lovlig — apostrofen
#: avslutter nøkkelordet for lexeren — og et krav om mellomrom ville vært
#: den samme blindsonen skrevet om. Det er markøren rett etter som gjør
#: treffet, og en markør kan bare komme av en konstant som faktisk sto der.
_DYNAMISK = re.compile(
    r"\bexecute\s*(?:\(\s*)*(?P<fmt>format\s*\(\s*)?\x00(?P<mal>\d+)\x00")

#: ARGUMENTLISTEN til en `format(…)`, lest fra kommaet etter malen og fram
#: til parentesen som lukker kallet. Bare markører teller: står det en
#: VARIABEL i listen, treffer ikke uttrykket i det hele tatt, og malen
#: spilles av som før. Det er den samme grensen som for SQL bygget av en
#: variabel — modellen dikter ikke opp en verdi den ikke kan se.
_FORMAT_HALE = re.compile(r"((?:\s*,\s*\x00\d+\x00)*)\s*\)")

#: Én spesifikator i en `format`-mal. PostgreSQL har `%s`, `%I`, `%L` og
#: `%%`. Bredde- og posisjonsformene (`%1$s`, `%-10s`) er IKKE med: de
#: finnes ikke i disse migrasjonene, og en mal som bruker dem, lar heller
#: være å bli løst enn å bli gjettet på — se `_formatert`.
_FORMAT_SPEK = re.compile(r"%(.)", re.DOTALL)

#: Det samme uttrykket, men for den DOLLARSITERTE skrivemåten — og den må
#: leses FØR `_KROPP` (Codex P2 på #74). `EXECUTE $sql$GRANT EXECUTE … TO
#: PUBLIC$sql$` er en fullt vanlig dynamisk setning, og `$sql$…$sql$` ser
#: for `_KROPP` ut som en funksjonskropp: nyttelasten ble strøket før
#: `_DYNAMISK` fikk se den, og gjerdet ble stående True mens PUBLIC hadde
#: fått EXECUTE. Formen er dessuten den man NÅR til når teksten selv er
#: full av apostrofer — altså nettopp i en ACL-setning som siterer noe.
#:
#: Prefikset — `EXECUTE`, parentesene og et eventuelt `format(` — er med i
#: uttrykket som group 1, slik at det står igjen foran markøren og
#: `_DYNAMISK` kjenner den igjen som den apostrofsiterte formen. Taggen er
#: en tilbakereferanse av samme grunn som i `_KROPP`: `$a$ … $b$ … $a$` er
#: ÉN tekst.
_DYNAMISK_DOLLAR = re.compile(
    r"(\bexecute\s*(?:\(\s*)*(?:format\s*\(\s*)?)" + _TAGG + r"(.*?)\$\2\$",
    re.S | re.I)


def _uten_dollarnyttelast(tekst, innhold):
    """De dollarsiterte tekstene `EXECUTE` KJØRER, byttet ut med markører.

    Kjøres FØR `_KROPP` stryker kroppene, og legger nyttelastene i den samme
    konstanttabellen som apostrofformen bruker. Da er det bare ÉN form
    `_DYNAMISK` og avspillingen trenger å kjenne.

    Bare de som står etter `EXECUTE` flyttes over. En dollarsitert tekst
    ellers i filen ER en funksjonskropp — det er den `_KROPP` finnes for —
    og en regel som tok dem alle, ville pakket ut hver kropp i historikken
    som om den kjørte.

    Innholdet lagres RÅTT: en dollarsitert tekst har ingen escaping i det
    hele tatt, så `''` i den er to apostrofer og ikke én. Taggen tas vare på
    som «prefiks», slik at `_klartekst` kan skrive setningen tilbake slik
    den står.
    """
    def bytt(m):
        innhold.append(("$" + m.group(2) + "$", m.group(3)))
        return m.group(1) + _MARKOER.format(len(innhold) - 1)

    return _DYNAMISK_DOLLAR.sub(bytt, tekst)


def _uten_strenger(tekst, innhold=None):
    """Teksten med hver strengkonstant byttet ut med en nummerert markør.

    EN STRENGKONSTANT ER IKKE EN SETNING (Codex P2 på #71). Kommentarene var
    bare den ene halvparten av «tekst som ser ut som SQL uten å være det».
    Den andre er apostrofene: `RAISE NOTICE 'REVOKE ALL ON FUNCTION
    varsel_klaim_epost(int,int) FROM PUBLIC'` — nøyaktig den slags melding en
    opprydding logger — sto igjen ordrett i strømmen, og `_REVOKE_MAL` leste
    den som en utført REVOKE fra eieren. Etter en gjenskaping som lot
    funksjonen stå åpen, løftet altså en LOGGLINJE gjerdet til True.

    Verre, og av samme grunn som for blokkommentarene: et semikolon inne i
    konstanten delte setningen. En vakt eller en `RESET ROLE` kunne dermed
    havne på feil side av skillet, og både gren og rolle bli bokført feil.

    Markøren er nummerert fordi innholdet trengs igjen: en `EXECUTE '…'` er
    ekte SQL som KJØRER, og den skilles ut for seg — se `_DYNAMISK`. Alt
    annet er inert tekst, og skal måles som det.

    Gir `(maskert, konstanter)`, der hver konstant er `(prefiks, innhold)`:
    prefikset — `e`, `u&` eller ingenting — hører til konstanten og går inn
    i markøren med den, slik at `EXECUTE E'…'` er den samme formen som
    `EXECUTE '…'` for `_DYNAMISK`. Det er bare `_klartekst` som trenger å
    vite hvilken skrivemåte som sto der.

    En SITERT IDENTIFIKATOR passerer urørt: den er med i uttrykket bare for
    å spise sine egne apostrofer, slik at `"customer's"` ikke åpner en
    konstant som sluker resten av setningen — se `_STRENG`.

    `innhold` kan gis inn ferdig påbegynt. Da nummereres konstantene videre
    i den samme tabellen, slik at de dollarsiterte nyttelastene — som må
    plukkes ut før `_KROPP` — og de apostrofsiterte deler ÉN nummerering.
    """
    innhold = [] if innhold is None else innhold

    def bytt(m):
        rå = m.group(0)
        if rå.startswith('"'):
            return rå
        # Den FØRSTE apostrofen åpner konstanten; alt foran den er prefiks.
        q = rå.index("'")
        prefiks, tekst = rå[:q].lower(), rå[q + 1:-1]
        innhold.append((prefiks,
                        _ESCAPE.sub(_uten_escape, tekst) if prefiks == "e"
                        else tekst.replace("''", "'")))
        return _MARKOER.format(len(innhold) - 1)

    return _STRENG.sub(bytt, tekst), innhold


def _uten_escape(m):
    """Én escape-sekvens i en `E'…'` redusert til tegnet den står for."""
    tegn = m.group(1)
    if tegn is None:                      # `''`
        return "'"
    # `\n` og de andre er TOMROM, ikke bokstaven n: ble de lest bokstavelig,
    # ble `'REVOKE ALL\nON FUNCTION …'` til `revoke allnon function …`, og
    # en ekte setning falt ut av avspillingen.
    return " " if tegn in "bfnrtv" else tegn


def _formatert(mal, argumenter):
    """`format(mal, …)` regnet ut, eller `None` om malen ikke lot seg løse.

    KONSTANTE ARGUMENTER ER KJENTE (Codex P2 på #74). `EXECUTE
    format('GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int,int) TO %I',
    'PUBLIC')` er en helt vanlig dynamisk GRANT, men modellen spilte av
    MALEN — med `%I` i behold. `_GRANT_PUBLIC` fikk da aldri se mottakeren,
    og gjerdet ble stående True mens PUBLIC hadde fått EXECUTE tilbake.
    Argumentene står jo skrevet i filen: det som er KJENT, skal regnes ut,
    og det er bare det ukjente som er en grense.

    `%s` og `%I` settes inn RÅTT. `quote_ident` ville satt anførselstegn om
    navnet trengte det, men modellen leser mottakere og navn som ord, og et
    sitert `"PUBLIC"` er den samme mottakeren for den. `%L` siteres derimot,
    for da ER resultatet en konstant: `format('SELECT %L', 'REVOKE … FROM
    PUBLIC')` velger bare ut en tekst, og avspillingen skal maskere den bort
    igjen som den konstanten den er.

    Gir `None` når malen har en spesifikator modellen ikke kjenner, eller
    når antallet ikke går opp mot argumentene. Da spilles malen av som før:
    et treff mistes heller enn å bli diktet opp.
    """
    ut, i, brukt = [], 0, 0
    for m in _FORMAT_SPEK.finditer(mal):
        ut.append(mal[i:m.start()])
        i = m.end()
        spek = m.group(1)
        if spek == "%":
            ut.append("%")
        elif spek not in "sIL" or brukt >= len(argumenter):
            return None
        else:
            verdi = argumenter[brukt]
            brukt += 1
            ut.append("'" + verdi.replace("'", "''") + "'" if spek == "L"
                      else verdi)
    if brukt != len(argumenter):
        return None
    return "".join(ut) + mal[i:]


def _nyttelast(maskert, treff, strenger):
    """Teksten et `EXECUTE`-treff faktisk kjører.

    Er formen `format(…)`, og står ALLE argumentene som konstanter, regnes
    malen ut — se `_formatert`. Ellers er nyttelasten malen selv: en
    variabel i listen er nettopp det ingen kildetest kan se verdien av.
    """
    mal = strenger[int(treff.group("mal"))][1]
    if not treff.group("fmt"):
        return mal
    hale = _FORMAT_HALE.match(maskert, treff.end())
    if hale is None:
        return mal
    løst = _formatert(mal, [strenger[int(i)][1]
                            for i in _MARKOER_MAL.findall(hale.group(1))])
    return mal if løst is None else løst


def _klartekst(setning, strenger):
    """Setningen slik den STÅR SKREVET — markørene byttet tilbake.

    Maskeringen er ACL-avspillingens verktøy, ikke en egenskap ved filen.
    Den som spør etter setningene for å lese REKKEFØLGEN — nullingen i 031
    mot RLS-vinduet, for eksempel — skal se teksten som er der, `'nb'` og
    alt. Tomrommet i konstanten klappes sammen som i resten av setningen,
    slik at den leses likt uansett hvordan den er brutt over linjer, og
    prefikset følger med: `E'…'` sto det, og `e'…'` skal det leses som.

    STORE OG SMÅ BOKSTAVER ER IKKE DET SAMME I EN KONSTANT (Codex P2 på
    #74). Normaliseringen småskrev HELE setningen, konstantinnholdet med —
    og det er en normalisering som bare gjelder SYNTAKS. PostgreSQL slår
    `SELECT` og `select` opp likt, men `sprak = 'NB'` og `sprak = 'nb'`
    sammenligner mot to forskjellige verdier. Ble 031-nullingen skrevet om
    til `'NB'`, ville den ikke lenger truffet en eneste lagret `'nb'` — og
    gjenskrivingen småskrev den tilbake, så porten som måler nettopp den
    nullingen ble stående grønn på en migrasjon som ikke gjorde noe.
    Konstanten er en VERDI, og gis tilbake med sin egen skrivemåte.

    ACL-avspillingen merker ikke forskjellen: den måler den MASKERTE formen,
    der konstantene er markører — og der de likevel kommer tilbake som SQL,
    nemlig i en `EXECUTE`-nyttelast, småskriver `_delt` teksten på nytt som
    den setningen den da er.

    En DOLLARSITERT nyttelast skrives tilbake med taggen sin, ikke med
    apostrofer: `$sql$…$sql$` har ingen escaping i det hele tatt, og en
    dobling av apostrofene i den ville vært en annen tekst.
    """
    def igjen(m):
        prefiks, tekst = strenger[int(m.group(1))]
        flat = " ".join(tekst.split())
        if prefiks.startswith("$"):
            return prefiks + flat + prefiks
        return prefiks + "'" + flat.replace("'", "''") + "'"

    return _MARKOER_MAL.sub(igjen, setning)


def _delt(tekst, i_blokk, arvet_vakt=False, strenger=None):
    """Setningene i et tekststykke, hver på to former og med sin vakt.

    Gir `(setning, maskert, betinget)`: `setning` er teksten slik den står
    skrevet, `maskert` er den samme med strengkonstantene byttet ut med
    markører. ACL-avspillingen måler den MASKERTE — se `_uten_strenger` —
    mens den som leser rekkefølge eller innhold skal ha den skrevne.

    Dybden telles bare inne i en DO-blokk: på toppnivå i en migrasjonsfil
    finnes det ingen plpgsql-gren en setning kan stå under.

    Strengkonstantene maskeres FØR splittingen på semikolon, slik at et
    semikolon inne i en konstant ikke deler en setning i to — og slik at
    hverken vakttellingen eller ACL-uttrykkene leser inert tekst som kode.

    De DOLLARSITERTE nyttelastene plukkes ut aller først, FØR `_KROPP`
    stryker kroppene: `EXECUTE $sql$…$sql$` er en dynamisk setning, og
    `$sql$…$sql$` ser ut som en kropp. Etterpå er de vanlige konstanter i
    den samme tabellen, og resten av leddet ser bare én form.

    `arvet_vakt` er vakten en KALLER har målt for teksten som helhet — den
    brukes av den dynamiske grenen under, der teksten som kjøres arver
    vakten fra `EXECUTE`-setningen den sto i.

    `strenger` er konstanttabellen KALLEREN alt har begynt på. `_setninger`
    maskerer filen FØR den leter etter DO-blokker, og gir da både den
    maskerte teksten og tabellen videre hit; en tekst som ikke er maskert
    fra før, maskeres her og får sin egen tabell. Å maskere en alt maskert
    tekst er ingenting: markørene inneholder ingen apostrof.
    """
    dybde = 0
    strenger = [] if strenger is None else strenger
    uten_streng, strenger = _uten_strenger(
        _KROPP.sub(" ", _uten_dollarnyttelast(tekst, strenger)), strenger)
    for rå in uten_streng.split(";"):
        s = " ".join(rå.split()).lower()
        if not s:
            continue
        yield _klartekst(s, strenger), s, arvet_vakt or dybde > 0
        # …og den ene teksten som likevel er kode. Den spilles av HER, altså
        # på plassen der `EXECUTE` står, med den vakten som gjelder der.
        for m in _DYNAMISK.finditer(s):
            # VAKTEN FØLGER MED UT AV TEKSTEN (Codex P2 på #74). `dybde`
            # teller grenene som åpnet i en TIDLIGERE setning, og oppdateres
            # først nedenfor — men `IF … THEN EXECUTE '…'` er ETT
            # semikolonfragment, så en gren som åpner rett foran `EXECUTE`
            # er ennå ikke talt. Den utpakkede teksten mister dessuten
            # `IF`-forstavelsen, så leseren kan ikke finne vakten selv slik
            # den gjør for skrevne setninger. Ble den derfor spilt av som
            # ubetinget, leste modellen en betinget dynamisk REVOKE som
            # bevis, og lot gjerdet stå der klyngen — med usann vakt — ikke
            # hadde revokert noe.
            betinget = (arvet_vakt or dybde > 0
                        or bool(_BETINGET.search(s[:m.start()])))
            # DEN KJØRTE TEKSTEN ER SQL, IKKE FERDIGMÅLT SQL (Codex P2 på
            # #74). Innholdet ble før gitt videre RÅTT, og som sin egen
            # maskerte form — altså som om det hverken kunne inneholde
            # kommentarer eller strengkonstanter. Men en `EXECUTE 'SELECT
            # ''REVOKE … FROM PUBLIC'''` VELGER bare ut en tekst; den
            # revokerer ingenting. Modellen leste den siterte teksten som en
            # utført REVOKE fra eieren og løftet gjerdet til True mens PUBLIC
            # beholdt EXECUTE — nøyaktig den blindsonen maskeringen av
            # filteksten ble lagt inn for å lukke, én omvei unna.
            #
            # Teksten går derfor gjennom det SAMME leddet som filen selv:
            # kommentarene strykes, konstantene maskeres, og splittingen på
            # semikolon skjer etterpå — så et semikolon inne i en tekst
            # deler ingen setning her heller. At det er den samme funksjonen
            # som kalles, er hele poenget: en `EXECUTE` inne i den kjørte
            # teksten måles da likt, uten en egen regel for hvert lag.
            #
            # `i_blokk` er False: nyttelasten er SQL, ikke plpgsql, så det
            # finnes ingen gren å telle i den. Vakten den står under, følger
            # med som `arvet_vakt`.
            #
            # Tabellen er DEN SAMME. Nyttelasten kan selv være maskert —
            # `_setninger` maskerer filen før den leter etter DO-blokker —
            # og en markør i den peker inn i kallerens tabell. Fikk laget
            # under sin egen, pekte den samme markøren et annet sted, eller
            # ingen steder.
            #
            # Og er formen `format(…)` med KONSTANTE argumenter, er det den
            # UTREGNEDE teksten som kjører — se `_nyttelast`.
            #
            # EN `DO`-BLOKK I NYTTELASTEN ER EN DO-BLOKK (Codex P2 på #74).
            # Teksten ble gitt rett til `_delt`, som stryker alt
            # dollarsitert som kropper — og `EXECUTE 'DO $$ BEGIN GRANT …
            # TO PUBLIC; END $$'` er nettopp en dollarsitert tekst.
            # PostgreSQL KJØRER den indre blokken; modellen strøk den, og
            # gjerdet ble stående True mens PUBLIC hadde fått EXECUTE. Den
            # kjørte teksten går derfor gjennom det samme leddet som
            # filteksten, `_stykker`, der en `DO` pakkes ut i stedet for å
            # strykes.
            yield from _stykker(_nyttelast(s, m, strenger), strenger,
                                betinget)
        if i_blokk:
            # Vakttellingen leser den MASKERTE setningen: en `END IF` inne i
            # en logglinje lukker ingen gren, og en `IF … THEN` i en
            # feilmelding åpner ingen.
            dybde = max(0, dybde + len(_AAPNER.findall(s))
                        - len(_LUKKER.findall(s)))


def _setninger(sql):
    """Migrasjonsfilens setninger, uten kommentarer og funksjonskropper.

    Gir `(setning, maskert, betinget)`, der `setning` er teksten slik den
    står skrevet, `maskert` er den samme med strengkonstantene byttet ut med
    markører — den ACL-avspillingen måler — og `betinget` sier om setningen
    står inne i en plpgsql-gren som ÅPNET I EN TIDLIGERE SETNING.

    Kroppene fjernes fordi de inneholder både `;` og — i kommentarform —
    nettopp de ordene denne testen leter etter. Det som er igjen er filens
    DDL og rettighetsutsagn, i den rekkefølgen basen ser dem.

    DO-blokker er unntaket: de PAKKES UT i stedet for å strykes, slik at
    setningene inni dem splittes og måles som alle andre. En blokk er ikke en
    kropp — den er kode som kjører. Og de pakkes ut STYKKEVIS, ikke ved å
    limes inn i filteksten: grensen mellom «inne i en blokk» og «på toppnivå»
    er nettopp det tellingen over trenger for å vite hva som er en gren.

    EN DO-BLOKK I EN KONSTANT ER IKKE EN DO-BLOKK (Codex P2 på #74).
    Blokkene ble lett opp i den rå teksten, altså FØR maskeringen — og en
    `COMMENT ON FUNCTION … IS 'DO $$ BEGIN REVOKE … FROM PUBLIC; END $$'`
    ble derfor pakket ut og spilt av som eierens SQL. PostgreSQL lagrer bare
    kommentaren; modellen løftet et åpent gjerde til True på den. Det er den
    samme blindsonen konstantmaskeringen ble lagt inn for å lukke, ett steg
    tidligere i leddet enn maskeringen selv sto.

    Filen maskeres derfor FØRST, og blokkene letes opp i den maskerte
    teksten. Konstanttabellen gis videre til `_delt` sammen med hvert
    stykke: markørene i stykkene peker inn i den, og et lag som lagde sin
    egen tabell ville lest dem feil.
    """
    return _stykker(sql, None)


def _stykker(tekst, strenger, arvet_vakt=False):
    """En tekst delt om DO-blokkene sine, hvert stykke målt av `_delt`.

    Leddet `_setninger` er, skilt ut for seg fordi det gjelder ALL tekst som
    kjøres — ikke bare filen (Codex P2 på #74). En `EXECUTE`-nyttelast er
    SQL på samme måte som filen er det, og en `DO`-blokk i den er kode som
    kjører: `EXECUTE 'DO $$ BEGIN GRANT EXECUTE … TO PUBLIC; END $$'` gir
    PUBLIC EXECUTE. Ble nyttelasten gitt rett til `_delt`, strøk `_KROPP`
    den indre blokken som en funksjonskropp, og gjerdet ble stående True.
    At det er den SAMME funksjonen som brukes begge steder, er hele poenget:
    et lag til av dynamisk SQL måles da likt, uten en egen regel for hvert.

    `strenger` er konstanttabellen kalleren alt har begynt på — `None` for
    filen selv, som starter sin egen. `arvet_vakt` er vakten teksten som
    helhet står under, og følger med ned i hvert stykke.
    """
    maskert, strenger = _uten_strenger(_uten_kommentarer(tekst), strenger)
    pos = 0
    for m in _DO_BLOKK.finditer(maskert):
        yield from _delt(maskert[pos:m.start()], False, arvet_vakt, strenger)
        yield from _delt(m.group(2), True, arvet_vakt, strenger)
        pos = m.end()
    yield from _delt(maskert[pos:], False, arvet_vakt, strenger)


def _type(ledd):
    """Ett argument redusert til TYPEN det er, kanonisert.

    Skallet rundt typen — modus (`IN`/`OUT`/`INOUT`/`VARIADIC`), et
    parameternavn og en `DEFAULT`-hale — hører til ERKLÆRINGEN og ikke til
    funksjonens identitet. Basen ser `(p_grense integer, p_maks integer)` og
    `(int,int)` som samme funksjon; gjør ikke modellen det, treffer den ikke
    en DROP som er skrevet med navn.

    Et `OUT`-argument gir `None`: det er ikke en del av identiteten i det
    hele tatt. PostgreSQL slår opp funksjonen på INN-typene alene, så
    `f(int, OUT text)` er den samme funksjonen som `f(int)` — og begge
    skrivemåtene er lovlige i en DROP.

    Navnet kjennes ikke igjen i seg selv, så det skrelles av det som ER
    kjent: står det mer enn ett ord igjen, og de ordene ikke til sammen er
    en av PostgreSQLs flerordstyper, er det første ordet et navn — med det
    ene forbeholdet at et ord som ikke KAN begynne en type, alltid er det.
    Betingelsen `ord_[1] in _TYPEORD` er det som skiller `text text` (navn +
    type) fra en ukjent type skrevet i to ord.
    """
    ord_ = [o for o in ledd.lower().split() if o]
    if ord_ and ord_[0] in _MODUS:
        if ord_[0] == "out":
            return None
        ord_ = ord_[1:]
    for i, o in enumerate(ord_):
        if o == "default" or o == "=":
            ord_ = ord_[:i]
            break
    while (len(ord_) > 1 and " ".join(ord_) not in _FLERORDSTYPER
           and (ord_[0] not in _TYPEORD or ord_[1] in _TYPEORD)):
        ord_ = ord_[1:]
    t = " ".join(ord_)
    return _TYPESYNONYM.get(t, t)


def _typeliste(argumenter):
    """Argumentlisten som en sammenlignbar rekke av typer.

    Typene kanoniseres, jf. `_TYPESYNONYM`: basen slår `int`, `integer` og
    `int4` opp til samme `pg_type`, så to signaturer som bare er ulikt
    STAVET er den samme funksjonen. Og hvert ledd skrelles først for modus,
    navn og standardverdi, jf. `_type`: de er heller ikke en del av
    identiteten. `OUT`-argumenter faller helt bort — de teller ikke med i
    oppslaget basen gjør.
    """
    return tuple(t for t in (_type(d) for d in argumenter.split(","))
                 if t)


def _normalisert(signatur):
    """En full signatur på formen modellen sammenligner med.

    Navnet i små bokstaver, argumentene kanonisert og uten mellomrom rundt
    komma. Den erstatter et rått `replace(" ", "")`, som ville limt sammen
    en type som ER flere ord (`timestamp with time zone`) og gjort den
    ugjenkjennelig mot den samme typen skrevet i en migrasjon.
    """
    navn, _, argumenter = signatur.lower().partition("(")
    return f"{navn.strip()}({','.join(_typeliste(argumenter.rstrip(')')))})"


def _referanser(tekst):
    """Hvert objektnavn i teksten, som `(skjema, navn, argumenter)`.

    `argumenter` er None når navnet står uten parentes — som er forskjellen
    på `DROP FUNCTION f` (enhver overlast) og `DROP FUNCTION f(text)` (én).
    Nøkkelord som `on` og `function` kommer med som navn uten argumenter;
    de er harmløse, fordi de aldri er lik et basenavn vi leter etter.
    """
    for m in _MAAL.finditer(tekst):
        yield m.group("skjema"), m.group("navn"), m.group("args")


def _nevner(tekst, basenavn):
    """Nevner teksten basenavnet som et OBJEKTNAVN — ikke som delstreng?

    Silen foran målingen. Den er med vilje blind for skjema: en setning som
    åpner gjerdet skal måles selv om den skriver et annet skjemanavn, av
    samme grunn som `_GRANT_ALLE_PUBLIC` ikke sjekker skjema. Navnet må
    derimot være HELE navnet — `varsel_rekoe_helper` er ikke `varsel_rekoe`,
    og en migrasjon som lager eller granter hjelperen skal ikke rødme
    porten for den beskyttede funksjonen.
    """
    return any(navn == basenavn for _skjema, navn, _args in _referanser(tekst))


def _rammer(klausul, sig, basenavn, skjema="public"):
    """Treffer MÅLKLAUSULEN denne signaturen — som OBJEKT, ikke som tekst?

    Brukes av de LUKKENDE grenene (REVOKE, DROP), og der er tvilens retning
    motsatt av ellers: det som skal til for å regne gjerdet som lukket, må
    være hele identiteten. Alle tre delene av objektnavnet kreves derfor:

    * SKJEMAET må være uskrevet eller `public`. `annet.varsel_rekoe(…)` er et
      annet objekt, og en REVOKE på det sier ingenting om vårt.
    * NAVNET må være hele navnet, ikke en delstreng. `varsel_rekoe_helper`
      inneholder `varsel_rekoe` uten å være den — og ville ellers falt ned i
      «bart navn»-grenen under og lukket gjerdet på vegne av en fremmed.
    * ARGUMENTENE må stemme når de er skrevet: `f(text)` sier ingenting om
      `f(int,int)`.

    Står navnet BART — `DROP FUNCTION f`, som PostgreSQL godtar når navnet er
    entydig — finnes det ingen argumentliste å skille på, og setningen
    gjelder enhver overlast. Tvilen faller da mot at den beskyttede
    signaturen er truffet, som ellers i denne modellen.

    `skjema` er skjemaet objektet FAKTISK bor i, og er `public` for alt annet
    enn en funksjon som er flyttet ut (se `_spill_av`). At `public` også kan
    stå USKREVET er ikke en slapphet, men søkestien under migrering; et annet
    skjema må derimot stå skrevet, for en ukvalifisert `ALTER FUNCTION tmp(…)`
    finner ikke `arkiv.tmp`.
    """
    godtatt = (None, "public") if skjema == "public" else (skjema,)
    egne = [args for sk, navn, args in _referanser(klausul)
            if navn == basenavn and sk in godtatt]
    if not egne:
        return False
    med_args = [a for a in egne if a is not None]
    if not med_args:
        return True
    onsket = _typeliste(sig.split("(", 1)[1].rstrip(")"))
    return any(_typeliste(a) == onsket for a in med_args)


def _nytt_sted(sted, nav, s):
    """Hvor identiteten står ETTER en `RENAME TO` eller `SET SCHEMA`.

    `sted` er `(skjema, navn)` før setningen, `nav` treffet fra
    `_NAVNESKIFTE`. En omdøping bytter navnet og lar skjemaet stå; en
    skjemaflytting gjør det motsatte. Gir None når navnet etter verbet ikke
    er et bart navn — da vet ikke modellen hvor funksjonen tok veien, og det
    er nettopp den tvilen som skal falle mot «borte».
    """
    videre = _ETTER_SKIFTET.match(s, nav.end())
    if not videre:
        return None
    skjema, navn = sted
    return ((skjema, videre.group(1)) if nav.group(2).startswith("rename")
            else (videre.group(1), navn))


def _spill_av(filer, signaturer):
    """Gjerdetilstanden for hver signatur etter at `filer` er kjørt.

    `filer` er (filnavn, sql)-par i kjørerekkefølge, `signaturer` fulle
    signaturer på formen `f(int,int)`. Returnerer `(gjerdet, spor)`, der
    gjerdet er None = funksjonen finnes ikke ennå, False = den finnes med
    EXECUTE for PUBLIC, True = gjerdet står.

    Modellen er ACL-ens tilstand, ikke en tekstsjekk per fil: hver setning
    som kan flytte PUBLICs EXECUTE må være representert, ellers leser
    avspillingen en åpen funksjon som lukket.

    SIGNATUREN, IKKE BASENAVNET, er nøkkelen — og setningstypene behandler
    den ulikt, med vilje (Codex P2 på #71):

    * En REVOKE lukker BARE den signaturen MÅLKLAUSULEN nevner — det som står
      mellom `REVOKE` og `FROM PUBLIC`, ikke det som står hvor som helst i
      setningen. En vakt som nevner den beskyttede signaturen og revokerer en
      overlast, lukker ingenting. `f(text)` sier
      ingenting om `f(int,int)`, og en overlast måtte ellers bare bli
      revokert av eieren for å skjule at den kryss-tenante utgaven står åpen.
    * En gjenskaping eller en `GRANT … TO PUBLIC` som nevner basenavnet
      åpner, uansett hvilken signatur den bærer. Asymmetrien er retningen
      på tvilen: en overlast for mye målt som åpen gir en falsk alarm noen
      må se på, mens en for lite gir en åpen kryss-tenant funksjon ingen ser.
    * En BETINGET REVOKE er ikke bevis. Står den under en vakt som kan være
      usann i klyngen, revokeres ingenting — som eier løfter den derfor ikke
      tilstanden til True. Som migrator måles den fortsatt som åpning: holder
      vakten, materialiserer den standard-ACL-en. Tvilen faller begge veier
      mot åpent.
    * EN `REVOKE GRANT OPTION FOR …` TAR IKKE PRIVILEGIET (Codex P2 på #71).
      Den fjerner bare PUBLICs adgang til å gi EXECUTE videre, og lar PUBLIC
      beholde sitt eget. Den er derfor hverken bevis eller åpning, og lar
      tilstanden stå — den ene setningsformen her som med vilje ikke flytter
      noe. Uten den grenen leste en slik REVOKE som et gjerde rundt en
      funksjon PUBLIC fortsatt kunne kalle.
    * En SKJEMABRED `GRANT … ON ALL FUNCTIONS IN SCHEMA … TO PUBLIC` nevner
      hverken signatur eller basenavn, og åpner alle tre. Den måles derfor
      før silen på navn — se `_GRANT_ALLE_PUBLIC`.
    * EIERSKAPET FØLGES, ikke rollenavnet. En REVOKE lukker bare når den
      aktive rollen faktisk EIER funksjonen — det er det PostgreSQL spør
      etter, og en `ALTER … OWNER TO` kan ha flyttet det. Eieren settes av
      gjenskapingen (den som kjører den, eier resultatet) og av eierskiftet.
      Migrator som beholder sin egen funksjon, EIER den; `disponit_domene_eier`
      med en funksjon som er overført til en annen, gjør det ikke.
    * VAKTEN GJELDER OGSÅ EIERSKAPET (Codex P2 på #71). En `ALTER … OWNER
      TO` eller en gjenskaping under en vakt som kan være usann, FLYTTET
      kanskje ingenting — og hvem som da eier funksjonen, vet ikke kilden.
      Eieren settes derfor til «ukjent», og en senere REVOKE regnes ikke som
      eierens. Samme retning på tvilen som ellers: uten den ble en REVOKE
      etter et eierskifte som kanskje ikke skjedde, lest som et gjerde mens
      PostgreSQL bare advarte og lot PUBLIC beholde EXECUTE.
    * En DROP setter tilbake til None: funksjonen er BORTE, ikke åpen. Uten
      den grenen beholdt avspillingen `True` fra en tidligere REVOKE, og en
      migrasjon som droppet uten å lage på nytt ga grønn port på noe som
      ikke fantes. Den bruker samme målklausul som REVOKE-en, med ett
      tillegg: `DROP FUNCTION f` uten signatur er lovlig når navnet er
      entydig, og gjelder da enhver overlast.
    * EN `RENAME TO` ELLER `SET SCHEMA` ER SAMME UTGANG (Codex P2 på #71).
      Funksjonen kan leve videre under et annet navn, men `public.f(…)` — det
      ukvalifiserte navnet `varselsender.kjor` kaller — er borte, og
      tilstanden settes til None som for en DROP. Uten den grenen sto `True`
      fra forrige REVOKE igjen som et gjerde rundt et navn som ikke fantes.
    * …OG DEN HAR EN VEI TILBAKE (Codex P2 på #74). En DROP er endelig, en
      flytting er det ikke: `RENAME TO tmp` fulgt av `RENAME TO f` — eller
      `SET SCHEMA arkiv` fulgt av `SET SCHEMA public` — setter funksjonen
      tilbake på plass, MED ACL-en og eieren sin, for de følger objektet og
      ikke navnet. Modellen kjente bare utgangen: `_rammer` godtar en kilde
      som alt heter det beskyttede navnet i `public`, og en identitet som
      ikke gjør det lenger, kunne aldri bli den igjen. En fullt lovlig
      arkivering-og-tilbakeføring endte derfor på None, og kildeporten rødmet
      på en funksjon som sto der med gjerdet sitt.

      Identiteten som flyttes bokføres derfor i `flyttet` — hvor den tok
      veien, og tilstanden den tok med seg — og en flytting TILBAKE til
      `public.<basenavn>` gir tilstanden tilbake. Tvilen faller mot «borte»
      hele veien: sporet slippes så snart noe annet rører enten det flyttede
      eller det beskyttede navnet, og en BETINGET tilbakeføring gir det ikke
      tilbake i det hele tatt. Utfallet er da None — en falsk alarm noen må
      se på, som er den billige utgangen, og ikke et gjerde rundt et navn
      som ikke finnes.
    """
    beskyttet = [_normalisert(s) for s in signaturer]
    basenavn = {sig: sig.split("(")[0] for sig in beskyttet}
    gjerdet = dict.fromkeys(beskyttet)
    eier = dict.fromkeys(beskyttet)
    # `(skjema, navn, gjerde, eier)` for en funksjon som er flyttet UT av det
    # beskyttede navnet, og None ellers: veien tilbake, og tilstanden som
    # venter i den andre enden.
    flyttet = dict.fromkeys(beskyttet)
    spor = {sig: [] for sig in beskyttet}
    sesjonsrolle = None                   # None = migrator, kjørerens rolle
    for filnavn, sql in filer:
        # `db.kjorer.migrer` kjører HVER fil i sin egen transaksjon på den
        # SAMME sesjonen. Et `SET LOCAL ROLE` varer derfor bare ut filen,
        # mens et `SET ROLE` uten `LOCAL` blir stående inn i den neste — og
        # den forskjellen er nettopp hvem en senere REVOKE kjøres som.
        rolle = sesjonsrolle
        # Den MASKERTE formen måles: en ACL-setning som bare er sitert i en
        # logglinje er ikke en setning. Klarteksten er de andre lesernes.
        for _skrevet, s, under_vakt in _setninger(sql):
            if skift := _ROLLESKIFTE.match(s):
                ny = None if skift.group(2) == "none" else skift.group(2)
                rolle = ny
                if skift.group(1) != "local":
                    sesjonsrolle = ny
            elif s.startswith("reset role"):
                rolle = sesjonsrolle = None
            aktiv = rolle or MIGRATORROLLE
            if _GRANT_ALLE_PUBLIC.search(s):
                # Den ene setningen som åpner uten å nevne noe navn — måles
                # derfor FØR silen på basenavn, ellers ville den aldri kommet
                # så langt. Den treffer alle tre samtidig, som er nettopp
                # grunnen til at den er verdt et eget spor.
                for sig in beskyttet:
                    gjerdet[sig] = False
                    # …og den nevner heller ikke det FLYTTEDE navnet, men kan
                    # godt ha åpnet det: setningen er skjemabred. Tilstanden
                    # som venter på en tilbakeføring er dermed ikke lenger
                    # den som ble lagt til side, og sporet slippes.
                    flyttet[sig] = None
                    spor[sig].append(
                        f"{filnavn}: skjemabred grant til public som {aktiv}")
                continue
            for sig in beskyttet:
                if sted := flyttet[sig]:
                    # VEIEN TILBAKE (Codex P2 på #74). Funksjonen er flyttet
                    # ut av det beskyttede navnet, og setningene som gjelder
                    # den, treffer nå den ANDRE identiteten — som `_rammer`
                    # nedenfor per definisjon ikke kjenner. De måles her, før
                    # silen på basenavn, av samme grunn som den skjemabrede
                    # granten måles før den: ellers kom de aldri så langt.
                    if (nav := _NAVNESKIFTE.search(s)) and _rammer(
                            nav.group(1), sig, sted[1], sted[0]):
                        nytt = _nytt_sted(sted[:2], nav, s)
                        # EN BETINGET TILBAKEFØRING GIR INGENTING TILBAKE.
                        # Holder ikke vakten, står funksjonen der den ble
                        # flyttet, og et gjerde levert tilbake til et navn som
                        # ikke finnes er nøyaktig utgangen flyttegrenen ble
                        # lagt inn for å hindre. Tvilen faller mot «borte».
                        if under_vakt or _BETINGET.search(s[:nav.start()]):
                            flyttet[sig] = None
                            spor[sig].append(
                                f"{filnavn}: betinget {nav.group(2)} av det"
                                f" flyttede navnet — veien tilbake slippes")
                        elif nytt == ("public", basenavn[sig]):
                            # …og ACL-en og eieren følger OBJEKTET, ikke
                            # navnet: tilstanden som ble lagt til side er
                            # nettopp den funksjonen kommer tilbake med.
                            gjerdet[sig], eier[sig] = sted[2], sted[3]
                            flyttet[sig] = None
                            spor[sig].append(
                                f"{filnavn}: {nav.group(2)} — navnet er"
                                f" tilbake, med gjerdet {gjerdet[sig]}")
                        elif nytt:
                            flyttet[sig] = (*nytt, sted[2], sted[3])
                            spor[sig].append(
                                f"{filnavn}: {nav.group(2)} — nå"
                                f" {nytt[0]}.{nytt[1]}")
                        else:
                            flyttet[sig] = None
                            spor[sig].append(
                                f"{filnavn}: flyttet til et navn modellen"
                                f" ikke kan lese — borte")
                        continue
                    if _nevner(s, sted[1]) or _nevner(s, basenavn[sig]):
                        # ALT ANNET ENN EN FLYTTING BRYTER RUNDTUREN. En
                        # GRANT, en REVOKE, et eierskifte eller en DROP på
                        # den flyttede funksjonen — eller en gjenskaping av
                        # det beskyttede navnet mens den er borte — gjør
                        # tilstanden som ble lagt til side ugyldig, og
                        # modellen kan ikke levere den tilbake. Sporet
                        # slippes, navnet blir stående som borte, og det er
                        # en falsk alarm og ikke et hull.
                        flyttet[sig] = None
                        spor[sig].append(
                            f"{filnavn}: rører den flyttede funksjonen —"
                            f" veien tilbake slippes")
                if not _nevner(s, basenavn[sig]):
                    continue
                fall = _DROP_MAL.search(s)
                if fall and _rammer(fall.group(1), sig, basenavn[sig]):
                    # BORTE, ikke bare uten gjerde. Uten dette sporet beholdt
                    # avspillingen `True` fra en tidligere REVOKE, og en
                    # migrasjon som droppet funksjonen uten å lage den igjen
                    # ga grønn port på noe som ikke fantes. Det er samme
                    # grunn som SENDERFUNKSJONER skrives ut for hånd: en
                    # funksjon som FORSVINNER skal ikke kunne godtas stille.
                    # `None` faller i sluttkravet, som er meningen.
                    gjerdet[sig] = None
                    eier[sig] = None
                    spor[sig].append(f"{filnavn}: droppet")
                elif (nav := _NAVNESKIFTE.search(s)) and _rammer(
                        nav.group(1), sig, basenavn[sig]):
                    # SAMME UTGANG SOM EN DROP, en annen dør. Funksjonen kan
                    # godt leve videre under et nytt navn eller i et annet
                    # skjema — men navnet senderen kaller, finnes ikke, og et
                    # gjerde rundt et navn som er borte er ikke et bevis.
                    #
                    # …men i motsetning til en DROP er den ikke ENDELIG:
                    # objektet lever, og med det ACL-en og eieren sin. Hvor
                    # det tok veien bokføres derfor sammen med tilstanden det
                    # tok med seg, slik at en flytting TILBAKE kan levere den
                    # (Codex P2 på #74). Kan ikke målet leses, er det ingen
                    # vei tilbake å bokføre, og navnet er bare borte.
                    nytt = _nytt_sted(("public", basenavn[sig]), nav, s)
                    flyttet[sig] = (None if nytt is None
                                    else (*nytt, gjerdet[sig], eier[sig]))
                    gjerdet[sig] = None
                    eier[sig] = None
                    hvor = f", står nå som {nytt[0]}.{nytt[1]}" if nytt else ""
                    spor[sig].append(
                        f"{filnavn}: {nav.group(2)} — navnet er borte{hvor}")
                elif (eie := _EIERSKIFTE.search(s)) and _rammer(
                        eie.group(1), sig, basenavn[sig]):
                    # Eierskapet flyttes. ACL-en følger ikke med, så gjerdet
                    # står der det sto — men HVEM som kan lukke det senere,
                    # er nettopp det som endret seg.
                    #
                    # …med mindre setningen står under en VAKT. Er den usann
                    # i klyngen, flyttes ingenting, og funksjonen blir hos
                    # den forrige eieren — som kilden ikke nødvendigvis vet
                    # hvem er. «Vet ikke» skal ikke kunne bli til «eier», så
                    # eieren settes til ukjent og ingen senere REVOKE regnes
                    # som eierens.
                    if under_vakt or _BETINGET.search(s[:eie.start()]):
                        eier[sig] = None
                        spor[sig].append(
                            f"{filnavn}: betinget eierskifte — eier ukjent")
                    else:
                        eier[sig] = eie.group(2)
                        spor[sig].append(f"{filnavn}: eier nå {eier[sig]}")
                elif ny := _LAGER.search(s):
                    # Ny eller gjenskapt: ACL-en er standard, altså PUBLIC —
                    # og EIEREN er den som kjører setningen, ikke den som
                    # eide den forrige funksjonen med samme navn.
                    #
                    # Samme forbehold som for eierskiftet: en gjenskaping
                    # under en vakt gir kanskje ingen ny funksjon, og da står
                    # den gamle igjen hos sin gamle eier. `False` på gjerdet
                    # er trygt begge veier (holder vakten, er ACL-en åpen; og
                    # ellers er en falsk alarm den billige utgangen), men
                    # EIEREN er ukjent.
                    gjerdet[sig] = False
                    betinget = under_vakt or _BETINGET.search(s[:ny.start()])
                    eier[sig] = None if betinget else aktiv
                    spor[sig].append(
                        f"{filnavn}: {'betinget ' if betinget else ''}"
                        f"gjenskapt av {aktiv}"
                        f"{' — eier ukjent' if betinget else ''}")
                elif _GRANT_PUBLIC.search(s):
                    # Gjerdet ned igjen, og uten dette sporet ville
                    # avspillingen beholdt True fra en tidligere REVOKE. At
                    # granten kan komme fra en rolle uten grant option — og
                    # da bare gi en WARNING — endrer ikke svaret: det usikre
                    # tilfellet skal måles som åpent, ikke antas lukket.
                    gjerdet[sig] = False
                    spor[sig].append(f"{filnavn}: grant til public som {aktiv}")
                elif (rev := _REVOKE_MAL.search(s)) and _rammer(
                        rev.group(1), sig, basenavn[sig]) and (
                            _GRANT_OPSJON.match(rev.group(1))):
                    # EN REVOKE SOM IKKE TAR PRIVILEGIET. `GRANT OPTION FOR`
                    # tar bare PUBLICs adgang til å gi EXECUTE VIDERE — selve
                    # EXECUTE blir stående. Setningen beviser derfor
                    # ingenting, og river heller ingenting: tilstanden holdes
                    # der den var, uansett hvem som kjører den.
                    spor[sig].append(
                        f"{filnavn}: revoke av GRANT OPTION som {aktiv}"
                        f" — EXECUTE står igjen")
                elif (rev := _REVOKE_MAL.search(s)) and _rammer(
                        rev.group(1), sig, basenavn[sig]):
                    # Vakten kan stå i den SAMME setningen (`IF … THEN
                    # REVOKE …`) eller i en TIDLIGERE (`IF … THEN RAISE …;
                    # REVOKE …`). Begge er den samme grenen for basen, og
                    # ingen av dem er bevis for at REVOKE-en kjørte.
                    betinget = under_vakt or _BETINGET.search(s[:rev.start()])
                    # EIER, ikke rollenavn: det er eierskapet PostgreSQL
                    # spør etter, og en gjenskaping kan ha flyttet det.
                    er_eier = aktiv == eier[sig]
                    if betinget and er_eier:
                        # Vakten kan være usann i klyngen, og da revokeres
                        # ingenting. En setning som KANSKJE kjørte er ikke
                        # bevis for at gjerdet står, så tilstanden holdes der
                        # den var i stedet for å bli løftet til True. Var den
                        # alt False, blir den stående False — og det er
                        # nettopp den utgangen som ellers ble skjult av
                        # oppryddingen i `deploy/staging/migrer.py`.
                        spor[sig].append(
                            f"{filnavn}: betinget revoke som eier"
                            f" — kjørte kanskje ikke")
                    else:
                        # Som eier: gjerdet står. Som migrator: advarsel, og
                        # standard-ACL-en materialiseres — verre enn
                        # ingenting. En BETINGET revoke som migrator måles
                        # også som åpning: holder vakten, gjør den nettopp
                        # den skaden, og tvilen faller mot åpent.
                        gjerdet[sig] = er_eier
                        spor[sig].append(
                            f"{filnavn}: {'betinget ' if betinget else ''}"
                            f"revoke som {aktiv}"
                            f"{'' if er_eier else f' (eier: {eier[sig]})'}")
    return gjerdet, spor


def test_gjerdet_staar_ved_slutten_av_migrasjonshistorikken():
    """Kildeport: PUBLIC skal ikke ha EXECUTE når siste migrasjon er kjørt.

    En `REVOKE … FROM PUBLIC` kan MISLYKKES STILLE — kjøres den av en rolle
    som ikke eier funksjonen, advarer PostgreSQL og går videre, men
    materialiserer samtidig standard-ACL-en, som for en funksjon er EXECUTE
    for PUBLIC. Og en DROP tar ACL-en med seg, så enhver gjenskaping av en
    alt herdet funksjon åpner gjerdet på nytt.

    Nøyaktig dét skjedde i 028 (Codex P1 på #68): den gjenskapte
    `varsel_klaim_epost` og la REVOKE-en ETTER `ALTER … OWNER TO`, men FØR
    `SET LOCAL ROLE` — altså som migrator, som er medlem av eierrollen
    `WITH INHERIT FALSE`.

    ACL-testen under så det ikke, og kunne ikke se det: både CI og staging
    migrerer med `deploy/staging/migrer.py`, som ETTERPÅ kjører sin egen
    REVOKE som eier. Den målingen skjer på en base der oppryddingen alt har
    lukket hullet. Hullet er likevel ekte i vinduet mellom stegene, og
    permanent for den som kjører `db.kjorer.migrer` direkte.

    Derfor måles filene, og de måles SOM EN HISTORIKK, ikke én for én: 028
    er kjørt og er immutable, så den kan ikke repareres — den kan bare
    etterfølges (030). Testen spiller av alle migrasjonene i rekkefølge og
    krever at gjerdet står igjen til slutt. Neste gjenskaping som glemmer å
    sette det opp igjen, feiler her.
    """
    mig = Path(__file__).resolve().parents[1] / "db/migrations"
    gjerdet, spor = _spill_av(
        ((f.name, f.read_text(encoding="utf-8"))
         for f in sorted(mig.glob("[0-9][0-9][0-9]_*.sql"))), SENDERFUNKSJONER)
    for sig in gjerdet:
        assert gjerdet[sig] is not None, (
            f"{sig} finnes ikke etter siste migrasjon — den er droppet uten å"
            f" bli laget igjen, eller aldri laget. Spor: {spor[sig]}")
        assert gjerdet[sig] is True, (
            f"PUBLIC har EXECUTE på {sig} etter siste migrasjon — en"
            f" gjenskaping uten nytt gjerde, en REVOKE utenfor"
            f" `SET LOCAL ROLE {EIERROLLE}`, eller en GRANT tilbake til"
            f" PUBLIC. Spor: {spor[sig]}")


def test_avspillingen_ser_hver_vei_gjerdet_kan_falle():
    """Kontroll på selve målestokken: porten over er bare så god som denne.

    Avspillingen er en modell av ACL-en, og en modell som ikke kjenner en
    setning leser den som om den ikke fantes. Da blir testen over grønn av
    at den er blind — den verste formen for grønn, fordi den ser ut som et
    bevis. Hvert spor her er en vei PUBLIC kan få EXECUTE på nytt:

    * gjenskaping uten nytt gjerde — DROP-en tar ACL-en med seg (028, P1),
    * REVOKE som migrator — WARNING, og standard-ACL-en materialiseres,
    * `GRANT … TO PUBLIC` etter et gjerde som sto. Den er ikke hypotetisk på
      en annen måte enn de to andre: 027 og 028 granter begge EXECUTE
      eksplisitt, og en mottaker skrevet feil er én redigering unna.
    * samme grant med PUBLIC som ETT NAVN BLANT FLERE — `TO
      disponit_varselsender, PUBLIC`. Mottakeren er en LISTE, og formen leser
      som en helt vanlig grant til senderrollen helt til komma-et.
    * samme grant INNE I EN `DO`-BLOKK. 027, 030 og 031 legger alle den
      betingede senderrollegranten der, så det er nettopp formen en
      feilskrevet mottaker ville hatt.
    * en REVOKE på en OVERLAST — den skal ikke kunne lukke gjerdet for den
      kryss-tenante signaturen på vegne av en annen.
    * `GRANT … ON ALL FUNCTIONS IN SCHEMA … TO PUBLIC` — den ene veien til
      PUBLIC som ikke nevner navnet på det den åpner, og derfor den ene som
      silen på basenavn ikke fikk se. `ALL ROUTINES` er samme setning stavet
      om, og måles som samme sak.
    * en DROP uten gjenskaping — funksjonen er da BORTE, og et gjerde rundt
      ingenting er ikke et bevis. Uten dette sporet sto `True` fra forrige
      REVOKE igjen som om den fortsatt gjaldt. `DROP ROUTINE` er samme
      sletting stavet om, og måles som samme sak.
    * en VAKT som nevner den beskyttede signaturen mens REVOKE-en tar en
      overlast. Det er forskjellen på hva en setning NEVNER og hva den
      VIRKER på, og den forskjellen er hele signaturkravet. Sporet finnes i
      to utgaver — med og uten vakt — fordi den betingede utgaven ellers
      ville blitt fanget av regelen under, og målklausulen stått uprøvd.
    * den samme signaturen STAVET ANNERLEDES — `(integer,integer)`, `(int4,
      int4)`. Basen kjenner ingen forskjell; en modell som sammenligner
      stavemåter gjør det, og lar da et gjerde stå rundt en funksjon som er
      droppet.
    * den samme signaturen SKREVET SOM EN ERKLÆRING — med modus,
      parameternavn og `DEFAULT`. Alle er lovlige identiteter for den samme
      funksjonen, og 027 og 031 erklærer den selv slik. `OUT` teller ikke
      med i det hele tatt. Med motprøvene at skrellingen ikke bare tar
      siste ord: en annen type med navn foran er fortsatt en annen
      overlast, og en flerordstype skal stå hel.
    * et NAVN SOM BARE BEGYNNER LIKT, og et ANNET SKJEMA. Begge inneholder
      det beskyttede navnet som delstreng uten å være det objektet, og en
      lukkende setning om dem skal ikke lukke noe her.
    * en BETINGET revoke: som eier beviser den ingenting (vakten kan være
      usann), som migrator er den fortsatt en åpning. Og motprøven, som er
      den dyre halvdelen: den skal ikke RIVE et gjerde som alt står, ellers
      blir enhver betinget opprydding en falsk alarm.
    * en gjenskaping som overfører funksjonen til en ANNEN eier, med den
      velkjente `SET LOCAL ROLE disponit_domene_eier; REVOKE …` etterpå. Den
      leser som 027 og 031, og lukker likevel ingenting. Med motprøven at
      MIGRATOR som beholder sin egen funksjon FAKTISK eier den — ellers måler
      regelen et rollenavn, ikke et eierskap.
    * samme vakt, men ÅPNET I EN TIDLIGERE SETNING — `IF … THEN RAISE …;
      REVOKE …`. Semikolonet deler teksten, ikke grenen. Med motprøven at
      `END IF` faktisk LUKKER den: ellers ville regelen bare betydd «alt
      inne i en DO-blokk er betinget», og målt langt mer enn den vet.
    * et EIERSKIFTE UNDER EN VAKT, og en gjenskaping likeså. Skjedde de
      ikke, står funksjonen igjen hos en eier kilden ikke kjenner — og den
      velkjente halen `SET LOCAL ROLE disponit_domene_eier; REVOKE …`
      lukker da ingenting. Med motprøven at det UBETINGEDE eierskiftet
      fortsatt krediteres; ellers ville regelen bare slått av eierskapet.
    * et ROLLESKIFTE SKREVET PÅ EN ANNEN MÅTE — `SET ROLE`, `SET SESSION
      ROLE`, `SET ROLE TO`, `SET ROLE NONE`. Særlig skiftet TILBAKE: ses det
      ikke, bokføres en senere REVOKE på den gamle rollen, og modellen leser
      et gjerde der klyngen bare advarte. Med skillet som gjør `LOCAL` til
      noe annet enn støy: sesjonsformen overlever inn i neste fil,
      transaksjonsformen ikke.
    * samme vakt i en TAGGET blokk — `DO $acl$ … $acl$`. `$$` er bare det
      navnløse tilfellet, og en tagget blokk ble hverken strøket som kropp
      eller pakket ut som blokk. Med motprøvene at taggen PARES: en fremmed
      tagg avslutter hverken en kropp eller en gren.
    * en UTKOMMENTERT REVOKE — i begge PostgreSQLs kommentarformer, og
      nøstet. En merknad som dokumenterer den påkrevde eierrekkefølgen er
      ikke en utført setning. Med motprøvene at strykingen ikke SLUKER: det
      som står rundt kommentaren måles fortsatt, og en apostrof inne i den
      åpner ingen strengkonstant.

    Alle ville ellers blitt skjult for ACL-testen av oppryddingen i
    `deploy/staging/migrer.py`, akkurat som P1-en i 028 ble det.

    Og motprøven: skjemanavnet `public` i en grant til en annen rolle skal
    IKKE leses som PUBLIC — ellers ville modellen slått ut på 027s egne
    granter og gjort porten til støy.
    """
    sig = "varsel_klaim_epost(int,int)"
    n = [sig]
    # Formen 027/028/031 bruker: migrator lager funksjonen, OVERFØRER den til
    # domeneeieren, og gjerder den så inne som den eieren. Eierskiftet er en
    # del av `lag`, ikke pynt — det er det som gjør `gjerde` under til en
    # REVOKE fra funksjonens EIER og ikke bare fra en rolle med riktig navn.
    lag = ("CREATE OR REPLACE FUNCTION varsel_klaim_epost(int, int) ...;"
           " ALTER FUNCTION varsel_klaim_epost(int, int)"
           " OWNER TO disponit_domene_eier;")
    gjerde = ("SET LOCAL ROLE disponit_domene_eier;"
              " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
              " FROM PUBLIC; RESET ROLE;")

    assert _spill_av([("a.sql", lag + gjerde)], n)[0] == {sig: True}, \
        "gjerde satt av eieren skal stå"

    assert _spill_av([("a.sql", lag + gjerde), ("b.sql", lag)], n)[0] == {
        sig: False}, "gjenskaping uten nytt gjerde"

    assert _spill_av([("a.sql", lag + "REVOKE ALL ON FUNCTION"
                       " varsel_klaim_epost(int, int) FROM PUBLIC;")], n)[0] \
        == {sig: False}, "REVOKE som migrator er ikke gjerde"

    etterpaa = ("GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                " TO PUBLIC;")
    gjerdet, spor = _spill_av([("a.sql", lag + gjerde),
                               ("b.sql", etterpaa)], n)
    assert gjerdet == {sig: False}, \
        f"GRANT tilbake til PUBLIC skal åpne gjerdet. Spor: {spor}"
    assert f"b.sql: grant til public som {MIGRATORROLLE}" in spor[sig]

    # …og PUBLIC som ETT NAVN BLANT FLERE i mottakerlisten. En GRANT tar en
    # liste, og denne formen ser ut som en helt vanlig grant til senderrollen
    # helt til man leser komma-et. Den gir PUBLIC EXECUTE like fullt.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                   " TO disponit_varselsender, PUBLIC;")], n)
    assert gjerdet == {sig: False}, \
        f"PUBLIC i en mottakerliste skal åpne gjerdet. Spor: {spor}"

    # Samme grant, men betinget inne i en DO-blokk — formen 027/030/031
    # bruker for senderrollen, og den `_KROPP` ville strøket som en kropp.
    i_do = ("DO $$\nBEGIN\n"
            "    IF EXISTS (SELECT 1 FROM pg_roles"
            " WHERE rolname = 'disponit_varselsender') THEN\n"
            "        GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
            " TO PUBLIC;\n"
            "    END IF;\nEND $$;")
    gjerdet, spor = _spill_av([("a.sql", lag + gjerde), ("b.sql", i_do)], n)
    assert gjerdet == {sig: False}, \
        f"GRANT til PUBLIC i en DO-blokk skal åpne gjerdet. Spor: {spor}"

    # …og den samme blokken med RIKTIG mottaker skal ikke røre gjerdet.
    assert _spill_av([("a.sql", lag + gjerde),
                      ("b.sql", i_do.replace("TO PUBLIC",
                                             "TO disponit_varselsender"))],
                     n)[0] == {sig: True}, "DO-blokk med riktig mottaker"

    # En OVERLAST lukker ikke gjerdet for den kryss-tenante signaturen…
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                   " REVOKE ALL ON FUNCTION varsel_klaim_epost(text)"
                   " FROM PUBLIC; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, \
        f"REVOKE på `f(text)` sier ingenting om `f(int,int)`. Spor: {spor}"

    # …men en gjenskaping av en overlast regnes som åpning, fordi tvilen
    # skal falle mot åpent. Dette er den falske alarmen asymmetrien koster.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "CREATE OR REPLACE FUNCTION varsel_klaim_epost(text) ...;")],
        n)[0] == {sig: False}, "gjenskaping av overlast måles som åpning"

    # En BETINGET revoke er ikke bevis: er vakten usann i klyngen, revokeres
    # ingenting, og den gjenskapte funksjonen står åpen bak en setning som
    # LESER som et gjerde.
    betinget_gjerde = ("SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                       "    IF EXISTS (SELECT 1 FROM pg_roles"
                       " WHERE rolname = 'disponit_varselsender') THEN\n"
                       "        REVOKE ALL ON FUNCTION"
                       " varsel_klaim_epost(int, int) FROM PUBLIC;\n"
                       "    END IF;\nEND $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + betinget_gjerde)], n)
    assert gjerdet == {sig: False}, \
        f"en betinget revoke som eier er ikke et gjerde. Spor: {spor}"

    # …men den river heller ikke ned et gjerde som ALT står: den kan bare la
    # være å bevise noe. Uten dette ville regelen over vært en dyr no-op som
    # gjorde enhver betinget opprydding til en falsk alarm.
    assert _spill_av([("a.sql", lag + gjerde),
                      ("b.sql", betinget_gjerde)], n)[0] == {sig: True}, \
        "en betinget revoke skal ikke rive et gjerde som står"

    # …og VAKTEN OVERLEVER ET SEMIKOLON. Gjør blokken noe som helst FØR
    # REVOKE-en, havner `IF` og `REVOKE` i hver sin setning når kroppen
    # splittes, og en vakt som bare måles i egen setning er da borte.
    med_forspill = ("SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                    "    IF EXISTS (SELECT 1 FROM pg_roles"
                    " WHERE rolname = 'disponit_varselsender') THEN\n"
                    "        RAISE NOTICE 'rydder opp';\n"
                    "        REVOKE ALL ON FUNCTION"
                    " varsel_klaim_epost(int, int) FROM PUBLIC;\n"
                    "    END IF;\nEND $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + med_forspill)], n)
    assert gjerdet == {sig: False}, (
        "en vakt som åpnet i en tidligere setning er fortsatt en vakt."
        f" Spor: {spor}")

    # …og motprøven, som er den som gjør regelen over til noe annet enn «alt
    # inne i en DO-blokk er betinget»: END IF LUKKER GRENEN. En REVOKE etter
    # den står ubetinget, og lukker gjerdet som den skal.
    etter_end_if = ("SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                    "    IF EXISTS (SELECT 1 FROM pg_roles"
                    " WHERE rolname = 'disponit_varselsender') THEN\n"
                    "        RAISE NOTICE 'rydder opp';\n"
                    "    END IF;\n"
                    "    REVOKE ALL ON FUNCTION"
                    " varsel_klaim_epost(int, int) FROM PUBLIC;\n"
                    "END $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + etter_end_if)], n)
    assert gjerdet == {sig: True}, (
        "en REVOKE ETTER `END IF` er ubetinget og lukker gjerdet."
        f" Spor: {spor}")

    # Som MIGRATOR er den fortsatt en åpning: holder vakten, materialiserer
    # REVOKE-en standard-ACL-en, og det er verre enn ingenting.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", betinget_gjerde.replace(
             "SET LOCAL ROLE disponit_domene_eier; ", ""))], n)
    assert gjerdet == {sig: False}, \
        f"betinget revoke som migrator er en åpning. Spor: {spor}"

    # En DROP uten gjenskaping: funksjonen er BORTE, ikke åpen — og et gjerde
    # rundt ingenting er ikke et bevis. `None` faller i sluttkravet.
    # `ROUTINE` er PostgreSQLs generiske stavemåte for den samme slettingen,
    # og måles som samme sak — ellers er hullet bare skrevet om.
    for ord_ in ("FUNCTION", "ROUTINE"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"DROP {ord_} varsel_klaim_epost(int, int);")], n)
        assert gjerdet == {sig: None}, (
            f"en droppet funksjon ({ord_}) skal ikke stå som gjerdet."
            f" Spor: {spor}")

    # …men DROP + gjenskaping + nytt gjerde er 031s egen form, og skal stå.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION IF EXISTS varsel_klaim_epost(int, int);"
                   + lag + gjerde)], n)[0] == {sig: True}, \
        "drop + gjenskaping + gjerde som eier"

    # En DROP av en OVERLAST rører ikke den beskyttede — samme signaturkrav
    # som for REVOKE, og 027 gjør nettopp dette med `f(bigint, text, text)`.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION IF EXISTS varsel_klaim_epost(text);")],
        n)[0] == {sig: True}, "en droppet overlast er ikke den beskyttede"

    # …og en BAR DROP uten signatur, som PostgreSQL godtar når navnet er
    # entydig, gjelder enhver overlast — også denne.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION varsel_klaim_epost;")], n)[0] == {
        sig: None}, "bar DROP uten signatur treffer alle overlaster"

    # Vakten er ikke målet: en betinget REVOKE som NEVNER den beskyttede
    # signaturen, men bare tar overlasten, lukker ingenting.
    #
    # MERK at nevningen her står i en STRENGKONSTANT, og etter maskeringen er
    # den borte før målingen i det hele tatt skjer. Sporet holder derfor to
    # regler oppe samtidig, og isolerer ingen av dem. Målklausul-regelens
    # egen last bæres av overlastsporet over og av løkkeformen under —
    # begge er mutasjonstestet mot at `_rammer` fjernes fra REVOKE-grenen.
    vakt = ("DO $$\nBEGIN\n"
            "    IF to_regprocedure('varsel_klaim_epost(int,int)')"
            " IS NOT NULL THEN\n"
            "        REVOKE ALL ON FUNCTION varsel_klaim_epost(text)"
            " FROM PUBLIC;\n"
            "    END IF;\nEND $$;")
    gjerdet, spor = _spill_av(
        [("a.sql", lag), ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                                   + vakt + " RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en vakt som NEVNER signaturen er ikke en REVOKE som TAR den."
        f" Spor: {spor}")

    # Samme skille, men UTEN vakt — ellers ville regelen om betingede revoker
    # målt dette sporet i stedet, og målklausulen stått uprøvd. Løkkeformen er
    # 030s egen: en signaturliste i en `FOREACH`, som nevner den beskyttede
    # signaturen i hodet mens setningen under tar en annen.
    #
    # Signaturlisten er strengkonstanter og maskeres bort, så nevningen i
    # hodet er ikke lenger det som prøves. Det som står igjen — og som er
    # grunnen til at sporet blir værende — er at REVOKE-en tar en OVERLAST
    # uten vakt: fjernes `_rammer` fra REVOKE-grenen, lukker denne setningen
    # gjerdet for `(int,int)`, og sporet faller. Det er mutasjonstestet.
    loekke = ("DO $$\nDECLARE s text;\nBEGIN\n"
              "    FOREACH s IN ARRAY"
              " ARRAY['varsel_klaim_epost(int,int)']\n"
              "    LOOP\n"
              "        REVOKE ALL ON FUNCTION varsel_klaim_epost(text)"
              " FROM PUBLIC;\n"
              "    END LOOP;\nEND $$;")
    gjerdet, spor = _spill_av(
        [("a.sql", lag), ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                                   + loekke + " RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en ubetinget REVOKE på en overlast lukker ikke den beskyttede, selv"
        f" om setningen NEVNER den. Spor: {spor}")

    # Den skjemabrede granten: åpner alle tre, og NEVNER INGEN AV DEM. Den
    # eneste veien til PUBLIC som ikke skriver navnet på det den åpner, og
    # derfor den eneste som må måles før silen på basenavn.
    for form in ("ALL FUNCTIONS", "ALL ROUTINES"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"GRANT EXECUTE ON {form} IN SCHEMA public"
                       " TO PUBLIC;")], n)
        assert gjerdet == {sig: False}, \
            f"skjemabred grant ({form}) skal åpne gjerdet. Spor: {spor}"

    # Motprøven: `public` som SKJEMA, og en helt annen mottaker.
    assert _spill_av([("a.sql", lag + gjerde),
                      ("b.sql", "GRANT EXECUTE ON FUNCTION"
                       " public.varsel_klaim_epost(int, int)"
                       " TO disponit_varselsender;")], n)[0] == {
        sig: True}, "skjemanavnet `public` er ikke PUBLIC"

    # ET NAVN SOM BEGYNNER LIKT ER ET ANNET NAVN. `varsel_klaim_epost_hjelper`
    # inneholder hele det beskyttede navnet som delstreng, men er en annen
    # funksjon — og fordi ingen av signaturene i setningen begynner på
    # `varsel_klaim_epost(`, falt den før dette ned i «bart navn»-grenen og
    # lukket gjerdet på vegne av en fremmed.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                   " REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost_hjelper(interval) FROM PUBLIC;"
                   " RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE på et navn som bare BEGYNNER likt lukker ingenting."
        f" Spor: {spor}")

    # EIERSKAP, IKKE ROLLENAVN. En gjenskaping som ved et uhell overfører
    # funksjonen til en ANNEN eier, og så følger den velkjente halen
    # `SET LOCAL ROLE disponit_domene_eier; REVOKE …`, ser ut nøyaktig som
    # 027 og 031 — men PostgreSQL advarer bare, og standard-ACL-en (EXECUTE
    # for PUBLIC) blir stående.
    feil_eier = lag.replace("OWNER TO disponit_domene_eier",
                            "OWNER TO disponit_annen_eier") + gjerde
    assert feil_eier != lag + gjerde
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde), ("b.sql", feil_eier)], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE fra en rolle som ikke EIER funksjonen er ikke et gjerde,"
        f" uansett hva rollen heter. Spor: {spor}")

    # …og motprøven, som viser at det er EIERSKAPET som måles og ikke navnet
    # `disponit_domene_eier`: beholder migrator funksjonen selv, EIER
    # migrator den — og da lukker migrators egen REVOKE gjerdet.
    gjerdet, spor = _spill_av(
        [("a.sql", "CREATE OR REPLACE FUNCTION varsel_klaim_epost(int, int)"
                   " ...; REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost(int, int) FROM PUBLIC;")], n)
    assert gjerdet == {sig: True}, (
        "migrator EIER en funksjon den selv har laget og beholdt."
        f" Spor: {spor}")

    # SAMME TYPE, ULIK STAVEMÅTE. `integer` og `int4` er `int` for basen, så
    # en DROP skrevet slik fjerner nøyaktig den beskyttede funksjonen. Måltes
    # stavemåten bokstavelig, leste modellen den som en annen overlast og lot
    # gjerdet stå rundt noe som var borte.
    for alias in ("integer, integer", "int4, int4", "INT, INTEGER"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"DROP FUNCTION varsel_klaim_epost({alias});")], n)
        assert gjerdet == {sig: None}, (
            f"`{alias}` er den samme funksjonen som `(int,int)`."
            f" Spor: {spor}")

    # ET ARGUMENT ER MER ENN EN TYPE. `[modus] [navn] type [DEFAULT …]` er
    # alle lovlige måter å skrive den SAMME funksjonen på — 027 og 031
    # erklærer den selv med navn og standardverdi — og hver av dem dropper
    # nøyaktig den signaturen `(int,int)` beskytter.
    for skrivemaate in ("p_grense integer, p_maks integer",
                        "IN p_grense int, IN p_maks int",
                        "p_grense int, p_maks int DEFAULT 3",
                        "IN p_grense integer, INOUT p_maks int4 DEFAULT 3",
                        "p_grense int, p_maks int, OUT p_status text"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"DROP FUNCTION varsel_klaim_epost({skrivemaate});")], n)
        assert gjerdet == {sig: None}, (
            f"`{skrivemaate}` er den samme funksjonen som `(int,int)`."
            f" Spor: {spor}")

    # …og motprøvene, som er det som gjør skrellingen til noe annet enn «ta
    # siste ord»: en ANNEN type med navn foran er fortsatt en annen overlast,
    # og en type som ER flere ord skal ikke miste halvparten av seg selv.
    for annen in ("p_a bigint, p_b bigint",
                  "p_ts timestamp with time zone"):
        assert _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"DROP FUNCTION varsel_klaim_epost({annen});")],
            n)[0] == {sig: True}, f"`{annen}` er ikke `(int,int)`"

    # EN STRENGKONSTANT ER IKKE EN SETNING. En logglinje som SITERER den
    # påkrevde ACL-en — den slags merknad disse migrasjonene er fulle av —
    # ble lest som en utført REVOKE fra eieren, og løftet gjerdet til True
    # rundt en funksjon gjenskapingen nettopp hadde latt stå åpen.
    inert = ("SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
             "    RAISE NOTICE 'REVOKE ALL ON FUNCTION"
             " varsel_klaim_epost(int,int) FROM PUBLIC';\n"
             "END $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag), ("b.sql", inert)], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE som bare er SITERT i en logglinje er ikke et gjerde."
        f" Spor: {spor}")

    # …og et SEMIKOLON INNE I KONSTANTEN deler ingen setning. Gjorde det
    # det, havnet vakten og `RESET ROLE` på feil side av skillet — samme
    # skade som blokkommentarene gjorde før de ble strøket. `END IF` i den
    # samme teksten lukker heller ingen gren: REVOKE-en under står fortsatt
    # under vakten, og er derfor ikke bevis.
    delt_av_streng = ("SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                      "    IF EXISTS (SELECT 1 FROM pg_roles"
                      " WHERE rolname = 'disponit_varselsender') THEN\n"
                      "        RAISE NOTICE 'rydder opp; END IF';\n"
                      "        REVOKE ALL ON FUNCTION"
                      " varsel_klaim_epost(int, int) FROM PUBLIC;\n"
                      "    END IF;\nEND $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + delt_av_streng)], n)
    assert gjerdet == {sig: False}, (
        "et semikolon eller en `END IF` inne i en tekst er ikke SQL."
        f" Spor: {spor}")

    # …og EN DO-BLOKK I EN KONSTANT ER IKKE EN DO-BLOKK. Blokkene ble lett
    # opp i den RÅ teksten, altså før maskeringen, så en kommentartekst med
    # formen i seg ble pakket ut og spilt av som eierens SQL. PostgreSQL
    # lagrer bare kommentaren — modellen løftet et åpent gjerde til True på
    # den. Det er den samme blindsonen maskeringen finnes for, ett steg
    # tidligere i leddet enn maskeringen selv sto.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                   " COMMENT ON FUNCTION varsel_klaim_epost(int, int) IS"
                   " 'DO $$ BEGIN REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost(int, int) FROM PUBLIC; END $$';"
                   " RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en DO-blokk som bare er SITERT i en kommentartekst kjører ikke, og"
        f" er ikke et gjerde. Spor: {spor}")

    # …og motprøven, som er den som skiller regelen fra «DO-blokker teller
    # ikke»: en EKTE blokk ETTER den siterte pakkes fortsatt ut, og vakten i
    # den telles. Ble maskeringen for bred, ville 027, 030 og 031 — som alle
    # legger den betingede senderrollegranten i en DO-blokk — blitt usynlige.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "COMMENT ON FUNCTION varsel_klaim_epost(int, int) IS"
                   " 'DO $$ BEGIN REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost(int, int) FROM PUBLIC; END $$';"
                   + i_do)], n)
    assert gjerdet == {sig: False}, (
        "en ekte DO-blokk etter en sitert er fortsatt kode, og GRANT-en i"
        f" den åpner gjerdet. Spor: {spor}")

    # …og motprøven, som er det som gjør maskeringen til noe annet enn en ny
    # blindsone: EN `EXECUTE '…'` KJØRER. Maskeres den bort sammen med
    # logglinjene, blir dynamisk SQL usynlig — og det er den farlige
    # retningen. Som eier lukker den gjerdet, akkurat som den skrevne
    # formen.
    dynamisk = ("SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                "    EXECUTE 'REVOKE ALL ON FUNCTION"
                " varsel_klaim_epost(int, int) FROM PUBLIC';\n"
                "END $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + dynamisk)], n)
    assert gjerdet == {sig: True}, (
        "en dynamisk REVOKE fra eieren er et gjerde som alle andre."
        f" Spor: {spor}")

    # …og den samme veien tilbake: `EXECUTE format('GRANT … TO PUBLIC')` er
    # formen 003 alt bruker for annen DDL, og den åpner gjerdet.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    EXECUTE format('GRANT EXECUTE ON"
                   " FUNCTION varsel_klaim_epost(int, int) TO PUBLIC');\n"
                   "END $$;")], n)
    assert gjerdet == {sig: False}, (
        f"en dynamisk GRANT til PUBLIC åpner gjerdet. Spor: {spor}")

    # …og `EXECUTE` TAR ET UTTRYKK, ikke en tekst. En PARENTES rundt det er
    # en skrivemåte og ikke en betydning — `EXECUTE ('…')` kjører den samme
    # teksten — men modellen krevde markøren rett etter `EXECUTE`, med
    # `format(` som eneste unntak. Én parentes var derfor nok til at den
    # dynamiske granten aldri ble spilt av, og gjerdet ble stående True mens
    # PUBLIC hadde fått EXECUTE.
    for uttrykk in ("('GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                    " TO PUBLIC')",
                    "((format('GRANT EXECUTE ON FUNCTION"
                    " varsel_klaim_epost(int, int) TO PUBLIC')))",
                    "'GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                    " TO PUBLIC'"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"DO $$\nBEGIN\n    EXECUTE {uttrykk};\nEND $$;")], n)
        assert gjerdet == {sig: False}, (
            "en dynamisk GRANT åpner gjerdet uansett hvor mange parenteser"
            f" uttrykket står i. Spor: {spor}")

    # …og motprøven, som er den som gjør parentesene til en del av `EXECUTE`
    # og ikke til «en konstant i en parentes er kode»: den samme teksten i en
    # parentes UTEN `EXECUTE` foran er like inert som før. Det er nøkkelordet
    # som kjører teksten, ikke parentesen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    PERFORM ('GRANT EXECUTE ON FUNCTION"
                   " varsel_klaim_epost(int, int) TO PUBLIC');\nEND $$;")], n)
    assert gjerdet == {sig: True}, (
        "en konstant i en parentes er ikke kode — det er `EXECUTE` foran som"
        f" kjører den. Spor: {spor}")

    # …og et KONSTANT `format`-argument er en kjent verdi. `format('… TO %I',
    # 'PUBLIC')` er en helt vanlig dynamisk GRANT, men modellen spilte av
    # MALEN — med `%I` i behold — og `_GRANT_PUBLIC` fikk aldri se
    # mottakeren. Gjerdet ble stående True mens PUBLIC hadde fått EXECUTE.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    EXECUTE format('GRANT EXECUTE ON"
                   " FUNCTION varsel_klaim_epost(int, int) TO %I',"
                   " 'PUBLIC');\nEND $$;")], n)
    assert gjerdet == {sig: False}, (
        "et konstant `format`-argument står skrevet i filen, og skal regnes"
        f" ut. Spor: {spor}")

    # …og den samme veien tilbake, som er den som viser at `%I` settes inn
    # som et NAVN og ikke i anførselstegn: en `%I` som ble sitert, ville gitt
    # `REVOKE … ON FUNCTION "varsel_klaim_epost"(int, int)`, og den treffer
    # ingen signatur.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                         "    EXECUTE format('REVOKE ALL ON FUNCTION"
                         " %I(int, int) FROM PUBLIC',"
                         " 'varsel_klaim_epost');\nEND $$; RESET ROLE;")], n)
    assert gjerdet == {sig: True}, (
        "en dynamisk REVOKE med konstant navn treffer signaturen sin."
        f" Spor: {spor}")

    # …og MOTPRØVEN som skiller `%L` fra de to andre: `%L` er PostgreSQLs
    # egen sitering, så resultatet er en KONSTANT. `format('SELECT %L', 'REVOKE
    # … FROM PUBLIC')` velger bare ut en tekst — ble verdien satt inn rått,
    # leste modellen den siterte REVOKE-en som et gjerde eieren hadde satt.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                         "    EXECUTE format('SELECT %L', 'REVOKE ALL ON"
                         " FUNCTION varsel_klaim_epost(int, int) FROM"
                         " PUBLIC');\nEND $$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en `%L` siteres, og en sitert REVOKE er ikke et gjerde."
        f" Spor: {spor}")

    # …og `%%` er ETT tegn og ikke en plassholder: teller den som en, går
    # argumentene ut av takt og hele malen faller tilbake til å bli spilt av
    # med plassholderne i behold.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    EXECUTE format('GRANT EXECUTE ON"
                   " FUNCTION varsel_klaim_epost(int, int) TO %I %% %s',"
                   " 'PUBLIC', 'x');\nEND $$;")], n)
    assert gjerdet == {sig: False}, (
        f"`%%` er en prosent, ikke et argument. Spor: {spor}")

    # …og GRENSEN, som er den samme som for all annen SQL bygget av noe
    # ukjent: står det en VARIABEL i argumentlisten, ser ingen kildetest hva
    # den blir. Da spilles malen av som før, med `%I` i behold — et treff
    # mistes heller enn å bli diktet opp.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    EXECUTE format('GRANT EXECUTE ON"
                   " FUNCTION varsel_klaim_epost(int, int) TO %I',"
                   " mottaker);\nEND $$;")], n)
    assert gjerdet == {sig: True}, (
        "en variabel som `format`-argument er ukjent, og modellen dikter den"
        f" ikke opp. Spor: {spor}")

    # …og den skarpe kanten på den grensen: et argument som er DELVIS
    # konstant, er ukjent HELT. `prefiks || 'varsel_klaim_epost'` inneholder
    # en konstant, men verdien er det bare basen som vet — og en modell som
    # plukket konstanten ut av uttrykket, ville lest en REVOKE mot et navn
    # den ikke kan vite at treffer, og satt et gjerde som ikke finnes.
    # Derfor krever argumentlisten markører HELE VEIEN, ikke bare et treff
    # på en markør i den.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                         "    EXECUTE format('REVOKE ALL ON FUNCTION"
                         " %I(int, int) FROM PUBLIC',"
                         " prefiks || 'varsel_klaim_epost');\n"
                         "END $$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "et delvis konstant argument er ukjent, og konstanten i det er ikke"
        f" verdien. Spor: {spor}")

    # …og den samme grensen der den er lettest å lese: en mal modellen ikke
    # kjenner formen på, LØSES IKKE. `%1$s` og de andre bredde-/posisjons-
    # formene finnes ikke i disse migrasjonene, og et antall som ikke går
    # opp er like ukjent. `None` betyr «spill av malen som før».
    assert _formatert("a %s b", ["x"]) == "a x b", \
        "`%s` er verdien slik den står"
    assert _formatert("%L", ["a'b"]) == "'a''b'", \
        "`%L` er PostgreSQLs egen sitering, og apostrofen dobles i den"
    assert _formatert("%1$s", ["x"]) is None, \
        "en posisjonsform er en mal modellen ikke kjenner"
    assert _formatert("%s %s", ["x"]) is None, \
        "flere plassholdere enn argumenter går ikke opp"
    assert _formatert("ingen", ["x"]) is None, \
        "flere argumenter enn plassholdere går ikke opp heller"

    # …og NYTTELASTEN KAN VÆRE DOLLARSITERT. `EXECUTE $sql$…$sql$` er en
    # fullt vanlig dynamisk setning, og formen er nettopp den man når til
    # når teksten selv er full av apostrofer — altså i en ACL-setning som
    # siterer noe. For `_KROPP` så den ut som en funksjonskropp: nyttelasten
    # ble strøket før `_DYNAMISK` fikk se den, og gjerdet ble stående True
    # mens PUBLIC hadde fått EXECUTE.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $do$\nBEGIN\n    EXECUTE $sql$GRANT EXECUTE ON"
                   " FUNCTION varsel_klaim_epost(int, int) TO PUBLIC$sql$;\n"
                   "END $do$;")], n)
    assert gjerdet == {sig: False}, (
        "en dollarsitert dynamisk GRANT er en GRANT, ikke en kropp."
        f" Spor: {spor}")

    # …og den samme veien: som eier lukker den, akkurat som apostrofformen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; DO $do$\n"
                         "BEGIN\n    EXECUTE $sql$REVOKE ALL ON FUNCTION"
                         " varsel_klaim_epost(int, int) FROM PUBLIC$sql$;\n"
                         "END $do$; RESET ROLE;")], n)
    assert gjerdet == {sig: True}, (
        "en dollarsitert dynamisk REVOKE fra eieren er et gjerde som alle"
        f" andre. Spor: {spor}")

    # …og MOTPRØVEN, som er den som holder `_KROPP` i live ved siden av den
    # nye grenen: en dollarsitert tekst uten `EXECUTE` foran er en KROPP, og
    # en kropp kjører ikke av å bli laget. Ble dollartekstene pakket UT i
    # stedet for å bli strøket, ville hver funksjonskropp i historikken blitt
    # spilt av som SQL — og det er mutasjonstestet at dette sporet faller da.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "CREATE FUNCTION hjelper() RETURNS void LANGUAGE plpgsql"
                   " AS $$ BEGIN GRANT EXECUTE ON FUNCTION"
                   " varsel_klaim_epost(int, int) TO PUBLIC; END $$;")], n)
    assert gjerdet == {sig: True}, (
        "en GRANT som står i en KROPP kjører ikke av at kroppen lages."
        f" Spor: {spor}")

    # …og den samme grensen ett lag ned: en dollarsitert tekst INNE I
    # nyttelasten er sitert der også, og `SELECT $q$…$q$` velger den bare ut.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier; DO $do$\nBEGIN\n"
                   "    EXECUTE $sql$SELECT $q$REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost(int, int) FROM PUBLIC$q$ $sql$;\n"
                   "END $do$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE som bare er SITERT i den kjørte teksten er ikke et gjerde,"
        f" heller ikke dollarsitert. Spor: {spor}")

    # …og en APOSTROF i nyttelasten er grunnen til at formen brukes: den
    # maskeres der, og en ekte GRANT ved siden av den er fortsatt kode.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $do$\nBEGIN\n    EXECUTE $sql$SELECT 'x'; GRANT"
                   " EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                   " TO PUBLIC$sql$;\nEND $do$;")], n)
    assert gjerdet == {sig: False}, (
        "en ekte GRANT ved siden av en apostrofsitert tekst i en"
        f" dollarsitert nyttelast åpner gjerdet. Spor: {spor}")

    # …OG EN `DO`-BLOKK I NYTTELASTEN ER EN DO-BLOKK (Codex P2 på #74).
    # `EXECUTE 'DO $$ … $$'` er en helt vanlig innpakning, og PostgreSQL
    # KJØRER den indre blokken. Nyttelasten gikk før rett til splittingen,
    # som stryker alt dollarsitert som funksjonskropper — og den indre
    # blokken ble dermed strøket, med GRANT-en i seg. Gjerdet ble stående
    # True mens PUBLIC hadde fått EXECUTE.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $ytre$\nBEGIN\n    EXECUTE 'DO $$ BEGIN GRANT EXECUTE"
                   " ON FUNCTION varsel_klaim_epost(int, int) TO PUBLIC;"
                   " END $$';\nEND $ytre$;")], n)
    assert gjerdet == {sig: False}, (
        "en DO-blokk i en EXECUTE-nyttelast er kode som kjører."
        f" Spor: {spor}")

    # …og den samme veien tilbake, som eier.
    indre_revoke = ("DO $ytre$\nBEGIN\n    EXECUTE 'DO $$ BEGIN REVOKE ALL ON"
                    " FUNCTION varsel_klaim_epost(int, int) FROM PUBLIC;"
                    " END $$';\nEND $ytre$;")
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; "
                         + indre_revoke + " RESET ROLE;")], n)
    assert gjerdet == {sig: True}, (
        "en REVOKE i en DO-blokk i en nyttelast er et gjerde som alle andre."
        f" Spor: {spor}")

    # …og VAKTEN følger med HELE veien ned: gjennom `EXECUTE`-setningen, inn
    # i nyttelasten og videre inn i den indre blokken. En betinget REVOKE er
    # ikke bevis, uansett hvor mange lag den står i.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; "
                         + indre_revoke.replace(
                             "BEGIN\n    EXECUTE", "BEGIN\n    IF nei THEN"
                             " EXECUTE").replace("$$';\n", "$$'; END IF;\n")
                         + " RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en betinget REVOKE er ikke bevis, heller ikke i en DO-blokk i en"
        f" nyttelast. Spor: {spor}")

    # …og MOTPRØVEN som skiller en BLOKK fra en KROPP ett lag ned: en
    # `CREATE FUNCTION … AS $$ … $$` i nyttelasten LAGER en funksjon, og en
    # kropp kjører ikke av å bli laget. Ble hver dollartekst i nyttelasten
    # pakket ut, ville denne GRANT-en åpnet gjerdet.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $ytre$\nBEGIN\n    EXECUTE 'CREATE FUNCTION hjelper()"
                   " RETURNS void LANGUAGE plpgsql AS $$ BEGIN GRANT EXECUTE"
                   " ON FUNCTION varsel_klaim_epost(int, int) TO PUBLIC;"
                   " END $$';\nEND $ytre$;")], n)
    assert gjerdet == {sig: True}, (
        "en GRANT i en KROPP kjører ikke av at kroppen lages, heller ikke"
        f" når `CREATE FUNCTION` selv står i en nyttelast. Spor: {spor}")

    # …og den andre motprøven: maskeringen står FØR blokkeletingen i
    # nyttelasten også, så en DO-blokk som bare er SITERT i den kjørte
    # teksten er fortsatt inert.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier; DO $ytre$\nBEGIN\n"
                   "    EXECUTE 'COMMENT ON FUNCTION"
                   " varsel_klaim_epost(int, int) IS ''DO $$ BEGIN REVOKE ALL"
                   " ON FUNCTION varsel_klaim_epost(int, int) FROM PUBLIC;"
                   " END $$''';\nEND $ytre$; RESET ROLE;")], n)
    assert gjerdet == {sig: True}, (
        "en DO-blokk som bare er sitert i nyttelasten lagrer en kommentar og"
        f" kjører ingenting. Spor: {spor}")

    # …og den SKREVNE formen er fortsatt den skrevne: en dollarsitert tekst
    # skrives tilbake med taggen sin og ikke med apostrofer. `$sql$…$sql$`
    # har ingen escaping i det hele tatt, så en dobling ville vært en annen
    # tekst — og det er denne formen 031-sporet leser rekkefølge på.
    #
    # Og INNHOLDET er den verdien som sto der, med sin egen skrivemåte:
    # normaliseringen til småbokstaver gjelder SYNTAKS. `execute` og
    # `$sql$` er syntaks; `GRANT a TO b` er innholdet i en konstant, og
    # PostgreSQL sammenligner ikke to konstanter likt fordi de er stavet
    # med ulike bokstavstørrelser.
    assert [s for s, _, _ in _setninger(
        "DO $do$ BEGIN EXECUTE $sql$GRANT a TO b$sql$; END $do$;")][0] == \
        "begin execute $sql$GRANT a TO b$sql$", \
        "en dollarsitert nyttelast skrives tilbake med taggen og innholdet"

    # …OG DEN SAMME REGELEN DER DEN FAKTISK BETYR NOE (Codex P2 på #74).
    # `sprak = 'NB'` og `sprak = 'nb'` treffer to forskjellige verdier i
    # basen. Småskrev gjenskrivingen konstanten, leste 031-sporet en
    # omskrevet predikat som om den sto uendret, og porten som skal fange
    # nettopp den omskrivingen ble stående grønn på en migrasjon som ikke
    # ville truffet en eneste lagret rad.
    assert [s for s, _, _ in _setninger(
        "UPDATE varselvalg SET sprak = NULL WHERE sprak = 'NB';")] == \
        ["update varselvalg set sprak = null where sprak = 'NB'"], \
        "en konstant er en VERDI, og skrivemåten i den er ikke syntaks"

    # …og motprøven som holder normaliseringen i live ved siden av: TOMROMMET
    # i konstanten klappes fortsatt sammen, ellers ville en setning brutt
    # over linjer lest annerledes enn den samme på én linje.
    assert [s for s, _, _ in _setninger("SELECT 'A\n   B';")] == \
        ["select 'A B'"], \
        "tomrommet i en konstant er skrivemåte, bokstavstørrelsen er ikke"

    # …og den ene veien konstanten LIKEVEL blir SQL: en `EXECUTE`-nyttelast
    # kjører, og der er den syntaks igjen. Da småskrives den som den
    # setningen den er — det er nettopp derfor avspillingen ikke merker
    # forskjellen på den skrevne formen.
    assert [s for s, _, _ in _setninger(
        "DO $$ BEGIN EXECUTE 'GRANT a TO b'; END $$;")][1] == \
        "grant a to b", \
        "teksten `EXECUTE` kjører er en SETNING, og normaliseres som en"

    # …OG DEN KJØRTE TEKSTEN ER SQL, IKKE FERDIGMÅLT SQL. Nyttelasten ble før
    # gitt videre rå, og som sin egen maskerte form — som om den ikke selv
    # kunne inneholde en strengkonstant. En `EXECUTE 'SELECT ''REVOKE …'''`
    # VELGER da bare ut en tekst i basen, men leste i modellen som en utført
    # REVOKE fra eieren: gjerdet ble True mens PUBLIC beholdt EXECUTE. Det er
    # den samme blindsonen maskeringen av filteksten lukket, ett lag ned.
    sitert_i_execute = (
        "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
        "    EXECUTE 'SELECT ''REVOKE ALL ON FUNCTION"
        " varsel_klaim_epost(int,int) FROM PUBLIC''';\n"
        "END $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag), ("b.sql", sitert_i_execute)], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE som bare er SITERT inne i den kjørte teksten er ikke et"
        f" gjerde — `SELECT` velger den ut, den kjører ikke. Spor: {spor}")

    # …og motprøven, som er det som skiller maskeringen fra «alt inne i en
    # EXECUTE teller ikke»: en EKTE setning ved siden av den siterte er
    # fortsatt kode. Semikolonet inne i konstanten deler heller ingen
    # setning her — ellers hadde GRANT-en blitt hakket i to og forsvunnet.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    EXECUTE 'SELECT ''; GRANT ingenting'';"
                   " GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                   " TO PUBLIC';\nEND $$;")], n)
    assert gjerdet == {sig: False}, (
        "en ekte GRANT ved siden av en sitert tekst i den samme nyttelasten"
        f" åpner gjerdet. Spor: {spor}")

    # …og KOMMENTARENE I NYTTELASTEN er basens kommentarer. En `--` inni den
    # kjørte teksten kommenterer ut resten av linjen for PostgreSQL også, så
    # en ACL-setning skrevet der utføres ikke — og skal ikke måles som om den
    # ble det.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                   "    EXECUTE 'SELECT 1; -- REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost(int, int) FROM PUBLIC';\n"
                   "END $$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en utkommentert REVOKE inne i den kjørte teksten utføres ikke, og"
        f" er ikke et gjerde. Spor: {spor}")

    # …og motprøven til DEN: kommentarstrykingen skal ta kommentaren, ikke
    # setningen foran den. Ellers ville regelen gjort enhver dokumentert
    # dynamisk REVOKE usynlig — den farlige retningen, én gang til.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                         "    EXECUTE 'REVOKE ALL ON FUNCTION"
                         " varsel_klaim_epost(int, int) FROM PUBLIC"
                         " -- gjerdet, jf. 030';\nEND $$; RESET ROLE;")], n)
    assert gjerdet == {sig: True}, (
        "en kommentar ETTER en dynamisk REVOKE stryker kommentaren, ikke"
        f" REVOKE-en. Spor: {spor}")

    # …og VAKTEN GJELDER OGSÅ DEN. `IF … THEN EXECUTE '…'` er ETT
    # semikolonfragment: grentellingen ser `IF`-en først i fragmentet
    # ETTER, og teksten som pakkes ut har ingen `IF` foran seg å bli lest
    # på. En betinget dynamisk REVOKE ble derfor spilt av som ubetinget og
    # løftet gjerdet til True — mens klyngen, med usann vakt, ikke revokerte
    # noe som helst.
    betinget_dynamisk = (
        "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
        "    IF EXISTS (SELECT 1 FROM pg_roles"
        " WHERE rolname = 'disponit_varselsender') THEN\n"
        "        EXECUTE 'REVOKE ALL ON FUNCTION"
        " varsel_klaim_epost(int, int) FROM PUBLIC';\n"
        "    END IF;\nEND $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + betinget_dynamisk)], n)
    assert gjerdet == {sig: False}, (
        "en dynamisk REVOKE under en vakt er ikke bevis for at gjerdet står,"
        f" heller ikke når vakten står i den samme setningen. Spor: {spor}")

    # …og motprøven, av samme grunn som for den skrevne formen: den river
    # ikke ned et gjerde som alt står. Uten den ville regelen lest som «alt
    # med en `IF` i nærheten teller ikke».
    assert _spill_av([("a.sql", lag + gjerde),
                      ("b.sql", betinget_dynamisk)], n)[0] == {sig: True}, \
        "en betinget dynamisk revoke skal ikke rive et gjerde som står"

    # …og `END IF` LUKKER GRENEN her også: en dynamisk REVOKE ETTER den står
    # ubetinget, og lukker gjerdet. Det er dette som skiller «vakten i det
    # samme fragmentet» fra «en `IF` hvor som helst i blokken».
    etter_end_if = (
        "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
        "    IF EXISTS (SELECT 1 FROM pg_roles"
        " WHERE rolname = 'disponit_varselsender') THEN\n"
        "        RAISE NOTICE 'rydder opp';\n"
        "    END IF;\n"
        "    EXECUTE 'REVOKE ALL ON FUNCTION"
        " varsel_klaim_epost(int, int) FROM PUBLIC';\n"
        "END $$; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + etter_end_if)], n)
    assert gjerdet == {sig: True}, (
        "en dynamisk REVOKE ETTER `END IF` er ubetinget og lukker gjerdet."
        f" Spor: {spor}")

    # EN KONSTANT KAN HA ET PREFIKS. `E'…'` og `U&'…'` er like gyldige
    # skrivemåter som den bare, og modellen kjente bare den bare. Prefikset
    # ble stående igjen utenfor markøren, `EXECUTE E'…'` maskerte til
    # `execute e<markør>`, og den dynamiske setningen falt ut av
    # avspillingen — den farlige veien: en GRANT til PUBLIC ble usynlig og
    # gjerdet ble stående True.
    for pre in ("E", "e", "U&", "u&"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"DO $$\nBEGIN\n    EXECUTE {pre}'GRANT EXECUTE ON"
                       " FUNCTION varsel_klaim_epost(int, int) TO PUBLIC';\n"
                       "END $$;")], n)
        assert gjerdet == {sig: False}, (
            f"`{pre}'…'` er en strengkonstant som alle andre, og en dynamisk"
            f" GRANT skrevet slik åpner gjerdet. Spor: {spor}")

        # …og den samme veien: prefikset skal ikke gjøre setningen usynlig,
        # bare fordi den peker riktig vei denne gangen.
        gjerdet, spor = _spill_av(
            [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier;"
                             f" DO $$\nBEGIN\n    EXECUTE {pre}'REVOKE ALL ON"
                             " FUNCTION varsel_klaim_epost(int, int)"
                             " FROM PUBLIC';\nEND $$; RESET ROLE;")], n)
        assert gjerdet == {sig: True}, (
            f"en dynamisk REVOKE skrevet `{pre}'…'` er et gjerde som alle"
            f" andre. Spor: {spor}")

    # BAKSTREKEN ER EN ESCAPE I EN `E'…'`, og bare der. Slutter konstanten
    # på den første `\'`, blir halen — som godt kan inneholde en `--` —
    # lest som kode, og den gjenværende teksten forskjøvet med den. Her ville
    # `-- it\'s fine` blitt strøket som kommentar og GRANT-en delt i to.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n    EXECUTE E'GRANT EXECUTE ON FUNCTION"
                   " varsel_klaim_epost(int, int) TO PUBLIC"
                   " -- it\\'s fine';\nEND $$;")], n)
    assert gjerdet == {sig: False}, (
        "en `\\'` avslutter ikke en E-streng, og halen er tekst — ikke en"
        f" kommentar som deler setningen. Spor: {spor}")

    # …og `\n` I EN E-STRENG ER TOMROM, ikke bokstaven n. Ble den lest
    # bokstavelig, sto det `fromnpublic` igjen der setningen sier
    # `FROM\nPUBLIC`, og en ekte REVOKE falt ut av avspillingen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                         "    EXECUTE E'REVOKE ALL ON FUNCTION"
                         " varsel_klaim_epost(int, int) FROM\\nPUBLIC';\n"
                         "END $$; RESET ROLE;")], n)
    assert gjerdet == {sig: True}, (
        f"`\\n` i en E-streng er tomrom, ikke en bokstav. Spor: {spor}")

    # MOTPRØVEN, og den som gjør prefikset til noe annet enn «hopp over
    # bokstaven foran»: en SITERT E-streng er like inert som en bar. Den er
    # ikke kode av å ha et prefiks — det er `EXECUTE` foran som avgjør.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier; DO $$\nBEGIN\n"
                   "    RAISE NOTICE E'REVOKE ALL ON FUNCTION"
                   " varsel_klaim_epost(int, int) FROM PUBLIC';\n"
                   "END $$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE som bare er SITERT i en E-streng er ikke et gjerde."
        f" Spor: {spor}")

    assert _uten_strenger("select kolonne'a''b'")[1] == [("", "a'b")], \
        "`kolonne` fulgt av `'…'` er et navn og en bar konstant"
    assert _uten_strenger(r"select E'a\'b'")[1] == [("e", "a'b")], \
        "`E'…'` er én konstant, og `\\'` er apostrofen i den"

    # DEN SAMME REGELEN I KOMMENTARSTRYKEREN. Den hopper over konstantene
    # nettopp for at en `--` inne i en tekst ikke skal bli en kommentar, og
    # må derfor kjenne den samme slutten som maskeringen. Gjør den ikke det,
    # slutter E-strengen på den første `\'`, og halen — med `--` i seg — blir
    # strøket som kommentar, med alt som fulgte på den linjen.
    assert _uten_kommentarer(r"raise notice E'a\'b -- c';") == \
        r"raise notice E'a\'b -- c';", \
        "en `--` inne i en E-streng er tekst, ikke en kommentar"

    # …og motprøven, som er det som gjør prefikset til en REGEL og ikke til
    # «hopp over bokstaven foran»: en `e` som er SLUTTEN PÅ ET NAVN er ikke
    # et prefiks. `kolonne'a\'` er da en HEL bar konstant — bakstreken er et
    # vanlig tegn i den — og `-- c'` etter den er en ekte kommentar.
    assert (_uten_kommentarer(r"select kolonne'a\'b -- c'")
            == r"select kolonne'a\'b "), (
        "`kolonne` fulgt av `'…'` er et navn og en bar konstant — og der er"
        " bakstreken bare et tegn")

    # EN `"…"` ER ET NAVN, IKKE EN KONSTANT. `"customer's"` er en lovlig
    # identifikator, og apostrofen i den er et tegn i navnet. Leses den som
    # en åpning, slutter den falske konstanten først på neste apostrof i
    # filen — her `'x'` i COMMENT-en — og alt imellom, semikolonene og en
    # `GRANT EXECUTE … TO PUBLIC`, forsvinner inn i én markør. Gjerdet ble
    # da stående True mens PUBLIC var åpnet igjen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "CREATE TABLE \"customer's\" (id int);"
                   " GRANT EXECUTE ON FUNCTION varsel_klaim_epost(int, int)"
                   " TO PUBLIC;"
                   " COMMENT ON TABLE \"customer's\" IS 'x';")], n)
    assert gjerdet == {sig: False}, (
        "apostrofen i en sitert identifikator åpner ingen konstant, og skal"
        f" ikke sluke setningen etter den. Spor: {spor}")

    # …og motprøven, som er den som gjør identifikatorgrenen til noe annet
    # enn «apostrofer teller ikke etter en `"`»: konstanten ETTER en sitert
    # identifikator maskeres fortsatt, og en REVOKE sitert i den er like
    # inert som ellers. Ble maskeringen slått av, ville denne lest som et
    # gjerde.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                   " COMMENT ON TABLE \"customer's\" IS 'REVOKE ALL ON"
                   " FUNCTION varsel_klaim_epost(int, int) FROM PUBLIC';"
                   " RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE sitert i en konstant etter en sitert identifikator er"
        f" fortsatt bare tekst. Spor: {spor}")

    # …og den andre motprøven, som er grunnen til at identifikatoren gis
    # tilbake URØRT og ikke bare maskeres bort sammen med konstantene: et
    # sitert navn er FORTSATT navnet. `"varsel_klaim_epost"(int,int)` er
    # den beskyttede funksjonen, og en GRANT til PUBLIC skrevet slik åpner
    # gjerdet. Ble navnet maskert, ville nettopp den setningen blitt usynlig
    # — den farlige retningen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", 'GRANT EXECUTE ON FUNCTION "varsel_klaim_epost"(int, int)'
                   " TO PUBLIC;")], n)
    assert gjerdet == {sig: False}, (
        "et sitert navn er det samme navnet, og en GRANT til PUBLIC skrevet"
        f" slik åpner gjerdet. Spor: {spor}")

    # …og den samme regelen i kommentarstrykeren, av samme grunn som for
    # konstantene: en `--` inne i et NAVN er tegn i navnet, ikke en
    # kommentar som stryker resten av linjen.
    assert _uten_kommentarer('select "a--b" from t;') == \
        'select "a--b" from t;', \
        "en `--` inne i en sitert identifikator er tegn i navnet"

    # …og `""` er identifikatorens egen dobling — ETT tegn, ikke slutt.
    # Leses den som slutt, står den andre halvdelen igjen som kode, og en
    # `--` etter den stryker linjen den ikke skulle rørt.
    assert _uten_kommentarer('select "a""--b" from t;') == \
        'select "a""--b" from t;', \
        "`\"\"` er ett tegn i en sitert identifikator, ikke slutten på den"

    # Å FLYTTE ET NAVN ER Å FJERNE DET. Funksjonen lever videre — det gjør
    # ikke navnet senderen kaller, og et gjerde rundt et navn som er borte er
    # ikke et bevis. Samme utgang som en DROP, gjennom en annen dør.
    for form in ("RENAME TO varsel_klaim_epost_v2", "SET SCHEMA arkiv"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"ALTER FUNCTION varsel_klaim_epost(int, int)"
                       f" {form};")], n)
        assert gjerdet == {sig: None}, (
            f"`{form}` fjerner det beskyttede navnet. Spor: {spor}")

    # …og motprøvene, som er det som skiller regelen fra «enhver ALTER er en
    # fjerning»: EIERSKIFTET er også en `ALTER FUNCTION`, og det flytter ikke
    # navnet noe sted. En OMDØPT OVERLAST er heller ikke den beskyttede.
    assert _spill_av([("a.sql", lag + gjerde)], n)[0] == {sig: True}, \
        "`ALTER … OWNER TO` i `lag` er ikke en fjerning"
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(text)"
                   " RENAME TO noe_annet;")], n)[0] == {sig: True}, \
        "en omdøpt OVERLAST rører ikke den beskyttede signaturen"

    # …og gjenskaping av navnet etterpå er den lovlige formen: omdøpingen
    # arkiverer den gamle, `lag + gjerde` setter opp den nye. Uten dette
    # ville regelen over gjort enhver arkivering til en permanent rød port.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO varsel_klaim_epost_v1;" + lag + gjerde)],
        n)[0] == {sig: True}, "omdøping + gjenskaping + nytt gjerde"

    # …OG FLYTTINGEN HAR EN VEI TILBAKE. En DROP er endelig; en flytting er
    # det ikke. Objektet lever, og ACL-en og eieren følger DET og ikke navnet
    # — så en arkivering og en tilbakeføring er en fullt lovlig runde som
    # ender akkurat der den begynte. Modellen kjente bare utgangen: `_rammer`
    # godtar en kilde som alt heter det beskyttede navnet i `public`, og en
    # identitet som ikke gjorde det lenger, kunne aldri bli den igjen. Runden
    # endte derfor på None, og kildeporten rødmet på en funksjon som sto der
    # med gjerdet sitt.
    for ut, inn in (("RENAME TO tmp_kle", "ALTER FUNCTION tmp_kle(int, int)"
                     " RENAME TO varsel_klaim_epost"),
                    ("SET SCHEMA arkiv",
                     "ALTER FUNCTION arkiv.varsel_klaim_epost(int, int)"
                     " SET SCHEMA public")):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + gjerde),
             ("b.sql", f"ALTER FUNCTION varsel_klaim_epost(int, int) {ut};"),
             ("c.sql", f"{inn};")], n)
        assert gjerdet == {sig: True}, (
            f"`{ut}` og tilbake igjen er den samme funksjonen, med det samme"
            f" gjerdet. Spor: {spor}")

    # …også I TO STEG, som er den eneste veien tilbake når BEGGE delene av
    # navnet er flyttet. Mellomsteget nevner ikke det beskyttede navnet i det
    # hele tatt, og måles derfor på den flyttede identiteten — ikke på silen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO tmp_kle;"
                   " ALTER FUNCTION tmp_kle(int, int) SET SCHEMA arkiv;"),
         ("c.sql", "ALTER FUNCTION arkiv.tmp_kle(int, int) SET SCHEMA public;"
                   " ALTER FUNCTION tmp_kle(int, int)"
                   " RENAME TO varsel_klaim_epost;")], n)
    assert gjerdet == {sig: True}, (
        f"to steg ut og to steg inn er den samme runden. Spor: {spor}")

    # …og TILSTANDEN BÆRES, den dikters ikke opp. Er gjerdet nede når
    # funksjonen flyttes, er det nede når den kommer tilbake — ellers ville
    # veien tilbake vært en gratis herding.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO tmp_kle;"),
         ("c.sql", "ALTER FUNCTION tmp_kle(int, int)"
                   " RENAME TO varsel_klaim_epost;")], n)
    assert gjerdet == {sig: False}, (
        "en funksjon som flyttes UTEN gjerde kommer tilbake uten gjerde."
        f" Spor: {spor}")

    # MOTPRØVENE, og de er det som gjør veien tilbake til noe annet enn et
    # hull: den gjelder BARE identiteten som faktisk ble flyttet ut, og bare
    # når ingenting annet har skjedd med den underveis.
    #
    # En ANNEN funksjon som døpes om TIL det beskyttede navnet er ikke den
    # beskyttede som kommer tilbake — den er en fremmed med riktig navn, og
    # ACL-en er dens egen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION varsel_klaim_epost(int, int);"),
         ("c.sql", "ALTER FUNCTION en_annen(int, int)"
                   " RENAME TO varsel_klaim_epost;")], n)
    assert gjerdet == {sig: None}, (
        "en DROP er endelig — en fremmed med det riktige navnet leverer"
        f" ingen tilstand tilbake. Spor: {spor}")

    # …og en OVERLAST av det flyttede navnet er heller ikke det flyttede
    # objektet: argumentene må stemme, som overalt ellers i modellen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO tmp_kle;"),
         ("c.sql", "ALTER FUNCTION tmp_kle(text)"
                   " RENAME TO varsel_klaim_epost;")], n)
    assert gjerdet == {sig: None}, (
        f"`tmp_kle(text)` er ikke `tmp_kle(int,int)`. Spor: {spor}")

    # …og et USKREVET skjema finner ikke en funksjon som er flyttet UT av
    # `public`: søkestien under migrering er `public`, så `ALTER FUNCTION
    # varsel_klaim_epost(int,int) SET SCHEMA public` treffer ingenting når
    # objektet står i `arkiv`.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " SET SCHEMA arkiv;"),
         ("c.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " SET SCHEMA public;")], n)
    assert gjerdet == {sig: None}, (
        "en ukvalifisert ALTER finner ikke `arkiv.varsel_klaim_epost`."
        f" Spor: {spor}")

    # …og EN BETINGET TILBAKEFØRING gir ingenting tilbake. Holder ikke
    # vakten, står funksjonen der den ble flyttet — og et gjerde levert
    # tilbake til et navn som ikke finnes er nøyaktig utgangen flyttegrenen
    # ble lagt inn for å hindre.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO tmp_kle;"),
         ("c.sql", "DO $$\nBEGIN\n    IF EXISTS (SELECT 1 FROM pg_proc"
                   " WHERE proname = 'tmp_kle') THEN\n"
                   "        ALTER FUNCTION tmp_kle(int, int)"
                   " RENAME TO varsel_klaim_epost;\n"
                   "    END IF;\nEND $$;")], n)
    assert gjerdet == {sig: None}, (
        "en betinget tilbakeføring er ikke bevis for at navnet er tilbake."
        f" Spor: {spor}")

    # …og ALT ANNET SOM RØRER DEN FLYTTEDE FUNKSJONEN bryter runden: en GRANT
    # til PUBLIC på det arkiverte navnet gjør tilstanden som ble lagt til
    # side ugyldig, og modellen kan ikke levere den tilbake. Utfallet er
    # None — en falsk alarm noen må se på, og ikke et gjerde modellen tror
    # står rundt en funksjon PUBLIC nettopp fikk EXECUTE på.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO tmp_kle;"
                   " GRANT EXECUTE ON FUNCTION tmp_kle(int, int) TO PUBLIC;"),
         ("c.sql", "ALTER FUNCTION tmp_kle(int, int)"
                   " RENAME TO varsel_klaim_epost;")], n)
    assert gjerdet == {sig: None}, (
        "en GRANT til PUBLIC på det flyttede navnet bryter runden — det som"
        f" kommer tilbake er ikke det som ble lagt til side. Spor: {spor}")

    # …og det samme for den SKJEMABREDE granten, som ikke nevner noe navn i
    # det hele tatt og derfor måles før silen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "ALTER FUNCTION varsel_klaim_epost(int, int)"
                   " RENAME TO tmp_kle;"
                   " GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public"
                   " TO PUBLIC;"),
         ("c.sql", "ALTER FUNCTION tmp_kle(int, int)"
                   " RENAME TO varsel_klaim_epost;")], n)
    assert gjerdet == {sig: False}, (
        "en skjemabred grant treffer også det arkiverte navnet, og runden"
        f" leverer ingen gammel tilstand tilbake. Spor: {spor}")

    # EN REVOKE SOM IKKE TAR PRIVILEGIET. `GRANT OPTION FOR` er en lovlig
    # REVOKE på nøyaktig den beskyttede signaturen, kjørt av eieren — og den
    # fjerner likevel ikke EXECUTE. Leses den som et gjerde, er porten grønn
    # på en funksjon PUBLIC fortsatt kan kalle.
    opsjon = ("SET LOCAL ROLE disponit_domene_eier;"
              " REVOKE GRANT OPTION FOR EXECUTE ON FUNCTION"
              " varsel_klaim_epost(int, int) FROM PUBLIC; RESET ROLE;")
    gjerdet, spor = _spill_av([("a.sql", lag + opsjon)], n)
    assert gjerdet == {sig: False}, (
        "`REVOKE GRANT OPTION FOR` tar ikke EXECUTE, og er ikke et gjerde."
        f" Spor: {spor}")

    # …og motprøven, som er det som skiller regelen fra «alt med ordet grant
    # i seg teller ikke»: den river heller ikke ned et gjerde som ALT står.
    # Setningen flytter ingenting, i noen av retningene.
    assert _spill_av([("a.sql", lag + gjerde), ("b.sql", opsjon)], n)[0] == {
        sig: True}, "en grant option-revoke rører ikke et gjerde som står"

    assert _type("p_ts timestamp with time zone") \
        == "timestamp with time zone", "flerordstypen skal stå hel"
    assert _type("timestamptz") == "timestamp with time zone"
    assert _type("VARIADIC p_liste text[]") == "text[]"

    # …og motprøven: en type som IKKE er et synonym er en annen overlast.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION varsel_klaim_epost(bigint, bigint);")],
        n)[0] == {sig: True}, "`bigint` er ikke `int`"

    # Samme skille for skjemaet: et annet skjema er et annet objekt, og en
    # DROP der rører ikke den beskyttede funksjonen.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION annet.varsel_klaim_epost(int, int);")],
        n)[0] == {sig: True}, "en DROP i et annet skjema er et annet objekt"

    # …men `public.` UTSKREVET er det samme objektet som det uskrevne.
    assert _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DROP FUNCTION public.varsel_klaim_epost(int, int);")],
        n)[0] == {sig: None}, "`public.` utskrevet er samme objekt"

    # VAKTEN GJELDER OGSÅ EIERSKAPET. Et `ALTER … OWNER TO` under en usann
    # vakt flytter ingenting, og halen etterpå — den velkjente
    # `SET LOCAL ROLE disponit_domene_eier; REVOKE …` — kjøres da av en rolle
    # som ikke eier funksjonen. PostgreSQL advarer bare, og PUBLIC beholder
    # EXECUTE bak en setning som LESER som 027 og 031.
    betinget_eierskifte = (
        "CREATE OR REPLACE FUNCTION varsel_klaim_epost(int, int) ...;"
        " DO $$\nBEGIN\n"
        "    IF EXISTS (SELECT 1 FROM pg_roles"
        " WHERE rolname = 'disponit_domene_eier') THEN\n"
        "        ALTER FUNCTION varsel_klaim_epost(int, int)"
        " OWNER TO disponit_domene_eier;\n"
        "    END IF;\nEND $$;")
    gjerdet, spor = _spill_av(
        [("a.sql", betinget_eierskifte + gjerde)], n)
    assert gjerdet == {sig: False}, (
        "et eierskifte som kanskje ikke skjedde gir ingen kjent eier."
        f" Spor: {spor}")

    # …og motprøven, som er den som skiller regelen fra «eierskifter teller
    # ikke»: det UBETINGEDE eierskiftet i `lag` krediteres fortsatt, og det
    # er nettopp det som gjør `gjerde` til eierens REVOKE.
    assert _spill_av([("a.sql", lag + gjerde)], n)[0] == {sig: True}, \
        "et ubetinget eierskifte skal fortsatt krediteres"

    # Samme sak for en GJENSKAPING under en vakt: skjedde den ikke, står den
    # gamle funksjonen igjen hos sin gamle eier, og migrator er ikke den.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "DO $$\nBEGIN\n"
                   "    IF EXISTS (SELECT 1 FROM pg_roles"
                   " WHERE rolname = 'disponit_varselsender') THEN\n"
                   "        CREATE OR REPLACE FUNCTION"
                   " varsel_klaim_epost(int, int) ...;\n"
                   "    END IF;\nEND $$;"
                   " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                   " FROM PUBLIC;")], n)
    assert gjerdet == {sig: False}, (
        "en betinget gjenskaping gjør ikke migrator til eier."
        f" Spor: {spor}")

    # ROLLESKIFTET HAR FLERE FORMER. `SET ROLE`, `SET SESSION ROLE` og
    # `SET ROLE TO` gjør det samme som `SET LOCAL ROLE` for spørsmålet
    # modellen stiller: hvem kjører den neste setningen.
    for form in ("SET ROLE disponit_domene_eier",
                 "SET SESSION ROLE disponit_domene_eier",
                 "SET ROLE TO disponit_domene_eier"):
        gjerdet, spor = _spill_av(
            [("a.sql", lag + f"{form};"
                             " REVOKE ALL ON FUNCTION"
                             " varsel_klaim_epost(int, int) FROM PUBLIC;"
                             " RESET ROLE;")], n)
        assert gjerdet == {sig: True}, (
            f"`{form}` er et rolleskifte. Spor: {spor}")

    # …og den veien funnet faktisk peker: et rolleskifte TILBAKE som ikke
    # ses, lar en senere REVOKE bli bokført på den gamle rollen. Her kjører
    # den som migrator, som ikke eier funksjonen — PostgreSQL advarer bare.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier;"
                         " SET ROLE disponit_migrator;"
                         " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                         " FROM PUBLIC; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en REVOKE etter `SET ROLE disponit_migrator` er ikke eierens."
        f" Spor: {spor}")

    # …og `SET ROLE NONE`, som er PostgreSQLs egen skrivemåte for det samme
    # som `RESET ROLE`: TILBAKE TIL INNLOGGINGSROLLEN, ikke over til en rolle
    # som heter «none». Forskjellen måles der den er observerbar — på en
    # funksjon migrator selv eier, der migrators egen REVOKE lukker gjerdet.
    for tilbake in ("SET ROLE NONE", "RESET ROLE"):
        gjerdet, spor = _spill_av(
            [("a.sql", "CREATE OR REPLACE FUNCTION"
                       " varsel_klaim_epost(int, int) ...;"
                       " SET ROLE disponit_domene_eier;"
                       f" {tilbake};"
                       " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                       " FROM PUBLIC;")], n)
        assert gjerdet == {sig: True}, (
            f"`{tilbake}` fører tilbake til migrator, som eier denne."
            f" Spor: {spor}")

    # …og skillet mellom de to formene, som er hele grunnen til at `LOCAL`
    # står der: hver fil er sin egen TRANSAKSJON på den SAMME sesjonen. Et
    # `SET ROLE` blir stående inn i neste fil; et `SET LOCAL ROLE` gjør det
    # ikke.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET ROLE disponit_domene_eier;"),
         ("b.sql", "REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                   " FROM PUBLIC;")], n)
    assert gjerdet == {sig: True}, (
        "et `SET ROLE` uten `LOCAL` varer ut sesjonen." f" Spor: {spor}")
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "SET LOCAL ROLE disponit_domene_eier;"),
         ("b.sql", "REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                   " FROM PUBLIC;")], n)
    assert gjerdet == {sig: False}, (
        "et `SET LOCAL ROLE` faller bort når transaksjonen gjør det."
        f" Spor: {spor}")

    # DOLLARSITERING HAR EN TAGG. `$$` er bare det navnløse tilfellet, og en
    # `DO $acl$ … $acl$` ble hverken strøket som kropp eller pakket ut som
    # blokk: innmaten ble splittet som toppnivå, uten gren å telle, og den
    # betingede REVOKE-en leste som ubetinget.
    for tagg in ("$$", "$acl$"):
        med_tagg = med_forspill.replace("$$", tagg)
        gjerdet, spor = _spill_av([("a.sql", lag + med_tagg)], n)
        assert gjerdet == {sig: False}, (
            f"en vakt i en `DO {tagg}`-blokk er fortsatt en vakt."
            f" Spor: {spor}")

    # …og samme tagg om en FUNKSJONSKROPP, som skal STRYKES og ikke måles. En
    # kropp inneholder både semikolon og de ordene porten leter etter; ble den
    # ikke kjent igjen, ble innmaten splittet og lest som setninger — og her
    # som en REVOKE utført av eieren, altså et gjerde som ikke finnes.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                   " CREATE OR REPLACE FUNCTION varsel_klaim_epost(int, int)"
                   " RETURNS void LANGUAGE sql AS $kropp$ SELECT 1;"
                   " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                   " FROM PUBLIC; $kropp$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en tagget kropp er en kropp, ikke setninger." f" Spor: {spor}")

    # …og motprøven på selve TILBAKEREFERANSEN, som er hele grunnen til at
    # tagger finnes: en dollarsitert tekst kan inneholde en annen tagg uten
    # at den avslutter noe. Bare `$f$` lukker `$f$`. Avsluttet modellen på
    # hvilken som helst tagg, sluttet kroppen ved den fremmede taggen, og
    # halen — her en REVOKE som ville blitt lest som utført av eieren — ble
    # stående igjen som setninger.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + gjerde),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier;"
                   " CREATE OR REPLACE FUNCTION varsel_klaim_epost(int, int)"
                   " RETURNS void LANGUAGE plpgsql AS $f$ BEGIN"
                   " RAISE NOTICE 'bruk $q$ som tagg';"
                   " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                   " FROM PUBLIC; END $f$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "en fremmed tagg avslutter ikke kroppen." f" Spor: {spor}")

    # …og det samme for DO-blokken, der taggen i tillegg avgjør hvor GRENEN
    # slutter: sluttet blokken ved den indre taggen, falt resten ut på
    # toppnivå, og en REVOKE som står under en vakt ble lest som ubetinget.
    gjerdet, spor = _spill_av(
        [("a.sql", lag),
         ("b.sql", "SET LOCAL ROLE disponit_domene_eier; DO $ytre$ BEGIN"
                   " IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname ="
                   " 'disponit_varselsender') THEN EXECUTE $indre$ SELECT 1"
                   " $indre$;"
                   " REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                   " FROM PUBLIC; END IF; END $ytre$; RESET ROLE;")], n)
    assert gjerdet == {sig: False}, (
        "vakten gjelder helt til `END IF`, uansett hvilke tagger som står"
        f" imellom. Spor: {spor}")

    # EN KOMMENTAR ER IKKE EN SETNING. Et `/* … */` som DOKUMENTERER den
    # påkrevde eierrekkefølgen er nøyaktig den slags merknad disse filene er
    # fulle av — og ble lest som en utført REVOKE fra eieren.
    kommentert = ("/* Slik SKAL gjerdet settes:\n"
                  "   SET LOCAL ROLE disponit_domene_eier;\n"
                  "   REVOKE ALL ON FUNCTION varsel_klaim_epost(int, int)"
                  " FROM PUBLIC;\n"
                  "   RESET ROLE;\n"
                  " */\n")
    gjerdet, spor = _spill_av([("a.sql", lag + kommentert)], n)
    assert gjerdet == {sig: False}, (
        "en utkommentert REVOKE er ikke et gjerde." f" Spor: {spor}")

    # …også NØSTET, som PostgreSQL godtar og C ikke gjør. Et ikke-grådig
    # regex ville avsluttet på den første `*/` og sluppet resten inn igjen.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "/* ytre /* indre */ SET LOCAL ROLE"
                         " disponit_domene_eier; REVOKE ALL ON FUNCTION"
                         " varsel_klaim_epost(int, int) FROM PUBLIC; */")], n)
    assert gjerdet == {sig: False}, (
        "en nøstet blokkkommentar er fortsatt kommentar." f" Spor: {spor}")

    # …og den samme formen med `--`, som var den ene modellen alt kjente.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "-- REVOKE ALL ON FUNCTION"
                         " varsel_klaim_epost(int, int) FROM PUBLIC;\n")], n)
    assert gjerdet == {sig: False}, f"utkommentert med `--`. Spor: {spor}"

    # …og motprøvene, som er det som skiller en stryking fra en sluking:
    # setningene RUNDT kommentaren skal fortsatt måles, og en apostrof inne i
    # kommentaren skal ikke ta med seg resten av filen som en streng.
    assert _spill_av(
        [("a.sql", lag + "/* eierens gjerde, jf. 027 */ " + gjerde)],
        n)[0] == {sig: True}, "en kommentar foran skal ikke skjule gjerdet"
    assert _spill_av(
        [("a.sql", lag + "/* eier'ens gjerde */ " + gjerde)], n)[0] == {
        sig: True}, "en apostrof i en kommentar er ikke en strengkonstant"

    # …og den motsatte veien, som er den strengregelen faktisk finnes for:
    # inne i en STRENGKONSTANT er `/*` og `--` bare tegn. Leses de som
    # kommentarstart, sluker en notistekst som SITERER SQL resten av filen —
    # og gjerdet under forsvinner sammen med den.
    gjerdet, spor = _spill_av(
        [("a.sql", lag + "DO $$ BEGIN RAISE NOTICE 'gjerdet settes i /* en"
                         " blokk'; END $$;" + gjerde)], n)
    assert gjerdet == {sig: True}, (
        "en kommentarstart inne i en strengkonstant er ikke en kommentar."
        f" Spor: {spor}")

    # …og motprøven til den skjemabrede: samme form, annen mottaker.
    assert _spill_av([("a.sql", lag + gjerde),
                      ("b.sql", "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA"
                       " public TO disponit_varselsender;")], n)[0] == {
        sig: True}, "skjemabred grant til en NAVNGITT rolle er ikke PUBLIC"


@pg
def test_skjemaeieren_kan_droppe_en_funksjon_den_ikke_eier():
    """Forutsetningen 027, 028 og 031 alle hviler på — MÅLT, ikke antatt.

    Alle tre dropper `varsel_klaim_epost` som `disponit_migrator`, mens
    funksjonen siden 027 eies av `disponit_domene_eier` og migrator er
    medlem `WITH INHERIT FALSE` — altså ikke eier i PostgreSQLs forstand.
    Det som bærer, er at PostgreSQL for DROP godtar eieren av SKJEMAET som
    alternativ til eieren av objektet, og at både CI (`.github/workflows/
    ci.yml`) og staging (`deploy/staging/oppsett-postgresql.sh`) gjør
    `ALTER SCHEMA public OWNER TO disponit_migrator` før første migrasjon.

    Den forutsetningen har til nå bare stått som en KOMMENTAR i 031 (Codex
    P1 på #71, to runder). En påstand om hva basen gjør, hører hjemme i en
    måling: holder den ikke, feiler denne testen i stedet for at en
    migrasjon stopper halvveis i produksjon. Og motprøven under sier hva
    som faktisk bærer — flyttes skjemaeierskapet, faller 027 og 028 først,
    ikke 031, og da er DENNE testen stedet det står forklart.

    Begge målingene gjøres i hver sin transaksjon som RULLES TILBAKE. DDL er
    transaksjonelt i PostgreSQL, så basen er den samme etterpå — og det
    asserteres, ikke antas.
    """
    import psycopg
    sig = "varsel_klaim_epost(int,int)"
    c = _conn()
    try:
        # Forutsetningene, som er halve poenget: er noen av dem falske, er
        # ikke denne testen et bevis for noe som helst.
        eier, skjemaeier, medlem, arver = c.execute(
            "SELECT pg_get_userbyid(p.proowner),"
            "       pg_get_userbyid(n.nspowner),"
            "       pg_has_role(%s, %s, 'MEMBER'),"
            "       pg_has_role(%s, %s, 'USAGE')"
            "  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE p.oid = %s::regprocedure",
            (MIGRATORROLLE, EIERROLLE, MIGRATORROLLE, EIERROLLE,
             sig)).fetchone()
        assert eier == EIERROLLE, f"{sig} eies av {eier}, ikke {EIERROLLE}"
        assert skjemaeier == MIGRATORROLLE, (
            f"skjemaet `public` eies av {skjemaeier} — da er det ikke"
            f" skjemaeierskapet 031s DROP hviler på")
        assert medlem, "migrator er ikke medlem av eierrollen"
        assert not arver, (
            "migrator ARVER eierrollen — da er dette ikke lenger et"
            " spørsmål om skjemaeierskap, og `WITH INHERIT FALSE` er borte")

        # Selve påstanden: dette er setningen 028 kjørte og 031 kjører.
        c.execute("DROP FUNCTION varsel_klaim_epost(int, int)")
        assert c.execute("SELECT to_regprocedure(%s)",
                         (sig,)).fetchone()[0] is None, "DROP-en gjorde intet"
        c.rollback()

        # MOTPRØVEN: det er SKJEMAEIERSKAPET som bærer, ikke medlemskapet og
        # ikke noe annet. Flyttes skjemaet til domeneeieren, avviser
        # PostgreSQL nøyaktig den samme setningen.
        c.execute(f"ALTER SCHEMA public OWNER TO {EIERROLLE}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("DROP FUNCTION varsel_klaim_epost(int, int)")
        c.rollback()
        assert c.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace"
            " WHERE nspname='public'").fetchone()[0] == MIGRATORROLLE, \
            "skjemaeierskapet ble ikke rullet tilbake"
        assert c.execute("SELECT to_regprocedure(%s)",
                         (sig,)).fetchone()[0] is not None, \
            "funksjonen ble ikke rullet tilbake"
    finally:
        c.rollback()
        c.close()


def _execute_mottakere(conn, signatur):
    """Hvem har EXECUTE på funksjonen — lest av ACL-en, ikke av et kall.

    `aclexplode` på en NULL-ACL gir ingen rader; en funksjon uten eksplisitt
    ACL har standardverdien, altså EXECUTE for PUBLIC. `coalesce` med
    `acldefault` gjør den underforståtte tilstanden synlig, slik at en
    REVOKE som mislyktes stille ikke leses som «ingen har tilgang».
    PUBLIC kommer ut som `-`.
    """
    rader = conn.execute(
        "SELECT a.grantee::regrole::text"
        "  FROM pg_proc p,"
        "       aclexplode(coalesce(p.proacl,"
        "                  acldefault('f', p.proowner))) a"
        " WHERE p.oid = %s::regprocedure AND a.privilege_type='EXECUTE'",
        (signatur,)).fetchall()
    conn.rollback()
    return {r[0] for r in rader}


@pg
def test_bare_senderrollen_har_execute_paa_kryss_tenant_funksjonene():
    """Gjerdet måles på ACL-en, ikke på at et kall lykkes.

    En `REVOKE … FROM PUBLIC` kan MISLYKKES STILLE: kjøres den av en rolle som
    ikke eier funksjonen, advarer PostgreSQL og går videre — men
    materialiserer samtidig standard-ACL-en, som for en funksjon er EXECUTE
    for PUBLIC. Migrator eier ikke disse tre etter `ALTER … OWNER TO`, og
    arver ikke eierrollen (`WITH INHERIT FALSE`). Derfor står REVOKE og GRANT
    i 027 inne i `SET LOCAL ROLE disponit_domene_eier`, og derfor måles
    resultatet her: et privilegium PUBLIC allerede har, feiler aldri i en
    funksjonell test.

    Rollen er et KLYNGEobjekt og finnes ikke i alle baser porten måles i (CI
    speiler ikke `oppsett-postgresql.sh` for denne ennå, og
    `.github/workflows/` kan ikke endres herfra). Å hoppe over testen da ville
    latt grensen stå ubevist i nettopp den basen CI kjører — derfor er den
    delen som gjelder uansett base skrevet uten rollen: INGEN utenom eieren og
    senderrollen skal ha EXECUTE. Finnes senderrollen i tillegg (staging),
    måles den positivt oppå.
    """
    # `disponit_migrator` er med fordi den eier skjemaet og er MEDLEM av
    # eierrollen: den kan `SET ROLE disponit_domene_eier` og kalle funksjonene
    # uansett. Grantet fjerner et `SET ROLE` fra testriggen og gir ingen ny
    # evne. Rollen som IKKE skal stå her er `disponit` — den som betjener
    # HTTP-forespørsler — og det er den asserten under måler eksplisitt.
    tillatt = {"disponit_domene_eier", "disponit_migrator", SENDERROLLE}
    c = _conn()
    try:
        for sig in SENDERFUNKSJONER:
            mottakere = _execute_mottakere(c, sig)
            assert "-" not in mottakere, f"PUBLIC har EXECUTE på {sig}"
            assert "disponit" not in mottakere, (
                f"runtime-rollen har EXECUTE på {sig} — hele web-API-prosessen"
                " kan da lese og endre varselkø på tvers av alle tenanter")
            assert mottakere <= tillatt, \
                f"uventede mottakere av EXECUTE på {sig}: {mottakere - tillatt}"

        finnes = c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",
                           (SENDERROLLE,)).fetchone()
        c.rollback()
        if not finnes:
            return
        for sig in SENDERFUNKSJONER:
            assert c.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')",
                (SENDERROLLE, sig)).fetchone()[0] is True, \
                f"senderrollen mangler EXECUTE på {sig} — køen ville stått urørt"
        assert c.execute("SELECT has_schema_privilege(%s,'public','USAGE')",
                         (SENDERROLLE,)).fetchone()[0] is True
        c.rollback()
    finally:
        c.close()


@pg
def test_senderrollen_har_ingen_tabellrettigheter():
    """Rollen skal kunne tre funksjoner og INGENTING annet.

    En egen rolle som samtidig hadde SELECT på `varsel` ville vært en
    omskrivning av problemet, ikke en løsning: da lå kryss-tenant-lesningen
    fortsatt åpen — bare uten SECURITY DEFINER-funksjonens avgrensning til
    verifiserte adresser og køede rader. (RLS ville filtrert, men rollen er
    ikke tenant-bundet, og `varselvalg`/`brukeridentitet` er det som
    interesserer en angriper.)
    """
    c = _conn()
    try:
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",
                         (SENDERROLLE,)).fetchone():
            c.rollback()
            return
        rader = c.execute(
            "SELECT table_name, privilege_type"
            "  FROM information_schema.table_privileges"
            " WHERE grantee=%s", (SENDERROLLE,)).fetchall()
        c.rollback()
        assert rader == [], f"senderrollen har tabellrettigheter: {rader}"
    finally:
        c.close()


@pytest.mark.skipif(not DSN, reason="DISPONIT_TEST_DSN ikke satt")
def test_runtime_rollen_naar_ikke_senderens_funksjoner():
    """Og den andre veien, gjennom en ekte forbindelse: API-rollen nektes.

    ACL-testen over leser katalogen; denne kobler som `disponit` — den rollen
    web-API-et faktisk betjener forespørsler med — og krever
    `InsufficientPrivilege` på alle tre. Det er den formen et forsøk fra en
    kompromittert forespørselsvei ville hatt.

    Hver av dem i sin EGEN transaksjon: den første feilen setter forbindelsen
    i `InFailedSqlTransaction`, og da ville de to neste «feilet» uansett
    rettighet — altså vært grønne av feil grunn.

    Kontroll: sett `GRANT EXECUTE … TO disponit` tilbake i 027, og denne blir
    rød.
    """
    import psycopg

    from db.pg import koble
    c = koble(DSN)
    try:
        for sql, argumenter in (
                ("SELECT * FROM varsel_klaim_epost(1, 3)", ()),
                ("SELECT varsel_rekoe(interval '15 minutes', 3,"
                 " interval '30 minutes')", ()),
                ("SELECT varsel_sett_epoststatus(-1, gen_random_uuid(),"
                 " 'sendt', NULL)", ())):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql, argumenter).fetchall()
            c.rollback()
    finally:
        c.close()


# ---------------------------------------------------------------------------
# Codex P1 (PR-068): credential-veien er en del av inngangspunktet.
#
# `LoadCredential=` setter `$CREDENTIALS_DIRECTORY` — den setter ingen
# miljøvariabel. Hoppes hydreringen over, ser `main()` aldri DSN-en den
# faktisk HAR fått, og senderen avbryter ved hver eneste timerkjøring. Alle
# testene over gir `kjor()` en ferdig forbindelse og kan derfor ikke se det:
# feilen lå i veien fra unit til prosess, ikke i sendingen. Reviewet ba om
# nettopp den veien målt.
# ---------------------------------------------------------------------------

def test_inngangspunktet_leser_dsn_fra_credential_katalogen(tmp_path,
                                                            monkeypatch):
    """Den faktiske veien: unit → $CREDENTIALS_DIRECTORY → os.environ → DSN.

    Kontroll: fjern `last_credentials()` fra `main()`, og denne dør på
    «DISPONIT_DATABASE_URL mangler» — nøyaktig linjen journalen ville vist.
    """
    import db.pg
    from drift import kjor_varselsender

    (tmp_path / "DISPONIT_DATABASE_URL").write_text("postgresql:///falsk\n",
                                                    encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    monkeypatch.delenv("DISPONIT_DATABASE_URL", raising=False)

    sett = {}

    class _Falsk:
        def close(self):
            sett["lukket"] = True

    def _koble(dsn):
        sett["dsn"] = dsn
        return _Falsk()

    monkeypatch.setattr(db.pg, "koble", _koble)
    monkeypatch.setattr(kjor_varselsender.varselsender, "kjor",
                        lambda conn: {"sendt": 0, "feilet": 0,
                                      "gjenkoet": 0})

    assert kjor_varselsender.main() == 0, \
        "senderen avbrøt selv om credentialen lå i katalogen unitten laster"
    assert sett["dsn"] == "postgresql:///falsk", sett
    assert sett.get("lukket"), "forbindelsen ble ikke lukket"

    # ET FEILET FORPASS GIR KODE ≠ 0 (ADR-003 D2) — og bare det. Positiv
    # kontroll over: forpass_feil fraværende gir 0; her: 0 gir 0, 1 gir 2.
    for feil, kode in ((0, 0), (1, 2)):
        monkeypatch.setattr(kjor_varselsender.varselsender, "kjor",
                            lambda conn, f=feil: {"sendt": 1, "feilet": 0,
                                                  "gjenkoet": 0,
                                                  "forpass_feil": f})
        assert kjor_varselsender.main() == kode, (feil, kode)


def test_hver_unit_med_loadcredential_hydrerer_dem():
    """Porten, ikke bare fiksen: hvert inngangspunkt en unit starter med
    `LoadCredential=` MÅ kalle `last_credentials()`.

    Tre jobber husket det hver for seg, den fjerde glemte det — og glemselen
    er usynlig overalt utenom under systemd. Da er koblingen unit → hydrering
    det som skal måles, ikke den enkelte jobbens hukommelse.
    """
    import ast
    import re
    from pathlib import Path
    rot = Path(__file__).resolve().parents[3]
    maalt = 0
    for unit in sorted((rot / "deploy/staging").glob("*.service")):
        tekst = unit.read_text(encoding="utf-8")
        if "LoadCredential=" not in tekst:
            continue
        m = re.search(r"^ExecStart=\S+/python -m ([\w.]+)", tekst, re.M)
        if not m:
            continue          # ikke et `python -m`-inngangspunkt (api, cli)
        # Modulen slås opp slik unitten selv slår den opp — WorkingDirectory
        # og PYTHONPATH — så porten følger unitten hvis noen flytter en modul.
        soek = re.findall(r"^(?:WorkingDirectory=|Environment=PYTHONPATH=)"
                          r"(\S+)", tekst, re.M)
        assert soek, f"{unit.name}: verken WorkingDirectory eller PYTHONPATH"
        treff = [p for p in
                 (rot / s.replace("/opt/disponit/aktiv/", "")
                  / (m.group(1).replace(".", "/") + ".py") for s in soek)
                 if p.exists()]
        assert treff, f"{unit.name}: fant ikke {m.group(1)} i {soek}"
        # AST, ikke grep: en docstring som NEVNER hydreringen er ikke en
        # hydrering. Første utgave av porten var grønn på nettopp det.
        kalles = any(
            isinstance(n, ast.Call)
            and getattr(n.func, "id", None) == "last_credentials"
            for n in ast.walk(ast.parse(treff[0].read_text(encoding="utf-8"))))
        assert kalles, (
            f"{unit.name} laster credentials, men {m.group(1)} hydrerer dem "
            "aldri — den avbryter på en miljøvariabel den HAR fått")
        maalt += 1
    assert maalt >= 3, f"porten målte bare {maalt} units — regexen råtnet"


@pg
def test_klaimet_tar_aldri_flere_enn_grensen_i_ett_kall():
    """046 (issue #100, samme klasse som 041 §18): kandidatvalget er en
    MATERIALIZED CTE — nøyaktig ÉN evaluering. Radtallet per kall MÅLES:
    med åtte køede rader og grense tre skal kallet klaime nøyaktig tre,
    og de fem andre skal stå urørt i `koet`.

    Kaskadevilkåret som gjorde claim_neste_sak-varianten til «én claim
    tømte hele køen» er til stede også her: klaimet endrer
    `epost_status`, så en rescan av subspørringen ser klaimede rader
    falle ut av filteret og fortsette forbi LIMIT-intensjonen. En
    planformflip kan ikke fremprovoseres herfra — derfor er garantien
    flyttet inn i SQL-en (MATERIALIZED), og denne testen er
    regresjonsvernet på INTENSJONEN: grensen ER radtallet.

    Merk hva den derfor IKKE er (Codex P2 på #107): radtallet alene
    skiller ikke fiksen fra feilen — 031-formen returnerer også tre
    under denne testens normale plan. Garantien selv måles i
    `test_kandidatgrensen_er_materialisert_i_den_utrullede_funksjonen`
    under.

    I tillegg: hvert klaim har sin EGEN identitet (tokenet er ferskt per
    rad), og et kall til tar de neste i FIFO-orden uten å røre de alt
    klaimede."""
    c = _conn()
    klaimet: list = []
    try:
        # Køen er global (definer, på tvers av tenanter) og kan bære rester
        # fra andre tester: tøm den gjennom KLAIMVEIEN selv, så målingen
        # under starter fra kjent tilstand uten å røre tabellen direkte.
        # `_toem_koen` avslutter det den tar — et klaim er ikke en rydding.
        _toem_koen(c)
        _kontekst(c)
        bid = _bruker(c, "grense", "grense@example.com")
        for i in range(8):
            _ko(c, bid, f"grense-{i}")
        c.commit()
        _kontekst(c)
        rader = c.execute("SELECT id, klaim FROM varsel_klaim_epost(3)"
                          ).fetchall()
        c.commit()
        klaimet += rader
        _kontekst(c)
        assert len(rader) == 3, \
            f"grense 3 klaimet {len(rader)} rader (041 §18-klassen)"
        assert len({k for _, k in rader}) == 3, "klaimtokener delt mellom rader"
        status = dict(c.execute(
            "SELECT epost_status, count(*) FROM varsel WHERE tenant=%s"
            " AND ressurs_id LIKE 'grense-%%' GROUP BY epost_status",
            (TEN,)).fetchall())
        c.rollback()
        assert status == {"under_sending": 3, "koet": 5}, status
        # Neste kall: de tre neste, aldri de alt klaimede.
        _kontekst(c)
        rader2 = c.execute("SELECT id, klaim FROM varsel_klaim_epost(3)"
                           ).fetchall()
        c.commit()
        klaimet += rader2
        assert len(rader2) == 3
        assert not ({r[0] for r in rader2} & {r[0] for r in rader}), \
            "et kall til klaimet en alt klaimet rad"
    finally:
        # Testen la åtte rader i en GLOBAL kø, synlige for enhver annen test
        # på tvers av tenanter. CI kjører suiten to ganger mot SAMME base
        # (`ci.yml`), så restene ville dukket opp inne i andre runde og brutt
        # eksakte sendt-tellinger der. Ryddingen ligger i `finally`, slik at
        # en feilet assertion ikke etterlater søppelet heller.
        #
        # TO KILDER, SAMME KRAV (Codex P2 på #107): de seks radene testen
        # SELV klaimet står `under_sending` — de er ikke i køen, men de er
        # rekø-bare, og leasen gjør dem til kø igjen om 30 minutter. De må
        # avsluttes med sine EGNE tokener (`klaimet`); et klaim til får dem
        # ikke, for klaimet tar bare `koet`. De to siste står fortsatt i
        # `koet` og må tas gjennom klaimveien først. Begge veier ender
        # terminalt, ellers er ryddingen bare utsatt.
        try:
            c.rollback()
            _avslutt(c, klaimet)
            _toem_koen(c)
            # Målingen, ikke bare intensjonen: ingen av testens rader står
            # igjen i en tilstand `varsel_rekoe` kan løfte tilbake til køen.
            # MUTASJONEN SOM DREPER DENNE: la ryddingen bare klaime (drop
            # `_avslutt`) — da står seks til åtte rader `under_sending`.
            _kontekst(c)
            rest = dict(c.execute(
                "SELECT epost_status, count(*) FROM varsel WHERE tenant=%s"
                " AND ressurs_id LIKE 'grense-%%'"
                " AND epost_status IN ('koet','under_sending')"
                " GROUP BY epost_status", (TEN,)).fetchall())
            c.rollback()
            assert rest == {}, (
                f"ryddingen etterlot rekø-bare rader: {rest} — de kommer "
                "tilbake i den globale køen når leasen løper ut")
        finally:
            c.close()


@pg
def test_kandidatgrensen_er_materialisert_i_den_utrullede_funksjonen():
    """046: garantien, ikke bare intensjonen (Codex P2 på #107).

    Rescan-feilen er LATENT. Den krever en planform ingen kan
    fremprovosere fra en test, og 031-kroppen — `v.id IN (SELECT …
    LIMIT … FOR UPDATE SKIP LOCKED)` — returnerer derfor nøyaktig tre
    rader under testen over også. Et radtall er altså ikke et
    regresjonsvern: fjern `MATERIALIZED`, og målingen blir stående grønn.

    Det som faktisk endret seg er hvor grensen BOR. En LIMIT i en
    subspørring begrenser per EVALUERING; flyttet inn i en CTE merket
    MATERIALIZED er antall evalueringer nøyaktig én, uansett hvilken
    planform policyflatene senere fremtvinger. Da er det den formen som
    må måles: LIMIT-en og radlåsen INNE i det materialiserte
    kandidatvalget, og UPDATE-en som joiner kandidatene inn — ikke en
    subspørring planleggeren står fritt til å reskanne.

    Måles på den UTRULLEDE kroppen (`pg_get_functiondef`), ikke på
    migrasjonsfilen: filen kan ligge der uavspilt, og det er formen
    basen kjører som holder køen.

    MUTASJONEN SOM DREPER DENNE: stryk `MATERIALIZED` i 046, eller rull
    kandidatvalget tilbake til 031-formen.
    """
    import re
    c = _conn()
    try:
        kropp = c.execute(
            "SELECT pg_get_functiondef('varsel_klaim_epost(int,int)'"
            "::regprocedure)").fetchone()[0]
        c.rollback()
    finally:
        c.close()

    sql = " ".join(kropp.split()).lower()
    start = re.search(r"with\s+kandidat\s+as\s+materialized\s*\(", sql)
    assert start, ("kandidatvalget er ikke en MATERIALIZED CTE i den "
                   f"utrullede funksjonen:\n{kropp}")

    # Balansert telling, ikke «neste `)`»: CTE-kroppen bærer selv
    # parenteser (`NOT EXISTS (…)`, `greatest(…)`, `least(…)`), og ingen
    # strengliteral i kroppen inneholder en parentes.
    aapen = start.end() - 1
    dybde = 0
    slutt = None
    for j in range(aapen, len(sql)):
        if sql[j] == "(":
            dybde += 1
        elif sql[j] == ")":
            dybde -= 1
            if dybde == 0:
                slutt = j
                break
    assert slutt is not None, f"ubalanserte parenteser i kroppen:\n{kropp}"
    cte, resten = sql[aapen + 1:slutt], sql[slutt + 1:]

    assert "limit" in cte, \
        "grensen ligger UTENFOR det materialiserte kandidatvalget"
    assert re.search(r"for\s+update\s+of\s+k\s+skip\s+locked", cte), \
        "radlåsen ligger UTENFOR det materialiserte kandidatvalget"
    assert re.search(r"v\.id\s*=\s*kd\.id", resten), \
        "UPDATE-en henter ikke kandidatene fra CTE-en"
    assert not re.search(r"\bin\s*\(\s*select\b", resten), \
        ("UPDATE-en velger fortsatt kandidater med en subspørring — "
         "031-formen er tilbake")
