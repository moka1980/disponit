"""Sikkerhetsporten: INGEN rute svarer en uinnlogget.

Eier 3/12/2026: «sjekke sikkerhetstest på offentlig sider og bak
innlogging for hele disponit … tette alle hull».

`RUTESCOPE` (app.py) DEKLARERER hvilket scope hver rute krever, og
`test_pr008` binder registeret mot rutelista. Men det finnes ingen felles
dør: hver handler autentiserer selv. En handler som glemmer det, står
åpen — med en pen linje i registeret. Denne porten GÅR DØRA: hver rute
med et scope kalles uten økt, med en ugyldig sesjonskake og med et
ugyldig token, og skal svare 401.

MUTASJON SOM DREPER DENNE: fjern autentiseringen i én handler.
"""
import re

import pytest

from .test_api import app, klient, miljo  # noqa: F401
from .test_plattform_http import pg

UUID = "00000000-0000-4000-8000-000000000000"
#: Hemmeligheten i kroppen ER credentialet (api/modulonboarding.py); ruten
#: har ingen økt å kreve. Den prøves for seg under.
HEMMELIGHET_I_KROPPEN = {("POST", "/v1/modul/onboarding/innlos")}
#: Kroppene som slipper forbi formsjekken i de handlerne som MÅ lese
#: kroppen før de vet hvilket scope som kreves (unntakshandling,
#: domeneattestasjon). Uten en velformet kropp svarer de 400 og sier
#: ingenting om døra bak.
KROPPER = ({}, {"operatorhandling": "godkjenn", "saksversjon": 1},
           {"utfall": "avvis", "vinnende_tenant": "x", "saksrevisjon": 0})


def _varianter(sti: str):
    """Samme rute med ulike gjetninger på utypede parametre: noen
    handlere krever en UUID, andre et tall, og sjekker formen først."""
    for utypet in (UUID, "1"):
        def bytt(m, utypet=utypet):
            return {"uuid": UUID, "int": "1", "path": "x/y",
                    "str": utypet, None: utypet}[m.group(2)]
        fylt = re.sub(r"\{(\w+)(?::(\w+))?\}", bytt, sti)
        for sporring in ("", f"?prosess_id={UUID}"):
            yield fylt + sporring


def _ruter():
    from api.app import RUTESCOPE
    return sorted((m, s) for (m, s), scope in RUTESCOPE.items()
                  if scope is not None
                  and (m, s) not in HEMMELIGHET_I_KROPPEN)


FORSOK = {
    "uten noe": {},
    "ugyldig kake": {"cookies": {"disponit_sesjon": "x" * 43,
                                 "__Host-disponit_sesjon": "x" * 43}},
    "ugyldig token": {"headers": {"authorization": "Bearer " + "x" * 43}},
}


@pg
def test_ingen_rute_med_scope_svarer_uten_okt(klient):
    """For hver rute og hvert forsøk: INGEN variant får svare noe annet
    enn 401 eller 400 (formfeil før døra), og MINST ÉN velformet variant
    skal ha nådd døra og fått 401. En rute der alt endte i 400, er en
    rute porten ikke har målt — og det er en feil i porten, ikke et pass.
    """
    ruter = _ruter()
    assert len(ruter) > 600, "registeret er tomt — porten måler ingenting"
    aapne, umaalt = [], []
    for metode, sti in ruter:
        for navn, ekstra in FORSOK.items():
            kropper = KROPPER if metode in ("POST", "PUT") else (None,)
            naadde_dora = False
            for url in _varianter(sti):
                for kropp in kropper:
                    kw = {k: dict(v) for k, v in ekstra.items()}
                    kw.setdefault("headers", {})["idempotency-key"] = \
                        "sveip-" + UUID
                    if kropp is not None:
                        kw["json"] = kropp
                    r = klient.request(metode, url, **kw)
                    if r.status_code == 401:
                        naadde_dora = True
                    elif r.status_code != 400:
                        aapne.append((metode, url, navn, r.status_code,
                                      r.text[:80]))
                if naadde_dora:
                    break
            if not naadde_dora:
                umaalt.append((metode, sti, navn))
    assert aapne == [], "svarte uten økt:\n" + "\n".join(map(str, aapne))
    assert umaalt == [], "nådde aldri døra:\n" + "\n".join(map(str, umaalt))


@pg
def test_onboarding_innlosning_avviser_feil_hemmelighet(klient):
    for kropp in ({}, {"hemmelighet": "x"},
                  {"hemmelighet": f"onb_{UUID}." + "x" * 43},
                  {"hemmelighet": f"onb_{UUID}." + "x" * 43,
                   "modul_id": "m-1"}):
        r = klient.post("/v1/modul/onboarding/innlos", json=kropp)
        assert r.status_code in (400, 401, 403, 429), (kropp, r.status_code)
        assert "token" not in r.text.lower()


# ---------------------------------------------------------------------------
# Bak innlogging: en KUNDE er ikke plattformeier.
# ---------------------------------------------------------------------------

#: Det en kunde har lov til å lese under /v1/plattform, og hvorfor.
KUNDE_KAN_LESE = {
    # «Er JEG eier?» — svarer bare om kalleren selv.
    "/v1/plattform/meg",
}


@pg
def test_en_kundeadmin_leser_ingenting_under_plattform(klient):
    """Admin i sitt eget firma, med full kundeøkt: hver GET under
    /v1/plattform skal svare 403 — ikke 200 med alle firmaers data."""
    from api.app import RUTESCOPE

    from .test_lovfrister_port import _kunde
    _tenant, c, _h = _kunde()
    ruter = sorted(s for (m, s) in RUTESCOPE if m == "GET"
                   and s.startswith("/v1/plattform/"))
    assert len(ruter) >= 10
    lekker = []
    for sti in ruter:
        if sti in KUNDE_KAN_LESE:
            continue
        r = klient.get(next(_varianter(sti)), cookies=c)
        if r.status_code != 403:
            lekker.append((sti, r.status_code, r.text[:200]))
    assert lekker == [], "\n".join(map(str, lekker))


@pg
def test_en_kundeadmin_skriver_ingenting_under_plattform(klient):
    """Hver POST under /v1/plattform fra en kundeadmin (ekte økt, CSRF og
    idempotensnøkkel på plass) skal svare 403 — FØR kroppen leses. En dør
    som først sier «feltet mangler», har ikke sagt om den er stengt."""
    from api.app import RUTESCOPE

    from .test_lovfrister_port import _idem, _kunde
    _tenant, c, h = _kunde()
    ruter = sorted(s for (m, s) in RUTESCOPE if m == "POST"
                   and s.startswith("/v1/plattform/"))
    assert len(ruter) >= 20
    feil = []
    for sti in ruter:
        r = klient.post(next(_varianter(sti)), cookies=c, headers=_idem(h),
                        json={})
        if r.status_code != 403:
            feil.append((sti, r.status_code, r.text[:120]))
    assert feil == [], "\n".join(map(str, feil))
