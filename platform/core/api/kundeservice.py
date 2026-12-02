"""M-17 kundeserviceagentens API (migrasjon 102, PR-A).

Ni endepunkter: tre leseveier og seks skriveveier. Ingen av dem rører en
tabell direkte — hver gjør nøyaktig ett kall mot en
`disponit_kundeservice_eier`-eid SECURITY DEFINER-dør i 102, og runtime
har ingen tabellrettigheter i det hele tatt (SP-7,
090/091/096/100/101-formen).

MODULEN SENDER INGENTING. Det er v1-dommen, og den er en EGENSKAP VED
DENNE FILEN og ikke bare en intensjon: her finnes ingen SMTP-klient,
ingen import av `smtplib`/`email`/`httpx`/`urllib`, ingen mottakeradresse
og ingen utgående kø. Et automatisk svar til en kunde er en uttalelse på
firmaets vegne; M-57 har alt formen — utkastet lagres, et menneske sender
— og den formen gjelder her av samme grunn. Porten `modulen_sendte_svar`
i `test_m17_kundeservice.py` måler fraværet statisk (AST) og
funksjonelt.

PERSONDATA KRYPTERES HER, ALDRI I BASEN (058/088-formen). Emne, kropp og
utkastets tekst går inn i dørene som ferdig ciphertext fra
`db.kryptering`, og ut igjen som ciphertext som dekrypteres her.
Databasen har aldri tenantens DEK i klartekst, og en SQL-injeksjon som
kom seg forbi RLS ville fått bytes den ikke kan åpne.

AVSENDEREN LAGRES SOM HASH, og hashen regnes HER — ikke i basen. Døren
avviser alt som ikke er 64 hex-tegn, så en kaller som sendte adressen
rått ville fått 409, ikke en stille lagring.

DET UAVKLARTE GÅR TIL M-37s KØ. Ikke til en tabell som heter noe annet.
`m17_til_unntakskoe` skriver i `unntak` med en KRYPTERT payload som bare
bærer henvendelsens id, kanalen og saksbehandlerens egen setning — aldri
kundens tekst. En kopi av teksten i køen ville vært det samme
persondatasettet i to lagre med hver sin retensjon.

SCOPENE ER GJENBRUKT, IKKE NYE.

  * LESINGEN bærer `decisions:read`. Kundeservicekøen er tenantens
    alminnelige arbeidsflate — den som svarer kunder skal se den, og det
    er `leser`-rollens klasse. Til forskjell fra M-13s
    avstemmingsregister er dette ikke virksomhetens pengestrøm, og til
    forskjell fra M-34s kontrollregister er det ikke revisjonsmateriale.
  * SELVE INNHOLDET bærer likevel `kundeservice:innhold` — ET NYTT
    SCOPE, og det eneste her. Å se KØEN (hvem spurte, når, hvor gammelt)
    er en annen handling enn å lese hva kunden SKREV, og den andre er
    persondata. Uten skillet ville enhver som kan se en liste også kunne
    lese hver eneste kundetekst. MERK at scopet er den ENESTE gjerdet i
    PR-A: selve lesingen spores ikke (se `innhold_endepunkt` og 102s
    hode for hvorfor), så hvem som HAR lest en kundes tekst er ikke
    kjent. Gapet er navngitt, ikke skjult.
  * SKRIVINGEN bærer `bestilling:opprett` — scopet `admin` allerede har,
    og som allerede står i `BROWSER_MUTASJONSSCOPES`. Samme presedens som
    M-21 (096), M-34 (100) og M-13 (101).

SP-2 PÅ SKRIVEVEIENE SOM FØDER EN RAD: `henvendelse_id` og `utkast_id`
utledes deterministisk av Idempotency-Key-en. En dobbelt registrert
henvendelse ville sett ut som at kunden spurte to ganger — og da svarer
noen to ganger.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid as uuidlib

import psycopg

#: Taket for hvor mange henvendelser køflaten viser. Dørens tak er 1000;
#: dette er flatens. SAMMENDRAGET TELLER LIKEVEL ALT — det er hele
#: grunnen til at `m17_kostatus` er en egen dør.
MAKS_KOE = 200

#: Lengdegrensene på kundens egen tekst og på våre egne felter.
MAKS_EKSTERN_REF = 300
MAKS_AVSENDER = 400
MAKS_EMNE = 1000
MAKS_KROPP = 100_000
MAKS_UTKAST = 100_000
MAKS_BEGRUNNELSE = 2000
MAKS_KUNNSKAPSREF = 50
MAKS_KUNNSKAPSREF_LENGDE = 200

#: SPEIL av CHECK-ene i 102. Speilene finnes for at feilen skal bli 400 og
#: ikke 409: en ukjent verdi er en feilformet forespørsel, ikke en
#: tilstand som sier nei. Dørenes CHECK er fortsatt den bindende.
KANALER = ("epost", "skjema", "telefon", "chat")
PRIORITETER = ("kritisk", "hoy", "normal", "lav")
TEMAER = ("faktura", "leveranse", "teknisk", "salg", "klage", "annet")
HANDLINGSTYPER = ("svar_kreves", "til_info", "oppgave", "mote",
                  "nyhetsbrev", "mistenkelig")
#: ARC B (160): `godkjent` er et menneskes ja til at PLATTFORMEN sender
#: innenfor policyen. `sendt` er bokføringens ord (PR 5), aldri en dom.
UTKASTSTATUS = ("forkastet", "brukt_manuelt", "godkjent")
LUKKEUTFALL = ("besvart", "ikke_aktuell")

#: SP-2-navnerommet.
_M17_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:m17:kundeservice")

#: AAD-skillet for køens payload. Uten et eget formål ville en
#: køpayload kunnet dekodes som en henvendelses-payload og omvendt —
#: samme dom som `krypter_bytes`' `formaal` (#162).
_AAD_KOE = b"m17:unntakskoe"
#: 160: avsenderadressen, kryptert med tenantens DEK. Klartekst lever i
#: forespørselen og i claim-svaret til eiermodulen — aldri i basen.
_AAD_AVSENDER = b"m17:avsender"


_HASH = re.compile(r"[0-9a-f]{64}")


def _avsendermaske(adresse: str) -> str:
    """`k****@domene` av den normaliserte adressen (M-44s form)."""
    norm = adresse.strip().lower()
    if "@" in norm and norm.index("@") > 0:
        return norm[0] + "****" + norm[norm.index("@"):]
    return norm[:1] + "****" + norm[-2:]


def _utled(art: str, tenant: str, nokkel: str) -> uuidlib.UUID:
    return uuidlib.uuid5(_M17_NS, f"{art}\x1f{tenant}\x1f{nokkel}")


def _tekst(kropp, felt: str, rid, maks: int) -> str:
    from .policyadmin_http import _Avbrudd, _feil
    verdi = kropp.get(felt)
    if not isinstance(verdi, str) or not verdi.strip() or len(verdi) > maks:
        raise _Avbrudd(_feil("request_feilformet", rid,
            detalj=f"«{felt}»: mangler eller er ugyldig"))
    return verdi


def _valg(kropp, felt: str, rid, lovlige: tuple[str, ...]) -> str:
    from .policyadmin_http import _Avbrudd, _feil
    verdi = kropp.get(felt)
    if verdi not in lovlige:
        raise _Avbrudd(_feil("request_feilformet", rid,
            detalj=f"«{felt}»: må være ett av "
            f"{', '.join(map(str, lovlige))}"))
    return verdi


def _sti_uuid(request, navn: str, rid) -> uuidlib.UUID:
    from .policyadmin_http import _Avbrudd, _feil
    try:
        return uuidlib.UUID(str(request.path_params.get(navn)))
    except (ValueError, TypeError):
        raise _Avbrudd(_feil("request_feilformet", rid))


def _avsenderhash(verdi: str) -> str:
    """Avsenderen som sha256 over den NORMALISERTE adressen.

    Normaliseringen (trim + lowercase) er det som gjør at
    «Kunde@Eksempel.no» og «kunde@eksempel.no » er den samme avsenderen.
    Uten den ville registeret hatt to «kunder» som er én, og
    gjenkjenning på tvers av henvendelser — hele grunnen til at hashen
    finnes — ville sviktet på det vanligste tilfellet.
    """
    return hashlib.sha256(verdi.strip().lower().encode("utf-8")).hexdigest()


#: De ENESTE feilklassene dørene bruker som DOM (089/096/100/101s liste).
_DOERDOMMER = (
    psycopg.errors.IntegrityConstraintViolation,
    psycopg.errors.CheckViolation,
    psycopg.errors.InsufficientPrivilege,
)


def _doerfeil(e, rid):
    from .policyadmin_http import _Avbrudd, _doerdetalj, _feil
    if isinstance(e, psycopg.errors.UniqueViolation):
        return _Avbrudd(_feil("idempotenskonflikt", rid,
                              detalj=_doerdetalj(e)))
    if isinstance(e, psycopg.errors.ForeignKeyViolation):
        return _Avbrudd(_feil("ikke_funnet", rid, 404,
                              detalj=_doerdetalj(e)))
    if isinstance(e, psycopg.errors.InvalidParameterValue):
        # Dørenes egne RAISE-er: «besvart» uten brukt utkast, en lukket
        # henvendelse i køen, et utkast som alt er avgjort, en avsender
        # som ikke er en hash. Kroppen ER velformet — det er
        # innholdskravet basen håndhever som sier nei.
        return _Avbrudd(_feil("henvendelse_ulovlig_tilstand", rid, 409,
                              detalj=_doerdetalj(e)))
    if isinstance(e, _DOERDOMMER):
        return _Avbrudd(_feil("henvendelse_ulovlig_tilstand", rid, 409,
                              detalj=_doerdetalj(e)))
    return None


def _dek(conn, tenant):
    from db import kryptering
    return kryptering.hent_eller_opprett_aktiv_dek(conn, tenant)


def _krypter(dek, key_id, tenant, tekst, *, aad=None):
    from db import kryptering
    return kryptering.krypter(dek, {"t": tekst}, tenant, key_id,
                              ekstra_aad=aad)


def _koens_emner(conn, tenant: str) -> dict:
    """{henvendelse_id: emne} for køens rader (206). Én DEK per key_id,
    og én uleselig rad feller ikke køen — den står uten emne."""
    from db import kryptering
    deker, ut = {}, {}
    for hid, ct, nonce, key_id in conn.execute(
            "SELECT * FROM m17_koens_emner(%s,%s)",
            (tenant, MAKS_KOE)).fetchall():
        try:
            dek = deker.get(key_id)
            if dek is None:
                dek = deker[key_id] = kryptering.hent_dek(conn, tenant, key_id)
            ut[str(hid)] = kryptering.dekrypter(
                dek, bytes(ct), bytes(nonce), tenant, key_id)["t"]
        except psycopg.Error:
            raise                   # basen svikter — driftsfeil, ikke en dom
        except Exception:                                   # noqa: BLE001
            ut[str(hid)] = None
    return ut


def _policy_har_svar(conn, tenant: str) -> bool:
    """Én aktiv policy, og den nevner `kundeservice.svar.send`."""
    import json as _json
    rader = conn.execute(
        "SELECT innhold FROM policyer WHERE tenant=%s AND aktiv",
        (tenant,)).fetchall()
    if len(rader) != 1:
        return False
    innhold = rader[0][0]
    if isinstance(innhold, (str, bytes)):
        innhold = _json.loads(innhold)
    return any(h.get("id") == "kundeservice.svar.send"
               for h in (innhold or {}).get("handlinger") or [])


def svar_for(conn, tenant: str, *, med_emne: bool = False) -> dict:
    """Køflatens tilstand i én transaksjon, gjennom to lesedører.

    KROPPEN FØLGER IKKE MED. Den hentes av en EGEN dør per henvendelse,
    bak sitt eget scope. Et listekall som dro med seg hver eneste
    kundetekst ville gjort ett skjermbilde til en full eksport av
    persondata — og det er en helt annen handling enn å se køen.

    EMNET FØLGER MED BARE FOR DEN SOM HAR INNHOLDSSCOPET (206, eiers
    beslutning 16/9): nøkkelen `emne` finnes da på hver rad. Uten scopet
    finnes den ikke — køen er som før.
    """
    s = conn.execute("SELECT * FROM m17_kostatus(%s)", (tenant,)).fetchone()
    koe = [
        {"henvendelse_id": str(r[0]), "kanal": r[1], "ekstern_ref": r[2],
         "mottatt": r[3].isoformat(), "avsender_hash": r[4],
         "alder_dogn": r[5], "prioritet": r[6], "tema": r[7],
         "handlingstype": r[8], "klassifisert_av": r[9],
         "i_unntakskoe": r[10], "antall_utkast": r[11],
         "brukt_utkast": r[12], "apne_funn": list(r[13] or ()),
         # 160: adressen finnes eller mangler — masken, aldri adressen.
         "har_avsender": bool(r[14]), "avsender_maske": r[15],
         "godkjent_utkast": bool(r[16])}
        for r in conn.execute("SELECT * FROM m17_koen(%s,%s)",
                              (tenant, MAKS_KOE)).fetchall()]
    # 225: HVEM HAR SAKEN. Egen dør — køens form er uendret — og navnet
    # slås opp her, så flaten aldri viser en rå bruker-id.
    navn = _medlemsnavn(conn, tenant)
    tildelt = {str(r[0]): r for r in conn.execute(
        "SELECT * FROM m17_tildelingene(%s)", (tenant,)).fetchall()}
    for rad in koe:
        t = tildelt.get(rad["henvendelse_id"])
        rad["tildelt"] = None if t is None else {
            "bruker_id": t[1], "navn": navn.get(t[1]),
            "tildelt_ts": t[3].isoformat()}
    # 231: SVARET GÅR FRA POSTBOKSEN SAKEN KOM INN PÅ, når den kan sende.
    # Flaten må vite det før noen skriver, så knappen kan si hvilken
    # adresse kunden får svaret fra.
    postbokser = postbokser_for(conn, tenant, [
        r["ekstern_ref"] for r in koe
        if r["kanal"] == "epost" and r["ekstern_ref"]])
    for rad in koe:
        rad["svarpostboks"] = (postbokser.get(rad["ekstern_ref"])
                               if rad["kanal"] == "epost" else None)
    if med_emne:
        emner = _koens_emner(conn, tenant)
        for rad in koe:
            rad["emne"] = emner.get(rad["henvendelse_id"])
        # NAVNET PÅ AVSENDEREN, for den som alt får se emnet (eier 2/12:
        # køen viste «e****@gmail.com» mens E-post-siden viste navnet på
        # samme melding). Det leses fra e-posten saken kom fra, i
        # øyeblikket — ingenting nytt lagres, og uten innholdsscopet er
        # køen som før: masken, aldri adressen.
        navnene = avsendernavn_for(conn, tenant, [
            r["ekstern_ref"] for r in koe
            if r["kanal"] == "epost" and r["ekstern_ref"]])
        for rad in koe:
            rad["avsender_navn"] = (navnene.get(rad["ekstern_ref"])
                                    if rad["kanal"] == "epost" else None)
    # ARC B (163): avsenderprofilen — navnet plattformen svarer i.
    a = conn.execute("SELECT * FROM m17_avsenderprofilen(%s)",
                     (tenant,)).fetchone()
    # HAR PLATTFORMEN FULLMAKT TIL Å SENDE? (207) Samme prøve som planrunden
    # gjør før den bestiller (`plan.kundeservice.policy_har_svar`): én aktiv
    # policy som nevner `kundeservice.svar.send`. Uten dette sto «Godkjenn
    # svaret» i flaten mens planrunden stille bestilte ingenting — målt på
    # wcagvakt 16/9.
    svar_fullmakt = _policy_har_svar(conn, tenant)
    # 226: MÅLTALLENE — svartid og volum for de siste 30 døgnene. Tallene
    # gjelder ALT i vinduet, ikke det køen viser. Medianen er `None` når
    # ingenting er besvart; flaten sier det med ord, ikke med «0 min».
    mt = conn.execute("SELECT * FROM m17_maaltall(%s,%s)",
                      (tenant, MAALTALL_DOGN)).fetchone()
    # 260: KAN FLATEN TILBY «FORESLÅ SVAR»? Firmaet har slått det på, og
    # minst én leverandør er aktiv. Forslaget krever innholdsscopet, så
    # uten det er svaret nei uansett.
    ki_paa = False
    if med_emne:
        from . import ki as kimodul
        ki_paa = kimodul.firmaets(conn, tenant)["tilgjengelig"]
    return {
        "ki": {"tilgjengelig": ki_paa},
        "sammendrag": {
            "apne": s[0], "uklassifiserte": s[1], "i_unntakskoe": s[2],
            "kritiske": s[3], "apne_funn": s[4],
            "lukkede_siste_30": s[5],
            # LISTEN ER AVKORTET, OG FLATEN SKAL KUNNE SI DET.
            "vist": len(koe),
            "svar_fullmakt": svar_fullmakt},
        "maaltall": {
            "dogn": mt[0], "mottatt": mt[1], "besvart": mt[2],
            "ikke_aktuelle": mt[3], "median_svartid_min": mt[4],
            "apne": mt[5], "eldste_apne_dogn": mt[6]},
        "koe": koe,
        # RADEN FINNES FØR PROFILEN GJØR DET. `m17_avsenderprofilen`
        # LEFT JOIN-er mot `firma` og faller tilbake på firmanavnet, så
        # den gir en rad så snart FIRMAET finnes — med `svar_til`,
        # `signatur` og `oppdatert` NULL til noen faktisk setter en
        # profil. `a is None` er derfor ikke nok: hver nyregistrert kunde
        # traff `None.isoformat()` og fikk 500 på hele kundeservicekøen.
        # Målt i produksjon 15/9 (wcagvakt). Den gamle tenanten hadde en
        # profilrad, så feilen fantes ikke der den ble sett etter.
        "avsenderprofil": None if a is None else {
            "avsender_navn": a[0], "svar_til": a[1], "signatur": a[2],
            "oppdatert": a[3].isoformat() if a[3] else None}}


MAALTALL_DOGN = 30


def postbokser_for(conn, tenant: str, refs: list) -> dict:
    """{leverandørens melding-id: postboksen den kom inn på} — bare for en
    AKTIV kilde som KAN SVARE (samtykkets egne ord, `kan_svare`). En sak
    uten treff her besvares fra husets adresse, som før (163)."""
    from .epost_kilde import kan_svare
    refs = sorted({str(r) for r in refs if r})
    if not refs:
        return {}
    ut = {}
    for ref, postboks, scope in conn.execute(
            "SELECT m.leverandor_melding_id, k.postboks, k.scope"
            "  FROM epost_melding m JOIN epost_kilde k"
            "    ON k.tenant = m.tenant AND k.kilde_id = m.kilde_id"
            " WHERE m.tenant = %s AND m.leverandor_melding_id = ANY(%s)"
            "   AND m.slettet_ts IS NULL AND k.status = 'aktiv'",
            (tenant, refs)).fetchall():
        if kan_svare(scope):
            ut[str(ref)] = postboks
    return ut


def avsendernavn_for(conn, tenant: str, refs: list) -> dict:
    """{leverandørens melding-id: avsenderens navn, ellers adressen} for
    de levende e-postene bak køens saker. En melding som er slettet eller
    ikke lar seg lese, mangler i svaret — flaten viser da masken."""
    from db import kryptering
    refs = sorted({str(r) for r in refs if r})
    if not refs:
        return {}
    ut, nokler = {}, {}
    for ref, ct, nonce, key_id in conn.execute(
            "SELECT leverandor_melding_id, kropp_kryptert, nonce, key_id"
            "  FROM epost_melding"
            " WHERE tenant = %s AND leverandor_melding_id = ANY(%s)"
            "   AND slettet_ts IS NULL AND kropp_kryptert IS NOT NULL",
            (tenant, refs)).fetchall():
        try:
            if key_id not in nokler:
                nokler[key_id] = kryptering.hent_dek(conn, tenant, key_id)
            p = kryptering.dekrypter(nokler[key_id], bytes(ct), bytes(nonce),
                                     tenant, key_id)
        except Exception:                                   # noqa: BLE001
            continue
        navn = str((p or {}).get("fra_navn") or (p or {}).get("fra") or "")
        if navn.strip():
            ut[str(ref)] = navn.strip()[:120]
    return ut


def _postboksmelding(conn, tenant: str, ref: str):
    """-> (melding_id, postboks) for den levende meldingen saken kom fra,
    i en kilde som kan svare — eller None."""
    from .epost_kilde import kan_svare
    for mid, postboks, scope in conn.execute(
            "SELECT m.melding_id, k.postboks, k.scope"
            "  FROM epost_melding m JOIN epost_kilde k"
            "    ON k.tenant = m.tenant AND k.kilde_id = m.kilde_id"
            " WHERE m.tenant = %s AND m.leverandor_melding_id = %s"
            "   AND m.slettet_ts IS NULL AND k.status = 'aktiv'"
            " ORDER BY m.mottatt_ts DESC NULLS LAST", (tenant, ref)).fetchall():
        if kan_svare(scope):
            return mid, postboks
    return None


def postbokssvar_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/svar-fra-postboks
    (epost:utkast:behandle, idem). Kropp: {"tekst": "..."}.

    MENNESKETS EGET SVAR, FRA POSTBOKSEN SAKEN KOM INN PÅ (231). Det samme
    som e-postflatens «Send» (eiervedtak 10/9: ingen policyport for et svar
    et menneske skriver og sender selv), bare startet fra saken. ÉN
    transaksjon: utkastet i registeret, utkastet i postboksen, køen, og
    koblingen mellom dem — enten alt eller ingenting.

    Selve sendingen skjer i bakgrunnsprosessen som har nøkkelen til
    postboksen (088). Saken lukkes når svaret ER ute (triggeren i 231),
    ikke her.
    """
    from .app import _rid
    from .epost_kilde import _modul_inaktiv
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok)
    rid = _rid(request)
    av = _modul_inaktiv(tjeneste, rid)
    if av is not None:
        return av

    def kjor(conn):
        from db import kryptering
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "epost:utkast:behandle")
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        hid = _sti_uuid(request, "henvendelse_id", rid)
        tekst = _tekst(kropp, "tekst", rid, MAKS_UTKAST)
        try:
            ref = conn.execute("SELECT * FROM m17_kilde_ref(%s,%s)",
                               (tenant, hid)).fetchone()
            if ref is None:
                raise _Avbrudd(_feil("ikke_funnet", rid, 404))
            kanal, ekstern_ref, lukket = ref
            if lukket:
                raise _Avbrudd(_feil("henvendelse_ulovlig_tilstand", rid,
                                     409, detalj="henvendelsen er lukket"))
            treff = (_postboksmelding(conn, tenant, ekstern_ref)
                     if kanal == "epost" and ekstern_ref else None)
            if treff is None:
                raise _Avbrudd(_feil(
                    "henvendelse_ulovlig_tilstand", rid, 409,
                    detalj="saken kom ikke inn på en postboks som kan svare"))
            melding_id, postboks = treff
            key_id, dek = _dek(conn, tenant)
            uid = _utled("utkast", tenant, nokkel)
            ct, nonce = _krypter(dek, key_id, tenant, tekst)
            ny = conn.execute(
                "SELECT m17_lagre_utkast(%s,%s,%s,%s,%s,%s,%s,'menneske',"
                "                        NULL,%s)",
                (tenant, uid, hid, ct, nonce, key_id, [], bid)).fetchone()[0]
            if not ny:
                # GJENSPILL: samme nøkkel har alt lagt svaret i kø.
                conn.rollback()
                return _ok({"henvendelse_id": str(hid), "utkast_id": str(uid),
                            "postboks": postboks, "ny": False}, rid)
            # Signaturen fra avsenderprofilen følger med, som på husets vei.
            profil = conn.execute("SELECT * FROM m17_avsenderprofilen(%s)",
                                  (tenant,)).fetchone()
            signatur = (profil[2] or "").strip() if profil else ""
            ut = f"{tekst.rstrip()}\n\n{signatur}" if signatur else tekst
            e_ct, e_nonce = kryptering.krypter(dek, {"tekst": ut}, tenant,
                                               key_id)
            euid = conn.execute(
                "SELECT m6_skriv_svarutkast(%s,%s,%s,%s,%s,%s)",
                (tenant, melding_id, e_ct, e_nonce, key_id, bid)
            ).fetchone()[0]
            conn.execute("SELECT m6_send_svaret(%s,%s,%s)",
                         (tenant, euid, bid))
            conn.execute(
                "SELECT m17_koble_postbokssvar(%s,%s,%s,%s,%s,%s)",
                (tenant, hid, uid, euid, postboks, bid))
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        conn.commit()
        return _ok({"henvendelse_id": str(hid), "utkast_id": str(uid),
                    "postboks": postboks, "status": "sendes", "ny": True},
                   rid)

    return _med_conn(tjeneste, rid, kjor)


