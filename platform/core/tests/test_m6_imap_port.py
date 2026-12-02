"""Porten for 229 (ADR-011): M-6 over IMAP — vanlig Gmail med app-passord.

  1. En e-post tolkes riktig: tekstdel foran HTML, HTML uten tekstdel
     renses, vedlegg merkes, kodet emne dekodes, Message-ID blir id-en.
  2. Første runde starter FRA NÅ; neste runde henter det nye, kryptert og
     idempotent; cursoren flyttes med hver melding.
  3. En avvist innlogging setter kilden `feilet`; et nettverksbrudd rører
     ingenting.
  4. De to veiene deler ikke kandidater: Microsoft-runden ser aldri en
     IMAP-kilde, og omvendt.
  5. Svaret går ut over SMTP, i tråden, fra postboksen, nøyaktig én gang.
  6. Tilkoblingen prøver innloggingen FØR noe lagres, tar bare et
     app-passord, og gir aldri passordet tilbake.
  7. Vertene er faste: kunden oppgir aldri en server.

MUTASJONER SOM DREPER DENNE: la første runde hente alt (2), fjern
`leverandor = 'm365'` fra `m6_hentekandidater` (4), la `send_ett` prøve
igjen etter en usikker SMTP-feil (5), lagre før innloggingen er prøvd (6).
"""
import inspect
import json
import secrets

import pytest

from .test_api import (DSN, MIGRATOR_DSN, TENANT,  # noqa: F401
                       app, dekker, klient, migrator, miljo, pg, token)
from .test_m37 import _sett_kontekst
from .test_m6_inntak_port import _m365, _pa, _veksler, pg_plan

PASSORD = "abcdefghijklmnop"


def _raa(*, fra="Per Hansen <per@nordvik.example>", emne="Befaring",
         tekst="Hei, kan dere komme torsdag?", html=None, vedlegg=False,
         mid=None, uten_mid=False, hoder=None):
    from email.message import EmailMessage
    m = EmailMessage()
    m["From"] = fra
    m["To"] = "post@fjordlys.example"
    m["Subject"] = emne
    m["Date"] = "Fri, 20 Nov 2026 09:00:00 +0100"
    if not uten_mid:
        m["Message-ID"] = mid or f"<{secrets.token_hex(6)}@mail.example>"
    for k, v in (hoder or {}).items():
        m[k] = v
    if tekst is not None:
        m.set_content(tekst)
        if html is not None:
            m.add_alternative(html, subtype="html")
    elif html is not None:
        m.set_content(html, subtype="html")
    if vedlegg:
        m.add_attachment(b"%PDF-1.4", maintype="application",
                         subtype="pdf", filename="tilbud.pdf")
    return m.as_bytes()


# ---------------------------------------------------------------------------
# 1. Tolkingen — rene funksjoner
# ---------------------------------------------------------------------------

def test_en_epost_tolkes_til_formen_lagringen_leser():
    from plan.epost_imap import tolk
    m = tolk(_raa(mid="<abc123@mail.example>", vedlegg=True,
                  html="<p>Hei i <b>HTML</b></p>"), 7, 42)
    assert m["id"] == "<abc123@mail.example>"
    assert m["from"]["emailAddress"] == {"address": "per@nordvik.example",
                                         "name": "Per Hansen"}
    assert m["toRecipients"] == [
        {"emailAddress": {"address": "post@fjordlys.example"}}]
    assert m["subject"] == "Befaring"
    # TEKSTDELEN vinner over HTML, og vedlegget merkes uten å lagres.
    assert m["_kropp"] == "Hei, kan dere komme torsdag?"
    assert m["hasAttachments"] is True
    assert m["receivedDateTime"].startswith("2026-11-20T09:00:00")

    # Bare HTML: markupen lagres ikke som kundens ord.
    h = tolk(_raa(tekst=None, html="<html><style>p{}</style><body>"
                  "<p>Linje én</p><p>Linje&nbsp;to &amp; mer</p>"
                  "<script>alert(1)</script></body></html>"), 7, 43)
    assert "<" not in h["_kropp"] and "alert" not in h["_kropp"]
    assert "Linje én" in h["_kropp"] and "to & mer" in h["_kropp"]

    # Kodet emne (norske tegn) dekodes; uten Message-ID utledes en stabil id.
    k = tolk(_raa(emne="Spørsmål om æøå", uten_mid=True), 7, 44)
    assert k["subject"] == "Spørsmål om æøå"
    assert k["id"] == "imap-7-44"
    assert tolk(_raa(uten_mid=True), 7, 44)["id"] == "imap-7-44"
    # En Message-ID som ikke har formen <…> brukes ikke som id.
    assert tolk(_raa(mid="ikke en id"), 7, 45)["id"] == "imap-7-45"


