// M-6 PR-B: kildeflaten mot mocket API (jsdom + axe). Portene: lista
// er en tilgjengelig tabell (axe-ren, th scope, status som TEKST),
// forvaltningskontrollene finnes KUN med `epost:kilde:administrer`,
// «Koble til M365» navigerer til serverens authorize-URL (aldri en
// egenbygd), `m365_ikke_konfigurert` er en ÆRLIG melding på flaten,
// og deaktivering poster mot riktig rute og tegner om.
import test from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visEpost, settNavigasjonForTest, lesbarTekst, settOppfriskForTest }
  from "../static/js/flater/epost.js";

settI18nForTest(NB, "nb");

const KILDER = { kilder: [
  { kilde_id: "5e0a3f1e-0000-4000-8000-000000000001", leverandor: "m365",
    postboks: "post@acme.example", status: "aktiv",
    sist_hentet_ts: "2026-08-30T10:00:00+00:00",
    opprettet: "2026-08-01T09:00:00+00:00" },
  { kilde_id: "5e0a3f1e-0000-4000-8000-000000000002", leverandor: "m365",
    postboks: "faktura@acme.example", status: "deaktivert",
    sist_hentet_ts: null, opprettet: "2026-07-01T09:00:00+00:00" },
] };

let SVAR;              // sti -> svar (dict) | statuskode (tall)
const KALL = [];       // {url, metode, kropp, headers}
globalThis.fetch = async (url, opts = {}) => {
  KALL.push({ url, metode: opts.method || "GET",
    kropp: opts.body ? JSON.parse(opts.body) : null,
    headers: opts.headers || {} });
  const sti = url.split("?")[0];
  const oppf = SVAR[sti];
  if (!oppf) {
    return { ok: false, status: 404,
      json: async () => ({ feil: "ikke_funnet" }) };
  }
  if (typeof oppf === "number") {
    return { ok: false, status: oppf,
      json: async () => ({ feil: SVAR._feilkode || "x" }) };
  }
  return { ok: true, status: 200, json: async () => oppf };
};

function ctx(overstyr = {}) {
  // Flagget MÅ bo på det returnerte objektet, ikke på fabrikken: skrev
  // callbacken til `ctx._ua`, kunne 403-porten under aldri se et treff,
  // og «403 sender ikke til innlogging» var en tom påstand (CodeRabbit).
  const c = { sprak: "nb", scopes: ["epost:read"], tenant: "acme",
    _ua: false, ...overstyr };
  c.paaUautorisert = () => { c._ua = true; };
  return c;
}

async function vent(pred, n = 60) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}

// MELDINGEN ÅPNES I SKUFFEN (17/9): dialogen henger på document.body,
// ikke inne i lista. `nyttBrett()` tømmer body mellom flatene, så en
// skuff lekker aldri fra én test til den neste.
function skuff() { return document.querySelector(".dialog.skuff"); }
function skuffinnhold() {
  const d = skuff();
  return d && d.querySelector(".skjemaboks");
}

function nyHoved() {
  const brett = nyttBrett();
  const m = document.createElement("main");
  m.id = "hovedinnhold"; m.tabIndex = -1;
  brett.append(m);
  return m;
}

test("Epost: lesende økt ser tabellen, INGEN forvaltningskontroller, axe rent",
    async () => {
  SVAR = { "/v1/epost/kilder": KILDER };
  KALL.length = 0;
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelector("table"));
  assert.ok(h.textContent.includes("post@acme.example"));
  // Status er TEKST, ikke bare farge.
  assert.ok(h.textContent.includes(t("ui.epost.status.aktiv")));
  assert.ok(h.textContent.includes(t("ui.epost.status.deaktivert")));
  // Aldri hentet er en SETNING, aldri et tomt felt.
  assert.ok(h.textContent.includes(t("ui.epost.aldri_hentet")));
  // Lesende økt: verken koble-til-seksjon eller deaktiver-knapp.
  assert.equal(h.querySelector("section"), null);
  assert.equal(h.querySelector("button"), null);
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Epost: administrator får koble-til og deaktiver, axe rent", async () => {
  SVAR = { "/v1/epost/kilder": KILDER };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector("table"));
  assert.ok(h.querySelector("section h2"));
  assert.ok(h.querySelector("input[type=email]"));
  // Den aktive kilden har knapp; den deaktiverte har tekst i stedet for
  // en død kontroll (reaktivering = nytt samtykke, aldri en flipp).
  const knapper = [...h.querySelectorAll("tbody button")];
  assert.equal(knapper.length, 1);
  assert.ok(h.textContent.includes(t("ui.epost.deaktivert")));
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Epost: Koble til navigerer til SERVERENS authorize-URL med idem-nøkkel",
    async () => {
  SVAR = { "/v1/epost/kilder": KILDER,
    "/v1/epost/kilder/start":
      { autorisasjonsurl: "https://login.microsoftonline.example/authorize?x=1" } };
  KALL.length = 0;
  const h = nyHoved();
  const navigasjoner = [];
  // jsdoms Location er [Unforgeable] (assign kan ikke redefineres), så
  // navigasjonen fanges gjennom flatens eget snitt.
  settNavigasjonForTest((url) => navigasjoner.push(url));
  try {
    visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h.querySelector("input[type=email]"));
    h.querySelector("input[type=email]").value = "ny@acme.example";
    h.querySelector("section button").click();
    await vent(() => navigasjoner.length === 1);
    assert.deepEqual(navigasjoner,
      ["https://login.microsoftonline.example/authorize?x=1"]);
    // Feltet låses SAMMEN med knappen mens forespørselen er i lufta:
    // en redigering underveis ruller idempotensnøkkelen, og eier ville
    // blitt sendt av gårde for en annen boks enn den serveren fikk.
    assert.equal(h.querySelector("input[type=email]").disabled, true);
    const start = KALL.find((k) => k.url === "/v1/epost/kilder/start");
    assert.equal(start.metode, "POST");
    assert.equal(start.kropp.postboks, "ny@acme.example");
    assert.ok(start.headers["Idempotency-Key"],
      "skriveruten skal bære Idempotency-Key");
  } finally {
    settNavigasjonForTest((url) => { window.location.assign(url); });
  }
});

test("Epost: Gmail kobles til med GOOGLES INNLOGGING — adressen og én knapp",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [] },
    "/v1/epost/kilder/google/start":
      { autorisasjonsurl: "https://accounts.google.example/auth?x=1" } };
  KALL.length = 0;
  const h = nyHoved();
  const navigasjoner = [];
  settNavigasjonForTest((url) => navigasjoner.push(url));
  try {
    visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h.querySelector(".epost-gmail"));
    const g = h.querySelector(".epost-gmail");
    // Hovedveien er FØRSTE knapp, og app-passordet er foldet sammen.
    assert.equal(g.querySelector("button").id, "epost-gmail-google");
    assert.equal(g.querySelector("details").open, false);
    assert.ok(g.querySelector("details #epost-gmail-passord"));
    g.querySelector("#epost-gmail-google").click();
    assert.ok(g.textContent.includes(t("ui.epost.postboks_mangler")));
    assert.equal(navigasjoner.length, 0);
    g.querySelector("#epost-gmail-adresse").value = "felles@gmail.example";
    g.querySelector("#epost-gmail-google").click();
    await vent(() => navigasjoner.length === 1);
    assert.deepEqual(navigasjoner,
      ["https://accounts.google.example/auth?x=1"]);
    const kall = KALL.find((k) => k.url === "/v1/epost/kilder/google/start");
    assert.equal(kall.metode, "POST");
    assert.deepEqual(kall.kropp, { postboks: "felles@gmail.example" });
    assert.ok(kall.headers["Idempotency-Key"]);
    assert.equal(g.querySelector("#epost-gmail-adresse").disabled, true);
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  } finally {
    settNavigasjonForTest((url) => { window.location.assign(url); });
  }
});

