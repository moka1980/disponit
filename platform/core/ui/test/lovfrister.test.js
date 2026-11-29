// Lovpålagte frister (237): kundens flate og plattformeierens katalog
// (jsdom + axe).
//
// MUTASJONER SOM DREPER DENNE: la oppslaget ikke fylle valgene (kunden
// må gjette organisasjonsformen), send «levert» uten kvittering, vis
// katalogen for en som ikke er plattformeier.
import { test } from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visLovfrister, statusTekst, varsellinje, ansvarskort,
         visFristrapport, filTilB64, MAKS_VEDLEGG, varselkort, lastOppFil,
         DELSTORRELSE, firmakort } from "../static/js/flater/lovfrister.js";
import { pliktkatalogseksjon, oppstartseksjon, snartTom, sisteFrist }
  from "../static/js/flater/admin.js";
import { fristkort } from "../static/js/flater/oversikt.js";

settI18nForTest(NB, "nb");

const F = (n, tittel, periode, frist, status = "apen") => ({
  nokkel: n, tittel, periode, frist, myndighet: "skatteetaten",
  hjemmel: "Skatteforvaltningsforskriften § 8-3-10",
  kilde_url: "https://www.skatteetaten.no/", plikt_id: `${n}-${frist}`,
  registrert: true, status, dogn_til_frist: null, kvittering_ref: null });

let SVAR;
let EIER = true;
const POSTER = [];
globalThis.fetch = async (url, opts = {}) => {
  const sti = url.split("?")[0];
  const ok = (d) => ({ ok: true, status: 200, json: async () => d });
  if (opts.method === "POST") {
    const kropp = JSON.parse(opts.body);
    POSTER.push({ sti, kropp });
    if (sti === "/v1/lovfrister/oppslag") {
      return ok({ forslag: { orgnummer: kropp.orgnummer, navn: "AKME AS",
        orgform: "AS", mva: true, ansatte: false } });
    }
    if (sti === "/v1/lovfrister") {
      SVAR = { ...SVAR, profil: { ...kropp, oppdatert: "2026-11-27" },
               frister: [F("mva_termin", "MVA-melding", "1. termin 2099",
                           "2099-04-12")], nye_i_katalogen: 0, nye: 1 };
      return ok(SVAR);
    }
    if (sti.startsWith("/v1/plattform/pliktkatalog")) {
      return ok({ maler: [{ nokkel: "mva_termin", tittel: "MVA-melding",
        myndighet: "skatteetaten", hjemmel: "h", kilde_url: "https://x.no/",
        orgformer: [], krever_mva: true, krever_ansatte: false, aktiv: true,
        frister: [{ periode: kropp.periode || "x", frist: kropp.frist }] }] });
    }
    return ok({ ok: true });
  }
  if (sti === "/v1/lovfrister") return ok(SVAR);
  if (sti === "/v1/plattform/meg") return ok({ eier: EIER });
  if (sti === "/v1/plattform/pliktkatalog") {
    return ok({ myndigheter: ["skatteetaten", "brreg"], maler: [{
      nokkel: "mva_termin", tittel: "MVA-melding", myndighet: "skatteetaten",
      hjemmel: "Skatteforvaltningsforskriften § 8-3-10",
      kilde_url: "https://x.no/", orgformer: [], krever_mva: true,
      krever_ansatte: false, aktiv: true,
      frister: [{ periode: "1. termin 2027", frist: "2027-04-12" }] }] });
  }
  return { ok: false, status: 404, json: async () => ({ feil: "x" }) };
};

