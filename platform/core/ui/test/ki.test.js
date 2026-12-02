// KI-svarutkast (260) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: vis den lagrede nøkkelen, la nøkkelen bli
// stående i feltet etter lagring, slå på uten nøkkel, vis «Foreslå svar»
// når firmaet ikke har slått det på, la forslaget skrive over det hun
// alt har skrevet, vis bryteren for en som ikke er administrator.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { kiseksjon } from "../static/js/flater/admin.js";
import { kidel } from "../static/js/flater/kundeadmin.js";
import { visKundeservice } from "../static/js/flater/kundeservice.js";

settI18nForTest(NB, "nb");

const NOKKEL = "sk-hemmelig-0123456789abcdef";
const L = (o = {}) => ({ leverandor: "anthropic", aktiv: false,
  modell: "claude-opus-5-5", rekkefolge: 1, har_nokkel: false,
  endret: "2026-12-02T10:00:00+00:00", kall_30d: 0, feil_30d: 0,
  inn_30d: 0, ut_30d: 0, forslag: ["claude-opus-5-5", "claude-haiku-5-5"],
  ...o });
let KI, FIRMAKI, KOE, TEST, FORSLAG;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti === "/v1/plattform/ki") {
      KI = { ...KI, leverandorer: KI.leverandorer.map((l) =>
        (l.leverandor === kropp.leverandor
          ? { ...l, aktiv: kropp.aktiv, modell: kropp.modell,
              har_nokkel: l.har_nokkel || !!kropp.nokkel } : l)) };
      return ok(KI);
    }
    if (sti === "/v1/plattform/ki/test") return ok(TEST);
    if (sti === "/v1/firma/ki") {
      FIRMAKI = { ...FIRMAKI, paa: kropp.paa };
      return ok(FIRMAKI);
    }
    if (sti.startsWith("/v1/ki/svarutkast/")) return ok(FORSLAG);
    return ok({ ok: true });
  }
  if (sti === "/v1/plattform/meg") return ok({ eier: true });
  if (sti === "/v1/plattform/ki") return ok(KI);
  if (sti === "/v1/firma/ki") return ok(FIRMAKI);
  if (sti === "/v1/kundeservice") return ok(KOE);
  if (sti === "/v1/kundeservice/stilleregler") return ok({ regler: [] });
  if (sti.endsWith("/innhold")) {
    return ok({ emne: "Tilbud", kropp: "Hei, hva koster det?" });
  }
  if (sti.endsWith("/utkast")) return ok({ utkast: [] });
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const knapp = (rot, tekst) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === tekst);

