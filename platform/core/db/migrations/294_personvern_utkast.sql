-- 294 — PERSONVERNERKLÆRINGEN: utkastet sier det tjenesten gjør NÅ.
--
-- Startutkastet fra 235 er fra før kontaktskjemaet (289), KI-hjelpen i
-- Kundeservice (260) og firmaets logo (292). Det sa at «ingen språkmodell
-- får tilgang til dataene» — det stemmer ikke lenger for et firma som har
-- slått på KI-hjelp — og det nevnte ikke at kontaktskjemaet lagrer navn
-- og e-postadresse til folk som ikke er kunder.
--
-- Utkastet viste også `{{kontakt_epost}}`. Eieren vil ikke ha en
-- e-postadresse på de offentlige sidene (30/12): henvendelser går gjennom
-- kontaktskjemaet, og det er det teksten viser til nå.
--
-- BARE DET URØRTE UTKASTET BYTTES. Har eieren skrevet i utkastet selv,
-- eller publisert noe, står alt som det er: raden må fortsatt være
-- upublisert, skrevet av «migrasjon 235», og ha nøyaktig den teksten 235
-- la inn. Ingenting publiseres her — det gjør eieren i Plattform.
-- ============================================================

UPDATE juridisk_dokument
   SET endret_av = 'migrasjon 294',
       tekst = $dok$
# Personvernerklæring for Disponit


## Hvem vi er

**{{navn}}, org.nr. {{orgnummer}}, {{adresse}}** leverer tjenesten Disponit.
Har du spørsmål om personvern, bruker du kontaktskjemaet på disponit.com.

## To roller

- **Vi er behandlingsansvarlige** for opplysninger om deg som bruker
  tjenesten: din konto, innloggingen din og hva du gjør i appen. Det samme
  gjelder det du sender oss i kontaktskjemaet.
- **Vi er databehandler** for opplysningene firmaet ditt legger inn eller
  kobler til, for eksempel egne kunder, ansatte, e-post, tilbud og fakturaer.
  Da er det firmaet som er behandlingsansvarlig, og databehandleravtalen
  gjelder.

## Hva vi behandler om deg som bruker

| Opplysning | Hvorfor | Grunnlag |
|---|---|---|
| Navn og e-postadresse fra Google eller Microsoft | For å logge deg inn og vise hvem som gjorde hva | Avtalen med firmaet ditt (GDPR art. 6 nr. 1 b/f) |
| Hva du gjør i appen (for eksempel godkjenninger og endringer) | Revisjonsspor, slik at firmaet kan se hvem som gjorde hva | Berettiget interesse (art. 6 nr. 1 f) |
| Tekniske logger (tidspunkt, forespørsels-id) | Drift og sikkerhet | Berettiget interesse (art. 6 nr. 1 f) |

Vi lagrer **ingen passord**. Du logger inn med Google eller Microsoft.

## Når du skriver til oss i kontaktskjemaet

| Opplysning | Hvorfor | Grunnlag |
|---|---|---|
| Navn, e-postadresse, firmanavn hvis du oppgir det, og meldingen din | For å svare deg | Berettiget interesse (art. 6 nr. 1 f) |
| Et kodet avtrykk av nettverksadressen din | For å stoppe søppelpost: høyst noen få meldinger i timen fra samme avsender | Berettiget interesse (art. 6 nr. 1 f) |

Meldingen slettes av seg selv 90 dager etter at vi har behandlet den, og
senest ett år etter at den kom.

## Informasjonskapsler

Vi bruker bare informasjonskapsler som trengs for innloggingen: én som
holder deg innlogget, én som beskytter skjemaene mot misbruk, og én som
brukes mens du logger inn. Nettleseren husker også språket du har valgt.
Vi bruker ingen sporing, ingen analyseverktøy og ingen reklame.

## Hvor lenge

- Kontoen din finnes så lenge du er medlem av et firma i Disponit.
- Revisjonssporet beholdes så lenge firmaet finnes, fordi det er bevis for hva
  som ble gjort.
- Etter at et firma er avsluttet, er det en angrefrist på 30 dager. Deretter
  destrueres firmaets krypteringsnøkkel, slik at dataene ikke kan leses, og
  de ryddes bort.

## Hvem vi deler med

Vi selger ikke opplysninger og bruker dem ikke til reklame. Vi bruker disse
leverandørene (underdatabehandlere):

| Leverandør | Hva | Hvor |
|---|---|---|
| one.com (driftet av dogado GmbH i one.com-konsernet) | Servere og database | Tyskland (EØS) |
| Google | Innlogging, og Gmail hvis firmaet kobler det til | EØS og USA (EU–US Data Privacy Framework og EUs standardavtaler) |
| Microsoft | Innlogging, og Microsoft 365-postboks hvis firmaet kobler den til | EØS og USA (EU–US Data Privacy Framework og EUs standardavtaler) |
| one.com | Utgående e-post fra plattformens adresse | EØS |
| Anthropic, Google eller OpenAI | Forslag til svar i Kundeservice, bare når firmaet har slått på KI-hjelp | USA (EU–US Data Privacy Framework og EUs standardavtaler) |

## KI-hjelp

KI-hjelp er slått av til firmaet selv slår den på. Når noen trykker
«Foreslå svar» i Kundeservice, sendes emnet og teksten i henvendelsen og
firmaets svarmaler til KI-leverandøren. Avsenderens adresse sendes ikke.
Firma-siden viser hvilken leverandør som brukes. Et menneske leser, retter
og godkjenner alltid svaret før det sendes, og ingen avgjørelser tas
automatisk.

Uten KI-hjelp får ingen språkmodell eller annen ekstern KI-tjeneste tilgang
til dataene.

## Sikkerhet

Dataene krypteres med en egen nøkkel per firma. E-postadresser gjenkjennes
via et pseudonym, slik at de ikke sammenlignes i klartekst. Tilgang styres
per rolle, og alt som endres, logges.

## Dine rettigheter

Du kan be om innsyn, retting, sletting, begrensning og dataportabilitet, og
du kan protestere mot behandling som bygger på berettiget interesse. Bruk
kontaktskjemaet på disponit.com. Gjelder det data firmaet ditt har lagt inn,
sender vi henvendelsen videre til firmaet.

Du kan klage til Datatilsynet (datatilsynet.no).
$dok$
 WHERE dok = 'personvern'
   AND publisert_ts IS NULL
   AND endret_av = 'migrasjon 235'
   AND md5(tekst) = '2939fddfd81f2f5459f543b09bccc6e5';
