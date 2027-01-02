// BEREDSKAPSLISTA (280) — hvem firmaet ringer når noe går galt.
//
// Eier 25/12: «Bygg enkel side». Strømmen går, nettet er nede, den som
// kan systemet er syk. Da skal den som står der, vite hvem hun ringer og
// hva hun gjør først — uten å lete.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Lista»       — ett kort per hendelse: hvem dere ringer, nummeret som
//                   en lenke hun kan trykke på, og det første dere gjør.
//                   Kan skrives ut og henges opp.
// * «Nytt punkt»  — fire felt, med forslag til de vanligste hendelsene.
// * «Sett over»   — «vi har sett over lista»: datoen, og påminnelsen om
//                   neste år står i Frister.
//
// ALLE ANSATTE SER LISTA. Bare den som kan bestille, endrer den.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentBeredskap, lagreBeredskap,
         slettBeredskap, beredskapSettOver } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, toTrinn, tomListe, utskriftslogo }
  from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const iDagIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
    + `${String(d.getDate()).padStart(2, "0")}`;
};
// De vanligste hendelsene i et lite firma. Et trykk fyller «Hva skjer?»,
// så hun slipper å finne på dem selv — resten er firmaets egne svar.
export const FORSLAG = ["strom", "nett", "system", "brann", "vann", "syk",
  "innbrudd"];

// «40 00 00 00» -> «tel:40000000». Bare sifre og en ledende pluss: en
// lenke skal ikke kunne bære noe annet enn et nummer.
export function telLenke(nummer) {
  const ren = String(nummer || "").replace(/[^0-9+]/g, "")
    .replace(/(?!^)\+/g, "");
  return /^\+?[0-9]{3,15}$/.test(ren) ? `tel:${ren}` : null;
}

// Når lista sist ble sett over — i ord.
export function settOverTekst(s) {
  const n = s.dogn_siden_gjennomgang;
  if (n === null || n === undefined) return t("ui.beredskap.aldri_sett_over");
  if (n === 0) return t("ui.beredskap.sett_over_i_dag");
  if (n > 365) return t("ui.beredskap.sett_over_for_lenge");
  return t(n === 1 ? "ui.beredskap.sett_over_en" : "ui.beredskap.sett_over")
    .replace("{n}", String(n));
}

function punktkort(p, ctx, handling) {
  const lenke = telLenke(p.telefon);
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: p.hendelse }),
    el("p", {},
      el("strong", { text: t("ui.beredskap.ring") }), " ", p.kontakt,
      p.telefon ? " · " : "",
      p.telefon ? (lenke ? el("a", { href: lenke, text: p.telefon })
        : el("span", { text: p.telefon })) : ""),
    p.tiltak ? el("p", {},
      el("strong", { text: t("ui.beredskap.gjor") }), " ", p.tiltak) : null);
  if (!kan(ctx, "bestilling:opprett")) return kort;
  const rad = el("div", { class: "knapperad" });
  const knapp = (nokkel, fn, klasse = "knapp liten") => {
    const b = el("button", { type: "button", class: klasse, text: t(nokkel),
      "aria-label": `${t(nokkel)}: ${p.hendelse}` });
    if (klasse.includes("fare")) toTrinn(b, fn);
    else b.addEventListener("click", () => fn(b));
    rad.append(b);
  };
  knapp("ui.beredskap.endre", () => handling.endre(p));
  knapp("ui.beredskap.slett", (b) => {
    b.disabled = true;
    handling(slettBeredskap(p.punkt_id), t("ui.beredskap.slettet"));
  }, "knapp liten fare");
  kort.append(rad);
  return kort;
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

