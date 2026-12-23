// Varselinnboksen — «noe venter på DEG», og valget om hvordan du vil høre det.
//
// Det som prøves her er det flaten LOVER: at teksten kommer fra mottakerens
// locale (ikke fra serveren), at et varsel har en vei til handlingen, at
// «kun portal» kan velges, og at ingenting av dette er utilgjengelig.
import test from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { visVarsler } from "../static/js/flater/varsler.js";
import { lagRuter } from "../static/js/ruter.js";
import { el, sett } from "../static/js/dom.js";

settI18nForTest(NB, "nb");

const VARSEL = {
  id: 1, art: "attestering_venter", ressurs_type: "policyutkast",
  ressurs_id: "u-1", tekstnokkel: "varsel.attestering_venter",
  parametre: { policy_id: "faktura-no", runde: 1, risikoklasse: "UTVIDER",
               gjenstaar: 1 },
  opprettet: "2026-08-16T09:00:00+00:00", lest: false,
};

let SVAR, POSTET;
globalThis.fetch = async (url, opts) => {
  const sti = url.split("?")[0];
  if (opts && opts.method) {
    POSTET.push({ sti, body: opts.body ? JSON.parse(opts.body) : null });
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  }
  return { ok: true, status: 200, json: async () => SVAR[sti] };
};

function ctx(over = {}) {
  return { sprak: "nb", scopes: [], tenant: "acme",
    paaUautorisert: () => {}, ...over };
}
const vent = async (p, n = 100) => {
  for (let i = 0; i < n; i++) { if (p()) return true;
    await new Promise((r) => setTimeout(r, 0)); }
  return p();
};
function nyHoved() {
  const brett = nyttBrett();
  const m = document.createElement("main");
  m.id = "hovedinnhold"; m.tabIndex = -1;
  brett.append(m); return m;
}
const finn = (h, tekst) => [...h.querySelectorAll("button")]
  .find((b) => b.textContent.trim() === tekst);

test("Varsler: teksten bygges fra locale + parametre, ikke fra serveren",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    const h = nyHoved();
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));
    const tekst = h.querySelector(".varseltekst").textContent;
    // Serveren sendte BARE en nøkkel og parametre. Kom teksten derfra, ville
    // varselet stått på avsenderens språk for alltid.
    assert.ok(tekst.includes("faktura-no"), "policy_id ble ikke satt inn");
    assert.ok(tekst.includes("UTVIDER"), "risikoklassen ble ikke satt inn");
    assert.ok(!tekst.includes("{policy_id}") && !tekst.includes("{gjenstaar}"),
      "plassholdere står igjen ufylte");
    assert.ok(!tekst.includes("varsel.attestering_venter"),
      "nøkkelen vises rå — teksten mangler i locale");
  });

test("Varsler: et ulest varsel er markert med MER enn farge", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
    kanal: "epost_og_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.querySelector(".varselrad"));
  // Farge alene bærer ikke betydning (WCAG 1.4.1). Klassen gir kantstripe OG
  // fet tekst; her sjekkes at markeringen finnes og skiller de to tilstandene.
  assert.ok(h.querySelector(".varsel-ulest"), "ulest er ikke markert");
  assert.ok(finn(h, t("ui.varsler.merk_lest")), "mangler «merk som lest»");
});

test("Varsler: tidspunktet er et lesbart klokkeslett, ikke «[object Object]»",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    const h = nyHoved();
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));
    const tid = h.querySelector(".varselrad time");
    assert.ok(tid, "raden mangler <time>");
    // `Tidspunkt` tar ISO-STRENGEN. Fikk den et objekt rundt den, ble
    // formateringen ugyldig og fallbacken skrev objektet — synlig for
    // brukeren, og i `datetime` som en maskinlesbar løgn.
    assert.equal(tid.getAttribute("datetime"), VARSEL.opprettet,
      "datetime bærer ikke ISO-strengen");
    assert.ok(!tid.textContent.includes("object Object"),
      "tidspunktet ble rendret fra et objekt");
    assert.ok(/\d/.test(tid.textContent), "tidspunktet viser ingen tall");
  });

