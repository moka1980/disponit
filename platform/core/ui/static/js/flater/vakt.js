// VAKTENE (261–265) — nye firmaer, tilskudd, anbud og innsyn, på én flate.
//
// Eier 2/12: «hva kan selges til firmaer som de ikke får andre steder?»
// En chatbot svarer når du spør. Den ser ikke hvilke selskaper som ble
// registrert i kommunen din i går, eller at en støtteordning for bransjen
// din nettopp ble lagt ut — og den sier ikke ifra.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»). Flaten
// tegner tre seksjoner; seksjonsfaner.js gjør dem til faner:
//
// * «Nye treff» — det som passer profilen og som hun ikke har tatt
//   stilling til. Ett trykk lagrer, ett forkaster.
// * «Lagret» — det hun har tatt vare på.
// * «Hva vi ser etter» — profilen: ord, steder og bransjer. Lagres den,
//   regnes treffene med en gang, og hun lander på «Nye treff».
//
// Har firmaet ikke sagt hva det ser etter, står profilen FØRST: det er
// det eneste hun kan gjøre der.
//
// INGEN RANGERING. Et treff er et ord, et sted eller en bransje firmaet
// selv har valgt — flaten sier aldri at noe er «bedre» enn noe annet.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentVakt, settVaktprofil,
         settVaktstatus } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus } from "./felles.js";
import { VAKTGRUPPE, byggRuter } from "../sitekart.js";

// FANENE MELLOM VAKTENE (eier 3/12: én menylinje, «Vakter», i stedet for
// fire). De er LENKER, ikke knapper: hver vakt har sin egen adresse, så
// et varsel eller et bokmerke lander på riktig fane. Har firmaet bare én
// vakt, er det ingenting å velge mellom, og raden tegnes ikke.
export function vaktfaner(ctx, tj) {
  const mine = new Set(byggRuter(ctx).map((r) => r.nokkel));
  const valg = VAKTGRUPPE.filter((n) => mine.has(n));
  if (valg.length < 2) return null;
  // BRIKKER, ikke en fanerad til: fanene inne i vakten står rett under.
  // (Og aldri klassen `seksjonsfaner`: den raden eies av seksjonsfaner.js,
  // som rydder bort alt med det navnet når siden tegnes om.)
  return el("nav", { class: "vaktfaner", "aria-label": t("ui.nav.vakter") },
    el("div", { class: "vaktfaner-liste" }, ...valg.map((n) => {
      const a = el("a", { class: "vaktfane", href: `#/${n}`,
        text: t(`ui.nav.${n}`) });
      if (n === tj) a.setAttribute("aria-current", "page");
      return a;
    })));
}

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
// «rørlegger, vvs ,  » → ["rørlegger", "vvs"]
export const deler = (tekst) => String(tekst || "").split(/[,\n]/)
  .map((x) => x.trim()).filter(Boolean);

function treffkort(tj, x, ctx, etter) {
  const meta = [x.part, x.sted,
    // En støtteordning har ingen søknadsfrist i kilden; datoen er når
    // ordningen slutter å gjelde.
    x.frist ? t(tj === "tilskuddsvakt" ? "ui.tilskuddsvakt.frist"
      : "ui.vakt.frist").replace("{dato}", dato(x.frist))
      : t(`ui.${tj}.dato`).replace("{dato}", dato(x.dato))]
    .filter(Boolean).join(" · ");
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: x.tittel }),
    el("p", { class: "muted", text: meta }),
    x.tekst ? el("p", { text: x.tekst.length > 320
      ? `${x.tekst.slice(0, 320)}…` : x.tekst }) : null);
  const rad = el("div", { class: "knapperad" });
  if (x.url) {
    rad.append(el("a", { class: "lenkeknapp", href: x.url, target: "_blank",
      rel: "noopener noreferrer", text: t(`ui.${tj}.kilde`),
      "aria-label": `${t(`ui.${tj}.kilde`)}: ${x.tittel}` }));
  }
  if (kan(ctx, "bestilling:opprett")) {
    const sett_ = (status, nokkel) => {
      const b = el("button", { type: "button", class: "knapp liten",
        text: t(nokkel), "aria-label": `${t(nokkel)}: ${x.tittel}` });
      b.addEventListener("click", () => {
        b.disabled = true;
        settVaktstatus(tj, x.ekstern_id, status).then(etter)
          .catch((e) => {
            b.disabled = false;
            if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
          });
      });
      return b;
    };
    if (x.status === "ny") rad.append(sett_("lagret", "ui.vakt.lagre"));
    rad.append(sett_("forkastet", "ui.vakt.forkast"));
  }
  if (x.status === "lagret") {
    kort.append(el("p", {}, el("strong", { class: "merke",
      text: t("ui.vakt.lagret") })));
  }
  kort.append(rad);
  return kort;
}

