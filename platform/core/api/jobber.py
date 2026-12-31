"""Jobber (281) — kundens enkle side oppå prosjektregisteret (M-25, 107).

Eier 25/12/2026, om Prosjekter og kontrakter: «Bygg enkel side» — firmaet
legger inn jobben (kunde, avtalt pris, frist) og milepælene, Disponit
varsler før hver frist og viser hva som er brukt mot avtalt pris.

INGEN NY BASE. Registeret finnes: det holder jobben, milepælene, timene og
kostnadene, og regner forbruket. Dette er den enkle siden oppå det — samme
forhold som Avtaler har til lisensregisteret (272) og Personvern til M-30
(279).

    GET  /v1/jobber                    — jobbene med milepælene (okonomi:read)
    POST /v1/jobber                    — ny jobb, med milepælene
    POST /v1/jobber/{id}/milepaeler    — skriv milepælene på nytt
    POST /v1/jobber/{id}/milepael      — «denne er ferdig»
    POST /v1/jobber/{id}/arbeid        — før timer og kostnad
    POST /v1/jobber/{id}/ferdig        — jobben er ferdig

DET M-25 MANGLER FOR ET LITE FIRMA er varselet: fristene sto bare på
siden. Jobbens frist og hver milepæl er derfor en vanlig frist i Frister
(M-21), eid av den som la inn jobben — varsel 30, 7 og 1 dag før, og når
den er oversittet. Fristen kvitteres ut når milepælen er ferdig, og
faller bort når den tas ut av planen eller jobben avsluttes. Alt dette
skjer i savepoints: en feil der tar aldri med seg jobben.

ORDENE ER KUNDENS. «Avtalt pris» er registerets `budsjett_ore` (det
jobben skal holde seg innenfor), «brukt» er `forbruk_ore`. Milepælene
bærer ingen beløp her: betalingsplanen er M-25s, og den enkle siden lover
ikke noe om fakturering.
"""
from __future__ import annotations

import datetime
import json
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .prosjekt import (MAKS_BESKRIVELSE, MAKS_MILEPAELER, MAKS_MINUTTER,
                       MAKS_NAVN, MAKS_REF, _doerfeil, _heltall, _ore,
                       _sti_uuid, _tekst, _utled, _valgfri_tekst)
from .prosjekt import svar_for as _m25_svar

LESESCOPE = "okonomi:read"
SKRIVESCOPE = "bestilling:opprett"
OSLO = ZoneInfo("Europe/Oslo")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:jobber:281")
FRISTKILDE = "Jobber i Disponit"
#: Hvor mange aktive jobber som får milepælene sine med i svaret.
MAKS_MED_MILEPAELER = 100



def _dogn_til(frist) -> int | None:
    """Dager til fristen, regnet fra dagen i OSLO. Basens `current_date`
    er UTC-dagen: i timen etter midnatt norsk tid lå tallet derfra én dag
    feil (målt 31/12: fem porter falt da CI gikk over midnatt)."""
    if frist is None:
        return None
    if not isinstance(frist, datetime.date):
        frist = datetime.date.fromisoformat(str(frist)[:10])
    return (frist - datetime.datetime.now(OSLO).date()).days

def _milepaeler(conn, tenant: str, jobb_id) -> list[dict]:
    return [{"nr": r[0], "navn": r[1], "frist": r[2].isoformat(),
             "ferdig": r[4].date().isoformat() if r[4] else None,
             "hva": r[6], "dogn_over_frist": r[7]}
            for r in conn.execute("SELECT * FROM m25_milepaelene(%s,%s)",
                                  (tenant, jobb_id)).fetchall()]


