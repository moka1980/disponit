"""Lovpålagte frister — Frist- og pliktvakten, fase 1 (237).

Eier 27/11: kjernen kunden betaler for er «Frist- og pliktvakt», og først
det som «ikke krever ki modell kall og har verdi for kunder nå».

VEIEN FOR KUNDEN, tre trinn:

1. `POST /v1/lovfrister/oppslag` {orgnummer} — Enhetsregisteret (åpne
   data) sier organisasjonsform, MVA-registrering og om firmaet har
   ansatte. Ingenting lagres; kunden ser forslaget og retter det.
2. `POST /v1/lovfrister` {orgnummer, orgform, mva, ansatte, kilde} —
   profilen lagres, og firmaets frister for de neste tolv månedene
   registreres i M-21s pliktregister (096) med kunden som EIER. Der bor
   varslene (30/7/1 døgn før, i appen og på e-post) og kvitteringen.
3. `GET /v1/lovfrister` — profilen og fristene, med status fra M-21.

PLIKT-ID-EN ER AVLEDET av (tenant, katalognøkkel, frist), så et gjenspill
legger bare til det som er nytt i katalogen. Det som alt står, røres ikke —
heller ikke om eieren har rettet teksten i katalogen etterpå.

FRISTVAKTEN VIRKER AV SEG SELV (238): `lovfrister_synk` kalles fra
`drift/evidensreaper.py` og legger katalogens nye frister inn hos hvert
firma med en profil — også det som aldri logger inn. Kundens knapp og
sveipen går gjennom SAMME dør (`lovfrister_registrer`).

PLATTFORMEIEREN vedlikeholder katalogen: `GET /v1/plattform/pliktkatalog`,
`POST …/mal`, `POST …/frist`, `POST …/frist/slett`. Fullmakten er raden i
`plattformeier` (199), slått opp av dørene selv.

ENHETSREGISTERET nås gjennom den SSRF-sikre klienten (`ssrf.lag_klient`):
fast vert, ingen redirects, korte tidsavbrudd og en grense på svaret.
Org.nr. er ni sifre før det settes inn i stien.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import uuid as uuidlib
from zoneinfo import ZoneInfo

OSLO = ZoneInfo("Europe/Oslo")
#: Hvor langt fram fristene registreres. Litt over et år, så neste års
#: frist for en årlig plikt er med når den foregående er levert.
HORISONT_DOGN = 400
BRREG_URL = "https://data.brreg.no/enhetsregisteret/api/enheter/{orgnr}"
MYNDIGHETER = ("skatteetaten", "brreg", "altinn", "nav", "arbeidstilsynet",
               "ssb", "annen")
_ORGNR = re.compile(r"^[0-9]{9}$")
_ORGFORM = re.compile(r"^[A-Z]{2,4}$")
_NOKKEL = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
#: Næringskode (SN): to sifre, eventuelt punktum og ett til tre til.
#: Samme form brukes for firmaets kode og for malenes prefikser.
_NAERING = re.compile(r"^[0-9]{2}(\.[0-9]{1,3})?$")


def plikt_id(tenant: str, nokkel: str, frist: datetime.date) -> uuidlib.UUID:
    """Samme avledning som `lovfrister_plikt_id` i basen (238) — porten
    `test_plikt_id_er_basens` holder de to like."""
    return uuidlib.UUID(hashlib.md5(
        f"disponit:lovfrister:{tenant}|{nokkel}|{frist.isoformat()}"
        .encode("utf-8"), usedforsecurity=False).hexdigest())


def oppstart_id(tenant: str, nokkel: str) -> uuidlib.UUID:
    """Samme avledning som `lovfrister_oppstart_id` i basen (247)."""
    return uuidlib.UUID(hashlib.md5(
        f"disponit:oppstart:{tenant}|{nokkel}".encode("utf-8"),
        usedforsecurity=False).hexdigest())


def oppstartssteg(conn) -> list[dict]:
    """Stegene for et firma under oppstart (247), i den rekkefølgen de
    bør gjøres."""
    return [{"nokkel": r[0], "tittel": r[1], "hjemmel": r[2],
             "orgformer": list(r[3] or []), "dager": int(r[4]),
             "steg": list(r[5] or []), "skjema_navn": r[6],
             "skjema_url": r[7], "aktiv": r[8]}
            for r in conn.execute(
                "SELECT * FROM plattform_oppstartssteg_les()").fetchall()]


def i_dag() -> datetime.date:
    return datetime.datetime.now(OSLO).date()


# ---------------------------------------------------------------------------
# Katalog og profil
# ---------------------------------------------------------------------------

def katalog(conn) -> list[dict]:
    """Malene med fristene sine, i nøkkelorden."""
    maler: dict[str, dict] = {}
    for (nokkel, tittel, myndighet, hjemmel, kilde_url, orgformer, mva,
         ansatte, aktiv, periode, frist) in conn.execute(
            "SELECT * FROM plattform_pliktkatalog()").fetchall():
        m = maler.setdefault(nokkel, {
            "nokkel": nokkel, "tittel": tittel, "myndighet": myndighet,
            "hjemmel": hjemmel, "kilde_url": kilde_url,
            "orgformer": list(orgformer or []), "krever_mva": mva,
            "krever_ansatte": ansatte, "aktiv": aktiv, "frister": [],
            "veiledning": None, "naeringskoder": []})
        if frist is not None:
            m["frister"].append({"periode": periode,
                                 "frist": frist.isoformat()})
    for nokkel, koder in conn.execute(
            "SELECT * FROM plattform_pliktnaering()").fetchall():
        if nokkel in maler:
            maler[nokkel]["naeringskoder"] = list(koder or [])
    for nokkel, v in veiledninger(conn).items():
        if nokkel in maler:
            maler[nokkel]["veiledning"] = v
    return list(maler.values())


def veiledninger(conn) -> dict[str, dict]:
    """«Slik gjør du det» per plikt (240): noen få steg og én lenke."""
    return {r[0]: {"steg": list(r[1] or []), "skjema_navn": r[2],
                   "skjema_url": r[3]}
            for r in conn.execute(
                "SELECT * FROM plattform_pliktveiledning()").fetchall()}


def gjelder(mal: dict, profil: dict) -> bool:
    if not mal["aktiv"]:
        return False
    if mal["orgformer"] and profil["orgform"] not in mal["orgformer"]:
        return False
    if mal["krever_mva"] and not profil["mva"]:
        return False
    if mal["krever_ansatte"] and not profil["ansatte"]:
        return False
    # BRANSJEN (242): malens koder er prefikser. Uten kjent næringskode
    # gjelder ingen bransjeplikt — vi gjetter ikke på bransjen.
    koder = mal.get("naeringskoder") or []
    if koder and not any((profil.get("naeringskode") or "").startswith(k)
                         for k in koder):
        return False
    return True


def firmaets_frister(maler: list[dict], profil: dict,
                     fra: datetime.date,
                     til: datetime.date | None = None) -> list[dict]:
    """Fristene som gjelder firmaet fra `fra` til `til` (standard:
    HORISONT_DOGN fra i dag)."""
    til = til or i_dag() + datetime.timedelta(days=HORISONT_DOGN)
    ut = []
    for m in maler:
        if not gjelder(m, profil):
            continue
        for f in m["frister"]:
            dato = datetime.date.fromisoformat(f["frist"])
            if fra <= dato <= til:
                ut.append({"nokkel": m["nokkel"], "tittel": m["tittel"],
                           "periode": f["periode"], "frist": dato,
                           "myndighet": m["myndighet"],
                           "hjemmel": m["hjemmel"],
                           "kilde_url": m["kilde_url"]})
    ut.sort(key=lambda x: (x["frist"], x["nokkel"]))
    return ut


def profil_for(conn, tenant: str) -> dict | None:
    r = conn.execute("SELECT * FROM firma_pliktprofil_les(%s)",
                     (tenant,)).fetchone()
    if r is None:
        return None
    n = conn.execute("SELECT * FROM firma_pliktnaering_les(%s)",
                     (tenant,)).fetchone() or (None, None)
    return {"orgnummer": r[0], "orgform": r[1], "mva": r[2],
            "ansatte": r[3], "kilde": r[4], "oppdatert": r[5].isoformat(),
            "naeringskode": n[0], "naering_navn": n[1],
            "oppstart": bool(conn.execute(
                "SELECT firma_oppstart_les(%s)", (tenant,)).fetchone()[0])}


def _firmaets_orgnummer(conn, tenant: str) -> str | None:
    try:
        with conn.transaction():
            r = conn.execute("SELECT orgnummer FROM firma_hent(%s)",
                             (tenant,)).fetchone()
        return r[0] if r else None
    except Exception:                                       # noqa: BLE001
        return None


def _registeret(conn, tenant: str) -> list[dict]:
    """Hele M-21-registeret til firmaet, med fristen som Oslo-dato."""
    return [{"plikt_id": str(r[0]), "tittel": r[1], "kilde": r[2],
             "frist": r[3].astimezone(OSLO).date(), "dogn_til_frist": r[4],
             "gjentakelse": r[5], "status": r[6], "kvittering_ref": r[7],
             "eier": r[8], "eier_navn": r[9], "lukket_av": r[10]}
            for r in conn.execute(
                "SELECT plikt_id, tittel, kilde, frist_ts, dogn_til_frist,"
                " gjentakelse, status, kvittering_ref, eier_bruker_id,"
                " eier_navn, lukket_av"
                " FROM m21_plikter(%s,%s)", (tenant, 500)).fetchall()]


def aarsrapport(conn, tenant: str, aar: int | None,
                idag: datetime.date) -> dict:
    """Årsrapporten (punkt 4): hver frist i året, hva som skjedde med den,
    når, av hvem og med hvilken kvittering. Til bank, revisor og styre —
    og til eieren selv. Ren lesing av M-21; ingenting lagres."""
    from . import medlemmer as medlemsmodul
    navn = {m["bruker_id"]: m["navn"]
            for m in medlemsmodul.svar_for(conn, tenant)["medlemmer"]}
    rader = conn.execute(
        "SELECT plikt_id, tittel, kilde, frist_ts, status, kvittering_ref,"
        " lukket_ts, lukket_av, bortfall_begrunnelse, bortfalt_ts, eier_navn"
        " FROM m21_plikter(%s,%s)", (tenant, 500)).fetchall()
    vedlegg = vedlegg_for(conn, tenant)
    alle = []
    for (pid, tittel, kilde, frist_ts, status, kvittering, lukket_ts,
         lukket_av, begrunnelse, bortfalt_ts, eier_navn) in rader:
        frist = frist_ts.astimezone(OSLO).date()
        levert = lukket_ts.astimezone(OSLO).date() if lukket_ts else None
        if status == "lukket":
            utfall = "levert_sent" if levert and levert > frist else "levert"
        elif status == "bortfalt":
            utfall = "bortfalt"
        else:
            utfall = "forfalt" if frist < idag else "apen"
        alle.append({
            "plikt_id": str(pid), "frist": frist, "tittel": tittel,
            "hjemmel": None if kilde == EGEN_KILDE
            else kilde.split(" — ", 1)[0],
            "utfall": utfall,
            "levert": levert.isoformat() if levert else None,
            "levert_av": navn.get(lukket_av) if status == "lukket" else None,
            "kvittering_ref": kvittering if status == "lukket" else None,
            "begrunnelse": begrunnelse if status == "bortfalt" else None,
            "bortfalt": bortfalt_ts.astimezone(OSLO).date().isoformat()
            if bortfalt_ts else None,
            "ansvarlig": eier_navn if status == "apen" else None,
            "vedlegg": vedlegg.get(str(pid))})
    valg = sorted({r["frist"].year for r in alle} | {idag.year},
                  reverse=True)
    if aar is None or aar not in valg:
        aar = idag.year
    utvalg = sorted((r for r in alle if r["frist"].year == aar),
                    key=lambda r: (r["frist"], r["tittel"], r["plikt_id"]))
    tall = {u: sum(1 for r in utvalg if r["utfall"] == u)
            for u in ("levert", "levert_sent", "apen", "forfalt",
                      "bortfalt")}
    firma = None
    try:
        with conn.transaction():
            f = conn.execute("SELECT navn, orgnummer FROM firma_hent(%s)",
                             (tenant,)).fetchone()
        if f:
            firma = {"navn": f[0], "orgnummer": f[1]}
    except Exception:                                       # noqa: BLE001
        firma = None
    return {"aar": aar, "aar_valg": valg, "firma": firma,
            "laget": idag.isoformat(), "tall": tall,
            "rader": [{**r, "frist": r["frist"].isoformat()}
                      for r in utvalg]}


#: Hvor mange firmaer den samlede oversikten går gjennom.
MAKS_FIRMAER = 50


def mine_firmaer(conn, bid: str, naa_tenant: str, aktor: str, rid: str,
                 idag: datetime.date) -> list[dict]:
    """Fristene i ALLE firmaene innloggeren er medlem av — én linje per
    firma. Regnskapsføreren med ti klienter slipper å bytte firma ti
    ganger for å se hvem som har noe som haster.

    AUTORITETEN ER MEDLEMSKAPET I HVERT FIRMA, ikke økten: for hvert firma
    settes konteksten til DET firmaet, og medlemskapet leses der (RLS) —
    aktivt, og med en rolle som gir `frist:read`. Et firma hun ikke har
    den retten i, er ikke med. Ingenting annet enn tallene og neste frist
    forlater firmaet sitt."""
    from db.pg import sett_kontekst

    from . import sesjon as sesjonmodul
    from .autorisasjon import scopes_for_roller
    ut = []
    try:
        for tenant in sesjonmodul._firmaene_hennes(conn, bid)[:MAKS_FIRMAER]:
            sett_kontekst(conn, tenant, aktor, rid)
            rad = conn.execute(
                "SELECT roller FROM brukermedlemskap"
                " WHERE tenant = %s AND bruker_id = %s AND aktiv",
                (tenant, bid)).fetchone()
            if rad is None or "frist:read" not in scopes_for_roller(rad[0]):
                continue
            try:
                with conn.transaction():
                    f = conn.execute(
                        "SELECT navn, status FROM firma_hent(%s)",
                        (tenant,)).fetchone()
            except Exception:                               # noqa: BLE001
                f = None
            if f is not None and f[1] == "stengt":
                continue
            aapne = [p for p in _registeret(conn, tenant)
                     if p["status"] == "apen"]
            kommer = sorted((p for p in aapne if p["frist"] >= idag),
                            key=lambda p: (p["frist"], p["tittel"]))
            ut.append({
                "tenant": tenant, "navn": f[0] if f else tenant,
                "her": tenant == naa_tenant,
                "forfalt": sum(1 for p in aapne if p["frist"] < idag),
                "snart": sum(1 for p in kommer
                             if (p["frist"] - idag).days <= 30),
                "mine": sum(1 for p in aapne if p["eier"] == bid),
                "neste": {"frist": kommer[0]["frist"].isoformat(),
                          "tittel": kommer[0]["tittel"]} if kommer else None})
    finally:
        sett_kontekst(conn, naa_tenant, aktor, rid)
    # Det som haster, øverst: forfalt først, så nærmeste frist.
    ut.sort(key=lambda x: (-x["forfalt"],
                           x["neste"]["frist"] if x["neste"] else "9999",
                           x["navn"]))
    return ut


def mine_firmaer_endepunkt(tjeneste, request):
    """GET /v1/lovfrister/mine-firmaer (frist:read)."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        bid = (getattr(auth, "token_id", "") or "").split("sesjon:", 1)[-1]
        firmaer = mine_firmaer(conn, bid, auth.tenant, auth.aktor, rid,
                               i_dag()) if bid else []
        return kanonisk_json({"firmaer": firmaer, "request_id": rid}, 200,
                             {"x-request-id": rid})
    return _les(tjeneste, request, "frist:read", _fn)