// Feltene hver vakt spør om. Innsyn har ingen bransje (en journalpost har
// ingen), og «sted» betyr noe forskjellig: kommune, oppdragsgiver eller
// virksomhet — derfor har hver vakt sine egne ledetekster.
const FELT = {
  firmavakt: ["sokeord", "steder", "naeringer"],
  tilskuddsvakt: ["sokeord", "steder", "naeringer"],
  anbudsvakt: ["sokeord", "steder", "naeringer"],
  innsynsvakt: ["sokeord", "steder"],
};

function profilskjema(tj, d, ctx, etter) {
  const p = d.profil || { sokeord: [], steder: [], naeringer: [],
                          varsle: true };
  const id = (f) => `vakt-${tj}-${f}`;
  const felt = (navn, verdi) => {
    // Et felt denne vakten ikke har, tegnes ikke — og slår derfor ikke
    // opp tekster som ikke finnes.
    if (!(FELT[tj] || FELT.firmavakt).includes(navn)) {
      return { inp: { value: "" }, rad: null };
    }
    const inp = el("input", { id: id(navn), class: "felt-inp",
      autocomplete: "off", value: verdi.join(", "),
      "aria-describedby": id(`${navn}-h`) });
    return { inp, rad: el("div", { class: "felt" },
      el("label", { for: id(navn), text: t(`ui.${tj}.${navn}`) }), inp,
      el("p", { id: id(`${navn}-h`), class: "hjelpetekst",
        text: t(`ui.${tj}.${navn}_hjelp`) })) };
  };
  // FYLKER SOM AVKRYSSING (anbud): Doffin oppgir fylke, ikke kommune, og
  // et fritekstfelt ville latt henne skrive «Tromsø» og få null treff.
  // Lista kommer fra serveren, så den er den samme som treffene regnes mot.
  const kryss = (navn, valg, verdi) => {
    const valgt = new Set(verdi.map((x) => x.toLowerCase()));
    const bokser = valg.map((v, i) => {
      const b = el("input", { type: "checkbox", id: id(`${navn}-${i}`),
        value: v });
      b.checked = valgt.has(v.toLowerCase());
      return b;
    });
    const inp = { get value() {
      return bokser.filter((b) => b.checked).map((b) => b.value).join(",");
    }, focus() { bokser[0]?.focus(); } };
    return { inp, rad: el("fieldset", { class: "valgliste vakt-fylker",
      "aria-describedby": id(`${navn}-h`) },
      el("legend", { text: t(`ui.${tj}.${navn}`) }),
      el("div", { class: "lf-kryss" }, ...bokser.map((b) =>
        el("label", { class: "avkryssing", for: b.id }, b,
          el("span", { text: b.value })))),
      el("p", { id: id(`${navn}-h`), class: "hjelpetekst",
        text: t(`ui.${tj}.${navn}_hjelp`) })) };
  };
  const ord = felt("sokeord", p.sokeord);
  const steder = Array.isArray(d.fylker) && d.fylker.length
    ? kryss("steder", d.fylker, p.steder) : felt("steder", p.steder);
  const naeringer = felt("naeringer", p.naeringer);
  const varsle = el("input", { type: "checkbox", id: id("varsle") });
  varsle.checked = p.varsle !== false;
  const melding = el("p", { class: "melding", role: "status" });
  const lagre = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.vakt.profil_lagre") });
  const vises = FELT[tj] || FELT.firmavakt;
  const skjema = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
    ...[["sokeord", ord], ["steder", steder], ["naeringer", naeringer]]
      .filter(([n]) => vises.includes(n)).map(([, f]) => f.rad),
    el("label", { class: "avkryssing", for: id("varsle") }, varsle,
      el("span", { text: t("ui.vakt.varsle") })),
    el("div", { class: "knapperad" }, lagre), melding);
  skjema.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const les = (n, f) => (vises.includes(n) ? deler(f.inp.value) : []);
    const kropp = { sokeord: les("sokeord", ord),
      steder: les("steder", steder), naeringer: les("naeringer", naeringer),
      varsle: varsle.checked };
    if (tj === "innsynsvakt" && !kropp.sokeord.length) {
      melding.textContent = t("ui.innsynsvakt.feil.ord");
      meldLive(melding.textContent);
      ord.inp.focus(); return;
    }
    if (!kropp.sokeord.length && !kropp.steder.length
        && !kropp.naeringer.length) {
      melding.textContent = t("ui.vakt.feil.tom");
      meldLive(melding.textContent);
      ord.inp.focus(); return;
    }
    lagre.disabled = true;
    settVaktprofil(tj, kropp)
      // Innsyn søker FØRST NÅ på de nye ordene (266): «0 nye treff» rett
      // etter lagring ville vært sant og misvisende.
      .then((ny) => etter(ny, tj === "innsynsvakt"
        ? t("ui.innsynsvakt.profil_lagret")
        : t("ui.vakt.profil_lagret").replace("{n}", String(ny.nye))))
      .catch((e) => {
        lagre.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.vakt.feil.skjema" : "ui.vakt.feil.generell");
        meldLive(melding.textContent);
      });
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of skjema.querySelectorAll("input, button")) {
      x.disabled = true;
    }
  }
  return skjema;
}

