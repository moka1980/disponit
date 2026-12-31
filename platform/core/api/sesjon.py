"""Brukersesjon over OIDC (PR-010 v1–v6): fire ruter, tre cookies,
callback-statusmaskin, rate-grenser, browserbinding.

Sikkerhetsgrensene som bor HER (ikke i biblioteket): browserbindingen
(v4 §1), tenant/provider-allowlist, callback-statusmaskinen med atomisk
konsum FØR nettverkskall (v4 §3), sesjonsgrensen serialisert (v3 §6),
rate-grensene (v4 §4) og at cookie XOR Bearer (v2 §8).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import psycopg
from starlette.requests import Request
from starlette.responses import Response

from db import kryptering
from db.pg import sett_kontekst, sett_tenant
from . import oidc
from .autorisasjon import scopes_for_roller

# --- Cookie-navn (v2 §2, v3 §4, v4 §1) -------------------------------------
C_SESJON = "__Host-disponit_sesjon"     # HttpOnly, referanse
C_CSRF = "__Host-disponit_csrf"         # JS-lesbar (UI må lese)
C_BINDING = "__Host-disponit_oidc"      # HttpOnly, browserbinding

# Reservert tenant for DELT pålogging (189). Samme form som `_oidc`,
# den kontekstløse verdien de RLS-frie oidc-tabellene allerede føres
# på. Ingen kunde kan hete dette: `_tenant_fra_host` tar første ledd av
# et vertsnavn, og en DNS-etikett kan ikke begynne med understrek.
PLATTFORM = "_plattform"
# 192: der en identitet står mens hun registrerer sitt første firma. Ikke et
# firma, og aldri data — bare et sted å ha ett scope.
REGISTRERING = "_registrering"
#: Formen på et firmanavn, speilet fra `firma_tenant_form` (190). Den
#: brukes bare til å avvise umulige ØNSKER tidlig — autoriteten er og
#: forblir medlemskapet.
FIRMAFORM = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")

INAKTIV_MIN = 30
ABSOLUTT_TIMER = 12
LOGIN_TX_MIN = 10
MAKS_SESJONER = 5

# Rate (v4 §4): (fase, vindu_s, maks, backoff_s)
RATE = {
    "start":            (300, 20, 0),
    "callback_ugyldig": (300, 10, 900),
    "callback_token":   (300, 10, 900),
    "medlemskap":       (900, 5, 3600),
    "nodbrems":         (900, 200, 1800),
    # 082 (M-8): den offentlige tidsvalg-veien — nøklet på IP + token_id
    # etter formatsjekk (api/tidsvalg.py). Vinduet speiler nginx-sonen
    # disponit_tidsvalg (30 r/m) med backoff når bøtten renner over.
    "tidsvalg":         (300, 150, 900),
}


class SesjonFeil(Exception):
    def __init__(self, kode: str, http: int = 401, retry_after: int = 0):
        self.kode, self.http, self.retry_after = kode, http, retry_after


def _hash(v: str) -> str:
    return hashlib.sha256(v.encode("utf-8")).hexdigest()


def er_forventet_origin(origin: str, host: str) -> bool:
    """EKSAKT same-origin (P1): scheme https, host == forventet host, ingen
    userinfo/path/query/fragment, og port default (443) eller udefinert.
    En substringtest ville sluppet `disponit.com.evil.example` og
    `https://disponit.com@evil` gjennom."""
    from urllib.parse import urlsplit
    if not origin:
        return False
    try:
        d = urlsplit(origin)
    except ValueError:
        return False
    if d.scheme != "https" or d.username or d.password:
        return False
    if d.path or d.query or d.fragment:
        return False
    if (d.hostname or "").lower() != host.lower():
        return False
    # Port må være 443 (https-default) eller uoppgitt — aldri en avvikende.
    if d.port not in (None, 443):
        return False
    return True


def trygg_retursti(raa) -> str:
    """En LOKAL absolute-path-referanse (P1): nøyaktig én ledende skråstrek,
    ingen scheme/netloc, ingen backslash eller kontrolltegn. `startswith('/')`
    slapp `//evil.example/phish` gjennom — en scheme-relativ URL som
    navigerer browseren til et fremmed vertsnavn. Ugyldig → '/'."""
    from urllib.parse import urlsplit
    if not isinstance(raa, str) or not raa.startswith("/"):
        return "/"
    # `//x` (scheme-relativ) og `/\x` (backslash-triks) må avvises.
    if raa.startswith("//") or raa.startswith("/\\") or "\\" in raa:
        return "/"
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in raa):   # CR/LF/kontroll
        return "/"
    d = urlsplit(raa)
    # En ren path-referanse har verken scheme eller netloc.
    if d.scheme or d.netloc:
        return "/"
    return d.path + (("?" + d.query) if d.query else "")


def _naa() -> datetime:
    return datetime.now(timezone.utc)


def _cookie(navn: str, verdi: str, *, http_only: bool, max_age: int) -> str:
    flagg = [f"{navn}={verdi}", "Path=/", "Secure", "SameSite=Lax",
             f"Max-Age={max_age}"]
    if http_only:
        flagg.append("HttpOnly")
    return "; ".join(flagg)


def _slett_cookie(navn: str, http_only: bool = True) -> str:
    return _cookie(navn, "", http_only=http_only, max_age=0)


# ---------------------------------------------------------------------------
# Rate-grenser: atomisk increment + grensekontroll (v4 §4)
# ---------------------------------------------------------------------------

def _rate(conn, fase: str, nokkel: str) -> None:
    vindu_s, maks, backoff_s = RATE[fase]
    rad = conn.execute(
        "INSERT INTO oidc_rate (fase, nokkel, teller, vindu_start)"
        " VALUES (%s,%s,1,now())"
        " ON CONFLICT (fase, nokkel) DO UPDATE SET"
        "   teller = CASE WHEN oidc_rate.vindu_start"
        "                 < now() - make_interval(secs => %s)"
        "                THEN 1 ELSE oidc_rate.teller + 1 END,"
        "   vindu_start = CASE WHEN oidc_rate.vindu_start"
        "                 < now() - make_interval(secs => %s)"
        "                THEN now() ELSE oidc_rate.vindu_start END,"
        "   sperret_til = CASE WHEN oidc_rate.teller + 1 > %s AND %s > 0"
        "                 THEN now() + make_interval(secs => %s)"
        "                 ELSE oidc_rate.sperret_til END"
        " RETURNING teller, sperret_til",
        (fase, nokkel, vindu_s, vindu_s, maks, backoff_s, backoff_s)
    ).fetchone()
    teller, sperret = rad
    if sperret is not None and sperret > _naa():
        raise SesjonFeil("rate_grense_login", 429,
                         int((sperret - _naa()).total_seconds()))
    if teller > maks:
        raise SesjonFeil("rate_grense_login", 429, vindu_s)


def _ip_prefiks(request: Request) -> str:
    # nginx setter X-Forwarded-For = klientens IP (PR-009b). /32 v4, /64 v6.
    fwd = request.headers.get("x-forwarded-for", "")
    ip = fwd.split(",")[0].strip() or (request.client.host if request.client
                                       else "0.0.0.0")
    if ":" in ip:
        return ":".join(ip.split(":")[:4]) + "::/64"
    return ip + "/32"


# ---------------------------------------------------------------------------
# Provider-oppslag: tenant fra host, provider fra allowlist
# ---------------------------------------------------------------------------

def _innloggingstenant(conn, tjeneste, request: Request,
                       provider_id: str) -> str:
    """Hvilken tenantkontekst innloggingen SELV kjører under.

    To former, og raden avgjør hvilken:

      * Finnes `(_plattform, provider_id)` i `tenant_oidc_provider`, er
        påloggingen DELT: alle firmaer bruker samme adresse og samme
        leverandør, og hvilket firma brukeren hører til avgjøres FØRST i
        callbacken, av `bruker_tenant` (migrasjon 189). Vertsnavnet leses
        ikke i det hele tatt.
      * Finnes raden ikke, utledes tenant av verten som før.

    Det gjør overgangen til data, ikke til en utrulling: raden settes inn når
    en delt pålogging er satt opp, og slettes den, er gammel oppførsel
    tilbake i neste forespørsel. Kan vi ikke lese tabellen, faller vi ned på
    vertsveien — en innlogging som ikke vet bedre skal oppføre seg som i går.
    """
    try:
        sett_tenant(conn, PLATTFORM)
        rad = conn.execute(
            "SELECT 1 FROM tenant_oidc_provider"
            " WHERE tenant=%s AND provider_id=%s",
            (PLATTFORM, provider_id)).fetchone()
        if rad is not None:
            return PLATTFORM
    except psycopg.Error:
        conn.rollback()
    return _tenant_fra_host(tjeneste, request)


def _tenant_fra_host(tjeneste, request: Request) -> str:
    """Workspace utledes SERVER-SIDE fra den kanoniske hosten nginx satte
    (X-Disponit-Host), aldri fra body (v2 §5 / v5 §1).

    RESERVEVEIEN etter 189. Den brukes fortsatt for hvert firma som har sin
    egen host, og er den eneste veien før den delte påloggingen er satt opp.
    """
    host = request.headers.get("x-disponit-host") \
        or request.headers.get("host", "").split(":")[0]
    # I v1 er workspace == host; en ekte slug→tenant-mapping er data. For
    # staging bruker vi host direkte som tenant-slug.
    if not host:
        return ""
    slug = host.lower().split(".")[0]
    # Understrek-prefikset er RESERVERT for plattformens egne kontekster
    # (`_oidc`, `_plattform`). En DNS-etikett kan ikke begynne med understrek,
    # så dette skal aldri kunne skje — men `init-tenant.sh` validerer ikke
    # tenantnavnet i det hele tatt, og `X-Disponit-Host` kommer fra en
    # nginx-mal noen kan skrive feil. En reservert navneplass som bare er
    # beskyttet av en kommentar, er ikke beskyttet.
    return "" if slug.startswith("_") else slug


def _provider_for(conn, tenant: str, provider_id: str,
                  allowlist_env: dict) -> oidc.Provider:
    rad = conn.execute(
        "SELECT p.issuer, p.discovery_url, p.client_id, p.client_secret_ref,"
        " p.tillatte_algoritmer, t.redirect_uris, p.issuer_mal"
        "  FROM oidc_provider p JOIN tenant_oidc_provider t"
        "    ON t.provider_id = p.provider_id"
        " WHERE p.provider_id=%s AND p.aktiv AND t.tenant=%s",
        (provider_id, tenant)).fetchone()
    if rad is None:
        raise SesjonFeil("ukjent_provider", 400)
    issuer, disc, cid, secret_ref, algs, redirect_uris, issuer_mal = rad
    secret = allowlist_env.get(secret_ref)
    if not secret:
        # Manglende credential → provideren er utilgjengelig, fail-closed.
        raise SesjonFeil("provider_utilgjengelig", 400)
    allow = _staging_allowlist()
    return (oidc.Provider(provider_id, issuer, disc, cid, secret,
                          tuple(algs), allow, issuer_mal),
            list(redirect_uris))


def _staging_allowlist() -> tuple:
    """Eksakt (scheme,host,port,cidr) for test-IdP, fra miljø. Tom i prod."""
    raa = os.environ.get("DISPONIT_OIDC_ALLOWLIST", "")
    ut = []
    for post in filter(None, (p.strip() for p in raa.split(";"))):
        s, h, p, c = post.split(",")
        ut.append((s, h, int(p), c))
    return tuple(ut)


def _cred_env() -> dict:
    """Provider-hemmeligheter fra LoadCredential-miljøet (PR-009 §5).
    Navn på formen DISPONIT_OIDC_SECRET_<ref>."""
    ut = {}
    for k, v in os.environ.items():
        if k.startswith("DISPONIT_OIDC_SECRET_"):
            ut[k[len("DISPONIT_OIDC_SECRET_"):].lower()] = v
    return ut


# ---------------------------------------------------------------------------
# POST /v1/oidc/start (v5 §1) → 303
# ---------------------------------------------------------------------------

def les_startkropp(content_type: str, raa: bytes) -> dict:
    """Parse /oidc/start-kroppen. V2 (PR-011): innlogging skjer som TOPPNIVÅ-
    navigasjon via et ordinært <form method="post">, som sender
    application/x-www-form-urlencoded — ikke JSON. Vi tar imot begge:
    JSON-veien er uendret (byte-for-byte), form-veien er additiv. Begge
    kroppene går gjennom NØYAKTIG samme Origin/Sec-Fetch- og
    provider-validering i handleren. Kaster ValueError ved uleselig kropp.
    """
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct == "application/x-www-form-urlencoded":
        from urllib.parse import parse_qsl
        return dict(parse_qsl(raa.decode("utf-8"), keep_blank_values=True))
    return json.loads(raa.decode("utf-8")) if raa else {}


def oidc_start(tjeneste, request: Request) -> Response:
    from .app import _rid, _feilsvar, kanonisk_json
    rid = _rid(request)
    # Fetch Metadata / Origin (v5 §1 + v6 §4): fravær av Sec-Fetch-Site →
    # krev godkjent Origin, ellers avvis.
    sfs = request.headers.get("sec-fetch-site")
    host = request.headers.get("x-disponit-host") \
        or request.headers.get("host", "").split(":")[0]
    if sfs is not None:
        if sfs not in ("same-origin", "same-site", "none"):
            return _feilsvar("request_feilformet", rid)
    else:
        # P1 (Codex): en substringtest (`host in origin`) er IKKE same-origin
        # — `Origin: https://disponit.com.evil.example` inneholder host-navnet.
        # Krev EKSAKT forventet origin: https://<kanonisk host>, riktig/default
        # port, ingen userinfo/path/query/fragment.
        if not host or not er_forventet_origin(request.headers.get("origin", ""),
                                               host):
            return _feilsvar("request_feilformet", rid)

    try:
        conn = tjeneste.pool.hent()
    except (TimeoutError, psycopg.Error):
        return _feilsvar("db_utilgjengelig", rid)
    try:
        raa = request.scope.get("state", {}).get("kropp", b"")
        try:
            data = les_startkropp(request.headers.get("content-type", ""), raa)
        except ValueError:
            return _feilsvar("request_feilformet", rid)
        provider_id = data.get("provider_id")
        if not isinstance(provider_id, str):
            return _feilsvar("request_feilformet", rid)
        # Leverandøren må være kjent FØR tenant kan bestemmes: det er raden
        # `(_plattform, provider_id)` som avgjør om påloggingen er delt.
        tenant = _innloggingstenant(conn, tjeneste, request, provider_id)
        if not tenant:
            return _feilsvar("request_feilformet", rid)

        sett_kontekst(conn, tenant, "oidc-start", rid)
        try:
            _rate(conn, "start", f"{_ip_prefiks(request)}|{tenant}|{provider_id}")
            # Nødbremsen er 200 starter per 15 min PER NØKKEL. På den delte
            # påloggingen er tenant den samme for alle, så tenant som nøkkel
            # ville gjort én kundes trafikk til en global innloggingssperre.
            # Der nøkles den på IP-prefikset i stedet — samme bremse, samme
            # tall, men blast-radiusen er den som faktisk lager trafikken.
            _rate(conn, "nodbrems",
                  f"{PLATTFORM}|{_ip_prefiks(request)}"
                  if tenant == PLATTFORM else tenant)
            provider, redirect_uris = _provider_for(
                conn, tenant, provider_id, _cred_env())
            redirect_uri = redirect_uris[0]
            sv = oidc.bygg_start(provider, redirect_uri)
            binding = secrets.token_urlsafe(32)
            # pkce krypteres i ro med tenantens DEK.
            key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(conn, tenant)
            ct, nonce = kryptering.krypter(dek, {"v": sv.code_verifier},
                                           tenant, key_id)
            # Én binding om gangen (v5 §8): ryddes implisitt av at bare denne
            # transaksjonens binding_hash matcher i callback.
            # 196: FIRMAØNSKET. En PREFERANSE, ikke en fullmakt — callbacken
            # bruker det bare hvis medlemskapet finnes. Formen valideres her
            # så en umulig verdi aldri når basen; innholdet autoriserer
            # ingenting uansett.
            onske = data.get("firma")
            if not isinstance(onske, str) or not FIRMAFORM.match(onske or ""):
                onske = None
            conn.execute(
                "INSERT INTO oidc_logintransaksjon (state_hash, binding_hash,"
                " nonce, pkce_kryptert, pkce_nonce, pkce_key_id, provider_id,"
                " tenant_kandidat, retursti, utloper, firma_onske) VALUES"
                " (%s,%s,%s,%s,%s,%s,%s,%s,%s, now() + make_interval(mins => %s),"
                " %s)",
                (_hash(sv.state), _hash(binding), sv.nonce, ct, nonce, key_id,
                 provider_id, tenant, trygg_retursti(data.get("retursti")),
                 LOGIN_TX_MIN, onske))
            conn.commit()
        except SesjonFeil as f:
            conn.rollback()
            r = _feilsvar(f.kode, rid, f.http)
            if f.retry_after:
                r.headers["Retry-After"] = str(f.retry_after)
            return r
        except oidc.OidcFeil:
            conn.rollback()
            return _feilsvar("provider_utilgjengelig", rid, 400)

        r = Response(status_code=303, headers={"Location": sv.autorisasjonsurl,
                                               "x-request-id": rid})
        r.raw_headers.append(
            (b"set-cookie",
             _cookie(C_BINDING, binding, http_only=True,
                     max_age=LOGIN_TX_MIN * 60).encode()))
        return r
    finally:
        tjeneste.pool.gi_tilbake(conn)


# ---------------------------------------------------------------------------
# GET /v1/oidc/callback
# ---------------------------------------------------------------------------

def oidc_callback(tjeneste, request: Request) -> Response:
    from .app import _rid, _feilsvar
    rid = _rid(request)
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    binding = request.cookies.get(C_BINDING)
    try:
        conn = tjeneste.pool.hent()
    except (TimeoutError, psycopg.Error):
        return _feilsvar("db_utilgjengelig", rid)
    try:
        ip = _ip_prefiks(request)
        # Kontekstløst rate-vindu på ugyldig state (før tenant er kjent):
        # bruk en RLS-fri tabell → sett en nøytral tenantkontekst.
        sett_tenant(conn, "_oidc")
        if not code or not state or not binding:
            _rate(conn, "callback_ugyldig", ip)
            conn.commit()
            # Ingen tenant ennå — den bor i logintransaksjonen vi ikke fant.
            _logg_callbackfeil(tjeneste, rid, None, "mangler_parametere")
            return _feil_side(rid)

        # ATOMISK NY→KONSUMERT med binding-sjekk (v4 §3), committes FØR
        # nettverkskall. tenant kommer FRA transaksjonen (v5 §8).
        rad = conn.execute(
            "UPDATE oidc_logintransaksjon SET status='KONSUMERT'"
            " WHERE state_hash=%s AND binding_hash=%s AND status='NY'"
            "   AND utloper > now()"
            " RETURNING provider_id, tenant_kandidat, nonce, pkce_kryptert,"
            "           pkce_nonce, pkce_key_id, retursti, firma_onske",
            (_hash(state), _hash(binding))).fetchone()
        if rad is None:
            _rate(conn, "callback_ugyldig", ip)
            conn.commit()
            # Ukjent, utløpt, allerede konsumert, eller feil binding — de
            # fire ser like ut HER med vilje (samme UPDATE-betingelse), og å
            # skille dem i loggen ville krevd fire oppslag på nettopp den
            # veien en angriper banker på.
            _logg_callbackfeil(tjeneste, rid, None, "state_ikke_gyldig")
            return _feil_side(rid)
        (provider_id, tenant, nonce, ct, pnonce, pkey_id, retursti,
         firma_onske) = rad
        conn.commit()                 # ingen lås under nettverkskallet

        # Dekrypter pkce + veksle + valider (UTEN DB-lås).
        sett_kontekst(conn, tenant, "oidc-callback", rid)
        dekrad = conn.execute("SELECT wrapped_dek FROM tenant_nokler"
                              " WHERE tenant=%s AND key_id=%s",
                              (tenant, pkey_id)).fetchone()
        conn.rollback()
        dek = kryptering._pakk_ut((pkey_id, dekrad[0]), tenant)[1]
        verifier = kryptering.dekrypter(dek, ct, pnonce, tenant, pkey_id)["v"]
        try:
            provider, redirect_uris = _provider_for(
                conn, tenant, provider_id, _cred_env()) \
                if _sett_ctx(conn, tenant, rid) else (None, None)
            ident = oidc.veksle_og_valider(
                provider, redirect_uris[0], code, verifier, nonce)
        except (oidc.OidcFeil, SesjonFeil, Exception) as e:
            _terminer(conn, _hash(state), "FEILET", tenant, rid)
            sett_tenant(conn, "_oidc")
            _rate(conn, "callback_token", ip)
            conn.commit()
            # TYPENAVNET, ikke meldingen. En `OidcFeil` sier gjerne hvilken
            # claim som spriker; en vilkårlig `Exception` kan bære et token
            # eller en URL. Typen skiller «signatur» fra «nettverk» — og kan
            # ikke lekke en hemmelighet.
            _logg_callbackfeil(tjeneste, rid, tenant,
                               f"token_{type(e).__name__}")
            return _feil_side(rid)

        # Medlemskap må finnes (ingen JIT, v3 §2). Sesjon opprettes
        # serialisert (5-grensen, v3 §6), FULLFØRT i SAMME transaksjon.
        try:
            sesjon_cookie, csrf_cookie = _opprett_sesjon(
                conn, tenant, ident, _hash(state), rid, ip,
                firma_onske=firma_onske)
        except SesjonFeil as f:
            conn.rollback()
            # DEN PRESISE KODEN, der den finnes. `ingen_tilgang` er ikke
            # aggregert, så hver hendelse får sin egen linje — og det var
            # nettopp den som var usynlig 13/9: en autentisert identitet uten
            # medlemskap, avvist som den skal, uten et eneste spor.
            _logg_callbackfeil(tjeneste, rid, tenant, "sesjon", f.kode)
            # `firma_ikke_valgt` er ikke en feilet innlogging — det er en
            # innlogging som mangler ett svar brukeren selv må gi. Uten dette
            # ville hun fått nøyaktig samme generiske side som en avvist
            # bruker, og hatt null vei videre. Firmavelgeren er sin egen
            # flate (steg 5 i arcen); til den finnes, er dette i det minste
            # en ærlig beskjed i stedet for en blindvei.
            return _feil_side(rid, f.kode)

        # Ren, relativ redirect (v5 §6) — fjerner code/state fra historikken.
        r = Response(status_code=303, headers={
            # Validert alt ved /start; revalideres her (forsvar i dybden).
            "Location": trygg_retursti(retursti),
            "Referrer-Policy": "no-referrer", "x-request-id": rid})
        for c in (sesjon_cookie, csrf_cookie,
                  _slett_cookie(C_BINDING)):
            r.raw_headers.append((b"set-cookie", c.encode()))
        return r
    finally:
        tjeneste.pool.gi_tilbake(conn)


def _sett_ctx(conn, tenant, rid) -> bool:
    sett_kontekst(conn, tenant, "oidc-callback", rid)
    return True


def _terminer(conn, state_hash, status, tenant, rid):
    sett_kontekst(conn, tenant, "oidc-callback", rid)
    conn.execute("UPDATE oidc_logintransaksjon SET status=%s"
                 " WHERE state_hash=%s AND status='KONSUMERT'",
                 (status, state_hash))


def _firma_for_bruker(conn, bid: str, ident: oidc.Identitet,
                      onske: str | None = None) -> str:
    """bruker_id → firma, uten tenantkontekst. Presist ETT eller ingenting.

    `brukermedlemskap` kan ikke svare på dette. Den har FORCE ROW LEVEL
    SECURITY med `tenant_isolasjon`, som gjelder OGSÅ tabelleieren, så et
    oppslag uten kontekst gir null rader — og konteksten er nettopp det vi
    ikke har ennå. Migrasjon 189 speiler derfor de AKTIVE medlemskapene til
    `bruker_tenant`, som står uten RLS slik `brukeridentitet` og
    `brukersesjon` allerede gjør, av samme grunn: de leses før tenant er
    kjent.

    FLERE FIRMAER GIR AVVISNING, IKKE ET VALG PÅ VEGNE AV BRUKEREN. Å velge
    det første ville logget noen inn i feil firma uten å si det — samme
    klasse som partsregisteret måtte rettes for: to firmaer som ser like ut
    er ikke ett. Firmavelgeren er sin egen flate; til den finnes, er dette
    en dør som sier nei. I dag har 0 av 64 brukere mer enn ett medlemskap.
    """
    rader = conn.execute(
        "SELECT tenant FROM bruker_tenant WHERE bruker_id=%s ORDER BY tenant",
        (bid,)).fetchall()
    if len(rader) == 1:
        return rader[0][0]
    # 196: ØNSKET GJELDER BARE DER MEDLEMSKAPET FINNES. Det kom med inn i
    # runden fra `/v1/oidc/start`, og er en PREFERANSE — aldri en fullmakt.
    # En fremmed som gjetter et firmanavn har ikke kommet nærmere noe: hun
    # må uansett gjennom leverandøren og eie raden.
    if onske and any(r[0] == onske for r in rader):
        return onske
    if not rader:
        # INGEN MEDLEMSKAP ER IKKE LENGER EN BLINDVEI (192).
        #
        # «Ingen JIT-provisjonering» (v3 §2) står ved lag: hun får fortsatt
        # ikke tilgang til noe firma. Men uten et sted å stå kunne hun heller
        # ikke REGISTRERE et — hun kunne ikke bli kunde fordi hun ikke var
        # kunde. Hun får derfor et ekte medlemskap på den reserverte
        # tenanten `_registrering`, med rollen `registrant` og dens ene
        # scope `firma:opprett`. Resten av autorisasjonen virker uendret.
        #
        # Døra håndhever selv at dette bare skjer for noen uten firma, og
        # svarer `false` hvis forutsetningen ikke holder — da er det gamle
        # avslaget fortsatt riktig.
        if conn.execute("SELECT registrant_medlemskap(%s)",
                        (bid,)).fetchone()[0]:
            return REGISTRERING
        sett_tenant(conn, "_oidc")
        _rate(conn, "medlemskap", f"{ident.issuer}|{ident.sub}")
        conn.commit()
        raise SesjonFeil("ingen_tilgang", 401)
    # FLERE MEDLEMSKAP ER IKKE LENGER EN BLINDVEI (196).
    #
    # Fram til nå svarte denne `firma_ikke_valgt`, og det låste henne ute av
    # BEGGE firmaene — også det hun alt jobbet i. Begrunnelsen var god: å
    # velge det første alfabetisk ville logget noen inn i feil firma uten å
    # si det. Men prisen var at et helt bruksmønster ikke fantes.
    #
    # Nå lander hun et sted hun HAR tilgang, skallet sier hvilket firma hun
    # er i, og bytteren er ett klikk unna (den starter en ny innloggingsrunde
    # med `firma` satt — sesjonens tenant er uforanderlig og skal være det).
    # Rekkefølgen er alfabetisk og dermed FORUTSIGBAR: samme bruker lander
    # samme sted hver gang, til hun ber om noe annet.
    return rader[0][0]


def _opprett_sesjon(conn, tenant, ident: oidc.Identitet, state_hash, rid, ip,
                    firma_onske: str | None = None):
    sett_kontekst(conn, tenant, "oidc-callback", rid)
    # Upsert identitet (issuer,sub).
    bid = conn.execute(
        "INSERT INTO brukeridentitet (issuer, sub, profil)"
        " VALUES (%s,%s,%s) ON CONFLICT (issuer,sub) DO UPDATE"
        " SET profil=EXCLUDED.profil RETURNING bruker_id",
        (ident.issuer, ident.sub,
         json.dumps(ident.profil, ensure_ascii=False))).fetchone()[0]
    # DELT PÅLOGGING (189): tenantkandidaten er den reserverte plattform-
    # verdien, ikke et firma. Det ekte firmaet avgjøres her, av brukerens
    # egne medlemskap — og FØRST nå, fordi identiteten ikke fantes før
    # leverandøren hadde svart. Alt under dette punktet kjører på det
    # resolverte firmaet, inkludert advisory-låsen og revisjonssporet.
    if tenant == PLATTFORM:
        tenant = _firma_for_bruker(conn, bid, ident, onske=firma_onske)
        sett_kontekst(conn, tenant, "oidc-callback", rid)
    # Serialiser sesjonsgrensen på (tenant, bruker_id) med en advisory lock
    # (v3 §6). To samtidige callbacker for samme bruker kan da ikke begge
    # se fire sesjoner og lage fem og seks. Advisory lock krever ingen
    # tabellrettighet — til forskjell fra SELECT ... FOR UPDATE.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                 (f"{tenant}|{bid}",))
    # Medlemskap må finnes + aktivt (ingen JIT).
    med = conn.execute(
        "SELECT roller, authz_version FROM brukermedlemskap"
        " WHERE tenant=%s AND bruker_id=%s AND aktiv",
        (tenant, bid)).fetchone()
    if med is None:
        sett_tenant(conn, "_oidc")
        _rate(conn, "medlemskap", f"{ident.issuer}|{ident.sub}")
        conn.commit()
        raise SesjonFeil("ingen_tilgang", 401)
    roller, authz = med
    scopes = scopes_for_roller(roller)

    # 5-grensen: tell aktive, tilbakekall eldste over taket, ATOMISK.
    aktive = conn.execute(
        "SELECT sesjon_id_hash FROM brukersesjon WHERE tenant=%s"
        " AND bruker_id=%s AND NOT tilbakekalt AND utloper > now()"
        " ORDER BY opprettet, id", (tenant, bid)).fetchall()
    while len(aktive) >= MAKS_SESJONER:
        eldst = aktive.pop(0)[0]
        conn.execute("UPDATE brukersesjon SET tilbakekalt=true"
                     " WHERE sesjon_id_hash=%s", (eldst,))

    sesjon = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
        " authz_snapshot, csrf_hash, utloper) VALUES"
        " (%s,%s,%s,%s,%s, now() + make_interval(hours => %s))",
        (_hash(sesjon), tenant, bid, authz, _hash(csrf), ABSOLUTT_TIMER))
    conn.execute("UPDATE oidc_logintransaksjon SET status='FULLFØRT'"
                 " WHERE state_hash=%s AND status='KONSUMERT'", (state_hash,))
    # Innloggingsevidens (uten claims/hemmeligheter).
    conn.execute(
        "INSERT INTO revisjonslogg (tenant, aktor, kilde, input_hash,"
        " policy_id, beslutning, begrunnelse, handling) VALUES"
        " (%s,%s,'oidc','ih','oidc','TILLAT','[]','bruker.innlogging')",
        (tenant, f"bruker:{bid}"))
    conn.commit()
    return (_cookie(C_SESJON, sesjon, http_only=True,
                    max_age=ABSOLUTT_TIMER * 3600),
            _cookie(C_CSRF, csrf, http_only=False,
                    max_age=ABSOLUTT_TIMER * 3600))


# Feilkoder callbacken har lov til å SI noe om. Alt annet er generisk med
# vilje (v5 §6): en innlogging som feiler skal ikke fortelle en angriper om
# brukeren fantes, om passordet var feil, eller om firmaet eksisterer.
# `firma_ikke_valgt` lekker ingenting av det — brukeren har ALLEREDE bevist
# hvem hun er hos leverandøren, og får vite noe bare om sin egen konto.
SYNLIGE_CALLBACKFEIL = frozenset({"firma_ikke_valgt"})


def _logg_callbackfeil(tjeneste, rid: str, tenant: str | None, grunn: str,
                       kode: str = "innlogging_feilet") -> None:
    """Skriv HVORFOR en callback feilet — utad er svaret fortsatt generisk.

    MÅLT 13/9: en ekte innlogging feilet i prod, og journalen hadde IKKE ÉN
    LINJE. Ingen av de fem `_feil_side`-veiene kalte loggeren. Svaret måtte
    graves ut av `oidc_logintransaksjon` i databasen — og det er en vei som
    finnes for meg, ikke for den som drifter klokka tre om natta.

    TO ULIKE TING, OG DE SKAL VÆRE ULIKE:
    Brukeren får `innlogging_feilet` uansett (v5 §6 — svaret gjengir aldri
    URL-parametere, og skiller aldri «ukjent bruker» fra «feil token»; å
    skille dem er å la noen prøve seg fram). LOGGEN skal si nøyaktig hva som
    skjedde. Det er hele grunnen til at de to er skilt.

    KODEN BÆRER AGGREGERINGEN. `innlogging_feilet` er `aggregert=True` —
    «samles i metric, aldri én sak per treff» — nettopp fordi hvem som helst
    kan utløse den fra utsiden; én linje per forsøk ville vært en
    loggflom-vektor. Der det finnes en PRESIS kode (`ingen_tilgang`), brukes
    den, og den er ikke aggregert: da skriver hver hendelse sin egen linje,
    slik den skal.

    `grunn` er en LUKKET streng fra koden — aldri en unntaksmelding, aldri
    noe fra URL-en. En melding kan bære et token; et ord kan ikke.
    """
    try:
        tjeneste.logg.hendelse(kode, rid, tenant, grunn=grunn)
    except Exception:
        # Loggingen skal ALDRI velte innloggingsveien. Feiler den, er
        # feilsiden fortsatt riktig svar — og en tapt linje er mindre verdt
        # enn en tapt innlogging.
        pass


def _feil_side(rid: str, kode: str = "innlogging_feilet") -> Response:
    # Generisk, gjengir ALDRI URL-parametere (v5 §6).
    if kode not in SYNLIGE_CALLBACKFEIL:
        kode = "innlogging_feilet"
    return Response(
        content=json.dumps({"feil": kode}).encode(), status_code=400,
        media_type="application/json",
        headers={"Referrer-Policy": "no-referrer", "x-request-id": rid})


# ---------------------------------------------------------------------------
# GET /v1/sesjon (hvem er jeg) + DELETE (logout)
# ---------------------------------------------------------------------------

def _tjenester(conn, tenant, bid):
    from . import tjenester as tjenestemodul
    return tjenestemodul.for_firma(conn, tenant, bid)


def _er_plattformeier(conn, bid) -> bool:
    """Ser eieren ALT i sine firmaer, må skallet vite det: da beholder
    hun modulmenyen, mens kunden får den rene menyen."""
    return bool(conn.execute("SELECT tjeneste_ser_alt(%s)",
                             (bid,)).fetchone()[0])


def sesjon_hvem(tjeneste, request: Request) -> Response:
    from .app import _rid, _feilsvar, kanonisk_json
    rid = _rid(request)
    conn = tjeneste.pool.hent()
    try:
        # `med_profil`: DETTE er endepunktet som viser hvem du er, og det
        # eneste som skal betale for profiloppslaget.
        prin = slaa_opp_prinsipal(tjeneste, conn, request, rid, med_profil=True)
        if prin is None:
            return _feilsvar("sesjon_ugyldig", rid)
        tenant, bid, scopes, utloper, roller, epost = prin
        _loft_malen(tjeneste, conn, tenant, bid, rid)
        return kanonisk_json(
            {"tenant": tenant, "bruker_id": bid, "scopes": sorted(scopes),
             "roller": sorted(roller), "epost": epost,
             # Navnet hun logget inn med (eier 28/12: «navn i stedet for
             # e-post» i panelet). Visningsdata, som e-posten; None hvis
             # leverandøren ikke ga noe navn.
             "navn": _navnet_hennes(conn, bid),
             # 256: tjenestene firmaet har. Skallet bygger menyen av
             # dem; sperren selv står i `_autentiser`.
             "tjenester": _tjenester(conn, tenant, bid),
             "plattformeier": _er_plattformeier(conn, bid),
             # 196: firmaene hun HAR, så skallet kan tegne bytteren. Lista
             # leses fra det RLS-frie speilet (189) — den samme kilden
             # innloggingen bruker, så de to ikke kan komme i utakt.
             "firmaer": _firmaene_hennes(conn, bid),
             # Bytteren starter en ny innloggingsrunde, og den må gå til
             # SAMME leverandør som identiteten kom fra: feil leverandør
             # ville logget henne inn som en annen person.
             "provider_id": _leverandoren_hennes(conn, bid),
             "utloper": utloper, "request_id": rid}, 200, {"x-request-id": rid})
    finally:
        tjeneste.pool.gi_tilbake(conn)


def _loft_malen(tjeneste, conn, tenant: str, bid: str, rid: str) -> None:
    """ADR-013: et firma som står på en urørt bransjemal fra FØR malene
    ble født som `produksjon`, får den løftet første gang noen i firmaet
    åpner appen. Skallet henter `/v1/sesjon` ved hver oppstart, så dette
    er stedet hvert firma i bruk garantert kommer innom. Ett oppslag når
    det ikke er noe å gjøre; en feil her skal aldri stoppe innloggingen."""
    import psycopg

    from db.pg import sett_kontekst

    from . import firmaregistrering

    if not tenant or tenant.startswith("_"):
        return
    try:
        sett_kontekst(conn, tenant, f"bruker:{bid}", rid)
        if firmaregistrering.loft_urort_mal(conn, tenant):
            conn.commit()
            tjeneste.logg.hendelse("bransjemal_loftet", rid, tenant,
                                   art="drift", aktor=f"bruker:{bid}")
        else:
            conn.rollback()
    except psycopg.Error:
        conn.rollback()


def _navnet_hennes(conn, bid: str) -> str | None:
    """Navnet fra innloggingen (`profil.visningsnavn`, lagret av
    `oidc.py` ved hver innlogging), eller None. Feiler oppslaget, står
    e-posten i skallet som før — navnet er pynt, aldri en forutsetning."""
    import psycopg

    try:
        rad = conn.execute(
            "SELECT profil->>'visningsnavn' FROM brukeridentitet"
            " WHERE bruker_id=%s", (bid,)).fetchone()
    except psycopg.Error:
        try:
            conn.rollback()
        except psycopg.Error:
            pass
        return None
    navn = (rad[0] or "").strip() if rad else ""
    return navn[:128] or None


def _leverandoren_hennes(conn, bid: str) -> str | None:
    """Leverandøren identiteten ble utstedt av, eller None.

    Skallet hadde `firmaer` fra 196, men ingen bytter: uten å vite hvilken
    leverandør runden skal til, kunne den ikke startes (funnet i drift
    20.11.2026 — en invitert godkjenner ble stående i sitt gamle firma).
    None betyr «tegn uten bytter», aldri en gjetning.
    """
    import psycopg

    try:
        rad = conn.execute("SELECT issuer FROM brukeridentitet WHERE"
                           " bruker_id=%s", (bid,)).fetchone()
        if rad is None:
            return None
        treff = []
        for pid, issuer, mal in conn.execute(
                "SELECT provider_id, issuer, issuer_mal FROM oidc_provider"
                " WHERE aktiv ORDER BY provider_id").fetchall():
            if issuer == rad[0]:
                treff.append(pid)
            elif mal:
                try:
                    if oidc._issuermonster(mal).match(rad[0] or ""):
                        treff.append(pid)
                except oidc.OidcFeil:
                    continue
        return treff[0] if len(treff) == 1 else None
    except psycopg.Error:
        conn.rollback()
        return None


def _firmaene_hennes(conn, bid: str) -> list[str]:
    """Firmaene en identitet hører til. Tom liste hvis noe feiler — skallet
    skal tegne uten bytter, ikke nekte å tegne."""
    import psycopg

    try:
        return [r[0] for r in conn.execute(
            "SELECT tenant FROM bruker_tenant WHERE bruker_id=%s"
            "   AND tenant NOT LIKE %s ORDER BY tenant",
            (bid, "\\_%")).fetchall()]
    except psycopg.Error:
        return []


def csrf_matcher(lagret_hash: str | None, request: Request) -> bool:
    """True hvis X-Disponit-CSRF-headeren matcher øktens lagrede `csrf_hash` i
    KONSTANT tid. Manglende header eller hash → False. Dobbel-innsending
    (v2 §8): CSRF-verdien er JS-lesbar (`__Host-disponit_csrf`) og speiles i
    headeren; en fremmed eller fraværende token matcher aldri. Gjenbrukes av
    logout OG browser-mutasjoner (PR-012 /handling)."""
    csrf = request.headers.get("x-disponit-csrf")
    return bool(csrf) and bool(lagret_hash) \
        and hmac.compare_digest(_hash(csrf), lagret_hash)


def sesjon_logout(tjeneste, request: Request) -> Response:
    """Logout tilbakekaller økten — men KUN mot gyldig CSRF (dobbel-innsending,
    v2 §8-ånd). UI-et sender X-Disponit-CSRF fra den JS-lesbare csrf-cookien;
    serveren sammenligner hashen mot øktens lagrede `csrf_hash` i konstant tid.
    En manglende, feil eller ANNEN økts token skal ALDRI kunne logge brukeren
    ut (ellers er logout en CSRF-vektor). Uten CSRF-porten forblir økten urørt.
    """
    from .app import _rid, _feilsvar
    rid = _rid(request)
    sesjon = request.cookies.get(C_SESJON)
    conn = tjeneste.pool.hent()
    try:
        if sesjon:
            # Finn en LEVENDE økt (den herdede funksjonen skjuler tilbakekalte/
            # utløpte). Ingen levende økt → ingenting å verne, idempotent 204.
            rad = conn.execute(
                "SELECT csrf_hash FROM slaa_opp_sesjon(%s)",
                (_hash(sesjon),)).fetchone()
            conn.commit()   # #413, se policyadmin_http._gjenopprett_kontekst
            if rad is not None:
                if not csrf_matcher(rad[0], request):
                    # Forget-forsøk med feil/uten token: ØKTEN URØRT, 403.
                    tjeneste.logg.hendelse("csrf_ugyldig", rid)
                    return _feilsvar("csrf_ugyldig", rid)
                sett_tenant(conn, "_oidc")
                conn.execute("UPDATE brukersesjon SET tilbakekalt=true"
                             " WHERE sesjon_id_hash=%s AND NOT tilbakekalt",
                             (_hash(sesjon),))
                conn.commit()
        r = Response(status_code=204, headers={"x-request-id": rid})
        for c in (_slett_cookie(C_SESJON), _slett_cookie(C_CSRF, False),
                  _slett_cookie(C_BINDING)):
            r.raw_headers.append((b"set-cookie", c.encode()))
        return r
    finally:
        tjeneste.pool.gi_tilbake(conn)


# ---------------------------------------------------------------------------
# Enhetlig prinsipal: cookie XOR Bearer (v2 §8) + authz_version (v2 §3)
# ---------------------------------------------------------------------------

def slaa_opp_prinsipal(tjeneste, conn, request: Request, rid: str,
                       med_profil: bool = False):
    """-> (tenant, bruker_id, scopes, utloper_iso, roller, epost) for en
    gyldig sesjonscookie, ellers None. Kaster SesjonFeil('dobbel_principal')
    hvis BÅDE cookie og Authorization er satt.

    `epost` er VISNINGSDATA og hentes bare når `med_profil` er satt — den er
    `None` for alle andre kall, uansett hva brukeren har registrert. Rollene
    er derimot gratis: de ligger allerede i medlemskapsraden autorisasjonen
    uansett må lese."""
    sesjon = request.cookies.get(C_SESJON)
    har_bearer = bool(request.headers.get("authorization"))
    if sesjon and har_bearer:
        raise SesjonFeil("dobbel_principal", 400)
    if not sesjon:
        return None
    rad = conn.execute(
        "SELECT tenant, bruker_id, authz_snapshot FROM slaa_opp_sesjon(%s)",
        (_hash(sesjon),)).fetchone()
    if rad is None:
        return None
    tenant, bid, snapshot = rad
    # authz_version: sesjonens snapshot må matche aktiv versjon (v2 §3).
    sett_kontekst(conn, tenant, f"bruker:{bid}", rid)
    med = conn.execute(
        "SELECT roller, authz_version FROM brukermedlemskap"
        " WHERE tenant=%s AND bruker_id=%s AND aktiv", (tenant, bid)).fetchone()
    gyldig = med is not None and med[1] == snapshot
    # Hvem er dette? Fire øyne krever at TO FORSKJELLIGE prinsipaler
    # attesterer, og flaten kunne ikke vise hvem som var innlogget — bare
    # `bid_10e5674…`. Med to konti i samme nettleser er det ikke en
    # kosmetisk mangel: eier kunne attestert to ganger som samme prinsipal og
    # først fått vite det av primærnøkkelen. E-posten er øktens EGEN, og
    # hentes derfor uten videre autorisasjon.
    #
    # MEN: `_autentiser` kaller denne funksjonen for HVER cookie-autentisert
    # lesning og mutasjon, og kaster profilen med én gang (Codex P2). Et
    # ubetinget oppslag la derfor en ekstra spørring — og en egen transaksjon
    # å rulle tilbake — på hvert eneste API-kall, for data bare /v1/sesjon
    # viser. Én skjerm gjør flere slike kall. Derfor `med_profil`, og
    # oppslaget ligger FØR rollbacken: samme transaksjon som medlemskapet, så
    # profilen koster én spørring og ingen ny rundtur.
    ident = conn.execute(
        "SELECT profil->>'epost' FROM brukeridentitet WHERE bruker_id=%s",
        (bid,)).fetchone() if (gyldig and med_profil) else None
    # #413: COMMIT, IKKE ROLLBACK. `slaa_opp_sesjon` bumper `siste_bruk` i
    # denne transaksjonen; rollbacken kastet bumpen hver gang, og «inaktiv
    # i 30 minutter» ble «30 minutter siden innlogging» for alle. SET LOCAL-
    # konteksten dør uansett ved commit — det var hele grunnen til at
    # transaksjonen skulle lukkes her (se `_gjenopprett_kontekst`).
    conn.commit()
    if not gyldig:
        return None
    # `brukermedlemskap.roller` er `TEXT[] NOT NULL` — men det forbyr bare
    # SELV arrayet å være NULL, ikke ELEMENTENE. `{admin,NULL}` er en lovlig
    # rad, og et `None` blant strengene sprengte `sorted(roller)` i
    # /v1/sesjon med TypeError (Codex P2): hele skallet nektet å laste for
    # den brukeren. Autorisasjonen har alltid tålt slikt — `scopes_for_roller`
    # gir en ukjent verdi ingen scopes — så rollelista normaliseres samme vei:
    # bare strenger slipper gjennom, resten er ingen rolle og faller bort.
    roller = [r for r in (med[0] or ()) if isinstance(r, str)]
    scopes = scopes_for_roller(roller)
    epost = ident[0] if ident else None
    utloper = (_naa() + timedelta(hours=ABSOLUTT_TIMER)).isoformat()
    return tenant, bid, scopes, utloper, roller, epost