def rapport_endepunkt(tjeneste, request):
    """GET /v1/lovfrister/rapport?aar=ÅÅÅÅ (frist:read)."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        raa = request.query_params.get("aar")
        aar = int(raa) if raa and re.fullmatch(r"[0-9]{4}", raa) else None
        svar = aarsrapport(conn, auth.tenant, aar, i_dag())
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "frist:read", _fn)


#: Varslene fristvakten selv lager — de som vises på Frister-siden.
FRISTARTER = ("pliktfrist", "fristoversikt", "frist_forfalt")


def mine_varsler(conn, tenant: str, bid: str | None) -> list[dict]:
    """Innloggerens egne fristvarsler de siste 14 dagene (249).

    Varselinnboksen i skallet krever `policy:read`, og det har ikke
    regnskapsføreren. Hun fikk varslene bare på e-post. Her står de på
    siden hun faktisk bruker — nøkkel og parametre, som innboksen, så
    flaten rendrer teksten på hennes språk."""
    if not bid:
        return []
    return [{"art": r[0], "tekstnokkel": r[1], "parametre": r[2],
             "opprettet": r[3].isoformat()}
            for r in conn.execute(
                "SELECT art, tekstnokkel, parametre, opprettet FROM varsel"
                " WHERE tenant = %s AND bruker_id = %s AND art = ANY(%s)"
                "   AND opprettet > now() - interval '14 days'"
                " ORDER BY opprettet DESC, id DESC LIMIT 5",
                (tenant, bid, list(FRISTARTER))).fetchall()]


def varsler_til(conn, tenant: str, register: list[dict],
                bid: str | None) -> dict:
    """Hvem får varslene for de åpne fristene (241)? Varselet går til
    pliktens eier — og en eier som har sluttet, er et varsel ingen leser.
    Navn, aldri bruker-id eller e-post."""
    aktive = {r[0] for r in conn.execute(
        "SELECT bruker_id::text FROM brukermedlemskap"
        " WHERE tenant = %s AND aktiv", (tenant,)).fetchall()}
    per: dict[str, dict] = {}
    for p in register:
        if p["status"] != "apen":
            continue
        m = per.setdefault(p["eier"], {
            "navn": p["eier_navn"], "aktiv": p["eier"] in aktive,
            "meg": bid is not None and p["eier"] == bid, "antall": 0})
        m["antall"] += 1
    mottakere = sorted(per.values(),
                       key=lambda m: (not m["meg"], not m["aktiv"],
                                      m["navn"] or ""))
    return {"mottakere": mottakere,
            "uten_mottaker": sum(m["antall"] for m in mottakere
                                 if not m["aktiv"])}


def _regelendringer(conn, tenant: str) -> list[dict]:
    from . import regelvakt
    return regelvakt.for_firma(conn, tenant)


def svar_for(conn, tenant: str, bid: str | None = None) -> dict:
    profil = profil_for(conn, tenant)
    maler = katalog(conn)
    register = _registeret(conn, tenant)
    status = {p["plikt_id"]: p for p in register}
    # HVEM GJØR HVA (244): firmaets aktive medlemmer, og hvem som står på
    # hver frist. Navn til visning; id-en er den samme eiervelgeren alt
    # bruker (`/v1/firma/medlemmer`), aldri e-post.
    from . import medlemmer as medlemsmodul
    medlemmer = medlemsmodul.svar_for(conn, tenant)["medlemmer"]
    navn = {m["bruker_id"]: m["navn"] for m in medlemmer}

    vedlegg = vedlegg_for(conn, tenant)

    def hvem(st):
        if st is None:
            return {"eier": None, "eier_navn": None, "levert_av": None,
                    "vedlegg": None}
        return {"eier": st["eier"], "eier_navn": st["eier_navn"],
                "levert_av": navn.get(st["lukket_av"])
                if st["status"] == "lukket" else None,
                "vedlegg": vedlegg.get(st["plikt_id"])}
    frister = []
    nye = 0
    fra = i_dag() - datetime.timedelta(days=60)
    if profil is not None:
        # Fra 60 dager tilbake: en frist som nettopp gikk ut og ikke er
        # levert, skal fortsatt stå der.
        for f in firmaets_frister(maler, profil, fra):
            pid = str(plikt_id(tenant, f["nokkel"], f["frist"]))
            st = status.get(pid)
            if st is None and f["frist"] >= i_dag():
                nye += 1
            if st is None and f["frist"] < i_dag():
                continue            # aldri registrert, og alt forbi
            frister.append({
                **f, "frist": f["frist"].isoformat(), "plikt_id": pid,
                "registrert": st is not None, "egen": False,
                "status": st["status"] if st else None,
                "dogn_til_frist": st["dogn_til_frist"] if st else None,
                "kvittering_ref": st["kvittering_ref"] if st else None,
                **hvem(st)})
    # EGNE FRISTER (239): alt i registeret som IKKE er en katalogfrist —
    # leieavtalen, forsikringen, domenet. Katalog-id-ene regnes over HELE
    # katalogen (ikke bare profilens utvalg), så en lovpålagt frist ikke
    # dukker opp som «egen» fordi profilen ble endret etterpå.
    katalog_ider = {str(plikt_id(tenant, m["nokkel"],
                                 datetime.date.fromisoformat(f["frist"])))
                    for m in maler for f in m["frister"]}
    # OPPSTARTSSTEGENE (247) er også plikter i registeret, men de har en
    # forklaring og en lenke, som de lovpålagte. Kjennes igjen på id-en.
    oppstart = {str(oppstart_id(tenant, s["nokkel"])): s
                for s in oppstartssteg(conn)}
    oppstartsveiledning = {}
    for p in register:
        if p["plikt_id"] in katalog_ider or p["status"] == "bortfalt":
            continue
        if p["status"] == "lukket" and p["frist"] < fra:
            continue
        steg = oppstart.get(p["plikt_id"])
        if steg is not None:
            nokkel = f"oppstart.{steg['nokkel']}"
            oppstartsveiledning[nokkel] = {
                "steg": steg["steg"], "skjema_navn": steg["skjema_navn"],
                "skjema_url": steg["skjema_url"]}
            frister.append({
                "nokkel": nokkel, "tittel": p["tittel"], "periode": None,
                "frist": p["frist"].isoformat(), "myndighet": None,
                "hjemmel": steg["hjemmel"], "kilde_url": steg["skjema_url"],
                "plikt_id": p["plikt_id"], "registrert": True,
                "egen": False, "oppstart": True, "status": p["status"],
                "dogn_til_frist": p["dogn_til_frist"],
                "kvittering_ref": p["kvittering_ref"], **hvem(p)})
            continue
        frister.append({
            "nokkel": "egen", "tittel": p["tittel"], "periode": None,
            "frist": p["frist"].isoformat(), "myndighet": None,
            # Standardteksten er bare det basen krever (en plikt har en
            # kilde); den er ikke et notat å vise.
            "hjemmel": None if p["kilde"] == EGEN_KILDE else p["kilde"],
            "kilde_url": None,
            "plikt_id": p["plikt_id"], "registrert": True, "egen": True,
            "gjentakelse": p["gjentakelse"], "status": p["status"],
            "dogn_til_frist": p["dogn_til_frist"],
            "kvittering_ref": p["kvittering_ref"], **hvem(p)})
    frister.sort(key=lambda x: (x["frist"], x["nokkel"], x["plikt_id"]))
    laget = conn.execute("SELECT kalenderlenke_status(%s)",
                         (tenant,)).fetchone()[0]
    # «SLIK GJØR DU DET» (240), én gang per plikt — ikke gjentatt på hver
    # av årets tretten a-meldinger.
    viste = {f["nokkel"] for f in frister}
    veiledning = {m["nokkel"]: m["veiledning"] for m in maler
                  if m["veiledning"] and m["nokkel"] in viste}
    veiledning.update(oppstartsveiledning)
    return {"profil": profil, "frister": frister, "nye_i_katalogen": nye,
            "veiledning": veiledning,
            "varsler": varsler_til(conn, tenant, register, bid),
            "medlemmer": medlemmer, "meg": bid,
            "mine_varsler": mine_varsler(conn, tenant, bid),
            # 254: regelendringene som gjelder NETTOPP dette firmaet.
            "regelendringer": _regelendringer(conn, tenant),
            "ukesbrev": bool(conn.execute(
                "SELECT firma_fristvalg_les(%s)", (tenant,)).fetchone()[0]),
            "ansvar": {r[0]: r[1] for r in conn.execute(
                "SELECT * FROM firma_pliktansvar_les(%s)",
                (tenant,)).fetchall()},
            "orgnummer_firma": _firmaets_orgnummer(conn, tenant),
            "kalender": {"aktiv": laget is not None,
                         "opprettet": laget.isoformat() if laget else None}}


# ---------------------------------------------------------------------------
# Enhetsregisteret
# ---------------------------------------------------------------------------

class OppslagFeil(Exception):
    def __init__(self, kode: str):
        super().__init__(kode)
        self.kode = kode


def tolk_enhet(d: dict) -> dict:
    """Enhetsregisterets svar → forslaget kunden ser. Ren funksjon."""
    form = (d.get("organisasjonsform") or {})
    naering = (d.get("naeringskode1") or {})
    kode = naering.get("kode")
    if not isinstance(kode, str) or not _NAERING.match(kode):
        kode = None
    return {"orgnummer": d.get("organisasjonsnummer"),
            "navn": d.get("navn"),
            "orgform": form.get("kode"),
            "orgform_navn": form.get("beskrivelse"),
            "naeringskode": kode,
            "naering_navn": (str(naering.get("beskrivelse") or "")[:200]
                             or None) if kode else None,
            "mva": bool(d.get("registrertIMvaregisteret")),
            "ansatte": bool(d.get("harRegistrertAntallAnsatte"))
                       or bool(d.get("antallAnsatte")),
            "konkurs": bool(d.get("konkurs")),
            "under_avvikling": bool(d.get("underAvvikling"))}


def slaa_opp(orgnr: str) -> dict:
    """Én GET mot Enhetsregisteret. Kaster OppslagFeil med en kode
    flaten kan si noe om."""
    import httpx

    from . import ssrf
    if not _ORGNR.match(orgnr or ""):
        raise OppslagFeil("orgnummer")
    try:
        with ssrf.lag_klient() as k:
            r = k.get(BRREG_URL.format(orgnr=orgnr),
                      headers={"Accept": "application/json"})
            if r.status_code in (404, 410):
                raise OppslagFeil("ikke_funnet")
            if r.status_code != 200:
                raise OppslagFeil("utilgjengelig")
            d = json.loads(ssrf.les_begrenset(r))
    except OppslagFeil:
        raise
    except (httpx.HTTPError, ssrf.SsrfAvvist, ValueError) as e:
        raise OppslagFeil("utilgjengelig") from e
    return tolk_enhet(d)


# ---------------------------------------------------------------------------
# Kundens ruter
# ---------------------------------------------------------------------------

def les_endepunkt(tjeneste, request):
    """GET /v1/lovfrister (frist:read)."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        bid = (getattr(auth, "token_id", "") or "").split("sesjon:", 1)[-1]
        svar = svar_for(conn, auth.tenant, bid or None)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "frist:read", _fn)


