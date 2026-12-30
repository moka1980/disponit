// Utestående (278) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: vis «Send påminnelse» når API-et sier at
// den er sperret, send uten at noen trykket, vis «Slett» på en faktura
// kunden har fått brev om, la en leser skrive, send beløpet som flyttall.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visUtestaende, purretekst }
  from "../static/js/flater/utestaende.js";
import { ruteFor } from "../static/js/flater/varsler.js";

settI18nForTest(NB, "nb");

const F = (o = {}) => ({ faktura_id: "f-1", fakturanr: "1042",
  kunde_navn: "Kari Hansen", kunde_maske: "k****@kunde.example",
  belop_ore: 1250000, forfall: "2026-12-01", merknad: "", status: "apen",
  betalt_dato: null, purret_antall: 0, sist_purret_ts: null,
  feil_grunn: null, i_ko: false, opprettet: "2026-11-15T08:00:00+00:00",
  dager_forfalt: 5, purring_sperret: null, ...o });
const SVAR0 = () => ({ postboks: "post@akme.example",
  oppsett: { avsender_navn: "Akme Rør AS", signatur: "",
    betalingsinfo: "Betal til konto 1234.56.78901." },
  eksempel: "Hei Kari Hansen,\n\nVi kan ikke se at faktura 1042 …\n",
  sammendrag: { apne: 0, forfalte: 0, sum_apne_ore: 0, sum_forfalt_ore: 0 },
  fakturaer: [] });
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
      return { ok: false, status: f.status, json: async () => ({ feil: f.kode }) };
    }
    return ok({ ...SVAR, faktura_id: "f-ny", ny: true });
  }
  if (sti === "/v1/utestaende") return ok(SVAR);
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
const kort = (h, nr) => [...h.querySelectorAll("article")]
  .find((a) => a.querySelector("h3").textContent.includes(`Faktura ${nr} `));
const knappetekster = (k) => [...k.querySelectorAll("button")]
  .map((b) => b.textContent);
const skriv = (h, id, verdi) => { h.querySelector(id).value = verdi; };
const sendInn = (h, id) => h.querySelector(id).closest("form")
  .dispatchEvent(new window.Event("submit", { cancelable: true }));

