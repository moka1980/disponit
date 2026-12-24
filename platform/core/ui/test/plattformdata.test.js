import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import {
  FASEOVERSIKT, MODULOVERSIKT, MODULSTATUS, TILBUD,
  erTilgjengelig, erTilgjengeligFor,
  heroTekstNokkel, produksjonsmiljo, settProduksjonsmiljo,
  heroTekstNokkelFor, modulStatus, modulerFraIder, modulmerke,
  plattformTelling, tenantTelling,
} from "../static/js/plattformdata.js";

// Locale-settene leses direkte, ikke via `hjelp.js`: denne fila påstår om ren
// data og trenger ingen jsdom-rigg for å gjøre det.
const ROT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const LOKALER = ["nb", "en"].map((sprak) =>
  [sprak, JSON.parse(readFileSync(join(ROT, "locales", `${sprak}.json`), "utf-8"))]);

test("modulStatus: ukjent modul er planlagt, ikke udefinert", () => {
  // Verdiene er avledet av manifestene (pinnet i test_ui_kontrakt.py): M-1 er
  // godkjent og kjører — men på STAGING, så flaten sier `klargjort`.
  // `i_drift` krever `driftstilstand: produksjon`, altså en utrulling hos
  // kunder, og den finnes ikke ennå. M-37 er under utvikling, M-38 har intet
  // manifest.
  //
  // M-2 gikk til `i_drift` 2026-08-23: m02-aksepthendelsen står i basen
  // (innholdsadressert mot commit 2aaca01), og manifestet sier
  // aktiv/produksjon. Denne testen og `MODULSTATUS` er to sider av samme
  // påstand og må flytte seg sammen — ellers er den ene bare en kopi av
  // den andre uten portverdi.
  // M-1 gikk til `i_drift` 2026-11-20: verten selv ble produksjon (ADR-009).
  assert.equal(modulStatus(1), "i_drift");
  assert.equal(modulStatus(2), "i_drift");
  // 6: i_drift 17/9 — alle seks punkter ja; fasit og suite målt på nytt
  // etter 210 (slettesynk) mot fersk base på verten.
  assert.equal(modulStatus(6), "i_drift");
  // 35: i_drift 20/11 — alle seks punkter ja etter ADR-002 klasse C
  // (evidenstriggerne i 219, kjent dørsekvens, rulling over 224).
  assert.equal(modulStatus(35), "i_drift");
  // 38: i_drift 20/11 — alle seks punkter ja etter ADR-005 klasse G.
  // Med den er alle 57 modulene i drift; ingen står lenger som `bygges`.
  assert.equal(modulStatus(38), "i_drift");
  // EN MODUL SOM IKKE FINNES I KATALOGEN I DET HELE TATT — det er
  // dette testens navn faktisk påstår, og det som ikke flytter seg.
  //
  // Her sto `modulStatus(45)` til 5/9. M-45 ble registrert med klynge
  // 9-fundamentet, og da falt testen — ikke fordi noe var galt, men
  // fordi den brukte en ekte, ubygd modul som stedfortreder for
  // «ukjent». Hver klynge ville flyttet den på nytt.
  assert.equal(modulStatus(99), "planlagt");
  // HER STO `modulStatus(28)` TIL 6/9, som «en ekte modul som ennå
  // ikke er registrert». Den stedfortrederen finnes ikke lenger:
  // klynge 10-fundamentet registrerte M-28, M-29, M-32 og M-40, og
  // med dem er KATALOGEN KOMPLETT — alle 57 modulene har manifest.
  //
  // Testen kan derfor ikke lenger låne en ekte modul for å påstå noe
  // om «ukjent». Det er ikke et tap: 99 er og blir det ærlige
  // eksempelet, og fullstendigheten måles av porten under framfor å
  // hvile på at én modul tilfeldigvis manglet.
});

