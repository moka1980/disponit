"""Ny ansatt (283) — sjekklista når noen begynner i firmaet.

  GET  /v1/ansatte                    (security:read)      de som er i gang,
                                                           med sjekklista
  POST /v1/ansatte                    (bestilling:opprett) ny ansatt →
                                                           sjekkliste med frister
  POST /v1/ansatte/{id}/steg          (bestilling:opprett) et steg er gjort,
                                                           eller likevel ikke
  POST /v1/ansatte/{id}/arkiver       (bestilling:opprett) lista er ferdig

BARE ADMINISTRATOREN SER LISTA (`security:read`): hvem som er ansatt og
når prøvetiden går ut, er personalopplysninger.

STEGENE OG FRISTENE STÅR HER (`sjekkliste`), ikke i basen og ikke i
flaten. Hvert steg sier hvilken regel det kommer av (`hjemmel`), så siden
kan vise det:

  * arbeidsavtale — skriftlig, snarest mulig og SENEST SJU DAGER etter at
    arbeidsforholdet begynte (arbeidsmiljøloven § 14-5, endret 1/7-2024).
  * forsikring — yrkesskadeforsikring fra første arbeidsdag
    (yrkesskadeforsikringsloven § 3).
  * opplaering — opplæring i sikkerhet og rutiner første arbeidsdag
    (arbeidsmiljøloven § 3-2).
  * a_melding — den ansatte meldes i a-meldingen, som leveres senest den
    5. i måneden etter (a-opplysningsloven). (Den gamle regelen «fredag
    uken etter» gjaldt Aa-registeret før a-ordningen og brukes IKKE.)
  * provetid — avklares to uker før prøvetiden går ut, så en eventuell
    oppsigelse rekker å bli gitt innen den (arbeidsmiljøloven § 15-6:
    høyst seks måneder).

VARSLENE er vanlige frister i Frister (M-21), én per steg, eid av den som
la inn den ansatte. De kvitteres ut når steget er gjort, og faller bort
når lista arkiveres. Savepoints: en feil der tar aldri med seg lista.
"""
from __future__ import annotations

import calendar
import datetime
import json
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .hms import _dato, _doerfeil, _sti_uuid, _tekst, _tekst_valgfri, _valg

LESESCOPE = "security:read"
SKRIVESCOPE = "bestilling:opprett"
OSLO = ZoneInfo("Europe/Oslo")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:ansatte:283")
FRISTKILDE = "Ny ansatt i Disponit"
KODER = ("arbeidsavtale", "forsikring", "opplaering", "a_melding",
         "provetid",
         # 284: når noen slutter.
         "sluttoppgjor", "sluttattest", "utstyr", "a_melding_slutt",
         "epost")
#: Det som står i Frister og i varselet, foran navnet.
FRISTTITTEL = {
    "arbeidsavtale": "Skriftlig arbeidsavtale",
    "forsikring": "Yrkesskadeforsikring",
    "opplaering": "Opplæring i sikkerhet og rutiner",
    "a_melding": "Med i a-meldingen",
    "provetid": "Avklar prøvetiden",
    "sluttoppgjor": "Lønn og feriepenger utbetalt",
    "sluttattest": "Sluttattest",
    "utstyr": "Nøkler, utstyr og tilganger",
    "a_melding_slutt": "Sluttdato i a-meldingen",
    "epost": "E-postkontoen avsluttet",
}
#: Dager etter siste arbeidsdag som e-postkontoen skal være avsluttet.
#: Regelen sier «innen rimelig tid» uten en fast frist — TRETTI DAGER ER
#: VÅRT VALG, og siden sier det.
EPOST_DAGER = 30
#: Dager før prøvetiden går ut som den skal være avklart.
PROVETID_VARSEL_DAGER = 14


def _pluss_mnd(d: datetime.date, n: int) -> datetime.date:
    """Samme dag n måneder senere; 31. januar + 1 måned er 28./29. februar."""
    aar, mnd = divmod(d.month - 1 + n, 12)
    aar += d.year
    mnd += 1
    return datetime.date(aar, mnd, min(d.day, calendar.monthrange(aar, mnd)[1]))


