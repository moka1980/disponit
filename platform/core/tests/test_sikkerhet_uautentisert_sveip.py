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


def _fyll(sti: str) -> str:
    def bytt(m):
        typ = (m.group(2) or "str")
        return {"uuid": UUID, "int": "1", "path": "x/y"}.get(typ, "x")
    return re.sub(r"\{(\w+)(?::(\w+))?\}", bytt, sti)


def _ruter():
    from api.app import RUTESCOPE
    return sorted((m, s) for (m, s), scope in RUTESCOPE.items()
                  if scope is not None)


@pg
def test_ingen_rute_med_scope_svarer_uten_okt(klient):
    ruter = _ruter()
    assert len(ruter) > 600, "registeret er tomt — porten måler ingenting"
    forsok = {
        "uten noe": {},
        "ugyldig kake": {"cookies": {"disponit_sesjon": "x" * 43,
                                     "__Host-disponit_sesjon": "x" * 43}},
        "ugyldig token": {"headers": {"authorization": "Bearer " + "x" * 43}},
    }
    aapne = []
    for metode, sti in ruter:
        for navn, ekstra in forsok.items():
            kw = dict(ekstra)
            if metode in ("POST", "PUT"):
                kw["json"] = {}
            r = klient.request(metode, _fyll(sti), **kw)
            if r.status_code != 401:
                aapne.append((metode, sti, navn, r.status_code,
                              r.text[:80]))
    assert aapne == [], "\n".join(map(str, aapne))
