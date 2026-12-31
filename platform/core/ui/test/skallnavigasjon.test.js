// Skallets navigasjon (eiers vedtak 4/9) — bunnmeny og områdefaner.
//
// BAKGRUNNEN, MED EIERS EGNE ORD: «modulene på venstre ser kjedelig ut og
// ikke godt organisert», «heller ikke mobilvisningen er god», og
// «hovedmenyene skal være helt nederst på mobil».
//
// Det som faktisk sto der: toppnavigasjonen med ti piller som brakk til
// sin egen rad, søkefeltet, menybryteren og en modulmeny på trettisju
// rader — ALT FØR innholdet. På en telefon gikk halve skjermen med til
// navigasjon før første opplysning.
//
// Reglene portene her måler, og hvorfor de er reglene:
//
//   * MAKS FEM I BUNNEN. Flere, og målene blir for smale for en tommel.
//   * MINST 44 PIKSLER. Under det bommer man, og en meny man bommer på
//     er verre enn en man må åpne.
//   * IKON *OG* TEKST. Et ikon alene er en gjetning.
//   * BARE ØVERSTE NIVÅ. Undernavigasjon hører ikke hjemme i bunnen.
//   * ÉN VEI PER MÅL. Samme rute to steder i samme skjermbilde er ikke
//     to muligheter — det er en meny som ser dobbelt så stor ut.
//   * PLASSEN RESERVERES. En fast meny som legger seg over innholdet
//     spiser den siste raden på hver eneste side.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import test from "node:test";
import assert from "node:assert/strict";
import { NB, alvorligeBrudd, beskrivBrudd, nyttBrett } from "./hjelp.js";
import { settI18nForTest, t } from "../static/js/i18n.js";
import { AppShell } from "../static/js/komponenter.js";
import { IKONSTIER, ikon } from "../static/js/dom.js";

settI18nForTest(NB, "nb");

const HER = dirname(fileURLToPath(import.meta.url));
const ROT = join(HER, "..", "..", "..", "..");
const css = (navn) => readFileSync(
  join(ROT, "platform", "core", "ui", "static", "css", `${navn}.css`),
  "utf-8");

const RUTER = [
  { nokkel: "oversikt" }, { nokkel: "policy" }, { nokkel: "beslutninger" },
  { nokkel: "unntak" }, { nokkel: "kundeadmin" }, { nokkel: "adjudikator" },
  { nokkel: "policyadmin" }, { nokkel: "varsler" }, { nokkel: "admin" },
];

function skall(over = {}) {
  const brett = nyttBrett();
  const s = AppShell({ tenant: "Bjørkli", sprak: "nb", aktiv: "oversikt",
    ruter: RUTER, moduler: [1, 2, 5, 9, 12, 16, 19, 24],
    paaSprak: () => {}, paaLoggUt: () => {}, ...over });
  brett.append(s.rot);
  return s;
}

const bunn = (rot) => rot.querySelector(".skall-bunn");
const valgene = (rot) =>
  [...rot.querySelectorAll(".skall-bunn-liste .skall-bunn-valg")];

// ---------------------------------------------------------------------
// BUNNMENYEN
// ---------------------------------------------------------------------

test("bunnmeny: finnes, er et eget landemerke og har sin egen etikett",
     () => {
  const { rot } = skall();
  const n = bunn(rot);
  assert.ok(n, "bunnmenyen finnes ikke");
  assert.equal(n.tagName, "NAV");
  assert.equal(n.getAttribute("aria-label"), t("ui.shell.bunnmeny"));
  // TRE LANDEMERKER, TRE FORSKJELLIGE NAVN. «Navigasjon» tre ganger er
  // tre oppføringer som ikke navngir noe for den som hopper mellom dem.
  const navn = [...rot.querySelectorAll("nav")].map((e) =>
    e.getAttribute("aria-label")
    || rot.querySelector(`#${e.getAttribute("aria-labelledby")}`).textContent);
  assert.equal(new Set(navn).size, navn.length, navn.join(" / "));
});

test("bunnmeny: maks fem valg", () => {
  // MUTASJONEN SOM DREPER DENNE: legg hele toppnavigasjonen i bunnen.
  const { rot } = skall();
  const v = valgene(rot);
  assert.ok(v.length <= 5, `bunnmenyen har ${v.length} valg`);
  assert.ok(v.length >= 3, "bunnmenyen er for tom til å være en meny");
});

test("bunnmeny: hvert valg har både ikon og tekst", () => {
  const { rot } = skall();
  for (const v of valgene(rot)) {
    const svg = v.querySelector("svg");
    assert.ok(svg, `«${v.textContent}» har ingen ikon`);
    // IKONET LESES IKKE OPP. Teksten står ved siden av, og et ikon som
    // også annonseres sier det samme to ganger.
    assert.equal(svg.getAttribute("aria-hidden"), "true");
    const tekst = v.querySelector(".skall-bunn-tekst");
    assert.ok(tekst && tekst.textContent.trim(), "et valg står uten tekst");
  }
});

test("bunnmeny: ingen emoji som ikon", () => {
  // Emoji er skriftavhengige, ser forskjellige ut på hver plattform, kan
  // ikke styres av designtokens, og leses opp med sitt eget navn.
  const { rot } = skall();
  const emoji = /\p{Extended_Pictographic}/u;
  for (const v of valgene(rot)) {
    assert.equal(emoji.test(v.textContent), false, v.textContent);
    assert.equal(v.querySelector("svg").namespaceURI,
      "http://www.w3.org/2000/svg", "ikonet er ikke en ekte SVG");
  }
});