def sjekkliste(start: datetime.date, provetid_mnd: int) -> list[dict]:
    """Stegene for en som begynner `start`, i rekkefølge. Ren funksjon —
    porten måler datoene."""
    neste = _pluss_mnd(start.replace(day=1), 1)
    steg = [
        {"kode": "forsikring", "frist": start},
        {"kode": "opplaering", "frist": start},
        {"kode": "arbeidsavtale",
         "frist": start + datetime.timedelta(days=7)},
        {"kode": "a_melding", "frist": neste.replace(day=5)},
    ]
    if provetid_mnd > 0:
        steg.append({
            "kode": "provetid",
            "frist": _pluss_mnd(start, provetid_mnd)
            - datetime.timedelta(days=PROVETID_VARSEL_DAGER)})
    return steg


def sluttliste(slutt: datetime.date) -> list[dict]:
    """Stegene for en som har SISTE arbeidsdag `slutt` (284). Ren funksjon.

      * sluttoppgjor — lønn og alle opptjente feriepenger utbetales siste
        vanlige lønningsdag før fratreden (ferieloven § 11).
      * sluttattest — den som slutter, har krav på attest
        (arbeidsmiljøloven § 15-15).
      * utstyr — nøkler og utstyr tilbake, tilgangene stengt.
      * a_melding_slutt — sluttdatoen meldes i a-meldingen, som leveres
        senest den 5. i måneden etter.
      * epost — e-postkontoen avsluttes og det firmaet ikke trenger,
        slettes «innen rimelig tid»; vi setter tretti dager.
    """
    neste = _pluss_mnd(slutt.replace(day=1), 1)
    return [
        {"kode": "sluttoppgjor", "frist": slutt},
        {"kode": "sluttattest", "frist": slutt},
        {"kode": "utstyr", "frist": slutt},
        {"kode": "a_melding_slutt", "frist": neste.replace(day=5)},
        {"kode": "epost",
         "frist": slutt + datetime.timedelta(days=EPOST_DAGER)},
    ]


def svar_for(conn, tenant: str) -> dict:
    ansatte = []
    for r in conn.execute("SELECT * FROM ansatte_liste(%s)",
                          (tenant,)).fetchall():
        steg = r[6] if isinstance(r[6], list) else json.loads(r[6])
        ansatte.append({
            "ansatt_id": str(r[0]), "navn": r[1], "stilling": r[2],
            "startdato": r[3].isoformat(), "provetid_mnd": r[4],
            "provetid_slutt": (_pluss_mnd(r[3], r[4]).isoformat()
                               if r[4] else None),
            "aktiv": r[5] == "aktiv", "steg": steg,
            # 284: `start` (begynner) eller `slutt` (slutter). Datoen i
            # `startdato` er da siste arbeidsdag.
            "type": r[7] if len(r) > 7 else "start",
            "gjenstaar": sum(1 for s in steg if not s["ferdig_dato"])})
    aktive = [a for a in ansatte if a["aktiv"]]
    return {"ansatte": ansatte, "sammendrag": {
        "aktive": len(aktive),
        "gjenstaar": sum(a["gjenstaar"] for a in aktive),
        "over_fristen": sum(
            1 for a in aktive for s in a["steg"]
            if not s["ferdig_dato"] and s["dogn_til_frist"] is not None
            and s["dogn_til_frist"] < 0)}}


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


def _pid(tenant: str, ansatt_id, kode: str, runde: int = 0) -> uuidlib.UUID:
    """Fristens id i Frister. `runde` skiller en frist som er lagt inn på
    nytt etter at steget ble angret."""
    return uuidlib.uuid5(_NS, f"{tenant}\x1f{ansatt_id}\x1f{kode}\x1f{runde}")