def svar_for(conn, tenant: str) -> dict:
    m25 = _m25_svar(conn, tenant)
    jobber = []
    med = 0
    for p in m25["prosjekter"]:
        aktiv = p["status"] == "aktiv"
        j = {"jobb_id": p["prosjekt_id"], "kunde": p["kunde_ref"],
             "navn": p["navn"], "avtalt_ore": p["budsjett_ore"],
             "brukt_ore": p["forbruk_ore"], "minutter": p["minutter"],
             "start": p["start"], "frist": p["planlagt_slutt"],
             "dogn_til_frist": _dogn_til(p["planlagt_slutt"]), "aktiv": aktiv,
             "milepaeler": []}
        if aktiv and med < MAKS_MED_MILEPAELER:
            med += 1
            j["milepaeler"] = _milepaeler(conn, tenant, p["prosjekt_id"])
        jobber.append(j)
    aktive = [j for j in jobber if j["aktiv"]]
    return {"jobber": jobber, "sammendrag": {
        "aktive": len(aktive),
        "over_fristen": sum(1 for j in aktive if j["dogn_til_frist"] < 0),
        "over_pris": sum(1 for j in aktive
                         if j["avtalt_ore"]
                         and j["brukt_ore"] > j["avtalt_ore"])}}


def les_endepunkt(tjeneste, request):
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = {**svar_for(conn, auth.tenant), "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


# ---------------------------------------------------------------------
# Fristene i Frister (M-21)
# ---------------------------------------------------------------------

def _i_frister(conn, sql: str, param) -> bool:
    """Ett kall mot en M-21-dør, i et savepoint. -> om det gikk."""
    try:
        with conn.transaction():
            conn.execute(sql, param)
        return True
    except psycopg.Error:
        return False


def _frist_ts(dato: str) -> datetime.datetime:
    return datetime.datetime.combine(datetime.date.fromisoformat(dato),
                                     datetime.time(23, 59), tzinfo=OSLO)


def _pid_jobb(tenant, jobb_id) -> uuidlib.UUID:
    return uuidlib.uuid5(_NS, f"{tenant}\x1f{jobb_id}\x1fjobb")


def _pid_milepael(tenant, jobb_id, m: dict) -> uuidlib.UUID:
    """Fristens id følger milepælens NAVN OG DATO: registeret nummererer
    på nytt når planen skrives om, så nummeret er ingen identitet. Endrer
    hun datoen, er det en ny frist — og den gamle faller bort."""
    return uuidlib.uuid5(
        _NS, f"{tenant}\x1f{jobb_id}\x1fm\x1f{m['navn']}\x1f{m['frist']}")


def _registrer_frist(conn, tenant, bid, pid, tittel: str, dato: str) -> bool:
    return _i_frister(
        conn, "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (tenant, pid, tittel[:300], bid, FRISTKILDE, _frist_ts(dato),
         "engang", None, bid))


def _synk_milepaeler(conn, tenant, bid, jobb_id, jobbnavn: str,
                     foer: list[dict]) -> bool:
    """Fristene følger planen: de som er tatt ut, faller bort; de nye
    legges inn. -> om alle de nye står i Frister."""
    naa = _milepaeler(conn, tenant, jobb_id)
    apne = lambda liste: {_pid_milepael(tenant, jobb_id, m): m   # noqa: E731
                          for m in liste if not m["ferdig"]}
    gamle, nye = apne(foer), apne(naa)
    for pid in gamle.keys() - nye.keys():
        _i_frister(conn, "SELECT m21_marker_bortfalt(%s,%s,%s,%s)",
                   (tenant, pid, "Milepælen er tatt ut av planen", bid))
    alt_ok = True
    for pid in nye.keys() - gamle.keys():
        m = nye[pid]
        alt_ok = _registrer_frist(
            conn, tenant, bid, pid, f"{m['navn']} – {jobbnavn}",
            m["frist"]) and alt_ok
    return alt_ok


# ---------------------------------------------------------------------
# Skriveveiene
# ---------------------------------------------------------------------

