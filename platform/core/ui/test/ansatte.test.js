// Ny ansatt (283) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: regn fristen i siden, vis «Gjort» for en
// leser, vis knapper på en arkivert liste, send prøvetiden som tekst.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visAnsatte, fristtekst, KODER }
  from "../static/js/flater/ansatte.js";

settI18nForTest(NB, "nb");

const A = (o = {}) => ({ ansatt_id: "a-1", navn: "Ola Lærling",
  stilling: "Lærling", startdato: "2027-01-04", provetid_mnd: 6,
  provetid_slutt: "2027-07-04", aktiv: true, gjenstaar: 3, steg: [
    { kode: "forsikring", frist: "2027-01-04", ferdig_dato: "2027-01-04",
      dogn_til_frist: null },
    { kode: "opplaering", frist: "2027-01-04", ferdig_dato: "2027-01-04",
      dogn_til_frist: null },
    { kode: "arbeidsavtale", frist: "2027-01-11", ferdig_dato: null,
      dogn_til_frist: -2 },
    { kode: "a_melding", frist: "2027-02-05", ferdig_dato: null,
      dogn_til_frist: 23 },
    { kode: "provetid", frist: "2027-06-20", ferdig_dato: null,
      dogn_til_frist: 158 }], ...o });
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
  if (sti === "/v1/ansatte") return ok(SVAR);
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
const kort = (h, navn) => [...h.querySelectorAll("article")]
  .find((a) => a.querySelector("h3").textContent.includes(navn));
const rad = (k, tittel) => [...k.querySelectorAll("li")]
  .find((li) => li.querySelector(".kvakt-hvem strong").textContent
    === tittel);
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));
const S0 = (ansatte) => ({ ansatte, sammendrag: {
  aktive: ansatte.filter((a) => a.aktiv).length, gjenstaar: 3,
  over_fristen: 1 } });

test("fristen i ord, og hvert steg har navn og begrunnelse", () => {
  assert.equal(fristtekst(23), "om 23 dager");
  assert.equal(fristtekst(1), "i morgen");
  assert.equal(fristtekst(0), "i dag");
  assert.equal(fristtekst(-1), "1 dag over fristen");
  assert.equal(fristtekst(-9), "9 dager over fristen");
  for (const k of KODER) {
    assert.notEqual(t(`ui.ansatte.steg.${k}`), `ui.ansatte.steg.${k}`);
    assert.notEqual(t(`ui.ansatte.hvorfor.${k}`), `ui.ansatte.hvorfor.${k}`);
  }
  // Sju dager og den 5. står i teksten kunden leser.
  assert.ok(t("ui.ansatte.hvorfor.arbeidsavtale").includes("sju dager"));
  assert.ok(t("ui.ansatte.hvorfor.a_melding").includes("den 5."));
});

test("lista: hvert steg med frist i ord, og «Gjort» på det som gjenstår",
  async () => {
    SVAR = S0([A(), A({ ansatt_id: "a-2", navn: "Kari Svenn", stilling: "",
      aktiv: false, gjenstaar: 0, provetid_mnd: 0, provetid_slutt: null })]);
    const h = nyHoved();
    visAnsatte(h, ctx());
    assert.ok(await vent(() => h.querySelectorAll("article").length === 2));
    assert.ok(h.textContent.includes("3 steg gjenstår. 1 er over fristen."));
    const a = kort(h, "Ola Lærling");
    assert.equal(a.querySelector("h3").textContent, "Ola Lærling · Lærling");
    assert.ok(a.textContent.includes("første arbeidsdag 04.01.2027"));
    assert.ok(a.textContent.includes("prøvetid til 04.07.2027"));
    const avtale = rad(a, "Skriftlig arbeidsavtale");
    assert.equal(avtale.querySelector(".merke.stopp").textContent,
      "Over fristen");
    assert.ok(avtale.textContent.includes(
      "innen 11.01.2027 · 2 dager over fristen"));
    assert.ok(avtale.textContent.includes("sju dager"));
    assert.equal(avtale.querySelector("button").textContent, "Gjort");
    const forsikring = rad(a, "Yrkesskadeforsikring");
    assert.equal(forsikring.querySelector(".merke.tillat").textContent,
      "Gjort");
    assert.ok(forsikring.textContent.includes("gjort 04.01.2027"));
    assert.equal(forsikring.querySelector("button").textContent, "Angre");
    // Arkivert: ingen knapper, og «ingen prøvetid» står som ord.
    const b = kort(h, "Kari Svenn");
    assert.equal(b.querySelectorAll("button").length, 0);
    assert.ok(b.textContent.includes(t("ui.ansatte.uten_provetid")));
    // I arkivet løper ingen frist: «Ikke gjort», aldri «Over fristen».
    assert.equal(b.querySelectorAll(".merke.stopp").length, 0);
    assert.ok(b.textContent.includes(t("ui.ansatte.merke.ikke_gjort")));
    assert.ok(!b.textContent.includes("over fristen"));

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("«Gjort», «Angre» og «Arkiver» går til riktig dør", async () => {
  SVAR = S0([A()]);
  const h = nyHoved();
  visAnsatte(h, ctx());
  assert.ok(await vent(() => !!kort(h, "Ola Lærling")));
  POSTER.length = 0;
  rad(kort(h, "Ola Lærling"), "Skriftlig arbeidsavtale")
    .querySelector("button").click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/ansatte/a-1/steg",
    kropp: { kode: "arbeidsavtale", ferdig: true } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.ansatte.steg_ok"))));
  POSTER.length = 0;
  rad(kort(h, "Ola Lærling"), "Yrkesskadeforsikring")
    .querySelector("button").click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0].kropp, { kode: "forsikring", ferdig: false });
  assert.ok(await vent(() => h.textContent.includes(t("ui.ansatte.angret"))));
  // Arkiver — og et nei fra serveren står på skjermen.
  POSTER.length = 0;
  NESTE_FEIL = 409;
  [...kort(h, "Ola Lærling").querySelectorAll("button")]
    .find((b) => b.textContent === t("ui.ansatte.arkiver")).click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/ansatte/a-1/arkiver", kropp: {} });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.ansatte.feil.arkivert"))));
});

