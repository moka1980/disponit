"""Vaktkildene som trenger en nøkkel (262): anbud fra Doffin.

Planrunden går hvert femte minutt; kilden hentes høyst hver sjette time.
Nøkkelen ligger kryptert i `vaktkilde` og åpnes her, i prosessen som har
KEK-en. Uten nøkkel gjør runden ingenting.

KILDEN ER DOFFINS EGEN DOKUMENTASJON («Public API» på utviklerportalen,
som Doffins FAQ viser til via anskaffelser/eforms-sdk-nor): adressen,
nøkkelhodet `Ocp-Apim-Subscription-Key`, parameterne og svarskjemaet
`PagedPublicNoticeDto` er lest der 2.12.2026. Tre ting den sier som koden
retter seg etter:
  * søket tåler HØYST 30 KALL I MINUTTET per nøkkel (429 med
    `Retry-After` ellers) — derav pausen mellom sidene;
  * `numHitsPerPage` er høyst 100;
  * `status=ACTIVE` er konkurranser som fortsatt er åpne.
Den sier IKKE om `page` starter på 0 eller 1; se `hent_anbud`.
«Test» i Plattform er likevel første gang koden møter den ekte tjenesten
med en nøkkel.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

DOFFIN = "https://api.doffin.no/public/v2/search"
DOFFIN_SIDE = "https://doffin.no/notices/"
MELLOMROM = timedelta(hours=6)
FRIST_S = 20.0
SIDER = 5
SIDESTORRELSE = 100
AAD = "vakt:anbud"


#: STEDET ET ANBUD GJELDER. Doffin oppgir NUTS-koder (`locationId`), på
#: fylkesnivå (NUTS 3) eller landsdel (NUTS 2). Navnene er EU-kodelista
#: `nuts-nor-lvl3` (eForms 1.13), lest 3.12.2026; de tre siste er fylker
#: som ble delt i 2024 og fortsatt forekommer i eldre kunngjøringer.
NUTS3 = {
    "NO020": ("Innlandet",), "NO060": ("Trøndelag",),
    "NO071": ("Nordland",), "NO072": ("Troms",), "NO073": ("Finnmark",),
    "NO081": ("Oslo",), "NO083": ("Østfold",), "NO084": ("Akershus",),
    "NO085": ("Buskerud",), "NO092": ("Agder",), "NO093": ("Vestfold",),
    "NO094": ("Telemark",), "NO0A1": ("Rogaland",), "NO0A2": ("Vestland",),
    "NO0A3": ("Møre og Romsdal",),
    "NO074": ("Troms", "Finnmark"),
    "NO082": ("Østfold", "Akershus", "Buskerud"),
    "NO091": ("Vestfold", "Telemark"),
}


def fylker_for(koder) -> str:
    """NUTS-kodene til en kunngjøring -> «Troms, Finnmark».

    TOM STRENG = HELE LANDET, og den passer derfor ethvert fylkesvalg
    (`vakt_passer`). Det gjelder når kunngjøringen ikke oppgir sted, når
    den sier «hvor som helst» (`anyw`) eller hele Norge (`NO`, `NO0`), og
    når ALLE kodene er ukjente: et anbud vi ikke kan plassere, skal vises
    — å skjule det ville vært å gjette at det ikke angår firmaet.
    En landsdel (`NO07`) er alle fylkene som begynner med koden.
    """
    navn: list[str] = []
    for k in koder if isinstance(koder, list) else []:
        k = str(k).strip()
        if k.lower().startswith("anyw") or k in ("NO", "NO0"):
            return ""
        treff = NUTS3.get(k) or tuple(
            n for kode, ns in sorted(NUTS3.items())
            if len(k) == 4 and kode.startswith(k) for n in ns)
        for n in treff:
            if n not in navn:
                navn.append(n)
    return ", ".join(navn)[:200]


class Kildefeil(Exception):
    """`kode`: nokkel_avvist, kvote, nett, leverandor_feil."""

    def __init__(self, kode: str):
        self.kode = kode
        super().__init__(kode)


def _les(url: str, nokkel: str):
    req = urllib.request.Request(url, headers={
        "accept": "application/json", "user-agent": "disponit-vakt/1",
        "Ocp-Apim-Subscription-Key": nokkel})
    try:
        with urllib.request.urlopen(req, timeout=FRIST_S) as svar:
            return json.loads(svar.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Kildefeil("nokkel_avvist") from None
        if e.code == 429:
            raise Kildefeil("kvote") from None
        raise Kildefeil("leverandor_feil") from None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Kildefeil("nett") from None
    except ValueError:
        raise Kildefeil("leverandor_feil") from None


def anbud_post(h: dict) -> dict | None:
    """Én kunngjøring fra Doffin -> en `vaktpost`."""
    import re
    nid = str(h.get("id") or "")
    tittel = str(h.get("heading") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", nid) or not tittel:
        return None
    kjopere = ", ".join(str(b.get("name") or "") for b in (h.get("buyer")
                        or []) if isinstance(b, dict) and b.get("name"))
    cpv = ",".join(str(c) for c in (h.get("cpvCodes") or [])
                   if isinstance(c, (str, int)))
    # Bare hele koder: en avkortet kode ville vært en annen kode.
    while len(cpv) > 200:
        cpv = cpv.rpartition(",")[0]
    frist = h.get("deadline")
    return {"ekstern_id": nid, "tittel": tittel[:300],
            "tekst": str(h.get("description") or "")[:4000],
            "part": kjopere[:300], "sted": fylker_for(h.get("locationId")),
            "naering": cpv,
            "dato": str(h.get("publicationDate") or h.get("issueDate")
                        or date.today().isoformat())[:10],
            "frist": str(frist) if isinstance(frist, str) and frist else None,
            "url": DOFFIN_SIDE + nid}


def hent_anbud(nokkel: str, fra: date, *, les=_les, sider: int = SIDER,
               per_side: int = SIDESTORRELSE, pause_s: float = 2.2,
               sov=None) -> list[dict]:
    """Aktive kunngjøringer publisert siden `fra`, nyeste først.

    SIDETALLET: Doffins egne eksempler og en åpen klient på GitHub
    (ideas2evidence/Doffins-API) bruker `page=1` som første side; en annen
    klient sier 0. Vi spør derfor om side 0 OG side 1 og slår sammen på
    id — er API-et 1-basert, er side 0 en feil eller en kopi, og begge
    deler er ufarlig. Å gjette feil ville derimot mistet de hundre nyeste.

    PAUSEN mellom sidene holder oss under Doffins grense på 30 kall i
    minuttet (2,2 s gir høyst 27).
    """
    import time
    sov = sov or time.sleep
    sett: dict[str, dict] = {}
    for side in range(0, sider + 1):
        q = urllib.parse.urlencode({
            "status": "ACTIVE", "issueDateFrom": fra.isoformat(),
            "sortBy": "PUBLICATION_DATE_DESC", "numHitsPerPage": per_side,
            "page": side})
        try:
            d = les(f"{DOFFIN}?{q}", nokkel)
        except Kildefeil as e:
            if side == 0 and e.kode == "leverandor_feil":
                continue          # 1-basert API: side 0 finnes ikke
            raise
        treff = (d or {}).get("hits") if isinstance(d, dict) else None
        if not isinstance(treff, list):
            treff = []
        for h in treff:
            p = anbud_post(h) if isinstance(h, dict) else None
            if p:
                sett.setdefault(p["ekstern_id"], p)
        if side >= 1 and len(treff) < per_side:
            break
        if side < sider:
            sov(pause_s)
    return list(sett.values())


def kjor_en_runde(tjeneste, conn, *, hent=hent_anbud,
                  naa: datetime | None = None) -> dict:
    from api.ki import _dekrypter
    naa = naa or datetime.now(timezone.utc)
    rad = conn.execute("SELECT * FROM vakt_kilde_nokkel(%s)",
                       ("anbud",)).fetchone()
    conn.commit()
    if rad is None or rad[1] is None:
        return {"av": True}
    sist = rad[0]
    if sist is not None and naa - sist < MELLOMROM:
        return {"venter": True}
    fra = (sist.date() - timedelta(days=2)) if sist is not None \
        else (naa.date() - timedelta(days=14))
    poster, utfall = [], "ok"
    try:
        poster = hent(_dekrypter(AAD, rad[1], rad[2]), fra)
    except Kildefeil as e:
        utfall = e.kode
    nye = 0
    if poster:
        nye = conn.execute("SELECT vakt_ta_imot(%s,%s::jsonb)",
                           ("anbud", json.dumps(poster))).fetchone()[0]
    conn.execute("SELECT vakt_kilde_bokfor(%s,%s,%s)",
                 ("anbud", utfall, len(poster)))
    conn.commit()
    res = {"utfall": utfall, "hentet": len(poster), "nye": int(nye)}
    print(json.dumps({"hendelse": "vakt_anbud_runde", **res}), flush=True)
    return res
