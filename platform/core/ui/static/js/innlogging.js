// Innloggingsflate. OIDC-start skjer som TOPPNIVÅ-NAVIGASJON via et ordinært
// same-origin <form method="post"> (klarsignal V2) — ALDRI fetch(), som ville
// prøvd å følge 303-redirecten til IdP-en gjennom CORS og feilet stille.
// provider_id kommer fra /ui/oppsett.json (deploy-satt per arbeidsområde),
// aldri hardkodet i klienten.
import { el, sett, ikon } from "./dom.js";
import { t, sprak, lagreSprak, hentI18n } from "./i18n.js";
import { hentJson, hentRegistreringsvalg, sendKontakt } from "./api.js";
import { Feiltilstand, lokaliserSkiplenke } from "./komponenter.js";
import { TILBUD, erTilgjengelig, settProduksjonsmiljo, heroTekstNokkel } from "./plattformdata.js";
import { OMRADER, KATALOG_ANTALL } from "./katalog.js";

// Hele produktomfanget, gruppert slik en kjøper leser det: elleve områder, 45
// moduler, fire faser. Uten dette svarte forsiden bare på de fire punktene i
// «Hva du får» — og en besøkende kunne tro at det var alt vi tilbyr.
//
// Ingen statusbrikke per modul her. Katalogen er OMFANGET (hva plattformen
// dekker), ikke en leveranseplan, og 56 «Kommer»-merker ville gjort
// seksjonen til nettopp det byggeregnskapet forsiden ble ryddet for. Hva som
// kjører i dag står ett sted: brikkene i «Hva du får».
//
// En «I drift»-etikett for M-56, båret av et eget statusfelt i katalogen,
// sto kort her og er tatt ut igjen (Codex P1 på #109): `siteStatusMerke`
// betyr per definisjon «kjører hos kunder», og et felt her ville vært en
// ANDRE statusakse ved siden av `MODULSTATUS`. M-56 står `i_drift` etter
// akseptflippet — regelen står likevel, og det er nettopp flytting som er
// prøven på den: skal katalogen vise tilstand, utledes den av
// `MODULSTATUS`, den manifestforankrede aksen, ikke av en akse her.
function lesSide() {
  const side = new URLSearchParams(window.location.search).get("side") || "hjem";
  // «Tjenester» er slått inn i «Produktet» (eier 27/12: de to sidene sa det
  // samme). Gamle lenker og bokmerker lander på produktsiden.
  if (side === "tjenester") return "produkt";
  // TO INNLOGGINGSSIDER (eier 27/12): kundene har ikke behov for å se
  // eierens innlogging. `?side=innlogging` og `?side=kunde` er kundens
  // side; `?side=eier` er eierens og driftens. `/kunde` og `/eier` sendes
  // hit av serveren.
  if (side === "kunde") return "innlogging";
  return ["hjem", "produkt", "sikkerhet", "innlogging", "eier"].includes(side)
    ? side : "hjem";
}

// Hver offentlig lenke bærer språket (Codex P2). Navigasjonen her er ordinære
// `href`-er som laster dokumentet på nytt, og etter en reload finnes valget
// bare der det er SKREVET: i lageret — som kan være nektet — eller i URL-en.
// Derfor bygges ingen offentlig lenke for hånd lenger; alle går gjennom denne,
// og `velgSprak` leser leddet i den andre enden.
function offentligUrl(side, ekstra = {}) {
  const p = new URLSearchParams();
  if (side && side !== "hjem") p.set("side", side);
  for (const [n, v] of Object.entries(ekstra)) if (v) p.set(n, v);
  p.set("sprak", sprak());
  return `/?${p.toString()}`;
}

// EIERS VEDTAK 17/9: TESTPERIODE. «Vi må skjule innlogging slik at ikke
// uautoriserte eller nysgjerrige eller nye kunder kan registrere seg, før
// alt er på plass — nå har vi de som er der slik at vi kan teste den.» Og
// presist: «bare skjule den fra offentlig meny», ikke fjerne innloggingen.
// Innloggingssiden finnes (`?side=innlogging`) og de som alt er kunder
// logger inn som før; menyen og forsiden peker ikke dit, og «ny
// bedrift»-kortet (selvregistreringen) står ikke i flaten før dette
// flippes.
//
// 246: BRYTEREN ER EIERENS, I PLATTFORMADMIN (eiers ordre 27/11: «alt må
// betjenes via dashboard … ikke gjennom koden»). Den var en konstant her,
// så å åpne registreringen var en kodeendring og en deploy. Nå leses den
// fra `GET /v1/registrering/valg` før forsiden tegnes. FAIL-CLOSED: svarer
// ikke serveren, eller sier den noe annet enn nøyaktig `true`, er
// registreringen skjult — testperioden er standarden.
export let REGISTRERING_AAPEN = false;
const OFFENTLIGE_LENKER = ["hjem", "produkt", "sikkerhet"];

// Skjemaet står på forsiden; lenka bærer språket som alle andre.
export const kontaktUrl = () => `${offentligUrl("hjem")}#kontakt`;

function offentligTopp(side) {
  // «LOGG INN» STÅR ALLTID ØVERST (eier 28/12): kunden skal ikke måtte
  // huske adressen. Den går til kundens innlogging. At registreringen er
  // stengt, håndheves av ruten (246) — ikke ved å gjemme knappen.
  // «KONTAKT» HOPPER TIL SKJEMAET nederst på forsiden (eier 30/12): det
  // lå der ingen lette.
  const lenker = [...OFFENTLIGE_LENKER, "kontakt", "kunde"];
  const nav = el("nav", { class: "site-hovednav", "aria-label": t("site.nav.hoved") },
    el("ul", {}, lenker.map((nokkel) => {
      const attrs = {
        href: nokkel === "kontakt" ? kontaktUrl() : offentligUrl(nokkel),
        text: t(nokkel === "kunde" ? "site.nav.innlogging" : `site.nav.${nokkel}`),
      };
      if (nokkel === side || (nokkel === "kunde" && side === "innlogging")) {
        attrs["aria-current"] = "page";
      }
      // Bare «Logg inn» er knapp i menyen — ikke den lenken som tilfeldigvis
      // står sist når innloggingen er skjult.
      if (nokkel === "kunde") attrs["data-cta"] = "ja";
      return el("li", {}, el("a", attrs));
    })));
  const topp = el("header", { class: "site-topp" },
    el("div", { class: "site-topp-rad" },
      el("a", { class: "site-logo", href: offentligUrl("hjem"),
        "aria-label": t("site.nav.logo") },
        el("span", { "aria-hidden": "true", text: "D" }),
        el("strong", { text: t("app.navn", "Disponit") })),
      nav,
      sprakvelger()));
  return topp;
}

