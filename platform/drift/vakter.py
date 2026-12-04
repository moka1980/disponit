"""Vaktenes arbeider (261): henter det nye fra kildene og regner treff.

Kalles fra `kjor_evidensreaper` — timeren som alt går hvert femte minutt.
Hver kilde hentes høyst hver sjette time; sveipen (`vakt_sveip`) går hver
gang og er billig: den regner bare treff for firmaer som har en profil.
Firmaet får ÉN melding om morgenen (267): hva som er nytt i hver vakt.

INNSYN kommer fra eInnsyns åpne søk (ingen nøkkel) og er SØKEDREVET:
firmaenes ord sendes til søket, og posten bærer ordet den ble funnet på.
ANBUD hentes IKKE her: Doffin krever en nøkkel, og KEK-en som åpner den
finnes bare hos planarbeideren (`plan/vaktkilder.py`).

TILSKUDD kommer fra Støtteregisteret hos Brønnøysundregistrene (åpent,
ingen nøkkel). Der står ordningene som er statsstøtte: navnet, hvem som
gir støtten, fylke, næring, hvor lenge ordningen varer og lenken til den.
Kilden har INGEN SØKNADSFRIST og ingen beskrivelse; teksten vi viser er
satt sammen av registerets egne koder (type støtte, formål, størrelse).
Hele lista hentes hver gang, og ordninger som ikke lenger er aktive tas
ut (`vakt_tilskudd_synk`). Det eieren har lagt inn selv, røres ikke.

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


EINNSYN = "https://api.einnsyn.no/search"
#: SLIK LENKER eINNSYN SELV til en journalpost (lest av søkesiden deres
#: 4.12.2026): saksmappa i `id`, journalposten i `jid`, begge som den
#: EKSTERNE id-en (en IRI) — ikke API-ets egne `jp_…`/`sm_…`. Første utgave
#: gjettet `/journalpost/jp_…`, som nettstedet svarer «404 Finner ikke
#: siden» på; eier fant det da han trykket på et treff. (Serveren svarer
#: 200 på alt — siden tegnes i nettleseren — så bare en ekte nettleser
#: viser forskjellen.)
EINNSYN_SIDE = "https://einnsyn.no/saksmappe"


def innsyn_lenke(j: dict) -> str:
    """Adressen til journalposten på einnsyn.no, eller tom streng når vi
    ikke har det som trengs. INGEN lenke er bedre enn en som gir 404."""
    import re
    sak = j.get("saksmappe")
    sak_id = sak.get("externalId") if isinstance(sak, dict) else None
    jp_id = j.get("externalId")
    if not (isinstance(sak_id, str) and sak_id
            and isinstance(jp_id, str) and jp_id):
        return ""
    url = EINNSYN_SIDE + "?" + urllib.parse.urlencode(
        {"id": sak_id, "jid": jp_id})
    return url if re.fullmatch(r"https://[^\s]{4,490}", url) else ""
#: Hvor lenge ett innsynsløp får vare. Timeren har mer å gjøre; ordene som
#: ikke rakk, tas i neste løp (lista er sortert, og løpet roterer ikke —
#: derfor er grensen satt så de fleste rekker det).
INNSYN_BUDSJETT_S = 90.0
INNSYN_PER_ORD = 50


def innsyn_post(j: dict, ordet: str) -> dict | None:
    """Én journalpost fra eInnsyn -> en `vaktpost`. Bare den OFFENTLIGE
    tittelen brukes; posten bærer ordet den ble funnet på."""
    jid = str(j.get("id") or "")
    tittel = str(j.get("offentligTittel") or "").strip()
    if not jid.startswith("jp_") or not tittel:
        return None
    enhet = j.get("journalenhet")
    navn = str(enhet.get("navn") or "") if isinstance(enhet, dict) else ""
    # HVEM ENHETEN HØRER TIL. Oslo kommune journalfører som «Helseetaten»,
    # «Bydel Frogner» og «Bymiljøetaten» — ingen av dem har «Oslo» i
    # navnet, så firmaet som avgrenset til «Oslo kommune» fikk null treff
    # (eier 4/12). eInnsyn oppgir eieren i `parent`; den står med i stedet
    # det avgrenses på, mens `part` (det som vises) er enheten selv.
    eier = enhet.get("parent") if isinstance(enhet, dict) else None
    eiernavn = str(eier.get("navn") or "") if isinstance(eier, dict) else ""
    sted = navn if not eiernavn or eiernavn == navn \
        else f"{navn}, {eiernavn}"
    # NÅR DEN BLE SYNLIG, ikke når den ble journalført: en post fra i
    # fjor som legges ut i dag, er ny for firmaet i dag — og treffene
    # regnes mot de siste 60 dagene.
    dato = str(j.get("publisertDato") or "")[:10] \
        or str(j.get("journaldato") or "")[:10] \
        or date.today().isoformat()
    return {"ekstern_id": jid, "tittel": tittel[:300],
            "tekst": f"Søkeord: {ordet}", "part": navn[:300],
            "sted": sted[:200], "naering": "", "dato": dato,
            "url": innsyn_lenke(j)}


def hent_innsyn(fra: date, ordene, *, les=_les_json,
                klokke=None) -> list[dict]:
    """Ett søk per ord, nyeste først, siden `fra`."""
    import time
    klokke = klokke or time.monotonic
    start = klokke()
    poster = []
    for ordet in ordene or ():
        if klokke() - start > INNSYN_BUDSJETT_S:
            break
        # `expand` to ganger: eieren av enheten (stedet det avgrenses på)
        # og saksmappa (lenken trenger dens eksterne id).
        q = urllib.parse.urlencode([
            ("entity", "Journalpost"), ("query", ordet),
            ("limit", INNSYN_PER_ORD), ("sortBy", "publisertDato"),
            ("sortOrder", "desc"), ("expand", "journalenhet.parent"),
            ("expand", "saksmappe"),
            ("publisertDatoFrom", fra.isoformat())])
        d = les(f"{EINNSYN}?{q}")
        for j in (d or {}).get("items") or []:
            p = innsyn_post(j, ordet) if isinstance(j, dict) else None
            if p:
                poster.append(p)
    return poster


STOTTE = "https://stottetiltak-registerinfo-api.app.brreg.no/api/v1"
STOTTE_SIDER = 10
STOTTE_PER_SIDE = 1000
#: Fylkesnumrene registeret bruker (kodelista `region`, lest 3.12.2026)
#: -> dagens fylker. Numre fra før 2020 og 2024 forekommer fortsatt.
#: Svalbard (21) står ikke her: ingen av fylkene kundene krysser av.
FYLKESNUMMER = {
    "03": ("Oslo",), "11": ("Rogaland",), "15": ("Møre og Romsdal",),
    "18": ("Nordland",), "31": ("Østfold",), "32": ("Akershus",),
    "33": ("Buskerud",), "34": ("Innlandet",), "39": ("Vestfold",),
    "40": ("Telemark",), "42": ("Agder",), "46": ("Vestland",),
    "50": ("Trøndelag",), "55": ("Troms",), "56": ("Finnmark",),
    "30": ("Østfold", "Akershus", "Buskerud"),
    "38": ("Vestfold", "Telemark"), "54": ("Troms", "Finnmark"),
    "01": ("Østfold",), "02": ("Akershus",), "04": ("Innlandet",),
    "05": ("Innlandet",), "06": ("Buskerud",), "07": ("Vestfold",),
    "08": ("Telemark",), "09": ("Agder",), "10": ("Agder",),
    "12": ("Vestland",), "14": ("Vestland",), "16": ("Trøndelag",),
    "17": ("Trøndelag",), "19": ("Troms",), "20": ("Finnmark",),
}
ANTALL_FYLKER = 15
STORRELSER = {"foretakskategori.liteForetak": "små",
              "foretakskategori.mellomstortForetak": "mellomstore",
              "foretakskategori.stortForetak": "store"}


def _post_json(url: str, kropp):
    req = urllib.request.Request(
        url, data=json.dumps(kropp).encode("utf-8"), method="POST",
        headers={"accept": "application/json",
                 "content-type": "application/json",
                 "user-agent": "disponit-vakt/1"})
    with urllib.request.urlopen(req, timeout=FRIST_S * 2) as svar:
        return json.loads(svar.read().decode("utf-8"))


def _koder(verdi, prefiks: str) -> list[str]:
    """Alle strenger som begynner med `prefiks`, hvor dypt de enn står.
    Formålene ligger tre–fire nivåer nede, på ulik plass per rettsgrunnlag."""
    ut: list[str] = []

    def gaa(v):
        if isinstance(v, str):
            if v.startswith(prefiks) and v not in ut:
                ut.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                gaa(x)
        elif isinstance(v, list):
            for x in v:
                gaa(x)
    gaa(verdi)
    return ut


def _stotte_url(adresser) -> str:
    """Første lenke som kan vises. Registeret har «www.x.no» uten skjema
    og noen http-lenker; begge gjøres til https. Ingen brukbar = tom."""
    import re
    for u in adresser if isinstance(adresser, list) else []:
        u = str(u or "").strip().split()[0] if str(u or "").strip() else ""
        if u.lower().startswith("http://"):
            u = "https://" + u[7:]
        elif u and "://" not in u:
            u = "https://" + u
        if re.fullmatch(r"https://[^\s]{4,490}", u):
            return u
    return ""


_SMAAORD = frozenset({"og", "i", "for", "av", "på", "til", "ved",
                      "kommune", "fylkeskommune"})


def _pent(navn: str) -> str:
    """«MØRE OG ROMSDAL FYLKESKOMMUNE» -> «Møre og Romsdal fylkeskommune».
    Registeret skriver giverne med store bokstaver. Korte ord uten vokal-
    veksling («SF», «AS», «KF») er forkortelser og står som de er."""
    if navn != navn.upper():
        return navn
    ut = []
    for i, o in enumerate(navn.split()):
        if o.lower() in _SMAAORD and i:
            ut.append(o.lower())
        elif len(o) <= 3 and o.isalpha():
            ut.append(o)
        else:
            ut.append("-".join(d[:1] + d[1:].lower() for d in o.split("-")))
    return " ".join(ut)


def _givere(navn: list[str]) -> str:
    """Høyst tre navn; resten telles. En bredbåndsordning har tolv
    fylkeskommuner som givere, og det er ikke en linje noen leser."""
    unike = []
    for n in navn:
        if n and n not in unike:
            unike.append(n)
    vist = ", ".join(_pent(n) for n in unike[:3])
    if len(unike) > 3:
        vist += f" og {len(unike) - 3} andre"
    return vist


def _formaal(navn: list[str]) -> str:
    """Formålene, med det felles forleddet sagt én gang:
    «Støtte til FoU-prosjekter - Grunnforskning» og «… - Industriell
    forskning» blir «Støtte til FoU-prosjekter (grunnforskning,
    industriell forskning)»."""
    grupper: dict[str, list[str]] = {}
    for n in navn:
        hode, _, hale = n.partition(" - ")
        g = grupper.setdefault(hode.strip(), [])
        hale = hale.strip()
        if hale and hale not in g:
            g.append(hale)
    biter = []
    for hode, haler in list(grupper.items())[:6]:
        biter.append(hode + (" (" + ", ".join(
            h[:1].lower() + h[1:] for h in haler) + ")" if haler else ""))
    return ", ".join(biter)


def stotte_post(o: dict, i_dag: date, navn: dict | None = None) -> dict | None:
    """Én støtteordning fra registeret -> en `vaktpost`. None når den ikke
    er aktiv i dag, er støtte til ett enkelt foretak, eller mangler nummer
    eller navn.

    `navn` er kodelistene (kode -> norsk navn). Mangler en kode der,
    utelates den — en rå kode er ikke noe en kunde skal lese.
    """
    navn = navn or {}
    nr = str(o.get("stoettetiltaksnummer") or "")
    if not nr.isdigit() or len(nr) > 20:
        return None
    if not str(o.get("status") or "").endswith(".registrert"):
        return None
    # BARE ORDNINGER NOEN KAN SØKE PÅ. «adHoc» er støtte til ett navngitt
    # foretak («Investeringsstøtte til FK Bodø/Glimt») — offentlig, men
    # ikke noe et annet firma kan få.
    if o.get("stoetteordningstype") != "ordinaer":
        return None
    var = o.get("varighet") if isinstance(o.get("varighet"), dict) else {}
    fra, til = str(var.get("fraDato") or "")[:10], \
        str(var.get("tilDato") or "")[:10]
    try:
        if fra and date.fromisoformat(fra) > i_dag:
            return None
        if til and date.fromisoformat(til) < i_dag:
            return None
    except ValueError:
        return None
    titler = [x for x in (o.get("navn") or []) if isinstance(x, dict)
              and str(x.get("tekst") or "").strip()]
    norsk = [x for x in titler if x.get("spraak") in ("NOR", "NOB", "NNO")]
    if not titler:
        return None
    tittel = str((norsk or titler)[0]["tekst"]).strip()
    givere = _givere([
        str((r.get("rolleinnehaver") or {}).get("navn") or "").strip()
        for r in (o.get("rolle") or []) if isinstance(r, dict)
        and str(r.get("type") or "").endswith(".stoettegiver")])
    # STED. Tom = hele landet. Alle femten fylkene er også hele landet.
    fylker: list[str] = []
    if o.get("regionsnivaa") == "spesifiktValgteRegioner":
        for k in o.get("region") or []:
            for f in FYLKESNUMMER.get(str(k), ()):
                if f not in fylker:
                    fylker.append(f)
    sted = "" if len(fylker) >= ANTALL_FYLKER else ", ".join(fylker)
    # NÆRING. Registeret oppgir næringsgrupper («43.2»). Blir lista for
    # lang for feltet, faller vi til næringene («43»); er også den for
    # lang, gjelder ordningen så bredt at den vises for alle.
    naering = ""
    if not o.get("gjelderAlleNaeringer"):
        import re
        koder = [str(k) for k in (o.get("naering") or [])
                 if re.fullmatch(r"[0-9]{2}(\.[0-9]{1,3})?", str(k))
                 and not str(k).startswith("00")]
        for kandidat in (koder, sorted({k[:2] for k in koder})):
            if len(",".join(kandidat)) <= 200:
                naering = ",".join(kandidat)
                break
    biter = []
    typer = [navn[k] for k in (o.get("stoetteinstrument") or [])
             if k in navn]
    if typer:
        biter.append(", ".join(typer) + ".")
    formaal = _formaal([navn[k] for k in _koder(
        o.get("statsstoettegrunnlag"), "formaalstype.") if k in navn])
    if formaal:
        biter.append("Formål: " + formaal + ".")
    for_ = [STORRELSER[k] for k in (o.get("stoerrelseStoettemottaker") or [])
            if k in STORRELSER]
    if for_ and len(for_) < len(STORRELSER):
        biter.append("For " + " og ".join(for_) + " foretak.")
    return {"ekstern_id": "sr-" + nr, "tittel": tittel[:300],
            "tekst": " ".join(biter)[:4000], "part": givere[:300],
            "sted": sted[:200], "naering": naering,
            "dato": str(o.get("opprettet") or "")[:10]
            or i_dag.isoformat(),
            "frist": f"{til}T23:59:59+01:00" if til else None,
            "url": _stotte_url(o.get("nettadresse"))}


def _kodenavn(les) -> dict:
    """Kodelistene teksten bygges av: type støtte og formål."""
    ut = {}
    for liste in ("stoetteinstrumenttype", "formaalstype"):
        for k in les(f"{STOTTE}/kodeliste/{liste}?language=NOB") or []:
            if isinstance(k, dict) and k.get("identifikator") \
                    and str(k.get("navn") or "").strip():
                ut[str(k["identifikator"])] = str(k["navn"]).strip()
    return ut


def hent_stotteordninger(i_dag: date | None = None, *, les=_les_json,
                         post=_post_json) -> list[dict]:
    """ALLE aktive ordninger. Lista er hele sannheten: det som ikke står
    i den, tas ut av vakten. Derfor kastes enhver feil underveis videre —
    en halv liste ville slettet den andre halvparten."""
    i_dag = i_dag or date.today()
    navn = _kodenavn(les)
    sett: dict[str, dict] = {}
    for side in range(1, STOTTE_SIDER + 1):
        q = urllib.parse.urlencode({"pageSize": STOTTE_PER_SIDE,
                                    "page": side, "sortBy": "OPPRETTET",
                                    "sortDirection": "ASC"})
        d = post(f"{STOTTE}/soek/stoetteordning?{q}", [])
        rader = (d or {}).get("stoetteordning") if isinstance(d, dict) \
            else None
        if not isinstance(rader, list):
            raise ValueError("stotteregisteret: uventet svar")
        for o in rader:
            p = stotte_post(o, i_dag, navn) if isinstance(o, dict) else None
            if p:
                sett[p["ekstern_id"]] = p
        if len(rader) < STOTTE_PER_SIDE:
            return list(sett.values())
    raise ValueError("stotteregisteret: flere sider enn ventet")


#: Kildene som hentes. Hver gir (fra-dato, ord) -> liste av poster.
KILDER = {"nyefirma": lambda fra, _ord: hent_nye_firmaer(fra),
          "innsyn": hent_innsyn,
          "tilskudd": lambda _fra, _ord: hent_stotteordninger()}
#: Kildene der lista er HELE sannheten: det som mangler, tas ut.
HELLISTE = {"tilskudd": "vakt_tilskudd_synk"}
#: Kildene som søker på firmaenes egne ord.
ORDSTYRT = frozenset({"innsyn"})


def kjor(conn, *, kilder=None, naa: datetime | None = None,
         sammendrag_naa: datetime | None = None) -> Resultat:
    """`kilder` er testsnittet: {vakt: funksjon(fra, ord) -> poster}.

    `sammendrag_naa` er testsnittet for KLOKKA i det daglige sammendraget
    (267): det sendes fra kl. 07 norsk tid, og en test som kjøres om
    natten skal ikke bli rød av det. None = nå."""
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
        ordene = None
        if vakt in ORDSTYRT:
            try:
                ordene = [r[0] for r in conn.execute(
                    "SELECT ord FROM vakt_sokeord(%s)", (vakt,)).fetchall()]
                conn.commit()
            except Exception:
                _rull(conn)
                r.feilet = True
                continue
            if not ordene:
                continue                  # ingen ser etter noe ennå
        try:
            poster = hent(fra, ordene)
            utfall = "ok"
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            poster, utfall = [], "nett"
        try:
            nye = 0
            if poster and vakt in HELLISTE:
                nye = conn.execute(
                    f"SELECT {HELLISTE[vakt]}(%s::jsonb)",
                    (json.dumps(poster),)).fetchone()[0]
            elif poster:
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
        rad = conn.execute("SELECT * FROM vakt_sveip(%s, %s)",
                           (500, sammendrag_naa)).fetchone()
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
