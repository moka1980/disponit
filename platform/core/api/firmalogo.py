"""Firmaets egen logo i panelet (292).

Eier 28/12: «kundens egen logo». Administratoren laster opp ett bilde, og
det står øverst i menyen for alle i firmaet.

ET BEVISST, SMALT UNNTAK fra regelen «en kundeopplastet fil rendres ikke
på appens origin» (rekrutteringen, kvitteringene): en logo MÅ vises som
bilde. Unntaket holdes smalt slik:

* bare PNG og JPEG — aldri SVG, som er et dokument som kan bære skript;
* typen avgjøres av filas FØRSTE BYTE, ikke av det klienten påstår, og
  basen har samme liste som CHECK;
* svaret bærer nøyaktig den typen, `nosniff`, og en egen
  `Content-Security-Policy: default-src 'none'; sandbox` — åpnes adressen
  direkte, er det et bilde og ingenting annet;
* høyst 190 000 byte.

Lesingen er `decisions:read` (alle i firmaet); skrivingen `firma:avslutt`
(administratoren), som firmaets navn (`firmaidentitet.py`).
"""
from __future__ import annotations

import base64
import binascii

import psycopg

MAKS_BYTE = 190_000
#: Typen leses av fila selv.
SIGNATURER = ((b"\x89PNG\r\n\x1a\n", "image/png"),
              (b"\xff\xd8\xff", "image/jpeg"))


def type_av(data: bytes) -> str | None:
    for signatur, mime in SIGNATURER:
        if data.startswith(signatur):
            return mime
    return None


def har_logo(conn, tenant: str) -> bool:
    return conn.execute("SELECT 1 FROM firma_logo_les(%s)",
                        (tenant,)).fetchone() is not None


def les_endepunkt(tjeneste, request):
    """GET /v1/firma/logo (decisions:read) — bildet, eller 404."""
    from starlette.responses import Response

    from .lesing import _les

    def _fn(conn, auth, rid):
        from .policyadmin_http import _feil
        r = conn.execute("SELECT mime, data, endret FROM firma_logo_les(%s)",
                         (auth.tenant,)).fetchone()
        if r is None:
            return _feil("ikke_funnet", rid, 404)
        return Response(bytes(r[1]), media_type=r[0], headers={
            "x-request-id": rid,
            "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'; sandbox",
            "content-disposition": "inline",
            "cache-control": "private, max-age=300"})
    return _les(tjeneste, request, "decisions:read", _fn)


def sett_endepunkt(tjeneste, request):
    """POST /v1/firma/logo {data: base64} (firma:avslutt, idem)."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "firma:avslutt")
        _krev_idem(request, rid)
        k = _kropp(request)
        raa = k.get("data")
        if not isinstance(raa, str) or not raa:
            return _feil("request_feilformet", rid, 400, detalj="data")
        try:
            data = base64.b64decode(raa, validate=True)
        except (binascii.Error, ValueError):
            return _feil("request_feilformet", rid, 400, detalj="data")
        if len(data) > MAKS_BYTE:
            return _feil("request_feilformet", rid, 400,
                         detalj="bildet er for stort")
        mime = type_av(data)
        if mime is None:
            return _feil("request_feilformet", rid, 400,
                         detalj="bare PNG eller JPEG")
        try:
            with conn.transaction():
                conn.execute("SELECT firma_logo_sett(%s,%s,%s,%s)",
                             (tenant, mime, data, f"bruker:{bid}"))
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400, detalj="data")
        tjeneste.logg.hendelse("firma_logo_endret", rid, tenant,
                               art="drift", aktor=f"bruker:{bid}")
        return _ok_lagret(conn, {"logo": True}, rid)
    return _med_conn(tjeneste, rid, kjor)


def slett_endepunkt(tjeneste, request):
    """POST /v1/firma/logo/slett (firma:avslutt, idem)."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _krev_idem, _med_conn,
                                   _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "firma:avslutt")
        _krev_idem(request, rid)
        with conn.transaction():
            conn.execute("SELECT firma_logo_slett(%s)", (tenant,))
        tjeneste.logg.hendelse("firma_logo_slettet", rid, tenant,
                               art="drift", aktor=f"bruker:{bid}")
        return _ok_lagret(conn, {"logo": False}, rid)
    return _med_conn(tjeneste, rid, kjor)