function punktskjema(d, ctx, ferdig) {
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const hendelse = inp("be-hendelse", { required: "", maxlength: "120" });
  const kontakt = inp("be-kontakt", { required: "", maxlength: "200" });
  const telefon = inp("be-telefon", { type: "tel", inputmode: "tel",
    maxlength: "40" });
  const tiltak = el("textarea", { id: "be-tiltak", class: "felt-inp",
    rows: "3", maxlength: "600" });
  const melding = el("p", { class: "melding", role: "status" });
  const overskrift = el("p", { class: "muted" });
  const lagre = el("button", { type: "submit", class: "knapp primar" });
  const avbryt = el("button", { type: "button", class: "knapp",
    text: t("ui.beredskap.avbryt") });
  let redigerer = null;

  const fyll = (p) => {
    redigerer = p.punkt_id || null;
    hendelse.value = p.hendelse || "";
    kontakt.value = p.kontakt || "";
    telefon.value = p.telefon || "";
    tiltak.value = p.tiltak || "";
    overskrift.textContent = t(redigerer ? "ui.beredskap.rett"
      : "ui.beredskap.ny_ingress");
    lagre.textContent = t(redigerer ? "ui.beredskap.lagre_endring"
      : "ui.beredskap.legg_til");
    avbryt.hidden = !redigerer;
    forslag.hidden = !!redigerer;
    melding.textContent = "";
  };
  // FORSLAGENE: bare de som ikke alt står i lista.
  const brukt = new Set((d.punkter || []).map((p) => p.hendelse));
  const ledige = FORSLAG.map((n) => t(`ui.beredskap.forslag.${n}`))
    .filter((tekst) => !brukt.has(tekst));
  const forslag = el("div", { class: "knapperad", role: "group",
    "aria-label": t("ui.beredskap.forslag_tittel") },
  ...(ledige.length ? [el("span", { class: "muted",
    text: t("ui.beredskap.forslag_tittel") })] : []),
  ...ledige.map((tekst) => {
    const b = el("button", { type: "button", class: "knapp liten",
      text: tekst });
    b.addEventListener("click", () => { hendelse.value = tekst;
      kontakt.focus(); });
    return b;
  }));
  avbryt.addEventListener("click", () => fyll({}));

  const skjema = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  overskrift, forslag,
  felt("be-hendelse", "ui.beredskap.hendelse", hendelse,
    "ui.beredskap.hendelse_hjelp"),
  el("div", { class: "kt-to" },
    felt("be-kontakt", "ui.beredskap.kontakt", kontakt,
      "ui.beredskap.kontakt_hjelp"),
    felt("be-telefon", "ui.beredskap.telefon", telefon)),
  felt("be-tiltak", "ui.beredskap.tiltak", tiltak,
    "ui.beredskap.tiltak_hjelp"),
  el("div", { class: "knapperad" }, lagre, avbryt), melding);

  skjema.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const feil = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    if (!hendelse.value.trim()) {
      return feil("ui.beredskap.feil.hendelse", hendelse);
    }
    if (!kontakt.value.trim()) {
      return feil("ui.beredskap.feil.kontakt", kontakt);
    }
    if (telefon.value.trim() && !/^[0-9 +()/-]+$/.test(telefon.value.trim())) {
      return feil("ui.beredskap.feil.telefon", telefon);
    }
    const k = { hendelse: hendelse.value.trim(),
      kontakt: kontakt.value.trim() };
    if (telefon.value.trim()) k.telefon = telefon.value.trim();
    if (tiltak.value.trim()) k.tiltak = tiltak.value.trim();
    if (redigerer) k.punkt_id = redigerer;
    lagre.disabled = true;
    return lagreBeredskap(k)
      .then((svar) => ferdig(svar, t(redigerer ? "ui.beredskap.endret"
        : "ui.beredskap.lagt_til")))
      .catch((e) => {
        lagre.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.beredskap.feil.skjema" : "ui.beredskap.feil.generell");
        meldLive(melding.textContent);
      });
  });
  fyll({});
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of skjema.querySelectorAll("input, button, textarea")) {
      x.disabled = true;
    }
  }
  return { skjema, fyll };
}

function settOver(d, ctx, handling) {
  const s = d.sammendrag || {};
  const naar = el("input", { id: "be-g-dato", class: "felt-inp",
    type: "date", required: "", value: iDagIso(), max: iDagIso() });
  const notat = el("input", { id: "be-g-notat", class: "felt-inp",
    autocomplete: "off", maxlength: "600" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.beredskap.gjennomgang.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
    el("div", { class: "kt-to" },
      felt("be-g-dato", "ui.beredskap.gjennomgang.dato", naar),
      felt("be-g-notat", "ui.beredskap.gjennomgang.notat", notat,
        "ui.beredskap.gjennomgang.notat_hjelp")),
    el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (!naar.value || naar.value > iDagIso()) {
      melding.textContent = t("ui.beredskap.feil.dato");
      meldLive(melding.textContent);
      naar.focus();
      return;
    }
    knapp.disabled = true;
    const k = { dato: naar.value };
    if (notat.value.trim()) k.notat = notat.value.trim();
    handling(beredskapSettOver(k), (svar) => t(svar.paaminnelse === false
      ? "ui.beredskap.gjennomgang.ok_uten_frist"
      : "ui.beredskap.gjennomgang.ok"));
  });
  const tom = !(d.punkter || []).length;
  if (tom || !kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button")) x.disabled = true;
  }
  const gj = d.gjennomganger || [];
  return [
    el("p", { text: t("ui.beredskap.gjennomgang.tekst") }),
    el("p", {}, el("strong", { class: `merke ${s.boer_sees_over ? "unntak"
      : "ukjent"}`, text: tom ? t("ui.beredskap.gjennomgang.tom_liste")
      : settOverTekst(s) })),
    f,
    gj.length ? el("h3", { text: t("ui.beredskap.gjennomgang.tidligere") })
      : null,
    gj.length ? el("ul", { class: "site-list" }, ...gj.map((g) =>
      el("li", {}, el("strong", { text: dato(g.dato) }),
        g.notat ? ` — ${g.notat}` : ""))) : null];
}