def test_cursoren_og_svaret():
    from plan.epost_imap import bygg_svar, les_cursor, skriv_cursor
    assert les_cursor(skriv_cursor(7, 42)) == (7, 42)
    for ugyldig in (None, "", "imap:7", "https://graph.microsoft.com/x",
                    "imap:a:b", "imap:7:42:1"):
        assert les_cursor(ugyldig) is None, ugyldig

    s = bygg_svar("post@gmail.example", "per@nordvik.example", "Befaring",
                  "Vi kommer torsdag.", "<abc123@mail.example>")
    assert s["From"] == "post@gmail.example"
    assert s["To"] == "per@nordvik.example"
    assert s["Subject"] == "Re: Befaring"
    assert s["In-Reply-To"] == s["References"] == "<abc123@mail.example>"
    assert s.get_content().strip() == "Vi kommer torsdag."
    # «Re:» dobles ikke, og et linjeskift i emnet kan ikke lage en ny header.
    assert bygg_svar("a@b.example", "c@d.example", "RE: Befaring", "x",
                     None)["Subject"] == "RE: Befaring"
    ond = bygg_svar("a@b.example", "c@d.example",
                    "Hei\r\nBcc: tyv@x.example", "x", "imap-7-1")
    assert "Bcc" not in ond and "\n" not in ond["Subject"]
    assert ond["In-Reply-To"] is None, "en utledet id er ikke en Message-ID"


def test_vertene_er_faste_og_passordet_er_et_app_passord():
    from api import epost_kilde
    from plan import epost_imap
    assert epost_imap.TJENESTER == {
        "gmail": ("imap.gmail.com", 993, "smtp.gmail.com", 465)}
    assert epost_kilde.IMAP_TJENESTER == tuple(epost_imap.TJENESTER)
    # Kunden oppgir ALDRI en server: endepunktet leser ikke noe vertsfelt.
    kilde = inspect.getsource(epost_kilde.imap_endepunkt)
    for felt in ('"vert"', '"host"', '"server"', '"port"'):
        assert felt not in kilde, felt
    assert epost_kilde._APPPASSORD.match("abcdefghijklmnop")
    for ikke in ("Sommer2026!", "abcdefghijklmno", "abcd efgh ijkl mnop",
                 "abcdefghijklmnop1"):
        assert not epost_kilde._APPPASSORD.match(ikke), ikke
    assert epost_kilde.kan_svare(epost_kilde.IMAP_SCOPE) is True
    assert epost_kilde.kan_svare("imap") is False
    assert epost_kilde.kan_svare(
        "https://graph.microsoft.com/Mail.Read offline_access") is False


# ---------------------------------------------------------------------------
# Rigg: en etterlignet postboks
# ---------------------------------------------------------------------------

class _Postboks:
    """Det `epost_imap.Imap` gir runden, med en liste i minnet bak."""

    def __init__(self, uidvalidity=7):
        self.uidvalidity = uidvalidity
        self.meldinger = {}            # uid -> rå bytes
        self.mottatt = {}              # uid -> dato
        self.sokt_fra = []
        self.innlogginger = []
        self.avvis = False
        self.nede = False

    def legg_til(self, raa, mottatt=None):
        import datetime as dt
        uid = max(self.meldinger, default=0) + 1
        self.meldinger[uid] = raa
        self.mottatt[uid] = mottatt or dt.datetime.now(
            dt.timezone.utc).date()
        return uid

    def kobler(self):
        boks = self

        class K:
            def __init__(self, tjeneste, bruker, passord):
                from plan.epost_imap import ImapAvvist, ImapForbigaende
                boks.innlogginger.append((tjeneste, bruker, passord))
                if boks.nede:
                    raise ImapForbigaende("OSError")
                if boks.avvis:
                    raise ImapAvvist("avvist")

            def velg(self):
                return boks.uidvalidity, max(boks.meldinger, default=0) + 1

            def nye(self, etter, maks):
                return sorted(u for u in boks.meldinger if u > etter)[:maks]

            def siden(self, dato):
                boks.sokt_fra.append(dato)
                return sorted(u for u in boks.meldinger
                              if boks.mottatt[u] >= dato)

            def hent(self, uid):
                return boks.meldinger[uid]

            def lukk(self):
                pass
        return K


def _imap_kilde(m, postboks=None):
    from api.epost_kilde import IMAP_SCOPE
    from db import kryptering
    postboks = postboks or f"felles-{secrets.token_hex(4)}@gmail.example"
    _sett_kontekst(m, TENANT)
    key_id, dek = kryptering.hent_eller_opprett_aktiv_dek(m, TENANT)
    ct, nonce = kryptering.krypter(
        dek, {"imap_tjeneste": "gmail", "imap_passord": PASSORD},
        TENANT, key_id)
    kid = m.execute(
        "INSERT INTO epost_kilde (tenant, leverandor, postboks,"
        " auth_kryptert, nonce, key_id, scope) VALUES"
        " (%s,'imap',%s,%s,%s,%s,%s) RETURNING kilde_id",
        (TENANT, postboks, ct, nonce, key_id, IMAP_SCOPE)).fetchone()[0]
    m.commit()
    return kid, postboks, dek


