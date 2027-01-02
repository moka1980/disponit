import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t, velgSprak } from "../static/js/i18n.js";
import { REGISTRERING_AAPEN, visInnlogging } from "../static/js/innlogging.js";
import { AppShell } from "../static/js/komponenter.js";
import { visKundeadmin, godkjenningsregelDel } from "../static/js/flater/kundeadmin.js";
import { visAdmin } from "../static/js/flater/admin.js";
import { TILBUD, erTilgjengelig, erTilgjengeligFor, modulStatus, produksjonsmiljo,
  settProduksjonsmiljo } from "../static/js/plattformdata.js";
import { siteTilbudMerke } from "../static/js/sitekomponenter.js";

const HER = dirname(fileURLToPath(import.meta.url));

// Tenantrader som testdata, ikke som produksjonsinnhold: de lever HER, i en
// testfil som aldri serveres, og ikke i klientpakken eller locale-settet.
// `plan` er en KODE fra et lukket vokabular — etiketten slås opp i
// locale-settet — mens `neste` er fritekst serveren allerede har oversatt.
const RADER = [
  { id: "alfa", navn: "Alfa", plan: "pilot", moduler: [1, 2, 37],
    neste: "M-38 når kapasitet er grønt." },
  { id: "beta", navn: "Beta", plan: "pilot", moduler: [1, 2],
    neste: "M-37 etter signerte unntaksrutiner." },
  { id: "gamma", navn: "Gamma", plan: "internt", moduler: [1, 2, 37, 38],
    neste: "Kunde null for utrulling." },
];

const EN = JSON.parse(readFileSync(
  join(HER, "..", "..", "..", "..", "locales", "en.json"), "utf-8"));

settI18nForTest(NB, "nb");

const LOCALER = { nb: NB, en: EN };

globalThis.fetch = async (url) => {
  const sti = url.split("?")[0];
  if (sti === "/ui/oppsett.json") {
    return { ok: true, status: 200, json: async () => ({ provider_id: "google" }) };
  }
  // Språkbyttet på forsiden går gjennom `hentI18n`, altså et ekte
  // locale-oppslag — serveres her fra de samme filene serveren serverer.
  const locale = sti.match(/^\/ui\/locale\/(nb|en)$/);
  if (locale) {
    return { ok: true, status: 200, json: async () => LOCALER[locale[1]] };
  }
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};

function ctx(overstyr = {}) {
  return { sprak: "nb", scopes: [], tenant: "acme", paaUautorisert: () => {},
    ...overstyr };
}

async function vent(pred, n = 60) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}

function nyttAppBrett() {
  const brett = nyttBrett();
  const app = document.createElement("div");
  app.id = "app";
  app.setAttribute("aria-busy", "true");
  brett.append(app);
  return app;
}

function nyHoved() {
  const brett = nyttBrett();
  const m = document.createElement("main");
  m.id = "hovedinnhold";
  m.tabIndex = -1;
  brett.append(m);
  return m;
}

test("Landing: forsiden har hovednavigasjon og er ikke en lang katalog", async () => {
  window.history.replaceState({}, "", "/");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelector(".site-hovednav"));
  assert.ok(app.textContent.includes(t("site.home.tittel")));
  // Forsiden selger TILBUDET, ikke byggestatusen: kundevendte navn og en
  // tilgjengelighetsbrikke, ikke modulnumre og «0/45 i drift».
  assert.ok(app.textContent.includes(t("site.tilbud_tittel")));
  assert.ok(app.textContent.includes(t("site.tilbud.fullmakt.navn")));
  // …og selve tilbudsbeskrivelsen. `plattformdata.test.js` vokter at prosaen
  // ligger i `site.hero.tilbud` og ikke i de utrullingsavhengige nøklene, men
  // den porten er blind for om noen faktisk rendrer nøkkelen: en periode gjorde
  // ingen det, og prosaen nådde ingen besøkende (Cursor P2).
  assert.ok(app.textContent.includes(t("site.hero.tilbud")),
    "tilbudsbeskrivelsen rendres ikke på forsiden — nøkkelen er død kontrakt");
  // Eiers vedtak 17/9 (testperiode): innlogging står IKKE i den offentlige
  // menyen — tre lenker (Tjenester er slått inn i Produktet 27/12), ingen
  // av dem til innlogging.
  // Fem lenker: de tre sidene, «Kontakt» til skjemaet (30/12) og «Logg
  // inn» til kundens innlogging (eier: kunden skal ikke måtte huske
  // adressen).
  assert.equal(app.querySelectorAll(".site-hovednav a").length, 5);
  assert.match([...app.querySelectorAll(".site-hovednav a")]
    .find((a) => a.textContent === t("site.nav.kontakt"))
    .getAttribute("href"), /#kontakt$/);
  assert.match(app.querySelector(".site-hovednav a[data-cta]")
    .getAttribute("href"), /side=kunde/);
  assert.ok(![...app.querySelectorAll(".site-hovednav a")]
    .some((a) => /side=innlogging/.test(a.getAttribute("href"))),
    "innlogging står i den offentlige menyen");
  assert.equal(app.querySelectorAll('.site-hovednav a[aria-current="page"]').length, 1);
  assert.equal(app.querySelector(".site-sok"), null,
    "katalogsøket konkurrerer fortsatt med forsidens primærhandling");
  assert.equal(app.querySelectorAll(".site-home-handlinger .primar").length, 1,
    "forsiden har ikke nøyaktig én visuelt primær handling i heroen");
  assert.equal(app.querySelectorAll(".site-kontrollflyt li").length, 5,
    "heroen viser ikke fristene og de fire overskriftene fra menyen");
  // HELE PAKKEN ER DET TOPPEN HANDLER OM (eier 27/12); fristvakten har
  // sin egen seksjon rett under.
  assert.equal(app.querySelector("h1").textContent, t("site.home.tittel"));
  assert.equal(app.querySelectorAll(
    '[aria-labelledby="fristvakt-tittel"] .site-prinsipp').length, 6);
  assert.ok(app.textContent.includes(t("site.frist.ansvar_tittel")));
  // «Hva du får» lovte fire ting kunden ikke kan åpne. Seksjonen sier nå
  // hvor langt det er kommet (eier 5/12).
  assert.ok(app.textContent.includes(t("site.tilbud.status_note")));
  assert.ok(!app.textContent.includes("Tilgjengelig"),
    "forsiden kaller fortsatt noe «Tilgjengelig» som kunden ikke kan åpne");
  // …og rett under står det som er bygget siden: femten tjenester kunden
  // har i menyen i dag, under menyens fire overskrifter (eier 5/12 og
  // 25/12).
  const mer = app.querySelector('[aria-labelledby="mer-tittel"]');
  assert.equal(mer.querySelectorAll(".site-prinsipp").length, 15);
  assert.deepEqual(
    [...mer.querySelectorAll(".site-mer-gruppenavn")].map((h) => h.textContent),
    ["kunder", "penger", "hverdag", "trygghet"]
      .map((g) => t(`ui.nav.gruppe.${g}`)));
  for (const n of ["kundevakt", "vakter", "tilbud", "jobber", "utestaende",
    "pengeflyt", "kontosjekk", "avtaler", "ansatte", "moter", "maler",
    "avvik", "risiko", "personvern", "beredskap"]) {
    const tittel = t(`site.mer.${n}_tittel`);
    assert.ok(!tittel.startsWith("site.mer."), `${n} mangler tekst`);
    assert.ok(mer.textContent.includes(tittel), n);
    assert.ok(mer.textContent.includes(t(`site.mer.${n}_tekst`)), n);
  }
  assert.ok(!app.textContent.includes(t("site.katalog.m42.navn")),
    "modulkatalogen ligger fortsatt som en lang liste på forsiden");
  assert.equal(app.querySelectorAll('form[action="/v1/oidc/start"]').length, 0,
    "innloggingskortene ligger fortsatt på forsiden");
  // …men DRIFTSVOKABULARET skal ikke nå en anonym besøkende. Skillet er ikke
  // «modul» mot «ikke modul»: navnene ER tilbudet. Det som ikke hører hjemme
  // er de interne merkelappene — modulnumre og byggeregnskap.
  assert.ok(!/\bM-\d+\b/.test(app.textContent),
    "internt modulnummer på den publike forsiden");
  assert.ok(!/\b0\/45\b/.test(app.textContent),
    "byggeregnskap på den publike forsiden");
  assert.equal(document.documentElement.getAttribute("data-visning"), "landing");
  const b = await alvorligeBrudd(app);
  assert.equal(b.length, 0, beskrivBrudd(b));
});

test("Landing: felles innboks — de tre tingene, i ord", async () => {
  // Kundetypen eier pekte ut 20.11.2026: bedrifter på Microsoft 365 som
  // deler én innboks. Seksjonen skal si de tre tingene produktet gjør for
  // dem, og ikke bruke interne ord.
  // Seksjonen bor på Produktet fra 28/12 (forsiden ble kortet ned).
  window.history.replaceState({}, "", "/?side=produkt");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelector(".site-felles"));
  const seksjon = app.querySelector(".site-felles");
  assert.ok(seksjon, "seksjonen om felles innboks mangler på Produktet");
  assert.equal(seksjon.querySelector("h2").textContent,
               t("site.felles.tittel"));
  assert.equal(seksjon.getAttribute("aria-labelledby"),
               seksjon.querySelector("h2").id);
  assert.deepEqual(
    [...seksjon.querySelectorAll(".site-prinsipp h3")]
      .map((h) => h.textContent),
    ["ko", "fullmakt", "spor"].map((n) => t(`site.felles.${n}_tittel`)));
  for (const n of ["ingress", "ko_tekst", "fullmakt_tekst", "spor_tekst",
                   "note"]) {
    assert.ok(seksjon.textContent.includes(t(`site.felles.${n}`)), n);
  }
  // Nøkler som mangler i locale, ville stått som nøkkelstrenger.
  assert.ok(!seksjon.textContent.includes("site.felles."),
            "en tekstnøkkel ble rendret rått");
  assert.ok(!/\bM-\d+\b/.test(seksjon.textContent));
  // Den står FØR planen: det som virker i dag, før det som bygges.
  const seksjoner = [...app.querySelectorAll("section")];
  assert.ok(seksjoner.indexOf(seksjon)
    < seksjoner.indexOf(app.querySelector("#plan")));
});

