// M-17 kundeserviceflaten (102, PR-A) — flateporten (jsdom + axe).
//
// Portene her måler nøyaktig det v1-dommen lover:
//   * `ui_axe_alvorlige_brudd`: null alvorlige/kritiske brudd, på hver
//     av skjermene flaten kan stå i (kø, tom kø, detaljpanel åpent,
//     leseøkt uten innsyn).
//   * ALDER OG FUNN ER TEKST, ikke bare farge (WCAG 1.4.1).
//   * KØEN OG INNHOLDET ER TO KALL. Listen bærer aldri kundeteksten;
//     den hentes først når et menneske åpner raden.
//   * UTEN `kundeservice:innhold` sier flaten det med rene ord i
//     stedet for å vise en tom boks — og den henter ikke innholdet.
//   * MODULEN SENDER INGENTING: ingen kontroll på flaten kaller noe som
//     ligner en sendevei, og de eneste to dommene et utkast kan få heter
//     `forkastet` og `brukt_manuelt`.
//   * En lesende økt ser køen, men INGEN mutasjonskontroller.
//   * Ingen hardkodet tekst (pseudo-locale).
//
// Ingen delt fixture (m16-formen): hver test bygger sin egen skjerm.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { lesbarTekst } from "../static/js/flater/epost.js";
import {
  alderTekst, avsenderTekst, klassifiseringTekst, kortref, regelTekst,
  hvemTekst, sporTekst, sporHvem, svartidTekst,
  visKundeservice,
  funnFor, trengerMenneske, koblingsboks,
} from "../static/js/flater/kundeservice.js";

settI18nForTest(NB, "nb");

const HER = dirname(fileURLToPath(import.meta.url));

const H1 = "11111111-1111-1111-1111-111111111111";
const H2 = "22222222-2222-2222-2222-222222222222";

const KOEN = {
  sammendrag: {
    apne: 42, uklassifiserte: 7, i_unntakskoe: 2, kritiske: 1,
    apne_funn: 9, lukkede_siste_30: 130, vist: 2,
  },
  koe: [
    { henvendelse_id: H1, kanal: "epost", ekstern_ref: "MSG-2026-0001",
      mottatt: "2026-08-20T09:00:00+00:00", avsender_hash: "a".repeat(64),
      alder_dogn: 13, prioritet: null, tema: null, handlingstype: null,
      klassifisert_av: null, i_unntakskoe: false, antall_utkast: 0,
      brukt_utkast: false,
      apne_funn: ["uklassifisert_over_grense"] },
    { henvendelse_id: H2, kanal: "skjema", ekstern_ref: "MSG-2026-0002",
      mottatt: "2026-09-01T09:00:00+00:00", avsender_hash: "b".repeat(64),
      alder_dogn: 1, prioritet: "kritisk", tema: "klage",
      handlingstype: "mistenkelig", klassifisert_av: "menneske",
      i_unntakskoe: true, antall_utkast: 2, brukt_utkast: true,
      apne_funn: [] },
  ],
  request_id: "r-a",
};

const TOMT = {
  sammendrag: {
    apne: 0, uklassifiserte: 0, i_unntakskoe: 0, kritiske: 0,
    apne_funn: 0, lukkede_siste_30: 0, vist: 0,
  },
  koe: [], request_id: "r-b",
};

const INNHOLD = {
  henvendelse_id: H1, emne: "Faktura stemmer ikke",
  kropp: "Hei, jeg fikk faktura paa 5000 men avtalte 3000.",
  request_id: "r-c",
};

const UTKASTENE = {
  henvendelse_id: H1,
  utkast: [
    { utkast_id: "33333333-3333-3333-3333-333333333333",
      tekst: "Vi har sett paa avtalen din og krediterer 2000.",
      kunnskapsref: ["begrep:kreditnota"], kilde: "menneske",
      modell_digest: null, status: "foreslatt",
      opprettet: "2026-09-02T08:00:00+00:00", opprettet_av: "bid_a" },
  ],
  request_id: "r-d",
};

let SVAR;
let SVAR_POST = {};
let SISTE;
let KALL;
globalThis.fetch = async (url, opts) => {
  const sti = url.split("?")[0];
  KALL.push({ sti, metode: (opts && opts.method) || "GET" });
  if (opts && opts.method === "POST") {
    SISTE = { sti, kropp: JSON.parse(opts.body), headers: opts.headers };
    const o = SVAR_POST[sti];
    // `{ __status: 503 }` lar en port la ETT kall feile.
    if (o && o.__status) {
      return { ok: false, status: o.__status,
               json: async () => ({ feil: "midlertidig" }) };
    }
    return { ok: true, status: 200, json: async () => (o || { ok: true }) };
  }
  const oppf = SVAR[sti];
  if (!oppf) {
    return { ok: false, status: 404,
      json: async () => ({ feil: "ikke_funnet" }) };
  }
  // Et svar kan være et LØFTE — porten for kappløpet holder A igjen.
  return { ok: true, status: 200, json: async () => await oppf };
};

function ctx(scopes = ["decisions:read", "kundeservice:innhold",
                       "bestilling:opprett"]) {
  return { sprak: "nb", scopes, tenant: "acme", paaUautorisert: () => {} };
}

async function vent(pred, n = 80) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}

function nyHoved() {
  const brett = nyttBrett();
  const m = document.createElement("main");
  m.id = "hovedinnhold"; m.tabIndex = -1;
  brett.append(m);
  KALL = [];
  SVAR_POST = {};
  return m;
}

function fullSvar() {
  return {
    "/v1/kundeservice": KOEN,
    [`/v1/kundeservice/henvendelse/${H1}/innhold`]: INNHOLD,
    [`/v1/kundeservice/henvendelse/${H1}/utkast`]: UTKASTENE,
  };
}

test("Kundeservice: alder og klassifisering som TEKST", () => {
  assert.equal(alderTekst(13), t("ui.kundeservice.alder_dogn")
    .replace("{dogn}", "13"));
  // ENTALL HAR SIN EGEN SETNING: «1 days» ville stått på den raden et
  // menneske leser først.
  assert.equal(alderTekst(1), t("ui.kundeservice.alder_ett_dogn"));
  assert.equal(alderTekst(0), t("ui.kundeservice.alder_i_dag"));
  assert.equal(alderTekst(null), "—");
  // EN UKLASSIFISERT HENVENDELSE SIER DET. En tom celle ville lest som
  // «normal», og det er nettopp den forvekslingen sveipen finnes for.
  assert.equal(klassifiseringTekst({}), t("ui.kundeservice.uklassifisert"));
  assert.ok(klassifiseringTekst({ prioritet: "kritisk", tema: "klage",
    handlingstype: "mistenkelig" })
    .includes(t("ui.kundeservice.prioritet.kritisk")));
});

test("Kundeservice: køen tegnes med funn som tekst, axe rent",
  async () => {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);

    const tb = h.querySelector("table");
    assert.ok(tb.querySelector("caption").textContent.trim());
    assert.ok(tb.querySelector('th[scope="col"]'));
    for (const rad of tb.querySelectorAll("tbody tr")) {
      // Uten th scope="row" mister en skjermleser i alders- og
      // klassifiseringskolonnene hvilken henvendelse raden gjelder.
      assert.equal(rad.cells[0].tagName, "TH");
      assert.equal(rad.cells[0].getAttribute("scope"), "row");
    }

    const tekst = h.textContent;
    assert.ok(tekst.includes(t("ui.kundeservice.merke_uklassifisert")));
    assert.ok(tekst.includes(t("ui.kundeservice.merke_i_koe")));
    assert.ok(tekst.includes(t("ui.kundeservice.uklassifisert")));
    assert.ok(tekst.includes(t("ui.kundeservice.alder_ett_dogn")));
    // SAMMENDRAGET TELLER ALT: 42 åpne, ikke 2.
    assert.ok(tekst.includes("42"));
    // Nøkkeltallene tegner setningen: store tall for øyet, setningen for
    // skjermleseren, og datoen i køen står som dd.mm.åååå.
    const kpi = h.querySelector(".side-kpi");
    assert.equal(kpi.getAttribute("aria-hidden"), "true");
    assert.deepEqual([...kpi.querySelectorAll("strong")].map((n) => n.textContent),
      ["42", "7", "1", "2"]);
    assert.ok(kpi.querySelector(".side-kpi-boks.stopp strong").textContent === "1");
    assert.ok(h.textContent.includes("20.08.2026"));
    assert.ok(!h.textContent.includes("2026-08-20"));
    assert.ok(tekst.includes(
      t("ui.kundeservice.avkortet").replace("{vist}", "2")),
    "flaten sier ikke at listen er avkortet");

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Kundeservice: listen bærer ALDRI kundeteksten", async () => {
  SVAR = fullSvar();
  const h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelectorAll("table tbody tr").length === 2);
  // KØEN OG INNHOLDET ER TO KALL. Så lenge ingen har åpnet en rad, er
  // det INGEN innholdskall gjort — og teksten finnes ikke på skjermen.
  // Ved tegning hentes køen og (204) regellisten for stille avsendere;
  // den bærer domener og hasher, aldri kundetekst. Settet er PINNET, så
  // et nytt kall ved tegning må begrunnes her.
  // 230: svarmalene hentes også — de er FIRMAETS egne formuleringer, ikke
  // kundens tekst.
  // 231: sendte svar — sporet om svarene, aldri kundens tekst (emnet
  // følger bare innholdsscopet, som i køen).
  await vent(() => KALL.length >= 4);
  assert.deepEqual([...new Set(KALL.map((k) => k.sti))].sort(),
    ["/v1/kundeservice", "/v1/kundeservice/sendte",
     "/v1/kundeservice/stilleregler", "/v1/kundeservice/svarmaler"]);
  assert.ok(!KALL.some((k) => k.sti.includes("/innhold")),
    "innholdet ble hentet uten at noen åpnet en rad");
  assert.ok(!h.textContent.includes(INNHOLD.kropp));
  assert.ok(!h.textContent.includes(INNHOLD.emne));
});