def sendte_svar_for(conn, tenant: str, *, med_emne: bool) -> list:
    """Sporradene om svar, begge veier, med navn i stedet for id."""
    navn = _medlemsnavn(conn, tenant)
    rader = conn.execute("SELECT * FROM m17_sendte_svar(%s,%s)",
                         (tenant, 200)).fetchall()
    emner = {}
    if med_emne and rader:
        from db import kryptering
        for hid in {r[0] for r in rader}:
            try:
                rad = conn.execute("SELECT * FROM m17_hent_innhold(%s,%s)",
                                   (tenant, hid)).fetchone()
                dek = kryptering.hent_dek(conn, tenant, rad[4])
                emner[str(hid)] = kryptering.dekrypter(
                    dek, rad[0], rad[1], tenant, rad[4])["t"]
            except psycopg.Error:
                raise
            except Exception:                               # noqa: BLE001
                emner[str(hid)] = None
    ut = []
    # ÉTT SVAR, ÉN RAD (eier 26.11): radene kommer nyeste først, så et svar
    # som alt står som sendt eller feilet skal ikke stå en gang til som
    # «venter på sending». Køraden vises bare så lenge den er siste ord.
    avgjort = set()
    for hid, handling, aktor, detalj, ts, lukket_utfall in rader:
        d = detalj or {}
        eid = d.get("epost_utkast_id")
        if eid and handling in ("svar.sendt", "svar.feilet"):
            avgjort.add(eid)
        elif eid and handling == "svar.til_postboks" and eid in avgjort:
            continue
        via = d.get("via") or ("postboks" if handling == "svar.til_postboks"
                               else "huset")
        post = {"henvendelse_id": str(hid), "handling": handling,
                "via": via, "postboks": d.get("postboks"),
                "mottaker_maske": d.get("mottaker_maske"),
                "grunn": d.get("grunn"), "ts": ts.isoformat(),
                "lukket_utfall": lukket_utfall,
                "hvem": _aktornavn(aktor, navn)}
        if med_emne:
            post["emne"] = emner.get(str(hid))
        ut.append(post)
    return ut


