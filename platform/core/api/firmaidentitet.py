"""Firmaets navn og organisasjonsnummer — kundens egen side.

  GET  /v1/firma/identitet  (decisions:read)
  POST /v1/firma/identitet  (firma:avslutt)  {navn, orgnummer}

HVORFOR. Et firma kan registrere seg uten organisasjonsnummer (det er
valgfritt, og et firma under stiftelse har ikke noe). Etterpå fantes det
ingen vei inn for kunden: bare plattformeieren kunne rette raden. Da sto
utskriftene — fristrapporten, avvikene, risikovurderingen — uten
organisasjonsnummer for alltid, og et dokument som skal vises til
Arbeidstilsynet bør si hvem det gjelder.

Døra er `firma_oppdater` (190), som alltid har vært kundens egen: den
retter IDENTITETEN (navn og nummer), aldri statusen eller prøveperioden.
Bare administratoren skriver (`firma:avslutt`, som de andre valgene
firmaet tar for seg selv). MOD-11 måles av basen; her måles formen.
"""
from __future__ import annotations

import psycopg

MAKS_NAVN = 200


def identitet_for(conn, tenant: str) -> dict:
    """-> navnet og nummeret, eller `registrert: false` for en tenant uten
    rad i firmaregisteret (de eldste tenantene, 190)."""
    r = conn.execute("SELECT navn, orgnummer FROM firma_hent(%s)",
                     (tenant,)).fetchone()
    if not r:
        return {"registrert": False, "navn": None, "orgnummer": None}
    return {"registrert": True, "navn": r[0], "orgnummer": r[1]}


def les_endepunkt(tjeneste, request):
    """GET /v1/firma/identitet (decisions:read)."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = identitet_for(conn, auth.tenant)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def sett_endepunkt(tjeneste, request):
    """POST /v1/firma/identitet (firma:avslutt, idem)."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "firma:avslutt")
        _krev_idem(request, rid)
        k = _kropp(request)
        navn = k.get("navn")
        if not isinstance(navn, str) or not navn.strip() \
                or len(navn.strip()) > MAKS_NAVN:
            return _feil("request_feilformet", rid, 400, detalj="navn")
        org = k.get("orgnummer")
        if org is not None:
            if not isinstance(org, str):
                return _feil("request_feilformet", rid, 400,
                             detalj="orgnummer")
            org = "".join(org.split()) or None
        if org is not None and (len(org) != 9 or not org.isdigit()):
            return _feil("request_feilformet", rid, 400,
                         detalj="orgnummer er ni siffer")
        try:
            with conn.transaction():
                conn.execute("SELECT firma_oppdater(%s,%s,%s,%s)",
                             (tenant, navn.strip(), org, f"bruker:{bid}"))
        except psycopg.errors.CheckViolation:
            # Ni sifre som ikke er et organisasjonsnummer (kontrollsifferet).
            return _feil("request_feilformet", rid, 400,
                         detalj="orgnummer er ikke gyldig")
        except psycopg.errors.ForeignKeyViolation:
            # Tenanten har ingen rad i firmaregisteret.
            return _feil("ikke_funnet", rid, 404)
        tjeneste.logg.hendelse("firma_identitet_endret", rid, tenant,
                               art="drift", aktor=f"bruker:{bid}")
        return _ok_lagret(conn, identitet_for(conn, tenant), rid)
    return _med_conn(tjeneste, rid, kjor)
