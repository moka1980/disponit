"""Porten for 278: utestående — ubetalte fakturaer med varsel og
påminnelse.

  1. Brevet: en vennlig påminnelse uten gebyr og uten inkassotrussel, og
     et navn kan ikke lage et nytt hodefelt.
  2. Reglene for NÅR en faktura kan purres er de samme i flaten
     (`kan_purres`) og i basen (`utestaende_purr`).
  3. Formen: API-et tar ikke imot en faktura uten nummer, kunde, beløp
     eller forfall, og et fakturanummer finnes én gang per firma.
  4. Fakturaen er firmaets: et annet firma ser den ikke og kan ikke røre
     den. Adressen kommer aldri ut igjen — bare masken.
  5. INGENTING GÅR UT AV SEG SELV. «Send påminnelse» legger i kø;
     planarbeideren sender fra firmaets EGEN postboks, nøyaktig én gang.
     En usikker SMTP-feil prøves ALDRI på nytt; et nettverksbrudd blir
     stående i kø. En betalt faktura purres ikke.
  6. Høyst tre påminnelser, og minst sju døgn mellom dem.
  7. Varselet til firmaet: dagen etter forfall og etter fjorten dager —
     én gang hver, bare på dagtid, og ikke for en som er betalt.

MUTASJONER SOM DREPER DENNE: legg påminnelser i kø fra en sveip, purr en
faktura som er betalt, prøv igjen etter en usikker SMTP-feil, tell en
påminnelse som feilet, la et annet firma purre fakturaen, varsle to
ganger for samme forfall.
"""
import datetime
import json
import pathlib
import secrets

import pytest

from .test_api import (DSN, MIGRATOR_DSN, app, dekker,  # noqa: F401
                       klient, miljo)
from .test_kundetilbud_port import _postboks, rydd_postbokser  # noqa: F401
from .test_lovfrister_port import _idag, _idem, _klokka, _kunde
from .test_m6_inntak_port import _pa, pg_plan
from .test_plattform_http import pg

ROT = pathlib.Path(__file__).resolve().parents[3]
EPOST = "Kari.Hansen@Kunde.Example"


def _om(dager: int) -> str:
    return (_idag() + datetime.timedelta(days=dager)).isoformat()


def _faktura(**o):
    return {"fakturanr": "F-" + secrets.token_hex(3),
            "kunde_navn": "Kari Hansen", "kunde_epost": EPOST,
            "belop_ore": 1250000, "forfall": _om(-3), **o}


# ---------------------------------------------------------------------------
# 1. Brevet
# ---------------------------------------------------------------------------

def _f(**o):
    return {"fakturanr": "1042", "kunde_navn": "Kari Hansen",
            "belop_ore": 1250000, "forfall": datetime.date(2026, 12, 1),
            "purret_antall": 0, "avsender_navn": "Akme Rør AS",
            "signatur": "",
            "betalingsinfo": "Betal til konto 1234.56.78901.", **o}


def test_brevet_er_en_vennlig_paaminnelse_uten_gebyr_og_trusler():
    from plan import utestaende as u
    m = u.bygg("post@akme.example", "kari@kunde.example", _f())
    assert m["From"] == "Akme Rør AS <post@akme.example>"
    assert m["To"] == "kari@kunde.example"
    assert m["Subject"] == "Påminnelse: faktura 1042"
    tekst = m.get_content()
    assert tekst.startswith("Hei Kari Hansen,\n\n")
    assert "faktura 1042 på 12 500,00 kr, med forfall 01.12.2026" in tekst
    assert "Betal til konto 1234.56.78901." in tekst
    assert "Har dere alt betalt, kan dere se bort fra" in tekst
    assert tekst.rstrip().endswith("Vennlig hilsen\nAkme Rør AS")
    # INGEN GEBYR, RENTE ELLER INKASSO — i noen av påminnelsene.
    for n in (0, 1, 2):
        t = u.brevtekst(_f(purret_antall=n)).lower()
        for ord_ in ("gebyr", "rente", "inkasso", "rettslig", "namsmann"):
            assert ord_ not in t, (n, ord_)
    # Den andre sier at det er den andre.
    assert "Vi minner igjen om faktura 1042" in u.brevtekst(
        _f(purret_antall=1))
    # Uten betalingsinfo og med egen signatur.
    t = u.brevtekst(_f(betalingsinfo="", signatur="Mvh\nKari i Akme"))
    assert "konto" not in t and t.rstrip().endswith("Mvh\nKari i Akme")
    # ET NAVN ELLER NUMMER KAN IKKE LAGE ET NYTT HODEFELT.
    m = u.bygg("post@akme.example", "kari@kunde.example",
               _f(fakturanr="1\r\nBcc: tyv@x.example",
                  avsender_navn="Akme\r\nBcc: tyv@x.example"))
    assert m["Bcc"] is None and "\n" not in m["Subject"]
    assert "\n" not in m["From"]