test("Epost: er Google-innloggingen ikke satt opp, åpnes app-passordet",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [] },
    "/v1/epost/kilder/google/start": 503,
    _feilkode: "google_ikke_konfigurert" };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector(".epost-gmail"));
  const g = h.querySelector(".epost-gmail");
  g.querySelector("#epost-gmail-adresse").value = "felles@gmail.example";
  g.querySelector("#epost-gmail-google").click();
  await vent(() =>
    g.textContent.includes(t("ui.epost.gmail.feil.ikke_satt_opp")));
  assert.equal(g.querySelector("details").open, true);
  assert.equal(g.querySelector("#epost-gmail-google").disabled, false);
});

test("Epost: vanlig Gmail kobles til med APP-PASSORD, og passordet blir ikke stående",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [] },
    "/v1/epost/kilder/imap": { kilde_id: "k-1", leverandor: "imap",
      postboks: "felles@gmail.example", status: "aktiv" } };
  KALL.length = 0;
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector(".epost-gmail"));
  const g = h.querySelector(".epost-gmail");
  // Stegene står i klartekst: app-passordet lages hos Google, ikke her.
  assert.equal(g.querySelectorAll(".epost-gmail-steg li").length, 3);
  assert.ok(g.textContent.includes(t("ui.epost.gmail.passord_hjelp")));
  const pass = g.querySelector("#epost-gmail-passord");
  assert.equal(pass.getAttribute("type"), "password");
  assert.equal(pass.getAttribute("autocomplete"), "off");

  // Et vanlig passord stoppes FØR det sendes noe sted.
  g.querySelector("#epost-gmail-adresse").value = "felles@gmail.example";
  pass.value = "Sommer2026!";
  g.querySelector("#epost-gmail-app-knapp").click();
  assert.ok(g.textContent.includes(t("ui.epost.gmail.feil.format")));
  assert.ok(!KALL.some((k) => k.url === "/v1/epost/kilder/imap"));

  // Google viser app-passordet i fire grupper; mellomrommene tas bort.
  pass.value = "abcd efgh ijkl mnop";
  g.querySelector("#epost-gmail-app-knapp").click();
  await vent(() => KALL.some((k) => k.url === "/v1/epost/kilder/imap"));
  const kall = KALL.find((k) => k.url === "/v1/epost/kilder/imap");
  assert.equal(kall.metode, "POST");
  assert.deepEqual(kall.kropp, { postboks: "felles@gmail.example",
    passord: "abcdefghijklmnop", tjeneste: "gmail" });
  assert.ok(kall.headers["Idempotency-Key"]);
  // Passordet går i KROPPEN, aldri i adressen.
  assert.ok(!kall.url.includes("abcdefgh"));
  await vent(() => pass.value === "");
  assert.equal(pass.value, "", "passordet ble stående i feltet");
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Epost: Gmail som sier nei gir en melding som sier hva man gjør",
    async () => {
  for (const [kode, status, nokkel] of [
    ["imap_innlogging_avvist", 400, "ui.epost.gmail.feil.avvist"],
    ["imap_utilgjengelig", 502, "ui.epost.gmail.feil.nede"]]) {
    SVAR = { "/v1/epost/kilder": { kilder: [] },
      "/v1/epost/kilder/imap": status, _feilkode: kode };
    const h = nyHoved();
    visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h.querySelector(".epost-gmail"));
    const g = h.querySelector(".epost-gmail");
    g.querySelector("#epost-gmail-adresse").value = "felles@gmail.example";
    g.querySelector("#epost-gmail-passord").value = "abcdefghijklmnop";
    g.querySelector("#epost-gmail-app-knapp").click();
    await vent(() => g.textContent.includes(t(nokkel)));
    assert.ok(g.textContent.includes(t(nokkel)), kode);
    // Feltene låses opp igjen, så hun kan rette og prøve på nytt.
    assert.equal(g.querySelector("#epost-gmail-app-knapp").disabled, false);
  }
  // En leser får ikke tilkoblingen i det hele tatt.
  SVAR = { "/v1/epost/kilder": { kilder: [] } };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.textContent.length > 0);
  assert.equal(h.querySelector(".epost-gmail"), null);
});

test("Epost: m365_ikke_konfigurert er en ÆRLIG melding, ikke en generisk feil",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [] },
    "/v1/epost/kilder/start": 503, _feilkode: "m365_ikke_konfigurert" };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector("input[type=email]"));
  h.querySelector("input[type=email]").value = "ny@acme.example";
  h.querySelector("section button").click();
  await vent(() => h.textContent.includes(t("ui.epost.ikke_konfigurert")));
  assert.ok(h.textContent.includes(t("ui.epost.ikke_konfigurert")));
});

test("Epost: deaktiver krever bekreftelse, poster så mot riktig rute",
    async () => {
  SVAR = { "/v1/epost/kilder": KILDER,
    "/v1/epost/kilder/5e0a3f1e-0000-4000-8000-000000000001/deaktiver":
      { kilde_id: "5e0a3f1e-0000-4000-8000-000000000001",
        status: "deaktivert" } };
  KALL.length = 0;
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector("tbody button"));
  h.querySelector("tbody button").click();
  // Klikket alene deaktiverer INGENTING — enveishandlingen står bak
  // en bekreftelse som navngir postboksen.
  await vent(() => document.querySelector(".overlegg"));
  const dialog = document.querySelector(".overlegg");
  assert.ok(dialog.textContent.includes("post@acme.example"),
    "bekreftelsen må navngi postboksen den kobler fra");
  assert.equal(KALL.filter((k) => k.metode === "POST").length, 0,
    "deaktiveringen gikk uten bekreftelse");
  const bekreft = dialog.querySelector(".knapp.fare");
  bekreft.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  await vent(() => KALL.some((k) => k.metode === "POST"));
  const post = KALL.find((k) => k.metode === "POST");
  assert.equal(post.url,
    "/v1/epost/kilder/5e0a3f1e-0000-4000-8000-000000000001/deaktiver");
  // Omtegningen henter lista på nytt.
  await vent(() =>
    KALL.filter((k) => k.url === "/v1/epost/kilder").length >= 2);
  assert.ok(KALL.filter((k) => k.url === "/v1/epost/kilder").length >= 2);
});

test("Epost: tom liste viser tomtilstanden", async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [] } };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelector(".tom"));
  assert.ok(h.textContent.includes(t("ui.epost.tom")));
});

test("Epost: 403 → ingen-tilgang-tilstand på flaten (aldri innlogging)",
    async () => {
  SVAR = { "/v1/epost/kilder": 403 };
  const h = nyHoved();
  const c = ctx();
  visEpost(h, c);
  await vent(() => h.querySelector(".tilstand"));
  assert.ok(h.querySelector(".tilstand"));
  assert.equal(c._ua, false, "403 skal ikke sende til innlogging");
  // Motprøven, ellers måler assertionen over ingenting: en 401 SKAL
  // treffe `paaUautorisert` — det er det som skiller «mangler tilgang»
  // fra «er ikke logget inn».
  SVAR = { "/v1/epost/kilder": 401 };
  const h2 = nyHoved();
  const c2 = ctx();
  visEpost(h2, c2);
  await vent(() => c2._ua === true);
  assert.equal(c2._ua, true, "401 skal sende til innlogging");
});

