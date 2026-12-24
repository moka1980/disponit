"""Maler (287) — firmaets egne brev og avtaler, med felt som fylles ut.

  GET  /v1/brevmaler                 (decisions:read)     malene
  POST /v1/brevmaler                 (bestilling:opprett) ny eller endret
  POST /v1/brevmaler/{id}/arkiver    (bestilling:opprett) arkiver / hent
                                                          fram igjen

FELTENE er det som står i {klammer} i teksten: «Hei {kunde}». De leses ut
HER, så siden og tjeneren aldri er uenige om hva et felt er.

UTFYLLINGEN LAGRES IKKE og kommer aldri hit: den skjer i nettleseren.
Derfor finnes det ingen dør for den.

TO FELT FYLLES AV SEG SELV i siden: {dato} (i dag) og {firma}
(firmanavnet, sendt med i svaret). Begge kan overskrives.
"""
from __future__ import annotations

import re
import uuid as uuidlib

import psycopg

from .hms import _doerfeil, _sti_uuid, _tekst

LESESCOPE = "decisions:read"
SKRIVESCOPE = "bestilling:opprett"
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:brevmaler:287")
MAKS_NAVN = 120
MAKS_TEKST = 20000
# Et felt: bokstaver, tall, mellomrom, bindestrek og understrek — høyst 40
# tegn. Alt annet i klammer er vanlig tekst og blir stående.
FELT = re.compile(r"\{([A-Za-zÆØÅæøå0-9][A-Za-zÆØÅæøå0-9 _-]{0,39})\}")


def felt_i(tekst: str) -> list[str]:
    """Feltene i teksten, i den rekkefølgen de først står. «{Kunde}» og
    «{kunde}» er ett felt: hun skal ikke fylle inn navnet to ganger."""
    sett, ut = set(), []
    for m in FELT.finditer(tekst):
        navn = " ".join(m.group(1).split())
        if navn.lower() not in sett:
            sett.add(navn.lower())
            ut.append(navn)
    return ut


def svar_for(conn, tenant: str) -> dict:
    maler = [{"mal_id": str(r[0]), "navn": r[1], "tekst": r[2],
              "felt": felt_i(r[2]), "arkivert": r[3],
              "endret": r[4].isoformat()}
             for r in conn.execute("SELECT * FROM brevmaler_liste(%s)",
                                   (tenant,)).fetchall()]
    firma = None
    try:
        with conn.transaction():
            f = conn.execute("SELECT navn FROM firma_hent(%s)",
                             (tenant,)).fetchone()
        if f:
            firma = f[0]
    except Exception:                                       # noqa: BLE001
        firma = None
    return {"maler": maler, "firma": firma, "sammendrag": {
        "maler": sum(1 for m in maler if not m["arkivert"]),
        "arkiverte": sum(1 for m in maler if m["arkivert"])}}


def les_endepunkt(tjeneste, request):
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = {**svar_for(conn, auth.tenant), "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


def _skriv(tjeneste, request, bygg):
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _krev_idem,
                                   _kropp, _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       SKRIVESCOPE)
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        try:
            ekstra = bygg(conn, tenant, bid, nokkel, kropp, rid)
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
    """POST /v1/brevmaler {navn, tekst, mal_id?}. Med `mal_id` er det en
    ENDRING av den malen; uten er det en ny, og id-en utledes av
    Idempotency-Key-en."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        if kropp.get("mal_id") is not None:
            try:
                mid = uuidlib.UUID(str(kropp["mal_id"]))
            except ValueError as e:
                raise _Avbrudd(_feil("request_feilformet", rid)) from e
            # En endring gjelder en mal som FINNES hos firmaet: en id
            # klienten fant på, skal ikke bli en ny mal.
            if not any(m["mal_id"] == str(mid)
                       for m in svar_for(conn, tenant)["maler"]):
                raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        else:
            mid = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        navn = _tekst(kropp, "navn", rid, MAKS_NAVN)
        # Teksten beholder linjeskift og innrykk slik hun skrev den.
        raa = kropp.get("tekst")
        if (not isinstance(raa, str) or not raa.strip()
                or len(raa) > MAKS_TEKST or "\x00" in raa):
            raise _Avbrudd(_feil("request_feilformet", rid, detalj="tekst"))
        ny = conn.execute(
            "SELECT brevmaler_lagre(%s,%s,%s,%s,%s)",
            (tenant, mid, navn, raa.replace("\r\n", "\n"), bid)).fetchone()[0]
        return {"mal_id": str(mid), "ny": bool(ny)}
    return _skriv(tjeneste, request, bygg)


def arkiver_endepunkt(tjeneste, request):
    """POST /v1/brevmaler/{id}/arkiver {arkivert} — ut av lista, eller
    fram igjen."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        mid = _sti_uuid(request, "mal_id", rid)
        arkivert = kropp.get("arkivert", True)
        if not isinstance(arkivert, bool):
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="arkivert"))
        fant = conn.execute(
            "SELECT brevmaler_arkiver(%s,%s,%s,%s)",
            (tenant, mid, arkivert, bid)).fetchone()[0]
        if not fant:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        return {"mal_id": str(mid), "arkivert": arkivert}
    return _skriv(tjeneste, request, bygg)
