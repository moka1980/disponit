// Jobber (281) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: regn timer i flyttall, send en halvt
// utfylt milepæl, la «Ferdig» gå uten at det står hva som ble gjort, vis
// knappene for en leser, regn fristen i siden.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visJobber, tilMinutter, timetekst, fristtekst, bruktTekst }
  from "../static/js/flater/jobber.js";

settI18nForTest(NB, "nb");

const J = (o = {}) => ({ jobb_id: "j-1", kunde: "Kari Hansen",
  navn: "Nytt bad, Storgata 4", avtalt_ore: 6000000, brukt_ore: 4200000,
  minutter: 450, start: "2026-12-01", frist: "2027-01-20",
  dogn_til_frist: 27, aktiv: true, milepaeler: [
    { nr: 1, navn: "Riving ferdig", frist: "2026-12-20",
      ferdig: "2026-12-19", hva: "Alt revet.", dogn_over_frist: null },
    { nr: 2, navn: "Rørlegger ferdig", frist: "2027-01-05", ferdig: null,
      hva: null, dogn_over_frist: -12 }], ...o });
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
  if (sti === "/v1/jobber") return ok(SVAR);
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = (scopes = ["decisions:read", "okonomi:read",
  "bestilling:opprett"]) =>
  ({ sprak: "nb", tenant: "acme", scopes, paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const kort = (h, navn) => [...h.querySelectorAll("article")]
  .find((a) => a.querySelector("h3").textContent.includes(navn));
const trykk = (rot, tekst) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === tekst).click();
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));
const S0 = (jobber) => ({ jobber, sammendrag: {
  aktive: jobber.filter((j) => j.aktiv).length, over_fristen: 0,
  over_pris: 0 } });

test("timer i hele minutter, og tallene i ord", () => {
  assert.equal(tilMinutter("7,5"), 450);
  assert.equal(tilMinutter("1.25"), 75);
  assert.equal(tilMinutter("0,1"), 6);
  assert.equal(tilMinutter("24"), 1440);
  // 1,15 × 60 er 68,99999… i flyttall: skal bli 69.
  assert.equal(tilMinutter("1,15"), 69);
  for (const feil of ["", "0", "abc", "-2", "25", "1,234"]) {
    assert.equal(tilMinutter(feil), null, feil);
  }
  assert.equal(timetekst(450), "7,5 t");
  assert.equal(timetekst(60), "1 t");
  assert.equal(timetekst(125), "2 t 5 min");
  assert.equal(timetekst(20), "20 min");
  assert.equal(fristtekst(27), "27 dager igjen");
  assert.equal(fristtekst(0), "Frist i dag");
  assert.equal(fristtekst(-1), "1 dag over fristen");
  assert.equal(bruktTekst(J()),
    "brukt 42 000,00 kr av 60 000,00 kr (70 %)");
  assert.equal(bruktTekst(J({ avtalt_ore: 0 })), "brukt 42 000,00 kr");
});

test("lista: fristen, brukt mot avtalt, og milepælene med neste steg",
  async () => {
    SVAR = { jobber: [J(),
      J({ jobb_id: "j-2", navn: "Garasje", kunde: "Per Olsen",
        brukt_ore: 7000000, dogn_til_frist: -3, milepaeler: [] }),
      J({ jobb_id: "j-3", navn: "Befaring", kunde: "Ola", aktiv: false,
        milepaeler: [] })],
    sammendrag: { aktive: 2, over_fristen: 1, over_pris: 1 } };
    const h = nyHoved();
    visJobber(h, ctx());
    assert.ok(await vent(() => h.querySelectorAll("article").length === 3));
    assert.ok(h.textContent.includes(
      "Pågår: 2. Over fristen: 1. Over avtalt pris: 1."));
    const a = kort(h, "Nytt bad");
    assert.equal(a.querySelector("h3").textContent,
      "Nytt bad, Storgata 4 · Kari Hansen");
    assert.ok(a.textContent.includes("frist 20.01.2027"));
    assert.ok(a.textContent.includes("brukt 42 000,00 kr av 60 000,00 kr"));
    assert.ok(a.textContent.includes("27 dager igjen"));
    assert.ok(a.textContent.includes("Ferdig 19.12.2026: Alt revet."));
    assert.ok(a.textContent.includes("05.01.2027 · 12 dager igjen"));
    // Bare milepælen som gjenstår, har «Ferdig»-knapp.
    assert.equal([...a.querySelectorAll("li button")].length, 1);
    assert.deepEqual([...a.querySelectorAll(":scope > .knapperad button")]
      .map((b) => b.textContent),
    ["Før timer", "Endre milepæler", "Jobben er ferdig"]);
    // Over fristen og over prisen står som ORD.
    const b = kort(h, "Garasje");
    assert.ok(b.textContent.includes("3 dager over fristen"));
    assert.ok(b.textContent.includes(t("ui.jobber.over_pris")));
    // Ferdig jobb: ingenting å trykke på.
    assert.equal(kort(h, "Befaring").querySelectorAll("button").length, 0);

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("milepæl ferdig krever tekst; timer føres som minutter og øre",
  async () => {
    SVAR = S0([J()]);
    const h = nyHoved();
    visJobber(h, ctx());
    assert.ok(await vent(() => !!kort(h, "Nytt bad")));
    const a = kort(h, "Nytt bad");
    a.querySelector("li button").click();
    let skjema = document.querySelector(".dialog.skuff form");
    POSTER.length = 0;
    sendInn(skjema);
    assert.ok(skjema.textContent.includes(t("ui.jobber.feil.hva")));
    assert.equal(POSTER.length, 0);
    skjema.querySelector("textarea").value = " Rørene er lagt. ";
    sendInn(skjema);
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/jobber/j-1/milepael",
      kropp: { nr: 2, hva: "Rørene er lagt." } });
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.jobber.milepael.ok"))));

    const k = kort(h, "Nytt bad");
    trykk(k, "Før timer");
    skjema = document.querySelector(".dialog.skuff form");
    const felt = (slutt) => skjema.querySelector(`[id$="${slutt}"]`);
    const idag = felt("-dato").value;
    POSTER.length = 0;
    felt("-timer").value = "mange";
    sendInn(skjema);
    assert.ok(skjema.textContent.includes(t("ui.jobber.feil.timer")));
    felt("-timer").value = "7,5";
    felt("-kost").value = "4 500,50";
    sendInn(skjema);
    assert.ok(skjema.textContent.includes(t("ui.jobber.feil.hva_arbeid")));
    assert.equal(POSTER.length, 0);
    felt("-arb").value = "Riving";
    sendInn(skjema);
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/jobber/j-1/arbeid", kropp: {
      dato: idag, minutter: 450, kostnad_ore: 450050, hva: "Riving" } });
  });

