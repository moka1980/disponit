// Vaktene (261–265) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: send en tom profil, vis forkastede treff,
// la «Lagre» finnes for en leser, vis utkast som synlig i katalogen, la
// en ordning lagres uten lenke.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visFirmavakt, visTilskuddsvakt, visAnbudsvakt, visInnsynsvakt,
         deler }
  from "../static/js/flater/vakt.js";
import { vaktseksjon } from "../static/js/flater/admin.js";
import { byggRuter } from "../static/js/sitekart.js";
import { AppShell } from "../static/js/komponenter.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const TREFF = (o = {}) => ({ ekstern_id: "938960593", status: "ny",
  funnet: "2026-12-02T08:00:00+00:00", tittel: "3D TEGNING OG BYGG AS",
  tekst: "Snekkerarbeid", part: "Aksjeselskap", sted: "HARSTAD 9407 HARSTAD",
  naering: "43.320", dato: "2026-12-01", frist: null,
  url: "https://virksomhet.brreg.no/nb/oppslag/enheter/938960593", ...o });
let SVAR, PLATTFORM, TESTSVAR;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti.endsWith("/profil")) {
      SVAR = { ...SVAR, profil: { ...kropp, endret: "x" }, nye: 3 };
      return ok(SVAR);
    }
    if (sti.endsWith("/status")) {
      SVAR = { ...SVAR, treff: SVAR.treff
        .map((x) => (x.ekstern_id === kropp.ekstern_id
          ? { ...x, status: kropp.status } : x))
        .filter((x) => x.status !== "forkastet") };
      return ok(SVAR);
    }
    if (sti === "/v1/plattform/vakter/tilskudd") {
      PLATTFORM = { ...PLATTFORM, tilskudd: [...PLATTFORM.tilskudd,
        { ekstern_id: "t-1", ...kropp }] };
      return ok(PLATTFORM);
    }
    if (sti === "/v1/plattform/vakter/nokkel") {
      PLATTFORM = { ...PLATTFORM, kilder: PLATTFORM.kilder.map((k) =>
        (k.vakt === kropp.vakt ? { ...k, har_nokkel: true } : k)) };
      return ok(PLATTFORM);
    }
    if (sti === "/v1/plattform/vakter/test") return ok(TESTSVAR);
    return ok(PLATTFORM);
  }
  if (sti === "/v1/plattform/meg") return ok({ eier: true });
  if (sti === "/v1/plattform/vakter") return ok(PLATTFORM);
  if (["/v1/firmavakt", "/v1/tilskuddsvakt", "/v1/anbudsvakt",
    "/v1/innsynsvakt"].includes(sti)) return ok(SVAR);
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const knapp = (rot, tekst) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === tekst);
const ctx = (scopes = ["decisions:read", "bestilling:opprett"]) =>
  ({ sprak: "nb", tenant: "acme", scopes, paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}

test("ordene deles på komma og linjeskift, uten tomme", () => {
  assert.deepEqual(deler(" bygg, snekker ,\n eiendom,, "),
    ["bygg", "snekker", "eiendom"]);
});

test("vaktene er sider i menyen, bak lesescopet", () => {
  const ruter = byggRuter({ scopes: ["decisions:read"],
    tjenester: ["firmavakt", "tilskuddsvakt"], plattformeier: false })
    .map((r) => r.nokkel);
  assert.ok(ruter.includes("firmavakt") && ruter.includes("tilskuddsvakt"));
  const uten = byggRuter({ scopes: ["decisions:read"], tjenester: [],
    plattformeier: false }).map((r) => r.nokkel);
  assert.ok(!uten.includes("firmavakt"));
});

test("flere vakter deler ÉN menylinje, og fanene på siden bytter mellom dem",
  async () => {
    const sesjon = { scopes: ["decisions:read", "frist:read",
      "bestilling:opprett"],
      tjenester: ["lovfrister", "firmavakt", "anbudsvakt", "innsynsvakt"],
      plattformeier: false };
    const ruter = byggRuter(sesjon);
    // Rutene finnes (dyplenker virker), men bare den første står i menyen.
    const vakter = ruter.filter((r) => /vakt$/.test(r.nokkel));
    assert.deepEqual(vakter.map((r) => [r.nokkel, !!r.skjult, r.under]), [
      ["firmavakt", false, undefined], ["anbudsvakt", true, "firmavakt"],
      ["innsynsvakt", true, "firmavakt"]]);
    assert.equal(vakter[0].navn, "ui.nav.vakter");
    const skall = AppShell({ tenant: "Akme", ruter, aktiv: "anbudsvakt",
      sprak: "nb", renMeny: true, paaSprak() {}, paaLoggUt() {} });
    const meny = () => [...skall.rot.querySelectorAll(".skall-nav a")];
    assert.deepEqual(meny().map((a) => a.textContent),
      ["Oversikt", "Frister", "Vakter", "Firma"]);
    // «Her er du»: en dyplenke rett til Anbud markerer «Vakter».
    const her = () => meny().filter((a) => a.getAttribute("aria-current"))
      .map((a) => a.textContent);
    assert.deepEqual(her(), ["Vakter"]);
    skall.settAktiv("lovfrister");
    assert.deepEqual(her(), ["Frister"]);
    skall.settAktiv("innsynsvakt");
    assert.deepEqual(her(), ["Vakter"]);

    SVAR = { vakt: "anbud", profil: null, treff: [], fylker: ["Troms"] };
    const h = nyHoved();
    // Med seksjonsfanene PÅ, som i appen: første utgave lånte klassen
    // deres, og raden ble ryddet bort i det siden var tegnet — testen
    // uten dem var grønn.
    const stopp = seksjonsfaner(h);
    visAnbudsvakt(h, { ...ctx(), ...sesjon });
    assert.ok(await vent(() => h.querySelector("form")));
    await new Promise((r) => setTimeout(r, 30));
    stopp?.();
    assert.ok(h.querySelector(".vaktfaner"), "fanene ble ryddet bort");
    const faner = [...h.querySelectorAll(".vaktfaner a")];
    assert.deepEqual(faner.map((a) => [a.textContent, a.getAttribute("href"),
      a.getAttribute("aria-current")]), [
      ["Nye firmaer", "#/firmavakt", null], ["Anbud", "#/anbudsvakt", "page"],
      ["Innsyn", "#/innsynsvakt", null]]);
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    // ÉN vakt: ingen gruppe, ingen fanerad — den heter det den er.
    const en = { ...sesjon, tjenester: ["anbudsvakt"] };
    const alene = byggRuter(en).find((r) => r.nokkel === "anbudsvakt");
    assert.ok(!alene.navn && !alene.skjult);
    const h2 = nyHoved();
    visAnbudsvakt(h2, { ...ctx(), ...en });
    assert.ok(await vent(() => h2.querySelector("form")));
    assert.equal(h2.querySelector(".vaktfaner"), null);
  });

test("Anbud: fylkene krysses av, og valget sendes som navn", async () => {
  POSTER.length = 0;
  SVAR = { vakt: "anbud", profil: { sokeord: ["rørlegger"],
    steder: ["Troms"], naeringer: [], varsle: true }, treff: [],
    fylker: ["Finnmark", "Nordland", "Troms"] };
  const h = nyHoved();
  visAnbudsvakt(h, ctx());
  assert.ok(await vent(() => h.querySelector(".vakt-fylker")));
  assert.equal(h.querySelector("#vakt-anbudsvakt-steder"), null,
    "fritekst ville latt henne skrive en kommune");
  const bokser = [...h.querySelectorAll(".vakt-fylker input")];
  assert.deepEqual(bokser.map((b) => [b.value, b.checked]),
    [["Finnmark", false], ["Nordland", false], ["Troms", true]]);
  assert.equal(h.querySelector(".vakt-fylker legend").textContent,
    t("ui.anbudsvakt.steder"));
  bokser[1].checked = true;
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  h.querySelector("form").dispatchEvent(new window.Event("submit",
    { cancelable: true, bubbles: true }));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0].kropp.steder, ["Nordland", "Troms"]);
});

