// Vaktene (261) — jsdom + axe.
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

test("Nye firmaer: uten profil sier siden hva som trengs, og en tom profil sendes ikke",
  async () => {
    POSTER.length = 0;
    SVAR = { vakt: "nyefirma", profil: null, treff: [] };
    const h = nyHoved();
    visFirmavakt(h, ctx());
    assert.ok(await vent(() => h.querySelector("form")));
    assert.deepEqual([...h.querySelectorAll(
      ".kpi-kort-liste.en-kolonne > section > h2")].map((x) => x.textContent),
      [t("ui.vakt.treff").replace("{n}", "0"), t("ui.vakt.profil")]);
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
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    // Ett trykk lagrer, ett forkaster — og det forkastede forsvinner.
    knapp(h, t("ui.vakt.lagre")).click();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.deepEqual(POSTER[1].kropp,
      { ekstern_id: "938960593", status: "lagret" });
    assert.ok(await vent(() => h.querySelector(".merke")));
    [...h.querySelectorAll("button")].filter(
      (b) => b.textContent === t("ui.vakt.forkast"))[1].click();
    assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 1));
    // Lenken til kilden åpnes trygt i ny fane.
    const lenke = h.querySelector(".vakt-treff a");
    assert.equal(lenke.getAttribute("rel"), "noopener noreferrer");
    assert.ok(lenke.href.startsWith("https://virksomhet.brreg.no/"));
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
    assert.ok(h.textContent.includes("Frist 01.02.2027"));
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
