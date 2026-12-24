"""Personvernforespørsler for firmaene med den enkle menyen (279).

Eier 25/12/2026: «Bygg enkel side» — firmaet fører inn forespørselen,
Disponit regner ut fristen og varsler før den går ut, og firmaet skriver
hva som ble svart.

INGEN NY BASE. Registeret finnes (M-30, 099): det regner fristen (én
måned, art. 12 nr. 3), krever et skrevet svar for å lukke, en begrunnelse
for å avslå, og har taket på tre måneder for forlengelsen. Dette er
kundens enkle side oppå det — samme forhold som Avtaler har til
lisensregisteret (272) og Avvik til HMS-mottaket (274).

    GET  /v1/gdpr                 — forespørslene            (security:read)
    POST /v1/gdpr                 — før inn en forespørsel
    POST /v1/gdpr/{id}/svar       — «dette svarte vi»
    POST /v1/gdpr/{id}/avslaa     — avslått, med begrunnelse
    POST /v1/gdpr/{id}/forleng    — to måneder til, med begrunnelse

DET M-30 MANGLER FOR ET LITE FIRMA er varselet: fristen sto bare på
siden. Hver forespørsel får derfor en vanlig frist i Frister (M-21), eid
av den som førte den inn — varsel 30, 7 og 1 dag før, og når den er
oversittet. Fristen kvitteres ut når forespørselen besvares, faller bort
når den avslås, og flyttes når den forlenges. Dette skjer i et savepoint:
en feil der skal aldri ta med seg selve forespørselen, og svaret sier om
påminnelsen står (`paaminnelse`).

BARE ADMINISTRATOREN SER LISTA (`security:read`), av samme grunn som i
M-30: hvem som har bedt om innsyn, er ikke noe hver ansatt skal lese.

DET SOM ER FORENKLET BORT: eieren er alltid den som fører inn (ett firma,
én ansvarlig), og «lagre saken dekker» (M-4) spørres det ikke om.
"""
from __future__ import annotations

import datetime
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .personvern import (MAKS_BEGRUNNELSE, MAKS_SUBJEKT_REF, MAKS_SVAR_REF,
                         RETTIGHETER, _doerfeil, _sak_id, _tekst, _utled)
from .personvern import svar_for as _m30_svar

LESESCOPE = "security:read"
SKRIVESCOPE = "bestilling:opprett"
OSLO = ZoneInfo("Europe/Oslo")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:gdpr:279")
FRISTKILDE = "Personvernforordningen art. 12"
#: Det som står i Frister og i varselet. UTEN navnet på den som spør:
#: varselet går på e-post, og hvem som har bedt om innsyn hører ikke
#: hjemme der.
FRISTTITTEL = {
    "innsyn": "Svar på forespørsel om innsyn i personopplysninger",
    "retting": "Svar på forespørsel om retting av personopplysninger",
    "sletting": "Svar på forespørsel om sletting av personopplysninger",
    "begrensning": "Svar på forespørsel om begrenset bruk av"
                   " personopplysninger",
    "portabilitet": "Svar på forespørsel om utlevering av"
                    " personopplysninger",
    "innsigelse": "Svar på innsigelse mot bruk av personopplysninger",
}


def _pid(tenant: str, sak_id, forlenget: bool) -> uuidlib.UUID:
    """Fristens id i Frister. En forlenget frist er en NY frist: M-21
    flytter ikke en engangsfrist, og den gamle skal stå som bortfalt."""
    return uuidlib.uuid5(
        _NS, f"{tenant}\x1f{sak_id}\x1f{'f' if forlenget else 'o'}")


def svar_for(conn, tenant: str) -> dict:
    saker = []
    for s in _m30_svar(conn, tenant)["saker"]:
        saker.append({
            "sak_id": s["sak_id"], "type": s["type"],
            "hvem": s["subjekt_ref"], "mottatt": s["mottatt"],
            "frist": s["gjeldende_frist"],
            "dogn_til_frist": s["dogn_til_frist"],
            "forlenget": s["forlenget_til"] is not None,
            "forlengelse_begrunnelse": s["forlengelse_begrunnelse"],
            "status": s["status"],
            "svar": s["svar_ref"] or s["avvist_begrunnelse"],
            "lukket": s["svar_ts"][:10] if s["svar_ts"] else None})
    apne = [s for s in saker if s["status"] == "apen"]
    return {"saker": saker, "sammendrag": {
        "apne": len(apne),
        "over_fristen": sum(1 for s in apne if s["dogn_til_frist"] < 0)}}