function katalogseksjon() {
  const sok = (new URLSearchParams(window.location.search).get("q") || "")
    .trim().toLocaleLowerCase(sprak());
  const omrader = OMRADER.map((omrade) => ({
    ...omrade,
    moduler: omrade.moduler.filter((n) =>
      !sok || t(`site.katalog.m${n}.navn`).toLocaleLowerCase(sprak()).includes(sok)),
  })).filter((omrade) => omrade.moduler.length);
  const antall = omrader.reduce((sum, omrade) => sum + omrade.moduler.length, 0);
  // Søket hører til planen og står i den, ikke i toppen av siden. Det er en
  // GET-form: den bygger sin egen URL av feltene sine, så språket må stå
  // som et felt her — ellers mister nettopp søket valget (Codex P2).
  const sokeskjema = el("form", { class: "site-sok", method: "get", action: "/" },
    el("input", { type: "hidden", name: "side", value: "produkt" }),
    el("input", { type: "hidden", name: "sprak", value: sprak() }),
    el("label", { class: "sr-only", for: "site-sokefelt", text: t("site.sok.label") }),
    el("input", { id: "site-sokefelt", name: "q", type: "search",
      placeholder: t("site.sok.placeholder").replace("{antall}", KATALOG_ANTALL),
      value: new URLSearchParams(window.location.search).get("q") || "" }),
    el("button", { type: "submit", text: t("site.sok.knapp") }));
  return el("section", { class: "kort site-section", id: "plan" },
    el("div", { class: "site-section-head" },
      el("div", {},
        el("p", { class: "site-eyebrow", text: t("site.katalog") }),
        el("h2", { text: t("site.katalog_tittel") })),
      el("span", { class: "site-inline-note", text: sok
        ? t("site.sok.resultat").replace("{antall}", antall)
        : t("site.katalog_note").replace("{antall}", KATALOG_ANTALL) })),
    sokeskjema,
    antall === 0 ? el("p", { class: "site-tom", text: t("site.sok.tom") }) :
    el("div", { class: "site-grid site-grid-3" },
      omrader.map((omrade) =>
        el("article", { class: "site-mini-card" },
          el("strong", { text: t(`site.omrade.${omrade.id}`) }),
          el("ul", { class: "site-list site-list-tett" },
            omrade.moduler.map((n) =>
              el("li", { text: t(`site.katalog.m${n}.navn`) })))))));
}
import { siteTilbudMerke } from "./sitekomponenter.js";

// Spørsmålene en kjøper stiller i et møte, i den rekkefølgen de kommer.
// SVARENE ER PÅSTANDER OM SYSTEMET, IKKE SALGSTEKST: hvert av dem har en
// kilde i repoet, og avviker svaret fra kilden, er det svaret som er feil.
// `data_sv` måles mot `docs/DEPLOY.md` og ADR-009 (20.11.2026:
// `disponit-srv` er produksjon, en egen maskin; testene kjører mot en egen
// base med syntetiske data), `kontroll_sv` mot utsendingsveiene (varsler går
// til firmaets egne brukere; tilbud, purring og svar sendes fra firmaets
// postboks av en bruker, og tilbudspåminnelsen er firmaets eget valg), og
// `feil_sv` mot 249 (`frist_forfalt` til administrator og ansvarlig) og
// ukesbrevet (243). Endres et svar her, sjekk kilden først.
// Språkvalget må finnes FØR innlogging: en besøkende som ikke leser norsk
// skal kunne lese tilbudet, ikke bare finne bryteren etterpå — den lå bare i
// `AppShell`, altså bak en økt. En knapp per språk, ikke en `select`, fordi
// det er to valg og begge skal være synlige — da ser man at engelsk FINNES
// uten å åpne noe.
//
// Byttet LAGRER, men LITER IKKE PÅ at lagringen gikk (Codex P2). `lagreSprak`
// svelger et nektet `localStorage` — privat modus, blokkerte tredjeparts-
// cookies, en herdet nettleser — og en `location.reload()` ville da lest
// `index.html` sin `data-sprak="nb"` og gitt norsk tilbake. Nøyaktig de
// brukerne som trenger knappen mest ville sittet fast. Locale-settet lastes
// derfor rett inn i modulen og flaten rendres på nytt: valget lever i økten
// uansett hva lageret svarer, og lagringen er kun det som gjør at det
// overlever et nytt besøk.
// BARE DET SISTE BYTTET FÅR TEGNE (Codex P2). Byttet har TO ventepunkter, ikke
// ett: locale-settet, og så `/ui/oppsett.json` inne i `visInnlogging`. Vernet
// på det første — et nyere valg overtok mens settet ble hentet — slapp et
// forlatt bytte videre inn i det andre, der det rendret ubetinget. Da tegnet
// det over flaten et nyere bytte nettopp bygde, med SITT oppsett-svar: gikk det
// ene kallet gjennom og det andre ikke, avgjorde rekkefølgen om forsiden viste
// innloggingsknappene eller «ikke tilgjengelig», og fokus ble revet til en
// flate som allerede var erstattet.
//
// `byttNr` er den ene sannheten om hvilket bytte som eier flaten — samme regel
// som `omstartNr` i `app.js`, og den bæres HELE veien: `visInnlogging` får
// `gjelderFortsatt` og sjekker den etter sitt eget ventepunkt, rett før den
// rører DOM-en.
//
// Settet bæres med på samme vis, og tas i bruk først der (Codex P2). Byttet
// begynner ikke i det locale-svaret kommer, men i det flaten skiftes: tok vi
// språket i bruk med én gang, sto den norske forsiden merket `lang="en"` helt
// til oppsettskallet var ferdig — og hang det kallet, sto den slik for godt.
let byttNr = 0;

async function byttTil(s) {
  const nr = ++byttNr;
  lagreSprak(s);              // best effort — kan være nektet, og det er greit
  let i18n;
  try {
    i18n = await hentI18n(s);
  } catch {
    // FEILEN SKAL HØRES (#238 P3): en nettverksfeil her ga ubehandlet
    // rejection og NULL tilbakemelding — flaten sto urørt, og brukeren
    // visste ikke om klikket i det hele tatt traff. Statusen bor i
    // språknavets egen live-region: siden som står er fortsatt riktig,
    // så ingenting re-rendres — det sies bare fra, på språket flaten
    // ALT står på (det nye kunne jo ikke hentes).
    if (nr !== byttNr) return;
    const status = document.querySelector(".site-sprak-status");
    if (status) status.textContent = t("ui.sprak.hentefeil");
    return;
  }
  if (nr !== byttNr) return;                // forbigått av et nyere valg
  await visInnlogging({ fokuserSprak: true, i18n,
    gjelderFortsatt: () => nr === byttNr });
}

