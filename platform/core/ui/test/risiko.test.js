// Risikovurdering og vernerunde (275) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: forhåndsvelg sannsynlighet eller
// konsekvens, la «Tiltaket er utført» stå på en risiko uten tiltak, vis
// skriveknapper for en ansatt, regn nivået som sum i stedet for produkt,
// si at påminnelsen står i Frister når den ikke gjør det.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visRisiko, nivaa, tilstand, FARER }
  from "../static/js/flater/risiko.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const R = (o = {}) => ({ risiko_id: "r-1", omrade: "Lageret",
  fare: "Tunge løft", sannsynlighet: 3, konsekvens: 2,
  tiltak: "Kjøpe løftebord.", ansvarlig: "Ola", frist: "2027-01-15",
  status: "apen", utfort_dato: null, dogn_til_frist: 41, ...o });
const G = (o = {}) => ({ gjennomgang_id: "g-1", dato: "2026-11-20",
  type: "vernerunde", deltakere: "Kari, Ola", notat: "", dogn_siden: 15,
  ...o });
let DATA;
let PAAMINNELSE = true;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    POSTER.push({ sti, kropp: JSON.parse(opts.body) });
    return ok({ ...DATA, paaminnelse: PAAMINNELSE });
  }
  if (sti === "/v1/risiko") return ok(DATA);
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const LEDER = ["decisions:read", "bestilling:opprett"];
const ctx = (scopes = LEDER) => ({ sprak: "nb", tenant: "acme", scopes,
  bruker_id: "b1", paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const S = (n) => t(`ui.risiko.${n}`);
const knapp = (rot, tekst) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === tekst);
const send = (skjema) => skjema.dispatchEvent(
  new window.Event("submit", { bubbles: true, cancelable: true }));
const velg = (felt, verdi) => {
  felt.value = verdi;
  felt.dispatchEvent(new window.Event("change", { bubbles: true }));
};
const nullstill = (risikoer = [], gjennomganger = []) => {
  DATA = { risikoer, gjennomganger,
    firma: { navn: "Akme Rør AS", orgnummer: "912345678" } };
  POSTER.length = 0; PAAMINNELSE = true;
};

test("nivået er produktet av sannsynlighet og konsekvens", () => {
  const n = (s, k) => nivaa(s, k).navn;
  assert.deepEqual([n(1, 1), n(1, 2), n(2, 1)], ["lav", "lav", "lav"]);
  assert.deepEqual([n(1, 3), n(3, 1), n(2, 2)],
    ["middels", "middels", "middels"]);
  assert.deepEqual([n(2, 3), n(3, 2), n(3, 3)], ["hoy", "hoy", "hoy"]);
  assert.equal(nivaa(3, 3).klasse, "stopp");
});

test("tilstanden sier hva som står igjen", () => {
  assert.equal(tilstand(R({ tiltak: "" })).merke, "mangler");
  assert.equal(tilstand(R({ dogn_til_frist: -5 })).merke, "over_frist");
  assert.equal(tilstand(R()).merke, "planlagt");
  assert.ok(tilstand(R()).tekst.includes("15.01.2027"));
  assert.equal(tilstand(R({ frist: null, dogn_til_frist: null })).tekst,
    S("t.uten_frist"));
  const u = tilstand(R({ status: "utfort", utfort_dato: "2026-11-01" }));
  assert.equal(u.merke, "utfort");
  assert.ok(u.tekst.includes("01.11.2026"));
});

test("ny risiko: ingen forhåndsvalgt vurdering, og hurtigvalg fyller faren", async () => {
  nullstill();
  const h = nyHoved();
  seksjonsfaner(h);
  visRisiko(h, ctx());
  assert.ok(await vent(() => h.querySelector("#ri-fare")));
  assert.equal(h.querySelectorAll(".av-hurtig button").length, FARER.length);
  assert.equal(h.querySelector("#ri-s").value, "");
  assert.equal(h.querySelector("#ri-k").value, "");
  knapp(h, S("fare.fall")).click();
  assert.equal(h.querySelector("#ri-fare").value, S("fare.fall"));
  const f = h.querySelector("#ri-fare").closest("form");
  h.querySelector("#ri-omrade").value = "Arbeid på tak";
  // Uten vurdering sendes ingenting.
  send(f);
  assert.equal(POSTER.length, 0);
  assert.ok(h.textContent.includes(S("feil.sannsynlighet")));
  velg(h.querySelector("#ri-s"), "2");
  velg(h.querySelector("#ri-k"), "3");
  assert.ok(f.textContent.includes(S("nivaa.hoy")),
    "nivået vises ikke mens hun velger");
  send(f);
  assert.ok(await vent(() => POSTER.length === 1));
  // Tomme felt sendes ikke — de er ikke «tom tekst», de er ikke fylt ut.
  assert.deepEqual(POSTER[0], { sti: "/v1/risiko", kropp: {
    fare: S("fare.fall"), omrade: "Arbeid på tak", sannsynlighet: 2,
    konsekvens: 3 } });
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
});

test("kortene: det farligste først, og «utført» krever et tiltak", async () => {
  nullstill([R({ risiko_id: "r-0", fare: "Fall fra høyde", tiltak: "",
    ansvarlig: "", frist: null, dogn_til_frist: null }), R(),
  R({ risiko_id: "r-2", fare: "Brann", sannsynlighet: 1, konsekvens: 3,
    status: "utfort", utfort_dato: "2026-11-01" })], [G()]);
  const h = nyHoved();
  seksjonsfaner(h);
  visRisiko(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 3));
  const kort = [...h.querySelectorAll(".vakt-treff")];
  assert.ok(h.textContent.includes(S("antall").replace("{n}", "2")));
  assert.ok(h.textContent.includes(S("antall_uten").replace("{n}", "1")));
  // Uten tiltak finnes ikke knappen «Tiltaket er utført».
  assert.ok(kort[0].textContent.includes(S("merke.mangler")));
  assert.equal(knapp(kort[0], S("utfort")), undefined);
  assert.ok(knapp(kort[0], S("endre")));
  knapp(kort[1], S("utfort")).click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.equal(POSTER[0].sti, "/v1/risiko/r-1/status");
  assert.equal(POSTER[0].kropp.status, "utfort");
  assert.match(POSTER[0].kropp.dato, /^\d{4}-\d{2}-\d{2}$/);
  // Den utførte kan åpnes igjen, ikke «utføres» én gang til.
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 3));
  const ferdig = [...h.querySelectorAll(".vakt-treff")][2];
  assert.ok(knapp(ferdig, S("aapne_igjen")));
  assert.equal(knapp(ferdig, S("utfort")), undefined);

  // «Endre» åpner skjemaet med det som står, og sender samme id.
  const forste = [...h.querySelectorAll(".vakt-treff")][0];
  knapp(forste, S("endre")).click();
  const f = forste.querySelector("form");
  assert.equal(f.querySelector("textarea").value, "Fall fra høyde");
  assert.equal(f.querySelector("select").value, "3");
  f.querySelectorAll("textarea")[1].value = "Sikring med sele.";
  send(f);
  assert.ok(await vent(() => POSTER.length === 2));
  assert.equal(POSTER[1].kropp.risiko_id, "r-0");
  assert.equal(POSTER[1].kropp.tiltak, "Sikring med sele.");

  // «Fjern» spør først.
  const en = [...h.querySelectorAll(".vakt-treff")][1];
  knapp(en, S("fjern")).click();
  assert.equal(POSTER.length, 2);
  knapp(en, S("fjern_bekreft")).click();
  assert.ok(await vent(() => POSTER.length === 3));
  assert.deepEqual(POSTER[2].kropp, { status: "fjernet" });
});

