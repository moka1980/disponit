"""Vaktene (261): nye firmaer og tilskudd — firmaets profil og treff, og
plattformeierens katalog over støtteordninger.

Hver vakt er sin egen TJENESTE med sitt eget prefiks (`/v1/firmavakt`,
`/v1/tilskuddsvakt`), så tjenestestyringen (256) stenger API-et for et
firma som ikke har den. Endepunktene er de samme; `VAKTER` sier hvilken
vakt en tjeneste er.

    GET  /v1/{tjeneste}          — profilen og treffene
    POST /v1/{tjeneste}/profil   — hva firmaet ser etter
    POST /v1/{tjeneste}/status   — lagre eller forkaste et treff
    GET  /v1/plattform/vakter    — kildene, og støtteordningene
    POST /v1/plattform/vakter/tilskudd[/slett]
"""
from __future__ import annotations

import re
import uuid as uuidlib

from starlette.requests import Request
from starlette.responses import Response

#: tjeneste (prefiks, meny, katalog) -> vakt (basen).
VAKTER = {"firmavakt": "nyefirma", "tilskuddsvakt": "tilskudd"}
STATUSER = ("ny", "lagret", "forkastet")
MAKS_PER_LISTE = 20
#: Ett kriterium: 2–60 tegn, uten linjeskift og uten jokertegn.
_ORD = re.compile(r"[^\x00-\x1f%_]{2,60}")
_NAERING = re.compile(r"[0-9]{1,2}(\.[0-9]{1,3})?")
_ID = re.compile(r"[A-Za-z0-9._:-]{1,120}")
_URL = re.compile(r"https://[^\s]{4,490}")


def _liste(verdi, monster) -> list[str] | None:
    """En ren liste, uten tomme og doble. None = feilformet."""
    if verdi is None:
        return []
    if not isinstance(verdi, list) or len(verdi) > MAKS_PER_LISTE:
        return None
    ut = []
    for v in verdi:
        if not isinstance(v, str):
            return None
        v = v.strip()
        if not v:
            continue
        if not monster.fullmatch(v):
            return None
        if v.lower() not in [x.lower() for x in ut]:
            ut.append(v)
    return ut


def svar_for(conn, tenant: str, vakt: str) -> dict:
    p = conn.execute("SELECT * FROM vakt_profil(%s,%s)",
                     (tenant, vakt)).fetchone()
    treff = [{"ekstern_id": r[0], "status": r[1], "funnet": r[2].isoformat(),
              "tittel": r[3], "tekst": r[4], "part": r[5], "sted": r[6],
              "naering": r[7], "dato": r[8].isoformat(),
              "frist": r[9].isoformat() if r[9] else None, "url": r[10]}
             for r in conn.execute("SELECT * FROM vakt_treff(%s,%s,%s)",
                                   (tenant, vakt, 200)).fetchall()]
    return {"vakt": vakt,
            "profil": None if p is None else {
                "sokeord": list(p[0]), "steder": list(p[1]),
                "naeringer": list(p[2]), "varsle": bool(p[3]),
                "endret": p[4].isoformat()},
            "treff": treff}