test("Kundeservice: innholdet hentes først når en rad åpnes",
  async () => {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    const apne = [...h.querySelectorAll("tbody button")].filter(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne"));
    assert.equal(apne.length, 2);
    apne[0].click();
    await vent(() => h.textContent.includes(INNHOLD.kropp));
    assert.ok(h.textContent.includes(INNHOLD.emne));
    // …og utkastene kom fra sitt eget kall.
    await vent(() => h.textContent.includes(UTKASTENE.utkast[0].tekst));
    assert.ok(KALL.some(
      (k) => k.sti === `/v1/kundeservice/henvendelse/${H1}/innhold`));
    assert.ok(KALL.some(
      (k) => k.sti === `/v1/kundeservice/henvendelse/${H1}/utkast`));

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Kundeservice: uten innsynsscope sies det med ord, og ingenting hentes",
  async () => {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx(["decisions:read", "bestilling:opprett"]));
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    const apne = [...h.querySelectorAll("tbody button")].filter(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne"));
    apne[0].click();
    await vent(() => h.textContent.includes(
      t("ui.kundeservice.detalj.uten_innsyn")));
    // ÆRLIG OM HVA SOM MANGLER: en setning, ikke en tom boks — og
    // klassifiseringsarbeidet er fortsatt mulig.
    assert.ok(h.querySelector("#ks-handlingstype"),
      "den som ikke får lese teksten skal fortsatt kunne klassifisere");
    // …og flaten spurte ALDRI etter innholdet.
    assert.ok(!KALL.some((k) => k.sti.endsWith("/innhold")),
      "flaten hentet innholdet uten å ha scopet for det");

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Kundeservice: en lesende økt får ingen mutasjonskontroller",
  async () => {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx(["decisions:read",
                            "kundeservice:innhold"]));
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    assert.equal(h.querySelectorAll("form").length, 0);
    // «Åpne» er ikke en mutasjon og skal stå igjen — men ingen av de
    // seks skriveknappene.
    for (const nokkel of ["ui.kundeservice.knapp.klassifiser",
                          "ui.kundeservice.knapp.unntakskoe",
                          "ui.kundeservice.knapp.utkast",
                          "ui.kundeservice.knapp.lukk_besvart",
                          "ui.kundeservice.knapp.lukk_ikke_aktuell"]) {
      assert.ok(!h.textContent.includes(t(nokkel)), nokkel);
    }
    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Kundeservice: klassifiseringen sender de tre aksene med nøkkel",
  async () => {
    SVAR = fullSvar();
    SISTE = null;
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    await vent(() => h.querySelector("#ks-handlingstype") !== null);
    h.querySelector("#ks-prioritet").value = "hoy";
    h.querySelector("#ks-tema").value = "faktura";
    h.querySelector("#ks-handlingstype").value = "svar_kreves";
    h.querySelector("#ks-handlingstype").closest("form")
      .dispatchEvent(new window.Event("submit", { cancelable: true }));
    await vent(() => SISTE !== null);
    assert.equal(SISTE.sti,
      `/v1/kundeservice/henvendelse/${H1}/klassifiser`);
    assert.deepEqual(SISTE.kropp, { prioritet: "hoy", tema: "faktura",
      handlingstype: "svar_kreves" });
    assert.ok(SISTE.headers["Idempotency-Key"]);
  });

test("Kundeservice: utkastets tre dommer, og ingen av dem heter sendt",
  async () => {
    SVAR = fullSvar();
    SISTE = null;
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    await vent(() => h.textContent.includes(UTKASTENE.utkast[0].tekst));
    // ARC B (160): «Godkjenn for sending» er et menneskes ja til at
    // PLATTFORMEN sender — flaten sender fortsatt ingenting.
    const dommer = [...h.querySelectorAll("button")]
      .map((b) => b.textContent)
      .filter((s) => s === t("ui.kundeservice.knapp.forkast")
                  || s === t("ui.kundeservice.knapp.brukt")
                  || s === t("ui.kundeservice.knapp.godkjenn"));
    assert.deepEqual(dommer.sort(),
      [t("ui.kundeservice.knapp.brukt"),
        t("ui.kundeservice.knapp.forkast"),
        t("ui.kundeservice.knapp.godkjenn")].sort());
    assert.ok(!h.textContent.toLowerCase().includes("send svar"));
    [...h.querySelectorAll("button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.brukt")).click();
    await vent(() => SISTE !== null);
    assert.equal(SISTE.sti,
      `/v1/kundeservice/utkast/${UTKASTENE.utkast[0].utkast_id}/dom`);
    assert.equal(SISTE.kropp.status, "brukt_manuelt");
  });

test("Kundeservice: en uklassifisert rad arver ikke forrige rads dom",
  async () => {
    // PANELET GJENBRUKES FOR HVER RAD. Uten nullstillingen bærer skjemaet
    // forrige henvendelses klassifisering, og ett klikk på «Lagre»
    // skriver den over på denne. Det er ikke en visningsfeil — det er
    // feil data i registeret.
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    const apne = [...h.querySelectorAll("tbody button")].filter(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne"));
    // Rad 2 er KLASSIFISERT (kritisk/klage/mistenkelig) — åpne den først.
    apne[1].click();
    await vent(() => h.querySelector("#ks-prioritet") !== null);
    assert.equal(h.querySelector("#ks-prioritet").value, "kritisk");
    assert.equal(h.querySelector("#ks-handlingstype").value, "mistenkelig");
    assert.equal(h.querySelector("details.hv-klass").open, false);
    // Rad 1 er UKLASSIFISERT. Skjemaet skal stå på standardverdiene —
    // og ÅPENT: det er klassifiseringen som mangler.
    apne[0].click();
    await vent(() => h.querySelector("#ks-prioritet").value === "normal");
    assert.equal(h.querySelector("details.hv-klass").open, true);
    assert.equal(h.querySelector("#ks-prioritet").value, "normal");
    assert.notEqual(h.querySelector("#ks-handlingstype").value,
      "mistenkelig");
    assert.notEqual(h.querySelector("#ks-tema").value, "klage");
  });

test("Kundeservice: tom kø sier det, axe rent", async () => {
  SVAR = { "/v1/kundeservice": TOMT };
  const h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.textContent.includes(t("ui.kundeservice.koe.ingen")));
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  // Den tomme siden er kortet resten av panelet bruker, ikke én grå linje —
  // og uten noe i køen er det ingen vei til køen å tilby.
  assert.ok(h.querySelector(".tom-liste"));
  assert.ok(![...h.querySelectorAll("button")].some((k) =>
    k.textContent === t("ui.kundeservice.oversikt.se_apne")));
});

test("Kundeservice: oversikten har veien til køen når noe venter",
  async () => {
    SVAR = { "/v1/kundeservice": KOEN };
    const h = nyHoved();
    visKundeservice(h, ctx());
    const knapp = await vent(() => [...h.querySelectorAll("button")]
      .find((k) => k.textContent === t("ui.kundeservice.oversikt.se_apne")));
    assert.ok(knapp);
    assert.equal(h.querySelector(".tom-liste"), null);
  });

test("Kundeservice: ingen hardkodet tekst i flaten", async () => {
  const nokler = Object.keys(NB).filter(
    (k) => k.startsWith("ui.kundeservice"));
  assert.ok(nokler.length > 50, `bare ${nokler.length} nøkler`);
  const pseudo = Object.fromEntries(
    Object.keys(NB).map((k) => [k, `PL_${k}`]));
  settI18nForTest(pseudo, "nb");
  try {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    // `th[scope="row"]` er UTELATT: den cellen bærer kanalens egen
    // referanse, altså kundens data — ikke en oversatt etikett.
    for (const node of h.querySelectorAll(
      'h2, h3, h4, label, caption, th[scope="col"], button')) {
      const s = node.textContent.trim();
      if (!s) continue;
      assert.ok(s.startsWith("PL_"), `hardkodet tekst: «${s}»`);
    }
  } finally {
    settI18nForTest(NB, "nb");
  }
});

// --- 225: tildeling og spor (felles innboks) --------------------------------
const KOLLEGA = "bid_kollega";

function koMedTildeling() {
  const k = JSON.parse(JSON.stringify(KOEN));
  k.koe[0].tildelt = null;
  k.koe[1].tildelt = { bruker_id: KOLLEGA, navn: "Kari Nordmann",
                       tildelt_ts: "2026-09-02T08:00:00+00:00" };
  return k;
}

async function apneForste(h) {
  await vent(() => h.querySelectorAll("table tbody tr").length === 2);
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  await vent(() => h.querySelector(".hv-hvem") !== null
    && h.querySelector(".hv-hvem").textContent !== "");
}

test("Tildeling: køen sier hvem som har saken, med ord", async () => {
  assert.equal(hvemTekst({ tildelt: null }),
               t("ui.kundeservice.tildelt.ledig"));
  assert.equal(hvemTekst({ tildelt: { navn: "Kari Nordmann" } }),
               "Kari Nordmann");
  // Et medlem uten visningsnavn vises aldri som en rå id.
  assert.equal(hvemTekst({ tildelt: { bruker_id: "bid_x", navn: null } }),
               t("ui.kundeservice.tildelt.uten_navn"));

  SVAR = { ...fullSvar(), "/v1/kundeservice": koMedTildeling() };
  const h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelectorAll("table tbody tr").length === 2);
  const tekst = h.querySelector("table").textContent;
  assert.ok(tekst.includes(t("ui.kundeservice.kolonne.hvem")));
  assert.ok(tekst.includes(t("ui.kundeservice.tildelt.ledig")));
  assert.ok(tekst.includes("Kari Nordmann"));
  assert.ok(!tekst.includes(KOLLEGA), "en rå bruker-id sto i køen");
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
});

test("Tildeling: «Ta saken» sender meg, med nøkkel", async () => {
  SVAR = { ...fullSvar(), "/v1/kundeservice": koMedTildeling() };
  SISTE = null;
  const h = nyHoved();
  visKundeservice(h, ctx());
  await apneForste(h);
  assert.equal(h.querySelector(".hv-hvem").textContent,
               t("ui.kundeservice.tildelt.ingen"));
  // Ingen har saken: da finnes det ingenting å frigi.
  const knapper = [...h.querySelectorAll(".hv-tildel button")]
    .map((b) => b.textContent);
  assert.deepEqual(knapper, [t("ui.kundeservice.tildelt.ta")]);
  h.querySelector(".hv-tildel button").click();
  await vent(() => SISTE !== null);
  assert.equal(SISTE.sti, `/v1/kundeservice/henvendelse/${H1}/tildel`);
  assert.deepEqual(SISTE.kropp, { bruker_id: "meg" });
  assert.ok(SISTE.headers["Idempotency-Key"]);
});

test("Tildeling: gi til en kollega, og frigi", async () => {
  const k = koMedTildeling();
  k.koe[0].tildelt = k.koe[1].tildelt;
  SVAR = { ...fullSvar(), "/v1/kundeservice": k,
    "/v1/firma/medlemmer": { medlemmer: [
      { bruker_id: KOLLEGA, navn: "Kari Nordmann" },
      { bruker_id: "bid_ola", navn: "Ola Hansen" },
      { bruker_id: "bid_anonym", navn: null }] } };
  SISTE = null;
  const h = nyHoved();
  visKundeservice(h, ctx());
  await apneForste(h);
  assert.equal(h.querySelector(".hv-hvem").textContent,
    t("ui.kundeservice.tildelt.har").replace("{navn}", "Kari Nordmann"));

  // Kollegalista hentes først når velgeren tas i bruk.
  assert.ok(!KALL.some((c) => c.sti === "/v1/firma/medlemmer"));
  const velg = h.querySelector(".hv-tildel-velg");
  velg.dispatchEvent(new window.Event("focus"));
  await vent(() => velg.options.length === 3);
  // Et medlem uten navn kan ikke velges — det ville vært en rad uten ord.
  assert.deepEqual([...velg.options].slice(1).map((o) => o.textContent),
                   ["Kari Nordmann", "Ola Hansen"]);
  velg.value = "bid_ola";
  velg.dispatchEvent(new window.Event("change", { bubbles: true }));
  await vent(() => SISTE !== null);
  assert.deepEqual(SISTE.kropp, { bruker_id: "bid_ola" });

  // Flaten tegner seg på nytt etter lagringen; panelet står åpent.
  const frigi = () => [...h.querySelectorAll(".hv-tildel button")].find(
    (b) => b.textContent === t("ui.kundeservice.tildelt.frigi")
      && !b.disabled);
  assert.ok(await vent(() => !!frigi(), 400), "frigi-knappen kom ikke tilbake");
  SISTE = null;
  frigi().click();
  await vent(() => SISTE !== null);
  assert.deepEqual(SISTE.kropp, { bruker_id: null });
});

test("Tildeling: en lesende økt ser hvem, men får ingen knapper",
  async () => {
    SVAR = { ...fullSvar(), "/v1/kundeservice": koMedTildeling() };
    const h = nyHoved();
    visKundeservice(h, ctx(["decisions:read", "kundeservice:innhold"]));
    await apneForste(h);
    assert.equal(h.querySelector(".hv-hvem").textContent,
                 t("ui.kundeservice.tildelt.ingen"));
    assert.equal(h.querySelectorAll(".hv-tildel button, .hv-tildel select")
      .length, 0);
  });

test("Spor: hentes når det åpnes, og sier hva, hvem og når", async () => {
  assert.equal(sporTekst({ handling: "henvendelse.tildelt",
                           til: "Kari Nordmann" }), "Tildelt Kari Nordmann");
  assert.equal(sporTekst({ handling: "henvendelse.lukket",
                           utfall: "besvart" }), "Lukket (besvart)");
  // En handling flaten ikke kjenner, vises som «Handling» — ikke som nøkkel.
  assert.equal(sporTekst({ handling: "noe.nytt" }),
               t("ui.kundeservice.spor.annet"));
  assert.equal(sporHvem({ hvem: { type: "agent", navn: "epost" } }),
               t("ui.kundeservice.spor.agent"));
  assert.equal(sporHvem({ hvem: { type: "ukjent", navn: null } }),
               t("ui.kundeservice.spor.ukjent"));

  const sti = `/v1/kundeservice/henvendelse/${H1}/spor`;
  SVAR = { ...fullSvar(), "/v1/kundeservice": koMedTildeling(), [sti]: {
    avkortet: false, spor: [
      { handling: "henvendelse.mottatt", naar: "2026-08-20T09:00:12+00:00",
        hvem: { type: "agent", navn: "epost" }, etterfylt: false },
      { handling: "henvendelse.tildelt", naar: "2026-08-20T09:05:00+00:00",
        hvem: { type: "bruker", navn: "Ola Hansen" }, til: "Kari Nordmann",
        etterfylt: false }] } };
  const h = nyHoved();
  visKundeservice(h, ctx());
  await apneForste(h);
  assert.ok(!KALL.some((c) => c.sti === sti), "sporet ble hentet uåpnet");
  const boks = h.querySelector(".hv-spor-boks");
  boks.open = true;
  boks.dispatchEvent(new window.Event("toggle"));
  await vent(() => h.querySelectorAll(".hv-spor li").length === 2);
  const linjer = [...h.querySelectorAll(".hv-spor li")]
    .map((li) => li.textContent);
  assert.ok(linjer[0].includes("2026-08-20 09:00"));
  assert.ok(linjer[0].includes(t("ui.kundeservice.spor.henvendelse.mottatt")));
  assert.ok(linjer[0].includes(t("ui.kundeservice.spor.agent")));
  assert.ok(linjer[1].includes("Tildelt Kari Nordmann"));
  assert.ok(linjer[1].includes("Ola Hansen"));
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
});

test("Måltall: svartid og volum, i ord", async () => {
  assert.equal(svartidTekst(null), null);
  assert.equal(svartidTekst(0), "0 min");
  assert.equal(svartidTekst(59), "59 min");
  assert.equal(svartidTekst(190), "3 t 10 min");
  assert.equal(svartidTekst(1440 + 125), "1 døgn 2 t");

  const med = (mt) => ({ ...fullSvar(),
    "/v1/kundeservice": { ...KOEN, maaltall: mt } });
  SVAR = med({ dogn: 30, mottatt: 42, besvart: 38, ikke_aktuelle: 2,
               median_svartid_min: 190, apne: 4, eldste_apne_dogn: 6 });
  let h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelector(".ks-maaltall") !== null);
  let tekst = h.querySelector(".ks-maaltall").textContent;
  assert.ok(tekst.includes("Siste 30 døgn: 42 inn, 38 besvart."));
  assert.ok(tekst.includes("Typisk svartid: 3 t 10 min."));
  assert.ok(tekst.includes("6 døgn gammel"));

  // INGENTING BESVART ER ET ORD, ikke «0 min» — null minutter ville vært
  // en påstand om en svartid ingen har målt.
  SVAR = med({ dogn: 30, mottatt: 3, besvart: 0, ikke_aktuelle: 0,
               median_svartid_min: null, apne: 3, eldste_apne_dogn: 0 });
  h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelector(".ks-maaltall") !== null);
  tekst = h.querySelector(".ks-maaltall").textContent;
  assert.ok(tekst.includes(t("ui.kundeservice.maal.ingen_besvart")));
  assert.ok(!tekst.includes("0 min"));
  assert.ok(!tekst.includes("døgn gammel"));

  // En eldre server uten feltet: flaten tegner som før.
  SVAR = fullSvar();
  h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelectorAll("table tbody tr").length === 2);
  assert.equal(h.querySelector(".ks-maaltall"), null);
});