// ---------------------------------------------------------------------------
// M-6 PR-D a: meldingene innhenteren la i registeret — lesende.
// ---------------------------------------------------------------------------
const K1 = KILDER.kilder[0].kilde_id;
const M1 = "7a1b2c3d-0000-4000-8000-000000000011";
const MELDINGER = { meldinger: [
  { melding_id: M1, kilde_id: K1, mottatt_ts: "2026-09-10T12:00:00+00:00",
    retning: "inn", har_vedlegg: true, trad_id: "c-1",
    slettes_ts: "2026-12-09T12:00:00+00:00", reapet: false,
    fra: "per@nordvik.example", fra_navn: "Per Nordvik",
    emne: "Befaring elbillader", forhandsvisning: "Hei, kan dere komme" },
  { melding_id: "7a1b2c3d-0000-4000-8000-000000000012", kilde_id: K1,
    mottatt_ts: "2026-06-01T08:00:00+00:00", retning: "inn", har_vedlegg: false,
    trad_id: null, slettes_ts: "2026-08-30T08:00:00+00:00", reapet: true,
    slettet_ts: "2026-08-30T08:00:01+00:00", slettet_for_fristen: false,
    fra: null, fra_navn: null, emne: null, forhandsvisning: null },
  { melding_id: "7a1b2c3d-0000-4000-8000-000000000013", kilde_id: K1,
    mottatt_ts: "2026-09-09T08:00:00+00:00", retning: "inn", har_vedlegg: false,
    trad_id: null, slettes_ts: "2026-12-08T08:00:00+00:00", reapet: true,
    slettet_ts: "2026-09-10T14:36:52+00:00", slettet_for_fristen: true,
    fra: null, fra_navn: null, emne: null, forhandsvisning: null },
], vist: 3, avkortet: true };
const MELDING = { ...MELDINGER.meldinger[0], til: ["post@acme.example"],
  kropp: "Hei, kan dere komme på befaring neste uke?\nHilsen Per", kropp_type: "text" };

test("Epost: meldingene vises per aktiv kilde — avsender, emne, slettefrist, reapet som reapet, ingen svar-knapp", async () => {
  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING };
  KALL.length = 0;
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelectorAll("table").length >= 2);
  const tekst = h.textContent;
  assert.ok(tekst.includes("Befaring elbillader"));
  // LISTA VISER NAVNET, ikke «Navn <adresse>» (eiers merknad 11/9:
  // dashbordet var ikke brukervennlig). Adressen står i den ÅPNEDE
  // meldingen, og porten måler at den ikke er BORTE — bare flyttet.
  assert.ok(tekst.includes("Per Nordvik"));
  const listetabell = h.querySelectorAll("table")[1];
  assert.ok(!listetabell.textContent.includes("<per@nordvik.example>"),
    "adressen står fortsatt i lista");
  // EMNET ER RADENS NAVN, altså det man leter etter — ikke tidspunktet.
  // PÅ MOBIL BLIR RADENE KORT (komponenter.css): begge tabellene bærer
  // klassen, og cellene bærer ledeteksten som da står foran verdien.
  for (const tab of h.querySelectorAll("table")) {
    assert.ok(tab.classList.contains("tabell-som-kort"), tab.className);
  }
  assert.deepEqual([...listetabell.querySelectorAll("tbody tr")][0]
    ? [...listetabell.querySelector("tbody tr").querySelectorAll(
      "td[data-ledetekst]")].map((c) => c.dataset.ledetekst)
    : [], [t("ui.epost.meldinger.kolonne.fra"),
    t("ui.epost.meldinger.kolonne.mottatt")]);
  // «Åpne» er hovedvalget og ser slik ut; den sto ustilet.
  assert.ok(listetabell.querySelector("tbody button").classList
    .contains("primar"));
  const forsteRad = listetabell.querySelector("tbody th");
  assert.ok(forsteRad.textContent.includes("Befaring elbillader"),
    forsteRad.textContent);
  // Slettede står IKKE i lista — de er spor, ikke innboks.
  assert.ok(!tekst.includes(t("ui.epost.meldinger.slettet_av_fristen"))
    || h.querySelector("details"), "slettede skal ligge sammenklappet");
  assert.ok(tekst.includes(t("ui.epost.meldinger.slettede_vis").replace("{n}", "2")));
  assert.ok(tekst.includes(t("ui.epost.meldinger.avkortet")));
  assert.ok(tekst.includes(t("ui.epost.meldinger.vedlegg")));
  // Én meldingsliste: den deaktiverte kilden hentes ikke.
  assert.equal(KALL.filter((k) => k.url.startsWith("/v1/epost/meldinger?")).length, 1);
  assert.ok(KALL.some((k) => k.url === `/v1/epost/meldinger?kilde=${K1}`));
  for (const b of h.querySelectorAll("button")) {
    assert.ok(!/svar|send|videresend|slett/i.test(b.textContent), b.textContent);
  }
  // Bare den levende meldingen har handlinger, og de står SIDE VED SIDE.
  const knapper = [...h.querySelectorAll("table")[1].querySelectorAll("button")];
  assert.equal(knapper.length, 1, "slettede meldinger har ingen handlinger");
  assert.ok(knapper[0].closest(".knapperad"), "handlingene står ikke i én rad");
  knapper[0].click();
  await vent(() => skuff() && skuff().querySelector(".epost-kropp"));
  assert.ok(skuffinnhold().textContent.includes("Hilsen Per"));
  assert.ok(h.textContent.includes("post@acme.example"));
  // ...og adressen er der, i meldingen.
  assert.ok(skuffinnhold().textContent
    .includes("per@nordvik.example"), "adressen forsvant helt");
  // Skuffen måles som eget fragment: `alvorligeBrudd` flytter noden til
  // et rent brett, og body kan ikke flyttes inn i seg selv.
  const brudd = await alvorligeBrudd(skuff(), { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Epost: ingen meldinger ennå sies, og en meldingsliste som feiler stopper ikke kildetabellen", async () => {
  SVAR = { "/v1/epost/kilder": KILDER,
           "/v1/epost/meldinger": { meldinger: [], vist: 0, avkortet: false } };
  let h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.textContent.includes(t("ui.epost.meldinger.ingen")));
  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": 500 };
  h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelector("[role=alert]"));
  assert.ok(h.querySelectorAll("table").length >= 1);
  assert.ok(h.textContent.includes(t("ui.epost.meldinger.feilet").replace("{postboks}", "post@acme.example")));
});

test("Epost: en administrator kan slette en hentet melding — bak bekreftelse, og en leser kan ikke", async () => {
  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING,
           [`/v1/epost/meldinger/${M1}/slett`]: { melding_id: M1, slettet: true, ny: true } };
  // Leser: ingen slett-knapp i det hele tatt.
  let h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelectorAll("table").length >= 2);
  assert.ok(![...h.querySelectorAll("button")].some(
    (b) => b.textContent === t("ui.epost.meldinger.slett")));
  // Administrator: knappen finnes, men bare på meldinger som ikke er slettet.
  h = nyHoved();
  KALL.length = 0;
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  const slettknapper = [...h.querySelectorAll("button")].filter(
    (b) => b.textContent === t("ui.epost.meldinger.slett"));
  assert.equal(slettknapper.length, 1, "reapet melding skal ikke ha slett-knapp");
  slettknapper[0].click();
  await vent(() => document.querySelector("[role=alertdialog]"));
  const dialog = document.querySelector("[role=alertdialog]");
  assert.ok(dialog.textContent.includes(t("ui.epost.meldinger.slett_tekst")));
  const bekreft = [...dialog.querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.meldinger.slett"));
  bekreft.click();
  await vent(() => KALL.some((k) => k.url === `/v1/epost/meldinger/${M1}/slett`));
  const kall = KALL.find((k) => k.url === `/v1/epost/meldinger/${M1}/slett`);
  assert.equal(kall.metode, "POST");
  assert.ok(kall.headers["Idempotency-Key"] || kall.headers["idempotency-key"]);
});