def les_endepunkt(tjeneste, request: Request, vakt: str) -> Response:
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = svar_for(conn, auth.tenant, vakt)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def profil_endepunkt(tjeneste, request: Request, vakt: str) -> Response:
    """POST …/profil {sokeord, steder, naeringer, varsle}. Minst ett
    kriterium: en tom profil ville truffet alt."""
    import psycopg

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        k = _kropp(request)
        ord_ = _liste(k.get("sokeord"), _ORD)
        steder = _liste(k.get("steder"), _ORD)
        naeringer = _liste(k.get("naeringer"), _NAERING)
        varsle = k.get("varsle", True)
        for navn, v in (("sokeord", ord_), ("steder", steder),
                        ("naeringer", naeringer)):
            if v is None:
                return _feil("request_feilformet", rid, 400, detalj=navn)
        if not isinstance(varsle, bool):
            return _feil("request_feilformet", rid, 400, detalj="varsle")
        if not (ord_ or steder or naeringer):
            return _feil("request_feilformet", rid, 400, detalj="tom_profil")
        try:
            with conn.transaction():
                nye = conn.execute(
                    "SELECT vakt_sett_profil(%s,%s,%s,%s,%s,%s,%s)",
                    (tenant, vakt, ord_, steder, naeringer, varsle,
                     f"bruker:{bid}")).fetchone()[0]
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400, detalj="tom_profil")
        return _ok_lagret(conn, {**svar_for(conn, tenant, vakt),
                                 "nye": int(nye)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def status_endepunkt(tjeneste, request: Request, vakt: str) -> Response:
    """POST …/status {ekstern_id, status}."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, _bid = _browserkontekst(tjeneste, request, conn, rid,
                                        "bestilling:opprett")
        k = _kropp(request)
        eid, status = k.get("ekstern_id"), k.get("status")
        if not isinstance(eid, str) or not _ID.fullmatch(eid):
            return _feil("request_feilformet", rid, 400, detalj="ekstern_id")
        if status not in STATUSER:
            return _feil("request_feilformet", rid, 400, detalj="status")
        fant = conn.execute("SELECT vakt_sett_status(%s,%s,%s,%s)",
                            (tenant, vakt, eid, status)).fetchone()[0]
        if not fant:
            conn.rollback()
            return _feil("ikke_funnet", rid, 404)
        return _ok_lagret(conn, svar_for(conn, tenant, vakt), rid)
    return _med_conn(tjeneste, rid, kjor)


# ---------------------------------------------------------------------------
# Plattformeieren
# ---------------------------------------------------------------------------

def plattformsvar(conn, bid: str) -> dict:
    return {
        "kilder": [{"vakt": r[0],
                    "sist_hentet": r[1].isoformat() if r[1] else None,
                    "sist_utfall": r[2], "sist_antall": r[3], "poster": r[4]}
                   for r in conn.execute(
                       "SELECT * FROM plattform_vaktkilder(%s)",
                       (bid,)).fetchall()],
        "tilskudd": [{"ekstern_id": r[0], "tittel": r[1], "tekst": r[2],
                      "part": r[3], "sted": r[4], "naering": r[5],
                      "frist": r[6].date().isoformat() if r[6] else None,
                      "url": r[7], "synlig": r[8]}
                     for r in conn.execute(
                         "SELECT * FROM plattform_vaktposter(%s,'tilskudd')",
                         (bid,)).fetchall()]}


def plattform_les_endepunkt(tjeneste, request: Request) -> Response:
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _feil, _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _leseauth(tjeneste, request, conn, rid)
        try:
            svar = {**plattformsvar(conn, bid), "request_id": rid}
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def tilskudd_sett_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/plattform/vakter/tilskudd — en støtteordning, ny eller
    endret. `synlig: false` er et utkast firmaene ikke ser."""
    from datetime import date, datetime, time, timezone

    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        eid = k.get("ekstern_id") or ("t-" + uuidlib.uuid4().hex[:16])
        if not isinstance(eid, str) or not _ID.fullmatch(eid):
            return _feil("request_feilformet", rid, 400, detalj="ekstern_id")

        def tekst(navn, maks, kreves=False):
            v = k.get(navn, "")
            if not isinstance(v, str) or len(v.strip()) > maks \
                    or (kreves and not v.strip()):
                return None
            return v.strip()
        tittel = tekst("tittel", 300, kreves=True)
        innhold, part = tekst("tekst", 4000), tekst("part", 300, kreves=True)
        sted, naering = tekst("sted", 200), tekst("naering", 200)
        url = tekst("url", 500, kreves=True)
        for navn, v in (("tittel", tittel), ("tekst", innhold),
                        ("part", part), ("sted", sted),
                        ("naering", naering), ("url", url)):
            if v is None:
                return _feil("request_feilformet", rid, 400, detalj=navn)
        if not _URL.fullmatch(url):
            return _feil("request_feilformet", rid, 400, detalj="url")
        if naering and not all(_NAERING.fullmatch(x.strip())
                               for x in naering.split(",")):
            return _feil("request_feilformet", rid, 400, detalj="naering")
        frist = None
        if k.get("frist"):
            try:
                frist = datetime.combine(date.fromisoformat(str(k["frist"])),
                                         time(23, 59), tzinfo=timezone.utc)
            except ValueError:
                return _feil("request_feilformet", rid, 400, detalj="frist")
        synlig = k.get("synlig", False)
        if not isinstance(synlig, bool):
            return _feil("request_feilformet", rid, 400, detalj="synlig")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_vaktpost_sett(%s,%s,%s,%s,%s,%s,%s,"
                    "%s,%s,%s)", (bid, eid, tittel, innhold, part, sted,
                                  naering, frist, url, synlig))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        return _ok_lagret(conn, plattformsvar(conn, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def tilskudd_slett_endepunkt(tjeneste, request: Request) -> Response:
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        eid = _kropp(request).get("ekstern_id")
        if not isinstance(eid, str) or not _ID.fullmatch(eid):
            return _feil("request_feilformet", rid, 400, detalj="ekstern_id")
        try:
            with conn.transaction():
                conn.execute("SELECT plattform_vaktpost_slett(%s,%s)",
                             (bid, eid))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        return _ok_lagret(conn, plattformsvar(conn, bid), rid)
    return _med_conn(tjeneste, rid, kjor)
