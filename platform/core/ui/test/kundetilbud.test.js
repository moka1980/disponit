// Tilbud med oppfølging (270) — jsdom + axe.
//
// MUTASJONER SOM DREPER DISSE: regn summen med flyttall, send uten
// e-postadresse, la «Lagre utkast» sende, vis «Send» for en leser, vis
// «Endre» på et sendt tilbud, la den tomme startlinja felle skjemaet.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visKundetilbud, kr, tilOre, tilAntall, linjesum, leggIgjenUtkast }
  from "../static/js/flater/kundetilbud.js";
import { seksjonsfaner } from "../static/js/seksjonsfaner.js";

settI18nForTest(NB, "nb");

const T = (o = {}) => ({ tilbud_id: "t-1", nummer: 1, kunde_navn: "Per Hansen",
  kunde_maske: "p****@kunde.example", tittel: "Nytt bad",
  gyldig_til: "2027-01-15", status: "utkast", sum_ore: 4875000, purre: true,
  purredager: 5, sendt_ts: null, purret_ts: null, feil_grunn: null,
  opprettet: "2026-12-05T08:00:00+00:00", antall_linjer: 2, ...o });
const SVAR0 = () => ({ postboks: "post@akme.example",
  oppsett: { avsender_navn: "Akme Rør AS", signatur: "", purre: true,
    purredager: 5, mva: true },
  prisliste: [
    { vare_id: "v1", navn: "Rørleggertime", enhet: "t", pris_ore: 95000,
      aktiv: true },
    { vare_id: "v2", navn: "Utgått", enhet: "stk", pris_ore: 100,
      aktiv: false }],
  sammendrag: { utkast: 0, venter: 0, vunnet: 0, sum_venter_ore: 0,
    sum_vunnet_ore: 0 },
  tilbud: [] });