test("Nye firmaer: uten profil sier siden hva som trengs, og en tom profil sendes ikke",
  async () => {
    POSTER.length = 0;
    SVAR = { vakt: "nyefirma", profil: null, treff: [] };
    const h = nyHoved();
    visFirmavakt(h, ctx());
    assert.ok(await vent(() => h.querySelector("form")));
    assert.deepEqual([...h.querySelectorAll(
      ".kpi-kort-liste.en-kolonne > section > h2")].map((x) => x.textContent),
      // Uten profil står «Hva vi ser etter» FØRST: det er det eneste hun
      // kan gjøre her.
      [t("ui.vakt.profil"), t("ui.vakt.nye"), t("ui.vakt.lagrede")]);
    assert.ok(h.textContent.includes(t("ui.firmavakt.ingen_profil")));
    h.querySelector("form").requestSubmit();
    await vent(() => h.querySelector("form .melding").textContent !== "");
    assert.equal(POSTER.length, 0, "en tom profil ble sendt");
    assert.equal(h.querySelector("form .melding").textContent,
      t("ui.vakt.feil.tom"));

    h.querySelector("#vakt-firmavakt-sokeord").value = "bygg, snekker";
    h.querySelector("#vakt-firmavakt-steder").value = "Harstad";
    h.querySelector("#vakt-firmavakt-naeringer").value = "43";
    SVAR = { ...SVAR, treff: [TREFF(), TREFF({ ekstern_id: "111111111",
      tittel: "NORD BYGG AS" })] };
    h.querySelector("form").requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/firmavakt/profil", kropp: {
      sokeord: ["bygg", "snekker"], steder: ["Harstad"], naeringer: ["43"],
      varsle: true } });
    assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 2));
    assert.ok(h.textContent.includes(
      t("ui.vakt.profil_lagret").replace("{n}", "3")));
    // Med en profil er treffene først.
    assert.deepEqual([...h.querySelectorAll(
      ".kpi-kort-liste.en-kolonne > section > h2")].map((x) => x.textContent),
      [t("ui.vakt.nye"), t("ui.vakt.lagrede"), t("ui.vakt.profil")]);
    assert.ok(h.textContent.includes(
      t("ui.vakt.antall").replace("{n}", "2")));
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    // Ett trykk lagrer, ett forkaster — og det forkastede forsvinner.
    knapp(h, t("ui.vakt.lagre")).click();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.deepEqual(POSTER[1].kropp,
      { ekstern_id: "938960593", status: "lagret" });
    assert.ok(await vent(() => h.querySelector(".merke")));
    // Det lagrede flytter til «Lagret»; det andre står igjen som nytt.
    const iSeksjon = (navn) => [...h.querySelectorAll(
      `[aria-labelledby="firmavakt-${navn}-t"] .vakt-treff h3`)]
      .map((x) => x.textContent);
    assert.deepEqual(iSeksjon("lagret"), ["3D TEGNING OG BYGG AS"]);
    assert.deepEqual(iSeksjon("treff"), ["NORD BYGG AS"]);
    [...h.querySelectorAll("button")].filter(
      (b) => b.textContent === t("ui.vakt.forkast"))[1].click();
    assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 1));
    // Lenken til kilden åpnes trygt i ny fane.
    const lenke = h.querySelector(".vakt-treff a");
    assert.equal(lenke.getAttribute("rel"), "noopener noreferrer");
    assert.ok(lenke.href.startsWith("https://virksomhet.brreg.no/"));
  });

