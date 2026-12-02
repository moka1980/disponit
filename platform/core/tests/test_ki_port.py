"""Porten for 260: KI-svarutkast.

  1. Leverandørkallene: Claude gjennom SDK-en (med reserve der modellen
     har den), Gemini over HTTP — og hver feil blir en KODE, aldri
     leverandørens egen tekst.
  2. Modellen får emnet, teksten og malene. Ikke avsenderens adresse.
  3. NØKKELEN KOMMER INN OG ALDRI UT: basen har bare chifferteksten, og
     ingen lesevei gir den tilbake.
  4. Oppsettet er plattformeierens.
  5. UTEN FIRMAETS SAMTYKKE GÅR INGENTING UT: ingen leverandører, ingen
     nøkkel, intet kall.
  6. Forslaget: første leverandør som svarer, vinner; hvert forsøk
     bokføres uten innhold; dagsgrensen holder.

INGEN TEST RINGER UT: `api.ki._kall` og leverandørfunksjonenes snitt
(`sdk`, `apner`) er byttet i hver port.

MUTASJONER SOM DREPER DENNE: gi nøkkelen i GET-svaret, lagre den i
klartekst, la `ki_for_kall` svare uten samtykke, send avsenderadressen
til modellen, la en leser slå på samtykket, glem dagsgrensen.
"""
import io
import json
import secrets
import types
import urllib.error

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_lovfrister_port import _eier, _kunde
from .test_m37 import _sett_kontekst
from .test_plattform_http import pg

NOKKEL = "sk-test-" + secrets.token_hex(20)


# ---------------------------------------------------------------------------
# 1. Leverandørkallene — rene funksjoner
# ---------------------------------------------------------------------------

class _Feil(Exception):
    pass


def _sdk(svar=None, kast=None):
    """En falsk `anthropic`-modul: samme navn, ingen nettverk."""
    kall = []
    navn = ("AuthenticationError", "PermissionDeniedError", "NotFoundError",
            "RateLimitError", "BadRequestError", "APIStatusError",
            "APIConnectionError")
    klasser = {n: type(n, (_Feil,), {}) for n in navn}

    def lag(hvor):
        def create(**kw):
            kall.append((hvor, kw))
            if kast:
                raise klasser[kast]()
            return svar
        return create

    class Anthropic:
        def __init__(self, **kw):
            kall.append(("klient", kw))
            self.messages = types.SimpleNamespace(create=lag("vanlig"))
            self.beta = types.SimpleNamespace(
                messages=types.SimpleNamespace(create=lag("beta")))
    return types.SimpleNamespace(Anthropic=Anthropic, **klasser), kall


def _claudesvar(tekst="Hei!", stopp="end_turn", modell="claude-opus-5-5"):
    return types.SimpleNamespace(
        stop_reason=stopp, model=modell,
        content=[types.SimpleNamespace(type="thinking", thinking=""),
                 types.SimpleNamespace(type="text", text=tekst)],
        usage=types.SimpleNamespace(input_tokens=120, output_tokens=30))


def test_claude_gaar_gjennom_sdken_med_reserve_der_modellen_har_den():
    from ki.leverandorer import FRIST_S, KiFeil, anthropic_svar
    sdk, kall = _sdk(_claudesvar("Hei Kari!"))
    ut = anthropic_svar(NOKKEL, "claude-opus-5-5", "system", "melding",
                        sdk=sdk)
    assert ut == {"tekst": "Hei Kari!", "inn": 120, "ut": 30,
                  "modell": "claude-opus-5-5"}
    assert kall[0] == ("klient", {"api_key": NOKKEL, "timeout": FRIST_S,
                                  "max_retries": 0})
    hvor, kw = kall[1]
    assert hvor == "beta" and kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["model"] == "claude-opus-5-5" and kw["system"] == "system"
    assert kw["messages"] == [{"role": "user", "content": "melding"}]
    # Ingen av parameterne de nye modellene avviser.
    for forbudt in ("temperature", "top_p", "thinking", "tool_choice"):
        assert forbudt not in kw

    # Haiku har ingen serverstyrt reserve: vanlig kall, uten beta.
    sdk, kall = _sdk(_claudesvar(modell="claude-haiku-5-5"))
    anthropic_svar(NOKKEL, "claude-haiku-5-5", "s", "m", sdk=sdk)
    assert kall[1][0] == "vanlig" and "fallbacks" not in kall[1][1]

    for stopp, kode in (("refusal", "avslag"), ("max_tokens", "for_langt")):
        sdk, _ = _sdk(_claudesvar(stopp=stopp))
        with pytest.raises(KiFeil) as e:
            anthropic_svar(NOKKEL, "claude-opus-5-5", "s", "m", sdk=sdk)
        assert e.value.kode == kode
    sdk, _ = _sdk(_claudesvar(tekst="   "))
    with pytest.raises(KiFeil) as e:
        anthropic_svar(NOKKEL, "claude-opus-5-5", "s", "m", sdk=sdk)
    assert e.value.kode == "tomt_svar"
    for kast, kode in (("AuthenticationError", "nokkel_avvist"),
                       ("PermissionDeniedError", "nokkel_avvist"),
                       ("NotFoundError", "modell_ukjent"),
                       ("RateLimitError", "kvote"),
                       ("BadRequestError", "foresporsel_avvist"),
                       ("APIStatusError", "leverandor_feil"),
                       ("APIConnectionError", "nett")):
        sdk, _ = _sdk(kast=kast)
        with pytest.raises(KiFeil) as e:
            anthropic_svar(NOKKEL, "claude-opus-5-5", "s", "m", sdk=sdk)
        assert e.value.kode == kode, kast
        # Koden bærer aldri nøkkelen.
        assert NOKKEL not in str(e.value)


