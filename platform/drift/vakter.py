"""Vaktenes arbeider (261): henter det nye fra kildene og regner treff.

Kalles fra `kjor_evidensreaper` — timeren som alt går hvert femte minutt.
Hver kilde hentes høyst hver sjette time; sveipen (`vakt_sveip`) går hver
gang og er billig: den regner bare treff for firmaer som har en profil.

NYE FIRMAER kommer fra Enhetsregisterets åpne API (ingen nøkkel).
ENKELTPERSONFORETAK HENTES IKKE: et ENK er en privatperson, og en liste
over nystartede privatpersoner er ikke kundeemner vi skal dele ut. Bare
selskapsformene i `ORGFORMER` spørres etter.

ET NETTVERKSBRUDD ER IKKE EN FEIL I KJØRINGEN. Kilden bokføres med
utfallet, og neste forsøk kommer om fem minutter. Bare databasefeil gjør
kjøringen rød.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

#: Hvor ofte en kilde hentes.
MELLOMROM = timedelta(hours=6)
FRIST_S = 20.0
BRREG = "https://data.brreg.no/enhetsregisteret/api/enheter"
#: Selskapsformene Nye firmaer-vakten henter. ENK står bevisst ikke her.
ORGFORMER = ("AS", "ASA", "ANS", "DA", "SA", "NUF", "KS", "BA", "SE")
SIDER = 15
SIDESTORRELSE = 100


@dataclass
class Resultat:
    hentet: int = 0
    nye: int = 0
    treff: int = 0
    varsler: int = 0
    feilet: bool = False


def _les_json(url: str):
    req = urllib.request.Request(url, headers={
        "accept": "application/json", "user-agent": "disponit-vakt/1"})
    with urllib.request.urlopen(req, timeout=FRIST_S) as svar:
        return json.loads(svar.read().decode("utf-8"))


def brreg_post(e: dict) -> dict | None:
    """Én enhet fra Enhetsregisteret -> en `vaktpost`. None når den ikke
    skal med (mangler nummer eller navn, eller er under avvikling)."""
    orgnr = str(e.get("organisasjonsnummer") or "")
    navn = str(e.get("navn") or "").strip()
    form = e.get("organisasjonsform") or {}
    if not (orgnr.isdigit() and len(orgnr) == 9 and navn):
        return None
    if str(form.get("kode") or "") not in ORGFORMER:
        return None
    if e.get("konkurs") or e.get("underAvvikling") \
            or e.get("underTvangsavviklingEllerTvangsopplosning"):
        return None
    naering = e.get("naeringskode1") or {}
    adr = e.get("forretningsadresse") or e.get("postadresse") or {}
    sted = " ".join(str(x) for x in (
        adr.get("kommune"), adr.get("postnummer"), adr.get("poststed"))
        if x)
    aktivitet = " ".join(str(x) for x in (e.get("aktivitet") or [])
                         if isinstance(x, str))
    tekst = " — ".join(x for x in (
        str(naering.get("beskrivelse") or ""), aktivitet) if x)
    return {"ekstern_id": orgnr, "tittel": navn[:300], "tekst": tekst[:4000],
            "part": str(form.get("beskrivelse") or "")[:300],
            "sted": sted[:200], "naering": str(naering.get("kode") or ""),
            "dato": str(e.get("registreringsdatoEnhetsregisteret")
                        or date.today().isoformat()),
            "url": "https://virksomhet.brreg.no/nb/oppslag/enheter/" + orgnr}


def hent_nye_firmaer(fra: date, *, les=_les_json) -> list[dict]:
    poster = []
    for side in range(SIDER):
        q = urllib.parse.urlencode({
            "fraRegistreringsdatoEnhetsregisteret": fra.isoformat(),
            "organisasjonsform": ",".join(ORGFORMER),
            "size": SIDESTORRELSE, "page": side})
        d = les(f"{BRREG}?{q}")
        enheter = ((d or {}).get("_embedded") or {}).get("enheter") or []
        for e in enheter:
            p = brreg_post(e) if isinstance(e, dict) else None
            if p:
                poster.append(p)
        sider = int(((d or {}).get("page") or {}).get("totalPages") or 0)
        if side + 1 >= sider or not enheter:
            break
    return poster


#: Kildene som hentes. Hver gir (fra-dato) -> liste av poster.
KILDER = {"nyefirma": hent_nye_firmaer}


def kjor(conn, *, kilder=None, naa: datetime | None = None) -> Resultat:
    """`kilder` er testsnittet: {vakt: funksjon(fra) -> poster}."""
    r = Resultat()
    naa = naa or datetime.now(timezone.utc)
    for vakt, hent in (kilder if kilder is not None else KILDER).items():
        try:
            rad = conn.execute("SELECT * FROM vakt_kilde(%s)",
                               (vakt,)).fetchone()
            conn.commit()
        except Exception:
            _rull(conn)
            r.feilet = True
            continue
        if rad is None:
            continue                      # kilden er ikke satt opp
        sist = rad[0]
        if sist is not None and naa - sist < MELLOMROM:
            continue
        # To døgn overlapp: registeret kan føre en enhet på gårsdagens
        # dato etter at vi hentet. Første gang: de siste sju dagene.
        fra = (sist.date() - timedelta(days=2)) if sist is not None \
            else (naa.date() - timedelta(days=7))
        try:
            poster = hent(fra)
            utfall = "ok"
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            poster, utfall = [], "nett"
        try:
            nye = 0
            if poster:
                nye = conn.execute(
                    "SELECT vakt_ta_imot(%s,%s::jsonb)",
                    (vakt, json.dumps(poster))).fetchone()[0]
            conn.execute("SELECT vakt_kilde_bokfor(%s,%s,%s)",
                         (vakt, utfall, len(poster)))
            conn.commit()
            r.hentet += len(poster)
            r.nye += int(nye)
        except Exception:
            _rull(conn)
            r.feilet = True
    try:
        rad = conn.execute("SELECT * FROM vakt_sveip()").fetchone()
        conn.commit()
        r.treff, r.varsler = int(rad[1]), int(rad[2])
    except Exception:
        _rull(conn)
        r.feilet = True
    return r


def _rull(conn) -> None:
    try:
        conn.rollback()
    except Exception:
        pass
