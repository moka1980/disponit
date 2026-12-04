"""Porten for kodevekslingen i innloggingen (4/12/2026).

INNLOGGINGEN FALT I PRODUKSJON samme dag som Authlib ble oppgradert:
biblioteket byttet HTTP-lag under seg, og vår pinnede transport passet
ikke lenger. Ingen test så det — `test_pr010_flyt` erstatter HELE
`veksle_og_valider`, så selve kallet mot token-endepunktet var umålt.

Her går kallet gjennom den EKTE klienten (`ssrf.lag_klient`s type) med en
falsk transport i enden: det som måles, er forespørselen vi sender og
hvordan svaret leses.

MUTASJONER SOM DREPER DENNE: send hemmeligheten i kroppen, dropp
`code_verifier`, godta et feilsvar med status 200, bruk et annet
HTTP-bibliotek enn transportens.
"""
import base64
import pathlib
import urllib.parse

import httpx
import pytest

from api import oidc, ssrf

PROVIDER = oidc.Provider(
    "google", "https://idp.example", "https://idp.example/.well-known/x",
    "klient-1", "hemmelig-2", ("RS256",))


def _med_svar(monkeypatch, svar):
    sett = []

    def handler(request: httpx.Request) -> httpx.Response:
        sett.append(request)
        return svar(request) if callable(svar) else svar
    monkeypatch.setattr(ssrf, "lag_klient", lambda allowlist=(): httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=False))
    return sett


def test_vekslingen_er_ett_skjemakall_med_klienten_i_hodet(monkeypatch):
    sett = _med_svar(monkeypatch, httpx.Response(
        200, json={"id_token": "a.b.c", "access_token": "x"}))
    token = oidc._veksle_kode(PROVIDER, "https://idp.example/token",
                              "https://disponit.example/v1/oidc/callback",
                              "kode-1", "v" * 43)
    assert token["id_token"] == "a.b.c"
    assert len(sett) == 1
    r = sett[0]
    assert (r.method, str(r.url)) == ("POST", "https://idp.example/token")
    assert r.headers["content-type"] == "application/x-www-form-urlencoded"
    skjema = dict(urllib.parse.parse_qsl(r.content.decode()))
    assert skjema == {
        "grant_type": "authorization_code", "code": "kode-1",
        "redirect_uri": "https://disponit.example/v1/oidc/callback",
        "code_verifier": "v" * 43}
    # Hemmeligheten står i Authorization-hodet (client_secret_basic), ALDRI
    # i kroppen — en kropp havner lettere i en logg.
    assert "hemmelig-2" not in r.content.decode()
    assert r.headers["authorization"] == "Basic " + base64.b64encode(
        b"klient-1:hemmelig-2").decode()


@pytest.mark.parametrize("svar", [
    httpx.Response(400, json={"error": "invalid_grant"}),
    httpx.Response(401, json={"error": "invalid_client"}),
    httpx.Response(302, headers={"location": "https://evil.example/"}),
    # 200 med feil i kroppen er fortsatt et nei.
    httpx.Response(200, json={"error": "invalid_grant"}),
    httpx.Response(200, text="<html>ikke json</html>"),
    httpx.Response(200, json=["ikke", "et", "objekt"]),
    httpx.Response(200, content=b"x" * (ssrf.MAKS_RESPONS + 1)),
])
def test_alt_annet_enn_et_rent_token_svar_er_en_feil(monkeypatch, svar):
    _med_svar(monkeypatch, svar)
    with pytest.raises(oidc.OidcFeil) as e:
        oidc._veksle_kode(PROVIDER, "https://idp.example/token",
                          "https://disponit.example/cb", "kode", "v" * 43)
    # Feilen sier HVA, aldri innholdet: verken kode eller hemmelighet.
    assert "hemmelig-2" not in str(e.value) and "kode" not in str(e.value)


def test_nettverksfeil_er_en_oidcfeil_ikke_en_krasj(monkeypatch):
    def brutt(request):
        raise httpx.ConnectError("nede")
    _med_svar(monkeypatch, brutt)
    with pytest.raises(oidc.OidcFeil):
        oidc._veksle_kode(PROVIDER, "https://idp.example/token",
                          "https://disponit.example/cb", "kode", "v" * 43)


def test_klienten_og_transporten_er_samme_bibliotek():
    """Det som felte innloggingen: en klient fra ett HTTP-bibliotek med en
    transport fra et annet. Den pinnede klienten er `httpx` tvers
    gjennom, og innloggingen henter ikke inn en klient fra noe annet."""
    k = ssrf.lag_klient(())
    try:
        assert isinstance(k, httpx.Client)
        assert isinstance(k._transport, ssrf.PinnetTransport)
        assert isinstance(k._transport, httpx.HTTPTransport)
    finally:
        k.close()
    kilde = pathlib.Path(oidc.__file__).read_text(encoding="utf-8")
    assert "authlib.integrations" not in kilde
    assert "OAuth2Client(" not in kilde