// KONTAKTSKJEMAET (eier 28/12: «uten å skrive vår e-postadresse, kun at det
// fylles et skjema fra kunden til oss»). Siden viser ingen adresse, feltene
// har ledetekster, og feltet ingen ser er ute av tabulatorrekkefølgen.
test("Landing: kontaktskjemaet står på forsiden, uten noen e-postadresse", async () => {
  window.history.replaceState({}, "", "/");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelector(".site-kontakt form"));
  const skjema = app.querySelector(".site-kontakt form");
  assert.ok(skjema, "kontaktskjemaet mangler på forsiden");
  assert.equal(app.querySelector('a[href^="mailto:"]'), null,
    "siden viser en e-postadresse");
  assert.ok(!/[\w.+-]+@[\w-]+\.[a-z]{2,}/i.test(app.textContent),
    "en e-postadresse står i teksten på forsiden");
  for (const id of ["navn", "svar_til", "firma", "melding"]) {
    const felt = skjema.querySelector(`#kontakt-${id}`);
    assert.ok(felt, `feltet ${id} mangler`);
    assert.ok(skjema.querySelector(`label[for="kontakt-${id}"]`).textContent,
      `feltet ${id} har ingen ledetekst`);
  }
  const felle = skjema.querySelector('input[name="nettside"]');
  assert.equal(felle.getAttribute("tabindex"), "-1");
  assert.equal(felle.getAttribute("aria-hidden"), "true");
  // Tomt skjema sendes ikke: beskjeden står i statusfeltet.
  skjema.dispatchEvent(new window.Event("submit",
    { cancelable: true, bubbles: true }));
  assert.equal(skjema.querySelector('[role="status"]').textContent,
    t("site.kontakt.feil.mangler"));
  // BARE EN E-POSTADRESSE (eier 30/12: feltet godtok «s»).
  const epost = skjema.querySelector("#kontakt-svar_til");
  assert.equal(epost.getAttribute("type"), "email");
  skjema.querySelector("#kontakt-navn").value = "Kari";
  skjema.querySelector("#kontakt-melding").value = "Hei";
  for (const feil of ["s", "97 12 34 56", "kari@kunde", "@kunde.no"]) {
    epost.value = feil;
    skjema.dispatchEvent(new window.Event("submit",
      { cancelable: true, bubbles: true }));
    assert.equal(skjema.querySelector('[role="status"]').textContent,
      t("site.kontakt.feil.epost"), `«${feil}» ble godtatt`);
    assert.equal(epost.getAttribute("aria-invalid"), "true");
    assert.ok(skjema.isConnected, `«${feil}» ble sendt`);
  }
});

test("Landing: tjenestesiden skiller det som er åpent fra det som bygges", async () => {
  // Eier 5/12: 9 av de 57 modulene er åpne for kunder. Siden sa
  // «57 tjenester», og det var ikke sant.
  window.history.replaceState({}, "", "/?side=tjenester");
  const app = nyttAppBrett();
  await visInnlogging();
  // «Tjenester» er slått inn i «Produktet» (eier 27/12): den gamle lenka
  // lander på produktsiden.
  assert.equal(app.querySelector("h1").textContent,
    t("site.problem_tittel"));
  assert.ok(!/57 tjenester/.test(app.textContent),
    "siden lover fortsatt 57 tjenester");
  // Det som kan brukes i dag, står FØR planen.
  const overskrifter = [...app.querySelectorAll("h2")].map((h) => h.id
    || h.textContent);
  const katalog = overskrifter.indexOf(t("site.katalog_tittel"));
  for (const id of ["pk-frister", "pk-kunder", "pk-penger", "pk-hverdag",
    "pk-trygghet"]) {
    assert.ok(overskrifter.indexOf(id) > -1 && overskrifter.indexOf(id) < katalog,
      id);
  }
  // Én bolk per overskrift i menyen: et skjermbilde med tekst, og kortene
  // for tjenestene under den (eier 27/12).
  const bolker = [...app.querySelectorAll(".site-tj-bolk")];
  assert.equal(bolker.length, 5);
  assert.deepEqual(bolker.map((b) => b.querySelectorAll(".site-pk").length),
    [1, 5, 4, 3, 4]);
  for (const b of bolker) {
    const bilde = b.querySelector("img");
    assert.match(bilde.getAttribute("src"),
      /^\/ui\/bilder\/produkt-[a-z]+-nb\.webp$/);
    assert.ok(bilde.getAttribute("alt").length > 20);
  }
  assert.ok(overskrifter.indexOf("felles-tittel") < katalog);
  assert.ok(app.textContent.includes(t("site.katalog")));
  window.history.replaceState({}, "", "/");
});

test("Landing: tjenester har hele katalogen og søk filtrerer den", async () => {
  window.history.replaceState({}, "", "/?side=tjenester&q=svindel");
  const app = nyttAppBrett();
  await visInnlogging();
  assert.ok(app.textContent.includes(t("site.katalog.m42.navn")));
  assert.ok(!app.textContent.includes(t("site.katalog.m1.navn")));
  assert.ok(app.querySelector(".site-sok input[type=search]"),
    "katalogsøket er ikke bevart");
  assert.equal(app.querySelector('.site-sok input[name="side"]').value,
    "produkt", "søket sender ikke til siden planen står på");
  assert.equal(app.querySelector('.site-hovednav a[aria-current="page"]').textContent,
    t("site.nav.produkt"));
  const b = await alvorligeBrudd(app);
  assert.equal(b.length, 0, beskrivBrudd(b));
  window.history.replaceState({}, "", "/");
});

test("Landing: en NY bedrift finner veien inn fra den offentlige siden",
     async () => {
  // EIERS FUNN, ORDRETT: «hvor kan man registrere ny kunde? En ny kunde vel
  // må gå gjennom offentlig side for å registrere seg for første gang og
  // prøve i 30 dager?»
  //
  // Maskineriet virket allerede: en ny person som klikket «Logg inn» havnet
  // faktisk på registreringsskjemaet, fordi hun ikke har noe medlemskap.
  // Men siden hadde bare to kort, begge for noen som ALLEREDE er kunde, så
  // hun måtte GJETTE at innlogging var måten å registrere seg på. Det er
  // ikke en selvbetjent vei; det er en skjult en.
  //
  // Porten måler VEIEN, ikke bare at kortet finnes: den følger returstien
  // som faktisk sendes til OIDC-runden, for det er den som bestemmer hvor
  // hun lander etterpå.
  window.history.replaceState({}, "", "/?side=innlogging");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelectorAll('form[action="/v1/oidc/start"]').length);

  // EIERS VEDTAK 17/9 — TESTPERIODE: «skjule innlogging slik at ikke
  // uautoriserte eller nysgjerrige eller nye kunder kan registrere seg, før
  // alt er på plass». Presisert: «bare skjule den fra offentlig meny», ikke
  // fjerne innloggingen. Porten måler nøyaktig det: registreringskortet er
  // borte, kundekortene står, og forsiden lokker ikke til innlogging.
  // 246: bryteren er eierens, i plattformadmin. Serveren i denne testen
  // sier ingenting om den — og da er registreringen STENGT (fail-closed).
  assert.equal(REGISTRERING_AAPEN, false,
    "registreringen er åpen uten at serveren har sagt det");
  assert.ok(!app.textContent.includes(t("site.login.ny_tittel_kort")),
    "registreringskortet står i flaten i testperioden");
  assert.ok(!app.textContent.includes(t("site.login.ny_knapp")));
  assert.ok(!app.textContent.includes(t("site.login.alt_kunde")));
  const skjemaer = [...app.querySelectorAll('form[action="/v1/oidc/start"]')];
  assert.equal(skjemaer.length, 1, "kundens innloggingskort skal stå — og bare det");
  for (const f of skjemaer) {
    assert.doesNotMatch(
      f.querySelector('input[name="retursti"]').getAttribute("value"),
      /visning=firmaregistrering/,
      "et kort fører til registreringsflaten");
  }

  // Forsiden: primærhandlingen er katalogen, ingen lenke til innlogging.
  window.history.replaceState({}, "", "/");
  const hjem = nyttAppBrett();
  assert.equal(document.querySelectorAll("#app").length, 1,
    "to #app-elementer: flaten kan ha blitt tegnet i feil brett");
  await visInnlogging();
  await vent(() => hjem.querySelector(".site-home-handlinger a"));
  const primar = hjem.querySelector(".site-home-handlinger a.knapp.primar");
  assert.ok(primar, "forsiden har ingen primærhandling");
  assert.equal(primar.textContent, t("site.home.cta"));
  assert.match(primar.getAttribute("href"), /side=produkt/);
  assert.ok(![...hjem.querySelectorAll("a")]
    .some((a) => /side=innlogging/.test(a.getAttribute("href") || "")),
    "forsiden lenker til innlogging i testperioden");

  const brudd = await alvorligeBrudd(hjem);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Landing: innlogging er en egen side med riktig retursti", async () => {
  window.history.replaceState({}, "", "/?side=innlogging");
  const app = nyttAppBrett();
  await visInnlogging();
  const retur = [...app.querySelectorAll('input[name="retursti"]')]
    .map((n) => n.getAttribute("value"));
  // Språket er med i retursti-en (Codex P2): innlogging er den siste
  // offentlige navigasjonen, og for den som ikke kan lagre valget er URL-en
  // det ENESTE som bærer det over OIDC-runden. `trygg_retursti` beholder
  // query-strengen på en lokal path-referanse, så leddet overlever turen.
  // TO KORT I TESTPERIODEN (eiers vedtak 17/9): registreringskortet står
  // ikke i flaten før REGISTRERING_AAPEN flippes — da kommer det FØRST
  // igjen (eiers funn: «hvor kan man registrere ny kunde?»).
  // TO INNLOGGINGSSIDER (eier 27/12): kundens side viser bare kundens
  // innlogging; eierens står for seg på `?side=eier`.
  assert.deepEqual(retur, ["/?visning=kundeadmin&sprak=nb"]);
  assert.ok(!app.textContent.includes(NB["site.login.admin_tittel"]));
  // … OG PÅ ENGELSK (#238 P2): produksjonskoden leser `sprak()`
  // dynamisk, så en regresjon til hardkodet nb var usynlig for en test
  // som bare målte norsk. Det er nettopp språket som skal overleve
  // OIDC-runden — så byttet kjøres på brukerens egen vei (klikket).
  await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
  [...app.querySelectorAll(".site-sprak-knapp")]
    .find((k) => k.textContent === NB["ui.sprak.en"])
    .dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
  await vent(() => {
    const r = [...app.querySelectorAll('input[name="retursti"]')];
    return r.length === 1 && r[0].getAttribute("value").includes("sprak=en");
  });
  const returEn = [...app.querySelectorAll('input[name="retursti"]')]
    .map((n) => n.getAttribute("value"));
  assert.deepEqual(returEn,
    ["/?visning=kundeadmin&sprak=en"],
    "engelsk overlever ikke OIDC-runden — returstien mistet språket");
  // Tilbake til norsk så resten av suiten arver riktig språk.
  [...app.querySelectorAll(".site-sprak-knapp")]
    .find((k) => k.getAttribute("lang") === "nb")
    .dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
  await vent(() => [...app.querySelectorAll('input[name="retursti"]')]
    .every((n) => n.getAttribute("value").includes("sprak=nb")));
  window.history.replaceState({}, "", "/");
});