def oppslag_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/oppslag (bestilling:opprett) — {orgnummer}."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        _browserkontekst(tjeneste, request, conn, rid, "bestilling:opprett")
        orgnr = str(_kropp(request).get("orgnummer") or "").replace(" ", "")
        if not _ORGNR.match(orgnr):
            return _feil("request_feilformet", rid, 400,
                         detalj="orgnummer er ni siffer")
        # Basen trengs ikke under oppslaget; transaksjonen skal ikke stå
        # åpen mens vi venter på Enhetsregisteret.
        conn.rollback()
        try:
            forslag = slaa_opp(orgnr)
        except OppslagFeil as e:
            if e.kode == "orgnummer":
                return _feil("request_feilformet", rid, 400,
                             detalj="orgnummer er ni siffer")
            if e.kode == "ikke_funnet":
                return _feil("ikke_funnet", rid, 404, detalj="orgnummer")
            return _feil("register_utilgjengelig", rid, 503)
        return _ok({"forslag": forslag}, rid)
    return _med_conn(tjeneste, rid, kjor)


def registrer(conn, tenant: str, bid: str, profil: dict) -> dict:
    """Profilen lagres, og fristene registreres i M-21 gjennom
    `lovfrister_registrer` (238) — SAMME dør som nattsveipen bruker, så
    utvalget og teksten bor ett sted. I kallerens transaksjon."""
    conn.execute("SELECT firma_pliktprofil_sett(%s,%s,%s,%s,%s,%s,%s)",
                 (tenant, profil.get("orgnummer"), profil["orgform"],
                  profil["mva"], profil["ansatte"], profil["kilde"],
                  f"bruker:{bid}"))
    conn.execute("SELECT firma_pliktnaering_sett(%s,%s,%s)",
                 (tenant, profil.get("naeringskode"),
                  profil.get("naering_navn")))
    nye = conn.execute("SELECT lovfrister_registrer(%s,%s,%s)",
                       (tenant, bid, bid)).fetchone()[0]
    # 247: under oppstart? Da legges stegene inn — én gang; et nytt trykk
    # legger ikke til noe. `None` (en eldre klient) rører ikke valget.
    if profil.get("oppstart") is True:
        nye += conn.execute("SELECT lovfrister_oppstart(%s,%s,%s)",
                            (tenant, bid, bid)).fetchone()[0]
    elif profil.get("oppstart") is False:
        conn.execute("SELECT lovfrister_oppstart_av(%s)", (tenant,))
    return {"nye": int(nye)}