# ---------------------------------------------------------------------------
# 2. Reglene for når det kan purres
# ---------------------------------------------------------------------------

def test_flaten_og_basen_har_samme_regler_for_paaminnelsen():
    from api import utestaende as u
    naa = datetime.datetime(2026, 12, 20, 10, 0,
                            tzinfo=datetime.timezone.utc)

    def f(**o):
        return {"status": "apen", "forfall": "2026-12-10",
                "kunde_maske": "k****@x.no", "i_ko": False,
                "purret_antall": 0, "sist_purret_ts": None, **o}
    assert u.kan_purres(f(), naa, True) is None
    assert u.kan_purres(f(status="betalt"), naa, True) == "ikke_apen"
    # Forfallsdagen selv er ikke forfalt.
    assert u.kan_purres(f(forfall="2026-12-20"), naa, True) == "ikke_forfalt"
    assert u.kan_purres(f(forfall="2026-12-19"), naa, True) is None
    assert u.kan_purres(f(kunde_maske=None), naa, True) == "ingen_adresse"
    assert u.kan_purres(f(i_ko=True), naa, True) == "i_ko"
    assert u.kan_purres(f(purret_antall=3), naa, True) == "maks"
    seks = (naa - datetime.timedelta(days=6)).isoformat()
    atte = (naa - datetime.timedelta(days=8)).isoformat()
    assert u.kan_purres(f(purret_antall=1, sist_purret_ts=seks), naa,
                        True) == "nylig"
    assert u.kan_purres(f(purret_antall=1, sist_purret_ts=atte), naa,
                        True) is None
    assert u.kan_purres(f(), naa, False) == "ingen_postboks"
    # Tallene i basen er de samme som i flaten.
    sql = (ROT / "platform/core/db/migrations/278_utestaende.sql").read_text(
        encoding="utf-8")
    assert f"v.purret_antall >= {u.MAKS_PURRINGER}" in sql
    assert f"interval '{u.DOGN_MELLOM} days'" in sql


# ---------------------------------------------------------------------------
# 3–6. Hele veien
# ---------------------------------------------------------------------------

def _sql(tenant, sql, param=()):
    from db.pg import koble, sett_kontekst
    m = koble(MIGRATOR_DSN)
    try:
        sett_kontekst(m, tenant, "sys", "utestaendetest")
        rader = m.execute(sql, param)
        ut = rader.fetchall() if rader.description else None
        m.commit()
        return ut
    finally:
        m.close()


def _runde(app, sender):
    from plan.utestaende import kjor_en_runde
    pa = _pa()
    try:
        return kjor_en_runde(app.tjeneste, pa, sender=sender)
    finally:
        pa.close()


