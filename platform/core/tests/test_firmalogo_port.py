"""Firmaets egen logo (292), lastet opp av firmaet selv.

Porten går gjennom HTTP med en ekte administrator og en ekte ansatt.

MUTASJONER SOM DREPER DISSE: la en ansatt skrive, la nabofirmaet se
bildet, godta SVG eller en fil som bare PÅSTÅR å være PNG, dropp
størrelsestaket, server bildet uten `nosniff` og egen CSP.
"""
from __future__ import annotations

import base64

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt, _ny
from .test_lovfrister_port import _kunde, _klokka, _opprett_firma

pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _post(klient, c, h, data):
    return klient.post("/v1/firma/logo", cookies=c, headers=_ny(h),
                       json={"data": base64.b64encode(data).decode("ascii")})


@pg
def test_firmaet_laster_opp_bytter_og_fjerner_logoen(klient, app):
    tenant, c, h = _kunde()
    _opprett_firma(tenant, _klokka(12))
    _bid, ac, ah = _ansatt(tenant)
    nabo, c2, _h2 = _kunde()
    _opprett_firma(nabo, _klokka(12))

    # Ingen logo ennå.
    assert klient.get("/v1/firma/logo", cookies=c).status_code == 404

    # EN ANSATT KAN SE, IKKE BYTTE.
    assert _post(klient, ac, ah, PNG).status_code == 403
    assert klient.post("/v1/firma/logo/slett", cookies=ac, headers=_ny(ah),
                       json={}).status_code == 403

    # FORMEN: typen leses av fila selv.
    assert _post(klient, c, h, SVG).status_code == 400
    assert _post(klient, c, h, b"GIF89a" + b"\x00" * 32).status_code == 400
    assert _post(klient, c, h, b"").status_code == 400
    assert _post(klient, c, h,
                 b"\x89PNG\r\n\x1a\n" + b"\x00" * 190_000).status_code == 400
    for kropp in ({}, {"data": 7}, {"data": "ikke base64 !!"}):
        assert klient.post("/v1/firma/logo", cookies=c, headers=_ny(h),
                           json=kropp).status_code == 400, kropp
    assert klient.get("/v1/firma/logo", cookies=c).status_code == 404

    # LASTET OPP: bildet kommer ut med sin egen type og stengte hoder.
    assert _post(klient, c, h, PNG).status_code == 200
    r = klient.get("/v1/firma/logo", cookies=c)
    assert r.status_code == 200
    assert r.content == PNG
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    # Den ansatte ser den samme.
    assert klient.get("/v1/firma/logo", cookies=ac).content == PNG
    # NABOFIRMAET ser den ikke.
    assert klient.get("/v1/firma/logo", cookies=c2).status_code == 404

    # BYTTET: én logo per firma.
    assert _post(klient, c, h, JPEG).status_code == 200
    r = klient.get("/v1/firma/logo", cookies=c)
    assert (r.content, r.headers["content-type"]) == (JPEG, "image/jpeg")

    # FJERNET — og å fjerne én gang til er ikke en feil.
    for _ in range(2):
        assert klient.post("/v1/firma/logo/slett", cookies=c, headers=_ny(h),
                           json={}).status_code == 200
    assert klient.get("/v1/firma/logo", cookies=c).status_code == 404