test("Landing: tilgjengelighetsbrikkene har CSS som faktisk skiller dem", async () => {
  // Codex P3: brikkene bar `merke-i_drift`/`merke-planlagt`, klasser som ikke
  // finnes i noen stilfil. Begge rendret da som en umerket `.merke`, og
  // «Tilgjengelig» så nøyaktig ut som «Kommer». Et merke som bare skiller i
  // tekst er ikke et merke. Testen krever derfor to ting av HVER brikke:
  // klassene må ha en definisjon i stilkilden, og de to tilstandene må ha
  // forskjellig klasse.
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelectorAll(".site-feature .site-badge").length > 0);
  const css = ["base.css", "komponenter.css"]
    .map((f) => readFileSync(join(HER, "..", "static", "css", f), "utf-8"))
    .join("\n");
  const definert = new Set([...css.matchAll(/\.([A-Za-z_][-\w]*)/g)]
    .map((m) => m[1]));

  const brikker = [...app.querySelectorAll(".site-feature .site-badge")];
  assert.equal(brikker.length, TILBUD.length,
    "hvert tilbudspunkt skal ha én tilgjengelighetsbrikke");
  for (const brikke of brikker) {
    for (const klasse of brikke.className.split(/\s+/).filter(Boolean)) {
      assert.ok(definert.has(klasse),
        `brikka bruker .${klasse}, som ingen stilfil definerer — ` +
        `da rendres tilstanden umerket`);
    }
  }
  // Alle fire sier «Kommer» i dag: M-1 er `klargjort` (den kjører, men på
  // staging-serveren), og løftet krever i tillegg at verten står i
  // produksjonsmodus — begge ledd, som `erTilgjengeligFor` sier.
  // Testen skal likevel holde den dagen en modul går i drift, så den måler
  // klassen mot `erTilgjengelig` per punkt i stedet for å anta fordelingen.
  const forventet = TILBUD.map((post) =>
    erTilgjengelig(post.id) ? "site-badge ok" : "site-badge plan");
  assert.deepEqual(brikker.map((b) => b.className), forventet);
  assert.notEqual(siteTilbudMerke(true).className,
    siteTilbudMerke(false).className,
    "tilgjengelig og kommer deler klasse — da skiller ingenting dem visuelt");
});

test("Landing: eierens innlogging står på sin egen side, og `kunde` er kundens", async () => {
  window.history.replaceState({}, "", "/?side=eier");
  let app = nyttAppBrett();
  await visInnlogging();
  assert.deepEqual([...app.querySelectorAll('input[name="retursti"]')]
    .map((n) => n.getAttribute("value")), ["/?visning=admin&sprak=nb"]);
  assert.ok(app.textContent.includes(NB["site.login.admin_tittel"]));
  assert.ok(!app.textContent.includes(NB["site.login.kunde_tittel"]));
  // Bare «Logg inn» er knapp i menyen, og den går til KUNDENS innlogging —
  // også herfra.
  assert.match(app.querySelector(".site-hovednav a[data-cta]")
    .getAttribute("href"), /side=kunde/);
  window.history.replaceState({}, "", "/?side=kunde");
  app = nyttAppBrett();
  await visInnlogging();
  assert.deepEqual([...app.querySelectorAll('input[name="retursti"]')]
    .map((n) => n.getAttribute("value")), ["/?visning=kundeadmin&sprak=nb"]);
  window.history.replaceState({}, "", "/");
});

test("Landing: oppsett.json miljo=produksjon styrer brikker og statuslinje", async () => {
  // Cursor P2: begge leddene i løftet var pinnet HVER FOR SEG — `erTilgjengeligFor`
  // som ren funksjon i `plattformdata.test.js`, og serverens fail-closed `miljo` i
  // `test_ui_serving.py` — men ingen test koblet dem i DOM. Riggen over svarer
  // alltid uten `miljo`, så hele suiten målte bare den NEGATIVE grenen: alle fire
  // brikkene «Kommer», og `tekst_bygges` i statuslinja. Den positive grenen — den
  // som faktisk lover en besøkende noe — hadde ingen dekning, og en regresjon der
  // (`settProduksjonsmiljo` fjernet, satt fra feil felt, eller kalt ETTER at treet
  // er bygd) ville rendret «Kommer» på en modul som er i drift uten at noe brøt.
  //
  // Testen holder ETTER at flere moduler går i drift: den utleder forventningen av
  // `erTilgjengeligFor(modulStatus(id), true)` per punkt i stedet for å anta at det
  // er M-2 alene som står grønt.
  const ekteFetch = globalThis.fetch;
  let miljo = "produksjon";
  globalThis.fetch = async (url) => {
    const sti = String(url).split("?")[0];
    if (sti === "/ui/oppsett.json") {
      return { ok: true, status: 200,
        json: async () => ({ provider_id: "google", miljo }) };
    }
    return ekteFetch(url);
  };
  try {
    window.history.replaceState({}, "", "/");
    const app = nyttAppBrett();
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-feature .site-badge").length > 0);

    // I produksjon er det FØRSTE leddet (`MODULSTATUS === "i_drift"`) alene
    // avgjørende, så forventningen leses ut av statusen per tilbudspunkt.
    const iDrift = TILBUD.filter((post) => erTilgjengeligFor(modulStatus(post.id), true));
    // Fra 2026-11-20 (ADR-009) er HVERT tilbudspunkt i drift. Testen måler
    // derfor den formen tellingen gir, ikke en antatt delvis-form; den rene
    // funksjonen `heroTekstNokkelFor` pinner alle tre formene for seg.
    assert.ok(iDrift.length > 0,
      "testen forutsetter at noe er i drift — ellers måler den ikke løftet");
    const heroNokkel = iDrift.length >= TILBUD.length
      ? "site.hero.tekst" : "site.hero.tekst_delvis";
    assert.deepEqual(
      [...app.querySelectorAll(".site-feature .site-badge")]
        .map((b) => [b.className, b.textContent]),
      TILBUD.map((post) => erTilgjengeligFor(modulStatus(post.id), true)
        ? ["site-badge ok", t("site.tilbud.tilgjengelig")]
        : ["site-badge plan", t("site.tilbud.kommer")]),
      "produksjonsmiljøet nådde ikke brikkene — flaten sier «Kommer» om en " +
      "modul som er i drift hos kunder");
    assert.equal(app.querySelector(".site-driftstatus div p").textContent,
      t(heroNokkel),
      "statuslinja motsier brikkene: områder er merket «Tilgjengelig», " +
      "men teksten sier noe annet om utrullingen");
    // Tilbudsbeskrivelsen står utenfor `site.hero.tekst_*` fordi den ikke er
    // en funksjon av utrullingen. Da må den også OVERLEVE begge tilstandene i
    // flaten, ikke bare i locale-porten (Cursor P2).
    assert.ok(app.textContent.includes(t("site.hero.tilbud")),
      "tilbudsbeskrivelsen faller bort ved delvis utrulling");

    // Motprøve på SAMME rigg: bytter bare `miljo`, så et utfall som ikke
    // endrer seg avslører et løfte som ikke leser miljøet i det hele tatt.
    miljo = "staging";
    const stagingApp = nyttAppBrett();
    await visInnlogging();
    await vent(() => stagingApp.querySelectorAll(".site-feature .site-badge").length > 0);
    assert.equal(stagingApp.querySelectorAll(".site-feature .site-badge.ok").length, 0,
      "staging-verten lover «Tilgjengelig» — begge ledd kreves, ikke bare status");
    assert.equal(stagingApp.querySelector(".site-driftstatus div p").textContent,
      t("site.hero.tekst_bygges"),
      "statuslinja lover delvis drift på en vert ingen kunde bruker");
    assert.ok(stagingApp.textContent.includes(t("site.hero.tilbud")),
      "tilbudsbeskrivelsen faller bort når ingenting er i drift");
  } finally {
    globalThis.fetch = ekteFetch;
    // `_produksjonsmiljo` er modulglobal: en test som avbryter mellom de to
    // grenene ville ellers latt `true` lekke inn i resten av suiten.
    settProduksjonsmiljo(false);
    window.history.replaceState({}, "", "/");
  }
});