def lagre_endepunkt(tjeneste, request):
    """POST /v1/lovfrister (bestilling:opprett)."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        k = _kropp(request)
        orgnr = k.get("orgnummer")
        if orgnr is not None:
            orgnr = str(orgnr).replace(" ", "") or None
            if orgnr is not None and not _ORGNR.match(orgnr):
                return _feil("request_feilformet", rid, 400,
                             detalj="orgnummer er ni siffer")
        orgform = str(k.get("orgform") or "").strip().upper()
        if not _ORGFORM.match(orgform):
            return _feil("request_feilformet", rid, 400, detalj="orgform")
        mva, ansatte = k.get("mva"), k.get("ansatte")
        if not isinstance(mva, bool) or not isinstance(ansatte, bool):
            return _feil("request_feilformet", rid, 400,
                         detalj="mva og ansatte er ja/nei")
        kilde = k.get("kilde", "manuell")
        if kilde not in ("brreg", "manuell"):
            return _feil("request_feilformet", rid, 400, detalj="kilde")
        naering = k.get("naeringskode")
        if naering is not None:
            naering = str(naering).strip() or None
            if naering is not None and not _NAERING.match(naering):
                return _feil("request_feilformet", rid, 400,
                             detalj="naeringskode")
        navn = k.get("naering_navn")
        if navn is not None and (not isinstance(navn, str)
                                 or len(navn) > 200):
            return _feil("request_feilformet", rid, 400,
                         detalj="naering_navn")
        oppstart = k.get("oppstart")
        if oppstart is not None and not isinstance(oppstart, bool):
            return _feil("request_feilformet", rid, 400, detalj="oppstart")
        profil = {"orgnummer": orgnr, "orgform": orgform, "mva": mva,
                  "ansatte": ansatte, "kilde": kilde,
                  "naeringskode": naering, "naering_navn": navn,
                  "oppstart": oppstart}
        with conn.transaction():
            tall = registrer(conn, tenant, bid, profil)
        return _ok_lagret(conn, {**tall, **svar_for(conn, tenant, bid)},
                          rid)
    return _med_conn(tjeneste, rid, kjor)


# ---------------------------------------------------------------------------
# Egne frister og kalenderlenken (239)
# ---------------------------------------------------------------------------

GJENTAKELSER = ("engang", "aarlig", "kvartalsvis", "manedlig")
EGEN_KILDE = "Egen frist"
_EGEN_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:lovfrister:egen")


def egen_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/egen (bestilling:opprett, idem) —
    {tittel, frist (dato), gjentakelse?, notat?}.

    En egen frist er en vanlig M-21-plikt med innloggeren som EIER — hun
    la den inn for seg selv. Fristen er en DATO; klokkeslettet settes her
    (23:59 i Oslo), så flaten slipper å gjette på tidssoner."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        nokkel = _krev_idem(request, rid)
        k = _kropp(request)
        tittel = _tekst(k, "tittel", 200)
        frist = _dato(k, "frist")
        if not tittel:
            return _feil("request_feilformet", rid, 400, detalj="tittel")
        if frist is None:
            return _feil("request_feilformet", rid, 400, detalj="frist")
        gjentakelse = k.get("gjentakelse", "engang")
        if gjentakelse not in GJENTAKELSER:
            return _feil("request_feilformet", rid, 400, detalj="gjentakelse")
        notat = k.get("notat")
        if notat is not None and (not isinstance(notat, str)
                                  or len(notat) > 500):
            return _feil("request_feilformet", rid, 400, detalj="notat")
        kilde = (notat or "").strip() or EGEN_KILDE
        frist_ts = datetime.datetime.combine(frist, datetime.time(23, 59),
                                             tzinfo=OSLO)
        pid = uuidlib.uuid5(_EGEN_NS, f"{tenant}\x1f{nokkel}")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT m21_registrer_plikt(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tenant, pid, tittel, bid, kilde, frist_ts, gjentakelse,
                     None, bid))
        except psycopg.errors.UniqueViolation:
            return _feil("request_feilformet", rid, 400,
                         detalj="samme nøkkel, annet innhold")
        return _ok_lagret(conn, svar_for(conn, tenant, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def overta_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/overta (bestilling:opprett) — «Send varslene
    til meg» (241). Alle åpne frister får innloggeren som eier, og
    nattsveipen registrerer nye frister på henne."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _med_conn,
                                   _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        try:
            with conn.transaction():
                flyttet = conn.execute(
                    "SELECT lovfrister_overta(%s,%s,%s)",
                    (tenant, bid, bid)).fetchone()[0]
        except (psycopg.errors.InvalidParameterValue,
                psycopg.errors.ForeignKeyViolation):
            # En integrasjon (token) er ikke et medlem som kan eie frister.
            return _feil("request_feilformet", rid, 400,
                         detalj="bare et medlem kan ta over fristene")
        return _ok_lagret(conn, {"flyttet": int(flyttet),
                                 **svar_for(conn, tenant, bid)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def levert_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/levert (frist:lever, idem) —
    {plikt_id, kvittering_ref}.

    Samme dør som `POST /v1/plikt/{id}/lukk` (`m21_lukk_plikt`), bak et
    SNEVRERE scope (245): regnskapsføreren kan kvittere en frist uten
    `bestilling:opprett`. Kvitteringen håndheves av basen, som der."""
    import psycopg

    from . import plikt as pliktmodul
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "frist:lever")
        _krev_idem(request, rid)
        k = _kropp(request)
        try:
            pid = uuidlib.UUID(str(k.get("plikt_id")))
        except ValueError:
            return _feil("request_feilformet", rid, 400, detalj="plikt_id")
        kvittering = pliktmodul._tekst(k, "kvittering_ref", rid,
                                       pliktmodul.MAKS_KVITTERING)
        try:
            with conn.transaction():
                neste = conn.execute(
                    "SELECT m21_lukk_plikt(%s,%s,%s,%s)",
                    (tenant, pid, kvittering, bid)).fetchone()[0]
        except psycopg.Error as e:
            avbrudd = pliktmodul._doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        return _ok_lagret(conn, {
            "plikt_id": str(pid),
            "neste_frist": neste.isoformat() if neste else None,
            **svar_for(conn, tenant, bid)}, rid)
    return _med_conn(tjeneste, rid, kjor)