def _kilde(m, kid):
    _sett_kontekst(m, TENANT)
    r = m.execute("SELECT status, delta_token, sist_hentet_ts FROM epost_kilde"
                  " WHERE tenant=%s AND kilde_id=%s", (TENANT, kid)).fetchone()
    n = m.execute("SELECT count(*) FROM epost_melding WHERE tenant=%s"
                  " AND kilde_id=%s", (TENANT, kid)).fetchone()[0]
    m.rollback()
    return r, n


def _mine(res, kid):
    return [r for r in res["resultater"] if r["kilde"] == str(kid)[:8]]


# ---------------------------------------------------------------------------
# 2–4. Innhentingen
# ---------------------------------------------------------------------------

@pg_plan
def test_forste_runde_starter_fra_naa_og_neste_henter_det_nye(
        migrator, miljo, app, monkeypatch, capsys):
    from db import kryptering
    from plan.epost_imap import kjor_en_runde
    _m365(monkeypatch)
    kid, postboks, dek = _imap_kilde(migrator)
    boks = _Postboks()
    for i in range(3):                       # gammel post, FØR tilkoblingen
        boks.legg_til(_raa(emne=f"Gammel {i}"))
    pa = _pa()
    try:
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        mine = _mine(res, kid)
        assert mine and mine[0]["nye"] == 0 and mine[0]["sett"] == 0, res
        assert mine[0]["startet_fra"] == "naa"
        (status, cursor, hentet), antall = _kilde(migrator, kid)
        assert status == "aktiv" and cursor == "imap:7:3" and antall == 0
        assert hentet is not None
        assert boks.innlogginger[-1] == ("gmail", postboks, PASSORD)

        hemmelig = "Fortrolig-" + secrets.token_hex(5)
        boks.legg_til(_raa(emne=hemmelig, tekst=hemmelig,
                           mid="<ny1@mail.example>"))
        boks.legg_til(_raa(emne="Ny to", mid="<ny2@mail.example>",
                           vedlegg=True))
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        mine = _mine(res, kid)
        assert mine[0]["sett"] == 2 and mine[0]["nye"] == 2, res
        (status, cursor, _h), antall = _kilde(migrator, kid)
        assert cursor == "imap:7:5" and antall == 2

        _sett_kontekst(migrator, TENANT)
        rader = migrator.execute(
            "SELECT leverandor_melding_id, kropp_kryptert, nonce, key_id,"
            " har_vedlegg, epost_melding::text FROM epost_melding"
            " WHERE tenant=%s AND kilde_id=%s ORDER BY mottatt_ts,"
            " leverandor_melding_id", (TENANT, kid)).fetchall()
        migrator.rollback()
        assert sorted(r[0] for r in rader) == ["<ny1@mail.example>",
                                               "<ny2@mail.example>"]
        assert sorted(r[4] for r in rader) == [False, True]
        for r in rader:
            assert hemmelig not in r[5], "klartekst i basen"
        en = [r for r in rader if r[0] == "<ny1@mail.example>"][0]
        klar = kryptering.dekrypter(dek, bytes(en[1]), bytes(en[2]),
                                    TENANT, en[3])
        assert klar["emne"] == hemmelig and klar["kropp"] == hemmelig
        assert klar["fra"] == "per@nordvik.example"

        # Samme postboks én gang til: ingenting nytt, ingenting dobbelt.
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert _mine(res, kid)[0]["nye"] == 0
        assert _kilde(migrator, kid)[1] == 2

        # Postboksen bytter uid-rom: cursoren er ugyldig, start fra nå.
        boks.uidvalidity = 8
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert _mine(res, kid)[0]["startet_fra"] == "naa"
        assert _kilde(migrator, kid)[0][1] == "imap:8:5"
    finally:
        pa.close()
    logg = capsys.readouterr().out
    for ikke in (hemmelig, PASSORD, postboks, "per@nordvik.example"):
        assert ikke not in logg, "persondata eller passord i loggen"


def _be_om(m, kid, omfang):
    _sett_kontekst(m, TENANT)
    m.execute("UPDATE epost_kilde SET historikk_onske=%s"
              " WHERE tenant=%s AND kilde_id=%s", (omfang, TENANT, kid))
    m.commit()


def _onske(m, kid):
    _sett_kontekst(m, TENANT)
    v = m.execute("SELECT historikk_onske FROM epost_kilde"
                  " WHERE tenant=%s AND kilde_id=%s",
                  (TENANT, kid)).fetchone()[0]
    m.rollback()
    return v