test("lista: hvert kort viser det som kan gjøres nå, og hvorfor ikke",
  async () => {
    SVAR = { ...SVAR0(), sammendrag: { apne: 6, forfalte: 5,
      sum_apne_ore: 7500000, sum_forfalt_ore: 6250000 }, fakturaer: [
      F(),
      F({ faktura_id: "f-2", fakturanr: "1043", dager_forfalt: 0,
        forfall: "2027-01-10", purring_sperret: "ikke_forfalt" }),
      F({ faktura_id: "f-3", fakturanr: "1044", kunde_maske: null,
        purring_sperret: "ingen_adresse" }),
      F({ faktura_id: "f-4", fakturanr: "1045", purret_antall: 1,
        sist_purret_ts: "2026-12-04T09:00:00+00:00",
        purring_sperret: "nylig" }),
      F({ faktura_id: "f-5", fakturanr: "1046", purret_antall: 3,
        sist_purret_ts: "2026-11-20T09:00:00+00:00",
        purring_sperret: "maks" }),
      F({ faktura_id: "f-6", fakturanr: "1047", i_ko: true,
        purring_sperret: "i_ko", dager_forfalt: 1 }),
      F({ faktura_id: "f-7", fakturanr: "1048", status: "betalt",
        betalt_dato: "2026-12-03", dager_forfalt: 0,
        purring_sperret: "ikke_apen" })] };
    const h = nyHoved();
    visUtestaende(h, ctx());
    assert.ok(await vent(() => h.querySelectorAll("article").length === 7));
    assert.ok(h.textContent.includes(
      "Ubetalt: 6 (75 000,00 kr). Forfalt: 5 (62 500,00 kr)."));
    assert.ok(h.textContent.includes("Påminnelsene sendes fra post@akme.example"));

    // Forfalt, med adresse: «Send påminnelse» er hovedknappen.
    const a = kort(h, "1042");
    assert.deepEqual(knappetekster(a),
      ["Send påminnelse", "Betalt", "Endre", "Slett"]);
    assert.ok(a.querySelector("button").classList.contains("primar"));
    assert.ok(a.textContent.includes("Forfalt for 5 dager siden"));
    assert.ok(a.textContent.includes("12 500,00 kr"));
    assert.ok(a.textContent.includes("forfall 01.12.2026"));
    // Ikke forfalt: ingen påminnelse, «Betalt» er hovedknappen.
    const b = kort(h, "1043");
    assert.deepEqual(knappetekster(b), ["Betalt", "Endre", "Slett"]);
    assert.ok(b.querySelector("button").classList.contains("primar"));
    assert.ok(b.textContent.includes("Ikke forfalt"));
    // Uten adresse: siden sier hva som mangler.
    const c = kort(h, "1044");
    assert.ok(!knappetekster(c).includes("Send påminnelse"));
    assert.ok(c.textContent.includes("ingen e-postadresse"));
    assert.ok(c.textContent.includes(t("ui.utestaende.sperret.ingen_adresse")));
    // Purret denne uka: når neste kan gå, og «Avskriv» i stedet for «Slett».
    const d = kort(h, "1045");
    assert.deepEqual(knappetekster(d), ["Betalt", "Endre", "Avskriv"]);
    assert.ok(d.textContent.includes("Påminnelse sendt 04.12.2026 (1 av 3)."));
    assert.ok(d.textContent.includes("Neste påminnelse kan sendes 11.12.2026."));
    // Tre sendt: neste steg er firmaets.
    assert.ok(kort(h, "1046").textContent.includes(
      t("ui.utestaende.sperret.maks")));
    // I kø: sier at den er på vei, og kan ikke slettes.
    const e = kort(h, "1047");
    assert.ok(e.textContent.includes("Forfalt i går"));
    assert.ok(e.textContent.includes(t("ui.utestaende.sendes_tekst")));
    assert.ok(!knappetekster(e).includes("Slett"));
    // Betalt: under «Gjort opp», med bare «Angre».
    const g = kort(h, "1048");
    assert.deepEqual(knappetekster(g), ["Angre"]);
    assert.ok(g.textContent.includes("Betalt 03.12.2026"));
    assert.ok(h.textContent.includes(t("ui.utestaende.gjort_opp")));

    const brudd = await alvorligeBrudd(h);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("ett trykk sender, og «Betalt» merker — ingenting annet går ut",
  async () => {
    SVAR = { ...SVAR0(), fakturaer: [F()] };
    const h = nyHoved();
    visUtestaende(h, ctx());
    assert.ok(await vent(() => !!kort(h, "1042")));
    // Å åpne siden sender ingenting.
    POSTER.length = 0;
    kort(h, "1042").querySelector("button").click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/utestaende/f-1/purr", kropp: {} });
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.utestaende.lagt_i_ko"))));
    POSTER.length = 0;
    [...kort(h, "1042").querySelectorAll("button")]
      .find((b) => b.textContent === "Betalt").click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/utestaende/f-1/status",
      kropp: { status: "betalt" } });
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.utestaende.merket_betalt"))));
    // Serveren sier nei (noen andre rakk det): siden sier det.
    NESTE_FEIL = { status: 409, kode: "utestaende_ulovlig_tilstand" };
    kort(h, "1042").querySelector("button").click();
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.utestaende.feil.tilstand"))));
  });

test("skjemaet: beløpet går som hele øre, og feltene som mangler sies",
  async () => {
    SVAR = SVAR0();
    const h = nyHoved();
    visUtestaende(h, ctx());
    assert.ok(await vent(() => !!h.querySelector("#ut-nr")));
    assert.ok(h.textContent.includes(t("ui.utestaende.ingen")));
    POSTER.length = 0;
    sendInn(h, "#ut-nr");
    assert.ok(h.textContent.includes(t("ui.utestaende.feil.nr")));
    skriv(h, "#ut-nr", "1050");
    skriv(h, "#ut-navn", "Ola Nordmann");
    skriv(h, "#ut-belop", "abc");
    sendInn(h, "#ut-nr");
    assert.ok(h.textContent.includes(t("ui.utestaende.feil.belop")));
    skriv(h, "#ut-belop", "19,99");
    sendInn(h, "#ut-nr");
    assert.ok(h.textContent.includes(t("ui.utestaende.feil.forfall")));
    assert.equal(POSTER.length, 0);
    skriv(h, "#ut-forfall", "2026-12-20");
    skriv(h, "#ut-epost", " ola@kunde.example ");
    sendInn(h, "#ut-nr");
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/utestaende", kropp: {
      fakturanr: "1050", kunde_navn: "Ola Nordmann", belop_ore: 1999,
      forfall: "2026-12-20", merknad: "", kunde_epost: "ola@kunde.example" } });
    // Samme nummer finnes: skjemaet sier nettopp det.
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.utestaende.lagt_til"))));
    skriv(h, "#ut-nr", "1050");
    skriv(h, "#ut-navn", "Ola Nordmann");
    skriv(h, "#ut-belop", "100");
    skriv(h, "#ut-forfall", "2026-12-20");
    NESTE_FEIL = { status: 409, kode: "utestaende_finnes" };
    sendInn(h, "#ut-nr");
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.utestaende.feil.finnes"))));
  });