test("Landing: et forbigått oppsett-svar setter ikke miljøflagget", async () => {
  // Cursor P2: `_produksjonsmiljo` er MODULGLOBAL, og den ble skrevet i det
  // oppsett-svaret kom — altså før `gjelderFortsatt()`. Et kall som er
  // forbigått har ingen rett til å tegne, og har da heller ingen rett til å
  // etterlate SITT miljø i en global som `erTilgjengelig` og
  // `heroTekstNokkel` leser for alle senere rendringer. Den dyre retningen er
  // staging: et forlatt kall med `miljo: "produksjon"` kunne løfte flaten til
  // «Tilgjengelig» på en vert ingen kunde bruker — nøyaktig feilklassen
  // `byttNr`/`gjelderFortsatt` ble innført for å stoppe, bare på tilstand i
  // stedet for på DOM.
  //
  // Riggen speiler den som beviser DOM-siden: det første byttets oppsett-kall
  // henger og svarer TIL SLUTT med `produksjon`, mens byttet som faktisk eier
  // flaten svarer `staging` og kommer i mål først.
  window.history.replaceState({}, "", "/");
  const app = nyttAppBrett();
  const ekteFetch = globalThis.fetch;
  let slippOppsett = () => {};
  const holdt = new Promise((r) => { slippOppsett = r; });
  let oppsettNr = 0;
  globalThis.fetch = async (url) => {
    const sti = String(url).split("?")[0];
    if (sti === "/ui/oppsett.json") {
      const nr = ++oppsettNr;
      if (nr === 2) {                    // det FØRSTE byttet: henger, og taper
        await holdt;
        return { ok: true, status: 200,
          json: async () => ({ provider_id: "google", miljo: "produksjon" }) };
      }
      return { ok: true, status: 200,
        json: async () => ({ provider_id: "google", miljo: "staging" }) };
    }
    return ekteFetch(url);
  };
  try {
    const iDrift = TILBUD.filter((post) => erTilgjengeligFor(modulStatus(post.id), true));
    assert.ok(iDrift.length > 0,
      "testen forutsetter minst én modul i drift — ellers kan ingen brikke " +
      "løftes, og et lekket miljøflagg ville vært usynlig uansett");

    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
    const engelsk = [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"]);

    // Første klikk blir stående i oppsett-hentingen; andre klikk overtar
    // flaten og kommer i mål med sitt staging-svar.
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => oppsettNr === 2);
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => app.textContent.includes(EN["site.home.tittel"]));
    assert.equal(produksjonsmiljo(), false,
      "byttet som eier flaten kjører på staging, men flagget står i produksjon");

    // …og så kommer det forlatte byttet i mål med sitt produksjonssvar.
    slippOppsett();
    await vent(() => false, 20);         // la det forlatte kallet få kjøre ut

    assert.equal(produksjonsmiljo(), false,
      "et forbigått kall skrev miljøflagget — flaten kan nå love drift den " +
      "ikke har, uten at noe tegnet feil i det øyeblikket");
    assert.equal(app.querySelectorAll(".site-feature .site-badge.ok").length, 0,
      "staging-flaten viser «Tilgjengelig» etter at et forlatt kall kom i mål");
  } finally {
    slippOppsett();
    globalThis.fetch = ekteFetch;
    settProduksjonsmiljo(false);
    settI18nForTest(NB, "nb");
    window.history.replaceState({}, "", "/");
  }
});

test("Landing: hvert språknavn er merket med sitt eget språk", async () => {
  // Codex P2: begge etikettene arvet sidens `lang`. På den norske forsiden ble
  // «English» dermed uttalt med norsk uttale av en skjermleser, og etter
  // byttet ble «Norsk» uttalt som engelsk. Disse to knappene er nettopp
  // kontrollen en bruker trenger for å komme seg UT av et språk de ikke
  // forstår — de er de siste som tåler å bli lest feil.
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
  const merking = [...app.querySelectorAll(".site-sprak-knapp")]
    .map((k) => [k.getAttribute("lang"), k.textContent]);
  assert.deepEqual(merking, [["nb", NB["ui.sprak.nb"]], ["en", NB["ui.sprak.en"]]],
    "språkknappene mangler sitt eget lang — etiketten arver sidens språk");
  // Samme krav i skallet bak innlogging: der er velgeren en <select>, og
  // valgene arvet skallets lang på nøyaktig samme måte.
  const skall = AppShell({ tenant: "acme", ruter: [], aktiv: "oversikt",
    sprak: "nb" });
  const valg = [...skall.rot.querySelectorAll(".sprakvelger option")]
    .map((o) => [o.getAttribute("lang"), o.textContent]);
  assert.deepEqual(valg, [["nb", NB["ui.sprak.nb"]], ["en", NB["ui.sprak.en"]]],
    "språkvalgene i AppShell mangler sitt eget lang");
});

test("Landing: hoppelenka følger språkbyttet", async () => {
  // Codex P2: `.hoppelenke` står i `index.html`, altså UTENFOR `#app`, mens
  // språkbyttet på forsiden bare skriver `#app`. Lokaliseringen bodde privat i
  // `app.js` og ble aldri kalt herfra, så etter bytte til engelsk sto den
  // første tastaturkontrollen på siden igjen som «Hopp til innhold» under
  // `lang="en"` — feil språk for nøyaktig den som trenger den mest.
  const app = nyttAppBrett();
  // Lenka rigges som i `index.html`: søsken til `#app`, ikke barn.
  const lenke = document.createElement("a");
  lenke.className = "hoppelenke";
  lenke.setAttribute("href", "#hovedinnhold");
  lenke.textContent = NB["ui.hopp_til_innhold"];
  app.parentNode.insertBefore(lenke, app);
  try {
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);

    const engelsk = [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"]);
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => app.textContent.includes(EN["site.home.tittel"]));

    assert.equal(lenke.textContent, EN["ui.hopp_til_innhold"],
      "hoppelenka står igjen på norsk etter byttet til engelsk");
    assert.equal(document.documentElement.getAttribute("lang"), "en");
  } finally {
    settI18nForTest(NB, "nb");
  }
});

// Codex P2: de fem offentlige sidene byttet bare kroppen, mens tittelen ble
// stående som den statiske `Disponit` fra `index.html`. Fanen, historikken og
// skjermleserens sideannonsering kunne da ikke skille hjem fra tjenester fra
// innlogging. Testen måler hver rute, og at tittelen følger språket: den er
// visningstekst som alt annet.
test("Landing: hver offentlig side har sin egen dokumenttittel", async () => {
  const sider = ["hjem", "produkt", "sikkerhet", "innlogging"];
  try {
    const sett = new Set();
    for (const side of sider) {
      window.history.replaceState({}, "", side === "hjem" ? "/" : `/?side=${side}`);
      nyttAppBrett();
      await visInnlogging();
      assert.ok(document.title.includes(NB[`site.nav.${side}`]),
        `tittelen på «${side}» navngir ikke siden: ${document.title}`);
      assert.ok(document.title.includes(NB["app.navn"]),
        "tittelen sier ikke hvilket produkt fanen tilhører");
      sett.add(document.title);
    }
    assert.equal(sett.size, sider.length,
      "to offentlige sider deler tittel — da skiller ingenting dem i fanelista");

    // Tittelen er tekst, ikke chrome: den skal bytte språk med resten.
    const app = nyttAppBrett();
    window.history.replaceState({}, "", "/?side=tjenester");
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
    [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"])
      .dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => document.title.includes(EN["site.nav.produkt"]));
    assert.ok(document.title.includes(EN["site.nav.produkt"]),
      `tittelen står igjen på norsk etter språkbyttet: ${document.title}`);
  } finally {
    window.history.replaceState({}, "", "/");
    document.documentElement.setAttribute("data-sprak", "nb");
    settI18nForTest(NB, "nb");
  }
});

// Codex P2: `byttTil` lagrer valget best effort, men lagringen KAN være nektet
// (privat modus, herdet nettleser). Den offentlige navigasjonen er ordinære
// `href`-er som laster dokumentet på nytt, så etter et klikk finnes valget kun
// der det er skrevet. Uten språkleddet i URL-en leste neste side ingenting og
// falt tilbake til `data-sprak="nb"` — en besøkende som byttet til engelsk fikk
// norsk igjen ved første klikk i den nye navigasjonen. Testen kjører med
// nektet `localStorage`, altså nøyaktig den brukeren, og krever at HVER vei
// videre bærer språket: lenkene, søkeformen og adresselinja.
//
// «Hver vei videre» må også bety heroens egne handlinger. Selektoren utelot
// `.site-home-handlinger a` (Cursor P2), altså primærknappen og tekstlenka —
// de FØRSTE veiene videre en besøkende ser. En regresjon i `offentligUrl()`
// der ville passert grønn CI, og på den lenken flest faktisk klikker.
test("Landing: språkvalget følger navigasjonen når lagring er nektet", async () => {
  const app = nyttAppBrett();
  const ekte = Object.getOwnPropertyDescriptor(window, "localStorage");
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    get() { throw new Error("lagring nektet"); },
  });
  try {
    window.history.replaceState({}, "", "/");
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);

    const engelsk = [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"]);
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => app.textContent.includes(EN["site.home.tittel"]));

    const lenker = [...app.querySelectorAll(".site-hovednav a, .site-logo, " +
      ".site-home-handlinger a, .site-cta a, .site-bunn-cta a, .site-footer a")];
    assert.ok(lenker.length >= 7, "for få offentlige lenker til å måle noe");
    // Måler selektoren heroen i det hele tatt? Forsvinner handlingene ut av
    // settet, står løkka under igjen og påstår om alt UNNTATT dem.
    // To handlinger i testperioden: produktet (primær) og tekstlenka til
    // Sikkerhet (28/12). «Prøv»-knappen står ikke i flaten før
    // REGISTRERING_AAPEN flippes.
    assert.equal(app.querySelectorAll(".site-home-handlinger a").length, 2,
      "heroens handlinger er ikke med i det språkleddet måles på");
    for (const a of lenker) {
      assert.equal(new URL(a.getAttribute("href"), "https://x.test")
        .searchParams.get("sprak"), "en",
        `${a.getAttribute("href")} mister språkvalget ved klikk`);
    }
    assert.equal(app.querySelector(".site-sok"), null,
      "katalogsøket skal ikke stå på forsiden");
    assert.equal(new URLSearchParams(window.location.search).get("sprak"), "en",
      "adresselinja sier fortsatt norsk — en oppdatering mister valget");

    // Og den andre enden: en URL med språkleddet velges over dokumentets
    // `data-sprak`, ellers hadde lenkene båret et valg ingen leser.
    window.history.replaceState({}, "", "/?side=tjenester&sprak=en");
    await visInnlogging();
    assert.equal(
      app.querySelector('.site-sok input[name="sprak"]').getAttribute("value"),
      "en", "katalogsøket sender brukeren tilbake til norsk");
    document.documentElement.setAttribute("data-sprak", "nb");
    assert.equal(velgSprak(), "en");
  } finally {
    if (ekte) Object.defineProperty(window, "localStorage", ekte);
    else delete window.localStorage;
    window.history.replaceState({}, "", "/");
    document.documentElement.setAttribute("data-sprak", "nb");
    settI18nForTest(NB, "nb");
  }
});