def sendte_svar_endepunkt(tjeneste, request):
    """GET /v1/kundeservice/sendte (decisions:read) — svarene som er sendt,
    lagt i kø eller feilet, nyeste først. Emnet bare med innholdsscopet."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        return kanonisk_json({"sendte": sendte_svar_for(
            conn, auth.tenant,
            med_emne="kundeservice:innhold" in auth.scopes),
            "request_id": rid}, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def _medlemsnavn(conn, tenant: str) -> dict:
    """bruker_id -> visningsnavn for firmaets aktive medlemmer (samme
    lesedør som eiervelgeren, `medlemmer.svar_for`)."""
    from . import medlemmer
    return {m["bruker_id"]: m["navn"]
            for m in medlemmer.svar_for(conn, tenant)["medlemmer"]}


def _aktornavn(aktor: str, navn: dict) -> dict:
    """Hvem en sporrad skyldes, i ord flaten kan vise. En agent er en
    agent og sies som det; et medlem får navnet sitt; resten er «ukjent»
    — aldri en rå id på skjermen."""
    a = aktor or ""
    if a.startswith("agent:"):
        return {"type": "agent", "navn": a.split(":", 1)[1]}
    # MODULTOKENET er plattformen: husets svar kvitteres av M-17-arbeideren
    # med sitt modultoken (`token:mtk_…`). Før sto det «ukjent» i «Sendte
    # svar» for hvert svar plattformen sendte (målt i drift 26.11.2026).
    if a.startswith("token:mtk_"):
        return {"type": "agent", "navn": "modul"}
    bid = a.split(":", 1)[1] if a.startswith("bruker:") else a
    if bid in navn:
        return {"type": "bruker", "navn": navn[bid]}
    return {"type": "ukjent", "navn": None}


MAKS_SPOR = 200


def sporet_for(conn, tenant: str, henvendelse_id) -> dict:
    """Sporet for én henvendelse: handling, hvem og når. Aldri emne,
    kropp eller avsender — sporet bærer ikke det (225)."""
    navn = _medlemsnavn(conn, tenant)
    rader = conn.execute("SELECT * FROM m17_sporet(%s,%s,%s)",
                         (tenant, henvendelse_id, MAKS_SPOR + 1)).fetchall()
    spor = []
    for r in rader[:MAKS_SPOR]:
        detalj = dict(r[3] or {})
        rad = {"handling": r[1], "hvem": _aktornavn(r[2], navn),
               "naar": r[4].isoformat(),
               # Etterfylt = hentet fra registerets kolonner da sporet ble
               # innført; resten er skrevet i samme transaksjon som
               # handlingen, og peker på loggposten sin.
               "etterfylt": bool(detalj.get("etterfylt")),
               "loggpost_id": r[5]}
        if r[1] == "henvendelse.tildelt":
            rad["til"] = navn.get(detalj.get("til"))
        if "utfall" in detalj:
            rad["utfall"] = detalj["utfall"]
        # 231: hvilken postboks et svar gikk fra (adressen er firmaets
        # egen, ikke kundens), og hvorfor det ikke gikk.
        if r[1] in ("svar.sendt", "svar.til_postboks", "svar.feilet"):
            if detalj.get("postboks"):
                rad["postboks"] = detalj["postboks"]
            if detalj.get("grunn"):
                rad["grunn"] = detalj["grunn"]
        spor.append(rad)
    return {"spor": spor, "avkortet": len(rader) > MAKS_SPOR}


def sporet_endepunkt(tjeneste, request):
    """GET /v1/kundeservice/henvendelse/{henvendelse_id}/spor
    (decisions:read) — samme scope som køen: sporet sier HVA som er gjort
    og av HVEM, ikke hva kunden skrev."""
    from .app import _rid
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        hid = _sti_uuid(request, "henvendelse_id", rid)
        svar = sporet_for(conn, auth.tenant, hid)
        svar["henvendelse_id"] = str(hid)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def tildel_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/tildel
    (bestilling:opprett, idem). Kropp: {"bruker_id": "<id>"} gir saken
    til et medlem, {"bruker_id": "meg"} tar den selv, {"bruker_id": null}
    frigir den.

    MEDLEMSKAPET PRØVES HER, ikke i døra: `brukermedlemskap` er ikke
    kundeserviceeierens tabell. En sak kan bare gis til et AKTIVT medlem
    av firmaet — ellers ville den stått hos noen som aldri ser køen.
    """
    def bygg(conn, tenant, bid, _nokkel, kropp, rid, request):
        from .policyadmin_http import _Avbrudd, _feil
        hid = _sti_uuid(request, "henvendelse_id", rid)
        onske = kropp.get("bruker_id") if isinstance(kropp, dict) else None
        if onske is not None and (not isinstance(onske, str)
                                  or not onske.strip()):
            raise _Avbrudd(_feil("request_feilformet", rid, 400,
                                 detalj="bruker_id"))
        til = None if onske is None else (
            bid if onske.strip() == "meg" else onske.strip())
        if til is not None and til != bid:
            if til not in _medlemsnavn(conn, tenant):
                raise _Avbrudd(_feil("request_feilformet", rid, 400,
                                     detalj="bruker_id"))
        return ("SELECT m17_tildel(%s,%s,%s,%s)", (tenant, hid, til, bid),
                {"henvendelse_id": str(hid), "tildelt": til})
    return _skriv(tjeneste, request, bygg)