test("Epost: slettede meldinger er spor — sammenklappet, og teksten sier HVEM som slettet", async () => {
  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelector("details"));
  const detaljer = h.querySelector("details");
  // Sammenklappet: teksten om de slettede står ikke i veien for innboksen.
  assert.equal(detaljer.open, false);
  assert.ok(detaljer.textContent.includes(
    t("ui.epost.meldinger.slettet_av_menneske")), "manuell sletting sies ikke");
  assert.ok(detaljer.textContent.includes(
    t("ui.epost.meldinger.slettet_av_fristen")), "fristen sies ikke");
  // Lista over selve meldingene har bare den levende.
  const rader = [...h.querySelectorAll("table")[1].querySelectorAll("tbody tr")];
  assert.equal(rader.length, 1);
  assert.ok(rader[0].textContent.includes("Befaring elbillader"));
});

test("Epost: meldingen åpnes i skuffen til høyre, med emnet som tittel", async () => {
  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelectorAll("table").length >= 2);
  // INGEN SKUFF FØR MAN ÅPNER: lista er hele siden til man ber om en
  // melding (mutasjonen som dreper denne: åpne skuffen ved lasting).
  assert.equal(skuff(), null, "skuffen sto åpen uten at noen åpnet en melding");
  const liste = h.querySelectorAll("table")[1].closest("section");
  assert.equal(liste.querySelector(".skjemaboks"), null,
    "meldingen tegnes fortsatt inne i lista");
  const apner = liste.querySelector("tbody button");
  apner.focus();                       // som en ekte bruker: fokus følger klikket
  apner.click();
  await vent(() => skuff());
  assert.ok(skuffinnhold().textContent.includes("Hilsen Per"));
  // Emnet er skuffens tittel — man ser hva man leser, uten å lete.
  assert.ok(skuff().querySelector(".dialog-tittel").textContent
    .includes("Befaring elbillader"), "emnet er ikke skuffens tittel");
  // Lista står igjen under skuffen, uendret.
  assert.ok(liste.querySelector("tbody button"), "lista forsvant");
  // ESC lukker, og fokus går tilbake til knappen som åpnet.
  document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape" }));
  await vent(() => !skuff());
  assert.equal(document.activeElement, apner,
    "fokus kom ikke tilbake til knappen som åpnet");
});

test("Epost: lesevisningen fjerner adressestøyen, og originalen ligger bak en bryter", async () => {
  // Nøyaktig formen Graph gir for en HTML-post konvertert til tekst.
  const raa = [
    "Vis i nettleseren <https://t.emailnotifications.microsoft.com/r/?id=h1a1c44bc7>",
    "",
    "[https://cdn-dynmedia-1.microsoft.com/is/image/microsoftcorp/M365?fmt=png-alpha]",
    "",
    "[En smarttelefon som viser et OneDrive-fotogalleri.] <https://t.emailnotifications.microsoft.com/r/?id=h1a1c44bc41>",
    "",
    "",
    "",
    "Din OneDrive er klar",
    "Les mer <https://onedrive.live.com/>",
    "https://kun-en-adresse.example/spor",
  ].join("\n");
  const ren = lesbarTekst(raa);
  assert.ok(!ren.includes("https://"), ren);
  assert.ok(ren.includes("Din OneDrive er klar"));
  assert.ok(ren.includes("Les mer"));
  assert.ok(!/\n{3,}/.test(ren), "tomme linjer ble ikke kollapset");
  // En ren tekstpost røres ikke.
  const enkel = "Hei, kan dere komme på befaring?\nHilsen Per";
  assert.equal(lesbarTekst(enkel), enkel);

  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: { ...MELDING, kropp: raa } };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelectorAll("table").length >= 2);
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => skuff() && skuff().querySelector(".epost-kropp"));
  const panel = skuffinnhold();
  assert.ok(panel.querySelector(".epost-kropp").textContent
    .includes("Din OneDrive er klar"));
  assert.ok(!panel.querySelector(".epost-kropp").textContent.includes("https://"));
  // Originalen er ikke borte — bryteren VEKSLER til den, og tilbake.
  // Én tekst på skjermen om gangen (eiers merknad: «da blir det duplikat
  // visning»).
  assert.equal(panel.querySelectorAll(".epost-kropp").length, 1);
  const bytt = [...panel.querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.meldinger.vis_raa"));
  assert.ok(bytt, "bryteren mangler");
  assert.equal(bytt.getAttribute("aria-pressed"), "false");
  bytt.click();
  assert.equal(panel.querySelectorAll(".epost-kropp").length, 1);
  assert.ok(panel.querySelector(".epost-kropp").textContent.includes("https://"));
  assert.equal(bytt.textContent, t("ui.epost.meldinger.vis_lesbar"));
  assert.equal(bytt.getAttribute("aria-pressed"), "true");
  bytt.click();
  assert.ok(!panel.querySelector(".epost-kropp").textContent.includes("https://"));
  assert.equal(bytt.textContent, t("ui.epost.meldinger.vis_raa"));
});

test("Epost: et svar som lander etter at en ANNEN melding er åpnet, tegner ingenting", async () => {
  // Skuffen kan lukkes og en annen melding åpnes mens lagringen er i
  // lufta. Da skal verken svaret eller feilen fra det forrige valget
  // røre skjermen (CodeRabbit). MUTASJONEN SOM DREPER DENNE: dropp
  // generasjonssjekken i `paaEndring`/`hentDetalj`.
  const M2 = "7a1b2c3d-0000-4000-8000-000000000099";
  // TO LEVENDE meldinger: den andre i basisfikstursettet er reapet og
  // står derfor ikke i lista.
  const TO_LEVENDE = { ...MELDINGER, meldinger: [
    MELDINGER.meldinger[0],
    { ...MELDINGER.meldinger[0], melding_id: M2, emne: "Faktura 1002",
      trad_id: "c-2", har_vedlegg: false }] };
  let slippLagring = null;
  const treg = new Promise((r) => { slippLagring = r; });
  SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
           "/v1/epost/meldinger": TO_LEVENDE,
           [`/v1/epost/meldinger/${M1}`]: { ...MELDING, utkast: [] },
           [`/v1/epost/meldinger/${M2}`]: { ...MELDING, melding_id: M2,
             emne: "Faktura 1002", kropp: "Hei, dette er den andre." },
           [`/v1/epost/meldinger/${M1}/svarutkast`]: treg.then(
             () => ({ utkast_id: "u-9", status: "foreslatt" })) };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  const knapper = [...h.querySelectorAll("table")[1].querySelectorAll("tbody button")];
  knapper[0].click();
  await vent(() => skuffinnhold() && skuffinnhold().querySelector("textarea"));
  skuffinnhold().querySelector("textarea").value = "Svar på den første.";
  [...skuffinnhold().querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.svar.lagre")).click();
  // Lukk skuffen og åpne den ANDRE meldingen mens lagringen henger.
  document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape" }));
  await vent(() => !skuff());
  knapper[1].click();
  await vent(() => skuffinnhold()
    && skuffinnhold().textContent.includes("den andre"));
  slippLagring();
  await new Promise((r) => setTimeout(r, 20));
  assert.ok(skuffinnhold().textContent.includes("den andre"),
    "det gamle svaret overskrev den nye meldingen");
  assert.equal(document.querySelectorAll(".dialog.skuff").length, 1);
});