test("nøkkelen skrives inn, forlater feltet og vises aldri igjen",
  async () => {
    POSTER.length = 0;
    KI = { dagsgrense: 100, leverandorer: [L(),
      L({ leverandor: "google", modell: "", rekkefolge: 2, forslag: [] })] };
    const boks = kiseksjon({ paaUautorisert() {} });
    nyttBrett().append(boks);
    assert.ok(await vent(() => !boks.hidden));
    assert.equal(boks.querySelectorAll("form").length, 2);
    const form = boks.querySelector("form");
    const felt = form.querySelector("#ki-anthropic-nokkel");
    assert.equal(felt.type, "password");
    // Nettleseren skal ALDRI fylle inn et lagret passord her.
    assert.equal(felt.getAttribute("autocomplete"), "new-password");

    // På uten nøkkel: sendes ikke.
    form.querySelector("#ki-anthropic-aktiv").click();
    form.requestSubmit();
    await vent(() => boks.querySelector(".melding").textContent !== "");
    assert.equal(POSTER.length, 0);
    assert.equal(boks.querySelector(".melding").textContent,
      t("ui.ki.feil.nokkel"));

    felt.value = NOKKEL;
    form.requestSubmit();
    assert.equal(felt.value, "", "nøkkelen ble stående i feltet");
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { leverandor: "anthropic", aktiv: true,
      modell: "claude-opus-5-5", rekkefolge: 1, nokkel: NOKKEL });
    await vent(() => boks.textContent.includes(t("ui.ki.er_paa")));
    // Dagsgrensen står der også etter lagring (lagresvaret bærer den ikke).
    assert.ok(boks.textContent.includes(
      t("ui.ki.tekst").replace("{n}", "100")));
    // Etter lagring: ingen spor av nøkkelen, bare at den finnes.
    assert.ok(!boks.innerHTML.includes(NOKKEL));
    const nytt = boks.querySelector("#ki-anthropic-nokkel");
    assert.equal(nytt.value, "");
    assert.equal(nytt.placeholder, t("ui.ki.nokkel_lagret"));

    // Lagres igjen uten ny nøkkel: feltet sendes ikke med.
    boks.querySelector("form").requestSubmit();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.ok(!("nokkel" in POSTER[1].kropp));

    const brudd = await alvorligeBrudd(boks, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("«Test» sier om det virker, med leverandørens feil som ord", async () => {
  KI = { dagsgrense: 100, leverandorer: [L({ har_nokkel: true })] };
  const boks = kiseksjon({ paaUautorisert() {} });
  nyttBrett().append(boks);
  assert.ok(await vent(() => !boks.hidden));
  TEST = { ok: true, modell: "claude-opus-5-5", ms: 812 };
  knapp(boks, t("ui.ki.test")).click();
  assert.ok(await vent(() => boks.textContent.includes("812")));
  TEST = { ok: false, kode: "nokkel_avvist", ms: 90 };
  knapp(boks, t("ui.ki.test")).click();
  assert.ok(await vent(() =>
    boks.textContent.includes(t("ui.ki.kode.nokkel_avvist"))));
});

test("firmaets bryter: bare administratoren, og den sier hvem som får innholdet",
  async () => {
    POSTER.length = 0;
    FIRMAKI = { paa: false, leverandorer: ["anthropic", "google"],
      tilgjengelig: false };
    const admin = kidel({ scopes: ["firma:avslutt"], paaUautorisert() {} });
    nyttBrett().append(admin);
    assert.ok(await vent(() => !admin.hidden));
    assert.ok(admin.textContent.includes("Claude (Anthropic), Gemini (Google)"));
    admin.querySelector("#fki-paa").click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/firma/ki", kropp: { paa: true } });
    assert.ok(await vent(() =>
      admin.textContent.includes(t("ui.firma.ki.paa"))));
    const brudd = await alvorligeBrudd(admin, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    const ansatt = kidel({ scopes: ["decisions:read"], paaUautorisert() {} });
    nyttBrett().append(ansatt);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(ansatt.hidden, true);

    // Uten en leverandør å bruke finnes ikke fanen.
    FIRMAKI = { paa: false, leverandorer: [], tilgjengelig: false };
    const tom = kidel({ scopes: ["firma:avslutt"], paaUautorisert() {} });
    nyttBrett().append(tom);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(tom.hidden, true);
  });

const H1 = "11111111-1111-1111-1111-111111111111";
const koe = (tilgjengelig) => ({ ki: { tilgjengelig },
  sammendrag: { apne: 1, uklassifiserte: 1, i_unntakskoe: 0, kritiske: 0,
    apne_funn: 0, lukkede_siste_30: 0, vist: 1 },
  koe: [{ henvendelse_id: H1, kanal: "epost", ekstern_ref: "m1",
    mottatt: "2026-12-02T09:00:00+00:00", avsender_hash: "a".repeat(64),
    alder_dogn: 0, prioritet: null, tema: null, handlingstype: null,
    klassifisert_av: null, i_unntakskoe: false, antall_utkast: 0,
    brukt_utkast: false, apne_funn: [], har_avsender: true,
    avsender_maske: "p****@nordvik.example", emne: "Tilbud" }] });
const ksctx = () => ({ sprak: "nb", tenant: "acme", paaUautorisert() {},
  scopes: ["decisions:read", "kundeservice:innhold", "bestilling:opprett"] });

async function aapneSak(tilgjengelig) {
  KOE = koe(tilgjengelig);
  const brett = nyttBrett();
  const h = document.createElement("main");
  brett.append(h);
  visKundeservice(h, ksctx());
  await vent(() => h.querySelector("tbody button"));
  knapp(h, t("ui.kundeservice.knapp.apne")).click();
  await vent(() => h.querySelector("#ks-utkast"));
  return h;
}

test("«Foreslå svar» legger forslaget i skrivefeltet, uten å skrive over",
  async () => {
    POSTER.length = 0;
    FORSLAG = { ok: true, tekst: "Hei Per! Torsdag passer fint.",
      leverandor: "anthropic", modell: "claude-opus-5-5" };
    const h = await aapneSak(true);
    const felt = h.querySelector("#ks-utkast");
    felt.value = "Mine egne notater";
    knapp(h, t("ui.kundeservice.ki.foresla")).click();
    assert.ok(await vent(() => felt.value.includes("Torsdag passer fint")));
    assert.equal(felt.value,
      "Mine egne notater\n\nHei Per! Torsdag passer fint.");
    assert.ok(h.textContent.includes("claude-opus-5-5"));
    // Forslaget er ikke lagret og ikke sendt: bare ett kall, til forslaget.
    assert.deepEqual(POSTER.map((p) => p.sti),
      [`/v1/ki/svarutkast/${H1}`]);

    FORSLAG = { ok: false, kode: "dagsgrense" };
    knapp(h, t("ui.kundeservice.ki.foresla")).click();
    assert.ok(await vent(() =>
      h.textContent.includes(t("ui.ki.kode.dagsgrense"))));
  });

test("uten KI-hjelp slått på finnes ikke knappen", async () => {
  const h = await aapneSak(false);
  const k = knapp(h, t("ui.kundeservice.ki.foresla"));
  assert.ok(!k || k.closest("[hidden]"), "knappen vises uten samtykke");
});