// --- 230: svarmaler ---------------------------------------------------------
const MALER = { maler: [
  { mal_id: "aaaaaaaa-0000-0000-0000-000000000001", navn: "Ordrestatus",
    tema: null, tekst: "Hei,\n\nordren din er på vei." },
  { mal_id: "aaaaaaaa-0000-0000-0000-000000000002", navn: "Fakturaspørsmål",
    tema: "faktura", tekst: "Hei,\n\ntakk for at du tok kontakt." }] };

test("Svarmaler: kortet viser malene, og en leser får ingen skjemaer",
  async () => {
    SVAR = { ...fullSvar(), "/v1/kundeservice/svarmaler": MALER };
    let h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll(".ks-mal").length === 2);
    const kort = h.querySelector(".ks-maler");
    assert.ok(kort.textContent.includes("Ordrestatus"));
    assert.ok(kort.textContent.includes(t("ui.kundeservice.tema.faktura")));
    assert.ok(kort.querySelector("#ks-mal-navn"), "skjemaet mangler");
    let brudd = await alvorligeBrudd(h);
    assert.deepEqual(brudd, [], beskrivBrudd(brudd));

    h = nyHoved();
    visKundeservice(h, ctx(["decisions:read"]));
    await vent(() => h.querySelectorAll(".ks-mal").length === 2);
    assert.equal(h.querySelector("#ks-mal-navn"), null);
    assert.equal(h.querySelectorAll(".ks-mal button").length, 0);

    // Uten maler sier kortet det, i stedet for en tom boks.
    SVAR = { ...fullSvar(), "/v1/kundeservice/svarmaler": { maler: [] } };
    h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelector(".ks-maler")
      && h.querySelector(".ks-maler").textContent.includes(
        t("ui.kundeservice.mal.ingen")));
    assert.ok(h.querySelector(".ks-maler").textContent.includes(
      t("ui.kundeservice.mal.ingen")));
  });

test("Svarmaler: ny mal sendes med nøkkel, og «Endre» lagrer på samme id",
  async () => {
    SVAR = { ...fullSvar(), "/v1/kundeservice/svarmaler": MALER };
    SISTE = null;
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll(".ks-mal").length === 2);
    const skjema = h.querySelector(".ks-malskjema");
    // Tomt skjema stoppes før serveren.
    skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
    assert.ok(skjema.textContent.includes(t("ui.kundeservice.mal.feil.tom")));
    assert.equal(SISTE, null);

    h.querySelector("#ks-mal-navn").value = "Befaring";
    h.querySelector("#ks-mal-tema").value = "salg";
    h.querySelector("#ks-mal-tekst").value = "Vi kommer gjerne på befaring.";
    skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
    await vent(() => SISTE !== null);
    assert.equal(SISTE.sti, "/v1/kundeservice/svarmaler");
    assert.deepEqual(SISTE.kropp, { navn: "Befaring", tema: "salg",
      tekst: "Vi kommer gjerne på befaring." });
    assert.ok(SISTE.headers["Idempotency-Key"]);

    // «Endre» fyller skjemaet og lagrer på malens egen id. Forrige
    // lagring må være HELT ferdig: knappen er låst til svaret er tatt imot.
    const lagreknapp = () =>
      h.querySelector(".ks-malskjema button[type=submit]");
    assert.ok(await vent(() => !lagreknapp().disabled
      && h.querySelector("#ks-mal-navn").value === "", 400),
      "skjemaet ble ikke tømt etter lagringen");
    await vent(() => h.querySelectorAll(".ks-mal").length === 2);
    SISTE = null;
    [...h.querySelectorAll(".ks-mal button")].find(
      (b) => b.textContent === t("ui.kundeservice.mal.endre")).click();
    assert.equal(h.querySelector("#ks-mal-navn").value, "Ordrestatus");
    h.querySelector("#ks-mal-tekst").value = "Oppdatert tekst.";
    h.querySelector(".ks-malskjema").dispatchEvent(
      new window.Event("submit", { cancelable: true }));
    await vent(() => SISTE !== null);
    assert.equal(SISTE.kropp.mal_id, MALER.maler[0].mal_id);
    assert.equal(SISTE.kropp.tekst, "Oppdatert tekst.");
    assert.ok(!("tema" in SISTE.kropp), "tomt tema skal ikke sendes");
  });

