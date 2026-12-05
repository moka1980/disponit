"""Tilbud med oppfølging (270) — firmaets prisliste, tilbudene og
oppsettet. Egen tjeneste (`/v1/kundetilbud`), så tjenestestyringen (256)
stenger API-et for et firma som ikke har den.

    GET  /v1/kundetilbud                 — tilbudene, prislista, oppsettet
    GET  /v1/kundetilbud/{id}            — ett tilbud med linjene
    POST /v1/kundetilbud                 — lagre (nytt, eller rett et utkast)
    POST /v1/kundetilbud/{id}/send       — legg i kø for sending
    POST /v1/kundetilbud/{id}/status     — vunnet, tapt (eller tilbake)
    POST /v1/kundetilbud/{id}/slett      — bare det som aldri gikk ut
    POST /v1/kundetilbud/prisliste       — en vare eller timepris
    POST /v1/kundetilbud/oppsett         — avsender, signatur, påminnelse

API-ET SENDER INGENTING. «Send» legger tilbudet i kø; planarbeideren
(`plan/kundetilbud.py`) sender det fra firmaets egen postboks.

KUNDENS ADRESSE KRYPTERES HER med firmaets nøkkel og kommer aldri ut
igjen i klartekst: svaret bærer masken (`k****@firma.no`).

TALLENE ER BASENS. API-et sjekker formen; summen regnes av
`kundetilbud_lagre`.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid as uuidlib
from datetime import date
from decimal import Decimal, InvalidOperation

from starlette.requests import Request
from starlette.responses import Response

LESESCOPE = "decisions:read"
SKRIVESCOPE = "bestilling:opprett"
STATUSER = ("vunnet", "tapt", "sendt")
MAKS_LINJER = 100
MAKS_ORE = 100_000_000_000
_EPOST = re.compile(r"[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,24}")
_AAD_KUNDE = b"kundetilbud:kunde"
#: Hvorfor et tilbud ikke gikk ut — kodene planarbeideren kvitterer med.
FEILGRUNNER = ("ingen_postboks", "tilgang_avvist", "mottaker_avvist",
               "mottaker_uleselig", "smtp_usikker", "utlopt")


def _maske(adresse: str) -> str:
    norm = adresse.strip().lower()
    return norm[0] + "****" + norm[norm.index("@"):]


def _enhet(verdi: str) -> str:
    """Enheten uten antallet foran. Feltet heter «Enhet», og «1 stk» er et
    naturlig svar (eiers prøvetilbud 5/12) — men antallet står i sitt
    eget felt, så brevet sa «1 1 stk à …»."""
    return re.sub(r"^\d[\d.,]*\s+(?=\S)", "", (verdi or "").strip()) or "stk"


def _hash(adresse: str) -> str:
    return hashlib.sha256(adresse.strip().lower().encode("utf-8")).hexdigest()


def _tekst(k: dict, felt: str, maks: int, kreves: bool = True):
    """-> strippet tekst, eller None når formen er feil."""
    v = k.get(felt, "")
    if not isinstance(v, str) or len(v.strip()) > maks \
            or (kreves and not v.strip()):
        return None
    return v.strip()


def _linjer(raa) -> list[dict] | None:
    """Linjene i ren form, eller None. Antall har høyst to desimaler."""
    if not isinstance(raa, list) or not 1 <= len(raa) <= MAKS_LINJER:
        return None
    ut = []
    for x in raa:
        if not isinstance(x, dict):
            return None
        tekst = _tekst(x, "tekst", 200)
        enhet = _tekst(x, "enhet", 20, kreves=False)
        pris = x.get("enhetspris_ore")
        a = x.get("antall")
        if tekst is None or enhet is None:
            return None
        if isinstance(pris, bool) or not isinstance(pris, int) \
                or not 0 <= pris <= MAKS_ORE:
            return None
        if isinstance(a, bool) or not isinstance(a, (int, float, str)):
            return None
        try:
            antall = Decimal(str(a))
        except InvalidOperation:
            return None
        if not antall.is_finite() or antall <= 0 or antall > 1_000_000 \
                or antall != antall.quantize(Decimal("0.01")):
            return None
        ut.append({"tekst": tekst, "enhet": _enhet(enhet),
                   "antall": str(antall), "enhetspris_ore": pris})
    return ut


def svar_for(conn, tenant: str) -> dict:
    from .epost_kilde import kilder_for
    tilbud = [{"tilbud_id": str(r[0]), "nummer": r[1], "kunde_navn": r[2],
               "kunde_maske": r[3], "tittel": r[4],
               "gyldig_til": r[5].isoformat(), "status": r[6],
               "sum_ore": int(r[7]), "purre": bool(r[8]),
               "purredager": r[9],
               "sendt_ts": r[10].isoformat() if r[10] else None,
               "purret_ts": r[11].isoformat() if r[11] else None,
               "feil_grunn": r[12], "opprettet": r[13].isoformat(),
               "antall_linjer": int(r[14])}
              for r in conn.execute("SELECT * FROM kundetilbud_liste(%s,%s)",
                                    (tenant, 200)).fetchall()]
    # 271: har kunden skrevet til firmaet etter at tilbudet gikk? Da går
    # det ingen påminnelse, og kortet sier at neste steg er firmaets.
    svart = {str(r[0]) for r in conn.execute(
        "SELECT * FROM kundetilbud_svart(%s)", (tenant,)).fetchall()}
    for t in tilbud:
        t["svart"] = t["tilbud_id"] in svart
    prisliste = [{"vare_id": str(r[0]), "navn": r[1], "enhet": r[2],
                  "pris_ore": int(r[3]), "aktiv": bool(r[4])}
                 for r in conn.execute("SELECT * FROM prisliste_les(%s)",
                                       (tenant,)).fetchall()]
    o = conn.execute("SELECT * FROM kundetilbud_oppsett_les(%s)",
                     (tenant,)).fetchone()
    # Tilbudene går fra firmaets EGEN postboks. Finnes det ingen, sier
    # flaten det FØR hun har skrevet et tilbud — ikke etter at det feilet.
    postboks = next((k["postboks"] for k in kilder_for(conn, tenant)
                     if k["status"] == "aktiv"
                     and k["leverandor"] == "imap"), None)
    return {
        "tilbud": tilbud, "prisliste": prisliste, "postboks": postboks,
        "oppsett": {"avsender_navn": o[0] if o else "",
                    "signatur": o[1] if o else "",
                    "purre": bool(o[2]) if o else True,
                    "purredager": o[3] if o else 5,
                    "mva": bool(o[4]) if o else True},
        "sammendrag": {
            "utkast": sum(1 for t in tilbud
                          if t["status"] in ("utkast", "feilet")),
            "venter": sum(1 for t in tilbud
                          if t["status"] in ("sendes", "sendt")),
            "vunnet": sum(1 for t in tilbud if t["status"] == "vunnet"),
            # Samme utvalg som «venter» over: et tilbud som er på vei ut,
            # teller med beløpet sitt (eiers skjermbilde 5/12: «1 venter
            # på svar (0,00 kr)»).
            "sum_venter_ore": sum(t["sum_ore"] for t in tilbud
                                  if t["status"] in ("sendes", "sendt")),
            "sum_vunnet_ore": sum(t["sum_ore"] for t in tilbud
                                  if t["status"] == "vunnet")}}


def les_endepunkt(tjeneste, request: Request) -> Response:
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = {**svar_for(conn, auth.tenant), "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


def _sti_id(request: Request):
    try:
        return uuidlib.UUID(str(request.path_params["tilbud_id"]))
    except (KeyError, ValueError):
        return None


def detalj_endepunkt(tjeneste, request: Request) -> Response:
    from .lesing import _les, kanonisk_json
    from .policyadmin_http import _feil

    def _fn(conn, auth, rid):
        tid = _sti_id(request)
        r = conn.execute("SELECT * FROM kundetilbud_detalj(%s,%s)",
                         (auth.tenant, tid)).fetchone() if tid else None
        if r is None:
            return _feil("ikke_funnet", rid, 404)
        return kanonisk_json({
            "tilbud_id": str(tid), "nummer": r[0], "kunde_navn": r[1],
            "kunde_maske": r[2], "tittel": r[3], "innledning": r[4],
            "gyldig_til": r[5].isoformat(), "status": r[6],
            "sum_ore": int(r[7]), "purre": bool(r[8]), "purredager": r[9],
            "linjer": [{**x, "antall": float(x["antall"])} for x in r[10]],
            "request_id": rid}, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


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
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400, detalj="regel")
        except (psycopg.errors.ObjectNotInPrerequisiteState,
                psycopg.errors.InvalidParameterValue):
            return _feil("kundetilbud_ulovlig_tilstand", rid, 409)
        except psycopg.errors.NotNullViolation:
            return _feil("request_feilformet", rid, 400,
                         detalj="kunde_epost")
        if isinstance(ut, Response):
            conn.rollback()
            return ut
        return _ok_lagret(conn, {**svar_for(conn, tenant), **ut}, rid)
    return _med_conn(tjeneste, rid, kjor)


def lagre_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/kundetilbud. Uten `tilbud_id` = nytt. `kunde_epost` kreves
    for et nytt; ved retting av et utkast kan den utelates (da står den
    gamle)."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        from db import kryptering

        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        ny = not k.get("tilbud_id")
        try:
            tid = uuidlib.uuid4() if ny else uuidlib.UUID(str(k["tilbud_id"]))
        except ValueError:
            return feil("tilbud_id")
        navn = _tekst(k, "kunde_navn", 200)
        tittel = _tekst(k, "tittel", 200)
        innledning = _tekst(k, "innledning", 4000, kreves=False)
        linjer = _linjer(k.get("linjer"))
        for felt, v in (("kunde_navn", navn), ("tittel", tittel),
                        ("innledning", innledning), ("linjer", linjer)):
            if v is None:
                return feil(felt)
        try:
            gyldig = date.fromisoformat(str(k.get("gyldig_til")))
        except ValueError:
            return feil("gyldig_til")
        purre, dager = k.get("purre"), k.get("purredager")
        if purre is not None and not isinstance(purre, bool):
            return feil("purre")
        if dager is not None and (isinstance(dager, bool)
                                  or not isinstance(dager, int)
                                  or not 2 <= dager <= 30):
            return feil("purredager")
        epost = k.get("kunde_epost")
        krypt = (None, None, None, None, None)
        if epost not in (None, ""):
            if not isinstance(epost, str) \
                    or not _EPOST.fullmatch(epost.strip()):
                return feil("kunde_epost")
            key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(conn,
                                                                  tenant)
            ct, nonce = kryptering.krypter(
                dek, {"e": epost.strip()}, tenant, key_id,
                ekstra_aad=_AAD_KUNDE)
            krypt = (_hash(epost), _maske(epost), ct, nonce, key_id)
        elif ny:
            return feil("kunde_epost")
        rad = conn.execute(
            "SELECT * FROM kundetilbud_lagre(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
            "%s,%s::jsonb,%s,%s,%s)",
            (tenant, tid, navn, *krypt, tittel, innledning, gyldig,
             json.dumps(linjer), purre, dager, f"bruker:{bid}")).fetchone()
        return {"tilbud_id": str(tid), "ny": bool(rad[0]),
                "nummer": rad[1], "sum_ore": int(rad[2])}
    return _skriv(tjeneste, request, fn)


def _paa_ett(tjeneste, request: Request, sql: str, param=()) -> Response:
    """En handling på ETT tilbud: 404 når det ikke er firmaets."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        tid = _sti_id(request)
        if tid is None:
            return _feil("ikke_funnet", rid, 404)
        ekstra = param(k, bid, rid) if callable(param) else param
        if isinstance(ekstra, Response):
            return ekstra
        fant = conn.execute(sql, (tenant, tid, *ekstra)).fetchone()[0]
        if not fant:
            return _feil("ikke_funnet", rid, 404)
        return {"tilbud_id": str(tid)}
    return _skriv(tjeneste, request, fn)


