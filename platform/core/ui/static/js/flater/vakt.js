// VAKTENE (261) — nye firmaer og tilskudd, på én flate.
//
// Eier 2/12: «hva kan selges til firmaer som de ikke får andre steder?»
// En chatbot svarer når du spør. Den ser ikke hvilke selskaper som ble
// registrert i kommunen din i går, eller at en støtteordning for bransjen
// din nettopp ble lagt ut — og den sier ikke ifra.
//
// TO FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Treff» — det som passer profilen. Ett trykk lagrer, ett forkaster.
// * «Hva vi ser etter» — profilen: ord, steder og bransjer. Lagres den,
//   regnes treffene med en gang, så hun ser hva valget ga.
//
// INGEN RANGERING. Et treff er et ord, et sted eller en bransje firmaet
// selv har valgt — flaten sier aldri at noe er «bedre» enn noe annet.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentVakt, settVaktprofil,
         settVaktstatus } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
// «rørlegger, vvs ,  » → ["rørlegger", "vvs"]
export const deler = (tekst) => String(tekst || "").split(/[,\n]/)
  .map((x) => x.trim()).filter(Boolean);

function treffkort(tj, x, ctx, etter) {
  const meta = [x.part, x.sted,
    x.frist ? t("ui.vakt.frist").replace("{dato}", dato(x.frist))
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
  const ord = felt("sokeord", p.sokeord);
  const steder = felt("steder", p.steder);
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
      .then((ny) => etter(ny, t("ui.vakt.profil_lagret")
        .replace("{n}", String(ny.nye))))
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
  const tegn = (d, tekst) => {
    const treff = d.treff || [];
    const nye = treff.filter((x) => x.status === "ny").length;
    sett(hoved,
      ...flateHode(t(`ui.nav.${tj}`), t(`ui.${tj}.undertittel`)),
      kvittering,
      el("div", { class: "kpi-kort-liste en-kolonne" },
        el("section", { class: "kort", "aria-labelledby": `${tj}-treff-t` },
          el("h2", { id: `${tj}-treff-t`, text: t("ui.vakt.treff")
            .replace("{n}", String(nye)) }),
          !d.profil ? el("p", { text: t(`ui.${tj}.ingen_profil`) })
            : treff.length ? el("div", { class: "vakt-liste" },
              ...treff.map((x) => treffkort(tj, x, ctx,
                (ny) => tegn(ny))))
            : el("p", { text: t(`ui.${tj}.ingen_treff`) })),
        el("section", { class: "kort", "aria-labelledby": `${tj}-profil-t` },
          el("h2", { id: `${tj}-profil-t`, text: t("ui.vakt.profil") }),
          el("p", { text: t(`ui.${tj}.profil_tekst`) }),
          profilskjema(tj, d, ctx, tegn))));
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