@pg_plan
def test_eldre_epost_hentes_bare_naar_kunden_ber_om_det(
        migrator, miljo, app, monkeypatch):
    """257. MUTASJONER SOM DREPER DENNE: la «30d» hente alt, la ønsket
    bli stående etter runden (da hentes alt om igjen hver runde), la et
    ønske om eldre e-post miste det som kom etterpå, lagre en melding to
    ganger."""
    import datetime as dt

    from plan.epost_imap import HISTORIKK_DAGER, imap_dato, kjor_en_runde
    assert imap_dato(dt.date(2026, 12, 1)) == "01-Dec-2026"
    _m365(monkeypatch)
    kid, _postboks, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    idag = dt.datetime.now(dt.timezone.utc).date()
    boks.legg_til(_raa(emne="I fjor", mid="<gammel1@mail.example>"),
                  idag - dt.timedelta(days=400))
    boks.legg_til(_raa(emne="For to mnd", mid="<gammel2@mail.example>"),
                  idag - dt.timedelta(days=60))
    boks.legg_til(_raa(emne="Forrige uke", mid="<uke@mail.example>"),
                  idag - dt.timedelta(days=7))
    pa = _pa()

    def runde():
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        return _mine(res, kid)[0]

    def ider():
        _sett_kontekst(migrator, TENANT)
        r = migrator.execute(
            "SELECT leverandor_melding_id FROM epost_melding"
            " WHERE tenant=%s AND kilde_id=%s", (TENANT, kid)).fetchall()
        migrator.rollback()
        return sorted(x[0] for x in r)
    try:
        # Uten et ønske: fra nå, som før.
        assert runde()["startet_fra"] == "naa" and ider() == []
        boks.legg_til(_raa(emne="Ny", mid="<ny@mail.example>"))
        assert runde()["nye"] == 1 and ider() == ["<ny@mail.example>"]

        # 30 DAGER: bare forrige uke kommer i tillegg — og det nye som
        # alt er hentet, lagres ikke to ganger.
        _be_om(migrator, kid, "30d")
        ut = runde()
        assert ut["historikk"] == "30d" and ut["nye"] == 1, ut
        assert ut["sett"] == 2, ut
        assert boks.sokt_fra[-1] == idag - dt.timedelta(days=HISTORIKK_DAGER)
        assert ider() == ["<ny@mail.example>", "<uke@mail.example>"]
        assert _onske(migrator, kid) is None, "ønsket ble stående"
        assert _kilde(migrator, kid)[0][1] == "imap:7:4"
        ut = runde()
        assert "historikk" not in ut and ut["sett"] == 0, ut

        # HELE POSTBOKSEN: resten kommer, og ingenting dobles.
        _be_om(migrator, kid, "alt")
        ut = runde()
        assert ut["historikk"] == "alt" and ut["nye"] == 2, ut
        assert ider() == ["<gammel1@mail.example>", "<gammel2@mail.example>",
                          "<ny@mail.example>", "<uke@mail.example>"]
        assert _onske(migrator, kid) is None
        assert _kilde(migrator, kid)[1] == 4

        # Det som kommer ETTER ønsket, hentes som ellers.
        boks.legg_til(_raa(emne="Enda en", mid="<sist@mail.example>"))
        assert runde()["nye"] == 1 and len(ider()) == 5
    finally:
        pa.close()


@pg_plan
def test_et_onske_paa_en_fersk_kilde_henter_fra_forste_runde(
        migrator, miljo, app, monkeypatch):
    """Kunden kobler til og ber om hele postboksen før første runde."""
    from plan.epost_imap import kjor_en_runde
    _m365(monkeypatch)
    kid, _postboks, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    for i in range(3):
        boks.legg_til(_raa(emne=f"Gammel {i}"))
    _be_om(migrator, kid, "alt")
    pa = _pa()
    try:
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        ut = _mine(res, kid)[0]
        assert ut["nye"] == 3 and "startet_fra" not in ut, ut
        (_s, cursor, _h), antall = _kilde(migrator, kid)
        assert cursor == "imap:7:3" and antall == 3
    finally:
        pa.close()


@pg
def test_kunden_ber_om_eldre_epost_fra_siden(migrator, miljo, klient, token):
    """Endepunktet skriver ØNSKET, aldri cursoren, og bare for en aktiv
    IMAP-kilde i eget firma. MUTASJONER: slipp en leser inn, godta et
    ukjent omfang, la en Microsoft-kilde få ønsket."""
    kid, _postboks, _dek = _imap_kilde(migrator)
    tok, _ = token(rolle="admin",
                   scopes=("epost:read", "epost:kilde:administrer"))
    les, _ = token(rolle="leser", scopes=("epost:read",))

    def be(t, k, kropp):
        return klient.post(f"/v1/epost/kilder/{k}/historikk", json=kropp,
                           headers={"authorization": f"Bearer {t}"})
    assert be(les, kid, {"omfang": "30d"}).status_code == 403
    assert be(tok, kid, {"omfang": "alt-sammen"}).status_code == 400
    assert be(tok, kid, {}).status_code == 400
    assert _onske(migrator, kid) is None

    r = be(tok, kid, {"omfang": "30d"})
    assert r.status_code == 200, r.text
    assert r.json()["historikk_onske"] == "30d"
    assert _onske(migrator, kid) == "30d"
    assert _kilde(migrator, kid)[0][1] is None, "endepunktet rørte cursoren"

    rad = [k for k in klient.get(
        "/v1/epost/kilder", headers={"authorization": f"Bearer {tok}"}
    ).json()["kilder"] if k["kilde_id"] == str(kid)][0]
    assert rad["kan_hente_eldre"] is True
    assert rad["historikk_onske"] == "30d"

    import uuid
    assert be(tok, uuid.uuid4(), {"omfang": "alt"}).status_code == 404
    _sett_kontekst(migrator, TENANT)
    m365 = migrator.execute(
        "INSERT INTO epost_kilde (tenant, leverandor, postboks,"
        " auth_kryptert, nonce, key_id, scope)"
        " SELECT tenant, 'm365', %s, auth_kryptert, nonce, key_id, scope"
        " FROM epost_kilde WHERE tenant=%s AND kilde_id=%s"
        " RETURNING kilde_id",
        (f"ms-{secrets.token_hex(4)}@acme.example", TENANT, kid)
    ).fetchone()[0]
    migrator.commit()
    assert be(tok, m365, {"omfang": "alt"}).status_code == 404
    assert _onske(migrator, m365) is None


