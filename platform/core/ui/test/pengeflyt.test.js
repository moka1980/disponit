// Likviditet (288) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: regn saldoen i siden, skjul at forfalte
// fakturaer er holdt utenfor, send beløpet som tekst, vis «Ta bort» for
// en leser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visPengeflyt, tilSaldoOre, dom }
  from "../static/js/flater/pengeflyt.js";

settI18nForTest(NB, "nb");

const UKE = (fra, til, inn, ut, saldo, linjer = []) => ({ fra, til,
  inn_ore: inn, ut_ore: ut, saldo_ore: saldo, linjer });
const PLAN = (o = {}) => ({ uker: [
  UKE("2027-01-06", "2027-01-10", 3000000, 0, 7000000, [
    { dato: "2027-01-08", tekst: "Faktura 101 – Hansen", retning: "inn",
      belop_ore: 3000000, kilde: "faktura" }]),
  UKE("2027-01-11", "2027-01-17", 0, 6000000, 1000000, [
    { dato: "2027-01-15", tekst: "Lønn", retning: "ut",
      belop_ore: 6000000, kilde: "egen" }]),
  UKE("2027-01-18", "2027-01-24", 0, 0, 1000000)],
laveste: { saldo_ore: 1000000, uke_fra: "2027-01-11" },
under_null_fra: null, forfalt: { antall: 2, sum_ore: 5000000 }, ...o });
const P = (o = {}) => ({ post_id: "p-1", retning: "ut", tekst: "Lønn",
  belop_ore: 6000000, dato: "2026-12-15", gjentas: "maanedlig",
  til_dato: null, passert: false, ...o });
const svar = (o = {}) => ({ saldo: { saldo_ore: 4000000,
  dato: "2027-01-06", dogn_gammel: 0, gammel: false }, plan: PLAN(),
fakturaer_lest: true, poster: [P()], sammendrag: {}, ...o });
let SVAR;
let NESTE_FEIL = null;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    POSTER.push({ sti, kropp: JSON.parse(opts.body) });
    if (NESTE_FEIL) {
      const f = NESTE_FEIL;
      NESTE_FEIL = null;
      return { ok: false, status: f, json: async () => ({ feil: "x" }) };
    }
    return ok({ ...SVAR, ny: true });
  }
  if (sti === "/v1/pengeflyt") return ok(SVAR);
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = (scopes = ["decisions:read", "security:read",
  "bestilling:opprett"]) =>
  ({ sprak: "nb", tenant: "acme", scopes, paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const seksjon = (h, navn) => h.querySelector(`#pf-${navn}-t`).parentElement;
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));

test("saldoen kan være under null, og dommen sies i ord", () => {
  assert.equal(tilSaldoOre("12 500,50"), 1250050);
  assert.equal(tilSaldoOre("-2500"), -250000);
  assert.equal(tilSaldoOre("−2500"), -250000);
  assert.equal(tilSaldoOre("0"), 0);
  assert.equal(tilSaldoOre("mye"), null);
  assert.equal(tilSaldoOre(""), null);
  assert.deepEqual(dom(PLAN()), { klasse: "tillat",
    tekst: "Pengene rekker. Lavest: 10 000,00 kr i uka fra 11.01.2027." });
  assert.deepEqual(dom(PLAN({ under_null_fra: "2027-01-11" })), {
    klasse: "stopp",
    tekst: "Kontoen går under null i uka fra 11.01.2027." });
});

test("uke for uke: saldoen, linjene bak, og det som er holdt utenfor",
  async () => {
    SVAR = svar();
    const h = nyHoved();
    visPengeflyt(h, ctx());
    assert.ok(await vent(() => !!h.querySelector("table")));
    const uker = seksjon(h, "uker");
    assert.ok(uker.textContent.includes("Pengene rekker."));
    assert.ok(uker.textContent.includes(
      "På konto: 40 000,00 kr (06.01.2027)"));
    const rader = [...uker.querySelectorAll("tbody tr")];
    assert.equal(rader.length, 3);
    assert.deepEqual([...rader[1].querySelectorAll("td")]
      .map((c) => c.textContent), ["–", "60 000,00 kr", "10 000,00 kr"]);
    assert.ok(rader[0].querySelector("th").textContent
      .startsWith("06.01.–10.01."));
    assert.ok(rader[0].querySelector("details").textContent.includes(
      "08.01. Faktura 101 – Hansen: +30 000,00 kr"));
    assert.ok(rader[1].querySelector("details").textContent.includes(
      "15.01. Lønn: −60 000,00 kr"));
    assert.equal(rader[2].querySelector("details"), null);
    // DET SOM ER HOLDT UTENFOR sies rett ut.
    assert.ok(uker.textContent.includes(
      "2 forfalte fakturaer på til sammen 50 000,00 kr er ikke regnet med"));
    assert.ok(uker.textContent.includes(t("ui.pengeflyt.forbehold")));
    assert.ok(!uker.textContent.includes("dager gammel"));

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("under null og gammel saldo vises som advarsler", async () => {
  SVAR = svar({ saldo: { saldo_ore: 4000000, dato: "2026-12-20",
    dogn_gammel: 17, gammel: true },
  plan: PLAN({ under_null_fra: "2027-01-11",
    forfalt: { antall: 0, sum_ore: 0 } }), fakturaer_lest: false });
  const h = nyHoved();
  visPengeflyt(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("table")));
  const uker = seksjon(h, "uker");
  assert.equal(uker.querySelector(".merke.stopp").textContent,
    "Kontoen går under null i uka fra 11.01.2027.");
  assert.ok(uker.textContent.includes(
    "Saldoen er 17 dager gammel. Oppdater den, så stemmer tallene."));
  assert.ok(!uker.textContent.includes("forfalte fakturaer"));
  assert.ok(uker.textContent.includes(t("ui.pengeflyt.uten_fakturaer")));
});

test("første gang: bare saldoen spørres det om", async () => {
  SVAR = { saldo: null, plan: null, fakturaer_lest: true, poster: [],
    sammendrag: {} };
  const h = nyHoved();
  visPengeflyt(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#pf-saldo")));
  assert.equal(h.querySelector("table"), null);
  assert.ok(h.textContent.includes(t("ui.pengeflyt.start")));
  const skjema = h.querySelector("#pf-saldo").closest("form");
  POSTER.length = 0;
  h.querySelector("#pf-saldo").value = "ca 40";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.pengeflyt.feil.saldo")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#pf-saldo").value = "40 000";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/pengeflyt/saldo",
    kropp: { saldo_ore: 4000000 } });
});

