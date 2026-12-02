"""M-6 innhenteren (PR-C a, «M-6 inntak»): planarbeiderens runde henter
meldingene fra hver tilkoblet postboks og skriver dem i registeret.

Dommen 31/8 står: KUN lesende (`Mail.Read`), ingen sendevei, ingen
modellvei her. Runden er 044 §4-formen som de fem utløserne før den —
ingen egen autoritet: kandidatene kommer fra kryss-tenant-døra
`m6_hentekandidater` (175), og alt annet skjer med RADENS tenant satt.

Per kilde:
  1. refresh → kortlivet access (`epost_kilde.hent_access_token`, over
     ssrf-transporten; tokenet lever bare i denne prosessen);
  2. Graphs delta-spørring mot innboksen (`delta_token` er cursoren;
     første runde starter fra nå), få sider per runde — kapasitet
     forsinker, konsumerer aldri;
  3. hver melding: kroppen hentes som TEKST, alt persondata krypteres
     med tenant-DEK i ÉN payload (fra, til, emne, forhåndsvisning,
     kropp), avsender og emne skrives som hasher — ON CONFLICT DO
     NOTHING på leverandørens melding-id (088 port 1);
  4. hentemerkene (`sist_hentet_ts`, `delta_token`) skrives når siden
     er lagret; en autentiseringsfeil setter kilden `feilet` (veien
     tilbake er en ny samtykkerunde, PR-B), alt annet er forbigående og
     rører ingenting.

Loggen bærer aldri adresse, emne eller tekst — bare tellinger og
kildens id. Kill-switch: `DISPONIT_EPOST_INNTAK=av`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

GRAPH = "https://graph.microsoft.com/v1.0"
#: Delta over innboksen — feltene lista trenger; kroppen hentes per
#: melding som tekst (Prefer-headeren), aldri som HTML i registeret.
DELTA_SPORRING = ("/mailFolders/inbox/messages/delta"
                  "?$select=id,conversationId,receivedDateTime,from,"
                  "toRecipients,subject,bodyPreview,hasAttachments&$top=25")
DELTA_START = GRAPH + "/me" + DELTA_SPORRING


def delta_start(rot: str) -> str:
    """Første delta-side for en kilde. `rot` er `/me` eller
    `/users/<adresse>` (felles postboks) — se `epost_kilde.graph_rot`."""
    return GRAPH + rot + DELTA_SPORRING
MAKS_KILDER = int(os.environ.get("DISPONIT_EPOST_MAKS_KILDER", "20"))
MAKS_SIDER = int(os.environ.get("DISPONIT_EPOST_MAKS_SIDER", "4"))
MAKS_KROPP = 64 * 1024
AKTOR = "agent:epost"


def er_av() -> bool:
    return os.environ.get("DISPONIT_EPOST_INNTAK", "").strip().lower() \
        in ("av", "0", "false", "nei")


def _hash(v: str) -> str:
    return hashlib.sha256((v or "").strip().lower().encode()).hexdigest()


def kandidater(conn, grense: int = MAKS_KILDER) -> list:
    conn.rollback()
    rader = conn.execute("SELECT * FROM m6_hentekandidater(%s)",
                         (grense,)).fetchall()
    conn.rollback()
    return rader


class GraphFeil(Exception):
    def __init__(self, status: int, melding: str = ""):
        super().__init__(f"graph {status} {melding}".strip())
        self.status = status


def graph_get(access: str, url: str, *, tekstkropp: bool = False) -> dict:
    """GET mot Graph over ssrf-transporten. -> JSON. Bare graph-hosten
    får tokenet — en delta-cursor fra basen valideres FØR den følges."""
    from api import ssrf
    from api.epost_kilde import hent_konfig
    if not url.startswith(GRAPH + "/"):
        raise GraphFeil(0, "url utenfor graph")
    konfig = hent_konfig()
    allowlist = konfig.allowlist if konfig else ()
    klient = ssrf.lag_klient(allowlist)
    try:
        hode = {"authorization": f"Bearer {access}"}
        if tekstkropp:
            hode["prefer"] = 'outlook.body-content-type="text"'
        r = klient.get(url, headers=hode)
        raa = ssrf.les_begrenset(r)
        if r.status_code != 200:
            raise GraphFeil(r.status_code)
        return json.loads(raa)
    except ssrf.SsrfAvvist as e:
        raise GraphFeil(0, type(e).__name__) from e
    except (json.JSONDecodeError, OSError) as e:
        raise GraphFeil(0, type(e).__name__) from e
    finally:
        klient.close()


def _adresse(p) -> tuple[str, str]:
    e = (p or {}).get("emailAddress") or {}
    return str(e.get("address") or ""), str(e.get("name") or "")


#: Avsendernavn som sier «ikke svar» — lokal del av adressen, hele ordet.
_IKKE_SVAR = re.compile(
    r"(no[-_.]?reply|do[-_.]?not[-_.]?reply|ikke[-_.]?svar|mailer-daemon"
    r"|postmaster|bounces?)([-+_.].*)?", re.IGNORECASE)


def automatisk_grunn(m: dict, fra: str) -> str | None:
    """Sier meldingen SELV at den er automatisk? -> grunnen, ellers None.

    Bare fakta i meldingen (259): hodene innhenteren har lest
    (`_hoder`, bare IMAP-veien har dem), og avsenderens navn. Ingen
    vurdering av innholdet — et brev fra en kunde som handler om et
    nyhetsbrev, er et brev fra en kunde.
    """
    hoder = m.get("_hoder") or {}
    auto = str(hoder.get("auto-submitted") or "").strip().lower()
    if auto and auto != "no":
        return "autosvar"
    if hoder.get("list-unsubscribe") or hoder.get("list-id"):
        return "liste"
    if str(hoder.get("precedence") or "").strip().lower() \
            in ("bulk", "list", "junk"):
        return "masseutsending"
    lokal = (fra or "").strip().split("@")[0]
    if lokal and _IKKE_SVAR.fullmatch(lokal):
        return "noreply"
    return None


def _autopost_pa() -> bool:
    return (os.environ.get("DISPONIT_AUTOPOST", "").strip().lower() != "av")


#: Kill-switch for broen til kundeserviceregisteret. `av` slår den av;
#: innhentingen fortsetter uendret. Formen er `DISPONIT_EPOST_INNTAK` sin.
def _bro_pa() -> bool:
    return (os.environ.get("DISPONIT_EPOST_TIL_KUNDESERVICE", "")
            .strip().lower() != "av")


def _til_kundeservice(conn, tenant, m, fra, emne, kropp, dek, key_id) -> bool:
    """Innkommen e-post → henvendelse i M-17. -> ny henvendelse?

    HVORFOR DENNE FINNES. Målt 15/9: en kunde hadde 18 innkomne e-poster
    og NULL henvendelser. Innhenteren la dem i `epost_melding`, og der
    ble de liggende — mens hele kjeden videre (sveipen som finner de
    oversette, klassifiseringen, svarutkastet, og utsendingen som alt
    kjører i denne samme planrunden) sto ferdig i M-17 uten noe å jobbe
    på. Basen var til og med bygget for det: `henvendelse_inntak_unik`
    på (tenant, kanal, ekstern_ref) bærer en kommentar om «to samtidige
    innlesinger av den samme innboksen» — en innboksimport som aldri ble
    skrevet.

    BROEN DØMMER IKKE. Den slipper hver innkommen melding inn i
    registeret og lar KLASSIFISERINGEN avgjøre om den krever svar —
    samme arbeidsdeling som sveipen bygger på («en `til_info`-henvendelse
    blir aldri et `ubesvart`-funn»). Å filtrere nyhetsbrev her ville vært
    å legge dømmekraft i et transportledd, og da ville regelen bodd to
    steder.

    IDEMPOTENSEN ER LEVERANDØRENS MELDING-ID, i BÅDE nøkkelen og
    `ekstern_ref`: samme e-post lest to ganger blir én henvendelse, og
    døra returnerer den som alt står der.

    KJENT SVAKHET, NAVNGITT (CodeRabbit 15/9): Graphs melding-id er IKKE
    stabil over en FLYTTING mellom mapper — den blir det først med
    `Prefer: IdType="ImmutableId"` på delta- og meldingskallene. En
    melding som flyttes ut av innboksen og inn igjen får derfor ny id, og
    blir en ny henvendelse.

    DET ER IKKE NOE DENNE BROEN INNFØRER: `epost_melding` deduplikerer på
    NØYAKTIG samme id `(tenant, kilde_id, leverandor_melding_id)`, så
    innhenteren har hatt egenskapen siden 175. Broen arver den.

    OG DEN RETTES IKKE HER, med vilje: å be om immutable id-er endrer
    id-ene Graph returnerer, så hver ALLEREDE hentet melding ville sett
    ny ut — en engangs dobbeltimport i hver kundes register. Det er en
    datamigrering med sin egen dom, ikke en bieffekt av en bro.

    M-17s EGNE HJELPERE BRUKES, ikke kopier av dem. Avsenderhashen er
    gjenkjenningen på tvers av henvendelser, og to normaliseringer ville
    gjort den samme kunden til to — nøyaktig det `_avsenderhash` er
    skrevet for å hindre.
    """
    from api.kundeservice import (_AAD_AVSENDER, _avsenderhash,
                                  _avsendermaske, _krypter, _utled)
    ref = str(m["id"])
    # HUSETS EGEN UTLEDER, ikke en kopi av formen: `_utled` er den
    # samme funksjonen HTTP-inntaket bruker, så en e-post som kommer
    # begge veier får samme id. To utledninger som «skal være like» er
    # før eller siden to ulike.
    hid = _utled("henvendelse", tenant, f"epost:{ref}")
    e_ct, e_n = _krypter(dek, key_id, tenant, emne or "(uten emne)")
    k_ct, k_n = _krypter(dek, key_id, tenant, kropp or "(uten innhold)")
    mottatt = m.get("receivedDateTime")
    if fra and "@" in fra:
        a_ct, a_n = _krypter(dek, key_id, tenant, fra.strip(),
                             aad=_AAD_AVSENDER)
        rad = conn.execute(
            "SELECT * FROM m17_ta_imot(%s,%s,'epost',%s,%s::timestamptz,"
            "                          %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, hid, ref, mottatt, _avsenderhash(fra), e_ct, e_n,
             k_ct, k_n, key_id, AKTOR, _avsendermaske(fra), a_ct,
             a_n)).fetchone()
    else:
        # Uten adresse finnes ingen svarvei — meldingen hører likevel
        # hjemme i registeret, og 12-arg-formen tar den.
        rad = conn.execute(
            "SELECT * FROM m17_ta_imot(%s,%s,'epost',%s,%s::timestamptz,"
            "                          %s,%s,%s,%s,%s,%s,%s)",
            (tenant, hid, ref, mottatt, _avsenderhash(fra or ""), e_ct,
             e_n, k_ct, k_n, key_id, AKTOR)).fetchone()
    ny = bool(rad and rad[0])
    # 259: EN E-POST SOM SELV SIER AT DEN ER AUTOMATISK, klassifiseres idet
    # den kommer inn. Broen melder faktumet; dommen står i M-17s dør.
    # Bare for en NY henvendelse — det som alt ligger i køen, røres ikke.
    if ny and _autopost_pa():
        grunn = automatisk_grunn(m, fra)
        if grunn:
            conn.execute("SELECT m17_klassifiser_automatisk(%s,%s,%s)",
                         (tenant, hid, grunn))
    return ny


def _lagre(conn, tenant, kilde_id, m, kropp: str | None, kropp_type) -> bool:
    """Én melding → én rad (ON CONFLICT DO NOTHING). -> ny?"""
    from db import kryptering
    fra, fra_navn = _adresse(m.get("from"))
    til = [_adresse(x)[0] for x in (m.get("toRecipients") or [])][:20]
    emne = str(m.get("subject") or "")
    forhand = str(m.get("bodyPreview") or "")[:400]
    payload = {"fra": fra, "fra_navn": fra_navn, "til": til, "emne": emne,
               "forhandsvisning": forhand,
               "kropp": (kropp if kropp is not None else forhand)[:MAKS_KROPP],
               "kropp_type": kropp_type or "text"}
    key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(conn, tenant)
    ct, nonce = kryptering.krypter(dek, payload, tenant, key_id)
    rad = conn.execute(
        "INSERT INTO epost_melding (tenant, kilde_id, leverandor_melding_id,"
        " trad_id, mottatt_ts, retning, avsender_hash, emne_hash,"
        " kropp_kryptert, nonce, key_id, har_vedlegg)"
        " VALUES (%s,%s,%s,%s,%s,'inn',%s,%s,%s,%s,%s,%s)"
        " ON CONFLICT (tenant, kilde_id, leverandor_melding_id) DO NOTHING"
        " RETURNING melding_id",
        (tenant, kilde_id, str(m["id"]), m.get("conversationId"),
         m.get("receivedDateTime"), _hash(fra), _hash(emne), ct, nonce,
         key_id, bool(m.get("hasAttachments")))).fetchone()
    if rad is None:
        return False
    # BROEN STÅR I SITT EGET SAVEPOINT. Runden committer én gang per
    # SIDE, så et unntak herfra ville rullet tilbake hele sidens
    # meldinger — innhentingen ville tapt data fordi et LEDD ETTER den
    # feilet. Feiler broen, står e-posten der den skal, og linjen sier
    # hvorfor. En henvendelse kan alltid lages senere; en tapt melding
    # kommer aldri tilbake (delta-cursoren har gått videre).
    if _bro_pa():
        try:
            with conn.transaction():
                if _til_kundeservice(conn, tenant, m, fra, emne,
                                     payload["kropp"], dek, key_id):
                    _log("epost_til_kundeservice", tenant=tenant,
                         melding=str(m["id"])[:12])
        except Exception as e:                    # noqa: BLE001
            # TYPENAVNET, ikke meldingen: et unntak kan bære emne eller
            # adresse, og loggen her skal aldri gjøre det.
            _log("epost_til_kundeservice_feilet", tenant=tenant,
                 melding=str(m["id"])[:12], feil=type(e).__name__)
    return True


def hent_en(conn, rad, *, graf=graph_get, veksler=None) -> dict:
    """Én kilde, én runde. `graf`/`veksler` er testsnittene."""
    from api.epost_kilde import (KildeFeil, hent_access_token,
                                 kildens_rot)
    from db.pg import sett_kontekst
    tenant, kilde_id, _postboks, delta, _sist = rad
    kid = str(kilde_id)
    rid = f"epost-{kid[:8]}"
    ut = {"kilde": kid[:8], "sett": 0, "nye": 0, "sider": 0}
    sett_kontekst(conn, tenant, AKTOR, rid)
    try:
        access = hent_access_token(conn, tenant, kilde_id, veksler=veksler)
        rot = kildens_rot(conn, tenant, kilde_id)
    except KildeFeil as e:
        conn.rollback()
        return _feilet(conn, tenant, kilde_id, rid, ut, "token", str(e))
    conn.rollback()
    # CURSOREN GJELDER POSTBOKSEN DEN BLE HENTET FRA. En kilde som er
    # koblet på nytt med delescopet bytter rot (`/me` → `/users/<adresse>`),
    # og en cursor fra den gamle roten peker da inn i en ANNEN innboks —
    # da starter kilden forfra, fra nå.
    url = delta if delta and delta.startswith(GRAPH + rot + "/") \
        else delta_start(rot)
    neste_delta = None
    try:
        for _ in range(MAKS_SIDER):
            side = graf(access, url)
            ut["sider"] += 1
            sett_kontekst(conn, tenant, AKTOR, rid)
            for m in side.get("value") or []:
                if not m.get("id"):
                    continue
                if "@removed" in m:
                    # SLETTET I POSTBOKSEN (210): delta leverer slettingen
                    # som en `@removed`-post, og registeret speiler den —
                    # samme visking som menneskets 176, egen hendelse.
                    if _fjernet_i_kilden(conn, tenant, kilde_id, str(m["id"])):
                        ut["fjernet"] = ut.get("fjernet", 0) + 1
                    continue
                ut["sett"] += 1
                kropp, ktype = None, None
                try:
                    k = graf(access, f"{GRAPH}{rot}/messages/{m['id']}"
                             "?$select=body", tekstkropp=True)
                    kropp = str(((k.get("body") or {}).get("content")) or "")
                    ktype = (k.get("body") or {}).get("contentType")
                except GraphFeil:
                    kropp = None                   # forhåndsvisningen står
                if _lagre(conn, tenant, kilde_id, m, kropp, ktype):
                    ut["nye"] += 1
            conn.commit()
            if side.get("@odata.deltaLink"):
                neste_delta = side["@odata.deltaLink"]
                break
            url = side.get("@odata.nextLink") or ""
            if not url:
                break
    except GraphFeil as e:
        conn.rollback()
        if e.status in (401, 403):
            return _feilet(conn, tenant, kilde_id, rid, ut, "graph_auth",
                           str(e))
        ut["forbigaende"] = f"graph_{e.status}"
        _log("epost_inntak_forbigaende", **ut)
        return ut
    # AVSTEMMINGEN (210): delta forteller bare om slettinger ETTER forrige
    # henting. Det som alt var slettet da kilden kom inn, eller mens delta
    # sto stille, må spørres om — et begrenset antall av de eldst sjekkede
    # per runde, så køen roterer og ingen runde blir lang.
    ut["avstemt"], ut["fjernet_ved_avstemming"] = _avstem(
        conn, tenant, kilde_id, access, graf, rot)
    sett_kontekst(conn, tenant, AKTOR, rid)
    conn.execute(
        "UPDATE epost_kilde SET sist_hentet_ts = now(),"
        " delta_token = coalesce(%s, delta_token)"
        " WHERE tenant=%s AND kilde_id=%s", (neste_delta, tenant, kilde_id))
    conn.commit()
    return ut


#: Hvor mange av kildens eldst sjekkede meldinger som spørres om per runde.
AVSTEM_PER_RUNDE = 20


def _fjernet_i_kilden(conn, tenant, kilde_id, lev_id: str) -> bool:
    rad = conn.execute("SELECT m6_melding_fjernet_i_kilden(%s,%s,%s,%s)",
                       (tenant, kilde_id, lev_id, AKTOR)).fetchone()
    return bool(rad and rad[0])


def _avstem(conn, tenant, kilde_id, access, graf,
            rot: str = "/me") -> tuple[int, int]:
    """-> (sjekket, fjernet). 404 fra Graph = borte fra postboksen (slettet
    eller flyttet ut av innboksen) → speiles. Enhver annen feil stopper
    avstemmingen for denne runden uten å røre noe: usikkerhet sletter
    aldri."""
    sett_kontekst_avstem(conn, tenant)
    # (Tillitsgrense-porten utleder kallsettet statisk: `FROM navn(` i ÉN
    # literal.)
    rader = conn.execute(
        "SELECT leverandor_melding_id FROM m6_avstemmingskandidater(%s,%s,%s)",
        (tenant, kilde_id, AVSTEM_PER_RUNDE)).fetchall()
    conn.rollback()
    finnes: list[str] = []
    fjernet = 0
    for (lev_id,) in rader:
        try:
            graf(access, f"{GRAPH}{rot}/messages/{lev_id}?$select=id")
        except GraphFeil as e:
            if e.status == 404:
                sett_kontekst_avstem(conn, tenant)
                if _fjernet_i_kilden(conn, tenant, kilde_id, lev_id):
                    fjernet += 1
                conn.commit()
                continue
            break
        finnes.append(lev_id)
    if finnes:
        sett_kontekst_avstem(conn, tenant)
        conn.execute("SELECT m6_marker_sjekket(%s,%s,%s)",
                     (tenant, kilde_id, finnes))
        conn.commit()
    return len(finnes) + fjernet, fjernet


def sett_kontekst_avstem(conn, tenant):
    from db.pg import sett_kontekst
    sett_kontekst(conn, tenant, AKTOR, "epost-avstem")


def _feilet(conn, tenant, kilde_id, rid, ut, grunn, detalj) -> dict:
    """Autentiseringen sviktet: kilden er `feilet` — veien tilbake er en
    ny samtykkerunde (PR-B). Ingen adresse i loggen; `detalj` er
    kildemodulens egen setning uten token."""
    from db.pg import sett_kontekst
    sett_kontekst(conn, tenant, AKTOR, rid)
    conn.execute("UPDATE epost_kilde SET status='feilet'"
                 " WHERE tenant=%s AND kilde_id=%s AND status='aktiv'",
                 (tenant, kilde_id))
    conn.commit()
    ut["feilet"] = grunn
    _log("epost_inntak_kilde_feilet", grunn=grunn, detalj=detalj[:120], **ut)
    return ut


def _log(hendelse: str, **felt) -> None:
    print(json.dumps({"hendelse": hendelse, **felt}, ensure_ascii=False),
          flush=True)


# ---------------------------------------------------------------------
# UTSENDINGEN (181): svaret et menneske skrev og trykket send på.
#
# Her, og ikke i web-API-et, fordi nøkkelen til postboksen ligger her
# (088). Prisen er inntil fem minutter, og flaten sier det.
#
# Graphs `reply` svarer AVSENDEREN i den opprinnelige tråden: vi sender
# aldri en adresse, og kan derfor heller ikke sende til feil. Emnet blir
# «Re: …» hos Microsoft, og meldingen havner i kundens «Sendt».
# ---------------------------------------------------------------------


def sendekandidater(conn, grense: int = 20) -> list:
    conn.rollback()
    rader = conn.execute("SELECT * FROM m6_sendekandidater(%s)",
                         (grense,)).fetchall()
    conn.rollback()
    return rader


def graph_post(access: str, url: str, kropp: dict) -> None:
    """POST mot Graph over ssrf-transporten. Kaster GraphFeil."""
    import json as _json

    from api import ssrf
    from api.epost_kilde import hent_konfig
    if not url.startswith(GRAPH + "/"):
        raise GraphFeil(0, "url utenfor graph")
    konfig = hent_konfig()
    klient = ssrf.lag_klient(konfig.allowlist if konfig else ())
    try:
        r = klient.post(url, content=_json.dumps(kropp).encode("utf-8"),
                        headers={"authorization": f"Bearer {access}",
                                 "content-type": "application/json"})
        ssrf.les_begrenset(r)
        if r.status_code not in (200, 202, 204):
            raise GraphFeil(r.status_code)
    except ssrf.SsrfAvvist as e:
        raise GraphFeil(0, type(e).__name__) from e
    except OSError as e:
        raise GraphFeil(0, type(e).__name__) from e
    finally:
        klient.close()


def send_ett(conn, rad, *, poster=graph_post, veksler=None) -> dict:
    """Ett svar ut. `poster`/`veksler` er testsnittene."""
    from api.epost_kilde import (KildeFeil, hent_access_token,
                                 kildens_rot)
    from db import kryptering
    from db.pg import sett_kontekst
    tenant, utkast_id, _melding_id, kilde_id = rad
    uid = str(utkast_id)
    rid = f"svar-{uid[:8]}"
    ut = {"utkast": uid[:8]}

    def feilet(grunn):
        sett_kontekst(conn, tenant, AKTOR, rid)
        conn.execute("SELECT m6_svar_feilet(%s,%s,%s,%s)",
                     (tenant, utkast_id, grunn, AKTOR))
        conn.commit()
        ut["feilet"] = grunn
        _log("epost_svar_feilet", **ut)
        return ut

    sett_kontekst(conn, tenant, AKTOR, rid)
    rader = conn.execute("SELECT * FROM m6_for_utsending(%s,%s)",
                         (tenant, utkast_id)).fetchone()
    if rader is None:
        conn.rollback()
        return feilet("utkast_borte")
    status, lev_id, ct, nonce, key_id = rader[0], rader[1], rader[2], \
        rader[3], rader[4]
    if status != "sendes":
        conn.rollback()
        ut["hoppet"] = status            # noen andre rakk den først
        return ut
    if not lev_id or ct is None:
        conn.rollback()
        return feilet("uten_tekst_eller_traad")
    try:
        dek = kryptering.hent_dek(conn, tenant, key_id)
        tekst = kryptering.dekrypter(dek, bytes(ct), bytes(nonce), tenant,
                                     key_id)["tekst"]
    except Exception:                                   # noqa: BLE001
        conn.rollback()
        return feilet("uleselig_utkast")
    try:
        access = hent_access_token(conn, tenant, kilde_id, veksler=veksler)
        # SVARET GÅR FRA POSTBOKSEN MELDINGEN KOM TIL: en henvendelse til
        # post@ besvares fra post@, ikke fra den ansattes egen adresse.
        rot = kildens_rot(conn, tenant, kilde_id)
    except KildeFeil:
        conn.rollback()
        return feilet("token_avvist")
    conn.rollback()
    try:
        # `reply` legger svaret i TRÅDEN og sender til avsenderen. Vi
        # oppgir aldri en mottaker: den er Microsofts egen, fra den
        # opprinnelige meldingen.
        poster(access,
               f"{GRAPH}{rot}/messages/{lev_id}/reply",
               {"comment": tekst})
    except GraphFeil as e:
        conn.rollback()
        if e.status in (401, 403):
            return feilet("sendetilgang_avvist")
        if e.status == 429 or (e.status and 500 <= e.status < 600):
            # DRIFT, ikke en dom: utkastet står i kø og prøves igjen.
            #
            # 429 HØRER HJEMME HER (CodeRabbit). Graph struper normalt,
            # og en struping er det motsatte av et nei: den sier «senere»
            # om nøyaktig det samme kallet. Uten denne linja døde svaret
            # som `feilet` på et svar som ba oss vente — og et menneske
            # som hadde skrevet teksten selv, måtte skrevet den på nytt.
            ut["forbigaende"] = f"graph_{e.status}"
            _log("epost_svar_forbigaende", **ut)
            return ut
        return feilet(f"graph_{e.status or 0}")
    sett_kontekst(conn, tenant, AKTOR, rid)
    ny = conn.execute("SELECT m6_svar_sendt(%s,%s,%s)",
                      (tenant, utkast_id, AKTOR)).fetchone()[0]
    conn.commit()
    ut["sendt"] = bool(ny)
    return ut


def send_runde(tjeneste, conn, *, poster=graph_post, veksler=None) -> dict:
    """Køen ut, én runde. Kill-switchen er inntakets: en bryter som
    stopper HELE M-6 er lettere å huske enn to."""
    if er_av():
        return {"av": True, "plukket": 0, "resultater": []}
    rader = sendekandidater(conn)
    if not rader:
        return {"plukket": 0, "resultater": []}
    resultater = [send_ett(conn, r, poster=poster, veksler=veksler)
                  for r in rader]
    res = {"plukket": len(rader), "resultater": resultater}
    _log("epost_svar_runde", **res)
    return res


def kjor_en_runde(tjeneste, conn, *, graf=graph_get, veksler=None) -> dict:
    if er_av():
        _log("epost_inntak_av")
        return {"av": True, "plukket": 0, "resultater": []}
    rader = kandidater(conn)
    start = time.monotonic()
    resultater = [hent_en(conn, rad, graf=graf, veksler=veksler)
                  for rad in rader]
    res = {"plukket": len(rader), "resultater": resultater,
           "ms": int((time.monotonic() - start) * 1000)}
    if rader:
        _log("epost_inntak_runde", **res)
    # SVARENE UT i samme runde: køen er menneskets, og den skal ikke
    # vente på neste tick fordi inntaket ikke fant noe.
    res["sending"] = send_runde(tjeneste, conn, veksler=veksler)
    return res