test("Svarmaler: malen fylles inn i utkastet, sakens tema øverst, og skriver aldri over",
  async () => {
    const ko = JSON.parse(JSON.stringify(KOEN));
    ko.koe[0].tema = "faktura";
    ko.koe[0].prioritet = "normal";
    ko.koe[0].handlingstype = "svar_kreves";
    SVAR = { ...fullSvar(), "/v1/kundeservice": ko,
             "/v1/kundeservice/svarmaler": MALER };
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    await vent(() => h.querySelectorAll("#ks-mal option").length === 3);
    const velger = h.querySelector("#ks-mal");
    // Malen for sakens tema står først etter «Velg en mal …».
    assert.ok(velger.options[1].textContent.startsWith("Fakturaspørsmål"));
    const tekst = h.querySelector("#ks-utkast");
    assert.equal(tekst.value, "");
    velger.value = MALER.maler[1].mal_id;
    velger.dispatchEvent(new window.Event("change", { bubbles: true }));
    assert.equal(tekst.value, MALER.maler[1].tekst);
    assert.equal(velger.value, "", "velgeren skal stå klar til neste valg");
    // Hun har skrevet noe selv: neste mal legges TIL, den skriver ikke over.
    tekst.value = "Min egen innledning.";
    velger.value = MALER.maler[0].mal_id;
    velger.dispatchEvent(new window.Event("change", { bubbles: true }));
    assert.equal(tekst.value,
      `Min egen innledning.\n\n${MALER.maler[0].tekst}`);
  });

test("Kundeservice: kilden bærer ingen sendevei", () => {
  // MODULEN SENDER INGENTING, målt på FLATENS kilde. De andre halvdelene
  // av samme dom står i `test_m17_kundeservice.py` (AST, datamodellen,
  // rutene); denne fanger en knapp som kalte et endepunkt som ikke
  // finnes ennå — altså den formen en sendevei ville hatt her først.
  const kilde = readFileSync(
    join(HER, "..", "static", "js", "flater", "kundeservice.js"), "utf8");
  const uten = kilde.replace(/^\s*\/\/.*$/gm, "");
  for (const ord of ["/send", "smtp", "\"sendt\"", "sendSvar"]) {
    assert.ok(!uten.toLowerCase().includes(ord.toLowerCase()),
      `flaten bærer «${ord}» — v1 sender ingenting`);
  }
  const api = readFileSync(
    join(HER, "..", "static", "js", "api.js"), "utf8");
  assert.ok(!/export const sendSvar/.test(api));
});


// KVITTERINGEN SKAL OVERLEVE TEGNINGEN.
//
// Porten finnes fordi det var galt i alle fem flatene i klyngen:
// suksessmeldingen ble satt i skjemaets eget `utfall`, og `last()` bygde
// straks både panelet og skjemaet på nytt. Brukeren trykket, så skjermen
// blinke, og satt igjen uten å vite om det gikk bra. Skjermleseren hørte
// det (`meldLive`), men en seende bruker fikk ingenting.
//
// MUTASJONEN SOM DREPER DENNE: flytt kvitteringen tilbake inn i `kropp`.
test("Kundeservice: kvitteringen og panelet overlever tegningen",
  async () => {
    SVAR = fullSvar();
    SISTE = null;
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    await vent(() => h.querySelector("#ks-handlingstype") !== null);
    h.querySelector("#ks-prioritet").value = "hoy";
    h.querySelector("#ks-tema").value = "faktura";
    h.querySelector("#ks-handlingstype").value = "svar_kreves";
    h.querySelector("#ks-handlingstype").closest("form")
      .dispatchEvent(new window.Event("submit", { cancelable: true }));
    await vent(() => SISTE !== null);
    // NØKKELEN ER `klassifisering_ok`, ikke `klassifiser_ok`. Første
    // utgave ventet på en streng som aldri kom — og siden `vent()` bare
    // RETURNERER falskt uten å kaste, var porten grønn på en flate der
    // kvitteringen aldri ble vist. En `vent()` uten `assert` etterpå er
    // ingen port. (CodeRabbit.)
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.kundeservice.skjema.klassifisering_ok"))),
      "kvitteringen forsvant i tegningen");
    // …OG PANELET STÅR ÅPENT PÅ SAMME RAD. Uten dette måtte brukeren
    // finne fram til raden igjen for hver eneste handling.
    assert.ok(await vent(() => h.querySelector("#ks-handlingstype") !== null),
      "panelet lukket seg etter en klassifisering");
  });

// ---------------------------------------------------------------------
// ARC B kundeservice (160–164): avsenderen, statusen som ord, plattformens
// utfall per utkast — flaten sender fortsatt ingenting.
// ---------------------------------------------------------------------

const AVSENDER = { avsender_navn: "Fjordlys Elektro AS",
  svar_til: "post@fjordlys.example", signatur: "Fjordlys Elektro AS",
  oppdatert: "2026-09-09T09:00:00+00:00" };

test("Kundeservice: uten avsenderprofil sies det høyt, med profil vises den",
  async () => {
    SVAR = fullSvar();
    let h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    assert.ok(h.textContent.includes(t("ui.kundeservice.avsender.ingen")));
    assert.ok(h.querySelector("#ks-avs-navn"), "avsenderskjemaet mangler");
    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    SVAR = { ...fullSvar(),
      "/v1/kundeservice": { ...KOEN, avsenderprofil: AVSENDER } };
    h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    assert.ok(h.textContent.includes(t("ui.kundeservice.avsender.navn")
      .replace("{navn}", "Fjordlys Elektro AS")));
    assert.ok(h.textContent.includes("post@fjordlys.example"));
    assert.equal(h.querySelector("#ks-avs-navn").value, "Fjordlys Elektro AS");
    h = nyHoved();
    visKundeservice(h, ctx(["decisions:read"]));
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    assert.ok(!h.querySelector("#ks-avs-navn"));
  });

test("Kundeservice: avsenderskjemaet sender navn, svar-til og signatur",
  async () => {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => !!h.querySelector("#ks-avs-navn"));
    h.querySelector("#ks-avs-navn").value = "Fjordlys Elektro AS";
    h.querySelector("#ks-avs-svar").value = "post@fjordlys.example";
    h.querySelector("#ks-avs-signatur").value = "Fjordlys";
    SISTE = null;
    h.querySelector("#ks-avs-navn").closest("form")
      .dispatchEvent(new window.Event("submit", { cancelable: true }));
    await vent(() => SISTE && SISTE.sti === "/v1/kundeservice/avsender");
    assert.deepEqual(SISTE.kropp, { avsender_navn: "Fjordlys Elektro AS",
      svar_til: "post@fjordlys.example", signatur: "Fjordlys" });
    assert.ok(SISTE.headers["Idempotency-Key"]);
  });

