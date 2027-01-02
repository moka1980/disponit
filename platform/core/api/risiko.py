"""Risikovurdering og vernerunde (275).

Fire endepunkter. Lesing har hver ansatt — risikovurderingen skal være
kjent for dem den gjelder. Skriving er administratorens.

  GET  /v1/risiko                     (decisions:read)
  POST /v1/risiko                     (bestilling:opprett)  ny eller endret
  POST /v1/risiko/{id}/status         (bestilling:opprett)  utført/åpen/fjernet
  POST /v1/risiko/gjennomgang         (bestilling:opprett)  «vi har gått
                                                            gjennom det»

PÅMINNELSEN OM NESTE GJENNOMGANG er en vanlig, årlig frist i Frister
(M-21) med lederen som eier. Den legges inn første gang en gjennomgang
skrives, og kvitteres ut ved de neste — da ruller den ett år fram. Slår
det feil, er gjennomgangen likevel lagret: svaret sier om påminnelsen
kom på plass, og siden sier det videre.
"""
from __future__ import annotations

import datetime
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .hms import (_dato, _dato_valgfri, _doerfeil, _heltall, _sti_uuid,
                  _tekst, _tekst_valgfri, _valg)

_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:risiko:275")
OSLO = ZoneInfo("Europe/Oslo")
TYPER = ("gjennomgang", "vernerunde")
STATUSER = ("apen", "utfort", "fjernet")
FRISTTITTEL = "Gå gjennom risikovurderingen"
FRISTKILDE = "Risikovurdering i Disponit"



def _dogn_til(frist) -> int | None:
    """Dager til fristen, regnet fra dagen i OSLO. Basens `current_date`
    er UTC-dagen: i timen etter midnatt norsk tid lå tallet derfra én dag
    feil (målt 31/12: fem porter falt da CI gikk over midnatt)."""
    if frist is None:
        return None
    if not isinstance(frist, datetime.date):
        frist = datetime.date.fromisoformat(str(frist)[:10])
    return (frist - datetime.datetime.now(OSLO).date()).days

def _risikorad(r) -> dict:
    return {"risiko_id": str(r[0]), "omrade": r[1], "fare": r[2],
            "sannsynlighet": r[3], "konsekvens": r[4], "tiltak": r[5],
            "ansvarlig": r[6],
            "frist": r[7].isoformat() if r[7] else None,
            "status": r[8],
            "utfort_dato": r[9].isoformat() if r[9] else None,
            "dogn_til_frist": _dogn_til(r[7])}


def svar_for(conn, tenant: str) -> dict:
    gj = [{"gjennomgang_id": str(r[0]), "dato": r[1].isoformat(),
           "type": r[2], "deltakere": r[3], "notat": r[4],
           "dogn_siden": r[5]}
          for r in conn.execute("SELECT * FROM risiko_gjennomganger(%s)",
                                (tenant,)).fetchall()]
    firma = None
    try:
        with conn.transaction():
            f = conn.execute("SELECT navn, orgnummer FROM firma_hent(%s)",
                             (tenant,)).fetchone()
        if f:
            firma = {"navn": f[0], "orgnummer": f[1]}
    except Exception:                                       # noqa: BLE001
        firma = None
    return {"risikoer": [_risikorad(r) for r in conn.execute(
                "SELECT * FROM risiko_liste(%s)", (tenant,)).fetchall()],
            "gjennomganger": gj, "firma": firma}


def les_endepunkt(tjeneste, request):
    """GET /v1/risiko (decisions:read)."""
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
    """POST /v1/risiko (bestilling:opprett, idem).

    Med `risiko_id` er det en ENDRING av den raden; uten er det en ny,
    og id-en utledes av Idempotency-Key-en (et dobbelttrykk gir én rad).
    """
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        if kropp.get("risiko_id") is not None:
            try:
                rid_ = uuidlib.UUID(str(kropp["risiko_id"]))
            except ValueError as e:
                raise _Avbrudd(_feil("request_feilformet", rid)) from e
        else:
            rid_ = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        omrade = _tekst(kropp, "omrade", rid, 120)
        fare = _tekst(kropp, "fare", rid, 500)
        s = _heltall(kropp, "sannsynlighet", rid, 1, 3)
        k = _heltall(kropp, "konsekvens", rid, 1, 3)
        tiltak = _tekst_valgfri(kropp, "tiltak", rid, 2000)
        ansvarlig = _tekst_valgfri(kropp, "ansvarlig", rid, 120)
        frist = _dato_valgfri(kropp, "frist", rid)
        ny = conn.execute(
            "SELECT risiko_lagre(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, rid_, omrade, fare, s, k, tiltak, ansvarlig, frist,
             bid)).fetchone()[0]
        return {"risiko_id": str(rid_), "ny": bool(ny)}
    return _skriv(tjeneste, request, bygg)


def status_endepunkt(tjeneste, request):
    """POST /v1/risiko/{risiko_id}/status (bestilling:opprett, idem)."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        rid_ = _sti_uuid(request, "risiko_id", rid)
        status = _valg(kropp, "status", rid, STATUSER)
        dato = _dato_valgfri(kropp, "dato", rid)
        if status == "utfort" and dato is None:
            dato = datetime.datetime.now(OSLO).date().isoformat()
        fant = conn.execute(
            "SELECT risiko_sett_status(%s,%s,%s,%s,%s)",
            (tenant, rid_, status, dato if status == "utfort" else None,
             bid)).fetchone()[0]
        if not fant:
            raise _Avbrudd(_feil("ikke_funnet", rid))
        return {"risiko_id": str(rid_), "status": status}
    return _skriv(tjeneste, request, bygg)


def _paaminnelse(conn, tenant: str, bid: str, dato: str) -> bool:
    """Den årlige fristen i Frister. -> om den står der etterpå.

    Første gang: en ny, årlig frist ett år etter gjennomgangen. Senere:
    fristen kvitteres ut, og M-21 ruller den til neste år. Begge deler i
    et savepoint — en feil her skal ikke ta med seg gjennomgangen.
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
                (tenant, pid, f"Gjennomgått {dato}", bid))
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
    """POST /v1/risiko/gjennomgang (bestilling:opprett, idem).

    «Vi har gått gjennom risikovurderingen» — datoen, hvem som var med,
    og om det var en vernerunde. Raden kan ikke endres etterpå.
    """
    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        dato = _dato(kropp, "dato", rid)
        typ = _valg(kropp, "type", rid, TYPER)
        deltakere = _tekst(kropp, "deltakere", rid, 500)
        notat = _tekst_valgfri(kropp, "notat", rid, 2000)
        gid = uuidlib.uuid5(_NS, f"{tenant}\x1fg\x1f{nokkel}")
        ny = conn.execute(
            "SELECT risiko_gjennomgang_ny(%s,%s,%s,%s,%s,%s,%s)",
            (tenant, gid, dato, typ, deltakere, notat, bid)).fetchone()[0]
        # Bare en NY gjennomgang rører fristen: et gjentatt kall med
        # samme nøkkel skal ikke kvittere ut neste års frist også.
        paaminnelse = _paaminnelse(conn, tenant, bid, str(dato)) if ny \
            else True
        return {"gjennomgang_id": str(gid), "ny": bool(ny),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, bygg)
