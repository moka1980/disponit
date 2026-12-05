"""Risikovurdering og vernerunde (275).

Porten går hele veien gjennom HTTP, med en ekte administrator og en ekte
ansatt i samme firma — og et annet firma ved siden av.

MUTASJONER SOM DREPER DISSE: la `POST /v1/risiko` gå på `decisions:read`,
ta tenantleddet ut av `risiko_liste`, la «utført» gå uten tiltak, la en
fjernet risiko lagres på nytt, la et gjentatt kall kvittere ut fristen
én gang til, ta `risiko` ut av katalogen.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import secrets

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt, _ny
from .test_lovfrister_port import _kunde

ROT = pathlib.Path(__file__).resolve().parents[3]
pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")

I_DAG = datetime.date.today()
RISIKO = {"fare": "Fall fra høyde", "omrade": "Arbeid på tak",
          "sannsynlighet": 2, "konsekvens": 3}


def _lagre(klient, c, h, **over):
    return klient.post("/v1/risiko", json={**RISIKO, **over}, cookies=c,
                       headers=_ny(h))


@pg
def test_tjenesten_staar_i_katalogen(klient, app):
    from api import tjenester
    assert tjenester.PREFIKS["risiko"] == frozenset({"risiko"})
    assert "risiko" in tjenester.KATALOG
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        rad = m.execute("SELECT klar, standard FROM plattform_tjeneste"
                        " WHERE nokkel='risiko'").fetchone()
    finally:
        m.close()
    assert rad == (True, True)
    tenant, c, h = _kunde()
    assert "risiko" in klient.get("/v1/sesjon",
                                  cookies=c).json()["tjenester"]
    r = klient.get("/v1/risiko", cookies=c)
    assert r.status_code == 200, r.text
    assert r.json()["risikoer"] == [] and r.json()["gjennomganger"] == []


@pg
def test_risikoen_hele_veien(klient, app):
    tenant, c, h = _kunde()
    _bid, ac, ah = _ansatt(tenant)
    _t2, c2, h2 = _kunde()

    # EN ANSATT KAN LESE, IKKE SKRIVE.
    assert _lagre(klient, ac, ah).status_code == 403
    r = _lagre(klient, c, h)
    assert r.status_code == 200, r.text
    rid = r.json()["risiko_id"]
    assert r.json()["ny"] is True
    lest = klient.get("/v1/risiko", cookies=ac).json()["risikoer"]
    assert [(x["risiko_id"], x["fare"], x["sannsynlighet"], x["konsekvens"],
             x["tiltak"], x["status"]) for x in lest] == [
        (rid, "Fall fra høyde", 2, 3, "", "apen")]
    # …og nabofirmaet ser ingenting.
    assert klient.get("/v1/risiko", cookies=c2).json()["risikoer"] == []

    # SAMME NØKKEL ER SAMME RISIKO: et dobbelttrykk gir én rad.
    hode = _ny(h)
    for _ in range(2):
        assert klient.post("/v1/risiko", json={**RISIKO, "fare": "Støy"},
                           cookies=c, headers=hode).status_code == 200
    assert len(klient.get("/v1/risiko", cookies=c).json()["risikoer"]) == 2

    # UTFØRT UTEN TILTAK NEKTES — av basen, ikke bare av siden.
    r = klient.post(f"/v1/risiko/{rid}/status", json={"status": "utfort"},
                    cookies=c, headers=_ny(h))
    assert r.status_code == 400, r.text
    # ENDRING: samme id, nytt innhold.
    frist = (I_DAG - datetime.timedelta(days=3)).isoformat()
    r = _lagre(klient, c, h, risiko_id=rid, tiltak="Sikring med sele.",
               ansvarlig="Ola", frist=frist)
    assert r.status_code == 200 and r.json()["ny"] is False
    rad = [x for x in r.json()["risikoer"] if x["risiko_id"] == rid][0]
    assert (rad["tiltak"], rad["ansvarlig"], rad["frist"],
            rad["dogn_til_frist"]) == ("Sikring med sele.", "Ola", frist, -3)
    # Det farligste står først (2 × 3 slår 2 × 3 «Støy» på alder).
    assert r.json()["risikoer"][0]["risiko_id"] == rid

    # En ansatt kan ikke sette status; et annet firma finner ikke raden.
    assert klient.post(f"/v1/risiko/{rid}/status", json={"status": "utfort"},
                       cookies=ac, headers=_ny(ah)).status_code == 403
    assert klient.post(f"/v1/risiko/{rid}/status", json={"status": "utfort"},
                       cookies=c2, headers=_ny(h2)).status_code == 404
    # En dato fram i tid er ikke «utført».
    r = klient.post(f"/v1/risiko/{rid}/status", json={
        "status": "utfort",
        "dato": (I_DAG + datetime.timedelta(days=1)).isoformat()},
        cookies=c, headers=_ny(h))
    assert r.status_code == 400, r.text
    r = klient.post(f"/v1/risiko/{rid}/status", json={"status": "utfort"},
                    cookies=c, headers=_ny(h))
    assert r.status_code == 200, r.text
    rad = [x for x in r.json()["risikoer"] if x["risiko_id"] == rid][0]
    assert (rad["status"], rad["utfort_dato"]) == ("utfort",
                                                   I_DAG.isoformat())
    # De åpne står foran de utførte.
    assert r.json()["risikoer"][-1]["risiko_id"] == rid

    # ÅPNE IGJEN, og FJERN. En fjernet risiko er borte fra lista og kan
    # ikke vekkes ved å lagre den på nytt.
    r = klient.post(f"/v1/risiko/{rid}/status", json={"status": "apen"},
                    cookies=c, headers=_ny(h))
    assert r.status_code == 200
    r = klient.post(f"/v1/risiko/{rid}/status", json={"status": "fjernet"},
                    cookies=c, headers=_ny(h))
    assert r.status_code == 200
    assert rid not in [x["risiko_id"] for x in r.json()["risikoer"]]
    assert _lagre(klient, c, h, risiko_id=rid).status_code == 400

    # Kroppen har grenser.
    for feil in ({"sannsynlighet": 4}, {"konsekvens": 0}, {"fare": " "},
                 {"omrade": None}, {"frist": "i morgen"},
                 {"risiko_id": "ikke-en-uuid"}):
        r = _lagre(klient, c, h, **feil)
        assert r.status_code == 400, (feil, r.text)


@pg
def test_gjennomgangen_og_paaminnelsen_i_frister(klient, app):
    tenant, c, h = _kunde()
    _bid, ac, ah = _ansatt(tenant)
    gj = {"type": "vernerunde", "dato": I_DAG.isoformat(),
          "deltakere": "Kari (leder), Ola (verneombud)",
          "notat": "Fant løse kabler på lageret."}

    assert klient.post("/v1/risiko/gjennomgang", json=gj, cookies=ac,
                       headers=_ny(ah)).status_code == 403
    for feil in ({"deltakere": " "}, {"type": "kaffe"},
                 {"dato": (I_DAG + datetime.timedelta(days=1)).isoformat()}):
        r = klient.post("/v1/risiko/gjennomgang", json={**gj, **feil},
                        cookies=c, headers=_ny(h))
        assert r.status_code == 400, (feil, r.text)

    hode = _ny(h)
    r = klient.post("/v1/risiko/gjennomgang", json=gj, cookies=c,
                    headers=hode)
    assert r.status_code == 200, r.text
    assert r.json()["ny"] is True
    # PÅMINNELSEN STÅR I FRISTER: en årlig frist ett år fram.
    assert r.json()["paaminnelse"] is True
    liste = r.json()["gjennomganger"]
    assert [(g["type"], g["dato"], g["deltakere"], g["notat"],
             g["dogn_siden"]) for g in liste] == [
        ("vernerunde", I_DAG.isoformat(), gj["deltakere"], gj["notat"], 0)]

    def frister():
        d = klient.get("/v1/lovfrister", cookies=c).json()
        return [f for f in d["frister"]
                if f["tittel"] == "Gå gjennom risikovurderingen"]
    forst = frister()
    assert len(forst) == 1, forst
    assert forst[0]["status"] == "apen"
    assert forst[0]["frist"][:4] == str(I_DAG.year + 1)

    # ET GJENTATT KALL MED SAMME NØKKEL er ikke en ny gjennomgang, og
    # rører ikke fristen.
    r = klient.post("/v1/risiko/gjennomgang", json=gj, cookies=c,
                    headers=hode)
    assert r.status_code == 200 and r.json()["ny"] is False
    assert len(r.json()["gjennomganger"]) == 1
    assert [f["frist"] for f in frister()] == [forst[0]["frist"]]

    # NESTE GJENNOMGANG kvitterer ut fristen, og den ruller ett år fram —
    # fortsatt én åpen frist, ikke to.
    r = klient.post("/v1/risiko/gjennomgang",
                    json={**gj, "type": "gjennomgang"}, cookies=c,
                    headers=_ny(h))
    assert r.status_code == 200 and r.json()["paaminnelse"] is True
    assert len(r.json()["gjennomganger"]) == 2
    apne = [f for f in frister() if f["status"] == "apen"]
    assert len(apne) == 1, frister()
    assert apne[0]["frist"] > forst[0]["frist"]

    # Den ansatte ser gjennomgangene.
    assert len(klient.get("/v1/risiko",
                          cookies=ac).json()["gjennomganger"]) == 2


def test_tekstene_finnes_paa_begge_spraak():
    nb = json.loads((ROT / "locales/nb.json").read_text(encoding="utf-8"))
    en = json.loads((ROT / "locales/en.json").read_text(encoding="utf-8"))
    for sprak in (nb, en):
        assert sprak["ui.risiko.tittel"] == sprak["ui.nav.risiko"]
        for n in (1, 2, 3):
            assert sprak[f"ui.risiko.sannsynlighet.{n}"]
            assert sprak[f"ui.risiko.konsekvens.{n}"]
    assert {k for k in nb if k.startswith("ui.risiko.")} == {
        k for k in en if k.startswith("ui.risiko.")}
