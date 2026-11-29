// Kundevakten (253) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: vis status bare som farge (ingen tekst i
// merket), send et ugyldig org.nr., utelat forbeholdet om at dette ikke er
// en kredittvurdering, vis «Følg med» for den som ikke kan skrive, la
// svaret på sjekken forsvinne når listen tegnes på nytt, la fanene bli én
// lang side.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visKundevakt, statusFor, belop }
  from "../static/js/flater/kundevakt.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const M = (o = {}) => ({ motpart_id: "m1", organisasjonsnummer: "923609016",
  navn: "FJORDLYS ELEKTRO AS", rolle: "kunde", fulgt: false, flagg: [],
  sist_sjekket: "2026-11-30T03:00:00+00:00",
  tilstand: { orgform: "AS", stiftet: "2019-08-01", ansatte: 4, mva: true,
    siste_aarsregnskap: "2025", daglig_leder: "Kari Hansen",
    adresse: "Storgata 1, 9008 TROMSØ",
    regnskap: { aar: "2025", valuta: "NOK", driftsinntekter: 2400000,
      aarsresultat: -80000, egenkapital: 310000 } }, ...o });

let SVAR;
let SJEKK;
const POSTER = [];
globalThis.fetch = async (url, opts = {}) => {
  const sti = url.split("?")[0];
  const ok = (d) => ({ ok: true, status: 200, json: async () => d });
  if (opts.method === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti === "/v1/kundevakt/sjekk") {
      if (SJEKK === 404) {
        return { ok: false, status: 404, json: async () => ({ feil: "ikke_funnet" }) };
      }
      return ok({ motpart: SJEKK, oppslag: "treff" });
    }
    if (sti === "/v1/kundevakt/folg") {
      SVAR = { ...SVAR, motparter: [{ ...SJEKK, fulgt: kropp.fulgt,
        rolle: kropp.rolle || SJEKK.rolle }] };
      return ok(SVAR);
    }
    return ok({ ok: true });
  }
  if (sti === "/v1/kundevakt") return ok(SVAR);
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};

async function vent(pred, n = 200) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = { sprak: "nb", scopes: ["decisions:read", "bestilling:opprett"],
  tenant: "akme", paaUautorisert: () => {} };
const nyHoved = () => {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
};
const knapp = (rot, nokkel) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === t(nokkel));

test("statusFor: det verste flagget bestemmer, og status er alltid ord", () => {
  assert.deepEqual(statusFor(M()), [t("ui.kundevakt.status.gronn"), "tillat"]);
  assert.deepEqual(statusFor(M({ flagg: [{ niva: "gul", kode: "ungt" }] })),
    [t("ui.kundevakt.status.gul"), "unntak"]);
  assert.deepEqual(statusFor(M({ flagg: [{ niva: "gul", kode: "ungt" },
    { niva: "rod", kode: "konkurs" }] })),
    [t("ui.kundevakt.status.rod"), "stopp"]);
  assert.deepEqual(statusFor(M({ tilstand: null })),
    [t("ui.kundevakt.status.ukjent"), "ukjent"]);
  assert.equal(belop(2400000), "2,4 mill. kr");
  assert.equal(belop(-80000).startsWith("−80"), true);
  assert.equal(belop(null), "–");
  assert.equal(belop(3e9, "USD"), "3,0 mrd. USD");
});

test("Kundevakt: tre faner, ikke én lang side", async () => {
  SVAR = { motparter: [], hendelser: [] };
  const m = nyHoved();
  const stopp = seksjonsfaner(m);
  try {
    visKundevakt(m, ctx);
    const faner = () => [...m.querySelectorAll('[role="tab"]')]
      .map((f) => f.textContent.trim());
    assert.ok(await vent(() => faner().length === 3), faner().join(" | "));
    assert.deepEqual(faner(), [t("ui.kundevakt.sjekk.tittel"),
      t("ui.kundevakt.fulgt.tittel").replace("{n}", "0"),
      t("ui.kundevakt.hendelser.tittel").replace("{n}", "0")]);
    assert.equal([...m.querySelectorAll('[role="tabpanel"]')]
      .filter((p) => !p.hidden).length, 1);
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  } finally { stopp(); }
});

