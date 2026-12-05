"""Porten for 270: tilbud med oppfølging.

  1. Brevet: tallene står under hverandre på norsk, mva regnes av summen,
     og et navn kan ikke lage et nytt hodefelt.
  2. Formen: API-et tar ikke imot et tilbud uten linjer, med tre
     desimaler i antallet, eller uten adresse.
  3. Summen er BASENS (antall × pris, hele øre per linje).
  4. Tilbudet er firmaets: et annet firma ser det ikke og kan ikke sende
     det. Adressen kommer aldri ut igjen — bare masken.
  5. «Send» legger i kø; planarbeideren sender fra firmaets EGEN postboks,
     nøyaktig én gang. Uten postboks feiler det med en grunn. En usikker
     SMTP-feil prøves ALDRI på nytt; et nettverksbrudd blir stående i kø.
  6. Et sendt tilbud kan ikke endres eller slettes.
  7. Oppfølgingen: ÉN påminnelse etter N dager — ikke før, ikke to, og
     ikke til en kunde firmaet har merket som vunnet eller tapt.

MUTASJONER SOM DREPER DENNE: stol på klientens sum, send uten at noen
trykket, prøv igjen etter en usikker SMTP-feil, purr to ganger, purr et
tilbud som er vunnet, la et annet firma sende tilbudet.
"""
import datetime
import secrets
from decimal import Decimal

import pytest

from .test_api import (DSN, MIGRATOR_DSN, app, dekker,  # noqa: F401
                       klient, miljo)
from .test_lovfrister_port import _idem, _kunde
from .test_m37 import _sett_kontekst
from .test_m6_inntak_port import _pa, pg_plan
from .test_plattform_http import pg

EPOST = "Per.Hansen@Kunde.Example"
LINJER = [{"tekst": "Rørleggerarbeid", "enhet": "t", "antall": 32.5,
           "enhetspris_ore": 95000},
          {"tekst": "Servant og blandebatteri", "antall": 1,
           "enhetspris_ore": 1787500}]


def _om(dager: int) -> str:
    return (datetime.date.today() + datetime.timedelta(days=dager)).isoformat()


def _tilbud(**o):
    return {"kunde_navn": "Per Hansen", "kunde_epost": EPOST,
            "tittel": "Nytt bad i 2. etasje",
            "innledning": "Takk for hyggelig befaring.",
            "gyldig_til": _om(30), "linjer": LINJER, **o}


# ---------------------------------------------------------------------------
# 1. Brevet
# ---------------------------------------------------------------------------

def _t(**o):
    return {"nummer": 12, "kunde_navn": "Per Hansen",
            "tittel": "Nytt bad i 2. etasje",
            "innledning": "Takk for hyggelig befaring.",
            "gyldig_til": datetime.date(2027, 1, 15), "sum_ore": 4875000,
            "sendt_ts": datetime.datetime(2026, 12, 5, 9, 0),
            "linjer": [
                {"tekst": "Rørleggerarbeid", "enhet": "t",
                 "antall": Decimal("32.50"), "enhetspris_ore": 95000,
                 "sum_ore": 3087500},
                {"tekst": "Servant", "enhet": "stk",
                 "antall": Decimal("1.00"), "enhetspris_ore": 1787500,
                 "sum_ore": 1787500}],
            "avsender_navn": "Akme Rør AS", "signatur": "", "mva": True, **o}