@pg_plan
def test_avvist_innlogging_feiler_kilden_og_brudd_rorer_ingenting(
        migrator, miljo, app, monkeypatch):
    from plan.epost_imap import kjor_en_runde
    _m365(monkeypatch)
    kid, _pb, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    pa = _pa()
    try:
        boks.nede = True
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert "forbigaende" in _mine(res, kid)[0]
        assert _kilde(migrator, kid)[0][0] == "aktiv"

        boks.nede, boks.avvis = False, True
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert _mine(res, kid)[0]["feilet"] == "innlogging"
        assert _kilde(migrator, kid)[0][0] == "feilet"
        # En feilet kilde er ikke kandidat lenger.
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert _mine(res, kid) == []
    finally:
        pa.close()


@pg_plan
def test_de_to_veiene_deler_ikke_kandidater(migrator, miljo, app,
                                           monkeypatch):
    """En IMAP-kilde i Microsoft-runden ville fått et tokenforsøk og blitt
    satt `feilet`. Dørene skiller dem."""
    from plan import epost, epost_imap

    from .test_m6_inntak_port import _kilde as _m365_kilde
    _m365(monkeypatch)
    imap_kid, _pb, _dek = _imap_kilde(migrator)
    m365_kid, _key, _d = _m365_kilde(migrator)
    pa = _pa()
    try:
        ms = {str(r[1]) for r in epost.kandidater(pa, 200)}
        im = {str(r[1]) for r in epost_imap.kandidater(pa, 200)}
        assert str(m365_kid) in ms and str(imap_kid) not in ms
        assert str(imap_kid) in im and str(m365_kid) not in im
        kall = []
        res = epost.kjor_en_runde(
            app.tjeneste, pa, veksler=_veksler({}),
            graf=lambda a, url, **k: kall.append(url) or {
                "value": [], "@odata.deltaLink": "x"})
        assert not [r for r in res["resultater"]
                    if r["kilde"] == str(imap_kid)[:8]]
    finally:
        pa.close()
    assert _kilde(migrator, imap_kid)[0][0] == "aktiv"


# ---------------------------------------------------------------------------
# 5. Utsendingen
# ---------------------------------------------------------------------------

@pg_plan
def test_svaret_gaar_ut_over_smtp_i_traaden_en_gang(migrator, miljo, app,
                                                   klient, token,
                                                   monkeypatch):
    from plan import epost
    from plan.epost_imap import ImapForbigaende, kjor_en_runde

    from .test_m6_svarutkast_port import SVAR, _adm, _post
    _m365(monkeypatch)
    kid, postboks, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    pa = _pa()
    sendt = []

    def sender(tjeneste, bruker, passord, melding):
        sendt.append((tjeneste, bruker, passord, melding))

    try:
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(), sender=sender)
        boks.legg_til(_raa(mid="<sporsmaal@mail.example>", emne="Befaring"))
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(), sender=sender)
        _sett_kontekst(migrator, TENANT)
        mid = migrator.execute(
            "SELECT melding_id FROM epost_melding WHERE tenant=%s"
            " AND kilde_id=%s", (TENANT, kid)).fetchone()[0]
        migrator.rollback()

        tok = _adm(token)
        uid = _post(klient, tok, f"/v1/epost/meldinger/{mid}/svarutkast",
                    {"tekst": SVAR}).json()["utkast_id"]
        r = _post(klient, tok, f"/v1/epost/utkast/{uid}/send", {})
        assert r.status_code == 200 and r.json()["status"] == "sendes", r.text

        # Microsoft-senderen tar den ALDRI: feil vei ville postet til Graph.
        graph = []
        epost.send_runde(app.tjeneste, pa, veksler=_veksler({}),
                         poster=lambda a, url, k: graph.append(url))
        assert graph == []

        # Et nettverksbrudd FØR noe er tatt imot: utkastet står i kø.
        def nede(*a):
            raise ImapForbigaende("OSError")
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=nede)
        mine = [x for x in res["svar"]["resultater"]
                if x["utkast"] == str(uid)[:8]]
        assert mine and "forbigaende" in mine[0], res

        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=sender)
        mine = [x for x in res["svar"]["resultater"]
                if x["utkast"] == str(uid)[:8]]
        assert mine and mine[0].get("sendt") is True, res
        assert len(sendt) == 1
        tjeneste, bruker, passord, melding = sendt[0]
        assert (tjeneste, bruker, passord) == ("gmail", postboks, PASSORD)
        assert melding["From"] == postboks
        assert melding["To"] == "per@nordvik.example"
        assert melding["Subject"] == "Re: Befaring"
        assert melding["In-Reply-To"] == "<sporsmaal@mail.example>"
        assert melding.get_content().strip() == SVAR

        # Runde to: ikke kandidat lenger — svaret går ikke to ganger.
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=sender)
        assert not [x for x in res["svar"]["resultater"]
                    if x["utkast"] == str(uid)[:8]]
        assert len(sendt) == 1
    finally:
        pa.close()