@pg
@pg_plan
@dekker("utestaende_ulovlig_tilstand", "utestaende_finnes")
def test_fakturaen_hele_veien_fra_innlegging_til_paaminnelse(
        klient, app, rydd_postbokser):
    from plan.epost_imap import ImapForbigaende
    tenant, c, h = _kunde()
    rydd_postbokser.append(tenant)

    def post(sti, kropp, kake=c, hode=h):
        return klient.post(sti, cookies=kake, headers=_idem(hode), json=kropp)

    def faktura(fid):
        d = klient.get("/v1/utestaende", cookies=c).json()
        return next(x for x in d["fakturaer"] if x["faktura_id"] == fid)

    # TOMT, og flaten får vite at det ikke finnes en postboks å sende fra.
    r0 = klient.get("/v1/utestaende", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["fakturaer"] == [] and r0.json()["postboks"] is None
    assert r0.json()["sammendrag"] == {"apne": 0, "forfalte": 0,
                                       "sum_apne_ore": 0,
                                       "sum_forfalt_ore": 0}
    assert "faktura 1042" in r0.json()["eksempel"]

    # FORMEN.
    for feil in (_faktura(fakturanr=" "), _faktura(kunde_navn=""),
                 _faktura(belop_ore=0), _faktura(belop_ore=12.5),
                 _faktura(belop_ore="1000"), _faktura(forfall="i går"),
                 _faktura(forfall="1900-01-01"),
                 _faktura(kunde_epost="ikke en adresse"),
                 _faktura(merknad="x" * 501),
                 _faktura(faktura_id="ikke-en-id")):
        assert post("/v1/utestaende", feil).status_code == 400, feil

    # EN FAKTURA, forfalt for tre dager siden.
    ny = _faktura()
    r = post("/v1/utestaende", ny)
    assert r.status_code == 200, r.text
    fid = r.json()["faktura_id"]
    assert r.json()["ny"] is True
    f = r.json()["fakturaer"][0]
    assert (f["status"], f["belop_ore"], f["dager_forfalt"],
            f["purret_antall"]) == ("apen", 1250000, 3, 0)
    # ADRESSEN KOMMER ALDRI UT IGJEN.
    assert f["kunde_maske"] == "k****@kunde.example"
    assert EPOST.lower() not in r.text.lower()
    assert r.json()["sammendrag"] == {
        "apne": 1, "forfalte": 1, "sum_apne_ore": 1250000,
        "sum_forfalt_ore": 1250000}
    # Uten postboks sier flaten hvorfor knappen mangler.
    assert f["purring_sperret"] == "ingen_postboks"

    # SAMME NUMMER ÉN GANG TIL er ikke en faktura til.
    r = post("/v1/utestaende", {**ny, "belop_ore": 1})
    assert (r.status_code, r.json()["feil"]) == (409, "utestaende_finnes")
    # EN ID KLIENTEN FANT PÅ, blir ikke en ny faktura.
    r = post("/v1/utestaende", _faktura(
        faktura_id="00000000-0000-4000-8000-000000000001"))
    assert r.status_code == 404, r.text
    assert len(klient.get("/v1/utestaende",
                          cookies=c).json()["fakturaer"]) == 1

    # RETTES uten at adressen skrives på nytt.
    r = post("/v1/utestaende", {**ny, "faktura_id": fid, "kunde_epost": None,
                                "merknad": "Lovet å betale fredag"})
    assert r.status_code == 200 and r.json()["ny"] is False, r.text
    assert faktura(fid)["merknad"] == "Lovet å betale fredag"
    assert faktura(fid)["kunde_maske"] == "k****@kunde.example"

    # EN SOM IKKE ER FORFALT, og en uten adresse.
    r = post("/v1/utestaende", _faktura(forfall=_om(0)))
    ikke_forfalt = r.json()["faktura_id"]
    r = post("/v1/utestaende", _faktura(forfall=_om(-2), kunde_epost=None))
    uten_adresse = r.json()["faktura_id"]
    assert faktura(ikke_forfalt)["purring_sperret"] == "ikke_forfalt"
    assert faktura(uten_adresse)["purring_sperret"] == "ingen_adresse"
    assert faktura(uten_adresse)["kunde_maske"] is None
    for x in (ikke_forfalt, uten_adresse):
        r = post(f"/v1/utestaende/{x}/purr", {})
        assert (r.status_code, r.json()["feil"]) == (
            409, "utestaende_ulovlig_tilstand"), r.text

    # ET ANNET FIRMA ser den ikke og kan ikke røre den.
    nabo, c2, h2 = _kunde()
    assert klient.get("/v1/utestaende", cookies=c2).json()["fakturaer"] == []
    for sti, kropp in ((f"/v1/utestaende/{fid}/purr", {}),
                       (f"/v1/utestaende/{fid}/status", {"status": "betalt"}),
                       (f"/v1/utestaende/{fid}/slett", {})):
        assert post(sti, kropp, c2, h2).status_code == 404, sti
    assert post("/v1/utestaende", {**_faktura(), "faktura_id": fid},
                c2, h2).status_code == 404
    assert faktura(fid)["status"] == "apen"

    # UTEN POSTBOKS: trykket legges i kø, og sendingen feiler med grunn.
    sendt = []

    def sender(tjeneste, bruker, passord, melding):
        sendt.append((bruker, melding))
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 200
    assert faktura(fid)["i_ko"] is True
    _runde(app, sender)
    f = faktura(fid)
    assert (f["i_ko"], f["feil_grunn"], f["purret_antall"]) == (
        False, "ingen_postboks", 0)
    assert sendt == []

    # MED POSTBOKS: ett trykk, ett brev — også når hun trykker to ganger.
    adresse = _postboks(tenant)
    d = klient.get("/v1/utestaende", cookies=c).json()
    assert d["postboks"] == adresse
    assert faktura(fid)["purring_sperret"] is None
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 200
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 200
    assert faktura(fid)["purring_sperret"] == "i_ko"
    # Et nettverksbrudd: ingenting gikk, den står i kø.
    def brudd(*a):
        raise ImapForbigaende("ingen forbindelse")
    _runde(app, brudd)
    assert faktura(fid)["i_ko"] is True
    _runde(app, sender)
    _runde(app, sender)
    assert len(sendt) == 1
    bruker, m = sendt[0]
    assert bruker == adresse and m["To"] == EPOST
    assert m["Subject"] == f"Påminnelse: faktura {ny['fakturanr']}"
    assert "12 500,00 kr" in m.get_content()
    f = faktura(fid)
    assert (f["i_ko"], f["feil_grunn"], f["purret_antall"]) == (
        False, None, 1)
    assert f["sist_purret_ts"] and f["purring_sperret"] == "nylig"

    # IKKE TO SAMME UKE.
    r = post(f"/v1/utestaende/{fid}/purr", {})
    assert (r.status_code, r.json()["feil"]) == (
        409, "utestaende_ulovlig_tilstand")
    # EN FAKTURA KUNDEN HAR FÅTT BREV OM, kan ikke slettes.
    assert post(f"/v1/utestaende/{fid}/slett", {}).status_code == 409

    def uke_senere():
        _sql(tenant, "UPDATE utestaende_faktura SET sist_purret_ts ="
                     " sist_purret_ts - interval '8 days'"
                     " WHERE tenant=%s AND faktura_id=%s", (tenant, fid))

    # OPPSETTET står i brevet, og den andre sier at den er den andre.
    r = post("/v1/utestaende/oppsett", {
        "avsender_navn": "Akme Rør AS", "signatur": "Mvh\nKari",
        "betalingsinfo": "Betal til konto 1234.56.78901."})
    assert r.status_code == 200, r.text
    assert "Betal til konto 1234.56.78901." in r.json()["eksempel"]
    for galt in ({"avsender_navn": "x" * 121}, {"signatur": 5},
                 {"betalingsinfo": "x" * 301}):
        assert post("/v1/utestaende/oppsett", galt).status_code == 400, galt
    uke_senere()
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 200
    _runde(app, sender)
    assert len(sendt) == 2
    assert sendt[1][1]["From"] == f"Akme Rør AS <{adresse}>"
    tekst = sendt[1][1].get_content()
    assert "Vi minner igjen om faktura" in tekst
    assert "Betal til konto 1234.56.78901." in tekst
    assert tekst.rstrip().endswith("Mvh\nKari")

    # EN USIKKER SMTP-FEIL prøves aldri på nytt, og teller ikke.
    uke_senere()
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 200

    def usikker(*a):
        raise RuntimeError("forbindelsen røk midt i DATA")
    _runde(app, usikker)
    _runde(app, sender)
    assert len(sendt) == 2
    f = faktura(fid)
    assert (f["i_ko"], f["feil_grunn"], f["purret_antall"]) == (
        False, "smtp_usikker", 2)

    # DEN TREDJE ER DEN SISTE.
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 200
    _runde(app, sender)
    assert len(sendt) == 3 and faktura(fid)["purret_antall"] == 3
    uke_senere()
    assert faktura(fid)["purring_sperret"] == "maks"
    assert post(f"/v1/utestaende/{fid}/purr", {}).status_code == 409

    # BETALT MENS PÅMINNELSEN STO I KØ: den går ikke.
    r = post("/v1/utestaende", _faktura(forfall=_om(-10)))
    ko = r.json()["faktura_id"]
    assert post(f"/v1/utestaende/{ko}/purr", {}).status_code == 200
    for galt in ({"status": "sendt"}, {"status": "betalt", "dato": "i går"},
                 {"status": "betalt", "dato": _om(2)}):
        assert post(f"/v1/utestaende/{ko}/status", galt).status_code == 400
    r = post(f"/v1/utestaende/{ko}/status", {"status": "betalt",
                                             "dato": _om(-1)})
    assert r.status_code == 200, r.text
    _runde(app, sender)
    assert len(sendt) == 3
    f = faktura(ko)
    assert (f["status"], f["betalt_dato"], f["i_ko"], f["purret_antall"],
            f["dager_forfalt"]) == ("betalt", _om(-1), False, 0, 0)
    # En betalt faktura kan verken purres eller rettes — men angres.
    assert post(f"/v1/utestaende/{ko}/purr", {}).status_code == 409
    assert post("/v1/utestaende", {**_faktura(), "faktura_id": ko}
                ).status_code == 409
    assert post(f"/v1/utestaende/{ko}/status",
                {"status": "apen"}).status_code == 200
    assert faktura(ko)["status"] == "apen"
    # AVSKREVET teller ikke som utestående; SLETT tar den som aldri ble
    # purret.
    assert post(f"/v1/utestaende/{fid}/status",
                {"status": "avskrevet"}).status_code == 200
    assert post(f"/v1/utestaende/{ko}/slett", {}).status_code == 200
    d = klient.get("/v1/utestaende", cookies=c).json()
    assert ko not in [x["faktura_id"] for x in d["fakturaer"]]
    assert d["sammendrag"]["apne"] == 2
    # De åpne står først.
    assert [x["status"] for x in d["fakturaer"]][-1] == "avskrevet"
    # KØEN LEGGES BARE AV ET MENNESKE: hver rad har en bruker bak seg.
    assert all(r[0].startswith("bruker:") for r in _sql(
        tenant, "SELECT koet_av FROM utestaende_sending WHERE tenant=%s",
        (tenant,)))
    # Naboen har fortsatt ingenting.
    assert klient.get("/v1/utestaende", cookies=c2).json()["fakturaer"] == []
    assert nabo != tenant


# ---------------------------------------------------------------------------
# 7. Varselet til firmaet
# ---------------------------------------------------------------------------

def _varsler(tenant):
    return _sql(tenant,
                "SELECT b.sub, v.ressurs_id, v.hendelse, v.tekstnokkel,"
                "       v.parametre::text, v.epost_status"
                "  FROM varsel v JOIN brukeridentitet b"
                "    ON b.bruker_id = v.bruker_id"
                " WHERE v.tenant = %s AND v.art = 'faktura_forfalt'"
                " ORDER BY v.id", (tenant,))


@pg
def test_forfalt_faktura_varsler_administratoren_en_gang_per_steg(klient,
                                                                  app):
    from drift import evidensreaper

    from .test_outbox_bestilling import _reaperkobling
    tenant, c, h = _kunde()
    nabo, c2, h2 = _kunde()

    def ny(c_, h_, **o):
        r = klient.post("/v1/utestaende", cookies=c_, headers=_idem(h_),
                        json=_faktura(**o))
        assert r.status_code == 200, r.text
        return r.json()["faktura_id"]

    i_gaar = ny(c, h, fakturanr="A-1", forfall=_om(-1), kunde_epost=None)
    # DISSE SKAL IKKE VARSLES: ikke forfalt, betalt, og en som ble lagt inn
    # lenge etter forfall (mellom de to vinduene).
    ny(c, h, fakturanr="A-2", forfall=_om(0))
    betalt = ny(c, h, fakturanr="A-3", forfall=_om(-2))
    assert klient.post(f"/v1/utestaende/{betalt}/status", cookies=c,
                       headers=_idem(h),
                       json={"status": "betalt"}).status_code == 200
    ny(c, h, fakturanr="A-4", forfall=_om(-10))
    # To uker over: det andre varselet.
    to_uker = ny(c, h, fakturanr="A-5", forfall=_om(-14))
    nabofaktura = ny(c2, h2, fakturanr="N-1", forfall=_om(-3))

    rp, _rolle = _reaperkobling()
    try:
        # Om natten: ingenting.
        res = evidensreaper.kjor(rp, faktura_naa=_klokka(3))
        assert not res.fakturavarsel_feilet, (
            "timerrollen har EXECUTE — en nekt her er et rettighetshull")
        assert _varsler(tenant) == []
        res = evidensreaper.kjor(rp, faktura_naa=_klokka(12))
        assert not res.fakturavarsel_feilet and res.fakturavarsel >= 3
        # Fem minutter senere: samme tilstand, ingen nye.
        evidensreaper.kjor(rp, faktura_naa=_klokka(12)
                           + datetime.timedelta(minutes=5))
    finally:
        rp.close()

    v = _varsler(tenant)
    assert sorted((x[0], x[1], x[2], x[3]) for x in v) == sorted([
        (f"{tenant}-admin", f"faktura:{i_gaar}", _om(-1),
         "varsel.faktura_forfalt"),
        (f"{tenant}-admin", f"faktura:{to_uker}", _om(-14) + ":14",
         "varsel.faktura_forfalt_14")]), v
    forste = next(x for x in v if x[1] == f"faktura:{i_gaar}")
    assert json.loads(forste[4]) == {
        "fakturanr": "A-1", "kunde": "Kari Hansen", "belop": "12500,00",
        "forfall": (_idag() - datetime.timedelta(days=1)).strftime(
            "%d.%m.%Y")}
    assert forste[5] == "koet"
    assert [(x[0], x[1]) for x in _varsler(nabo)] == [
        (f"{nabo}-admin", f"faktura:{nabofaktura}")]
    # VARSELET LEGGER INGENTING I KØ til kunden.
    assert _sql(tenant, "SELECT count(*) FROM utestaende_sending"
                        " WHERE tenant=%s", (tenant,)) == [(0,)]
    # Hun ser det under Varsler, med tekst på begge språk.
    mine = [x for x in klient.get("/v1/varsel", cookies=c).json()["varsler"]
            if x["art"] == "faktura_forfalt"]
    assert len(mine) == 2
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json").read_text(
            encoding="utf-8"))
        for nokkel in ("varsel.faktura_forfalt", "varsel.faktura_forfalt_14"):
            for n in ("{fakturanr}", "{kunde}", "{belop}", "{forfall}"):
                assert n in tekster[nokkel], (sprak, nokkel, n)


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    from api import tjenester
    assert "utestaende" in tjenester.KATALOG
    assert tjenester.PREFIKS["utestaende"] == {"utestaende"}
    for sprak in ("nb", "en"):
        tekster = json.loads((ROT / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.utestaende", "ui.start.utestaende",
                  "ui.utestaende.sperret.maks"):
            assert n in tekster, (sprak, n)
    # Hver grunn planarbeideren kan kvittere med, har en setning.
    from api.utestaende import FEILGRUNNER
    nb = json.loads((ROT / "locales/nb.json").read_text(encoding="utf-8"))
    for g in FEILGRUNNER:
        assert f"ui.utestaende.feil.{g}" in nb, g