test("endre milepæler sender bare de som gjenstår; jobben avsluttes med"
  + " en setning; et nei fra registeret står på skjermen", async () => {
  SVAR = S0([J()]);
  const h = nyHoved();
  visJobber(h, ctx());
  assert.ok(await vent(() => !!kort(h, "Nytt bad")));
  let k = kort(h, "Nytt bad");
  trykk(k, "Endre milepæler");
  let skjema = document.querySelector(".dialog.skuff form");
  // Den ferdige er ikke med i skjemaet.
  assert.deepEqual([...skjema.querySelectorAll(".jb-m-navn")]
    .map((x) => x.value), ["Rørlegger ferdig"]);
  trykk(skjema, "+ Milepæl");
  const navn = [...skjema.querySelectorAll(".jb-m-navn")];
  const frister = [...skjema.querySelectorAll(".jb-m-frist")];
  navn[1].value = "Flislegging ferdig";
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(skjema.textContent.includes(t("ui.jobber.feil.milepael")));
  assert.equal(POSTER.length, 0);
  frister[1].value = "2027-01-15";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/jobber/j-1/milepaeler", kropp: {
    milepaeler: [{ navn: "Rørlegger ferdig", frist: "2027-01-05" },
      { navn: "Flislegging ferdig", frist: "2027-01-15" }] } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.jobber.milepaeler.ok"))));

  k = kort(h, "Nytt bad");
  trykk(k, "Jobben er ferdig");
  skjema = document.querySelector(".dialog.skuff form");
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(skjema.textContent.includes(t("ui.jobber.feil.merknad")));
  skjema.querySelector("textarea").value = "Overlevert.";
  NESTE_FEIL = 409;
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/jobber/j-1/ferdig",
    kropp: { merknad: "Overlevert." } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.jobber.feil.avvist"))));
});

test("ny jobb: pris og milepæler er valgfrie, og en tom rad er ikke en"
  + " feil", async () => {
  SVAR = S0([]);
  const h = nyHoved();
  visJobber(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#jb-kunde")));
  assert.ok(h.textContent.includes(t("ui.jobber.ingen")));
  const skjema = h.querySelector("#jb-kunde").closest("form");
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.jobber.feil.kunde")));
  h.querySelector("#jb-kunde").value = "Kari Hansen";
  h.querySelector("#jb-navn").value = "Nytt bad";
  h.querySelector("#jb-pris").value = "seksti";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.jobber.feil.pris")));
  h.querySelector("#jb-pris").value = "";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.jobber.feil.frist")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#jb-frist").value = "2027-02-01";
  trykk(skjema, "+ Milepæl");
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/jobber", kropp: {
    kunde: "Kari Hansen", navn: "Nytt bad", avtalt_ore: 0,
    frist: "2027-02-01" } });
  assert.ok(await vent(() => h.textContent.includes(t("ui.jobber.ny.ok"))));
});

test("uten skriverett: lista vises, men ingenting kan endres", async () => {
  SVAR = S0([J()]);
  const h = nyHoved();
  visJobber(h, ctx(["decisions:read", "okonomi:read"]));
  assert.ok(await vent(() => !!kort(h, "Nytt bad")));
  assert.equal(kort(h, "Nytt bad").querySelectorAll("button").length, 0);
  assert.ok([...h.querySelectorAll("form input, form button")]
    .every((x) => x.disabled));
});