// UTSKRIFTEN: lista som ett ark til veggen (samme utskriftsregler som
// fristrapporten og risikovurderingen).
export function visBeredskapsark(hoved, d, tilbake) {
  const dok = globalThis.document;
  const skriv = el("button", { type: "button", class: "knapp primar",
    text: t("ui.beredskap.ark.skriv") });
  skriv.addEventListener("click", () => globalThis.print?.());
  const til = el("button", { type: "button", class: "knapp",
    text: t("ui.beredskap.ark.tilbake") });
  til.addEventListener("click", () => {
    dok?.body?.classList.remove("lf-skriver");
    tilbake();
  });
  dok?.body?.classList.add("lf-skriver");
  sett(hoved, el("section", { class: "kort lf-rapport",
    "aria-labelledby": "be-ark-t" },
    utskriftslogo(),
    el("h2", { id: "be-ark-t", text: t("ui.beredskap.ark.tittel") }),
    d.firma ? el("p", { class: "avv-firma", text: d.firma }) : null,
    el("p", { class: "muted", text: settOverTekst(d.sammendrag || {}) }),
    el("div", { class: "knapperad ikke-print" }, skriv, til),
    ...(d.punkter || []).map((p) => el("article", { class: "avv-post" },
      el("h3", { text: p.hendelse }),
      el("p", {}, el("strong", { text: `${t("ui.beredskap.ring")} ` }),
        [p.kontakt, p.telefon].filter(Boolean).join(" · ")),
      p.tiltak ? el("p", {},
        el("strong", { text: `${t("ui.beredskap.gjor")} ` }), p.tiltak)
        : null))));
  skriv.focus();
}

export function visBeredskap(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const punkter = d.punkter || [];
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t(e instanceof ApiFeil && e.status === 409
        ? "ui.beredskap.feil.tom_liste" : "ui.beredskap.feil.generell"));
    };
    // `ok` er en tekst, eller en funksjon av svaret (gjennomgangen sier
    // om påminnelsen står).
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny,
      typeof ok === "function" ? ok(ny) : ok)).catch(feil);
    const skjemaet = punktskjema(d, ctx,
      (ny, ok) => tegn(ny, ok, t("ui.beredskap.fane.liste")));
    handling.endre = (p) => {
      skjemaet.fyll(p);
      visFane(t("ui.beredskap.fane.ny"));
      skjemaet.skjema.querySelector("input")?.focus();
    };
    const skrivUt = el("button", { type: "button", class: "knapp liten",
      text: t("ui.beredskap.skriv_ut") });
    skrivUt.addEventListener("click", () => visBeredskapsark(hoved, d,
      () => tegn(d)));
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `be-${navn}-t` },
        el("h2", { id: `be-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("liste", t("ui.beredskap.fane.liste"),
        punkter.length ? el("p", { class: "muted", text: [
          d.firma || "", settOverTekst(s)].filter(Boolean).join(" · ") })
          : null,
        punkter.length ? el("div", { class: "vakt-liste" },
          ...punkter.map((p) => punktkort(p, ctx, handling)))
          : tomListe(t("ui.beredskap.ingen"), "beredskap",
            t("ui.beredskap.fane.ny")),
        punkter.length ? el("div", { class: "knapperad" }, skrivUt) : null),
      seksjon("ny", t("ui.beredskap.fane.ny"), skjemaet.skjema),
      seksjon("gjennomgang", t("ui.beredskap.fane.gjennomgang"),
        ...settOver(d, ctx, handling)));
    sett(hoved,
      ...flateHode(t("ui.nav.beredskap"), t("ui.beredskap.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentBeredskap(), (d) => tegn(d));
}
