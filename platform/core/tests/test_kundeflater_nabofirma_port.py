"""Et annet firma ser ikke og endrer ikke postene dine — på noen rute.

Hver tjeneste har sin egen port for dette. Disse går på tvers: firma A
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
from .test_kundevakt_port import register  # noqa: F401
from .test_kundeflater_robusthet_port import PREFIKSER
from .test_kundetilbud_port import _tilbud
from .test_lovfrister_port import _idag, _kunde
from .test_m37 import _sett_kontekst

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


#: Der firma A leser det andre settet: innboksen, kundeservice, kundene
#: og vaktene.
LISTER2 = ("/v1/epost/kilder", "/v1/epost/meldinger", "/v1/kundeservice",
           "/v1/kundeservice/svarmaler", "/v1/kundeservice/stilleregler",
           "/v1/kundeservice/sendte", "/v1/parter", "/v1/kundevakt",
           "/v1/firmavakt", "/v1/tilskuddsvakt", "/v1/anbudsvakt",
           "/v1/innsynsvakt")


def _epost(tenant: str, merke: str) -> tuple[str, str]:
    """En tilkoblet postboks med én melding, slik innhentingen legger
    dem: kryptert med firmaets egen nøkkel."""
    from db import kryptering
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        _sett_kontekst(m, tenant)
        key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(m, tenant)
        ct, nonce = kryptering.krypter(dek, {"refresh_token": "r"}, tenant,
                                       key_id)
        kid = m.execute(
            "INSERT INTO epost_kilde (tenant, leverandor, postboks,"
            " auth_kryptert, nonce, key_id, scope)"
            " VALUES (%s,'m365',%s,%s,%s,%s,%s) RETURNING kilde_id",
            (tenant, f"{merke}@example.org", ct, nonce, key_id,
             "https://graph.microsoft.com/Mail.Read"
             " https://graph.microsoft.com/Mail.Send offline_access")
        ).fetchone()[0]
        ct2, nonce2 = kryptering.krypter(dek, {
            "fra": f"per-{merke}@nordvik.example", "fra_navn": "Per",
            "til": ["post@x.example"], "emne": f"Befaring {merke}",
            "forhandsvisning": f"Hei {merke}",
            "kropp": f"Hei, kan dere komme på befaring? {merke}",
            "kropp_type": "text"}, tenant, key_id)
        mid = m.execute(
            "INSERT INTO epost_melding (tenant, kilde_id,"
            " leverandor_melding_id, mottatt_ts, retning, avsender_hash,"
            " emne_hash, kropp_kryptert, nonce, key_id, har_vedlegg)"
            " VALUES (%s,%s,%s,now(),'inn',%s,%s,%s,%s,%s,false)"
            " RETURNING melding_id",
            (tenant, kid, "lev-" + merke, "a" * 64, "b" * 64, ct2, nonce2,
             key_id)).fetchone()[0]
        m.commit()
    finally:
        m.close()
    return str(kid), str(mid)


@pg
def test_nabofirmaet_naar_verken_innboks_kunder_eller_vakter(
        klient, app, register, request):
    """Det samme for resten av de åpne tjenestene: E-post, Kundeservice,
    kundelista, Kundevakt og de fire vaktene. Vaktene og Kundevakt har
    ingen id i stien — der er det firmaets EGEN profil og egne motparter
    som måles: B lagrer sitt, og A sitt står urørt."""
    merke = "merke" + secrets.token_hex(6)
    a, c, h = _kunde()

    def post(sti, kropp, kaker=c, hode=h):
        r = klient.post(sti, json=kropp, cookies=kaker, headers=_ny(hode))
        assert r.status_code == 200, (sti, r.text)
        return r.json()

    # FIRMA A FYLLER TJENESTENE.
    kilde_id, melding_id = _epost(a, merke)
    # En aktiv postboks plukkes av HVER innhentingsrunde i basen, også i
    # de andre portene (målt i CI: runden ga denne kilden sida som var
    # ment for en annen). Firmaet kobler den fra når målingen er over.
    request.addfinalizer(lambda: klient.post(
        f"/v1/epost/kilder/{kilde_id}/deaktiver", json={}, cookies=c,
        headers=_ny(h)))
    ider = {
        "kilde": kilde_id, "melding": melding_id,
        "henvendelse": post("/v1/kundeservice/henvendelse", {
            "kanal": "epost", "ekstern_ref": "MSG-" + merke,
            "avsender": f"kunde-{merke}@nordvik.example",
            "emne": f"Spørsmål om faktura {merke}",
            "kropp": f"Hei, kan dere forklare linje 3? {merke}",
            "mottatt": "2026-09-09T10:00:00+00:00"})["henvendelse_id"],
        "mal": post("/v1/kundeservice/svarmaler", {
            "navn": f"Faktura {merke}",
            "tekst": f"Takk for at du tok kontakt. {merke}",
            "tema": "faktura"})["mal_id"],
        "part": post("/v1/parter", {
            "part_ref": "K-" + merke,
            "navn": f"Nordvik Bygg {merke}"})["part_id"],
    }
    post("/v1/kundeservice/stilleregler", {"regler": [
        {"art": "domene", "monster": f"{merke}.example"}]})
    for vakt in ("firmavakt", "tilskuddsvakt", "anbudsvakt", "innsynsvakt"):
        post(f"/v1/{vakt}/profil", {"sokeord": [merke]})
    motpart = post("/v1/kundevakt/sjekk",
                   {"orgnummer": "923609016"})["motpart"]["motpart_id"]
    post("/v1/kundevakt/folg", {"motpart_id": motpart, "fulgt": True,
                                "rolle": "leverandor"})
    ider["motpart"] = motpart
    assert len(set(ider.values())) == len(ider)

    def bilde():
        ut = {}
        for sti in LISTER2:
            r = klient.get(sti, cookies=c)
            assert r.status_code == 200, (sti, r.text)
            d = r.json()
            d.pop("request_id", None)
            ut[sti] = json.dumps(d, sort_keys=True, ensure_ascii=False)
        return ut

    for_ = bilde()
    # Det A la inn, står der A leser — ellers måler porten ingenting.
    uten = [s for s in LISTER2 if merke not in for_[s]
            and motpart not in for_[s] and s != "/v1/kundeservice/sendte"]
    assert not uten, uten
    assert merke in klient.get(
        f"/v1/kundeservice/henvendelse/{ider['henvendelse']}/innhold",
        cookies=c).text
    assert merke in klient.get(f"/v1/epost/meldinger/{melding_id}",
                               cookies=c).text

    # FIRMA B PRØVER ALT.
    _b, c2, h2 = _kunde()
    plausibel = {
        "tekst": "Takk for henvendelsen.", "navn": "Kapret", "tema": "annet",
        "dom": "godkjent", "begrunnelse": "Avsluttes.", "aarsak": "annet",
        "til": "kapret@example.org", "adresse": "kapret@example.org",
        "kanal": "epost", "verdi": "kapret@example.org", "art": "epost",
        "avsender": "kapret@example.org", "status": "lagret",
        "prioritet": "lav", "handlingstype": "til_info"}
    lekkasjer, skrevet, traff = [], [], 0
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
                # En skriving som svarer 200 på A sin id, har truffet noe —
                # unntatt der svaret selv sier at ingenting ble gjort.
                elif (metode != "GET" and r.status_code == 200
                        and r.json().get("ok") is not False
                        and r.json().get("ny") is not False):
                    skrevet.append((metode, mal, hva, r.text[:150]))
    assert traff > 200, traff
    assert not lekkasjer, lekkasjer
    assert not skrevet, skrevet
    # Id-en i KROPPEN: B kan ikke følge A sin motpart.
    r = klient.post("/v1/kundevakt/folg", cookies=c2, headers=_ny(h2),
                    json={"motpart_id": motpart, "fulgt": False})
    assert r.status_code == 404, r.text
    # B lagrer SITT i de samme tjenestene — firmaets egen rad, ikke A sin.
    for vakt in ("firmavakt", "tilskuddsvakt", "anbudsvakt", "innsynsvakt"):
        post(f"/v1/{vakt}/profil", {"sokeord": ["kapret"]}, c2, h2)
    post("/v1/kundeservice/stilleregler", {"regler": []}, c2, h2)
    # Samme kundenummer i et annet firma er en ANNEN kunde.
    ref = "K-" + merke
    assert post("/v1/parter", {"part_ref": ref, "navn": "Kapret"}, c2,
                h2)["part_id"] != ider["part"]
    for sti in LISTER2:
        tekst = klient.get(sti, cookies=c2).text.replace(ref, "")
        assert merke not in tekst and motpart not in tekst, sti
    assert merke not in klient.get(f"/v1/epost/meldinger?kilde={kilde_id}",
                                   cookies=c2).text

    # …OG HOS A ER ALT SOM FØR.
    etter = bilde()
    endret = [sti for sti in LISTER2 if etter[sti] != for_[sti]]
    assert not endret, endret