test("Varsler: «Gå til» merker lest OG navigerer — også hvis merkingen feiler",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    // La merkingen FEILE. Uten dette prøves aldri `.catch`, og testen ville
    // vært grønn også om en feilet merking blokkerte navigasjonen — akkurat
    // det den påstår at den utelukker.
    const brukFetch = globalThis.fetch;
    globalThis.fetch = async (url, opts) => {
      if (opts && opts.method && url.includes("/lest")) {
        POSTET.push({ sti: url.split("?")[0], body: null });
        return { ok: false, status: 500, json: async () => ({ feil: "x" }) };
      }
      return brukFetch(url, opts);
    };
    const h = nyHoved();
    window.location.hash = "#/varsler";
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));
    finn(h, t("ui.varsler.gaa_til")).dispatchEvent(new window.Event("click"));
    // Codex P2: testen ga tidligere flaten en `gaaTil`-callback og målte den.
    // Den callbacken finnes ikke i appen — ruteren kaller hver flate med
    // `(hoved, ctx)` — så det som ble målt var en vei ingen bruker gikk, mens
    // den ekte veien kastet `ressurs_id` og landet på lista. Nå måles hash-en,
    // altså nøyaktig det produksjon gjør.
    await vent(() => window.location.hash !== "#/varsler");
    assert.equal(window.location.hash, "#/policyadmin/u-1",
      "varselet førte ikke til HANDLINGEN, bare til flaten");
    assert.ok(POSTET.some((p) => p.sti === "/v1/varsel/1/lest"),
      "å åpne varselet skal også merke det lest");
    globalThis.fetch = brukFetch;
  });

test("Varsler: kanalvalget kan settes til kun portal", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
    kanal: "epost_og_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.querySelector(".varselvalg"));
  const valgt = h.querySelector('input[name="varselkanal"]:checked');
  assert.equal(valgt.value, "epost_og_portal",
    "serverens gjeldende valg vises ikke");
  const kun = [...h.querySelectorAll('input[name="varselkanal"]')]
    .find((i) => i.value === "kun_portal");
  kun.checked = true;
  kun.dispatchEvent(new window.Event("change"));
  await vent(() => POSTET.some((p) => p.sti === "/v1/varselvalg"));
  assert.equal(POSTET.find((p) => p.sti === "/v1/varselvalg").body.kanal,
    "kun_portal");
});

// Codex P2: to raske kanalvalg lå på nettet samtidig, og da avgjorde nettet —
// ikke brukeren — hvilket valg som ble stående. Et tregt `kun_portal` kunne
// committe ETTER et senere `epost_og_portal`: serveren slo av e-posten mens
// flaten viste den på, begge kallene meldte «lagret», og ingenting leste
// tilstanden tilbake.
test("Varsler: to raske kanalvalg skriver i den rekkefølgen de ble tatt",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [], uleste: 0,
      kanal: "epost_og_portal" } };
    const brukFetch = globalThis.fetch;
    const fullfort = [];
    let slippTreg = null;
    globalThis.fetch = async (url, opts) => {
      const sti = url.split("?")[0];
      if (opts && opts.method && sti === "/v1/varselvalg") {
        const kanal = JSON.parse(opts.body).kanal;
        POSTET.push({ sti, body: { kanal } });
        // Det FØRSTE valget er det trege — nettopp den rekkefølgen som gjorde
        // det gamle utfallet feil.
        if (kanal === "kun_portal") {
          await new Promise((r) => { slippTreg = r; });
        }
        fullfort.push(kanal);
        return { ok: true, status: 200, json: async () => ({ ok: true }) };
      }
      return brukFetch(url, opts);
    };
    const h = nyHoved();
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselvalg"));
    const inn = (v) => [...h.querySelectorAll('input[name="varselkanal"]')]
      .find((i) => i.value === v);
    const kun = inn("kun_portal");
    const begge = inn("epost_og_portal");

    kun.checked = true;
    kun.dispatchEvent(new window.Event("change"));
    await vent(() => slippTreg);
    // Låsen er den første halvdelen: i en ekte nettleser kan hun ikke klikke
    // om igjen mens lagringen pågår.
    assert.ok(kun.disabled && begge.disabled,
      "kanalvelgeren står åpen for et nytt klikk midt i en lagring");

    // …og køen er den andre. Her klikkes det likevel — det er det som måler
    // køen, og det er det en dispatch fra tastaturet eller en gjenoppfrisket
    // knapp kan gjøre uansett hva `disabled` sier.
    begge.checked = true;
    begge.dispatchEvent(new window.Event("change"));
    await vent(() => false, 5);
    assert.deepEqual(POSTET.map((p) => p.body.kanal), ["kun_portal"],
      "det andre valget ble sendt før det første var committet");

    slippTreg();
    await vent(() => fullfort.length === 2);
    assert.deepEqual(fullfort, ["kun_portal", "epost_og_portal"],
      "valget hun tok sist ble ikke skrevet sist");
    await vent(() => !kun.disabled);
    assert.ok(!kun.disabled && !begge.disabled,
      "kanalvelgeren ble stående låst etter at køen var tom");
    globalThis.fetch = brukFetch;
  });