def _plan(kropp, rid, valgfri: bool) -> str | None:
    """[{navn, frist}] -> registerets betalingsplan, uten beløp."""
    from .policyadmin_http import _Avbrudd, _feil
    liste = kropp.get("milepaeler")
    if liste is None and valgfri:
        return None
    if not isinstance(liste, list) or len(liste) > MAKS_MILEPAELER \
            or (not liste and not valgfri):
        raise _Avbrudd(_feil("request_feilformet", rid, detalj="milepaeler"))
    if not liste:
        return None
    ut = []
    for m in liste:
        if not isinstance(m, dict) or not isinstance(m.get("navn"), str) \
                or not m["navn"].strip() or len(m["navn"]) > MAKS_NAVN \
                or not isinstance(m.get("frist"), str) \
                or not 8 <= len(m["frist"]) <= 32:
            raise _Avbrudd(_feil("request_feilformet", rid,
                                 detalj="milepaeler"))
        ut.append({"navn": m["navn"].strip(), "planlagt_dato": m["frist"],
                   "belop_ore": 0})
    if len({(m["navn"], m["planlagt_dato"]) for m in ut}) != len(ut):
        # To like milepæler ville delt frist i Frister.
        raise _Avbrudd(_feil("request_feilformet", rid, detalj="milepaeler"))
    return json.dumps(ut)


def _skriv(tjeneste, request, fn):
    """Rammen rundt hver skrivevei: økt + CSRF + scope + idempotensnøkkel,
    så `fn(conn, tenant, bid, kropp, rid, nokkel)` -> ekstra-svar. Dørenes
    dommer oversettes av M-25s egen tabell (`_doerfeil`)."""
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


def _jobben(conn, tenant, jobb_id, rid) -> dict:
    from .policyadmin_http import _Avbrudd, _feil
    j = next((p for p in _m25_svar(conn, tenant)["prosjekter"]
              if p["prosjekt_id"] == str(jobb_id)), None)
    if j is None:
        raise _Avbrudd(_feil("ikke_funnet", rid, 404))
    return j


def registrer_endepunkt(tjeneste, request):
    """POST /v1/jobber {kunde, navn, avtalt_ore, start?, frist,
    milepaeler?}."""
    def fn(conn, tenant, bid, k, rid, nokkel):
        kunde = _tekst(k, "kunde", rid, MAKS_REF).strip()
        navn = _tekst(k, "navn", rid, MAKS_NAVN).strip()
        avtalt = _ore(k, "avtalt_ore", rid)
        frist = _tekst(k, "frist", rid, 32)
        start = _valgfri_tekst(k, "start", rid, 32) \
            or datetime.datetime.now(OSLO).date().isoformat()
        plan = _plan(k, rid, valgfri=True)
        jid = _utled("prosjekt", tenant, "jobber\x1f" + nokkel)
        ny = conn.execute(
            "SELECT m25_registrer_prosjekt(%s,%s,%s,%s,%s,%s,"
            "       %s::date,%s::date,%s)",
            (tenant, jid, kunde, navn, None, avtalt, start, frist,
             bid)).fetchone()[0]
        paaminnelse = True
        if ny:
            if plan is not None:
                conn.execute(
                    "SELECT m25_sett_betalingsplan(%s,%s,%s::jsonb,%s)",
                    (tenant, jid, plan, bid))
            paaminnelse = _registrer_frist(
                conn, tenant, bid, _pid_jobb(tenant, jid),
                f"Ferdig: {navn} ({kunde})", frist)
            paaminnelse = _synk_milepaeler(conn, tenant, bid, jid, navn,
                                           []) and paaminnelse
        return {"jobb_id": str(jid), "ny": bool(ny),
                "paaminnelse": paaminnelse}
    return _skriv(tjeneste, request, fn)


