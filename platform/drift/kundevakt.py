"""Kundevaktens nattarbeider (253).

Kalles fra `kjor_evidensreaper` — timeren som alt går hvert femte minutt
— og slår opp de fulgte motpartene som ikke er sjekket på et døgn, noen få
om gangen. Hvert oppslag går gjennom `api.kundevakt.sjekk`, altså gjennom
M-48s dører: reservert med formålet `periodisk_kontroll`, logget, og
nektet av firmaets eget ferskhetsvindu når det er for tidlig.

EN FEIL PÅ ÉN MOTPART STOPPER IKKE RESTEN. Registeret kan være nede, et
firma kan ha deaktivert motparten i M-48 — da utsettes den til i morgen,
og neste i køen får sin tur.
"""
from __future__ import annotations

import uuid as uuidlib
from dataclasses import dataclass

#: Hvor mange motparter én kjøring tar. Timeren går hvert femte minutt, og
#: hvert oppslag er to korte forespørsler — ti holder kjøringen langt
#: under unitens frist også når registeret svarer tregt.
GRENSE = 10
AKTOR = "system:kundevakt"


@dataclass
class Resultat:
    sjekket: int = 0
    endringer: int = 0
    utsatt: int = 0
    feilet: bool = False


def kjor(conn, *, grense: int = GRENSE, les=None) -> Resultat:
    from api import kundevakt
    from db.pg import sett_kontekst
    r = Resultat()
    try:
        rader = conn.execute(
            "SELECT tenant, motpart_id, tilstand FROM kundevakt_forfalne(%s)",
            (grense,)).fetchall()
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        r.feilet = True
        return r
    for tenant, mid, tilstand in rader:
        rid = "kundevakt-" + uuidlib.uuid4().hex[:12]
        try:
            sett_kontekst(conn, tenant, AKTOR, rid)
            kw = {"les": les} if les is not None else {}
            ut = kundevakt.sjekk(conn, tenant, AKTOR, rid, mid, tilstand,
                                 formaal="periodisk_kontroll", varsle=True,
                                 **kw)
            if ut["status"] == "treff":
                r.sjekket += 1
                r.endringer += len(ut["hendelser"])
            else:
                r.utsatt += 1
        except Exception:
            # Én motpart som feiler, skal ikke ta de andre med seg — men
            # den skal heller ikke prøves hvert femte minutt.
            r.feilet = True
            try:
                conn.rollback()
                sett_kontekst(conn, tenant, AKTOR, rid)
                conn.execute("SELECT kundevakt_utsett(%s,%s)", (tenant, mid))
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
    return r
