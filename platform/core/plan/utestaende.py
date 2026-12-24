"""Påminnelsene om ubetalte fakturaer ut av huset (278).

Planrunden går hvert femte minutt. Køen her er BARE det et menneske har
trykket «Send påminnelse» på — ingenting legges i kø av seg selv. Brevet
går fra firmaets EGEN postboks (IMAP/Gmail-koblingen), med samme sender
som tilbudene (270) og svarene i Kundeservice (`epost_imap.send_smtp`).

EN PÅMINNELSE GÅR ALDRI TO GANGER. Er det usikkert om serveren tok imot
brevet, kvitteres det som `smtp_usikker` og et menneske ser det som
feilet. Bare det som helt sikkert IKKE gikk (ingen forbindelse), blir
stående i kø.

BREVET ER EN VENNLIG PÅMINNELSE. Ingen gebyr, ingen rente, ingen trussel
om inkasso: inkassovarsel har formkrav i loven, og hører hjemme i
regnskapssystemet eller hos et byrå.

KUNDENS ADRESSE åpnes her, i prosessen som har firmaets nøkkel, og lever
i minnet så lenge sendingen varer. Den logges aldri.
"""
from __future__ import annotations

import email.utils
import json
import smtplib
from email.message import EmailMessage

from plan.kundetilbud import _en_linje, _hilsen, _postboks, dato, kr

AKTOR = "utestaende"
_AAD_KUNDE = b"utestaende:kunde"


def brevtekst(f: dict) -> str:
    """Ren tekst: den leses likt i alle e-postlesere."""
    nr = _en_linje(f["fakturanr"])
    apning = (f"Vi kan ikke se at faktura {nr} på {kr(f['belop_ore'])}, "
              f"med forfall {dato(f['forfall'])}, er betalt.")
    if f["purret_antall"] >= 1:
        apning = (f"Vi minner igjen om faktura {nr} på {kr(f['belop_ore'])}, "
                  f"som forfalt {dato(f['forfall'])}. Vi kan fortsatt ikke "
                  "se at den er betalt.")
    deler = [f"Hei {_en_linje(f['kunde_navn'])},", apning]
    if (f.get("betalingsinfo") or "").strip():
        deler.append(f["betalingsinfo"].strip())
    deler += [
        "Har dere alt betalt, kan dere se bort fra denne påminnelsen. Er "
        "noe uklart med fakturaen, holder det med et kort svar på denne "
        "e-posten.",
        _hilsen(f)]
    return "\n\n".join(deler) + "\n"


def bygg(postboks: str, til: str, f: dict) -> EmailMessage:
    m = EmailMessage()
    navn = _en_linje(f.get("avsender_navn"))
    m["From"] = email.utils.formataddr((navn, postboks)) if navn else postboks
    m["To"] = til
    m["Subject"] = f"Påminnelse: faktura {_en_linje(f['fakturanr'])}"
    m["Date"] = email.utils.formatdate(localtime=False)
    m["Message-ID"] = email.utils.make_msgid(
        domain=postboks.rpartition("@")[2] or None)
    m.set_content(brevtekst(f))
    return m


def send_ett(conn, rad, *, sender=None) -> dict:
    """Én sending. `sender` er testsnittet."""
    from api.epost_kilde import KildeFeil, hent_imap_tilgang
    from db import kryptering
    from db.pg import sett_kontekst
    from plan import epost_imap
    sender = sender or epost_imap.send_smtp
    tenant, sending_id = rad
    rid = f"utestaende-{sending_id}"
    ut = {"sending": int(sending_id)}

    def ferdig(grunn):
        sett_kontekst(conn, tenant, AKTOR, rid)
        conn.execute("SELECT utestaende_sending_ferdig(%s,%s,%s)",
                     (tenant, sending_id, grunn))
        conn.commit()
        ut["sendt" if grunn is None else "feilet"] = grunn or True
        return ut

    sett_kontekst(conn, tenant, AKTOR, rid)
    r = conn.execute("SELECT * FROM utestaende_for_sending(%s,%s)",
                     (tenant, sending_id)).fetchone()
    if r is None or r[0] != "koet":
        conn.rollback()
        ut["hoppet"] = "borte" if r is None else r[0]
        return ut
    f = {"status": r[2], "fakturanr": r[3], "kunde_navn": r[4],
         "belop_ore": int(r[8]), "forfall": r[9],
         "purret_antall": int(r[10]), "avsender_navn": r[11],
         "signatur": r[12], "betalingsinfo": r[13]}
    # Tilstanden kan ha endret seg siden den ble lagt i kø: en faktura som
    # er betalt i mellomtiden, skal ikke purres.
    if f["status"] != "apen":
        conn.rollback()
        return ferdig("avgjort")
    try:
        til = kryptering.dekrypter(
            kryptering.hent_dek(conn, tenant, r[7]), bytes(r[5]),
            bytes(r[6]), tenant, r[7], ekstra_aad=_AAD_KUNDE)["e"]
    except Exception:                                       # noqa: BLE001
        conn.rollback()
        return ferdig("mottaker_uleselig")
    if not isinstance(til, str) or "@" not in til:
        conn.rollback()
        return ferdig("mottaker_uleselig")
    boks = _postboks(conn, tenant)
    if boks is None:
        conn.rollback()
        return ferdig("ingen_postboks")
    try:
        tilgang = hent_imap_tilgang(conn, tenant, boks[0])
    except KildeFeil:
        conn.rollback()
        return ferdig("tilgang_avvist")
    except epost_imap.ImapForbigaende as e:
        conn.rollback()
        ut["forbigaende"] = str(e)[:40]
        return ut
    conn.rollback()
    melding = bygg(boks[1], til.strip(), f)
    try:
        sender(tilgang["tjeneste"], tilgang["bruker"], tilgang["passord"],
               melding)
    except epost_imap.ImapAvvist:
        return ferdig("tilgang_avvist")
    except epost_imap.ImapForbigaende as e:
        # DRIFT: ingenting ble tatt imot. Står i kø til neste runde.
        ut["forbigaende"] = str(e)[:40]
        return ut
    except smtplib.SMTPRecipientsRefused:
        return ferdig("mottaker_avvist")
    except Exception as e:                                  # noqa: BLE001
        # USIKKERT om serveren tok imot: aldri et nytt forsøk av seg selv.
        ut["usikker"] = type(e).__name__
        return ferdig("smtp_usikker")
    return ferdig(None)


def kjor_en_runde(tjeneste, conn, *, sender=None) -> dict:
    conn.rollback()
    rader = conn.execute(
        "SELECT * FROM utestaende_sendekandidater(%s)", (20,)).fetchall()
    conn.rollback()
    res = [send_ett(conn, r, sender=sender) for r in rader]
    ut = {"plukket": len(res), "resultater": res}
    if res:
        print(json.dumps({"hendelse": "utestaende_runde", **ut}),
              flush=True)
    return ut