def kobilde(tjeneste, request):
    """GET /v1/kundeservice (decisions:read) — tenantens egen kø."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = svar_for(conn, auth.tenant,
                        med_emne="kundeservice:innhold" in auth.scopes)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def _skriv(tjeneste, request, bygg, *, scope="bestilling:opprett"):
    """Rammen skriveveiene deler: browserkontekst, idempotens, kropp,
    dørkall, commit.

    `bygg` får en åpen forbindelse med tenantkonteksten satt, og
    returnerer `(sql, args, svar)` eller `(sql, args, svar, idfelt)`.
    Krypteringen skjer INNE i `bygg`, fordi den trenger forbindelsen for
    å hente tenantens DEK.
    """
    from .app import _rid
    from .policyadmin_http import (_browserkontekst, _krev_idem, _kropp,
                                   _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid, scope)
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        sql, args, svar, *rest = bygg(conn, tenant, bid, nokkel, kropp,
                                      rid, request)
        idfelt = rest[0] if rest else None
        try:
            rad = conn.execute(sql, args).fetchone()
            ut = rad[0]
            if idfelt is not None:
                svar = {**svar, idfelt: str(rad[1])}
        except (psycopg.errors.InvalidDatetimeFormat,
                psycopg.errors.DatetimeFieldOverflow) as e:
            from .policyadmin_http import _Avbrudd, _feil
            raise _Avbrudd(_feil("request_feilformet", rid)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise           # driftsfeil — rammen svarer db_utilgjengelig
            raise avbrudd from e
        conn.commit()
        if isinstance(ut, bool):
            return _ok({**svar, "ny": ut}, rid)
        return _ok({**svar, "unntak_id": int(ut)}, rid)

    return _med_conn(tjeneste, rid, kjor)


def ta_imot_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse (bestilling:opprett, idem).

    AVSENDEREN SENDES SOM ADRESSE OG LAGRES SOM HASH. Kalleren skal ikke
    måtte hashe selv — da ville to klienter normalisert ulikt, og den
    samme kunden blitt to. Adressen forlater aldri denne funksjonen.

    DEN VIRKELIGE IDEMPOTENSEN ER `ekstern_ref`. Idempotency-Key-en
    beskytter mot dobbeltklikk; kanalens egen id beskytter mot den samme
    innboksen lest to ganger — og det siste er det som faktisk skjer.
    Derfor kan svarets `henvendelse_id` være en ANNEN enn den nøkkelen
    utledet, og døren returnerer den lagrede.
    """
    def bygg(conn, tenant, bid, nokkel, kropp, rid, _request):
        kanal = _valg(kropp, "kanal", rid, KANALER)
        ref = _tekst(kropp, "ekstern_ref", rid, MAKS_EKSTERN_REF)
        avsender = _tekst(kropp, "avsender", rid, MAKS_AVSENDER)
        emne = _tekst(kropp, "emne", rid, MAKS_EMNE)
        tekst = _tekst(kropp, "kropp", rid, MAKS_KROPP)
        mottatt = _tekst(kropp, "mottatt", rid, 64)
        key_id, dek = _dek(conn, tenant)
        e_ct, e_n = _krypter(dek, key_id, tenant, emne)
        k_ct, k_n = _krypter(dek, key_id, tenant, tekst)
        hid = _utled("henvendelse", tenant, nokkel)
        # 160: for e-post lagres adressen OGSÅ kryptert (AAD m17:avsender)
        # med en maske — det er den plattformen svarer til (ARC B).
        # Hashen består: den er gjenkjenningen på tvers av henvendelser.
        if kanal == "epost" and "@" in avsender:
            a_ct, a_n = _krypter(dek, key_id, tenant, avsender.strip(),
                                 aad=_AAD_AVSENDER)
            return ("SELECT * FROM m17_ta_imot(%s,%s,%s,%s,%s::timestamptz,"
                    "                          %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tenant, hid, kanal, ref, mottatt,
                     _avsenderhash(avsender), e_ct, e_n, k_ct, k_n, key_id,
                     bid, _avsendermaske(avsender), a_ct, a_n),
                    {"henvendelse_id": str(hid)}, "henvendelse_id")
        return ("SELECT * FROM m17_ta_imot(%s,%s,%s,%s,%s::timestamptz,"
                "                          %s,%s,%s,%s,%s,%s,%s)",
                (tenant, hid, kanal, ref, mottatt,
                 _avsenderhash(avsender), e_ct, e_n, k_ct, k_n, key_id,
                 bid),
                {"henvendelse_id": str(hid)}, "henvendelse_id")
    return _skriv(tjeneste, request, bygg)