test("Landing: et forbigått språkbytte tegner ikke over flaten som står", async () => {
  // Codex P2: byttet har TO ventepunkter, og bare det første var vernet.
  // `taIBruk` melder fra med `null` når et nyere valg har overtatt, men et
  // bytte som rakk forbi det vernet gikk videre inn i `visInnlogging`, som
  // henter `/ui/oppsett.json` og deretter rendret ubetinget. Kom det svaret
  // sist, tegnet et forlatt bytte over flaten et nyere bytte hadde bygd — med
  // SITT oppsett-svar.
  //
  // Riggen er nøyaktig det: det første byttets oppsett-kall henger og svarer
  // til slutt UTEN provider (nettverksglipp, feilende oppsettsrute), mens det
  // andre byttet går rett gjennom med provider. Vinner det gamle svaret, bytter
  // forsiden ut innloggingsknappene med «ikke tilgjengelig» — en besøkende
  // mister veien inn fordi et kall de hadde forlatt kom i mål.
  window.history.replaceState({}, "", "/?side=innlogging");
  const app = nyttAppBrett();
  const ekteFetch = globalThis.fetch;
  let slippOppsett = () => {};
  const holdt = new Promise((r) => { slippOppsett = r; });
  let oppsettNr = 0;
  globalThis.fetch = async (url) => {
    const sti = String(url).split("?")[0];
    if (sti === "/ui/oppsett.json") {
      const nr = ++oppsettNr;
      if (nr === 2) {                    // det FØRSTE byttet: henger, og taper
        await holdt;
        return { ok: true, status: 200, json: async () => ({}) };
      }
      return { ok: true, status: 200,
        json: async () => ({ provider_id: "google" }) };
    }
    return ekteFetch(url);
  };
  try {
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
    const engelsk = [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"]);

    // Første klikk: locale-settet lastes ferdig, så blir kallet stående i
    // oppsett-hentingen. Flaten er urørt, så knappen står der fortsatt.
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => oppsettNr === 2);
    // Andre klikk — samme knapp, for siden er ikke rendret på nytt ennå. Dette
    // byttet eier flaten fra nå, og det er det som kommer i mål først.
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => app.textContent.includes(EN["site.login.tittel"]));
    assert.equal(app.querySelectorAll('form[action="/v1/oidc/start"]').length, 1,
      "det gjeldende byttet rendret ikke innloggingsveien");

    // …og så kommer det forlatte byttet i mål, med sitt provider-løse svar.
    slippOppsett();
    await vent(() => false, 20);         // la det forlatte kallet få kjøre ut

    assert.equal(app.querySelectorAll('form[action="/v1/oidc/start"]').length, 1,
      "et forbigått språkbytte skrev over flaten med sitt eget oppsett-svar");
    assert.ok(!app.textContent.includes(NB["ui.logg_inn_utilgjengelig"]),
      "forsiden endte i feiltilstand fra et kall brukeren hadde forlatt");
    assert.ok(app.textContent.includes(EN["site.login.tittel"]),
      "flaten det gjeldende byttet bygde står ikke lenger");
  } finally {
    slippOppsett();
    globalThis.fetch = ekteFetch;
    settI18nForTest(NB, "nb");
    window.history.replaceState({}, "", "/");
  }
});

test("Landing: språket tas i bruk først når flaten som bærer det er klar", async () => {
  // Codex P2: locale-settet ble tatt i bruk i det svaret kom, men flaten ble
  // først byttet når `/ui/oppsett.json` var ferdig. I gapet sto den NORSKE
  // forsiden merket `lang="en"` — og henger oppsettskallet, står den slik på
  // ubestemt tid: en skjermleser leser norsk tekst med engelsk uttale, og en
  // oversetter ser en side som lyver om sitt eget språk.
  //
  // Riggen er nøyaktig gapet: byttets oppsett-kall parkeres, og vi ser på
  // dokumentet mens det står der.
  const app = nyttAppBrett();
  const ekteFetch = globalThis.fetch;
  let slippOppsett = () => {};
  const holdt = new Promise((r) => { slippOppsett = r; });
  let oppsettNr = 0;
  globalThis.fetch = async (url) => {
    const sti = String(url).split("?")[0];
    if (sti === "/ui/oppsett.json") {
      if (++oppsettNr === 2) await holdt;   // språkbyttets eget kall
      return { ok: true, status: 200,
        json: async () => ({ provider_id: "google" }) };
    }
    return ekteFetch(url);
  };
  document.documentElement.setAttribute("lang", "nb");
  try {
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);

    const engelsk = [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"]);
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => oppsettNr === 2);
    await vent(() => false, 20);          // la locale-svaret komme helt fram

    assert.ok(app.textContent.includes(NB["site.home.tittel"]),
      "riggen parkerte ikke byttet — flaten er allerede byttet");
    assert.equal(document.documentElement.getAttribute("lang"), "nb",
      "dokumentet ble merket engelsk mens den norske forsiden fortsatt sto");
    assert.equal(t("site.home.tittel"), NB["site.home.tittel"],
      "locale-kartet ble byttet under flaten som fortsatt sto på skjermen");

    // Oppsettet kommer i mål: NÅ skal språket og flaten skifte sammen.
    slippOppsett();
    await vent(() => app.textContent.includes(EN["site.home.tittel"]));
    assert.equal(document.documentElement.getAttribute("lang"), "en",
      "flaten ble engelsk uten at dokumentet fulgte med");
  } finally {
    slippOppsett();
    globalThis.fetch = ekteFetch;
    settI18nForTest(NB, "nb");
    document.documentElement.setAttribute("lang", "nb");
  }
});

test("Landing: språkbyttet virker når localStorage er nektet", async () => {
  // Codex P2: byttet lagret valget og kjørte `location.reload()`. Nektet
  // nettleseren lagringen — privat modus, blokkerte tredjepartscookies, en
  // herdet nettleser — svelget `lagreSprak` feilen, og reloaden leste
  // `index.html` sin `data-sprak="nb"`: siden kom tilbake på norsk. Den
  // besøkende som ikke leser norsk kom seg altså ALDRI til engelsk.
  //
  // Riggen her er nøyaktig den tilstanden: `localStorage` kaster på både
  // lesing og skriving, som i en nettleser med lagring avslått.
  const ekte = globalThis.localStorage;
  const nektende = {
    getItem() { throw new Error("lagring nektet"); },
    setItem() { throw new Error("lagring nektet"); },
  };
  Object.defineProperty(globalThis, "localStorage",
    { value: nektende, configurable: true, writable: true });
  Object.defineProperty(window, "localStorage",
    { value: nektende, configurable: true, writable: true });
  try {
    const app = nyttAppBrett();
    await visInnlogging();
    await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
    assert.ok(app.textContent.includes(NB["site.home.tittel"]));

    const engelsk = [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"]);
    assert.ok(engelsk, "ingen knapp for engelsk på forsiden");
    engelsk.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));

    await vent(() => app.textContent.includes(EN["site.home.tittel"]));
    assert.ok(app.textContent.includes(EN["site.home.tittel"]),
      "forsiden ble aldri engelsk — byttet lente seg på lagringen");
    assert.ok(!app.textContent.includes(NB["site.home.tittel"]),
      "norsk innhold står igjen etter byttet");
    assert.equal(document.documentElement.getAttribute("lang"), "en",
      "<html lang> følger ikke det valgte språket");
    // Fokus følger med: knappen brukeren trykket på ble skrevet ut av DOM-en,
    // og uten dette må en tastaturbruker tabbe seg inn i siden på nytt.
    const naavaerende = app.querySelector('.site-sprak-knapp[aria-current="true"]');
    assert.equal(document.activeElement, naavaerende,
      "fokus havnet ikke på det valgte språket etter byttet");
  } finally {
    Object.defineProperty(globalThis, "localStorage",
      { value: ekte, configurable: true, writable: true });
    Object.defineProperty(window, "localStorage",
      { value: ekte, configurable: true, writable: true });
    settI18nForTest(NB, "nb");
  }
});

test("Kundeadmin: modulstatus og policyhandling rendres uten alvorlige brudd", async () => {
  const h = nyHoved();
  visKundeadmin(h, ctx({ tenant: "Alfa", moduler: [1, 2, 37],
    scopes: ["decisions:read", "policy:read", "policy:write",
      "policy:activate"] }));
  assert.ok(h.textContent.includes(t("ui.kundeadmin.tittel")));
  assert.ok(h.textContent.includes(t("site.modul.m1.navn")));
  assert.ok(h.textContent.includes(t("ui.kundeadmin.plattform_tittel")));
  const policyLenke = h.querySelector('a[href="#/policyadmin"]');
  const oversiktLenke = h.querySelector('a[href="#/oversikt"]');
  assert.ok(policyLenke, "policylenke mangler");
  assert.ok(oversiktLenke, "oversiktlenke mangler");
  assert.equal(policyLenke.textContent, t("ui.kundeadmin.policy_handling"));
  assert.equal(oversiktLenke.textContent, t("ui.kundeadmin.handling.ga_til"));
  const b = await alvorligeBrudd(h, { fragment: true });
  assert.equal(b.length, 0, beskrivBrudd(b));
});

test("Kundeadmin: modulkort og KPI-er følger tenantens tildeling", async () => {
  // Kunden er tildelt M-1 og M-2. Da skal M-37 og M-38 IKKE stå på flaten.
  // Begge er i drift (M-1 fra 2026-11-20, ADR-009). «Aktive moduler» er
  // derfor 2 og «under arbeid» 0 — kundens to, ikke katalogens.
  const h = nyHoved();
  visKundeadmin(h, ctx({ tenant: "Beta", moduler: [1, 2] }));
  assert.ok(h.textContent.includes(t("site.modul.m1.navn")));
  assert.ok(h.textContent.includes(t("site.modul.m2.navn")));
  assert.ok(!h.textContent.includes(t("site.modul.m37.navn")),
    "M-37 vises for en tenant som ikke har den");
  assert.ok(!h.textContent.includes(t("site.modul.m38.navn")),
    "M-38 vises for en tenant som ikke har den");
  const kpi = [...h.querySelectorAll(".site-kpi strong")].map((n) => n.textContent);
  assert.equal(kpi[0], "2");
  assert.equal(kpi[1], "0");
});