def test_brevet_er_lesbart_og_tallene_stemmer():
    from plan import kundetilbud as k
    assert k.kr(1250000) == "12 500,00 kr" and k.kr(5) == "0,05 kr"
    assert k.kr(123456789) == "1 234 567,89 kr"
    m = k.bygg("post@akme.example", "per@kunde.example", _t(), "tilbud")
    assert m["From"] == "Akme Rør AS <post@akme.example>"
    assert m["To"] == "per@kunde.example"
    assert m["Subject"] == "Tilbud nr. 12: Nytt bad i 2. etasje"
    tekst = m.get_content()
    for bit in ("Hei Per Hansen,", "Takk for hyggelig befaring.",
                "1. Rørleggerarbeid", "32,5 t à 950,00 kr = 30 875,00 kr",
                "1 stk à 17 875,00 kr = 17 875,00 kr",
                "Sum uten mva: 48 750,00 kr", "Mva 25 %: 12 187,50 kr",
                "Å betale: 60 937,50 kr",
                "Tilbudet gjelder til 15.01.2027.",
                "Vennlig hilsen\nAkme Rør AS"):
        assert bit in tekst, bit
    # «1 stk» skrevet i enhetsfeltet gir ikke «1 1 stk» i brevet.
    med_tall = _t()
    med_tall["linjer"][1]["enhet"] = "1 stk"
    assert "   1 stk à 17 875,00 kr" in k.tilbudstekst(med_tall)
    from api.kundetilbud import _enhet
    assert [_enhet(v) for v in ("1 stk", "stk", " 2,5 t", "m2", "", "12")] \
        == ["stk", "stk", "t", "m2", "stk", "12"]
    # Ikke mva-registrert: summen står alene, uten mva-linjer.
    uten = k.tilbudstekst(_t(mva=False))
    assert "Sum: 48 750,00 kr" in uten and "Mva" not in uten \
        and "Å betale" not in uten
    # Egen signatur erstatter standardhilsenen.
    assert k.tilbudstekst(_t(signatur="Mvh\nKari")).rstrip().endswith(
        "Mvh\nKari")
    # ET NAVN KAN IKKE LAGE ET NYTT HODEFELT.
    ond = k.bygg("post@akme.example", "per@kunde.example",
                 _t(tittel="Bad\r\nBcc: alle@x.example",
                    avsender_navn="Akme\nX-Ond: 1"), "tilbud")
    assert "\n" not in ond["Subject"] and "\r" not in ond["Subject"]
    assert ond["Bcc"] is None and ond["X-Ond"] is None
    # Påminnelsen sier hva og når, og ber om et kort svar.
    p = k.bygg("post@akme.example", "per@kunde.example", _t(), "purring")
    assert p["Subject"] == "Påminnelse: tilbud nr. 12 – Nytt bad i 2. etasje"
    for bit in ("tilbud 05.12.2026", "tilbud nr. 12", "48 750,00 kr uten mva",
                "gjelder til 15.01.2027", "Et kort svar"):
        assert bit in p.get_content(), bit


def test_formen_paa_linjene():
    from api.kundetilbud import _linjer
    assert _linjer(LINJER) == [
        {"tekst": "Rørleggerarbeid", "enhet": "t", "antall": "32.5",
         "enhetspris_ore": 95000},
        {"tekst": "Servant og blandebatteri", "enhet": "stk", "antall": "1",
         "enhetspris_ore": 1787500}]
    ok = {"tekst": "x", "antall": 1, "enhetspris_ore": 1}
    for feil in ([], "x", [ok] * 101, [{**ok, "tekst": " "}],
                 [{**ok, "antall": 0}], [{**ok, "antall": -1}],
                 [{**ok, "antall": 1.234}], [{**ok, "antall": True}],
                 [{**ok, "antall": "mange"}], [{**ok, "antall": "NaN"}],
                 [{**ok, "enhetspris_ore": -1}],
                 [{**ok, "enhetspris_ore": 1.5}],
                 [{**ok, "enhetspris_ore": True}],
                 [{**ok, "enhet": "x" * 21}], ["ikke et objekt"]):
        assert _linjer(feil) is None, feil


# ---------------------------------------------------------------------------
# 2–7. Hele veien
# ---------------------------------------------------------------------------

@pytest.fixture()
def rydd_postbokser():
    """BASEN DELES med de andre portene. En aktiv IMAP-kilde som blir
    liggende, plukkes opp av NESTE ports innhentingsrunde (CI 5/12:
    `test_m6_imap_port` og `test_m6_google_port` logget inn i postboksen
    denne porten hadde laget). Kildene avvikles derfor igjen."""
    firmaer = []
    yield firmaer
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        for tenant in firmaer:
            _sett_kontekst(m, tenant)
            # En kilde slettes aldri (raden er evidens) — den avvikles.
            m.execute("UPDATE epost_kilde SET status='deaktivert'"
                      " WHERE tenant=%s AND status<>'deaktivert'", (tenant,))
            m.commit()
    finally:
        m.close()