// `lang` per knapp (Codex P2): etikettene ER på hvert sitt språk, og uten
// dette arver de sidens `lang`. En skjermleser på den norske forsiden ville
// da uttalt «English» med norsk uttale — og etter byttet «Norsk» med engelsk.
// Det er nøyaktig de to kontrollene en bruker trenger for å komme seg UT av
// et språk de ikke forstår, så de er de siste som tåler å bli lest feil.
// Attributtet står på knappen, ikke på `<nav>`: `aria-label`-en der er på
// sidens språk, mens hver etikett er på sitt eget.
function sprakvelger() {
  const valgt = sprak();
  return el("nav", { class: "site-sprak", "aria-label": t("ui.sprak") },
    // Live-region for byttefeil (#238 P3): tom til noe går galt, og
    // høflig — et mislykket språkbytte er ikke en alarm.
    el("span", { class: "site-sprak-status", "aria-live": "polite" }),
    ["nb", "en"].map((s) => {
      const knapp = el("button", {
        type: "button",
        lang: s,
        class: s === valgt ? "site-sprak-knapp valgt" : "site-sprak-knapp",
        text: t(`ui.sprak.${s}`),
      });
      if (s === valgt) knapp.setAttribute("aria-current", "true");
      else knapp.addEventListener("click", () => { byttTil(s); });
      return knapp;
    }));
}

const SPORSMAL = [
  ["site.svar.hvem_sp", "site.svar.hvem_sv"],
  ["site.svar.kontroll_sp", "site.svar.kontroll_sv"],
  ["site.svar.feil_sp", "site.svar.feil_sv"],
  ["site.svar.data_sp", "site.svar.data_sv"],
  ["site.svar.start_sp", "site.svar.start_sv"],
];

// INGEN MODUL- ELLER FASESTATUS PÅ DEN PUBLIKE FORSIDEN. Statusen er ekte og
// bindende, men den hører hjemme bak innlogging: for en besøkende var det
// første tallet på siden «0/45 moduler i drift», og fire av fem seksjoner
// handlet om hva som ikke var levert ennå. Modulregisteret, produktfasene og
// KPI-ene ligger nå på adminflaten (`flater/admin.js`), der de er
// scope-gatede og leses av dem som faktisk styrer utrullingen.
// Forsiden svarer på hva Disponit GJØR for en bedrift.

// Navnet på en leverandør kommer fra locale, ikke fra id-en. Mangler nøkkelen,
// vises id-en RÅ — synlig, ikke stille borte: en vert som legger til en
// leverandør vi ikke har oversatt ennå skal få en knapp som virker og et navn
// som avslører at teksten mangler.
function leverandornavn(id) {
  return t(`site.login.provider.${id}`, id);
}

// PRØVEPERIODENS LENGDE ER EIERENS INNSTILLING (236), ikke et tall i
// teksten. Noden tegnes med den korte formen («Prøv gratis») og får tallet
// når serveren har svart; svarer den ikke, står den korte formen — den er
// sann uansett hva eieren har valgt.
function medProvedogn(node, nokkel, velger) {
  const maal = velger ? node.querySelector(velger) : node;
  hentRegistreringsvalg().then((d) => {
    if (maal && d && Number.isInteger(d.prove_dogn)) {
      maal.textContent = t(nokkel).replace("{n}", String(d.prove_dogn));
    }
  }).catch(() => {});
  return node;
}

function loginKort(providere, visning, tittel, tekst, knapp, retursti) {
  const kort = el("article", { class: "kort site-login-card" },
    el("h2", { text: tittel }),
    el("p", { text: tekst }));

  const liste = Array.isArray(providere) ? providere : (providere ? [providere] : []);
  if (liste.length) {
    // ÉN KNAPP PER LEVERANDØR, ikke en nedtrekksliste. Eier: «så vi kan begge
    // deler, google account og microsof 365». Et valg mellom to ting er to
    // knapper — et nedtrekk ville lagt et klikk og en skjult tilstand mellom
    // brukeren og handlingen, og forsidens stående prinsipp er færrest mulig
    // klikk til produktet.
    //
    // ER DET BARE ÉN, STÅR DEN UTEN NAVN. «Logg inn som kunde» + «Åpne
    // kundeflate» er allerede klart; «Åpne kundeflate med Google» er støy når
    // Google er eneste vei. Navnet kommer først når det faktisk er et valg.
    const alene = liste.length === 1;
    const rad = el("div", { class: "innlogging-valg" });
    for (const p of liste) {
      const form = el("form", { class: "innlogging-form", method: "post",
        action: "/v1/oidc/start" });
      // Retursti-en er den siste offentlige navigasjonen: språket må bli med
      // over OIDC-runden, ellers står skallet på `data-sprak="nb"` etter
      // innlogging for den som ikke kan lagre valget. `trygg_retursti`
      // beholder query-strengen på en lokal path-referanse, så leddet
      // overlever turen.
      form.append(
        el("input", { type: "hidden", name: "provider_id", value: p }),
        el("input", { type: "hidden", name: "retursti",
          value: retursti || `/?visning=${visning}&sprak=${sprak()}` }),
        el("button", { type: "submit", class: "knapp primar",
          text: alene ? knapp
            : t("site.login.med_provider")
              .replace("{knapp}", knapp)
              .replace("{leverandor}", leverandornavn(p)) }));
      rad.append(form);
    }
    kort.append(rad);
  } else {
    kort.append(Feiltilstand({ tittel: t("ui.feil_tittel"),
      tekst: t("ui.logg_inn_utilgjengelig") }));
  }
  return kort;
}

function tilbudseksjon() {
  return el("section", { class: "site-section site-tilbud" },
    el("div", { class: "site-section-head" }, el("div", {},
      el("p", { class: "site-eyebrow", text: t("site.tilbud") }),
      el("h2", { text: t("site.tilbud_tittel") }))),
    /* `site.hero.tilbud` er hele tilbudsbeskrivelsen, og den er nettopp IKKE
       en funksjon av utrullingen — derfor står den utenfor
       `site.hero.tekst_*` (se `plattformdata.js`). Nøkkelen var voktet i
       locale og i unit, men kalt fra ingen flate: kontrakten sto død, og
       prosaen nådde ingen besøkende (Cursor P2). Den hører hjemme her, rett
       over områdene den ramser opp, og rendres uansett utrullingstilstand. */
    el("p", { class: "site-tilbud-ingress", text: t("site.hero.tilbud") }),
    // SANT OM HVOR LANGT DET ER KOMMET (eier 5/12: «Ok rett»). De fire
    // delene under er bygget og kjører i plattformen, men sidene der en
    // kunde styrer dem er ikke åpnet. Merket sier «Bygget», ikke
    // «Tilgjengelig», og setningen her sier resten.
    el("p", { class: "muted", text: t("site.tilbud.status_note") }),
    el("div", { class: "site-grid site-grid-2" }, TILBUD.map((post, indeks) =>
      el("article", { class: "site-feature" },
        el("span", { class: "site-feature-nr", "aria-hidden": "true",
          text: String(indeks + 1).padStart(2, "0") }),
        el("div", {},
          el("div", { class: "site-module-head" },
            el("h3", { text: t(post.navn_nokkel) }),
            siteTilbudMerke(erTilgjengelig(post.id))),
          el("p", { text: t(post.tekst_nokkel) }))))));
}