test("Kundeadmin: ukjent tenant sier «vet ikke», viser ikke katalogen", async () => {
  const h = nyHoved();
  visKundeadmin(h, ctx({ tenant: "Ukjent" }));
  assert.ok(h.textContent.includes(t("ui.kundeadmin.moduler_ukjent")));
  assert.ok(!h.textContent.includes(t("site.modul.m1.navn")),
    "plattformkatalogen vises for en ukjent tenant");
  const kpi = [...h.querySelectorAll(".site-kpi strong")].map((n) => n.textContent);
  assert.deepEqual(kpi.slice(0, 2), ["0", "0"]);
});

test("Kundeadmin: leser får lesevisning av policy, ikke aktiveringsflaten", () => {
  // Kundeflaten er åpen for hele kundeøkten, men `leser` skal ikke tilbys
  // policyadministrasjon: den flaten nekter ruteren dem, og knappene der gir
  // 403. Lesevegen til `#/policy` skal stå igjen.
  const lese = nyHoved();
  visKundeadmin(lese, ctx({ tenant: "Alfa", moduler: [1, 2, 37],
    scopes: ["decisions:read", "exceptions:read", "policy:read"] }));
  assert.equal(lese.querySelector('a[href="#/policyadmin"]'), null,
    "aktiveringsflate tilbudt leser");
  assert.ok(lese.querySelector('a[href="#/policy"]'), "lesevei til policy borte");
  assert.ok(lese.textContent.includes(t("ui.kundeadmin.policy_lesing_tittel")));

  const forvalter = nyHoved();
  visKundeadmin(forvalter, ctx({ tenant: "Alfa", moduler: [1, 2, 37],
    scopes: ["policy:write"] }));
  assert.ok(forvalter.querySelector('a[href="#/policyadmin"]'));
});

test("Kundeadmin: godkjenner tilbys ikke policylesing den ikke har", () => {
  // Kanonisk `godkjenner` i `autorisasjon.py` har hverken forvaltnings- eller
  // LESEscope på policy. Fallbacken lovet den likevel `#/policy`, en flate
  // ruteren nekter, bak et endepunkt som svarer 403. Nå står forklaringen der
  // i stedet — og ingen lenke.
  const h = nyHoved();
  visKundeadmin(h, ctx({ tenant: "Alfa", moduler: [1, 2],
    scopes: ["decisions:read", "exceptions:read", "exceptions:approve",
      "exceptions:reject", "exceptions:escalate"] }));
  assert.equal(h.querySelector('a[href="#/policy"]'), null,
    "lesevei til policy tilbudt uten policy:read");
  assert.equal(h.querySelector('a[href="#/policyadmin"]'), null);
  assert.ok(h.textContent.includes(t("ui.kundeadmin.policy_ingen_tittel")));
  // Unntakskøen er derimot nettopp det rollen KAN, og skal stå igjen.
  assert.ok(h.querySelector('a[href="#/unntak"]'), "unntakssnarvei borte");
  assert.ok(h.querySelector('a[href="#/oversikt"]'));
});

test("Kundeadmin: policyforvalter tilbys ikke unntakskøen den ikke kan lese", () => {
  // Speilbildet: `policyforvalter` mangler `exceptions:read`.
  const h = nyHoved();
  visKundeadmin(h, ctx({ tenant: "Alfa", moduler: [1, 2],
    scopes: ["decisions:read", "policy:read", "policy:write",
      "policy:activate"] }));
  assert.equal(h.querySelector('a[href="#/unntak"]'), null,
    "unntakssnarvei tilbudt uten exceptions:read");
  assert.ok(h.querySelector('a[href="#/policyadmin"]'));
});

test("Admin: tenanttabell og faser lokaliseres uten alvorlige brudd", async () => {
  const h = nyHoved();
  visAdmin(h, ctx({ scopes: ["platform:admin"], tenanter: RADER }));
  assert.ok(h.textContent.includes(t("ui.admin.tittel")));
  assert.ok(h.textContent.includes(t("site.fase.fundament")));
  assert.ok(h.textContent.includes("Alfa"));
  assert.ok(h.textContent.includes(t("site.plan.pilot")));
  assert.ok(h.textContent.includes(t("ui.admin.kontrollplan_tittel")));
  const b = await alvorligeBrudd(h, { fragment: true });
  assert.equal(b.length, 0, beskrivBrudd(b));
});

test("Admin: plantildelingen følger valgt språk, ikke serverens morsmål", () => {
  // Før dette sendte serveren etiketten «Pilot»/«Internt» ferdig skrevet, og
  // flaten rendret den verbatim: den engelske tabellen viste norsk. Nå er
  // `plan` en KODE, og etiketten slås opp i locale-settet der den hører hjemme.
  try {
    settI18nForTest(EN, "en");
    const h = nyHoved();
    visAdmin(h, ctx({ scopes: ["platform:admin"], tenanter: RADER }));
    const planer = [...h.querySelectorAll("tbody tr")]
      .map((r) => r.children[1].textContent);
    assert.deepEqual(planer, [EN["site.plan.pilot"], EN["site.plan.pilot"],
      EN["site.plan.internt"]]);
    assert.ok(!planer.includes("internt"), "plankoden lekket til tabellen");
    assert.ok(!planer.includes(NB["site.plan.internt"]),
      "norsk planetikett vist på engelsk flate");
  } finally {
    settI18nForTest(NB, "nb");
  }
});

test("Admin: ukjent plankode gir koden, aldri en tom celle", () => {
  const h = nyHoved();
  visAdmin(h, ctx({ scopes: ["platform:admin"],
    tenanter: [{ id: "alfa", navn: "Alfa", plan: "fremtidig", moduler: [1],
      neste: "x" }] }));
  assert.equal(h.querySelector("tbody tr").children[1].textContent, "fremtidig");
});

test("Admin: tenanttabellen på tvers krever plattformdrift", () => {
  // `security:read` er en TENANTBUNDET ops-scope. En kundes sikkerhets-
  // ansvarlige skal se sin egen rad — ikke hver eneste andre kundes plan,
  // moduler og neste steg.
  const ops = nyHoved();
  visAdmin(ops, ctx({ tenant: "beta", scopes: ["security:read"],
    tenanter: RADER }));
  assert.ok(ops.textContent.includes("Beta"));
  assert.ok(!ops.textContent.includes("Alfa"),
    "annen tenant lekket til en tenantbundet økt");
  assert.ok(!ops.textContent.includes("Gamma"),
    "annen tenant lekket til en tenantbundet økt");
  assert.ok(ops.textContent.includes(t("ui.admin.tenanter_egen_note")));
  assert.equal(ops.querySelectorAll("tbody tr").length, 1);

  const drift = nyHoved();
  visAdmin(drift, ctx({ tenant: "beta", scopes: ["platform:admin"],
    tenanter: RADER }));
  assert.equal(drift.querySelectorAll("tbody tr").length, 3);
  assert.ok(drift.textContent.includes(t("ui.admin.tenanter_tittel")));
});

test("Admin: ukjent tenant får ingen tabell å gjette fra", () => {
  const h = nyHoved();
  visAdmin(h, ctx({ tenant: "ukjent", scopes: ["security:read"],
    tenanter: RADER }));
  assert.equal(h.querySelector("tbody"), null, "tabell vist uten kjent tenant");
  assert.ok(h.textContent.includes(t("ui.admin.tenanter_ukjent")));
  const kpi = [...h.querySelectorAll(".site-kpi strong")].map((n) => n.textContent);
  assert.equal(kpi[2], "0");
});

test("Admin: policyaktivering tilbys bare med policy-forvaltningsscope", () => {
  // `security:read` åpner admin-flaten, men rollene `admin`/`sikkerhet` har
  // bare `policy:read`: da skal aktiveringssnarveien være borte, og lesevegen
  // til policy stå igjen.
  const lese = nyHoved();
  visAdmin(lese, ctx({ scopes: ["security:read", "policy:read"] }));
  assert.equal(lese.querySelector('a[href="#/policyadmin"]'), null,
    "aktiveringssnarvei vist til leser");
  // Kundeflaten er derimot en basisrute nå — snarveien dit gjelder alle.
  assert.ok(lese.querySelector('a[href="#/kundeadmin"]'));
  assert.ok(lese.querySelector('a[href="#/policy"]'), "lesevei til policy borte");
  assert.ok(lese.textContent.includes(t("ui.admin.handling.policy_lesing")));

  const forvalter = nyHoved();
  visAdmin(forvalter, ctx({ scopes: ["security:read", "policy:activate"] }));
  assert.ok(forvalter.querySelector('a[href="#/policyadmin"]'));
  assert.ok(forvalter.querySelector('a[href="#/kundeadmin"]'));

  // En ren plattformdriftsøkt bærer ingen tenant-lokale lesescopes: da skal
  // hverken lesevegen til policy eller unntakskøen stå der som en 403 i vente.
  const drift = nyHoved();
  visAdmin(drift, ctx({ scopes: ["platform:admin"] }));
  assert.equal(drift.querySelector('a[href="#/policy"]'), null,
    "lesevei til policy tilbudt uten policy:read");
  assert.equal(drift.querySelector('a[href="#/unntak"]'), null,
    "unntakssnarvei tilbudt uten exceptions:read");
  assert.ok(drift.querySelector('a[href="#/kundeadmin"]'));
});

test("Landing: hopp-lenka hopper FORBI navigasjonen, ikke til den", async () => {
  // Fra #52, der feilen faktisk oppsto: topplinja lå INNE i
  // `<main id="hovedinnhold">`, altså inne i målet for `.hoppelenke` i
  // `index.html`. Da lander hoppet på toppen AV den gjentatte navigasjonen, og
  // neste Tab går gjennom merket, alle nav-lenkene, søkefeltet og
  // språkknappene — lenka sparer ingenting (WCAG 2.4.1).
  //
  // Denne forsiden gjør det riktig i dag. Testen finnes fordi forholdet er
  // lett å bryte igjen ved neste omstrukturering, og fordi ingenting ellers
  // måler det: den påstår RELASJONEN — navigasjon og søk utenfor målet,
  // sideinnhold inni — ikke klassenavn.
  window.history.replaceState({}, "", "/");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelector(".site-hovednav"));

  const maal = app.querySelector("#hovedinnhold");
  assert.ok(maal, "hopp-målet #hovedinnhold finnes ikke");
  assert.equal(maal.tagName, "MAIN", "hopp-målet er ikke hovedlandemerket");
  assert.equal(maal.querySelector(".site-hovednav"), null,
    "hovednavigasjonen står inne i hopp-målet — da hopper lenka til den");
  assert.equal(maal.querySelector(".site-sok"), null,
    "søkefeltet står inne i hopp-målet");
  assert.ok(maal.textContent.includes(t("site.home.tittel")),
    "sideinnholdet står UTENFOR hopp-målet — da hopper lenka til ingenting");
});