test("ny post og ta bort", async () => {
  SVAR = svar({ poster: [P(), P({ post_id: "p-2", retning: "inn",
    tekst: "Tilskudd", belop_ore: 2000000, dato: "2027-01-20",
    gjentas: "engang" }), P({ post_id: "p-3", tekst: "Gammel regning",
    belop_ore: 100000, dato: "2027-01-02", gjentas: "engang",
    passert: true }), P({ post_id: "p-4", tekst: "Vask", belop_ore: 80000,
    dato: "2027-01-04", gjentas: "ukentlig", til_dato: "2027-03-01" })] });
  const h = nyHoved();
  visPengeflyt(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#pf-tekst")));
  const rader = [...seksjon(h, "poster").querySelectorAll("li")];
  assert.deepEqual(rader.map((li) => li.querySelector(".merke").textContent),
    ["Ut", "Inn", "Passert", "Ut"]);
  assert.ok(rader[0].textContent.includes(
    "Lønn · 60 000,00 kr"));
  assert.ok(rader[0].textContent.includes("hver måned fra 15.12.2026"));
  assert.ok(rader[1].textContent.includes("20.01.2027"));
  assert.ok(rader[3].textContent.includes(
    "hver uke fra 04.01.2027 · til og med 01.03.2027"));
  POSTER.length = 0;
  // Ett trykk tar ikke bort noe: knappen spør først.
  const bort = rader[0].querySelector("button");
  bort.click();
  assert.equal(bort.textContent, "Ja, ta bort");
  assert.equal(POSTER.length, 0);
  bort.click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.equal(POSTER[0].sti, "/v1/pengeflyt/p-1/slett");
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.pengeflyt.tatt_bort"))));

  const skjema = h.querySelector("#pf-tekst").closest("form");
  const tilfelt = h.querySelector("#pf-til").closest(".felt");
  assert.equal(tilfelt.hidden, true);
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.pengeflyt.feil.tekst")));
  h.querySelector("#pf-tekst").value = " Husleie ";
  h.querySelector("#pf-belop").value = "femten";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.pengeflyt.feil.belop")));
  h.querySelector("#pf-belop").value = "15 000";
  h.querySelector("#pf-dato").value = "2027-02-01";
  const gj = h.querySelector("#pf-gjentas");
  gj.value = "maanedlig";
  gj.dispatchEvent(new window.Event("change", { bubbles: true }));
  assert.equal(tilfelt.hidden, false);
  h.querySelector("#pf-til").value = "2027-01-01";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.pengeflyt.feil.til")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#pf-til").value = "2027-12-01";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/pengeflyt", kropp: {
    retning: "ut", tekst: "Husleie", belop_ore: 1500000,
    dato: "2027-02-01", gjentas: "maanedlig", til_dato: "2027-12-01" } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.pengeflyt.ny.ok"))));

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("uten skriverett: tallene leses, men ingenting kan endres",
  async () => {
    SVAR = svar();
    const h = nyHoved();
    visPengeflyt(h, ctx(["decisions:read", "security:read"]));
    assert.ok(await vent(() => !!h.querySelector("table")));
    assert.equal(seksjon(h, "poster").querySelectorAll("button").length, 0);
    for (const id of ["#pf-saldo", "#pf-tekst"]) {
      const skjema = h.querySelector(id).closest("form");
      assert.ok([...skjema.querySelectorAll("input, button, select")]
        .every((x) => x.disabled), id);
    }
  });
