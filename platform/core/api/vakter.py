"""Vaktene (261–265): nye firmaer, tilskudd, anbud og innsyn — firmaets
profil og treff, og plattformeierens kilder og egne støtteordninger.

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
VAKTER = {"firmavakt": "nyefirma", "tilskuddsvakt": "tilskudd",
          "anbudsvakt": "anbud", "innsynsvakt": "innsyn"}
#: Kildene eieren kan legge inn en nøkkel for.
MED_NOKKEL = ("anbud",)
#: Fylkene et anbud eller en støtteordning kan gjelde (Doffin oppgir
#: NUTS 3, se `plan/vaktkilder.py`; Støtteregisteret fylkesnummer, se
#: `drift/vakter.py`). Kunden krysser av i denne lista.
FYLKER = ("Agder", "Akershus", "Buskerud", "Finnmark", "Innlandet",
          "Møre og Romsdal", "Nordland", "Oslo", "Rogaland", "Telemark",
          "Troms", "Trøndelag", "Vestfold", "Vestland", "Østfold")
#: Vaktene der «sted» er et fylke fra lista, ikke fritekst.
MED_FYLKER = ("anbud", "tilskudd")
#: Støtteregisterets poster. Eieren skriver ikke over dem.
REGISTERPREFIKS = "sr-"
STATUSER = ("ny", "lagret", "forkastet")
MAKS_PER_LISTE = 20
#: Ett kriterium: 2–60 tegn, uten linjeskift og uten jokertegn.
_ORD = re.compile(r"[^\x00-\x1f%_]{2,60}")
_NAERING = re.compile(r"[0-9]{1,2}(\.[0-9]{1,3})?")
#: For anbud er «bransje» CPV-koder: de første 2–8 sifrene.
_CPV = re.compile(r"[0-9]{2,8}")
_NOKKEL = re.compile(r"[\x21-\x7e]{16,200}")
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


def ordet_treffer(ordet: str, tekst_smaa: str) -> bool:
    """Samme regel som basens `vakt_passer` (268): et kort ord (høyst to
    tegn, bare bokstaver og tall) må stå som et HELT ord — «it» skal ikke
    treffe «aktivitet». Lengre ord er delstrenger («rør» i «rørlegger»)."""
    o = ordet.lower()
    if len(o) <= 2 and o.isalnum():
        return o in re.split(r"[\W_]+", tekst_smaa)
    return o in tekst_smaa


def svar_for(conn, tenant: str, vakt: str) -> dict:
    p = conn.execute("SELECT * FROM vakt_profil(%s,%s)",
                     (tenant, vakt)).fetchone()
    treff = [{"ekstern_id": r[0], "status": r[1], "funnet": r[2].isoformat(),
              "tittel": r[3], "tekst": r[4], "part": r[5], "sted": r[6],
              "naering": r[7], "dato": r[8].isoformat(),
              "frist": r[9].isoformat() if r[9] else None, "url": r[10]}
             for r in conn.execute("SELECT * FROM vakt_treff(%s,%s,%s)",
                                   (tenant, vakt, 200)).fetchall()]
    svar = {"vakt": vakt,
            "profil": None if p is None else {
                "sokeord": list(p[0]), "steder": list(p[1]),
                "naeringer": list(p[2]), "varsle": bool(p[3]),
                "endret": p[4].isoformat()},
            "treff": treff}
    # TREFF PER ORD (hentet fra Gradivon, eier 4/12: «1 og 2»). Et ord som
    # gir null, er nesten alltid et ord som bør byttes — «oslo it firma»
    # ga ingenting, «driftsavtale» tjue — men uten tallet ser firmaet bare
    # at lista er kort. Regnet av treffene firmaet faktisk har (alle
    # kriteriene er alt brukt), med samme regel som basen: delstreng uten
    # hensyn til store og små bokstaver. Forkastede er ikke med.
    if p is not None and p[0]:
        hoy = [f"{x['tittel']} {x['tekst']} {x['part']}".lower()
               for x in treff]
        svar["per_ord"] = [
            {"ord": o, "antall": sum(1 for h in hoy if ordet_treffer(o, h))}
            for o in p[0]]
    # Flaten tegner avkryssingene av lista serveren regner mot.
    if vakt in MED_FYLKER:
        svar["fylker"] = list(FYLKER)
    return svar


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
        naeringer = _liste(k.get("naeringer"),
                           _CPV if vakt == "anbud" else _NAERING)
        # Anbud og tilskudd: «sted» er et FYLKE fra lista. Fritekst ville
        # latt henne lagre «Tromsø» og aldri få et treff, uten at noe sa
        # hvorfor.
        if vakt in MED_FYLKER and steder is not None:
            kjent = {f.lower(): f for f in FYLKER}
            steder = ([kjent[x.lower()] for x in steder]
                      if all(x.lower() in kjent for x in steder) else None)
        varsle = k.get("varsle", True)
        for navn, v in (("sokeord", ord_), ("steder", steder),
                        ("naeringer", naeringer)):
            if v is None:
                return _feil("request_feilformet", rid, 400, detalj=navn)
        if not isinstance(varsle, bool):
            return _feil("request_feilformet", rid, 400, detalj="varsle")
        if not (ord_ or steder or naeringer):
            return _feil("request_feilformet", rid, 400, detalj="tom_profil")
        # Innsyn er SØKEDREVET: uten et ord finnes det ingenting å søke på.
        if vakt == "innsyn" and not ord_:
            return _feil("request_feilformet", rid, 400, detalj="sokeord")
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
                    "sist_utfall": r[2], "sist_antall": r[3], "poster": r[4],
                    "har_nokkel": bool(r[5]),
                    "trenger_nokkel": r[0] in MED_NOKKEL}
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
        if not isinstance(eid, str) or not _ID.fullmatch(eid) \
                or eid.startswith(REGISTERPREFIKS):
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
        if not isinstance(eid, str) or not _ID.fullmatch(eid) \
                or eid.startswith(REGISTERPREFIKS):
            return _feil("request_feilformet", rid, 400, detalj="ekstern_id")
        try:
            with conn.transaction():
                conn.execute("SELECT plattform_vaktpost_slett(%s,%s)",
                             (bid, eid))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        return _ok_lagret(conn, plattformsvar(conn, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def nokkel_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/plattform/vakter/nokkel {vakt, nokkel | fjern: true}.
    Nøkkelen krypteres her og kommer aldri ut igjen."""
    from . import ki as kimodul
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        vakt, nokkel = k.get("vakt"), k.get("nokkel")
        if vakt not in MED_NOKKEL:
            return _feil("request_feilformet", rid, 400, detalj="vakt")
        ct = nonce = None
        if k.get("fjern") is not True:
            if not isinstance(nokkel, str) \
                    or not _NOKKEL.fullmatch(nokkel.strip()):
                return _feil("request_feilformet", rid, 400, detalj="nokkel")
            ct, nonce = kimodul._krypter(f"vakt:{vakt}", nokkel.strip())
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_vaktkilde_nokkel_sett(%s,%s,%s,%s)",
                    (bid, vakt, ct, nonce))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        tjeneste.logg.hendelse("vaktkilde_nokkel_satt", rid, tenant,
                               art="drift", aktor=f"bruker:{bid}", vakt=vakt,
                               fjernet=ct is None)
        return _ok_lagret(conn, plattformsvar(conn, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def _prov_anbud(nokkel: str) -> int:
    """Testsnittet: ett lite kall mot Doffin. -> antall kunngjøringer."""
    from datetime import date, timedelta

    from plan import vaktkilder
    return len(vaktkilder.hent_anbud(
        nokkel, date.today() - timedelta(days=3), sider=1, per_side=5,
        pause_s=0.0))


def test_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/plattform/vakter/test {vakt} — virker nøkkelen?"""
    from plan.vaktkilder import Kildefeil

    from . import ki as kimodul
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        vakt = _kropp(request).get("vakt")
        if vakt not in MED_NOKKEL:
            return _feil("request_feilformet", rid, 400, detalj="vakt")
        try:
            rad = conn.execute(
                "SELECT * FROM plattform_vaktkilde_nokkel(%s,%s)",
                (bid, vakt)).fetchone()
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        if rad is None or rad[0] is None:
            return _ok_lagret(conn, {"ok": False, "kode": "ikke_satt_opp"},
                              rid)
        try:
            antall = _prov_anbud(
                kimodul._dekrypter(f"vakt:{vakt}", rad[0], rad[1]))
        except Kildefeil as e:
            return _ok_lagret(conn, {"ok": False, "kode": e.kode}, rid)
        return _ok_lagret(conn, {"ok": True, "antall": antall}, rid)
    return _med_conn(tjeneste, rid, kjor)