let SVAR;
const POSTER = [];
const ok = (d) => ({ ok: true, status: 200, json: async () => d });
globalThis.fetch = async (url, opts = {}) => {
  const sti = String(url).split("?")[0];
  if ((opts.method || "GET") === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti === "/v1/kundetilbud") {
      return ok({ ...SVAR, tilbud_id: "t-ny", ny: true, nummer: 7,
        sum_ore: 1 });
    }
    return ok(SVAR);
  }
  if (sti === "/v1/kundetilbud") return ok(SVAR);
  if (sti === "/v1/kundetilbud/t-1") {
    return ok({ ...T(), innledning: "Takk for befaringen.", linjer: [
      { nr: 1, tekst: "Rørleggerarbeid", enhet: "t", antall: 32.5,
        enhetspris_ore: 95000, sum_ore: 3087500 }] });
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
const ctx = (scopes = ["decisions:read", "bestilling:opprett"]) =>
  ({ sprak: "nb", tenant: "acme", scopes, paaUautorisert() {} });
function nyHoved() {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
}
const knapper = (rot, tekst) => [...rot.querySelectorAll("button")]
  .filter((b) => b.textContent === tekst);
const skriv = (felt, verdi) => {
  felt.value = verdi;
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
};

test("beløp og antall: heltall hele veien, norsk skrivemåte", () => {
  assert.equal(kr(1250000), "12 500,00 kr");
  assert.equal(kr(5), "0,05 kr");
  assert.equal(kr(123456789), "1 234 567,89 kr");
  assert.equal(kr(1.5), "—");
  assert.equal(tilOre("950"), 95000);
  assert.equal(tilOre("950,5"), 95050);
  assert.equal(tilOre("1 250.25"), 125025);
  // 19,99 × 100 er 1998,9999… i flyttall: skal bli 1999, ikke 1998.
  assert.equal(tilOre("19,99"), 1999);
  for (const feil of ["", "abc", "-5", "1,234", "1.2.3"]) {
    assert.equal(tilOre(feil), null, feil);
  }
  assert.equal(tilAntall("2,5"), 2.5);
  assert.equal(tilAntall("0"), null);
  assert.equal(tilAntall("1,234"), null);
  // Linjesummen som basen regner den: 32,5 × 950,00.
  assert.equal(linjesum(32.5, 95000), 3087500);
  assert.equal(linjesum(0.33, 100), 33);
  assert.equal(linjesum(3, 1999), 5997);
});

test("lista: hvert kort viser neste steg, og bare det", async () => {
  SVAR = { ...SVAR0(), sammendrag: { utkast: 2, venter: 2, vunnet: 1,
    sum_venter_ore: 6125000, sum_vunnet_ore: 1850000 }, tilbud: [
    T(), T({ tilbud_id: "t-2", nummer: 2, status: "sendt",
      sendt_ts: "2026-12-03T09:00:00+00:00" }),
    T({ tilbud_id: "t-3", nummer: 3, status: "sendt",
      sendt_ts: "2026-11-26T09:00:00+00:00",
      purret_ts: "2026-12-01T09:00:00+00:00" }),
    T({ tilbud_id: "t-4", nummer: 4, status: "vunnet",
      sendt_ts: "2026-11-20T09:00:00+00:00" }),
    T({ tilbud_id: "t-5", nummer: 5, status: "feilet",
      feil_grunn: "mottaker_avvist" }),
    T({ tilbud_id: "t-6", nummer: 6, status: "sendes" })] };
  const h = nyHoved();
  visKundetilbud(h, ctx());
  assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 6));
  const kort = [...h.querySelectorAll(".vakt-treff")];
  const valg = (k) => [...k.querySelectorAll("button")]
    .map((b) => b.textContent);
  const S = (n) => t(`ui.kundetilbud.${n}`);
  assert.deepEqual(valg(kort[0]), [S("send"), S("endre"), S("slett")]);
  assert.deepEqual(valg(kort[1]), [S("vunnet"), S("tapt")]);
  assert.deepEqual(valg(kort[3]), [S("angre")]);
  assert.deepEqual(valg(kort[4]), [S("send"), S("endre"), S("slett")]);
  // Mens det sendes, er det ingenting å trykke på.
  assert.deepEqual(valg(kort[5]), []);
  assert.ok(kort[5].textContent.includes(S("sendes_tekst")));
  // Et sendt tilbud sier NÅR påminnelsen går — og når den har gått.
  assert.ok(kort[1].textContent.includes(
    S("purres").replace("{dato}", "08.12.2026")), kort[1].textContent);
  assert.ok(kort[2].textContent.includes(
    S("purret").replace("{dato}", "01.12.2026")));
  // 271: har kunden svart, sier kortet det — og lover ingen påminnelse.
  SVAR = { ...SVAR, tilbud: SVAR.tilbud.map((x) => (x.tilbud_id === "t-2"
    ? { ...x, svart: true } : x)) };
  const h2 = nyHoved();
  visKundetilbud(h2, ctx());
  assert.ok(await vent(() => h2.querySelectorAll(".vakt-treff").length === 6));
  const svart = h2.querySelectorAll(".vakt-treff")[1].textContent;
  assert.ok(svart.includes(S("svart")), svart);
  assert.ok(!svart.includes("08.12.2026"), "lovet en påminnelse likevel");
  // Et feilet tilbud sier HVORFOR, i ord.
  assert.ok(kort[4].textContent.includes(S("feil.mottaker_avvist")));
  // Adressen vises bare som maske.
  assert.ok(kort[0].textContent.includes("p****@kunde.example"));
  assert.ok(h.textContent.includes(S("sammendrag")
    .replace("{venter}", "2").replace("{sum_venter}", "61 250,00 kr")
    .replace("{vunnet}", "1").replace("{sum_vunnet}", "18 500,00 kr")));
  assert.ok(h.textContent.includes(S("sendes_fra")
    .replace("{postboks}", "post@akme.example")));
  // NØKKELTALLENE er en tegning av setningen over: tallene står store for
  // øyet, setningen leses for skjermleseren — hvert tall sies én gang.
  const kpi = h.querySelector(".side-kpi");
  assert.equal(kpi.getAttribute("aria-hidden"), "true");
  assert.deepEqual([...kpi.querySelectorAll("strong")].map((n) => n.textContent),
    ["2", "1", "2"]);
  assert.ok(kpi.textContent.includes("61 250,00 kr"));
  assert.ok(kpi.nextElementSibling.classList.contains("sr-only"));
  const brudd = await alvorligeBrudd(h, { fragment: true });
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));

  // «Vunnet» poster statusen for DET tilbudet.
  POSTER.length = 0;
  knapper(kort[1], S("vunnet"))[0].click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/kundetilbud/t-2/status",
    kropp: { status: "vunnet" } });
});

