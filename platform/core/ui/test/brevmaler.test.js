// Maler (287) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: la et tomt felt bli et hull i brevet, send
// utfyllingen til tjeneren, la eksemplet skrive over teksten hennes, vis
// «Endre» for en leser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visBrevmaler, fyllUt, mangler, EKSEMPLER }
  from "../static/js/flater/brevmaler.js";

settI18nForTest(NB, "nb");

const M = (o = {}) => ({ mal_id: "m-1", navn: "Bekreftelse på oppdrag",
  tekst: "Hei {kunde}!\nVi bekrefter oppdraget på {adresse}.\n"
    + "Hilsen {firma}, {dato}",
  felt: ["kunde", "adresse", "firma", "dato"], arkivert: false,
  endret: "2027-01-11T10:00:00+01:00", ...o });
const svar = (maler) => ({ maler, firma: "Fjordlys AS", sammendrag: {
  maler: maler.filter((m) => !m.arkivert).length,
  arkiverte: maler.filter((m) => m.arkivert).length } });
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
    return ok({ ...SVAR, ny: true });
  }
  if (sti === "/v1/brevmaler") return ok(SVAR);
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};
async function vent(pred, n = 300) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = (scopes = ["decisions:read", "bestilling:opprett"]) =>
  ({ sprak: "nb", tenant: "acme", scopes, paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const seksjon = (h, navn) => h.querySelector(`#bm-${navn}-t`).parentElement;
const kort = (h, navn) => [...h.querySelectorAll("article")]
  .find((a) => a.querySelector("h3").textContent === navn);
const knapp = (rot, tekst) => [...rot.querySelectorAll("button")]
  .find((b) => b.textContent === tekst);
const skriv = (inp, verdi) => {
  inp.value = verdi;
  inp.dispatchEvent(new window.Event("input", { bubbles: true }));
};
const sendInn = (skjema) => skjema
  .dispatchEvent(new window.Event("submit", { cancelable: true }));

test("utfyllingen: et tomt felt blir stående i klammer", () => {
  const tekst = "Hei {Kunde}, {kunde}! {pris} kr. {ikke;felt}";
  assert.equal(fyllUt(tekst, { kunde: "Ola" }),
    "Hei Ola, Ola! {pris} kr. {ikke;felt}");
  assert.equal(fyllUt("{avtale  nr}", { "avtale nr": "17" }), "17");
  assert.deepEqual(mangler(["Kunde", "pris"], { kunde: "Ola" }), ["pris"]);
  // Eksemplene har navn og tekst, og teksten har felt.
  for (const k of EKSEMPLER) {
    assert.ok(t(`ui.brevmaler.eks.${k}.navn`).length > 3, k);
    assert.match(t(`ui.brevmaler.eks.${k}.tekst`), /\{[a-zæøå ]+\}/, k);
  }
});

test("fyll ut: dato og firma står der, resten fylles og brevet følger med",
  async () => {
    SVAR = svar([M(), M({ mal_id: "m-2", navn: "Attest",
      tekst: "{navn} har jobbet hos oss.", felt: ["navn"] }),
    M({ mal_id: "m-3", navn: "Gammel", arkivert: true })]);
    const h = nyHoved();
    visBrevmaler(h, ctx());
    assert.ok(await vent(() => !!h.querySelector("#bm-velg")));
    // Arkiverte maler kan ikke velges.
    assert.deepEqual([...h.querySelectorAll("#bm-velg option")]
      .map((o) => o.textContent), ["Bekreftelse på oppdrag", "Attest"]);
    const fyll = seksjon(h, "fyll");
    const felt = [...fyll.querySelectorAll(".kt-to label")]
      .map((l) => l.textContent);
    assert.deepEqual(felt, ["kunde", "adresse", "firma", "dato"]);
    assert.equal(h.querySelector("#bm-f-2").value, "Fjordlys AS");
    assert.match(h.querySelector("#bm-f-3").value, /^\d{2}\.\d{2}\.\d{4}$/);
    const brev = fyll.querySelector("pre");
    assert.ok(brev.textContent.startsWith("Hei {kunde}!"));
    assert.ok(brev.textContent.includes("Hilsen Fjordlys AS, "));
    assert.ok(fyll.textContent.includes("Mangler: kunde, adresse"));
    POSTER.length = 0;
    skriv(h.querySelector("#bm-f-0"), "Ola Hansen");
    skriv(h.querySelector("#bm-f-1"), "Storgata 12");
    assert.ok(brev.textContent.startsWith(
      "Hei Ola Hansen!\nVi bekrefter oppdraget på Storgata 12."));
    assert.ok(!fyll.textContent.includes("Mangler:"));
    // UTFYLLINGEN GÅR ALDRI TIL TJENEREN.
    assert.equal(POSTER.length, 0);

    // Bytter mal: nye felt, og det hun skrev i den forrige er borte.
    const velg = h.querySelector("#bm-velg");
    velg.value = "m-2";
    velg.dispatchEvent(new window.Event("change", { bubbles: true }));
    assert.equal(brev.textContent, "{navn} har jobbet hos oss.");

    // UTSKRIFT: brevet alene, og «Tilbake» gir siden igjen.
    skriv(h.querySelector("#bm-f-0"), "Kari");
    knapp(fyll, t("ui.brevmaler.fyll.skriv_ut")).click();
    assert.equal(h.querySelector("pre.bm-ark").textContent,
      "Kari har jobbet hos oss.");
    assert.ok(document.body.classList.contains("lf-skriver"));
    knapp(h, t("ui.brevmaler.ark.tilbake")).click();
    assert.ok(!document.body.classList.contains("lf-skriver"));
    assert.ok(!!h.querySelector("#bm-velg"));

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("malene: endre, arkivere og hente fram", async () => {
  SVAR = svar([M(), M({ mal_id: "m-3", navn: "Gammel", arkivert: true,
    felt: [], tekst: "Ingen felt." })]);
  const h = nyHoved();
  visBrevmaler(h, ctx());
  assert.ok(await vent(() => !!kort(h, "Gammel")));
  const a = kort(h, "Bekreftelse på oppdrag");
  assert.ok(a.textContent.includes(
    "Felt: kunde, adresse, firma, dato · endret 11.01.2027"));
  assert.deepEqual([...a.querySelectorAll("button")]
    .map((b) => b.textContent), ["Endre", "Arkiver"]);
  const g = kort(h, "Gammel");
  assert.ok(g.textContent.includes("Ingen felt"));
  assert.ok(g.textContent.includes("Arkivert"));
  assert.deepEqual([...g.querySelectorAll("button")]
    .map((b) => b.textContent), ["Hent fram igjen"]);

  POSTER.length = 0;
  knapp(g, "Hent fram igjen").click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/brevmaler/m-3/arkiver",
    kropp: { arkivert: false } });
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.brevmaler.hentet_fram"))));

  // ENDRE: skjemaet fylles med malen, og lagringen bærer id-en.
  knapp(kort(h, "Bekreftelse på oppdrag"), "Endre").click();
  assert.ok(await vent(() => h.querySelector("#bm-navn").value
    === "Bekreftelse på oppdrag"));
  assert.ok(h.querySelector("#bm-tekst").value.startsWith("Hei {kunde}!"));
  assert.equal(h.querySelector("#bm-eks"), null);
  h.querySelector("#bm-navn").value = "Oppdragsbekreftelse";
  sendInn(h.querySelector("#bm-navn").closest("form"));
  assert.ok(await vent(() => POSTER.length === 2));
  assert.equal(POSTER[1].sti, "/v1/brevmaler");
  assert.equal(POSTER[1].kropp.mal_id, "m-1");
  assert.equal(POSTER[1].kropp.navn, "Oppdragsbekreftelse");
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.brevmaler.ny.ok_endret"))));

  const brudd = await alvorligeBrudd(h);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("ny mal: eksemplet fyller et tomt skjema, aldri over tekst", async () => {
  SVAR = svar([]);
  const h = nyHoved();
  visBrevmaler(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#bm-navn")));
  assert.ok(seksjon(h, "fyll").textContent.includes(t("ui.brevmaler.ingen")));
  const skjema = h.querySelector("#bm-navn").closest("form");
  POSTER.length = 0;
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.brevmaler.feil.navn")));
  h.querySelector("#bm-navn").value = "Mitt brev";
  sendInn(skjema);
  assert.ok(h.textContent.includes(t("ui.brevmaler.feil.tekst")));
  assert.equal(POSTER.length, 0);
  const eks = h.querySelector("#bm-eks");
  const velg = (v) => {
    eks.value = v;
    eks.dispatchEvent(new window.Event("change", { bubbles: true }));
  };
  // Hun har skrevet noe: eksemplet skriver ikke over.
  h.querySelector("#bm-tekst").value = "Min egen tekst {kunde}";
  velg("attest");
  assert.equal(h.querySelector("#bm-tekst").value, "Min egen tekst {kunde}");
  assert.ok(h.textContent.includes(t("ui.brevmaler.eks.opptatt")));
  h.querySelector("#bm-tekst").value = "";
  velg("attest");
  assert.equal(h.querySelector("#bm-navn").value,
    t("ui.brevmaler.eks.attest.navn"));
  assert.equal(h.querySelector("#bm-tekst").value,
    t("ui.brevmaler.eks.attest.tekst"));
  sendInn(skjema);
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/brevmaler", kropp: {
    navn: t("ui.brevmaler.eks.attest.navn"),
    tekst: t("ui.brevmaler.eks.attest.tekst") } });
});

test("400 fra tjeneren: skjemaet står, med beskjed", async () => {
  SVAR = svar([]);
  const h = nyHoved();
  visBrevmaler(h, ctx());
  assert.ok(await vent(() => !!h.querySelector("#bm-navn")));
  h.querySelector("#bm-navn").value = "Brev";
  h.querySelector("#bm-tekst").value = "Hei {kunde}";
  NESTE_FEIL = 400;
  sendInn(h.querySelector("#bm-navn").closest("form"));
  assert.ok(await vent(() => h.textContent.includes(
    t("ui.brevmaler.feil.skjema"))));
  assert.equal(h.querySelector("#bm-tekst").value, "Hei {kunde}");
});

test("uten skriverett: malene kan fylles ut, men ikke endres", async () => {
  SVAR = svar([M()]);
  const h = nyHoved();
  visBrevmaler(h, ctx(["decisions:read"]));
  assert.ok(await vent(() => !!h.querySelector("#bm-velg")));
  assert.equal(h.querySelector("#bm-f-0").disabled, false);
  assert.equal(seksjon(h, "maler").querySelectorAll("button").length, 0);
  const skjema = h.querySelector("#bm-navn").closest("form");
  assert.ok([...skjema.querySelectorAll("input, button, textarea, select")]
    .every((x) => x.disabled));
});