async function vent(pred, n = 200) {
  for (let i = 0; i < n; i++) {
    if (pred()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return pred();
}
const ctx = { sprak: "nb", scopes: ["decisions:read", "bestilling:opprett",
  "frist:read", "frist:lever"],
  tenant: "akme", paaUautorisert: () => {} };
const nyHoved = () => {
  const m = document.createElement("main");
  nyttBrett().append(m);
  return m;
};

test("Frister: statusen er ord, og forfalt er forfalt", () => {
  const idag = new Date(2026, 10, 27);
  assert.equal(statusTekst(F("a", "A", "p", "2026-11-20"), idag)[0],
               t("ui.lovfrister.status.forfalt").replace("{n}", "7"));
  assert.equal(statusTekst(F("a", "A", "p", "2026-11-27"), idag)[0],
               t("ui.lovfrister.status.i_dag"));
  assert.equal(statusTekst(F("a", "A", "p", "2026-12-07", "lukket"), idag)[0],
               t("ui.lovfrister.status.levert"));
});

test("Frister: første gang — org.nr., oppslag fyller valgene, ett trykk lager",
  async () => {
    SVAR = { profil: null, frister: [], nye_i_katalogen: 0,
             orgnummer_firma: "923609016" };
    POSTER.length = 0;
    const m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector("#lf-orgnr")));
    assert.equal(m.querySelector("#lf-orgnr").value, "923609016",
      "firmaets eget org.nr. er forhåndsutfylt");
    // OPPSLAGET GÅR AV SEG SELV når org.nr. er kjent: hun trykker ikke
    // «Hent» for å bekrefte et nummer som alt står der.
    assert.ok(await vent(() => m.querySelector("#lf-mva").checked),
      "oppslaget gikk ikke av seg selv");
    assert.equal(POSTER.filter((p) => p.sti === "/v1/lovfrister/oppslag")
      .length, 1);
    assert.equal(m.querySelector("#lf-orgform").value, "as");
    assert.equal(m.querySelector("#lf-ansatte").checked, false);
    m.querySelector("form").requestSubmit();
    assert.ok(await vent(() => POSTER.some((p) => p.sti === "/v1/lovfrister")));
    assert.deepEqual(POSTER.find((p) => p.sti === "/v1/lovfrister").kropp, {
      orgnummer: "923609016", orgform: "AS", mva: true, ansatte: false,
      kilde: "brreg", naeringskode: null, naering_navn: null,
      oppstart: false });
    assert.ok(await vent(() => m.querySelector(".lf-rad")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Frister: «Marker som levert» krever kvittering og går til M-21",
  async () => {
    SVAR = { profil: { orgform: "AS", mva: true, ansatte: true,
                       kilde: "brreg", orgnummer: "923609016" },
             frister: [F("mva_termin", "MVA-melding", "1. termin 2099",
                         "2099-04-12")],
             nye_i_katalogen: 0, orgnummer_firma: "923609016" };
    POSTER.length = 0;
    const m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector(".lf-rad")));
    const knapp = [...m.querySelectorAll(".lf-rad button")]
      .find((b) => b.textContent === t("ui.lovfrister.levert"));
    knapp.click();
    const lagre = [...m.querySelectorAll(".lf-rad button")]
      .find((b) => b.textContent === t("ui.lovfrister.lagre_levert"));
    lagre.click();
    assert.equal(POSTER.length, 0, "levert uten kvittering ble sendt");
    m.querySelector(".lf-rad input").value = "AR123456";
    lagre.click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.equal(POSTER[0].sti, "/v1/lovfrister/levert");
    assert.deepEqual(POSTER[0].kropp, { plikt_id: "mva_termin-2099-04-12",
      kvittering_ref: "AR123456" });
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Pliktkatalog: skjult for andre, og eieren legger til en frist",
  async () => {
    EIER = false;
    const skjult = pliktkatalogseksjon(ctx);
    await vent(() => false, 20);
    assert.equal(skjult.hidden, true);
    EIER = true;
    POSTER.length = 0;
    const m = nyHoved();
    const s = pliktkatalogseksjon(ctx);
    m.append(s);
    assert.ok(await vent(() => !s.hidden && s.querySelector(".pk-mal")));
    s.querySelector("#pk-mva_termin-dato").value = "2028-04-10";
    s.querySelector("#pk-mva_termin-periode").value = "1. termin 2028";
    s.querySelector(".pk-mal form").requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/plattform/pliktkatalog/frist",
      kropp: { nokkel: "mva_termin", periode: "1. termin 2028",
               frist: "2028-04-10" } });
    assert.ok(await vent(() => s.textContent.includes("10.04.2028")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

test("Oversikt: fristkortet viser neste frist, eller veien til oppsettet",
  async () => {
    SVAR = { profil: null, frister: [], nye_i_katalogen: 0 };
    let m = nyHoved();
    let k = fristkort(m, ctx);
    m.append(k);
    assert.ok(await vent(() => k.querySelector("a")));
    assert.equal(k.querySelector("a").getAttribute("href"), "#/lovfrister");
    assert.ok(k.textContent.includes(t("ui.dashbord.frist.start")));

    SVAR = { profil: { orgform: "AS", mva: true, ansatte: false },
             frister: [F("a_melding", "A-melding", "Gammel", "2020-01-05"),
                       F("mva_termin", "MVA-melding", "1. termin 2099",
                         "2099-04-12")], nye_i_katalogen: 0 };
    m = nyHoved();
    k = fristkort(m, ctx);
    m.append(k);
    assert.ok(await vent(() => k.textContent.includes("12.04.2099")));
    assert.ok(k.textContent.includes("MVA-melding"));
    assert.ok(k.textContent.includes(
      t("ui.dashbord.frist.forfalt").replace("{n}", "1")),
      "en forfalt frist skal stå med ord");
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  });

// 239: egne frister og kalenderlenken.
test("Frister: egen frist legges til på én linje, og kan fjernes", async () => {
  SVAR = { profil: null, frister: [], nye_i_katalogen: 0,
           kalender: { aktiv: false, opprettet: null } };
  POSTER.length = 0;
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    const sti = url.split("?")[0];
    if (opts.method === "POST" && sti === "/v1/lovfrister/egen") {
      const kropp = JSON.parse(opts.body);
      POSTER.push({ sti, kropp });
      SVAR = { ...SVAR, frister: [{ ...F("egen", kropp.tittel, null,
        kropp.frist), egen: true, hjemmel: null, kilde_url: null,
        gjentakelse: kropp.gjentakelse }] };
      return { ok: true, status: 200, json: async () => SVAR };
    }
    return orig(url, opts);
  };
  try {
    const m = nyHoved();
    visLovfrister(m, ctx);
    // UTEN PROFIL virker egne frister likevel.
    const ny = await (async () => {
      await vent(() => [...m.querySelectorAll("button")]
        .some((b) => b.textContent === t("ui.lovfrister.egen_ny")));
      return [...m.querySelectorAll("button")]
        .find((b) => b.textContent === t("ui.lovfrister.egen_ny"));
    })();
    ny.click();
    assert.equal(ny.getAttribute("aria-expanded"), "true");
    m.querySelector("#lf-egen-dato").value = "2099-03-01";
    m.querySelector("#lf-egen-tittel").value = "Leieavtale – forny";
    m.querySelector("#lf-egen-gjentakelse").value = "aarlig";
    m.querySelector("form.lf-egen").requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { tittel: "Leieavtale – forny",
      frist: "2099-03-01", gjentakelse: "aarlig" });
    assert.ok(await vent(() => m.querySelector(".lf-rad")));
    const rad = m.querySelector(".lf-rad");
    assert.ok(rad.textContent.includes(t("ui.lovfrister.egen")));
    assert.ok(rad.textContent.includes(t("ui.lovfrister.gjentakelse.aarlig")));
    assert.equal(rad.querySelector("a"), null, "en egen frist har ingen kilde");
    const fjern = [...rad.querySelectorAll("button")]
      .find((b) => b.textContent === t("ui.lovfrister.fjern"));
    fjern.click();
    assert.ok(await vent(() => POSTER.some((p) =>
      p.sti === "/v1/plikt/egen-2099-03-01/bortfall")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  } finally { globalThis.fetch = orig; }
});

test("Frister: kalenderlenken vises én gang, og kan slås av", async () => {
  const profil = { orgform: "AS", mva: true, ansatte: true, kilde: "brreg" };
  SVAR = { profil, frister: [], nye_i_katalogen: 0,
           kalender: { aktiv: false, opprettet: null } };
  POSTER.length = 0;
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    const sti = url.split("?")[0];
    const ok = (d) => ({ ok: true, status: 200, json: async () => d });
    if (opts.method === "POST" && sti === "/v1/lovfrister/kalender") {
      POSTER.push({ sti });
      SVAR = { ...SVAR, kalender: { aktiv: true,
        opprettet: "2026-11-28T10:00:00+00:00" } };
      return ok({ ...SVAR, sti: "/kalender/hemmeligtoken1234567890.ics" });
    }
    if (opts.method === "POST" && sti === "/v1/lovfrister/kalender/slett") {
      POSTER.push({ sti });
      SVAR = { ...SVAR, kalender: { aktiv: false, opprettet: null } };
      return ok(SVAR);
    }
    return orig(url, opts);
  };
  const knapp = (m, nokkel) => [...m.querySelectorAll("button")]
    .find((b) => b.textContent === t(nokkel));
  try {
    let m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => knapp(m, "ui.lovfrister.kal.lag")));
    knapp(m, "ui.lovfrister.kal.lag").click();
    assert.ok(await vent(() => m.querySelector("#lf-kal-url")));
    assert.ok(m.querySelector("#lf-kal-url").value
      .endsWith("/kalender/hemmeligtoken1234567890.ics"));
    assert.ok(m.querySelector('a[href^="webcal://"]'), "ingen abonner-lenke");
    // NETTKALENDERNE har sin egen adresse — `webcal:` alene ga eieren
    // «velg et program» (28/11). Lenken bæres med, riktig kodet.
    const google = m.querySelector('a[href^="https://calendar.google.com/"]');
    assert.ok(google, "ingen Google Kalender-knapp");
    assert.match(new URL(google.href).searchParams.get("cid"),
      /^webcal:\/\/[^/]*\/kalender\/hemmeligtoken1234567890\.ics$/);
    assert.equal(google.target, "_blank");
    assert.match(google.rel, /noopener/);
    for (const domene of ["outlook.office.com", "outlook.live.com"]) {
      const o = m.querySelector(`a[href^="https://${domene}/"]`);
      assert.ok(o, `ingen knapp for ${domene}`);
      assert.match(new URL(o.href).searchParams.get("url"),
        /^https:\/\/[^/]*\/kalender\/hemmeligtoken1234567890\.ics$/);
    }
    assert.ok(m.textContent.includes(t("ui.lovfrister.kal.advarsel")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));

    // NESTE BESØK: lenken er på, men vises ikke igjen (bare hashen finnes).
    m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => knapp(m, "ui.lovfrister.kal.av")));
    assert.equal(m.querySelector("#lf-kal-url"), null);
    assert.ok(m.textContent.includes("28.11.2026"));
    knapp(m, "ui.lovfrister.kal.av").click();
    assert.ok(await vent(() => knapp(m, "ui.lovfrister.kal.lag")));
    assert.deepEqual(POSTER.map((p) => p.sti), ["/v1/lovfrister/kalender",
      "/v1/lovfrister/kalender/slett"]);
  } finally { globalThis.fetch = orig; }
});

