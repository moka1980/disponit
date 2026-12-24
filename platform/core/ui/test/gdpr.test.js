// Personvernforespørsler (279) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: regn fristen i siden, vis «Forleng» to
// ganger, lagre et tomt svar, la en leser skrive, send en dato fram i tid.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visGdpr, fristtekst, timetekst, TYPER }
  from "../static/js/flater/gdpr.js";

settI18nForTest(NB, "nb");

const S = (o = {}) => ({ sak_id: "s-1", type: "innsyn", hvem: "Kari Hansen",
  mottatt: "2026-12-10", frist: "2027-01-10", dogn_til_frist: 16,
  forlenget: false, forlengelse_begrunnelse: null, status: "apen",
  svar: null, lukket: null, ...o });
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
    return ok({ ...SVAR, sak_id: "s-ny", ny: true, paaminnelse: true });
  }
  if (sti === "/v1/gdpr") return ok(SVAR);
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
const kort = (h, hvem) => [...h.querySelectorAll("article")]
  .find((a) => a.querySelector("h3").textContent.includes(hvem));
const knappetekster = (k) => [...k.querySelectorAll("button")]
  .map((b) => b.textContent);
const trykk = (k, tekst) => [...k.querySelectorAll("button")]
  .find((b) => b.textContent === tekst).click();
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));

test("fristen i ord — siden regner ikke, den oversetter", () => {
  assert.equal(fristtekst(S({ dogn_til_frist: 16 })), "16 dager igjen");
  assert.equal(fristtekst(S({ dogn_til_frist: 1 })), "1 dag igjen");
  assert.equal(fristtekst(S({ dogn_til_frist: 0 })), "Siste frist i dag");
  assert.equal(fristtekst(S({ dogn_til_frist: -1 })), "1 dag over fristen");
  assert.equal(fristtekst(S({ dogn_til_frist: -9 })), "9 dager over fristen");
  for (const x of TYPER) {
    assert.notEqual(t(`ui.gdpr.type.${x}`), `ui.gdpr.type.${x}`);
    assert.notEqual(t(`ui.gdpr.typevalg.${x}`), `ui.gdpr.typevalg.${x}`);
  }
});

