"""De åpne kundetjenestene tåler det en nettleser kan finne på å sende.

Eier 24/12: de tjenestene kundene har, skal være salgsklare. Denne porten
går gjennom HVER rute som hører til dem (lest fra `RUTESCOPE`, ikke fra en
håndskrevet liste) og måler tre ting:

  * UTEN INNLOGGING svarer ruten 401 — aldri innhold, aldri 500.
  * EN ANSATT uten rutens fullmakt får 403 på hver skrivende rute.
  * ADMINISTRATOREN får aldri 500, uansett hvor feil kroppen er: tom,
    feil type i hvert felt, ukjente felt, en liste, en streng.

En 500 er en feil vi ikke har tenkt på. Kunden ser «noe gikk galt», og
vi ser en stakksporing — eller ingenting (`POST /v1/kundeservice/
stilleregler` svarte 500 i ukevis fordi ingen test gikk HTTP-veien, #664).

Testklienten kaster serverens unntak videre, så en krasj i en rute feller
porten med selve unntaket (målt 24/12: en plantet `kropp["omrade"]` i
`/v1/risiko` ga `KeyError` her).

MUTASJONER SOM DREPER DISSE: fjern scope-sjekken fra en rute, la en
parserhjelper kaste på feil type, glem en import i en endepunktfil.
"""
from __future__ import annotations

import re
import secrets
import uuid

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt, _ny
from .test_lovfrister_port import _kunde

pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")

#: Rutene kundene når med standardpakken (256/263/270–275), og det alle
#: firmaer har: Firma-siden, varslene, KI-hjelpen.
PREFIKSER = ("/v1/lovfrister", "/v1/plikt", "/v1/kundevakt", "/v1/epost",
             "/v1/kundeservice", "/v1/parter", "/v1/kundetilbud",
             "/v1/lisens", "/v1/hms", "/v1/avvik", "/v1/risiko",
             "/v1/firmavakt", "/v1/tilskuddsvakt", "/v1/anbudsvakt",
             "/v1/innsynsvakt", "/v1/firma", "/v1/varsel", "/v1/ki",
             # 278: utestående.
             "/v1/utestaende",
             # 279: personvernforespørsler (den enkle siden).
             "/v1/gdpr",
             # 280: beredskapslista.
             "/v1/beredskap",
             # 281: jobber (den enkle siden).
             "/v1/jobber",
             # 282: kontosjekk (den enkle siden).
             "/v1/kontosjekk",
             # 283: ny ansatt.
             "/v1/ansatte",
             # 286: møter og referat.
             "/v1/moter",
             # 287: maler.
             "/v1/brevmaler",
             # 288: likviditet.
             "/v1/pengeflyt")

#: OAuth-returen: nettleseren kommer hit fra leverandøren, uten vår økt i
#: forespørselen. Den er bundet av tilstandsparameteren, ikke av 401.
UTEN_OKT = ("/v1/epost/kilder/callback",)

#: Kropper en nettleser, et skript eller en feil i vår egen side kan sende.
KROPPER = ({}, {"x": 1}, [], "tekst", 7, None,
           {"id": None, "navn": 5, "dato": "i morgen", "status": [],
            "tittel": {"a": 1}, "beskrivelse": 12, "frist": "2026-13-45",
            "orgnummer": 123, "antall": "mange", "paa": "ja",
            "tekst": None, "type": 0, "epost": ["a"], "belop": "x"})


def _ruter():
    from api.app import RUTESCOPE
    return sorted((m, s, sc) for (m, s), sc in RUTESCOPE.items()
                  if s.startswith(PREFIKSER))


def _sti(mal: str) -> str:
    """Stiparametrene fylt ut med noe som har riktig FORM og ikke finnes."""
    def fyll(m):
        typ = (m.group(2) or "str").lower()
        if typ == "uuid":
            return str(uuid.uuid4())
        if typ == "int" or m.group(1) == "varsel_id":
            # Varsel-id-en er et løpenummer, selv om ruten tar den som
            # tekst: en id som ikke er et tall, er 400 før noe annet.
            return "987654321"
        return "finnes-ikke-" + secrets.token_hex(3)
    return re.sub(r"\{([a-z_]+)(?::([a-z]+))?\}", fyll, mal)