def _postboks(tenant):
    """En aktiv IMAP-postboks for firmaet, som koblingen (229) lager den."""
    from api.epost_kilde import IMAP_SCOPE
    from db import kryptering
    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        adresse = f"post-{secrets.token_hex(3)}@gmail.example"
        _sett_kontekst(m, tenant)
        key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(m, tenant)
        ct, nonce = kryptering.krypter(
            dek, {"imap_tjeneste": "gmail",
                  "imap_passord": "abcdefghijklmnop"}, tenant, key_id)
        m.execute(
            "INSERT INTO epost_kilde (tenant, leverandor, postboks,"
            " auth_kryptert, nonce, key_id, scope) VALUES"
            " (%s,'imap',%s,%s,%s,%s,%s)",
            (tenant, adresse, ct, nonce, key_id, IMAP_SCOPE))
        m.commit()
        return adresse
    finally:
        m.close()


def _henvendelse_fra(tenant, adresse):
    """En henvendelse i Kundeservice fra `adresse`, slik innhenteren lager
    den: avsenderen som hash av adressen i små bokstaver."""
    import hashlib
    import uuid

    from db.pg import koble
    m = koble(MIGRATOR_DSN)
    try:
        from db import kryptering
        _sett_kontekst(m, tenant)
        key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(m, tenant)
        emne, n_emne = kryptering.krypter(dek, {"t": "Re: Tilbud"}, tenant,
                                          key_id)
        kropp, n_kropp = kryptering.krypter(dek, {"t": "Ja takk."}, tenant,
                                            key_id)
        m.execute(
            "INSERT INTO henvendelse (tenant, henvendelse_id, kanal,"
            " ekstern_ref, mottatt, avsender_hash, emne_kryptert,"
            " kropp_kryptert, nonce_emne, nonce_kropp, key_id, opprettet_av)"
            " VALUES (%s,%s,'epost',%s, now() + interval '1 minute',%s,"
            " %s,%s,%s,%s,%s,'test')",
            (tenant, uuid.uuid4(), "ref-" + secrets.token_hex(6),
             hashlib.sha256(adresse.encode()).hexdigest(), emne, kropp,
             n_emne, n_kropp, key_id))
        m.commit()
    finally:
        m.close()


def _runde(app, tenant, sender, **kw):
    """Én planrunde. -> resultatene for DETTE firmaet (basen deles med
    andre porter)."""
    from plan.kundetilbud import kjor_en_runde
    pa = _pa()
    try:
        kjor_en_runde(app.tjeneste, pa, sender=sender, **kw)
    finally:
        pa.close()