test("Kundevakt: sjekk et firma, les svaret i ord, og følg med", async () => {
  SVAR = { motparter: [], hendelser: [] };
  SJEKK = M({ flagg: [{ niva: "gul", kode: "aarsregnskap_mangler", aar: "2025" }] });
  POSTER.length = 0;
  const m = nyHoved();
  visKundevakt(m, ctx);
  assert.ok(await vent(() => m.querySelector("#kv-orgnr")));
  // Et ugyldig nummer går aldri ut.
  m.querySelector("#kv-orgnr").value = "123";
  m.querySelector("form.kvakt-sjekk").requestSubmit();
  assert.equal(POSTER.length, 0);
  assert.equal(m.querySelector(".melding").textContent,
    t("ui.lovfrister.feil.orgnr"));
  m.querySelector("#kv-orgnr").value = "923 609 016";
  m.querySelector("form.kvakt-sjekk").requestSubmit();
  assert.ok(await vent(() => m.querySelector(".kvakt-svar")));
  assert.deepEqual(POSTER[0], { sti: "/v1/kundevakt/sjekk",
    kropp: { orgnummer: "923609016" } });
  const svar = m.querySelector(".kvakt-svar");
  assert.equal(svar.querySelector("h3").textContent, "FJORDLYS ELEKTRO AS");
  assert.equal(svar.querySelector(".merke").textContent,
    t("ui.kundevakt.status.gul"));
  assert.ok(svar.textContent.includes(
    t("ui.kundevakt.flagg.aarsregnskap_mangler").replace("{aar}", "2025")));
  assert.ok(svar.textContent.includes("Kari Hansen"));
  assert.ok(svar.textContent.includes("2,4 mill. kr"));
  assert.ok(svar.textContent.includes(t("ui.kundevakt.forbehold")),
    "forbeholdet om at dette ikke er en kredittvurdering mangler");
  assert.ok(!svar.textContent.includes("{"), svar.textContent);
  const brudd = await alvorligeBrudd(m);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  // Følg med som leverandør: listen fylles, og svaret står fortsatt.
  knapp(svar, "ui.kundevakt.folg.leverandor").click();
  assert.ok(await vent(() => m.querySelector(".kvakt-liste")));
  assert.deepEqual(POSTER[1], { sti: "/v1/kundevakt/folg",
    kropp: { motpart_id: "m1", fulgt: true, rolle: "leverandor" } });
  const rad = m.querySelector(".kvakt-liste .kvakt-rad");
  assert.ok(rad.textContent.includes(t("ui.kundevakt.rolle.leverandor")));
  assert.ok(m.querySelector(".kvakt-svar"), "svaret forsvant da listen ble tegnet");
  assert.ok(m.querySelector(".kvakt-svar").textContent
    .includes(t("ui.kundevakt.folges")));
  // Slutt å følge.
  knapp(rad, "ui.kundevakt.slutt").click();
  assert.ok(await vent(() => POSTER.length === 3));
  assert.deepEqual(POSTER[2].kropp, { motpart_id: "m1", fulgt: false });
});

test("Kundevakt: et nummer som ikke finnes, sier det", async () => {
  SVAR = { motparter: [], hendelser: [] };
  SJEKK = 404;
  const m = nyHoved();
  visKundevakt(m, ctx);
  assert.ok(await vent(() => m.querySelector("#kv-orgnr")));
  m.querySelector("#kv-orgnr").value = "999999999";
  m.querySelector("form.kvakt-sjekk").requestSubmit();
  assert.ok(await vent(() => m.querySelector(".melding").textContent
    === t("ui.lovfrister.feil.ikke_funnet")));
  assert.equal(m.querySelector(".kvakt-svar"), null);
});

test("Kundevakt: en konkurs er en hendelse med ett trykk til en frist",
  async () => {
    const konkurs = M({ fulgt: true, flagg: [{ niva: "rod", kode: "konkurs" }] });
    SVAR = { motparter: [konkurs], hendelser: [
      { hendelse_id: 2, motpart_id: "m1", navn: "FJORDLYS ELEKTRO AS",
        art: "konkurs", alvor: "kritisk", fra: null, til: null,
        oppdaget: "2026-11-30T03:00:00+00:00" },
      { hendelse_id: 1, motpart_id: "m1", navn: "FJORDLYS ELEKTRO AS",
        art: "daglig_leder", alvor: "viktig", fra: "Kari Hansen",
        til: "Per Olsen", oppdaget: "2026-11-20T03:00:00+00:00" }] };
    POSTER.length = 0;
    const m = nyHoved();
    visKundevakt(m, ctx);
    assert.ok(await vent(() => m.querySelectorAll(".kvakt-rad").length === 3));
    const [fulgt, h1, h2] = m.querySelectorAll(".kvakt-rad");
    assert.equal(fulgt.querySelector(".merke").textContent,
      t("ui.kundevakt.status.rod"));
    assert.ok(fulgt.textContent.includes(t("ui.kundevakt.flagg.konkurs")));
    assert.ok(h1.textContent.includes("konkursbehandling"));
    assert.equal(h1.querySelector(".merke").textContent,
      t("ui.kundevakt.alvor.kritisk"));
    assert.ok(h1.textContent.includes("30.11.2026"));
    assert.ok(h2.textContent.includes("Per Olsen")
      && h2.textContent.includes("Kari Hansen"));
    assert.equal(knapp(h2, "ui.kundevakt.krav.knapp"), undefined);
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    knapp(h1, "ui.kundevakt.krav.knapp").click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.equal(POSTER[0].sti, "/v1/lovfrister/egen");
    assert.ok(POSTER[0].kropp.tittel.includes("FJORDLYS ELEKTRO AS"));
    assert.match(POSTER[0].kropp.frist, /^\d{4}-\d{2}-\d{2}$/);
    assert.ok(await vent(() => m.querySelector(".melding").textContent
      .includes("Frister")));
  });

test("Kundevakt: den som bare kan lese, ser listen — uten knapper", async () => {
  SVAR = { motparter: [M({ fulgt: true })], hendelser: [
    { hendelse_id: 2, motpart_id: "m1", navn: "X", art: "konkurs",
      alvor: "kritisk", oppdaget: "2026-11-30T03:00:00+00:00" }] };
  const m = nyHoved();
  visKundevakt(m, { ...ctx, scopes: ["decisions:read"] });
  assert.ok(await vent(() => m.querySelectorAll(".kvakt-rad").length === 2));
  assert.equal(m.querySelector("#kv-orgnr"), null);
  assert.equal(m.querySelectorAll("button").length, 0);
  assert.ok(m.textContent.includes(t("ui.kundevakt.bare_admin")));
});