test("Kundeservice: statusen som ord og plattformens utfall per utkast",
  async () => {
    const utk = { ...UTKASTENE, utkast: [
      { ...UTKASTENE.utkast[0], status: "godkjent",
        bestilling: { utfall: "brudd", oppdrag_id: null, unntak_id: 12,
          bestilt_ts: "2026-09-09T08:00:00+00:00" } }] };
    SVAR = { ...fullSvar(),
      [`/v1/kundeservice/henvendelse/${H1}/utkast`]: utk };
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    await vent(() => h.textContent.includes(utk.utkast[0].tekst));
    assert.ok(h.textContent.includes(t("ui.kundeservice.utkaststatus.godkjent")));
    assert.ok(h.textContent.includes(
      t("ui.kundeservice.bestilling.utfall.brudd")));
    // Et godkjent utkast har ingen dommer igjen å klikke på.
    const dommer = [...h.querySelectorAll("button")]
      .filter((b) => b.textContent === t("ui.kundeservice.knapp.godkjenn"));
    assert.equal(dommer.length, 0);
    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

// EN EKTE LEVERANDØR-ID, ikke fixturens `MSG-2026-0001`. Graphs
// melding-id-er er ~150 tegn base64; med tretten tegn i fixturen hadde
// porten aldri sett det som veltet køen på skjermen 15/9.
// Lengden er en del av fixturen og MÅLES under: første utkast limte
// sammen ~140 tegn og trodde det var «ekte»; skjermen hadde 152.
const GRAPH_ID = "AQMkADAwATM3ZmYBLWI5MWQtZjE3My0wMAItMDAKAEYAAAPy22ernEP6TLc"
  + "AmqUD2XICBwAniNzSc1IFQ53ctzagMWr5AAACAQwAAAAniNzSc1IFQ53ctzagMWr5AAAAB"
  + "WXdfQAAAAniNzSc1IFQ53ctzagMWr5AAAABWXdfQAAAA==";
const MASKE = "a****@accountprotection.microsoft.com";

test("Kundeservice: køen er lesbar med ekte id-er — avsender først, kort"
  + " referanse, hele verdien i title", async () => {
  assert.ok(GRAPH_ID.length > 140, "fixturen har ikke en ekte lengde");
  // Enhetene først: kort merke er hode + hale, korte verdier røres ikke.
  assert.equal(kortref("MSG-2026-0001"), "MSG-2026-0001");
  const k = kortref(GRAPH_ID);
  assert.ok(k.length < 24, `kortref ga ${k.length} tegn`);
  assert.ok(k.startsWith(GRAPH_ID.slice(0, 10)) && k.endsWith(GRAPH_ID.slice(-8)));
  assert.equal(avsenderTekst({ har_avsender: true, avsender_maske: MASKE }),
    MASKE);
  assert.equal(avsenderTekst({ har_avsender: false }),
    t("ui.kundeservice.avsender.ukjent"));

  SVAR = fullSvar();
  const koe = structuredClone(KOEN);
  koe.koe[0] = { ...koe.koe[0], ekstern_ref: GRAPH_ID,
                 har_avsender: true, avsender_maske: MASKE };
  koe.koe[1] = { ...koe.koe[1], har_avsender: false, avsender_maske: null };
  SVAR["/v1/kundeservice"] = koe;
  const h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelectorAll("table tbody tr").length === 2);

  const rader = h.querySelectorAll("table tbody tr");
  // HVEM står først, som radens navn for skjermleseren.
  assert.equal(rader[0].cells[0].tagName, "TH");
  assert.equal(rader[0].cells[0].textContent, MASKE);
  assert.equal(rader[1].cells[0].textContent,
    t("ui.kundeservice.avsender.ukjent"));
  // REFERANSEN STÅR IKKE I KØEN (16/9): den hører til detaljen, kort på
  // skjermen og hel i title — aldri 150 tegn på en rad eller i et hode.
  // MUTASJONEN SOM DREPER DENNE: sett `h.ekstern_ref` som tekst.
  assert.ok(!h.querySelector("table").textContent.includes(GRAPH_ID));
  rader[0].querySelector("button").click();
  const ref = h.querySelector(".hv-ref");
  assert.ok(await vent(() => ref.textContent.includes(kortref(GRAPH_ID))));
  assert.ok(ref.textContent.length < 40,
    `referanselinjen er ${ref.textContent.length} tegn`);
  assert.equal(ref.getAttribute("title"), GRAPH_ID);
  assert.ok(!h.querySelector(".hv-hode").textContent.includes(GRAPH_ID));
  // Kolonneoverskriften finnes, oversatt.
  assert.ok(h.textContent.includes(t("ui.kundeservice.kolonne.avsender")));

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

// STILLE AVSENDERE (204): listen, skjemaet, fjerningen — og at hele settet
// sendes hver gang.
const REGLER = { regler: [
  { regel_id: "r-1", art: "domene", monster: "microsoft.com",
    handlingstype: "til_info", prioritet: "lav", tema: "annet",
    opprettet: "2026-09-15T17:40:00+00:00" },
  { regel_id: "r-2", art: "adresse", monster: "a".repeat(64),
    handlingstype: "nyhetsbrev", prioritet: "lav", tema: "annet",
    opprettet: "2026-09-15T17:41:00+00:00" },
], request_id: "r-s" };

test("Kundeservice: stille avsendere — liste, legg til sender HELE settet,"
  + " adressen vises bare som hash", async () => {
  assert.equal(regelTekst(REGLER.regler[0]),
    `microsoft.com → ${t("ui.kundeservice.handlingstype.til_info")}`);
  assert.ok(!regelTekst(REGLER.regler[1]).includes("a".repeat(20)),
    "en adresseregel viser hele hashen");
  SVAR = fullSvar();
  SVAR["/v1/kundeservice/stilleregler"] = REGLER;
  const h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelectorAll(".brikkerad .brikke").length === 2);
  const tekst = h.textContent;
  assert.ok(tekst.includes(t("ui.kundeservice.stille.tittel")));
  assert.ok(tekst.includes("microsoft.com"));

  h.querySelector("#ks-stille-art").value = "adresse";
  h.querySelector("#ks-stille-monster").value = "NoReply@Leverandor.no";
  h.querySelector("#ks-stille-handling").value = "nyhetsbrev";
  SISTE = null;
  h.querySelector("#ks-stille-monster").closest("form")
    .dispatchEvent(new window.Event("submit", { cancelable: true }));
  await vent(() => SISTE && SISTE.sti === "/v1/kundeservice/stilleregler");
  // HELE SETTET: de to som fantes + den nye. Adressen sendes som TEKST —
  // API-et hasher; den eksisterende adresseregelen går som hash.
  assert.deepEqual(SISTE.kropp, { regler: [
    { art: "domene", monster: "microsoft.com", handlingstype: "til_info" },
    { art: "adresse", monster: "a".repeat(64), handlingstype: "nyhetsbrev" },
    { art: "adresse", monster: "NoReply@Leverandor.no",
      handlingstype: "nyhetsbrev" },
  ] });
  assert.ok(SISTE.headers["Idempotency-Key"]);

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Kundeservice: en adresse under «Domene» avvises med beskjed om hva"
  + " som skal rettes, ikke «prøv igjen»", async () => {
  // Målt i nettleser mot riggen 24/12: serveren svarer 400, og skjemaet
  // sa «Noe gikk galt. Prøv igjen.» — samme innhold gir samme svar.
  SVAR = fullSvar();
  SVAR["/v1/kundeservice/stilleregler"] = REGLER;
  const opprinnelig = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (url.split("?")[0] === "/v1/kundeservice/stilleregler"
        && opts && opts.method === "POST") {
      return { ok: false, status: 400,
               json: async () => ({ feil: "request_feilformet" }) };
    }
    return opprinnelig(url, opts);
  };
  try {
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll(".brikkerad .brikke").length === 2);
    h.querySelector("#ks-stille-monster").value = "per@nordvik.example";
    const skjema = h.querySelector("#ks-stille-monster").closest("form");
    skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
    const varsler = () => [...h.querySelectorAll('[role="alert"]')]
      .map((e) => e.textContent);
    assert.ok(await vent(() => varsler().includes(
      t("ui.kundeservice.stille.ugyldig")), 400), varsler().join(" | "));
    assert.notEqual(t("ui.kundeservice.stille.ugyldig"),
      "ui.kundeservice.stille.ugyldig");
  } finally {
    globalThis.fetch = opprinnelig;
  }
});

test("Kundeservice: fjern-knappen sender settet UTEN regelen", async () => {
  SVAR = fullSvar();
  SVAR["/v1/kundeservice/stilleregler"] = REGLER;
  const h = nyHoved();
  visKundeservice(h, ctx());
  await vent(() => h.querySelectorAll(".brikkerad .brikke-x").length === 2);
  SISTE = null;
  h.querySelectorAll(".brikkerad .brikke-x")[0].click();
  await vent(() => SISTE && SISTE.sti === "/v1/kundeservice/stilleregler");
  assert.deepEqual(SISTE.kropp, { regler: [
    { art: "adresse", monster: "a".repeat(64), handlingstype: "nyhetsbrev" },
  ] });
});

test("Kundeservice: en lesende økt ser reglene, men verken skjema eller"
  + " fjern-knapp", async () => {
  SVAR = fullSvar();
  SVAR["/v1/kundeservice/stilleregler"] = REGLER;
  const h = nyHoved();
  visKundeservice(h, ctx(["decisions:read", "kundeservice:innhold"]));
  assert.ok(await vent(
    () => h.querySelectorAll(".brikkerad .brikke").length === 2));
  assert.ok(!h.querySelector("#ks-stille-monster"));
  assert.equal(h.querySelectorAll(".brikkerad .brikke-x").length, 0);
});

test("Kundeservice: ingen skriving før regellisten er lastet — «[] + den"
  + " nye» skal aldri sendes", async () => {
  // GET-en for reglene henger til vi slipper den.
  let slipp;
  const henger = new Promise((r) => { slipp = r; });
  SVAR = fullSvar();
  const opprinnelig = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (url.split("?")[0] === "/v1/kundeservice/stilleregler"
        && !(opts && opts.method === "POST")) {
      await henger;
      return { ok: true, status: 200, json: async () => REGLER };
    }
    return opprinnelig(url, opts);
  };
  try {
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => !!h.querySelector("#ks-stille-monster"));
    const knapp = h.querySelector("#ks-stille-monster").closest("form")
      .querySelector('button[type="submit"]');
    assert.ok(knapp.disabled, "knappen er åpen før listen er lastet");
    h.querySelector("#ks-stille-monster").value = "x.no";
    SISTE = null;
    h.querySelector("#ks-stille-monster").closest("form")
      .dispatchEvent(new window.Event("submit", { cancelable: true }));
    await vent(() => false, 10);
    assert.equal(SISTE, null, "en innsending gikk før listen var lastet");
    slipp();
    await vent(() => !knapp.disabled);
    assert.ok(!knapp.disabled, "knappen låses ikke opp etter lasting");
  } finally {
    globalThis.fetch = opprinnelig;
  }
});

// ---------------------------------------------------------------------
// KØEN OG DETALJEN ETTER 16/9: det stille samlet, gamle funn borte fra
// klassifiserte rader, detaljen i køens plass, kundeteksten lesbar.
// ---------------------------------------------------------------------

const H3 = "33333333-3333-3333-3333-333333333333";

