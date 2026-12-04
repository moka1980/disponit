"""Kundevakten (253): følg med på kundene og leverandørene, av seg selv.

Eier 29/11: «vi må lage noe som de ikke kan få andre steder». En chatbot
svarer når du spør; den slår ikke opp i Brønnøysundregistrene hver natt og
sier ifra den dagen kunden din går konkurs.

TRE VEIER INN:

* `POST /v1/kundevakt/sjekk` {orgnummer} — «Sjekk et firma»: ett oppslag,
  svaret på skjermen, med det hun bør vite i klartekst. Inngangen.
* `POST /v1/kundevakt/folg` {motpart_id, fulgt, rolle} — «Følg med på
  dette firmaet». Fra da slår vakten opp selv, én gang i døgnet.
* `drift/kundevakt.py` — nattarbeideren, kalt fra evidensreaperens timer.

BYGGER PÅ M-48 (116). Motparten står i M-48s register, og HVERT oppslag
går gjennom M-48s dører: reserver (med formål og hjemmel) → hent →
fullfør → ny profilversjon når profilen er en annen. Reservasjonen
committes FØR forespørselen går ut (M-48s viktigste detalj), og firmaets
ferskhetsvindu avgjør om oppslaget i det hele tatt skjer.

TILSTANDEN vakten leser, er bredere enn M-48s profil: adresse, daglig
leder, styreleder, MVA-registrering og siste innsendte årsregnskap — fra
samme registrerte vert, alt åpne foretaksdata. `endringer()` sammenligner
forrige tilstand med denne og gir hendelsene som blir varsler.

INGEN SCORE (M-48s dom 2). `flagg()` sier hva registrene SIER — aldri hva
firmaet er godt for. Flaten sier det samme i klartekst.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import uuid as uuidlib

#: Hjemmelen som står på hvert oppslag vakten gjør (116, dom 3).
HJEMMEL = ("Berettiget interesse: kontroll av motpart i et avtaleforhold."
           " Åpne foretaksdata fra Brønnøysundregistrene.")
ROLLER = ("kunde", "leverandor", "annen")
MAKS_FULGTE = 200
_ORGNR = re.compile(r"^[0-9]{9}$")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:kundevakt:motpart")

#: M-48s standardkrav når firmaet ikke har satt egne: ett oppslag i døgnet
#: per motpart, og vurderingsfristene så romslige at kundevakten ikke
#: fyller M-48s funnliste med «uvurdert motpart» — vakten gjør ingen
#: kredittvurdering.
STANDARDKRAV = (24, 3650, 3650, 50_000_000,
                ["foretaksregister", "manuell_gjennomgang"])

ENHET = "/enhetsregisteret/api/enheter/{orgnr}"
ROLLESTI = "/enhetsregisteret/api/enheter/{orgnr}/roller"
REGNSKAP = "/regnskapsregisteret/regnskap/{orgnr}"


def motpart_id(tenant: str, orgnr: str) -> uuidlib.UUID:
    return uuidlib.uuid5(_NS, f"{tenant}\x1f{orgnr}")


# ---------------------------------------------------------------------------
# Registeret → tilstand (rene funksjoner)
# ---------------------------------------------------------------------------

def _adresse(doc: dict) -> str | None:
    a = doc.get("forretningsadresse") or doc.get("postadresse") or {}
    deler = [", ".join(x for x in (a.get("adresse") or []) if x),
             " ".join(x for x in (a.get("postnummer"), a.get("poststed"))
                      if x)]
    tekst = ", ".join(x for x in deler if x)
    return tekst or None


def _person(rolle: dict) -> str | None:
    n = (rolle.get("person") or {}).get("navn") or {}
    deler = [n.get("fornavn"), n.get("mellomnavn"), n.get("etternavn")]
    tekst = " ".join(x for x in deler if x)
    return tekst or None


def tolk_roller(doc: dict) -> dict:
    """Daglig leder og styreleder fra rollesvaret. Fratrådte og
    avregistrerte roller teller ikke."""
    ut = {"daglig_leder": None, "styreleder": None}
    for gruppe in doc.get("rollegrupper") or []:
        for r in gruppe.get("roller") or []:
            if r.get("fratraadt") or r.get("avregistrert"):
                continue
            kode = (r.get("type") or {}).get("kode")
            if kode == "DAGL" and ut["daglig_leder"] is None:
                ut["daglig_leder"] = _person(r)
            elif kode == "LEDE" and ut["styreleder"] is None:
                ut["styreleder"] = _person(r)
    return ut


def tolk_tilstand(doc: dict, roller: dict | None) -> dict:
    """Enhetssvaret (+ rollene, når de ble lest) → det vakten lagrer og
    sammenligner. Bare åpne foretaksdata, bare det flaten viser."""
    form = doc.get("organisasjonsform") or {}
    siste = doc.get("sisteInnsendteAarsregnskap")
    t = {
        "navn": str(doc.get("navn") or "").strip() or None,
        "orgform": str(form.get("kode") or "").upper() or None,
        "slettet": bool(doc.get("slettedato")),
        "konkurs": bool(doc.get("konkurs")),
        "tvangsavvikling": bool(
            doc.get("underTvangsavviklingEllerTvangsopplosning")),
        "avvikling": bool(doc.get("underAvvikling")),
        "adresse": _adresse(doc),
        "mva": bool(doc.get("registrertIMvaregisteret")),
        "ansatte": doc.get("antallAnsatte")
        if isinstance(doc.get("antallAnsatte"), int) else None,
        "stiftet": doc.get("stiftelsesdato")
        or doc.get("registreringsdatoEnhetsregisteret"),
        "siste_aarsregnskap": str(siste) if siste else None,
        "naering": (doc.get("naeringskode1") or {}).get("beskrivelse"),
        # Ble rollene lest? Uten dem sammenlignes ikke navnene — et
        # oppslag som feilet, er ikke et lederskifte.
        "roller_lest": roller is not None,
        "daglig_leder": (roller or {}).get("daglig_leder"),
        "styreleder": (roller or {}).get("styreleder"),
    }
    return t


def tolk_regnskap(doc) -> dict | None:
    """Siste årsregnskap fra Regnskapsregisteret: selskapsregnskapet
    foran konsernregnskapet, nyeste periode først."""
    if not isinstance(doc, list) or not doc:
        return None

    def nokkel(r):
        return ((r.get("regnskapstype") or "") == "SELSKAP",
                (r.get("regnskapsperiode") or {}).get("tilDato") or "")
    r = max((x for x in doc if isinstance(x, dict)), key=nokkel, default=None)
    if r is None:
        return None
    res = r.get("resultatregnskapResultat") or {}
    drift = (res.get("driftsresultat") or {})
    ek = ((r.get("egenkapitalGjeld") or {}).get("egenkapital") or {})

    def tall(v):
        return int(v) if isinstance(v, (int, float)) else None
    return {
        "aar": ((r.get("regnskapsperiode") or {}).get("tilDato") or "")[:4]
        or None,
        "valuta": r.get("valuta") or "NOK",
        "driftsinntekter": tall((drift.get("driftsinntekter") or {})
                                .get("sumDriftsinntekter")),
        "aarsresultat": tall(res.get("aarsresultat")),
        "egenkapital": tall(ek.get("sumEgenkapital")),
    }


#: (felt, art, alvor når det slår TIL, alvor når det slår FRA)
_BRYTERE = (("konkurs", "konkurs", "kritisk"),
            ("tvangsavvikling", "tvangsavvikling", "kritisk"),
            ("avvikling", "avvikling", "viktig"),
            ("slettet", "slettet", "kritisk"))


def endringer(gammel: dict | None, ny: dict) -> list[dict]:
    """Hva er annerledes enn sist? Første lesing er ingen endring."""
    if not gammel:
        return []
    ut = []
    for felt, art, alvor in _BRYTERE:
        if ny.get(felt) and not gammel.get(felt):
            ut.append({"art": art, "alvor": alvor, "fra": None, "til": None})
    # Var noe alvorlig, og er ingenting det nå? Det er også en nyhet.
    if any(gammel.get(f) for f, _a, _l in _BRYTERE) \
            and not any(ny.get(f) for f, _a, _l in _BRYTERE):
        ut.append({"art": "friskmeldt", "alvor": "info",
                   "fra": None, "til": None})

    def tekstfelt(felt, art, alvor):
        a, b = gammel.get(felt), ny.get(felt)
        if a and b and a != b:
            ut.append({"art": art, "alvor": alvor, "fra": a, "til": b})
    tekstfelt("navn", "navn", "viktig")
    tekstfelt("adresse", "adresse", "info")
    tekstfelt("siste_aarsregnskap", "aarsregnskap", "info")
    # Navnene sammenlignes bare når rollene ble lest BEGGE ganger.
    if gammel.get("roller_lest") and ny.get("roller_lest"):
        for felt, art, alvor in (("daglig_leder", "daglig_leder", "viktig"),
                                 ("styreleder", "styreleder", "info")):
            a, b = gammel.get(felt), ny.get(felt)
            if a != b and (a or b):
                ut.append({"art": art, "alvor": alvor, "fra": a, "til": b})
    if gammel.get("mva") is True and ny.get("mva") is False:
        ut.append({"art": "mva", "alvor": "viktig", "fra": "registrert",
                   "til": "ikke registrert"})
    elif gammel.get("mva") is False and ny.get("mva") is True:
        ut.append({"art": "mva", "alvor": "info", "fra": "ikke registrert",
                   "til": "registrert"})
    return ut


def flagg(t: dict | None, idag: datetime.date) -> list[dict]:
    """Det hun bør vite, i rekkefølge etter alvor. `rod` = stopp og tenk,
    `gul` = verdt å vite. Ingen flagg = registrene sier ikke noe spesielt
    — det er ikke det samme som at firmaet er trygt."""
    if not t:
        return []
    ut = [{"niva": "rod", "kode": k} for k in
          ("konkurs", "tvangsavvikling", "avvikling", "slettet") if t.get(k)]
    stiftet = None
    try:
        stiftet = datetime.date.fromisoformat(str(t.get("stiftet"))[:10])
    except ValueError:
        stiftet = None
    if stiftet and (idag - stiftet).days < 365:
        ut.append({"niva": "gul", "kode": "ungt"})
    # ÅRSREGNSKAPET: fristen er 31. juli året etter. Fra september skal
    # fjorårets være inne; før det er det året før.
    if t.get("orgform") in ("AS", "ASA") and stiftet:
        ventet = idag.year - 1 if idag.month >= 9 else idag.year - 2
        siste = t.get("siste_aarsregnskap")
        if stiftet.year <= ventet and (
                not siste or not siste.isdigit() or int(siste) < ventet):
            ut.append({"niva": "gul", "kode": "aarsregnskap_mangler",
                       "aar": str(ventet)})
    r = t.get("regnskap") or {}
    if isinstance(r.get("egenkapital"), int) and r["egenkapital"] < 0:
        ut.append({"niva": "gul", "kode": "negativ_egenkapital"})
    # ENKELTPERSONFORETAK (eier 4/12/2026: «også viktig for å sjekke om de
    # går konkurs, når de ble opprettet og om de har god økonomi»).
    # Konkurs og alder svarer registeret på som for alle andre. ØKONOMIEN
    # gjør det ikke: et ENK har som regel ingen plikt til å sende
    # årsregnskap, så det finnes ikke noe å vise. Å tie om det ville sett
    # ut som «ingen anmerkninger». Flagget sier hva som mangler og hvorfor
    # det betyr noe — eieren hefter personlig.
    if t.get("orgform") == "ENK" and not t.get("siste_aarsregnskap") \
            and not r:
        ut.append({"niva": "gul", "kode": "enk_uten_regnskap"})
    return ut


# ---------------------------------------------------------------------------
# Oppslaget
# ---------------------------------------------------------------------------

class Registerfeil(Exception):
    """Forespørselen kom ikke fram, eller svaret var ikke lesbart."""


def les_register(vert: str, orgnr: str, *, med_regnskap: bool = False):
    """Enheten (+ rollene, + regnskapet når det bes om) fra den registrerte
    verten. -> (raa_enhet, tilstand, regnskap) eller None når foretaket
    ikke finnes. Kaster `Registerfeil` når selve ENHETEN ikke lot seg lese;
    roller og regnskap er tillegg, og feiler de, står feltene tomme."""
    from . import ssrf

    def hent(klient, sti):
        r = klient.get(f"https://{vert}{sti.format(orgnr=orgnr)}",
                       headers={"Accept": "application/json"})
        return r.status_code, ssrf.les_begrenset(r)

    klient = ssrf.lag_klient()
    try:
        try:
            status, raa = hent(klient, ENHET)
            if status in (404, 410):
                return None
            if status != 200:
                raise Registerfeil(f"status {status}")
            doc = json.loads(raa)
            if not isinstance(doc, dict) \
                    or str(doc.get("organisasjonsnummer")) != orgnr:
                raise Registerfeil("svaret gjaldt et annet foretak")
        except (ssrf.SsrfAvvist, OSError, ValueError) as e:
            raise Registerfeil(type(e).__name__) from e
        roller = None
        try:
            status, r_raa = hent(klient, ROLLESTI)
            if status == 200:
                roller = tolk_roller(json.loads(r_raa))
        except (ssrf.SsrfAvvist, OSError, ValueError):
            roller = None
        regnskap = None
        if med_regnskap:
            try:
                status, g_raa = hent(klient, REGNSKAP)
                if status == 200:
                    regnskap = tolk_regnskap(json.loads(g_raa))
            except (ssrf.SsrfAvvist, OSError, ValueError):
                regnskap = None
    finally:
        klient.close()
    return raa, tolk_tilstand(doc, roller), regnskap


def _m48_profil(t: dict) -> tuple:
    """Feltene M-48s profilversjon bærer — en ny versjon skrives bare når
    de er annerledes enn sist."""
    if t.get("slettet"):
        status = "slettet"
    elif t.get("avvikling") or t.get("tvangsavvikling"):
        status = "under_avvikling"
    else:
        status = "aktiv" if t.get("stiftet") else "ukjent"
    return (t.get("navn"), t.get("orgform"), status, bool(t.get("konkurs")),
            bool(t.get("tvangsavvikling")))


def sjekk(conn, tenant: str, aktor: str, rid: str, mid: uuidlib.UUID,
          gammel: dict | None, *, formaal: str, varsle: bool,
          med_regnskap: bool = False, les=None) -> dict:
    """ETT oppslag på én motpart, gjennom M-48s dører.

    A. RESERVER, OG COMMIT — før noe går ut (116). Sier firmaets
       ferskhetsvindu nei, skjer ingenting, og svaret er `fersk`.
    B. FORESPØRSELEN, utenfor enhver transaksjon.
    C. FULLFØR, ny profilversjon hvis profilen er en annen, og vaktens
       egen tilstand + hendelser (+ varsler når `varsle`).

    Kalleren har satt tenantkonteksten; den settes på nytt etter hver
    commit (konteksten er SET LOCAL)."""
    import psycopg

    from db.pg import sett_kontekst
    oid = uuidlib.uuid4()
    try:
        vert = conn.execute("SELECT m48_registrert_vert()").fetchone()[0]
        orgnr = conn.execute(
            "SELECT organisasjonsnummer FROM"
            " m48_reserver_oppslag(%s,%s,%s,%s,%s,%s,%s)",
            (tenant, oid, mid, vert, formaal, HJEMMEL, aktor)).fetchone()[0]
    except psycopg.errors.InvalidParameterValue:
        # Innenfor ferskhetsvinduet, eller motparten er deaktivert i
        # M-48. Det er firmaets regel, ikke en feil — prøv igjen i morgen.
        conn.rollback()
        sett_kontekst(conn, tenant, aktor, rid)
        conn.execute("SELECT kundevakt_utsett(%s,%s)", (tenant, mid))
        conn.commit()
        return {"status": "fersk", "tilstand": gammel, "hendelser": []}
    conn.commit()
    sett_kontekst(conn, tenant, aktor, rid)

    svar = None
    try:
        # Slås opp i modulen HER, ikke som standardverdi: porten bytter
        # ut `les_register`, og en standardverdi er bundet for tidlig.
        svar = (les or les_register)(vert, orgnr,
                                     med_regnskap=med_regnskap)
        status = "treff" if svar else "ikke_funnet"
    except Registerfeil:
        status = "feil"

    if status != "treff":
        conn.execute("SELECT m48_fullfor_oppslag(%s,%s,%s,%s,%s)",
                     (tenant, oid, status, None, aktor))
        conn.execute("SELECT kundevakt_utsett(%s,%s)", (tenant, mid))
        conn.commit()
        return {"status": status, "tilstand": gammel, "hendelser": []}

    raa, ny, regnskap = svar
    # Regnskapet hentes bare når et menneske sjekker; nattens oppslag
    # beholder det som sto.
    ny["regnskap"] = regnskap if regnskap is not None \
        else (gammel or {}).get("regnskap")
    conn.execute("SELECT m48_fullfor_oppslag(%s,%s,%s,%s,%s)",
                 (tenant, oid, "treff", hashlib.sha256(raa).hexdigest(),
                  aktor))
    if gammel is None or _m48_profil(gammel) != _m48_profil(ny):
        navn, form, regstatus, konkurs, tvang = _m48_profil(ny)
        if navn and form and re.fullmatch(r"[A-ZÆØÅ]{2,10}", form):
            conn.execute(
                "SELECT m48_registrer_versjon("
                "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (tenant, uuidlib.uuid4(), mid, oid, "foretaksregister",
                 datetime.date.today().isoformat(), navn, form, regstatus,
                 konkurs, tvang, datetime.date.today(), aktor))
    hendelser = endringer(gammel, ny)
    conn.execute("SELECT kundevakt_registrer(%s,%s,%s::jsonb,%s::jsonb,%s)",
                 (tenant, mid, json.dumps(ny), json.dumps(hendelser),
                  varsle))
    conn.commit()
    return {"status": "treff", "tilstand": ny, "hendelser": hendelser}


# ---------------------------------------------------------------------------
# Lesing
# ---------------------------------------------------------------------------

def _motpart(r, idag) -> dict:
    t = r[5]
    return {"motpart_id": str(r[0]), "organisasjonsnummer": r[1],
            "navn": (t or {}).get("navn") or r[2], "rolle": r[3],
            "fulgt": r[4], "tilstand": t, "flagg": flagg(t, idag),
            "sist_sjekket": r[6].isoformat() if r[6] else None}


def svar_for(conn, tenant: str) -> dict:
    idag = datetime.date.today()
    motparter = [_motpart(r, idag) for r in conn.execute(
        "SELECT * FROM kundevakt_liste(%s)", (tenant,)).fetchall()]
    navn = {m["motpart_id"]: m["navn"] for m in motparter}
    hendelser = [{"hendelse_id": r[0], "motpart_id": str(r[1]),
                  "navn": navn.get(str(r[1])), "art": r[2], "alvor": r[3],
                  "fra": r[4], "til": r[5], "oppdaget": r[6].isoformat()}
                 for r in conn.execute(
                     "SELECT * FROM kundevakt_hendelser(%s,%s)",
                     (tenant, 50)).fetchall()]
    return {"motparter": motparter, "hendelser": hendelser,
            "maks_fulgte": MAKS_FULGTE}


def les_endepunkt(tjeneste, request):
    """GET /v1/kundevakt (decisions:read)."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = svar_for(conn, auth.tenant)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


