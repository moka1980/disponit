"""Tjenestestyringen (256) — kunden ser bare det som er slått på.

Plattformeieren har en katalog over sidene en kunde KAN få. En tjeneste
er `klar` når eieren har svart på «hvorfor skal kunden betale for
dette?», og `standard` når alle firmaer får den. For ett firma kan
eieren krysse en klar tjeneste på eller av.

SPERREN STÅR I SERVEREN, ikke bare i menyen: en skjult menylinje stopper
ingen som har adressen. `krev` kalles fra `_autentiser` for hver
forespørsel fra en innlogget bruker.

Maskintokenene (modularbeiderne) går ikke gjennom sperren — de er ikke
kunder i dashbordet.
"""
from __future__ import annotations

#: API-prefiks (leddet etter `/v1/`) → tjenestene som bruker det. Er ÉN
#: av dem på for firmaet, slipper forespørselen gjennom.
#:
#: Flere tjenester på ett prefiks er sider som låner hverandres data:
#: Kundevakt lager frister, Kundeservice slår opp i kunderegisteret.
#:
#: PREFIKS SOM IKKE STÅR HER ER ÅPNE. Det er skallet og Oversikt
#: (sesjon, firma, varsel, oversikt, beslutninger, unntak, oppsett), og
#: policy-/plan-API-ene som flere sider deler. De sidene er skjult i
#: menyen når tjenesten er av, men API-et bak er ikke stengt.
PREFIKS: dict[str, frozenset[str]] = {
    "lovfrister": frozenset({"lovfrister", "kundevakt"}),
    "plikt": frozenset({"lovfrister", "avtalefrist"}),
    "parter": frozenset({"parter", "kundeservice", "fordring"}),
    "prisbok": frozenset({"prisbok", "tilbud"}),
    "toll": frozenset({"tollkode"}),
    "drift": frozenset({"driftstatus"}),
}
#: Tjenestene som eier nøyaktig sitt eget prefiks.
_EGNE = (
    "kundevakt", "epost", "kundeservice", "nokkeltall", "rekruttering",
    "dokumentmal", "modellstyring", "kontinuitet", "datakvalitet",
    "retensjon", "kunnskap", "tilgang", "lisens", "personvern",
    "compliance", "avstemming", "onboarding", "fordring", "leverandor",
    "faktura", "prosjekt", "tilbud", "lager", "kontovakt", "betaling",
    "adresse", "lonn", "kampanje", "motpart", "sanksjon", "anbud",
    "tilskudd", "merkevare", "ehf", "myndighet", "journal", "hms",
    "likviditet", "prognose", "optimalisator", "mote", "innhold",
    "telefoni", "esg", "hendelse", "skatt", "transport", "medarbeider",
    # 261: vaktene.
    "firmavakt", "tilskuddsvakt", "anbudsvakt", "innsynsvakt",
    # 270: tilbud med oppfølging — firmaets egen, enkle tilbudsside.
    # (`tilbud` over er M-26s register bak policy og modultoken.)
    "kundetilbud",
    # 275: risikovurdering og vernerunde.
    "risiko",
    # 278: utestående — ubetalte fakturaer med varsel og påminnelse.
    # (`fordring` over er M-23s register bak policy og purreplan.)
    "utestaende",
    # 279: personvernforespørsler — kundens enkle side oppå M-30.
    # (`personvern` over er M-30s fagregister.)
    "gdpr",
    # 280: beredskapslista — hvem firmaet ringer når noe går galt.
    # (`kontinuitet` over er M-35s register.)
    "beredskap",
    # 281: jobber — kundens enkle side oppå prosjektregisteret (M-25).
    # (`prosjekt` over er M-25s fagregister.)
    "jobber",
    # 282: kontosjekk — kundens enkle side oppå kontoregisteret (M-42).
    # (`kontovakt` over er M-42s fagregister.)
    "kontosjekk",
    # 283: ny ansatt — sjekklista når noen begynner.
    # (`medarbeider` over er M-40s fagregister.)
    "ansatte",
    # 286: møter og referat — hvem gjør hva innen når.
    # (`mote` er M-7s register.)
    "moter",
    # 287: maler — firmaets egne brev, med felt som fylles ut.
    # (`dokumentmal` er M-5s register.)
    "brevmaler",
    # 288: likviditet — inn og ut de neste ukene.
    # (`likviditet` er M-15s register.)
    "pengeflyt",
)
for _n in _EGNE:
    PREFIKS[_n] = frozenset({_n})
# 272: Avtaler er kundens enkle side oppå lisensregisteret (M-22). Den
# leser og skriver gjennom `/v1/lisens`, som derfor åpnes av begge.
PREFIKS["lisens"] = frozenset({"lisens", "avtaler"})
# 274: Avvik er kundens enkle side oppå HMS- og avviksmottaket (M-53).
# Den melder gjennom `/v1/avvik` og leser og behandler gjennom `/v1/hms`.
PREFIKS["avvik"] = frozenset({"avvik"})
PREFIKS["hms"] = frozenset({"hms", "avvik"})

