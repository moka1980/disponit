"""KI-svarutkast (260): plattformeierens oppsett, firmaets samtykke og
selve forslaget.

    GET  /v1/plattform/ki            — leverandørene, uten nøklene
    POST /v1/plattform/ki            — modell, av/på, rekkefølge, ny nøkkel
    POST /v1/plattform/ki/test       — ett prøvekall mot én leverandør
    GET  /v1/firma/ki                — er det på, og hvem får innholdet
    POST /v1/firma/ki                — firmaet slår av eller på
    POST /v1/kundeservice/henvendelse/{id}/ki-utkast — forslaget

NØKKELEN. Den kommer inn én gang, krypteres her med plattformens KEK og
lagres. Ingen lesedør gir den ut igjen; flaten får bare `har_nokkel`. Den
dekrypteres i minnet for hvert kall og logges aldri.

SAMTYKKET. Kundens e-post er persondata og forlater huset. `ki_for_kall`
gir ingen leverandører til et firma som ikke har slått det på — da finnes
det ingen nøkkel å kalle med.

FORSLAGET LAGRES IKKE. Det går tilbake til den ansattes skrivefelt.
Utkastet som lagres og godkjennes, er hennes, gjennom M-17s egne dører.
"""
from __future__ import annotations

import os
import re

from starlette.requests import Request
from starlette.responses import Response

#: Forslag per firma per døgn. Vernet mot en løkke som brenner kreditten.
DAGSGRENSE = 100
_MODELL = re.compile(r"[A-Za-z0-9._:-]{1,80}")
_AAD = b"ki-nokkel:"
#: En API-nøkkel er én linje uten mellomrom. Alt annet er en feilliming.
_NOKKEL = re.compile(r"[\x21-\x7e]{16,400}")


def _krypter(leverandor: str, nokkel: str) -> tuple[bytes, bytes]:
    from db import kryptering
    nonce = os.urandom(12)
    return (kryptering._kek().encrypt(nonce, nokkel.encode("utf-8"),
                                      _AAD + leverandor.encode()), nonce)


def _dekrypter(leverandor: str, ct, nonce) -> str:
    from db import kryptering
    return kryptering._kek().decrypt(
        bytes(nonce), bytes(ct), _AAD + leverandor.encode()).decode("utf-8")


def leverandorene(conn, bid: str) -> list[dict]:
    from ki.leverandorer import FORSLAG, SVAR
    return [{"leverandor": r[0], "aktiv": r[1], "modell": r[2],
             "rekkefolge": r[3], "har_nokkel": r[4],
             "endret": r[5].isoformat(), "kall_30d": r[6], "feil_30d": r[7],
             "inn_30d": r[8], "ut_30d": r[9],
             "forslag": FORSLAG.get(r[0], [])}
            for r in conn.execute("SELECT * FROM plattform_ki(%s)",
                                  (bid,)).fetchall() if r[0] in SVAR]


