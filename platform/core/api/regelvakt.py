"""Regelvakten (254) — «dette er nytt for akkurat dere».

Plattformeieren skriver og publiserer regelendringer i plattformadmin.
Hver endring sier HVEM den gjelder (organisasjonsform, næringskode, MVA,
ansatte), og firmaene den gjelder får den under «Frister» og som varsel.
Et utkast vises ikke for noen kunde og varsler ingen.
"""
from __future__ import annotations

import datetime
import re
import uuid

_ORGFORM = re.compile(r"^[A-Z]{2,4}$")
_NAERING = re.compile(r"^[0-9]{2}(\.[0-9]{1,3})?$")
_URL = re.compile(r"^https://\S+$")


def _rad(r) -> dict:
    return {"endring_id": str(r[0]), "tittel": r[1], "tekst": r[2],
            "hva_gjore": r[3], "gjelder_fra": r[4].isoformat(),
            "kilde_navn": r[5], "kilde_url": r[6]}


def alle(conn) -> list[dict]:
    """Hele listen, utkast også — for plattformadmin."""
    return [{**_rad(r), "orgformer": list(r[7]),
             "naeringskoder": list(r[8]), "krever_mva": r[9],
             "krever_ansatte": r[10],
             "publisert": r[11].isoformat() if r[11] else None}
            for r in conn.execute(
                "SELECT * FROM plattform_regelendringer()").fetchall()]


def for_firma(conn, tenant: str) -> list[dict]:
    """Det firmaet ser: publiserte endringer som gjelder profilen."""
    return [{**_rad(r), "publisert": r[7].isoformat()}
            for r in conn.execute(
                "SELECT * FROM regelvakt_for(%s)", (tenant,)).fetchall()]


def les_endepunkt(tjeneste, request):
    """GET /v1/plattform/regelendringer."""
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        from .plattform_http import _eierles
        _eierles(tjeneste, request, conn, rid)
        return kanonisk_json({"endringer": alle(conn), "request_id": rid},
                             200, {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def _tekst(k, felt, maks):
    v = k.get(felt)
    if v is None:
        return ""
    if not isinstance(v, str) or len(v.strip()) > maks:
        return None
    return v.strip()


def sett_endepunkt(tjeneste, request):
    """POST /v1/plattform/regelendringer — ny eller rettet endring:
    {endring_id?, tittel, tekst, hva_gjore, gjelder_fra, kilde_navn,
    kilde_url, orgformer, naeringskoder, krever_mva, krever_ansatte,
    publisert}. `publisert: true` sender den til firmaene den gjelder."""
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)

        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        eid = k.get("endring_id")
        if eid is None:
            eid = str(uuid.uuid4())
        else:
            try:
                eid = str(uuid.UUID(eid)) if isinstance(eid, str) else None
            except ValueError:
                eid = None
            if eid is None:
                return feil("endring_id")
        tittel = _tekst(k, "tittel", 160)
        tekst = _tekst(k, "tekst", 1200)
        hva = _tekst(k, "hva_gjore", 600)
        navn = _tekst(k, "kilde_navn", 80)
        url = _tekst(k, "kilde_url", 500)
        if not tittel:
            return feil("tittel")
        if not tekst:
            return feil("tekst")
        if hva is None:
            return feil("hva_gjore")
        if not navn or not url or not _URL.match(url):
            return feil("kilde")
        try:
            fra = datetime.date.fromisoformat(k.get("gjelder_fra"))
        except (TypeError, ValueError):
            return feil("gjelder_fra")
        former = k.get("orgformer", [])
        if not isinstance(former, list) or not all(
                isinstance(f, str) and _ORGFORM.match(f) for f in former):
            return feil("orgformer")
        koder = k.get("naeringskoder", [])
        if not isinstance(koder, list) or not all(
                isinstance(f, str) and _NAERING.match(f) for f in koder):
            return feil("naeringskoder")
        flagg = {}
        for f in ("krever_mva", "krever_ansatte", "publisert"):
            flagg[f] = k.get(f, False)
            if not isinstance(flagg[f], bool):
                return feil(f)
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_regelendring_sett("
                    "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (bid, eid, tittel, tekst, hva or None, fra, navn, url,
                     sorted(set(former)), sorted(set(koder)),
                     flagg["krever_mva"], flagg["krever_ansatte"],
                     flagg["publisert"]))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400)
        return _ok_lagret(conn, {"endringer": alle(conn)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def slett_endepunkt(tjeneste, request):
    """POST /v1/plattform/regelendringer/slett {endring_id} — bare utkast."""
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        try:
            eid = str(uuid.UUID(_kropp(request).get("endring_id")))
        except (TypeError, ValueError, AttributeError):
            return _feil("request_feilformet", rid, 400, detalj="endring_id")
        try:
            with conn.transaction():
                slettet = conn.execute(
                    "SELECT plattform_regelendring_slett(%s, %s)",
                    (bid, eid)).fetchone()[0]
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        if not slettet:
            return _feil("ikke_utkast", rid, 409)
        return _ok_lagret(conn, {"endringer": alle(conn)}, rid)
    return _med_conn(tjeneste, rid, kjor)
