// Firmaets navn og organisasjonsnummer på «Firma»-siden — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: vis delen for en ansatt, vis den for en
// tenant uten rad i firmaregisteret, send et nummer som ikke er ni siffer,
// send tom streng i stedet for null når feltet er tomt, si «lagret» når
// serveren avviste nummeret.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { identitetsdel } from "../static/js/flater/kundeadmin.js";

settI18nForTest(NB, "nb");

let FIRMA;
let AVVIS = false;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if (sti !== "/v1/firma/identitet") {
    return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
  }
  if ((opts.method || "GET") === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push(kropp);
    if (AVVIS) {
      return { ok: false, status: 400,
        json: async () => ({ feil: "request_feilformet" }) };
    }
    FIRMA = { registrert: true, ...kropp };
    return ok(FIRMA);
  }
  return ok(FIRMA);
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ADMIN = ["decisions:read", "firma:avslutt"];
const ctx = (scopes = ADMIN) => ({ sprak: "nb", tenant: "akme", scopes,
  paaUautorisert() {} });
const S = (n) => t(`ui.firma.identitet.${n}`);
const send = (skjema) => skjema.dispatchEvent(
  new window.Event("submit", { bubbles: true, cancelable: true }));
function tegn(c = ctx()) {
  POSTER.length = 0;
  const boks = identitetsdel(c);
  nyttBrett().append(boks);
  return boks;
}

test("administratoren legger inn organisasjonsnummeret etterpå", async () => {
  FIRMA = { registrert: true, navn: "Akme Rør AS", orgnummer: null };
  AVVIS = false;
  const boks = tegn();
  assert.ok(await vent(() => !boks.hidden));
  assert.equal(boks.querySelector("#fid-navn").value, "Akme Rør AS");
  assert.equal(boks.querySelector("#fid-org").value, "");
  const brudd = await alvorligeBrudd(boks);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  // Åtte sifre: ingenting sendes, og feltet sier hvorfor.
  boks.querySelector("#fid-org").value = "91234567";
  send(boks.querySelector("form"));
  assert.equal(POSTER.length, 0);
  assert.equal(boks.querySelector(".melding").textContent, S("feil.orgnr"));
  assert.equal(boks.querySelector("#fid-org").getAttribute("aria-invalid"),
    "true");

  // Med mellomrom, slik det står på brevarket.
  boks.querySelector("#fid-org").value = "912 345 678";
  send(boks.querySelector("form"));
  assert.ok(await vent(() =>
    boks.querySelector(".melding").textContent === S("lagret")));
  assert.deepEqual(POSTER, [{ navn: "Akme Rør AS", orgnummer: "912345678" }]);
  assert.equal(boks.querySelector("#fid-org").value, "912345678");
});

test("tomt nummer sendes som null, og et tomt navn sendes ikke", async () => {
  FIRMA = { registrert: true, navn: "Akme Rør AS", orgnummer: "912345678" };
  AVVIS = false;
  const boks = tegn();
  assert.ok(await vent(() => !boks.hidden));
  boks.querySelector("#fid-navn").value = "  ";
  send(boks.querySelector("form"));
  assert.equal(POSTER.length, 0);
  assert.equal(boks.querySelector(".melding").textContent, S("feil.navn"));
  boks.querySelector("#fid-navn").value = "Akme Rør og Varme AS";
  boks.querySelector("#fid-org").value = "";
  send(boks.querySelector("form"));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0],
    { navn: "Akme Rør og Varme AS", orgnummer: null });
});

test("serveren avviser kontrollsifferet: siden sier det, ikke «lagret»", async () => {
  FIRMA = { registrert: true, navn: "Akme Rør AS", orgnummer: null };
  AVVIS = true;
  const boks = tegn();
  assert.ok(await vent(() => !boks.hidden));
  boks.querySelector("#fid-org").value = "123456789";
  send(boks.querySelector("form"));
  assert.ok(await vent(() =>
    boks.querySelector(".melding").textContent === S("feil.orgnr")));
  assert.equal(boks.querySelector("button[type=submit]").disabled, false);
});

test("delen finnes ikke for en ansatt, eller uten rad i firmaregisteret", async () => {
  FIRMA = { registrert: true, navn: "Akme Rør AS", orgnummer: null };
  const ansatt = tegn(ctx(["decisions:read"]));
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(ansatt.hidden, true);
  assert.equal(ansatt.querySelector("form"), null);
  FIRMA = { registrert: false, navn: null, orgnummer: null };
  const gammel = tegn();
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(gammel.hidden, true);
});

// FIRMAETS LOGO (292). Feil type og for stort bilde stoppes før noe sendes;
// et godkjent bilde sendes base64-kodet, og skallet får beskjed.
test("logoen: feil type og for stort bilde sendes ikke; et godt bilde lastes opp", async () => {
  const { logodel, LOGO_MAKS_BYTE } =
    await import("../static/js/flater/kundeadmin.js");
  const sendt = [];
  const forrige = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    if (String(url).split("?")[0] === "/v1/firma/logo"
        && (opts.method || "GET") === "POST") {
      sendt.push(JSON.parse(opts.body));
      return ok({ logo: true });
    }
    return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
  };
  let varslet = 0;
  const paa = () => { varslet += 1; };
  document.addEventListener("disponit:firmalogo", paa);
  try {
    const del = logodel(ctx());
    nyttBrett().append(del);
    const fil = del.querySelector("#fid-logo-fil");
    assert.equal(fil.getAttribute("accept"), "image/png,image/jpeg");
    assert.ok(del.querySelector('label[for="fid-logo-fil"]').textContent);
    const velg = (f) => {
      Object.defineProperty(fil, "files", { configurable: true, value: [f] });
      fil.dispatchEvent(new window.Event("change", { bubbles: true }));
    };
    const status = () => del.querySelector('[role="status"]').textContent;
    velg(new window.File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }));
    assert.equal(status(), t("ui.firma.logo.feil.type"));
    velg(new window.File([new Uint8Array(LOGO_MAKS_BYTE + 1)], "stor.png",
      { type: "image/png" }));
    assert.equal(status(), t("ui.firma.logo.feil.stor"));
    assert.equal(sendt.length, 0, "et avvist bilde ble sendt");
    velg(new window.File([new Uint8Array([137, 80, 78, 71])], "logo.png",
      { type: "image/png" }));
    assert.ok(await vent(() => sendt.length === 1));
    assert.equal(sendt[0].data, "iVBORw==");
    assert.ok(await vent(() => status() === t("ui.firma.logo.lagret")));
    assert.equal(varslet, 1, "skallet fikk ikke beskjed om ny logo");
  } finally {
    document.removeEventListener("disponit:firmalogo", paa);
    globalThis.fetch = forrige;
  }
});
