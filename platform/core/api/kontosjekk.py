"""Kontosjekk (282) — kundens enkle side oppå kontoregisteret (M-42, 110).

Eier 25/12/2026, om Kontovakt: «Bygg enkel side» — firmaet fører inn at en
leverandør oppgir nytt kontonummer, får en kort sjekkliste (ring tilbake
på et nummer dere kjenner fra før), og noterer hvem som bekreftet.

INGEN NY BASE. Registeret finnes: det tar imot kontonummeret, regner
masken og hashen og KASTER nummeret, skriver et funn når en konto er
BYTTET, og nekter den som oppga kontoen å bekrefte den selv. Dette er
den enkle siden oppå det — samme forhold som Personvern har til M-30
(279) og Jobber til M-25 (281).

    GET  /v1/kontosjekk                       — leverandørene (okonomi:read)
    POST /v1/kontosjekk                       — «X oppgir dette kontonummeret»
    POST /v1/kontosjekk/{oppgave_id}/kontrollert — «vi har kontrollert det»

KONTONUMMERET KOMMER ALDRI UT IGJEN. Svaret bærer masken.

DET M-42 MANGLER FOR ET LITE FIRMA er påminnelsen: et nummer som ikke er
kontrollert, sto bare på siden. Hver ny konto får derfor en vanlig frist
i Frister (M-21) dagen etter — «kontroller kontonummeret før dere
betaler» — som kvitteres ut når kontrollen er ført. Tittelen bærer
leverandørens navn, aldri nummeret. Savepoint: en feil der tar ikke med
seg selve føringen.

DET SOM ER FORENKLET BORT: leverandøren trenger ingen egen referanse
(den utledes av navnet), og tersklene for ny kontroll er M-42s.
"""
from __future__ import annotations

import datetime
import re
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .kontovakt import (KANALER, MAKS_KONTO, MAKS_NAVN, MAKS_NOTAT, METODER,
                        _doerfeil, _sti_uuid, _tekst, _utled, _valg)
from .kontovakt import svar_for as _m42_svar

LESESCOPE = "okonomi:read"
SKRIVESCOPE = "bestilling:opprett"
OSLO = ZoneInfo("Europe/Oslo")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:kontosjekk:282")
FRISTKILDE = "Kontosjekk i Disponit"
#: Hvor mange leverandører som får den siste føringen sin med i svaret.
MAKS_MED_OPPGAVE = 200


def _siste_oppgave(conn, tenant: str, mottaker_id) -> dict | None:
    r = conn.execute("SELECT * FROM m42_kontohistorikken(%s,%s,%s)",
                     (tenant, mottaker_id, 1)).fetchone()
    if r is None:
        return None
    return {"oppgave_id": str(r[0]), "endret": bool(r[12])}


def svar_for(conn, tenant: str) -> dict:
    m42 = _m42_svar(conn, tenant)
    ut = []
    for i, m in enumerate(m42["mottakere"]):
        if not m["aktiv"]:
            continue
        har_konto = m["kontonummer_maske"] is not None
        kontrollert = m["verifisert_dato"] is not None
        siste = (_siste_oppgave(conn, tenant, m["mottaker_id"])
                 if har_konto and i < MAKS_MED_OPPGAVE else None)
        ut.append({
            "leverandor_id": m["mottaker_id"], "navn": m["navn"],
            "konto_maske": m["kontonummer_maske"],
            "oppgitt_av": m["oppgitt_av"], "kanal": m["oppgitt_kanal"],
            "oppgitt_dato": m["oppgitt_dato"],
            "oppgave_id": siste["oppgave_id"] if siste else None,
            # Kontoen er en ANNEN enn den leverandøren hadde før: det
            # sterkeste svindelsignalet som finnes.
            "byttet": bool(siste and siste["endret"]),
            "kontrollert": kontrollert,
            "kontrollert_av": m["verifisert_av"], "metode": m["metode"],
            "kontrollert_dato": m["verifisert_dato"]})
    # De som IKKE er kontrollert, står først.
    ut.sort(key=lambda x: (x["konto_maske"] is None or x["kontrollert"],
                           x["navn"].lower()))
    venter = [x for x in ut if x["konto_maske"] and not x["kontrollert"]]
    return {"leverandorer": ut, "sammendrag": {
        "leverandorer": len(ut), "ikke_kontrollert": len(venter),
        "byttet": sum(1 for x in venter if x["byttet"])}}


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


def _pid(tenant: str, oppgave_id) -> uuidlib.UUID:
    return uuidlib.uuid5(_NS, f"{tenant}\x1f{oppgave_id}")


def _ref(navn: str) -> str:
    """Leverandørens referanse i M-42, utledet av navnet: samme navn
    skrevet med andre store bokstaver eller mellomrom er samme leverandør."""
    return "ks-" + uuidlib.uuid5(
        _NS, re.sub(r"\s+", " ", navn.strip().lower())).hex[:20]