def les_endepunkt(tjeneste, request: Request) -> Response:
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _feil, _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _leseauth(tjeneste, request, conn, rid)
        try:
            svar = {"leverandorer": leverandorene(conn, bid),
                    "dagsgrense": DAGSGRENSE, "request_id": rid}
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def sett_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/plattform/ki {leverandor, aktiv, modell, rekkefolge,
    [nokkel] | [fjern_nokkel: true]}.

    `nokkel` utelatt = behold den som står. Nøkkelen ekkoes aldri."""
    from ki.leverandorer import SVAR

    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        lev = k.get("leverandor")
        if not isinstance(lev, str) or lev not in SVAR:
            return _feil("request_feilformet", rid, 400, detalj="leverandor")
        try:
            if k.get("fjern_nokkel") is True:
                with conn.transaction():
                    conn.execute("SELECT plattform_ki_fjern_nokkel(%s,%s)",
                                 (bid, lev))
                tjeneste.logg.hendelse("ki_nokkel_fjernet", rid, _tenant,
                                       art="drift", aktor=f"bruker:{bid}",
                                       leverandor=lev)
                return _ok_lagret(
                    conn, {"leverandorer": leverandorene(conn, bid)}, rid)
            aktiv, modell = k.get("aktiv"), k.get("modell", "")
            rekke, nokkel = k.get("rekkefolge", 1), k.get("nokkel")
            if not isinstance(aktiv, bool):
                return _feil("request_feilformet", rid, 400, detalj="aktiv")
            if not isinstance(modell, str) or (
                    modell.strip() and not _MODELL.fullmatch(modell.strip())):
                return _feil("request_feilformet", rid, 400, detalj="modell")
            if not isinstance(rekke, int) or isinstance(rekke, bool) \
                    or not 1 <= rekke <= 9:
                return _feil("request_feilformet", rid, 400,
                             detalj="rekkefolge")
            ct = nonce = None
            if nokkel is not None:
                if not isinstance(nokkel, str) \
                        or not _NOKKEL.fullmatch(nokkel.strip()):
                    return _feil("request_feilformet", rid, 400,
                                 detalj="nokkel")
                ct, nonce = _krypter(lev, nokkel.strip())
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_ki_sett(%s,%s,%s,%s,%s,%s,%s)",
                    (bid, lev, aktiv, modell.strip(), rekke, ct, nonce))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        except psycopg.errors.CheckViolation:
            # På uten nøkkel eller modell: basens egen regel.
            return _feil("request_feilformet", rid, 400, detalj="aktiv")
        tjeneste.logg.hendelse("ki_leverandor_satt", rid, _tenant,
                               art="drift", aktor=f"bruker:{bid}",
                               leverandor=lev, aktiv=aktiv,
                               ny_nokkel=nokkel is not None)
        return _ok_lagret(conn, {"leverandorer": leverandorene(conn, bid)},
                          rid)
    return _med_conn(tjeneste, rid, kjor)


def _kall(leverandor: str, modell: str, nokkel: str, system: str,
          melding: str) -> dict:
    """Testsnittet: porten bytter denne ut, så ingen test ringer ut."""
    from ki.leverandorer import SVAR
    return SVAR[leverandor](nokkel, modell, system, melding)


def test_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/plattform/ki/test {leverandor} — ett lite prøvekall, så
    eieren ser at nøkkelen og modellen virker FØR noe slås på. Prøven
    sender ingen kundedata."""
    import time

    from ki.leverandorer import SVAR, KiFeil

    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        tenant, bid = _bid(tjeneste, request, conn, rid)
        lev = _kropp(request).get("leverandor")
        if not isinstance(lev, str) or lev not in SVAR:
            return _feil("request_feilformet", rid, 400, detalj="leverandor")
        try:
            rad = conn.execute("SELECT * FROM plattform_ki_for_test(%s,%s)",
                               (bid, lev)).fetchone()
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        if rad is None or rad[1] is None or not rad[0]:
            return _ok_lagret(conn, {"ok": False, "kode": "ikke_satt_opp"},
                              rid)
        modell = rad[0]
        nokkel = _dekrypter(lev, rad[1], rad[2])
        start = time.monotonic()
        ut = {"ok": True, "modell": modell}
        inn = utt = 0
        try:
            svar = _kall(lev, modell, nokkel,
                         "Du er en prøve av en tilkobling.",
                         "Svar med ett ord: OK")
            inn, utt = svar["inn"], svar["ut"]
            ut.update(modell=svar["modell"], svar=svar["tekst"][:80])
        except KiFeil as e:
            ut = {"ok": False, "kode": e.kode, "modell": modell}
        ut["ms"] = int((time.monotonic() - start) * 1000)
        conn.execute("SELECT ki_bokfor(%s,%s,%s,'test',%s,%s,%s)",
                     (tenant, lev, modell,
                      "ok" if ut["ok"] else ut["kode"], inn, utt))
        return _ok_lagret(conn, ut, rid)
    return _med_conn(tjeneste, rid, kjor)


# ---------------------------------------------------------------------------
# Firmaet
# ---------------------------------------------------------------------------

def firmaets(conn, tenant: str) -> dict:
    r = conn.execute("SELECT * FROM firma_ki_hent(%s)", (tenant,)).fetchone()
    return {"paa": bool(r[0]), "leverandorer": list(r[1] or ()),
            "i_dag": int(r[2]), "dagsgrense": DAGSGRENSE,
            # Er det noe å bruke? Uten en aktiv leverandør er svaret nei,
            # uansett hva firmaet har valgt.
            "tilgjengelig": bool(r[0]) and bool(r[1])}