def les_endepunkt(tjeneste, request):
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = {**svar_for(conn, auth.tenant), "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


def _i_frister(conn, sql: str, param) -> bool:
    """Ett kall mot en M-21-dør, i et savepoint. -> om det gikk."""
    try:
        with conn.transaction():
            conn.execute(sql, param)
        return True
    except psycopg.Error:
        return False


def _frist_ts(dato: str) -> datetime.datetime:
    return datetime.datetime.combine(datetime.date.fromisoformat(dato),
                                     datetime.time(23, 59), tzinfo=OSLO)


def _saken(conn, tenant: str, sak_id) -> dict | None:
    return next((s for s in _m30_svar(conn, tenant)["saker"]
                 if s["sak_id"] == str(sak_id)), None)


def _skriv(tjeneste, request, fn):
    """Rammen rundt hver skrivevei: økt + CSRF + scope + idempotensnøkkel,
    så `fn(conn, tenant, bid, kropp, rid, nokkel)` -> ekstra-svar. Dørenes
    dommer oversettes av M-30s egen tabell (`_doerfeil`)."""
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       SKRIVESCOPE)
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        try:
            ut = fn(conn, tenant, bid, kropp, rid, nokkel)
        except (psycopg.errors.InvalidDatetimeFormat,
                psycopg.errors.DatetimeFieldOverflow) as e:
            raise _Avbrudd(_feil("request_feilformet", rid)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise           # driftsfeil — rammen svarer db_utilgjengelig
            raise avbrudd from e
        return _ok_lagret(conn, {**svar_for(conn, tenant), **ut}, rid)
    return _med_conn(tjeneste, rid, kjor)


def registrer_endepunkt(tjeneste, request):
    """POST /v1/gdpr {type, hvem, mottatt}. Fristen regnes av registeret."""
    from .policyadmin_http import _Avbrudd, _feil

    def fn(conn, tenant, bid, k, rid, nokkel):
        if k.get("type") not in RETTIGHETER:
            raise _Avbrudd(_feil("request_feilformet", rid, detalj="type"))
        hvem = _tekst(k, "hvem", rid, MAKS_SUBJEKT_REF).strip()
        mottatt = k.get("mottatt")
        if not isinstance(mottatt, str) or not mottatt.strip():
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="mottatt"))
        sid = _utled(tenant, "gdpr\x1f" + nokkel)
        ny = conn.execute(
            "SELECT m30_registrer_sak(%s,%s,%s,%s,%s::date,%s,%s,%s)",
            (tenant, sid, k["type"], hvem, mottatt, bid, None,
             bid)).fetchone()[0]
        paaminnelse = True
        if ny:
            sak = _saken(conn, tenant, sid)
            paaminnelse = sak is not None and _i_frister(
                conn,
                "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (tenant, _pid(tenant, sid, False), FRISTTITTEL[k["type"]],
                 bid, FRISTKILDE, _frist_ts(sak["gjeldende_frist"]),
                 "engang", None, bid))
        return {"sak_id": str(sid), "ny": bool(ny),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, fn)


def _ut_av_frister(conn, tenant, sid, bid, lukket: bool, tekst: str):
    """Fristen i Frister følger forespørselen ut. Den gjeldende er enten
    den ordinære eller den forlengede; den andre finnes ikke eller er alt
    ute, og et nei fra døra er da ventet."""
    for forlenget in (True, False):
        pid = _pid(tenant, sid, forlenget)
        if lukket:
            _i_frister(conn, "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                       (tenant, pid, tekst, bid))
        else:
            _i_frister(conn, "SELECT m21_marker_bortfalt(%s,%s,%s,%s)",
                       (tenant, pid, tekst, bid))


def svar_endepunkt(tjeneste, request):
    """POST /v1/gdpr/{id}/svar {svar} — hva firmaet svarte."""
    def fn(conn, tenant, bid, k, rid, _nokkel):
        sid = _sak_id(request, rid)
        svar = _tekst(k, "svar", rid, MAKS_SVAR_REF).strip()
        conn.execute("SELECT m30_besvar_sak(%s,%s,%s,%s)",
                     (tenant, sid, svar, bid))
        _ut_av_frister(conn, tenant, sid, bid, True,
                       "Forespørselen er besvart")
        return {"sak_id": str(sid)}
    return _skriv(tjeneste, request, fn)


def avslaa_endepunkt(tjeneste, request):
    """POST /v1/gdpr/{id}/avslaa {begrunnelse}. Den som spør, har krav på
    å få vite hvorfor (art. 12 nr. 4) — begrunnelsen er påkrevd."""
    def fn(conn, tenant, bid, k, rid, _nokkel):
        sid = _sak_id(request, rid)
        begrunnelse = _tekst(k, "begrunnelse", rid, MAKS_BEGRUNNELSE).strip()
        conn.execute("SELECT m30_avvis_sak(%s,%s,%s,%s)",
                     (tenant, sid, begrunnelse, bid))
        _ut_av_frister(conn, tenant, sid, bid, False,
                       "Forespørselen ble avslått")
        return {"sak_id": str(sid)}
    return _skriv(tjeneste, request, fn)


def forleng_endepunkt(tjeneste, request):
    """POST /v1/gdpr/{id}/forleng {begrunnelse}. Loven gir to måneder til
    når forespørselen er komplisert; den enkle siden gir hele forlengelsen
    i ett trykk (tre måneder fra mottak — taket står i basen)."""
    from .policyadmin_http import _Avbrudd, _feil

    def fn(conn, tenant, bid, k, rid, _nokkel):
        sid = _sak_id(request, rid)
        begrunnelse = _tekst(k, "begrunnelse", rid, MAKS_BEGRUNNELSE).strip()
        sak = _saken(conn, tenant, sid)
        if sak is None:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        til = conn.execute(
            "SELECT m30_forleng_frist(%s,%s,"
            " (%s::date + interval '3 months')::date,%s,%s)",
            (tenant, sid, sak["mottatt"], begrunnelse, bid)).fetchone()[0]
        _i_frister(conn, "SELECT m21_marker_bortfalt(%s,%s,%s,%s)",
                   (tenant, _pid(tenant, sid, False),
                    "Fristen er forlenget", bid))
        paaminnelse = _i_frister(
            conn, "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, _pid(tenant, sid, True), FRISTTITTEL[sak["type"]],
             bid, FRISTKILDE, _frist_ts(til.isoformat()), "engang", None,
             bid))
        return {"sak_id": str(sid), "frist": til.isoformat(),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, fn)