test("Epost: med to aktive kilder deler listene ÉN skuff", async () => {
  const K2 = "5e0a3f1e-0000-4000-8000-000000000003";
  const TO = { kilder: [KILDER.kilder[0],
    { kilde_id: K2, leverandor: "m365", postboks: "salg@acme.example",
      status: "aktiv", sist_hentet_ts: "2026-09-10T10:00:00+00:00",
      opprettet: "2026-08-02T09:00:00+00:00" }] };
  SVAR = { "/v1/epost/kilder": TO, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => [...h.querySelectorAll("section")].filter(
    (s) => s.querySelector("tbody button")).length >= 2);
  const seksjoner = [...h.querySelectorAll("section")].filter(
    (s) => s.querySelector("tbody button"));
  assert.equal(seksjoner.length, 2, "begge kildene skal ha en liste");
  // ÉN MELDING OM GANGEN, uansett hvor mange postbokser som listes:
  // skuffen er flatens, ikke listas. (Det gamle panelet lå inne i hver
  // liste og måtte derfor finnes i to eksemplarer.)
  assert.equal(h.querySelectorAll(".skjemaboks").length, 0);
  seksjoner[0].querySelector("tbody button").click();
  await vent(() => skuff());
  assert.ok(skuffinnhold().textContent.includes("Hilsen Per"));
  assert.equal(document.querySelectorAll(".dialog.skuff").length, 1,
    "to skuffer åpne samtidig");
});

test("Epost: en postboks uten sendetilgang sier det FØR noen skriver et svar", async () => {
  const utenSend = { kilder: [{ ...KILDER.kilder[0], kan_svare: false },
                              KILDER.kilder[1]] };
  SVAR = { "/v1/epost/kilder": utenSend, "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING };
  const varselet = t("ui.epost.kilde.mangler_sendetilgang")
    .replace("{postboks}", "post@acme.example");
  let h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.textContent.includes(varselet));
  // Den deaktiverte kilden får ingen slik oppfordring — den skal ikke
  // kobles til igjen for å svare, den er avviklet.
  const varsler = [...h.querySelectorAll("[role=status]")].filter(
    (n) => n.textContent.includes(t("ui.epost.kilde.mangler_sendetilgang")
      .split("{postboks}")[1].slice(0, 30)));
  assert.equal(varsler.length, 1);
  // Med sendetilgang står det ingenting.
  SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
           "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: MELDING };
  h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelectorAll("table").length >= 2);
  assert.ok(!h.textContent.includes(
    t("ui.epost.kilde.mangler_sendetilgang").split("{postboks}")[1].slice(0, 30)));
});

// ---------------------------------------------------------------------------
// Svarutkastet (179): mennesket skriver og godkjenner, flaten sender ikke.
// ---------------------------------------------------------------------------

test("Epost: et svar skrives som utkast og sendes — men flaten snakker aldri med Microsoft", async () => {
  const medUtkast = { ...MELDING, utkast: [
    { utkast_id: "u-1", status: "foreslatt", opprettet: "2026-09-10T12:00:00+00:00",
      avgjort_ts: null, avgjort_av: null, tekst: "Vi kommer torsdag.", slettet: false }] };
  SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
           "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: medUtkast,
           [`/v1/epost/meldinger/${M1}/svarutkast`]: { utkast_id: "u-2", status: "foreslatt" },
           "/v1/epost/utkast/u-1/send": { utkast_id: "u-1", status: "sendes" },
           "/v1/epost/utkast/u-1/dom": { utkast_id: "u-1", status: "forkastet" } };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => document.querySelector(".dialog.skuff textarea"));
  const panel = skuffinnhold();
  assert.ok(panel.textContent.includes("Vi kommer torsdag."));
  assert.ok(panel.textContent.includes(t("ui.epost.svar.status.foreslatt")));
  // SEND går til send-ruten. Flaten sender ikke selv: den setter
  // utkastet i kø hos bakgrunnsprosessen, som har nøkkelen.
  KALL.length = 0;
  [...panel.querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.svar.knapp.send")).click();
  await vent(() => KALL.some((k) => k.url === "/v1/epost/utkast/u-1/send"));
  assert.equal(KALL.find((k) => k.url === "/v1/epost/utkast/u-1/send").metode,
               "POST");
  // Ventetiden står i skjemaet, så ingen tror det gikk ut i samme sekund.
  assert.ok(panel.textContent.includes(t("ui.epost.svar.ventetid")));
  // Etter sendingen tegnes meldingen på nytt: raden sier «i kø», og
  // send-knappen er borte (CodeRabbit).
  SVAR[`/v1/epost/meldinger/${M1}`] = { ...medUtkast, utkast: [
    { ...medUtkast.utkast[0], status: "sendes",
      avgjort_ts: "2026-09-10T12:01:00+00:00", avgjort_av: "bruker:a" }] };
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => skuffinnhold() && skuffinnhold().textContent
    .includes(t("ui.epost.svar.i_koe")));
  // UTKASTET I KØ har ingen send-knapp. Målt i UTKASTLISTA, ikke i hele
  // panelet: skrivefeltet har nå sin egen «Send svaret» (ett klikk i
  // stedet for lagre-bla-send), og en assertion over hele panelet ville
  // blandet de to.
  const utkastlista = skuffinnhold().querySelector("ul");
  assert.ok(![...utkastlista.querySelectorAll("button")]
    .some((b) => b.textContent === t("ui.epost.svar.knapp.send")));

  // «LAGRE UTKAST» LAGRER BARE. Det er veien for et svar man vil skrive
  // ferdig senere.
  KALL.length = 0;
  const felt = skuffinnhold().querySelector("textarea");
  felt.value = "Takk for beskjeden.";
  [...skuffinnhold().querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.svar.lagre")).click();
  await vent(() => KALL.some((k) => k.url.endsWith("/svarutkast")));
  const kall = KALL.find((k) => k.url.endsWith("/svarutkast"));
  assert.equal(kall.metode, "POST");
  assert.equal(kall.kropp.tekst, "Takk for beskjeden.");
  assert.ok(!KALL.some((k) => k.url.endsWith("/send")),
    "«Lagre utkast» satte svaret i kø");
  // Send-knappen SKAL finnes (eiervedtak 10/9) — det som ikke skal
  // finnes, er en flate som snakker med Microsoft. Alle kall går til
  // vårt eget API.
  assert.ok(KALL.every((k) => k.url.startsWith("/v1/")),
    "flaten kalte noe utenfor plattformen");
  assert.ok(!KALL.some((k) => /graph\.microsoft|outlook\.office/i.test(k.url)));
});

test("Epost: uten sendetilgang finnes ikke svarfeltet, bare forklaringen", async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: false }] },
           "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: { ...MELDING, utkast: [] } };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => skuffinnhold() && skuffinnhold().textContent
    .includes(t("ui.epost.svar.uten_tilgang")));
  assert.equal(skuffinnhold().querySelector("textarea"), null);
});