// FELLES INNBOKS — kundetypen eier pekte ut 20.11.2026: bedrifter med 5–30
// ansatte på Microsoft 365 som deler post@, kundeservice@ eller ordre@.
// Seksjonen viser de tre tingene en assistent i den enkeltes egen innboks
// ikke gir dem: én kø der man ser hvem som har saken, fullmakter for hva
// som kan sendes, og et spor som kan vises fram. Hvert punkt er noe
// produktet GJØR i dag (M-6, M-17, 225) — ikke et løfte.
function fellesinnboksSeksjon() {
  return el("section", { class: "site-section site-prinsipper site-felles",
    "aria-labelledby": "felles-tittel" },
    el("div", { class: "site-section-head" }, el("div", {},
      el("p", { class: "site-eyebrow", text: t("site.felles.kicker") }),
      el("h2", { id: "felles-tittel", text: t("site.felles.tittel") }))),
    el("p", { class: "site-tilbud-ingress", text: t("site.felles.ingress") }),
    el("div", { class: "site-prinsipp-grid" },
      ["ko", "fullmakt", "spor"].map((n, indeks) =>
        el("article", { class: "site-prinsipp" },
          el("span", { "aria-hidden": "true",
            text: String(indeks + 1).padStart(2, "0") }),
          el("h3", { text: t(`site.felles.${n}_tittel`) }),
          el("p", { text: t(`site.felles.${n}_tekst`) })))),
    el("p", { class: "muted site-felles-note", text: t("site.felles.note") }));
}

// HVA KUNDEN FÅR, seks ting — hver av dem noe produktet GJØR i dag
// (237–245), ikke et løfte.
function fristvaktSeksjon() {
  return el("section", { class: "site-section site-prinsipper",
    "aria-labelledby": "fristvakt-tittel" },
    el("div", { class: "site-section-head" }, el("div", {},
      el("p", { class: "site-eyebrow", text: t("site.frist.kicker") }),
      el("h2", { id: "fristvakt-tittel", text: t("site.frist.tittel") }))),
    el("p", { class: "site-tilbud-ingress", text: t("site.frist.ingress") }),
    el("div", { class: "site-prinsipp-grid" },
      ["bransje", "slik", "ansvar", "ukesbrev", "kalender", "rapport"]
        .map((n, indeks) =>
          el("article", { class: "site-prinsipp" },
            el("span", { "aria-hidden": "true",
              text: String(indeks + 1).padStart(2, "0") }),
            el("h3", { text: t(`site.frist.${n}_tittel`) }),
            el("p", { text: t(`site.frist.${n}_tekst`) })))));
}

// MER ENN FRISTER (eier 5/12: «oppdater offentlig forside og andre
// offentlige sider»; eier 25/12: «oppdater forsiden med det vi nå har som
// tilbyr kundene»). Femten tjenester som hver kunde har i menyen i dag,
// under de SAMME fire overskriftene som menyen bruker (`MENYGRUPPER` i
// `sitekart.js`): den som har lest forsiden, kjenner seg igjen etter
// innlogging. E-post og kundeservice står ikke her — de er den felles
// innboksen, som har sin egen seksjon. Samme regel som seksjonene over:
// hvert punkt er noe produktet GJØR i dag, ikke et løfte.
export const MER = [
  { id: "kunder", tjenester: ["kundevakt", "vakter", "tilbud", "jobber"] },
  { id: "penger", tjenester: ["utestaende", "pengeflyt", "kontosjekk", "avtaler"] },
  { id: "hverdag", tjenester: ["ansatte", "moter", "maler"] },
  { id: "trygghet", tjenester: ["avvik", "risiko", "personvern", "beredskap"] },
];
// Ett ikon per overskrift, det samme på forsiden som i kundens meny.
const GRUPPEIKON = { frister: "frister", kunder: "samtale",
  penger: "kvittering", hverdag: "folk", trygghet: "vakt" };

function merSeksjon() {
  return el("section", { class: "site-section site-prinsipper",
    "aria-labelledby": "mer-tittel" },
    el("div", { class: "site-section-head" }, el("div", {},
      el("p", { class: "site-eyebrow", text: t("site.mer.kicker") }),
      el("h2", { id: "mer-tittel", text: t("site.mer.tittel") }))),
    el("p", { class: "site-tilbud-ingress", text: t("site.mer.ingress") }),
    MER.map((gruppe) =>
      el("div", { class: "site-mer-gruppe" },
        el("div", { class: "site-mer-hode" },
          el("span", { class: "site-mer-ikon", "aria-hidden": "true" },
            ikon(GRUPPEIKON[gruppe.id], { storrelse: 22 })),
          el("h3", { class: "site-mer-gruppenavn",
            text: t(`ui.nav.gruppe.${gruppe.id}`) })),
        el("div", { class: "site-prinsipp-grid" },
          gruppe.tjenester.map((n) =>
            el("article", { class: "site-prinsipp" },
              el("h4", { text: t(`site.mer.${n}_tittel`) }),
              el("p", { text: t(`site.mer.${n}_tekst`) })))))));
}

// SLIK SER DET UT (eier 28/12): fire sider av produktet, ett bilde om
// gangen. Hun velger selv — ingenting ruller av seg selv. Bildene og
// tekstene er de samme som på Produktet (`site.vis.*`), oppdiktede data.
function slikSerDetUt() {
  const sider = [["frister", 960], ["kunder", 960], ["penger", 930],
    ["trygghet", 780]];
  const bilde = el("img", { class: "site-demo-bilde", width: "1350" });
  const tekst = el("p", { class: "site-demo-tekst" });
  const knapper = sider.map(([n]) => el("button", { type: "button",
    class: "site-demo-valg", "aria-pressed": "false" },
    el("span", { class: "site-mer-ikon", "aria-hidden": "true" },
      ikon(GRUPPEIKON[n], { storrelse: 20 })),
    el("span", { text: t(`site.vis.${n}.tittel`) })));
  const vis = (i) => {
    const [n, hoyde] = sider[i];
    bilde.setAttribute("src", `/ui/bilder/produkt-${n}-${sprak()}.webp`);
    bilde.setAttribute("height", String(hoyde));
    bilde.setAttribute("alt", t(`site.vis.${n}.alt`));
    tekst.textContent = t(`site.vis.${n}.tekst`);
    knapper.forEach((k, j) => k.setAttribute("aria-pressed", j === i ? "true" : "false"));
  };
  knapper.forEach((k, i) => k.addEventListener("click", () => vis(i)));
  vis(0);
  return el("section", { class: "site-section site-demo",
    "aria-labelledby": "demo-tittel" },
    el("div", { class: "site-section-head" }, el("div", {},
      el("p", { class: "site-eyebrow", text: t("site.demo.kicker") }),
      el("h2", { id: "demo-tittel", text: t("site.demo.tittel") }))),
    el("div", { class: "site-demo-rute" },
      el("div", { class: "site-demo-valgliste" }, ...knapper, tekst),
      el("div", { class: "site-hero-ramme site-demo-ramme" },
        el("span", { class: "site-hero-prikker", "aria-hidden": "true" },
          el("i"), el("i"), el("i")), bilde)));
}