test("katalogen er komplett: 57 moduler, ingen hull", () => {
  // KLYNGE 10 LUKKET KATALOGEN 6/9. Spesifikasjonen fryser den på 57
  // («Katalogen fryses på 57»), og fra og med klynge 10 har hvert
  // eneste nummer et manifest og en rad i MODULOVERSIKT.
  //
  // PORTEN MÅLER HULLET, IKKE ANTALLET. En katalog kan telle 57 og
  // likevel mangle M-32 hvis noen la til en M-58 — og det er nettopp
  // den feilen et frossent tall skjuler.
  const ider = MODULOVERSIKT.map((m) => m.id).sort((a, b) => a - b);
  const ventet = Array.from({ length: 57 }, (_, i) => i + 1);
  assert.deepEqual(ider, ventet,
    "katalogen har hull eller numre utenfor 1-57");
  // OG HVER AV DEM HAR EN STATUS. En modul i oversikten uten status
  // ville falt tilbake til «planlagt» og sett riktig ut.
  const utenStatus = ider.filter((id) => !(id in MODULSTATUS));
  assert.deepEqual(utenStatus, [],
    "moduler i katalogen uten rad i MODULSTATUS");
});

test("MODULSTATUS: ingen modul lover drift uten at manifestet gjør det", () => {
  // Regelen er BINDINGEN, ikke tallet: hver `i_drift` her må ha
  // `driftstilstand: produksjon` i sitt manifest, og
  // `test_ui_kontrakt.py::test_modulstatus_folger_manifestene` håndhever den
  // retningen. M-2 og M-56 har det siden akseptflippen 2026-08-23 — begge
  // aksepthendelsene står i basen, og manifestene er flippet sammen.
  assert.deepEqual(
    Object.entries(MODULSTATUS).filter(([, s]) => s === "i_drift")
      .map(([id]) => Number(id)),
    // M-14 fra 2026-09-17: alle seks punkter ja — fasit, suite, bevisrunde,
    // ytelse og flippedrillen (`m14-rollback-v1`); manifestet flippet til
    // aktiv/produksjon i samme endring.
    // M-19 fra 2026-09-17 (natt): første modul på de GENERISKE
    // sveipprodusentene for feilinjisering, ytelse og rollback.
    // M-1 fra 2026-11-20: verten selv ble produksjon (ADR-009).
    [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
     21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38,
     39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56,
     57],
    "i_drift-settet fulgte ikke manifestenes driftstilstand");
});

test("erTilgjengelig: løftet krever BÅDE drift og produksjonsmiljø", () => {
  // To ledd, ikke ett — og regelen måles på REGELEN, ikke på dagens tilstand:
  // hadde testen pinnet «M-1 er i drift», ville den målt manifestet på nytt og
  // ryket hver gang en modul flyttet seg, uten at porten var svekket.
  for (const status of ["i_drift", "klargjort", "bygges", "planlagt"]) {
    assert.equal(erTilgjengeligFor(status, true), status === "i_drift",
      `${status} + produksjonsmiljø lover feil`);
    assert.equal(erTilgjengeligFor(status, false), false,
      `${status} loves uten produksjonsmiljø`);
  }
  // Slik plattformen faktisk står fra 2026-11-20 (ADR-009): M-1 er i drift,
  // og løftet følger da ALENE av hva verten sier om miljøet.
  settProduksjonsmiljo(true);
  assert.equal(erTilgjengelig(1), true, "M-1 er i drift i produksjon");
  settProduksjonsmiljo(false);
  assert.equal(erTilgjengelig(1), false, "M-1 loves uten produksjonsmiljø");
  for (const verdi of [undefined, null, "produksjon", "produksjonn", 1, {}]) {
    settProduksjonsmiljo(verdi);
    assert.equal(produksjonsmiljo(), false,
      `${JSON.stringify(verdi)} slo på produksjonsmiljøet`);
  }
  settProduksjonsmiljo(false);
});

test("erTilgjengelig: brikka følger BEGGE aksene", () => {
  // I produksjonsmodus er brikka nøyaktig MODULSTATUS: det som kjører kan
  // loves, resten ikke. Testen setter miljøet EKSPLISITT i stedet for å arve
  // det, så den måler regelen og ikke rekkefølgen testene kjøres i.
  settProduksjonsmiljo(true);
  for (const post of TILBUD) {
    assert.equal(erTilgjengelig(post.id), modulStatus(post.id) === "i_drift",
      `M-${post.id} lover noe annet enn MODULSTATUS bærer`);
  }
  assert.equal(erTilgjengelig(99), false, "ukjent modul er planlagt");
  // …og i staging-modus loves ingenting, uansett hva som kjører.
  settProduksjonsmiljo(false);
  for (const post of TILBUD) {
    assert.equal(erTilgjengelig(post.id), false,
      `M-${post.id} loves uten produksjonsmiljø`);
  }
});

