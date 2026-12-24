"""Likviditet (288) — hva som kommer inn og går ut de neste ukene.

  GET  /v1/pengeflyt                 (security:read)      uke for uke
  POST /v1/pengeflyt/saldo           (bestilling:opprett) det som står på
                                                          konto i dag
  POST /v1/pengeflyt                 (bestilling:opprett) ny post inn/ut
  POST /v1/pengeflyt/{id}/slett      (bestilling:opprett) ta bort en post

BAK `security:read`: hva firmaet har på konto, og når lønna går, er ikke
noe hver ansatt skal se.

DETTE ER IKKE EN PROGNOSE. Det er saldoen firmaet skrev inn, pluss det
de selv har sagt kommer inn og går ut, pluss fakturaene i Utestående på
forfallsdatoen. Tre ting holdes UTENFOR, og siden sier det:

  * FORFALTE FAKTURAER regnes ikke inn. Penger som skulle kommet i
    forrige uke, er nettopp de man ikke kan regne med — de vises for seg.
  * ALT FØR I DAG er borte: det ligger alt i saldoen.
  * EN GAMMEL SALDO flagges: tallene er bare så ferske som saldoen.
"""
from __future__ import annotations

import datetime
import uuid as uuidlib
from zoneinfo import ZoneInfo

import psycopg

from .ansatte import _pluss_mnd
from .hms import _dato, _doerfeil, _sti_uuid, _tekst, _valg

LESESCOPE = "security:read"
SKRIVESCOPE = "bestilling:opprett"
OSLO = ZoneInfo("Europe/Oslo")
_NS = uuidlib.uuid5(uuidlib.NAMESPACE_URL, "disponit:pengeflyt:288")
UKER = 8
MAKS_ORE = 10_000_000_000_000
GJENTAS = ("engang", "ukentlig", "maanedlig")
# Eldre enn dette, og saldoen er for gammel til å regne videre på.
SALDO_GAMMEL_DOGN = 7


def forekomster(post: dict, fra: datetime.date,
                til: datetime.date) -> list[datetime.date]:
    """Datoene posten treffer i [fra, til]. En månedlig post den 31.
    treffer siste dag i de kortere månedene."""
    start = post["dato"]
    slutt = min(til, post["til_dato"]) if post["til_dato"] else til
    if post["gjentas"] == "engang":
        return [start] if fra <= start <= til else []
    ut, n = [], 0
    while n < 5000:
        d = (start + datetime.timedelta(weeks=n)
             if post["gjentas"] == "ukentlig" else _pluss_mnd(start, n))
        if d > slutt:
            break
        if d >= fra:
            ut.append(d)
        n += 1
    return ut


def uke_for_uke(idag: datetime.date, saldo_ore: int, poster: list[dict],
                fakturaer: list[dict], uker: int = UKER) -> dict:
    """Saldoen ved slutten av hver uke. Uke 1 er fra i dag til søndag;
    resten er hele uker, mandag til søndag."""
    slutt1 = idag + datetime.timedelta(days=6 - idag.weekday())
    grenser = [(idag, slutt1)]
    for _ in range(uker - 1):
        f = grenser[-1][1] + datetime.timedelta(days=1)
        grenser.append((f, f + datetime.timedelta(days=6)))
    siste = grenser[-1][1]
    linjer = []
    for p in poster:
        for d in forekomster(p, idag, siste):
            linjer.append({"dato": d, "tekst": p["tekst"],
                           "retning": p["retning"],
                           "belop_ore": p["belop_ore"], "kilde": "egen"})
    forfalt = []
    for f in fakturaer:
        if f["forfall"] < idag:
            forfalt.append(f)
        elif f["forfall"] <= siste:
            linjer.append({"dato": f["forfall"], "retning": "inn",
                           "tekst": f"Faktura {f['fakturanr']} – "
                                    f"{f['kunde_navn']}",
                           "belop_ore": f["belop_ore"], "kilde": "faktura"})
    linjer.sort(key=lambda x: (x["dato"], x["retning"], x["tekst"]))
    ut, saldo = [], saldo_ore
    for fra, til in grenser:
        mine = [x for x in linjer if fra <= x["dato"] <= til]
        inn = sum(x["belop_ore"] for x in mine if x["retning"] == "inn")
        utg = sum(x["belop_ore"] for x in mine if x["retning"] == "ut")
        saldo += inn - utg
        ut.append({"fra": fra.isoformat(), "til": til.isoformat(),
                   "inn_ore": inn, "ut_ore": utg, "saldo_ore": saldo,
                   "linjer": [{**x, "dato": x["dato"].isoformat()}
                              for x in mine]})
    lavest = min(ut, key=lambda u: u["saldo_ore"])
    under = next((u for u in ut if u["saldo_ore"] < 0), None)
    return {"uker": ut,
            "laveste": {"saldo_ore": lavest["saldo_ore"],
                        "uke_fra": lavest["fra"]},
            "under_null_fra": under["fra"] if under else None,
            "forfalt": {"antall": len(forfalt),
                        "sum_ore": sum(f["belop_ore"] for f in forfalt)}}


