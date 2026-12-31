"""038 §5 (port 23) — evidensfrist-reaperen for beslutningsoppdrag.

`disponit-evidensreaper.timer` kaller `reap_evidensfrister()` (migrasjon
038). Timeren legger INGEN logikk oppå regelen — samme snitt som
artefaktryddingen: databasen eier hele avgjørelsen (hvilke oppdrag, hvilken
sak, hvilken status), arbeideren har EXECUTE på nøyaktig én funksjon.

Det som skjer per kandidat, i ÉN transaksjon i basen:

  * `sikre_sak_for_oppdrag(tenant, id, 'evidensfrist', …)` — idempotent:
    gjentatte kjøringer finner samme ikke-terminale sak (port 25), en
    terminal sak gjenbrukes aldri (port 26);
  * oppdraget settes `feilet` UTEN kvittering — plattformens «ufullført»:
    lese-API-et viser nøyaktig den kombinasjonen som `feil_aarsak: timeout`;
  * `oppdrag.unntak_id` forblir NULL (port 27) — saken peker på oppdraget.

M-37-oppdrag røres aldri (`opprinnelse = 'beslutning'`-filteret ligger i
funksjonen) — det er regresjonsporten, ikke en utelatelse.

057 §5 (portene 18–19) — KANDIDATDATAGRENSEN, i samme kjøring
-------------------------------------------------------------
`reap_kandidatdata()` (migrasjon 057) var definert, testet og GRANTet til
nettopp denne timerrollen — og aldri kalt fra noen driftsvei (Codex P1).
En rekrutteringsprosess forbi sin 30–365-døgnsfrist beholdt dermed alle
seks kandidatlagre i det uendelige: sletteløftet fantes bare som en
funksjon ingen kjørte.

Den hører hjemme her og ikke i en ny tjeneste: rollen (`disponit_domener`)
er den samme, DSN-en er den samme, og 057 gir EXECUTE til akkurat den
rollen denne enheten alt kjører som. En egen timer hadde vært en ny
deploy-flate for en regel basen alt eier alene.

088 (M-6) — E-POSTDATAGRENSEN, i samme kjøring
----------------------------------------------
`reap_epostdata()` (migrasjon 088) er 057-formens søster for M-6:
meldinger forbi sin 30–365-døgnsfrist (målt fra `mottatt_ts`) får
payloaden tømt i ALLE lagre — kropp, sammendrag, utkast-tekst,
vedleggsnavn — i samme transaksjon per melding. Den kobles inn HER og
ikke i en ny tjeneste, av nøyaktig samme grunn som kandidatdatagrensen:
rollen er den samme, DSN-en er den samme, og 088 gir EXECUTE til akkurat
den rollen denne enheten alt kjører som. 057s Codex P1 («definert,
testet, GRANTet — og aldri kalt») skal ikke gjentas for M-6.

Reapene deler kjøring, men ikke skjebne: hver har sin egen
transaksjon og sitt eget feilflagg, så en feilende evidensfrist-reap ikke
stanser retensjonsarbeidet — og omvendt.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: Maks antall oppdrag per kjøring — grensen ligger i den bundne DB-formen
#: (`reap_evidensfrister(p_grense)`), her bare som argumentet vi sender.
BATCHGRENSE = 200

#: Maks antall PROSESSER per kjøring. Egen grense fordi arbeidet er et
#: annet: hver prosess tømmer seks lagre i samme transaksjon, mot
#: evidensfristens ene sak per oppdrag. Speiler DB-formens egen default
#: (`reap_kandidatdata(p_grense INT DEFAULT 50)`).
KANDIDATGRENSE = 50

#: Maks antall MELDINGER per kjøring (088, M-6). Egen grense av samme
#: grunn som kandidatgrensen: hver melding tømmer fire lagre i samme
#: transaksjon. Speiler `reap_epostdata(p_grense INT DEFAULT 50)`.
EPOSTGRENSE = 50

#: Maks antall KONTAKTPUNKTER per kjøring (184, partsregisteret). Hver rad
#: blankes i sin egen transaksjon inne i funksjonen, som de andre.
PARTSGRENSE = 50

#: Maks antall FIRMAER per kjøring (190). Prøveperioder utløper i praksis
#: noen få per døgn; grensen er en bøtte, ikke et tak noen når.
PROVEGRENSE = 100

#: Maks antall FIRMAER fristvakten går gjennom per kjøring (238). Hvert
#: firma tas én gang i døgnet (og når katalogen er endret), så med en
#: kjøring hvert femte minutt rekker 50 om gangen 14 400 firmaer i døgnet.
LOVFRISTGRENSE = 50


@dataclass
class Reapresultat:
    #: (tenant, oppdrag_id, unntak_id) per lukket oppdrag.
    reapet: list[tuple[str, int, int]] = field(default_factory=list)
    feilet: bool = False
    #: (tenant, prosess_id) per tømt rekrutteringsprosess (057 §5).
    kandidatdata: list[tuple[str, str]] = field(default_factory=list)
    kandidatdata_feilet: bool = False
    #: (tenant, melding_id) per tømt e-postmelding (088, M-6).
    epostdata: list[tuple[str, str]] = field(default_factory=list)
    epostdata_feilet: bool = False
    #: (tenant, kontakt_id) per blanket kontaktpunkt (184, partsregisteret).
    partsdata: list[tuple[str, str]] = field(default_factory=list)
    partsdata_feilet: bool = False
    #: (tenant, dato) per firma hvis prøveperiode gikk ut (190).
    proveutlop: list[tuple[str, str]] = field(default_factory=list)
    proveutlop_feilet: bool = False
    #: (tenant, antall nye frister) per firma fristvakten la noe inn hos
    #: (238). `-1` = profilens eier er ikke lenger et aktivt medlem.
    lovfrister: list[tuple[str, int]] = field(default_factory=list)
    lovfrister_feilet: bool = False
    #: Antall ukesbrev som ble køet (243). Null utenom mandag morgen.
    ukesbrev: int = 0
    ukesbrev_feilet: bool = False
    #: Antall varsler om forfalte frister som ble køet (249).
    forfalt: int = 0
    forfalt_feilet: bool = False
    #: Antall velkomstmeldinger som ble køet (251).
    velkomst: int = 0
    velkomst_feilet: bool = False
    #: Antall varsler til plattformeierne om at katalogen går tom (252).
    katalogvarsel: int = 0
    katalogvarsel_feilet: bool = False
    #: Antall varsler til plattformeierne om nye henvendelser (290).
    kontaktvarsel: int = 0
    kontaktvarsel_feilet: bool = False
    #: Antall henvendelser som ble slettet fordi de er gamle (291).
    kontaktrydd: int = 0
    kontaktrydd_feilet: bool = False
    regelvarsel: int = 0
    regelvarsel_feilet: bool = False
    #: Antall varsler om risikotiltak som er gått over fristen (277).
    risikovarsel: int = 0
    risikovarsel_feilet: bool = False
    #: Antall varsler om fakturaer som er forfalt og ubetalt (278).
    fakturavarsel: int = 0
    fakturavarsel_feilet: bool = False


def kjor(conn, *, grense: int = BATCHGRENSE,
         kandidatgrense: int = KANDIDATGRENSE,
         epostgrense: int = EPOSTGRENSE,
         partsgrense: int = PARTSGRENSE,
         provegrense: int = PROVEGRENSE,
         lovfristgrense: int = LOVFRISTGRENSE,
         ukesbrev_naa=None, forfalt_naa=None,
         velkomst_naa=None, katalog_naa=None,
         regel_naa=None, risiko_naa=None,
         faktura_naa=None) -> Reapresultat:
    """Én reaperkjøring: evidensfristene først, så kandidatdatagrensen,
    så e-postdatagrensen (088). Overlapp er trygt uten lås i alle tre:
    funksjonene bruker `FOR UPDATE SKIP LOCKED`, så to samtidige
    kjøringer deler kandidatene i stedet for å behandle samme rad to
    ganger."""
    r = Reapresultat()
    try:
        rader = conn.execute(
            "SELECT tenant, oppdrag_id, unntak_id"
            "  FROM reap_evidensfrister(%s)", (grense,)).fetchall()
        conn.commit()
        r.reapet = [(t, o, u) for (t, o, u) in rader]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.feilet = True
    # EGEN transaksjon, og den kjøres uansett hvordan den over gikk: to
    # uavhengige retensjonsplikter skal ikke kunne ta hverandre med seg.
    try:
        rader = conn.execute(
            "SELECT tenant, prosess_id"
            "  FROM reap_kandidatdata(%s)", (kandidatgrense,)).fetchall()
        conn.commit()
        r.kandidatdata = [(t, str(p)) for (t, p) in rader]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.kandidatdata_feilet = True
    # 088 (M-6): tredje retensjonsplikt, samme uavhengighet — egen
    # transaksjon, eget feilflagg, kjøres uansett hvordan de to over
    # gikk.
    try:
        rader = conn.execute(
            "SELECT tenant, melding_id"
            "  FROM reap_epostdata(%s)", (epostgrense,)).fetchall()
        conn.commit()
        r.epostdata = [(t, str(m)) for (t, m) in rader]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.epostdata_feilet = True

    # 184 (PARTSREGISTERET) og 190 (PRØVEPERIODEN) — begge var «definert,
    # testet og GRANTet, og aldri kalt». Det er 057s Codex P1 for tredje og
    # fjerde gang, og docstringen over sier uttrykkelig at den ikke skulle
    # gjentas. Jeg gjentok den i to PR-er samme dag.
    #
    # De hører hjemme HER og ikke i to nye tjenester, av nøyaktig samme
    # grunn som kandidat- og e-postdatagrensen: rollen er den samme
    # (`disponit_domener`), DSN-en er den samme, og både 184 og 190 gir
    # EXECUTE til akkurat den rollen denne enheten alt kjører som. To nye
    # timere ville vært to nye deploy-flater for regler basen eier alene.
    #
    # UTEN DEM ER LØFTENE DEKORASJON: en avviklet kundes adresse ville stått
    # til evig tid selv om 184 lovet en frist, og en prøveperiode ville
    # aldri tatt slutt — «et gratisabonnement med en misvisende etikett»,
    # som 190 selv formulerte det.
    try:
        rader = conn.execute("SELECT tenant, kontakt_id"
                             "  FROM reap_partkontakt(%s)",
                             (partsgrense,)).fetchall()
        conn.commit()
        r.partsdata = [(t, str(k)) for (t, k) in rader]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.partsdata_feilet = True

    try:
        rader = conn.execute("SELECT tenant, utlopt_dato"
                             "  FROM firma_sveip_proveutlop(%s)",
                             (provegrense,)).fetchall()
        conn.commit()
        r.proveutlop = [(t, str(d)) for (t, d) in rader]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.proveutlop_feilet = True

    # 238: FRISTVAKTEN. Katalogens nye frister inn hos hvert firma med en
    # pliktprofil. Egen transaksjon, som de andre: en feil her skal ikke
    # ta retensjonen eller prøveutløpet med seg — og omvendt.
    try:
        rader = conn.execute("SELECT tenant, nye FROM lovfrister_synk(%s)",
                             (lovfristgrense,)).fetchall()
        conn.commit()
        r.lovfrister = [(t, int(n)) for (t, n) in rader]
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.lovfrister_feilet = True
    # 243: UKESBREVET. Døra køer bare mandag morgen (norsk tid), og ett brev
    # per mottaker per uke — resten av uka er dette et kall som svarer 0.
    # `ukesbrev_naa` finnes for porten, som ikke kan vente på en mandag.
    try:
        if ukesbrev_naa is None:
            n = conn.execute("SELECT m21_koe_ukesbrev()").fetchone()[0]
        else:
            n = conn.execute("SELECT m21_koe_ukesbrev(500, %s)",
                             (ukesbrev_naa,)).fetchone()[0]
        conn.commit()
        r.ukesbrev = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.ukesbrev_feilet = True
    # 249: FORFALT UTEN Å VÆRE LEVERT. Administratorene og den ansvarlige
    # får ett varsel per frist, dagen etter. Døra køer bare på dagtid, og
    # hendelsen er fristen selv — et gjenspill er en no-op.
    try:
        if forfalt_naa is None:
            n = conn.execute("SELECT m21_koe_forfalt()").fetchone()[0]
        else:
            n = conn.execute("SELECT m21_koe_forfalt(500, %s)",
                             (forfalt_naa,)).fetchone()[0]
        conn.commit()
        r.forfalt = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.forfalt_feilet = True
    # 251: VELKOMSTEN, dagen etter at firmaet ble opprettet. Én gang per
    # firma og administrator; resten av tiden svarer kallet 0.
    try:
        if velkomst_naa is None:
            n = conn.execute("SELECT firma_koe_velkomst()").fetchone()[0]
        else:
            n = conn.execute("SELECT firma_koe_velkomst(200, %s)",
                             (velkomst_naa,)).fetchone()[0]
        conn.commit()
        r.velkomst = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.velkomst_feilet = True
    # 252: KATALOGEN GÅR TOM FOR DATOER. Plattformeierne får ett varsel i
    # uka så lenge en aktiv plikt har under 90 dager til sin siste frist.
    try:
        if katalog_naa is None:
            n = conn.execute(
                "SELECT plattform_koe_katalogvarsel()").fetchone()[0]
        else:
            n = conn.execute("SELECT plattform_koe_katalogvarsel(%s)",
                             (katalog_naa,)).fetchone()[0]
        conn.commit()
        r.katalogvarsel = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.katalogvarsel_feilet = True
    # 290: EN NY HENVENDELSE fra skjemaet på de offentlige sidene.
    # Plattformeierne får ett varsel per melding som ikke er behandlet.
    try:
        n = conn.execute(
            "SELECT plattform_koe_kontaktvarsel()").fetchone()[0]
        conn.commit()
        r.kontaktvarsel = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.kontaktvarsel_feilet = True
    # 291: GAMLE HENVENDELSER SLETTES. Behandlede etter 90 døgn, ubehandlede
    # etter ett år — navn og adresser vi ikke trenger lenger.
    try:
        n = conn.execute("SELECT plattform_kontakt_rydd()").fetchone()[0]
        conn.commit()
        r.kontaktrydd = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.kontaktrydd_feilet = True
    # 254: REGELVAKTEN. Nylig publiserte regelendringer ut til firmaene
    # de gjelder, én gang per firma.
    try:
        if regel_naa is None:
            n = conn.execute("SELECT regelvakt_koe()").fetchone()[0]
        else:
            n = conn.execute("SELECT regelvakt_koe(500, %s)",
                             (regel_naa,)).fetchone()[0]
        conn.commit()
        r.regelvarsel = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.regelvarsel_feilet = True
    # 277: RISIKOTILTAK OVER FRISTEN. Administratorene får ett varsel per
    # tiltak, dagen etter. Døra køer bare på dagtid, og hendelsen er
    # fristen selv — et gjenspill er en no-op.
    try:
        if risiko_naa is None:
            n = conn.execute("SELECT risiko_koe_forfalt()").fetchone()[0]
        else:
            n = conn.execute("SELECT risiko_koe_forfalt(500, %s)",
                             (risiko_naa,)).fetchone()[0]
        conn.commit()
        r.risikovarsel = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.risikovarsel_feilet = True
    # 278: FAKTURAER FORFALT OG UBETALT. Administratorene får ett varsel
    # dagen etter forfall og ett etter fjorten dager. Samme form som 277.
    try:
        if faktura_naa is None:
            n = conn.execute("SELECT utestaende_koe_forfalt()").fetchone()[0]
        else:
            n = conn.execute("SELECT utestaende_koe_forfalt(500, %s)",
                             (faktura_naa,)).fetchone()[0]
        conn.commit()
        r.fakturavarsel = int(n)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.fakturavarsel_feilet = True
    return r