test("Varsler: tom innboks sier det, i stedet for å vise ingenting", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [], uleste: 0, kanal: "kun_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.textContent.includes(t("ui.varsler.tom")));
  assert.ok(h.textContent.includes(t("ui.varsler.tom")));
  assert.equal(h.querySelector(".varselrad"), null);
});

// Codex P2: innboksen tegnet svaret sitt ubetinget. Var GET-en fortsatt ute da
// eier navigerte videre, tegnet varselflaten seg over den nye ruten — mens
// menyen fortsatt markerte den hun valgte.
test("Et sent innbokssvar tegner seg ikke over ruten eier gikk til", async () => {
  POSTET = [];
  let slipp = null;
  const brukFetch = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (url.split("?")[0] === "/v1/varsel" && !(opts && opts.method)) {
      await new Promise((r) => { slipp = r; });
      return { ok: true, status: 200, json: async () => ({
        varsler: [VARSEL], uleste: 1, kanal: "epost_og_portal" }) };
    }
    return brukFetch(url, opts);
  };
  const h = nyHoved();
  const annenFlate = (hoved) => sett(hoved, el("h1", { text: "annen flate" }));

  window.location.hash = "#/varsler";
  await vent(() => false, 5);
  const ruter = lagRuter(h, ctx(), { varsler: visVarsler, annen: annenFlate },
    () => {});
  ruter.naviger();
  await vent(() => slipp);                        // innboks-GET er ute på nettet

  // Ruteren kobles av med det samme: en `hashchange` som tegnet `annen` på
  // nytt ville vasket bort sporet etter det foreldede svaret.
  window.location.hash = "#/annen";
  ruter.naviger();
  ruter.stopp();
  assert.ok(h.textContent.includes("annen flate"));

  slipp();
  await vent(() => false, 20);                    // la svaret få tegne, om det vil
  assert.ok(h.textContent.includes("annen flate"),
    "innboksen tegnet seg over ruten eier står i");
  assert.equal(h.querySelector(".varselrad"), null,
    "varsellista havnet inne i en annen rute");
  globalThis.fetch = brukFetch;
});

// Samme kappløp, men startet av oppfriskningen etter «merk som lest». Den er
// verre enn GET-en over: `medStatus` tegner lastetilstanden SYNKRONT, så en
// ubetinget `tegn()` herfra vasket bort den nye ruten allerede før svaret var
// ute på nettet.
test("Oppfriskningen etter «merk lest» river ikke bort ruten eier gikk til",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    let slippPost = null;
    const brukFetch = globalThis.fetch;
    globalThis.fetch = async (url, opts) => {
      if (opts && opts.method && url.includes("/lest")) {
        await new Promise((r) => { slippPost = r; });
        POSTET.push({ sti: url.split("?")[0], body: null });
        return { ok: true, status: 200, json: async () => ({ ok: true }) };
      }
      return brukFetch(url, opts);
    };
    const h = nyHoved();
    const annenFlate = (hoved) => sett(hoved, el("h1", { text: "annen flate" }));

    window.location.hash = "#/varsler";
    await vent(() => false, 5);
    const ruter = lagRuter(h, ctx(), { varsler: visVarsler, annen: annenFlate },
      () => {});
    ruter.naviger();
    await vent(() => h.querySelector(".varselrad"));
    finn(h, t("ui.varsler.merk_lest")).dispatchEvent(new window.Event("click"));
    await vent(() => slippPost);                  // merkingen er ute på nettet

    window.location.hash = "#/annen";
    ruter.naviger();
    ruter.stopp();

    slippPost();
    await vent(() => false, 20);                  // la oppfriskningen få tegne
    assert.ok(h.textContent.includes("annen flate"),
      "oppfriskningen rev bort ruten eier står i");
    assert.equal(h.querySelector(".varselliste"), null,
      "innboksen tegnet seg inn i en annen rute");
    globalThis.fetch = brukFetch;
  });