test("den ansatte leser — uten skjema og uten knapper", async () => {
  nullstill([R()], [G()]);
  const h = nyHoved();
  seksjonsfaner(h);
  visRisiko(h, ctx(["decisions:read"]));
  assert.ok(await vent(() => h.querySelector(".vakt-treff")));
  assert.equal(h.querySelector("form"), null);
  assert.equal(knapp(h, S("utfort")), undefined);
  assert.equal(knapp(h, S("endre")), undefined);
  // To seksjoner er for få til en fanerad: leseren ser risikoene og
  // gjennomgangene under hverandre.
  assert.deepEqual([...h.querySelectorAll("section > h2")]
    .map((x) => x.textContent), [S("fane.risikoer"), S("fane.gjennomgang")]);
  assert.ok(h.textContent.includes("Kari, Ola"));
});

test("gjennomgangen: hvem som var med kreves, og påminnelsen sies ærlig", async () => {
  nullstill([R()], []);
  const h = nyHoved();
  seksjonsfaner(h);
  visRisiko(h, ctx());
  assert.ok(await vent(() => h.querySelector("#ri-g-hvem")));
  assert.ok(h.textContent.includes(S("g.merke.aldri")));
  const f = h.querySelector("#ri-g-hvem").closest("form");
  send(f);
  assert.equal(POSTER.length, 0);
  assert.ok(h.textContent.includes(S("feil.hvem")));
  h.querySelector("#ri-g-hvem").value = "Kari (leder), Ola (verneombud)";
  velg(h.querySelector("#ri-g-type"), "vernerunde");
  send(f);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.equal(POSTER[0].sti, "/v1/risiko/gjennomgang");
  assert.equal(POSTER[0].kropp.type, "vernerunde");
  assert.equal(POSTER[0].kropp.deltakere, "Kari (leder), Ola (verneombud)");
  assert.ok(!("notat" in POSTER[0].kropp));
  assert.ok(await vent(() => h.textContent.includes(S("g.er_lagret"))));

  // Kom ikke påminnelsen på plass, sier siden det — ikke det motsatte.
  PAAMINNELSE = false;
  h.querySelector("#ri-g-hvem").value = "Kari";
  send(h.querySelector("#ri-g-hvem").closest("form"));
  assert.ok(await vent(() => h.textContent.includes(S("g.er_lagret_uten"))));
  assert.ok(!h.textContent.includes(S("g.er_lagret")));

  // Over ett år siden: merket sier det.
  nullstill([R()], [G({ dogn_siden: 400 })]);
  const g = nyHoved();
  visRisiko(g, ctx());
  assert.ok(await vent(() => g.textContent.includes(S("g.merke.gammel"))));
});