def send_endepunkt(tjeneste, request: Request) -> Response:
    """POST …/send — et menneskes trykk. Køen sendes av planarbeideren."""
    return _paa_ett(tjeneste, request,
                    "SELECT kundetilbud_send(%s,%s,%s)",
                    lambda k, bid, rid: (f"bruker:{bid}",))


def status_endepunkt(tjeneste, request: Request) -> Response:
    """POST …/status {status: vunnet | tapt | sendt}."""
    from .policyadmin_http import _feil

    def param(k, bid, rid):
        if k.get("status") not in STATUSER:
            return _feil("request_feilformet", rid, 400, detalj="status")
        return (k["status"], f"bruker:{bid}")
    return _paa_ett(tjeneste, request,
                    "SELECT kundetilbud_avgjor(%s,%s,%s,%s)", param)


def slett_endepunkt(tjeneste, request: Request) -> Response:
    return _paa_ett(tjeneste, request, "SELECT kundetilbud_slett(%s,%s)")


def prisliste_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/kundetilbud/prisliste — en vare, ny eller endret."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        try:
            vid = (uuidlib.UUID(str(k["vare_id"])) if k.get("vare_id")
                   else uuidlib.uuid4())
        except ValueError:
            return feil("vare_id")
        navn = _tekst(k, "navn", 120)
        enhet = _tekst(k, "enhet", 20, kreves=False)
        pris, aktiv = k.get("pris_ore"), k.get("aktiv", True)
        if navn is None:
            return feil("navn")
        if enhet is None:
            return feil("enhet")
        if isinstance(pris, bool) or not isinstance(pris, int) \
                or not 0 <= pris <= MAKS_ORE:
            return feil("pris_ore")
        if not isinstance(aktiv, bool):
            return feil("aktiv")
        conn.execute("SELECT prisliste_sett(%s,%s,%s,%s,%s,%s,%s)",
                     (tenant, vid, navn, _enhet(enhet), pris, aktiv,
                      f"bruker:{bid}"))
        return {"vare_id": str(vid)}
    return _skriv(tjeneste, request, fn)


def oppsett_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/kundetilbud/oppsett — avsendernavn, signatur, påminnelse."""
    from .policyadmin_http import _feil

    def fn(conn, tenant, bid, k, rid):
        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        navn = _tekst(k, "avsender_navn", 120, kreves=False)
        sign = k.get("signatur", "")
        purre, dager, mva = k.get("purre", True), k.get("purredager", 5), \
            k.get("mva", True)
        if navn is None:
            return feil("avsender_navn")
        if not isinstance(sign, str) or len(sign) > 500:
            return feil("signatur")
        if not isinstance(purre, bool):
            return feil("purre")
        if not isinstance(mva, bool):
            return feil("mva")
        if isinstance(dager, bool) or not isinstance(dager, int) \
                or not 2 <= dager <= 30:
            return feil("purredager")
        conn.execute("SELECT kundetilbud_oppsett_sett(%s,%s,%s,%s,%s,%s,%s)",
                     (tenant, navn, sign.strip(), purre, dager, mva,
                      f"bruker:{bid}"))
        return {}
    return _skriv(tjeneste, request, fn)