def _skriv(tjeneste, request, fn):
    """Rammen rundt hver skrivevei: økt + CSRF + scope + idempotensnøkkel,
    så `fn(conn, tenant, bid, kropp, rid, nokkel)` -> ekstra-svar. Dørenes
    dommer oversettes av M-42s egen tabell (`_doerfeil`)."""
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       SKRIVESCOPE)
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        try:
            ut = fn(conn, tenant, bid, kropp, rid, nokkel)
        except (psycopg.errors.InvalidDatetimeFormat,
                psycopg.errors.DatetimeFieldOverflow) as e:
            raise _Avbrudd(_feil("request_feilformet", rid)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise           # driftsfeil — rammen svarer db_utilgjengelig
            raise avbrudd from e
        return _ok_lagret(conn, {**svar_for(conn, tenant), **ut}, rid)
    return _med_conn(tjeneste, rid, kjor)


def _valgfri(kropp, felt: str, rid, maks: int, standard: str) -> str:
    return _tekst(kropp, felt, rid, maks) if kropp.get(felt) else standard


def oppgi_endepunkt(tjeneste, request):
    """POST /v1/kontosjekk {leverandor, kontonummer, kanal, oppgitt_av,
    notat?}. Leverandøren opprettes hvis navnet er nytt."""
    def fn(conn, tenant, bid, k, rid, nokkel):
        navn = _tekst(k, "leverandor", rid, MAKS_NAVN)
        konto = _tekst(k, "kontonummer", rid, MAKS_KONTO)
        kanal = _valg(k, "kanal", rid, KANALER)
        oppgitt_av = _tekst(k, "oppgitt_av", rid, MAKS_NAVN)
        notat = _valgfri(k, "notat", rid, MAKS_NOTAT,
                         "Ført inn i Kontosjekk.")
        ref = _ref(navn)
        mid = _utled("mottaker", tenant, "kontosjekk\x1f" + ref)
        finnes = conn.execute(
            "SELECT 1 FROM m42_mottakerne(%s,%s) WHERE mottaker_id = %s",
            (tenant, 1000, mid)).fetchone()
        if finnes is None:
            conn.execute("SELECT m42_registrer_mottaker(%s,%s,%s,%s,%s)",
                         (tenant, mid, ref, navn, bid))
        oid = _utled("oppgave", tenant, "kontosjekk\x1f" + nokkel)
        idag = datetime.datetime.now(OSLO).date()
        foer = _siste_oppgave(conn, tenant, mid)
        if foer is not None and foer["oppgave_id"] == str(oid):
            # SAMME TRYKK ÉN GANG TIL (tapt svar + nytt klikk): føringen
            # står alt. Døren ville svart med en nøkkelkonflikt — en
            # historikk som ER beviset, skal ikke få to like linjer.
            maske = conn.execute(
                "SELECT kontonummer_maske FROM m42_mottakerne(%s,%s)"
                " WHERE mottaker_id = %s", (tenant, 1000, mid)).fetchone()[0]
            return {"leverandor_id": str(mid), "oppgave_id": str(oid),
                    "konto_maske": maske, "ny": False, "paaminnelse": True}
        maske = conn.execute(
            "SELECT m42_oppgi_konto(%s,%s,%s,%s,%s,%s,%s::date,%s,%s)",
            (tenant, oid, mid, konto, oppgitt_av, kanal, idag.isoformat(),
             notat, bid)).fetchone()[0]
        frist = datetime.datetime.combine(
            idag + datetime.timedelta(days=1), datetime.time(23, 59),
            tzinfo=OSLO)
        paaminnelse = _i_frister(
            conn, "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, _pid(tenant, oid),
             f"Kontroller kontonummeret til {navn} før dere betaler"[:300],
             bid, FRISTKILDE, frist, "engang", None, bid))
        return {"leverandor_id": str(mid), "oppgave_id": str(oid),
                "konto_maske": maske, "ny": True,
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, fn)


def kontrollert_endepunkt(tjeneste, request):
    """POST /v1/kontosjekk/{oppgave_id}/kontrollert {metode, av, notat?}.
    Registeret nekter den som oppga kontoen å bekrefte den selv."""
    def fn(conn, tenant, bid, k, rid, nokkel):
        oid = _sti_uuid(request, "oppgave_id", rid)
        metode = _valg(k, "metode", rid, METODER)
        av = _tekst(k, "av", rid, MAKS_NAVN)
        notat = _valgfri(k, "notat", rid, MAKS_NOTAT,
                         "Kontrollert og ført inn i Kontosjekk.")
        vid = _utled("verifikasjon", tenant, "kontosjekk\x1f" + nokkel)
        idag = datetime.datetime.now(OSLO).date().isoformat()
        mid = conn.execute(
            "SELECT m42_verifiser_konto(%s,%s,%s,%s,%s,%s,%s::date,%s)",
            (tenant, vid, oid, metode, av, notat, idag, bid)).fetchone()[0]
        _i_frister(conn, "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                   (tenant, _pid(tenant, oid), "Kontonummeret er kontrollert",
                    bid))
        return {"leverandor_id": str(mid), "oppgave_id": str(oid)}
    return _skriv(tjeneste, request, fn)
