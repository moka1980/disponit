// Tjenestestyringen (256) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: vis en tjeneste firmaet ikke har, behold
// modulmenyen for kunden, gi kunden «Plattform», la eieren miste
// modulmenyen, la en tjeneste bli klar uten begrunnelse, krev en
// «Lagre»-knapp for krysset per firma.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { byggRuter, harRenMeny } from "../static/js/sitekart.js";
import { AppShell } from "../static/js/komponenter.js";
import { visKundeadmin } from "../static/js/flater/kundeadmin.js";
import { tjenesteseksjon, firmatjenesteseksjon }
  from "../static/js/flater/admin.js";

settI18nForTest(NB, "nb");

const ADMINSCOPES = ["decisions:read", "frist:read", "epost:read",
  "policy:read", "policy:write", "security:read", "okonomi:read",
  "exceptions:read", "part:read"];
const STANDARD = ["epost", "kundeservice", "kundevakt", "lovfrister"];

test("kunden ser bare tjenestene firmaet har, alle i toppmenyen", () => {
  const sesjon = { scopes: ADMINSCOPES, tjenester: STANDARD,
    plattformeier: false };
  const ruter = byggRuter(sesjon);
  assert.deepEqual(ruter.map((r) => r.nokkel),
    ["oversikt", "lovfrister", "kundevakt", "epost", "kundeservice",
      "kundeadmin", "varsler"]);
  // Ingen av dem bor i en venstremeny som ikke finnes.
  assert.ok(ruter.every((r) => !r.modulflate));
  assert.equal(harRenMeny(sesjon), true);
});

test("en tjeneste eieren slår på, kommer i menyen", () => {
  const ruter = byggRuter({ scopes: ADMINSCOPES,
    tjenester: [...STANDARD, "anbud"], plattformeier: false });
  assert.ok(ruter.some((r) => r.nokkel === "anbud"));
  assert.ok(!ruter.some((r) => r.nokkel === "tilskudd"));
});

test("plattformeieren beholder alt, med modulmenyen", () => {
  const uten = byggRuter({ scopes: ADMINSCOPES });
  const sesjon = { scopes: ADMINSCOPES, plattformeier: true,
    tjenester: [...uten.map((r) => r.nokkel), "policyadmin"] };
  const ruter = byggRuter(sesjon);
  assert.equal(harRenMeny(sesjon), false);
  assert.ok(ruter.some((r) => r.nokkel === "admin"));
  assert.ok(ruter.some((r) => r.modulflate), "modulflatene står i venstremenyen");
});

test("en økt uten tjenesteliste ser alt som før", () => {
  const ruter = byggRuter({ scopes: ADMINSCOPES });
  assert.ok(ruter.some((r) => r.nokkel === "anbud"));
  assert.ok(ruter.some((r) => r.nokkel === "admin"));
});

test("kundens skall har ingen modulmeny, ikke bare en lukket", () => {
  const sesjon = { scopes: ADMINSCOPES, tjenester: STANDARD,
    plattformeier: false };
  const skall = AppShell({ tenant: "akme", ruter: byggRuter(sesjon),
    aktiv: "oversikt", sprak: "nb", moduler: [1, 2, 16],
    renMeny: harRenMeny(sesjon), paaSprak() {}, paaLoggUt() {} });
  nyttBrett().append(skall.rot);
  assert.equal(skall.rot.querySelector("#modulmeny").hidden, true);
  assert.equal(skall.rot.querySelector(".skall-menybryter").hidden, true);
  assert.equal(skall.rot.querySelector(".skall-sok").hidden, true);
  assert.equal(skall.rot.querySelector(".skall-kropp").dataset.meny, "skjult");
  const topp = [...skall.rot.querySelectorAll(".skall-nav a")]
    .map((a) => a.textContent.trim());
  assert.ok(topp.includes(t("ui.nav.kundeservice")), topp.join(" | "));
  assert.ok(topp.includes(t("ui.nav.epost")));
});

let KATALOG;
let FIRMA;
const POSTER = [];
globalThis.fetch = async (url, opts = {}) => {
  const sti = url.split("?")[0];
  const ok = (d) => ({ ok: true, status: 200, json: async () => d });
  if (opts.method === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti === "/v1/plattform/tjenester") {
      KATALOG = { tjenester: KATALOG.tjenester.map((s) =>
        (s.nokkel === kropp.nokkel ? { ...s, ...kropp } : s)) };
      return ok(KATALOG);
    }
    if (sti === "/v1/plattform/tjenester/firma") {
      FIRMA = { tenant: kropp.tenant, tjenester: FIRMA.tjenester.map((s) =>
        (s.nokkel === kropp.nokkel
          ? { ...s, paa: kropp.paa === null ? s.standard : kropp.paa,
            overstyrt: kropp.paa !== null } : s)) };
      return ok({ firma: FIRMA });
    }
  }
  if (sti === "/v1/plattform/meg") return ok({ eier: true });
  if (sti === "/v1/plattform/tjenester") {
    return ok(url.includes("tenant=") ? { ...KATALOG, firma: FIRMA } : KATALOG);
  }
  if (sti === "/v1/plattform/firmaer") {
    return ok({ firmaer: [{ tenant: "akme", navn: "Akme AS" }] });
  }
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const T = (nokkel, o = {}) => ({ nokkel, klar: false, standard: false,
  begrunnelse: "", ekstra_paa: 0, ekstra_av: 0, bare_meny: false, ...o });

