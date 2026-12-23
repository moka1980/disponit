"""Firmaets navn og organisasjonsnummer, rettet av firmaet selv.

Porten går gjennom HTTP med en ekte administrator og en ekte ansatt.

MUTASJONER SOM DREPER DISSE: la en ansatt skrive, la et annet firmas rad
endres, godta åtte sifre, la kontrollsifferet gå som «lagret», la
utskriftene lese et annet sted enn raden som ble rettet.
"""
from __future__ import annotations

import pathlib

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt, _ny
from .test_lovfrister_port import _kunde, _klokka, _opprett_firma

pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")

#: Gyldig etter MOD-11 (Brønnøysundregistrene selv).
ORGNR = "974760673"


def _post(klient, c, h, **kropp):
    return klient.post("/v1/firma/identitet", json=kropp, cookies=c,
                       headers=_ny(h))


@pg
def test_firmaet_retter_sitt_eget_navn_og_nummer(klient, app):
    tenant, c, h = _kunde()
    _opprett_firma(tenant, _klokka(12))
    _bid, ac, ah = _ansatt(tenant)
    nabo, c2, h2 = _kunde()
    _opprett_firma(nabo, _klokka(12))

    r = klient.get("/v1/firma/identitet", cookies=c)
    assert r.status_code == 200, r.text
    assert (r.json()["registrert"], r.json()["navn"],
            r.json()["orgnummer"]) == (True, f"Firma {tenant}", None)

    # EN ANSATT KAN LESE, IKKE SKRIVE.
    assert klient.get("/v1/firma/identitet", cookies=ac).status_code == 200
    assert _post(klient, ac, ah, navn="Kapret AS",
                 orgnummer=None).status_code == 403

    # FORMEN: ni sifre, og et navn som ikke er tomt.
    for kropp in ({"navn": " ", "orgnummer": None},
                  {"navn": "Akme AS", "orgnummer": "97476067"},
                  {"navn": "Akme AS", "orgnummer": "97476067x"},
                  {"navn": "Akme AS", "orgnummer": 974760673},
                  {"navn": "A" * 201, "orgnummer": None},
                  {"orgnummer": ORGNR}):
        assert _post(klient, c, h, **kropp).status_code == 400, kropp
    # KONTROLLSIFFERET er basens: ni sifre som ikke er et nummer.
    assert _post(klient, c, h, navn="Akme AS",
                 orgnummer="123456789").status_code == 400

    # Med mellomrom, slik det står på brevarket.
    r = _post(klient, c, h, navn="  Akme Rør AS ", orgnummer="974 760 673")
    assert r.status_code == 200, r.text
    assert (r.json()["navn"], r.json()["orgnummer"]) == ("Akme Rør AS", ORGNR)
    # LAGRET, ikke bare svart: en ny lesing ser det samme.
    lest = klient.get("/v1/firma/identitet", cookies=ac).json()
    assert (lest["navn"], lest["orgnummer"]) == ("Akme Rør AS", ORGNR)

    # UTSKRIFTENE LESER SAMME RAD: risikovurderingen og avvikene.
    for sti in ("/v1/risiko", "/v1/avvik"):
        firma = klient.get(sti, cookies=c).json()["firma"]
        assert firma == {"navn": "Akme Rør AS", "orgnummer": ORGNR}, sti

    # NABOFIRMAET er urørt.
    n = klient.get("/v1/firma/identitet", cookies=c2).json()
    assert (n["navn"], n["orgnummer"]) == (f"Firma {nabo}", None)

    # Nummeret kan tas bort igjen (tomt felt).
    r = _post(klient, c, h, navn="Akme Rør AS", orgnummer=None)
    assert r.status_code == 200 and r.json()["orgnummer"] is None


@pg
def test_tenant_uten_rad_i_firmaregisteret(klient, app):
    """De eldste tenantene har ingen rad (190): siden får vite det, og en
    skriving er 404 — ikke en ny rad ingen har bestemt."""
    _tenant, c, h = _kunde()
    r = klient.get("/v1/firma/identitet", cookies=c)
    assert r.status_code == 200 and r.json()["registrert"] is False
    assert _post(klient, c, h, navn="Akme AS",
                 orgnummer=None).status_code == 404


def test_rutene_er_registrert_med_scope():
    kilde = (pathlib.Path(__file__).resolve().parents[1] / "api"
             / "app.py").read_text(encoding="utf-8")
    assert '("GET",  "/v1/firma/identitet"): "decisions:read"' in kilde
    assert '("POST", "/v1/firma/identitet"): "firma:avslutt"' in kilde