@pg_plan
def test_en_usikker_smtp_feil_sendes_aldri_paa_nytt(migrator, miljo, app,
                                                   klient, token,
                                                   monkeypatch):
    """Vet vi ikke om serveren tok imot, skal svaret IKKE gå en gang til av
    seg selv: et menneske ser det som feilet og avgjør."""
    import smtplib

    from plan.epost_imap import kjor_en_runde

    from .test_m6_svarutkast_port import SVAR, _adm, _post
    _m365(monkeypatch)
    kid, _pb, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    pa = _pa()
    forsok = []

    def usikker(*a):
        forsok.append(1)
        raise smtplib.SMTPServerDisconnected("brutt midt i DATA")

    try:
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                      sender=usikker)
        boks.legg_til(_raa())
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                      sender=usikker)
        _sett_kontekst(migrator, TENANT)
        mid = migrator.execute(
            "SELECT melding_id FROM epost_melding WHERE tenant=%s"
            " AND kilde_id=%s", (TENANT, kid)).fetchone()[0]
        migrator.rollback()
        tok = _adm(token)
        uid = _post(klient, tok, f"/v1/epost/meldinger/{mid}/svarutkast",
                    {"tekst": SVAR}).json()["utkast_id"]
        _post(klient, tok, f"/v1/epost/utkast/{uid}/send", {})
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=usikker)
        mine = [x for x in res["svar"]["resultater"]
                if x["utkast"] == str(uid)[:8]]
        assert mine and mine[0]["feilet"] == "smtp_usikker", res
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                      sender=usikker)
        assert len(forsok) == 1, "svaret ble forsøkt sendt to ganger"
    finally:
        pa.close()


# ---------------------------------------------------------------------------
# 6. Tilkoblingen
# ---------------------------------------------------------------------------

def _koble(klient, tok, kropp):
    return klient.post("/v1/epost/kilder/imap", json=kropp, headers={
        "authorization": f"Bearer {tok}",
        "Idempotency-Key": "imap-" + secrets.token_hex(8)})


@pg
@dekker("imap_innlogging_avvist")
@dekker("imap_utilgjengelig")
def test_tilkoblingen_prover_innloggingen_for_noe_lagres(
        migrator, miljo, klient, token, monkeypatch):
    from plan import epost_imap
    tok, _ = token(rolle="admin",
                   scopes=("epost:read", "epost:kilde:administrer"))
    postboks = f"Felles-{secrets.token_hex(4)}@Gmail.example"
    forsok = []

    def antall():
        _sett_kontekst(migrator, TENANT)
        n = migrator.execute(
            "SELECT count(*) FROM epost_kilde WHERE tenant=%s AND postboks=%s",
            (TENANT, postboks.lower())).fetchone()[0]
        migrator.rollback()
        return n

    def avvist(tjeneste, bruker, passord):
        forsok.append((tjeneste, bruker, passord))
        raise epost_imap.ImapAvvist("nei")
    monkeypatch.setattr(epost_imap, "prov_innlogging", avvist)

    # Et vanlig kontopassord tas ALDRI imot — det når ikke engang Google.
    for ikke in ("Sommer2026!", "", None, "abcdefghijklmno"):
        r = _koble(klient, tok, {"postboks": postboks, "passord": ikke})
        assert r.status_code == 400, (ikke, r.text)
    assert forsok == []
    r = _koble(klient, tok, {"postboks": "ikke en adresse",
                             "passord": PASSORD})
    assert r.status_code == 400
    r = _koble(klient, tok, {"postboks": postboks, "passord": PASSORD,
                             "tjeneste": "imap.ond.example"})
    assert r.status_code == 400 and forsok == []

    # Google sier nei: ingenting lagres.
    r = _koble(klient, tok, {"postboks": postboks,
                             "passord": "abcd efgh ijkl mnop"})
    assert r.status_code == 400, r.text
    assert r.json()["feil"] == "imap_innlogging_avvist"
    assert forsok == [("gmail", postboks.lower(), PASSORD)]
    assert antall() == 0

    def nede(*a):
        raise epost_imap.ImapForbigaende("OSError")
    monkeypatch.setattr(epost_imap, "prov_innlogging", nede)
    r = _koble(klient, tok, {"postboks": postboks, "passord": PASSORD})
    assert r.status_code == 502 and antall() == 0
    assert r.json()["feil"] == "imap_utilgjengelig"

    # Google sier ja: kilden finnes, kryptert, og passordet kommer ikke ut.
    monkeypatch.setattr(epost_imap, "prov_innlogging", lambda *a: None)
    r = _koble(klient, tok, {"postboks": postboks,
                             "passord": "abcd efgh ijkl mnop"})
    assert r.status_code == 200, r.text
    assert PASSORD not in r.text
    assert r.json()["leverandor"] == "imap" and antall() == 1
    _sett_kontekst(migrator, TENANT)
    rad = migrator.execute(
        "SELECT auth_kryptert, scope, status FROM epost_kilde WHERE tenant=%s"
        " AND postboks=%s", (TENANT, postboks.lower())).fetchone()
    migrator.rollback()
    assert PASSORD.encode() not in bytes(rad[0])
    assert rad[1] == "imap smtp" and rad[2] == "aktiv"
    r = klient.get("/v1/epost/kilder",
                   headers={"authorization": f"Bearer {tok}"})
    assert PASSORD not in r.text
    mine = [k for k in r.json()["kilder"]
            if k["postboks"] == postboks.lower()]
    assert mine and mine[0]["kan_svare"] is True
    assert mine[0]["leverandor"] == "imap"

    # En leser kan ikke koble til.
    les, _ = token(rolle="leser", scopes=("epost:read",))
    assert _koble(klient, les, {"postboks": postboks,
                                "passord": PASSORD}).status_code == 403


