"""Et annet firma ser ikke og endrer ikke postene dine — på noen rute.

Hver tjeneste har sin egen port for dette. Denne går på tvers: firma A
lager en ekte post i hver av tjenestene (avvik, risiko, avtale, egen
frist, tilbud), merket med en tekst som ikke finnes andre steder. Så
prøver administratoren i firma B HVER rute under kundetjenestene som tar
en id (lest fra `RUTESCOPE`), med HVER av A sine id-er, med og uten
plausible kropper. To ting måles:

  * merketeksten kommer aldri ut i et svar til B, og
  * A sine lister er byte for byte de samme etterpå.

Det andre leddet er det som fanger en skriving: en rute som svarte 404
til B, men likevel rakk å endre raden, ville stått grønn på statuskoden.

MUTASJONER SOM DREPER DISSE: ta tenantleddet ut av en dør som slår opp
på id, les en detaljrute uten firmaets kontekst.
"""
from __future__ import annotations

import datetime
import json
import re
import secrets

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _meld, _ny
from .test_kundeflater_robusthet_port import PREFIKSER
from .test_kundetilbud_port import _tilbud
from .test_lovfrister_port import _idag, _kunde

pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")

#: Der firma A sine poster kan leses samlet.
LISTER = ("/v1/hms", "/v1/risiko", "/v1/lisens", "/v1/lovfrister",
          "/v1/plikt", "/v1/kundetilbud")


def _id_ruter():
    from api.app import RUTESCOPE
    return sorted((m, s) for (m, s) in RUTESCOPE
                  if s.startswith(PREFIKSER) and "{" in s)


def _med_id(mal: str, verdi: str) -> str:
    return re.sub(r"\{[a-z_]+(?::[a-z]+)?\}", verdi, mal)


@pg
def test_nabofirmaet_naar_ingen_post_paa_noen_rute(klient, app):
    merke = "MERKE-" + secrets.token_hex(6)
    idag = _idag()

    def om(dager):
        return (idag + datetime.timedelta(days=dager)).isoformat()

    a, c, h = _kunde()
    bid = klient.get("/v1/sesjon", cookies=c).json()["bruker_id"]

    def post(sti, kropp):
        r = klient.post(sti, json=kropp, cookies=c, headers=_ny(h))
        assert r.status_code == 200, (sti, r.text)
        return r.json()

    # FIRMA A LAGER ÉN POST I HVER TJENESTE.
    post("/v1/avvik/oppsett", {"oppbevaring_aar": 5, "tiltaksfrist_dogn": 14})
    ider = {
        "avvik": _meld(klient, c, h, anonym=False, melder_navn="Kari",
                       beskrivelse=f"Stigen gled på vått gulv. {merke}",
                       sted=f"Lager {merke}").json()["avvik_id"],
        "risiko": post("/v1/risiko", {
            "fare": f"Fall fra høyde {merke}", "omrade": "Taket",
            "sannsynlighet": 2, "konsekvens": 3,
            "tiltak": f"Sele. {merke}", "frist": om(30)})["risiko_id"],
        "avtale": post("/v1/lisens", {
            "produkt": f"Leie {merke}", "leverandor": "Storgata Eiendom AS",
            "eier_bruker_id": bid, "fornyelsesdato": om(200),
            "fornyelsestype": "automatisk", "oppsigelsesfrist_dogn": 30,
            "kilde": "Lagt inn i Disponit"})["lisens_id"],
        "tilbud": post("/v1/kundetilbud",
                       {**_tilbud(), "tittel": f"Nytt bad {merke}"}
                       )["tilbud_id"],
    }
    egne = [f for f in post("/v1/lovfrister/egen", {
        "tittel": f"Si opp leieavtalen {merke}", "frist": om(90),
        "gjentakelse": "engang"})["frister"] if f["egen"]]
    ider["frist"] = egne[0]["plikt_id"]
    assert len(set(ider.values())) == 5

    def bilde():
        ut = {}
        for sti in LISTER:
            r = klient.get(sti, cookies=c)
            assert r.status_code == 200, (sti, r.text)
            d = r.json()
            d.pop("request_id", None)
            ut[sti] = json.dumps(d, sort_keys=True, ensure_ascii=False)
        return ut

    for_ = bilde()
    # Merket står i hver liste A leser — ellers måler porten ingenting.
    assert all(merke in for_[sti] for sti in LISTER
               if sti != "/v1/plikt"), [s for s in LISTER
                                        if merke not in for_[s]]

    # FIRMA B PRØVER ALT.
    _b, c2, h2 = _kunde()
    plausibel = {
        "status": "utfort", "dato": idag.isoformat(),
        "utfort_dato": idag.isoformat(), "lukker": True,
        "beskrivelse": "Tiltaket er gjennomført og kontrollert av leder.",
        "begrunnelse": "Avsluttes fordi avtalen ikke lenger er i bruk.",
        "fornyelsesdato": om(400), "kvittering_ref": "ARK-1",
        "saksreferanse": "SAK-1", "tittel": "Kapret", "navn": "Kapret",
        "frist": om(10), "gjentakelse": "engang"}
    lekkasjer, traff = [], 0
    for metode, mal in _id_ruter():
        for hva, verdi in ider.items():
            sti = _med_id(mal, verdi)
            if metode == "GET":
                svar = [klient.get(sti, cookies=c2)]
            else:
                svar = [klient.request(metode, sti, json=kropp, cookies=c2,
                                       headers=_ny(h2))
                        for kropp in ({}, plausibel)]
            for r in svar:
                traff += 1
                if merke in r.text:
                    lekkasjer.append((metode, mal, hva, r.status_code))
    assert traff > 100, traff
    assert not lekkasjer, lekkasjer
    for sti in LISTER:
        assert merke not in klient.get(sti, cookies=c2).text, sti

    # …OG HOS A ER ALT SOM FØR.
    etter = bilde()
    endret = [sti for sti in LISTER if etter[sti] != for_[sti]]
    assert not endret, endret