test("heroTekstNokkelFor: delvis utrulling har sin egen tekst", () => {
  // «Alle områdene under er i drift» lover ALLE fire punktene, og er derfor
  // bare sann når hvert tilbudspunkt er i drift. Ett `some()` slo den på ved
  // den FØRSTE modulen som gikk i drift, mens tre brikker fortsatt sa
  // «Kommer» — samme selvmotsigelse som med null i drift, bare flyttet
  // (Codex P2).
  assert.equal(heroTekstNokkelFor(0, 4), "site.hero.tekst_bygges");
  assert.equal(heroTekstNokkelFor(1, 4), "site.hero.tekst_delvis",
    "én av fire i drift lover ikke alle fire");
  assert.equal(heroTekstNokkelFor(3, 4), "site.hero.tekst_delvis",
    "tre av fire i drift lover fortsatt ikke alle fire");
  assert.equal(heroTekstNokkelFor(4, 4), "site.hero.tekst");
  // Alle nøklene må finnes på BEGGE språk — ellers ville en delvis
  // utrulling rendret selve nøkkelen som brødtekst på forsiden, og bare på
  // det språket ingen husket å fylle. `site.hero.tilbud` står i samme liste
  // fordi den rendres i ALLE tre tilstandene, ikke bare én av dem.
  for (const [sprak, sett] of LOKALER) {
    for (const nokkel of ["site.hero.tilbud", "site.hero.tekst",
                          "site.hero.tekst_bygges", "site.hero.tekst_delvis"]) {
      assert.ok(sett[nokkel], `${nokkel} mangler i locales/${sprak}.json`);
    }
  }
});

test("site.hero.tilbud: tilbudsteksten overlever hver utrullingstilstand", () => {
  // Tilbudsbeskrivelsen lå inni `tekst_bygges`, altså i den ENE nøkkelen som
  // velges når ingenting er i drift. Første modul i drift ville byttet den
  // ut med `tekst_delvis` og tatt hele beskrivelsen med seg (Codex P2).
  //
  // Testen bevoktes av innholdet, ikke av lengden: står et av områdene som
  // BARE tilbudsteksten nevner i en utrullingsavhengig nøkkel, har noen
  // flyttet beskrivelsen tilbake dit den forsvinner igjen.
  const utrullingsavhengige = ["site.hero.tekst", "site.hero.tekst_bygges",
                               "site.hero.tekst_delvis"];
  // Sentinelene er per språk: tilbudsteksten (claude.ai, INNHOLD 19/8) er
  // norsk prosa uten anglisismene «compliance»/«HR», så vaktene er to
  // områdeord som BARE tilbudsbeskrivelsen nevner.
  const sentineler = { nb: ["fakturering", "avstemming"],
                       en: ["invoicing", "reconciliation"] };
  for (const [sprak, sett] of LOKALER) {
    const tilbud = sett["site.hero.tilbud"];
    for (const omrade of sentineler[sprak]) {
      assert.ok(tilbud.includes(omrade),
        `site.hero.tilbud nevner ikke ${omrade} i locales/${sprak}.json`);
      for (const nokkel of utrullingsavhengige) {
        assert.ok(!sett[nokkel].includes(omrade),
          `${nokkel} bærer tilbudsteksten (${omrade}) i locales/${sprak}.json` +
          " — den forsvinner da i de andre utrullingstilstandene");
      }
    }
  }
});