def test_utvalget_er_ikke_tomt():
    """En port som ikke fant noen ruter, ville stått grønn for alltid."""
    ruter = _ruter()
    assert len(ruter) >= 100, len(ruter)
    assert {s.split("/")[2] for _m, s, _sc in ruter} >= {
        "lovfrister", "kundevakt", "kundeservice", "kundetilbud", "lisens",
        "hms", "avvik", "risiko", "firmavakt", "tilskuddsvakt",
        "anbudsvakt", "innsynsvakt", "epost", "firma", "varsel"}


@pg
def test_uten_innlogging_er_hver_rute_401(klient, app):
    feil = []
    for metode, mal, _scope in _ruter():
        if mal in UTEN_OKT:
            continue
        r = klient.request(metode, _sti(mal),
                           json={} if metode != "GET" else None)
        if r.status_code != 401:
            feil.append((metode, mal, r.status_code))
    assert not feil, feil
    # Returen fra e-postleverandøren bærer ingen økt: uten gyldig
    # tilstand er den en feilformet forespørsel, ikke innhold.
    for mal in UTEN_OKT:
        assert klient.get(mal).status_code == 400, mal


@pg
def test_en_ansatt_uten_fullmakten_faar_403_paa_skriveveiene(klient, app):
    tenant, _c, _h = _kunde()
    _bid, ac, ah = _ansatt(tenant)
    har = set(klient.get("/v1/sesjon", cookies=ac).json()["scopes"])
    feil = []
    for metode, mal, scope in _ruter():
        if metode == "GET" or scope is None or scope in har:
            continue
        r = klient.request(metode, _sti(mal), json={}, cookies=ac,
                           headers=_ny(ah))
        if r.status_code != 403:
            feil.append((metode, mal, scope, r.status_code))
    assert not feil, feil


@pg
def test_administratoren_faar_aldri_500(klient, app, monkeypatch):
    # Ingen rute skal ut på nettet herfra: oppslag som når en kilde, er
    # prøvd i sine egne porter.
    import socket

    def _stengt(*a, **k):
        raise OSError("nettet er stengt i denne porten")
    monkeypatch.setattr(socket, "create_connection", _stengt)

    _tenant, c, h = _kunde()
    feil = []
    for metode, mal, _scope in _ruter():
        if metode == "GET":
            for sti in (_sti(mal), _sti(mal) + "?x=1&limit=-1&fra=tull"):
                r = klient.get(sti, cookies=c)
                if r.status_code >= 500 and r.status_code != 503:
                    feil.append((metode, sti, r.status_code))
            continue
        for kropp in KROPPER:
            r = klient.request(metode, _sti(mal), json=kropp, cookies=c,
                               headers=_ny(h))
            # 503 er et ærlig «kilden svarer ikke»; alt annet over 499 er
            # en feil vi ikke har tenkt på.
            if r.status_code >= 500 and r.status_code != 503:
                feil.append((metode, mal, repr(kropp)[:40], r.status_code))
    assert not feil, feil


@pg
def test_ingen_leserute_krever_csrf(klient, app, monkeypatch):
    """Nettleseren sender CSRF-hodet bare når den skriver. En leserute som
    likevel krever det, svarer 403 til hver bruker, og siden som leser
    den står tom (målt 24/12: lista over invitasjoner på Firma-siden).
    Gjelder HVER GET i rutetabellen, ikke bare kundetjenestene."""
    import socket

    from api.app import RUTESCOPE

    def _stengt(*a, **k):
        raise OSError("nettet er stengt i denne porten")
    monkeypatch.setattr(socket, "create_connection", _stengt)

    _tenant, c, _h = _kunde()
    maler = sorted(s for (m, s) in RUTESCOPE if m == "GET")
    assert len(maler) > 200, len(maler)
    krever = [mal for mal in maler
              if "csrf" in klient.get(_sti(mal), cookies=c).text.lower()]
    assert not krever, krever