test("lista: hvert kort sier fristen og det som kan gjøres", async () => {
  SVAR = { sammendrag: { apne: 3, over_fristen: 1 }, saker: [
    S(),
    S({ sak_id: "s-2", hvem: "Per Olsen", type: "sletting",
      dogn_til_frist: -3, frist: "2026-12-21" }),
    S({ sak_id: "s-3", hvem: "Kunde 1042", forlenget: true,
      frist: "2027-03-10", dogn_til_frist: 75,
      forlengelse_begrunnelse: "Ligger i tre systemer." }),
    S({ sak_id: "s-4", hvem: "Ola Nordmann", status: "besvart",
      svar: "Sendte kopi på e-post.", lukket: "2026-12-20" }),
    S({ sak_id: "s-5", hvem: "Anne Berg", status: "avvist",
      svar: "Bokføringsloven krever det." })] };
  const h = nyHoved();
  visGdpr(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll("article").length === 5));
  const a = kort(h, "Kari Hansen");
  assert.equal(a.querySelector("h3").textContent, "Innsyn · Kari Hansen");
  assert.ok(a.textContent.includes("mottatt 10.12.2026"));
  assert.ok(a.textContent.includes("svarfrist 10.01.2027"));
  assert.ok(a.textContent.includes("16 dager igjen"));
  assert.deepEqual(knappetekster(a),
    ["Skriv hva dere svarte", "Forleng fristen", "Avslå"]);
  // Over fristen: rødt merke med tallet.
  const b = kort(h, "Per Olsen");
  assert.ok(b.querySelector(".merke.stopp").textContent
    .includes("3 dager over fristen"));
  // Forlenget: ingen ny forlengelse, og grunnen står der.
  const c = kort(h, "Kunde 1042");
  assert.deepEqual(knappetekster(c), ["Skriv hva dere svarte", "Avslå"]);
  assert.ok(c.textContent.includes("forlenget svarfrist 10.03.2027"));
  assert.ok(c.textContent.includes("Ligger i tre systemer."));
  // Avsluttet: svaret står, og det er ingenting å trykke på.
  const d = kort(h, "Ola Nordmann");
  assert.equal(d.querySelectorAll("button").length, 0);
  assert.ok(d.textContent.includes("Besvart 20.12.2026"));
  assert.ok(d.textContent.includes("Dere svarte: Sendte kopi på e-post."));
  assert.ok(kort(h, "Anne Berg").textContent.includes(
    "Dere avslo fordi: Bokføringsloven krever det."));
  assert.ok(h.textContent.includes(t("ui.gdpr.avsluttet")));

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("svar, forlengelse og avslag krever tekst, og går til riktig dør",
  async () => {
    SVAR = { sammendrag: { apne: 1, over_fristen: 0 }, saker: [S()] };
    for (const [knapp, lagre, sti, felt, tom] of [
      ["Skriv hva dere svarte", "Lagre svaret", "/v1/gdpr/s-1/svar", "svar",
        "ui.gdpr.svar.tom"],
      ["Forleng fristen", "Forleng med to måneder", "/v1/gdpr/s-1/forleng",
        "begrunnelse", "ui.gdpr.forleng.tom"],
      ["Avslå", "Lagre avslaget", "/v1/gdpr/s-1/avslaa", "begrunnelse",
        "ui.gdpr.avslaa.tom"]]) {
      const h = nyHoved();
      visGdpr(h, ctx());
      assert.ok(await vent(() => !!kort(h, "Kari Hansen")));
      const k = kort(h, "Kari Hansen");
      trykk(k, knapp);
      const skjema = k.querySelector("form");
      assert.ok(knappetekster(skjema).includes(lagre), knapp);
      POSTER.length = 0;
      sendInn(skjema);
      assert.ok(k.textContent.includes(t(tom)), knapp);
      assert.equal(POSTER.length, 0);
      skjema.querySelector("textarea").value = "  Tekst her.  ";
      sendInn(skjema);
      assert.ok(await vent(() => POSTER.length === 1));
      assert.deepEqual(POSTER[0], { sti, kropp: { [felt]: "Tekst her." } });
    }
    // «Avbryt» lukker skjemaet uten å sende.
    const h = nyHoved();
    visGdpr(h, ctx());
    assert.ok(await vent(() => !!kort(h, "Kari Hansen")));
    const k = kort(h, "Kari Hansen");
    trykk(k, "Avslå");
    POSTER.length = 0;
    trykk(k.querySelector("form"), "Avbryt");
    assert.equal(k.querySelector("form"), null);
    assert.equal(POSTER.length, 0);
    // Registeret sier nei: meldingen står på skjermen.
    trykk(k, "Skriv hva dere svarte");
    k.querySelector("textarea").value = "Svar";
    NESTE_FEIL = 409;
    sendInn(k.querySelector("form"));
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.gdpr.feil.tilstand"))));
  });

test("ny forespørsel: tre felt, dagens dato, og aldri fram i tid",
  async () => {
    SVAR = { sammendrag: { apne: 0, over_fristen: 0 }, saker: [] };
    const h = nyHoved();
    visGdpr(h, ctx());
    assert.ok(await vent(() => !!h.querySelector("#gd-hvem")));
    assert.ok(h.textContent.includes(t("ui.gdpr.ingen")));
    assert.equal(h.querySelectorAll("#gd-type option").length, 6);
    const idag = h.querySelector("#gd-mottatt").value;
    assert.match(idag, /^\d{4}-\d{2}-\d{2}$/);
    const skjema = h.querySelector("#gd-hvem").closest("form");
    POSTER.length = 0;
    sendInn(skjema);
    assert.ok(h.textContent.includes(t("ui.gdpr.feil.hvem")));
    h.querySelector("#gd-hvem").value = " Kari Hansen ";
    h.querySelector("#gd-mottatt").value = "2999-01-01";
    sendInn(skjema);
    assert.ok(h.textContent.includes(t("ui.gdpr.feil.mottatt")));
    assert.equal(POSTER.length, 0);
    h.querySelector("#gd-mottatt").value = "2026-12-20";
    h.querySelector("#gd-type").value = "sletting";
    sendInn(skjema);
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/gdpr", kropp: {
      type: "sletting", hvem: "Kari Hansen", mottatt: "2026-12-20" } });
    assert.ok(await vent(() => h.textContent.includes(t("ui.gdpr.ny.ok"))));
  });

test("en administrator uten skriverett ser lista, men kan ikke skrive",
  async () => {
    SVAR = { sammendrag: { apne: 1, over_fristen: 0 }, saker: [S()] };
    const h = nyHoved();
    visGdpr(h, ctx(["decisions:read", "security:read"]));
    assert.ok(await vent(() => !!kort(h, "Kari Hansen")));
    assert.equal(kort(h, "Kari Hansen").querySelectorAll("button").length, 0);
    assert.ok([...h.querySelectorAll("form input, form button, form select")]
      .every((x) => x.disabled));
  });

