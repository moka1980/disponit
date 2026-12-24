"""Beredskapslista (280) — hvem firmaet ringer når noe går galt.

  GET  /v1/beredskap                  (decisions:read)   lista og når den
                                                         sist ble sett over
  POST /v1/beredskap                  (bestilling:opprett)  nytt punkt, eller
                                                         rett et som finnes
  POST /v1/beredskap/{punkt_id}/slett (bestilling:opprett)
  POST /v1/beredskap/gjennomgang      (bestilling:opprett)  «vi har sett
                                                         over lista»

ALLE ANSATTE KAN LESE LISTA (`decisions:read`): den som står alene på
jobb når strømmen går, er den som trenger nummeret. Bare den som kan
bestille, endrer den.

PÅMINNELSEN om å se over lista er en vanlig, årlig frist i Frister
(M-21), med den som så over som eier — samme form som risikovurderingen
(275). Den legges inn første gang lista sees over, og kvitteres ut hver
gang etterpå. Går det feil, er gjennomgangen likevel lagret: svaret sier
om påminnelsen står (`paaminnelse`).
"""
from __future__ import annotations

import datetime
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .hms import _dato, _doerfeil, _sti_uuid, _tekst, _tekst_valgfri

_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:beredskap:280")
OSLO = ZoneInfo("Europe/Oslo")
FRISTTITTEL = "Se over beredskapslista"
FRISTKILDE = "Beredskapslista i Disponit"
#: Lista skal sees over en gang i året; siden sier ifra når det er gått
#: lenger.
DOGN_MELLOM = 365


def svar_for(conn, tenant: str) -> dict:
    punkter = [{"punkt_id": str(r[0]), "hendelse": r[1], "kontakt": r[2],
                "telefon": r[3], "tiltak": r[4],
                "endret": r[5].isoformat()}
               for r in conn.execute("SELECT * FROM beredskap_punkter(%s)",
                                     (tenant,)).fetchall()]
    gj = [{"gjennomgang_id": str(r[0]), "dato": r[1].isoformat(),
           "notat": r[2]}
          for r in conn.execute(
              "SELECT * FROM beredskap_gjennomganger(%s)",
              (tenant,)).fetchall()]
    idag = datetime.datetime.now(OSLO).date()
    siden = ((idag - datetime.date.fromisoformat(gj[0]["dato"])).days
             if gj else None)
    firma = None
    try:
        with conn.transaction():
            f = conn.execute("SELECT navn FROM firma_hent(%s)",
                             (tenant,)).fetchone()
        if f:
            firma = f[0]
    except Exception:                                       # noqa: BLE001
        firma = None
    return {"punkter": punkter, "gjennomganger": gj, "firma": firma,
            "sammendrag": {
                "punkter": len(punkter), "dogn_siden_gjennomgang": siden,
                # Aldri sett over, eller mer enn et år siden — men bare
                # når det finnes en liste å se over.
                "boer_sees_over": bool(punkter) and (
                    siden is None or siden > DOGN_MELLOM)}}