// Codex P2: skallets varselteller er den samme opplysningen ett hakk unna.
// Blir den stående på tallet fra innlastingen, teller den varsler brukeren
// nettopp har kvittert ut — og flaten er det eneste stedet det skjer.
test("Varsler: skallets teller bes om å lese på nytt når et varsel merkes lest",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    let oppdateringer = 0;
    const h = nyHoved();
    visVarsler(h, ctx({ oppdaterVarseltall: () => { oppdateringer += 1; } }));
    await vent(() => h.querySelector(".varselrad"));
    finn(h, t("ui.varsler.merk_lest")).dispatchEvent(new window.Event("click"));
    await vent(() => oppdateringer > 0);
    assert.equal(oppdateringer, 1,
      "skallet fikk aldri beskjed om at innboksen har endret seg");
  });

test("Varsler: «Gå til» ber også skallet lese telleren på nytt", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
    kanal: "epost_og_portal" } };
  let oppdateringer = 0;
  const h = nyHoved();
  window.location.hash = "#/varsler";
  visVarsler(h, ctx({ oppdaterVarseltall: () => { oppdateringer += 1; } }));
  await vent(() => h.querySelector(".varselrad"));
  finn(h, t("ui.varsler.gaa_til")).dispatchEvent(new window.Event("click"));
  await vent(() => window.location.hash !== "#/varsler");
  assert.equal(window.location.hash, "#/policyadmin/u-1",
    "telleren ble oppdatert på bekostning av navigasjonen");
  assert.equal(oppdateringer, 1,
    "å åpne varselet merker det lest, men skallet fikk ikke vite det");
});

test("Varsler: planvarselet fører til planflaten, ikke til en blindvei",
  async () => {
    // Codex P2: `plan_pauset`/`plan_gjentatt_brudd` sto ikke i
    // `RUTE_FOR_ART`, så mottakeren fikk teksten uten vei til handlingen —
    // og pausen kan bare oppheves ETT sted: på planen.
    const planvarsel = {
      id: 7, art: "plan_pauset", ressurs_type: "plan",
      ressurs_id: "11111111-2222-4333-8444-555555555555",
      tekstnokkel: "varsel.plan_pauset",
      parametre: { aarsak: "policy_stopper" },
      opprettet: "2026-08-19T09:00:00+00:00", lest: false,
    };
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [planvarsel], uleste: 1,
      kanal: "kun_portal" } };
    const h = nyHoved();
    window.location.hash = "#/varsler";
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));
    const gaa = finn(h, t("ui.varsler.gaa_til"));
    assert.ok(gaa, "planvarselet fikk ingen vei til handlingen");
    gaa.dispatchEvent(new window.Event("click"));
    await vent(() => window.location.hash !== "#/varsler");
    // Planen bor under WCAG kontroll (eier 19/8): samleflaten åpner
    // planfanen for et mål den ikke kjenner som fanenøkkel.
    assert.equal(window.location.hash,
      `#/wcagkontroll/${planvarsel.ressurs_id}`);
    // Teksten er mottakerens, med pausegrunnen i seg.
    assert.ok(h.querySelector(".varseltekst").textContent
      .includes("policy_stopper"));
  });

test("Varsler: driftsvarslene fører til driftstatusflaten", async () => {
  // 090/091: `varsel.selvtest_rodt` henviser i sin EGEN tekst til
  // Driftstatus. Sto arten ikke i `RUTE_FOR_ART`, ville henvisningen vært
  // en instruksjon om å lete — samme feil som planvarselet over ble felt
  // for, på en tekst som er enda mer eksplisitt om hvor svaret står.
  for (const [art, nokkel, ressurs] of [
    ["selvtest_rodt", "varsel.selvtest_rodt", "timer_disponit-backup"],
    ["selvtest_uteblitt", "varsel.selvtest_uteblitt", "plattform"],
    ["backupverifisering_uteblitt", "varsel.backupverifisering_uteblitt",
     "plattform"],
  ]) {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [{
      id: 9, art, ressurs_type: "selvtest", ressurs_id: ressurs,
      tekstnokkel: nokkel,
      parametre: { probe: ressurs, terskel_timer: 3, siste_ts: null,
        siste_verifisert_ts: null },
      opprettet: "2026-08-31T09:00:00+00:00", lest: false,
    }], uleste: 1, kanal: "kun_portal" } };
    const h = nyHoved();
    window.location.hash = "#/varsler";
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));
    const gaa = finn(h, t("ui.varsler.gaa_til"));
    assert.ok(gaa, `${art} fikk ingen vei til handlingen`);
    gaa.dispatchEvent(new window.Event("click"));
    await vent(() => window.location.hash !== "#/varsler");
    assert.ok(window.location.hash.startsWith("#/driftstatus"),
      `${art} landet på ${window.location.hash}`);
  }
});