function visVakt(hoved, ctx, tj) {
  const kvittering = el("p", { class: "muted", role: "status" });
  // LISTA GJENBRUKES mellom tegninger: seksjonsfaner.js husker den valgte
  // fanen per liste-node, så «Lagre» på et treff ikke kaster henne
  // tilbake til første fane. En NY node (etter at profilen er lagret)
  // starter på første fane — og det er «Nye treff», som er det hun vil se.
  let liste = null;
  const nyListe = () => el("div", { class: "kpi-kort-liste en-kolonne" });
  const tegn = (d, tekst) => {
    const treff = d.treff || [];
    const nye = treff.filter((x) => x.status === "ny");
    const lagret = treff.filter((x) => x.status === "lagret");
    if (tekst || !liste) liste = nyListe();
    const etter = (ny) => tegn(ny);
    const kort = (rader, tom) => (rader.length
      ? el("div", { class: "vakt-liste" },
        ...rader.map((x) => treffkort(tj, x, ctx, etter)))
      : el("p", { text: tom }));
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `${tj}-${navn}-t` },
        el("h2", { id: `${tj}-${navn}-t`, text: tittel }), ...barn);
    // TREFF PER ORD: et ord med null er et ord som bør byttes, og det
    // skal synes uten at hun må regne selv. Bare når hun har flere enn
    // ett ord, eller det ene gir null — ellers sier tallet over det samme.
    const ord = d.per_ord || [];
    const perOrd = ord.length > 1 || ord.some((o) => !o.antall)
      ? el("ul", { class: "brikkerad vakt-per-ord",
        "aria-label": t("ui.vakt.per_ord") },
        ...ord.map((o) => el("li", { class: "brikke brikke-tekst" },
          el("span", { class: "brikke-navn", text: o.ord }),
          el("span", { class: o.antall ? "muted" : "merke unntak",
            text: o.antall ? t("ui.vakt.per_ord_antall")
              .replace("{n}", String(o.antall)) : t("ui.vakt.per_ord_null") }))))
      : null;
    const sNye = seksjon("treff", t("ui.vakt.nye"),
      el("p", { class: "muted", text: t("ui.vakt.antall")
        .replace("{n}", String(nye.length)) }),
      perOrd,
      kort(nye, t(d.profil ? `ui.${tj}.ingen_treff`
        : `ui.${tj}.ingen_profil`)));
    const sLagret = seksjon("lagret", t("ui.vakt.lagrede"),
      kort(lagret, t("ui.vakt.ingen_lagret")));
    const sProfil = seksjon("profil", t("ui.vakt.profil"),
      el("p", { text: t(`ui.${tj}.profil_tekst`) }),
      profilskjema(tj, d, ctx, tegn));
    sett(liste, ...(d.profil ? [sNye, sLagret, sProfil]
      : [sProfil, sNye, sLagret]));
    sett(hoved,
      ...flateHode(t(`ui.nav.${tj}`), t(`ui.${tj}.undertittel`)),
      vaktfaner(ctx, tj), kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
  };
  medStatus(hoved, ctx, () => hentVakt(tj), (d) => tegn(d));
}

export const visFirmavakt = (hoved, ctx) => visVakt(hoved, ctx, "firmavakt");
export const visTilskuddsvakt = (hoved, ctx) =>
  visVakt(hoved, ctx, "tilskuddsvakt");
export const visAnbudsvakt = (hoved, ctx) => visVakt(hoved, ctx, "anbudsvakt");
export const visInnsynsvakt = (hoved, ctx) =>
  visVakt(hoved, ctx, "innsynsvakt");
