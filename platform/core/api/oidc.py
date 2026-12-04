"""OIDC-flyt over den IP-pinnede transporten (PR-010 v3–v6).

Ansvarsdeling (v6 §3, endret 4/12/2026): joserfc eier JWS/ID-token-
valideringen. Disponit eier SSRF-transporten, discovery-valideringen,
browserbindingen, sesjonsopprettelsen — og selve kodevekslingen, som er
ETT skjemakall over den samme pinnede klienten (se `_veksle_kode` for
hvorfor Authlibs klient gikk ut). INGEN hjemmelaget JWT-parser her
(grep-port).

Discovery er ENESTE metadatakilde (v6 §2): endepunktene hentes fra
discovery-dokumentet, `issuer` må matche eksakt, og HVERT returnerte
endepunkt kjøres gjennom egresspolicyen før bruk. Validert metadata caches
med TTL 1 t; refresh feiler FAIL-CLOSED (gammel metadata brukes aldri på
ubestemt tid).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from joserfc import jwt
from joserfc.jwk import KeySet

from . import ssrf

DISCOVERY_TTL = 3600.0        # 1 time (v3 §2 / v6 §2)
JWKS_MIN_REFRESH = 60.0       # ukjent kid utløser refresh, men ratebegrenset


class OidcFeil(Exception):
    """Enhver avvisning i OIDC-flyten — generisk utad, detaljert i logg."""


@dataclass(frozen=True)
class Discovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


@dataclass(frozen=True)
class Provider:
    provider_id: str
    issuer: str
    discovery_url: str
    client_id: str
    client_secret: str            # hentet fra credential — aldri lagret i DB
    tillatte_algoritmer: tuple
    allowlist: tuple = ()         # staging (scheme,host,port,cidr)
    #: Issuer-MAL for en flerleietaker-IdP, med `{tenantid}` i seg (198).
    #: None = eksakt likhet mot `issuer`, som for. Se `_issuermonster`.
    issuer_mal: str | None = None

    def __post_init__(self):
        # EN TOM LISTE ER IKKE «INGENTING TILLATT» — DEN ER «ALT TILLATT».
        # Målt 13/9: `jwt.decode(rs256_token, nøkkel, algorithms=[])`
        # AKSEPTERER tokenet, mens `algorithms=["HS256"]` avviser det med
        # `UnsupportedAlgorithmError`. joserfc leser en tom liste som fravær
        # av begrensning, og pinningen forsvinner uten et eneste varsel.
        #
        # 197 strammer CHECK-en i basen, men vernet hører også HER: laget som
        # BRUKER lista skal si nei selv, uavhengig av hvilken rad den kom fra
        # og uavhengig av om den kom fra basen i det hele tatt.
        if not self.tillatte_algoritmer:
            raise OidcFeil(
                f"provider {self.provider_id!r} har tom algoritmeliste — "
                "det slår av algoritmepinningen")


# ---------------------------------------------------------------------------
# Flerleietaker-issuer (198): EN MAL, IKKE ET REGEX
# ---------------------------------------------------------------------------

PLASSHOLDER = "{tenantid}"

#: Microsofts tenant-id er en GUID. Mønsteret står HER, i koden — ikke i en
#: rad noen skriver for hånd. Det er hele grunnen til at kolonnen bærer en
#: MAL: en tastefeil i malen kan bare gjøre den snevrere, aldri videre.
#: Et fritt regex i basen ville latt `.*` gjøre enhver utsteder gyldig,
#: stille — samme feilklasse som den tomme algoritmelisten i 197.
GUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def _issuermonster(mal: str) -> re.Pattern:
    """Malen → et forankret mønster med ÉN gruppe: tenant-id-en.

    `re.escape` på begge sider av plassholderen; ingenting fra basen når
    regexmotoren som metategn.
    """
    if PLASSHOLDER not in mal:
        raise OidcFeil("issuer-mal uten plassholder")
    for_, etter = mal.split(PLASSHOLDER, 1)
    if PLASSHOLDER in etter:
        raise OidcFeil("issuer-mal med mer enn én plassholder")
    return re.compile(f"^{re.escape(for_)}({GUID}){re.escape(etter)}$")


def _tenant_fra_issuer(provider: Provider, iss: str) -> str:
    """Tenant-id-en i `iss`, eller OidcFeil. Kun for malbaserte providere."""
    m = _issuermonster(provider.issuer_mal or "").match(iss or "")
    if not m:
        raise OidcFeil("iss matcher ikke providerens issuer-mal")
    return m.group(1)


# ---------------------------------------------------------------------------
# Egress: hvert provider-endepunkt valideres FØR bruk (v5 §2)
# ---------------------------------------------------------------------------

def _valider_egress(url: str, allowlist: tuple) -> None:
    """Kaster OidcFeil hvis URL-en ikke er en trygg HTTPS-adresse innenfor
    egresspolicyen. Ingen userinfo, ingen fragment (v5 §2)."""
    delt = urlsplit(url)
    if delt.username or delt.password or delt.fragment:
        raise OidcFeil(f"endepunkt har userinfo/fragment: {url}")
    port = delt.port or (443 if delt.scheme == "https" else 80)
    try:
        ssrf.valider_og_pin(delt.scheme, delt.hostname or "", port, allowlist)
    except ssrf.SsrfAvvist as e:
        raise OidcFeil(f"endepunkt utenfor egresspolicy: {url} ({e})") from e


# ---------------------------------------------------------------------------
# Discovery: hent, valider, cache (fail-closed)
# ---------------------------------------------------------------------------

#: provider_id -> (Discovery, keyset, utloper_ts, jwks_sist_refresh)
_CACHE: dict[str, tuple] = {}


def _hent_json(url: str, allowlist: tuple) -> dict:
    klient = ssrf.lag_klient(allowlist)
    try:
        r = klient.get(url)
        if r.status_code != 200:
            raise OidcFeil(f"{url} ga status {r.status_code}")
        raw = ssrf.les_begrenset(r)          # 256 KiB-tak
        return json.loads(raw)
    except ssrf.SsrfAvvist as e:
        raise OidcFeil(str(e)) from e
    finally:
        klient.close()


def hent_discovery(provider: Provider, naa: float | None = None) -> Discovery:
    """Validert discovery, cachet med TTL. Refresh etter utløp; feiler
    refresh → provideren er utilgjengelig (gammel metadata brukes ikke)."""
    naa = naa if naa is not None else time.monotonic()
    cachet = _CACHE.get(provider.provider_id)
    if cachet is not None and cachet[2] > naa:
        return cachet[0]

    doc = _hent_json(provider.discovery_url, provider.allowlist)
    # MALT 13/9: Microsofts `common`- og `organizations`-discovery svarer med
    # den LITTERALE plassholderen «https://login.microsoftonline.com/
    # {tenantid}/v2.0» — ikke med en tenant. Eksakt likhet er derfor umulig
    # for en flerleietaker-IdP, og kravet blir i stedet at dokumentet sier
    # NOYAKTIG den malen raden er registrert med. Uendret for alle andre:
    # uten mal gjelder eksakt likhet som for.
    ventet = provider.issuer_mal or provider.issuer
    if doc.get("issuer") != ventet:
        raise OidcFeil(
            f"discovery-issuer {doc.get('issuer')!r} != forventet "
            f"{ventet!r}")
    d = Discovery(
        issuer=doc["issuer"],
        authorization_endpoint=doc["authorization_endpoint"],
        token_endpoint=doc["token_endpoint"],
        jwks_uri=doc["jwks_uri"])
    for ep in (d.authorization_endpoint, d.token_endpoint, d.jwks_uri):
        _valider_egress(ep, provider.allowlist)

    keyset = _hent_jwks(d.jwks_uri, provider.allowlist)
    _CACHE[provider.provider_id] = (d, keyset, naa + DISCOVERY_TTL, naa)
    return d


def _hent_jwks(jwks_uri: str, allowlist: tuple) -> KeySet:
    doc = _hent_json(jwks_uri, allowlist)
    return KeySet.import_key_set(doc)


def _keyset_for(provider: Provider, ukjent_kid: bool = False,
                naa: float | None = None) -> KeySet:
    """JWKS fra cachen; ved ukjent `kid` refetches ÉN gang, ratebegrenset
    (v3 §2 / v6 §1). Fortsatt ukjent → kalleren avviser fail-closed."""
    naa = naa if naa is not None else time.monotonic()
    cachet = _CACHE.get(provider.provider_id)
    if cachet is None:
        hent_discovery(provider, naa)
        cachet = _CACHE[provider.provider_id]
    d, keyset, utlop, jwks_sist = cachet
    if ukjent_kid and naa - jwks_sist >= JWKS_MIN_REFRESH:
        keyset = _hent_jwks(d.jwks_uri, provider.allowlist)
        _CACHE[provider.provider_id] = (d, keyset, utlop, naa)
    return keyset


# ---------------------------------------------------------------------------
# /start: state, nonce, PKCE (S256) — Disponit eier verdiene (V6)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Startverdier:
    autorisasjonsurl: str
    state: str
    nonce: str
    code_verifier: str


def _b64url(raa: bytes) -> str:
    return base64.urlsafe_b64encode(raa).decode("ascii").rstrip("=")


def bygg_start(provider: Provider, redirect_uri: str,
               scope: str = "openid profile email") -> Startverdier:
    d = hent_discovery(provider)
    state = _b64url(secrets.token_bytes(32))
    nonce = _b64url(secrets.token_bytes(32))
    code_verifier = _b64url(secrets.token_bytes(64))
    challenge = _b64url(hashlib.sha256(code_verifier.encode("ascii")).digest())
    q = urlencode({
        "response_type": "code",
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    return Startverdier(f"{d.authorization_endpoint}?{q}", state, nonce,
                        code_verifier)


# ---------------------------------------------------------------------------
# /callback: kodeveksling (egen, pinnet klient) + ID-token-validering (joserfc)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Identitet:
    issuer: str
    sub: str
    profil: dict          # LUKKET DTO (v5 §5)


def _veksle_kode(provider: Provider, token_endpoint: str, redirect_uri: str,
                 code: str, code_verifier: str) -> dict:
    """Autorisasjonskoden -> token-svaret. ÉN POST, med VÅR pinnede klient.

    HVORFOR IKKE AUTHLIBS KLIENT (innloggingen falt 4/12/2026): Authlib
    1.9 byttet HTTP-bibliotek under seg (`httpx2` når det finnes i
    miljøet), mens `ssrf.PinnetTransport` er en `httpx`-transport. De to
    kan ikke blandes, og hver innlogging endte i en AssertionError inne i
    transporten. Testene så det ikke: de erstatter hele vekslingen.

    Vekslingen er ett skjemakall (RFC 6749 §4.1.3 + PKCE, RFC 7636) med
    klienten autentisert i Authorization-hodet (`client_secret_basic`,
    det Authlib sendte). Å eie de ti linjene selv binder egresspolicyen
    (pinnet IP, ingen redirects, størrelsesgrense) til ETT bibliotek —
    det samme som henter discovery og JWKS.
    """
    klient = ssrf.lag_klient(provider.allowlist)
    try:
        r = klient.post(
            token_endpoint,
            auth=(provider.client_id, provider.client_secret),
            headers={"accept": "application/json"},
            data={"grant_type": "authorization_code", "code": code,
                  "redirect_uri": redirect_uri,
                  "code_verifier": code_verifier})
        kropp = ssrf.les_begrenset(r)
        if r.status_code != 200:
            # Statusen sier nok; kroppen kan bære detaljer vi ikke logger.
            raise OidcFeil(f"tokenveksling feilet: status {r.status_code}")
        token = json.loads(kropp.decode("utf-8"))
    except OidcFeil:
        raise
    except Exception as e:
        raise OidcFeil(f"tokenveksling feilet: {type(e).__name__}") from e
    finally:
        klient.close()
    if not isinstance(token, dict) or token.get("error"):
        raise OidcFeil("tokenveksling feilet: feilsvar")
    return token


def veksle_og_valider(provider: Provider, redirect_uri: str, code: str,
                      code_verifier: str, nonce: str,
                      naa: float | None = None) -> Identitet:
    """Veksler koden og validerer ID-tokenet. Kaster OidcFeil ved ethvert
    avvik (generisk utad). Bruker den pinnede transporten (V4)."""
    d = hent_discovery(provider, naa)
    token = _veksle_kode(provider, d.token_endpoint, redirect_uri, code,
                         code_verifier)

    id_token = token.get("id_token")
    if not id_token:
        raise OidcFeil("token-svaret manglet id_token")
    return _valider_id_token(provider, d, id_token, nonce, naa)


def _valider_id_token(provider: Provider, d: Discovery, id_token: str,
                      nonce: str, naa: float | None) -> Identitet:
    # `alg: none` og enhver algoritme utenfor allowlisten avvises av
    # `algorithms=` (v6 §3) — joserfc eier JWS-valideringen, ingen egen
    # base64-dekoding. Løftet gjelder BARE for en ikke-tom liste; en tom
    # liste avvises allerede i `Provider.__post_init__` (se der).
    algs = list(provider.tillatte_algoritmer)
    keyset = _keyset_for(provider, naa=naa)
    try:
        tok = jwt.decode(id_token, keyset, algorithms=algs)
    except Exception:
        # Ukjent kid? Refetch JWKS ÉN gang (ratebegrenset) og prøv igjen.
        keyset = _keyset_for(provider, ukjent_kid=True, naa=naa)
        try:
            tok = jwt.decode(id_token, keyset, algorithms=algs)
        except Exception as e:
            raise OidcFeil(f"id_token-signatur ugyldig: {type(e).__name__}") \
                from e

    claims = tok.claims
    naa_epoch = int(naa) if naa is not None else int(time.time())

    # FLERLEIETAKER (198): `iss` kan ikke pinnes til én verdi, så den
    # valideres mot malen her — og BINDES til `tid`. Uten den bindingen
    # ville malen godtatt et token fra HVILKEN SOM HELST Microsoft-tenant
    # som utga seg for en annen; med den må utstederen i `iss` være den
    # tenanten tokenet selv sier det kom fra. Microsoft dokumenterer kravet.
    if provider.issuer_mal:
        iss = claims.get("iss")
        tid_i_iss = _tenant_fra_issuer(provider, iss if isinstance(iss, str)
                                       else "")
        tid = claims.get("tid")
        if not isinstance(tid, str) or not tid:
            raise OidcFeil("flerleietaker-id_token uten tid-claim")
        if tid.lower() != tid_i_iss.lower():
            raise OidcFeil("tid matcher ikke tenanten i iss")
        løst_issuer = iss
    else:
        løst_issuer = provider.issuer

    krav = jwt.JWTClaimsRegistry(
        iss={"essential": True, "value": løst_issuer},
        aud={"essential": True, "value": provider.client_id},
        exp={"essential": True}, iat={"essential": True},
        now=naa_epoch)
    try:
        krav.validate(claims)
    except Exception as e:
        raise OidcFeil(f"id_token-claims ugyldige: {type(e).__name__}") from e

    # P1 (Codex): `aud` som inneholder klienten er IKKE nok når det er FLERE
    # audiences — OIDC krever da at `azp` finnes og identifiserer DENNE
    # klienten. Uten dette autentiserer et token utstedt til en annen part
    # (aud=[oss, annen], azp=annen) mot oss. Og finnes `azp` overhodet, må
    # den matche uansett antall audiences.
    aud = claims.get("aud")
    azp = claims.get("azp")
    if isinstance(aud, (list, tuple)) and len(aud) > 1:
        if azp != provider.client_id:
            raise OidcFeil("multi-audience id_token uten korrekt azp")
    elif azp is not None and azp != provider.client_id:
        raise OidcFeil("azp identifiserer en annen klient")

    if claims.get("nonce") != nonce:
        raise OidcFeil("nonce-mismatch")
    sub = claims.get("sub")
    if not sub:
        raise OidcFeil("id_token manglet sub")

    # Lukket profil-DTO (v5 §5): kun tre felt, resten forkastes.
    profil = {
        "visningsnavn": str(claims.get("name", ""))[:128],
        "epost": (str(claims["email"])[:254] if claims.get("email") else None),
        "epost_verifisert": (bool(claims["email_verified"])
                             if "email_verified" in claims else None),
    }
    # `brukeridentitet` er `(issuer, sub)`. Ble MALEN stående her, ville
    # alle Microsoft-brukere i verden delt én issuer-verdi hos oss, og
    # tenanten deres vært borte fra identiteten. Den LØSTE issueren lagres.
    return Identitet(issuer=løst_issuer, sub=str(sub), profil=profil)


def toem_cache() -> None:
    """For tester: nullstill discovery-/JWKS-cachen."""
    _CACHE.clear()