def _frist_ts(d: datetime.date) -> datetime.datetime:
    return datetime.datetime.combine(d, datetime.time(23, 59), tzinfo=OSLO)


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
        except psycopg.errors.ObjectNotInPrerequisiteState as e:
            raise _Avbrudd(_feil("ansatte_arkivert", rid, 409)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        svar = {**svar_for(conn, tenant), **ekstra}
        conn.commit()
        return _ok(svar, rid)
    return _med_conn(tjeneste, rid, kjor)


def ny_endepunkt(tjeneste, request):
    """POST /v1/ansatte {navn, startdato, stilling?, provetid_mnd?,
    type?}. `type: "slutt"` (284) er en som slutter: `startdato` er da
    siste arbeidsdag, og prøvetiden spørres det ikke om."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        navn = _tekst(kropp, "navn", rid, 200)
        stilling = _tekst_valgfri(kropp, "stilling", rid, 200)
        start = datetime.date.fromisoformat(_dato(kropp, "startdato", rid))
        idag = datetime.datetime.now(OSLO).date()
        # Et år fram eller tilbake: sjekklista er for en som begynner NÅ,
        # ikke et personalarkiv.
        if abs((start - idag).days) > 366:
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="startdato"))
        mnd = kropp.get("provetid_mnd", 6)
        if isinstance(mnd, bool) or not isinstance(mnd, int) \
                or not 0 <= mnd <= 6:
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="provetid_mnd"))
        slutter = _valg({"t": kropp.get("type", "start")}, "t", rid,
                        ("start", "slutt")) == "slutt"
        aid = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        steg = sluttliste(start) if slutter else sjekkliste(start, mnd)
        stegjson = json.dumps([{"kode": s["kode"],
                                "frist": s["frist"].isoformat()}
                               for s in steg])
        if slutter:
            ny = conn.execute(
                "SELECT ansatte_slutt_ny(%s,%s,%s,%s,%s,%s::jsonb,%s)",
                (tenant, aid, navn, stilling, start, stegjson,
                 bid)).fetchone()[0]
        else:
            ny = conn.execute(
                "SELECT ansatte_ny(%s,%s,%s,%s,%s,%s,%s::jsonb,%s)",
                (tenant, aid, navn, stilling, start, mnd, stegjson,
                 bid)).fetchone()[0]
        paaminnelse = True
        if ny:
            for s in steg:
                paaminnelse = _i_frister(
                    conn,
                    "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tenant, _pid(tenant, aid, s["kode"]),
                     f"{FRISTTITTEL[s['kode']]} – {navn}"[:300], bid,
                     FRISTKILDE, _frist_ts(s["frist"]), "engang", None,
                     bid)) and paaminnelse
        return {"ansatt_id": str(aid), "ny": bool(ny),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, bygg)


def steg_endepunkt(tjeneste, request):
    """POST /v1/ansatte/{id}/steg {kode, ferdig} — et steg er gjort. Kan
    angres; fristen i Frister kommer da ikke tilbake (den er kvittert),
    men steget står åpent på lista igjen."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        aid = _sti_uuid(request, "ansatt_id", rid)
        kode = _valg(kropp, "kode", rid, KODER)
        ferdig = kropp.get("ferdig", True)
        if not isinstance(ferdig, bool):
            raise _Avbrudd(_feil("request_feilformet", rid, detalj="ferdig"))
        frist = conn.execute(
            "SELECT ansatte_steg(%s,%s,%s,%s,%s)",
            (tenant, aid, kode, ferdig, bid)).fetchone()[0]
        if frist is None:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        if ferdig:
            _i_frister(conn, "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                       (tenant, _pid(tenant, aid, kode), "Steget er gjort",
                        bid))
        return {"ansatt_id": str(aid), "kode": kode, "ferdig": ferdig}
    return _skriv(tjeneste, request, bygg)


def arkiver_endepunkt(tjeneste, request):
    """POST /v1/ansatte/{id}/arkiver — lista er ferdig. Frister som sto
    igjen, faller bort."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        aid = _sti_uuid(request, "ansatt_id", rid)
        fant = conn.execute("SELECT ansatte_arkiver(%s,%s)",
                            (tenant, aid)).fetchone()[0]
        if not fant:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        for kode in KODER:
            _i_frister(conn, "SELECT m21_marker_bortfalt(%s,%s,%s,%s)",
                       (tenant, _pid(tenant, aid, kode),
                        "Sjekklista er arkivert", bid))
        return {"ansatt_id": str(aid)}
    return _skriv(tjeneste, request, bygg)