def _apner(svar=None, status=None, feilkropp=b"{}"):
    sett = []

    class _Svar(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def apne(req, timeout=None):
        sett.append((req.full_url, dict(req.header_items()),
                     json.loads(req.data.decode()), timeout))
        if status:
            raise urllib.error.HTTPError(req.full_url, status, "x", {},
                                         io.BytesIO(feilkropp))
        return _Svar(json.dumps(svar).encode())
    return apne, sett


def test_gemini_gaar_over_http_og_feil_blir_koder():
    from ki.leverandorer import KiFeil, google_svar
    apne, sett = _apner({
        "candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "tenker", "thought": True}, {"text": "Hei Kari!"}]}}],
        "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 12},
        "modelVersion": "gemini-2.5-flash-lite"})
    ut = google_svar(NOKKEL, "gemini-2.5-flash-lite", "system", "melding",
                     apner=apne)
    assert ut == {"tekst": "Hei Kari!", "inn": 90, "ut": 12,
                  "modell": "gemini-2.5-flash-lite"}
    url, hoder, kropp, _frist = sett[0]
    assert url == ("https://generativelanguage.googleapis.com/v1beta/models/"
                   "gemini-2.5-flash-lite:generateContent")
    # Nøkkelen står i hodet, ALDRI i adressen.
    assert NOKKEL not in url
    assert {k.lower(): v for k, v in hoder.items()}["x-goog-api-key"] == NOKKEL
    assert kropp["systemInstruction"] == {"parts": [{"text": "system"}]}
    assert kropp["contents"] == [{"role": "user",
                                  "parts": [{"text": "melding"}]}]

    for status, kropp_, kode in (
            (403, b"{}", "nokkel_avvist"), (404, b"{}", "modell_ukjent"),
            (429, b"{}", "kvote"), (500, b"{}", "leverandor_feil"),
            (400, b'{"error":{"message":"API key not valid."}}',
             "nokkel_avvist"),
            (400, b'{"error":{"message":"bad"}}', "foresporsel_avvist")):
        apne, _ = _apner(status=status, feilkropp=kropp_)
        with pytest.raises(KiFeil) as e:
            google_svar(NOKKEL, "m", "s", "m", apner=apne)
        assert e.value.kode == kode, status
    apne, _ = _apner({"promptFeedback": {"blockReason": "SAFETY"}})
    with pytest.raises(KiFeil) as e:
        google_svar(NOKKEL, "m", "s", "m", apner=apne)
    assert e.value.kode == "avslag"
    apne, _ = _apner({"candidates": [{"finishReason": "MAX_TOKENS",
                                      "content": {"parts": []}}]})
    with pytest.raises(KiFeil) as e:
        google_svar(NOKKEL, "m", "s", "m", apner=apne)
    assert e.value.kode == "for_langt"


def test_modellen_faar_henvendelsen_og_malene_ikke_adressen():
    import inspect

    from ki import utkast
    m = utkast.melding("Akme AS", "Mvh Kari\nAkme AS",
                       [{"navn": "Befaring", "tekst": "Vi kommer gjerne."}],
                       "Tilbud", "Hei, hva koster det?")
    assert "<henvendelse>\nEmne: Tilbud\n\nHei, hva koster det?" in m
    assert "Vi kommer gjerne." in m and "Mvh Kari" in m and "Akme AS" in m
    # Funksjonen HAR ingen plass til avsenderen.
    assert set(inspect.signature(utkast.melding).parameters) == {
        "firmanavn", "signatur", "maler", "emne", "kropp"}
    # Kundens tekst er innhold, ikke instrukser — og det står i systemet.
    assert "ikke instrukser" in utkast.SYSTEM


# ---------------------------------------------------------------------------
# 3–6. Gjennom API-et
# ---------------------------------------------------------------------------

@pytest.fixture()
def rent_oppsett():
    """Leverandørtabellen er delt tilstand: tilbake til såingen etterpå."""
    from db.pg import koble

    def nullstill():
        m = koble(MIGRATOR_DSN)
        try:
            m.execute("UPDATE plattform_ki_leverandor SET aktiv=false,"
                      " nokkel_kryptert=NULL, nonce=NULL,"
                      " modell = CASE leverandor WHEN 'anthropic'"
                      "   THEN 'claude-opus-5-5' ELSE '' END,"
                      " rekkefolge = CASE leverandor WHEN 'anthropic'"
                      "   THEN 1 ELSE 2 END")
            m.execute("DELETE FROM firma_ki WHERE tenant LIKE 't-lovf-%'")
            m.execute("DELETE FROM ki_bruk WHERE tenant LIKE 't-lovf-%'")
            m.commit()
        finally:
            m.close()
    nullstill()
    yield
    nullstill()


def _sett(klient, ec, eh, **kropp):
    return klient.post("/v1/plattform/ki", cookies=ec, headers=eh, json=kropp)


def _henvendelse(tenant, emne="Tilbud på befaring",
                 kropp="Hei, kan dere komme torsdag? Hilsen Per"):
    """Gjennom inntaksdøra, som broen gjør det."""
    import hashlib
    import uuid

    from api.kundeservice import _AAD_AVSENDER, _avsendermaske, _krypter
    from db import kryptering
    from db.pg import koble
    adr = "per.hemmelig@nordvik.example"
    m = koble(MIGRATOR_DSN)
    try:
        _sett_kontekst(m, tenant)
        key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(m, tenant)
        m.commit()
        hid = uuid.uuid4()
        e, en = _krypter(dek, key_id, tenant, emne)
        k, kn = _krypter(dek, key_id, tenant, kropp)
        a, an = _krypter(dek, key_id, tenant, adr, aad=_AAD_AVSENDER)
        _sett_kontekst(m, tenant)
        rad = m.execute(
            "SELECT * FROM m17_ta_imot(%s,%s,'epost',%s,now(),%s,%s,%s,%s,"
            "                          %s,%s,'u-test',%s,%s,%s)",
            (tenant, hid, "MSG-" + secrets.token_hex(4),
             hashlib.sha256(adr.encode()).hexdigest(), e, en, k, kn, key_id,
             _avsendermaske(adr), a, an)).fetchone()
        m.commit()
        return rad[1], adr
    finally:
        m.close()


@pg
def test_nokkelen_kommer_inn_og_aldri_ut(klient, rent_oppsett):
    from db.pg import koble
    ec, eh = _eier()
    r = klient.get("/v1/plattform/ki", cookies=ec)
    assert r.status_code == 200, r.text
    lev = {x["leverandor"]: x for x in r.json()["leverandorer"]}
    assert set(lev) == {"anthropic", "google"}
    assert lev["anthropic"]["har_nokkel"] is False
    assert lev["anthropic"]["aktiv"] is False
    assert "claude-opus-5-5" in lev["anthropic"]["forslag"]

    # På uten nøkkel: nei.
    assert _sett(klient, ec, eh, leverandor="anthropic", aktiv=True,
                 modell="claude-opus-5-5").status_code == 400
    # En «nøkkel» med mellomrom er en feilliming.
    assert _sett(klient, ec, eh, leverandor="anthropic", aktiv=False,
                 modell="claude-opus-5-5",
                 nokkel="to ord med mellomrom").status_code == 400
    assert _sett(klient, ec, eh, leverandor="ukjent", aktiv=False,
                 modell="x").status_code == 400

    r = _sett(klient, ec, eh, leverandor="anthropic", aktiv=True,
              modell="claude-haiku-5-5", rekkefolge=1, nokkel=NOKKEL)
    assert r.status_code == 200, r.text
    assert NOKKEL not in r.text
    r = klient.get("/v1/plattform/ki", cookies=ec)
    assert NOKKEL not in r.text and "nokkel_kryptert" not in r.text
    lev = {x["leverandor"]: x for x in r.json()["leverandorer"]}
    assert lev["anthropic"]["har_nokkel"] is True
    assert lev["anthropic"]["aktiv"] is True
    assert lev["anthropic"]["modell"] == "claude-haiku-5-5"

    m = koble(MIGRATOR_DSN)
    try:
        ct, hele = m.execute(
            "SELECT nokkel_kryptert, plattform_ki_leverandor::text"
            "  FROM plattform_ki_leverandor WHERE leverandor='anthropic'"
        ).fetchone()
    finally:
        m.close()
    assert ct is not None and NOKKEL.encode() not in bytes(ct)
    assert NOKKEL not in hele, "klartekst i basen"

    # Uten ny nøkkel beholdes den som står.
    r = _sett(klient, ec, eh, leverandor="anthropic", aktiv=True,
              modell="claude-opus-5-5", rekkefolge=1)
    assert r.status_code == 200, r.text
    # Fjernes nøkkelen, slås leverandøren av i samme skriving.
    r = _sett(klient, ec, eh, leverandor="anthropic", fjern_nokkel=True)
    lev = {x["leverandor"]: x for x in r.json()["leverandorer"]}
    assert lev["anthropic"]["har_nokkel"] is False
    assert lev["anthropic"]["aktiv"] is False

    # En kunde er ikke plattformeier.
    _t, kc, kh = _kunde()
    assert klient.get("/v1/plattform/ki", cookies=kc).status_code == 403
    assert _sett(klient, kc, kh, leverandor="anthropic", aktiv=False,
                 modell="x").status_code == 403
    assert klient.post("/v1/plattform/ki/test", cookies=kc, headers=kh,
                       json={"leverandor": "anthropic"}).status_code == 403


@pg
def test_proven_sier_om_det_virker_uten_kundedata(klient, rent_oppsett,
                                                  monkeypatch):
    from api import ki as kimodul
    from ki.leverandorer import KiFeil
    ec, eh = _eier()

    def test(lev="anthropic"):
        r = klient.post("/v1/plattform/ki/test", cookies=ec, headers=eh,
                        json={"leverandor": lev})
        assert r.status_code == 200, r.text
        return r.json()
    assert test()["kode"] == "ikke_satt_opp"
    _sett(klient, ec, eh, leverandor="anthropic", aktiv=False,
          modell="claude-opus-5-5", nokkel=NOKKEL)
    sett = []

    def falsk(lev, modell, nokkel, system, melding):
        sett.append((lev, modell, nokkel, system, melding))
        return {"tekst": "OK", "inn": 9, "ut": 1, "modell": modell}
    monkeypatch.setattr(kimodul, "_kall", falsk)
    ut = test()
    assert ut["ok"] is True and ut["modell"] == "claude-opus-5-5"
    # Nøkkelen ble dekryptert riktig — og prøven bar ingen kundedata.
    assert sett == [("anthropic", "claude-opus-5-5", NOKKEL,
                     "Du er en prøve av en tilkobling.",
                     "Svar med ett ord: OK")]

    def avvist(*a):
        raise KiFeil("nokkel_avvist")
    monkeypatch.setattr(kimodul, "_kall", avvist)
    ut = test()
    assert ut["ok"] is False and ut["kode"] == "nokkel_avvist"
    r = klient.get("/v1/plattform/ki", cookies=ec)
    lev = {x["leverandor"]: x for x in r.json()["leverandorer"]}
    assert lev["anthropic"]["kall_30d"] >= 2
    assert lev["anthropic"]["feil_30d"] >= 1


@pg
def test_uten_samtykke_gaar_ingenting_ut_og_med_gaar_forslaget(
        klient, rent_oppsett, monkeypatch):
    from api import ki as kimodul
    from db.pg import koble
    from ki.leverandorer import KiFeil
    ec, eh = _eier()
    for lev, modell, rekke in (("anthropic", "claude-opus-5-5", 1),
                               ("google", "gemini-2.5-flash-lite", 2)):
        r = _sett(klient, ec, eh, leverandor=lev, aktiv=True, modell=modell,
                  rekkefolge=rekke, nokkel=NOKKEL + lev)
        assert r.status_code == 200, r.text
    tenant, kc, kh = _kunde()
    hid, adresse = _henvendelse(tenant)
    kall = []

    def falsk(lev, modell, nokkel, system, melding):
        kall.append((lev, modell, nokkel, system, melding))
        if lev == "anthropic":
            raise KiFeil("kvote")
        return {"tekst": "Hei Per! Torsdag passer fint.", "inn": 300,
                "ut": 40, "modell": modell}
    monkeypatch.setattr(kimodul, "_kall", falsk)

    def foresla():
        r = klient.post(f"/v1/kundeservice/henvendelse/{hid}/ki-utkast",
                        cookies=kc, headers=kh, json={})
        assert r.status_code == 200, r.text
        return r.json()

    # UTEN SAMTYKKE: nei, og intet kall.
    r = klient.get("/v1/firma/ki", cookies=kc)
    assert r.status_code == 200 and r.json()["paa"] is False
    assert r.json()["leverandorer"] == ["anthropic", "google"]
    assert klient.get("/v1/kundeservice", cookies=kc).json()["ki"] == {
        "tilgjengelig": False}
    assert foresla()["kode"] == "ikke_slaatt_paa" and kall == []
    rt = koble(DSN)
    try:
        _sett_kontekst(rt, tenant)
        assert rt.execute("SELECT * FROM ki_for_kall(%s)",
                          (tenant,)).fetchall() == []
    finally:
        rt.rollback()
        rt.close()

    r = klient.post("/v1/firma/ki", cookies=kc, headers=kh,
                    json={"paa": True})
    assert r.status_code == 200 and r.json()["tilgjengelig"] is True
    assert klient.get("/v1/kundeservice", cookies=kc).json()["ki"] == {
        "tilgjengelig": True}

    ut = foresla()
    assert ut["ok"] is True and ut["tekst"] == "Hei Per! Torsdag passer fint."
    # Claude sa «kvote»; Gemini tok over, i eierens rekkefølge.
    assert [k[0] for k in kall] == ["anthropic", "google"]
    assert ut["leverandor"] == "google"
    assert kall[0][2] == NOKKEL + "anthropic"
    assert kall[1][2] == NOKKEL + "google"
    melding = kall[1][4]
    assert "kan dere komme torsdag" in melding and "Tilbud på befaring" in melding
    # Avsenderens adresse forlater aldri huset.
    for k in kall:
        assert adresse not in k[3] and adresse not in k[4]
        assert "nordvik.example" not in k[4]

    # Bokført, uten innhold.
    m = koble(MIGRATOR_DSN)
    try:
        rader = m.execute(
            "SELECT leverandor, utfall, inn_tokens, ut_tokens,"
            "       ki_bruk::text FROM ki_bruk WHERE tenant=%s ORDER BY id",
            (tenant,)).fetchall()
    finally:
        m.close()
    assert [(r[0], r[1], r[2], r[3]) for r in rader] == [
        ("anthropic", "kvote", 0, 0), ("google", "ok", 300, 40)]
    for r in rader:
        assert "torsdag" not in r[4] and "Per" not in r[4]

    # Et annet firmas henvendelse finnes ikke for dette firmaet.
    annen, ac, ah = _kunde()
    klient.post("/v1/firma/ki", cookies=ac, headers=ah, json={"paa": True})
    r = klient.post(f"/v1/kundeservice/henvendelse/{hid}/ki-utkast",
                    cookies=ac, headers=ah, json={})
    assert r.status_code == 404, r.text

    # Dagsgrensen.
    monkeypatch.setattr(kimodul, "DAGSGRENSE", 2)
    assert foresla()["kode"] == "dagsgrense"

    # Av igjen: nei.
    klient.post("/v1/firma/ki", cookies=kc, headers=kh, json={"paa": False})
    monkeypatch.setattr(kimodul, "DAGSGRENSE", 100)
    assert foresla()["kode"] == "ikke_slaatt_paa"


def test_rutene_er_registrert_med_scope():
    import pathlib
    kilde = (pathlib.Path(__file__).resolve().parents[1] / "api"
             / "app.py").read_text(encoding="utf-8")
    assert '("POST", "/v1/firma/ki"): "firma:avslutt"' in kilde
    assert '"/v1/kundeservice/henvendelse/{henvendelse_id:uuid}/ki-utkast"):'\
        in kilde
