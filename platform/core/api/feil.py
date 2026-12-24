"""Feilveitabellen fra v2 Del 4 som DATA, ikke som prosa.

Hele kontrakten står som én tabell her, og både app.py, kjerne.py og
testene leser den samme tabellen. Grunnen er konkret: spesifikasjonen
krever «én test per rad», og en tabell som bare finnes i et
markdown-dokument kan ikke telles opp av en test. Med tabellen i kode kan
testsuiten iterere over den og bevise at hver rad har både en kodevei og
en test — og at ingen rad forsvinner stille.

Routing (v2 Del 4 + v3-delta pkt. 5):
  avvis      — kun HTTP-svar, ingen sak, ingen sikkerhetslogg
  sikkerhet  — strukturert sikkerhetslogg + metric. `sakstype` sier om det
               I TILLEGG opprettes en M-37-sak (v2s «sikkerhet +
               m37-referanse»); er den None, finnes det ingen loggpost å
               feste saken til, og da blir det logg/metric alene.
  drift      — alarm + nødlogg. Samme regel for `sakstype`: sak kun når
               tenanten er identifisert (v3-delta pkt. 5).
  m37        — ordinær unntakskø, `sakstype='normal'`.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Feilvei:
    kode: str
    http: int
    routing: tuple[str, ...]
    sakstype: str | None = None      # unntak.sakstype; None = ingen rad
    aggregert: bool = False          # samles i metric, aldri én sak per treff
    beslutningssvar: bool = False    # 200 med STOPP i kroppen, ikke feilkropp
    notat: str = ""


#: Radene fra v2 Del 4, i samme rekkefølge som i spesifikasjonen.
FEILVEIER: tuple[Feilvei, ...] = (
    Feilvei("token_ugyldig", 401, ("sikkerhet",), None, notat=(
        "Ingen tenant-sak, ingen policylasting: tenanten er ukjent, og en"
        " sak hos feil tenant er verre enn ingen sak.")),
    Feilvei("scope_mangler", 403, ("sikkerhet",), None),
    # 063 (#165): fornyelsesveien. Identitetsavvik er ÉN kode uten
    # detaljer (et oppslagsverk over andres claims skal ikke finnes);
    # utløpt lease/frist/rullet epoch er den ENE grenen utføreren kan
    # handle på (arbeidet er tapt — slutt å jobbe, ikke prøv igjen).
    Feilvei("lease_ikke_fornybar", 404, ("sikkerhet",), None),
    Feilvei("lease_utlopt", 409, ("drift",), None),
    Feilvei("idempotensnokkel_mangler", 400, ("avvis",), None),
    Feilvei("idempotenskonflikt", 409, ("avvis",), None, aggregert=True),
    # 044: planovergang i ulovlig tilstand (aktivere en aktiv, gjenoppta
    # en stanset) — tilstandskonflikt, ikke valideringsfeil.
    Feilvei("plan_ulovlig_tilstand", 409, ("avvis",), None),
    # 089 (M-35): kontinuitetsregisterets doerer nekter en overgang
    # tilstanden ikke tillater — lukking uten etteranalyse-post, en post
    # paa en alt lukket hendelse, en vakt som avviser. 409, ikke 400:
    # kroppen ER velformet; det er TILSTANDEN som sier nei, og
    # forskjellen er hele forklaringen mennesket i flaten trenger.
    Feilvei("kontinuitet_ulovlig_tilstand", 409, ("avvis",), None),
    # 094 (M-5): malregisterets doerer nekter en overgang tilstanden ikke
    # tillater — publisering av noe som alt er publisert, tilbaketrekking
    # av et utkast, publisering av en mal som refererer et UDEKLARERT
    # felt, og utfylling av en versjon som ikke er i kraft. 409 av samme
    # grunn som over: kroppen ER velformet, det er TILSTANDEN som sier
    # nei — og for malen er den forskjellen selve svaret («feltet maa
    # deklareres», ikke «noe gikk galt»).
    Feilvei("dokumentmal_ulovlig_tilstand", 409, ("avvis",), None),
    # 096 (M-21): pliktregisterets doerer nekter en overgang tilstanden
    # ikke tillater — lukking uten kvitteringsreferanse, bortfall uten
    # begrunnelse, en eier som ikke er medlem av tenanten, eller en plikt
    # som alt er lukket/bortfalt. 409 av samme grunn som raden over:
    # kroppen ER velformet, det er TILSTANDEN (eller innholdskravet
    # basen haandhever) som sier nei, og forskjellen er hele
    # forklaringen mennesket i flaten trenger.
    Feilvei("plikt_ulovlig_tilstand", 409, ("avvis",), None),
    # 097 (M-12): tilgangsregisterets dører nekter en registrering
    # tilstanden ikke tillater — en eier som ikke er medlem av tenanten,
    # et objekt som ikke finnes, en hjemmel som bare er blanktegn, eller
    # den samme tildelingen (objekt, subjekt, nivå) en gang til. 409 av
    # samme grunn som raden over: kroppen ER velformet, det er
    # TILSTANDEN (eller innholdskravet basen håndhever) som sier nei, og
    # forskjellen er hele forklaringen mennesket i flaten trenger.
    Feilvei("tilgang_ulovlig_tilstand", 409, ("avvis",), None),
    # 098 (M-22): lisensregisterets doerer nekter en overgang tilstanden
    # ikke tillater — avslutning uten begrunnelse, en eier som ikke er
    # medlem av tenanten, en fornyelsesdato som flyttes bakover, eller en
    # lisens som alt er avsluttet. 409 av samme grunn som raden over:
    # kroppen ER velformet, det er TILSTANDEN (eller innholdskravet basen
    # haandhever) som sier nei. Egen kode og ikke plikt-radens: to
    # registre med hver sin dom skal ikke dele feilkode, ellers blir
    # flatens forklaring til mennesket en gjetning om hvilket register
    # som sa nei.
    Feilvei("lisens_ulovlig_tilstand", 409, ("avvis",), None),
    # 099 (M-30): forespoerselsregisterets doerer nekter en overgang
    # tilstanden ikke tillater — et svar uten svarhenvisning, et avslag
    # uten begrunnelse, en eier som ikke er medlem av tenanten, en
    # forlengelse forbi art. 12-taket paa to maaneder, et lager som ikke
    # staar i M-4s retensjonsregister, eller en sak som alt er
    # besvart/avvist. 409 av samme grunn som radene over: kroppen ER
    # velformet, det er TILSTANDEN (eller lovkravet basen haandhever)
    # som sier nei.
    Feilvei("personvernsak_ulovlig_tilstand", 409, ("avvis",), None),
    # 100 (M-34): kontrollregisterets doerer nekter det tilstanden eller
    # innholdskravet ikke tillater — en etterproving uten
    # evidenshenvisning eller dato, et avvik uten beskrivelse, en
    # ikke-relevant-beslutning uten begrunnelse, en eier eller en
    # utfoerer som ikke er aktivt medlem, eller en kontroll som alt staar
    # som ikke relevant. 409 av samme grunn som raden over: kroppen ER
    # velformet, det er BASEN som sier nei — og for kontrollregisteret er
    # den forskjellen selve svaret. «Vi kan ikke vise at vi gjorde dette»
    # er en annen setning enn «noe gikk galt», og det er nettopp den
    # forskjellen modulen finnes for.
    Feilvei("kontroll_ulovlig_tilstand", 409, ("avvis",), None),
    # 101 (M-13): avstemmingsregisterets doerer nekter det tilstanden
    # eller innholdskravet ikke tillater — et fortegn som ikke svarer til
    # bilagets retning, en match som ville gitt overdekning, en bankpost
    # som alt er avstemt, en bankreferanse som dukker opp med et annet
    # beloep, et kontonummer for kort til aa kunne maskeres. 409 av samme
    # grunn som radene over: kroppen ER velformet, det er BASEN som sier
    # nei — og her er den forskjellen selve svaret. «Disse to hoerer ikke
    # sammen» er en annen setning enn «noe gikk galt».
    Feilvei("avstemming_ulovlig_tilstand", 409, ("avvis",), None),
    # 102 (M-17): henvendelsesregisterets doerer nekter det tilstanden
    # eller innholdskravet ikke tillater — «besvart» uten et utkast
    # merket brukt_manuelt, en lukket henvendelse paa vei til unntakskoen,
    # et utkast som alt er avgjort, en avsender som ikke er en hash. 409
    # av samme grunn som radene over: kroppen ER velformet, det er BASEN
    # som sier nei. «Vi kan ikke vise at noen svarte» er en annen setning
    # enn «noe gikk galt».
    Feilvei("henvendelse_ulovlig_tilstand", 409, ("avvis",), None),
    # 270: tilbudet har gått ut (sendt) og kan ikke endres, eller er
    # ikke sendt og kan ikke avgjøres.
    Feilvei("kundetilbud_ulovlig_tilstand", 409, ("avvis",), None),
    # 278: fakturaen er betalt eller avskrevet og kan ikke endres, kan ikke
    # purres nå (ikke forfalt, purret denne uka, tre ganger alt), eller
    # har fått en påminnelse og kan ikke slettes.
    Feilvei("utestaende_ulovlig_tilstand", 409, ("avvis",), None),
    # 285: et personvernbrudd som alt er avgjort.
    Feilvei("personvernbrudd_avgjort", 409, ("avvis",), None),
    # 283: et steg på en sjekkliste som er arkivert.
    Feilvei("ansatte_arkivert", 409, ("avvis",), None),
    # 280: «vi har sett over lista» når lista er tom.
    Feilvei("beredskap_tom_liste", 409, ("avvis",), None),
    # 278: fakturanummeret finnes alt hos firmaet.
    Feilvei("utestaende_finnes", 409, ("avvis",), None),
    # 103 (M-18): onboardingregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — et steg fullfoert foer sitt
    # forgjengersteg, et loep merket «fullfoert» med obligatoriske steg
    # ugjort, en eier som ikke er aktivt medlem, et avbrutt loep uten
    # begrunnelse. 409 av samme grunn som radene over: kroppen ER
    # velformet, det er BASEN som sier nei. «Vi er ikke der ennaa» er en
    # annen setning enn «noe gikk galt».
    Feilvei("onboarding_ulovlig_tilstand", 409, ("avvis",), None),
    # 104 (M-23): fordringsregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — et trinnhopp, en eskalering paa et
    # avsluttet krav, en overbetaling, en purreplan der eskaleringen gaar
    # bakover, en ettergivelse uten begrunnelse. 409 av samme grunn som
    # radene over: kroppen ER velformet, det er BASEN som sier nei. For
    # en kunde er forskjellen mellom en paaminnelse og et inkassovarsel
    # hele saken, og «det trinnet er ikke naadd» er en annen setning enn
    # «noe gikk galt».
    Feilvei("fordring_ulovlig_tilstand", 409, ("avvis",), None),
    # 105 (M-24): leverandorregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — en maaling utenfor avtalens gyldighet,
    # en maaling mot en avsluttet avtale, to aktive avtaler paa samme
    # leverandoer og ytelse, en ukjent SLA-type, en avslutning uten
    # begrunnelse. 409 av samme grunn som raden over: kroppen ER
    # velformet, det er BASEN som sier nei. En maaling mot en avtale som
    # ikke gjaldt den dagen er et tall uten dom, og «avtalen gjaldt ikke
    # da» er en annen setning enn «noe gikk galt».
    Feilvei("leverandor_ulovlig_tilstand", 409, ("avvis",), None),
    # 106 (M-14): fakturaregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — den EKSAKTE dubletten (samme leverandoer
    # og samme fakturanummer), en faktura der netto + mva ikke gaar opp i
    # brutto, to overlappende mvasatsperioder, en avgjoerelse uten
    # begrunnelse, en manuell kontroll uten notat, og et forsoek paa aa
    # gjenaapne en avgjort faktura. 409: kroppen ER velformet, det er
    # BASEN som sier nei. «Denne fakturaen har vi alt» er en annen
    # setning enn «noe gikk galt» — og det er nettopp den kontrollen
    # modulen er navngitt for i policyen.
    Feilvei("faktura_ulovlig_tilstand", 409, ("avvis",), None),
    # 107 (M-25): prosjektregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — en milepael merket naadd uten en
    # henvisning til hva som dokumenterer den, en betalingsplan uten
    # milepaeler, arbeid foert paa et avsluttet prosjekt, en endring av
    # en naadd milepael, og et forsoek paa aa gjenaapne et prosjekt.
    # 409: kroppen ER velformet, det er BASEN som sier nei. «Denne
    # milepaelen har ingen dokumentasjon» er en annen setning enn «noe
    # gikk galt» — og en automatisk faktura paa en udokumentert milepael
    # er penger krevd for arbeid som kanskje ikke er gjort.
    Feilvei("prosjekt_ulovlig_tilstand", 409, ("avvis",), None),
    # 108 (M-26): prisbokas doerer og vakter nekter det tilstanden ikke
    # tillater — en pris skrevet BAKOVER, en prisendring uten
    # begrunnelse, et forsoek paa aa endre en frosset pris, to
    # overlappende versjoner, og en klausulhash som ikke stemmer med
    # teksten. 409: kroppen ER velformet, det er BASEN som sier nei.
    # «En pris skrives ikke bakover» er en annen setning enn «noe gikk
    # galt» — og «hva sto her da» er hele spoersmaalet boka finnes for aa
    # svare paa.
    Feilvei("prisbok_ulovlig_tilstand", 409, ("avvis",), None),
    # 109 (M-27): lagerregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — en NEGATIV BEHOLDNING, et
    # bestillingspunkt skrevet BAKOVER, et forsoek paa aa endre en
    # frosset hovedbokslinje, to overlappende punktversjoner, og en
    # bevegelse paa en deaktivert vare. 409: kroppen ER velformet, det
    # er BASEN som sier nei. «Beholdningen ville blitt negativ» er en
    # annen setning enn «noe gikk galt» — en negativ beholdning er ikke
    # en tilstand i verden, den er en maaling som er feil.
    Feilvei("lager_ulovlig_tilstand", 409, ("avvis",), None),
    # 110 (M-42): kontoregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — en konto paa en deaktivert mottaker, et
    # for kort kontonummer, et forsoek paa aa endre en frosset oppgave,
    # og — den som betyr mest — DEN SOM OPPGA KONTOEN SOM PROEVER AA
    # VERIFISERE DEN SELV. 409: kroppen ER velformet, det er BASEN som
    # sier nei. Er de samme, er ingenting verifisert, og
    # `konto_verifisert_uavhengig` er nettopp navnet paa det vilkaaret.
    Feilvei("kontovakt_ulovlig_tilstand", 409, ("avvis",), None),
    # 111 (M-41): betalingsregisterets doerer og vakter nekter det
    # tilstanden ikke tillater — en status i FRAMTIDA (som ville vaert
    # usynlig for sveipen og dermed skjult et statusskift), samme
    # kildehendelse to ganger, et forsoek paa aa endre en frosset
    # hendelse, og to overlappende abonnementsperioder. 409: kroppen ER
    # velformet, det er BASEN som sier nei.
    Feilvei("betaling_ulovlig_tilstand", 409, ("avvis",), None),
    # 112 (M-19): en adresse med dato i framtida (som ville vaert siste
    # versjon for DOEREN og usynlig for SVEIPEN), samme kildehendelse to
    # ganger, et forsoek paa aa endre en frosset versjon eller kontroll,
    # og en kontroll av et deaktivert subjekt. 409: kroppen ER
    # velformet, det er BASEN som sier nei.
    Feilvei("adresse_ulovlig_tilstand", 409, ("avvis",), None),
    # 113 (M-39): en time ARBEIDET i framtida (som ville vaert usynlig
    # for sveipen), samme kildehendelse to ganger, et forsoek paa aa
    # endre en frosset time, en plan skrevet bakover, og en uke kortere
    # enn en dag. 409: kroppen ER velformet, det er BASEN som sier nei.
    Feilvei("lonn_ulovlig_tilstand", 409, ("avvis",), None),
    # 114 (M-44): et samtykke som INNTREFFER i framtida (som ville
    # vaert usynlig for sveipen), samme kildehendelse to ganger, et
    # forsoek paa aa endre en frosset samtykkehendelse, en avlyst
    # kampanje som legges plan i, og en deaktivert mottaker. 409:
    # kroppen ER velformet, det er BASEN som sier nei.
    Feilvei("kampanje_ulovlig_tilstand", 409, ("avvis",), None),
    Feilvei("body_for_stor", 413, ("sikkerhet",), None, aggregert=True),
    Feilvei("body_lengde_ugyldig", 411, ("sikkerhet",), None, aggregert=True),
    Feilvei("request_feilformet", 400, ("sikkerhet",), None, aggregert=True,
            notat="ALDRI full payload i sak eller logg."),
    Feilvei("policy_ukjent", 404, ("avvis",), None, notat=(
        "Samme svar enten policyen ikke finnes eller tilhører en annen"
        " tenant — ellers er 404/403 et oppslagsverk over andres policyer.")),
    Feilvei("policy_korrupt", 500, ("drift", "m37"), "drift"),
    Feilvei("register_utilgjengelig", 503, ("drift",), None),
    Feilvei("db_utilgjengelig", 503, ("drift",), None),
    Feilvei("attestasjon_signatur_ugyldig", 200, ("sikkerhet", "m37"),
            "sikkerhet", beslutningssvar=True),
    Feilvei("attestasjon_feil_binding", 200, ("sikkerhet", "m37"),
            "sikkerhet", beslutningssvar=True),
    Feilvei("attestasjon_replay", 200, ("sikkerhet", "m37"), "sikkerhet",
            beslutningssvar=True),
    Feilvei("verifikator_ikke_betrodd", 200, ("sikkerhet", "m37"),
            "sikkerhet", beslutningssvar=True, notat=(
                "IKKE ordinær kø — kø-flom-vern (v2 Del 4).")),
    Feilvei("unntak", 200, ("m37",), "normal", beslutningssvar=True),
    Feilvei("stopp_frys", 200, ("m37",), "normal", beslutningssvar=True,
            notat="prioritet=hoy"),
    Feilvei("policyfeil_handlingsbar", 200, ("m37",), "normal",
            beslutningssvar=True),
    Feilvei("unntaksskriv_feilet", 500, ("drift",), None, notat=(
        "Transaksjonen rulles — loggposten committes IKKE, svaret er STOPP.")),
    Feilvei("logging_feilet", 500, ("drift",), None, notat="+ nødlogg, 4.1"),
    Feilvei("tenantnokkel_mangler", 500, ("drift",), None, notat=(
        "Rollback, STOPP — ALDRI klartekstlagring.")),
    Feilvei("rate_grense", 429, ("sikkerhet",), None, aggregert=True),
    Feilvei("cursor_ugyldig", 400, ("sikkerhet",), None),

    # --- PR-006: arbeidskapabiliteter og oppdrag ------------------------
    # Kapabilitetsfeil er 401/403 og IKKE beslutningssvar. En kapabilitet
    # som ikke holder er en autentiseringsfeil, ikke en beslutning om en
    # handling — og en sak her ville dessuten vært på en tenant vi ikke har
    # verifisert at forespørselen tilhører.
    Feilvei("kapabilitet_ugyldig", 401, ("sikkerhet",), None, notat=(
        "Ukjent, utløpt, allerede brukt, eller reservert av en ANNEN"
        " request_id. Samme svar i alle fire tilfellene: en klient som kan"
        " skille dem fra hverandre har et orakel.")),
    Feilvei("kapabilitet_feil_handling", 403, ("sikkerhet",), None, notat=(
        "event.handling != kapabilitetens tillatt_handling. Kapabiliteten"
        " er bundet til ÉN handling ved utstedelse.")),
    Feilvei("kapabilitet_feil_idempotensnokkel", 403, ("sikkerhet",), None,
            notat=("Idempotency-Key må VÆRE repair_operation_id. Ellers kan"
                   " samme kapabilitet gi to ulike forretningshandlinger.")),
    Feilvei("kapabilitet_fencing_tapt", 409, ("drift",), None, notat=(
        "Kapabiliteten var gyldig, men sakens claim/generasjon/lease holder"
        " ikke lenger. Revalidering mot unntaksraden, ikke bare mot"
        " utstedelsesverdiene (v4-delta pkt. 1.2).")),
    Feilvei("oppdrag_tomt", 204, ("avvis",), None, notat=(
        "Ingen oppdrag å plukke. 204 og ikke 404: køen finnes, den er tom.")),
    Feilvei("kvittering_signatur_ugyldig", 403, ("sikkerhet",), "sikkerhet",
            notat="Ugyldig signatur => sikkerhetssak, INGEN statusendring."),
    Feilvei("kvittering_konflikt", 409, ("sikkerhet",), "sikkerhet", notat=(
        "To ulike resultathasher for samme oppdrag. Aldri «siste vinner».")),
    Feilvei("kvittering_for_sen", 410, ("avvis",), None, notat=(
        "Etter evidensfristen. Administrativ import er utenfor PR-006.")),
    # --- PR-007: verifikasjonskvitteringen ------------------------------
    Feilvei("attestasjon_for_gammel", 403, ("sikkerhet",), "sikkerhet", notat=(
        "Policyens `maks_attestasjon_alder_s` er et TAK verifikatoren ikke"
        " kan heve med sitt eget `utloper` (v7 pkt. 1). Sikkerhetssak fordi"
        " en for gammel attestasjon som slipper gjennom er et faktum ingen"
        " lenger står inne for.")),
    Feilvei("modul_inaktiv", 503, ("drift",), None, notat=(
        "Rollback-kontrakten (rollback-m01-v1): modulen er deaktivert i"
        " registeret, og API-et svarer definert i stedet for å feile.")),
    # --- 035: modul-onboarding -------------------------------------------
    Feilvei("modulepoch_utdatert", 403, ("sikkerhet",), None, notat=(
        "Claim/rotasjonsbruk med en annen epoch enn modulens gjeldende."
        " ALLTID 403, aldri 204: «du har ikke lov» og «det finnes ikke"
        " arbeid» må aldri se like ut fra utsiden (035, port 18–19)."
        " Reaktivering krever ny onboarding; rotasjon plukker aldri opp"
        " ny epoch. Også svaret når en kapabilitet skal INNLØSES etter at"
        " et nødstopp har bumpet epoch: fullmakten var gyldig da den ble"
        " utstedt, men deploymenten er det ikke lenger.")),
    Feilvei("modul_ikke_claimbar", 403, ("sikkerhet",), None, notat=(
        "Modultokenets deployment er ikke `claiming`, eller modulen er"
        " ikke aktiv. Eksplisitt avslag (035, port 10): en draining"
        " release kan fortsatt kvittere og laste opp innen evidensfrist,"
        " men aldri claime — og det skal SIES, ikke se ut som tom kø."
        " På INNLØSNINGSveiene (kvittering/artefakt) leses kun modulens"
        " status, aldri livsløpet: nettopp fordi en draining deployment"
        " skal få levere ferdig, mens en nødstoppet ikke skal.")),
    Feilvei("onboarding_avvist", 403, ("sikkerhet",), None, notat=(
        "Innløsning avvist: ukjent id, feil hemmelighet, allerede brukt"
        " eller utløpt — SAMME svar utad for alle fire (035, port 4/6):"
        " et skille ville vært et orakel for gjettverk.")),
    # --- PR-014c: artefakt-skjemavalidering -------------------------------
    Feilvei("artefakt_skjemabrudd", 422, ("sikkerhet",), None, notat=(
        "Rapporten bryter artefakttypens skjema — avvist VED OPPLASTING,"
        " før kryptering (014c §8 pkt. 1). Sikkerhetslogg, ikke sak:"
        " modulen er autentisert, og et skjemabrudd fra en godkjent"
        " controller er noe drift skal SE. Detaljene står i loggen, aldri"
        " i svaret (innholdet kan bære persondata).")),
    Feilvei("artefaktskjema_mangler", 422, ("drift",), None, notat=(
        "Artefakttypens skjema_hash har ingen rad i artefaktskjema —"
        " konfigurasjonsfeil (typen ble registrert før 036s positive"
        " regel). Innhold ingen kan validere tas ikke imot; raden må"
        " registreres via registrer_artefaktskjema().")),
    # --- PR-014c v4: bestillingsveien -------------------------------------
    Feilvei("bestilling_hostname_uverifisert", 403, ("sikkerhet",), None,
            notat=(
        "Bestilling mot et hostname tenanten ikke har VERIFISERT "
        "domenekontroll for — avvist FØR beslutningen tas (038, port 9): "
        "positivt autorisert mål er ikke policyens ansvar, det er "
        "opprettelsens. Sikkerhetslogg: noen ba plattformen lese et mål "
        "de ikke eier.")),
    Feilvei("stillingsprofil_ukjent", 404, ("sikkerhet",), None, notat=(
        "Bestillingens stillingsprofil_ref peker på en profilversjon "
        "tenanten ikke har (#189/061). 404, ikke 400: referanseFORMEN "
        "var gyldig, målet finnes bare ikke — og siden oppslaget er "
        "RLS-gated til egen tenant, lekker svaret ingenting om andres "
        "profiler.")),
    Feilvei("inndata_ubrukelig", 409, ("sikkerhet",), None, notat=(
        "Bestillingens inndata_ref kan ikke bindes: ukjent, utløpt, "
        "ikke ferdig lastet, eller alt bundet til et annet oppdrag — "
        "ETT svar for alle de TERMINALE årsakene (058-formen: et "
        "oppslagsverk over bunter skal ikke finnes). Avvist billig i "
        "forhåndsporten, og endelig av bind_inndata i "
        "fødselstransaksjonen. Den FORBIGÅENDE naboen — bunten er holdt "
        "av en samtidig bestilling — er inndata_opptatt (#215).")),
    Feilvei("fordring_ukjent", 404, ("sikkerhet",), None, notat=(
        "Bestillingens fordring_ref peker på en fordring tenanten ikke "
        "har (146/147, ARC B). 404, ikke 400: referanseFORMEN var gyldig, "
        "målet finnes bare ikke — og som for stillingsprofilen er det "
        "sikkerhetslogg: noen ba om purring på et krav de ikke eier.")),
    Feilvei("fordring_ikke_klar_for_purring", 409, ("drift",), None, notat=(
        "Fordringen finnes, men ingen purring kan bestilles på den nå: "
        "den er betalt eller ettergitt, eller purreplanen har ikke noe "
        "trinn etter det den står på. Målt FØR beslutningen brenner "
        "kvote (rekrutteringsformens økonomi); dørens egen dom ved "
        "utførelsen står uansett bak.")),
    Feilvei("kampanje_ukjent", 404, ("sikkerhet",), None,
            notat="ARC B kampanje: bestillingen peker på en kampanje eller"
                  " mottaker tenanten ikke har — målt FØR beslutningen."),
    Feilvei("kampanje_ikke_klar_for_levering", 409, ("drift",), None,
            notat="ARC B kampanje: kampanjen er avlyst, mottakeren står"
                  " ikke i planen, er deaktivert, mangler adresse, eller"
                  " kampanjen mangler innhold — registerets tilstand,"
                  " ikke policyens dom."),
    Feilvei("tilbud_ukjent", 404, ("sikkerhet",), None,
            notat="ARC B tilbud (170): bestillingen peker på et tilbud"
                  " tenanten ikke har — målt FØR beslutningen."),
    Feilvei("tilbud_ikke_klart_for_sending", 409, ("drift",), None,
            notat="ARC B tilbud (170): tilbudet er ikke godkjent, er"
                  " utløpt eller uten linjer — registerets tilstand, målt"
                  " FØR beslutningen brenner kvote."),
    Feilvei("tilbud_ulovlig_tilstand", 409, ("avvis",), None,
            notat="ARC B tilbud (169): dørens egne nei — et produkt uten"
                  " pris på tilbudsdatoen, en enhetspris over boka, et"
                  " avgjort tilbud som avgjøres igjen."),
    Feilvei("epost_ulovlig_tilstand", 409, ("avvis",), None,
            notat="M-6 (179): utkastets vakt sa nei — et svar som alt er"
                  " sendt eller forkastet kan ikke avgjøres på nytt, og"
                  " «sendt» er kvitteringens vei, aldri en dom. Avvis,"
                  " ikke drift: tilstanden endrer seg ikke av å prøve"
                  " igjen."),
    Feilvei("part_ulovlig_tilstand", 409, ("avvis",), None,
            notat="Partsregisteret (183): dørens egne nei — et"
                  " kontaktpunkt på en deaktivert part, eller en form"
                  " tabellvakten avviser. Avvis, ikke drift: tilstanden"
                  " endrer seg ikke av å prøve igjen."),
    Feilvei("faktura_ukjent", 404, ("sikkerhet",), None,
            notat="ARC B bokføring: bestillingen peker på en faktura"
                  " tenanten ikke har — målt FØR beslutningen."),
    Feilvei("faktura_ikke_klar_for_bokforing", 409, ("drift",), None,
            notat="ARC B bokføring: fakturaen er avvist eller alt bokført,"
                  " eller ligger over tenantens beløpsgrense uten den"
                  " manuelle kontrollen 106 krever — registerets tilstand,"
                  " målt FØR beslutningen brenner kvote."),
    Feilvei("henvendelse_ukjent", 404, ("sikkerhet",), None,
            notat="ARC B kundeservice: bestillingen peker på en henvendelse"
                  " eller et utkast tenanten ikke har — målt FØR"
                  " beslutningen."),
    Feilvei("svar_ikke_klart_for_sending", 409, ("drift",), None,
            notat="ARC B kundeservice: henvendelsen er lukket eller i"
                  " unntakskøen, mangler adresse eller svarvei, eller"
                  " utkastet er ikke henvendelsens — registerets tilstand,"
                  " målt FØR beslutningen brenner kvote."),
    Feilvei("inndata_opptatt", 409, ("drift",), None, notat=(
        "En annen bestilling holder engangsbunten AKKURAT NÅ (#215). "
        "Forbigående, ingen dom: ingen beslutning er tatt, ingen kvote "
        "brukt, og et nytt forsøk med SAMME idempotensnøkkel er samme "
        "operasjon. Skilt fra inndata_ubrukelig fordi klienten velger "
        "nøkkeløkonomi på koden alene: terminal kode roterer nøkkelen, "
        "denne beholder den. Drift, ikke sikkerhet — et sammenstøt i "
        "tid, ikke et forsøk på noe. 058-formen står: koden røper "
        "ingenting en samtidig VINNENDE bestilling ikke alt vet.")),
    Feilvei("evaluering_aktiv", 409, ("drift",), None, notat=(
        "Slett traff en evaluering som ennå ikke er ferdig og ikke har "
        "født kandidatdata (opprettet/plukket uten anker). «Ingenting "
        "lagret» ville vært en løgn om fremtiden — kjøringen skal jo "
        "produsere data. Veien er Avbryt først; flaten viser den "
        "knappen for nettopp disse radene. Drift: et sammenstøt i tid, "
        "ikke et forsøk på noe.")),
    Feilvei("evaluering_terminal", 409, ("drift",), None, notat=(
        "Avbryt traff en evaluering som alt er ferdig (utført, feilet "
        "eller kansellert). Ingen tilstand endres — utfallet står, og "
        "flaten oppfrisker listen i stedet. Drift: et sammenstøt i tid "
        "mellom skjermbildet og basen, ikke et forsøk på noe.")),
    Feilvei("kandidatdata_avvist", 409, ("sikkerhet",), None, notat=(
        "Skriveveien inn i kandidatlagrene (#173) avviste kallet: "
        "oppdraget finnes ikke hos tenanten, er ikke aktivt claimet av "
        "denne modulen med dette claim-paret, leasen er utløpt, eller "
        "retensjonsankeret er reapet. ETT svar for alle årsakene — et "
        "oppslagsverk over claims og prosesser skal ikke finnes "
        "(058-formen). Fullmakten er CLAIMETS, som kvittering/fornyelse: "
        "modultokenet svarer bare på hvilken deployment dette er.")),
    Feilvei("kandidatdata_konflikt", 409, ("sikkerhet",), None, notat=(
        "En kandidatdatarad med samme nøkkel finnes alt med ANNET "
        "innhold (#173). Lagrene er append-only og skriveveien er "
        "idempotent på payload-likhet: en retry etter tapt lease skriver "
        "de samme bytene og er et stille ja — et AVVIKENDE re-skriv er "
        "derimot to sannheter om samme dokument, og det committes "
        "aldri i stillhet. Sikkerhetslogg: noen forsøkte å bytte "
        "innholdet under en eksisterende evidensnøkkel.")),
    Feilvei("vilkar_ikke_godtatt", 409, ("avvis",), None, notat=(
        "Registreringen (235): vilkårene og databehandleravtalen er "
        "publisert, og kroppen godtok ikke NETTOPP de gjeldende versjonene "
        "(`godtar`). Ingen firma opprettes. 409: kroppen er velformet, men "
        "et samtykke til en annen versjon enn den som står på siden er "
        "ikke et samtykke.")),
    Feilvei("firma_pauset", 409, ("avvis",), None, notat=(
        "Firmaet står stille (eiers vedtak 27/11): prøveperioden er over "
        "(`utlopt`) eller plattformeieren har stengt det (`stengt`). "
        "Ingen bestilling — verken agentens eller et menneskes — før "
        "firmaet er aktivert igjen. Lesing og eksport består. 409, ikke "
        "403: kalleren HAR rettigheten; det er firmaets tilstand som "
        "nekter. Planmaterialisereren regner den som forbigående, så "
        "planene fortsetter når firmaet aktiveres.")),
    Feilvei("bestillingstype_utilgjengelig", 503, ("drift",), None, notat=(
        "Bestillingstypen er kodefestet, men oppdragstypen dens kan ikke "
        "CLAIMES nå: raden mangler i oppdragstype_register, har feil "
        "eiermodul, modulen står ikke 'aktiv', eller ingen deployment i "
        "dette miljøet er 'claiming'. Samme vilkår som "
        "claim_neste_oppdrag (037) — står ett av dem ikke, finnes det "
        "ingen arbeider som kan plukke oppdraget før utforelsesfristen. "
        "Nektes FØR beslutningen: et TILLAT her ville gitt et oppdrag "
        "ingen modul kan claime. 503, ikke 400: kroppen er velformet, det "
        "er PLATTFORMEN som mangler utføreren, og klienten skal prøve "
        "igjen når modulen er aktiv. Hvilket vilkår som sviktet står i "
        "driftsloggen (`grunn`), aldri i svaret — ellers er 503-en et "
        "kart over hvilke moduler som er nede.")),
    Feilvei("idempotensnokkel_reservert", 400, ("sikkerhet",), None,
            aggregert=True, notat=(
        "Kalleren ba om en idempotensnøkkel i et nøkkelrom PLATTFORMEN "
        "avleder selv (`kjerne.RESERVERTE_NOKKELROM`). `idempotens` er "
        "delt mellom endepunktene, og bestillingens gjenoppretting STOLER "
        "på raden den finner der: kunne en kaller skrive i det rommet, "
        "kunne den plante svaret gjenopprettingen leser. Sikkerhetslogg — "
        "en lovlig klient treffer aldri denne.")),
    Feilvei("domene_challenge_avvist", 409, ("sikkerhet",), None, notat=(
        "utsted_challenge nektet (016): raden står i avklaring/overtakelse "
        "eller bryter en vakt der. 409, ikke 400: kroppen er velformet — "
        "det er domenets TILSTAND som ikke tillater ny utfordring nå.")),
    # --- PR-008: lese-API ----------------------------------------------
    Feilvei("ikke_funnet", 404, ("avvis",), None, notat=(
        "Detalj-ID som ikke finnes OG detalj-ID hos en annen tenant gir"
        " NØYAKTIG samme svar — ellers er 404/403 et oppslagsverk over"
        " andres saker (samme prinsipp som policy_ukjent).")),
    Feilvei("intern_feil", 500, ("drift",), None, notat=(
        "Sanitert 500 med korrelasjons-ID. Brukes når lese-API-ets"
        " servermodell møter en tilstand matrisen forbyr — den skal SES i"
        " driftsloggen, aldri forklares for klienten.")),
    # --- PR-010: OIDC-sesjon -------------------------------------------
    Feilvei("sesjon_ugyldig", 401, ("avvis",), None, notat=(
        "Utløpt/inaktiv/tilbakekalt sesjon, eller authz_version-avvik. UI"
        " viser innloggingsflaten. Lukket kode, aldri hvorfor.")),
    Feilvei("dobbel_principal", 400, ("sikkerhet",), None, notat=(
        "BÅDE sesjonscookie og Authorization-header. Ingen automatisk"
        " fallback mellom mekanismene (v2 §8) — requesten avvises.")),
    Feilvei("csrf_ugyldig", 403, ("sikkerhet",), None, notat=(
        "Mutasjon (logout m.fl.) med manglende/feil X-Disponit-CSRF mot"
        " sesjonens lagrede csrf_hash. Dobbel-innsending håndheves server-"
        " side: en fremmed eller fraværende token tilbakekaller ALDRI"
        " økten. Økten forblir urørt.")),
    Feilvei("ukjent_provider", 400, ("avvis",), None, notat=(
        "Ukjent workspace ELLER provider → samme generiske feil, ingen"
        " eksistenslekkasje (v2 §5).")),
    Feilvei("provider_utilgjengelig", 400, ("drift",), None, notat=(
        "Manglende credential eller discovery-/egress-feil → KUN denne"
        " provideren markeres utilgjengelig, fail-closed (v6 §4).")),
    Feilvei("ingen_tilgang", 401, ("sikkerhet",), None, notat=(
        "Autentisert identitet uten forhåndsmedlemskap. Ingen JIT (v3 §2);"
        " samme generiske avvisning som ukjent identitet.")),
    Feilvei("rate_grense_login", 429, ("sikkerhet",), None, aggregert=True,
            notat="Login-fase over grensen. Retry-After i sekunder (v4 §4)."),
    Feilvei("innlogging_feilet", 400, ("sikkerhet",), None, aggregert=True,
            notat=("Generisk callback-feilside. Gjengir ALDRI"
                   " URL-parametere (v5 §6).")),
    # PR-015 §4: fire øyne ved positiv cross-tenant domenetildeling.
    Feilvei("dobbel_attestasjon", 409, ("sikkerhet",), "sikkerhet", notat=(
        "Samme aktør forsøkte å avgi to stemmer på samme saksrevisjon."
        " Avvist av PRIMÆRNØKKELEN i overtakelse_attestasjon, ikke av UI-et."
        " Sikkerhetssak fordi et forsøk på å produsere begge øyne selv er"
        " nettopp det fire-øyne-kravet finnes for.")),
    Feilvei("attestasjon_avvist", 409, ("sikkerhet",), None, notat=(
        "Motoren nektet attestasjonen: saken er ikke i avklaring_kreves, eller"
        " revisjonen er foreldet av en nyere overtakelse. Ingen sak — dette er"
        " den normale utgangen når en konflikt rekker å bli avløst av en"
        " nyere, og attestasjonsraden er allerede bevart som evidens.")),
    # --- #162 PR-1: inndata-artefaktet, buntens vei INN ------------------
    # Kodene ble brukt av `api/inndata.py` uten en rad her (Cursor P2).
    # `_feil()` faller da tilbake på `_FEIL_HTTP.get(kode, 409)` og hopper
    # over routingen helt: HTTP-svaret så riktig ut i testene, men
    # sikkerhetslogg/metric fantes ikke, og «én test per rad» kunne ikke
    # telle en rad som ikke var der.
    Feilvei("inndata_reservasjon_ugyldig", 409, ("avvis",), None, notat=(
        "Ukjent, utløpt eller alt forbrukt reservasjons-jti — og SAMME svar"
        " for alle tre: et skille ville vært et orakel på hvilke jti-er som"
        " finnes. Avvis og ikke sikkerhet: jti-en er en engangsreferanse"
        " klienten selv nettopp fikk utstedt, og en tapt kappløp mot"
        " fristen er en normal utgang, ikke et angrep.")),
    Feilvei("inndata_alt_lastet", 409, ("avvis",), None, aggregert=True,
            notat=(
        "Reservasjonen er brukt for ANNET innhold. Et gjenspill med samme"
        " kropp er derimot en 201 med det opprinnelige svaret — skillet går"
        " på `innhold_sha256`, som i 017. Aggregert: en klient som retryer"
        " en muterende kropp gjør det i serie.")),
    # --- M-6 PR-B: kilderegistrering med M365-OAuth ----------------------
    Feilvei("m365_ikke_konfigurert", 503, ("drift",), None, notat=(
        "M365-integrasjonen er VALGFRITT konfigurert"
        " (DISPONIT_M365_CLIENT_ID/SECRET). Mangler credentialene — eller"
        " er tenantsegmentet ugyldig — svarer /start denne ÆRLIGE koden i"
        " stedet for å utstede en state ingen callback kan fullføre."
        " Drift: det er en konfigurasjonsmangel, aldri kallerens feil.")),
    Feilvei("google_ikke_konfigurert", 503, ("drift",), None, notat=(
        "Google-innloggingen for Gmail-kilden (ADR-012) er ikke satt opp"
        " på denne instansen: klient-id eller -hemmelighet mangler."
        " /google/start svarer denne ÆRLIGE koden i stedet for å utstede"
        " en state ingen callback kan fullføre. Drift, aldri kallerens"
        " feil — app-passordveien virker uansett.")),
    # --- 229 (ADR-011): IMAP-kilden, vanlig Gmail med app-passord -------
    Feilvei("imap_innlogging_avvist", 400, ("drift",), None, notat=(
        "Gmail avviste innloggingen ved tilkobling: app-passordet er feil,"
        " tilbakekalt, eller IMAP er slått av på kontoen. Ingenting er"
        " lagret. Kallerens feil — hun retter passordet og prøver igjen.")),
    Feilvei("imap_utilgjengelig", 502, ("drift",), None, notat=(
        "E-posttjenesten svarte ikke da innloggingen skulle prøves"
        " (nettverk, tidsavbrudd). Ingenting er lagret; samme kall kan"
        " gjentas.")),
    Feilvei("m365_tilkobling_feilet", 400, ("sikkerhet",), None,
            aggregert=True, notat=(
        "Generisk callback-feilside for kildetilkoblingen (v5 §6-formen"
        " fra `innlogging_feilet`): ugyldig/utløpt/replayet state, brutt"
        " browserbinding eller feilet kodeveksling gir NØYAKTIG samme"
        " svar, og URL-parametere gjengis ALDRI.")),
)

FEIL: dict[str, Feilvei] = {f.kode: f for f in FEILVEIER}


# ---------------------------------------------------------------------------
# Fra Grunn-kode til sakstype. Motoren og attestasjonsporten produserer
# Grunn-koder; denne tabellen er det ENESTE stedet som oversetter dem til
# routing. Lå oversettelsen spredt i kjerne.py ville en ny Grunn-kode blitt
# rutet til «normal» ved et uhell — og en signaturforfalskning havnet i
# saksbehandlernes ordinære kø.
# ---------------------------------------------------------------------------

#: Brudd på attestasjonsporten. Alle er sikkerhetssaker, aldri normal kø.
SIKKERHETSKODER = frozenset({
    "attestasjoner_feilformet", "attestasjon_feilformet",
    "attestasjon_uten_signatur", "attestasjon_signatur_ugyldig",
    "attestasjon_mangler_binding", "attestasjon_feil_tenant",
    "attestasjon_feil_handling", "attestasjon_feil_vilkaar",
    "attestasjon_feil_policy", "attestasjon_feil_ressurs",
    "attestasjon_tid_ugyldig", "attestasjon_utenfor_gyldighet",
    "attestasjon_jti_ugyldig", "attestasjon_replay",
    "verifikator_ikke_betrodd",
    # PR-006 §4: lukket kanoniseringsformat. En attestasjon signert med en
    # ANNEN kanonisering er ikke en formfeil å rette — det er noen som har
    # signert andre bytes enn vi verifiserer.
    "attestasjon_kanonisering_ukjent",
    # PR-014c: målbindingen. En hendelse som ber om ekstern lesing av et
    # ANNET mål enn autorisasjonen dekker, er ikke en formfeil å rette —
    # det er trafikk ut mot noe ingen har godkjent, med et bevis som ser
    # gyldig ut. Samme kø som en attestasjon på feil ressurs.
    "malautorisasjon_feil_mal", "malautorisasjon_mal_ugyldig",
})

#: Feil i plattformen selv, ikke i forespørselen.
DRIFTSKODER = frozenset({"policy_korrupt", "motor_exception",
                         # Et måldomene uten kjent hendelsesfelt er en
                         # kodefeil hos OSS: typen deklarerer et krav
                         # plattformen ikke vet hvordan den skal binde.
                         "malautorisasjon_domene_ukjent"})

#: Feil i POLICYEN — noen må rette et dokument. Handlingsbart, altså
#: ordinær kø (v2 Del 4: «Autentisert, handlingsbar policyfeil ... m37»).
POLICYFEILKODER = frozenset({
    "policy_belopsgrense_ugyldig", "policy_tidssone_ugyldig",
    "frekvens_uten_tellerlager",
})


def sakstype_for(beslutning: str, siste_grunn: str | None,
                 effekt: str | None) -> tuple[str | None, str]:
    """-> (sakstype, prioritet). sakstype None == ingen M-37-sak.

    `siste_grunn` er den SISTE begrunnelseskoden, ikke en vilkårlig av dem.
    Motorens `blokker()` legger alltid den blokkerende grunnen sist, mens
    alt foran er `*_ok`-kvitteringer. Ser man etter «finnes en
    sikkerhetskode blant begrunnelsene», treffer man også en forespørsel som
    passerte attestasjonene og ble stoppet av noe helt annet.
    """
    if siste_grunn in SIKKERHETSKODER:
        # Går FØR unntaks-/frys-sjekken med vilje: en attestasjon som ikke
        # holder er en sikkerhetssak selv om policyen sier «unntakskø».
        return "sikkerhet", "hoy"
    if siste_grunn in DRIFTSKODER:
        return "drift", "hoy"
    if beslutning == "UNNTAK":
        return "normal", "normal"
    if beslutning == "STOPP":
        if siste_grunn in POLICYFEILKODER:
            return "normal", "hoy"
        if effekt == "frys":
            return "normal", "hoy"
        if effekt == "varsle":
            # `stopp_og_varsle` står ikke som egen rad i v2 Del 4, men
            # effekten betyr per policy-skjemaet at noen skal varsles. Uten
            # sak finnes det ingen å varsle. Vi lager derfor saken —
            # bevisst i den strenge retningen, som ellers i motoren.
            return "normal", "normal"
    return None, "normal"