// HVEM STÅR BAK, OG ET SKJEMA TIL OSS (eier 28/12: «uten å skrive vår
// e-postadresse, kun at det fylles et skjema fra kunden til oss»). Ingen
// adresse står på siden — da slipper vi spam. Meldingen lagres (289) og
// leses i plattformadmin under «Henvendelser».
//
// `nettside` er feltet ingen ser: et menneske lar det stå tomt, en robot
// fyller det ut, og serveren lagrer da ingenting. Det er skjult for
// skjermlesere og tatt ut av tabulatorrekkefølgen.
export function kontaktSeksjon() {
  const felt = (id, nokkel, attrs = {}, tag = "input") => {
    const inn = el(tag, { id: `kontakt-${id}`, name: id, class: "felt-inp",
      ...attrs });
    return { inn, rad: el("div", { class: "felt" },
      el("label", { for: `kontakt-${id}`, text: t(nokkel) }), inn) };
  };
  const navn = felt("navn", "site.kontakt.navn",
    { autocomplete: "name", maxlength: "120", required: "" });
  const svar = felt("svar_til", "site.kontakt.svar_til",
    { type: "email", autocomplete: "email", inputmode: "email",
      maxlength: "200", required: "" });
  const firma = felt("firma", "site.kontakt.firma",
    { autocomplete: "organization", maxlength: "160" });
  const melding = felt("melding", "site.kontakt.melding",
    { rows: "5", maxlength: "4000", required: "" }, "textarea");
  const felle = el("input", { type: "text", name: "nettside", tabindex: "-1",
    autocomplete: "off", class: "site-kontakt-felle", "aria-hidden": "true" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("site.kontakt.send") });
  const status = el("p", { class: "melding", role: "status", hidden: true });
  const si = (nokkel, feil) => {
    status.hidden = false;
    status.classList.toggle("feil", feil);
    status.textContent = t(nokkel);
  };
  const skjema = el("form", { class: "site-kontakt-skjema", novalidate: "" },
    el("div", { class: "kt-to" }, navn.rad, svar.rad),
    firma.rad, melding.rad, felle,
    el("p", { class: "muted site-kontakt-note", text: t("site.kontakt.note") }),
    el("div", { class: "knapperad" }, knapp), status);
  skjema.addEventListener("submit", (e) => {
    e.preventDefault();
    const mangler = [navn, svar, melding].find((f) => !f.inn.value.trim());
    if (mangler) {
      si("site.kontakt.feil.mangler", true);
      mangler.inn.focus();
      return;
    }
    // BARE EN E-POSTADRESSE (eier 30/12: feltet godtok «s»). Samme form
    // som serveren krever: noe@noe.xx, uten mellomrom.
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(svar.inn.value.trim())) {
      si("site.kontakt.feil.epost", true);
      svar.inn.setAttribute("aria-invalid", "true");
      svar.inn.focus();
      return;
    }
    svar.inn.removeAttribute("aria-invalid");
    knapp.disabled = true;
    sendKontakt({ navn: navn.inn.value, svar_til: svar.inn.value,
      firma: firma.inn.value, melding: melding.inn.value,
      nettside: felle.value })
      .then(() => {
        // Takken står igjen der skjemaet sto, og får fokus.
        const takk = el("p", { class: "banner info", role: "status",
          tabindex: "-1", text: t("site.kontakt.takk") });
        skjema.replaceWith(takk);
        takk.focus();
      })
      .catch((feil) => {
        knapp.disabled = false;
        si(feil && feil.status === 429 ? "site.kontakt.feil.for_mange"
          : feil && feil.status === 400 ? "site.kontakt.feil.epost"
            : "site.kontakt.feil.sending", true);
      });
  });
  return el("section", { class: "site-section site-kontakt", id: "kontakt",
    "aria-labelledby": "kontakt-tittel" },
    el("div", { class: "site-kontakt-tekst" },
      el("p", { class: "site-eyebrow", text: t("site.kontakt.kicker") }),
      el("h2", { id: "kontakt-tittel", text: t("site.kontakt.tittel") }),
      el("p", { text: t("site.kontakt.tekst") })),
    skjema);
}

// NORDLYSET (eier 2/1-2027). Den siste setningen i hovedoverskriften lyser
// i nordlysets farger; resten står hvit. Teksten er den samme — delingen
// er bare et `<span>`, så skjermleseren leser én overskrift.
function tittelMedLys(tekst) {
  const kutt = tekst.indexOf(". ");
  if (kutt < 0) return el("h1", { text: tekst });
  return el("h1", {}, tekst.slice(0, kutt + 2),
    el("span", { class: "site-lys", text: tekst.slice(kutt + 2) }));
}

// Himmelen bak hele den offentlige flaten: fire lysbånd som driver sakte.
// Ren pynt — skjult for skjermlesere, og står stille for den som har bedt
// om mindre bevegelse (regelen i tokens.css).
function himmel() {
  return el("div", { class: "site-himmel", "aria-hidden": "true" },
    el("i"), el("i"), el("i"), el("i"));
}

// Seksjonene glir inn når de kommer til syne. Uten `IntersectionObserver`,
// eller når brukeren har bedt om mindre bevegelse, står alt synlig fra
// start: ingenting skjules før vi vet at det kan vises igjen.
function glirInn(hoved) {
  const stille = window.matchMedia
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (stille || typeof window.IntersectionObserver !== "function") return;
  const vakt = new window.IntersectionObserver((treff) => {
    for (const ett of treff) {
      if (!ett.isIntersecting) continue;
      ett.target.setAttribute("data-rull", "inne");
      vakt.unobserve(ett.target);
    }
  }, { rootMargin: "0px 0px -8% 0px" });
  [...hoved.children].slice(1).forEach((barn) => {
    barn.setAttribute("data-rull", "vent");
    vakt.observe(barn);
  });
}