test("Landing: en ukjent side gir hjem, ikke en tom flate", async () => {
  // `?side=finnes-ikke` skal ikke ende i en side uten innhold. Fallet er
  // stille i koden (siste ledd i ternærkjeden), og derfor verdt å låse.
  window.history.replaceState({}, "", "/?side=finnes-ikke");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelector(".site-hovednav"));
  assert.ok(app.textContent.includes(t("site.home.tittel")),
    "en ukjent side ga en tom flate i stedet for hjem");
  window.history.replaceState({}, "", "/");
});


test("Landing: et mislykket språkbytte SIER fra — aldri stille (#238 P3)", async () => {
  window.history.replaceState({}, "", "/?side=tjenester");
  const app = nyttAppBrett();
  await visInnlogging();
  await vent(() => app.querySelectorAll(".site-sprak-knapp").length === 2);
  // Neste locale-henting feiler — nettet falt midt i klikket.
  const ekteFetch = window.fetch;
  const felle = (url, ...a) => String(url).includes("/ui/locale/")
    ? Promise.reject(new TypeError("nett borte"))
    : ekteFetch(url, ...a);
  window.fetch = felle;
  globalThis.fetch = felle;
  try {
    [...app.querySelectorAll(".site-sprak-knapp")]
      .find((k) => k.textContent === NB["ui.sprak.en"])
      .dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
    await vent(() => app.querySelector(".site-sprak-status")
      && app.querySelector(".site-sprak-status").textContent.length > 0);
    const status = app.querySelector(".site-sprak-status");
    assert.equal(status.textContent, NB["ui.sprak.hentefeil"],
      "brukeren fikk null tilbakemelding om det mislykkede byttet");
    assert.equal(status.getAttribute("aria-live"), "polite",
      "beskjeden annonseres ikke — et mislykket bytte er stille for"
      + " skjermleseren");
    // Flaten som sto er fortsatt riktig — feilen re-rendrer ingenting.
    assert.ok(app.textContent.includes(NB["site.nav.produkt"]));
  } finally {
    window.fetch = ekteFetch;
    globalThis.fetch = ekteFetch;
    window.history.replaceState({}, "", "/");
  }
});

test("Om produktet: fem skjermbilder med tekst, og ett kort per tjeneste", async () => {
  try {
    window.history.replaceState({}, "", "/?side=produkt");
    const app = nyttAppBrett();
    await visInnlogging();
    const bilder = [...app.querySelectorAll(".site-vis img")];
    assert.equal(bilder.length, 5);
    assert.ok(app.querySelector("#felles-tittel"),
      "den felles innboksen kom ikke med fra Tjenester");
    for (const b of bilder) {
      // Bildet er innhold, ikke pynt: det har en tekst som sier hva det
      // viser, og det hentes fra samme opphav (CSP `img-src 'self'`).
      assert.ok(b.getAttribute("alt").length > 20, b.getAttribute("src"));
      assert.match(b.getAttribute("src"),
        /^\/ui\/bilder\/produkt-[a-z]+-nb\.webp$/);
      assert.ok(b.getAttribute("width") && b.getAttribute("height"));
    }
    assert.ok(app.textContent.includes(t("site.vis.note")),
      "siden sier ikke at dataene i bildene er oppdiktet");
    const kort = [...app.querySelectorAll(".site-pk")];
    assert.equal(kort.length, 17);
    for (const k of kort) {
      assert.equal(k.querySelectorAll("li").length, 3);
      assert.ok(!/site\.pk\./.test(k.textContent), k.textContent);
    }
  } finally {
    window.history.replaceState({}, "", "/");
  }
});

test("Sikkerhet: tre påstander med skjermbilde, og seks kort", async () => {
  try {
    window.history.replaceState({}, "", "/?side=sikkerhet");
    const app = nyttAppBrett();
    await visInnlogging();
    const bilder = [...app.querySelectorAll(".site-vis img")];
    assert.deepEqual(bilder.map((b) => b.getAttribute("src")), [
      "/ui/bilder/sikkerhet-roller-nb.webp",
      "/ui/bilder/sikkerhet-innlogging-nb.webp",
      "/ui/bilder/sikkerhet-spor-nb.webp"]);
    for (const b of bilder) assert.ok(b.getAttribute("alt").length > 20);
    const kort = [...app.querySelectorAll(".site-pk")];
    assert.equal(kort.length, 6);
    for (const k of kort) {
      assert.equal(k.querySelectorAll("li").length, 3);
      assert.ok(!/site\.sk\./.test(k.textContent), k.textContent);
    }
  } finally {
    window.history.replaceState({}, "", "/");
  }
});

test("Landing: axe-porten dekker OGSÅ produkt, sikkerhet og innlogging (#238 P3)", async () => {
  // §6 sier at axe i CI blokkerer merge ved brudd — men en side uten
  // egen sideport er ikke dekket av den setningen. Hjem, tjenester,
  // kundeadmin og admin hadde porter; de tre siste offentlige sidene
  // hvilte på indirekte CI.
  try {
    for (const side of ["produkt", "sikkerhet", "innlogging"]) {
      window.history.replaceState({}, "", `/?side=${side}`);
      const app = nyttAppBrett();
      await visInnlogging();
      // Produkt og sikkerhet sier det kunden har i dag (eier 27/12), ikke
      // kontrollaget: hver side har sin egen overskrift, og ingen av dem
      // snakker om en agent.
      if (side !== "innlogging") {
        assert.equal(app.querySelector("h1").textContent, t(side === "produkt"
          ? "site.problem_tittel" : "site.security.tittel"), side);
        assert.ok(!/agent/i.test(app.querySelector("main, #app")?.textContent
          .split(t("site.katalog"))[0] || ""), `«${side}» snakker om en agent`);
      }
      const brudd = await alvorligeBrudd(app);
      assert.equal(brudd.length, 0,
        `axe på «${side}»: ${beskrivBrudd(brudd)}`);
    }
  } finally {
    window.history.replaceState({}, "", "/");
  }
});

// ---------------------------------------------------------------------------
// Leverandørvalget. Eier: «så vi kan begge deler, google account og
// microsof 365», og etter en test på live-siden: «fortsatt kun google».
//
// Grunnen var målt: `DISPONIT_UI_PROVIDER` bar ÉN id, og flaten rendret én
// knapp. Nå bærer den en liste.
// ---------------------------------------------------------------------------

async function _innloggingMed(oppsett) {
  const gammel = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const sti = url.split("?")[0];
    if (sti === "/ui/oppsett.json") {
      return { ok: true, status: 200, json: async () => oppsett };
    }
    const locale = sti.match(/^\/ui\/locale\/(nb|en)$/);
    if (locale) {
      return { ok: true, status: 200, json: async () => LOCALER[locale[1]] };
    }
    return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
  };
  try {
    // `nyttAppBrett`, ikke `nyttBrett`: `visInnlogging` tegner inn i `#app`,
    // og uten elementet kastet `sett` på null. Speiler de andre
    // landing-testene i denne fila.
    const app = nyttAppBrett();
    window.history.replaceState({}, "", "/?side=innlogging");   // `lesSide` leser `side=`, ikke `visning=`
    await visInnlogging();
    return app;
  } finally {
    globalThis.fetch = gammel;
  }
}

const _providerFelt = (app) =>
  [...app.querySelectorAll('input[name="provider_id"]')].map((i) => i.value);

test("Innlogging: to leverandører gir to knapper, hver med sitt navn",
  async () => {
    const app = await _innloggingMed(
      { providere: ["google", "microsoft"], miljo: "produksjon" });
    const felt = _providerFelt(app);
    assert.ok(felt.includes("google") && felt.includes("microsoft"),
      `bare disse leverandørene ble rendret: ${[...new Set(felt)].join(", ")}`);
    const tekst = app.textContent;
    // Navnet kommer fra locale, ikke fra id-en.
    assert.ok(tekst.includes(t("site.login.provider.microsoft")),
      "Microsoft-knappen mangler leverandørnavnet");
    assert.ok(tekst.includes(t("site.login.provider.google")),
      "Google-knappen mangler leverandørnavnet");
  });

test("Innlogging: ÉN leverandør er uendret — ingen navn, én knapp",
  async () => {
    // REGRESJONSVERNET. Prod har i dag bare Google, og den veien skal se
    // nøyaktig ut som før: «Åpne kundeflate», ikke «Åpne kundeflate med
    // Google». Navnet hører til der det faktisk er et VALG.
    const app = await _innloggingMed(
      { providere: ["google"], miljo: "produksjon" });
    assert.deepEqual([...new Set(_providerFelt(app))], ["google"]);
    assert.ok(app.textContent.includes(t("site.login.kunde_knapp")),
      "kundeknappen mangler");
    assert.ok(!app.textContent.includes(
      t("site.login.med_provider").replace("{knapp}", t("site.login.kunde_knapp"))
        .replace("{leverandor}", t("site.login.provider.google"))),
      "én leverandør skal ikke navngis — det er ikke et valg");
  });

test("Innlogging: en eldre server med bare provider_id virker fortsatt",
  async () => {
    // Kontraktvernet. Deployen og koden ruller ikke i samme sekund; en flate
    // som krevde det nye feltet ville vært død i vinduet mellom dem.
    const app = await _innloggingMed({ provider_id: "google", miljo: "staging" });
    assert.deepEqual([...new Set(_providerFelt(app))], ["google"]);
  });

test("Innlogging: uten leverandør sier flaten fra, den poster ikke tomt",
  async () => {
    const app = await _innloggingMed({ providere: [], miljo: "staging" });
    assert.equal(_providerFelt(app).length, 0,
      "flaten rendret et skjema uten leverandør");
    assert.ok(app.textContent.includes(t("ui.logg_inn_utilgjengelig")),
      "flaten sa ikke fra at innlogging mangler");
  });