test("utskriften: hele risikovurderingen med firmanavn og gjennomganger", async () => {
  nullstill([R({ risiko_id: "r-0", fare: "Fall fra høyde", tiltak: "" }),
    R()], [G({ notat: "Fant løse kabler." })]);
  let skrevet = 0;
  globalThis.print = () => { skrevet += 1; };
  const h = nyHoved();
  seksjonsfaner(h);
  visRisiko(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 2));
  knapp(h, S("skriv_ut")).click();
  assert.ok(await vent(() => h.querySelector(".lf-rapport")));
  assert.ok(h.querySelector(".avv-firma").textContent
    .startsWith("Akme Rør AS · "));
  const poster = [...h.querySelectorAll(".avv-post")];
  assert.equal(poster.length, 2);
  // Nivået står som ord, og et manglende tiltak sies én gang.
  assert.ok(poster[0].textContent.includes(S("nivaa.hoy")));
  assert.equal(poster[0].textContent.split(S("t.mangler")).length, 2);
  assert.ok(h.textContent.includes("Fant løse kabler."));
  assert.ok(document.body.classList.contains("lf-skriver"));
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
  knapp(h, S("rapport.skriv")).click();
  assert.equal(skrevet, 1);
  // Én risiko heter «1 risiko», ikke «1 risikoer».
  nullstill([R()], []);
  const en = nyHoved();
  visRisiko(en, ctx());
  assert.ok(await vent(() => en.querySelector(".vakt-treff")));
  knapp(en, S("skriv_ut")).click();
  assert.ok(await vent(() => en.querySelector(".lf-rapport")));
  assert.ok(en.textContent.includes(
    S("rapport.ingress_en").split("{dato}")[0]));
  knapp(en, S("rapport.tilbake")).click();
  knapp(h, S("rapport.tilbake")).click();
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 2));
  assert.ok(!document.body.classList.contains("lf-skriver"));
});
