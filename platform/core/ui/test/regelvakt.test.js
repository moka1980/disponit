// Regelvakten (254) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: la Frister-siden bli én lang side igjen
// (ingen faner), utelat kilden, vis «Lag en frist» for den som bare kan
// lese, publiser ved lagring (lagring skal ikke endre publiseringen),
// tilby sletting av en publisert endring.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visLovfrister, regelkort } from "../static/js/flater/lovfrister.js";
import { regelseksjon } from "../static/js/flater/admin.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const E = (o = {}) => ({ endring_id: "11111111-1111-4111-8111-111111111111",
  tittel: "Ny minstelønn i bygg fra 6. november 2026",
  tekst: "Fagarbeider 276,48 kr per time.",
  hva_gjore: "Sjekk timelønnen til alle ansatte.",
  gjelder_fra: "2026-11-06", kilde_navn: "Arbeidstilsynet: minstelønn",
  kilde_url: "https://www.arbeidstilsynet.no/", orgformer: [],
  naeringskoder: ["41", "43"], krever_mva: false, krever_ansatte: true,
  publisert: null, ...o });

let LOVF;
let ADMIN;
const POSTER = [];
globalThis.fetch = async (url, opts = {}) => {
  const sti = url.split("?")[0];
  const ok = (d) => ({ ok: true, status: 200, json: async () => d });
  if (opts.method === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti === "/v1/plattform/regelendringer") {
      ADMIN = { endringer: [{ ...E(), ...kropp,
        publisert: kropp.publisert ? "2026-11-30T10:00:00+00:00" : null }] };
      return ok(ADMIN);
    }
    if (sti === "/v1/plattform/regelendringer/slett") return ok({ endringer: [] });
    return ok(LOVF);
  }
  if (sti === "/v1/lovfrister") return ok(LOVF);
  if (sti === "/v1/lovfrister/mine-firmaer") return ok({ firmaer: [] });
  if (sti === "/v1/plattform/regelendringer") return ok(ADMIN);
  if (sti === "/v1/plattform/meg") return ok({ eier: true });
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};

async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = { sprak: "nb", tenant: "akme", paaUautorisert: () => {},
  scopes: ["frist:read", "frist:lever", "bestilling:opprett", "decisions:read"] };
const nyHoved = () => {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
};
const knapp = (rot, nokkel) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === t(nokkel));
const svar = (o = {}) => ({ profil: { orgform: "AS", mva: true, ansatte: true,
  kilde: "manuell" }, frister: [], nye_i_katalogen: [], veiledning: {},
  varsler: null, medlemmer: [], meg: "b1", mine_varsler: [], ukesbrev: true,
  ansvar: {}, regelendringer: [], ...o });

test("Frister-siden er faner: Frister, Nytt for dere, kalender, ansvar, bedrift",
  async () => {
    LOVF = svar({ regelendringer: [E({ publisert: "2026-11-30T10:00:00+00:00" })] });
    const m = nyHoved();
    const stopp = seksjonsfaner(m);
    try {
      visLovfrister(m, ctx);
      const faner = () => [...m.querySelectorAll('[role="tab"]')]
        .map((f) => f.textContent.trim());
      assert.ok(await vent(() => faner().length >= 4), faner().join(" | "));
      assert.equal(faner()[0], t("ui.lovfrister.frister_tittel"));
      assert.equal(faner()[1], t("ui.regelvakt.tittel").replace("{n}", "1"));
      assert.equal([...m.querySelectorAll('[role="tabpanel"]')]
        .filter((p) => !p.hidden).length, 1, "én fane om gangen");
      const brudd = await alvorligeBrudd(m);
      assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    } finally { stopp(); }
  });

test("Nytt for dere: hva som er nytt, hva hun bør gjøre, kilden, og en frist",
  async () => {
    POSTER.length = 0;
    const melding = document.createElement("p");
    const kort = regelkort({ regelendringer: [E()] }, ctx, melding);
    nyttBrett().append(kort);
    assert.equal(kort.querySelector("h3").textContent, E().tittel);
    assert.ok(kort.textContent.includes("06.11.2026"));
    assert.ok(kort.textContent.includes(E().hva_gjore));
    const lenke = kort.querySelector("a");
    assert.equal(lenke.getAttribute("href"), E().kilde_url);
    assert.ok(lenke.textContent.includes("Arbeidstilsynet"));
    assert.ok(!kort.textContent.includes("{"), kort.textContent);
    const brudd = await alvorligeBrudd(kort);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    knapp(kort, "ui.regelvakt.lag_frist").click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.equal(POSTER[0].sti, "/v1/lovfrister/egen");
    assert.equal(POSTER[0].kropp.tittel, E().tittel);
    // Regelen gjelder alt: fristen er en påminnelse fram i tid.
    assert.ok(POSTER[0].kropp.frist > new Date().toISOString().slice(0, 10));
    assert.ok(await vent(() => melding.textContent.includes("Frister")));
    // Den som bare kan lese: ingen knapp. Ingen endringer: en rolig tekst.
    const les = regelkort({ regelendringer: [E()] },
      { ...ctx, scopes: ["frist:read"] }, melding);
    assert.equal(les.querySelectorAll("button").length, 0);
    const tom = regelkort({ regelendringer: [] }, ctx, melding);
    assert.ok(tom.textContent.includes(t("ui.regelvakt.tom")));
  });

test("Plattform: utkast publiseres med ett trykk, og lagring publiserer ikke",
  async () => {
    ADMIN = { endringer: [E()] };
    POSTER.length = 0;
    const boks = regelseksjon(ctx);
    nyttBrett().append(boks);
    assert.ok(await vent(() => boks.querySelector(".pk-mal")));
    const kort = boks.querySelector(".pk-mal");
    assert.equal(kort.querySelector(".merke").textContent,
      t("ui.regelendring.utkast"));
    assert.ok(knapp(kort, "ui.regelendring.slett"));
    const brudd = await alvorligeBrudd(boks);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    // Endre og lagre: fortsatt utkast.
    knapp(kort, "ui.pliktkatalog.endre").click();
    const form = boks.querySelector("form");
    const bruddSkjema = await alvorligeBrudd(boks);
    assert.equal(bruddSkjema.length, 0, beskrivBrudd(bruddSkjema));
    form.querySelector("textarea").value = "Rettet tekst.";
    form.requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.equal(POSTER[0].kropp.publisert, false);
    assert.equal(POSTER[0].kropp.tekst, "Rettet tekst.");
    assert.equal(POSTER[0].kropp.endring_id, E().endring_id);
    assert.deepEqual(POSTER[0].kropp.naeringskoder, ["41", "43"]);
    // Publiser.
    assert.ok(await vent(() => knapp(boks, "ui.regelendring.publiser")));
    knapp(boks, "ui.regelendring.publiser").click();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.equal(POSTER[1].kropp.publisert, true);
    assert.ok(await vent(() => boks.querySelector(".merke").textContent
      === t("ui.regelendring.publisert")));
    // En publisert endring kan trekkes tilbake, ikke slettes.
    assert.ok(knapp(boks, "ui.regelendring.trekk"));
    assert.equal(knapp(boks, "ui.regelendring.slett"), undefined);
    // Et ufullstendig nytt utkast går ikke ut.
    knapp(boks, "ui.regelendring.ny").click();
    boks.querySelector("form").requestSubmit();
    assert.equal(POSTER.length, 2);
    assert.equal(boks.querySelector(".melding").textContent,
      t("ui.regelendring.feil.form"));
  });