def svar_for(conn, tenant: str,
             idag: datetime.date | None = None) -> dict:
    idag = idag or datetime.datetime.now(OSLO).date()
    s = conn.execute("SELECT * FROM pengeflyt_saldo_les(%s)",
                     (tenant,)).fetchone()
    poster = [{"post_id": str(r[0]), "retning": r[1], "tekst": r[2],
               "belop_ore": int(r[3]), "dato": r[4], "gjentas": r[5],
               "til_dato": r[6]}
              for r in conn.execute("SELECT * FROM pengeflyt_poster(%s)",
                                    (tenant,)).fetchall()]
    # Fakturaene kundene skylder (278). Feiler det, regner vi uten — og
    # sier det, i stedet for å late som det ikke finnes noen.
    fakturaer, fakturaer_lest = [], True
    try:
        with conn.transaction():
            for r in conn.execute("SELECT * FROM utestaende_liste(%s,%s)",
                                  (tenant, 1000)).fetchall():
                if r[7] == "apen":
                    fakturaer.append({"fakturanr": r[1], "kunde_navn": r[2],
                                      "belop_ore": int(r[4]),
                                      "forfall": r[5]})
    except psycopg.Error:
        fakturaer, fakturaer_lest = [], False
    ut = {"saldo": None, "plan": None, "fakturaer_lest": fakturaer_lest,
          "poster": [{**p, "dato": p["dato"].isoformat(),
                      "til_dato": p["til_dato"].isoformat()
                      if p["til_dato"] else None,
                      # En engangspost som er passert, teller ikke lenger.
                      "passert": p["gjentas"] == "engang"
                      and p["dato"] < idag} for p in poster]}
    if s is not None:
        alder = (idag - s[1]).days
        ut["saldo"] = {"saldo_ore": int(s[0]), "dato": s[1].isoformat(),
                       "dogn_gammel": alder,
                       "gammel": alder > SALDO_GAMMEL_DOGN}
        ut["plan"] = uke_for_uke(idag, int(s[0]), poster, fakturaer)
    ut["sammendrag"] = {
        "har_saldo": s is not None, "poster": len(poster),
        "laveste_ore": ut["plan"]["laveste"]["saldo_ore"]
        if ut["plan"] else None,
        "under_null": bool(ut["plan"] and ut["plan"]["under_null_fra"])}
    return ut


def les_endepunkt(tjeneste, request):
    from .lesing import _les, kanonisk_json

    def _fn(conn, auth, rid):
        svar = {**svar_for(conn, auth.tenant), "request_id": rid}
        return kanonisk_json(svar, 200, {"x-request-id": rid})
    return _les(tjeneste, request, LESESCOPE, _fn)


