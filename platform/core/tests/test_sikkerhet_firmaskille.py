"""Sikkerhetsporten: FIRMASKILLET står i basen, for HVER tabell.

Eier 3/12/2026: «tette alle hull … både offentlige sider og bak
innlogging». Modulportene måler radsikkerheten på sine egne tabeller.
Ingen målte HELE basen — en ny tabell med en `tenant`-kolonne og uten
FORCE ROW LEVEL SECURITY ville vært et hull ingen port så.

REGELEN: en tabell med en firmakolonne har tvungen radsikkerhet og minst
én policy. Unntakene står i `UTEN_RLS` med grunnen, og for DEM gjelder
den andre regelen: kjøreprosessen (API-ets databaserolle) har ingen
direkte tilgang utover det som står i `KJORER_RORER`. Alt annet går
gjennom lukkede funksjoner som selv krever firmakonteksten.

MUTASJON SOM DREPER DENNE: lag en tabell med `tenant TEXT` uten RLS, eller
gi kjørerollen SELECT på `firma_ki`.
"""
import pytest

from .test_api import DSN, MIGRATOR_DSN
from .test_plattform_http import pg

#: Tabeller med firmakolonne som bevisst IKKE har tvungen radsikkerhet.
UTEN_RLS = {
    # INNLOGGINGEN: leses FØR det finnes en firmakontekst — det er disse
    # som avgjør hvilket firma økten gjelder.
    "api_tokener": "token-oppslaget (authenticator) skjer før konteksten",
    "brukersesjon": "øktoppslaget skjer før konteksten",
    "bruker_tenant": "hvilke firmaer en bruker er medlem av — firmavelgeren",
    # KAPABILITETER: hemmeligheten ER credentialet; slås opp på hash.
    "arbeidskapabiliteter": "oppslag på hemmelighetens hash, eid av claimeren",
    "kvitteringskapabiliteter": "som over",
    "artefaktkapabilitet": "som over, eid av domene-eieren",
    "hostname_binding": "vertsnavn -> firma, slås opp før konteksten",
    "tenant_pseudonymnokkel": "nøkkelmateriale, bare claimeren",
    # PLATTFORMEIERENS tabeller på tvers av firmaer; bare eier-rollen har
    # tilgang, og dørene krever firmakonteksten selv (256/260).
    "firma_tjeneste": "tjenestestyringen (256): eierens, bak lukkede dører",
    "firma_ki": "KI-samtykket (260): som over",
    "firma_samtykke": "som over",
    "ki_bruk": "bruksloggen (260): som over",
    # Drift, ikke kundedata.
    "moduldrill": "RLS på, ikke tvunget: eid og skrevet av modul-eieren",
    "retensjonsfunn": "funnliste eid av lager-eieren, lest via dør",
}

#: Det kjøreprosessen har DIREKTE på tabellene over. Alt annet er et hull.
KJORER_RORER = {
    "brukersesjon": {"SELECT", "INSERT", "UPDATE"},
    "bruker_tenant": {"SELECT"},
}


def _sql(dsn, sql, param=()):
    from db.pg import koble
    c = koble(dsn)
    try:
        return c.execute(sql, param).fetchall()
    finally:
        c.rollback()
        c.close()


TABELLER = """
    SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity,
           (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid)
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
       AND EXISTS (SELECT 1 FROM pg_attribute a
                    WHERE a.attrelid = c.oid AND NOT a.attisdropped
                      AND a.attname IN ('tenant', 'tenant_id'))
     ORDER BY 1"""


@pg
def test_hver_tabell_med_firmakolonne_har_tvungen_radsikkerhet():
    rader = _sql(MIGRATOR_DSN, TABELLER)
    assert len(rader) > 300, "fant ikke tabellene — porten måler ingenting"
    uten = sorted(navn for navn, tvunget, _n in rader if not tvunget)
    uventet = [n for n in uten if n not in UTEN_RLS]
    assert uventet == [], (
        "tabeller med firmakolonne UTEN tvungen radsikkerhet: "
        f"{uventet} — slå på FORCE ROW LEVEL SECURITY, eller før dem opp i "
        "UTEN_RLS med grunnen")
    # Lista skal ikke råtne: et unntak som ikke lenger gjelder, tas ut.
    dode = sorted(set(UTEN_RLS) - set(uten))
    assert dode == [], f"står i UTEN_RLS, men har RLS eller finnes ikke: {dode}"
    # Tvunget uten en eneste policy er en tabell ingen kan lese — eller en
    # der noen har glemt policyen og gitt en rolle BYPASSRLS i stedet.
    tomme = sorted(navn for navn, tvunget, n in rader if tvunget and n == 0)
    assert tomme == [], f"tvungen RLS uten policy: {tomme}"


@pg
def test_kjoreprosessen_roerer_ikke_unntakene_direkte():
    rolle = _sql(DSN, "SELECT current_user")[0][0]
    fikk = {}
    for tabell in sorted(UTEN_RLS):
        for rett in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            if _sql(MIGRATOR_DSN, "SELECT has_table_privilege(%s, %s, %s)",
                    (rolle, f"public.{tabell}", rett))[0][0]:
                fikk.setdefault(tabell, set()).add(rett)
    assert fikk == KJORER_RORER, (rolle, fikk)
    # Og kjørerollen kan ikke gå utenom radsikkerheten på resten.
    assert _sql(MIGRATOR_DSN, "SELECT rolbypassrls OR rolsuper FROM pg_roles"
                " WHERE rolname = %s", (rolle,)) == [(False,)]
