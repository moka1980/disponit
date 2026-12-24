"""Porten for 287: maler — firmaets egne brev, med felt som fylles ut.

  1. En mal lagres med navn og tekst; feltene leses ut av {klammene}.
  2. Samme trykk to ganger er én mal. En endring gjelder en mal som finnes.
  3. Arkivert er ikke slettet: malen kan hentes fram igjen.
  4. Alle ansatte leser malene; bare den som kan bestille, skriver.
  5. Et annet firma verken ser eller rører dem.

MUTASJONER SOM DREPER DENNE: tell {Kunde} og {kunde} som to felt, la en
oppdiktet id bli en ny mal, la naboen arkivere, stryk linjeskiftene.
"""
import pathlib
import secrets
import uuid

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt
from .test_lovfrister_port import _idem, _kunde
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]


def test_feltene_leses_ut_av_klammene():
    from api.brevmaler import felt_i
    assert felt_i("Hei {kunde}!\nVi viser til {avtale nr} av {dato}.\n"
                  "Hilsen {firma}") == ["kunde", "avtale nr", "dato", "firma"]
    # Samme felt to ganger — og med stor bokstav — er ETT felt.
    assert felt_i("{Kunde} og {kunde} og {KUNDE}") == ["Kunde"]
    assert felt_i("{ææ-1_a}") == ["ææ-1_a"]
    # Ikke felt: tomme klammer, klammer med tegn, og for lange navn.
    assert felt_i("{} { } {a;b} {<b>} {" + "x" * 41 + "}") == []
    assert felt_i("Ingen felt her.") == []


@pg
def test_malene_hele_veien(klient, app):
    tenant, c, h = _kunde()

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    r0 = klient.get("/v1/brevmaler", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["maler"] == []
    assert r0.json()["sammendrag"] == {"maler": 0, "arkiverte": 0}

    tekst = ("Hei {kunde}!\n\n  Vi bekrefter oppdraget på {adresse}.\n"
             "Pris: {pris} kr.\n\nHilsen {firma}, {dato}")
    god = {"navn": "Bekreftelse på oppdrag", "tekst": tekst}
    for feil in ({**god, "navn": " "}, {**god, "tekst": " \n "},
                 {**god, "tekst": "x" * 20001}, {**god, "navn": "x" * 121},
                 {"navn": "Uten tekst"}, {**god, "mal_id": "ikke-en-id"}):
        assert post("/v1/brevmaler", feil).status_code == 400, feil
    # En id klienten fant på, blir ikke en ny mal.
    assert post("/v1/brevmaler",
                {**god, "mal_id": str(uuid.uuid4())}).status_code == 404
    assert klient.get("/v1/brevmaler", cookies=c).json()["maler"] == []

    nokkel = secrets.token_hex(16)
    r = post("/v1/brevmaler", god, idem=nokkel)
    assert r.status_code == 200, r.text
    mid = r.json()["mal_id"]
    assert r.json()["ny"] is True
    m = r.json()["maler"][0]
    # Linjeskift og innrykk står som hun skrev dem.
    assert (m["navn"], m["tekst"], m["arkivert"]) == (
        "Bekreftelse på oppdrag", tekst, False)
    assert m["felt"] == ["kunde", "adresse", "pris", "firma", "dato"]
    # SAMME TRYKK TO GANGER: én mal.
    r2 = post("/v1/brevmaler", god, idem=nokkel)
    assert (r2.json()["mal_id"], r2.json()["ny"]) == (mid, False)
    assert len(r2.json()["maler"]) == 1

    # ENDRING: samme mal, ny tekst — og feltene følger teksten.
    r = post("/v1/brevmaler", {"mal_id": mid, "navn": "Oppdragsbekreftelse",
                               "tekst": "Hei {kunde}.\r\nHilsen {firma}"})
    assert r.status_code == 200, r.text
    assert r.json()["ny"] is False
    m = r.json()["maler"][0]
    assert (m["mal_id"], m["navn"], m["tekst"], m["felt"]) == (
        mid, "Oppdragsbekreftelse", "Hei {kunde}.\nHilsen {firma}",
        ["kunde", "firma"])

    post("/v1/brevmaler", {"navn": "Attest", "tekst": "{navn} har jobbet "
                           "hos oss."})

    # EN ANSATT leser malene, men endrer ingenting.
    _b, ac, ah = _ansatt(tenant)
    ra = klient.get("/v1/brevmaler", cookies=ac)
    assert ra.status_code == 200, ra.text
    assert [x["navn"] for x in ra.json()["maler"]] == [
        "Attest", "Oppdragsbekreftelse"]
    assert post("/v1/brevmaler", god, ac, ah).status_code == 403
    assert post(f"/v1/brevmaler/{mid}/arkiver", {"arkivert": True},
                ac, ah).status_code == 403

    # ET ANNET FIRMA ser ingenting og rører ingenting.
    _nabo, c2, h2 = _kunde()
    assert klient.get("/v1/brevmaler", cookies=c2).json()["maler"] == []
    assert post(f"/v1/brevmaler/{mid}/arkiver", {"arkivert": True},
                c2, h2).status_code == 404
    assert post("/v1/brevmaler", {**god, "mal_id": mid},
                c2, h2).status_code == 404

    # ARKIVERT er ikke slettet: sist i lista, og kan hentes fram igjen.
    assert post(f"/v1/brevmaler/{mid}/arkiver",
                {"arkivert": "ja"}).status_code == 400
    r = post(f"/v1/brevmaler/{mid}/arkiver", {"arkivert": True})
    assert r.status_code == 200, r.text
    assert [(x["navn"], x["arkivert"]) for x in r.json()["maler"]] == [
        ("Attest", False), ("Oppdragsbekreftelse", True)]
    assert r.json()["sammendrag"] == {"maler": 1, "arkiverte": 1}
    r = post(f"/v1/brevmaler/{mid}/arkiver", {"arkivert": False})
    assert r.json()["sammendrag"] == {"maler": 2, "arkiverte": 0}


def test_tjenesten_er_koblet_i_katalogen_og_menyen():
    from api.tjenester import _EGNE
    assert "brevmaler" in _EGNE
    sql = (ROT / "platform/core/db/migrations/287_brevmaler.sql").read_text(encoding="utf-8")
    assert "VALUES ('brevmaler', false, false" in sql
    kart = (ROT / "platform/core/ui/static/js/sitekart.js").read_text(encoding="utf-8")
    assert '{ nokkel: "brevmaler", scope: "decisions:read" }' in kart