test("en leser ser tilbudene, men kan ikke sende, endre eller skrive",
  async () => {
    SVAR = { ...SVAR0(), tilbud: [T(), T({ tilbud_id: "t-2", nummer: 2,
      status: "sendt", sendt_ts: "2026-12-03T09:00:00+00:00" })] };
    const h = nyHoved();
    visKundetilbud(h, ctx(["decisions:read"]));
    assert.ok(await vent(() => h.querySelectorAll(".vakt-treff").length === 2));
    assert.equal(h.querySelectorAll(".vakt-treff button").length, 0);
    assert.ok([...h.querySelectorAll(
      "form input, form button, form select, form textarea")]
      .every((x) => x.disabled));
  });

test("uten postboks sier siden det FØR hun har skrevet et tilbud",
  async () => {
    SVAR = { ...SVAR0(), postboks: null };
    const h = nyHoved();
    visKundetilbud(h, ctx());
    assert.ok(await vent(() => h.querySelector(".banner")));
    assert.ok(h.querySelector(".banner").textContent.includes(
      t("ui.kundetilbud.ingen_postboks")));
    assert.equal(h.querySelector(".banner a").getAttribute("href"),
      "#/epost");
  });

test("nytt tilbud: plukk fra prislista, se summen, lagre og send",
  async () => {
    POSTER.length = 0;
    SVAR = SVAR0();
    const h = nyHoved();
    const stopp = seksjonsfaner(h);
    visKundetilbud(h, ctx());
    assert.ok(await vent(() => h.querySelector("#kt-navn")));
    // FIRE FANER, og skjulte varer står ikke i plukklista.
    assert.ok(await vent(() => h.querySelectorAll(
      '.seksjonsfaner [role="tab"]').length === 4));
    assert.deepEqual([...h.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .map((f) => f.textContent), ["tilbud", "nytt", "prisliste", "oppsett"]
      .map((n) => t(`ui.kundetilbud.fane.${n}`)));
    assert.deepEqual([...h.querySelectorAll("#kt-vare option")]
      .map((o) => o.value), ["", "v1"]);

    // TOMT SKJEMA sendes ikke, og sier hva som mangler.
    const S = (n) => t(`ui.kundetilbud.${n}`);
    knapper(h, S("lagre_send"))[0].click();
    await vent(() => h.querySelector(".kt-skjema .melding").textContent);
    assert.equal(POSTER.length, 0);
    assert.equal(h.querySelector(".kt-skjema .melding").textContent,
      S("feil.navn"));
    skriv(h.querySelector("#kt-navn"), "Per Hansen");
    knapper(h, S("lagre_send"))[0].click();
    assert.equal(h.querySelector(".kt-skjema .melding").textContent,
      S("feil.epost"));
    assert.equal(POSTER.length, 0, "sendt uten adresse");
    skriv(h.querySelector("#kt-epost"), "per@kunde.example");
    skriv(h.querySelector("#kt-tittel"), "Nytt bad");

    // Skjemaet åpner med ÉN tom linje. Varen hun plukker, tar plassen —
    // den tomme skal ikke bli stående og felle skjemaet.
    assert.equal(h.querySelectorAll(".kt-linje").length, 1);
    const velger = h.querySelector("#kt-vare");
    velger.value = "v1";
    velger.dispatchEvent(new window.Event("change", { bubbles: true }));
    assert.equal(h.querySelectorAll(".kt-linje").length, 1);
    assert.equal(h.querySelector(".kt-tekst").value, "Rørleggertime");
    assert.equal(h.querySelector(".kt-pris").value, "950,00");
    skriv(h.querySelector(".kt-antall"), "32,5");
    assert.equal(h.querySelector(".kt-linjesum").textContent, "30 875,00 kr");
    // En fri linje til, og en hun aldri fyller ut.
    knapper(h, S("linje.ny"))[0].click();
    const l2 = h.querySelectorAll(".kt-linje")[1];
    skriv(l2.querySelector(".kt-tekst"), "Servant");
    skriv(l2.querySelector(".kt-pris"), "17875");
    knapper(h, S("linje.ny"))[0].click();
    assert.equal(h.querySelectorAll(".kt-linje").length, 3);
    assert.equal(h.querySelector(".kt-sum").textContent, S("sum_mva")
      .replace("{sum}", "48 750,00 kr").replace("{total}", "60 937,50 kr"));
    const brudd = await alvorligeBrudd(h, { fragment: true });
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    // «LAGRE UTKAST» sender ikke.
    knapper(h, S("lagre"))[0].click();
    assert.ok(await vent(() => POSTER.length === 1));
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(POSTER.length, 1, "«Lagre utkast» sendte tilbudet");
    assert.deepEqual(POSTER[0], { sti: "/v1/kundetilbud", kropp: {
      kunde_navn: "Per Hansen", kunde_epost: "per@kunde.example",
      tittel: "Nytt bad", innledning: "",
      gyldig_til: h.querySelector("#kt-gyldig").value || POSTER[0].kropp
        .gyldig_til,
      linjer: [
        { tekst: "Rørleggertime", enhet: "t", antall: 32.5,
          enhetspris_ore: 95000 },
        { tekst: "Servant", enhet: "stk", antall: 1,
          enhetspris_ore: 1787500 }],
      purre: true } });
    assert.match(POSTER[0].kropp.gyldig_til, /^\d{4}-\d{2}-\d{2}$/);
    stopp?.();
  });

test("«Lagre og send» lagrer FØRST og sender det som ble lagret",
  async () => {
    POSTER.length = 0;
    SVAR = SVAR0();
    const h = nyHoved();
    visKundetilbud(h, ctx());
    assert.ok(await vent(() => h.querySelector("#kt-navn")));
    skriv(h.querySelector("#kt-navn"), "Kari");
    skriv(h.querySelector("#kt-epost"), "kari@kunde.example");
    skriv(h.querySelector("#kt-tittel"), "Utekran");
    skriv(h.querySelector(".kt-tekst"), "Utekran montert");
    skriv(h.querySelector(".kt-pris"), "2400");
    knapper(h, t("ui.kundetilbud.lagre_send"))[0].click();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.deepEqual(POSTER.map((p) => p.sti),
      ["/v1/kundetilbud", "/v1/kundetilbud/t-ny/send"]);
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.kundetilbud.lagt_i_ko"))));
  });

test("«Endre» henter utkastet inn i skjemaet, uten å kreve adressen på nytt",
  async () => {
    POSTER.length = 0;
    SVAR = { ...SVAR0(), tilbud: [T()] };
    const h = nyHoved();
    visKundetilbud(h, ctx());
    assert.ok(await vent(() => h.querySelector(".vakt-treff")));
    knapper(h, t("ui.kundetilbud.endre"))[0].click();
    assert.ok(await vent(() => document.querySelector("#kt-navn")?.value
      === "Per Hansen"));
    assert.equal(document.querySelector("#kt-epost").value, "");
    assert.equal(document.querySelector("#kt-epost").placeholder,
      "p****@kunde.example");
    assert.equal(document.querySelector("#kt-innledning").value,
      "Takk for befaringen.");
    assert.equal(document.querySelector(".dialog.skuff .kt-antall").value, "32,5");
    assert.equal(document.querySelector(".dialog.skuff .kt-pris").value, "950,00");
    // Skjemaet står i skuffen til høyre (28/12).
    knapper(document.querySelector(".dialog.skuff"),
      t("ui.kundetilbud.lagre"))[0].click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.equal(POSTER[0].kropp.tilbud_id, "t-1");
    assert.ok(!("kunde_epost" in POSTER[0].kropp),
      "adressen ble sendt tom i stedet for utelatt");
  });

test("fra en henvendelse: navnet og emnet er fylt inn, og skjemaet står fram",
  async () => {
    SVAR = { ...SVAR0(), tilbud: [T()] };
    leggIgjenUtkast({ kunde_navn: "Ola Berg", tittel: "Tett sluk" });
    const h = nyHoved();
    const stopp = seksjonsfaner(h);
    visKundetilbud(h, ctx());
    assert.ok(await vent(() => h.querySelector("#kt-navn")?.value
      === "Ola Berg"));
    assert.equal(h.querySelector("#kt-tittel").value, "Tett sluk");
    assert.ok(await vent(() => [...h.querySelectorAll(
      '.seksjonsfaner [role="tab"]')].find((f) => f.getAttribute(
      "aria-selected") === "true")?.textContent
      === t("ui.kundetilbud.fane.nytt")), "skjemaet sto ikke fram");
    // Utkastet brukes ÉN gang: neste besøk åpner tomt, på lista.
    const h2 = nyHoved();
    visKundetilbud(h2, ctx());
    assert.ok(await vent(() => h2.querySelector("#kt-navn")));
    assert.equal(h2.querySelector("#kt-navn").value, "");
    stopp?.();
  });

test("prislista og innstillingene lagres med øre og hele tall", async () => {
  POSTER.length = 0;
  SVAR = SVAR0();
  const h = nyHoved();
  visKundetilbud(h, ctx());
  assert.ok(await vent(() => h.querySelector("#kt-ny-navn")));
  const S = (n) => t(`ui.kundetilbud.${n}`);
  // Uten pris: ingen lagring, og feltet får fokus.
  skriv(h.querySelector("#kt-ny-navn"), "Servicebil");
  knapper(h, S("vare.legg_til"))[0].click();
  assert.equal(POSTER.length, 0);
  skriv(h.querySelector("#kt-ny-pris"), "650,50");
  knapper(h, S("vare.legg_til"))[0].click();
  assert.ok(await vent(() => POSTER.length === 1));
  assert.deepEqual(POSTER[0], { sti: "/v1/kundetilbud/prisliste", kropp: {
    navn: "Servicebil", enhet: "stk", pris_ore: 65050, aktiv: true } });
  // «Skjul» tar varen ut av plukklista uten å slette den.
  knapper(h, S("vare.skjul"))[0].click();
  assert.ok(await vent(() => POSTER.length === 2));
  assert.deepEqual(POSTER[1].kropp, { vare_id: "v1", navn: "Rørleggertime",
    enhet: "t", pris_ore: 95000, aktiv: false });

  // INNSTILLINGENE.
  assert.ok(await vent(() => h.querySelector("#kt-o-dager")));
  skriv(h.querySelector("#kt-o-dager"), "40");
  knapper(h, S("oppsett.lagre"))[0].click();
  assert.equal(POSTER.length, 2, "40 dager ble sendt");
  skriv(h.querySelector("#kt-o-dager"), "7");
  h.querySelector("#kt-o-mva").checked = false;
  knapper(h, S("oppsett.lagre"))[0].click();
  assert.ok(await vent(() => POSTER.length === 3));
  assert.deepEqual(POSTER[2], { sti: "/v1/kundetilbud/oppsett", kropp: {
    avsender_navn: "Akme Rør AS", signatur: "", purre: true, purredager: 7,
    mva: false } });
});

test("serveren sier nei: meldingen STÅR på skjermen etter at lista er"
  + " tegnet på nytt", async () => {
  // Målt 25/12: feilen ble satt på kvitteringslinja og visket ut av
  // tegningen i samme øyeblikk — hun trykket «Send» og så ingenting.
  SVAR = { ...SVAR0(), tilbud: [T()] };
  const opprinnelig = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    if ((opts.method || "GET") === "POST") {
      return { ok: false, status: 409,
        json: async () => ({ feil: "kundetilbud_ulovlig_tilstand" }) };
    }
    return opprinnelig(url, opts);
  };
  try {
    const h = nyHoved();
    visKundetilbud(h, ctx());
    assert.ok(await vent(() => knapper(h, "Send").length === 1));
    knapper(h, "Send")[0].click();
    assert.ok(await vent(() => h.textContent.includes(
      t("ui.kundetilbud.feil.tilstand"))));
    // …og knappen er tilbake, så hun kan prøve igjen.
    assert.equal(knapper(h, "Send")[0].disabled, false);
  } finally {
    globalThis.fetch = opprinnelig;
  }
});
