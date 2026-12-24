// Kontosjekk (282) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: vis «kontrollert» som bare en farge, la den
// som oppga nummeret bekrefte det, vis knappen for en leser, send et
// kontonummer på tre sifre.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visKontosjekk, statuslinje, KANALER, METODER }
  from "../static/js/flater/kontosjekk.js";

settI18nForTest(NB, "nb");

const L = (o = {}) => ({ leverandor_id: "l-1", navn: "Nordlys Elektro AS",
  konto_maske: "•••• •• 12345", oppgitt_av: "ole@nordlys.example",
  kanal: "epost", oppgitt_dato: "2026-12-22", oppgave_id: "o-1",
  byttet: false, kontrollert: false, kontrollert_av: null, metode: null,
  kontrollert_dato: null, ...o });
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
  if (sti === "/v1/kontosjekk") return ok(SVAR);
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
  .find((a) => a.querySelector("h3").textContent === navn);
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));
const S0 = (leverandorer, ikke = 0) => ({ leverandorer, sammendrag: {
  leverandorer: leverandorer.length, ikke_kontrollert: ikke, byttet: 0 } });

test("statusen står som ord, og hver kanal og metode har en tekst", () => {
  assert.equal(statuslinje(L()), t("ui.kontosjekk.ny_linje"));
  assert.equal(statuslinje(L({ byttet: true })),
    t("ui.kontosjekk.byttet_linje"));
  assert.equal(statuslinje(L({ kontrollert: true,
    kontrollert_av: "Kari i regnskap", metode: "ringte_kjent_nummer",
    kontrollert_dato: "2026-12-23" })),
  "Kontrollert 23.12.2026: Kari i regnskap"
    + " (ringte et nummer vi hadde fra før).");
  assert.equal(statuslinje(L({ konto_maske: null })),
    t("ui.kontosjekk.ingen_konto"));
  for (const k of KANALER) {
    assert.notEqual(t(`ui.kontosjekk.kanal.${k}`), `ui.kontosjekk.kanal.${k}`);
  }
  for (const m of METODER) {
    assert.notEqual(t(`ui.kontosjekk.metode.${m}`),
      `ui.kontosjekk.metode.${m}`);
  }
  assert.equal(METODER[0], "ringte_kjent_nummer");
});