test("bunnmeny: «Mer» bærer det bunnen ikke har plass til, og ingenting"
     + " annet", () => {
  // ÉN VEI PER MÅL. En rute som sto begge steder ville gitt to innganger
  // til samme sted i samme meny.
  const { rot } = skall();
  const iBunnen = valgene(rot)
    .filter((v) => v.tagName === "A")
    .map((v) => v.getAttribute("href"));
  const iMer = [...rot.querySelectorAll(".skall-bunn-mer-valg")]
    .map((v) => v.getAttribute("href"));
  assert.equal(iMer.some((h) => iBunnen.includes(h)), false,
    `en rute står både i bunnen og under «Mer»: ${iMer.join(" ")}`);
  // …OG TIL SAMMEN ER DE HELE TOPPNAVIGASJONEN. En rute som falt ut av
  // begge ville vært utilgjengelig på telefon.
  assert.deepEqual([...iBunnen, ...iMer].sort(),
    RUTER.map((r) => `#/${r.nokkel}`).sort());
});

test("bunnmeny: «Mer» er lukket til man ber om den", () => {
  const { rot } = skall();
  const mer = valgene(rot).at(-1);
  assert.equal(mer.getAttribute("aria-expanded"), "false");
  const liste = rot.querySelector("#skall-bunn-mer");
  assert.equal(liste.hidden, true);
  assert.equal(mer.getAttribute("aria-controls"), "skall-bunn-mer");
  mer.click();
  assert.equal(mer.getAttribute("aria-expanded"), "true");
  assert.equal(liste.hidden, false);
  mer.click();
  assert.equal(liste.hidden, true);
});

test("bunnmeny: «Mer» lukker seg når hun har valgt, trykker utenfor eller"
     + " på Escape", () => {
  // Eiers skjermbilde 5/12: lista ble stående over «Lagre og send» etter
  // at hun hadde valgt «Tilbud» — og siden kunne ikke rulles forbi den.
  const { rot } = skall();
  document.body.append(rot);
  const mer = valgene(rot).at(-1);
  const liste = rot.querySelector("#skall-bunn-mer");
  const klikk = (m) => m.dispatchEvent(
    new window.MouseEvent("click", { bubbles: true, cancelable: true }));
  klikk(mer);
  assert.equal(liste.hidden, false);
  const valg = liste.querySelector("a");
  valg.addEventListener("click", (ev) => ev.preventDefault());
  klikk(valg);
  assert.equal(liste.hidden, true, "lista ble stående etter valget");
  assert.equal(mer.getAttribute("aria-expanded"), "false");
  klikk(mer);
  assert.equal(liste.hidden, false);
  klikk(document.body);
  assert.equal(liste.hidden, true, "et trykk utenfor lukket ikke lista");
  klikk(mer);
  document.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "Escape", bubbles: true }));
  assert.equal(liste.hidden, true, "Escape lukket ikke lista");
  assert.equal(document.activeElement, mer);
  rot.remove();
});

test("bunnmeny: «Moduler» er en bryter, ikke en lenke, og de to bryterne"
     + " sier det samme", () => {
  // TO KONTROLLER, ÉN TILSTAND. En av dem som sa noe annet enn den andre
  // ville vært en kontroll som lyver om hva den gjorde.
  const { rot } = skall();
  const moduler = valgene(rot).find((v) =>
    v.textContent.includes(t("ui.shell.moduler")));
  assert.equal(moduler.tagName, "BUTTON",
    "«Moduler» lover en side som ikke finnes");
  assert.equal(moduler.getAttribute("aria-controls"), "modulmeny");
  const topp = [...rot.querySelectorAll("button")].find((b) =>
    b.textContent === t("ui.shell.skjul_meny"));
  assert.equal(moduler.getAttribute("aria-expanded"), "true");
  topp.click();
  assert.equal(moduler.getAttribute("aria-expanded"), "false",
    "bunnbryteren sa noe annet enn toppbryteren");
  moduler.click();
  assert.equal(topp.getAttribute("aria-expanded"), "true");
});

test("bunnmeny: den sier hvor du står", () => {
  // Uten «her er du» er bunnmenyen fire like knapper: du vet hvor du kan
  // gå, ikke hvor du står.
  const { rot, settAktiv } = skall();
  const oversikt = valgene(rot).find((v) =>
    v.getAttribute("href") === "#/oversikt");
  assert.equal(oversikt.getAttribute("aria-current"), "page");
  settAktiv("varsler");
  assert.equal(oversikt.hasAttribute("aria-current"), false);
  assert.equal(valgene(rot).find((v) =>
    v.getAttribute("href") === "#/varsler").getAttribute("aria-current"),
  "page");
});

test("bunnmeny: «Mer» finnes bare når det er noe å åpne", () => {
  // CodeRabbit. En økt med bare bunnrutene og modulflater ville fått en
  // «Mer» som folder ut ingenting — en kontroll som ser ut som en vei
  // videre og ikke er det. Samme klasse som en knapp som alltid feiler.
  const { rot } = skall({ ruter: [{ nokkel: "oversikt" },
    { nokkel: "varsler" }, { nokkel: "nokkeltall", modulflate: 16 }] });
  assert.equal(valgene(rot).some((v) =>
    v.textContent.includes(t("ui.shell.mer"))), false,
  "«Mer» sto der uten noe å åpne");
  // …og de tre andre valgene står der fortsatt.
  assert.equal(valgene(rot).length, 3);
});


