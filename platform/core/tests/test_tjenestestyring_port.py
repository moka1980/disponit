"""Porten for 256: tjenestestyringen — kunden ser bare det firmaet har.

  1. Katalogen er plattformeierens. En tjeneste blir ikke klar uten svar
     på «hvorfor skal kunden betale for dette?».
  2. SPERREN STÅR I SERVEREN: en kunde når ikke API-et bak en tjeneste
     firmaet ikke har — heller ikke med adressen.
  3. Et firma uten egne kryss følger standardpakken; eieren kan slå en
     klar tjeneste på og av for ett firma, og sette det tilbake.
  4. Plattformeieren ser alt i sine egne firmaer.
  5. Katalogen i basen, i serveren og i menyen er DEN SAMME lista.

MUTASJONER SOM DREPER DENNE: fjern sperren i `_autentiser`, la `klar`
gå uten begrunnelse, la et kryss virke på en tjeneste som ikke er klar,
glem eierunntaket, legg en ny side i menyen uten rad i katalogen.
"""
import pathlib
import re

import pytest

from .test_api import MIGRATOR_DSN, app, klient, miljo  # noqa: F401
from .test_lovfrister_port import _eier, _kunde
from .test_plattform_http import pg

# 263: de fire vaktene ble standard for kundene.
STANDARD = ["anbudsvakt", "avtaler", "avvik", "epost", "firmavakt", "innsynsvakt",
            "kundeservice", "kundetilbud", "kundevakt", "lovfrister",
            "risiko", "tilskuddsvakt"]
HVORFOR = "Firmaet finner svaret i egne dokumenter uten å lete."


def _katalog():
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        return {r[0]: r[1:] for r in m.execute(
            "SELECT nokkel, klar, standard, begrunnelse"
            "  FROM plattform_tjeneste").fetchall()}
    finally:
        m.close()


@pytest.fixture(autouse=True)
def ren_katalog():
    """SÅINGEN, ikke testbasens åpne katalog (se conftest): bare de fire
    standardtjenestene er klare mens denne porten måler. Etterpå settes
    alt tilbake — katalogen er delt tilstand."""
    from db.pg import koble

    from .conftest import aapne_katalogen, lukk_katalogen
    m = koble(MIGRATOR_DSN)
    try:
        lukk_katalogen(m)
        m.commit()
    finally:
        m.close()
    foer = _katalog()
    yield
    m = koble(MIGRATOR_DSN)
    try:
        m.execute("DELETE FROM firma_tjeneste WHERE tenant LIKE 't-lovf-%'")
        for nokkel, (klar, standard, tekst) in foer.items():
            m.execute("UPDATE plattform_tjeneste SET klar=%s, standard=%s,"
                      " begrunnelse=%s WHERE nokkel=%s",
                      (klar, standard, tekst, nokkel))
        aapne_katalogen(m)
        m.commit()
    finally:
        m.close()


def _sett(klient, ec, eh, **kropp):
    return klient.post("/v1/plattform/tjenester", cookies=ec, headers=eh,
                       json=kropp)


def _kryss(klient, ec, eh, tenant, nokkel, paa):
    return klient.post("/v1/plattform/tjenester/firma", cookies=ec,
                       headers=eh,
                       json={"tenant": tenant, "nokkel": nokkel, "paa": paa})


@pg
def test_katalogen_er_en_og_samme_liste_tre_steder():
    from api import tjenester
    i_basen = set(_katalog())
    assert i_basen == set(tjenester.KATALOG)
    kilde = (pathlib.Path(__file__).resolve().parents[1]
             / "ui/static/js/sitekart.js").read_text(encoding="utf-8")
    ruter = kilde[kilde.index("const BASISRUTER"):]
    ruter = ruter[:ruter.index("\n];")]
    i_menyen = set(re.findall(r'nokkel: "(\w+)"', ruter))
    alltid = set(re.findall(
        r'"(\w+)"', kilde[kilde.index("const ALLTID"):].split(");")[0]))
    assert alltid == {"oversikt", "kundeadmin", "firmaregistrering", "blimed"}
    assert i_menyen - alltid | {"policyadmin"} == i_basen, (
        "en side i menyen uten rad i katalogen er en side ingen kan slå av")


@pg
def test_standardpakken_er_klar_og_begrunnet():
    k = _katalog()
    assert sorted(n for n, r in k.items() if r[1]) == STANDARD
    assert sorted(n for n, r in k.items() if r[0]) == STANDARD
    assert all(len(k[n][2].strip()) >= 20 for n in STANDARD)