# ---------------------------------------------------------------------------
# Ryddingen 2/12: køen viser navnet, og en adresseregel kan lagres på nytt.
# ---------------------------------------------------------------------------

@pg_plan
def test_koen_viser_avsenderens_navn_bare_med_innholdsscopet(
        migrator, miljo, app, klient, token, monkeypatch):
    """Eier 2/12: køen viste «e****@…» mens E-post-siden viste navnet på
    samme melding. MUTASJONEN SOM DREPER DENNE: gi navnet til den som
    ikke har `kundeservice:innhold`."""
    from plan.epost_imap import kjor_en_runde
    _m365(monkeypatch)
    kid, _postboks, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    pa = _pa()
    try:
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                      sender=lambda *a: None)
        mid = f"<navn-{secrets.token_hex(5)}@mail.example>"
        boks.legg_til(_raa(fra="Kari Nordvik <kari@nordvik.example>",
                           emne="Tilbud", mid=mid))
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert _mine(res, kid)[0]["nye"] == 1, res
    finally:
        pa.close()

    def koen(scopes):
        tok, _ = token(rolle="admin", scopes=scopes)
        r = klient.get("/v1/kundeservice",
                       headers={"authorization": f"Bearer {tok}"})
        assert r.status_code == 200, r.text
        return [h for h in r.json()["koe"] if h["ekstern_ref"] == mid]

    med = koen(("decisions:read", "kundeservice:innhold"))
    assert len(med) == 1 and med[0]["avsender_navn"] == "Kari Nordvik"
    assert med[0]["avsender_maske"] == "k****@nordvik.example"
    uten = koen(("decisions:read",))
    assert len(uten) == 1 and "avsender_navn" not in uten[0]
    assert "Kari" not in json.dumps(uten[0])


@pg
def test_en_adresseregel_kan_lagres_paa_nytt_som_hash(
        migrator, miljo, klient, token):
    """«Gjør avsenderen stille» sender sakens `avsender_hash`, og en
    regel som alt finnes kommer tilbake som hashen. Før ble begge avvist
    med 400 (kravet om «@»), så et sett med én adresseregel kunne aldri
    endres. MUTASJONEN: fjern hash-grenen i `sett_stilleregler`."""
    import hashlib
    tok, _ = token(rolle="admin",
                   scopes=("decisions:read", "bestilling:opprett"))

    def sett(regler):
        return klient.post("/v1/kundeservice/stilleregler",
                           json={"regler": regler}, headers={
                               "authorization": f"Bearer {tok}",
                               "Idempotency-Key": secrets.token_hex(16)})

    def les():
        r = klient.get("/v1/kundeservice/stilleregler",
                       headers={"authorization": f"Bearer {tok}"})
        assert r.status_code == 200, r.text
        return sorted((x["art"], x["monster"], x["handlingstype"])
                      for x in r.json()["regler"])
    adr = f"Varsel-{secrets.token_hex(4)}@Leverandor.example"
    h = hashlib.sha256(adr.strip().lower().encode()).hexdigest()
    try:
        r = sett([{"art": "adresse", "monster": adr}])
        assert r.status_code in (200, 201), r.text
        assert les() == [("adresse", h, "til_info")]
        # Hele settet tilbake, med hashen — pluss en ny regel.
        r = sett([{"art": "adresse", "monster": h, "handlingstype": "til_info"},
                  {"art": "domene", "monster": "nyhet.example",
                   "handlingstype": "nyhetsbrev"}])
        assert r.status_code in (200, 201), r.text
        assert les() == [("adresse", h, "til_info"),
                         ("domene", "nyhet.example", "nyhetsbrev")]
        # Noe som verken er adresse eller hash, er fortsatt feilformet.
        assert sett([{"art": "adresse", "monster": "ikke-en-adresse"}]
                    ).status_code == 400
    finally:
        sett([])


