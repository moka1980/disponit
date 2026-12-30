// MØTER OG REFERAT (286) — hvem gjør hva innen når.
//
// Eier 25/12: «Møter og referat». Mandagsmøtet er over, og tre ting ble
// avtalt. Her skrives de ned — med hvem og når — og de som har en frist,
// får varsel under Frister.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Oppgaver»     — det som gjenstår på tvers av møtene, nærmeste frist
//                    øverst. Det er denne lista hun åpner siden for.
// * «Nytt referat» — dato, hva møtet gjaldt, hvem som var med, referatet,
//                    og oppgavene: hva, hvem, frist.
// * «Referater»    — møtene, nyeste først, med teksten og oppgavene.
//
// ET REFERAT ENDRES IKKE etter at det er skrevet. Oppgavene krysses av.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentMoter, nyttMote, moteoppgave }
  from "../api.js";
import { meldLive } from "../komponenter.js";
import { nokkeltall, flateHode, medStatus, tomListe } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const iDagIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
    + `${String(d.getDate()).padStart(2, "0")}`;
};

// Fristen i ord: «om 6 dager», «i dag», «3 dager over», «ingen frist».
export function fristtekst(o) {
  if (!o.frist) return t("ui.moter.uten_frist");
  const n = o.dogn_til_frist;
  const naar = dato(o.frist);
  if (n === null || n === undefined) return naar;
  if (n < 0) {
    return `${naar} · ${t(n === -1 ? "ui.moter.over_en" : "ui.moter.over")
      .replace("{n}", String(-n))}`;
  }
  if (n === 0) return `${naar} · ${t("ui.moter.i_dag")}`;
  return `${naar} · ${t(n === 1 ? "ui.moter.om_en" : "ui.moter.om")
    .replace("{n}", String(n))}`;
}

function oppgaverad(o, moteId, ctx, handling, medMote) {
  const over = !o.ferdig_dato && o.dogn_til_frist !== null
    && o.dogn_til_frist !== undefined && o.dogn_til_frist < 0;
  const li = el("li", { class: "kvakt-rad" },
    el("strong", { class: `merke ${o.ferdig_dato ? "tillat"
      : over ? "stopp" : "ukjent"}`,
    text: t(o.ferdig_dato ? "ui.moter.merke.gjort"
      : over ? "ui.moter.merke.over" : "ui.moter.merke.gjenstaar") }),
    el("div", { class: "kvakt-hvem" },
      el("strong", { text: o.hva }),
      el("span", { class: "muted", text: [
        o.hvem || t("ui.moter.uten_hvem"),
        o.ferdig_dato ? t("ui.moter.gjort_dato")
          .replace("{dato}", dato(o.ferdig_dato)) : fristtekst(o),
        medMote ? t("ui.moter.fra_mote").replace("{mote}", o.mote)
          .replace("{dato}", dato(o.mote_dato)) : null]
        .filter(Boolean).join(" · ") })));
  if (kan(ctx, "bestilling:opprett")) {
    const b = el("button", { type: "button",
      class: o.ferdig_dato ? "knapp liten" : "knapp liten primar",
      text: t(o.ferdig_dato ? "ui.moter.angre" : "ui.moter.gjort"),
      "aria-label": `${t(o.ferdig_dato ? "ui.moter.angre"
        : "ui.moter.gjort")}: ${o.hva}` });
    b.addEventListener("click", () => {
      b.disabled = true;
      handling(moteoppgave(moteId, o.nr, !o.ferdig_dato),
        t(o.ferdig_dato ? "ui.moter.angret" : "ui.moter.oppgave_ok"));
    });
    li.append(el("div", { class: "knapperad" }, b));
  }
  return li;
}