# ---------------------------------------------------------------------------
# Kvitteringen som fil (248)
# ---------------------------------------------------------------------------

#: Taket på selve fila. 190 000 byte blir ~253 KiB som base64 i JSON —
#: innenfor plattformens alminnelige grense for en forespørsel (256 KiB).
MAKS_VEDLEGG = 190_000
#: Typen leses av INNHOLDET (de første bytene), aldri av filnavnet eller av
#: det klienten sier.
_SIGNATURER = ((b"%PDF-", "application/pdf"),
               (b"\x89PNG\r\n\x1a\n", "image/png"),
               (b"\xff\xd8\xff", "image/jpeg"))
_FILNAVN_UT = re.compile(r"[^A-Za-z0-9._ -]+")


def vedlegg_for(conn, tenant: str) -> dict[str, dict]:
    return {str(r[0]): {"filnavn": r[1], "storrelse": int(r[2]),
                        "lastet_opp": r[3].isoformat()}
            for r in conn.execute(
                "SELECT * FROM fristkvittering_liste(%s)",
                (tenant,)).fetchall()}


def vedlegg_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/kvittering (frist:lever, idem) —
    {plikt_id, filnavn, innhold_b64}. Én fil per frist; en ny erstatter
    den gamle."""
    import base64
    import binascii

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "frist:lever")
        _krev_idem(request, rid)
        k = _kropp(request)
        try:
            pid = uuidlib.UUID(str(k.get("plikt_id")))
        except ValueError:
            return _feil("request_feilformet", rid, 400, detalj="plikt_id")
        navn = k.get("filnavn")
        if not isinstance(navn, str) or not navn.strip():
            return _feil("request_feilformet", rid, 400, detalj="filnavn")
        # Bare filnavnet, ikke en sti — og bare tegn som er trygge i et
        # Content-Disposition-hode.
        navn = _FILNAVN_UT.sub("_", navn.strip().replace("\\", "/")
                               .rsplit("/", 1)[-1])[:120] or "kvittering"
        raa = k.get("innhold_b64")
        if not isinstance(raa, str) or not raa:
            return _feil("request_feilformet", rid, 400, detalj="innhold")
        try:
            innhold = base64.b64decode(raa, validate=True)
        except (binascii.Error, ValueError):
            return _feil("request_feilformet", rid, 400, detalj="innhold")
        if not 0 < len(innhold) <= MAKS_VEDLEGG:
            return _feil("request_feilformet", rid, 400,
                         detalj="fila er for stor")
        mediatype = next((m for sig, m in _SIGNATURER
                          if innhold.startswith(sig)), None)
        if mediatype is None:
            return _feil("request_feilformet", rid, 400,
                         detalj="bare PDF, PNG eller JPEG")
        # Fristen må være firmaets egen. M-21s lesedør er RLS-bundet, så en
        # id fra et annet firma finnes ikke her.
        if str(pid) not in {p["plikt_id"] for p in _registeret(conn, tenant)}:
            return _feil("ikke_funnet", rid, 404, detalj="plikt_id")
        with conn.transaction():
            conn.execute(
                "SELECT fristkvittering_sett(%s,%s,%s,%s,%s,%s)",
                (tenant, pid, navn, mediatype, innhold, bid))
        return _ok_lagret(conn, svar_for(conn, tenant, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


#: Taket på den ferdige fila når den sendes i deler (250), og på antallet.
MAKS_VEDLEGG_SAMLET = 4_000_000
MAKS_DELER = 30
_OPPLASTING = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _filnavn(raa) -> str | None:
    if not isinstance(raa, str) or not raa.strip():
        return None
    return _FILNAVN_UT.sub("_", raa.strip().replace("\\", "/")
                           .rsplit("/", 1)[-1])[:120] or "kvittering"


def vedlegg_del_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/kvittering/del (frist:lever, idem) —
    {plikt_id, opplasting, nr, innhold_b64}. Én del av en større fil; se
    `vedlegg_fullfor_endepunkt`."""
    import base64
    import binascii

    import psycopg

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, _bid = _browserkontekst(tjeneste, request, conn, rid,
                                        "frist:lever")
        _krev_idem(request, rid)
        k = _kropp(request)
        try:
            pid = uuidlib.UUID(str(k.get("plikt_id")))
        except ValueError:
            return _feil("request_feilformet", rid, 400, detalj="plikt_id")
        opplasting, nr = k.get("opplasting"), k.get("nr")
        if not isinstance(opplasting, str) \
                or not _OPPLASTING.match(opplasting):
            return _feil("request_feilformet", rid, 400, detalj="opplasting")
        if isinstance(nr, bool) or not isinstance(nr, int) \
                or not 0 <= nr < MAKS_DELER:
            return _feil("request_feilformet", rid, 400, detalj="nr")
        raa = k.get("innhold_b64")
        try:
            innhold = base64.b64decode(raa, validate=True) \
                if isinstance(raa, str) and raa else b""
        except (binascii.Error, ValueError):
            innhold = b""
        if not 0 < len(innhold) <= MAKS_VEDLEGG:
            return _feil("request_feilformet", rid, 400, detalj="innhold")
        # Feil type avvises på FØRSTE del — ikke etter at alt er sendt.
        if nr == 0 and not any(innhold.startswith(sig)
                               for sig, _m in _SIGNATURER):
            return _feil("request_feilformet", rid, 400,
                         detalj="bare PDF, PNG eller JPEG")
        if str(pid) not in {p["plikt_id"] for p in _registeret(conn, tenant)}:
            return _feil("ikke_funnet", rid, 404, detalj="plikt_id")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT fristkvittering_del_sett(%s,%s,%s,%s,%s)",
                    (tenant, pid, opplasting, nr, innhold))
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400,
                         detalj="for mange uferdige deler")
        return _ok_lagret(conn, {"nr": nr}, rid)
    return _med_conn(tjeneste, rid, kjor)