test("bunnmeny: bare ruter økten faktisk har", () => {
  // Samme gating som toppnavigasjonen. En bunnmeny som viste mer ville
  // vært et løfte om flater økten får 403 på.
  const { rot } = skall({ ruter: [{ nokkel: "oversikt" }] });
  const href = valgene(rot).filter((v) => v.tagName === "A")
    .map((v) => v.getAttribute("href"));
  assert.deepEqual(href, ["#/oversikt"]);
  assert.equal(rot.querySelectorAll(".skall-bunn-mer-valg").length, 0);
});

// ---------------------------------------------------------------------
// CSS-REGLENE — de er en del av kravet, ikke pynt
// ---------------------------------------------------------------------

test("bunnmeny: 44 piksler, telefonens egen kant, og reservert plass",
     () => {
  const k = css("komponenter");
  const blokk = k.slice(k.indexOf("/* --- Bunnmeny (mobil)"));

  // 44px ER IKKE PYNT — det er tommelens mål, og kravet står på selve
  // målet (lenka), ikke på foreldren.
  assert.match(blokk, /\.skall-bunn-valg\s*\{[^}]*min-height:\s*44px/,
    "trykkmålet er ikke minst 44 piksler");
  assert.match(blokk, /\.skall-bunn-mer-valg\s*\{[^}]*min-height:\s*44px/);

  // GESTUSSTRIPA. Uten dette havner nederste del av menyen under
  // telefonens egen navigasjon — synlig, men ikke trykkbar.
  assert.match(blokk, /padding-bottom:\s*env\(safe-area-inset-bottom/,
    "bunnmenyen tar ikke hensyn til telefonens egen kant");

  // PLASSEN RESERVERES. En fast meny som legger seg OVER innholdet spiser
  // den siste raden på hver side — og den siste raden er ofte knappen.
  assert.match(blokk,
    /\.skall\s*\{\s*padding-bottom:\s*calc\(var\(--bunnmeny-h\)/,
    "innholdet reserverer ikke plass til den faste menyen");

  // HØYDEN BOR I TOKENKILDEN, fordi to uavhengige regler må dele nøyaktig
  // samme tall.
  const tokens = readFileSync(join(ROT, "design", "tokens.css"), "utf-8");
  assert.match(tokens, /--bunnmeny-h:/);
  assert.match(tokens, /--z-bunnmeny:/);
});

test("bunnmeny: den finnes bare der den hører hjemme", () => {
  const k = css("komponenter");
  const blokk = k.slice(k.indexOf("/* --- Bunnmeny (mobil)"));
  // På bred skjerm er sidemenyen riktig form, og to primære navigasjoner
  // samtidig er to svar på samme spørsmål.
  assert.match(blokk, /\.skall-bunn\s*\{\s*display:\s*none;\s*\}/);
  assert.match(blokk, /@media \(max-width: 60rem\)/);
  // …og da er toppnavigasjonens piller duplikater.
  assert.match(blokk, /\.skall-topp \.skall-nav\s*\{\s*display:\s*none/,
    "toppnavigasjonen står igjen som duplikat på mobil");
});

test("bunnmeny: den ligger over innholdet, men under dialogene", () => {
  // En dialog som åpnes skal DEKKE navigasjonen, ikke ligge bak den.
  const tokens = readFileSync(join(ROT, "design", "tokens.css"), "utf-8");
  const tall = (navn) =>
    Number(tokens.match(new RegExp(`--z-${navn}:\\s*(\\d+)`))[1]);
  assert.ok(tall("bunnmeny") > tall("topplinje"));
  assert.ok(tall("bunnmeny") < tall("overlegg"));
  assert.ok(tall("bunnmeny") < tall("skuff"));
});

// ---------------------------------------------------------------------
// OMRÅDEFANENE
// ---------------------------------------------------------------------

test("områdefaner: ett område om gangen, og søket bryter dem", () => {
  // SØKET SOM LYVER er den fella fanene lager: treffet ditt ligger i et
  // område du ikke ser på, og lista sier «ingen treff».
  const { rot } = skall();
  assert.ok(rot.querySelector(".skall-venstre [role='tablist']"));
  const sok = rot.querySelector("#skall-sok");
  sok.value = "policy";
  sok.dispatchEvent(new Event("input", { bubbles: true }));
  assert.equal(rot.querySelector(".skall-venstre [role='tablist']"), null,
    "søket lette bare i det åpne området");
  const treff = [...rot.querySelectorAll(".skall-modul")];
  assert.ok(treff.length >= 1);
  // …OG HVERT TREFF BÆRER OMRÅDET SITT, for nå er det søket som
  // grupperer, og du skal likevel se hvor modulen hører hjemme.
  assert.ok(rot.querySelector(".skall-modul-omrade"),
    "treffene sier ikke hvilket område de hører til");
  sok.value = "";
  sok.dispatchEvent(new Event("input", { bubbles: true }));
  assert.ok(rot.querySelector(".skall-venstre [role='tablist']"),
    "fanene kom ikke tilbake da søket ble tømt");
});

test("områdefaner: fanen følger der du er", () => {
  // Ellers måtte du finne deg selv igjen hver gang du navigerte.
  const { rot, settAktiv } = skall({
    ruter: [...RUTER, { nokkel: "nokkeltall", modulflate: 16 },
      { nokkel: "kunnskap", modulflate: 9 }] });
  const valgtFane = () => rot.querySelector(
    ".skall-venstre [role='tab'][aria-selected='true']").textContent;
  settAktiv("kunnskap");
  const forst = valgtFane();
  settAktiv("nokkeltall");
  assert.notEqual(valgtFane(), forst,
    "fanen ble stående i et annet område enn flaten du står på");
});

test("områdefaner: fanevalget overlever et tastetrykk i søket", () => {
  const { rot } = skall();
  const faner = () => [...rot.querySelectorAll(
    ".skall-venstre [role='tab']")];
  faner().at(1).click();
  const valgt = faner().at(1).textContent;
  const sok = rot.querySelector("#skall-sok");
  sok.value = "z";                        // ingen treff
  sok.dispatchEvent(new Event("input", { bubbles: true }));
  sok.value = "";
  sok.dispatchEvent(new Event("input", { bubbles: true }));
  assert.equal(rot.querySelector(
    ".skall-venstre [role='tab'][aria-selected='true']").textContent, valgt,
  "fanen sprang tilbake til den første");
});

// ---------------------------------------------------------------------
// AXE
// ---------------------------------------------------------------------

test("skallnavigasjon: null alvorlige axe-brudd", async () => {
  const { rot } = skall();
  const brudd = await alvorligeBrudd(rot);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("skallnavigasjon: null alvorlige axe-brudd med «Mer» åpen", async () => {
  const { rot } = skall();
  valgene(rot).at(-1).click();
  const brudd = await alvorligeBrudd(rot);
  assert.equal(brudd.length, 0, beskrivBrudd(brudd));
});

test("ikon: ukjent navn er en feil, ikke et tomt bilde", () => {
  assert.throws(() => ikon("finnes-ikke"));
  assert.ok(Object.keys(IKONSTIER).length >= 4);
});

// ---------------------------------------------------------------------
// KONTEKSTPANELET
// ---------------------------------------------------------------------

test("kontekstpanel: tomt panel tar ikke plass", () => {
  // EIERS SKJERMBILDER 4/9. Panelet reserverte inntil tjue rem — en
  // femtedel av bredden — på HVER flate, og på en modulflate sto det med
  // «Velg en modul i menyen» hele tiden, fordi modulflatene ikke bruker
  // det. Kolonnen var permanent opptatt av en setning som ba deg gjøre
  // noe du ikke skulle.
  //
  // MUTASJONEN SOM DREPER DENNE: sett `data-kontekst` til «fylt» ved
  // bygging.
  const { rot, visKontekst } = skall();
  const kropp = rot.querySelector(".skall-kropp");
  assert.equal(kropp.dataset.kontekst, "tom");

  visKontekst(1, { fokuser: false });
  assert.equal(kropp.dataset.kontekst, "fylt",
    "panelet ble fylt uten at plassen ble gitt tilbake");
});

test("kontekstpanel: det fjernes ikke fra dokumentet, bare fra plassen",
     () => {
  // Panelet er et FOKUSMÅL som `visKontekst` sender fokus til, og et mål
  // som ikke finnes kan man ikke sendes til. Det er plassen som frigis.
  const { rot } = skall();
  const panel = rot.querySelector(".skall-kontekst");
  assert.ok(panel, "panelet forsvant ut av dokumentet");
  assert.equal(panel.getAttribute("tabindex"), "-1");
});

test("kontekstpanel: rutenettet vet at sonen er borte", () => {
  // `display: none` alene tar panelet ut av flyten, men et rutenett med
  // en navngitt kolonne holder plassen uansett — kolonnen ville blitt
  // stående tom. Samme lærdom som `data-meny` (Codex P1).
  const k = css("komponenter");
  const blokk = k.slice(k.indexOf("/* --- Kontekstpanelet tar bare plass"));
  assert.match(blokk,
    /\[data-kontekst="tom"\]\s*\{[^}]*grid-template-areas:\s*"venstre hoved"/);
  assert.match(blokk,
    /\[data-kontekst="tom"\]\[data-meny="skjult"\][^}]*"hoved"/);
});

// ---------------------------------------------------------------------
// ANDRE RUNDE (eiers skjermbilder 4/9: «mobil: ubrukelig»)
// ---------------------------------------------------------------------

test("bunnmeny: «Mer» lister ikke modulflatene om igjen", () => {
  // MIN EGEN FEIL, sett på eiers telefon: «Mer» gikk over ALLE ruter og
  // tok med modulflatene, som alt står i modulmenyen med området sitt.
  // Samme rute i to menyer på samme skjerm — og den ene uten konteksten
  // som gjør den forståelig.
  //
  // MUTASJONEN SOM DREPER DENNE: fjern `r.modulflate`-filteret.
  const { rot } = skall({ ruter: [...RUTER,
    { nokkel: "nokkeltall", modulflate: 16 },
    { nokkel: "kunnskap", modulflate: 9 }] });
  const iMer = [...rot.querySelectorAll(".skall-bunn-mer-valg")]
    .map((v) => v.getAttribute("href"));
  assert.equal(iMer.includes("#/nokkeltall"), false, iMer.join(" "));
  assert.equal(iMer.includes("#/kunnskap"), false, iMer.join(" "));
  // …og plattformflatene står der fortsatt.
  assert.ok(iMer.includes("#/policy"));
});

test("skall: modulmenyen er lukket på en smal skjerm", () => {
  // EIERS ORD: «mobil: ubrukelig». Menyen sto ÅPEN ved start, og på en
  // telefon stables sonene — så hele modulmenyen lå FORAN innholdet. Du
  // åpnet en flate og fikk en meny.
  //
  // Terskelen leses ÉN gang ved bygging. En meny som åpner og lukker seg
  // selv mens du endrer vindusbredde ville tatt fra deg valget du tok.
  const ekte = window.matchMedia;
  window.matchMedia = (q) => ({ matches: q.includes("60rem") });
  try {
    const { rot } = skall();
    const kropp = rot.querySelector(".skall-kropp");
    assert.equal(kropp.dataset.meny, "skjult",
      "menyen sto åpen foran innholdet på en telefon");
    // BEGGE BRYTERNE SIER DET SAMME fra første tegning.
    const moduler = valgene(rot).find((v) =>
      v.textContent.includes(t("ui.shell.moduler")));
    assert.equal(moduler.getAttribute("aria-expanded"), "false");
    const topp = [...rot.querySelectorAll("button")].find((b) =>
      b.textContent === t("ui.shell.vis_meny"));
    assert.ok(topp, "toppbryteren sa «skjul» over en skjult meny");
  } finally {
    window.matchMedia = ekte;
  }
});

test("skall: på bred skjerm står menyen åpen som før", () => {
  const ekte = window.matchMedia;
  window.matchMedia = () => ({ matches: false });
  try {
    const { rot } = skall();
    assert.equal(rot.querySelector(".skall-kropp").dataset.meny, "apen");
  } finally {
    window.matchMedia = ekte;
  }
});

test("faneraden ruller på smal skjerm, den brekker ikke", () => {
  // Elleve områdefaner med `flex-wrap: wrap` ble FIRE RADER på eiers
  // telefon — omtrent 40 % av skjermen, før første modul. Fanene løste
  // én lang liste og laget en ny.
  //
  // En fanerad er en RAD. Når den brekker er den ikke lenger en rad,
  // den er et rutenett man må lese.
  const k = css("komponenter");
  const blokk = k.slice(k.indexOf("/* --- Andre runde på skallet"));
  assert.match(blokk,
    /\.skall-venstre \.faner-liste\s*\{[^}]*flex-wrap:\s*nowrap/);
  assert.match(blokk,
    /\.skall-venstre \.faner-liste\s*\{[^}]*overflow-x:\s*auto/);
  // …og fanen er et trykkmål som alle andre.
  assert.match(blokk, /\.skall-venstre \.fane\s*\{[^}]*min-height:\s*44px/);
  assert.match(blokk, /\.skall-modul\s*\{[^}]*min-height:\s*44px/);
});

test("midten er ikke klemt av forsidens tekstbredde", () => {
  // `.skall-hoved` bærer `max-width: 1100px` fra forsiden, der det er
  // riktig: en tekstspalte skal ikke bli uendelig bred. Inne i skallet
  // er det feil — kolonnen er ALT avgrenset av rutenettet, og taket kom
  // på toppen av en sidemeny på 16rem. Kortene fikk plass til to, og
  // «ikke definert» brakk over tre linjer i en firekolonners tabell.
  const k = css("komponenter");
  const blokk = k.slice(k.indexOf("/* --- Andre runde på skallet"));
  assert.match(blokk,
    /\.skall-kropp > \.skall-hoved\s*\{[^}]*max-width:\s*none/);
  // …og `min-width: 0`, ellers nekter rutenettkolonnen å krympe under
  // innholdets egen minstebredde og skyver resten ut.
  assert.match(blokk,
    /\.skall-kropp > \.skall-hoved\s*\{[^}]*min-width:\s*0/);
  // Taket står FORTSATT på forsiden, som ikke ligger i skallkroppen.
  const base = css("base");
  assert.match(base, /\.skall-hoved\s*\{[^}]*max-width:\s*var\(--innhold-maks\)/);
});

// ---------------------------------------------------------------------
// TELEFONENS EGNE KANTER (eiers skjermbilde 4/9, forsiden)
// ---------------------------------------------------------------------

test("safe-area: metaen som gjør reglene ekte", () => {
  // STATUSLINJA LÅ OPPÅ HEADEREN på eiers telefon: klokka og batteriet
  // over «Disponit», og «English» klippet av høyre kant.
  //
  // OG DET AVDEKKET NOE VERRE: uten `viewport-fit=cover` er HELE
  // `env(safe-area-inset-*)`-familien null. Bunnmenyens safe-area-regel
  // fra første runde har altså stått der og evaluert til 0px hver gang,
  // og porten min målte bare at REGELEN sto der.
  //
  // En regel som ser ut som et gjerde og ikke er det er verre enn ingen
  // regel. Porten måler derfor metaen OG regelen.
  //
  // MUTASJONEN SOM DREPER DENNE: fjern `viewport-fit=cover`.
  for (const fil of ["index.html", "tidsvalg.html"]) {
    const html = readFileSync(join(ROT, "platform", "core", "ui",
      "static", fil), "utf-8");
    const meta = html.match(/<meta name="viewport"[\s\S]*?>/);
    assert.ok(meta, `${fil}: ingen viewport-meta`);
    assert.match(meta[0], /viewport-fit=cover/, fil);
    // …og zoom er FORTSATT ikke slått av. `viewport-fit` er en
    // utvidelse av flaten, ikke en anledning til å låse den.
    assert.equal(/user-scalable=no|maximum-scale=1/.test(meta[0]), false,
      `${fil}: zoom ble slått av`);
  }
});

test("safe-area: hver kant som ligger inntil skjermkanten reserverer"
     + " plassen", () => {
  const k = css("komponenter");
  const blokk = k.slice(k.indexOf("/* --- Telefonens egne kanter"));
  // Toppen på BEGGE flatene — den offentlige og arbeidsflaten.
  assert.match(blokk,
    /\.site-topp\s*\{\s*padding-top:\s*env\(safe-area-inset-top/);
  assert.match(blokk,
    /\.skall-topp\s*\{[^}]*padding-top:\s*max\([^;]*safe-area-inset-top/);
  // `max()`, ikke `+`: uten innhakk er innrykket null, og da skal den
  // vanlige paddingen stå urørt.
  assert.equal(/padding-\w+:\s*calc\([^)]*safe-area[^)]*\+/.test(blokk),
    false, "safe-area ble lagt TIL paddingen i stedet for å måles mot den");
  // Sidekantene også: i liggende format ligger innhakket til siden.
  assert.match(blokk, /padding-left:\s*max\([^;]*safe-area-inset-left/);
  assert.match(blokk, /padding-right:\s*max\([^;]*safe-area-inset-right/);
});

// ---------------------------------------------------------------------
// OPPSTARTSVAKTEN (eiers funn 4/9: hvit side ved innlogging)
// ---------------------------------------------------------------------

// En port som griper i råtekst treffer kommentarene som FORKLARER hvorfor
// et mønster er unngått. Det skjedde fire ganger på pythonsiden før
// `_bare_kode` ryddet det; her er den samme regelen.
function utenKommentarer(kilde) {
  return kilde
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .split("\n").filter((l) => !/^\s*\/\//.test(l)).join("\n");
}

test("oppstartsvakt: den er et klassisk script, ikke en modul", () => {
  // HELE POENGET. Vakten finnes for tilfellet der modulgrafen RYKER —
  // under en utrulling stopper `opp.sh` API-socketen, nginx svarer 502
  // med HTML, og en «.js» servert som `text/html` blokkeres av
  // nettleseren. Var vakten selv en modul, ville den vært en del av
  // nøyaktig den grafen som feilet.
  //
  // MUTASJONEN SOM DREPER DENNE: gi vakten `type="module"`.
  const html = readFileSync(join(ROT, "platform", "core", "ui", "static",
    "index.html"), "utf-8");
  const vakt = html.match(/<script[^>]*oppstartsvakt\.js[^>]*>/);
  assert.ok(vakt, "oppstartsvakten er ikke lastet fra index.html");
  assert.equal(/type\s*=\s*"module"/.test(vakt[0]), false,
    "vakten er en modul og ryker med grafen den skal redde");
  assert.match(vakt[0], /defer/, "vakten blokkerer parsingen");
  // …og den står FØR appen, så den er i gang uansett hva som skjer med
  // modulen etterpå.
  assert.ok(html.indexOf("oppstartsvakt.js") < html.indexOf('"/ui/js/app.js"'));

  const kilde = readFileSync(join(ROT, "platform", "core", "ui", "static",
    "js", "oppstartsvakt.js"), "utf-8");
  assert.equal(/^\s*import\s/m.test(utenKommentarer(kilde)), false,
    "vakten importerer noe og er dermed ikke uavhengig");
  // KODEN, IKKE KOMMENTAREN. Porten traff først vaktens egen forklaring
  // av hvorfor `innerHTML` ikke brukes — samme upresishet som `_bare_kode`
  // ryddet på pythonsiden. En port som leser råtekst måler prosaen med.
  assert.equal(/innerHTML/.test(utenKommentarer(kilde)), false,
    "V6: ingen innerHTML");
});

test("oppstartsvakt: teksten bor i HTML-en, ikke i JS-en", () => {
  // Vakten finnes for tilfellet der INGENTING lastet — også
  // `/ui/locale/nb`. En oversettelse hentet over nett kan ikke være
  // reserven for at nettet ikke svarte. Samme unntak som `<noscript>`,
  // og det gjelder bare de to.
  const html = readFileSync(join(ROT, "platform", "core", "ui", "static",
    "index.html"), "utf-8");
  const boks = html.slice(html.indexOf('id="oppstartsfeil"'));
  for (const attr of ["data-nb", "data-en"]) {
    assert.ok(boks.indexOf(attr) > 0, `mangler ${attr}`);
  }
  assert.match(boks, /role="alert"/);
  assert.match(boks, /hidden/);
  // …OG INGEN NORSK TEKST I SELVE VAKTEN.
  const kilde = readFileSync(join(ROT, "platform", "core", "ui", "static",
    "js", "oppstartsvakt.js"), "utf-8");
  const utenKommentar = kilde.split("\n")
    .filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l)).join("\n");
  assert.equal(/"[^"]*[æøåÆØÅ][^"]*"/.test(utenKommentar), false,
    "vakten bærer sin egen tekst i stedet for å lese den fra HTML-en");
});

test("oppstartsvakt: den gir seg når flaten er oppe", () => {
  // `aria-busy="false"` er appens EGET signal om at den er ferdig — ikke
  // en gjetning på om noden har innhold, som ville vært sann også for en
  // halvtegnet feilside.
  const kilde = readFileSync(join(ROT, "platform", "core", "ui", "static",
    "js", "oppstartsvakt.js"), "utf-8");
  assert.match(kilde, /aria-busy["'\s)]*\)\s*===\s*"false"/);
  // …OG DEN LASTER IKKE OM I DET UENDELIGE. En side som blinker hvert
  // femte sekund er ikke en beskjed, den er støy — og den skjuler at
  // problemet er varig.
  assert.match(kilde, /PAUSER\s*=\s*\[/);
  assert.match(kilde, /forsok\s*<\s*PAUSER\.length/);
});

// MENYGRUPPENE (25/12). MUTASJONER SOM DREPER DENNE: tegn hver side som
// egen lenke i toppen, la to grupper stå åpne samtidig, la gruppen stå
// åpen etter et valg, glem å vise hvilken gruppe hun står i, list «Mer»
// uten overskriftene.
test("toppmeny: gruppene er én overskrift hver, og viser hvor hun er", () => {
  nyttBrett();
  const ruter = [{ nokkel: "oversikt" }, { nokkel: "lovfrister" },
    { nokkel: "kundevakt", gruppe: "kunder" },
    { nokkel: "kundetilbud", gruppe: "kunder" },
    { nokkel: "utestaende", gruppe: "penger" },
    { nokkel: "avtaler", gruppe: "penger" },
    { nokkel: "kundeadmin" }];
  const s = AppShell({ tenant: "Bjørkli", sprak: "nb", aktiv: "avtaler",
    ruter, renMeny: true });
  document.body.append(s.rot);
  const nav = s.rot.querySelector(".skall-nav");
  assert.deepEqual([...nav.children].map((b) => (b.tagName === "DETAILS"
    ? b.querySelector("summary").textContent : b.textContent)),
  ["Oversikt", "Frister", "Kunder", "Penger",
    nav.children[4].textContent]);
  assert.equal(nav.children.length, 5);
  const [kunder, penger] = nav.querySelectorAll("details.skall-gruppe");
  assert.deepEqual([...penger.querySelectorAll("a")].map((a) =>
    a.getAttribute("href")), ["#/utestaende", "#/avtaler"]);
  // Hun står på Avtaler: gruppen er merket, lenken er «her er du».
  assert.equal(penger.dataset.aktiv, "ja");
  assert.equal(kunder.dataset.aktiv, undefined);
  assert.equal(penger.querySelector('a[aria-current="page"]')
    .getAttribute("href"), "#/avtaler");
  s.settAktiv("kundevakt");
  assert.equal(kunder.dataset.aktiv, "ja");
  assert.equal(penger.dataset.aktiv, undefined);
  // I KUNDENS PANEL STÅR MENYEN TIL VENSTRE (eier 27/12): gruppene står
  // åpne, og å velge en side lukker dem ikke.
  assert.equal(s.rot.dataset.form, "side");
  assert.ok(kunder.hasAttribute("open") && penger.hasAttribute("open"));
  penger.querySelector("a").click();
  assert.ok(kunder.hasAttribute("open") && penger.hasAttribute("open"));
  // Hun kan brette sammen en gruppe hun ikke bruker, og valget huskes.
  penger.removeAttribute("open");
  penger.dispatchEvent(new Event("toggle"));
  assert.deepEqual(JSON.parse(window.localStorage.getItem(
    "disponit.meny.lukket")), ["penger"]);
  assert.ok(kunder.hasAttribute("open"), "å lukke én lukket en annen");
  // …men gruppen hun går INN i, åpnes: menyen viser alltid hvor hun er.
  s.settAktiv("avtaler");
  assert.ok(penger.hasAttribute("open"));
  window.localStorage.removeItem("disponit.meny.lukket");
  // Hver side har et ikon foran navnet, og navnet er fortsatt lenkens tekst.
  const avtaler = penger.querySelector('a[href="#/avtaler"]');
  assert.ok(avtaler.querySelector("svg.ikon[aria-hidden]"));
  assert.equal(avtaler.textContent, "Avtaler");
  // «Mer» nederst har de samme overskriftene.
  assert.deepEqual([...s.rot.querySelectorAll(".skall-bunn-mer-gruppe")]
    .map((p) => p.textContent), ["Kunder", "Penger"]);
  s.rot.remove();
});

test("toppmeny uten kundens rene meny: bare én gruppe står åpen", () => {
  nyttBrett();
  const ruter = [{ nokkel: "oversikt" },
    { nokkel: "kundevakt", gruppe: "kunder" },
    { nokkel: "kundetilbud", gruppe: "kunder" },
    { nokkel: "utestaende", gruppe: "penger" },
    { nokkel: "avtaler", gruppe: "penger" }];
  const s = AppShell({ tenant: "Bjørkli", sprak: "nb", aktiv: "avtaler",
    ruter });
  document.body.append(s.rot);
  assert.equal(s.rot.dataset.form, undefined);
  const [kunder, penger] = s.rot.querySelectorAll("details.skall-gruppe");
  kunder.setAttribute("open", "");
  kunder.dispatchEvent(new Event("toggle"));
  penger.setAttribute("open", "");
  penger.dispatchEvent(new Event("toggle"));
  assert.ok(!kunder.hasAttribute("open"));
  penger.querySelector("a").click();
  assert.ok(!penger.hasAttribute("open"));
  s.rot.remove();
});

// SØK (eier 27/12). Portene: Ctrl+K åpner, navnet finner siden, Enter går
// dit, og uten kundens meny finnes verken knappen eller snarveien.
test("søk: Ctrl+K finner en side på navn eller forklaring, og Enter går dit", () => {
  nyttBrett();
  const ruter = [{ nokkel: "oversikt" }, { nokkel: "lovfrister" },
    { nokkel: "kundetilbud", gruppe: "kunder" },
    { nokkel: "utestaende", gruppe: "penger" },
    { nokkel: "skjult1", skjult: true }];
  const s = AppShell({ tenant: "Bjørkli", sprak: "nb", aktiv: "oversikt",
    ruter, renMeny: true });
  document.body.append(s.rot);
  const knapp = s.rot.querySelector(".skall-finn");
  assert.ok(knapp, "ingen søkeknapp i kundens meny");
  document.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "k", ctrlKey: true, bubbles: true, cancelable: true }));
  const felt = document.getElementById("sok-felt");
  assert.ok(felt, "Ctrl+K åpnet ikke søket");
  assert.equal(document.activeElement, felt);
  const rader = () => [...document.querySelectorAll("#sok-treff [role=option]")]
    .map((li) => li.querySelector(".sok-navn").textContent);
  // Tomt felt: alle sidene, ikke de skjulte.
  assert.deepEqual(rader(), ["Oversikt", "Frister", t("ui.nav.kundetilbud"),
    t("ui.nav.utestaende")]);
  // Et ord fra FORKLARINGEN finner siden også.
  felt.value = "faktura";
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
  assert.deepEqual(rader(), [t("ui.nav.utestaende")]);
  assert.equal(felt.getAttribute("aria-activedescendant"), "sok-t-0");
  felt.value = "zzz";
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
  assert.deepEqual(rader(), []);
  assert.equal(document.querySelector(".sok-tomt").textContent, t("ui.sok.ingen"));
  // Navnet står foran forklaringen, pil ned velger neste, Enter går dit.
  felt.value = "";
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
  felt.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "ArrowDown", bubbles: true, cancelable: true }));
  felt.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "Enter", bubbles: true, cancelable: true }));
  assert.equal(window.location.hash, "#/lovfrister");
  assert.equal(document.getElementById("sok-felt"), null, "søket ble stående åpent");
  window.location.hash = "";
  s.rot.remove();
});

// SØK I DATA (eier 28/12): to tegn henter listene fra sidene hun har i
// menyen, og et treff på en post går til siden posten står på. En kilde
// som feiler, tar ikke de andre med seg, og sider hun ikke har, spørres
// aldri.
test("søk: finner en faktura og et tilbud, og går til siden de står på", async () => {
  nyttBrett();
  const spurt = [];
  const hent = (sti) => {
    spurt.push(sti);
    if (sti === "/v1/utestaende") {
      return Promise.resolve({ fakturaer: [
        { fakturanr: "1042", kunde_navn: "Kari Nordmann" }] });
    }
    if (sti === "/v1/kundetilbud") return Promise.reject(new Error("403"));
    return Promise.resolve({});
  };
  const s = AppShell({ tenant: "Bjørkli", sprak: "nb", aktiv: "oversikt",
    ruter: [{ nokkel: "oversikt" }, { nokkel: "kundetilbud", gruppe: "kunder" },
      { nokkel: "utestaende", gruppe: "penger" }], renMeny: true, hent });
  document.body.append(s.rot);
  s.rot.querySelector(".skall-finn").click();
  const felt = document.getElementById("sok-felt");
  const rader = () => [...document.querySelectorAll("#sok-treff [role=option]")]
    .map((li) => li.querySelector(".sok-navn").textContent);
  felt.value = "k";
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
  assert.deepEqual(spurt, [], "ett tegn hentet data");
  felt.value = "kari";
  felt.dispatchEvent(new window.Event("input", { bubbles: true }));
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(spurt.sort(), ["/v1/kundetilbud", "/v1/utestaende"],
    "søket spurte sider hun ikke har, eller spurte flere ganger");
  assert.deepEqual(rader(), [`${t("ui.sok.faktura").replace("{nr}", "1042")} · Kari Nordmann`]);
  felt.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "Enter", bubbles: true, cancelable: true }));
  assert.equal(window.location.hash, "#/utestaende");
  // …og posten på siden får rammen, så hun ser hvor den står.
  const kort = document.createElement("article");
  kort.innerHTML = "<h3>Faktura 1042 · Kari Nordmann</h3>";
  s.hoved.append(kort);
  await new Promise((r) => setTimeout(r, 450));
  assert.ok(kort.classList.contains("sok-funnet"), "posten ble ikke vist fram");
  window.location.hash = "";
  s.rot.remove();
});