// 240: «Slik gjør du det».
//
// MUTASJONER SOM DREPER DISSE: vis panelet åpent fra start, vis knappen
// også på egne og leverte frister, send skjemaet med ni steg, send en
// lenketekst uten adresse.
test("Frister: «Slik gjør du det» åpner stegene og lenken til skjemaet",
  async () => {
    SVAR = { profil: { orgform: "AS", mva: true, ansatte: true, kilde: "brreg" },
      nye_i_katalogen: 0, kalender: { aktiv: false, opprettet: null },
      frister: [
        F("a_melding", "A-melding", "November 2099", "2099-12-07"),
        F("a_melding", "A-melding", "Oktober 2099", "2099-11-05", "lukket"),
        F("mva_termin", "MVA-melding", "1. termin 2099", "2099-04-12"),
        { nokkel: "egen", tittel: "Leieavtale", periode: null,
          frist: "2099-12-31", hjemmel: null, kilde_url: null, plikt_id: "e1",
          registrert: true, egen: true, gjentakelse: "engang", status: "apen" }],
      veiledning: { a_melding: { steg: ["Kjør lønn.", "Send a-meldingen."],
        skjema_navn: "Skatteetaten: a-meldingen",
        skjema_url: "https://www.skatteetaten.no/a" } } };
    const m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector(".lf-rad")));
    // Vis også «resten av året», så alle fire radene er tegnet.
    const knapper = () => [...m.querySelectorAll(".lf-slikknapp")];
    assert.equal(knapper().length, 1,
      "bare den åpne a-meldingen: ikke den leverte, ikke MVA uten "
      + "veiledning, ikke den egne fristen");
    const [knapp] = knapper();
    const panel = m.querySelector(`#${knapp.getAttribute("aria-controls")}`);
    assert.equal(panel.hidden, true);
    assert.equal(knapp.getAttribute("aria-expanded"), "false");
    knapp.click();
    assert.equal(panel.hidden, false);
    assert.equal(knapp.getAttribute("aria-expanded"), "true");
    assert.deepEqual([...panel.querySelectorAll("ol > li")]
      .map((x) => x.textContent), ["Kjør lønn.", "Send a-meldingen."]);
    const lenke = panel.querySelector("a");
    assert.equal(lenke.textContent, "Skatteetaten: a-meldingen");
    assert.equal(lenke.getAttribute("href"), "https://www.skatteetaten.no/a");
    assert.match(lenke.rel, /noopener/);
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    knapp.click();
    assert.equal(panel.hidden, true);
  });

test("Pliktkatalog: eieren skriver stegene, og grensene sies ved feltet",
  async () => {
    EIER = true;
    POSTER.length = 0;
    const m = nyHoved();
    const s = pliktkatalogseksjon(ctx);
    m.append(s);
    assert.ok(await vent(() => !s.hidden && s.querySelector(".pk-slik button")));
    assert.equal(s.querySelector(".pk-slik button").textContent,
      t("ui.pliktkatalog.slik.legg_til"));
    s.querySelector(".pk-slik button").click();
    const steg = s.querySelector("#pk-mva_termin-steg");
    const navn = s.querySelector("#pk-mva_termin-skjemanavn");
    const url = s.querySelector("#pk-mva_termin-skjemaurl");
    const skjema = s.querySelector(".pk-slik form");
    steg.value = Array.from({ length: 9 }, (_, i) => `Steg ${i + 1}`).join("\n");
    skjema.requestSubmit();
    assert.equal(POSTER.length, 0, "ni steg skal ikke sendes");
    assert.equal(s.querySelector(".melding").textContent,
      t("ui.pliktkatalog.slik.feil.steg"));
    steg.value = "  Gjør ferdig bokføringen.  \n\nSend meldingen.";
    navn.value = "Skatteetaten";
    skjema.requestSubmit();
    assert.equal(POSTER.length, 0, "lenketekst uten adresse skal ikke sendes");
    assert.equal(s.querySelector(".melding").textContent,
      t("ui.pliktkatalog.slik.feil.skjema"));
    url.value = "https://www.skatteetaten.no/mva";
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    skjema.requestSubmit();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], {
      sti: "/v1/plattform/pliktkatalog/veiledning",
      kropp: { nokkel: "mva_termin",
        steg: ["Gjør ferdig bokføringen.", "Send meldingen."],
        skjema_navn: "Skatteetaten",
        skjema_url: "https://www.skatteetaten.no/mva" } });
  });

// 241: hvem får varslene?
//
// MUTASJONER SOM DREPER DISSE: vis knappen også når alle er innloggerens,
// utelat advarselen når eieren har sluttet, vis bruker-id i stedet for navn.
test("Frister: varslene sier hvem som får dem, og kan sendes til meg",
  async () => {
    const mine = varsellinje({ varsler: { uten_mottaker: 0, mottakere: [
      { navn: "Meg", aktiv: true, meg: true, antall: 3 }] } }, ctx, () => {});
    assert.equal(mine.textContent, t("ui.lovfrister.varsel_tekst"));
    assert.equal(mine.querySelector("button"), null);
    assert.equal(varsellinje({}, ctx, () => {}).textContent,
      t("ui.lovfrister.varsel_tekst"));

    const kollega = varsellinje({ varsler: { uten_mottaker: 0, mottakere: [
      { navn: "Kari Kollega", aktiv: true, meg: false, antall: 3 }] } },
      ctx, () => {});
    assert.ok(kollega.textContent.includes("Kari Kollega"));
    assert.equal(kollega.querySelector(".merke"), null);
    assert.equal(kollega.querySelector("button").textContent,
      t("ui.lovfrister.varsler.overta"));

    POSTER.length = 0;
    let etterSvar = null;
    const sluttet = varsellinje({ varsler: { uten_mottaker: 4, mottakere: [
      { navn: null, aktiv: false, meg: false, antall: 4 }] } },
      ctx, (svar, k) => { etterSvar = k; });
    const m = nyHoved();
    m.append(sluttet);
    assert.equal(sluttet.querySelector(".merke").textContent,
      t("ui.lovfrister.varsler.merke"));
    assert.ok(sluttet.textContent.includes(t("ui.lovfrister.varsler.kollega")));
    assert.ok(sluttet.textContent.includes("4"));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    sluttet.querySelector("button").click();
    assert.ok(await vent(() => etterSvar !== null));
    assert.deepEqual(POSTER.map((p) => p.sti), ["/v1/lovfrister/overta"]);
    assert.equal(etterSvar, t("ui.lovfrister.varsler.overtatt"));
  });