test("tre faner, og den valgte fanen overlever et trykk på et treff",
  async () => {
    POSTER.length = 0;
    SVAR = { vakt: "tilskudd", profil: { sokeord: [], steder: ["Troms"],
      naeringer: [], varsle: true }, fylker: ["Nordland", "Troms"],
      treff: [TREFF({ ekstern_id: "sr-1", tittel: "Næringsfond" }),
        TREFF({ ekstern_id: "sr-2", tittel: "Grønn plattform",
          status: "lagret" }),
        TREFF({ ekstern_id: "sr-3", tittel: "Bredbånd",
          status: "lagret" })] };
    const h = nyHoved();
    const stopp = seksjonsfaner(h);
    visTilskuddsvakt(h, ctx());
    const faner = () => [...h.querySelectorAll(".seksjonsfaner [role=tab]")];
    assert.ok(await vent(() => faner().length === 3), "ingen fanerad");
    assert.deepEqual(faner().map((f) => [f.textContent,
      f.getAttribute("aria-selected")]), [[t("ui.vakt.nye"), "true"],
      [t("ui.vakt.lagrede"), "false"], [t("ui.vakt.profil"), "false"]]);
    const synlige = () => [...h.querySelectorAll(".vakt-treff")]
      .filter((k) => !k.closest("section").hidden)
      .map((k) => k.querySelector("h3").textContent);
    assert.deepEqual(synlige(), ["Næringsfond"]);
    // Tilskudd har fylker som avkryssing, som Anbud.
    assert.deepEqual([...h.querySelectorAll(".vakt-fylker input")]
      .map((b) => [b.value, b.checked]),
      [["Nordland", false], ["Troms", true]]);

    faner()[1].click();
    assert.deepEqual(synlige(), ["Grønn plattform", "Bredbånd"]);
    // «Ikke aktuelt» på et lagret treff tegner siden på nytt. Hun skal
    // fortsatt stå i «Lagret», ikke kastes tilbake til første fane.
    [...h.querySelectorAll("button")].filter((b) => !b.closest("[hidden]")
      && b.textContent === t("ui.vakt.forkast"))[0].click();
    assert.ok(await vent(() => POSTER.length === 1
      && h.querySelectorAll(".vakt-treff").length === 2));
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(faner().find((f) => f.getAttribute("aria-selected")
      === "true").textContent, t("ui.vakt.lagrede"));
    assert.deepEqual(synlige(), ["Bredbånd"]);
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    stopp?.();
  });

