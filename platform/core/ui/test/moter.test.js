// Møter og referat (286) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: regn fristen i siden, vis «Gjort» for en
// leser, send en tom oppgavelinje, lagre et møte uten innhold.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visMoter, fristtekst } from "../static/js/flater/moter.js";

settI18nForTest(NB, "nb");

const O = (o = {}) => ({ nr: 1, hva: "Sende tilbud til Storgata 12",
  hvem: "Kari", frist: "2027-01-14", ferdig_dato: null, dogn_til_frist: 3,
  ...o });
const M = (o = {}) => ({ mote_id: "m-1", dato: "2027-01-11",
  tittel: "Mandagsmøte", deltakere: "Kari, Ola og Per",
  referat: "Vi tar Storgata 12.", oppgaver: [O(),
    O({ nr: 2, hva: "Bestille stillas", hvem: "Ola", frist: "2027-01-09",
      dogn_til_frist: -2 }),
    O({ nr: 3, hva: "Rydde lageret", hvem: "", frist: null,
      ferdig_dato: "2027-01-11", dogn_til_frist: null })], ...o });
const svar = (moter) => {
  const apne = moter.flatMap((m) => m.oppgaver
    .filter((o) => !o.ferdig_dato)
    .map((o) => ({ ...o, mote_id: m.mote_id, mote: m.tittel,
      mote_dato: m.dato })));
  return { moter, apne, sammendrag: { moter: moter.length,
    apne: apne.length,
    over_fristen: apne.filter((o) => o.dogn_til_frist < 0).length } };
};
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
    return ok({ ...SVAR, ny: true, paaminnelse: true });
  }
  if (sti === "/v1/moter") return ok(SVAR);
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
  ({ sprak: "nb", tenant: "acme", scopes, paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const seksjon = (h, navn) => h.querySelector(`#mo-${navn}-t`).parentElement;
const rad = (rot, hva) => [...rot.querySelectorAll("li")]
  .find((li) => li.querySelector(".kvakt-hvem strong").textContent === hva);
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));

test("fristen i ord", () => {
  assert.equal(fristtekst(O()), "14.01.2027 · om 3 dager");
  assert.equal(fristtekst(O({ dogn_til_frist: 1 })), "14.01.2027 · i morgen");
  assert.equal(fristtekst(O({ dogn_til_frist: 0 })), "14.01.2027 · i dag");
  assert.equal(fristtekst(O({ dogn_til_frist: -1 })),
    "14.01.2027 · 1 dag over fristen");
  assert.equal(fristtekst(O({ dogn_til_frist: -5 })),
    "14.01.2027 · 5 dager over fristen");
  assert.equal(fristtekst(O({ frist: null, dogn_til_frist: null })),
    "ingen frist");
});

