"""Utestående (278) — fakturaene kundene ikke har betalt. Egen tjeneste
(`/v1/utestaende`), så tjenestestyringen (256) stenger API-et for et firma
som ikke har den.

    GET  /v1/utestaende                 — fakturaene, oppsettet, summene
    POST /v1/utestaende                 — legg inn, eller rett en åpen
    POST /v1/utestaende/oppsett         — avsender, signatur, betalingsinfo
    POST /v1/utestaende/{id}/purr       — legg en påminnelse i kø
    POST /v1/utestaende/{id}/status     — betalt, avskrevet (eller tilbake)
    POST /v1/utestaende/{id}/slett      — bare det ingen har fått brev om

API-ET SENDER INGENTING. «Send påminnelse» legger den i kø; planarbeideren
(`plan/utestaende.py`) sender fra firmaets egen postboks. NÅR en faktura
kan purres, avgjør basen (`utestaende_purr`), ikke flaten.

KUNDENS ADRESSE KRYPTERES HER med firmaets nøkkel og kommer aldri ut
igjen i klartekst: svaret bærer masken (`k****@firma.no`).
"""
from __future__ import annotations

import hashlib
import re
import uuid as uuidlib
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from starlette.requests import Request
from starlette.responses import Response

LESESCOPE = "decisions:read"
SKRIVESCOPE = "bestilling:opprett"
STATUSER = ("apen", "betalt", "avskrevet")
MAKS_ORE = 100_000_000_000
MAKS_PURRINGER = 3
DOGN_MELLOM = 7
_EPOST = re.compile(r"[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,24}")
_AAD_KUNDE = b"utestaende:kunde"
_OSLO = ZoneInfo("Europe/Oslo")
#: Hvorfor en påminnelse ikke gikk ut — kodene planarbeideren kvitterer med.
FEILGRUNNER = ("ingen_postboks", "tilgang_avvist", "mottaker_avvist",
               "mottaker_uleselig", "smtp_usikker")


def _maske(adresse: str) -> str:
    norm = adresse.strip().lower()
    return norm[0] + "****" + norm[norm.index("@"):]


def _hash(adresse: str) -> str:
    return hashlib.sha256(adresse.strip().lower().encode("utf-8")).hexdigest()


def _tekst(k: dict, felt: str, maks: int, kreves: bool = True):
    """-> strippet tekst, eller None når formen er feil."""
    v = k.get(felt, "")
    if not isinstance(v, str) or len(v.strip()) > maks \
            or (kreves and not v.strip()):
        return None
    return v.strip()


def kan_purres(f: dict, naa: datetime, har_postboks: bool) -> str | None:
    """Hvorfor «Send påminnelse» IKKE kan trykkes nå, eller None. Samme
    regler som `utestaende_purr` — flaten viser grunnen, basen håndhever."""
    if f["status"] != "apen":
        return "ikke_apen"
    if date.fromisoformat(f["forfall"]) >= naa.astimezone(_OSLO).date():
        return "ikke_forfalt"
    if not f["kunde_maske"]:
        return "ingen_adresse"
    if f["i_ko"]:
        return "i_ko"
    if f["purret_antall"] >= MAKS_PURRINGER:
        return "maks"
    if f["sist_purret_ts"] and datetime.fromisoformat(
            f["sist_purret_ts"]) > naa - timedelta(days=DOGN_MELLOM):
        return "nylig"
    if not har_postboks:
        return "ingen_postboks"
    return None


