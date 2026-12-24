"""Møter og referat (286) — hvem gjør hva innen når.

  GET  /v1/moter                     (decisions:read)     referatene og
                                                          oppgavene
  POST /v1/moter                     (bestilling:opprett) nytt referat med
                                                          oppgaver
  POST /v1/moter/{id}/oppgave        (bestilling:opprett) en oppgave er
                                                          gjort, eller ikke

ALLE ANSATTE LESER REFERATENE (`decisions:read`): et referat ingen får
lese, er et møte som må holdes en gang til. Bare den som kan bestille,
skriver.

ET REFERAT ENDRES IKKE etter at det er skrevet — det er poenget med et
referat. Oppgavene kan krysses av (og angres).

VARSLENE er vanlige frister i Frister (M-21), én per oppgave SOM HAR EN
FRIST, eid av den som skrev referatet. De kvitteres ut når oppgaven er
gjort. Savepoints: en feil der tar aldri med seg referatet.
"""
from __future__ import annotations

import datetime
import json
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .hms import _dato, _doerfeil, _heltall, _sti_uuid, _tekst, _tekst_valgfri

LESESCOPE = "decisions:read"
SKRIVESCOPE = "bestilling:opprett"
OSLO = ZoneInfo("Europe/Oslo")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:moter:286")
FRISTKILDE = "Møtereferat i Disponit"
MAKS_OPPGAVER = 50


def svar_for(conn, tenant: str) -> dict:
    moter = []
    for r in conn.execute("SELECT * FROM moter_liste(%s,%s)",
                          (tenant, 100)).fetchall():
        oppgaver = r[5] if isinstance(r[5], list) else json.loads(r[5])
        moter.append({"mote_id": str(r[0]), "dato": r[1].isoformat(),
                      "tittel": r[2], "deltakere": r[3], "referat": r[4],
                      "oppgaver": oppgaver})
    # OPPGAVENE SOM GJENSTÅR, på tvers av møtene: de med frist først,
    # nærmeste frist øverst.
    apne = [{**o, "mote_id": m["mote_id"], "mote": m["tittel"],
             "mote_dato": m["dato"]}
            for m in moter for o in m["oppgaver"] if not o["ferdig_dato"]]
    apne.sort(key=lambda o: (o["frist"] is None, o["frist"] or "",
                             o["mote_dato"], o["nr"]))
    return {"moter": moter, "apne": apne, "sammendrag": {
        "moter": len(moter), "apne": len(apne),
        "over_fristen": sum(1 for o in apne
                            if o["dogn_til_frist"] is not None
                            and o["dogn_til_frist"] < 0)}}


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


def _pid(tenant: str, mote_id, nr: int) -> uuidlib.UUID:
    return uuidlib.uuid5(_NS, f"{tenant}\x1f{mote_id}\x1f{nr}")


def _skriv(tjeneste, request, bygg):
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       SKRIVESCOPE)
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


def _oppgaver(kropp, rid) -> list[dict]:
    """[{hva, hvem?, frist?}] -> ren form. En oppgave uten frist er lov:
    da står den på lista, men gir ikke varsel."""
    from .policyadmin_http import _Avbrudd, _feil
    raa = kropp.get("oppgaver", [])
    if not isinstance(raa, list) or len(raa) > MAKS_OPPGAVER:
        raise _Avbrudd(_feil("request_feilformet", rid, detalj="oppgaver"))
    ut = []
    for o in raa:
        if not isinstance(o, dict):
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="oppgaver"))
        hva = _tekst(o, "hva", rid, 300)
        hvem = _tekst_valgfri(o, "hvem", rid, 120) or ""
        frist = _dato(o, "frist", rid) if o.get("frist") else None
        ut.append({"hva": hva, "hvem": hvem, "frist": frist})
    return ut


def ny_endepunkt(tjeneste, request):
    """POST /v1/moter {dato, tittel, deltakere?, referat?, oppgaver?}."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        dato = _dato(kropp, "dato", rid)
        tittel = _tekst(kropp, "tittel", rid, 200)
        deltakere = _tekst_valgfri(kropp, "deltakere", rid, 500)
        referat = _tekst_valgfri(kropp, "referat", rid, 8000)
        oppgaver = _oppgaver(kropp, rid)
        if not referat and not oppgaver:
            # Et møte uten referat og uten oppgaver er ingenting å lagre.
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="referat"))
        mid = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        ny = conn.execute(
            "SELECT moter_ny(%s,%s,%s,%s,%s,%s,%s::jsonb,%s)",
            (tenant, mid, dato, tittel, deltakere, referat,
             json.dumps(oppgaver), bid)).fetchone()[0]
        paaminnelse = True
        if ny:
            for nr, o in enumerate(oppgaver, 1):
                if not o["frist"]:
                    continue
                tittel_frist = o["hva"] + (f" – {o['hvem']}" if o["hvem"]
                                           else "")
                paaminnelse = _i_frister(
                    conn,
                    "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tenant, _pid(tenant, mid, nr), tittel_frist[:300], bid,
                     FRISTKILDE,
                     datetime.datetime.combine(
                         datetime.date.fromisoformat(o["frist"]),
                         datetime.time(23, 59), tzinfo=OSLO),
                     "engang", None, bid)) and paaminnelse
        return {"mote_id": str(mid), "ny": bool(ny),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, bygg)


def oppgave_endepunkt(tjeneste, request):
    """POST /v1/moter/{id}/oppgave {nr, ferdig} — en oppgave er gjort.
    Kan angres; fristen i Frister kommer da ikke tilbake (den er
    kvittert), men oppgaven står åpen på lista igjen."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        mid = _sti_uuid(request, "mote_id", rid)
        nr = _heltall(kropp, "nr", rid, 1, MAKS_OPPGAVER)
        ferdig = kropp.get("ferdig", True)
        if not isinstance(ferdig, bool):
            raise _Avbrudd(_feil("request_feilformet", rid, detalj="ferdig"))
        fant = conn.execute(
            "SELECT moter_oppgave(%s,%s,%s,%s,%s)",
            (tenant, mid, nr, ferdig, bid)).fetchone()[0]
        if not fant:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        if ferdig:
            _i_frister(conn, "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                       (tenant, _pid(tenant, mid, nr), "Oppgaven er gjort",
                        bid))
        return {"mote_id": str(mid), "nr": nr, "ferdig": ferdig}
    return _skriv(tjeneste, request, bygg)