test("oppgavene som gjenstår, og referatet med alle oppgavene", async () => {
  SVAR = svar([M()]);
  const h = nyHoved();
  visMoter(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#mo-oppgaver-t")));
  const apne = seksjon(h, "oppgaver");
  assert.ok(apne.textContent.includes(
    "2 oppgaver gjenstår, 1 er over fristen."));
  // Bare de to som gjenstår — den som er gjort, står under referatet.
  assert.equal(apne.querySelectorAll("li").length, 2);
  const stillas = rad(apne, "Bestille stillas");
  assert.equal(stillas.querySelector(".merke").textContent, "Over fristen");
  assert.ok(stillas.textContent.includes(
    "Ola · 09.01.2027 · 2 dager over fristen · fra «Mandagsmøte» 11.01.2027"));
  assert.equal(stillas.querySelector("button").getAttribute("aria-label"),
    "Gjort: Bestille stillas");

  const ref = seksjon(h, "referater");
  const kort = ref.querySelector("article");
  assert.equal(kort.querySelector("h3").textContent,
    "11.01.2027 · Mandagsmøte");
  assert.ok(kort.textContent.includes("Til stede: Kari, Ola og Per"));
  assert.ok(kort.textContent.includes("Vi tar Storgata 12."));
  assert.equal(kort.querySelectorAll("li").length, 3);
  const lager = rad(kort, "Rydde lageret");
  assert.equal(lager.querySelector(".merke").textContent, "Gjort");
  assert.ok(lager.textContent.includes("ingen ansvarlig · gjort 11.01.2027"));
  assert.equal(lager.querySelector("button").textContent, "Angre");

  POSTER.length = 0;
  stillas.querySelector("button").click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/moter/m-1/oppgave",
    kropp: { nr: 2, ferdig: true } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.moter.oppgave_ok"))));
  rad(seksjon(h, "referater"), "Rydde lageret").querySelector("button")
    .click();
  assert.ok(await vent(() => POSTER.length === 2));
  assert.deepEqual(POSTER[1].kropp, { nr: 3, ferdig: false });

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("nytt referat: tomme linjer sendes ikke, halve stoppes", async () => {
  SVAR = svar([]);
  const h = nyHoved();
  visMoter(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#mo-tittel")));
  assert.ok(h.textContent.includes(t("ui.moter.ingen")));
  const skjema = h.querySelector("#mo-tittel").closest("form");
  assert.match(h.querySelector("#mo-dato").value, /^\d{4}-\d{2}-\d{2}$/);
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.moter.feil.tittel")));
  h.querySelector("#mo-tittel").value = " Mandagsmøte ";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.moter.feil.tomt")));
  // En linje med «hvem», men uten «hva», er en halv oppgave.
  h.querySelector("#mo-o1-hvem").value = "Kari";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.moter.feil.oppgave")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#mo-o1-hva").value = "Sende tilbud";
  h.querySelector("#mo-o1-frist").value = "2027-01-14";
  // To linjer til: én fylles, én står tom og én fjernes.
  const ny = [...skjema.querySelectorAll("button")]
    .find((b) => b.textContent === t("ui.moter.oppgave.ny"));
  ny.click();
  ny.click();
  ny.click();
  assert.equal(skjema.querySelectorAll("fieldset").length, 4);
  h.querySelector("#mo-o2-hva").value = "Rydde lageret";
  h.querySelector("#mo-o4-hva").value = "Skal bort";
  h.querySelector("#mo-o4-hva").closest("fieldset")
    .querySelector("button").click();
  assert.equal(skjema.querySelectorAll("fieldset").length, 3);
  h.querySelector("#mo-dato").value = "2027-01-11";
  h.querySelector("#mo-referat").value = "Vi tar Storgata 12.";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/moter", kropp: {
    dato: "2027-01-11", tittel: "Mandagsmøte",
    referat: "Vi tar Storgata 12.", oppgaver: [
      { hva: "Sende tilbud", hvem: "Kari", frist: "2027-01-14" },
      { hva: "Rydde lageret" }] } });
  assert.ok(await vent(() => h.textContent.includes(t("ui.moter.ny.ok"))));

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("400 fra tjeneren: skjemaet står, med beskjed", async () => {
  SVAR = svar([]);
  const h = nyHoved();
  visMoter(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#mo-tittel")));
  const skjema = h.querySelector("#mo-tittel").closest("form");
  h.querySelector("#mo-tittel").value = "Byggemøte";
  h.querySelector("#mo-referat").value = "Alt i rute.";
  NESTE_FEIL = 400;
  sendInn(skjema);
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.moter.feil.skjema"))));
  assert.equal(h.querySelector("#mo-tittel").value, "Byggemøte");
});

test("uten skriverett: referatene leses, men ingenting kan endres",
  async () => {
    SVAR = svar([M()]);
    const h = nyHoved();
    visMoter(h, ctx(["decisions:read"]));
    assert.ok(await vent(() => !!h.querySelector("#mo-oppgaver-t")));
    assert.ok(h.textContent.includes("Vi tar Storgata 12."));
    assert.equal(seksjon(h, "oppgaver").querySelectorAll("button").length, 0);
    assert.equal(seksjon(h, "referater").querySelectorAll("button").length,
      0);
    const skjema = h.querySelector("#mo-tittel").closest("form");
    assert.ok([...skjema.querySelectorAll("input, button, textarea")]
      .every((x) => x.disabled));
  });