function hjemSide() {
  return [
    el("section", { class: "site-home-hero" },
      el("div", { class: "site-home-copy" },
        el("p", { class: "site-eyebrow", text: t("site.home.kicker") }),
        tittelMedLys(t("site.home.tittel")),
        el("p", { class: "site-home-ingress", text: t("site.home.ingress") }),
        el("div", { class: "site-home-handlinger" },
          // DEN PRIMÆRE HANDLINGEN ER Å PRØVE, ikke å lese mer. Den gamle
          // primærknappen gikk til `tjenester` — en informasjonsside — så
          // en besøkende som VILLE begynne, fant ingen vei dit. Den står
          // fortsatt, som sekundær.
          // I testperioden (REGISTRERING_AAPEN=false) er primærhandlingen
          // katalogen igjen — «prøv» ville ledet til en registrering som
          // er skjult.
          REGISTRERING_AAPEN
            ? medProvedogn(el("a", { class: "knapp primar",
                href: offentligUrl("innlogging"),
                text: t("site.home.cta_prov_kort") }), "site.home.cta_prov")
            : el("a", { class: "knapp primar", href: offentligUrl("produkt"),
                text: t("site.home.cta") }),
          REGISTRERING_AAPEN
            ? el("a", { class: "site-tekstlenke", href: offentligUrl("produkt"),
                text: t("site.home.cta") })
            : el("a", { class: "site-tekstlenke", href: offentligUrl("sikkerhet"),
                text: t("site.home.cta_sikkerhet") }))),
      // TOPPEN VISER PRODUKTET (eier 28/12: «profesjonell side»): et
      // skjermbilde av kundens oversikt i en vindusramme, med oppdiktede
      // data. Ett bilde per språk.
      el("figure", { class: "site-hero-bilde" },
        el("div", { class: "site-hero-ramme" },
          el("span", { class: "site-hero-prikker", "aria-hidden": "true" },
            el("i"), el("i"), el("i")),
          el("img", { alt: t("site.home.hero_alt"),
            src: `/ui/bilder/hero-oversikt-${sprak()}.webp`,
            width: "1920", height: "1200" })),
        el("figcaption", { text: t("site.vis.note") }))),
    // HELE PAKKEN RETT UNDER TOPPEN (eier 27/12): fristene og menyens fire
    // overskrifter, hver med sitt ikon. Ikon, tittel og tekst er tre
    // SØSKEN — raden er et grid, og bare direkte barn blir grid-elementer.
    el("aside", { class: "site-kontrollbevis",
      "aria-label": t("site.home.pakke.tittel") },
      el("p", { class: "site-kontrollbevis-label", text: t("site.home.pakke.label") }),
      el("h2", { text: t("site.home.pakke.tittel") }),
      el("ol", { class: "site-kontrollflyt" },
        ["frister", "kunder", "penger", "hverdag", "trygghet"].map((gruppe) =>
          el("li", {},
            el("span", { class: "site-kontrollflyt-nr", "aria-hidden": "true" },
              ikon(GRUPPEIKON[gruppe], { storrelse: 22 })),
            el("strong", { text: t(`site.home.pakke.${gruppe}.tittel`) }),
            el("p", { text: t(`site.home.pakke.${gruppe}.tekst`) }))))),
    slikSerDetUt(),
    fristvaktSeksjon(),
    merSeksjon(),
    el("section", { class: "site-driftstatus", "aria-labelledby": "driftstatus-tittel" },
      el("p", { class: "site-driftstatus-merke", text: t("site.home.status.merke") }),
      el("div", {},
        el("h2", { id: "driftstatus-tittel", text: t("site.home.status.tittel") }),
        el("p", { text: t(heroTekstNokkel()) }))),
    tilbudseksjon(),
    kontaktSeksjon(),
    el("section", { class: "site-bunn-cta" },
      el("div", {}, el("p", { class: "site-eyebrow", text: t("site.cta.kicker") }),
        el("h2", { text: t("site.cta.tittel") })),
      el("a", { class: "knapp primar", href: offentligUrl("produkt"),
        text: t("site.home.cta") })),
  ];
}

// OM PRODUKTET VISER PRODUKTET (eier 27/12, etter en konkurrents side): hver
// påstand står ved siden av et skjermbilde av siden den gjelder, og under
// ligger ett kort per tjeneste. Bildene er tatt av de ekte flatene med
// oppdiktede data (`site.vis.note` sier det), ett sett per språk. Gruppene
// er menyens egne — `PRODUKTKORT` følger `MENYGRUPPER` i `sitekart.js`.
const PRODUKTKORT = [
  ["frister", ["lovfrister"]],
  ["kunder", ["innboks", "kundevakt", "kundetilbud", "jobber", "vakter"]],
  ["penger", ["utestaende", "pengeflyt", "kontosjekk", "avtaler"]],
  ["hverdag", ["ansatte", "moter", "brevmaler"]],
  ["trygghet", ["avvik", "risiko", "gdpr", "beredskap"]],
];
const gruppenavn = (g) => t(g === "frister"
  ? "site.home.pakke.frister.tittel" : `ui.nav.gruppe.${g}`);

// Påstand og skjermbilde side om side. `width`/`height` står på bildet så
// siden ikke hopper når det lastes. Bildene finnes i ett sett per språk.
function visBlokk({ kicker, tittel, tekst, alt, bilde, hoyde, tittelId }) {
  return el("article", { class: "site-vis" },
    el("div", { class: "site-vis-tekst" },
      el("p", { class: "site-eyebrow", text: kicker }),
      el("h2", tittelId ? { id: tittelId, text: tittel } : { text: tittel }),
      el("p", { text: tekst })),
    el("img", { class: "site-vis-bilde", alt,
      src: `/ui/bilder/${bilde}-${sprak()}.webp`,
      width: "1350", height: String(hoyde) }));
}
const punktkort = (kicker, prefiks) =>
  el("article", { class: "site-mini-card site-pk" },
    kicker ? el("p", { class: "site-eyebrow", text: kicker }) : null,
    el("h3", { text: t(`${prefiks}.navn`) }),
    el("ul", { class: "site-list site-list-tett" },
      [1, 2, 3].map((nr) => el("li", { text: t(`${prefiks}.p${nr}`) }))));

function produktSide() {
  return [
    sideIntroduksjon("site.problem", "site.problem_tittel", "site.problem_tekst"),
    // ÉN BOLK PER OVERSKRIFT I MENYEN: påstand og skjermbilde, så kortene
    // for tjenestene under den overskriften.
    el("section", { class: "site-vis-liste" },
      PRODUKTKORT.map(([n, ider]) => el("div", { class: "site-tj-bolk" },
        visBlokk({ kicker: gruppenavn(n), tittel: t(`site.vis.${n}.tittel`),
          tekst: t(`site.vis.${n}.tekst`), alt: t(`site.vis.${n}.alt`),
          bilde: `produkt-${n}`, tittelId: `pk-${n}`,
          hoyde: n === "trygghet" ? 780 : n === "penger" ? 930 : 960 }),
        el("div", { class: "site-grid site-grid-3" },
          ider.map((id) => punktkort(null, `site.pk.${id}`))))),
      el("p", { class: "muted site-vis-note", text: t("site.vis.note") })),
    fellesinnboksSeksjon(),
    // KATALOGEN ER PLANEN, IKKE TILBUDET (eier 5/12: «Under utvikling,
    // målet er å bygge alt etter hvert … ett og ett, og vi tester»). Den
    // står etter alt som kan brukes i dag.
    katalogseksjon(),
    svarseksjon(),
    kontaktSeksjon(),
  ];
}

// `erstatninger` fyller inn plassholdere i tittelen, slik at sidetitler som
// teller katalogen henter tallet fra katalogen selv og ikke fra en tekst som
// må vedlikeholdes for hånd (Codex P2).
function sideIntroduksjon(kicker, tittel, tekst, erstatninger) {
  const tittelTekst = Object.entries(erstatninger || {}).reduce(
    (tekst, [plassholder, verdi]) => tekst.replace(plassholder, verdi), t(tittel));
  return el("header", { class: "site-sideintro" },
    el("p", { class: "site-eyebrow", text: t(kicker) }),
    el("h1", { text: tittelTekst }),
    el("p", { class: "site-hero-text", text: t(tekst) }));
}

