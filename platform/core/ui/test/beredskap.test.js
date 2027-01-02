// Beredskapslista (280) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: lag en tel-lenke av fritekst, vis «Slett»
// for en leser, la «sett over» være åpen på en tom liste, foreslå en
// hendelse som alt står i lista.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visBeredskap, telLenke, settOverTekst, FORSLAG }
  from "../static/js/flater/beredskap.js";

settI18nForTest(NB, "nb");

const P = (o = {}) => ({ punkt_id: "p-1", hendelse: "Strømmen går",
  kontakt: "Nordlys Elektro", telefon: "+47 400 00 000",
  tiltak: "Slå av hovedbryteren i gangen.",
  endret: "2026-12-20T08:00:00+00:00", ...o });
const SVAR0 = () => ({ firma: "Akme Rør AS", punkter: [], gjennomganger: [],
  sammendrag: { punkter: 0, dogn_siden_gjennomgang: null,
    boer_sees_over: false } });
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
  if (sti === "/v1/beredskap") return ok(SVAR);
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
const kort = (h, hva) => [...h.querySelectorAll("article")]
  .find((a) => a.querySelector("h3").textContent === hva);
const knappetekster = (k) => [...k.querySelectorAll("button")]
  .map((b) => b.textContent);
const sendInn = (h, id) => h.querySelector(id).closest("form")
  .dispatchEvent(new window.Event("submit", { cancelable: true }));

test("tel-lenken bærer bare et nummer", () => {
  assert.equal(telLenke("+47 400 00 000"), "tel:+4740000000");
  assert.equal(telLenke("77 60 00 00"), "tel:77600000");
  assert.equal(telLenke("(110)"), "tel:110");
  // Et pluss midt i ryddes bort — lenken er fortsatt bare et nummer.
  assert.equal(telLenke("+47+4000000"), "tel:+474000000");
  for (const feil of ["", "ring meg", "12", "javascript:alert(1)",
    "1".repeat(20)]) {
    assert.equal(telLenke(feil), null, feil);
  }
});

test("når lista sist ble sett over — i ord", () => {
  const s = (n) => settOverTekst({ dogn_siden_gjennomgang: n });
  assert.equal(s(null), t("ui.beredskap.aldri_sett_over"));
  assert.equal(s(0), "Sett over i dag.");
  assert.equal(s(1), "Sett over i går.");
  assert.equal(s(40), "Sett over for 40 dager siden.");
  assert.equal(s(400), t("ui.beredskap.sett_over_for_lenge"));
  for (const n of FORSLAG) {
    assert.notEqual(t(`ui.beredskap.forslag.${n}`),
      `ui.beredskap.forslag.${n}`);
  }
});

test("lista: hvem dere ringer, nummeret som lenke, og det første dere"
  + " gjør", async () => {
  SVAR = { ...SVAR0(), sammendrag: { punkter: 2,
    dogn_siden_gjennomgang: 40, boer_sees_over: false }, punkter: [
    P(), P({ punkt_id: "p-2", hendelse: "Datasystemet virker ikke",
      kontakt: "Kari hos IT-hjelpen", telefon: "", tiltak: "" })],
  gjennomganger: [{ gjennomgang_id: "g-1", dato: "2026-11-14",
    notat: "Byttet nummer til elektrikeren" }] };
  const h = nyHoved();
  visBeredskap(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll("article").length === 2));
  const a = kort(h, "Strømmen går");
  assert.ok(a.textContent.includes("Ring: Nordlys Elektro"));
  assert.equal(a.querySelector("a").getAttribute("href"), "tel:+4740000000");
  assert.equal(a.querySelector("a").textContent, "+47 400 00 000");
  assert.ok(a.textContent.includes(
    "Gjør først: Slå av hovedbryteren i gangen."));
  assert.deepEqual(knappetekster(a), ["Endre", "Slett"]);
  // Uten nummer og tiltak: bare det som finnes.
  const b = kort(h, "Datasystemet virker ikke");
  assert.equal(b.querySelector("a"), null);
  assert.ok(!b.textContent.includes(t("ui.beredskap.gjor")));
  assert.ok(h.textContent.includes("Akme Rør AS · Sett over for 40 dager"));
  assert.ok(h.textContent.includes("14.11.2026 — Byttet nummer"));
  // Forslagene: ikke det som alt står i lista.
  const forslag = [...h.querySelectorAll('[role="group"] button')]
    .map((x) => x.textContent);
  assert.ok(!forslag.includes("Strømmen går"));
  assert.ok(forslag.includes("Brann") && forslag.length === 5);

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  // UTSKRIFTEN: ett ark, uten knappene til å endre.
  [...h.querySelectorAll("button")]
    .find((x) => x.textContent === "Skriv ut lista").click();
  assert.ok(document.body.classList.contains("lf-skriver"));
  const ark = h.querySelector(".lf-rapport");
  assert.ok(ark.textContent.includes("Beredskapsliste"));
  assert.ok(ark.textContent.includes("Nordlys Elektro · +47 400 00 000"));
  assert.deepEqual(knappetekster(ark), ["Skriv ut", "Tilbake"]);
  // FIRMAETS LOGO øverst på arket: skjult til den er lastet, pynt for
  // skjermleseren (navnet står som tekst), og BORTE når firmaet ikke har en.
  const logo = ark.querySelector("img.utskrift-logo");
  assert.equal(ark.firstElementChild, logo);
  assert.equal(logo.getAttribute("src"), "/v1/firma/logo");
  assert.equal(logo.getAttribute("alt"), "");
  assert.ok(logo.hidden);
  logo.dispatchEvent(new window.Event("load"));
  assert.ok(!logo.hidden);
  logo.dispatchEvent(new window.Event("error"));
  assert.equal(ark.querySelector("img.utskrift-logo"), null);
  [...ark.querySelectorAll("button")]
    .find((x) => x.textContent === "Tilbake").click();
  assert.ok(!document.body.classList.contains("lf-skriver"));
  assert.ok(kort(h, "Strømmen går"));
});