test("lista: ikke kontrollert sier «ikke betal», byttet sier det sterkere",
  async () => {
    SVAR = { leverandorer: [L(),
      L({ leverandor_id: "l-2", navn: "Akme Rør AS", byttet: true,
        oppgave_id: "o-2" }),
      L({ leverandor_id: "l-3", navn: "Fjord Bygg AS", kontrollert: true,
        kontrollert_av: "Anne", metode: "fysisk_mote",
        kontrollert_dato: "2026-12-20" })],
    sammendrag: { leverandorer: 3, ikke_kontrollert: 2, byttet: 1 } };
    const h = nyHoved();
    visKontosjekk(h, ctx());
    assert.ok(await vent(() => h.querySelectorAll("article").length === 3));
    assert.ok(h.textContent.includes(
      "2 kontonummer er ikke kontrollert. Ikke betal til dem ennå."));
    const a = kort(h, "Nordlys Elektro AS");
    assert.equal(a.querySelector(".merke.stopp").textContent,
      "Ikke kontrollert");
    assert.ok(a.textContent.includes("konto •••• •• 12345"));
    assert.ok(a.textContent.includes(
      "oppgitt 22.12.2026 av ole@nordlys.example (e-post)"));
    assert.ok(a.textContent.includes(t("ui.kontosjekk.ny_linje")));
    assert.equal(a.querySelectorAll("button").length, 1);
    const b = kort(h, "Akme Rør AS");
    assert.equal(b.querySelector(".merke.stopp").textContent,
      "Nytt nummer – ikke kontrollert");
    assert.ok(b.textContent.includes(t("ui.kontosjekk.byttet_linje")));
    const c = kort(h, "Fjord Bygg AS");
    assert.equal(c.querySelector(".merke.tillat").textContent, "Kontrollert");
    assert.equal(c.querySelectorAll("button").length, 0);
    // Sjekklista står på siden.
    assert.ok(h.textContent.includes(t("ui.kontosjekk.slik.steg2")));

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("kontrollen: den som oppga nummeret kan ikke bekrefte det", async () => {
  SVAR = S0([L()], 1);
  const h = nyHoved();
  visKontosjekk(h, ctx());
  assert.ok(await vent(() => !!kort(h, "Nordlys Elektro AS")));
  const a = kort(h, "Nordlys Elektro AS");
  a.querySelector("button").click();
  const skjema = a.querySelector("form");
  const felt = (slutt) => skjema.querySelector(`[id$="${slutt}"]`);
  assert.equal(felt("-metode").value, "ringte_kjent_nummer");
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(a.textContent.includes(t("ui.kontosjekk.feil.av")));
  felt("-av").value = " OLE@nordlys.example ";
  sendInn(skjema);
  assert.ok(a.textContent.includes(t("ui.kontosjekk.feil.samme")));
  assert.equal(POSTER.length, 0);
  felt("-av").value = "Kari i regnskap";
  felt("-notat").value = "Ringte sentralbordet.";
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/kontosjekk/o-1/kontrollert",
    kropp: { metode: "ringte_kjent_nummer", av: "Kari i regnskap",
      notat: "Ringte sentralbordet." } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kontosjekk.kontroll.ok"))));
  // Registeret sier nei: meldingen står på skjermen.
  const k = kort(h, "Nordlys Elektro AS");
  k.querySelector("button").click();
  k.querySelector('[id$="-av"]').value = "Per";
  NESTE_FEIL = 409;
  sendInn(k.querySelector("form"));
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.kontosjekk.feil.avvist"))));
});

test("nytt kontonummer: fire felt, og et for kort nummer sendes ikke",
  async () => {
    SVAR = S0([L()], 1);
    const h = nyHoved();
    visKontosjekk(h, ctx());
    assert.ok(await vent(() => !!h.querySelector("#ks-navn")));
    // Kjente leverandører foreslås, så navnet skrives likt.
    assert.equal(h.querySelector("#ks-kjente option").value,
      "Nordlys Elektro AS");
    const skjema = h.querySelector("#ks-navn").closest("form");
    POSTER.length = 0;
    sendInn(skjema);
    assert.ok(h.textContent.includes(t("ui.kontosjekk.feil.navn")));
    h.querySelector("#ks-navn").value = "Nordlys Elektro AS";
    h.querySelector("#ks-konto").value = "123";
    sendInn(skjema);
    assert.ok(h.textContent.includes(t("ui.kontosjekk.feil.konto")));
    h.querySelector("#ks-konto").value = " 9710 05 99887 ";
    sendInn(skjema);
    assert.ok(h.textContent.includes(t("ui.kontosjekk.feil.oppgitt_av")));
    assert.equal(POSTER.length, 0);
    h.querySelector("#ks-av").value = "ole@nordlys.example";
    sendInn(skjema);
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/kontosjekk", kropp: {
      leverandor: "Nordlys Elektro AS", kontonummer: "9710 05 99887",
      kanal: "epost", oppgitt_av: "ole@nordlys.example" } });
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.kontosjekk.ny.ok"))));
  });

test("uten skriverett: lista vises, men ingenting kan endres", async () => {
  SVAR = S0([L()], 1);
  const h = nyHoved();
  visKontosjekk(h, ctx(["decisions:read", "okonomi:read"]));
  assert.ok(await vent(() => !!kort(h, "Nordlys Elektro AS")));
  assert.equal(kort(h, "Nordlys Elektro AS")
    .querySelectorAll("button").length, 0);
  assert.ok([...h.querySelectorAll("form input, form button, form select")]
    .every((x) => x.disabled));
  SVAR = S0([]);
  const tom = nyHoved();
  visKontosjekk(tom, ctx());
  assert.ok(await vent(() => tom.textContent.includes(
    t("ui.kontosjekk.ingen"))));
});
