"""Porten for 281: jobber — kundens enkle side oppå prosjektregisteret.

  1. En jobb er kunde, hva den er, avtalt pris, frist og milepæler. Brukt
     mot avtalt er registerets tall.
  2. Jobbens frist og hver milepæl står i Frister (M-21), og følger
     jobben: kvittert ut når milepælen er ferdig, bortfalt når den tas ut
     av planen eller jobben avsluttes.
  3. En milepæl kan ikke merkes ferdig uten at det står hva som ble gjort.
  4. Jobbene er firmaets: en ansatt uten innsyn i økonomien ser dem ikke,
     og et annet firma verken ser eller rører dem.
  5. Samme trykk to ganger er én jobb og én timeføring.

MUTASJONER SOM DREPER DENNE: la fristen stå åpen etter at milepælen er
ferdig, legg to frister for samme milepæl, la naboen føre timer, før
timene to ganger på et dobbelttrykk.
"""
import datetime
import json
import pathlib
import secrets

from .test_api import DSN, MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_avvik_port import _ansatt
from .test_lovfrister_port import _idag, _idem, _kunde
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]


def _om(dager: int) -> str:
    return (_idag() + datetime.timedelta(days=dager)).isoformat()


def _frister(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "jobbertest")
        return m.execute(
            "SELECT tittel, status, (frist_ts AT TIME ZONE 'Europe/Oslo')"
            "::date::text FROM plikt WHERE tenant=%s"
            " ORDER BY frist_ts, tittel", (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


@pg
def test_jobben_hele_veien_med_fristene_i_frister(klient, app):
    tenant, c, h = _kunde()

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    def jobb(jid):
        return next(j for j in klient.get(
            "/v1/jobber", cookies=c).json()["jobber"] if j["jobb_id"] == jid)

    r0 = klient.get("/v1/jobber", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["jobber"] == []
    assert r0.json()["sammendrag"] == {"aktive": 0, "over_fristen": 0,
                                       "over_pris": 0}

    # FORMEN.
    god = {"kunde": "Kari Hansen", "navn": "Nytt bad, Storgata 4",
           "avtalt_ore": 6000000, "frist": _om(30),
           "milepaeler": [{"navn": "Riving ferdig", "frist": _om(5)},
                          {"navn": "Rørlegger ferdig", "frist": _om(15)}]}
    for feil in ({**god, "kunde": " "}, {**god, "navn": ""},
                 {**god, "avtalt_ore": -1}, {**god, "avtalt_ore": 60.5},
                 {**god, "frist": ""}, {**god, "frist": "snart"},
                 {**god, "milepaeler": "to"},
                 {**god, "milepaeler": [{"navn": "Uten frist"}]},
                 {**god, "milepaeler": [{"navn": "Lik", "frist": _om(5)},
                                        {"navn": "Lik", "frist": _om(5)}]}):
        assert post("/v1/jobber", feil).status_code in (400, 409), feil
    assert klient.get("/v1/jobber", cookies=c).json()["jobber"] == []

    # EN JOBB MED TO MILEPÆLER. Samme trykk to ganger er én jobb.
    nokkel = secrets.token_hex(16)
    r = post("/v1/jobber", god, idem=nokkel)
    assert r.status_code == 200, r.text
    jid = r.json()["jobb_id"]
    assert (r.json()["ny"], r.json()["paaminnelse"]) == (True, True)
    r2 = post("/v1/jobber", god, idem=nokkel)
    assert (r2.status_code, r2.json()["jobb_id"], r2.json()["ny"]) == (
        200, jid, False), r2.text
    j = jobb(jid)
    assert (j["kunde"], j["navn"], j["avtalt_ore"], j["brukt_ore"],
            j["minutter"], j["frist"], j["dogn_til_frist"], j["aktiv"]) == (
        "Kari Hansen", "Nytt bad, Storgata 4", 6000000, 0, 0, _om(30), 30,
        True)
    assert [(m["nr"], m["navn"], m["frist"], m["ferdig"],
             m["dogn_over_frist"]) for m in j["milepaeler"]] == [
        (1, "Riving ferdig", _om(5), None, -5),
        (2, "Rørlegger ferdig", _om(15), None, -15)]
    # FRISTENE STÅR I FRISTER: to milepæler og jobben selv — én av hver.
    assert _frister(tenant) == [
        ("Riving ferdig – Nytt bad, Storgata 4", "apen", _om(5)),
        ("Rørlegger ferdig – Nytt bad, Storgata 4", "apen", _om(15)),
        ("Ferdig: Nytt bad, Storgata 4 (Kari Hansen)", "apen", _om(30))]

    # EN ANSATT uten innsyn i økonomien ser ikke jobbene.
    _bid, ac, ah = _ansatt(tenant)
    assert klient.get("/v1/jobber", cookies=ac).status_code == 403
    assert post("/v1/jobber", god, ac, ah).status_code == 403
    # ET ANNET FIRMA ser dem ikke og kan ikke røre dem.
    nabo, c2, h2 = _kunde()
    assert klient.get("/v1/jobber", cookies=c2).json()["jobber"] == []
    for sti, kropp in (
            (f"/v1/jobber/{jid}/arbeid", {"dato": _om(0), "minutter": 60,
                                          "kostnad_ore": 1, "hva": "Kapret"}),
            (f"/v1/jobber/{jid}/milepael", {"nr": 1, "hva": "Kapret"}),
            (f"/v1/jobber/{jid}/milepaeler",
             {"milepaeler": [{"navn": "Kapret", "frist": _om(3)}]}),
            (f"/v1/jobber/{jid}/ferdig", {"merknad": "Kapret"})):
        assert post(sti, kropp, c2, h2).status_code in (404, 409), sti
    assert jobb(jid)["aktiv"] is True and _frister(nabo) == []
    assert len(_frister(tenant)) == 3

    # TIMER OG KOSTNAD. Brukt er registerets tall; samme trykk to ganger
    # er én føring.
    for feil in ({"dato": _om(0), "minutter": 0, "kostnad_ore": 0,
                  "hva": "x"},
                 {"dato": _om(0), "minutter": 90.5, "kostnad_ore": 0,
                  "hva": "x"},
                 {"dato": _om(0), "minutter": 90, "kostnad_ore": 0,
                  "hva": " "},
                 {"dato": "i går", "minutter": 90, "kostnad_ore": 0,
                  "hva": "x"}):
        assert post(f"/v1/jobber/{jid}/arbeid",
                    feil).status_code in (400, 409), feil
    nokkel = secrets.token_hex(16)
    arbeid = {"dato": _om(0), "minutter": 450, "kostnad_ore": 4200000,
              "hva": "Riving og bortkjøring"}
    r = post(f"/v1/jobber/{jid}/arbeid", arbeid, idem=nokkel)
    assert r.status_code == 200 and r.json()["ny"] is True, r.text
    r = post(f"/v1/jobber/{jid}/arbeid", arbeid, idem=nokkel)
    assert r.status_code == 200 and r.json()["ny"] is False, r.text
    j = jobb(jid)
    assert (j["brukt_ore"], j["minutter"]) == (4200000, 450)
    assert r.json()["sammendrag"] == {"aktive": 1, "over_fristen": 0,
                                      "over_pris": 0}
    r = post(f"/v1/jobber/{jid}/arbeid", {
        "dato": _om(0), "minutter": 60, "kostnad_ore": 2000000,
        "hva": "Ekstra rørarbeid"})
    assert r.json()["sammendrag"]["over_pris"] == 1

    # EN MILEPÆL ER FERDIG — med hva som ble gjort. Fristen kvitteres ut.
    assert post(f"/v1/jobber/{jid}/milepael",
                {"nr": 1, "hva": " "}).status_code == 400
    assert post(f"/v1/jobber/{jid}/milepael",
                {"nr": 9, "hva": "Finnes ikke"}).status_code in (400, 404,
                                                                409)
    r = post(f"/v1/jobber/{jid}/milepael",
             {"nr": 1, "hva": "Alt revet, bilder sendt kunden."})
    assert r.status_code == 200, r.text
    m1 = jobb(jid)["milepaeler"][0]
    assert m1["ferdig"] is not None and (m1["hva"], m1["dogn_over_frist"]) \
        == ("Alt revet, bilder sendt kunden.", None)
    assert [x[1] for x in _frister(tenant)] == ["lukket", "apen", "apen"]

    # MILEPÆLENE SKRIVES PÅ NYTT: den ferdige står, den gamle fristen
    # faller bort, og de nye legges inn.
    r = post(f"/v1/jobber/{jid}/milepaeler", {"milepaeler": [
        {"navn": "Rørlegger ferdig", "frist": _om(18)},
        {"navn": "Flislegging ferdig", "frist": _om(25)}]})
    assert r.status_code == 200 and r.json()["paaminnelse"] is True, r.text
    assert [(m["navn"], m["frist"], bool(m["ferdig"]))
            for m in jobb(jid)["milepaeler"]] == [
        ("Riving ferdig", _om(5), True),
        ("Rørlegger ferdig", _om(18), False),
        ("Flislegging ferdig", _om(25), False)]
    assert _frister(tenant) == [
        ("Riving ferdig – Nytt bad, Storgata 4", "lukket", _om(5)),
        ("Rørlegger ferdig – Nytt bad, Storgata 4", "bortfalt", _om(15)),
        ("Rørlegger ferdig – Nytt bad, Storgata 4", "apen", _om(18)),
        ("Flislegging ferdig – Nytt bad, Storgata 4", "apen", _om(25)),
        ("Ferdig: Nytt bad, Storgata 4 (Kari Hansen)", "apen", _om(30))]
    assert post(f"/v1/jobber/{jid}/milepaeler",
                {"milepaeler": []}).status_code == 400

    # JOBBEN ER FERDIG: fristen kvitteres ut, og det som sto igjen,
    # faller bort.
    assert post(f"/v1/jobber/{jid}/ferdig", {"merknad": ""}).status_code == 400
    r = post(f"/v1/jobber/{jid}/ferdig",
             {"merknad": "Overlevert og godkjent av kunden."})
    assert r.status_code == 200, r.text
    assert jobb(jid)["aktiv"] is False
    assert r.json()["sammendrag"] == {"aktive": 0, "over_fristen": 0,
                                      "over_pris": 0}
    assert sorted(x[1] for x in _frister(tenant)) == [
        "bortfalt", "bortfalt", "bortfalt", "lukket", "lukket"]
    # En avsluttet jobb tar ikke imot mer.
    assert post(f"/v1/jobber/{jid}/arbeid", arbeid).status_code in (400, 409)
    # Et trykk til på «ferdig» er registerets stille ja — og rører ingen
    # frist.
    foer = _frister(tenant)
    assert post(f"/v1/jobber/{jid}/ferdig",
                {"merknad": "Igjen"}).status_code == 200
    assert _frister(tenant) == foer and jobb(jid)["aktiv"] is False

    # UTEN PRIS OG MILEPÆLER går også: bare fristen i Frister.
    r = post("/v1/jobber", {"kunde": "Per", "navn": "Befaring",
                            "avtalt_ore": 0, "frist": _om(3)})
    assert r.status_code == 200 and r.json()["paaminnelse"] is True, r.text
    assert jobb(r.json()["jobb_id"])["milepaeler"] == []
    assert [x for x in _frister(tenant) if x[1] == "apen"] == [
        ("Ferdig: Befaring (Per)", "apen", _om(3))]


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    from api import tjenester
    assert "jobber" in tjenester.KATALOG
    assert tjenester.PREFIKS["jobber"] == {"jobber"}
    # Den enkle siden åpner IKKE fagregisterets API.
    assert tjenester.PREFIKS["prosjekt"] == {"prosjekt"}
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.jobber", "ui.start.jobber",
                  "ui.start.aktive_jobber", "ui.start.ingen_aktive_jobber"):
            assert n in tekster, (sprak, n)