// 242: bransjen.
//
// MUTASJONER SOM DREPER DISSE: send skjemaet uten næringskoden fra
// oppslaget, vis «Hent bransjen» også når koden er kjent, send en
// næringskode som «bygg».
test("Frister: bransjen hentes med ett trykk når den mangler", async () => {
  SVAR = { profil: { orgnummer: "923609016", orgform: "AS", mva: true,
    ansatte: false, kilde: "brreg", naeringskode: null, naering_navn: null },
    frister: [], nye_i_katalogen: 0,
    kalender: { aktiv: false, opprettet: null } };
  POSTER.length = 0;
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    const sti = url.split("?")[0];
    if (opts.method === "POST" && sti === "/v1/lovfrister/oppslag") {
      POSTER.push({ sti, kropp: JSON.parse(opts.body) });
      return { ok: true, status: 200, json: async () => ({ forslag: {
        orgnummer: "923609016", navn: "AKME AS", orgform: "AS", mva: true,
        ansatte: false, naeringskode: "43.210",
        naering_navn: "Elektrisk installasjonsarbeid" } }) };
    }
    return orig(url, opts);
  };
  try {
    const m = nyHoved();
    visLovfrister(m, ctx);
    const knapp = () => [...m.querySelectorAll("button")]
      .find((b) => b.textContent === t("ui.lovfrister.bransje_hent"));
    assert.ok(await vent(() => knapp()));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    knapp().click();
    assert.ok(await vent(() => POSTER.length === 2));
    assert.equal(POSTER[1].sti, "/v1/lovfrister");
    assert.equal(POSTER[1].kropp.naeringskode, "43.210");
    assert.equal(POSTER[1].kropp.naering_navn, "Elektrisk installasjonsarbeid");
    assert.equal(POSTER[1].kropp.orgform, "AS");
    // Med kjent bransje: brikken står der, og knappen er borte.
    assert.ok(await vent(() => m.textContent.includes("43.210")));
    assert.equal(knapp(), undefined);
  } finally { globalThis.fetch = orig; }
});

// Eier 29/11: «jeg har ennå ikke org nr». Bransjen VELGES — uten oppslag.
// MUTASJONER SOM DREPER DENNE: krev org.nr. for å lagre, send valget uten
// navnet, la Enhetsregisterets kode forsvinne når den ikke står i listen.
test("Frister: bransjen velges fra en liste, uten org.nr.", async () => {
  SVAR = { profil: null, frister: [], nye_i_katalogen: 0 };
  POSTER.length = 0;
  const m = nyHoved();
  visLovfrister(m, ctx);
  assert.ok(await vent(() => m.querySelector("#lf-naering")));
  const valg = m.querySelector("#lf-naering");
  assert.equal(valg.tagName, "SELECT");
  assert.equal(valg.value, "");
  valg.value = "56";
  valg.dispatchEvent(new window.Event("change"));
  m.querySelector("form.lf-oppsett").requestSubmit();
  assert.ok(await vent(() => POSTER.some((p) => p.sti === "/v1/lovfrister")));
  const kropp = POSTER.find((p) => p.sti === "/v1/lovfrister").kropp;
  assert.equal(kropp.orgnummer, null);
  assert.equal(kropp.naeringskode, "56");
  assert.equal(kropp.naering_navn, t("ui.lovfrister.bransjevalg.56"));
  // Hver bransje i listen har et navn, og koden er en gyldig næringskode.
  for (const o of [...valg.options].slice(1)) {
    assert.match(o.value, /^[0-9]{2}(\.[0-9]{1,3})?$/);
    assert.ok(!o.textContent.startsWith("ui."), o.value);
  }
});

test("Frister: registerets kode står som eget valg når den ikke er i listen",
  async () => {
    SVAR = { profil: { orgnummer: "923609016", orgform: "AS", mva: true,
      ansatte: false, kilde: "brreg", naeringskode: "43.210",
      naering_navn: "Elektrisk installasjonsarbeid" }, frister: [],
      nye_i_katalogen: 0, kalender: { aktiv: false, opprettet: null } };
    const m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector("#lf-profil-endre")));
    m.querySelector("#lf-profil-endre").click();
    const valg = m.querySelector("#lf-naering");
    assert.equal(valg.value, "43.210");
    assert.ok(valg.options[valg.selectedIndex].textContent
      .includes("Elektrisk installasjonsarbeid"));
  });

