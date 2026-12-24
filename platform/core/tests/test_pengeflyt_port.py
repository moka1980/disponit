"""Porten for 288: likviditet — hva som kommer inn og går ut.

  1. Uke for uke regnes av saldoen, firmaets egne poster og fakturaene i
     Utestående på forfallsdatoen.
  2. Forfalte fakturaer regnes IKKE inn — de vises for seg.
  3. Det som er før i dag, ligger alt i saldoen og telles ikke.
  4. Bare administratoren ser tallene; et annet firma ser ingenting.

MUTASJONER SOM DREPER DENNE: regn forfalte fakturaer som penger inn, tell
en månedlig post én gang, la uke 1 begynne på mandag, la en ansatt lese
saldoen, la naboen slette en post.
"""
import datetime
import pathlib
import secrets

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt
from .test_lovfrister_port import _idag, _idem, _kunde
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]
D = datetime.date


def _post(retning, tekst, kr, dato, gjentas="engang", til=None):
    return {"retning": retning, "tekst": tekst, "belop_ore": kr * 100,
            "dato": dato, "gjentas": gjentas, "til_dato": til}


def test_forekomstene_av_en_post():
    from api.pengeflyt import forekomster
    fra, til = D(2027, 1, 6), D(2027, 3, 28)
    assert forekomster(_post("ut", "x", 1, D(2027, 1, 15)), fra, til) == [
        D(2027, 1, 15)]
    # Før vinduet, og etter: ingenting.
    assert forekomster(_post("ut", "x", 1, D(2027, 1, 5)), fra, til) == []
    assert forekomster(_post("ut", "x", 1, D(2027, 3, 29)), fra, til) == []
    # Månedlig fra den 31.: siste dag i de korte månedene.
    assert forekomster(_post("ut", "x", 1, D(2026, 10, 31), "maanedlig"),
                       fra, til) == [D(2027, 1, 31), D(2027, 2, 28)]
    # Ukentlig, med en siste dato.
    assert forekomster(_post("ut", "x", 1, D(2027, 1, 1), "ukentlig",
                             D(2027, 1, 22)), fra, til) == [
        D(2027, 1, 8), D(2027, 1, 15), D(2027, 1, 22)]