test("nytt punkt: forslaget fyller feltet, og bare det som er skrevet,"
  + " sendes", async () => {
  SVAR = SVAR0();
  const h = nyHoved();
  visBeredskap(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#be-hendelse")));
  assert.ok(h.textContent.includes(t("ui.beredskap.ingen")));
  POSTER.length = 0;
  sendInn(h, "#be-hendelse");
  assert.ok(h.textContent.includes(t("ui.beredskap.feil.hendelse")));
  [...h.querySelectorAll('[role="group"] button')]
    .find((x) => x.textContent === "Vannlekkasje").click();
  assert.equal(h.querySelector("#be-hendelse").value, "Vannlekkasje");
  sendInn(h, "#be-hendelse");
  assert.ok(h.textContent.includes(t("ui.beredskap.feil.kontakt")));
  h.querySelector("#be-kontakt").value = " Rørlegger Olsen ";
  h.querySelector("#be-telefon").value = "ring meg";
  sendInn(h, "#be-hendelse");
  assert.ok(h.textContent.includes(t("ui.beredskap.feil.telefon")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#be-telefon").value = "";
  sendInn(h, "#be-hendelse");
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/beredskap", kropp: {
    hendelse: "Vannlekkasje", kontakt: "Rørlegger Olsen" } });
});

test("«Endre» fyller skjemaet og sender id-en; «Slett» sletter", async () => {
  SVAR = { ...SVAR0(), sammendrag: { punkter: 1,
    dogn_siden_gjennomgang: null, boer_sees_over: true }, punkter: [P()] };
  const h = nyHoved();
  visBeredskap(h, ctx());
  assert.ok(await vent(() => !!kort(h, "Strømmen går")));
  kort(h, "Strømmen går").querySelector("button").click();
  assert.equal(h.querySelector("#be-kontakt").value, "Nordlys Elektro");
  assert.ok(h.textContent.includes(t("ui.beredskap.rett")));
  h.querySelector("#be-telefon").value = "400 11 222";
  POSTER.length = 0;
  sendInn(h, "#be-hendelse");
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0].kropp, { hendelse: "Strømmen går",
    kontakt: "Nordlys Elektro", telefon: "400 11 222",
    tiltak: "Slå av hovedbryteren i gangen.", punkt_id: "p-1" });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.beredskap.endret"))));
  POSTER.length = 0;
  // Ett trykk sletter ingenting: knappen spør først.
  const slett = [...kort(h, "Strømmen går").querySelectorAll("button")]
    .find((x) => x.textContent === "Slett");
  slett.click();
  assert.equal(slett.textContent, "Ja, slett");
  assert.equal(POSTER.length, 0);
  slett.click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/beredskap/p-1/slett", kropp: {} });
});

test("sett over: stengt på en tom liste, og sier om påminnelsen står",
  async () => {
    SVAR = SVAR0();
    const tom = nyHoved();
    visBeredskap(tom, ctx());
    assert.ok(await vent(() => !!tom.querySelector("#be-g-dato")));
    assert.ok(tom.querySelector("#be-g-dato").closest("form")
      .querySelector("button").disabled);
    assert.ok(tom.textContent.includes(
      t("ui.beredskap.gjennomgang.tom_liste")));

    SVAR = { ...SVAR0(), sammendrag: { punkter: 1,
      dogn_siden_gjennomgang: null, boer_sees_over: true }, punkter: [P()] };
    const h = nyHoved();
    visBeredskap(h, ctx());
    assert.ok(await vent(() => !!kort(h, "Strømmen går")));
    assert.ok(h.querySelector(".merke.unntak").textContent
      .includes(t("ui.beredskap.aldri_sett_over")));
    const idag = h.querySelector("#be-g-dato").value;
    h.querySelector("#be-g-dato").value = "2999-01-01";
    POSTER.length = 0;
    sendInn(h, "#be-g-dato");
    assert.ok(h.textContent.includes(t("ui.beredskap.feil.dato")));
    assert.equal(POSTER.length, 0);
    h.querySelector("#be-g-dato").value = idag;
    h.querySelector("#be-g-notat").value = "Alt stemmer";
    sendInn(h, "#be-g-dato");
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/beredskap/gjennomgang",
      kropp: { dato: idag, notat: "Alt stemmer" } });
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.beredskap.gjennomgang.ok"))));
  });

test("en ansatt leser lista, men kan ikke endre den", async () => {
  SVAR = { ...SVAR0(), sammendrag: { punkter: 1,
    dogn_siden_gjennomgang: 3, boer_sees_over: false }, punkter: [P()] };
  const h = nyHoved();
  visBeredskap(h, ctx(["decisions:read"]));
  assert.ok(await vent(() => !!kort(h, "Strømmen går")));
  assert.equal(kort(h, "Strømmen går").querySelectorAll("button").length, 0);
  assert.ok(kort(h, "Strømmen går").querySelector("a"));
  assert.ok([...h.querySelectorAll(
    "form input, form button, form textarea")].every((x) => x.disabled));
});

test("logoen står på alle fem utskriftene", async () => {
  const { readFileSync } = await import("node:fs");
  for (const f of ["beredskap", "avvik", "risiko", "lovfrister", "brevmaler"]) {
    const kilde = readFileSync(new URL(
      `../static/js/flater/${f}.js`, import.meta.url), "utf8");
    assert.match(kilde, /lf-rapport[\s\S]{0,120}utskriftslogo\(\)/, f);
  }
});