test("Epost: et utkast i kø sier at det sendes innen fem minutter", async () => {
  const iKo = { ...MELDING, utkast: [
    { utkast_id: "u-3", status: "sendes", opprettet: "2026-09-10T12:00:00+00:00",
      avgjort_ts: "2026-09-10T12:01:00+00:00", avgjort_av: "bruker:a",
      tekst: "Vi kommer torsdag.", slettet: false, sendt_ts: null,
      feilgrunn: null }] };
  SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
           "/v1/epost/meldinger": MELDINGER,
           [`/v1/epost/meldinger/${M1}`]: iKo };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => skuffinnhold() && skuffinnhold().textContent
    .includes(t("ui.epost.svar.i_koe")));
  const panel = skuffinnhold();
  // Et utkast som alt er i kø, har ingen send-knapp igjen — målt i
  // UTKASTLISTA. Skrivefeltet under har sin egen «Send svaret», og den
  // skal finnes: man kan skrive et svar til selv om et annet ligger i kø.
  const utkastlista = panel.querySelector("ul");
  assert.ok(![...utkastlista.querySelectorAll("button")].some(
    (b) => b.textContent === t("ui.epost.svar.knapp.send")));
  // ...og ventetiden står ÉN gang, ikke som to avsnitt.
  const ventetid = t("ui.epost.svar.ventetid");
  assert.equal(panel.textContent.split(ventetid).length - 1, 1);
});


// ---------------------------------------------------------------------------
// SVARVEIEN GATES AV SITT EGET SCOPE, ikke kildeforvaltningens.
// ---------------------------------------------------------------------------

test("Epost: svarkontrollene følger epost:utkast:behandle, ikke kildescopet", async () => {
  // FUNNET SOM GJORDE DENNE PORTEN NØDVENDIG (CodeRabbit): flaten gatet
  // hele svarseksjonen på `epost:kilde:administrer` mens alle tre
  // endepunktene bak den krever `epost:utkast:behandle`. To feil i hver
  // sin retning — en økt med utkastscopet så ingen svarkontroller den
  // hadde lov til å bruke, og en økt med bare forvaltningsscopet fikk
  // knapper som ga 403.
  //
  // Testen som skulle fanget det, var en FRAVÆRSTEST som gikk grønn på
  // søppel: den ba om utkastscopet og slo fast at send-knappen ikke
  // fantes — og den fantes ikke, men fordi HELE seksjonen manglet.
  // Derfor måles begge retninger her, og positivt først.
  const medUtkast = { ...MELDING, utkast: [
    { utkast_id: "u-1", status: "foreslatt",
      opprettet: "2026-09-10T12:00:00+00:00", avgjort_ts: null,
      avgjort_av: null, tekst: "Vi kommer torsdag.", slettet: false,
      sendt_ts: null, feilgrunn: null }] };
  const svar = () => ({
    "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
    "/v1/epost/meldinger": MELDINGER,
    [`/v1/epost/meldinger/${M1}`]: medUtkast });

  // MED utkastscopet: skrivefeltet og send-knappen finnes.
  SVAR = svar();
  let h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => skuffinnhold() && skuffinnhold().querySelector("textarea"));
  let panel = skuffinnhold();
  assert.ok([...panel.querySelectorAll("button")].some(
    (b) => b.textContent === t("ui.epost.svar.knapp.send")),
    "utkastscopet ga ingen send-knapp");

  // MED BARE kildescopet: ingen av delene — knappen ville gitt 403.
  SVAR = svar();
  h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelectorAll("table").length >= 2);
  h.querySelectorAll("table")[1].querySelector("tbody button").click();
  await vent(() => skuffinnhold() && skuffinnhold().textContent
    .includes("Vi kommer torsdag."));
  panel = skuffinnhold();
  assert.equal(panel.querySelector("textarea"), null,
    "kildescopet alene ga et svarfelt endepunktet ville nektet");
  assert.ok(![...panel.querySelectorAll("button")].some(
    (b) => b.textContent === t("ui.epost.svar.knapp.send")),
    "kildescopet alene ga en send-knapp endepunktet ville nektet");
});

// ---------------------------------------------------------------------------
// DASHBORDET (eiers merknad 11/9: «hele epost dashboardet er ikke
// brukervennlig»). Fire konkrete ting, målt.
// ---------------------------------------------------------------------------

test("Epost: skuffen legger seg over lista uten å flytte den", async () => {
  // Erstatter «panelet står over lista» (10/9): meldingen åpnes nå i
  // skuffen til høyre (eiers ønske 17/9), og lista skal stå UENDRET
  // under — ingen rader flyttes, ingen scrollejakt.
  const mange = { meldinger: Array.from({ length: 16 }, (_, i) => ({
    melding_id: `9e0a3f1e-0000-4000-8000-0000000000${String(i).padStart(2, "0")}`,
    fra: `kunde${i}@nordvik.example`, fra_navn: `Kunde ${i}`,
    emne: `Sak ${i}`, mottatt_ts: "2026-09-10T10:00:00+00:00",
    slettes_ts: "2026-12-09T10:00:00+00:00", har_vedlegg: false,
    reapet: false })), vist: 16, avkortet: false };
  SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": mange,
           [`/v1/epost/meldinger/${mange.meldinger[15].melding_id}`]: {
             ...MELDING, melding_id: mange.meldinger[15].melding_id,
             emne: "Sak 15" } };
  const h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelectorAll("tbody tr").length >= 16);
  const rader = () => h.querySelectorAll("tbody tr").length;
  const forFor = rader();
  [...h.querySelectorAll("tbody button")].at(-1).click();
  await vent(() => skuff());
  assert.equal(rader(), forFor, "lista endret seg da meldingen ble åpnet");
  assert.ok(skuffinnhold().textContent.includes("Hilsen Per"));
});

test("Epost: skrivefeltet sender i ETT klikk, og lagrer i ett annet",
  async () => {
    // FØR: skriv → «Lagre utkast» → bla ned til utkastlista → «Send
    // svaret». To trykk og en rulling for det man gjør hver gang.
    SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
             "/v1/epost/meldinger": MELDINGER,
             [`/v1/epost/meldinger/${M1}`]: { ...MELDING, utkast: [] },
             [`/v1/epost/meldinger/${M1}/svarutkast`]:
               { utkast_id: "u-9", status: "foreslatt" },
             "/v1/epost/utkast/u-9/send": { utkast_id: "u-9", status: "sendes" } };
    const h = nyHoved();
    visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
    await vent(() => h.querySelectorAll("table").length >= 2);
    h.querySelectorAll("table")[1].querySelector("tbody button").click();
    await vent(() => skuffinnhold() && skuffinnhold().querySelector("textarea"));
    const panel = skuffinnhold();
    panel.querySelector("textarea").value = "Ja, det passer.";
    KALL.length = 0;
    [...panel.querySelectorAll("button")].find(
      (b) => b.textContent === t("ui.epost.svar.knapp.send")).click();
    await vent(() => KALL.some((k) => k.url.endsWith("/send")));
    // BEGGE stegene, i riktig rekkefølge: utkastet skrives FØRST, så
    // settes det i kø. Uten det ville «send» pekt på ingenting.
    const stier = KALL.filter((k) => k.metode === "POST").map((k) => k.url);
    assert.deepEqual(stier, [`/v1/epost/meldinger/${M1}/svarutkast`,
                             "/v1/epost/utkast/u-9/send"]);
  });