test("treff per ord: et ord som gir null, synes — og sies i ord",
  async () => {
    SVAR = { vakt: "anbud", profil: { sokeord: ["rørlegger", "vvs"],
      steder: [], naeringer: [], varsle: true }, treff: [TREFF()],
      per_ord: [{ ord: "rørlegger", antall: 1 }, { ord: "vvs", antall: 0 }] };
    const h = nyHoved();
    visAnbudsvakt(h, ctx());
    assert.ok(await vent(() => h.querySelector(".vakt-per-ord")));
    const brikker = [...h.querySelectorAll(".vakt-per-ord li")]
      .map((li) => li.textContent);
    assert.deepEqual(brikker, [
      "rørlegger" + t("ui.vakt.per_ord_antall").replace("{n}", "1"),
      "vvs" + t("ui.vakt.per_ord_null")]);
    // Null er merket — ikke bare med farge, men med ord (WCAG 1.4.1).
    assert.ok(h.querySelectorAll(".vakt-per-ord li")[1]
      .querySelector(".merke"));
    assert.equal(h.querySelector(".vakt-per-ord").getAttribute("aria-label"),
      t("ui.vakt.per_ord"));
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    // ETT ord som gir treff: tallet over sier det samme, ingen brikker.
    SVAR = { ...SVAR, profil: { ...SVAR.profil, sokeord: ["rørlegger"] },
      per_ord: [{ ord: "rørlegger", antall: 1 }] };
    const h2 = nyHoved();
    visAnbudsvakt(h2, ctx());
    assert.ok(await vent(() => h2.querySelector(".vakt-treff")));
    assert.equal(h2.querySelector(".vakt-per-ord"), null);
    // …men gir det ene ordet null, vises det.
    SVAR = { ...SVAR, treff: [], per_ord: [{ ord: "rørlegger", antall: 0 }] };
    const h3 = nyHoved();
    visAnbudsvakt(h3, ctx());
    assert.ok(await vent(() => h3.querySelector(".vakt-per-ord")));
  });