# ---------------------------------------------------------------------------
# 259: automatisk e-post blir ikke en åpen henvendelse.
# ---------------------------------------------------------------------------

def test_automatisk_er_det_meldingen_selv_sier():
    """Rene fakta i meldingen — aldri innholdet. MUTASJONER: la et brev
    som NEVNER «noreply» i teksten telle, la `Auto-Submitted: no` telle,
    la «svar@» treffe «ikke-svar»-mønsteret."""
    from plan.epost_imap import automatisk_grunn, tolk

    def grunn(fra, **hoder):
        m = tolk(_raa(fra=fra, hoder=hoder,
                      tekst="Skriv til noreply@x.example om nyhetsbrevet"),
                 7, 1)
        return automatisk_grunn(m, m["from"]["emailAddress"]["address"])
    assert grunn("Per <per@nordvik.example>") is None
    assert grunn("Svar <svar@nordvik.example>") is None
    assert grunn("Per <per@nordvik.example>",
                 **{"Auto-Submitted": "no"}) is None
    assert grunn("Per <per@nordvik.example>",
                 **{"Auto-Submitted": "auto-replied"}) == "autosvar"
    assert grunn("Nytt <nytt@butikk.example>", **{
        "List-Unsubscribe": "<mailto:av@butikk.example>"}) == "liste"
    assert grunn("Nytt <nytt@butikk.example>",
                 **{"Precedence": "bulk"}) == "masseutsending"
    for adr in ("no-reply@accounts.example", "noreply@x.example",
                "NoReply+abc@x.example", "do_not_reply@x.example",
                "ikke-svar@kommune.example", "MAILER-DAEMON@x.example"):
        assert grunn(f"System <{adr}>") == "noreply", adr
    # Uten hoder teller bare avsenderen.
    assert automatisk_grunn({}, "kari@nordvik.example") is None
    assert automatisk_grunn({}, "noreply@nordvik.example") == "noreply"


@pg_plan
def test_automatisk_epost_klassifiseres_idet_den_kommer_inn(
        migrator, miljo, app, monkeypatch):
    """Eier 2/12: et Google-varsel sto som åpen henvendelse. Nå legges
    det i den stille gruppen av seg selv — og et brev fra en kunde røres
    ikke. MUTASJONER: klassifiser alt, klassifiser ingenting, la
    kill-switchen stå uten virkning."""
    from api.kundeservice import _utled
    from plan.epost_imap import kjor_en_runde
    _m365(monkeypatch)
    kid, _postboks, _dek = _imap_kilde(migrator)
    boks = _Postboks()
    pa = _pa()
    merke = secrets.token_hex(4)
    ider = {n: f"<{n}-{merke}@mail.example>"
            for n in ("kunde", "liste", "noreply", "av")}

    def dom(navn):
        hid = _utled("henvendelse", TENANT, f"epost:{ider[navn]}")
        _sett_kontekst(migrator, TENANT)
        r = migrator.execute(
            "SELECT handlingstype, kilde, opprettet_av FROM klassifisering"
            " WHERE tenant=%s AND henvendelse_id=%s", (TENANT, hid)).fetchone()
        finnes = migrator.execute(
            "SELECT 1 FROM henvendelse WHERE tenant=%s AND henvendelse_id=%s",
            (TENANT, hid)).fetchone()
        migrator.rollback()
        assert finnes, f"{navn}: ingen henvendelse"
        return r
    try:
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                      sender=lambda *a: None)
        boks.legg_til(_raa(mid=ider["kunde"]))
        boks.legg_til(_raa(fra="Butikken <nytt@butikk.example>",
                           mid=ider["liste"], hoder={
                               "List-Unsubscribe": "<mailto:av@butikk.example>"}))
        boks.legg_til(_raa(fra="Konto <no-reply@accounts.example>",
                           mid=ider["noreply"]))
        res = kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                            sender=lambda *a: None)
        assert _mine(res, kid)[0]["nye"] == 3, res
        assert _mine(res, kid)[0]["automatiske"] == 2, res
        assert dom("kunde") is None
        assert dom("liste") == ("nyhetsbrev", "regel", "agent:autopost")
        assert dom("noreply") == ("til_info", "regel", "agent:autopost")
        # Cursoren flyttet seg forbi alle tre: døren veltet ikke runden.
        assert _kilde(migrator, kid)[0][1] == "imap:7:3"

        monkeypatch.setenv("DISPONIT_AUTOPOST", "av")
        boks.legg_til(_raa(fra="Konto <no-reply@accounts.example>",
                           mid=ider["av"]))
        kjor_en_runde(app.tjeneste, pa, kobler=boks.kobler(),
                      sender=lambda *a: None)
        assert dom("av") is None
    finally:
        pa.close()