test("Epost: forkastede utkast ligger sammenklappet, ikke ved siden av det som venter",
  async () => {
    const medBegge = { ...MELDING, utkast: [
      { utkast_id: "u-a", status: "godkjent",
        opprettet: "2026-09-10T12:00:00+00:00",
        avgjort_ts: "2026-09-10T12:01:00+00:00",
        avgjort_av: "token:sesjon:bid_c612864ad46e4063ad2bb4520ffc00be",
        tekst: "Det som venter.", slettet: false, sendt_ts: null,
        feilgrunn: null },
      { utkast_id: "u-b", status: "forkastet",
        opprettet: "2026-09-10T11:00:00+00:00",
        avgjort_ts: "2026-09-10T11:30:00+00:00", avgjort_av: "bid_c612864a",
        tekst: "Det jeg ombestemte meg om.", slettet: false,
        sendt_ts: null, feilgrunn: null }] };
    SVAR = { "/v1/epost/kilder": { kilder: [{ ...KILDER.kilder[0], kan_svare: true }] },
             "/v1/epost/meldinger": MELDINGER,
             [`/v1/epost/meldinger/${M1}`]: medBegge };
    const h = nyHoved();
    visEpost(h, ctx({ scopes: ["epost:read", "epost:utkast:behandle"] }));
    await vent(() => h.querySelectorAll("table").length >= 2);
    h.querySelectorAll("table")[1].querySelector("tbody button").click();
    await vent(() => skuffinnhold() && skuffinnhold().querySelector("ul"));
    const panel = skuffinnhold();
    // Det som VENTER står i den åpne lista, med knapper.
    const aapen = panel.querySelector("ul");
    assert.ok(aapen.textContent.includes("Det som venter."));
    assert.ok(!aapen.textContent.includes("Det jeg ombestemte meg om."));
    // Det forkastede ligger i en <details>, uten knapper.
    const lukket = [...panel.querySelectorAll("details")].find(
      (d) => d.textContent.includes("Det jeg ombestemte meg om."));
    assert.ok(lukket, "det forkastede utkastet står ikke sammenklappet");
    assert.equal(lukket.querySelectorAll("button").length, 0);
    // ØKT-STRENGEN VISES IKKE RÅ. Eier så
    // «token:sesjon:bid_c612864ad46e4063ad2bb4520ffc00be» over sitt svar.
    assert.ok(!panel.textContent.includes("token:sesjon:"), panel.textContent);
    assert.ok(!panel.textContent.includes(
      "bid_c612864ad46e4063ad2bb4520ffc00be"));
    assert.ok(panel.textContent.includes("bid_c612864ad4…"),
      "den forkortede aktøren mangler");
  });

test("Epost: koblingsskjemaet er sammenklappet når en postboks alt er tilkoblet",
  async () => {
    // Et helt avsnitt om hvilke tilganger Microsoft blir bedt om, hører
    // ikke hjemme nederst på en side man bruker hver dag.
    SVAR = { "/v1/epost/kilder": KILDER, "/v1/epost/meldinger": MELDINGER };
    const h = nyHoved();
    visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h.querySelector("#epost-kilde-postboks"));
    const felt = h.querySelector("#epost-kilde-postboks");
    assert.ok(felt.closest("details"), "koblingen står åpen med aktiv kilde");
    // ...men UTEN noen kilde er den åpen — da er den hele poenget.
    SVAR = { "/v1/epost/kilder": { kilder: [] }, "/v1/epost/meldinger": MELDINGER };
    const h2 = nyHoved();
    visEpost(h2, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h2.querySelector("#epost-kilde-postboks"));
    assert.equal(h2.querySelector("#epost-kilde-postboks").closest("details"),
                 null, "koblingen er gjemt når det ikke finnes noen postboks");
  });

// ADR-012: Googles testmodus gir sju dager, og et samtykke kan trekkes
// tilbake. En frakoblet postboks skal SI det øverst og kobles til igjen
// med ett klikk — samme start som første gang, med postboksen fra raden.
const FRAKOBLET = { kilder: [
  { kilde_id: "5e0a3f1e-0000-4000-8000-000000000011", leverandor: "imap",
    postboks: "felles@gmail.example", status: "feilet", innlogging: "google",
    sist_hentet_ts: "2026-11-20T10:00:00+00:00",
    opprettet: "2026-11-19T09:00:00+00:00", kan_svare: true },
  { kilde_id: "5e0a3f1e-0000-4000-8000-000000000012", leverandor: "m365",
    postboks: "post@acme.example", status: "feilet", innlogging: "microsoft",
    sist_hentet_ts: null, opprettet: "2026-11-19T09:00:00+00:00",
    kan_svare: true },
] };

test("Epost: en frakoblet postboks sies øverst og kobles til igjen med ett klikk",
    async () => {
  SVAR = { "/v1/epost/kilder": FRAKOBLET,
    "/v1/epost/kilder/google/start":
      { autorisasjonsurl: "https://accounts.google.example/auth?igjen=1" },
    "/v1/epost/kilder/start":
      { autorisasjonsurl: "https://login.microsoftonline.example/a?igjen=1" },
    "/v1/epost/meldinger": { meldinger: [] } };
  KALL.length = 0;
  const h = nyHoved();
  const navigasjoner = [];
  settNavigasjonForTest((url) => navigasjoner.push(url));
  try {
    visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h.querySelector(".epost-frakoblet"));
    const varsel = h.querySelector(".epost-frakoblet");
    assert.ok(varsel.querySelector("[role=alert]"));
    assert.ok(varsel.textContent.includes("felles@gmail.example"));
    assert.ok(varsel.textContent.includes("post@acme.example"));
    // Varselet står FØR tabellen — det er det første hun ser.
    assert.ok(varsel.compareDocumentPosition(h.querySelector("table"))
      & Node.DOCUMENT_POSITION_FOLLOWING);
    assert.ok(h.textContent.includes(t("ui.epost.status.feilet")));
    // Knappen står I VARSELET — en tabell som scroller sidelengs på
    // telefonen skjuler handlingscellen. Tabellen har bare Deaktiver.
    const igjen = [...varsel.querySelectorAll("button")];
    assert.equal(igjen.length, 2);
    // To bokser: hver knapp navngir sin.
    assert.equal(igjen[0].textContent, t("ui.epost.koble_igjen_boks")
      .replace("{postboks}", "felles@gmail.example"));
    assert.ok(igjen[0].classList.contains("primar"));
    assert.ok([...h.querySelectorAll("tbody button")]
      .every((b) => b.textContent === t("ui.epost.deaktiver")));
    igjen[0].click();
    await vent(() => navigasjoner.length === 1);
    assert.deepEqual(navigasjoner,
      ["https://accounts.google.example/auth?igjen=1"]);
    const g = KALL.find((k) => k.url === "/v1/epost/kilder/google/start");
    assert.deepEqual(g.kropp, { postboks: "felles@gmail.example" });
    assert.ok(g.headers["Idempotency-Key"]);
    // Alle knappene låses til navigasjonen er i gang: ett klikk, én runde.
    assert.ok(igjen.every((b) => b.disabled));
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    // Microsoft-boksen går Microsofts vei.
    SVAR["/v1/epost/kilder"] = { kilder: [FRAKOBLET.kilder[1]] };
    const h2 = nyHoved();
    visEpost(h2, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h2.querySelector(".epost-frakoblet button"));
    h2.querySelector(".epost-frakoblet button").click();
    await vent(() => navigasjoner.length === 2);
    const m = KALL.find((k) => k.url === "/v1/epost/kilder/start");
    assert.deepEqual(m.kropp, { postboks: "post@acme.example" });
  } finally {
    settNavigasjonForTest((url) => { window.location.assign(url); });
  }
});