test("ny ansatt: navn og dag, og prøvetiden sendes som tall", async () => {
  SVAR = S0([]);
  const h = nyHoved();
  visAnsatte(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#an-navn")));
  assert.ok(h.textContent.includes(t("ui.ansatte.ingen")));
  const skjema = h.querySelector("#an-navn").closest("form");
  assert.match(h.querySelector("#an-start").value, /^\d{4}-\d{2}-\d{2}$/);
  assert.equal(h.querySelector("#an-provetid").value, "6");
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.ansatte.feil.navn")));
  h.querySelector("#an-navn").value = " Ola Lærling ";
  h.querySelector("#an-start").value = "";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.ansatte.feil.start")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#an-start").value = "2027-01-04";
  h.querySelector("#an-provetid").value = "3";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/ansatte", kropp: {
    navn: "Ola Lærling", startdato: "2027-01-04", provetid_mnd: 3 } });
  assert.ok(await vent(() => h.textContent.includes(t("ui.ansatte.ny.ok"))));
});

test("uten skriverett: lista vises, men ingenting kan endres", async () => {
  SVAR = S0([A()]);
  const h = nyHoved();
  visAnsatte(h, ctx(["decisions:read", "security:read"]));
  assert.ok(await vent(() => !!kort(h, "Ola Lærling")));
  assert.equal(kort(h, "Ola Lærling").querySelectorAll("button").length, 0);
  assert.ok([...h.querySelectorAll("form input, form button, form select")]
    .every((x) => x.disabled));
});

test("284: en som slutter — «Slutter» som ord, siste arbeidsdag, og ingen"
  + " prøvetid i skjemaet", async () => {
  SVAR = S0([A({ ansatt_id: "a-3", navn: "Per Slutter", type: "slutt",
    provetid_mnd: 0, provetid_slutt: null, steg: [
      { kode: "sluttattest", frist: "2027-01-04", ferdig_dato: null,
        dogn_til_frist: 10 },
      { kode: "epost", frist: "2027-02-03", ferdig_dato: null,
        dogn_til_frist: 40 }] })]);
  const h = nyHoved();
  visAnsatte(h, ctx());
  assert.ok(await vent(() => !!kort(h, "Per Slutter")));
  const a = kort(h, "Per Slutter");
  assert.equal(a.querySelector(".merke.unntak").textContent, "Slutter");
  assert.ok(a.textContent.includes("siste arbeidsdag 04.01.2027"));
  assert.ok(!a.textContent.includes("prøvetid"));
  assert.ok(rad(a, "Sluttattest").textContent.includes("§ 15-15"));
  assert.ok(rad(a, "E-postkontoen avsluttet").textContent
    .includes("Vi har satt 30 dager"));
  // Skjemaet: valget bytter ledeteksten og skjuler prøvetiden.
  const hva = h.querySelector("#an-type");
  const prove = h.querySelector("#an-provetid").closest(".felt");
  assert.equal(prove.hidden, false);
  hva.value = "slutt";
  hva.dispatchEvent(new window.Event("change", { bubbles: true }));
  assert.equal(prove.hidden, true);
  assert.equal(h.querySelector('label[for="an-start"]').textContent,
    "Siste arbeidsdag");
  h.querySelector("#an-navn").value = "Per Slutter";
  h.querySelector("#an-start").value = "2027-01-04";
  POSTER.length = 0;
  sendInn(h.querySelector("#an-navn").closest("form"));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0].kropp, { navn: "Per Slutter",
    startdato: "2027-01-04", type: "slutt" });
});