test("forsiden sier hva som venter på hvert vaktkort", async () => {
  const { visOversikt } = await import("../static/js/flater/oversikt.js");
  const sesjon = { ...ctx(["decisions:read", "frist:read"]),
    tjenester: ["lovfrister", "kundeservice", "anbudsvakt", "tilskuddsvakt"],
    plattformeier: false };
  const tegn = async () => {
    const h = nyHoved();
    visOversikt(h, sesjon);
    const kort = (navn) => [...h.querySelectorAll(".start-kort")]
      .find((k) => k.querySelector("h2").textContent === t(navn));
    await vent(() => kort("ui.nav.anbudsvakt")
      .querySelector(".start-status").textContent !== "");
    return { h, kort };
  };
  // UTEN PROFIL: kortet sier det, og lenken heter «Sett opp».
  SVAR = { vakt: "anbud", profil: null, treff: [] };
  let { h, kort } = await tegn();
  let k = kort("ui.nav.anbudsvakt");
  assert.equal(k.querySelector(".start-status").textContent,
    t("ui.start.ikke_satt_opp"));
  assert.equal(k.querySelector("a").textContent, t("ui.start.sett_opp"));
  assert.equal(k.querySelector("a").getAttribute("href"), "#/anbudsvakt");
  assert.equal(k.querySelector("a").getAttribute("aria-label"),
    `${t("ui.start.sett_opp")}: ${t("ui.nav.anbudsvakt")}`);
  // Det som ikke er tatt i bruk, står i sin egen bolk nederst — ikke
  // blandet inn blant tjenestene firmaet bruker.
  const ikke = h.querySelector(".start-ikke");
  assert.equal(ikke.hidden, false);
  assert.equal(ikke.querySelector("h2").textContent, t("ui.start.ikke_i_bruk"));
  assert.ok(ikke.contains(k));
  assert.ok(!ikke.contains(kort("ui.nav.lovfrister")));
  // «I DAG» sier det i én setning når ingenting venter — først når alle
  // kortene har svart, ikke mens de laster.
  assert.ok(await vent(() => h.querySelector(".idag-tom").textContent
    === t("ui.start.idag_tom")));
  assert.equal(h.querySelectorAll(".idag-liste li").length, 0);
  // Frister har ikke noe tall på kortet, og holder ikke av plass til det.
  assert.equal(kort("ui.nav.lovfrister").querySelector(".start-status"),
    null);
  // Kundeservice svarte ikke (404 i riggen): kortet står som før.
  assert.equal(kort("ui.nav.kundeservice").querySelector(".start-status")
    .textContent, "");
  assert.equal(kort("ui.nav.kundeservice").querySelector("a").textContent,
    t("ui.start.aapne"));

  // MED PROFIL: bare de NYE telles — det lagrede venter ikke på noen.
  SVAR = { vakt: "anbud", profil: { sokeord: ["rør"], steder: [],
    naeringer: [], varsle: true }, treff: [TREFF(), TREFF({
    ekstern_id: "2" }), TREFF({ ekstern_id: "3", status: "lagret" })] };
  ({ h, kort } = await tegn());
  k = kort("ui.nav.tilskuddsvakt");
  assert.equal(k.querySelector(".start-status").textContent,
    t("ui.start.nye").replace("{n}", "2"));
  assert.ok(k.querySelector(".start-status .merke"));
  assert.equal(k.querySelector("a").textContent, t("ui.start.aapne"));
  // «I DAG»: bare det som venter, ett tall per kort, i menyens rekkefølge,
  // og hvert kort er en lenke rett til siden.
  assert.ok(await vent(() => h.querySelectorAll(".idag-kort").length === 2));
  const idag = [...h.querySelectorAll(".idag-kort")];
  assert.deepEqual(idag.map((x) => x.getAttribute("href")),
    ["#/tilskuddsvakt", "#/anbudsvakt"]);
  assert.equal(idag[0].querySelector(".idag-tall").textContent, "2");
  assert.equal(idag[0].querySelector(".idag-hva").textContent,
    t("ui.start.nye").replace("{n} ", ""));
  assert.equal(idag[0].querySelector(".idag-hvor").textContent,
    t("ui.nav.tilskuddsvakt"));
  assert.ok(h.querySelector(".idag-tom").hidden);
  assert.equal(h.querySelector(".idag h2").textContent, t("ui.start.idag"));
  assert.equal(k.querySelector("a").textContent, t("ui.start.aapne"));
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  SVAR = { ...SVAR, treff: [TREFF({ status: "lagret" })] };
  ({ kort } = await tegn());
  assert.equal(kort("ui.nav.anbudsvakt").querySelector(".start-status")
    .textContent, t("ui.start.ingen_nye"));
  assert.equal(kort("ui.nav.anbudsvakt").querySelector(".merke"), null);
});