def test_uke_for_uke_regnes_av_saldo_poster_og_fakturaer():
    from api.pengeflyt import uke_for_uke
    idag = D(2027, 1, 6)                      # en onsdag
    poster = [_post("ut", "Lønn", 60000, D(2026, 12, 15), "maanedlig"),
              _post("ut", "Husleie", 15000, D(2027, 1, 1), "maanedlig"),
              _post("inn", "Tilskudd", 20000, D(2027, 1, 20)),
              # Før i dag: ligger alt i saldoen.
              _post("ut", "Gammel regning", 99999, D(2027, 1, 5))]
    fakturaer = [
        {"fakturanr": "101", "kunde_navn": "Hansen", "belop_ore": 3000000,
         "forfall": D(2027, 1, 8)},
        # Forfalt i går: regnes ikke inn.
        {"fakturanr": "99", "kunde_navn": "Treg AS", "belop_ore": 5000000,
         "forfall": D(2027, 1, 5)},
        # Etter de åtte ukene: ikke med.
        {"fakturanr": "150", "kunde_navn": "Sen", "belop_ore": 100,
         "forfall": D(2027, 6, 1)}]
    p = uke_for_uke(idag, 4000000, poster, fakturaer)
    u = p["uker"]
    assert len(u) == 8
    # Uke 1 er fra i dag til søndag; resten mandag–søndag.
    assert (u[0]["fra"], u[0]["til"]) == ("2027-01-06", "2027-01-10")
    assert (u[1]["fra"], u[1]["til"]) == ("2027-01-11", "2027-01-17")
    assert u[7]["til"] == "2027-02-28"
    assert [(x["inn_ore"] // 100, x["ut_ore"] // 100, x["saldo_ore"] // 100)
            for x in u[:5]] == [
        (30000, 0, 70000),          # faktura 101
        (0, 60000, 10000),          # lønn 15/1
        (20000, 0, 30000),          # tilskudd
        (0, 0, 30000),
        (0, 15000, 15000)]          # husleie 1/2
    assert [x["tekst"] for x in u[0]["linjer"]] == ["Faktura 101 – Hansen"]
    assert u[0]["linjer"][0]["kilde"] == "faktura"
    # Lønna 15/2 tar den under null: det er uka siden peker på.
    assert [x["saldo_ore"] // 100 for x in u[5:]] == [15000, -45000, -45000]
    assert p["laveste"] == {"saldo_ore": -4500000, "uke_fra": "2027-02-15"}
    assert p["under_null_fra"] == "2027-02-15"
    # Uten lønna holder det hele veien.
    assert uke_for_uke(idag, 4000000, poster[1:],
                       fakturaer)["under_null_fra"] is None
    assert p["forfalt"] == {"antall": 1, "sum_ore": 5000000}
    # Med mindre på konto går den under null i lønnsuka.
    p = uke_for_uke(idag, 2000000, poster, fakturaer)
    assert p["under_null_fra"] == "2027-01-11"
    assert p["laveste"]["saldo_ore"] == -6500000


@pg
def test_likviditeten_hele_veien(klient, app):
    tenant, c, h = _kunde()
    idag = _idag()
    d = datetime.timedelta

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    r0 = klient.get("/v1/pengeflyt", cookies=c)
    assert r0.status_code == 200, r0.text
    assert (r0.json()["saldo"], r0.json()["plan"], r0.json()["poster"]) == (
        None, None, [])
    assert r0.json()["sammendrag"] == {
        "har_saldo": False, "poster": 0, "laveste_ore": None,
        "under_null": False}

    for galt in ({"saldo_ore": "mye"}, {"saldo_ore": 1.5}, {"saldo_ore": True},
                 {}, {"saldo_ore": 10 ** 14}):
        assert post("/v1/pengeflyt/saldo", galt).status_code == 400, galt
    r = post("/v1/pengeflyt/saldo", {"saldo_ore": 5000000})
    assert r.status_code == 200, r.text
    assert r.json()["saldo"] == {"saldo_ore": 5000000,
                                 "dato": idag.isoformat(),
                                 "dogn_gammel": 0, "gammel": False}
    assert len(r.json()["plan"]["uker"]) == 8
    assert r.json()["plan"]["uker"][7]["saldo_ore"] == 5000000

    god = {"retning": "ut", "tekst": "Lønn", "belop_ore": 6000000,
           "dato": (idag + d(days=10)).isoformat(), "gjentas": "maanedlig"}
    for feil in ({**god, "retning": "bort"}, {**god, "tekst": " "},
                 {**god, "belop_ore": 0}, {**god, "belop_ore": "6000"},
                 {**god, "dato": "snart"}, {**god, "gjentas": "daglig"},
                 {**god, "dato": (idag + d(days=2000)).isoformat()},
                 # «Til og med» før første dato, og på en engangspost.
                 {**god, "til_dato": (idag + d(days=5)).isoformat()},
                 {**god, "gjentas": "engang",
                  "til_dato": (idag + d(days=40)).isoformat()}):
        assert post("/v1/pengeflyt", feil).status_code == 400, feil
    assert klient.get("/v1/pengeflyt", cookies=c).json()["poster"] == []

    nokkel = secrets.token_hex(16)
    r = post("/v1/pengeflyt", god, idem=nokkel)
    assert r.status_code == 200, r.text
    pid = r.json()["post_id"]
    assert r.json()["ny"] is True
    r2 = post("/v1/pengeflyt", god, idem=nokkel)
    assert (r2.json()["post_id"], r2.json()["ny"]) == (pid, False)
    assert len(r2.json()["poster"]) == 1
    p = r2.json()["plan"]
    # Lønna to ganger på åtte uker: 50 000 − 120 000.
    assert p["uker"][7]["saldo_ore"] == 5000000 - 2 * 6000000
    assert p["under_null_fra"] is not None
    assert r2.json()["sammendrag"]["under_null"] is True

    # EN FAKTURA I UTESTÅENDE kommer inn på forfallsdatoen; en forfalt
    # gjør det ikke.
    for nr, navn, dager in (("101", "Hansen", 3), ("99", "Treg AS", -4)):
        rf = post("/v1/utestaende", {
            "fakturanr": nr, "kunde_navn": navn, "belop_ore": 8000000,
            "forfall": (idag + d(days=dager)).isoformat()})
        assert rf.status_code == 200, rf.text
    r = klient.get("/v1/pengeflyt", cookies=c)
    p = r.json()["plan"]
    assert r.json()["fakturaer_lest"] is True
    assert p["forfalt"] == {"antall": 1, "sum_ore": 8000000}
    assert p["uker"][7]["saldo_ore"] == 5000000 + 8000000 - 2 * 6000000
    fakturalinjer = [x for u in p["uker"] for x in u["linjer"]
                     if x["kilde"] == "faktura"]
    assert [x["tekst"] for x in fakturalinjer] == ["Faktura 101 – Hansen"]

    # EN ENGANGSPOST SOM ER PASSERT står på lista, merket, og teller ikke.
    r = post("/v1/pengeflyt", {"retning": "ut", "tekst": "Gammel regning",
                               "belop_ore": 100000,
                               "dato": (idag - d(days=3)).isoformat()})
    assert r.status_code == 200, r.text
    gammel = next(x for x in r.json()["poster"]
                  if x["tekst"] == "Gammel regning")
    assert (gammel["passert"], gammel["gjentas"]) == (True, "engang")
    assert r.json()["plan"]["uker"][7]["saldo_ore"] == \
        5000000 + 8000000 - 2 * 6000000

    # EN ANSATT ser ikke tallene. ET ANNET FIRMA ser ingenting og rører
    # ingenting.
    _b, ac, _ah = _ansatt(tenant)
    assert klient.get("/v1/pengeflyt", cookies=ac).status_code == 403
    _nabo, c2, h2 = _kunde()
    assert klient.get("/v1/pengeflyt", cookies=c2).json()["saldo"] is None
    assert post(f"/v1/pengeflyt/{pid}/slett", {}, c2, h2).status_code == 404

    # TA BORT lønna: saldoen holder igjen.
    r = post(f"/v1/pengeflyt/{pid}/slett", {})
    assert r.status_code == 200, r.text
    assert [x["tekst"] for x in r.json()["poster"]] == ["Gammel regning"]
    assert r.json()["plan"]["under_null_fra"] is None
    assert post(f"/v1/pengeflyt/{pid}/slett", {}).status_code == 404
    # Saldoen kan være under null (kassekreditt).
    r = post("/v1/pengeflyt/saldo", {"saldo_ore": -2500000})
    assert r.json()["saldo"]["saldo_ore"] == -2500000


def test_tjenesten_er_koblet_i_katalogen_og_menyen():
    from api.tjenester import _EGNE
    assert "pengeflyt" in _EGNE
    sql = (ROT / "platform/core/db/migrations/288_pengeflyt.sql").read_text(encoding="utf-8")
    assert "VALUES ('pengeflyt', false, false" in sql
    kart = (ROT / "platform/core/ui/static/js/sitekart.js").read_text(encoding="utf-8")
    assert '{ nokkel: "pengeflyt", scope: "security:read" }' in kart