test("Kundeservice: til info samles under køen, og et gammelt"
  + " uklassifisert-funn vises ikke på en klassifisert rad", async () => {
  // Enhetene først. Funnet fra forrige sveip faller bort når raden har
  // fått en dom; de andre funnene består.
  assert.deepEqual(funnFor({ prioritet: "lav",
    apne_funn: ["uklassifisert_over_grense", "ubesvart_over_grense"] }),
    ["ubesvart_over_grense"]);
  assert.deepEqual(funnFor({ prioritet: null,
    apne_funn: ["uklassifisert_over_grense"] }),
    ["uklassifisert_over_grense"]);
  const stille = { prioritet: "lav", tema: "annet", handlingstype: "til_info",
    i_unntakskoe: false, apne_funn: ["uklassifisert_over_grense"] };
  assert.equal(trengerMenneske(stille), false);
  assert.equal(trengerMenneske({ ...stille, handlingstype: "nyhetsbrev" }),
    false);
  assert.equal(trengerMenneske({ ...stille, handlingstype: "svar_kreves" }),
    true);
  assert.equal(trengerMenneske({ ...stille, i_unntakskoe: true }), true);
  assert.equal(trengerMenneske({ ...stille,
    apne_funn: ["ubesvart_over_grense"] }), true);
  assert.equal(trengerMenneske({ ...stille, prioritet: null }), true);

  SVAR = fullSvar();
  const koe = structuredClone(KOEN);
  koe.koe.push({ ...koe.koe[0], henvendelse_id: H3,
    ekstern_ref: "MSG-2026-0003", prioritet: "lav", tema: "annet",
    handlingstype: "til_info", klassifisert_av: "regel",
    apne_funn: ["uklassifisert_over_grense"] });
  SVAR["/v1/kundeservice"] = koe;
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 3));
  const tabeller = h.querySelectorAll("table");
  assert.equal(tabeller.length, 2);
  assert.equal(tabeller[0].querySelectorAll("tbody tr").length, 2);
  const gruppe = h.querySelector("details.ks-stille-gruppe");
  assert.ok(gruppe && gruppe.contains(tabeller[1]));
  assert.ok(gruppe.querySelector("summary").textContent.includes("1"));
  // MUTASJONEN SOM DREPER DENNE: fjern filteret i `funnFor`.
  assert.ok(!tabeller[1].textContent.includes(
    t("ui.kundeservice.merke_uklassifisert")),
    "et gammelt funn står på en klassifisert rad");
  // …mens den ekte uklassifiserte raden bærer merket.
  assert.ok(tabeller[0].textContent.includes(
    t("ui.kundeservice.merke_uklassifisert")));
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Kundeservice: detaljen bytter plass med køen, og «Tilbake» gir"
  + " plassen tilbake", async () => {
  SVAR = fullSvar();
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  const koe = h.querySelector(".ks-koe");
  const detalj = h.querySelector(".hv-detalj-innhold");
  assert.equal(koe.hidden, false);
  assert.equal(detalj.hidden, true);
  // I SAMME SEKSJON som køen — før hang panelet under hver eneste fane.
  assert.equal(koe.closest("section"), detalj.closest("section"));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  assert.ok(await vent(() => !detalj.hidden && koe.hidden));
  assert.ok(await vent(() => h.textContent.includes(INNHOLD.emne)));
  assert.equal(h.querySelector(".hv-emne").textContent, INNHOLD.emne);
  const tilbake = h.querySelector(".hv-tilbake");
  assert.equal(tilbake.textContent, t("ui.kundeservice.koe.tilbake"));
  tilbake.click();
  assert.equal(detalj.hidden, true);
  assert.equal(koe.hidden, false);
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Kundeservice: A åpnet, så B — A-teksten som kom sist står ikke"
  + " under B", async () => {
  SVAR = fullSvar();
  let slippA;
  SVAR[`/v1/kundeservice/henvendelse/${H1}/innhold`] =
    new Promise((r) => { slippA = r; });
  SVAR[`/v1/kundeservice/henvendelse/${H2}/innhold`] =
    { henvendelse_id: H2, emne: "Emne B", kropp: "Kropp B", request_id: "r" };
  SVAR[`/v1/kundeservice/henvendelse/${H2}/utkast`] =
    { henvendelse_id: H2, utkast: [], request_id: "r" };
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  const apne = [...h.querySelectorAll("tbody button")].filter(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne"));
  apne[0].click();
  apne[1].click();
  assert.ok(await vent(() => h.textContent.includes("Kropp B")));
  // Nå kommer A-svaret — for sent. MUTASJONEN SOM DREPER DENNE: fjern
  // `fortsatt(hid)`-vernet i `apne`.
  slippA(INNHOLD);
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(h.querySelector(".hv-emne").textContent, "Emne B");
  assert.ok(!h.textContent.includes(INNHOLD.kropp),
    "A-teksten står under B");
  // …og utkastlisten er B sin (tom), ikke A sin.
  assert.ok(!h.textContent.includes(UTKASTENE.utkast[0].tekst));
});

// E-POSTMODULENS LESEVISNING, SPEILET (#475) — eiers ord 16/9: «samme
// feil som ble meldt under e-post modulen».
test("Kundeservice: kundeteksten vises renset som i e-postmodulen, og"
  + " bryteren viser originalen", async () => {
  const raa = "Hei\n\n\n\nVis i nettleseren <https://t.example.com/r/?id=1>"
    + " [https://cdn.example.net/b.png]\n\nDin konto er klar\n"
    + "https://t.example.com/bare\nMvh";
  SVAR = fullSvar();
  SVAR[`/v1/kundeservice/henvendelse/${H1}/innhold`] =
    { ...INNHOLD, kropp: raa };
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  const kropp = h.querySelector(".hv-tekst");
  assert.ok(await vent(() => kropp.textContent.includes("Din konto")));
  // Renset: ingen adresser, ingen bildestøy, malens luft samlet —
  // NØYAKTIG det e-postmodulen viser for samme tekst.
  assert.equal(kropp.textContent, lesbarTekst(raa));
  assert.ok(!kropp.textContent.includes("https://"));
  assert.equal(kropp.textContent, "Hei\n\nVis i nettleseren\n\nDin konto er klar\nMvh");
  // Bryteren VEKSLER: originalen, så den rensede igjen — aldri begge.
  const bytt = [...h.querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.meldinger.vis_raa"));
  assert.ok(bytt, "bryteren mangler selv om rensingen tok noe");
  bytt.click();
  assert.equal(kropp.textContent, raa);
  assert.equal(bytt.getAttribute("aria-pressed"), "true");
  assert.equal(bytt.textContent, t("ui.epost.meldinger.vis_lesbar"));
  bytt.click();
  assert.equal(kropp.textContent, lesbarTekst(raa));
  assert.equal(h.querySelectorAll(".hv-tekst").length, 1);
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Kundeservice: en tekst uten støy har ingen bryter", async () => {
  SVAR = fullSvar();
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  assert.ok(await vent(() => h.textContent.includes(INNHOLD.kropp)));
  const bytt = [...h.querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.epost.meldinger.vis_raa"));
  assert.ok(!bytt || bytt.closest("[hidden]"), "bryter uten grunn");
});

// «GODKJENN SVARET» ER ETT KLIKK (#490 speilet): lagre + godkjenn. Flaten
// sender fortsatt ingenting — godkjent er en tilstand plattformen leser,
// og knappen heter det den gjør.
test("Kundeservice: «Godkjenn svaret» lagrer og godkjenner i ett; «Lagre"
  + " utkast» lagrer bare", async () => {
  SVAR = fullSvar();
  const h = nyHoved();
  SVAR_POST[`/v1/kundeservice/henvendelse/${H1}/utkast/ny`] =
    { henvendelse_id: H1, utkast_id: "u-9" };
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  assert.ok(await vent(() => h.querySelector("#ks-utkast") !== null));
  const felt = h.querySelector("#ks-utkast");
  const skjema = felt.closest("form");
  const send = skjema.querySelector('button[type="submit"]');
  assert.equal(send.textContent, t("ui.kundeservice.knapp.godkjenn_svar"));
  assert.ok(send.classList.contains("primar"));
  felt.value = "Vi krediterer 2000.";
  skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
  assert.ok(await vent(() => KALL.some(
    (k) => k.metode === "POST" && k.sti.endsWith("/utkast/u-9/dom"))),
    "godkjenningen ble aldri sendt");
  const dom = KALL.filter((k) => k.sti.endsWith("/utkast/u-9/dom"));
  assert.equal(dom.length, 1);
  assert.equal(SISTE.kropp.status, "godkjent");
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kundeservice.svar.sendt_ok"))));
  // …og «Lagre utkast» ved siden av lagrer UTEN dom.
  KALL.length = 0;
  felt.value = "Skriver ferdig senere.";
  const lagre = [...skjema.querySelectorAll("button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.utkast"));
  lagre.click();
  assert.ok(await vent(() => KALL.some(
    (k) => k.metode === "POST" && k.sti.endsWith("/utkast/ny"))));
  await new Promise((r) => setTimeout(r, 5));
  assert.ok(!KALL.some((k) => k.sti.endsWith("/dom")),
    "«Lagre utkast» godkjente");
  assert.equal(felt.value, "");
});

// AVSLUTTEDE UTKAST ER SPOR (#490 speilet): sammenklappet under det
// som venter. Unntakskøen og lukkingen ligger også sammenklappet.
test("Kundeservice: avsluttede utkast og de sjeldne handlingene er"
  + " sammenklappet", async () => {
  SVAR = fullSvar();
  SVAR[`/v1/kundeservice/henvendelse/${H1}/utkast`] = {
    henvendelse_id: H1, request_id: "r",
    utkast: [
      UTKASTENE.utkast[0],
      { ...UTKASTENE.utkast[0], utkast_id: "u-2", tekst: "Forkastet tekst",
        status: "forkastet" },
      { ...UTKASTENE.utkast[0], utkast_id: "u-3", tekst: "Sendt tekst",
        status: "sendt" },
    ] };
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  assert.ok(await vent(() => h.textContent.includes("Sendt tekst")));
  const gruppe = h.querySelector(".hv-utkast details");
  assert.ok(gruppe, "de avsluttede ligger ikke sammenklappet");
  assert.ok(gruppe.querySelector("summary").textContent.includes("2"));
  assert.ok(gruppe.textContent.includes("Forkastet tekst"));
  assert.ok(gruppe.textContent.includes("Sendt tekst"));
  assert.ok(!gruppe.textContent.includes(UTKASTENE.utkast[0].tekst),
    "det som venter ligger sammen med sporene");
  // BARE MELDINGEN OG SVARET STÅR FRAMME (eier 4/12: «mye
  // informasjon»). Alt annet ligger bak ÉN linje, lukket: hvem som har
  // saken, sporet, klassifiseringen, unntakskøen og lukkingen.
  const mer = h.querySelector("details.hv-mer");
  assert.ok(mer && !mer.open, "«Mer om saken» sto åpen");
  assert.equal(mer.querySelector("summary").textContent,
    t("ui.kundeservice.detalj.mer"));
  assert.ok(mer.querySelector("#ks-koe"));
  assert.ok(mer.textContent.includes(
    t("ui.kundeservice.knapp.lukk_besvart")));
  assert.ok(mer.querySelector(".hv-hvem") && mer.querySelector(".hv-spor"));
  // Utenfor den: hodet (emne og brikker), meldingen og svaret — ikke mer.
  const innhold = h.querySelector(".hv-detalj-innhold");
  assert.deepEqual([...innhold.children].map((n) => n.className), [
    "hv-topp", "hv-hode", "hv-rutenett", "hv-flere hv-mer"]);
  // …og «Lag tilbud» (270) under svaret, for henvendelsen som ber om pris.
  assert.deepEqual([...h.querySelector(".hv-handlinger").children]
    .map((n) => n.tagName), ["H4", "FORM", "DIV"]);
  assert.equal(h.querySelector(".hv-handlinger .hv-tilbud button")
    .textContent, t("ui.kundeservice.lag_tilbud"));
  assert.equal(h.querySelector(".hv-hode details"), null);
  const klass = mer.querySelector("details.hv-klass");
  assert.ok(klass.querySelector("form.kv-skjema-linje #ks-prioritet"));
  // (Åpen eller lukket følger om henvendelsen er klassifisert; det måles
  // i «skjemaet bærer ikke forrige henvendelses dom».)
  assert.ok(klass.querySelector("button[type=submit]").classList
    .contains("knapp"), "knappen sto ustilet");
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Kundeservice: feiler godkjenningen etter lagringen, godkjenner"
  + " neste klikk SAMME utkast — det lagres ikke et til", async () => {
  SVAR = fullSvar();
  SVAR["/v1/kundeservice/stilleregler"] = REGLER;
  const h = nyHoved();
  const NY = `/v1/kundeservice/henvendelse/${H1}/utkast/ny`;
  const DOM = "/v1/kundeservice/utkast/u-9/dom";
  SVAR_POST[NY] = { henvendelse_id: H1, utkast_id: "u-9" };
  SVAR_POST[DOM] = { __status: 503 };
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  assert.ok(await vent(() => h.querySelector("#ks-utkast") !== null));
  const felt = h.querySelector("#ks-utkast");
  const skjema = felt.closest("form");
  felt.value = "Vi krediterer 2000.";
  skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
  // DETALJENS egen feillinje — ikke en hvilken som helst alert i flaten.
  assert.ok(await vent(
    () => h.querySelector('.hv-detalj [role="alert"]') !== null),
    "feilen ble ikke vist");
  assert.equal(KALL.filter((k) => k.sti === NY).length, 1);
  assert.equal(KALL.filter((k) => k.sti === DOM).length, 1);
  // Andre klikk, samme tekst: godkjenningen går igjen — lagringen IKKE.
  // MUTASJONEN SOM DREPER DENNE: fjern `lagret`-minnet i `send`.
  SVAR_POST[DOM] = { ok: true };
  skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kundeservice.svar.sendt_ok"))));
  assert.equal(KALL.filter((k) => k.sti === NY).length, 1,
    "et utkast til ble lagret");
  assert.equal(KALL.filter((k) => k.sti === DOM).length, 2);
});

// 206: EMNET I KØEN — som radens navn, når økten har innholdsscopet.
test("Kundeservice: med emne på radene er emnet radens navn, avsenderen"
  + " ved siden av", async () => {
  SVAR = fullSvar();
  const koe = structuredClone(KOEN);
  koe.koe[0].emne = "Faktura stemmer ikke";
  koe.koe[1].emne = null;
  SVAR["/v1/kundeservice"] = koe;
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  const rader = h.querySelectorAll("table tbody tr");
  assert.equal(rader[0].cells[0].tagName, "TH");
  assert.equal(rader[0].cells[0].getAttribute("scope"), "row");
  assert.equal(rader[0].cells[0].textContent, "Faktura stemmer ikke");
  assert.equal(rader[0].cells[1].textContent, avsenderTekst(koe.koe[0]));
  // Et emne som ikke lot seg lese står som strek, ikke som avsenderen
  // to ganger.
  assert.equal(rader[1].cells[0].textContent, "—");
  assert.equal(h.querySelector('th[scope="col"]').textContent,
    t("ui.kundeservice.detalj.emne"));
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

// 207: KØEN SIER OM PLATTFORMEN HAR FULLMAKT til å sende — som ord.
test("Kundeservice: uten fullmakt sier avsenderfanen det høyt; med, stille"
  + " bekreftelse", async () => {
  for (const [fullmakt, nokkel] of [
    [false, "ui.kundeservice.avsender.fullmakt_nei"],
    [true, "ui.kundeservice.avsender.fullmakt_ja"]]) {
    SVAR = fullSvar();
    const koe = structuredClone(KOEN);
    koe.sammendrag.svar_fullmakt = fullmakt;
    SVAR["/v1/kundeservice"] = koe;
    const h = nyHoved();
    visKundeservice(h, ctx());
    assert.ok(await vent(
      () => h.querySelectorAll("table tbody tr").length === 2));
    assert.ok(h.textContent.includes(t(nokkel)), `mangler ${nokkel}`);
    // 231: varselet i detaljen STÅR SKJULT der svaret går fra postboksen,
    // så det som teller er om et varsel er SYNLIG.
    const synlig = (rot, sel) => [...rot.querySelectorAll(sel)]
      .some((x) => !x.hidden);
    assert.equal(synlig(h, ".kpi-kort .hv-varsel"), !fullmakt);
    // …og i detaljen: «Godkjenn svaret» er AVSLÅTT uten fullmakt, «Lagre
    // utkast» står — utkastet er menneskets. MUTASJONEN SOM DREPER DENNE:
    // fjern `uKnapp.disabled = true` i detaljpanel.
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    assert.ok(await vent(() => h.querySelector("#ks-utkast") !== null));
    const skjema = h.querySelector("#ks-utkast").closest("form");
    assert.equal(skjema.querySelector('button[type="submit"]').disabled,
      !fullmakt);
    const lagre = [...skjema.querySelectorAll("button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.utkast"));
    assert.equal(lagre.disabled, false);
    assert.equal(synlig(skjema, ".hv-varsel"), !fullmakt);
    // …og lagringen VIRKER uten fullmakt (CodeRabbit): handleren venter
    // ikke på godkjenn-knappen. MUTASJONEN: sjekk `uKnapp.disabled` i
    // «Lagre utkast»-handleren.
    KALL.length = 0;
    h.querySelector("#ks-utkast").value = "Skriver ferdig senere.";
    lagre.click();
    assert.ok(await vent(() => KALL.some(
      (k) => k.metode === "POST" && k.sti.endsWith("/utkast/ny"))),
      "utkastet ble ikke lagret");
    assert.ok(!KALL.some((k) => k.sti.endsWith("/dom")));
  }
});

// 208: GJENVALGET der varsellinjen står — for den med policy:activate,
// bare mens policyen er urørt; sender de valgte navnene, aldri policy.
test("Kundeservice: uten fullmakt og med policy:activate står boksene der,"
  + " og «Gi fullmakten» sender de valgte navnene", async () => {
  SVAR = fullSvar();
  const koe = structuredClone(KOEN);
  koe.sammendrag.svar_fullmakt = false;
  SVAR["/v1/kundeservice"] = koe;
  SVAR["/v1/firma/fullmakter"] = { bransje: "tjenestebedrift", valgte: [],
    lov: ["kampanje-send", "kundeservice-svar", "purring-inkassovarsel",
          "tilbud-generer"], kan_velge_om: true, request_id: "r-f" };
  const h = nyHoved();
  visKundeservice(h, ctx(["decisions:read", "kundeservice:innhold",
                         "bestilling:opprett", "policy:activate"]));
  assert.ok(await vent(() => h.querySelector("#ks-fm-kundeservice-svar")));
  const kunde = h.querySelector("#ks-fm-kundeservice-svar");
  assert.equal(kunde.checked, true);
  assert.equal(h.querySelectorAll('input[name="fullmakter"]').length, 4);
  h.querySelector("#ks-fm-kampanje-send").checked = true;
  const skjema = kunde.closest("form");
  skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
  assert.ok(await vent(() => KALL.some(
    (k) => k.metode === "POST" && k.sti === "/v1/firma/fullmakter")));
  assert.deepEqual(SISTE.kropp, { fullmakter: ["kundeservice-svar",
                                               "kampanje-send"] });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kundeservice.fullmakt.ok"))));
  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Kundeservice: med historikk vises ingen bokser — bare veien via"
  + " policyen; uten policy:activate hentes ingenting", async () => {
  SVAR = fullSvar();
  const koe = structuredClone(KOEN);
  koe.sammendrag.svar_fullmakt = false;
  SVAR["/v1/kundeservice"] = koe;
  SVAR["/v1/firma/fullmakter"] = { bransje: "tjenestebedrift",
    valgte: [], lov: [], kan_velge_om: false, request_id: "r-f" };
  let h = nyHoved();
  visKundeservice(h, ctx(["decisions:read", "kundeservice:innhold",
                         "bestilling:opprett", "policy:activate"]));
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kundeservice.fullmakt.historikk"))));
  assert.equal(h.querySelectorAll('input[name="fullmakter"]').length, 0);
  h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(
    () => h.querySelectorAll("table tbody tr").length === 2));
  await new Promise((r) => setTimeout(r, 5));
  assert.ok(!KALL.some((k) => k.sti === "/v1/firma/fullmakter"),
    "fullmaktene ble hentet uten scope for å sette dem");
});


// 231: SVARET GÅR FRA POSTBOKSEN SAKEN KOM INN PÅ. Funnet i drift 26.11:
// et svar på en Gmail-sak gikk fra plattformens adresse.
test("Kundeservice: en sak fra en postboks som kan sende besvares DERFRA,"
  + " uten fullmakt og uten godkjenningsrunde", async () => {
  const koe = structuredClone(KOEN);
  koe.koe[0].svarpostboks = "felles@gmail.example";
  koe.sammendrag.svar_fullmakt = false;
  SVAR = { ...fullSvar(), "/v1/kundeservice": koe };
  KALL = [];
  const h = nyHoved();
  SVAR_POST[`/v1/kundeservice/henvendelse/${H1}/svar-fra-postboks`] =
    { henvendelse_id: H1, utkast_id: "u-p", postboks: "felles@gmail.example",
      status: "sendes", ny: true };
  visKundeservice(h, ctx(["decisions:read", "kundeservice:innhold",
                          "bestilling:opprett", "epost:utkast:behandle"]));
  assert.ok(await vent(
    () => h.querySelectorAll(".ks-koe table tbody tr").length === 2));
  [...h.querySelectorAll("tbody button")].find(
    (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
  assert.ok(await vent(() => h.querySelector("#ks-utkast") !== null));
  const felt = h.querySelector("#ks-utkast");
  const skjema = felt.closest("form");
  const send = skjema.querySelector('button[type="submit"]');
  const ventet = t("ui.kundeservice.knapp.send_fra")
    .replace("{postboks}", "felles@gmail.example");
  assert.equal(send.textContent, ventet);
  assert.equal(send.disabled, false, "fullmakten gjelder ikke eget svar");
  assert.ok(skjema.textContent.includes("felles@gmail.example"));
  assert.ok(skjema.querySelector(".hv-varsel").hidden);
  felt.value = "Takk, vi ser på det.";
  KALL.length = 0;
  skjema.dispatchEvent(new window.Event("submit", { cancelable: true }));
  assert.ok(await vent(() => KALL.some((k) => k.metode === "POST"
    && k.sti.endsWith("/svar-fra-postboks"))));
  assert.deepEqual(SISTE.kropp, { tekst: "Takk, vi ser på det." });
  assert.ok(SISTE.headers["Idempotency-Key"]);
  assert.ok(!KALL.some((k) => k.sti.endsWith("/utkast/ny")
    || k.sti.endsWith("/dom")), "postboksveien gikk via godkjenningen");
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kundeservice.svar.postboks_ok")
      .replace("{postboks}", "felles@gmail.example"))));
});

test("Kundeservice: uten postboks — eller uten e-postscopet — er veien"
  + " husets, og knappen sier det", async () => {
  for (const [pb, scopes] of [
    [null, ["decisions:read", "kundeservice:innhold", "bestilling:opprett",
            "epost:utkast:behandle"]],
    ["felles@gmail.example", ["decisions:read", "kundeservice:innhold",
                              "bestilling:opprett"]]]) {
    const koe = structuredClone(KOEN);
    koe.koe[0].svarpostboks = pb;
    SVAR = { ...fullSvar(), "/v1/kundeservice": koe };
    KALL = [];
    const h = nyHoved();
    visKundeservice(h, ctx(scopes));
    assert.ok(await vent(
      () => h.querySelectorAll(".ks-koe table tbody tr").length === 2));
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    assert.ok(await vent(() => h.querySelector("#ks-utkast") !== null));
    const skjema = h.querySelector("#ks-utkast").closest("form");
    assert.equal(skjema.querySelector('button[type="submit"]').textContent,
      t("ui.kundeservice.knapp.godkjenn_svar"));
    assert.ok(skjema.textContent.includes(
      t("ui.kundeservice.svarvei.huset")));
  }
});

test("Kundeservice: «Sendte svar» viser adressen hvert svar gikk fra",
    async () => {
  SVAR = { ...fullSvar(), "/v1/kundeservice/sendte": { sendte: [
    { henvendelse_id: H1, handling: "svar.sendt", via: "postboks",
      postboks: "felles@gmail.example", mottaker_maske: null,
      ts: "2026-11-26T10:52:00+00:00", lukket_utfall: "besvart",
      hvem: { type: "bruker", navn: "Kari Nordmann" }, emne: "Test" },
    { henvendelse_id: H2, handling: "svar.sendt", via: "huset",
      postboks: null, mottaker_maske: "e***@gmail.com",
      ts: "2026-11-26T09:00:00+00:00", lukket_utfall: "besvart",
      hvem: { type: "agent", navn: "m17" }, emne: "Faktura" },
    { henvendelse_id: H2, handling: "svar.feilet", via: "postboks",
      postboks: "felles@gmail.example", grunn: "sendetilgang_avvist",
      ts: "2026-11-25T09:00:00+00:00", lukket_utfall: null,
      hvem: { type: "bruker", navn: "Kari Nordmann" }, emne: "Faktura" }] } };
  KALL = [];
  const h = nyHoved();
  visKundeservice(h, ctx());
  assert.ok(await vent(() => h.querySelector(".ks-sendte table")));
  const rader = [...h.querySelectorAll(".ks-sendte tbody tr")]
    .map((r) => [...r.cells].map((c) => c.textContent));
  assert.equal(rader.length, 3);
  assert.deepEqual(rader[0].slice(0, 3), ["Test",
    t("ui.kundeservice.sendte.sendt"), "felles@gmail.example"]);
  assert.equal(rader[1][2], t("ui.kundeservice.sendte.fra_huset"));
  assert.equal(rader[1][3], "e***@gmail.com");
  assert.ok(rader[2][1].includes(t("ui.kundeservice.sendte.feilet"))
    && rader[2][1].includes("sendetilgang_avvist"));
  assert.equal(rader[0][4], "Kari Nordmann");
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});


// EIERS VEDTAK 27/11: «Bare kobling, ingen modell». Saken sier hva
// firmaet alt vet om avsenderen — med grunnen på hver linje.
const KOBLINGER = {
  kunde: { part_id: "p1", part_ref: "K-1", navn: "Nordvik Bygg AS",
           grunn: "avsender" },
  fakturaer: [
    { fordring_id: "f1", fakturanummer: "F-1043", kunde: "Annen AS",
      rest_ore: 450000, belop_ore: 450000, forfall: "2026-11-15",
      dogn_over_forfall: 12, status: "apen", trinn_navn: "Purring 1",
      grunn: "nummer" },
    { fordring_id: "f2", fakturanummer: "F-1050", kunde: "Nordvik Bygg AS",
      rest_ore: 125050, belop_ore: 200000, forfall: "2026-11-30",
      dogn_over_forfall: -3, status: "apen", trinn_navn: null,
      grunn: "kunde" }],
  tilbud: [{ tilbud_id: "t1", kunde: "Nordvik Bygg AS", sum_ore: 1200000,
             valuta: "NOK", status: "godkjent", gyldig_til: "2026-12-01",
             grunn: "kunde" }],
  flere_fakturaer: false, sett: { kunde: true, okonomi: true },
};

test("Kundeservice: koblingsboksen sier hvem, hva som står åpent, og hvorfor",
  () => {
    const b = koblingsboks(KOBLINGER);
    const tekst = b.textContent;
    assert.ok(tekst.includes("Nordvik Bygg AS"));
    assert.ok(tekst.includes(t("ui.kundeservice.kobling.grunn.avsender")));
    const linjer = [...b.querySelectorAll("li")].map((l) => l.textContent);
    // Fakturaen NEVNT i e-posten står først, og sier hvorfor.
    assert.ok(linjer[0].includes("F-1043"));
    assert.ok(linjer[0].includes("4500,00"));
    assert.ok(linjer[0].includes("Purring 1"));
    assert.ok(linjer[0].includes(t("ui.kundeservice.kobling.grunn.nummer")));
    assert.ok(linjer[1].includes(t("ui.kundeservice.kobling.grunn.kunde")));
    assert.ok(linjer[2].includes("01.12.2026"));
    // Ingenting undersøkt: ingen boks, ikke en tom en.
    assert.equal(koblingsboks({ sett: { kunde: false, okonomi: false } }),
                 null);
    // Undersøkt, ingen kunde: én setning om hvordan man kobler.
    const ukjent = koblingsboks({ kunde: null, fakturaer: [], tilbud: [],
      sett: { kunde: true, okonomi: true } });
    assert.ok(ukjent.textContent.includes(
      t("ui.kundeservice.kobling.ukjent_avsender")));
  });

test("Kundeservice: koblingen vises i saken når den åpnes, axe rent",
  async () => {
    SVAR = { ...fullSvar(),
      [`/v1/kundeservice/henvendelse/${H1}/koblinger`]: KOBLINGER };
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    await vent(() => h.querySelector(".hv-kobling"));
    const boks = h.querySelector(".hv-kobling");
    assert.ok(boks, "koblingen kom ikke på skjermen");
    // Over kundens tekst — det er det man trenger FØR man svarer.
    assert.ok(boks.compareDocumentPosition(h.querySelector(".hv-tekst"))
      & Node.DOCUMENT_POSITION_FOLLOWING);
    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Kundeservice: ukjent avsender kobles til en kunde fra saken — ny eller eksisterende",
  async () => {
    const d = { kunde: null, fakturaer: [], tilbud: [], kan_kobles: true,
      avsender_navn: "Siri Fjord", sett: { kunde: true, okonomi: true } };
    const kall = [];
    let ferdig = 0;
    const valg = { kanKoble: true, kanSeKunder: true,
      paaUautorisert: () => {},
      koble: async (k) => { kall.push(k); return { part_id: "p9" }; },
      ferdig: () => { ferdig += 1; } };
    SVAR = { "/v1/parter": { parter: [
      { part_id: "p1", navn: "Nordvik Bygg AS", aktiv: true },
      { part_id: "p2", navn: "Gammel AS", aktiv: false }] } };
    const h = nyHoved();
    const b = koblingsboks(d, valg);
    h.append(b);
    const felt = b.querySelector("#ks-koble-kunde");
    // Navnet avsenderen satte på seg selv står ferdig utfylt.
    assert.equal(felt.value, "Siri Fjord");
    // Et nytt navn oppretter kunden.
    b.querySelector("form").requestSubmit();
    await vent(() => ferdig === 1);
    assert.deepEqual(kall[0], { navn: "Siri Fjord" });
    // Et navn fra lista kobler til DEN kunden (store/små bokstaver likegyldig).
    const b2 = koblingsboks(d, valg);
    h.append(b2);
    b2.querySelector("#ks-koble-kunde").value = "nordvik bygg as";
    b2.querySelector("form").requestSubmit();
    await vent(() => ferdig === 2);
    assert.deepEqual(kall[1], { part_id: "p1" });
    // En avviklet kunde velges ikke — samme navn blir en ny kunde.
    const b3 = koblingsboks(d, valg);
    h.append(b3);
    b3.querySelector("#ks-koble-kunde").value = "Gammel AS";
    b3.querySelector("form").requestSubmit();
    await vent(() => ferdig === 3);
    assert.deepEqual(kall[2], { navn: "Gammel AS" });
    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    // Uten part:administrer: bare teksten, ikke skjemaet.
    const lese = koblingsboks(d, { kanKoble: false });
    assert.equal(lese.querySelector("form"), null);
    assert.ok(lese.textContent.includes(
      t("ui.kundeservice.kobling.ukjent_avsender")));
  });

// RYDDINGEN 2/12. Mutasjoner som dreper disse: la de tre oppsettsdelene
// bli egne faner igjen, vis masken når navnet følger med, send bare den
// nye regelen (da slettes de gamle), vis knappen uten skriverett.
test("Kundeservice: fem faner — oppsettet står samlet under Innstillinger",
  async () => {
    SVAR = fullSvar();
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 2);
    const faner = [...h.querySelectorAll(
      ".kpi-kort-liste.en-kolonne > section > h2")].map((x) => x.textContent);
    assert.deepEqual(faner, [t("ui.kundeservice.oversikt.tittel"),
      t("ui.kundeservice.koe.tittel"), t("ui.kundeservice.sendte.tittel"),
      t("ui.kundeservice.mal.tittel"), t("ui.kundeservice.innstillinger")]);
    const inn = h.querySelector(".ks-innstillinger");
    assert.ok(inn.textContent.includes(t("ui.kundeservice.stille.tittel")));
    assert.ok(inn.textContent.includes(t("ui.kundeservice.avsender.tittel")));
  });

test("Kundeservice: navnet vises når det følger med, ellers masken", () => {
  assert.equal(avsenderTekst({ har_avsender: true,
    avsender_maske: "k****@acme.example", avsender_navn: "Kari Hansen" }),
    "Kari Hansen");
  assert.equal(avsenderTekst({ har_avsender: true,
    avsender_maske: "k****@acme.example", avsender_navn: null }),
    "k****@acme.example");
});

test("Kundeservice: ett trykk gjør avsenderen stille, og de gamle reglene står",
  async () => {
    const GAMMEL = { regel_id: "r1", art: "domene", monster: "nyhet.example",
      handlingstype: "nyhetsbrev" };
    SVAR = { ...fullSvar(),
      "/v1/kundeservice": { ...KOEN, koe: [{ ...KOEN.koe[0],
        har_avsender: true, avsender_maske: "g****@google.example" }] },
      "/v1/kundeservice/stilleregler": { regler: [GAMMEL] } };
    SISTE = null;
    const h = nyHoved();
    visKundeservice(h, ctx());
    await vent(() => h.querySelectorAll("table tbody tr").length === 1);
    [...h.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne")).click();
    const finn = () => [...h.querySelectorAll("button")].find(
      (b) => b.textContent === t("ui.kundeservice.stille.gjor"));
    await vent(() => finn());
    finn().click();
    await vent(() => SISTE !== null);
    assert.equal(SISTE.sti, "/v1/kundeservice/stilleregler");
    assert.deepEqual(SISTE.kropp.regler, [
      { art: "domene", monster: "nyhet.example", handlingstype: "nyhetsbrev" },
      { art: "adresse", monster: "a".repeat(64), handlingstype: "til_info" }]);
    assert.ok(SISTE.headers["Idempotency-Key"]);

    // Uten skriverett finnes knappen ikke.
    SVAR = { ...SVAR };
    const les = nyHoved();
    visKundeservice(les, ctx(["decisions:read", "kundeservice:innhold"]));
    await vent(() => les.querySelectorAll("table tbody tr").length === 1);
    const apne = [...les.querySelectorAll("tbody button")].find(
      (b) => b.textContent === t("ui.kundeservice.knapp.apne"));
    if (apne) apne.click();
    await new Promise((r) => setTimeout(r, 20));
    assert.equal([...les.querySelectorAll("button")].find(
      (b) => b.textContent === t("ui.kundeservice.stille.gjor")), undefined);
  });


test("kundeservice: Escape lukker henvendelsen, og «Lagre utkast» er en ordentlig knapp", async () => {
  SVAR = fullSvar();
  const h = nyHoved();
  visKundeservice(h, ctx());
  await apneForste(h);
  const innhold = h.querySelector(".hv-detalj-innhold");
  assert.equal(innhold.hidden, false);
  // «Skriv svar» øverst hopper rett til svarfeltet.
  innhold.querySelector(".hv-skriv-svar").click();
  assert.equal(h.ownerDocument.activeElement, innhold.querySelector("#ks-utkast"));
  const lagre = [...innhold.querySelectorAll("button")]
    .find((b) => b.textContent === t("ui.kundeservice.knapp.utkast"));
  assert.ok(lagre.classList.contains("knapp"));
  innhold.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "Escape", bubbles: true, cancelable: true }));
  assert.equal(innhold.hidden, true);
  // Uten bred skjerm (ingen matchMedia her) skjules køen mens saken er
  // åpen, og kommer tilbake — aldri `inert` igjen etter lukking.
  const tabell = h.querySelector("table");
  assert.ok(tabell && !tabell.closest("[hidden]"));
  assert.equal(h.querySelector("[inert]"), null);
});