# ---------------------------------------------------------------------------
# Skriving
# ---------------------------------------------------------------------------

def _sikre_krav(conn, tenant: str, aktor: str) -> None:
    """M-48 nekter oppslag for et firma uten egne krav (116, dom 4).
    Kundevakten setter standardkravene første gang — synlig i M-48 med
    navn og tidspunkt, og firmaet kan endre dem der."""
    if conn.execute("SELECT 1 FROM m48_kravene(%s)", (tenant,)).fetchone():
        return
    conn.execute("SELECT m48_sett_krav(%s,%s,%s,%s,%s,%s,%s)",
                 (tenant, *STANDARDKRAV, aktor))


def sjekk_endepunkt(tjeneste, request):
    """POST /v1/kundevakt/sjekk (bestilling:opprett, idem) — {orgnummer}.

    «Sjekk et firma»: motparten registreres i M-48 (er den ny), ett
    oppslag gjøres, og svaret kommer tilbake med det hun bør vite. Firmaet
    FØLGES ikke før hun ber om det."""
    import psycopg

    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil,
                                   _gjenopprett_kontekst, _krev_idem, _kropp,
                                   _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        _krev_idem(request, rid)
        orgnr = re.sub(r"\s+", "", str(_kropp(request).get("orgnummer") or ""))
        if not _ORGNR.match(orgnr):
            return _feil("request_feilformet", rid, 400,
                         detalj="orgnummer er ni siffer")
        mid = motpart_id(tenant, orgnr)
        gammel = None
        finnes = False
        for r in conn.execute("SELECT * FROM kundevakt_liste(%s)",
                              (tenant,)).fetchall():
            if r[0] == mid:
                finnes, gammel = True, r[5]
        _sikre_krav(conn, tenant, bid)
        if not finnes:
            try:
                with conn.transaction():
                    conn.execute(
                        "SELECT m48_registrer_motpart(%s,%s,%s,%s,%s)",
                        (tenant, mid, orgnr, f"Org.nr. {orgnr}", bid))
            except psycopg.errors.UniqueViolation:
                # Står alt i M-48s register under en annen id (lagt inn
                # der). Da følger vakten DEN raden.
                rad = conn.execute(
                    "SELECT motpart_id FROM m48_motpartene(%s,%s)"
                    " WHERE organisasjonsnummer = %s",
                    (tenant, 500, orgnr)).fetchone()
                if rad is None:
                    return _feil("request_feilformet", rid, 400,
                                 detalj="motparten kunne ikke registreres")
                mid = rad[0]
            conn.execute("SELECT kundevakt_sett(%s,%s,%s,%s,%s,%s)",
                         (tenant, mid, orgnr, None, None, bid))
        conn.commit()
        _gjenopprett_kontekst(conn, tenant, bid, rid)
        ut = sjekk(conn, tenant, bid, rid, mid, gammel, formaal="onboarding",
                   varsle=False, med_regnskap=True)
        _gjenopprett_kontekst(conn, tenant, bid, rid)
        if ut["status"] == "ikke_funnet":
            return _feil("ikke_funnet", rid, 404, detalj="orgnummer")
        if ut["status"] == "feil" and not ut["tilstand"]:
            return _feil("register_utilgjengelig", rid, 503)
        rad = next(r for r in conn.execute(
            "SELECT * FROM kundevakt_liste(%s)", (tenant,)).fetchall()
            if r[0] == mid)
        return _ok({"motpart": _motpart(rad, datetime.date.today()),
                    # `fersk` = firmaets ferskhetsvindu sa at svaret fra
                    # tidligere i dag er nytt nok.
                    "oppslag": ut["status"]}, rid)
    return _med_conn(tjeneste, rid, kjor)