#: Tjenestene som bare styres i menyen (API-et deles med skallet).
BARE_MENY = frozenset({"policy", "beslutninger", "unntak", "policyadmin",
                       "wcagkontroll", "adjudikator"})

#: Hele katalogen — samme nøkler som radene i `plattform_tjeneste`.
KATALOG = frozenset(n for sett in PREFIKS.values() for n in sett) | BARE_MENY


def prefiks(sti: str) -> str | None:
    """`/v1/kundevakt/sjekk` → `kundevakt`. None utenfor `/v1/`."""
    deler = sti.split("/")
    if len(deler) < 3 or deler[1] != "v1":
        return None
    return deler[2]


def for_firma(conn, tenant: str, bruker_id: str) -> list[str]:
    """Tjenestene som gjelder for denne brukeren i dette firmaet."""
    return [r[0] for r in conn.execute(
        "SELECT nokkel FROM tjenester_for(%s, %s)",
        (tenant, bruker_id)).fetchall()]


def tillatt(conn, sti: str, tenant: str, bruker_id: str) -> bool:
    krever = PREFIKS.get(prefiks(sti) or "")
    if krever is None:
        return True
    return bool(krever.intersection(for_firma(conn, tenant, bruker_id)))


# ---------------------------------------------------------------------------
# Plattformadmin
# ---------------------------------------------------------------------------

def katalog(conn, bid: str) -> list[dict]:
    return [{"nokkel": r[0], "klar": r[1], "standard": r[2],
             "begrunnelse": r[3], "ekstra_paa": r[4], "ekstra_av": r[5],
             "bare_meny": r[0] in BARE_MENY}
            for r in conn.execute(
                "SELECT * FROM plattform_tjenester(%s)", (bid,)).fetchall()]


def firmaets(conn, bid: str, tenant: str) -> list[dict]:
    return [{"nokkel": r[0], "paa": r[1], "overstyrt": r[2],
             "standard": r[3]}
            for r in conn.execute(
                "SELECT * FROM plattform_firma_tjenester(%s, %s)",
                (bid, tenant)).fetchall()]


def les_endepunkt(tjeneste, request):
    """GET /v1/plattform/tjenester[?tenant=] — katalogen, og med `tenant`
    også kryssene for det firmaet."""
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _feil, _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _leseauth(tjeneste, request, conn, rid)
        firma = request.query_params.get("tenant")
        try:
            svar = {"tjenester": katalog(conn, bid), "request_id": rid}
            if firma:
                svar["firma"] = {"tenant": firma,
                                 "tjenester": firmaets(conn, bid, firma)}
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def sett_endepunkt(tjeneste, request):
    """POST /v1/plattform/tjenester {nokkel, klar, standard, begrunnelse}.

    En tjeneste kan ikke bli klar uten en begrunnelse på minst 20 tegn:
    «hvorfor skal kunden betale for dette?»."""
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        nokkel = k.get("nokkel")
        klar, standard = k.get("klar"), k.get("standard")
        tekst = k.get("begrunnelse", "")
        if not isinstance(nokkel, str) or nokkel not in KATALOG:
            return _feil("request_feilformet", rid, 400, detalj="nokkel")
        if not isinstance(klar, bool) or not isinstance(standard, bool):
            return _feil("request_feilformet", rid, 400, detalj="klar")
        if not isinstance(tekst, str) or len(tekst.strip()) > 400:
            return _feil("request_feilformet", rid, 400,
                         detalj="begrunnelse")
        if klar and len(tekst.strip()) < 20:
            return _feil("begrunnelse_mangler", rid, 400)
        if standard and not klar:
            return _feil("request_feilformet", rid, 400, detalj="standard")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_tjeneste_sett(%s,%s,%s,%s,%s)",
                    (bid, nokkel, klar, standard, tekst.strip()))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400)
        return _ok_lagret(conn, {"tjenester": katalog(conn, bid)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def firma_sett_endepunkt(tjeneste, request):
    """POST /v1/plattform/tjenester/firma {tenant, nokkel, paa}.

    `paa: null` fjerner krysset, så firmaet følger standardpakken."""
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        firma, nokkel, paa = k.get("tenant"), k.get("nokkel"), k.get("paa")
        if not isinstance(firma, str) or not firma.strip() \
                or len(firma) > 200:
            return _feil("request_feilformet", rid, 400, detalj="tenant")
        if not isinstance(nokkel, str) or nokkel not in KATALOG:
            return _feil("request_feilformet", rid, 400, detalj="nokkel")
        if paa is not None and not isinstance(paa, bool):
            return _feil("request_feilformet", rid, 400, detalj="paa")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_firma_tjeneste_sett(%s,%s,%s,%s)",
                    (bid, firma.strip(), nokkel, paa))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        except psycopg.errors.CheckViolation:
            return _feil("tjeneste_ikke_klar", rid, 409)
        return _ok_lagret(conn, {
            "firma": {"tenant": firma.strip(),
                      "tjenester": firmaets(conn, bid, firma.strip())}}, rid)
    return _med_conn(tjeneste, rid, kjor)