@pg
@pg_plan
@dekker("kundetilbud_ulovlig_tilstand")
def test_tilbudet_hele_veien_fra_prisliste_til_paaminnelse(
        klient, app, rydd_postbokser):
    from plan.epost_imap import ImapForbigaende
    tenant, c, h = _kunde()
    rydd_postbokser.append(tenant)

    def post(sti, kropp, kake=c, hode=h):
        return klient.post(sti, cookies=kake, headers=_idem(hode), json=kropp)

    def liste():
        return klient.get("/v1/kundetilbud", cookies=c).json()

    # TOMT, og flaten får vite at det ikke finnes en postboks å sende fra.
    r0 = klient.get("/v1/kundetilbud", cookies=c)
    assert r0.status_code == 200, r0.text
    assert r0.json()["tilbud"] == [] and r0.json()["postboks"] is None
    assert r0.json()["oppsett"] == {"avsender_navn": "", "signatur": "",
                                    "purre": True, "purredager": 5,
                                    "mva": True}

    # PRISLISTA.
    for feil in ({"navn": "", "pris_ore": 1}, {"navn": "Time", "pris_ore": -1},
                 {"navn": "Time", "pris_ore": 9.5},
                 {"navn": "Time", "pris_ore": 1, "enhet": "x" * 21}):
        assert post("/v1/kundetilbud/prisliste", feil).status_code == 400, feil
    r = post("/v1/kundetilbud/prisliste",
             {"navn": "Rørleggertime", "enhet": "t", "pris_ore": 95000})
    assert r.status_code == 200, r.text
    vare = r.json()["prisliste"][0]
    assert (vare["navn"], vare["enhet"], vare["pris_ore"], vare["aktiv"]) \
        == ("Rørleggertime", "t", 95000, True)
    # Samme vare, ny pris — ikke en vare til.
    r = post("/v1/kundetilbud/prisliste", {**vare, "pris_ore": 99000})
    assert [(v["navn"], v["pris_ore"]) for v in r.json()["prisliste"]] \
        == [("Rørleggertime", 99000)]

    # FORMEN.
    for feil in (_tilbud(linjer=[]), _tilbud(kunde_epost="ikke en adresse"),
                 _tilbud(kunde_epost=None), _tilbud(kunde_navn=" "),
                 _tilbud(tittel=""), _tilbud(gyldig_til="i morgen"),
                 _tilbud(gyldig_til=_om(-1)), _tilbud(purredager=1),
                 _tilbud(purre="ja"), _tilbud(tilbud_id="ikke-en-id")):
        assert post("/v1/kundetilbud", feil).status_code == 400, feil

    # ET TILBUD. Summen er basens: 32,5 × 950 + 1 × 17 875.
    r = post("/v1/kundetilbud", _tilbud(sum_ore=1))
    assert r.status_code == 200, r.text
    tid = r.json()["tilbud_id"]
    assert (r.json()["ny"], r.json()["nummer"], r.json()["sum_ore"]) \
        == (True, 1, 4875000)
    t = r.json()["tilbud"][0]
    assert (t["status"], t["sum_ore"], t["antall_linjer"]) \
        == ("utkast", 4875000, 2)
    # ADRESSEN KOMMER ALDRI UT IGJEN.
    assert t["kunde_maske"] == "p****@kunde.example"
    assert EPOST.lower() not in r.text.lower()
    d = klient.get(f"/v1/kundetilbud/{tid}", cookies=c)
    assert d.status_code == 200 and EPOST.lower() not in d.text.lower()
    assert [(x["tekst"], x["antall"], x["sum_ore"])
            for x in d.json()["linjer"]] == [
        ("Rørleggerarbeid", 32.5, 3087500),
        ("Servant og blandebatteri", 1.0, 1787500)]

    # ET UTKAST KAN RETTES uten at adressen skrives på nytt.
    r = post("/v1/kundetilbud", {**_tilbud(tilbud_id=tid, kunde_epost=None),
                                 "tittel": "Nytt bad"})
    assert r.status_code == 200, r.text
    assert (r.json()["ny"], r.json()["nummer"]) == (False, 1)
    assert r.json()["tilbud"][0]["tittel"] == "Nytt bad"
    assert r.json()["tilbud"][0]["kunde_maske"] == "p****@kunde.example"

    # ET ANNET FIRMA ser det ikke og kan ikke røre det.
    _annen, ac, ah = _kunde()
    assert klient.get("/v1/kundetilbud", cookies=ac).json()["tilbud"] == []
    assert klient.get(f"/v1/kundetilbud/{tid}", cookies=ac).status_code == 404
    for sti, kropp in ((f"/v1/kundetilbud/{tid}/send", {}),
                       (f"/v1/kundetilbud/{tid}/status", {"status": "vunnet"}),
                       (f"/v1/kundetilbud/{tid}/slett", {})):
        assert post(sti, kropp, ac, ah).status_code == 404, sti
    assert liste()["tilbud"][0]["status"] == "utkast"

    # INGENTING SENDES FØR NOEN HAR TRYKKET.
    sendt = []

    def sender(tjeneste, bruker, passord, melding):
        sendt.append(melding)
    _runde(app, tenant, sender)
    assert sendt == [] and liste()["tilbud"][0]["status"] == "utkast"

    # SEND UTEN POSTBOKS: feiler med grunnen, og kan sendes igjen.
    assert post(f"/v1/kundetilbud/{tid}/send", {}).status_code == 200
    assert liste()["tilbud"][0]["status"] == "sendes"
    # På vei ut teller som «venter» — med beløpet sitt, ikke 0 kr.
    sm = liste()["sammendrag"]
    assert (sm["venter"], sm["sum_venter_ore"]) == (
        1, liste()["tilbud"][0]["sum_ore"]) and sm["sum_venter_ore"] > 0
    _runde(app, tenant, sender)
    t = liste()["tilbud"][0]
    assert sendt == [] and (t["status"], t["feil_grunn"]) \
        == ("feilet", "ingen_postboks")

    postboks = _postboks(tenant)
    assert liste()["postboks"] == postboks

    # ET NETTVERKSBRUDD før noe er tatt imot: står i kø.
    def nede(*a):
        raise ImapForbigaende("OSError")
    assert post(f"/v1/kundetilbud/{tid}/send", {}).status_code == 200
    assert post(f"/v1/kundetilbud/{tid}/send", {}).status_code == 200
    _runde(app, tenant, nede)
    assert liste()["tilbud"][0]["status"] == "sendes"

    # SENDT — fra firmaets egen postboks, én gang.
    _runde(app, tenant, sender)
    assert len(sendt) == 1
    m = sendt[0]
    assert m["To"] == EPOST and postboks in m["From"]
    assert m["Subject"] == "Tilbud nr. 1: Nytt bad"
    assert "Sum uten mva: 48 750,00 kr" in m.get_content()
    t = liste()["tilbud"][0]
    assert t["status"] == "sendt" and t["sendt_ts"] and not t["feil_grunn"]
    _runde(app, tenant, sender)
    assert len(sendt) == 1, "tilbudet gikk to ganger"

    # ET SENDT TILBUD er et løfte: det endres og slettes ikke.
    r = post("/v1/kundetilbud", _tilbud(tilbud_id=tid))
    assert (r.status_code, r.json()["feil"]) == (
        409, "kundetilbud_ulovlig_tilstand")
    assert post(f"/v1/kundetilbud/{tid}/slett", {}).status_code == 404
    assert post(f"/v1/kundetilbud/{tid}/send", {}).status_code == 409

    # OPPFØLGINGEN. Før fem dager er gått: ingenting.
    naa = datetime.datetime.now(datetime.timezone.utc)
    _runde(app, tenant, sender, naa=naa + datetime.timedelta(days=4))
    assert len(sendt) == 1
    # Etter fem: ÉN påminnelse.
    _runde(app, tenant, sender, naa=naa + datetime.timedelta(days=6))
    assert len(sendt) == 2
    assert sendt[1]["Subject"] == "Påminnelse: tilbud nr. 1 – Nytt bad"
    assert sendt[1]["To"] == EPOST
    assert liste()["tilbud"][0]["purret_ts"]
    # …og aldri en til.
    _runde(app, tenant, sender, naa=naa + datetime.timedelta(days=20))
    assert len(sendt) == 2, "purret to ganger"

    # VUNNET — og tilbake igjen hvis hun trykket feil.
    for status in ("vunnet", "sendt", "tapt"):
        r = post(f"/v1/kundetilbud/{tid}/status", {"status": status})
        assert r.status_code == 200 and \
            r.json()["tilbud"][0]["status"] == status
    assert post(f"/v1/kundetilbud/{tid}/status",
                {"status": "utkast"}).status_code == 400

    # 271: EN KUNDE SOM HAR SVART, PURRES IKKE. Svaret kommer inn i
    # Kundeservice som en henvendelse fra samme adresse.
    r = post("/v1/kundetilbud", _tilbud(tittel="Blandebatteri",
                                        kunde_epost="Svarer@Kunde.Example"))
    tid_s = r.json()["tilbud_id"]
    post(f"/v1/kundetilbud/{tid_s}/send", {})
    _runde(app, tenant, sender)
    assert len(sendt) == 3
    en = [x for x in liste()["tilbud"] if x["tilbud_id"] == tid_s][0]
    assert en["status"] == "sendt" and en["svart"] is False
    _henvendelse_fra(tenant, "svarer@kunde.example")
    # En henvendelse fra EN ANNEN adresse teller ikke.
    assert [x["svart"] for x in liste()["tilbud"]
            if x["tilbud_id"] == tid][0] is False
    en = [x for x in liste()["tilbud"] if x["tilbud_id"] == tid_s][0]
    assert en["svart"] is True
    _runde(app, tenant, sender, naa=naa + datetime.timedelta(days=30))
    assert len(sendt) == 3, "purret en kunde som alt hadde svart"
    post(f"/v1/kundetilbud/{tid_s}/status", {"status": "tapt"})

    # ET TILBUD SOM ER VUNNET, PURRES IKKE.
    r = post("/v1/kundetilbud", _tilbud(tittel="Varmtvannsbereder"))
    tid2 = r.json()["tilbud_id"]
    assert r.json()["nummer"] == 3
    assert post(f"/v1/kundetilbud/{tid2}/status",
                {"status": "vunnet"}).status_code == 409, "ikke sendt ennå"
    post(f"/v1/kundetilbud/{tid2}/send", {})
    _runde(app, tenant, sender)
    assert len(sendt) == 4
    post(f"/v1/kundetilbud/{tid2}/status", {"status": "vunnet"})
    _runde(app, tenant, sender, naa=naa + datetime.timedelta(days=30))
    assert len(sendt) == 4, "purret en kunde som alt hadde sagt ja"

    # EN USIKKER SMTP-FEIL prøves aldri på nytt: kunden skal ikke få to.
    r = post("/v1/kundetilbud", _tilbud(tittel="Utekran"))
    tid3 = r.json()["tilbud_id"]
    post(f"/v1/kundetilbud/{tid3}/send", {})

    def usikker(*a):
        raise RuntimeError("forbindelsen røk midt i")
    _runde(app, tenant, usikker)
    t3 = [x for x in liste()["tilbud"] if x["tilbud_id"] == tid3][0]
    assert (t3["status"], t3["feil_grunn"]) == ("feilet", "smtp_usikker")
    _runde(app, tenant, sender)
    assert len(sendt) == 4, "prøvde igjen av seg selv"
    # Et feilet utkast kan slettes.
    assert post(f"/v1/kundetilbud/{tid3}/slett", {}).status_code == 200
    assert tid3 not in [x["tilbud_id"] for x in liste()["tilbud"]]

    # OPPSETTET, og sammendraget flaten viser.
    for feil in ({"purredager": 1}, {"purredager": 31}, {"mva": "ja"},
                 {"signatur": "x" * 501}):
        assert post("/v1/kundetilbud/oppsett", feil).status_code == 400, feil
    r = post("/v1/kundetilbud/oppsett", {
        "avsender_navn": "Akme Rør AS", "signatur": "Mvh\nKari",
        "purre": False, "purredager": 7, "mva": False})
    assert r.status_code == 200, r.text
    assert r.json()["oppsett"] == {"avsender_navn": "Akme Rør AS",
                                   "signatur": "Mvh\nKari", "purre": False,
                                   "purredager": 7, "mva": False}
    s = r.json()["sammendrag"]
    assert (s["vunnet"], s["sum_vunnet_ore"]) == (1, 4875000)
    # Et NYTT tilbud arver oppsettet: ingen påminnelse, sju dager.
    r = post("/v1/kundetilbud", _tilbud(tittel="Sluk"))
    ny = [x for x in r.json()["tilbud"] if x["tittel"] == "Sluk"][0]
    assert (ny["purre"], ny["purredager"]) == (False, 7)


def test_tjenesten_staar_i_katalogen_og_har_tekster():
    import json
    import pathlib

    from api import tjenester
    assert "kundetilbud" in tjenester.KATALOG
    assert tjenester.PREFIKS["kundetilbud"] == {"kundetilbud"}
    rot = pathlib.Path(__file__).resolve().parents[3]
    for sprak in ("nb", "en"):
        tekster = json.loads((rot / "locales" / f"{sprak}.json")
                             .read_text(encoding="utf-8"))
        for n in ("ui.nav.kundetilbud", "ui.start.kundetilbud"):
            assert n in tekster, (sprak, n)
