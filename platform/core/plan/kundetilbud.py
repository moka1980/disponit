"""Tilbudene ut av huset (270): selve tilbudet, og ÉN påminnelse.

Planrunden går hvert femte minutt. Her skjer to ting:

  1. `kundetilbud_ko_purringer` legger en påminnelse i kø for tilbud som
     har ligget ubesvart i N dager og fortsatt gjelder.
  2. Køen sendes — fra firmaets EGEN postboks (IMAP/Gmail-koblingen), med
     samme sender som svarene i Kundeservice (`epost_imap.send_smtp`).

ET TILBUD GÅR ALDRI TO GANGER. Er det usikkert om serveren tok imot
brevet, kvitteres det som `smtp_usikker` og et menneske ser det som
feilet — å prøve igjen av seg selv kunne gitt kunden to tilbud. Bare det
som helt sikkert IKKE gikk (ingen forbindelse), blir stående i kø.

KUNDENS ADRESSE åpnes her, i prosessen som har firmaets nøkkel, og lever
i minnet så lenge sendingen varer. Den logges aldri.
"""
from __future__ import annotations

import email.utils
import json
import re
import smtplib
from datetime import date
from decimal import Decimal
from email.message import EmailMessage

AKTOR = "kundetilbud"
_AAD_KUNDE = b"kundetilbud:kunde"
MVA_PROSENT = 25


def kr(ore: int) -> str:
    """1250000 -> «12 500,00 kr» (norsk: mellomrom og komma)."""
    hele, rest = divmod(abs(int(ore)), 100)
    tusen = f"{hele:,}".replace(",", " ")
    return f"{'-' if ore < 0 else ''}{tusen},{rest:02d} kr"


def dato(d) -> str:
    return d.strftime("%d.%m.%Y")


def _antall(a) -> str:
    """2.50 -> «2,5», 3.00 -> «3»."""
    t = format(Decimal(str(a)).normalize(), "f")
    return t.replace(".", ",")


def _en_linje(tekst: str) -> str:
    """Hodefelt tåler ikke linjeskift — og et navn skal ikke kunne lage et
    nytt hode."""
    return re.sub(r"[\r\n\t]+", " ", str(tekst or "")).strip()


def _hilsen(t: dict) -> str:
    sign = (t.get("signatur") or "").strip()
    if sign:
        return sign
    navn = _en_linje(t.get("avsender_navn"))
    return "Vennlig hilsen\n" + navn if navn else "Vennlig hilsen"


def tilbudstekst(t: dict) -> str:
    """Brevet kunden får. Ren tekst: den leses likt i alle e-postlesere,
    og et tilbud er tall som skal stå under hverandre."""
    linjer = []
    for i, x in enumerate(t["linjer"], 1):
        linjer.append(f"{i}. {x['tekst']}")
        # Enheten uten antall foran: eldre linjer kan ha «1 stk» lagret.
        enhet = re.sub(r"^\d[\d.,]*\s+(?=\S)", "", str(x["enhet"]).strip())
        linjer.append(f"   {_antall(x['antall'])} {enhet} à "
                      f"{kr(x['enhetspris_ore'])} = {kr(x['sum_ore'])}")
    summen = int(t["sum_ore"])
    if t.get("mva", True):
        mva = (summen * MVA_PROSENT + 50) // 100
        # ÉTT mellomrom: e-postlesere viser brevet med proporsjonal
        # skrift, og kolonner laget av mellomrom blir en skjev trapp
        # (eiers prøvetilbud 5/12).
        summer = [f"Sum uten mva: {kr(summen)}",
                  f"Mva {MVA_PROSENT} %: {kr(mva)}",
                  f"Å betale: {kr(summen + mva)}"]
    else:
        summer = [f"Sum: {kr(summen)}"]
    deler = [f"Hei {_en_linje(t['kunde_navn'])},"]
    if (t.get("innledning") or "").strip():
        deler.append(t["innledning"].strip())
    deler += [
        f"TILBUD NR. {t['nummer']}: {_en_linje(t['tittel'])}",
        "\n".join(linjer), "\n".join(summer),
        f"Tilbudet gjelder til {dato(t['gyldig_til'])}.\n"
        "Svar på denne e-posten for å takke ja, eller hvis noe er uklart.",
        _hilsen(t)]
    return "\n\n".join(deler) + "\n"


def purretekst(t: dict) -> str:
    sendt = t.get("sendt_ts")
    naar = f" {dato(sendt)}" if sendt else ""
    return "\n\n".join([
        f"Hei {_en_linje(t['kunde_navn'])},",
        f"Vi sendte dere et tilbud{naar}: {_en_linje(t['tittel'])} "
        f"(tilbud nr. {t['nummer']}, {kr(t['sum_ore'])} uten mva). "
        f"Det gjelder til {dato(t['gyldig_til'])}.",
        "Har dere spørsmål, eller har dere bestemt dere? Et kort svar på "
        "denne e-posten holder.",
        _hilsen(t)]) + "\n"