test("Varsler: axe-ren, og radiogruppen har en legend", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
    kanal: "epost_og_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.querySelector(".varselrad"));
  assert.ok(h.querySelector("fieldset > legend"),
    "et valg uten legend er en gruppe uten navn for skjermleseren");
  assert.equal((await alvorligeBrudd(h, { fragment: true })).length, 0);
});

// ---------------------------------------------------------------------------
// Sletting. Eier: «kan du legge til slett og slett alle varsler, det blir
// mange dag etter dag.»
// ---------------------------------------------------------------------------

test("Varsler: «Slett» fjerner ETT varsel og oppdaterer skallets teller",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    let tellerOppdatert = 0;
    const h = nyHoved();
    visVarsler(h, ctx({ oppdaterVarseltall: () => { tellerOppdatert += 1; } }));
    await vent(() => h.querySelector(".varselrad"));

    const slett = finn(h, t("ui.varsler.slett"));
    assert.ok(slett, "raden mangler en sletteknapp");
    // Ingen bekreftelse på én rad — den skal gå med ETT klikk.
    slett.dispatchEvent(new window.Event("click"));
    // Vent på SELVE BETINGELSEN, ikke på POST-en: `POSTET` fylles INNE i
    // fetch, altså før `.then()` som oppdaterer telleren har kjørt. Ventet
    // jeg på POST-en, målte jeg et tidspunkt der svaret ennå ikke var
    // behandlet — og assertet under falt på timing, ikke på oppførsel.
    await vent(() => tellerOppdatert > 0);

    const kall = POSTET.find((p) => p.sti.endsWith("/slett"));
    assert.equal(kall.sti, `/v1/varsel/${VARSEL.id}/slett`,
      "slettingen traff feil rute");
    // Var varselet ULEST, er skallets teller feil til den oppdateres.
    assert.ok(tellerOppdatert > 0,
      "telleren ble ikke oppdatert — skallet ville vist et slettet varsel");
  });

test("Varsler: «Slett alle» spør FØRST, og avbryt sletter ingenting",
  async () => {
    POSTET = [];
    SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
      kanal: "epost_og_portal" } };
    const h = nyHoved();
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));

    const alle = finn(h, t("ui.varsler.slett_alle").replace("{n}", "1"));
    assert.ok(alle, "mangler «slett alle»");
    alle.dispatchEvent(new window.Event("click"));
    await vent(() => finn(h, t("ui.varsler.slett_alle_ja")));
    // ETT varsel → entallsnøkkelen. «Slette alle 1 varsler?» er ikke norsk.
    assert.ok(h.textContent.includes(t("ui.varsler.slett_alle_bekreft_en")),
      "bekreftelsen brukte flertallsformen for ett varsel");

    // INGEN POST ennå. Første klikk er et spørsmål, ikke en handling.
    assert.equal(POSTET.filter((p) => p.sti.includes("slett")).length, 0,
      "slettet uten å spørre");
    const avbryt = finn(h, t("ui.varsler.slett_alle_avbryt"));
    assert.ok(avbryt, "bekreftelsen mangler en vei ut");
    avbryt.dispatchEvent(new window.Event("click"));
    await vent(() => finn(h, t("ui.varsler.slett_alle").replace("{n}", "1")));
    assert.equal(POSTET.filter((p) => p.sti.includes("slett")).length, 0,
      "avbryt slettet likevel");
  });

test("Varsler: bekreftet «slett alle» kaller ruten én gang", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
    kanal: "epost_og_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.querySelector(".varselrad"));
  finn(h, t("ui.varsler.slett_alle").replace("{n}", "1"))
    .dispatchEvent(new window.Event("click"));
  await vent(() => finn(h, t("ui.varsler.slett_alle_ja")));
  finn(h, t("ui.varsler.slett_alle_ja")).dispatchEvent(new window.Event("click"));
  await vent(() => POSTET.some((p) => p.sti === "/v1/varsel/slett-alle"));
  const kall = POSTET.filter((p) => p.sti === "/v1/varsel/slett-alle");
  assert.equal(kall.length, 1, "ruten ble kalt mer enn én gang");
  // ID-ENE FØLGER MED. Uten dem ville kallet betydd «slett alt som finnes
  // nå» — og da lover bekreftelsens tall noe annet enn kallet gjør, siden
  // lista er kappet på 50.
  assert.deepEqual(kall[0].body.ider, [VARSEL.id],
    "tømmingen navnga ikke varslene den viste");
});