def folg_endepunkt(tjeneste, request):
    """POST /v1/kundevakt/folg (bestilling:opprett) —
    {motpart_id, fulgt: ja/nei, rolle?}."""
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _feil, _kropp,
                                   _med_conn, _ok_lagret)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        k = _kropp(request)
        try:
            mid = uuidlib.UUID(str(k.get("motpart_id")))
        except ValueError:
            return _feil("request_feilformet", rid, 400, detalj="motpart_id")
        fulgt, rolle = k.get("fulgt"), k.get("rolle")
        if not isinstance(fulgt, bool):
            return _feil("request_feilformet", rid, 400, detalj="fulgt")
        if rolle is not None and rolle not in ROLLER:
            return _feil("request_feilformet", rid, 400, detalj="rolle")
        rader = conn.execute("SELECT * FROM kundevakt_liste(%s)",
                             (tenant,)).fetchall()
        rad = next((r for r in rader if r[0] == mid), None)
        if rad is None:
            return _feil("ikke_funnet", rid, 404, detalj="motpart_id")
        if fulgt and not rad[4] \
                and sum(1 for r in rader if r[4]) >= MAKS_FULGTE:
            return _feil("request_feilformet", rid, 400,
                         detalj=f"høyst {MAKS_FULGTE} firmaer kan følges")
        with conn.transaction():
            conn.execute("SELECT kundevakt_sett(%s,%s,%s,%s,%s,%s)",
                         (tenant, mid, rad[1], rolle, fulgt, bid))
        return _ok_lagret(conn, svar_for(conn, tenant), rid)
    return _med_conn(tjeneste, rid, kjor)