def _skriv(tjeneste, request, bygg):
    from .app import _rid
    from .policyadmin_http import (_Avbrudd, _browserkontekst, _feil,
                                   _krev_idem, _kropp, _med_conn, _ok)
    rid = _rid(request)

    def kjor(conn):
        tenant, bid = _browserkontekst(tjeneste, request, conn, rid,
                                       SKRIVESCOPE)
        nokkel = _krev_idem(request, rid)
        kropp = _kropp(request)
        try:
            ekstra = bygg(conn, tenant, bid, nokkel, kropp, rid)
        except (psycopg.errors.InvalidDatetimeFormat,
                psycopg.errors.DatetimeFieldOverflow) as e:
            raise _Avbrudd(_feil("request_feilformet", rid)) from e
        except psycopg.Error as e:
            avbrudd = _doerfeil(e, rid)
            if avbrudd is None:
                raise
            raise avbrudd from e
        svar = {**svar_for(conn, tenant), **ekstra}
        conn.commit()
        return _ok(svar, rid)
    return _med_conn(tjeneste, rid, kjor)


def _ore(kropp, felt: str, rid, minst: int) -> int:
    from .policyadmin_http import _Avbrudd, _feil
    v = kropp.get(felt)
    if isinstance(v, bool) or not isinstance(v, int) \
            or not minst <= v <= MAKS_ORE:
        raise _Avbrudd(_feil("request_feilformet", rid, detalj=felt))
    return v


def saldo_endepunkt(tjeneste, request):
    """POST /v1/pengeflyt/saldo {saldo_ore} — det som står på konto NÅ.
    Kan være negativt (kassekreditt)."""
    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        saldo = _ore(kropp, "saldo_ore", rid, -MAKS_ORE)
        conn.execute("SELECT pengeflyt_saldo_sett(%s,%s,%s)",
                     (tenant, saldo, bid))
        return {}
    return _skriv(tjeneste, request, bygg)


def ny_endepunkt(tjeneste, request):
    """POST /v1/pengeflyt {retning, tekst, belop_ore, dato, gjentas?,
    til_dato?}."""
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        retning = _valg(kropp, "retning", rid, ("inn", "ut"))
        tekst = _tekst(kropp, "tekst", rid, 120)
        belop = _ore(kropp, "belop_ore", rid, 1)
        dato = datetime.date.fromisoformat(_dato(kropp, "dato", rid))
        gjentas = (_valg(kropp, "gjentas", rid, GJENTAS)
                   if kropp.get("gjentas") is not None else "engang")
        til = (datetime.date.fromisoformat(_dato(kropp, "til_dato", rid))
               if kropp.get("til_dato") else None)
        idag = datetime.datetime.now(OSLO).date()
        if (not idag - datetime.timedelta(days=366) <= dato
                <= idag + datetime.timedelta(days=366 * 3)
                or (til is not None
                    and (gjentas == "engang" or til < dato))):
            raise _Avbrudd(_feil("request_feilformet", rid, detalj="dato"))
        pid = uuidlib.uuid5(_NS, f"{tenant}\x1f{nokkel}")
        ny = conn.execute(
            "SELECT pengeflyt_ny(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (tenant, pid, retning, tekst, belop, dato, gjentas, til,
             bid)).fetchone()[0]
        return {"post_id": str(pid), "ny": bool(ny)}
    return _skriv(tjeneste, request, bygg)


def slett_endepunkt(tjeneste, request):
    from .policyadmin_http import _Avbrudd, _feil

    def bygg(conn, tenant, bid, nokkel, kropp, rid):
        pid = _sti_uuid(request, "post_id", rid)
        fant = conn.execute("SELECT pengeflyt_slett(%s,%s)",
                            (tenant, pid)).fetchone()[0]
        if not fant:
            raise _Avbrudd(_feil("ikke_funnet", rid, 404))
        return {"post_id": str(pid)}
    return _skriv(tjeneste, request, bygg)
