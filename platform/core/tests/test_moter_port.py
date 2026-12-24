"""Porten for 286: møter og referat — hvem gjør hva innen når.

  1. Et referat lagres med oppgavene i ett kall; samme trykk to ganger er
     ett referat og ett sett frister.
  2. Oppgaver MED frist står i Frister (M-21) og kvitteres ut når de er
     gjort; oppgaver uten frist står bare på lista.
  3. Alle ansatte leser referatene; bare den som kan bestille, skriver.
  4. Et annet firma verken ser referatene eller rører oppgavene.

MUTASJONER SOM DREPER DENNE: legg fristene inn to ganger, gi frist til en
oppgave uten dato, la naboen krysse av, la et tomt møte lagres, la
møtedatoen ligge fram i tid.
"""
import datetime
import pathlib
import secrets

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt
from .test_lovfrister_port import _idag, _idem, _kunde
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]


def _frister(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "motertest")
        return m.execute(
            "SELECT tittel, status, (frist_ts AT TIME ZONE 'Europe/Oslo')"
            "::date::text FROM plikt WHERE tenant=%s"
            " ORDER BY frist_ts, tittel", (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
def test_referatet_hele_veien_med_oppgavene_i_frister(klient, app):
    tenant, c, h = _kunde()
    idag = _idag()
    d = datetime.timedelta

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    r0 = klient.get("/v1/moter", cookies=c)
    assert r0.status_code == 200, r0.text
    assert (r0.json()["moter"], r0.json()["apne"]) == ([], [])
    assert r0.json()["sammendrag"] == {"moter": 0, "apne": 0,
                                       "over_fristen": 0}

    god = {"dato": idag.isoformat(), "tittel": "Mandagsmøte",
           "deltakere": "Kari, Ola og Per",
           "referat": "Vi tar Storgata 12.\nTilbudet sendes denne uka.",
           "oppgaver": [
               {"hva": "Sende tilbud til Storgata 12", "hvem": "Kari",
                "frist": (idag + d(days=3)).isoformat()},
               {"hva": "Bestille stillas", "hvem": "Ola",
                "frist": (idag - d(days=2)).isoformat()},
               {"hva": "Rydde lageret"}]}
    for feil in ({**god, "tittel": " "}, {**god, "dato": "i går"},
                 {**god, "dato": (idag + d(days=5)).isoformat()},
                 {**god, "oppgaver": [{"hvem": "Kari"}]},
                 {**god, "oppgaver": [{"hva": "x", "frist": "snart"}]},
                 {**god, "oppgaver": [{"hva": "x"}] * 51},
                 {**god, "oppgaver": "ingen"},
                 # Verken referat eller oppgaver: ingenting å lagre.
                 {"dato": idag.isoformat(), "tittel": "Tomt møte"}):
        assert post("/v1/moter", feil).status_code == 400, feil
    assert klient.get("/v1/moter", cookies=c).json()["moter"] == []

    nokkel = secrets.token_hex(16)
    r = post("/v1/moter", god, idem=nokkel)
    assert r.status_code == 200, r.text
    mid = r.json()["mote_id"]
    assert (r.json()["ny"], r.json()["paaminnelse"]) == (True, True)
    m = r.json()["moter"][0]
    assert (m["dato"], m["tittel"], m["deltakere"], m["referat"]) == (
        god["dato"], "Mandagsmøte", "Kari, Ola og Per", god["referat"])
    assert [(o["nr"], o["hva"], o["hvem"], o["frist"], o["ferdig_dato"],
             o["dogn_til_frist"]) for o in m["oppgaver"]] == [
        (1, "Sende tilbud til Storgata 12", "Kari",
         (idag + d(days=3)).isoformat(), None, 3),
        (2, "Bestille stillas", "Ola", (idag - d(days=2)).isoformat(),
         None, -2),
        (3, "Rydde lageret", "", None, None, None)]
    # DET SOM GJENSTÅR: nærmeste frist øverst, uten frist sist.
    assert [(o["nr"], o["mote"], o["mote_id"])
            for o in r.json()["apne"]] == [
        (2, "Mandagsmøte", mid), (1, "Mandagsmøte", mid),
        (3, "Mandagsmøte", mid)]
    assert r.json()["sammendrag"] == {"moter": 1, "apne": 3,
                                      "over_fristen": 1}
    # FRISTER: bare de to med dato — og hvem står i tittelen.
    forventet = [
        ("Bestille stillas – Ola", "apen", (idag - d(days=2)).isoformat()),
        ("Sende tilbud til Storgata 12 – Kari", "apen",
         (idag + d(days=3)).isoformat())]
    assert _frister(tenant) == forventet

    # SAMME TRYKK TO GANGER: ett referat, ett sett frister.
    r2 = post("/v1/moter", god, idem=nokkel)
    assert (r2.status_code, r2.json()["mote_id"], r2.json()["ny"]) == (
        200, mid, False)
    assert len(r2.json()["moter"]) == 1
    assert _frister(tenant) == forventet

    # EN ANSATT leser referatet, men skriver ikke og krysser ikke av.
    _b, ac, ah = _ansatt(tenant)
    ra = klient.get("/v1/moter", cookies=ac)
    assert ra.status_code == 200, ra.text
    assert ra.json()["moter"][0]["tittel"] == "Mandagsmøte"
    assert post("/v1/moter", god, ac, ah).status_code == 403
    assert post(f"/v1/moter/{mid}/oppgave", {"nr": 1, "ferdig": True},
                ac, ah).status_code == 403

    # ET ANNET FIRMA ser ingenting og kan ikke krysse av.
    _nabo, c2, h2 = _kunde()
    assert klient.get("/v1/moter", cookies=c2).json()["moter"] == []
    assert post(f"/v1/moter/{mid}/oppgave", {"nr": 1, "ferdig": True},
                c2, h2).status_code == 404

    # GJORT: oppgaven får dato, og fristen i Frister kvitteres ut.
    for galt in ({"nr": 0, "ferdig": True}, {"nr": "1", "ferdig": True},
                 {"nr": 1, "ferdig": "ja"}):
        assert post(f"/v1/moter/{mid}/oppgave",
                    galt).status_code == 400, galt
    assert post(f"/v1/moter/{mid}/oppgave",
                {"nr": 9, "ferdig": True}).status_code == 404
    r = post(f"/v1/moter/{mid}/oppgave", {"nr": 2, "ferdig": True})
    assert r.status_code == 200, r.text
    o2 = r.json()["moter"][0]["oppgaver"][1]
    assert (o2["ferdig_dato"], o2["dogn_til_frist"]) == (
        idag.isoformat(), None)
    assert [o["nr"] for o in r.json()["apne"]] == [1, 3]
    assert r.json()["sammendrag"] == {"moter": 1, "apne": 2,
                                      "over_fristen": 0}
    assert [(t, s) for t, s, _ in _frister(tenant)] == [
        ("Bestille stillas – Ola", "lukket"),
        ("Sende tilbud til Storgata 12 – Kari", "apen")]
    # ANGRE: oppgaven står åpen på lista igjen.
    r = post(f"/v1/moter/{mid}/oppgave", {"nr": 2, "ferdig": False})
    assert r.status_code == 200, r.text
    assert [o["nr"] for o in r.json()["apne"]] == [2, 1, 3]
    # En oppgave uten frist krysses av uten at Frister er i veien.
    r = post(f"/v1/moter/{mid}/oppgave", {"nr": 3, "ferdig": True})
    assert r.status_code == 200, r.text
    assert [o["nr"] for o in r.json()["apne"]] == [2, 1]

    # ET REFERAT UTEN OPPGAVER er også et referat; nyeste møte øverst.
    r = post("/v1/moter", {"dato": (idag - d(days=1)).isoformat(),
                           "tittel": "Byggemøte", "referat": "Alt i rute."})
    assert r.status_code == 200, r.text
    assert [(x["tittel"], len(x["oppgaver"])) for x in r.json()["moter"]] == [
        ("Mandagsmøte", 3), ("Byggemøte", 0)]
    # ...og bare oppgaver, uten referat.
    r = post("/v1/moter", {"dato": idag.isoformat(), "tittel": "Kort prat",
                           "oppgaver": [{"hva": "Ringe elektriker"}]})
    assert r.status_code == 200, r.text
    assert r.json()["sammendrag"]["moter"] == 3


def test_tjenesten_er_koblet_i_katalogen_og_menyen():
    from api.tjenester import _EGNE
    assert "moter" in _EGNE
    sql = (ROT / "platform/core/db/migrations/286_moter.sql").read_text(encoding="utf-8")
    assert "VALUES ('moter', false, false" in sql
    kart = (ROT / "platform/core/ui/static/js/sitekart.js").read_text(encoding="utf-8")
    assert '{ nokkel: "moter", scope: "decisions:read" }' in kart