def vedlegg_fullfor_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/kvittering/fullfor (frist:lever, idem) —
    {plikt_id, opplasting, antall, filnavn}. Delene settes sammen i basen,
    som også dømmer typen på den ferdige fila."""
    import psycopg

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _krev_idem,
                                   _kropp, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "frist:lever")
        _krev_idem(request, rid)
        k = _kropp(request)
        try:
            pid = uuidlib.UUID(str(k.get("plikt_id")))
        except ValueError:
            return _feil("request_feilformet", rid, 400, detalj="plikt_id")
        opplasting, antall = k.get("opplasting"), k.get("antall")
        if not isinstance(opplasting, str) \
                or not _OPPLASTING.match(opplasting):
            return _feil("request_feilformet", rid, 400, detalj="opplasting")
        if isinstance(antall, bool) or not isinstance(antall, int) \
                or not 1 <= antall <= MAKS_DELER:
            return _feil("request_feilformet", rid, 400, detalj="antall")
        navn = _filnavn(k.get("filnavn"))
        if navn is None:
            return _feil("request_feilformet", rid, 400, detalj="filnavn")
        if str(pid) not in {p["plikt_id"] for p in _registeret(conn, tenant)}:
            return _feil("ikke_funnet", rid, 404, detalj="plikt_id")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT fristkvittering_fullfor(%s,%s,%s,%s,%s,%s)",
                    (tenant, pid, opplasting, antall, navn, bid))
        except psycopg.errors.CheckViolation:
            # Deler mangler, fila er over taket, eller typen er ikke en av
            # de tre.
            return _feil("request_feilformet", rid, 400,
                         detalj="fila ble ikke godtatt")
        return _ok_lagret(conn, svar_for(conn, tenant, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def vedlegg_les_endepunkt(tjeneste, request):
    """GET /v1/lovfrister/kvittering/{plikt_id} (frist:read).

    ALLTID NEDLASTING, ALDRI RENDRING (rekrutteringens regel, ordrett): en
    kundeopplastet fil rendres ikke på appens origin. Content-Disposition:
    attachment + nosniff, og typen som serveres er octet-stream."""
    from starlette.responses import Response

    from .lesing import _les

    def _fn(conn, auth, rid):
        from .policyadmin_http import _feil
        try:
            pid = uuidlib.UUID(str(request.path_params.get("plikt_id")))
        except ValueError:
            return _feil("ikke_funnet", rid, 404)
        r = conn.execute("SELECT * FROM fristkvittering_les(%s,%s)",
                         (auth.tenant, pid)).fetchone()
        if r is None:
            return _feil("ikke_funnet", rid, 404)
        return Response(bytes(r[2]), media_type="application/octet-stream",
                        headers={"x-request-id": rid,
                                 "x-content-type-options": "nosniff",
                                 "cache-control": "private, no-store",
                                 "content-disposition":
                                     f'attachment; filename="{r[0]}"'})
    return _les(tjeneste, request, "frist:read", _fn)


def ukesbrev_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/ukesbrev (bestilling:opprett) — {paa: ja/nei}.
    Firmaets valg; den enkeltes «kun portal» er noe annet."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        paa = _kropp(request).get("paa")
        if not isinstance(paa, bool):
            return _feil("request_feilformet", rid, 400, detalj="paa")
        with conn.transaction():
            conn.execute("SELECT firma_fristvalg_sett(%s,%s,%s)",
                         (tenant, paa, bid))
        return _ok_lagret(conn, svar_for(conn, tenant, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def ansvar_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/ansvar (bestilling:opprett) — «hvem gjør hva»
    (244). {nokkel, bruker_id} for en plikt i katalogen (gjelder alle
    fristene, også dem som kommer), eller {plikt_id, bruker_id} for én
    egen frist."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        k = _kropp(request)
        hvem = k.get("bruker_id")
        if not isinstance(hvem, str) or not hvem.strip() or len(hvem) > 100:
            return _feil("request_feilformet", rid, 400, detalj="bruker_id")
        nokkel, pid = k.get("nokkel"), k.get("plikt_id")
        if (nokkel is None) == (pid is None):
            return _feil("request_feilformet", rid, 400,
                         detalj="nokkel eller plikt_id")
        try:
            with conn.transaction():
                if nokkel is not None:
                    if not isinstance(nokkel, str) or not _NOKKEL.match(nokkel):
                        return _feil("request_feilformet", rid, 400,
                                     detalj="nokkel")
                    flyttet = conn.execute(
                        "SELECT lovfrister_sett_ansvar(%s,%s,%s,%s)",
                        (tenant, nokkel, hvem, bid)).fetchone()[0]
                else:
                    try:
                        pid = uuidlib.UUID(str(pid))
                    except ValueError:
                        return _feil("request_feilformet", rid, 400,
                                     detalj="plikt_id")
                    flyttet = conn.execute(
                        "SELECT lovfrister_sett_ansvar_egen(%s,%s,%s,%s)",
                        (tenant, pid, hvem, bid)).fetchone()[0]
        except (psycopg.errors.InvalidParameterValue,
                psycopg.errors.ForeignKeyViolation):
            # Ukjent plikt, eller en som ikke er et aktivt medlem.
            return _feil("request_feilformet", rid, 400,
                         detalj="ukjent plikt eller medlem")
        return _ok_lagret(conn, {"flyttet": int(flyttet),
                                 **svar_for(conn, tenant, bid)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def kalender_lag_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/kalender (bestilling:opprett) — lag (eller bytt)
    kalenderlenken. Svaret bærer stien ÉN gang; bare hashen lagres."""
    import secrets

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        token = secrets.token_urlsafe(32)
        with conn.transaction():
            conn.execute("SELECT kalenderlenke_sett(%s,%s,%s)",
                         (tenant, _token_hash(token), f"bruker:{bid}"))
        return _ok_lagret(conn, {"sti": f"/kalender/{token}.ics",
                                 **svar_for(conn, tenant, bid)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def kalender_slett_endepunkt(tjeneste, request):
    """POST /v1/lovfrister/kalender/slett — lenken slutter å virke."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        with conn.transaction():
            conn.execute("SELECT kalenderlenke_slett(%s)", (tenant,))
        return _ok_lagret(conn, svar_for(conn, tenant, bid), rid)
    return _med_conn(tjeneste, rid, kjor)


def _ics_tekst(v: str) -> str:
    """RFC 5545 §3.3.11: backslash, semikolon, komma og linjeskift."""
    return (v.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n")
            .replace("\n", "\\n").replace("\r", ""))


def _ics_linje(linje: str) -> str:
    """Brettes ved 75 OKTETTER (§3.1), aldri midt i et UTF-8-tegn."""
    ut, naa, lengde = [], "", 0
    for tegn in linje:
        n = len(tegn.encode("utf-8"))
        if lengde + n > 75:
            ut.append(naa)
            naa, lengde = " ", 1
        naa += tegn
        lengde += n
    ut.append(naa)
    return "\r\n".join(ut)


def ics(navn: str, plikter: list[dict], naa: datetime.datetime) -> str:
    """Åpne frister som heldagshendelser. Ren funksjon."""
    stempel = naa.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    linjer = ["BEGIN:VCALENDAR", "VERSION:2.0",
              "PRODID:-//Disponit//Frister//NB", "CALSCALE:GREGORIAN",
              "METHOD:PUBLISH",
              f"X-WR-CALNAME:{_ics_tekst(navn)}",
              "X-PUBLISHED-TTL:PT6H"]
    for p in plikter:
        if p["status"] != "apen":
            continue
        d = p["frist"]
        linjer += ["BEGIN:VEVENT",
                   f"UID:{p['plikt_id']}@disponit",
                   f"DTSTAMP:{stempel}",
                   f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}",
                   "DTEND;VALUE=DATE:"
                   + (d + datetime.timedelta(days=1)).strftime("%Y%m%d"),
                   f"SUMMARY:{_ics_tekst(p['tittel'])}",
                   f"DESCRIPTION:{_ics_tekst(p['kilde'] or '')}",
                   "TRANSP:TRANSPARENT", "END:VEVENT"]
    linjer.append("END:VCALENDAR")
    return "\r\n".join(_ics_linje(x) for x in linjer) + "\r\n"


def kalender_endepunkt(tjeneste, request):
    """GET /kalender/{fil} — iCalendar for kalenderprogrammer, UTEN økt.
    Lenken er nøkkelen: ukjent eller avslått lenke er 404, og svaret er
    likt for begge."""
    import psycopg
    from starlette.responses import Response

    from db.pg import sett_kontekst

    from .app import _rid
    rid = _rid(request)
    ikke_funnet = Response("Not Found", status_code=404,
                           media_type="text/plain",
                           headers={"x-request-id": rid})
    fil = request.path_params.get("fil", "")
    if not fil.endswith(".ics") or not re.fullmatch(r"[A-Za-z0-9_-]{20,100}",
                                                    fil[:-4]):
        return ikke_funnet
    try:
        conn = tjeneste.pool.hent()
    except (TimeoutError, psycopg.Error):
        return Response("", status_code=503, headers={"x-request-id": rid})
    try:
        tenant = conn.execute("SELECT kalenderlenke_tenant(%s)",
                              (_token_hash(fil[:-4]),)).fetchone()[0]
        if tenant is None:
            return ikke_funnet
        sett_kontekst(conn, tenant, "system:kalender", rid)
        plikter = _registeret(conn, tenant)
        firma = conn.execute("SELECT navn FROM firma_hent(%s)",
                             (tenant,)).fetchone()
        navn = f"Frister – {firma[0]}" if firma else "Frister – Disponit"
        kropp = ics(navn, plikter, datetime.datetime.now(OSLO))
        return Response(kropp, media_type="text/calendar; charset=utf-8",
                        headers={"x-request-id": rid,
                                 "cache-control": "private, max-age=900",
                                 "content-disposition":
                                     'inline; filename="disponit-frister.ics"'})
    finally:
        try:
            conn.rollback()
        except psycopg.Error:
            pass
        tjeneste.pool.gi_tilbake(conn)


# ---------------------------------------------------------------------------
# Plattformeieren
# ---------------------------------------------------------------------------

def katalog_endepunkt(tjeneste, request):
    """GET /v1/plattform/pliktkatalog."""
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        from .plattform_http import _eierles
        _eierles(tjeneste, request, conn, rid)
        return kanonisk_json({"maler": katalog(conn),
                              "myndigheter": list(MYNDIGHETER),
                              "request_id": rid}, 200,
                             {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def _eier_skriv(tjeneste, request, fn):
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        try:
            with conn.transaction():
                feil = fn(conn, bid, k)
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        except (psycopg.errors.CheckViolation,
                psycopg.errors.ForeignKeyViolation):
            return _feil("request_feilformet", rid, 400)
        if feil:
            return _feil("request_feilformet", rid, 400, detalj=feil)
        return _ok_lagret(conn, {"maler": katalog(conn)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def _tekst(k, felt, maks):
    v = k.get(felt)
    if not isinstance(v, str) or not v.strip() or len(v.strip()) > maks:
        return None
    return v.strip()


def _dato(k, felt):
    v = k.get(felt)
    try:
        return datetime.date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        return None


def mal_endepunkt(tjeneste, request):
    """POST /v1/plattform/pliktkatalog/mal — legg til eller rett en mal."""
    def fn(conn, bid, k):
        nokkel = k.get("nokkel")
        if not isinstance(nokkel, str) or not _NOKKEL.match(nokkel):
            return "nokkel"
        tittel = _tekst(k, "tittel", 200)
        hjemmel = _tekst(k, "hjemmel", 300)
        kilde = _tekst(k, "kilde_url", 500)
        if not tittel:
            return "tittel"
        if not hjemmel:
            return "hjemmel"
        if not kilde or not kilde.startswith("https://") or " " in kilde:
            return "kilde_url"
        if k.get("myndighet") not in MYNDIGHETER:
            return "myndighet"
        former = k.get("orgformer", [])
        if not isinstance(former, list) or not all(
                isinstance(f, str) and _ORGFORM.match(f) for f in former):
            return "orgformer"
        flagg = [k.get("krever_mva", False), k.get("krever_ansatte", False),
                 k.get("aktiv", True)]
        if not all(isinstance(x, bool) for x in flagg):
            return "krever_mva/krever_ansatte/aktiv"
        koder = k.get("naeringskoder", [])
        if not isinstance(koder, list) or len(koder) > 30 or not all(
                isinstance(x, str) and _NAERING.match(x) for x in koder):
            return "naeringskoder"
        conn.execute(
            "SELECT plattform_pliktmal_sett(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (bid, nokkel, tittel, k["myndighet"], hjemmel, kilde,
             sorted(set(former)), *flagg))
        conn.execute("SELECT plattform_pliktnaering_sett(%s,%s,%s)",
                     (bid, nokkel, sorted(set(koder))))
        return None
    return _eier_skriv(tjeneste, request, fn)


def frist_endepunkt(tjeneste, request):
    """POST /v1/plattform/pliktkatalog/frist — {nokkel, periode, frist}."""
    def fn(conn, bid, k):
        periode = _tekst(k, "periode", 100)
        frist = _dato(k, "frist")
        if not isinstance(k.get("nokkel"), str):
            return "nokkel"
        if not periode:
            return "periode"
        if frist is None:
            return "frist"
        conn.execute("SELECT plattform_pliktfrist_sett(%s,%s,%s,%s)",
                     (bid, k["nokkel"], periode, frist))
        return None
    return _eier_skriv(tjeneste, request, fn)


def frist_slett_endepunkt(tjeneste, request):
    """POST /v1/plattform/pliktkatalog/frist/slett — {nokkel, frist}.
    En frist som alt er registrert hos et firma, står der fortsatt —
    katalogen er kilden for NYE registreringer, ikke for firmaenes egne."""
    def fn(conn, bid, k):
        frist = _dato(k, "frist")
        if not isinstance(k.get("nokkel"), str) or frist is None:
            return "frist"
        conn.execute("SELECT plattform_pliktfrist_slett(%s,%s,%s)",
                     (bid, k["nokkel"], frist))
        return None
    return _eier_skriv(tjeneste, request, fn)


MAKS_STEG = 8


def veiledning_endepunkt(tjeneste, request):
    """POST /v1/plattform/pliktkatalog/veiledning —
    {nokkel, steg: [tekst …], skjema_navn?, skjema_url?}. Tomme steg og
    ingen lenke fjerner veiledningen."""
    def fn(conn, bid, k):
        if not isinstance(k.get("nokkel"), str):
            return "nokkel"
        steg = k.get("steg", [])
        if not isinstance(steg, list) or not all(
                isinstance(x, str) for x in steg):
            return "steg"
        steg = [x.strip() for x in steg if x.strip()]
        if len(steg) > MAKS_STEG or any(len(x) > 300 for x in steg):
            return "steg"
        navn, url = k.get("skjema_navn"), k.get("skjema_url")
        for v in (navn, url):
            if v is not None and not isinstance(v, str):
                return "skjema"
        navn, url = (navn or "").strip(), (url or "").strip()
        if bool(navn) != bool(url):
            return "skjema"         # knappen trenger både tekst og adresse
        if url and (not url.startswith("https://") or " " in url
                    or len(url) > 500 or len(navn) > 80):
            return "skjema"
        conn.execute(
            "SELECT plattform_pliktveiledning_sett(%s,%s,%s,%s,%s)",
            (bid, k["nokkel"], steg, navn or None, url or None))
        return None
    return _eier_skriv(tjeneste, request, fn)


# ---------------------------------------------------------------------------
# Oppstartsstegene (247) — plattformeierens
# ---------------------------------------------------------------------------

def oppstart_katalog_endepunkt(tjeneste, request):
    """GET /v1/plattform/oppstartssteg."""
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        from .plattform_http import _eierles
        _eierles(tjeneste, request, conn, rid)
        return kanonisk_json({"steg": oppstartssteg(conn),
                              "request_id": rid}, 200,
                             {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def oppstart_sett_endepunkt(tjeneste, request):
    """POST /v1/plattform/oppstartssteg — legg til eller rett et steg:
    {nokkel, tittel, hjemmel, orgformer, dager, steg, skjema_navn,
    skjema_url, aktiv}. Firmaer som alt har steget, beholder sin utgave."""
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg
        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)

        def feil(felt):
            return _feil("request_feilformet", rid, 400, detalj=felt)
        nokkel = k.get("nokkel")
        if not isinstance(nokkel, str) or not _NOKKEL.match(nokkel):
            return feil("nokkel")
        tittel = _tekst(k, "tittel", 160)
        hjemmel = _tekst(k, "hjemmel", 300)
        navn = _tekst(k, "skjema_navn", 80)
        url = _tekst(k, "skjema_url", 500)
        if not tittel:
            return feil("tittel")
        if not hjemmel:
            return feil("hjemmel")
        if not navn or not url or not url.startswith("https://") \
                or " " in url:
            return feil("skjema")
        dager = k.get("dager")
        if isinstance(dager, bool) or not isinstance(dager, int) \
                or not 1 <= dager <= 365:
            return feil("dager")
        former = k.get("orgformer", [])
        if not isinstance(former, list) or not all(
                isinstance(f, str) and _ORGFORM.match(f) for f in former):
            return feil("orgformer")
        steg = k.get("steg", [])
        if not isinstance(steg, list) or not all(
                isinstance(x, str) for x in steg):
            return feil("steg")
        steg = [x.strip() for x in steg if x.strip()]
        if len(steg) > MAKS_STEG or any(len(x) > 300 for x in steg):
            return feil("steg")
        aktiv = k.get("aktiv", True)
        if not isinstance(aktiv, bool):
            return feil("aktiv")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_oppstartssteg_sett("
                    "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (bid, nokkel, tittel, hjemmel, sorted(set(former)),
                     dager, steg, navn, url, aktiv))
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400)
        return _ok_lagret(conn, {"steg": oppstartssteg(conn)}, rid)
    return _med_conn(tjeneste, rid, kjor)