def milepaeler_endepunkt(tjeneste, request):
    """POST /v1/jobber/{id}/milepaeler {milepaeler: [{navn, frist}]} —
    hele planen på nytt. De som alt er ferdige, står (registerets regel)."""
    def fn(conn, tenant, bid, k, rid, _nokkel):
        jid = _sti_uuid(request, "jobb_id", rid)
        plan = _plan(k, rid, valgfri=False)
        jobb = _jobben(conn, tenant, jid, rid)
        foer = _milepaeler(conn, tenant, jid)
        conn.execute("SELECT m25_sett_betalingsplan(%s,%s,%s::jsonb,%s)",
                     (tenant, jid, plan, bid))
        return {"jobb_id": str(jid),
                "paaminnelse": _synk_milepaeler(conn, tenant, bid, jid,
                                                jobb["navn"], foer)}
    return _skriv(tjeneste, request, fn)


def milepael_ferdig_endepunkt(tjeneste, request):
    """POST /v1/jobber/{id}/milepael {nr, hva} — «denne er ferdig».
    Registeret krever at det står HVA som ble gjort."""
    def fn(conn, tenant, bid, k, rid, _nokkel):
        jid = _sti_uuid(request, "jobb_id", rid)
        nr = _heltall(k, "nr", rid, 1, MAKS_MILEPAELER)
        hva = _tekst(k, "hva", rid, 500).strip()
        m = next((x for x in _milepaeler(conn, tenant, jid)
                  if x["nr"] == nr), None)
        conn.execute("SELECT m25_naa_milepael(%s,%s,%s,%s,%s)",
                     (tenant, jid, nr, hva, bid))
        if m is not None and not m["ferdig"]:
            _i_frister(conn, "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                       (tenant, _pid_milepael(tenant, jid, m),
                        "Milepælen er ferdig", bid))
        return {"jobb_id": str(jid), "nr": nr}
    return _skriv(tjeneste, request, fn)


def arbeid_endepunkt(tjeneste, request):
    """POST /v1/jobber/{id}/arbeid {dato, minutter, kostnad_ore, hva}."""
    def fn(conn, tenant, bid, k, rid, nokkel):
        jid = _sti_uuid(request, "jobb_id", rid)
        dato = _tekst(k, "dato", rid, 32)
        minutter = _heltall(k, "minutter", rid, 1, MAKS_MINUTTER)
        kostnad = _ore(k, "kostnad_ore", rid)
        hva = _tekst(k, "hva", rid, MAKS_BESKRIVELSE).strip()
        aid = _utled("arbeid", tenant, "jobber\x1f" + nokkel)
        ny = conn.execute(
            "SELECT m25_registrer_arbeid(%s,%s,%s,%s::date,%s,%s,%s,%s)",
            (tenant, aid, jid, dato, minutter, kostnad, hva,
             bid)).fetchone()[0]
        return {"jobb_id": str(jid), "ny": bool(ny)}
    return _skriv(tjeneste, request, fn)


def ferdig_endepunkt(tjeneste, request):
    """POST /v1/jobber/{id}/ferdig {merknad} — jobben er ferdig. Fristen
    kvitteres ut, og milepæler som sto igjen, faller bort."""
    def fn(conn, tenant, bid, k, rid, _nokkel):
        jid = _sti_uuid(request, "jobb_id", rid)
        merknad = _tekst(k, "merknad", rid, 2000).strip()
        foer = _milepaeler(conn, tenant, jid)
        conn.execute("SELECT m25_avslutt_prosjekt(%s,%s,%s,%s)",
                     (tenant, jid, merknad, bid))
        _i_frister(conn, "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                   (tenant, _pid_jobb(tenant, jid), "Jobben er ferdig",
                    bid))
        for m in foer:
            if not m["ferdig"]:
                _i_frister(conn, "SELECT m21_marker_bortfalt(%s,%s,%s,%s)",
                           (tenant, _pid_milepael(tenant, jid, m),
                            "Jobben er avsluttet", bid))
        return {"jobb_id": str(jid)}
    return _skriv(tjeneste, request, fn)