test("Epost: app-passord og leser får ingen død knapp — teksten sier veien",
    async () => {
  const pass = { kilder: [{ ...FRAKOBLET.kilder[0], innlogging: "passord" }] };
  SVAR = { "/v1/epost/kilder": pass, "/v1/epost/meldinger": { meldinger: [] } };
  let h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector(".epost-frakoblet"));
  assert.ok(h.querySelector(".epost-frakoblet").textContent
    .includes(t("ui.epost.frakoblet.tekst_passord").slice(0, 20)));
  assert.equal(h.querySelector(".epost-frakoblet button"), null);
  // En leser kan ikke koble til — og blir bedt om å si fra.
  SVAR = { "/v1/epost/kilder": FRAKOBLET,
    "/v1/epost/meldinger": { meldinger: [] } };
  h = nyHoved();
  visEpost(h, ctx());
  await vent(() => h.querySelector(".epost-frakoblet"));
  assert.ok(h.querySelector(".epost-frakoblet").textContent
    .includes(t("ui.epost.frakoblet.be_admin").slice(-30)));
  assert.equal(h.querySelector("tbody button"), null);
});

test("Epost: feiler gjenoppkoblingen, står feilen synlig ved knappen",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [FRAKOBLET.kilder[0]] },
    "/v1/epost/meldinger": { meldinger: [] },
    "/v1/epost/kilder/google/start": 503,
    _feilkode: "google_ikke_konfigurert" };
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => h.querySelector(".epost-frakoblet button"));
  const igjen = h.querySelector(".epost-frakoblet button");
  // Én boks: knappen heter bare «Koble til på nytt».
  assert.equal(igjen.textContent, t("ui.epost.koble_igjen"));
  igjen.click();
  await vent(() => h.querySelector(".epost-igjen-feil").textContent);
  assert.equal(h.querySelector(".epost-igjen-feil").textContent,
    t("ui.epost.gmail.feil.ikke_satt_opp"));
  assert.equal(igjen.disabled, false);
});

// 257: ELDRE E-POST ER KUNDENS VALG. Mutasjoner som dreper disse: send
// «alt» uten bekreftelse, vis knappene for en leser, vis dem for en
// kilde serveren ikke kan hente eldre fra, tilby valget på nytt mens et
// ønske venter.
const IMAPKILDE = { kilde_id: "5e0a3f1e-0000-4000-8000-000000000009",
  leverandor: "imap", postboks: "post@gmail.example", status: "aktiv",
  sist_hentet_ts: "2026-12-01T19:34:00+00:00",
  opprettet: "2026-12-01T19:28:00+00:00", kan_hente_eldre: true,
  historikk_onske: null };
const HISTSTI = `/v1/epost/kilder/${IMAPKILDE.kilde_id}/historikk`;
const knappMed = (h, tekst) => [...h.querySelectorAll("button")]
  .find((b) => b.textContent === tekst);

test("Epost: 30 dager er ett klikk, hele postboksen står bak en bekreftelse",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [IMAPKILDE] },
    "/v1/epost/meldinger": { meldinger: [] },
    [HISTSTI]: { kilde_id: IMAPKILDE.kilde_id, historikk_onske: "30d" } };
  KALL.length = 0;
  const h = nyHoved();
  visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => knappMed(h, t("ui.epost.eldre.tretti")));
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  knappMed(h, t("ui.epost.eldre.alt")).click();
  await vent(() => document.querySelector(".overlegg"));
  const dialog = document.querySelector(".overlegg");
  assert.ok(dialog.textContent.includes("post@gmail.example"));
  assert.equal(KALL.filter((k) => k.metode === "POST").length, 0,
    "hele postboksen ble bedt om uten bekreftelse");
  dialog.querySelector(".knapp.primar")
    .dispatchEvent(new MouseEvent("click", { bubbles: true }));
  await vent(() => KALL.some((k) => k.metode === "POST"));
  let post = KALL.find((k) => k.metode === "POST");
  assert.equal(post.url, HISTSTI);
  assert.deepEqual(post.kropp, { omfang: "alt" });

  KALL.length = 0;
  const h2 = nyHoved();
  visEpost(h2, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => knappMed(h2, t("ui.epost.eldre.tretti")));
  knappMed(h2, t("ui.epost.eldre.tretti")).click();
  await vent(() => KALL.some((k) => k.metode === "POST"));
  post = KALL.find((k) => k.metode === "POST");
  assert.deepEqual(post.kropp, { omfang: "30d" });
});

test("Epost: valget om eldre e-post vises bare der det kan brukes",
    async () => {
  SVAR = { "/v1/epost/kilder": { kilder: [IMAPKILDE] },
    "/v1/epost/meldinger": { meldinger: [] } };
  const leser = nyHoved();
  visEpost(leser, ctx());
  await vent(() => leser.querySelector("table"));
  assert.equal(knappMed(leser, t("ui.epost.eldre.tretti")), undefined);

  SVAR = { "/v1/epost/kilder": KILDER,
    "/v1/epost/meldinger": { meldinger: [] } };
  const m365 = nyHoved();
  visEpost(m365, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => m365.querySelector("table"));
  assert.equal(knappMed(m365, t("ui.epost.eldre.tretti")), undefined);

  SVAR = { "/v1/epost/kilder":
      { kilder: [{ ...IMAPKILDE, historikk_onske: "alt" }] },
    "/v1/epost/meldinger": { meldinger: [] } };
  const venter = nyHoved();
  visEpost(venter, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
  await vent(() => venter.textContent.includes(t("ui.epost.eldre.venter_alt")));
  assert.ok(venter.textContent.includes(t("ui.epost.eldre.venter_alt")));
  assert.equal(knappMed(venter, t("ui.epost.eldre.tretti")), undefined);
});

// MUTASJONEN SOM DREPER DENNE: fjern oppfriskningen — da står «hentes ved
// neste runde» til kunden laster siden selv (eiers bilde 2/12).
test("Epost: siden henter seg selv på nytt mens eldre e-post hentes",
    async () => {
  settOppfriskForTest(5);
  try {
    SVAR = { "/v1/epost/kilder":
        { kilder: [{ ...IMAPKILDE, historikk_onske: "30d" }] },
      "/v1/epost/meldinger": { meldinger: [] } };
    KALL.length = 0;
    const h = nyHoved();
    visEpost(h, ctx({ scopes: ["epost:read", "epost:kilde:administrer"] }));
    await vent(() => h.textContent.includes(t("ui.epost.eldre.venter_30d")));
    // Runden har gått: ønsket er borte.
    SVAR = { "/v1/epost/kilder": { kilder: [IMAPKILDE] },
      "/v1/epost/meldinger": { meldinger: [] } };
    for (let i = 0; i < 100 && !knappMed(h, t("ui.epost.eldre.tretti")); i++) {
      await new Promise((r) => setTimeout(r, 5));
    }
    assert.ok(knappMed(h, t("ui.epost.eldre.tretti")),
      "siden ble ikke hentet på nytt");
    // …og én gang til etterpå, så meldingene fra samme runde kommer med.
    const etter = KALL.filter((k) => k.url === "/v1/epost/kilder").length;
    for (let i = 0; i < 100 && KALL.filter(
        (k) => k.url === "/v1/epost/kilder").length <= etter; i++) {
      await new Promise((r) => setTimeout(r, 5));
    }
    assert.ok(KALL.filter((k) => k.url === "/v1/epost/kilder").length > etter);
    // Så stopper den: ingenting venter.
    const stille = KALL.filter((k) => k.url === "/v1/epost/kilder").length;
    await new Promise((r) => setTimeout(r, 60));
    assert.equal(KALL.filter((k) => k.url === "/v1/epost/kilder").length,
      stille);
  } finally {
    settOppfriskForTest(20000);
  }
});