@pg
def test_katalogen_er_plattformeierens(klient):
    _t, c, h = _kunde()
    assert klient.get("/v1/plattform/tjenester",
                      cookies=c).status_code == 403
    assert _sett(klient, c, h, nokkel="kunnskap", klar=True, standard=False,
                 begrunnelse=HVORFOR).status_code == 403
    assert _katalog()["kunnskap"][0] is False
    ec, eh = _eier()
    r = klient.get("/v1/plattform/tjenester", cookies=ec)
    assert r.status_code == 200, r.text
    # 261/262: + de fire vaktene. 270: + tilbud med oppfølging.
    # 272: + avtaler. 274: + avvik.
    # 275: + risiko.
    # 278: + utestående (ikke klar før eieren åpner den).
    # 279: + personvernforespørsler (den enkle siden).
    # 280: + beredskapslista.
    # 281: + jobber (den enkle siden oppå prosjektregisteret).
    # 282: + kontosjekk (den enkle siden oppå kontoregisteret).
    # 283: + ny ansatt.
    # 286: + møter og referat.
    # 287: + maler.
    # 288: + likviditet.
    assert len(r.json()["tjenester"]) == 77


@pg
def test_ingen_tjeneste_blir_klar_uten_begrunnelse(klient):
    ec, eh = _eier()
    for tekst in ("", "for kort", " " * 40):
        r = _sett(klient, ec, eh, nokkel="kunnskap", klar=True,
                  standard=False, begrunnelse=tekst)
        assert r.status_code == 400, (tekst, r.text)
    assert _katalog()["kunnskap"][0] is False
    # Standard uten klar finnes ikke.
    assert _sett(klient, ec, eh, nokkel="kunnskap", klar=False,
                 standard=True, begrunnelse=HVORFOR).status_code == 400
    assert _sett(klient, ec, eh, nokkel="finnes_ikke", klar=False,
                 standard=False, begrunnelse="").status_code == 400
    r = _sett(klient, ec, eh, nokkel="kunnskap", klar=True, standard=False,
              begrunnelse=HVORFOR)
    assert r.status_code == 200, r.text
    assert _katalog()["kunnskap"] == (True, False, HVORFOR)


@pg
def test_sperren_staar_i_serveren(klient):
    tenant, c, h = _kunde()
    ec, eh = _eier()
    # Standardpakken er der uten at noen har krysset noe.
    assert klient.get("/v1/sesjon", cookies=c).json()["tjenester"] == STANDARD
    assert klient.get("/v1/kundevakt", cookies=c).status_code == 200
    # Kunnskap er ikke klar: adressen virker ikke, selv om scopet er der.
    assert klient.get("/v1/kunnskap", cookies=c).status_code == 403

    # ET KRYSS PÅ NOE SOM IKKE ER KLART, NEKTES.
    assert _kryss(klient, ec, eh, tenant, "kunnskap", True).status_code == 409

    # Klar, men ikke standard: fortsatt stengt for dette firmaet …
    assert _sett(klient, ec, eh, nokkel="kunnskap", klar=True,
                 standard=False, begrunnelse=HVORFOR).status_code == 200
    assert klient.get("/v1/kunnskap", cookies=c).status_code == 403
    # … til eieren krysser den på for akkurat dette firmaet.
    r = _kryss(klient, ec, eh, tenant, "kunnskap", True)
    assert r.status_code == 200, r.text
    rad = next(s for s in r.json()["firma"]["tjenester"]
               if s["nokkel"] == "kunnskap")
    assert rad == {"nokkel": "kunnskap", "paa": True, "overstyrt": True,
                   "standard": False}
    assert klient.get("/v1/kunnskap", cookies=c).status_code == 200
    assert "kunnskap" in klient.get("/v1/sesjon",
                                    cookies=c).json()["tjenester"]
    # Et ANNET firma har den ikke.
    _t2, c2, _h2 = _kunde()
    assert klient.get("/v1/kunnskap", cookies=c2).status_code == 403

    # EN STANDARDTJENESTE KAN SLÅS AV FOR ETT FIRMA.
    assert _kryss(klient, ec, eh, tenant, "kundevakt", False).status_code == 200
    assert klient.get("/v1/kundevakt", cookies=c).status_code == 403
    assert klient.get("/v1/kundevakt", cookies=c2).status_code == 200
    # Fristene står: Kundevakt låner dem, men Frister eier dem.
    assert klient.get("/v1/lovfrister", cookies=c).status_code == 200
    # Tilbake til standard.
    assert _kryss(klient, ec, eh, tenant, "kundevakt", None).status_code == 200
    assert klient.get("/v1/kundevakt", cookies=c).status_code == 200


@pg
def test_plattformeieren_ser_alt(klient):
    ec, _eh = _eier()
    s = klient.get("/v1/sesjon", cookies=ec).json()
    assert s["plattformeier"] is True
    assert len(s["tjenester"]) == 77
    # Ikke klar for kunder — men eieren må kunne prøve den.
    assert klient.get("/v1/kunnskap", cookies=ec).status_code == 200
    _t, c, _h = _kunde()
    assert klient.get("/v1/sesjon", cookies=c).json()["plattformeier"] is False