test("en leser ser treffene, men kan verken lagre eller endre profilen",
  async () => {
    SVAR = { vakt: "tilskudd", profil: { sokeord: ["energi"], steder: [],
      naeringer: [], varsle: true }, treff: [TREFF({ ekstern_id: "t-1",
      tittel: "Energitilskudd", part: "Enova", frist:
      "2027-02-01T22:59:00+00:00", url: "https://www.enova.no/x" })] };
    const h = nyHoved();
    visTilskuddsvakt(h, ctx(["decisions:read"]));
    assert.ok(await vent(() => h.querySelector(".vakt-treff")));
    assert.equal(knapp(h, t("ui.vakt.lagre")), undefined);
    // Støtteregisteret har ingen søknadsfrist: datoen er når ordningen
    // slutter å gjelde, og flaten sier det.
    assert.ok(h.textContent.includes("Gjelder til 01.02.2027"));
    assert.ok(!h.textContent.includes("Frist 01.02.2027"));
    assert.ok([...h.querySelectorAll("form input, form button")]
      .every((x) => x.disabled));
  });

test("eieren legger inn en støtteordning som utkast, og ser kildenes tilstand",
  async () => {
    POSTER.length = 0;
    PLATTFORM = { kilder: [{ vakt: "nyefirma",
      sist_hentet: "2026-12-02T10:00:00+00:00", sist_utfall: "ok",
      sist_antall: 304, poster: 2100 }], tilskudd: [] };
    const boks = vaktseksjon({ paaUautorisert() {} });
    nyttBrett().append(boks);
    assert.ok(await vent(() => !boks.hidden));
    assert.ok(boks.textContent.includes("2100"));
    assert.ok(boks.textContent.includes(t("ui.vaktadmin.utfall.ok")));
    knapp(boks, t("ui.vaktadmin.ny")).click();
    const form = boks.querySelector("form");
    form.querySelector("#vk-tittel").value = "Skattefunn";
    form.querySelector("#vk-part").value = "Forskningsrådet";
    form.requestSubmit();
    await vent(() => boks.querySelector(".melding").textContent !== "");
    assert.equal(POSTER.length, 0, "lagret uten lenke");
    form.querySelector("#vk-url").value = "https://www.skattefunn.no/";
    form.querySelector("#vk-naering").value = "62, 72";
    form.requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { tittel: "Skattefunn",
      part: "Forskningsrådet", url: "https://www.skattefunn.no/", tekst: "",
      frist: null, sted: "", naering: "62, 72", synlig: false });
    assert.ok(await vent(() => boks.querySelector("article.pk-mal")));
    assert.ok(boks.querySelector("article.pk-mal").textContent
      .includes(t("ui.vaktadmin.er_utkast")));
    const brudd = await alvorligeBrudd(boks, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

// 262. MUTASJONER: gi Innsyn et bransjefelt, send et innsynssøk uten ord,
// vis Doffin-nøkkelen etter lagring.
test("Innsyn har ingen bransje, og krever et ord å søke på", async () => {
  POSTER.length = 0;
  SVAR = { vakt: "innsyn", profil: null, treff: [] };
  const h = nyHoved();
  visInnsynsvakt(h, ctx());
  assert.ok(await vent(() => h.querySelector("form")));
  assert.equal(h.querySelector("#vakt-innsynsvakt-naeringer"), null);
  h.querySelector("#vakt-innsynsvakt-steder").value = "Tromsø kommune";
  h.querySelector("form").requestSubmit();
  await vent(() => h.querySelector("form .melding").textContent !== "");
  assert.equal(POSTER.length, 0);
  assert.equal(h.querySelector("form .melding").textContent,
    t("ui.innsynsvakt.feil.ord"));
  h.querySelector("#vakt-innsynsvakt-sokeord").value = "Akme Elektro";
  h.querySelector("form").requestSubmit();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/innsynsvakt/profil", kropp: {
    sokeord: ["Akme Elektro"], steder: ["Tromsø kommune"], naeringer: [],
    varsle: true } });
  // 266: Innsyn søker FØRST NÅ på de nye ordene. «0 nye treff» ville vært
  // sant og misvisende; siden sier at søket er i gang.
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.innsynsvakt.profil_lagret"))));
  assert.ok(!h.textContent.includes(
    t("ui.vakt.profil_lagret").replace("{n}", "3")));
});