function svarseksjon() {
  return el("section", { class: "site-section site-sporsmal" },
    el("p", { class: "site-eyebrow", text: t("site.svar") }),
    el("h2", { text: t("site.svar_tittel") }),
    el("dl", {}, SPORSMAL.map(([sp, sv]) => el("div", {},
      el("dt", { text: t(sp) }), el("dd", { text: t(sv) })))));
}

// SIKKERHET VISER DET DEN PÅSTÅR (eier 27/12): tre påstander med hvert sitt
// skjermbilde, og seks kort med det som faktisk er gjort. Hvert punkt har
// en kilde i repoet — rollene i `ROLLE_TIL_SCOPES`, skillet i RLS og
// nabofirma-portene, innloggingen i `/ui/oppsett.json`.
const SIKKERHETSBILDER = [["roller", 960], ["innlogging", 376], ["spor", 960]];
const SIKKERHETSKORT = ["skille", "roller", "innlogging", "sending", "drift",
  "data"];

function sikkerhetSide() {
  return [
    sideIntroduksjon("site.security.kicker", "site.security.tittel", "site.security.tekst"),
    el("section", { class: "site-vis-liste" },
      SIKKERHETSBILDER.map(([n, hoyde]) => visBlokk({
        kicker: t(`site.sik.${n}.kicker`), tittel: t(`site.sik.${n}.tittel`),
        tekst: t(`site.sik.${n}.tekst`), alt: t(`site.sik.${n}.alt`),
        bilde: `sikkerhet-${n}`, hoyde })),
      el("p", { class: "muted site-vis-note", text: t("site.vis.note") })),
    el("section", { class: "site-section", "aria-labelledby": "sk-tittel" },
      el("div", { class: "site-section-head" }, el("div", {},
        el("p", { class: "site-eyebrow", text: t("site.sk.kicker") }),
        el("h2", { id: "sk-tittel", text: t("site.sk.tittel") }))),
      el("div", { class: "site-grid site-grid-3" },
        SIKKERHETSKORT.map((id) => punktkort(null, `site.sk.${id}`)))),
    svarseksjon(),
  ];
}

// INVITASJONSLENKEN LANDER HER når den inviterte ikke er logget inn — og
// det er hun som regel ikke. Før dette (funnet av eier 20.11.2026) viste
// lenken bare forsiden: ingenting sa at hun var invitert, og logget hun
// inn fra forsiden, bar returstien verken firmaet eller invitasjonen. Hun
// endte på oversikten, og lenken så ut til å ikke virke.
//
// Returstien er NØYAKTIG adressen hun kom fra. `trygg_retursti` beholder
// query-strengen på en lokal sti, så `t` og `k` overlever innloggingen og
// `blimed`-flaten tar over på den andre siden.
export function lesInvitasjonslenke(sok) {
  const q = new URLSearchParams(sok || "");
  if (q.get("visning") !== "blimed") return null;
  const tenant = (q.get("t") || "").trim();
  const token = (q.get("k") || "").trim();
  return tenant && token ? { tenant, token } : null;
}

function invitasjonsSide(provider, inv) {
  const retur = `/?visning=blimed&t=${encodeURIComponent(inv.tenant)}`
    + `&k=${encodeURIComponent(inv.token)}&sprak=${sprak()}`;
  return [
    sideIntroduksjon("site.invitasjon.kicker", "site.invitasjon.tittel",
      "site.invitasjon.tekst", { "{firma}": inv.tenant }),
    el("section", { class: "site-grid" },
      loginKort(provider, "blimed",
        t("site.invitasjon.kort_tittel"), t("site.invitasjon.kort_tekst"),
        t("site.invitasjon.knapp"), retur)),
  ];
}

function innloggingSide(provider, hvem = "kunde") {
  if (hvem === "eier") {
    return [
      sideIntroduksjon("site.login.kicker", "site.login.tittel", "site.login.tekst"),
      el("section", { class: "site-grid site-login-en" },
        loginKort(provider, "admin", t("site.login.admin_tittel"),
          t("site.login.admin_tekst"), t("site.login.admin_knapp"))),
    ];
  }
  return [
    sideIntroduksjon("site.login.kicker", "site.login.tittel", "site.login.tekst"),
    // NY BEDRIFT FØRST, og alene på sin egen rad.
    //
    // EIERS FUNN: «hvor kan man registrere ny kunde? En ny kunde vel må gå
    // gjennom offentlig side for å registrere seg.» Siden hadde bare to
    // kort, begge for noen som ALLEREDE er kunde. Maskineriet virket — en
    // ny person som klikket «Logg inn» havnet faktisk på
    // registreringsskjemaet, fordi hun ikke har noe medlemskap — men hun
    // måtte GJETTE at innlogging var måten å registrere seg på. Det er
    // ikke en selvbetjent vei; det er en skjult en.
    //
    // Kortet bruker samme `loginKort` som de to andre: registrering ER en
    // innlogging, fordi identiteten må bevises FØR et firma kan knyttes
    // til den. Forskjellen er hvor hun lander etterpå — `retursti`-en
    // peker på registreringsflaten i stedet for kundeadmin.
    // Selvregistreringen står bare i flaten når registreringen er åpen
    // (eiers vedtak 17/9, se REGISTRERING_AAPEN). Skillet «allerede
    // kunde?» gir bare mening over det kortet.
    REGISTRERING_AAPEN ? el("section", { class: "site-grid" },
      medProvedogn(loginKort(provider, "firmaregistrering",
        t("site.login.ny_tittel_kort"), t("site.login.ny_tekst"),
        t("site.login.ny_knapp")), "site.login.ny_tittel", "h2")) : null,
    REGISTRERING_AAPEN
      ? el("h2", { class: "site-login-skille", text: t("site.login.alt_kunde") })
      : null,
    el("section", { class: "site-grid site-login-en" },
      loginKort(provider, "kundeadmin", t("site.login.kunde_tittel"),
        t("site.login.kunde_tekst"), t("site.login.kunde_knapp"))),
    // Den som ikke er kunde ennå, har en vei videre herfra.
    el("p", { class: "site-login-uten" }, `${t("site.login.uten_konto")} `,
      el("a", { href: kontaktUrl(), text: t("site.login.uten_konto_lenke") })),
  ];
}

// Adresselinja skal si hvilket språk siden faktisk står på. Byttet skjer uten
// navigasjon, så uten dette pekte URL-en fortsatt på det forrige språket: en
// oppdatering (F5) eller en lenke kopiert ut av adressefeltet leser ingen
// minnetilstand, og med nektet lagring falt begge tilbake til norsk.
// `replaceState` og ikke `pushState`: et språkbytte er ikke et nytt sted i
// historikken, og «tilbake» skal føre dit brukeren kom fra.
// De fem offentlige sidene byttet bare kroppen; tittelen ble stående som den
// statiske `Disponit` fra `index.html` (Codex P2). Da sier verken fanen,
// historikken eller skjermleserens sideannonsering hvilken av dem som er åpen
// — fem åpne faner het det samme, og «tilbake» var et gjett. Tittelen settes
// derfor per rute, av samme navn som står i navigasjonen: det brukeren klikket
// på, er det siden heter. Mønsteret ligger i locale-settet, ikke her — også en
// tittel er visningstekst (RUTINER pkt. 5).
function settDokumenttittel(side) {
  document.title = t("site.dokumenttittel", "{side} – {app}")
    .replace("{side}", t(`site.nav.${side}`))
    .replace("{app}", t("app.navn", "Disponit"));
}