def avsender_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/avsender
    (bestilling:opprett, idem).

    ADRESSEN, KRYPTERT (160), på en henvendelse som alt finnes — kanalen
    var skjema/telefon, eller inntaket kom uten adresse. Kroppen bærer
    `avsender`; svaret og køen bærer bare masken. Kan settes og rettes
    så lenge henvendelsen er åpen.
    """
    def bygg(conn, tenant, bid, _nokkel, kropp, rid, request):
        from .policyadmin_http import _Avbrudd, _feil
        hid = _sti_uuid(request, "henvendelse_id", rid)
        avsender = _tekst(kropp, "avsender", rid, MAKS_AVSENDER)
        if "@" not in avsender or avsender.index("@") == 0:
            raise _Avbrudd(_feil("request_feilformet", rid,
                detalj="«avsender»: ikke en e-postadresse"))
        key_id, dek = _dek(conn, tenant)
        ct, nonce = _krypter(dek, key_id, tenant, avsender.strip(),
                             aad=_AAD_AVSENDER)
        maske = _avsendermaske(avsender)
        return ("SELECT m17_sett_avsender(%s,%s,%s,%s,%s,%s,%s)",
                (tenant, hid, maske, ct, nonce, key_id, bid),
                {"henvendelse_id": str(hid), "avsender_maske": maske})
    return _skriv(tjeneste, request, bygg)


_SVAR_TIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAKS_AVSENDERNAVN = 120
MAKS_SIGNATUR = 500


def _valgfri_tekst(kropp, felt: str, rid, maks: int):
    if kropp.get(felt) is None:
        return None
    return _tekst(kropp, felt, rid, maks)


def avsenderprofil_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/avsender (bestilling:opprett, idem).

    TENANTENS AVSENDERPROFIL (163, ARC B): navnet svaret går i, adressen
    kunden kan svare til, og signaturen under det godkjente utkastet.
    E-posten går fra husets kanal — profilen er det kunden ser.
    """
    def bygg(_conn, tenant, bid, _nokkel, kropp, rid, _request):
        navn = _tekst(kropp, "avsender_navn", rid, MAKS_AVSENDERNAVN)
        svar_til = _valgfri_tekst(kropp, "svar_til", rid, 254)
        signatur = _valgfri_tekst(kropp, "signatur", rid, MAKS_SIGNATUR)
        if svar_til is not None and not _SVAR_TIL.fullmatch(svar_til):
            from .policyadmin_http import _Avbrudd, _feil
            raise _Avbrudd(_feil("request_feilformet", rid,
                detalj="«svar_til»: ikke en e-postadresse"))
        return ("SELECT m17_sett_avsenderprofil(%s,%s,%s,%s,%s)",
                (tenant, navn.strip(), svar_til, signatur, bid),
                {"avsender_navn": navn.strip(), "svar_til": svar_til,
                 "signatur": signatur})
    return _skriv(tjeneste, request, bygg)