def bygg(postboks: str, til: str, t: dict, art: str) -> EmailMessage:
    m = EmailMessage()
    navn = _en_linje(t.get("avsender_navn"))
    m["From"] = email.utils.formataddr((navn, postboks)) if navn else postboks
    m["To"] = til
    tittel = _en_linje(t["tittel"])
    m["Subject"] = (f"Påminnelse: tilbud nr. {t['nummer']} – {tittel}"
                    if art == "purring"
                    else f"Tilbud nr. {t['nummer']}: {tittel}")
    m["Date"] = email.utils.formatdate(localtime=False)
    m["Message-ID"] = email.utils.make_msgid(
        domain=postboks.rpartition("@")[2] or None)
    m.set_content(purretekst(t) if art == "purring" else tilbudstekst(t))
    return m


def _postboks(conn, tenant: str):
    """Firmaets aktive IMAP-postboks -> (kilde_id, adresse) eller None."""
    rad = conn.execute(
        "SELECT kilde_id, postboks FROM epost_kilde"
        " WHERE tenant=%s AND status='aktiv' AND leverandor='imap'"
        " ORDER BY kilde_id LIMIT 1", (tenant,)).fetchone()
    return (rad[0], rad[1]) if rad else None


def send_ett(conn, rad, *, sender=None, i_dag: date | None = None) -> dict:
    """Én sending. `sender` er testsnittet."""
    from api.epost_kilde import KildeFeil, hent_imap_tilgang
    from db import kryptering
    from db.pg import sett_kontekst
    from plan import epost_imap
    sender = sender or epost_imap.send_smtp
    tenant, sending_id = rad
    rid = f"tilbud-{sending_id}"
    ut = {"sending": int(sending_id)}

    def ferdig(grunn):
        sett_kontekst(conn, tenant, AKTOR, rid)
        conn.execute("SELECT kundetilbud_sending_ferdig(%s,%s,%s)",
                     (tenant, sending_id, grunn))
        conn.commit()
        ut["sendt" if grunn is None else "feilet"] = grunn or True
        return ut

    sett_kontekst(conn, tenant, AKTOR, rid)
    r = conn.execute("SELECT * FROM kundetilbud_for_sending(%s,%s)",
                     (tenant, sending_id)).fetchone()
    if r is None or r[0] != "koet":
        conn.rollback()
        ut["hoppet"] = "borte" if r is None else r[0]
        return ut
    t = {"art": r[1], "status": r[3], "nummer": r[4], "kunde_navn": r[5],
         "tittel": r[9], "innledning": r[10], "gyldig_til": r[11],
         "sum_ore": int(r[12]), "sendt_ts": r[13],
         "linjer": [{**x, "antall": Decimal(str(x["antall"]))}
                    for x in (r[14] if isinstance(r[14], list)
                              else json.loads(r[14]))],
         "avsender_navn": r[15], "signatur": r[16], "mva": bool(r[17])}
    ut["art"] = t["art"]
    # Tilstanden kan ha endret seg siden den ble lagt i kø.
    ventet = "sendes" if t["art"] == "tilbud" else "sendt"
    if t["status"] != ventet:
        conn.rollback()
        return ferdig("avgjort")
    if t["gyldig_til"] < (i_dag or date.today()):
        conn.rollback()
        return ferdig("utlopt")
    try:
        til = kryptering.dekrypter(
            kryptering.hent_dek(conn, tenant, r[8]), bytes(r[6]),
            bytes(r[7]), tenant, r[8], ekstra_aad=_AAD_KUNDE)["e"]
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
    melding = bygg(boks[1], til.strip(), t, t["art"])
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


def kjor_en_runde(tjeneste, conn, *, sender=None, naa=None,
                  i_dag: date | None = None) -> dict:
    conn.rollback()
    purringer = conn.execute("SELECT kundetilbud_ko_purringer(%s)",
                             (naa,)).fetchone()[0]
    conn.commit()
    rader = conn.execute(
        "SELECT * FROM kundetilbud_sendekandidater(%s)", (20,)).fetchall()
    conn.rollback()
    res = [send_ett(conn, r, sender=sender, i_dag=i_dag) for r in rader]
    ut = {"purringer_koet": int(purringer), "plukket": len(res),
          "resultater": res}
    if purringer or res:
        print(json.dumps({"hendelse": "kundetilbud_runde", **ut}),
              flush=True)
    return ut