// 244: hvem gjør hva.
//
// MUTASJONER SOM DREPER DISSE: vis fordelingen åpen fra start, send
// plikt_id for en katalogfrist (bare dagens frist flyttes), vis en
// velger når hun er alene i firmaet.
test("Frister: «Hvem gjør hva» fordeler per plikt og per egen frist",
  async () => {
    const frister = [
      { ...F("a_melding", "A-melding", "Nov 2099", "2099-12-07"), eier: "u1" },
      { ...F("a_melding", "A-melding", "Des 2099", "2100-01-05"), eier: "u1" },
      { ...F("mva_termin", "MVA-melding", "1. termin", "2099-04-12"), eier: "u2",
        eier_navn: "Kari Kollega" },
      { nokkel: "egen", tittel: "Leieavtale", periode: null,
        frist: "2099-12-31", hjemmel: null, kilde_url: null, plikt_id: "e1",
        registrert: true, egen: true, gjentakelse: "engang", status: "apen",
        eier: "u1" }];
    const d = { frister, meg: "u1", ansvar: { mva_termin: "u2" },
      medlemmer: [{ bruker_id: "u1", navn: "Ola Eier" },
                  { bruker_id: "u2", navn: "Kari Kollega" }] };
    assert.equal(ansvarskort({ ...d, frister: [] }, ctx, () => {}), null);
    const alene = ansvarskort({ ...d, medlemmer: [d.medlemmer[0]] }, ctx,
      () => {});
    assert.equal(alene.querySelector("select"), null);
    assert.equal(alene.querySelector("a").getAttribute("href"),
      "?visning=kundeadmin");

    POSTER.length = 0;
    let kvitt = null;
    const kort = ansvarskort(d, ctx, (svar, k) => { kvitt = k; });
    const m = nyHoved();
    m.append(kort);
    const liste = kort.querySelector(".lf-ansvar");
    assert.equal(liste.hidden, true);
    kort.querySelector("button").click();
    assert.equal(liste.hidden, false);
    const valg = [...kort.querySelectorAll("select")];
    assert.equal(valg.length, 3, "én linje per plikt, ikke én per frist");
    assert.deepEqual(valg.map((v) => v.value), ["u1", "u2", "u1"]);
    assert.ok(valg[0].options[0].textContent.includes(
      t("ui.lovfrister.ansvar.meg")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    valg[0].value = "u2";
    valg[0].dispatchEvent(new window.Event("change"));
    assert.ok(await vent(() => kvitt !== null));
    valg[2].value = "u2";
    valg[2].dispatchEvent(new window.Event("change"));
    assert.ok(await vent(() => POSTER.length === 2));
    assert.deepEqual(POSTER, [
      { sti: "/v1/lovfrister/ansvar",
        kropp: { nokkel: "a_melding", bruker_id: "u2" } },
      { sti: "/v1/lovfrister/ansvar",
        kropp: { plikt_id: "e1", bruker_id: "u2" } }]);
  });

test("Frister: raden sier hvem som har fristen, og hvem som leverte",
  async () => {
    SVAR = { profil: { orgform: "AS", mva: true, ansatte: true, kilde: "brreg",
      naeringskode: "43.210" }, nye_i_katalogen: 0, meg: "u1",
      kalender: { aktiv: false, opprettet: null },
      medlemmer: [{ bruker_id: "u1", navn: "Ola Eier" }],
      frister: [
        { ...F("a_melding", "A-melding", "Nov 2099", "2099-12-07"), eier: "u1" },
        { ...F("mva_termin", "MVA-melding", "1. termin", "2099-04-12"),
          eier: "u2", eier_navn: "Kari Kollega" },
        { ...F("arsregnskap", "Årsregnskap", "2098", "2099-07-31", "lukket"),
          eier: "u2", levert_av: "Kari Kollega" }] };
    const m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelectorAll(".lf-rad").length >= 2));
    const tekst = (n) => [...m.querySelectorAll(".lf-rad")]
      .find((r) => r.textContent.includes(n)).textContent;
    assert.ok(tekst("MVA-melding").includes(
      t("ui.lovfrister.ansvarlig").replace("{navn}", "Kari Kollega")));
    assert.ok(!tekst("A-melding").includes("Ansvarlig"),
      "innloggerens egne frister merkes ikke");
    assert.ok(tekst("Årsregnskap").includes(
      t("ui.lovfrister.levert_av").replace("{navn}", "Kari Kollega")));
  });

// Årsrapporten.
//
// MUTASJONER SOM DREPER DISSE: vis utfallet bare som farge, dropp
// kolonneoverskriftene, la «Tilbake» stå igjen med utskriftsklassen.
test("Frister: årsrapporten er en tabell som kan skrives ut", async () => {
  const RAPPORT = (aar) => ({ aar, aar_valg: [2027, 2026],
    firma: { navn: "Akme AS", orgnummer: "923609016" }, laget: "2026-11-29",
    tall: { levert: 1, levert_sent: 0, apen: 0, forfalt: 1, bortfalt: 0 },
    rader: aar === 2026 ? [
      { plikt_id: "a", frist: "2026-11-05", tittel: "A-melding – Oktober 2026",
        hjemmel: "A-opplysningsloven", utfall: "levert", levert: "2026-11-03",
        levert_av: "Kari Kollega", kvittering_ref: "AR-1" },
      { plikt_id: "b", frist: "2026-11-10", tittel: "Leieavtale",
        hjemmel: null, utfall: "forfalt", levert: null, levert_av: null,
        kvittering_ref: null, ansvarlig: "Ola Eier" }] : [] });
  const hentet = [];
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    if (url.split("?")[0] === "/v1/lovfrister/rapport") {
      hentet.push(url);
      const aar = Number(new URL(url, "http://x").searchParams.get("aar")) || 2026;
      return { ok: true, status: 200, json: async () => RAPPORT(aar) };
    }
    return orig(url, opts);
  };
  try {
    const m = nyHoved();
    let tilbake = 0;
    await visFristrapport(m, ctx, () => { tilbake += 1; });
    assert.equal(m.querySelector("h2").textContent,
      t("ui.lovfrister.rapport.tittel").replace("{aar}", "2026"));
    assert.ok(m.textContent.includes("Akme AS"));
    assert.equal(m.querySelectorAll("thead th[scope=col]").length, 6);
    const rader = [...m.querySelectorAll("tbody tr")];
    assert.equal(rader.length, 2);
    assert.ok(rader[0].textContent.includes(
      t("ui.lovfrister.rapport.utfall.levert")));
    assert.ok(rader[0].textContent.includes("03.11.2026"));
    assert.ok(rader[0].textContent.includes("Kari Kollega"));
    assert.ok(rader[0].textContent.includes("AR-1"));
    assert.ok(rader[1].textContent.includes(
      t("ui.lovfrister.rapport.utfall.forfalt")));
    assert.ok(document.body.classList.contains("lf-skriver"));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    // Et annet år.
    [...m.querySelectorAll("button")].find((b) => b.textContent === "2027")
      .click();
    assert.ok(await vent(() => m.textContent.includes(
      t("ui.lovfrister.rapport.tom"))));
    assert.ok(hentet.at(-1).endsWith("aar=2027"));
    [...m.querySelectorAll("button")].find((b) => b.textContent
      === t("ui.lovfrister.rapport.tilbake")).click();
    assert.equal(tilbake, 1);
    assert.equal(document.body.classList.contains("lf-skriver"), false);
  } finally { globalThis.fetch = orig; }
});

// Eier 29/11: «jeg finner ikke Hent bransjen» — profilen hadde ikke org.nr.
// MUTASJON SOM DREPER DENNE: vis linjen bare når org.nr. er kjent.
test("Frister: uten org.nr. viser bransjelinjen veien til skjemaet",
  async () => {
    SVAR = { profil: { orgnummer: null, orgform: "AS", mva: true,
      ansatte: false, kilde: "manuell", naeringskode: null },
      frister: [], nye_i_katalogen: 0,
      kalender: { aktiv: false, opprettet: null } };
    const m = nyHoved();
    visLovfrister(m, ctx);
    const knapp = () => [...m.querySelectorAll("button")]
      .find((b) => b.textContent === t("ui.lovfrister.bransje_legg_inn"));
    assert.ok(await vent(() => knapp()));
    assert.equal([...m.querySelectorAll("button")].find((b) => b.textContent
      === t("ui.lovfrister.bransje_hent")), undefined);
    assert.equal(m.querySelector("#lf-naering"), null);
    knapp().click();
    assert.ok(m.querySelector("#lf-naering"), "skjemaet åpnes");
    assert.equal(document.activeElement, m.querySelector("#lf-naering"));
  });