test("Anbud: treffet viser fristen og lenker til Doffin", async () => {
  SVAR = { vakt: "anbud", profil: { sokeord: ["rørlegger"], steder: [],
    naeringer: ["45"], varsle: true }, treff: [TREFF({
    ekstern_id: "2026-112233", tittel: "Rammeavtale rørleggertjenester",
    part: "Tromsø kommune", sted: "Tromsø kommune", naering: "45330000",
    frist: "2027-01-15T11:00:00+00:00",
    url: "https://doffin.no/notices/2026-112233" })] };
  const h = nyHoved();
  visAnbudsvakt(h, ctx());
  assert.ok(await vent(() => h.querySelector(".vakt-treff")));
  assert.ok(h.textContent.includes("Frist 15.01.2027"));
  assert.equal(h.querySelector(".vakt-treff a").textContent,
    t("ui.anbudsvakt.kilde"));
  assert.ok(h.querySelector("#vakt-anbudsvakt-naeringer"));
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("Doffin-nøkkelen skrives inn, forlater feltet og kan prøves", async () => {
  POSTER.length = 0;
  const HEMMELIG = "0123456789abcdef0123456789abcdef";
  PLATTFORM = { kilder: [{ vakt: "anbud", sist_hentet: null,
    sist_utfall: null, sist_antall: 0, poster: 0, har_nokkel: false,
    trenger_nokkel: true }, { vakt: "nyefirma", sist_hentet: null,
    sist_utfall: null, sist_antall: 0, poster: 0, har_nokkel: false,
    trenger_nokkel: false }], tilskudd: [] };
  const boks = vaktseksjon({ paaUautorisert() {} });
  nyttBrett().append(boks);
  assert.ok(await vent(() => !boks.hidden));
  // Bare kilden som trenger nøkkel, får et felt.
  assert.equal(boks.querySelectorAll("input[type=password]").length, 1);
  const felt = boks.querySelector("#vk-nokkel-anbud");
  felt.value = HEMMELIG;
  felt.closest("form").requestSubmit();
  assert.equal(felt.value, "", "nøkkelen ble stående i feltet");
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/plattform/vakter/nokkel",
    kropp: { vakt: "anbud", nokkel: HEMMELIG } });
  await vent(() => boks.querySelector("#vk-nokkel-anbud").placeholder
    === t("ui.ki.nokkel_lagret"));
  assert.ok(!boks.innerHTML.includes(HEMMELIG));
  TESTSVAR = { ok: false, kode: "nokkel_avvist" };
  knapp(boks, t("ui.ki.test")).click();
  assert.ok(await vent(() =>
    boks.textContent.includes(t("ui.ki.kode.nokkel_avvist"))));
  TESTSVAR = { ok: true, antall: 5 };
  knapp(boks, t("ui.ki.test")).click();
  assert.ok(await vent(() => boks.textContent.includes(
    t("ui.vaktadmin.test_ok").replace("{n}", "5"))));
});
