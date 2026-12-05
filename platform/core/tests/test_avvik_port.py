"""Avvik (274) — kundens side oppå HMS- og avviksmottaket (M-53).

Registerets egne dommer (anonymitet som tilstand, oppbevaring, frosne
rader, sveipens funn) er prøvd i `test_m53_hms.py`. Denne porten prøver
det som er NYTT:

  * en vanlig ANSATT (`leser`) kan melde — og kan ikke lese registeret,
  * mottaket slås på med ett kall, og bare av administrator,
  * et anonymt avvik bærer verken navn eller aktør noe sted, heller ikke
    i varselet lederen får,
  * lederen får ETT varsel per avvik, og ikke om sin egen navngitte
    melding.

MUTASJONER SOM DREPER DISSE: send `bid` som aktør også når meldingen er
anonym, ta `avvik:meld` fra `leser`, la `GET /v1/hms` gå på
`avvik:meld`, ta `p_ikke_bruker` ut av varselspørringen, ta `avvik` ut
av `PREFIKS["hms"]`.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import secrets

import pytest

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_lovfrister_port import _kunde
from .test_m37 import _sett_kontekst

ROT = pathlib.Path(__file__).resolve().parents[3]
pg = pytest.mark.skipif(not (DSN and MIGRATOR_DSN),
                        reason="krever DSN og MIGRATOR_DSN")

I_DAG = datetime.date.today().isoformat()
TEKST = "Stigen gled på vått gulv da jeg hentet rør fra øverste hylle."


def _ny(h):
    """Samme økt, ny Idempotency-Key — hvert kall er sin egen handling."""
    return {**h, "Idempotency-Key": secrets.token_hex(16)}


def _ansatt(tenant, rolle="leser"):
    """En ansatt i firmaet `tenant`, med en ekte browserøkt."""
    from api import sesjon as sesjonmodul
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "avvik")
        bid = m.execute(
            "INSERT INTO brukeridentitet (issuer, sub) VALUES (%s,%s)"
            " RETURNING bruker_id",
            ("https://idp.example",
             f"{tenant}-{rolle}-{secrets.token_hex(3)}")).fetchone()[0]
        m.execute("INSERT INTO brukermedlemskap (tenant,bruker_id,roller)"
                  " VALUES (%s,%s,ARRAY[%s])", (tenant, bid, rolle))
        ver = m.execute("SELECT authz_version FROM brukermedlemskap"
                        " WHERE tenant=%s AND bruker_id=%s",
                        (tenant, bid)).fetchone()[0]
        cookie, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        m.execute(
            "INSERT INTO brukersesjon (sesjon_id_hash, tenant, bruker_id,"
            " authz_snapshot, csrf_hash, utloper) VALUES"
            " (%s,%s,%s,%s,%s, now() + interval '2 hours')",
            (sesjonmodul._hash(cookie), tenant, bid, ver,
             sesjonmodul._hash(csrf)))
        m.commit()
    finally:
        m.close()
    return bid, {sesjonmodul.C_SESJON: cookie}, {
        "x-disponit-csrf": csrf, "Idempotency-Key": secrets.token_hex(16)}


def _varsler(tenant):
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        _sett_kontekst(m, tenant)
        rader = m.execute(
            "SELECT bruker_id, tekstnokkel, parametre::text, ressurs_id"
            "  FROM varsel WHERE tenant=%s AND art='avvik_meldt'"
            " ORDER BY id", (tenant,)).fetchall()
        m.rollback()
    finally:
        m.close()
    return rader


def _meld(klient, c, h, **over):
    kropp = {"avvikstype": "naerulykke", "beskrivelse": TEKST,
             "sted": "Lageret", "hendelsesdato": I_DAG, "anonym": True}
    kropp.update(over)
    return klient.post("/v1/avvik", json=kropp, cookies=c, headers=_ny(h))


@pg
def test_tjenesten_og_scopet_staar_der_de_skal(klient, app):
    from api import tjenester
    from api.autorisasjon import ROLLE_TIL_SCOPES
    assert tjenester.PREFIKS["avvik"] == frozenset({"avvik"})
    assert tjenester.PREFIKS["hms"] == frozenset({"hms", "avvik"})
    assert "avvik" in tjenester.KATALOG
    # Hver ansatt kan melde; regnskapsføreren utenfra kan ikke.
    for rolle in ("leser", "sikkerhet", "admin", "godkjenner",
                  "policyforvalter"):
        assert "avvik:meld" in ROLLE_TIL_SCOPES[rolle], rolle
    assert "avvik:meld" not in ROLLE_TIL_SCOPES["regnskapsforer"]

    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        rad = m.execute("SELECT klar, standard FROM plattform_tjeneste"
                        " WHERE nokkel='avvik'").fetchone()
    finally:
        m.close()
    assert rad == (True, True)

    tenant, c, h = _kunde()
    assert "avvik" in klient.get("/v1/sesjon", cookies=c).json()["tjenester"]
    # Et nytt firma har ikke slått på mottaket.
    r = klient.get("/v1/avvik", cookies=c)
    assert r.status_code == 200 and r.json()["klar"] is False
    # Firmaet følger med til hodet på utskriften — eller er `null` når
    # firmaet ikke har et registrert navn. Aldri et annet firmas.
    assert "firma" in r.json()
    assert r.json()["firma"] is None or set(r.json()["firma"]) == {
        "navn", "orgnummer"}


@pg
def test_mottaket_slaas_paa_av_administrator_med_ett_kall(klient, app):
    tenant, c, h = _kunde()
    _bid, ac, ah = _ansatt(tenant)
    oppsett = {"oppbevaring_aar": 5, "tiltaksfrist_dogn": 14}

    # FØR: registeret tar ikke imot noe, og sier det som en 400.
    r = _meld(klient, ac, ah)
    assert r.status_code == 400, r.text
    # En ansatt kan ikke slå det på.
    r = klient.post("/v1/avvik/oppsett", json=oppsett, cookies=ac,
                    headers=_ny(ah))
    assert r.status_code == 403, r.text
    assert klient.get("/v1/avvik", cookies=ac).json()["klar"] is False

    r = klient.post("/v1/avvik/oppsett", json=oppsett, cookies=c,
                    headers=_ny(h))
    assert r.status_code == 200, r.text
    assert r.json()["klar"] is True and r.json()["endret"] is True
    assert klient.get("/v1/avvik", cookies=ac).json()["klar"] is True
    bilde = klient.get("/v1/hms", cookies=c).json()
    assert bilde["sammendrag"]["oppbevaring_maks_dogn"] == 5 * 365
    assert bilde["sammendrag"]["tiltaksfrist_dogn"] == 14
    assert sorted(x["avvikstype"] for x in bilde["regelverk"]
                  if x["gyldig_naa"]) == sorted(
        ["naerulykke", "personskade", "sykdom", "materiell",
         "psykososialt", "varsel"])

    # ET NYTT TRYKK ENDRER INGENTING — heller ikke med andre tall.
    r = klient.post("/v1/avvik/oppsett",
                    json={"oppbevaring_aar": 10, "tiltaksfrist_dogn": 7},
                    cookies=c, headers=_ny(h))
    assert r.status_code == 200 and r.json()["endret"] is False
    etter = klient.get("/v1/hms", cookies=c).json()
    assert etter["sammendrag"]["oppbevaring_maks_dogn"] == 5 * 365
    assert len(etter["regelverk"]) == 6

    # Tallene har grenser.
    for feil in ({"oppbevaring_aar": 0, "tiltaksfrist_dogn": 14},
                 {"oppbevaring_aar": 5}, {"oppbevaring_aar": "5",
                                          "tiltaksfrist_dogn": 14}):
        t2, c2, h2 = _kunde()
        r = klient.post("/v1/avvik/oppsett", json=feil, cookies=c2,
                        headers=_ny(h2))
        assert r.status_code == 400, (feil, r.text)


@pg
def test_anonymt_avvik_baerer_ikke_melderen_noe_sted(klient, app):
    tenant, c, h = _kunde()
    admin = klient.get("/v1/sesjon", cookies=c).json()["bruker_id"]
    ansatt, ac, ah = _ansatt(tenant)
    assert klient.post("/v1/avvik/oppsett",
                       json={"oppbevaring_aar": 5, "tiltaksfrist_dogn": 14},
                       cookies=c, headers=_ny(h)).status_code == 200

    # ANONYMITET ER EN TILSTAND: et navn som følger med, er en feil.
    r = _meld(klient, ac, ah, melder_navn="Ola Hansen")
    assert r.status_code == 400, r.text
    # …og en navngitt melding uten navn er det også.
    assert _meld(klient, ac, ah, anonym=False).status_code == 400

    r = _meld(klient, ac, ah, avvikstype="psykososialt", sted="Kontoret")
    assert r.status_code == 200, r.text
    aid = r.json()["avvik_id"]
    assert r.json()["anonym"] is True

    # DEN ANSATTE KAN IKKE LESE REGISTERET — heller ikke sitt eget avvik.
    assert klient.get("/v1/hms", cookies=ac).status_code == 403
    assert klient.get("/v1/hms/avvik", cookies=ac).status_code == 403

    # Lederen ser avviket, uten navn.
    avvik = klient.get("/v1/hms", cookies=c).json()["avvik"]
    assert [(a["avvik_id"], a["melderform"], a["melder_navn"], a["status"])
            for a in avvik] == [(aid, "anonym", None, "apen")]

    # VARSELET: ett, til administratoren, med type og sted — og ikke noe
    # som peker på den som meldte.
    varsler = _varsler(tenant)
    assert [(v[0], v[1], v[3]) for v in varsler] == [
        (admin, "varsel.avvik_meldt", f"avvik:{aid}")]
    assert json.loads(varsler[0][2]) == {"type": "Arbeidsmiljø",
                                         "sted": "Kontoret"}
    assert ansatt not in varsler[0][2]

    # REVISJONSLOGGEN ER APPEND-ONLY: et navn som lekker inn der, kan
    # aldri fjernes. Ingen rad for dette firmaet bærer den ansatte.
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        _sett_kontekst(m, tenant)
        rader = m.execute(
            "SELECT handling, aktor FROM revisjonslogg WHERE tenant=%s",
            (tenant,)).fetchall()
        m.rollback()
    finally:
        m.close()
    assert ("avvik_meldt", None) in rader, rader
    assert all(r[1] != ansatt for r in rader), rader

    # SAMME NØKKEL, SAMME AVVIK: et dobbelttrykk gir ikke to meldinger.
    hode = _ny(ah)
    kropp = {"avvikstype": "materiell", "beskrivelse": TEKST,
             "sted": "Verkstedet", "hendelsesdato": I_DAG, "anonym": True}
    en = klient.post("/v1/avvik", json=kropp, cookies=ac, headers=hode)
    to = klient.post("/v1/avvik", json=kropp, cookies=ac, headers=hode)
    assert en.status_code == 200 and to.status_code == 200
    assert en.json()["avvik_id"] == to.json()["avvik_id"]
    assert len(klient.get("/v1/hms", cookies=c).json()["avvik"]) == 2
    assert len(_varsler(tenant)) == 2


@pg
def test_navngitt_avvik_og_behandlingen_hele_veien(klient, app):
    tenant, c, h = _kunde()
    admin = klient.get("/v1/sesjon", cookies=c).json()["bruker_id"]
    _ansatt_id, ac, ah = _ansatt(tenant)
    assert klient.post("/v1/avvik/oppsett",
                       json={"oppbevaring_aar": 3, "tiltaksfrist_dogn": 7},
                       cookies=c, headers=_ny(h)).status_code == 200

    r = _meld(klient, ac, ah, anonym=False, melder_navn="Ola Hansen")
    assert r.status_code == 200, r.text
    aid = r.json()["avvik_id"]
    avvik = klient.get("/v1/hms", cookies=c).json()["avvik"]
    assert [(a["melderform"], a["melder_navn"]) for a in avvik] == [
        ("navngitt", "Ola Hansen")]
    assert [v[0] for v in _varsler(tenant)] == [admin]

    # LEDEREN MELDER SELV, navngitt: hun varsles ikke om sin egen melding.
    r = _meld(klient, c, h, anonym=False, melder_navn="Kari Olsen",
              sted="Byggeplassen")
    assert r.status_code == 200, r.text
    assert len(_varsler(tenant)) == 1
    # …men melder hun ANONYMT, varsles hun som alle andre ledere: et
    # varsel som uteble hos akkurat én, ville pekt på henne.
    assert _meld(klient, c, h, sted="Bilen").status_code == 200
    assert len(_varsler(tenant)) == 2

    # BEHANDLINGEN går gjennom registerets egen dør, og den ansatte kan
    # ikke bruke den.
    tiltak = {"beskrivelse": "Gulvet er tørket, og det er lagt sklimatte.",
              "lukker": True, "utfort_dato": I_DAG}
    r = klient.post(f"/v1/hms/avvik/{aid}/tiltak", json=tiltak, cookies=ac,
                    headers=_ny(ah))
    assert r.status_code == 403, r.text
    r = klient.post(f"/v1/hms/avvik/{aid}/tiltak", json=tiltak, cookies=c,
                    headers=_ny(h))
    assert r.status_code == 200, r.text
    etter = {a["avvik_id"]: a for a in
             klient.get("/v1/hms", cookies=c).json()["avvik"]}
    assert etter[aid]["status"] == "behandlet"
    assert etter[aid]["antall_tiltak"] == 1
    liste = klient.get(f"/v1/hms/avvik/{aid}/tiltak", cookies=c).json()
    assert [x["beskrivelse"] for x in liste["tiltak"]] == [
        tiltak["beskrivelse"]]


def test_tekstene_finnes_paa_begge_spraak():
    nb = json.loads((ROT / "locales/nb.json").read_text(encoding="utf-8"))
    en = json.loads((ROT / "locales/en.json").read_text(encoding="utf-8"))
    for sprak in (nb, en):
        assert sprak["ui.avvik.tittel"] == sprak["ui.nav.avvik"]
        for n in ("{type}", "{sted}"):
            assert n in sprak["varsel.avvik_meldt"]
        # Teksten lover ikke mer enn koden holder: den sier hva som
        # LAGRES, ikke at ingen noen gang kan finne ut hvem som meldte.
        assert "Disponit" not in sprak["ui.avvik.anonym_hjelp"]
    assert {k for k in nb if k.startswith("ui.avvik.")} == {
        k for k in en if k.startswith("ui.avvik.")}