def firma_les_endepunkt(tjeneste, request: Request) -> Response:
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        tenant, _bid = _leseauth(tjeneste, request, conn, rid)
        return kanonisk_json({**firmaets(conn, tenant), "request_id": rid},
                             200, {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def firma_sett_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/firma/ki {paa} — bare administratoren (`firma:avslutt`):
    å la kundenes e-post gå til en ekstern leverandør er firmaets egen
    avgjørelse, ikke en ansatts."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp, _med_conn,
                                   _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "firma:avslutt")
        paa = _kropp(request).get("paa")
        if not isinstance(paa, bool):
            return _feil("request_feilformet", rid, 400, detalj="paa")
        conn.execute("SELECT firma_ki_sett(%s,%s,%s)",
                     (tenant, paa, f"bruker:{bid}"))
        tjeneste.logg.hendelse("ki_samtykke_satt", rid, tenant, art="drift",
                               aktor=f"bruker:{bid}", paa=paa)
        return _ok_lagret(conn, firmaets(conn, tenant), rid)
    return _med_conn(tjeneste, rid, kjor)


# ---------------------------------------------------------------------------
# Forslaget
# ---------------------------------------------------------------------------

def utkast_endepunkt(tjeneste, request: Request) -> Response:
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/ki-utkast
    (`kundeservice:innhold` — den som ber om forslaget, må selv kunne
    lese henvendelsen).

    Leverandørene prøves i eierens rekkefølge; den første som svarer,
    vinner. Hvert forsøk bokføres. Svaret bærer hvilken modell som skrev.
    """
    import uuid as uuidlib

    import psycopg
    from ki import utkast as utkastmodul
    from ki.leverandorer import SVAR, KiFeil

    from . import kundeservice as ks
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _med_conn,
                                   _ok_lagret)
    rid = _rid(request)
    try:
        hid = uuidlib.UUID(str(request.path_params["henvendelse_id"]))
    except (KeyError, ValueError):
        return _feil("request_feilformet", rid, 400)

    def kjor(conn):
        from db import kryptering
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "kundeservice:innhold")
        status = firmaets(conn, tenant)
        if not status["paa"]:
            return _ok_lagret(conn, {"ok": False, "kode": "ikke_slaatt_paa"},
                              rid)
        if status["i_dag"] >= DAGSGRENSE:
            return _ok_lagret(conn, {"ok": False, "kode": "dagsgrense"}, rid)
        leverandorer = [r for r in conn.execute(
            "SELECT * FROM ki_for_kall(%s)", (tenant,)).fetchall()
            if r[0] in SVAR]
        if not leverandorer:
            return _ok_lagret(conn, {"ok": False, "kode": "ingen_leverandor"},
                              rid)
        try:
            rad = conn.execute("SELECT * FROM m17_hent_innhold(%s,%s)",
                               (tenant, hid)).fetchone()
        except psycopg.Error:
            conn.rollback()
            return _feil("ikke_funnet", rid, 404)
        if rad is None:
            return _feil("ikke_funnet", rid, 404)
        dek = kryptering.hent_dek(conn, tenant, rad[4])
        emne = kryptering.dekrypter(dek, rad[0], rad[1], tenant, rad[4])["t"]
        kropp = kryptering.dekrypter(dek, rad[2], rad[3], tenant, rad[4])["t"]
        if len(kropp) > utkastmodul.MAKS_HENVENDELSE:
            # Avvises med beskjed — aldri kuttet i stillhet.
            return _ok_lagret(conn, {"ok": False, "kode": "for_lang"}, rid)
        maler = ks.svarmaler_for(conn, tenant)["maler"]
        profil = conn.execute("SELECT * FROM m17_avsenderprofilen(%s)",
                              (tenant,)).fetchone()
        melding = utkastmodul.melding(
            str((profil[0] if profil else "") or ""),
            str((profil[2] if profil else "") or ""), maler, emne, kropp)
        sist = "ingen_leverandor"
        for lev, modell, ct, nonce in leverandorer:
            try:
                svar = _kall(lev, modell, _dekrypter(lev, ct, nonce),
                             utkastmodul.SYSTEM, melding)
            except KiFeil as e:
                sist = e.kode
                conn.execute(
                    "SELECT ki_bokfor(%s,%s,%s,'svarutkast',%s,0,0)",
                    (tenant, lev, modell, e.kode))
                continue
            conn.execute(
                "SELECT ki_bokfor(%s,%s,%s,'svarutkast','ok',%s,%s)",
                (tenant, lev, svar["modell"], svar["inn"], svar["ut"]))
            tjeneste.logg.hendelse("ki_utkast", rid, tenant, art="drift",
                                   aktor=f"bruker:{bid}", leverandor=lev,
                                   modell=svar["modell"])
            return _ok_lagret(conn, {
                "ok": True, "tekst": svar["tekst"][:ks.MAKS_UTKAST],
                "leverandor": lev, "modell": svar["modell"]}, rid)
        return _ok_lagret(conn, {"ok": False, "kode": sist}, rid)
    return _med_conn(tjeneste, rid, kjor)
