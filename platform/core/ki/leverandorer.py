"""Kallene ut av huset: én funksjon per leverandør, samme svarform.

    svar(nokkel, modell, system, melding) -> {"tekst", "inn", "ut", "modell"}

Alt som kan gå galt, blir en `KiFeil` med en KODE flaten kan si noe
fornuftig om. Koden er aldri leverandørens egen feiltekst: den kan bære
deler av forespørselen, og den skal ikke i logger eller svar.

NØKKELEN lever i minnet så lenge kallet varer. Den logges aldri, og ingen
funksjon her returnerer den.

Claude går gjennom Anthropics egen SDK. Den importeres FØRST NÅR ET KALL
SKAL GJØRES: API-prosessen skal starte og alt annet virke også på en vert
der pakken ikke er installert — da svarer kallet `sdk_mangler`.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

#: Hvor lenge et kall får vare. Den ansatte sitter og venter på forslaget.
FRIST_S = 45.0
#: Taket på svaret. Et e-postsvar er kort; resten er rom for modellens
#: egen tenkning, som teller mot det samme taket.
MAKS_TOKENS = 16000

#: Modellene flaten foreslår. Eieren kan også skrive en annen modell-id.
FORSLAG = {
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
    "google": ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
}

#: Claude-modellene som har serverstyrt reserve ved avslag.
_MED_RESERVE = {"claude-opus-5-5", "claude-sonnet-5-5"}


class KiFeil(Exception):
    """`kode` er en av: sdk_mangler, nokkel_avvist, modell_ukjent, kvote,
    avslag, for_langt, tomt_svar, nett, foresporsel_avvist,
    leverandor_feil."""

    def __init__(self, kode: str):
        self.kode = kode
        super().__init__(kode)


def anthropic_svar(nokkel: str, modell: str, system: str, melding: str, *,
                   sdk=None) -> dict:
    """Ett svar fra Claude. `sdk` er testsnittet (modulen `anthropic`)."""
    if sdk is None:
        try:
            import anthropic as sdk
        except ImportError as e:
            raise KiFeil("sdk_mangler") from e
    klient = sdk.Anthropic(api_key=nokkel, timeout=FRIST_S, max_retries=0)
    felles = dict(
        model=modell, max_tokens=MAKS_TOKENS, system=system,
        # Et kort e-postsvar trenger ikke dyp resonnering: lav innsats gir
        # raskere og billigere utkast.
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": melding}])
    try:
        if modell in _MED_RESERVE:
            # Avslår modellen av sikkerhetshensyn, kjører Anthropic samme
            # forespørsel på reservemodellen i samme kall.
            r = klient.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default", **felles)
        else:
            r = klient.messages.create(**felles)
    except (sdk.AuthenticationError, sdk.PermissionDeniedError) as e:
        raise KiFeil("nokkel_avvist") from e
    except sdk.NotFoundError as e:
        raise KiFeil("modell_ukjent") from e
    except sdk.RateLimitError as e:
        raise KiFeil("kvote") from e
    except sdk.BadRequestError as e:
        raise KiFeil("foresporsel_avvist") from e
    except sdk.APIStatusError as e:
        raise KiFeil("leverandor_feil") from e
    except sdk.APIConnectionError as e:
        raise KiFeil("nett") from e
    if r.stop_reason == "refusal":
        raise KiFeil("avslag")
    if r.stop_reason == "max_tokens":
        raise KiFeil("for_langt")
    tekst = "".join(b.text for b in r.content if b.type == "text").strip()
    if not tekst:
        raise KiFeil("tomt_svar")
    return {"tekst": tekst, "inn": int(r.usage.input_tokens or 0),
            "ut": int(r.usage.output_tokens or 0),
            # Modellen som FAKTISK svarte — reserven, hvis den tok over.
            "modell": str(r.model or modell)}


_GOOGLE = "https://generativelanguage.googleapis.com/v1beta/models/"


def google_svar(nokkel: str, modell: str, system: str, melding: str, *,
                apner=None) -> dict:
    """Ett svar fra Gemini (`models.generateContent`). `apner` er
    testsnittet (samme form som `urllib.request.urlopen`)."""
    apner = apner or urllib.request.urlopen
    kropp = json.dumps({
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": melding}]}],
        "generationConfig": {"maxOutputTokens": MAKS_TOKENS},
    }).encode("utf-8")
    # Modell-id-en er validert mot `^[A-Za-z0-9._:-]+$` før den når hit
    # (basen og API-et), så den kan ikke bære en sti.
    req = urllib.request.Request(
        f"{_GOOGLE}{modell}:generateContent", data=kropp, method="POST",
        headers={"content-type": "application/json",
                 "x-goog-api-key": nokkel})
    try:
        with apner(req, timeout=FRIST_S) as svar:
            d = json.loads(svar.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise KiFeil("nokkel_avvist") from None
        if e.code == 404:
            raise KiFeil("modell_ukjent") from None
        if e.code == 429:
            raise KiFeil("kvote") from None
        if e.code == 400:
            # Google svarer 400 både på en ugyldig nøkkel og på en
            # ugyldig forespørsel; statusfeltet skiller dem.
            try:
                tekst = json.loads(e.read().decode("utf-8"))
                melding_ = str((tekst.get("error") or {}).get("message") or "")
            except (ValueError, OSError, AttributeError):
                melding_ = ""
            if "API key" in melding_:
                raise KiFeil("nokkel_avvist") from None
            raise KiFeil("foresporsel_avvist") from None
        raise KiFeil("leverandor_feil") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise KiFeil("nett") from None
    except ValueError:
        raise KiFeil("leverandor_feil") from None
    if not isinstance(d, dict):
        raise KiFeil("leverandor_feil")
    if (d.get("promptFeedback") or {}).get("blockReason"):
        raise KiFeil("avslag")
    kandidater = d.get("candidates") or []
    if not kandidater:
        raise KiFeil("tomt_svar")
    k = kandidater[0] or {}
    grunn = str(k.get("finishReason") or "")
    if grunn == "MAX_TOKENS":
        raise KiFeil("for_langt")
    if grunn in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"):
        raise KiFeil("avslag")
    deler = ((k.get("content") or {}).get("parts")) or []
    tekst = "".join(str(p.get("text") or "") for p in deler
                    if isinstance(p, dict) and not p.get("thought")).strip()
    if not tekst:
        raise KiFeil("tomt_svar")
    bruk = d.get("usageMetadata") or {}
    return {"tekst": tekst, "inn": int(bruk.get("promptTokenCount") or 0),
            "ut": int(bruk.get("candidatesTokenCount") or 0),
            "modell": str(d.get("modelVersion") or modell)}


#: Leverandørene koden KAN kalle. En rad i basen uten oppføring her
#: hoppes over.
SVAR = {"anthropic": anthropic_svar, "google": google_svar}