def svar_for(conn, tenant: str, naa: datetime | None = None) -> dict:
    from .epost_kilde import kilder_for
    naa = naa or datetime.now(timezone.utc)
    idag = naa.astimezone(_OSLO).date()
    # Påminnelsene går fra firmaets EGEN postboks. Finnes det ingen, sier
    # flaten det FØR hun har trykket — ikke etter at det feilet.
    postboks = next((k["postboks"] for k in kilder_for(conn, tenant)
                     if k["status"] == "aktiv"
                     and k["leverandor"] == "imap"), None)
    fakturaer = []
    for r in conn.execute("SELECT * FROM utestaende_liste(%s,%s)",
                          (tenant, 500)).fetchall():
        f = {"faktura_id": str(r[0]), "fakturanr": r[1], "kunde_navn": r[2],
             "kunde_maske": r[3], "belop_ore": int(r[4]),
             "forfall": r[5].isoformat(), "merknad": r[6], "status": r[7],
             "betalt_dato": r[8].isoformat() if r[8] else None,
             "purret_antall": int(r[9]),
             "sist_purret_ts": r[10].isoformat() if r[10] else None,
             "feil_grunn": r[11], "i_ko": bool(r[12]),
             "opprettet": r[13].isoformat()}
        f["dager_forfalt"] = (max((idag - r[5]).days, 0)
                              if f["status"] == "apen" else 0)
        f["purring_sperret"] = kan_purres(f, naa, postboks is not None)
        fakturaer.append(f)
    o = conn.execute("SELECT * FROM utestaende_oppsett_les(%s)",
                     (tenant,)).fetchone()
    apne = [f for f in fakturaer if f["status"] == "apen"]
    forfalte = [f for f in apne if f["dager_forfalt"] > 0]
    from plan.utestaende import brevtekst
    oppsett = {"avsender_navn": o[0] if o else "",
               "signatur": o[1] if o else "",
               "betalingsinfo": o[2] if o else ""}
    return {
        "fakturaer": fakturaer, "postboks": postboks, "oppsett": oppsett,
        # BREVET SLIK KUNDEN FÅR DET, med firmaets eget oppsett og en
        # oppdiktet faktura: samme funksjon som planarbeideren sender med.
        "eksempel": brevtekst({
            **oppsett, "fakturanr": "1042", "kunde_navn": "Kari Hansen",
            "belop_ore": 1250000, "forfall": idag - timedelta(days=5),
            "purret_antall": 0}),
        "sammendrag": {
            "apne": len(apne), "forfalte": len(forfalte),
            "sum_apne_ore": sum(f["belop_ore"] for f in apne),
            "sum_forfalt_ore": sum(f["belop_ore"] for f in forfalte)}}


def les_endepunkt(tjeneste, request: Request) -> Response:
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = {**svar_for(conn, auth.tenant), "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


def _sti_id(request: Request):
    try:
        return uuidlib.UUID(str(request.path_params["faktura_id"]))
    except (KeyError, ValueError):
        return None


def _skriv(tjeneste, request: Request, fn) -> Response:
    """Rammen rundt hver skrivevei: økt + CSRF + riktig scope, så `fn`.
    `fn(conn, tenant, bid, k, rid)` -> (ekstra-svar | Response)."""
    import psycopg

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       SKRIVESCOPE)
        k = _kropp(request)
        try:
            with conn.transaction():
                ut = fn(conn, tenant, bid, k, rid)
        except psycopg.errors.UniqueViolation:
            return _feil("utestaende_finnes", rid, 409)
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400, detalj="regel")
        except (psycopg.errors.ObjectNotInPrerequisiteState,
                psycopg.errors.InvalidParameterValue):
            return _feil("utestaende_ulovlig_tilstand", rid, 409)
        if isinstance(ut, Response):
            conn.rollback()
            return ut
        return _ok_lagret(conn, {**svar_for(conn, tenant), **ut}, rid)
    return _med_conn(tjeneste, rid, kjor)