// ---- 285: personvernbrudd ------------------------------------------------

const B = (o = {}) => ({ brudd_id: "b-1", oppdaget: "2027-01-10T08:30",
  frist: "2027-01-13T08:30",
  hva: "Sendte lønnsslipp til feil ansatt på e-post.", berorte: "én ansatt",
  status: "apen", begrunnelse: null, avgjort: null, timer_til_frist: 41,
  ...o });

test("285: 72-timersfristen i ord", () => {
  assert.equal(timetekst(41), "41 timer igjen");
  assert.equal(timetekst(1), "1 time igjen");
  assert.equal(timetekst(0), "Under 1 time igjen");
  assert.equal(timetekst(-1), "1 time over fristen");
  assert.equal(timetekst(-8), "8 timer over fristen");
});

test("285: bruddet viser fristen, og lukkes bare med en begrunnelse",
  async () => {
    SVAR = { sammendrag: { apne: 0, over_fristen: 0, brudd_apne: 1,
      brudd_over_fristen: 0 }, saker: [], brudd: [B(),
      B({ brudd_id: "b-2", hva: "Brev sendt til gammel adresse.",
        berorte: "", status: "ikke_meldepliktig", timer_til_frist: null,
        begrunnelse: "Brevet kom uåpnet i retur.",
        avgjort: "2027-01-05T14:00" })] };
    const h = nyHoved();
    visGdpr(h, ctx());
    assert.ok(await vent(() => !!kort(h, "Sendte lønnsslipp")));
    assert.ok(h.textContent.includes(t("ui.gdpr.brudd.slik")));
    const a = kort(h, "Sendte lønnsslipp");
    assert.ok(a.textContent.includes("oppdaget 10.01.2027 kl. 08:30"));
    assert.ok(a.textContent.includes("frist 13.01.2027 kl. 08:30"));
    assert.ok(a.textContent.includes("gjelder én ansatt"));
    assert.equal(a.querySelector(".merke").textContent, "41 timer igjen");
    assert.deepEqual(knappetekster(a),
      ["Vi har meldt det", "Ikke meldepliktig"]);
    const lukket = kort(h, "Brev sendt til gammel adresse.");
    assert.equal(lukket.querySelectorAll("button").length, 0);
    assert.ok(lukket.textContent.includes(
      "Vurdert som ikke meldepliktig 05.01.2027 kl. 14:00"));
    assert.ok(lukket.textContent.includes(
      "Dere skrev: Brevet kom uåpnet i retur."));

    trykk(a, "Ikke meldepliktig");
    const skjema = a.querySelector("form");
    POSTER.length = 0;
    sendInn(skjema);
    assert.ok(a.textContent.includes(t("ui.gdpr.brudd.tom")));
    assert.equal(POSTER.length, 0);
    skjema.querySelector("textarea").value = " Ingen har sett det. ";
    sendInn(skjema);
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/gdpr/brudd/b-1/avgjor",
      kropp: { utfall: "ikke_meldepliktig",
        begrunnelse: "Ingen har sett det." } });

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("285: nytt brudd — hva og når, aldri fram i tid", async () => {
  SVAR = { sammendrag: { apne: 0, over_fristen: 0, brudd_apne: 0,
    brudd_over_fristen: 0 }, saker: [], brudd: [] };
  const h = nyHoved();
  visGdpr(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#gd-b-hva")));
  assert.ok(h.textContent.includes(t("ui.gdpr.brudd.ingen")));
  const skjema = h.querySelector("#gd-b-hva").closest("form");
  assert.match(h.querySelector("#gd-b-naar").value,
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.gdpr.brudd.feil.hva")));
  h.querySelector("#gd-b-hva").value = "Mistet en perm med kundelister.";
  h.querySelector("#gd-b-naar").value = "2999-01-01T10:00";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.gdpr.brudd.feil.naar")));
  assert.equal(POSTER.length, 0);
  h.querySelector("#gd-b-naar").value = "2026-12-20T09:15";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/gdpr/brudd", kropp: {
    oppdaget: "2026-12-20T09:15",
    hva: "Mistet en perm med kundelister." } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.gdpr.brudd.ny.ok"))));
});
