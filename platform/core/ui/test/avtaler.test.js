// Avtaler (272) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: forhåndsvelg en oppsigelsesfrist, send
// uten frist, regn summen med flyttall, vis «Fornyet» for en leser, la
// «Fornyet» godta en dato bakover, send tom kilde til registeret.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visAvtaler, kroner, tilBelop, sumOre, etAarEtter, tilstand }
  from "../static/js/flater/avtaler.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const A = (o = {}) => ({ lisens_id: "l-1", produkt: "Leie av lokale",
  leverandor: "Storgata Eiendom AS", eier_bruker_id: "b1",
  eier_navn: "Kari Olsen", antall_seter: null, kostnad_aar: "216000.00",
  valuta: "NOK", fornyelsesdato: "2027-03-01", oppsigelsesfrist_dogn: 90,
  beslutningsdato: "2026-12-01", dogn_til_beslutning: 41,
  fornyelsestype: "automatisk", kilde: "Lagt inn i Disponit",
  status: "aktiv", avslutt_begrunnelse: null, avsluttet: null,
  avsluttet_av: null, ...o });
let LISTE;
let MEDLEMMER;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    POSTER.push({ sti, kropp: JSON.parse(opts.body) });
    return ok({ lisens_id: "l-ny", ny: true });
  }
  if (sti === "/v1/lisens") return ok({ lisenser: LISTE });
  if (sti === "/v1/firma/medlemmer") return ok({ medlemmer: MEDLEMMER });
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = (scopes = ["decisions:read", "bestilling:opprett"]) =>
  ({ sprak: "nb", tenant: "acme", scopes, bruker_id: "b1",
    paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const S = (n) => t(`ui.avtaler.${n}`);
const knapper = (rot, tekst) => [...rot.querySelectorAll("button")]
  .filter((b) => b.textContent === tekst);
const skriv = (felt, verdi) => {
  felt.value = verdi;
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
};
const send = (skjema) => skjema.dispatchEvent(
  new window.Event("submit", { bubbles: true, cancelable: true }));

test("beløp: delt som tekst, summert i øre", () => {
  assert.equal(kroner("216000.00"), "216 000 kr");
  assert.equal(kroner("7188.5"), "7 188,50 kr");
  assert.equal(kroner("0.00"), "0 kr");
  assert.equal(kroner("abc"), "");
  assert.equal(tilBelop("12 000"), "12000.00");
  assert.equal(tilBelop("12000,5"), "12000.50");
  for (const feil of ["", "abc", "-5", "1,234", "1.2.3"]) {
    assert.equal(tilBelop(feil), null, feil);
  }
  // 0,1 + 0,2 er ikke 0,3 i flyttall — her er det 30 øre.
  assert.equal(sumOre([A({ kostnad_aar: "0.10" }), A({ kostnad_aar: "0.20" }),
    A({ kostnad_aar: null }), A({ kostnad_aar: "50.00", valuta: "EUR" })]),
  30);
  assert.equal(etAarEtter("2027-03-01"), "2028-03-01");
  assert.equal(etAarEtter("2028-02-29"), "2029-02-28");
});

test("tilstanden sier neste steg i ord", () => {
  const T = (o) => tilstand(A(o));
  assert.deepEqual([T({}).merke, T({}).klasse], ["lopende", "tillat"]);
  assert.ok(T({}).tekst.includes("01.12.2026") && T({}).tekst.includes("41"));
  assert.deepEqual([T({ dogn_til_beslutning: 20 }).merke,
    T({ dogn_til_beslutning: 20 }).klasse], ["snart", "unntak"]);
  assert.equal(T({ dogn_til_beslutning: 5 }).klasse, "stopp");
  assert.equal(T({ dogn_til_beslutning: 0 }).tekst, S("t.i_dag"));
  // Én dag igjen heter «i morgen», aldri «om 1 dager».
  for (const o of [{}, { oppsigelsesfrist_dogn: null },
    { fornyelsestype: "engang" }]) {
    const i = T({ ...o, dogn_til_beslutning: 1 }).tekst;
    assert.ok(i.includes("i morgen") && !/1 dager/.test(i), i);
  }
  // Fristen er ute: en automatisk avtale fornyes, og det står det.
  const ute = T({ dogn_til_beslutning: -3 });
  assert.equal(ute.merke, "for_sent");
  assert.ok(ute.tekst.includes("01.03.2027"));
  assert.notEqual(T({ dogn_til_beslutning: -3,
    fornyelsestype: "manuell" }).tekst, ute.tekst);
  // Uten oppsigelsesfrist lover ikke teksten en frist.
  assert.ok(T({ oppsigelsesfrist_dogn: null }).tekst
    .startsWith(S("t.fornyes").slice(0, 20)));
  assert.equal(T({ fornyelsestype: "engang",
    dogn_til_beslutning: -1 }).merke, "utlopt");
});

test("lista: sammendrag, kort og de to handlingene", async () => {
  POSTER.length = 0;
  MEDLEMMER = [{ bruker_id: "b1", navn: "Kari Olsen" }];
  LISTE = [A({ lisens_id: "l-0", produkt: "Forsikring",
    leverandor: "Fjordtrygd", kostnad_aar: "18400.00",
    dogn_til_beslutning: -3, beslutningsdato: "2026-12-02" }), A(),
  A({ lisens_id: "l-2", produkt: "Mobil", leverandor: "Telelinjen",
    kostnad_aar: null, valuta: null, eier_bruker_id: "b2",
    eier_navn: "Ola Berg" }),
  A({ lisens_id: "l-9", produkt: "Alarm", status: "avsluttet",
    avslutt_begrunnelse: "Vi har byttet leverandør",
    avsluttet: "2026-11-20T10:00:00+00:00" })];
  const h = nyHoved();
  visAvtaler(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 4));
  // Tre aktive: summen er de to med beløp, og «neste frist» hopper over
  // den som alt er ute.
  const tekst = h.textContent;
  assert.ok(tekst.includes(S("antall").replace("{n}", "3")));
  assert.ok(tekst.includes(S("sum").replace("{sum}", "234 400 kr")), tekst);
  assert.ok(tekst.includes(S("neste").replace("{hva}", "Leie av lokale")
    .replace("{dato}", "01.12.2026")));
  const kort = [...h.querySelectorAll(".vakt-treff")];
  // Hvem som får varselet, står bare når det er en annen enn henne.
  assert.ok(!kort[1].textContent.includes("Kari Olsen"));
  assert.ok(kort[2].textContent.includes(
    S("varsles").replace("{navn}", "Ola Berg")));
  assert.deepEqual([...kort[1].querySelectorAll(".knapperad button")]
    .map((b) => b.textContent), [S("fornyet"), S("avslutt")]);
  // Den avsluttede står med grunnen, uten knapper.
  assert.ok(kort[3].textContent.includes("Vi har byttet leverandør"));
  assert.equal(kort[3].querySelectorAll("button").length, 0);
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  // «FORNYET» foreslår samme dag neste år, og nekter en dato bakover.
  knapper(kort[1], S("fornyet"))[0].click();
  const ny = kort[1].querySelector('input[type="date"]');
  assert.equal(ny.value, "2028-03-01");
  ny.value = "2027-03-01";
  send(kort[1].querySelector("form"));
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(POSTER.length, 0, "en dato som ikke flytter seg, ble sendt");
  ny.value = "2028-04-01";
  send(kort[1].querySelector("form"));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/lisens/l-1/fornyelse",
    kropp: { fornyelsesdato: "2028-04-01" } });

  // «AVSLUTT» spør hvorfor, og sender grunnen som tekst.
  assert.ok(await vent(() => !h.querySelector(".av-inline")));
  const k2 = [...h.querySelectorAll(".vakt-treff")][0];
  knapper(k2, S("avslutt"))[0].click();
  k2.querySelector("select").value = "byttet";
  send(k2.querySelector("form"));
  assert.ok(await vent(() => POSTER.length === 2));
  assert.deepEqual(POSTER[1], { sti: "/v1/lisens/l-0/avslutt",
    kropp: { begrunnelse: S("grunn.byttet") } });
});