// NAVNET I TOPPLINJA (eier 28/12): navn og initialer når innloggingen ga
// et navn; ellers e-posten og første bokstav, som før. Adressen står
// uansett i menyen.
test("topplinja viser navnet og initialene, og faller tilbake til e-posten", () => {
  nyttBrett();
  const lag = (navn) => AppShell({ tenant: "Bjørkli", sprak: "nb",
    aktiv: "oversikt", ruter: [{ nokkel: "oversikt" }], renMeny: true,
    epost: "kari@akmeror.example", navn });
  let s = lag("Kari Marie Nordmann");
  assert.equal(s.rot.querySelector(".skall-linje-navn").textContent,
    "Kari Marie Nordmann");
  assert.equal(s.rot.querySelector(".skall-linje-bokstav").textContent, "KN");
  assert.equal(s.rot.querySelector(".skall-brukermeny-hvem").textContent,
    "kari@akmeror.example");
  s = lag("Kari");
  assert.equal(s.rot.querySelector(".skall-linje-bokstav").textContent, "K");
  for (const tomt of [null, undefined, "   "]) {
    s = lag(tomt);
    assert.equal(s.rot.querySelector(".skall-linje-navn").textContent,
      "kari@akmeror.example");
    assert.equal(s.rot.querySelector(".skall-linje-bokstav").textContent, "K");
  }
});

test("søk: uten kundens meny finnes verken knapp eller snarvei", () => {
  nyttBrett();
  const s = AppShell({ tenant: "Bjørkli", sprak: "nb", aktiv: "oversikt",
    ruter: [{ nokkel: "oversikt" }] });
  document.body.append(s.rot);
  assert.equal(s.rot.querySelector(".skall-finn"), null);
  document.dispatchEvent(new window.KeyboardEvent("keydown",
    { key: "k", ctrlKey: true, bubbles: true, cancelable: true }));
  assert.equal(document.getElementById("sok-felt"), null);
  s.rot.remove();
});
