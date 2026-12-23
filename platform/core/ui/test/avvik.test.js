// Avvik (274) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: send navnet med en anonym melding, vis
// lista for en ansatt uten lesetilgang, la et avvik lukkes uten tekst,
// vis meldeskjemaet før mottaket er slått på, send bare én av de fire
// grensene når fristen endres.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visAvvik, ventetid, TYPER, MIN_TEKST }
  from "../static/js/flater/avvik.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const iDag = () => {
  const d = new Date();
  const to = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${to(d.getMonth() + 1)}-${to(d.getDate())}`;
};
const A = (o = {}) => ({ avvik_id: "a-1", avvikstype: "naerulykke",
  melderform: "navngitt", beskrivelse: "Stigen gled på vått gulv.",
  sted: "Lageret", hendelsesdato: iDag(), meldt_dato: iDag(),
  status: "apen", melder_navn: "Ola Hansen", antall_tiltak: 0, ...o });
const SAMMENDRAG = { har_krav: true, tiltaksfrist_dogn: 14,
  oppbevaring_maks_dogn: 1825, oppbevaringsvarsel_dogn: 90,
  regelvarsel_dogn: 90 };
let KLAR;
let AVVIK;
const KALL = [];
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    POSTER.push({ sti, kropp: JSON.parse(opts.body) });
    if (sti === "/v1/avvik/oppsett") KLAR = true;
    return ok({ ok: true });
  }
  KALL.push(sti);
  if (sti === "/v1/avvik") {
    return ok({ klar: KLAR,
      firma: { navn: "Akme Rør AS", orgnummer: "912345678" } });
  }
  if (sti === "/v1/hms") {
    return ok({ sammendrag: SAMMENDRAG, avvik: AVVIK, regelverk: [],
      funn: [] });
  }
  if (sti.endsWith("/tiltak")) {
    return ok({ tiltak: [{ tiltak_id: "t1", lukker: true,
      beskrivelse: "Nytt vernedeksel er montert.",
      utfort_dato: "2026-11-03" }] });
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
const ANSATT = ["decisions:read", "avvik:meld"];
const LEDER = [...ANSATT, "security:read", "bestilling:opprett"];
const ctx = (scopes = LEDER) => ({ sprak: "nb", tenant: "acme", scopes,
  bruker_id: "b1", epost: "kari@acme.example", paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const S = (n) => t(`ui.avvik.${n}`);
const knapp = (rot, tekst) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === tekst);
const send = (skjema) => skjema.dispatchEvent(
  new window.Event("submit", { bubbles: true, cancelable: true }));
const nullstill = (klar = true, avvik = []) => {
  KLAR = klar; AVVIK = avvik; KALL.length = 0; POSTER.length = 0;
};
const LANG = "Stigen gled på vått gulv da jeg hentet rør.";

test("ventetid: dager siden meldingen, og om fristen er ute", () => {
  const v = (meldt, frist) => ventetid({ meldt_dato: meldt }, frist,
    "2026-12-05");
  assert.deepEqual(v("2026-12-05", 14), { dager: 0, over: false });
  assert.deepEqual(v("2026-11-21", 14), { dager: 14, over: false });
  assert.deepEqual(v("2026-11-20", 14), { dager: 15, over: true });
  // Uten en frist er ingenting «over».
  assert.equal(v("2026-01-01", undefined).over, false);
  assert.ok(MIN_TEKST >= 16, "registeret krever minst seksten tegn");
});

test("den ansatte ser bare skjemaet — registeret leses ikke", async () => {
  nullstill();
  const h = nyHoved();
  visAvvik(h, ctx(ANSATT));
  assert.ok(await vent(() => h.querySelector("#avv-hva")));
  assert.ok(!KALL.includes("/v1/hms"),
    "en ansatt uten lesetilgang ba om hele avviksregisteret");
  assert.equal(h.querySelectorAll(".vakt-treff").length, 0);
  assert.ok(h.textContent.includes(S("hvem_ser")));
  assert.equal([...h.querySelectorAll(".av-hurtig button")].length,
    TYPER.length);
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
});

test("anonym melding sender ikke navnet — ikke tomt, ikke sendt", async () => {
  nullstill();
  const h = nyHoved();
  visAvvik(h, ctx(ANSATT));
  assert.ok(await vent(() => h.querySelector("#avv-hva")));
  const f = h.querySelector("form");
  // Uten type sendes ingenting.
  send(f);
  assert.equal(POSTER.length, 0);
  assert.ok(h.textContent.includes(S("feil.type")));
  knapp(h, S("type.personskade")).click();
  assert.equal(knapp(h, S("type.personskade")).getAttribute("aria-pressed"),
    "true");
  // For kort tekst stoppes her, ikke i registeret.
  h.querySelector("#avv-hva").value = "Falt.";
  h.querySelector("#avv-hvor").value = "Lageret";
  send(f);
  assert.equal(POSTER.length, 0);
  h.querySelector("#avv-hva").value = LANG;
  const kryss = h.querySelector("#avv-anonym");
  kryss.checked = true;
  kryss.dispatchEvent(new window.Event("change", { bubbles: true }));
  assert.equal(h.querySelector("#avv-navn").closest(".felt").hidden, true,
    "navnefeltet sto åpent ved siden av «meld anonymt»");
  send(f);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.equal(POSTER[0].sti, "/v1/avvik");
  assert.deepEqual(POSTER[0].kropp, { avvikstype: "personskade",
    beskrivelse: LANG, sted: "Lageret", hendelsesdato: iDag(),
    anonym: true });
  assert.ok(!("melder_navn" in POSTER[0].kropp));
  assert.ok(await vent(() => h.textContent.includes(S("er_meldt_anonymt"))));
});

test("navngitt melding bærer navnet, og krever det", async () => {
  nullstill();
  const h = nyHoved();
  visAvvik(h, ctx(ANSATT));
  assert.ok(await vent(() => h.querySelector("#avv-hva")));
  const navn = h.querySelector("#avv-navn");
  assert.equal(navn.value, "kari@acme.example");
  knapp(h, S("type.naerulykke")).click();
  h.querySelector("#avv-hva").value = LANG;
  h.querySelector("#avv-hvor").value = "Lageret";
  navn.value = " ";
  send(h.querySelector("form"));
  assert.equal(POSTER.length, 0);
  assert.ok(h.textContent.includes(S("feil.navn")));
  navn.value = "Kari Olsen";
  send(h.querySelector("form"));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.equal(POSTER[0].kropp.melder_navn, "Kari Olsen");
  assert.equal(POSTER[0].kropp.anonym, false);
});

test("ikke slått på: lederen får knappen, den ansatte får beskjed", async () => {
  nullstill(false);
  const a = nyHoved();
  visAvvik(a, ctx(ANSATT));
  assert.ok(await vent(() => a.textContent.includes(S("ikke_paa"))));
  assert.equal(a.querySelector("#avv-hva"), null,
    "meldeskjemaet sto der før mottaket var slått på");

  const h = nyHoved();
  visAvvik(h, ctx());
  assert.ok(await vent(() => h.querySelector("#avv-aar")));
  assert.equal(h.querySelector("#avv-aar").value, "5");
  assert.equal(h.querySelector("#avv-frist").value, "14");
  send(h.querySelector("form"));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/avvik/oppsett",
    kropp: { oppbevaring_aar: 5, tiltaksfrist_dogn: 14 } });
  assert.ok(await vent(() => h.textContent.includes(S("er_slaatt_paa"))));
});

test("lederen: faner, kort og «skriv hva som ble gjort»", async () => {
  const gammel = new Date(Date.now() - 20 * 86400000).toISOString()
    .slice(0, 10);
  nullstill(true, [A(),
    A({ avvik_id: "a-2", avvikstype: "psykososialt", melderform: "anonym",
      melder_navn: null, meldt_dato: gammel, hendelsesdato: gammel,
      antall_tiltak: 1 }),
    A({ avvik_id: "a-3", status: "behandlet", antall_tiltak: 1 })]);
  const h = nyHoved();
  seksjonsfaner(h);
  visAvvik(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 3));
  assert.deepEqual([...h.querySelectorAll('.seksjonsfaner [role="tab"]')]
    .map((f) => f.textContent.trim()), [S("fane.apne"), S("fane.meld"),
    S("fane.behandlet"), S("fane.oppsett")]);
  const kort = [...h.querySelectorAll(".vakt-treff")];
  assert.ok(kort[0].textContent.includes("Ola Hansen"));
  assert.ok(kort[0].textContent.includes(S("merke.venter")));
  // Det anonyme kortet viser ikke et navn, og det gamle er over fristen.
  assert.ok(kort[1].textContent.includes(S("anonymt")));
  assert.ok(kort[1].textContent.includes(S("merke.over_frist")));
  assert.ok(kort[2].textContent.includes(S("merke.behandlet")));
  assert.equal(knapp(kort[2], S("skriv_tiltak")), undefined,
    "et behandlet avvik kunne behandles én gang til");

  // Et avvik lukkes ved å skrive hva som ble gjort — ikke uten tekst.
  knapp(kort[0], S("skriv_tiltak")).click();
  const f = kort[0].querySelector("form");
  send(f);
  assert.equal(POSTER.length, 0);
  kort[0].querySelector("textarea").value =
    "Gulvet er tørket, og det er lagt sklimatte.";
  send(f);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.equal(POSTER[0].sti, "/v1/hms/avvik/a-1/tiltak");
  assert.deepEqual(POSTER[0].kropp, {
    beskrivelse: "Gulvet er tørket, og det er lagt sklimatte.",
    lukker: true, utfort_dato: iDag() });

  // «Vis hva som ble gjort» henter tiltakene først når hun ber om det.
  assert.ok(!KALL.some((k) => k.endsWith("/tiltak")));
  const ferdig = [...h.querySelectorAll(".vakt-treff")][2];
  [...ferdig.querySelectorAll("button")][0].click();
  assert.ok(await vent(() => ferdig.querySelector(".avv-tiltak li")));
  assert.ok(ferdig.textContent.includes("Nytt vernedeksel er montert."));
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
});

test("fristen endres med alle fire grensene, og en leser kan ikke", async () => {
  nullstill(true, []);
  const h = nyHoved();
  visAvvik(h, ctx());
  assert.ok(await vent(() => h.querySelector("#avv-frist2")));
  assert.ok(h.textContent.includes(S("oppbevares").replace("{n}", "5")));
  h.querySelector("#avv-frist2").value = "7";
  send(h.querySelector("#avv-frist2").closest("form"));
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/hms/krav", kropp: {
    oppbevaring_maks_dogn: 1825, oppbevaringsvarsel_dogn: 90,
    tiltaksfrist_dogn: 7, regelvarsel_dogn: 90 } });

  // Leseren (`security:read` uten skriverett) ser kortene uten knapper.
  nullstill(true, [A()]);
  const l = nyHoved();
  visAvvik(l, ctx([...ANSATT, "security:read"]));
  assert.ok(await vent(() => l.querySelector(".vakt-treff")));
  assert.equal(knapp(l, S("skriv_tiltak")), undefined);
  assert.equal(l.querySelector("#avv-frist2"), null);
});

test("utskriften: alle avvikene med det som ble gjort, i ett dokument", async () => {
  nullstill(true, [A(),
    A({ avvik_id: "a-2", melderform: "anonym", melder_navn: null }),
    A({ avvik_id: "a-3", status: "behandlet", antall_tiltak: 1 })]);
  let skrevet = 0;
  globalThis.print = () => { skrevet += 1; };
  const h = nyHoved();
  seksjonsfaner(h);
  visAvvik(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 3));
  knapp(h, S("skriv_ut")).click();
  assert.ok(await vent(() => h.querySelector(".lf-rapport")));
  const poster = [...h.querySelectorAll(".avv-post")];
  assert.equal(poster.length, 3);
  assert.ok(h.textContent.includes(S("rapport.ingress").replace("{n}", "3")
    .replace("{apne}", "2").replace("{behandlet}", "1").split("{dato}")[0]));
  // Firmaet står i hodet: et ark uten navn er ikke et bevis.
  assert.ok(h.querySelector(".avv-firma").textContent
    .startsWith("Akme Rør AS · "));
  assert.ok(h.querySelector(".avv-firma").textContent.endsWith("912345678"));
  // Det anonyme avviket bærer ikke et navn i dokumentet heller.
  assert.ok(poster[1].textContent.includes(S("anonymt")));
  assert.ok(!poster[1].textContent.includes("Ola Hansen"));
  // Tiltakene er hentet for avviket som har noen — og bare for det.
  assert.equal(KALL.filter((k) => k.endsWith("/tiltak")).length, 1);
  assert.ok(poster[2].textContent.includes("Nytt vernedeksel er montert."));
  assert.ok(poster[0].textContent.includes(S("rapport.ingen_tiltak")));
  assert.ok(document.body.classList.contains("lf-skriver"));
  const brudd = await alvorligeBrudd(h);
  assert.deepEqual(brudd, [], beskrivBrudd(brudd));
  knapp(h, S("rapport.skriv")).click();
  assert.equal(skrevet, 1);
  // «Tilbake» gir lista igjen, og utskriftsmodusen er av.
  knapp(h, S("rapport.tilbake")).click();
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 3));
  assert.ok(!document.body.classList.contains("lf-skriver"));
});

test("avviket blir et forslag i risikovurderingen — uten meldingens ord når det er vernet", async (t0) => {
  const { visRisiko } = await import("../static/js/flater/risiko.js");
  const R = (n) => t(`ui.risiko.${n}`);
  // Risiko-siden leser sitt eget register; resten svarer som før.
  const forrige = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) =>
    (String(url).split("?")[0] === "/v1/risiko" && !opts.method
      ? ok({ risikoer: [], gjennomganger: [], firma: null })
      : forrige(url, opts));
  t0.after(() => { globalThis.fetch = forrige; });
  const forslagFra = async (avvik, c = ctx()) => {
    KLAR = true; AVVIK = [avvik]; POSTER.length = 0;
    const h = nyHoved();
    seksjonsfaner(h);
    visAvvik(h, c);
    assert.ok(await vent(() => h.querySelector(".vakt-treff")));
    const k = knapp(h, S("til_risiko"));
    if (!k) return null;
    window.location.hash = "";
    k.click();
    assert.equal(window.location.hash, "#/risiko");
    // Risiko-siden tegnes av ruteren; her tegner vi den selv.
    const r = nyHoved();
    seksjonsfaner(r);
    visRisiko(r, c);
    assert.ok(await vent(() => r.querySelector("#ri-fare")));
    return r;
  };
  // NAVNGITT: stedet og beskrivelsen følger med, vurderingen gjør hun selv.
  let r = await forslagFra(A());
  assert.equal(r.querySelector("#ri-omrade").value, "Lageret");
  assert.equal(r.querySelector("#ri-fare").value, "Stigen gled på vått gulv.");
  assert.equal(r.querySelector("#ri-s").value, "");
  assert.equal(r.querySelector("#ri-k").value, "");
  assert.ok(r.textContent.includes(R("fra_avvik")));
  assert.equal(POSTER.length, 0, "ingenting lagres før hun har lest over");
  // BRUKT ÉN GANG: neste gang siden åpnes, er skjemaet tomt.
  const igjen = nyHoved();
  seksjonsfaner(igjen);
  visRisiko(igjen, ctx());
  assert.ok(await vent(() => igjen.querySelector("#ri-fare")));
  assert.equal(igjen.querySelector("#ri-omrade").value, "");
  assert.ok(!igjen.textContent.includes(R("fra_avvik")));
  // ANONYMT og VARSEL: bare stedet.
  r = await forslagFra(A({ melderform: "anonym", melder_navn: null }));
  assert.equal(r.querySelector("#ri-omrade").value, "Lageret");
  assert.equal(r.querySelector("#ri-fare").value, "");
  r = await forslagFra(A({ avvikstype: "varsel" }));
  assert.equal(r.querySelector("#ri-fare").value, "");
  // UTEN SKRIVETILGANG, eller uten tjenesten Risiko: ingen knapp.
  assert.equal(await forslagFra(A(), ctx([...ANSATT, "security:read"])), null);
  assert.equal(await forslagFra(A(),
    { ...ctx(), tjenester: ["avvik", "lovfrister"] }), null);
  assert.ok(await forslagFra(A(), { ...ctx(), tjenester: ["avvik", "risiko"] }));
});
