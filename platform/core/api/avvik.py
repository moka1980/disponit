"""Avvik — kundens enkle side oppå HMS- og avviksmottaket (274).

Tre endepunkter. Registeret, varslervernet og oppbevaringsreglene er
M-53s (migrasjon 127); denne filen eier ingen tabell og ingen regel.

  GET  /v1/avvik          (decisions:read)  er mottaket slått på?
  POST /v1/avvik          (avvik:meld)  meld et avvik
  POST /v1/avvik/oppsett  (bestilling:opprett)  slå på mottaket

HVORFOR EN EGEN MELDEVEI. `/v1/hms/avvik` krever `bestilling:opprett`,
som bare administrator har. Da kan ingen ansatt melde — og en anonym
melding måtte gått gjennom lederen, altså ikke vært anonym. `avvik:meld`
har hver ansatt. Døra er den samme (`m53_meld_avvik`), og linjen som
bærer varslervernet er den samme:

    aktor = None if anonym else bid

For et anonymt avvik sendes verken bruker-id eller navn videre — ikke
til døra, ikke til varselet lederne får, ikke til loggen.

LESING OG BEHANDLING ligger fortsatt i `/v1/hms` (`security:read` og
`bestilling:opprett`): en ansatt som kan melde, kan ikke lese hva andre
har meldt.
"""
from __future__ import annotations

import datetime
import uuid as uuidlib

import psycopg

from .hms import (AVVIKSTYPER, MAKS_NAVN, _beskrivelse, _boolsk, _dato,
                  _doerfeil, _heltall, _tekst, _tekst_valgfri, _valg)

_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:avvik:274")

#: Navnet lederen ser i varselet. Bokmål i raden, som partsnavn ellers.
TYPENAVN = {
    "naerulykke": "Nestenulykke",
    "personskade": "Personskade",
    "sykdom": "Sykdom",
    "materiell": "Skade på utstyr",
    "psykososialt": "Arbeidsmiljø",
    "varsel": "Kritikkverdige forhold",
}
#: Typene der en melding normalt inneholder helseopplysninger.
HELSE = frozenset({"personskade", "sykdom", "psykososialt"})

#: Standardoppsettet. Hvor lenge avvik oppbevares er FIRMAETS valg —
#: hjemmelen sier det, og påstår ikke at loven har satt tallet.
STANDARDVERSJON = "disponit-standard"
HJEMMEL = "Internkontrollforskriften § 5 – firmaets egen oppbevaringstid"
OPPBEVARINGSVARSEL_DOGN = 90
REGELVARSEL_DOGN = 90


def status_endepunkt(tjeneste, request):
    """GET /v1/avvik (decisions:read) — ett bit: kan det meldes nå?"""
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        klar = conn.execute("SELECT avvik_klar(%s)",
                            (auth.tenant,)).fetchone()[0]
        # Firmaets navn og organisasjonsnummer, til hodet på utskriften.
        # Mangler de, lages dokumentet uten — siden skal ikke falle på det.
        firma = None
        try:
            with conn.transaction():
                f = conn.execute(
                    "SELECT navn, orgnummer FROM firma_hent(%s)",
                    (auth.tenant,)).fetchone()
            if f:
                firma = {"navn": f[0], "orgnummer": f[1]}
        except Exception:                                   # noqa: BLE001
            firma = None
        return kanonisk_json({"klar": bool(klar), "firma": firma,
                              "request_id": rid},
                             200, {"x-request-id": rid})

    return _les(tjeneste, request, "decisions:read", _fn)