test("Varsler: «slett alle» finnes ikke i en tom innboks", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [], uleste: 0, kanal: "kun_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.textContent.includes(t("ui.varsler.tom")));
  // En knapp som alltid står der, og som ikke gjør noe i den vanligste
  // tilstanden, lærer eier å overse den.
  assert.equal(finn(h, t("ui.varsler.slett_alle").replace("{n}", "0")),
    undefined, "tømmeknappen sto i en tom innboks");
});

test("Varsler: bekreftelsen er axe-ren og gir fokus til AVBRYT", async () => {
  POSTET = [];
  SVAR = { "/v1/varsel": { varsler: [VARSEL], uleste: 1,
    kanal: "epost_og_portal" } };
  const h = nyHoved();
  visVarsler(h, ctx());
  await vent(() => h.querySelector(".varselrad"));
  finn(h, t("ui.varsler.slett_alle").replace("{n}", "1"))
    .dispatchEvent(new window.Event("click"));
  await vent(() => finn(h, t("ui.varsler.slett_alle_ja")));
  // Den som traff knappen ved et uhell skal ikke kunne bekrefte med samme
  // bevegelse — fokus står på veien UT, ikke på den destruktive knappen.
  assert.equal(h.ownerDocument.activeElement,
    finn(h, t("ui.varsler.slett_alle_avbryt")),
    "fokus sto ikke på avbryt");
  assert.equal((await alvorligeBrudd(h, { fragment: true })).length, 0);
});

// KUNDENS VARSLER HAR EN VEI TIL SIDEN (eier 3/12). Et varsel om nye
// anbud sa «Åpne Anbud i Disponit» og hadde ingen knapp dit.
test("varsler om treff og frister går til siden — uten ressurs-id i adressen",
  async () => {
    const { ruteFor } = await import("../static/js/flater/varsler.js");
    assert.deepEqual(ruteFor({ art: "vakt_treff", ressurs_id: "vakt:anbud" }),
      { rute: "anbudsvakt", side: true });
    assert.deepEqual(ruteFor({ art: "vakt_treff",
      ressurs_id: "vakt:nyefirma" }), { rute: "firmavakt", side: true });
    assert.equal(ruteFor({ art: "vakt_treff", ressurs_id: "vakt:ukjent" }),
      null);
    // 267: det daglige sammendraget går til forsiden.
    assert.deepEqual(ruteFor({ art: "vakt_treff", ressurs_id: "vakt:samlet" }),
      { rute: "oversikt", side: true });
    assert.equal(ruteFor({ art: "pliktfrist" }).rute, "lovfrister");
    assert.equal(ruteFor({ art: "motpart_endret" }).rute, "kundevakt");
    assert.deepEqual(ruteFor({ art: "risikotiltak_forfalt",
      ressurs_id: "risiko:r-1" }), { rute: "risiko", side: true });
    assert.deepEqual(ruteFor({ art: "attestering_venter" }),
      { rute: "policyadmin", side: false });
    assert.equal(ruteFor({ art: "noe_annet" }), null);

    const v = { ...VARSEL, id: 77, art: "vakt_treff", ressurs_type: "plikt",
      ressurs_id: "vakt:tilskudd", tekstnokkel: "varsel.vakt.tilskudd",
      parametre: { antall: 1, tittel: "Næringsfond" } };
    SVAR = { "/v1/varsel": { varsler: [v], uleste: 1,
      kanal: "epost_og_portal" } };
    const h = nyHoved();
    visVarsler(h, ctx());
    await vent(() => h.querySelector(".varselrad"));
    // Teksten tåler ÉN: «1 nye støtteordninger» sto det før.
    assert.equal(h.querySelector(".varseltekst").textContent,
      "Tilskudd: 1 nye treff som kan passe for dere, blant dem Næringsfond.");
    window.location.hash = "#/varsler";
    finn(h, t("ui.varsler.gaa_til")).dispatchEvent(new window.Event("click"));
    await vent(() => window.location.hash !== "#/varsler");
    assert.equal(window.location.hash, "#/tilskuddsvakt");
  });