test("FASEOVERSIKT: ingen fase står planlagt med en påbegynt modul i seg", () => {
  // Codex P2 på #152: M-56 gikk `i_drift` mens `site.fase.autopiloter` sto
  // igjen på `planlagt` — samme adminside viste kortet i drift og fasen som
  // ikke påbegynt. Statusen var skrevet, ikke avledet.
  //
  // Testen påstår om REGELEN, ikke om de fire verdiene: hver fase med minst
  // én påbegynt modul må være aktiv, og en fase uten skal ikke være det.
  // Da flytter porten seg av seg selv neste gang en modul skifter fase
  // eller tilstand.
  for (const fase of FASEOVERSIKT) {
    const paabegynte = MODULOVERSIKT.filter(
      (mod) => mod.fase_nokkel === fase.navn_nokkel &&
        mod.status !== "planlagt");
    assert.equal(fase.status, paabegynte.length ? "aktiv" : "planlagt",
      `${fase.navn_nokkel} står ${fase.status} med ${paabegynte.length}` +
      " påbegynte moduler i seg");
  }
  // Slik plattformen faktisk står: ALLE fire fasene har nå minst én
  // påbegynt modul. Operasjoner kom til 2026-08-31 da M-16 ble
  // etterregistrert; global kom til samme dag med M-35
  // (kontinuitetsagenten er katalogens fase 4), og `bygges` er
  // avlesningen av manifestets under_utvikling/ikke_i_drift — se
  // MODULSTATUS. At ingen fase lenger står `planlagt` er en avledning,
  // ikke en påstand: regelløkken over eier dommen, og disse fire
  // linjene er bare dagens fasit ved siden av den.
  const status = Object.fromEntries(
    FASEOVERSIKT.map((f) => [f.navn_nokkel, f.status]));
  assert.equal(status["site.fase.autopiloter"], "aktiv");
  assert.equal(status["site.fase.fundament"], "aktiv");
  assert.equal(status["site.fase.operasjoner"], "aktiv");
  assert.equal(status["site.fase.global"], "aktiv");
  // Etiketten må finnes på begge språk, ellers rendres nøkkelen som merke.
  for (const [sprak, sett] of LOKALER) {
    for (const verdi of ["aktiv", "planlagt"]) {
      assert.ok(sett[`site.fase_status.${verdi}`],
        `site.fase_status.${verdi} mangler i locales/${sprak}.json`);
    }
  }
});

test("hero-tekstene sier ikke at en modul i drift venter på akseptporten", () => {
  // Codex P2 på #152: `tekst_bygges` navnga WCAG-kontrollen og lovte at den
  // «settes i drift når [akseptporten] er bestått». Da M-56 ble flippet til
  // `i_drift` sto den setningen igjen som en ANNEN påstand om samme
  // utrullingstilstand enn `MODULSTATUS` — og den vises på den anonyme
  // forsiden, som er nettopp der ingen leser manifestet.
  //
  // Porten er per språk fordi setningen er prosa, ikke en nøkkel: den
  // fanger den fremtidsformen som ble skrevet om, ikke enhver omtale av
  // akseptporten.
  if (modulStatus(56) !== "i_drift") return;
  const ventende = { nb: ["står foran akseptporten"],
                     en: ["is at the acceptance gate"] };
  for (const [sprak, sett] of LOKALER) {
    for (const nokkel of ["site.hero.tekst", "site.hero.tekst_bygges",
                          "site.hero.tekst_delvis", "site.hero.tilbud"]) {
      for (const frase of ventende[sprak]) {
        assert.ok(!sett[nokkel].includes(frase),
          `${nokkel} sier «${frase}» i locales/${sprak}.json mens M-56 står` +
          " i_drift — forsiden motsier MODULSTATUS");
      }
    }
  }
});

test("heroTekstNokkel: hovedløftet følger brikkene, ikke redaktøren", () => {
  // Nøkkelen utledes av den samme MODULSTATUS som brikkene: to kilder ville
  // drevet fra hverandre neste gang en modul skifter tilstand.
  const iDrift = TILBUD.filter((post) => erTilgjengelig(post.id)).length;
  assert.equal(heroTekstNokkel(), heroTekstNokkelFor(iDrift, TILBUD.length));
  // Slik plattformen faktisk står: ingen tilbudspunkter loves, altså
  // bygge-formen. Begge leddene holder tallet på null hver for seg — ingen
  // modul er rullet ut hos kunder, og verten står ikke i produksjonsmodus.
  assert.equal(iDrift, 0,
    "et tilbudspunkt loves — sjekk driftstilstand og DISPONIT_MILJO");
  assert.equal(heroTekstNokkel(), "site.hero.tekst_bygges");
});

test("MODULOVERSIKT: kortstatus utledes av MODULSTATUS, ikke duplisert", () => {
  for (const mod of MODULOVERSIKT) {
    assert.equal(mod.status, modulStatus(mod.id),
      `M-${mod.id} har annen status på kortet enn i MODULSTATUS`);
  }
});