test("en tjeneste blir ikke klar uten svar på hvorfor kunden skal betale",
  async () => {
    POSTER.length = 0;
    KATALOG = { tjenester: [
      T("lovfrister", { klar: true, standard: true,
        begrunnelse: "Alle lovpålagte frister inn automatisk, med varsel." }),
      T("anbud"), T("tilskudd")] };
    const boks = tjenesteseksjon({ paaUautorisert() {} });
    nyttBrett().append(boks);
    assert.ok(await vent(() => !boks.hidden));
    // De som ikke er klare er små knapper, ikke kort.
    assert.equal(boks.querySelectorAll("article.pk-mal").length, 1);
    const anbud = [...boks.querySelectorAll("button")]
      .find((b) => b.textContent === t("ui.nav.anbud"));
    anbud.click();
    const form = boks.querySelector("form");
    form.querySelector("#tj-anbud-klar").click();
    form.requestSubmit();
    await vent(() => boks.querySelector(".melding").textContent !== "");
    assert.equal(POSTER.length, 0, "sendt uten begrunnelse");
    assert.equal(boks.querySelector(".melding").textContent,
      t("ui.tjeneste.feil.begrunnelse"));
    form.querySelector("textarea").value =
      "Firmaet får anbud som passer bransjen, hver morgen.";
    form.requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { nokkel: "anbud", klar: true,
      standard: false,
      begrunnelse: "Firmaet får anbud som passer bransjen, hver morgen." });
    assert.ok(await vent(() =>
      boks.querySelectorAll("article.pk-mal").length === 2));
    const brudd = await alvorligeBrudd(boks, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("krysset for et firma lagres med en gang, og kan settes tilbake",
  async () => {
    POSTER.length = 0;
    FIRMA = { tenant: "akme", tjenester: [
      { nokkel: "lovfrister", paa: true, overstyrt: false, standard: true },
      { nokkel: "anbud", paa: false, overstyrt: false, standard: false }] };
    const boks = firmatjenesteseksjon({ paaUautorisert() {} });
    nyttBrett().append(boks);
    assert.ok(await vent(() => !boks.hidden));
    const velger = boks.querySelector("select");
    velger.value = "akme";
    velger.dispatchEvent(new window.Event("change"));
    assert.ok(await vent(() => boks.querySelector("#ftj-anbud")));
    assert.equal(boks.querySelectorAll("form button[type=submit]").length, 0);
    boks.querySelector("#ftj-anbud").click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp,
      { tenant: "akme", nokkel: "anbud", paa: true });
    assert.ok(await vent(() => boks.querySelector("#ftj-anbud")?.checked
      && [...boks.querySelectorAll("button")].some((b) =>
        b.textContent === t("ui.firmatjeneste.til_standard"))));
    [...boks.querySelectorAll("button")].find((b) =>
      b.textContent === t("ui.firmatjeneste.til_standard")).click();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.equal(POSTER[1].kropp.paa, null);
    const brudd = await alvorligeBrudd(boks, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("kundens forside er tjenestene hennes, ikke beslutningstall", async () => {
  const { visOversikt } = await import("../static/js/flater/oversikt.js");
  const m = document.createElement("main");
  nyttBrett().append(m);
  visOversikt(m, { sprak: "nb", tenant: "akme", scopes: ADMINSCOPES,
    tjenester: ["kundevakt", "lovfrister"], plattformeier: false,
    paaUautorisert() {} });
  const kort = [...m.querySelectorAll(".start-kort h2")]
    .map((h) => h.textContent);
  // Bare det firmaet HAR: E-post og Kundeservice er slått av her.
  assert.deepEqual(kort, [t("ui.nav.lovfrister"), t("ui.nav.kundevakt")]);
  assert.equal(m.querySelector(".dash-kpi"), null);
  assert.equal(m.querySelector(".dash-grid"), null);
  const brudd = await alvorligeBrudd(m);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

// Eiers bilde 1/12: en konto UTEN firma så «Kundeflate» med «57 planlagte
// moduler». Før firmaet finnes, er registreringen den eneste siden.
test("den som ikke har registrert firma, ser bare registreringen", () => {
  const ruter = byggRuter({ tenant: "_registrering",
    scopes: ["firma:opprett"], tjenester: [], plattformeier: false });
  assert.deepEqual(ruter.map((r) => r.nokkel), ["firmaregistrering"]);
});

test("kundens side heter «Firma» i menyen, eierens heter som før", () => {
  const kunde = byggRuter({ scopes: ADMINSCOPES, tjenester: STANDARD,
    plattformeier: false }).find((r) => r.nokkel === "kundeadmin");
  assert.equal(kunde.navn, "ui.nav.firma");
  const eier = byggRuter({ scopes: ADMINSCOPES, tjenester: STANDARD,
    plattformeier: true }).find((r) => r.nokkel === "kundeadmin");
  assert.equal(eier.navn, undefined);
  const brett = nyttBrett();
  const skall = AppShell({ tenant: "acme", sprak: "nb", aktiv: "oversikt",
    renMeny: true, ruter: byggRuter({ scopes: ADMINSCOPES,
      tjenester: STANDARD, plattformeier: false }) });
  brett.append(skall.rot);
  const lenke = skall.rot.querySelector('.skall-nav a[href="#/kundeadmin"]');
  assert.equal(lenke.textContent, "Firma");
});

test("kundens firmaside er faner uten modulprat", async () => {
  const brett = nyttBrett();
  const hoved = document.createElement("main");
  brett.append(hoved);
  visKundeadmin(hoved, { tenant: "acme", scopes: ["firma:inviter",
    "firma:eksport", "firma:avslutt"], tjenester: STANDARD,
    plattformeier: false, moduler: [] });
  const faner = [...hoved.querySelectorAll(
    ".kpi-kort-liste.en-kolonne > section > h2")].map((h) => h.textContent);
  assert.deepEqual(faner, [t("ui.firma.brukere"),
    t("ui.kundeadmin.eksport.tittel"), t("ui.kundeadmin.abonnement")]);
  for (const ord of [t("ui.kundeadmin.kpi.planlagt"),
    t("ui.kundeadmin.plattform_tittel"), t("ui.kundeadmin.moduler_tittel"),
    t("ui.kundeadmin.integrasjoner_tittel"), t("ui.kundeadmin.neste_tittel")]) {
    assert.ok(!hoved.textContent.includes(ord), ord);
  }
  const brudd = await alvorligeBrudd(hoved, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("kundens skall viser e-posten, aldri bruker-id-en", () => {
  const brett = nyttBrett();
  const ruter = byggRuter({ scopes: ADMINSCOPES, tjenester: STANDARD,
    plattformeier: false });
  const ren = AppShell({ tenant: "acme", sprak: "nb", aktiv: "oversikt",
    renMeny: true, ruter, epost: "kari@acme.example",
    brukerId: "bid_d2fc61c1dc8245c4" });
  brett.append(ren.rot);
  assert.equal(ren.rot.querySelector(".skall-bruker-id"), null);
  assert.ok(ren.rot.querySelector(".skall-bruker").title
    .includes("bid_d2fc61c1dc8245c4"));
  assert.ok(!ren.rot.querySelector(".skall-topp").textContent
    .includes("bid_"));
});

test("firmasiden: fanen heter Godkjenning, og rollene i invitasjonen er valg",
    () => {
  const brett = nyttBrett();
  const hoved = document.createElement("main");
  brett.append(hoved);
  visKundeadmin(hoved, { tenant: "acme", scopes: ["firma:inviter",
    "policy:read"], tjenester: STANDARD, plattformeier: false, moduler: [] });
  const faner = [...hoved.querySelectorAll(
    ".kpi-kort-liste.en-kolonne > section > h2")].map((h) => h.textContent);
  assert.deepEqual(faner, [t("ui.firma.brukere"), t("ui.firma.godkjenning")]);
  const valg = [...hoved.querySelectorAll(".valgliste label.avkryssing")];
  // BARE ROLLENE ET FIRMA MED DEN ENKLE MENYEN HAR BRUK FOR: «godkjenner»
  // og «policyforvalter» gjelder sider disse firmaene ikke har.
  assert.deepEqual(valg.map((l) => l.textContent),
    ["Leser", "Regnskapsfører", "Administrator"]);
  // Guiden over forklarer de samme tre, uten «unntak» og «policy».
  const guide = [...hoved.querySelectorAll(".site-list li")]
    .map((li) => li.textContent);
  assert.equal(guide.length, 3);
  assert.ok(guide[0].startsWith("Leser:") && guide[2].startsWith(
    "Administrator:"));
  assert.ok(!guide.join(" ").toLowerCase().includes("policy"));
  assert.ok(!guide.join(" ").toLowerCase().includes("unntak"));
  assert.ok(valg.every((l) => l.querySelector("input[type=checkbox]")));
});