// 245: regnskapsføreren.
//
// MUTASJONER SOM DREPER DISSE: vis «+ Egen frist» eller «Fordel ansvar»
// uten `bestilling:opprett`, kvitter gjennom den gamle ruten
// (`/v1/plikt/…/lukk`, som hun ikke har scope til), vis «Marker som
// levert» for en som bare kan lese.
test("Frister: regnskapsføreren ser fristene og kan levere — ikke styre",
  async () => {
    const svar = { profil: { orgnummer: null, orgform: "AS", mva: true,
      ansatte: true, kilde: "manuell", naeringskode: null },
      nye_i_katalogen: 2, meg: "u2",
      kalender: { aktiv: false, opprettet: null },
      medlemmer: [{ bruker_id: "u1", navn: "Ola Eier" },
                  { bruker_id: "u2", navn: "Kari Regnskap" }],
      varsler: { uten_mottaker: 0, mottakere: [
        { navn: "Ola Eier", aktiv: true, meg: false, antall: 1 },
        { navn: "Kari Regnskap", aktiv: true, meg: true, antall: 1 }] },
      frister: [
        { ...F("a_melding", "A-melding", "Nov 2099", "2099-12-07"), eier: "u2" },
        { nokkel: "egen", tittel: "Leieavtale", periode: null,
          frist: "2099-12-31", hjemmel: null, kilde_url: null, plikt_id: "e1",
          registrert: true, egen: true, gjentakelse: "engang", status: "apen",
          eier: "u1", eier_navn: "Ola Eier" }] };
    SVAR = svar;
    POSTER.length = 0;
    const knapper = (m) => [...m.querySelectorAll("button")]
      .map((b) => b.textContent);
    const regnskap = { ...ctx, scopes: ["frist:read", "frist:lever"] };
    const m = nyHoved();
    visLovfrister(m, regnskap);
    assert.ok(await vent(() => m.querySelectorAll(".lf-rad").length === 2));
    const sett1 = knapper(m);
    for (const nokkel of ["ui.lovfrister.egen_ny", "ui.lovfrister.fjern",
      "ui.lovfrister.ansvar.fordel", "ui.lovfrister.kal.lag",
      "ui.lovfrister.endre", "ui.lovfrister.varsler.overta",
      "ui.lovfrister.legg_til_nye", "ui.lovfrister.bransje_legg_inn"]) {
      assert.ok(!sett1.includes(t(nokkel)), `${nokkel} skal ikke vises`);
    }
    assert.equal(sett1.filter((x) => x === t("ui.lovfrister.levert")).length, 2);
    assert.ok(sett1.includes(t("ui.lovfrister.rapport.knapp")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    // Hun leverer — gjennom ruten hun har scope til.
    [...m.querySelectorAll("button")]
      .find((b) => b.textContent === t("ui.lovfrister.levert")).click();
    m.querySelector(".lf-handling input").value = "AR-9";
    [...m.querySelectorAll("button")]
      .find((b) => b.textContent === t("ui.lovfrister.lagre_levert")).click();
    assert.ok(await vent(() => POSTER.length === 1));
    assert.equal(POSTER[0].sti, "/v1/lovfrister/levert");
    assert.equal(POSTER[0].kropp.kvittering_ref, "AR-9");
    assert.ok(POSTER[0].kropp.plikt_id);

    // En som bare kan LESE, får ingen leveringsknapp.
    const leser = nyHoved();
    visLovfrister(leser, { ...ctx, scopes: ["frist:read"] });
    assert.ok(await vent(() => leser.querySelectorAll(".lf-rad").length === 2));
    assert.ok(!knapper(leser).includes(t("ui.lovfrister.levert")));
  });

// 247: firma under oppstart.
//
// MUTASJONER SOM DREPER DISSE: send skjemaet uten `oppstart`, vis et
// oppstartssteg uten «Slik gjør du det», fordel et oppstartssteg per
// nøkkel (serveren kjenner bare katalognøkler), nekt å fjerne et steg.
test("Frister: under oppstart — krysset sendes, og stegene har forklaring",
  async () => {
    SVAR = { profil: null, frister: [], nye_i_katalogen: 0 };
    POSTER.length = 0;
    let m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector("#lf-oppstart")));
    assert.equal(m.querySelector("#lf-oppstart").checked, false);
    m.querySelector("#lf-oppstart").checked = true;
    m.querySelector("form.lf-oppsett").requestSubmit();
    assert.ok(await vent(() => POSTER.some((p) => p.sti === "/v1/lovfrister")));
    assert.equal(POSTER.find((p) => p.sti === "/v1/lovfrister").kropp.oppstart,
      true);

    SVAR = { profil: { orgnummer: null, orgform: "AS", mva: false,
      ansatte: false, kilde: "manuell", naeringskode: "43", oppstart: true },
      nye_i_katalogen: 0, meg: "u1",
      kalender: { aktiv: false, opprettet: null },
      medlemmer: [{ bruker_id: "u1", navn: "Ola" },
                  { bruker_id: "u2", navn: "Kari" }],
      veiledning: { "oppstart.registrering": { steg: ["Fyll ut meldingen."],
        skjema_navn: "Altinn: registrering",
        skjema_url: "https://info.altinn.no/x" } },
      frister: [{ nokkel: "oppstart.registrering",
        tittel: "Registrer bedriften i Brønnøysundregistrene", periode: null,
        frist: "2099-12-20", myndighet: null, hjemmel: "Aksjeloven § 2-18",
        kilde_url: "https://info.altinn.no/x", plikt_id: "o1",
        registrert: true, egen: false, oppstart: true, status: "apen",
        eier: "u1" }] };
    POSTER.length = 0;
    m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector(".lf-rad")));
    const rad = m.querySelector(".lf-rad");
    assert.ok(rad.textContent.includes(t("ui.lovfrister.oppstart_tag")));
    assert.ok(!rad.textContent.includes("null"), rad.textContent);
    assert.ok(rad.querySelector(".lf-slikknapp"), "steget mangler forklaring");
    assert.ok([...rad.querySelectorAll("button")].some((b) => b.textContent
      === t("ui.lovfrister.fjern")), "et steg som ikke gjelder, kan fjernes");
    assert.ok(m.textContent.includes(t("ui.lovfrister.oppstart_brikke")));
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    // Fordelingen går per plikt-id — serveren kjenner ikke nøkkelen.
    const velg = m.querySelector(".lf-ansvar select");
    velg.value = "u2";
    velg.dispatchEvent(new window.Event("change"));
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0].kropp, { plikt_id: "o1", bruker_id: "u2" });
  });