test("en leser ser avtalene, men får ingen knapper og ingen skrivefelt",
  async () => {
    LISTE = [A()];
    MEDLEMMER = [];
    const h = nyHoved();
    visAvtaler(h, ctx(["decisions:read"]));
    assert.ok(await vent(() => h.querySelector(".vakt-treff")));
    assert.equal(h.querySelectorAll(".vakt-treff button").length, 0);
    assert.ok([...h.querySelectorAll("form input, form select, form button")]
      .every((x) => x.disabled));
  });

test("ny avtale: fire felt, fristen velges, og det tomme får et ærlig svar",
  async () => {
    POSTER.length = 0;
    LISTE = [];
    MEDLEMMER = [{ bruker_id: "b1", navn: "Kari Olsen" },
      { bruker_id: "b2", navn: "Ola Berg" }];
    const h = nyHoved();
    const stopp = seksjonsfaner(h);
    visAvtaler(h, ctx());
    assert.ok(await vent(() => h.querySelector("#av-hva")));
    // TRE FANER — og uten avtaler er det skjemaet som står fram.
    assert.ok(await vent(() => h.querySelectorAll(
      '.seksjonsfaner [role="tab"]').length === 3));
    assert.deepEqual([...h.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .map((f) => f.textContent), ["avtaler", "ny", "avsluttet"]
      .map((n) => S(`fane.${n}`)));
    assert.ok(await vent(() => [...h.querySelectorAll(
      '.seksjonsfaner [role="tab"]')].find((f) => f.getAttribute(
      "aria-selected") === "true")?.textContent === S("fane.ny")));
    const skjema = h.querySelector(".av-skjema");
    const melding = () => skjema.querySelector(".melding").textContent;

    // HURTIGVALGET fyller inn hva avtalen gjelder.
    knapper(skjema, S("hurtig.leie"))[0].click();
    assert.equal(h.querySelector("#av-hva").value, S("hurtig.leie"));
    send(skjema);
    assert.equal(melding(), S("feil.hvem"));
    skriv(h.querySelector("#av-hvem"), "Storgata Eiendom AS");
    send(skjema);
    assert.equal(melding(), S("feil.dato"));
    h.querySelector("#av-dato").value = "2027-03-01";
    // INGEN FRIST ER FORHÅNDSVALGT, og uten valg sendes ingenting.
    assert.equal(h.querySelector("#av-frist").value, "");
    send(skjema);
    assert.equal(melding(), S("feil.frist"));
    assert.equal(POSTER.length, 0);
    h.querySelector("#av-frist").value = "90";
    skriv(h.querySelector("#av-kostnad"), "tolv tusen");
    send(skjema);
    assert.equal(melding(), S("feil.kostnad"));
    skriv(h.querySelector("#av-kostnad"), "216 000");
    // Varselet går til henne selv hvis hun ikke velger en kollega.
    assert.deepEqual([...h.querySelectorAll("#av-eier option")]
      .map((o) => [o.value, o.textContent]),
    [["b1", S("meg")], ["b2", "Ola Berg"]]);
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    send(skjema);
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/lisens", kropp: {
      produkt: S("hurtig.leie"), leverandor: "Storgata Eiendom AS",
      eier_bruker_id: "b1", fornyelsesdato: "2027-03-01",
      fornyelsestype: "automatisk", kilde: S("kilde_standard"),
      oppsigelsesfrist_dogn: 90, kostnad_aar: "216000.00",
      valuta: "NOK" } });
    stopp?.();
  });

test("«Ingen, eller vet ikke» sender ingen frist — ikke null døgn",
  async () => {
    POSTER.length = 0;
    LISTE = [];
    MEDLEMMER = [];
    const h = nyHoved();
    visAvtaler(h, ctx());
    assert.ok(await vent(() => h.querySelector("#av-hva")));
    // Alene i firmaet: ingenting å velge mellom, feltet vises ikke.
    assert.equal(h.querySelector("#av-eier"), null);
    skriv(h.querySelector("#av-hva"), "Mobil");
    skriv(h.querySelector("#av-hvem"), "Telelinjen");
    h.querySelector("#av-dato").value = "2027-09-01";
    h.querySelector("#av-frist").value = "ingen";
    h.querySelector("#av-type").value = "engang";
    skriv(h.querySelector("#av-kilde"), "Perm 3");
    send(h.querySelector(".av-skjema"));
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { produkt: "Mobil",
      leverandor: "Telelinjen", eier_bruker_id: "b1",
      fornyelsesdato: "2027-09-01", fornyelsestype: "engang",
      kilde: "Perm 3" });
  });