test("«Endre» fyller skjemaet uten adressen, og sender id-en med",
  async () => {
    SVAR = { ...SVAR0(), fakturaer: [F({ merknad: "Lovet fredag" })] };
    const h = nyHoved();
    visUtestaende(h, ctx());
    assert.ok(await vent(() => !!kort(h, "1042")));
    [...kort(h, "1042").querySelectorAll("button")]
      .find((b) => b.textContent === "Endre").click();
    assert.equal(document.querySelector("#ut-nr").value, "1042");
    assert.equal(document.querySelector("#ut-belop").value, "12500,00");
    assert.equal(document.querySelector("#ut-epost").value, "");
    assert.equal(document.querySelector("#ut-epost").placeholder,
      "k****@kunde.example");
    // Skjemaet står i skuffen til høyre (28/12), med fakturaen i tittelen.
    assert.ok(document.querySelector(".dialog.skuff").textContent
      .includes("Du retter faktura 1042."));
    POSTER.length = 0;
    sendInn(document, "#ut-nr");
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { fakturanr: "1042",
      kunde_navn: "Kari Hansen", belop_ore: 1250000, forfall: "2026-12-01",
      merknad: "Lovet fredag", faktura_id: "f-1" });
    // Lagret: skuffen er lukket.
    assert.ok(await vent(() => !document.querySelector(".dialog.skuff")));
  });

test("uten postboks sier siden det før hun trykker; en leser kan ikke"
  + " skrive; brevet vises slik kunden får det", async () => {
  SVAR = { ...SVAR0(), postboks: null,
    fakturaer: [F({ purring_sperret: "ingen_postboks" })] };
  const h = nyHoved();
  visUtestaende(h, ctx());
  assert.ok(await vent(() => !!kort(h, "1042")));
  assert.ok(h.textContent.includes(t("ui.utestaende.ingen_postboks")));
  assert.equal(h.querySelector(".banner a").getAttribute("href"), "#/epost");
  assert.ok(!knappetekster(kort(h, "1042")).includes("Send påminnelse"));
  assert.equal(h.querySelector(".ut-brev").textContent, SVAR.eksempel);

  const l = nyHoved();
  visUtestaende(l, ctx(["decisions:read"]));
  assert.ok(await vent(() => !!kort(l, "1042")));
  assert.equal(kort(l, "1042").querySelectorAll("button").length, 0);
  assert.ok([...l.querySelectorAll("form input, form button, form textarea")]
    .every((x) => x.disabled));
});

test("grunnen til at påminnelsen ikke gikk, står på kortet", () => {
  for (const g of ["ingen_postboks", "tilgang_avvist", "mottaker_avvist",
    "mottaker_uleselig", "smtp_usikker"]) {
    const tekst = purretekst(F({ feil_grunn: g }));
    assert.equal(tekst, t(`ui.utestaende.feil.${g}`));
    assert.notEqual(tekst, `ui.utestaende.feil.${g}`);
  }
  assert.equal(purretekst(F({ feil_grunn: "noe_nytt" })),
    t("ui.utestaende.feil.ukjent"));
  assert.equal(purretekst(F({ status: "betalt" })), "");
});

test("varselet om forfalt faktura går til Utestående", () => {
  assert.deepEqual(ruteFor({ art: "faktura_forfalt",
    ressurs_type: "plikt", ressurs_id: "faktura:f-1" }),
  { rute: "utestaende", side: true });
});