function offentligBunn() {
  // BUNNEN HAR DE SAMME TRE SIDENE SOM TOPPEN (28/12), og året.
  return el("footer", { class: "site-footer" },
    el("div", { class: "site-footer-merke" },
      el("strong", { text: t("app.navn", "Disponit") }),
      el("p", { text: t("site.footer.tekst") })),
    el("nav", { class: "site-footer-nav", "aria-label": t("site.footer.nav") },
      [...OFFENTLIGE_LENKER.map((n) => el("a", { href: offentligUrl(n),
        text: t(`site.nav.${n}`) })),
      el("a", { href: kontaktUrl(), text: t("site.nav.kontakt") })]),
    el("p", { class: "site-footer-aar",
      text: `© ${new Date().getFullYear()} ${t("app.navn", "Disponit")}` }));
}

// `gjelderFortsatt` er kallerens rett til å tegne, målt ETTER ventepunktet
// under: den som kalte kan ha blitt forbigått mens oppsettet ble hentet, og et
// forlatt kall skal da trekke seg stille i stedet for å skrive over flaten som
// står. Uten opsjonen tegner flaten alltid — det er riktig for førstelasten og
// for `tilInnlogging`, som ikke konkurrerer med noen.
//
// `i18n` er et hentet, men ikke ibruktatt locale-sett fra `hentI18n`. Det tas i
// bruk her, ett skritt før treet bygges, slik at språket og flaten som bærer
// det skifter i samme omgang. Uten opsjonen står språket som det står — riktig
// for `tilInnlogging`, som ikke bytter språk i det hele tatt.
export async function visInnlogging(opsjoner = {}) {
  const gjelderFortsatt = opsjoner.gjelderFortsatt || (() => true);
  const app = document.getElementById("app");
  let provider = [];
  // Miljøet avgjør om forsiden kan LOVE noe, og leses fail-closed: bare den
  // eksakte strengen teller, så et manglende felt eller en feilet henting
  // koster et løfte i stedet for å gi et. Svaret bæres som LOKAL variabel her
  // og skrives til modulglobalen først nedenfor — se der for hvorfor.
  let iProduksjon = false;
  // Hentes SAMTIDIG med oppsettet, så forsiden ikke venter en runde til.
  const aapen = hentJson("/v1/registrering/valg")
    .then((d) => !!d && d.registrering_aapen === true).catch(() => false);
  try {
    const o = await hentJson("/ui/oppsett.json");
    // `providere` er den nye kontrakten; `provider_id` beholdes for en eldre
    // server (og betyr da «den eneste»). Rekkefølgen er serverens — den er
    // rekkefølgen på verten, altså den eier har bestemt.
    provider = Array.isArray(o && o.providere)
      ? o.providere.filter((x) => typeof x === "string" && x)
      : (o && typeof o.provider_id === "string" && o.provider_id
        ? [o.provider_id] : []);
    iProduksjon = o && o.miljo === "produksjon";
  } catch {
    provider = [];
    iProduksjon = false;
  }
  const registreringAapen = await aapen;
  // Sjekken står FØR treet bygges, ikke bare før `sett`: er kallet forbigått,
  // er også dette oppsett-svaret gammelt, og ingenting av det skal på skjermen.
  if (!gjelderFortsatt()) return;
  REGISTRERING_AAPEN = registreringAapen;

  // Nå — og ikke tidligere — er alt til stede for å bytte flaten. `null` fra
  // `taIBruk` betyr at et nyere valg eier språket; da tegner vi ikke.
  if (opsjoner.i18n) {
    // `taIBruk` speiler selv språket i URL-en: leddet skrives der språket
    // commites, ikke her, slik at også skallet holder URL-en à jour.
    if (opsjoner.i18n.taIBruk() === null) return;
    // Hoppelenka står UTENFOR `#app` og overlever rendringen under (Codex P2).
    lokaliserSkiplenke();
  }

  // Miljøflagget er modulglobalt og leses av `erTilgjengelig`/`heroTekstNokkel`
  // mens treet under bygges. Det skrives derfor FØRST her: etter begge
  // returpunktene over, og uten et eneste ventepunkt mellom skrivingen og
  // rendringen som bruker den. Sto skrivingen ved hentingen, kunne et kall som
  // ikke lenger har rett til å tegne likevel etterlate SITT miljø i globalen —
  // samme feilklasse som `gjelderFortsatt` ble innført mot, og med staging som
  // taperen: en flate som lover «Tilgjengelig» utenfor produksjon (Cursor P2).
  settProduksjonsmiljo(iProduksjon);

  // En invitasjonslenke vinner over `side=`: den som åpner den, skal se
  // invitasjonen og ingenting annet.
  const invitasjon = lesInvitasjonslenke(window.location.search);
  const side = invitasjon ? "innlogging" : lesSide();
  document.documentElement.setAttribute("data-offentlig-side", side);
  settDokumenttittel(side === "eier" ? "innlogging" : side);
  const sideinnhold = invitasjon ? invitasjonsSide(provider, invitasjon)
    : side === "produkt" ? produktSide()
      : side === "sikkerhet" ? sikkerhetSide()
        : side === "eier" ? innloggingSide(provider, "eier")
          : side === "innlogging" ? innloggingSide(provider) : hjemSide();
  const hoved = el("main", { id: "hovedinnhold", class: "skall-hoved site-shell",
    tabindex: "-1" }, ...sideinnhold);

  sett(app, himmel(), offentligTopp(side), hoved, offentligBunn());
  glirInn(hoved);
  // «Kontakt» fra en annen side laster forsiden på nytt; skjemaet finnes
  // først nå, så hoppet må gjøres her.
  if (window.location.hash === "#kontakt") {
    document.getElementById("kontakt")?.scrollIntoView?.();
  }
  app.setAttribute("aria-busy", "false");
  document.documentElement.setAttribute("data-visning", "landing");

  // Knappen brukeren nettopp trykket på ble skrevet ut av DOM-en sammen med
  // resten av flaten. Uten dette havner fokus på `<body>`, og en som styrer
  // med tastatur må tabbe seg inn i siden på nytt for å se at byttet virket.
  // Fokus legges på det nå valgte språket — samme sted, ny tilstand.
  if (opsjoner.fokuserSprak) {
    const aktiv = app.querySelector('.site-sprak-knapp[aria-current="true"]');
    if (aktiv) aktiv.focus();
  }
}