def les_endepunkt(tjeneste, request):
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = svar_for(conn, auth.tenant)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def _skriv(tjeneste, request, bygg):
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        try:
            ekstra = bygg(conn, tenant, bid, nokkel, kropp, rid)
        except (psycopg.errors.InvalidDatetimeFormat,
                psycopg.errors.DatetimeFieldOverflow) as e:
            raise _Avbrudd(_feil("request_feilformet", rid)) from e
        except psycopg.errors.ObjectNotInPrerequisiteState as e:
            raise _Avbrudd(_feil("beredskap_tom_liste", rid, 409)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        svar = {**svar_for(conn, tenant), **ekstra}
        conn.commit()
        return _ok(svar, rid)
    return _med_conn(tjeneste, rid, kjor)


def lagre_endepunkt(tjeneste, request):
    """POST /v1/beredskap. Med `punkt_id` er det en ENDRING av det punktet;
    uten er det et nytt, og id-en utledes av Idempotency-Key-en."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        if kropp.get("punkt_id") is not None:
            try:
                pid = uuidlib.UUID(str(kropp["punkt_id"]))
            except ValueError as e:
                raise _Avbrudd(_feil("request_feilformet", rid)) from e
            # En endring gjelder et punkt som FINNES hos firmaet: en id
            # klienten fant på, skal ikke bli et nytt punkt.
            if not any(p["punkt_id"] == str(pid)
                       for p in svar_for(conn, tenant)["punkter"]):
                raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        else:
            pid = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        hendelse = _tekst(kropp, "hendelse", rid, 120)
        kontakt = _tekst(kropp, "kontakt", rid, 200)
        telefon = _tekst_valgfri(kropp, "telefon", rid, 40)
        tiltak = _tekst_valgfri(kropp, "tiltak", rid, 600)
        ny = conn.execute(
            "SELECT beredskap_lagre(%s,%s,%s,%s,%s,%s,%s)",
            (tenant, pid, hendelse, kontakt, telefon, tiltak,
             bid)).fetchone()[0]
        return {"punkt_id": str(pid), "ny": bool(ny)}
    return _skriv(tjeneste, request, bygg)


def slett_endepunkt(tjeneste, request):
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        pid = _sti_uuid(request, "punkt_id", rid)
        fant = conn.execute("SELECT beredskap_slett(%s,%s)",
                            (tenant, pid)).fetchone()[0]
        if not fant:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        return {"punkt_id": str(pid)}
    return _skriv(tjeneste, request, bygg)


def _paaminnelse(conn, tenant: str, bid: str, dato: str) -> bool:
    """Den årlige fristen i Frister. -> om den står der etterpå.

    Første gang: en ny, årlig frist ett år etter gjennomgangen. Senere:
    fristen kvitteres ut, og M-21 ruller den til neste år. Begge deler i
    et savepoint — en feil her skal ikke ta med seg gjennomgangen.
    (275-formen, ordrett.)
    """
    pid = uuidlib.uuid5(_NS, f"{tenant}\x1fgjennomgang")
    d = datetime.date.fromisoformat(dato)
    try:
        neste = d.replace(year=d.year + 1)
    except ValueError:                       # 29. februar
        neste = d.replace(year=d.year + 1, day=28)
    frist_ts = datetime.datetime.combine(neste, datetime.time(23, 59),
                                         tzinfo=OSLO)
    try:
        with conn.transaction():
            conn.execute(
                "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                (tenant, pid, f"Sett over {dato}", bid))
        return True
    except psycopg.Error:
        pass
    try:
        with conn.transaction():
            conn.execute(
                "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (tenant, pid, FRISTTITTEL, bid, FRISTKILDE, frist_ts,
                 "aarlig", None, bid))
        return True
    except psycopg.Error:
        return False


def gjennomgang_endepunkt(tjeneste, request):
    """POST /v1/beredskap/gjennomgang {dato, notat?} — «vi har sett over
    lista». Raden kan ikke endres etterpå."""
    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        dato = _dato(kropp, "dato", rid)
        notat = _tekst_valgfri(kropp, "notat", rid, 600)
        gid = uuidlib.uuid5(_NS, f"{tenant}\x1fg\x1f{nokkel}")
        ny = conn.execute(
            "SELECT beredskap_gjennomgang_ny(%s,%s,%s,%s,%s)",
            (tenant, gid, dato, notat, bid)).fetchone()[0]
        # Bare en NY gjennomgang rører fristen: et gjentatt kall med
        # samme nøkkel skal ikke kvittere ut neste års frist også.
        paaminnelse = _paaminnelse(conn, tenant, bid, str(dato)) if ny \
            else True
        return {"gjennomgang_id": str(gid), "ny": bool(ny),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, bygg)
