"""Porten for 279: personvernforespørsler — kundens enkle side oppå M-30.

  1. En forespørsel føres inn med tre felt; fristen er registerets (én
     måned), og eieren er den som førte den inn.
  2. Fristen står i Frister (M-21) — UTEN navnet på den som spør — og
     følger forespørselen: kvittert ut når den besvares, bortfalt når den
     avslås, flyttet når den forlenges.
  3. Forlengelsen er lovens: to måneder til, én gang, mot en begrunnelse.
  4. Bare administratoren ser lista; en ansatt gjør det ikke, og et annet
     firma verken ser eller rører forespørselen.
  5. Samme trykk to ganger er én forespørsel.

MUTASJONER SOM DREPER DENNE: legg navnet i fristens tittel, la fristen stå
åpen etter svaret, la en leser se lista, la et annet firma svare, regn
fristen i API-et.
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
NAVN = "Kari Hansen-" + secrets.token_hex(3)


def _om(dager: int) -> str:
    return (_idag() + datetime.timedelta(days=dager)).isoformat()


def _frister(tenant):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "gdprtest")
        return m.execute(
            "SELECT tittel, status, (frist_ts AT TIME ZONE 'Europe/Oslo')"
            "::date::text, kilde, gjentakelse FROM plikt WHERE tenant=%s"
            " ORDER BY frist_ts", (tenant,)).fetchall()
    finally:
        m.rollback()
        m.close()


def _mnd(dato: str, n: int) -> str:
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        return m.execute("SELECT (%s::date + make_interval(months => %s))"
                         "::date::text", (dato, n)).fetchone()[0]
    finally:
        m.close()


@pg
def test_forespoerselen_hele_veien_med_fristen_i_frister(klient, app):
    tenant, c, h = _kunde()

    def post(sti, kropp, kake=c, hode=h, idem=None):
        hoder = _idem(hode)
        if idem:
            hoder["Idempotency-Key"] = idem
        return klient.post(sti, cookies=kake, headers=hoder, json=kropp)

    def sak(sid):
        return next(s for s in klient.get(
            "/v1/gdpr", cookies=c).json()["saker"] if s["sak_id"] == sid)

    r0 = klient.get("/v1/gdpr", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["saker"] == []
    assert r0.json()["sammendrag"] == {"apne": 0, "over_fristen": 0}

    # FORMEN.
    god = {"type": "innsyn", "hvem": NAVN, "mottatt": _om(-5)}
    for feil in ({**god, "type": "alt"}, {**god, "hvem": " "},
                 {**god, "hvem": "x" * 201}, {**god, "mottatt": ""},
                 {**god, "mottatt": "i går"}):
        assert post("/v1/gdpr", feil).status_code == 400, feil
    # En dato fram i tid er registerets dom.
    assert post("/v1/gdpr", {**god, "mottatt": _om(1)}).status_code == 409

    # FØRT INN. Samme trykk to ganger er én forespørsel.
    nokkel = secrets.token_hex(16)
    r = post("/v1/gdpr", god, idem=nokkel)
    assert r.status_code == 200, r.text
    sid = r.json()["sak_id"]
    assert (r.json()["ny"], r.json()["paaminnelse"]) == (True, True)
    r2 = post("/v1/gdpr", god, idem=nokkel)
    assert r2.status_code == 200, r2.text
    assert (r2.json()["sak_id"], r2.json()["ny"]) == (sid, False)
    s = sak(sid)
    frist = _mnd(_om(-5), 1)
    assert (s["type"], s["hvem"], s["mottatt"], s["frist"], s["status"],
            s["forlenget"]) == ("innsyn", NAVN, _om(-5), frist, "apen",
                                False)
    assert s["dogn_til_frist"] == (datetime.date.fromisoformat(frist)
                                   - _idag()).days
    assert klient.get("/v1/gdpr", cookies=c).json()["sammendrag"] == {
        "apne": 1, "over_fristen": 0}

    # FRISTEN STÅR I FRISTER — uten navnet.
    f = _frister(tenant)
    assert f == [("Svar på forespørsel om innsyn i personopplysninger",
                  "apen", frist, "Personvernforordningen art. 12",
                  "engang")], f
    assert NAVN not in json.dumps(f)
    assert NAVN not in klient.get("/v1/lovfrister", cookies=c).text

    # EN ANSATT ser ikke lista, og kan ikke føre inn på andres vegne.
    _bid, ac, ah = _ansatt(tenant)
    assert klient.get("/v1/gdpr", cookies=ac).status_code == 403
    assert post("/v1/gdpr", god, ac, ah).status_code == 403
    # ET ANNET FIRMA ser den ikke og kan ikke røre den.
    nabo, c2, h2 = _kunde()
    assert klient.get("/v1/gdpr", cookies=c2).json()["saker"] == []
    for sti, kropp in ((f"/v1/gdpr/{sid}/svar", {"svar": "Kapret"}),
                       (f"/v1/gdpr/{sid}/avslaa", {"begrunnelse": "Kapret"}),
                       (f"/v1/gdpr/{sid}/forleng", {"begrunnelse": "Kapret"})):
        assert post(sti, kropp, c2, h2).status_code == 404, sti
    assert sak(sid)["status"] == "apen" and _frister(nabo) == []

    # FORLENGELSEN: to måneder til, mot en begrunnelse, én gang.
    assert post(f"/v1/gdpr/{sid}/forleng",
                {"begrunnelse": " "}).status_code == 400
    r = post(f"/v1/gdpr/{sid}/forleng",
             {"begrunnelse": "Opplysningene ligger i tre systemer."})
    assert r.status_code == 200, r.text
    ny_frist = _mnd(_om(-5), 3)
    assert (r.json()["frist"], r.json()["paaminnelse"]) == (ny_frist, True)
    s = sak(sid)
    assert (s["frist"], s["forlenget"], s["forlengelse_begrunnelse"]) == (
        ny_frist, True, "Opplysningene ligger i tre systemer.")
    assert post(f"/v1/gdpr/{sid}/forleng",
                {"begrunnelse": "En gang til."}).status_code == 409
    assert [(x[1], x[2]) for x in _frister(tenant)] == [
        ("bortfalt", frist), ("apen", ny_frist)]

    # SVARET: skrevet, og fristen er kvittert ut.
    assert post(f"/v1/gdpr/{sid}/svar", {"svar": ""}).status_code == 400
    r = post(f"/v1/gdpr/{sid}/svar",
             {"svar": "Sendte kopi av kundekortet på e-post."})
    assert r.status_code == 200, r.text
    s = sak(sid)
    assert (s["status"], s["svar"], s["lukket"]) == (
        "besvart", "Sendte kopi av kundekortet på e-post.",
        _idag().isoformat())
    assert [x[1] for x in _frister(tenant)] == ["bortfalt", "lukket"]
    # En besvart forespørsel kan ikke besvares, avslås eller forlenges.
    for sti, kropp in ((f"/v1/gdpr/{sid}/svar", {"svar": "Igjen"}),
                       (f"/v1/gdpr/{sid}/avslaa", {"begrunnelse": "Nei"}),
                       (f"/v1/gdpr/{sid}/forleng", {"begrunnelse": "Mer"})):
        assert post(sti, kropp).status_code == 409, sti

    # AVSLAGET krever en begrunnelse, og fristen faller bort.
    r = post("/v1/gdpr", {"type": "sletting", "hvem": "Kunde 1042",
                          "mottatt": _om(0)})
    sid2 = r.json()["sak_id"]
    assert post(f"/v1/gdpr/{sid2}/avslaa", {}).status_code == 400
    r = post(f"/v1/gdpr/{sid2}/avslaa", {
        "begrunnelse": "Bokføringsloven krever at fakturaene beholdes."})
    assert r.status_code == 200, r.text
    s = sak(sid2)
    assert (s["status"], s["svar"]) == (
        "avvist", "Bokføringsloven krever at fakturaene beholdes.")
    assert sorted(x[1] for x in _frister(tenant)) == [
        "bortfalt", "bortfalt", "lukket"]
    assert r.json()["sammendrag"] == {"apne": 0, "over_fristen": 0}

    # OVER FRISTEN teller for seg.
    r = post("/v1/gdpr", {"type": "retting", "hvem": "Per",
                          "mottatt": _om(-40)})
    assert r.status_code == 200, r.text
    assert r.json()["sammendrag"] == {"apne": 1, "over_fristen": 1}
    assert sak(r.json()["sak_id"])["dogn_til_frist"] < 0


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    from api import gdpr, tjenester
    from api.personvern import RETTIGHETER
    assert "gdpr" in tjenester.KATALOG
    assert tjenester.PREFIKS["gdpr"] == {"gdpr"}
    # Den enkle siden åpner IKKE fagregisterets API.
    assert tjenester.PREFIKS["personvern"] == {"personvern"}
    assert set(gdpr.FRISTTITTEL) == set(RETTIGHETER)
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.gdpr", "ui.start.gdpr"):
            assert n in tekster, (sprak, n)
        for r in RETTIGHETER:
            assert f"ui.gdpr.type.{r}" in tekster, (sprak, r)
            assert f"ui.gdpr.typevalg.{r}" in tekster, (sprak, r)