#: Stille avsendere (204): det tenanten kan si om en avsender.
REGELARTER = ("domene", "adresse")
REGELHANDLINGER = ("til_info", "nyhetsbrev", "oppgave", "mistenkelig")
PRIORITETER = ("kritisk", "hoy", "normal", "lav")
TEMAER = ("faktura", "leveranse", "teknisk", "salg", "klage", "annet")
MAKS_REGLER = 200
_DOMENE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")


def stillereglene_endepunkt(tjeneste, request):
    """GET /v1/kundeservice/stilleregler (decisions:read).

    Domener står som tekst; en adresseregel bærer BARE hashen — adressen
    ble aldri lagret, og kan derfor ikke vises igjen. Flaten viser den
    som «adresse (hash …)» og lar kunden slette og legge inn på nytt.
    """
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        rader = conn.execute("SELECT * FROM m17_stillereglene(%s)",
                             (auth.tenant,)).fetchall()
        return kanonisk_json({"regler": [
            {"regel_id": str(r[0]), "art": r[1], "monster": r[2],
             "handlingstype": r[3], "prioritet": r[4], "tema": r[5],
             "opprettet": r[6].isoformat()} for r in rader],
            "request_id": rid}, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def sett_stilleregler_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/stilleregler (bestilling:opprett, idem).

    HELE SETTET i én transaksjon, som purreplanen: en dør som la til én
    regel om gangen ville latt listen stå halvferdig mellom to kall.
    ADRESSER HASHES HER og forlater aldri funksjonen — samme
    normalisering som henvendelsens `avsender_hash`, ellers ville en
    regel for «Kunde@X.no» aldri truffet «kunde@x.no».
    """
    def bygg(_conn, tenant, bid, _nokkel, kropp, rid, _request):
        from .policyadmin_http import _Avbrudd, _feil
        regler = kropp.get("regler")
        if not isinstance(regler, list) or len(regler) > MAKS_REGLER:
            raise _Avbrudd(_feil("request_feilformet", rid,
                detalj=f"«regler»: liste med maks {MAKS_REGLER}"))
        ut = []
        for i, r in enumerate(regler):
            if not isinstance(r, dict):
                raise _Avbrudd(_feil("request_feilformet", rid,
                                     detalj=f"regler[{i}]"))
            art = _valg(r, "art", rid, REGELARTER)
            monster = _tekst(r, "monster", rid, MAKS_AVSENDER)
            if art == "domene":
                monster = monster.strip().lower().lstrip("@")
                if not _DOMENE.fullmatch(monster):
                    raise _Avbrudd(_feil("request_feilformet", rid,
                        detalj=f"regler[{i}].monster: ikke et domene"))
            elif _HASH.fullmatch(monster.strip()):
                # EN ADRESSEREGEL SOM ALT FINNES kommer tilbake som hashen
                # (adressen ble aldri lagret), og «Gjør avsenderen stille»
                # fra en sak sender sakens `avsender_hash`. Kravet om «@»
                # gjorde at et sett med én adresseregel aldri kunne lagres
                # på nytt — verken for å legge til eller fjerne en annen.
                monster = monster.strip()
            else:
                if "@" not in monster or monster.index("@") == 0:
                    raise _Avbrudd(_feil("request_feilformet", rid,
                        detalj=f"regler[{i}].monster: ikke en adresse"))
                monster = _avsenderhash(monster)
            ut.append({
                "art": art, "monster": monster,
                "handlingstype": _valg(
                    {"h": r.get("handlingstype", "til_info")},
                    "h", rid, REGELHANDLINGER),
                "prioritet": _valg({"p": r.get("prioritet", "lav")},
                                   "p", rid, PRIORITETER),
                "tema": _valg({"t": r.get("tema", "annet")},
                              "t", rid, TEMAER)})
        return ("SELECT m17_sett_stilleregler(%s,%s::jsonb,%s)",
                (tenant, json.dumps(ut), bid),
                {"antall": len(ut)})
    return _skriv(tjeneste, request, bygg)


def utforelse_for_sending(conn, tenant: str, henvendelse_id, utkast_id) -> dict:
    """Det claim-veien gir svarmodulen ved siden av payloaden (163).

    ADRESSEN, EMNET OG UTKASTET DEKRYPTERES HER, i API-ets tillit, med
    tenantens DEK — og lever bare i claim-svaret, aldri i oppdraget. En
    `hindring` betyr at modulen skal kvittere `feilet` uten å sende:
    henvendelsen er borte, lukket eller i unntakskøen siden bestillingen,
    utkastet er ikke henvendelsens eller ikke lenger godkjent, adressen
    mangler eller lar seg ikke lese.
    """
    if not henvendelse_id or not utkast_id:
        return {"hindring": "henvendelse_ukjent"}
    rad = conn.execute("SELECT * FROM m17_for_sending(%s,%s,%s)",
                       (tenant, henvendelse_id, utkast_id)).fetchone()
    if rad is None:
        return {"hindring": "henvendelse_ukjent"}
    (lukket, i_koe, kanal, ref, maske, a_ct, a_n, a_key, e_ct, e_n, key_id,
     u_hid, u_status, u_ct, u_n, u_key, p_navn, p_svar_til, p_sign) = rad
    if u_hid is None or str(u_hid) != str(henvendelse_id):
        return {"hindring": "henvendelse_ukjent"}
    if lukket:
        return {"hindring": "henvendelse_lukket"}
    if i_koe:
        return {"hindring": "henvendelse_i_unntakskoe"}
    if u_status != "godkjent":
        return {"hindring": "utkast_ikke_godkjent"}
    if kanal != "epost":
        return {"hindring": "kanal_uten_svarvei"}
    if a_ct is None or a_n is None or a_key is None:
        return {"hindring": "mottaker_mangler"}
    from db import kryptering
    try:
        a_dek = kryptering.hent_dek(conn, tenant, a_key)
        adresse = kryptering.dekrypter(a_dek, bytes(a_ct), bytes(a_n), tenant,
                                       a_key, ekstra_aad=_AAD_AVSENDER)["t"]
        e_dek = kryptering.hent_dek(conn, tenant, key_id)
        emne = kryptering.dekrypter(e_dek, bytes(e_ct), bytes(e_n), tenant,
                                    key_id)["t"]
        u_dek = kryptering.hent_dek(conn, tenant, u_key)
        tekst = kryptering.dekrypter(u_dek, bytes(u_ct), bytes(u_n), tenant,
                                     u_key)["t"]
    except psycopg.Error:
        raise                       # basen svikter — driftsfeil, ikke en dom
    except Exception:                                   # noqa: BLE001
        return {"hindring": "mottaker_uleselig"}
    if not isinstance(adresse, str) or not _SVAR_TIL.fullmatch(adresse):
        return {"hindring": "mottaker_uleselig"}
    return {"mottaker_epost": adresse,
            "mottaker_maske": maske or _avsendermaske(adresse),
            "ekstern_ref": ref, "emne": emne, "tekst": tekst,
            "avsender_navn": p_navn, "svar_til": p_svar_til,
            "signatur": p_sign}


def bokfor_svar_sendt(conn, tenant: str, oppdrag_id: int,
                      kvittering: dict, aktor: str) -> dict:
    """Kvitteringens vei tilbake til registeret (164). -> {bokfort,
    lukket} eller {avvik: <grunn>} — aldri et unntak ut: kalleren har alt
    et sendt svar å stå inne for.

    RESSURSEN MÅ VÆRE OPPDRAGETS: kvitteringen er signert av modulen, men
    modulen kunne navngi et annet par enn det oppdraget gjaldt. Payloaden
    dekrypteres her, som ved claim, og paret sammenlignes FØR noe
    bokføres.
    """
    ressurs = str(kvittering.get("ressurs_id") or "")
    if not ressurs.startswith("henvendelse:"):
        return {"avvik": "ressurs_id_ikke_henvendelse"}
    try:
        _, hid, uid = ressurs.split(":", 2)
        hid, uid = uuidlib.UUID(hid), uuidlib.UUID(uid)
    except ValueError:
        return {"avvik": "kvittering_uten_gyldig_ressurs"}
    from db import kryptering
    orad = conn.execute(
        "SELECT payload_kryptert, key_id, nonce FROM oppdrag"
        " WHERE tenant=%s AND id=%s", (tenant, int(oppdrag_id))).fetchone()
    if orad is None:
        return {"avvik": "oppdrag_ukjent"}
    nok = conn.execute(
        "SELECT wrapped_dek FROM tenant_nokler WHERE tenant=%s"
        " AND key_id=%s", (tenant, orad[1])).fetchone()
    try:
        dek = kryptering._pakk_ut((orad[1], nok[0]), tenant)[1]
        payload = kryptering.dekrypter(dek, bytes(orad[0]), bytes(orad[2]),
                                       tenant, orad[1])
    except Exception:                                   # noqa: BLE001
        return {"avvik": "oppdrag_uleselig"}
    if str(payload.get("henvendelse_id") or "") != str(hid) \
            or str(payload.get("utkast_id") or "") != str(uid):
        return {"avvik": "ressurs_avvik"}
    from datetime import datetime
    sendt_ts = kvittering.get("sendt_ts")
    try:
        sendt = (datetime.fromisoformat(str(sendt_ts).replace("Z", "+00:00"))
                 if sendt_ts else None)
        if sendt is not None and sendt.tzinfo is None:
            sendt = None
    except ValueError:
        sendt = None
    try:
        with conn.transaction():
            rad = conn.execute(
                "SELECT bokfort, lukket FROM m17_svar_sendt(%s,%s,%s,%s,%s,"
                "%s,%s,%s)",
                (tenant, hid, uid, int(oppdrag_id), sendt,
                 str(kvittering.get("malversjon") or "")[:64] or None,
                 str(kvittering.get("mottaker_maske") or "")[:254] or None,
                 aktor)).fetchone()
    except psycopg.Error as e:
        return {"avvik": f"dor_nektet:{type(e).__name__}"}
    if rad is None:
        return {"avvik": "dor_uten_svar"}
    return {"bokfort": bool(rad[0]), "lukket": bool(rad[1])}


def klassifiser_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/klassifiser
    (bestilling:opprett, idem).

    `kilde` er ALLTID `menneske` i PR-A, og det er ikke en parameter
    kalleren velger: en klient som kunne sende `modell` uten en digest
    ville skrevet en modelldom ingen kan spore tilbake til en modell.
    PR-B legger til den veien sammen med digesten.
    """
    def bygg(_conn, tenant, bid, _nokkel, kropp, rid, request):
        hid = _sti_uuid(request, "henvendelse_id", rid)
        prioritet = _valg(kropp, "prioritet", rid, PRIORITETER)
        tema = _valg(kropp, "tema", rid, TEMAER)
        handling = _valg(kropp, "handlingstype", rid, HANDLINGSTYPER)
        return ("SELECT m17_klassifiser(%s,%s,%s,%s,%s,'menneske',NULL,%s)",
                (tenant, hid, prioritet, tema, handling, bid),
                {"henvendelse_id": str(hid)})
    return _skriv(tjeneste, request, bygg)


def unntakskoe_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/unntakskoe
    (bestilling:opprett, idem).

    DET UAVKLARTE GÅR TIL M-37s KØ, og payloaden bærer bare
    henvendelsens id, kanalen og saksbehandlerens egen setning — kryptert
    med tenantens DEK og med sitt eget AAD-formål. Kundens tekst blir
    IKKE med: den ligger i `henvendelse`, og en kopi i køen ville vært
    det samme persondatasettet i to lagre med hver sin retensjon.
    """
    def bygg(conn, tenant, bid, _nokkel, kropp, rid, request):
        hid = _sti_uuid(request, "henvendelse_id", rid)
        begrunnelse = _tekst(kropp, "begrunnelse", rid, MAKS_BEGRUNNELSE)
        key_id, dek = _dek(conn, tenant)
        from db import kryptering
        ct, nonce = kryptering.krypter(
            dek, {"modul": "m17_kundeservice",
                  "henvendelse_id": str(hid),
                  "begrunnelse": begrunnelse},
            tenant, key_id, ekstra_aad=_AAD_KOE)
        return ("SELECT m17_til_unntakskoe(%s,%s,%s,%s,%s,%s,%s)",
                (tenant, hid, begrunnelse, ct, nonce, key_id, bid),
                {"henvendelse_id": str(hid)})
    return _skriv(tjeneste, request, bygg)


def utkast_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/utkast/ny
    (bestilling:opprett, idem).

    APPEND-ONLY: hver regenerering er en NY rad. Et utkast som endres
    under føttene på den som leser det, er et utkast ingen kan stå for å
    ha sendt.
    """
    def bygg(conn, tenant, bid, nokkel, kropp, rid, request):
        from .policyadmin_http import _Avbrudd, _feil
        hid = _sti_uuid(request, "henvendelse_id", rid)
        tekst = _tekst(kropp, "tekst", rid, MAKS_UTKAST)
        refs = kropp.get("kunnskapsref") or []
        if not isinstance(refs, list) or len(refs) > MAKS_KUNNSKAPSREF:
            raise _Avbrudd(_feil("request_feilformet", rid))
        for r in refs:
            if not isinstance(r, str) or not r.strip() \
                    or len(r) > MAKS_KUNNSKAPSREF_LENGDE:
                raise _Avbrudd(_feil("request_feilformet", rid))
        key_id, dek = _dek(conn, tenant)
        ct, nonce = _krypter(dek, key_id, tenant, tekst)
        uid = _utled("utkast", tenant, nokkel)
        return ("SELECT m17_lagre_utkast(%s,%s,%s,%s,%s,%s,%s,'menneske',"
                "                        NULL,%s)",
                (tenant, uid, hid, ct, nonce, key_id, list(refs), bid),
                {"henvendelse_id": str(hid), "utkast_id": str(uid)})
    return _skriv(tjeneste, request, bygg)


def utkastdom_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/utkast/{utkast_id}/dom (bestilling:opprett).

    `brukt_manuelt` er sporet etter at ET MENNESKE sendte noe basert på
    utkastet — aldri at modulen sendte det. Det finnes ingen verdi som
    heter `sendt`, og fraværet er dommen.
    """
    def bygg(_conn, tenant, bid, _nokkel, kropp, rid, request):
        uid = _sti_uuid(request, "utkast_id", rid)
        status = _valg(kropp, "status", rid, UTKASTSTATUS)
        return ("SELECT m17_avgjor_utkast(%s,%s,%s,%s)",
                (tenant, uid, status, bid),
                {"utkast_id": str(uid), "status": status})
    return _skriv(tjeneste, request, bygg)


def lukk_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/henvendelse/{henvendelse_id}/lukk
    (bestilling:opprett, idem).

    «Besvart» krever et utkast merket `brukt_manuelt`. Kravet håndheves
    av vakten OG av døren i 102; her sjekkes det ikke — et forsøk blir
    409 fordi BASEN nektet, ikke fordi API-et sjekket.
    """
    def bygg(_conn, tenant, bid, _nokkel, kropp, rid, request):
        hid = _sti_uuid(request, "henvendelse_id", rid)
        utfall = _valg(kropp, "utfall", rid, LUKKEUTFALL)
        return ("SELECT m17_lukk(%s,%s,%s,%s)",
                (tenant, hid, utfall, bid),
                {"henvendelse_id": str(hid), "utfall": utfall})
    return _skriv(tjeneste, request, bygg)


def innhold_endepunkt(tjeneste, request):
    """GET /v1/kundeservice/henvendelse/{henvendelse_id}/innhold
    (kundeservice:innhold).

    EGET SCOPE. Å se køen er én handling; å lese hva kunden skrev er en
    annen, og den andre er persondata.

    ET DOKUMENTERT GAP: LESINGEN SPORES IKKE. Registeret vet i dag hvem
    som SVARTE, ikke hvem som LESTE. Grunnen står i 102s hode og gjentas
    kort her: husets lesevei ruller alltid tilbake, med en uttalt
    begrunnelse, og en GET som committet ville undergravd nettopp den
    invarianten. Gapet lukkes når huset får en registrert lesevei — det
    er ikke en avgjørelse denne PR-en skal ta alene.

    DEKRYPTERINGEN SKJER HER. Basen har aldri tenantens DEK i klartekst.
    """
    from .app import _rid
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        hid = _sti_uuid(request, "henvendelse_id", rid)
        try:
            rad = conn.execute("SELECT * FROM m17_hent_innhold(%s,%s)",
                               (auth.tenant, hid)).fetchone()
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        if rad is None:
            # Skal ikke kunne skje — døren RAISEr på ukjent henvendelse,
            # og RLS-predikatet er det samme i begge setningene. Vakten
            # står likevel: et `rad[4]` på None ville gitt 500 der 404 er
            # det ærlige svaret, og «skal ikke kunne skje» er ingen
            # feilhåndtering.
            from .policyadmin_http import _Avbrudd, _feil
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        from db import kryptering
        dek = kryptering.hent_dek(conn, auth.tenant, rad[4])
        svar = {
            "henvendelse_id": str(hid),
            "emne": kryptering.dekrypter(dek, rad[0], rad[1],
                                         auth.tenant, rad[4])["t"],
            "kropp": kryptering.dekrypter(dek, rad[2], rad[3],
                                          auth.tenant, rad[4])["t"],
            "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "kundeservice:innhold", _fn)


def utkastene_endepunkt(tjeneste, request):
    """GET /v1/kundeservice/henvendelse/{henvendelse_id}/utkast
    (kundeservice:innhold).

    Utkastene er FORSLAG TIL SVAR til den samme kunden, altså samme
    klasse som henvendelsens innhold — og de står derfor bak det samme
    scopet. Et utkast lest av noen som ikke skal se henvendelsen er den
    samme lekkasjen med et annet navn.
    """
    from .app import _rid
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        hid = _sti_uuid(request, "henvendelse_id", rid)
        rader = conn.execute("SELECT * FROM m17_utkastene(%s,%s)",
                             (auth.tenant, hid)).fetchall()
        # ARC B (162): hva utløseren gjorde med hvert utkast — utfallet,
        # oppdraget, saken. Aldri adressen, aldri teksten.
        bestillinger = {
            str(r[0]): {"utfall": r[1], "oppdrag_id": r[2],
                        "unntak_id": r[3], "bestilt_ts": r[5].isoformat()}
            for r in conn.execute("SELECT * FROM m17_svarbestillingene(%s,%s)",
                                  (auth.tenant, hid)).fetchall()}
        from db import kryptering
        ut = []
        for r in rader:
            dek = kryptering.hent_dek(conn, auth.tenant, r[3])
            ut.append({
                "utkast_id": str(r[0]),
                "tekst": kryptering.dekrypter(dek, r[1], r[2],
                                              auth.tenant, r[3])["t"],
                "kunnskapsref": list(r[4] or ()), "kilde": r[5],
                "modell_digest": r[6], "status": r[7],
                "opprettet": r[8].isoformat(), "opprettet_av": r[9],
                "bestilling": bestillinger.get(str(r[0]))})
        return kanonisk_json({"henvendelse_id": str(hid), "utkast": ut,
                              "request_id": rid},
                             200, {"x-request-id": rid})
    return _les(tjeneste, request, "kundeservice:innhold", _fn)


# ---------------------------------------------------------------------------
# 230: SVARMALER — firmaets egne formuleringer, valgt av den som har saken.
# ---------------------------------------------------------------------------

MAL_NAVN_MAKS = 80
MAL_TEKST_MAKS = 4000


def svarmaler_for(conn, tenant: str) -> dict:
    return {"maler": [
        {"mal_id": str(r[0]), "navn": r[1], "tema": r[2], "tekst": r[3],
         "endret": r[4].isoformat()}
        for r in conn.execute("SELECT * FROM m17_svarmalene(%s)",
                              (tenant,)).fetchall()]}


def svarmaler_endepunkt(tjeneste, request):
    """GET /v1/kundeservice/svarmaler (decisions:read). Malene er firmaets
    egen tekst, ikke kundens — samme scope som køen."""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = svarmaler_for(conn, auth.tenant)
        svar["request_id"] = rid
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, "decisions:read", _fn)


def lagre_svarmal_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/svarmaler (bestilling:opprett, idem).

    Kropp: {"navn", "tekst", "tema"?, "mal_id"?}. Uten `mal_id` er det en
    NY mal, og id-en utledes av idempotensnøkkelen (SP-2): et tapt svar og
    et nytt klikk gir samme mal, ikke to.
    """
    def bygg(_conn, tenant, bid, nokkel, kropp, rid, _request):
        from .policyadmin_http import _Avbrudd, _feil
        navn = _tekst(kropp, "navn", rid, MAL_NAVN_MAKS)
        tekst = _tekst(kropp, "tekst", rid, MAL_TEKST_MAKS)
        tema = kropp.get("tema")
        if tema is not None and tema not in TEMAER:
            raise _Avbrudd(_feil("request_feilformet", rid, 400,
                                 detalj="tema"))
        raa = kropp.get("mal_id")
        if raa is None:
            mal_id = _utled("svarmal", tenant, nokkel)
        else:
            try:
                mal_id = uuidlib.UUID(str(raa))
            except ValueError:
                raise _Avbrudd(_feil("request_feilformet", rid, 400,
                                     detalj="mal_id")) from None
        return ("SELECT m17_lagre_svarmal(%s,%s,%s,%s,%s,%s)",
                (tenant, mal_id, navn, tema, tekst, bid),
                {"mal_id": str(mal_id), "navn": navn})
    return _skriv(tjeneste, request, bygg)


def slett_svarmal_endepunkt(tjeneste, request):
    """POST /v1/kundeservice/svarmaler/{mal_id}/slett
    (bestilling:opprett, idem)."""
    def bygg(_conn, tenant, bid, _nokkel, _kropp, rid, request):
        mal_id = _sti_uuid(request, "mal_id", rid)
        return ("SELECT m17_slett_svarmal(%s,%s,%s)", (tenant, mal_id, bid),
                {"mal_id": str(mal_id)})
    return _skriv(tjeneste, request, bygg)