def lagre_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/utestaende. Uten `faktura_id` = ny. `kunde_epost` er
    valgfri; ved retting står den gamle når feltet utelates, og
    `fjern_epost: true` tar den bort."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        from db import kryptering

        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        ny = not k.get("faktura_id")
        try:
            fid = (uuidlib.uuid4() if ny
                   else uuidlib.UUID(str(k["faktura_id"])))
        except ValueError:
            return feil("faktura_id")
        nr = _tekst(k, "fakturanr", 40)
        navn = _tekst(k, "kunde_navn", 200)
        merknad = _tekst(k, "merknad", 500, kreves=False)
        for felt, v in (("fakturanr", nr), ("kunde_navn", navn),
                        ("merknad", merknad)):
            if v is None:
                return feil(felt)
        belop = k.get("belop_ore")
        if isinstance(belop, bool) or not isinstance(belop, int) \
                or not 1 <= belop <= MAKS_ORE:
            return feil("belop_ore")
        try:
            forfall = date.fromisoformat(str(k.get("forfall")))
        except ValueError:
            return feil("forfall")
        if not date(2000, 1, 1) <= forfall <= date(2100, 1, 1):
            return feil("forfall")
        fjern = k.get("fjern_epost", False)
        if not isinstance(fjern, bool):
            return feil("fjern_epost")
        epost = k.get("kunde_epost")
        krypt = (None, None, None, None, None)
        if epost not in (None, ""):
            if not isinstance(epost, str) \
                    or not _EPOST.fullmatch(epost.strip()) or fjern:
                return feil("kunde_epost")
            key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(conn,
                                                                  tenant)
            ct, nonce = kryptering.krypter(
                dek, {"e": epost.strip()}, tenant, key_id,
                ekstra_aad=_AAD_KUNDE)
            krypt = (_hash(epost), _maske(epost), ct, nonce, key_id)
        rad = conn.execute(
            "SELECT utestaende_lagre(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
            "%s,%s)",
            (tenant, fid, nr, navn, *krypt, fjern, belop, forfall, merknad,
             f"bruker:{bid}")).fetchone()
        if not ny and rad[0]:
            # En id vi ikke kjente, ble en NY faktura: det er ikke en
            # retting, og klienten skal ikke kunne velge id-en selv.
            raise _IkkeFunnet()
        return {"faktura_id": str(fid), "ny": bool(rad[0])}

    def ytre(conn, tenant, bid, k, rid):
        try:
            with conn.transaction():
                return fn(conn, tenant, bid, k, rid)
        except _IkkeFunnet:
            return _feil("ikke_funnet", rid, 404)
    return _skriv(tjeneste, request, ytre)


class _IkkeFunnet(Exception):
    pass


def _paa_en(tjeneste, request: Request, sql: str, param=()) -> Response:
    """En handling på ÉN faktura: 404 når den ikke er firmaets."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        fid = _sti_id(request)
        if fid is None:
            return _feil("ikke_funnet", rid, 404)
        ekstra = param(k, bid, rid) if callable(param) else param
        if isinstance(ekstra, Response):
            return ekstra
        fant = conn.execute(sql, (tenant, fid, *ekstra)).fetchone()[0]
        if not fant:
            return _feil("ikke_funnet", rid, 404)
        return {"faktura_id": str(fid)}
    return _skriv(tjeneste, request, fn)


def purr_endepunkt(tjeneste, request: Request) -> Response:
    """POST …/purr — et menneskes trykk. Køen sendes av planarbeideren."""
    return _paa_en(tjeneste, request, "SELECT utestaende_purr(%s,%s,%s)",
                   lambda k, bid, rid: (f"bruker:{bid}",))


def status_endepunkt(tjeneste, request: Request) -> Response:
    """POST …/status {status: betalt | avskrevet | apen, dato?}."""
    from .policyadmin_http import _feil

    def param(k, bid, rid):
        if k.get("status") not in STATUSER:
            return _feil("request_feilformet", rid, 400, detalj="status")
        dato = None
        if k.get("dato") not in (None, ""):
            try:
                dato = date.fromisoformat(str(k["dato"]))
            except ValueError:
                return _feil("request_feilformet", rid, 400, detalj="dato")
        return (k["status"], dato, f"bruker:{bid}")
    return _paa_en(tjeneste, request,
                   "SELECT utestaende_avgjor(%s,%s,%s,%s,%s)", param)


def slett_endepunkt(tjeneste, request: Request) -> Response:
    return _paa_en(tjeneste, request, "SELECT utestaende_slett(%s,%s)")


def oppsett_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/utestaende/oppsett — avsender, signatur, betalingsinfo."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        navn = _tekst(k, "avsender_navn", 120, kreves=False)
        betaling = _tekst(k, "betalingsinfo", 300, kreves=False)
        sign = k.get("signatur", "")
        if navn is None:
            return feil("avsender_navn")
        if betaling is None:
            return feil("betalingsinfo")
        if not isinstance(sign, str) or len(sign) > 500:
            return feil("signatur")
        conn.execute("SELECT utestaende_oppsett_sett(%s,%s,%s,%s,%s)",
                     (tenant, navn, sign.strip(), betaling, f"bruker:{bid}"))
        return {}
    return _skriv(tjeneste, request, fn)