test("Oppstart i plattformadmin: eieren retter et steg, grensene sies ved feltet",
  async () => {
    const STEG = { nokkel: "registrering", tittel: "Registrer bedriften",
      hjemmel: "Aksjeloven § 2-18", orgformer: [], dager: 21,
      steg: ["Fyll ut meldingen."], skjema_navn: "Altinn",
      skjema_url: "https://info.altinn.no/x", aktiv: true };
    const sendt = [];
    const orig = globalThis.fetch;
    globalThis.fetch = async (url, opts = {}) => {
      if (url.split("?")[0] === "/v1/plattform/oppstartssteg") {
        if (opts.method === "POST") {
          const kropp = JSON.parse(opts.body);
          sendt.push(kropp);
          return { ok: true, status: 200, json: async () => ({ steg: [kropp] }) };
        }
        return { ok: true, status: 200, json: async () => ({ steg: [STEG] }) };
      }
      return orig(url, opts);
    };
    try {
      EIER = false;
      const skjult = oppstartseksjon(ctx);
      await vent(() => false, 20);
      assert.equal(skjult.hidden, true);
      EIER = true;
      const m = nyHoved();
      const s = oppstartseksjon(ctx);
      m.append(s);
      assert.ok(await vent(() => !s.hidden && s.querySelector(".pk-mal")));
      assert.ok(s.textContent.includes(t("ui.oppstart.dag").replace("{n}", "21")));
      s.querySelector(".pk-mal button").click();
      const dager = s.querySelector("#os-registrering-dager");
      assert.equal(s.querySelector("#os-registrering-nokkel").readOnly, true);
      const brudd = await alvorligeBrudd(m);
      assert.equal(brudd.length, 0, beskrivBrudd(brudd));
      dager.value = "0";
      s.querySelector("form").requestSubmit();
      assert.equal(sendt.length, 0, "0 dager skal ikke sendes");
      assert.equal(s.querySelector(".melding").textContent,
        t("ui.oppstart.feil.dager"));
      dager.value = "28";
      s.querySelector("#os-registrering-steg").value = " Ett.\n\nTo. ";
      s.querySelector("form").requestSubmit();
      assert.ok(await vent(() => sendt.length === 1));
      assert.deepEqual(sendt[0], { ...STEG, dager: 28, steg: ["Ett.", "To."] });
      assert.ok(await vent(() => s.textContent.includes(
        t("ui.oppstart.dag").replace("{n}", "28"))));
    } finally { globalThis.fetch = orig; }
  });

// 248: kvitteringen som fil.
//
// MUTASJONER SOM DREPER DISSE: send en for stor fil (serveren svarer 400
// uten at hun vet hvorfor), last opp vedlegget FØR fristen er levert,
// vis «Legg ved» for en som bare kan lese.
test("Frister: kvitteringen legges ved når fristen leveres", async () => {
  assert.equal(await filTilB64(new window.File(["%PDF-1.4 hei"], "k.pdf")),
    globalThis.btoa("%PDF-1.4 hei"));
  SVAR = { profil: { orgform: "AS", mva: true, ansatte: true, kilde: "brreg",
    naeringskode: "43" }, nye_i_katalogen: 0, meg: "u1",
    kalender: { aktiv: false, opprettet: null },
    frister: [
      { ...F("a_melding", "A-melding", "Nov 2099", "2099-12-07"), eier: "u1" },
      { ...F("mva_termin", "MVA-melding", "1. termin", "2099-04-12", "lukket"),
        eier: "u1", vedlegg: null },
      { ...F("arsregnskap", "Årsregnskap", "2098", "2099-07-31", "lukket"),
        eier: "u1", vedlegg: { filnavn: "ar.pdf", storrelse: 1200 } }] };
  POSTER.length = 0;
  const m = nyHoved();
  visLovfrister(m, ctx);
  assert.ok(await vent(() => m.querySelectorAll(".lf-rad").length === 3));
  const rad = (n) => [...m.querySelectorAll(".lf-rad")]
    .find((r) => r.textContent.includes(n));
  const knapp = (r, nokkel) => [...r.querySelectorAll("button")]
    .find((b) => b.textContent === t(nokkel));
  assert.ok(knapp(rad("Årsregnskap"), "ui.lovfrister.vedlegg.last_ned"));
  assert.ok(knapp(rad("MVA-melding"), "ui.lovfrister.vedlegg.legg_ved"));
  // Leveringen: referanse + fil.
  const a = rad("A-melding");
  knapp(a, "ui.lovfrister.levert").click();
  const fil = a.querySelector('input[type="file"]');
  assert.ok(fil, "filfeltet mangler i leveringen");
  const brudd = await alvorligeBrudd(m);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  a.querySelector('.lf-handling input:not([type="file"])').value = "AR-5";
  const settFil = (innhold, navn) => Object.defineProperty(fil, "files", {
    configurable: true,
    value: [new window.File([innhold], navn, { type: "application/pdf" })] });
  settFil("x".repeat(MAKS_VEDLEGG + 1), "stor.pdf");
  knapp(a, "ui.lovfrister.lagre_levert").click();
  await vent(() => false, 20);
  assert.equal(POSTER.length, 0, "en for stor fil skal ikke sendes");
  assert.ok(a.textContent.includes(t("ui.lovfrister.vedlegg.for_stor")));
  settFil("%PDF-1.4 kvittering", "kvittering.pdf");
  knapp(a, "ui.lovfrister.lagre_levert").click();
  assert.ok(await vent(() => POSTER.length === 2));
  assert.deepEqual(POSTER.map((p) => p.sti),
    ["/v1/lovfrister/levert", "/v1/lovfrister/kvittering"]);
  assert.deepEqual(POSTER[1].kropp, {
    plikt_id: POSTER[0].kropp.plikt_id, filnavn: "kvittering.pdf",
    innhold_b64: globalThis.btoa("%PDF-1.4 kvittering") });

  // En som bare kan lese: laster ned, legger ikke ved.
  const leser = nyHoved();
  visLovfrister(leser, { ...ctx, scopes: ["frist:read"] });
  assert.ok(await vent(() => leser.querySelectorAll(".lf-rad").length === 3));
  const alle = [...leser.querySelectorAll("button")].map((b) => b.textContent);
  assert.ok(alle.includes(t("ui.lovfrister.vedlegg.last_ned")));
  assert.ok(!alle.includes(t("ui.lovfrister.vedlegg.legg_ved")));
});