test("plattformTelling: KPI-ene teller det kortene viser", () => {
  const telling = plattformTelling();
  const kort = (s) => MODULOVERSIKT.filter((m) => m.status === s).length;
  // Alt i MODULSTATUS er beskrevet i oversikten, så tallene skal møtes.
  assert.equal(Object.keys(MODULSTATUS).length, MODULOVERSIKT.length);
  assert.equal(telling.iDrift, kort("i_drift"));
  assert.equal(telling.klargjort, kort("klargjort"));
  assert.equal(telling.bygges, kort("bygges"));
  assert.equal(telling.underArbeid, telling.klargjort + telling.bygges);
  assert.equal(telling.iDrift + telling.klargjort + telling.bygges
    + telling.planlagt, telling.totalt);
});

test("modulerFraIder: kundens tildeling, ikke plattformkatalogen", () => {
  // Tildelingen kommer fra den autentiserte veien; her måles bare
  // oppslaget fra ID-er til modulkort.
  assert.deepEqual(modulerFraIder([1, 2]).map((m) => m.id), [1, 2]);
  assert.deepEqual(modulerFraIder([1, 2, 37, 38]).map((m) => m.id),
    [1, 2, 37, 38]);
  assert.deepEqual(modulerFraIder([]).map((m) => m.id), []);
  // «Vet ikke» (null) er ikke det samme som «ingen moduler» ([]): en flate
  // uten tildeling skal si at den ikke vet, ikke vise hele katalogen.
  assert.equal(modulerFraIder(undefined), null);
  assert.equal(modulerFraIder(null), null);
  assert.equal(modulerFraIder("1,2"), null);
});

test("tenantTelling: teller kundens moduler, ikke plattformens", () => {
  // En tenant med M-1 og M-2, begge i drift (M-1 fra 2026-11-20, ADR-009):
  // to i drift, ingen under arbeid — og resten av katalogen er planlagt
  // for kunden. Tildelingen er ID-er fra den autentiserte veien,
  // ikke et oppslag i klientpakken. Tellingen følger MODULSTATUS: `iDrift`
  // er utrulling hos kunder.
  const telling = tenantTelling(modulerFraIder([1, 2]));
  assert.equal(telling.iDrift, 2);
  assert.equal(telling.underArbeid, 0);
  assert.equal(telling.planlagt, telling.totalt - 2);
  const ukjent = tenantTelling([]);
  assert.equal(ukjent.iDrift, 0);
  assert.equal(ukjent.underArbeid, 0);
});

test("modulmerke: tenantens modul-ID-er vises som M-<id>", () => {
  assert.deepEqual([1, 2].map(modulmerke), ["M-1", "M-2"]);
});

test("hver fase_nokkel og navn_nokkel finnes i BEGGE locales", () => {
  // JEG FANT OPP `site.fase.grunnmur` I KLYNGE 9-FUNDAMENTET, og
  // ingen port så det. Nøkkelen finnes ikke i noen locale, så
  // katalogen ville vist selve nøkkelstrengen som fasenavn — på
  // begge språk, for én modul, uten at én test falt.
  //
  // `t()` faller trygt tilbake til nøkkelen selv (i18n §3), og det er
  // riktig for en ukjent nøkkel i drift. Men det gjør også at en
  // oppdiktet nøkkel ser ut som en fungerende: skjermen viser noe,
  // og «noe» er ikke tomt.
  //
  // MUTASJONEN SOM DREPER DENNE: bytt en fase_nokkel til noe som
  // ikke står i locales.
  const kilde = readFileSync(join(ROT, "platform", "core", "ui",
    "static", "js", "plattformdata.js"), "utf8");
  const brukt = new Set(
    [...kilde.matchAll(/"(site\.(?:fase|modul)\.[a-z0-9_.]+)"/g)]
      .map((m) => m[1]));
  assert.ok(brukt.size > 50, `fant bare ${brukt.size} nøkler`);
  for (const [sprak, kart] of LOKALER) {
    const mangler = [...brukt].filter((k) => !(k in kart)).sort();
    assert.deepEqual(mangler, [],
      `nøkler uten tekst i ${sprak}: ${mangler.join(", ")}`);
  }
});