function motekort(m, ctx, handling) {
  return el("article", { class: "kort vakt-treff" },
    el("h3", { text: `${dato(m.dato)} · ${m.tittel}` }),
    m.deltakere ? el("p", { class: "muted",
      text: t("ui.moter.til_stede").replace("{hvem}", m.deltakere) }) : null,
    m.referat ? el("p", { class: "mo-referat", text: m.referat }) : null,
    m.oppgaver.length ? el("ul", { class: "kvakt-liste" },
      ...m.oppgaver.map((o) => oppgaverad(o, m.mote_id, ctx, handling,
        false))) : null);
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

function nyttskjema(ctx, ferdig) {
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const naar = inp("mo-dato", { type: "date", required: "",
    value: iDagIso() });
  const tittel = inp("mo-tittel", { required: "", maxlength: "200" });
  const deltakere = inp("mo-deltakere", { maxlength: "500" });
  const referat = el("textarea", { id: "mo-referat", class: "felt-inp",
    rows: "5", maxlength: "8000" });
  const boks = el("div", { class: "kt-linjer" });
  const melding = el("p", { class: "melding", role: "status" });
  let teller = 0;
  const leggTil = () => {
    teller += 1;
    const n = teller;
    const hva = inp(`mo-o${n}-hva`, { class: "felt-inp mo-o-hva",
      maxlength: "300" });
    const hvem = inp(`mo-o${n}-hvem`, { class: "felt-inp mo-o-hvem",
      maxlength: "120" });
    const frist = inp(`mo-o${n}-frist`, { class: "felt-inp mo-o-frist",
      type: "date" });
    const fjern = el("button", { type: "button", class: "knapp liten",
      text: t("ui.moter.oppgave.fjern"),
      "aria-label": t("ui.moter.oppgave.fjern_aria")
        .replace("{n}", String(n)) });
    const rad = el("fieldset", { class: "kt-linje mo-oppgave" },
      el("legend", { class: "sr-only", text: t("ui.moter.oppgave.navn_n")
        .replace("{n}", String(n)) }),
      felt(`mo-o${n}-hva`, "ui.moter.oppgave.hva", hva),
      felt(`mo-o${n}-hvem`, "ui.moter.oppgave.hvem", hvem),
      felt(`mo-o${n}-frist`, "ui.moter.oppgave.frist", frist),
      el("div", { class: "kt-linjeslutt" }, fjern));
    fjern.addEventListener("click", () => rad.remove());
    boks.append(rad);
    return hva;
  };
  const ny = el("button", { type: "button", class: "knapp liten",
    text: t("ui.moter.oppgave.ny") });
  ny.addEventListener("click", () => leggTil().focus());
  leggTil();
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.moter.ny.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("p", { class: "muted", text: t("ui.moter.ny.ingress") }),
  el("div", { class: "kt-to" },
    felt("mo-dato", "ui.moter.ny.dato", naar),
    felt("mo-tittel", "ui.moter.ny.tittel", tittel,
      "ui.moter.ny.tittel_hjelp")),
  felt("mo-deltakere", "ui.moter.ny.deltakere", deltakere),
  felt("mo-referat", "ui.moter.ny.referat", referat,
    "ui.moter.ny.referat_hjelp"),
  el("h3", { text: t("ui.moter.ny.oppgaver") }),
  el("p", { class: "muted", text: t("ui.moter.ny.oppgaver_tekst") }),
  boks, el("div", { class: "knapperad" }, ny),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const si = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus?.focus();
    };
    // En rad hun aldri skrev i, er ikke en feil — den er bare tom. En rad
    // med hvem eller frist, men uten HVA, er en halv oppgave.
    const oppgaver = [];
    for (const rad of boks.children) {
      const hva = rad.querySelector(".mo-o-hva").value.trim();
      const hvem = rad.querySelector(".mo-o-hvem").value.trim();
      const frist = rad.querySelector(".mo-o-frist").value;
      if (!hva && !hvem && !frist) continue;
      if (!hva) {
        return si("ui.moter.feil.oppgave", rad.querySelector(".mo-o-hva"));
      }
      const o = { hva };
      if (hvem) o.hvem = hvem;
      if (frist) o.frist = frist;
      oppgaver.push(o);
    }
    if (!naar.value) return si("ui.moter.feil.dato", naar);
    if (!tittel.value.trim()) return si("ui.moter.feil.tittel", tittel);
    if (!referat.value.trim() && !oppgaver.length) {
      return si("ui.moter.feil.tomt", referat);
    }
    knapp.disabled = true;
    const k = { dato: naar.value, tittel: tittel.value.trim() };
    if (deltakere.value.trim()) k.deltakere = deltakere.value.trim();
    if (referat.value.trim()) k.referat = referat.value.trim();
    if (oppgaver.length) k.oppgaver = oppgaver;
    return nyttMote(k)
      .then((svar) => ferdig(svar, t(svar.paaminnelse === false
        ? "ui.moter.ny.ok_uten_frist" : "ui.moter.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.moter.feil.skjema" : "ui.moter.feil.generell");
        meldLive(melding.textContent);
      });
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button, textarea")) {
      x.disabled = true;
    }
  }
  return f;
}

export function visMoter(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const moter = d.moter || [];
    const apne = d.apne || [];
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t("ui.moter.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `mo-${navn}-t` },
        el("h2", { id: `mo-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("oppgaver", t("ui.moter.fane.oppgaver"),
        apne.length ? nokkeltall([
          { tall: s.apne || 0, tekst: t("ui.kpi.oppgaver_gjenstaar") },
          { tall: s.over_fristen || 0, tekst: t("ui.kpi.over_fristen"),
            tone: s.over_fristen ? "stopp" : null }]) : null,
        apne.length ? el("p", { class: "muted sr-only",
          text: t("ui.moter.sammendrag")
            .replace("{apne}", String(s.apne || 0))
            .replace("{over}", String(s.over_fristen || 0)) }) : null,
        apne.length ? el("ul", { class: "kvakt-liste" },
          ...apne.map((o) => oppgaverad(o, o.mote_id, ctx, handling, true)))
          : moter.length ? el("p", { text: t("ui.moter.ingen_apne") })
            : tomListe(t("ui.moter.ingen"), "moter",
              t("ui.moter.fane.ny"))),
      seksjon("ny", t("ui.moter.fane.ny"), nyttskjema(ctx,
        (ny, ok) => tegn(ny, ok, t("ui.moter.fane.oppgaver")))),
      seksjon("referater", t("ui.moter.fane.referater"),
        moter.length ? el("div", { class: "vakt-liste" },
          ...moter.map((m) => motekort(m, ctx, handling)))
          : el("p", { text: t("ui.moter.ingen_referater") })));
    sett(hoved,
      ...flateHode(t("ui.nav.moter"), t("ui.moter.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentMoter(), (d) => tegn(d));
}