def meld_endepunkt(tjeneste, request):
    """POST /v1/avvik (avvik:meld, idem).

    Kroppen: `avvikstype`, `beskrivelse`, `sted`, `hendelsesdato`,
    `anonym`, og `melder_navn` når meldingen ikke er anonym.
    """
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "avvik:meld")
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        avvikstype = _valg(kropp, "avvikstype", rid, AVVIKSTYPER)
        beskrivelse = _beskrivelse(kropp, "beskrivelse", rid)
        sted = _tekst(kropp, "sted", rid, MAKS_NAVN)
        hendelsesdato = _dato(kropp, "hendelsesdato", rid)
        anonym = _boolsk(kropp, "anonym", rid)
        navn = _tekst_valgfri(kropp, "melder_navn", rid, MAKS_NAVN)
        if anonym and navn is not None:
            # Anonymitet er en TILSTAND, ikke et tomt felt (127). Et
            # navn som følger med en anonym melding er en feil i
            # kallet, og den skal ikke kastes i stillhet.
            raise _Avbrudd(_feil("request_feilformet", rid))
        if not anonym and navn is None:
            raise _Avbrudd(_feil("request_feilformet", rid))

        # VARSLERVERNET, I ÉN LINJE.
        aktor = None if anonym else bid

        # Id-en bærer ikke aktøren: to anonyme avvik fra samme person
        # skal ikke ha beslektede id-er (127s `_utled`, samme form).
        aid = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        try:
            r = conn.execute(
                "SELECT * FROM m53_meld_avvik(%s,%s,%s,%s,%s,%s,%s,"
                "%s,%s,%s)",
                (tenant, aid, avvikstype,
                 "anonym" if anonym else "navngitt", beskrivelse, sted,
                 hendelsesdato, navn, None, aktor)).fetchone()
            # Lederne får vite AT noe er meldt — type og sted, aldri
            # hvem. For en navngitt melding varsles ikke melderen selv.
            conn.execute(
                "SELECT avvik_varsle_ledere(%s,%s,%s,%s,%s)",
                (tenant, aid, TYPENAVN[avvikstype], sted, aktor))
        except (psycopg.errors.InvalidDatetimeFormat,
                psycopg.errors.DatetimeFieldOverflow) as e:
            raise _Avbrudd(_feil("request_feilformet", rid)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        conn.commit()
        return _ok({"avvik_id": str(aid), "anonym": anonym,
                    "oppbevaring_til": r[0].isoformat()}, rid)

    return _med_conn(tjeneste, rid, kjor)


def oppsett_endepunkt(tjeneste, request):
    """POST /v1/avvik/oppsett (bestilling:opprett, idem).

    ETT TRYKK slår på mottaket: firmaets grenser og én regel per
    avvikstype, alle med oppbevaringstiden lederen valgte. Uten dette
    måtte hun fylt ut fire tall og seks regler før første avvik kunne
    meldes — og `m53_meld_avvik` nekter til det er gjort.

    Regel-id-ene er faste per firma og type, så et gjentatt kall med
    samme tall er et stille ja, og et kall med ANDRE tall nektes av
    døra (SP-2): oppbevaringstiden endres ikke i stillhet.
    """
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       "bestilling:opprett")
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        aar = _heltall(kropp, "oppbevaring_aar", rid, 1, 60)
        frist = _heltall(kropp, "tiltaksfrist_dogn", rid, 1, 365)
        dogn = aar * 365
        i_dag = datetime.date.today().isoformat()
        # ALT SLÅTT PÅ: et nytt trykk endrer ingenting. Reglene bærer
        # datoen de ble satt, så et kall en annen dag ville ellers vært
        # «samme regel med annet innhold» og blitt nektet.
        if conn.execute("SELECT avvik_klar(%s)", (tenant,)).fetchone()[0]:
            return _ok({"klar": True, "endret": False}, rid)
        try:
            conn.execute(
                "SELECT versjon FROM m53_sett_krav(%s,%s,%s,%s,%s,%s,%s)",
                (tenant, dogn, OPPBEVARINGSVARSEL_DOGN, frist,
                 REGELVARSEL_DOGN, bid, nokkel))
            for typ in AVVIKSTYPER:
                regel_id = uuidlib.uuid5(
                    _NS, f"{tenant}\x1fregel\x1f{typ}")
                conn.execute(
                    "SELECT m53_registrer_regel(%s,%s,%s,%s,%s,%s,%s,"
                    "%s,%s,%s)",
                    (tenant, regel_id, typ, STANDARDVERSJON, HJEMMEL,
                     dogn, typ in HELSE, i_dag, None, bid))
            klar = conn.execute("SELECT avvik_klar(%s)",
                                (tenant,)).fetchone()[0]
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        if not klar:
            raise _Avbrudd(_feil("request_feilformet", rid))
        conn.commit()
        return _ok({"klar": True, "endret": True}, rid)

    return _med_conn(tjeneste, rid, kjor)