// 249: varslene på Frister-siden, og ukesbrevet av/på.
//
// MUTASJONER SOM DREPER DISSE: vis kortet også for den som har innboksen,
// vis nøkkelen i stedet for teksten, lagre ukesbrevvalget uten å sende det.
test("Frister: regnskapsføreren ser varslene sine, eieren slår av ukesbrevet",
  async () => {
    const d = { mine_varsler: [{ art: "frist_forfalt",
      tekstnokkel: "varsel.frist_forfalt", opprettet: "2026-11-30T08:00:00+00:00",
      parametre: { tittel: "A-melding", frist: "29.11.2026",
        ansvarlig: "Kari" } }] };
    assert.equal(varselkort(d, { scopes: ["frist:read", "policy:read"] }), null);
    assert.equal(varselkort({ mine_varsler: [] }, { scopes: ["frist:read"] }),
      null);
    const kort = varselkort(d, { scopes: ["frist:read", "frist:lever"] });
    assert.ok(kort.textContent.includes("A-melding"));
    assert.ok(kort.textContent.includes("29.11.2026"));
    assert.ok(kort.textContent.includes("30.11.2026"));
    assert.ok(!kort.textContent.includes("{"), kort.textContent);
    assert.ok(!kort.textContent.includes("varsel.frist_forfalt"));

    SVAR = { profil: { orgform: "AS", mva: true, ansatte: true, kilde: "brreg",
      naeringskode: "43" }, nye_i_katalogen: 0, meg: "u1", ukesbrev: true,
      kalender: { aktiv: false, opprettet: null },
      frister: [{ ...F("a_melding", "A-melding", "Nov 2099", "2099-12-07"),
        eier: "u1" }] };
    POSTER.length = 0;
    const m = nyHoved();
    visLovfrister(m, ctx);
    assert.ok(await vent(() => m.querySelector("#lf-ukesbrev")));
    const kryss = m.querySelector("#lf-ukesbrev");
    assert.equal(kryss.checked, true);
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
    kryss.checked = false;
    kryss.dispatchEvent(new window.Event("change"));
    assert.ok(await vent(() => POSTER.length === 1));
    assert.deepEqual(POSTER[0], { sti: "/v1/lovfrister/ukesbrev",
      kropp: { paa: false } });
    // Regnskapsføreren får ikke krysset.
    const r = nyHoved();
    visLovfrister(r, { ...ctx, scopes: ["frist:read", "frist:lever"] });
    assert.ok(await vent(() => r.querySelector(".lf-rad")));
    assert.equal(r.querySelector("#lf-ukesbrev"), null);
  });

// 250: større filer sendes i deler.
//
// MUTASJONER SOM DREPER DISSE: send en stor fil i én forespørsel (serveren
// svarer 413), send delene med samme nr, fullfør med feil antall.
test("Frister: en stor kvittering sendes i deler og fullføres", async () => {
  POSTER.length = 0;
  const innhold = "x".repeat(DELSTORRELSE * 2 + 10);
  await lastOppFil("p1", new window.File([innhold], "bilde.jpg"));
  assert.deepEqual(POSTER.map((p) => p.sti), [
    "/v1/lovfrister/kvittering/del", "/v1/lovfrister/kvittering/del",
    "/v1/lovfrister/kvittering/del", "/v1/lovfrister/kvittering/fullfor"]);
  assert.deepEqual(POSTER.slice(0, 3).map((p) => p.kropp.nr), [0, 1, 2]);
  const opp = POSTER[0].kropp.opplasting;
  assert.match(opp, /^[A-Za-z0-9_-]{16,64}$/);
  assert.ok(POSTER.every((p) => p.kropp.opplasting === opp
    && p.kropp.plikt_id === "p1"));
  assert.equal(POSTER.slice(0, 3)
    .map((p) => globalThis.atob(p.kropp.innhold_b64)).join(""), innhold);
  assert.deepEqual(POSTER[3].kropp, { plikt_id: "p1", opplasting: opp,
    antall: 3, filnavn: "bilde.jpg" });
  // En liten fil går fortsatt i én forespørsel.
  POSTER.length = 0;
  await lastOppFil("p2", new window.File(["%PDF-1.4"], "k.pdf"));
  assert.deepEqual(POSTER.map((p) => p.sti), ["/v1/lovfrister/kvittering"]);
  assert.ok(MAKS_VEDLEGG >= 4000000);
});

// Alle firmaene.
//
// MUTASJONER SOM DREPER DISSE: hent oversikten også for den som har ett
// firma, vis «Åpne» på firmaet hun står i, vis status bare som farge.
test("Frister: den som har flere firmaer, ser dem samlet", async () => {
  const hentet = [];
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    if (url.split("?")[0] === "/v1/lovfrister/mine-firmaer") {
      hentet.push(url);
      return { ok: true, status: 200, json: async () => ({ firmaer: [
        { tenant: "akme", navn: "Akme", her: true, forfalt: 2, snart: 3,
          mine: 4, neste: { frist: "2099-12-07", tittel: "A-melding" } },
        { tenant: "bolt", navn: "Bolt", her: false, forfalt: 0, snart: 1,
          mine: 1, neste: null }] }) };
    }
    return orig(url, opts);
  };
  try {
    const alene = firmakort({ ...ctx, firmaer: ["akme"] });
    await vent(() => false, 20);
    assert.equal(hentet.length, 0, "ett firma — ingen samlet oversikt");
    assert.equal(alene.children.length, 0);

    const m = nyHoved();
    const kort = firmakort({ ...ctx, firmaer: ["akme", "bolt"],
      providerId: "google" });
    m.append(kort);
    assert.ok(await vent(() => kort.querySelectorAll("li").length === 2));
    const [a, b] = kort.querySelectorAll("li");
    assert.ok(a.textContent.includes(
      t("ui.lovfrister.firmaer.forfalt").replace("{n}", "2")));
    assert.ok(a.textContent.includes("07.12.2099"));
    assert.ok(a.textContent.includes(t("ui.lovfrister.firmaer.her")));
    assert.equal(a.querySelector("form"), null);
    assert.ok(b.textContent.includes(t("ui.lovfrister.firmaer.a_jour")));
    const form = b.querySelector("form");
    assert.equal(form.getAttribute("action"), "/v1/oidc/start");
    assert.equal(form.querySelector('input[name="firma"]').value, "bolt");
    assert.equal(form.querySelector('input[name="provider_id"]').value,
      "google");
    const brudd = await alvorligeBrudd(m);
    assert.equal(brudd.length, 0, beskrivBrudd(brudd));
  } finally { globalThis.fetch = orig; }
});

// 252: katalogen går tom for datoer.
//
// MUTASJONER SOM DREPER DISSE: merk også en inaktiv plikt, regn fra den
// FØRSTE fristen i stedet for den siste, merk en plikt uten frister.
test("Pliktkatalog: en plikt som går tom for datoer, merkes", async () => {
  const idag = new Date(2027, 9, 4);
  const mal = (frister, aktiv = true) => ({ aktiv,
    frister: frister.map((frist) => ({ periode: "x", frist })) });
  assert.equal(sisteFrist(mal(["2027-12-10", "2027-02-10"])), "2027-12-10");
  assert.equal(snartTom(mal(["2027-02-10", "2027-12-10"]), idag), true);
  assert.equal(snartTom(mal(["2027-12-10", "2028-02-10"]), idag), false);
  assert.equal(snartTom(mal(["2027-12-10"], false), idag), false);
  assert.equal(snartTom(mal([]), idag), false);
  // I flaten: fristen i 2027 er passert om hundre år, og merkes.
  EIER = true;
  const m = nyHoved();
  const s = pliktkatalogseksjon(ctx);
  m.append(s);
  assert.ok(await vent(() => !s.hidden && s.querySelector(".pk-mal")));
  assert.equal(s.querySelector(".pk-tom"), null,
    "testens «i dag» er før 2027 — ingenting går tomt ennå");
});
