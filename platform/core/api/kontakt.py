"""Kontaktskjemaet på de offentlige sidene (289).

Eier 28/12: «uten å skrive vår e-postadresse, kun at det fylles et skjema
fra kunden til oss». Fire ruter:

* OFFENTLIG: `POST /v1/kontakt` — navn, hvor vi kan svare, firma
  (valgfritt) og meldingen. Ingen innlogging; vernet er dørens egne grenser
  (tre i timen per avsender, 200 i døgnet i alt), lengdene, og et felt et
  menneske aldri ser (`nettside`): fyller en robot det ut, svarer ruten
  «takk» og lagrer ingenting.
* PLATTFORMEIEREN: `GET /v1/plattform/kontakt`, og `POST …/behandlet` og
  `POST …/slett`. Fullmakten er raden i `plattformeier` (199), slått opp av
  døra selv.

Avsenderens IP lagres ALDRI: grensa per avsender måles på en MAC av
IP-prefikset, med pepperet som bor i API-prosessen.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import uuid

MAKS = {"navn": 120, "svar_til": 200, "firma": 160, "melding": 4000}
#: «Hvor vi kan svare» er en E-POSTADRESSE (eier 30/12: feltet godtok «s»).
#: Formen er den enkle: noe, krøllalfa, noe, punktum, minst to tegn — uten
#: mellomrom. Om adressen FINNES, vet bare den som svarer.
EPOST = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def _avsender_mac(tjeneste, request) -> str:
    from .sesjon import _ip_prefiks
    return hmac.new(str(tjeneste.pepper).encode("utf-8"),
                    ("kontakt|" + _ip_prefiks(request)).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _tekst(k: dict, felt: str, paakrevd: bool):
    """Feltet som trimmet tekst, `None` hvis det mangler og er valgfritt,
    og `False` hvis formen er feil."""
    v = k.get(felt)
    if v is None or (isinstance(v, str) and not v.strip()):
        return False if paakrevd else None
    if not isinstance(v, str) or len(v) > MAKS[felt]:
        return False
    return v.strip()


def send_endepunkt(tjeneste, request):
    """POST /v1/kontakt — offentlig."""
    from .app import _rid, kanonisk_json
    from .policyadmin_http import _feil, _kropp, _med_conn
    rid = _rid(request)

    def kjor(conn):
        import psycopg

        k = _kropp(request)
        ok = kanonisk_json({"mottatt": True, "request_id": rid}, 200,
                           {"x-request-id": rid})
        # Feltet ingen ser: en robot som fyller ut alt, får et vennlig svar
        # og ingenting lagret.
        if k.get("nettside"):
            return ok
        verdier = {}
        for felt, paakrevd in (("navn", True), ("svar_til", True),
                               ("firma", False), ("melding", True)):
            v = _tekst(k, felt, paakrevd)
            if v is False:
                return _feil("request_feilformet", rid, 400, detalj=felt)
            verdier[felt] = v
        if not EPOST.match(verdier["svar_til"]):
            return _feil("request_feilformet", rid, 400, detalj="svar_til")
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT plattform_kontakt_send(%s,%s,%s,%s,%s)",
                    (verdier["navn"], verdier["svar_til"], verdier["firma"],
                     verdier["melding"], _avsender_mac(tjeneste, request)))
        except psycopg.errors.ProgramLimitExceeded:
            return _feil("kontakt_for_mange", rid, 429)
        except psycopg.errors.CheckViolation:
            return _feil("request_feilformet", rid, 400)
        conn.commit()
        return ok
    return _med_conn(tjeneste, rid, kjor)


def _alle(conn, bid: str) -> list[dict]:
    return [{"melding_id": str(r[0]), "mottatt": r[1].isoformat(),
             "navn": r[2], "svar_til": r[3], "firma": r[4], "melding": r[5],
             "behandlet": r[6].isoformat() if r[6] else None}
            for r in conn.execute(
                "SELECT * FROM plattform_kontaktmeldinger(%s)",
                (bid,)).fetchall()]


def liste_endepunkt(tjeneste, request):
    """GET /v1/plattform/kontakt — meldingene, ubehandlede først."""
    import psycopg

    from .app import _rid, kanonisk_json
    from .policyadmin_http import _feil, _leseauth, _med_conn
    rid = _rid(request)

    def kjor(conn):
        _tenant, bid = _leseauth(tjeneste, request, conn, rid)
        try:
            meldinger = _alle(conn, bid)
        except psycopg.errors.InsufficientPrivilege:
            conn.rollback()
            return _feil("ikke_plattformeier", rid, 403)
        return kanonisk_json({"meldinger": meldinger, "request_id": rid},
                             200, {"x-request-id": rid})
    return _med_conn(tjeneste, rid, kjor)


def _muter(tjeneste, request, sql: str, ekstra):
    from .app import _rid
    from .plattform_http import _bid
    from .policyadmin_http import _feil, _kropp, _med_conn, _ok_lagret
    rid = _rid(request)

    def kjor(conn):
        import psycopg

        _tenant, bid = _bid(tjeneste, request, conn, rid)
        k = _kropp(request)
        try:
            mid = str(uuid.UUID(k.get("melding_id")))
        except (TypeError, ValueError, AttributeError):
            return _feil("request_feilformet", rid, 400, detalj="melding_id")
        try:
            argumenter = (bid, mid, *ekstra(k))
        except ValueError:
            return _feil("request_feilformet", rid, 400, detalj="behandlet")
        try:
            with conn.transaction():
                funnet = conn.execute(sql, argumenter).fetchone()[0]
        except psycopg.errors.InsufficientPrivilege:
            return _feil("ikke_plattformeier", rid, 403)
        if not funnet:
            return _feil("ikke_funnet", rid, 404)
        return _ok_lagret(conn, {"meldinger": _alle(conn, bid)}, rid)
    return _med_conn(tjeneste, rid, kjor)


def behandlet_endepunkt(tjeneste, request):
    """POST /v1/plattform/kontakt/behandlet {melding_id, behandlet}."""
    def ekstra(k):
        v = k.get("behandlet")
        if not isinstance(v, bool):
            raise ValueError("behandlet")
        return (v,)
    return _muter(tjeneste, request,
                  "SELECT plattform_kontakt_behandlet(%s,%s,%s)", ekstra)


def slett_endepunkt(tjeneste, request):
    """POST /v1/plattform/kontakt/slett {melding_id}."""
    return _muter(tjeneste, request,
                  "SELECT plattform_kontakt_slett(%s,%s)", lambda k: ())