test("Innlogging: leverandørvalget er axe-rent", async () => {
  const app = await _innloggingMed(
    { providere: ["google", "microsoft"], miljo: "produksjon" });
  const brudd = await alvorligeBrudd(app);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

// ---------------------------------------------------------------------
// Invitasjonslenken for den som IKKE er logget inn (eiers funn 20.11.2026)
// ---------------------------------------------------------------------
test("Invitasjonslenke uten økt: siden sier at hun er invitert, og returstien bærer invitasjonen", async () => {
  const { lesInvitasjonslenke } = await import("../static/js/innlogging.js");
  assert.equal(lesInvitasjonslenke("?visning=blimed&t=acme"), null);
  assert.equal(lesInvitasjonslenke("?visning=oversikt&t=acme&k=x"), null);
  assert.deepEqual(lesInvitasjonslenke("?visning=blimed&t=acme&k=a%2Bb"),
    { tenant: "acme", token: "a+b" });

  const forrige = window.location.href;
  // Egen fetch: tidligere tester i fila bytter den globale, og uten en
  // leverandør tegner kortet en feiltilstand i stedet for innloggingen.
  const forrigeFetch = globalThis.fetch;
  globalThis.fetch = async (url) => (url.split("?")[0] === "/ui/oppsett.json"
    ? { ok: true, status: 200,
        json: async () => ({ provider_id: "google", providere: ["google"] }) }
    : { ok: false, status: 404, json: async () => ({ feil: "x" }) });
  window.history.replaceState(null, "", "/?visning=blimed&t=acme&k=a%2Bb/c");
  const app = nyttAppBrett();
  try {
    await visInnlogging();
    await vent(() => app.querySelector('input[name="retursti"]'));
    const tekst = app.textContent;
    // Hun ser invitasjonen — ikke forsiden.
    assert.ok(tekst.includes(
      t("site.invitasjon.tittel").replace("{firma}", "acme")));
    assert.equal(app.querySelectorAll("h1").length, 1);
    const retur = app.querySelector('input[name="retursti"]').value;
    const q = new URLSearchParams(retur.split("?")[1]);
    // MUTASJONEN SOM DREPER DENNE: la returstien være `/?visning=blimed`
    // uten `t` og `k` — da lander hun på en tom flate etter innlogging.
    assert.equal(retur.split("?")[0], "/");
    assert.equal(q.get("visning"), "blimed");
    assert.equal(q.get("t"), "acme");
    assert.equal(q.get("k"), "a+b/c");
    // Returstien må overleve serverens `trygg_retursti`: lokal sti, ingen
    // backslash, ingen kontrolltegn.
    assert.ok(!/[\\\x00-\x1f]/.test(retur) && !retur.startsWith("//"));
    const brudd = await alvorligeBrudd(app, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  } finally {
    globalThis.fetch = forrigeFetch;
    window.history.replaceState(null, "", forrige);
  }
});


// --- 227 (ADR-010): fire øyne er firmaets valg ------------------------------
function medRegel(regel, post) {
  const ekte = globalThis.fetch;
  const kall = [];
  globalThis.fetch = async (url, opts = {}) => {
    const sti = String(url).split("?")[0];
    if (sti === "/v1/firma/godkjenningsregel") {
      if (opts.method === "POST") {
        kall.push(JSON.parse(opts.body));
        return { ok: true, status: 200, json: async () => post };
      }
      return { ok: true, status: 200, json: async () => regel };
    }
    return ekte(url, opts);
  };
  return { kall, rydd: () => { globalThis.fetch = ekte; } };
}

async function ventPaa(pred, n = 200) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}

test("Godkjenningsregel: kortet sier hva som gjelder og tilbyr endringen",
  async () => {
    const forvalter = { scopes: ["policy:read", "policy:activate"] };
    // ÉN PERSON gjelder: da kan det strammes av én alene.
    let r = medRegel({ uavhengig_godkjenning: false, forslag_om_en: false,
                       forslag_er_mitt: false },
                     { uavhengig_godkjenning: true, forslag_om_en: false,
                       forslag_er_mitt: false, utfall: "satt" });
    try {
      const kort = godkjenningsregelDel(forvalter);
      document.body.append(kort);
      await ventPaa(() => kort.querySelector("button"));
      assert.ok(kort.textContent.includes(t("ui.gkregel.en")));
      const knapp = kort.querySelector("button");
      assert.equal(knapp.textContent, t("ui.gkregel.krev_to"));
      knapp.click();
      await ventPaa(() => r.kall.length === 1
        && kort.textContent.includes(t("ui.gkregel.to")));
      assert.deepEqual(r.kall, [{ uavhengig_godkjenning: true }]);
      assert.ok(kort.textContent.includes(t("ui.gkregel.utfall.satt")));
      kort.remove();
    } finally { r.rydd(); }

    // TO PERSONER gjelder: å gå til én er et FORSLAG, og det sies.
    r = medRegel({ uavhengig_godkjenning: true, forslag_om_en: false,
                   forslag_er_mitt: false },
                 { uavhengig_godkjenning: true, forslag_om_en: true,
                   forslag_er_mitt: true, utfall: "foreslatt" });
    try {
      const kort = godkjenningsregelDel(forvalter);
      document.body.append(kort);
      await ventPaa(() => kort.querySelector("button"));
      assert.ok(kort.textContent.includes(t("ui.gkregel.en_hjelp")));
      kort.querySelector("button").click();
      await ventPaa(() => kort.textContent.includes(
        t("ui.gkregel.mitt_forslag")));
      assert.deepEqual(r.kall, [{ uavhengig_godkjenning: false }]);
      // Den som foreslo, kan trekke — ikke bekrefte.
      assert.deepEqual([...kort.querySelectorAll("button")]
        .map((b) => b.textContent), [t("ui.gkregel.trekk")]);
      kort.remove();
    } finally { r.rydd(); }

    // EN KOLLEGAS FORSLAG: bekreft eller avslå.
    r = medRegel({ uavhengig_godkjenning: true, forslag_om_en: true,
                   forslag_er_mitt: false }, {});
    try {
      const kort = godkjenningsregelDel(forvalter);
      document.body.append(kort);
      await ventPaa(() => kort.querySelectorAll("button").length === 2);
      assert.ok(kort.textContent.includes(t("ui.gkregel.andres_forslag")));
      assert.deepEqual([...kort.querySelectorAll("button")]
        .map((b) => b.textContent),
        [t("ui.gkregel.bekreft"), t("ui.gkregel.avslaa")]);
      const brudd = await alvorligeBrudd(kort);
      assert.equal(brudd.length, 0, beskrivBrudd(brudd));
      kort.remove();
    } finally { r.rydd(); }

    // EN LESER ser regelen, men får ingen knapper; uten lesescope: ingenting.
    r = medRegel({ uavhengig_godkjenning: true, forslag_om_en: false,
                   forslag_er_mitt: false }, {});
    try {
      const kort = godkjenningsregelDel({ scopes: ["policy:read"] });
      document.body.append(kort);
      await ventPaa(() => kort.textContent.includes(t("ui.gkregel.to")));
      assert.equal(kort.querySelectorAll("button").length, 0);
      kort.remove();
      assert.equal(godkjenningsregelDel({ scopes: [] }).hidden, true);
    } finally { r.rydd(); }
  });

// 246: REGISTRERINGEN ÅPNES AV EIEREN, I PLATTFORMADMIN.
//
// MUTASJONER SOM DREPER DENNE: les bryteren som «sann hvis feltet finnes»
// (strengen "false" åpner), behold konstanten (serverens svar ignoreres),
// la et åpent svar henge igjen til neste forside (stengingen virker ikke).
test("Landing: registreringen følger eierens bryter, og er stengt ellers",
  async () => {
    const ekteFetch = globalThis.fetch;
    const med = (svar) => {
      globalThis.fetch = async (url) => {
        if (url.split("?")[0] === "/v1/registrering/valg") {
          return { ok: true, status: 200, json: async () => svar };
        }
        return ekteFetch(url);
      };
    };
    const primar = (app) => app.querySelector(".site-home-handlinger .primar");
    try {
      med({ prove_dogn: 30, bransjer: ["tjenestebedrift"],
            registrering_aapen: true });
      window.history.replaceState({}, "", "/");
      let app = nyttAppBrett();
      await visInnlogging();
      assert.equal(REGISTRERING_AAPEN, true);
      assert.match(primar(app).getAttribute("href"), /side=innlogging/,
        "primærhandlingen på en åpen forside går til registreringen");
      window.history.replaceState({}, "", "/?side=innlogging");
      app = nyttAppBrett();
      await visInnlogging();
      assert.ok(app.textContent.includes(t("site.login.ny_tittel_kort")),
        "registreringskortet mangler når registreringen er åpen");

      // Alt annet enn nøyaktig `true` er stengt — og stengingen virker
      // uten at siden lastes på nytt.
      for (const verdi of ["true", 1, null, false]) {
        med({ prove_dogn: 30, bransjer: [], registrering_aapen: verdi });
        window.history.replaceState({}, "", "/");
        app = nyttAppBrett();
        await visInnlogging();
        assert.equal(REGISTRERING_AAPEN, false, String(verdi));
        assert.doesNotMatch(primar(app).getAttribute("href"),
          /side=innlogging/);
      }
    } finally {
      globalThis.fetch = ekteFetch;
      window.history.replaceState({}, "", "/");
      nyttAppBrett();
      await visInnlogging();
    }
  });


test("Landing: nordlyset er pynt — skjult for skjermleser, og overskriften er hel", async () => {
  // EIER 2/1-2027: den offentlige flaten er en nattehimmel med nordlys.
  // Himmelen er ren pynt, og den lysende setningen er et `<span>` INNE i
  // overskriften: en skjermleser skal fortsatt lese én hel `<h1>`.
  window.history.replaceState(null, "", "/");
  await visInnlogging();
  const app = document.getElementById("app");
  const himmel = app.querySelector(".site-himmel");
  assert.ok(himmel, "himmelen mangler");
  assert.equal(himmel.getAttribute("aria-hidden"), "true");
  assert.equal(himmel.textContent, "");
  const h1 = app.querySelector("h1");
  assert.equal(h1.textContent, t("site.home.tittel"));
  const lys = h1.querySelector(".site-lys");
  assert.ok(lys, "den lysende setningen mangler");
  assert.ok(t("site.home.tittel").endsWith(lys.textContent));
  // Uten IntersectionObserver (som her) skjules ingenting: innholdet skal
  // aldri vente på en animasjon som ikke kan kjøre.
  assert.equal(app.querySelector('[data-rull="vent"]'), null);
});
