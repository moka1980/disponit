// RISIKOVURDERING OG VERNERUNDE (275).
//
// Eier 5/12: «BYGG Risikovurdering og vernerunde».
//
// Avvik er det som GIKK galt; dette er det som KAN gå galt. Firmaet
// skriver ned farene i arbeidet, hvor sannsynlige og alvorlige de er, hva
// som gjøres med dem — og når det hele sist ble gått gjennom sammen med
// de ansatte. Arbeidstilsynet krever ingen bestemt mal, bare at det er
// skriftlig og oppdatert; malen her er den minste som dekker det.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
// «Risikoer», «Ny risiko» og «Gjennomgang».
//
// ALLE ANSATTE KAN LESE — risikovurderingen skal være kjent for dem den
// gjelder. Bare lederen kan skrive.
//
// TRE TRINN, IKKE FEM. Sannsynlighet og konsekvens velges som liten,
// middels eller stor. Nivået er produktet: 1–2 lav, 3–4 middels, 6–9 høy.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentJson, lagreRisiko, settRisikostatus,
         skrivRisikogjennomgang } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, nokkeltall, utskriftslogo } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
export const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const iDag = () => {
  const d = new Date();
  const to = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${to(d.getMonth() + 1)}-${to(d.getDate())}`;
};

// De vanligste farene, ett trykk. Teksten kan rettes etterpå.
export const FARER = ["fall", "loft", "maskiner", "kjemikalier", "stoy",
  "kjoring", "alene", "stress", "trusler", "brann"];
// Et år uten gjennomgang er for lenge («med jevne mellomrom»).
export const AAR_DOGN = 365;

// Sannsynlighet × konsekvens -> nivået, som ord og som merkeklasse.
export function nivaa(s, k) {
  const tall = s * k;
  if (tall >= 6) return { tall, navn: "hoy", klasse: "stopp" };
  if (tall >= 3) return { tall, navn: "middels", klasse: "unntak" };
  return { tall, navn: "lav", klasse: "tillat" };
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

// Det Avvik la igjen da lederen trykket «Legg inn i risikovurderingen» på
// et avvik. I MINNET, ikke i nettleserens lager (samme form som
// tilbudsutkastet fra Kundeservice): stedet og beskrivelsen skal ikke bli
// liggende etter at fanen er lukket. Hentes ÉN gang.
let fraAvvik = null;
export function leggIgjenRisikoforslag(forslag) {
  fraAvvik = forslag && typeof forslag === "object" ? { ...forslag } : null;
}
function hentForslag() {
  const f = fraAvvik;
  fraAvvik = null;
  return f;
}

// SKJEMAET — for en ny risiko og for å endre en som finnes (`r`).
// `forslag` fyller ut stedet og faren i et NYTT skjema; sannsynlighet og
// konsekvens velger hun fortsatt selv.
function skjema(r, ferdig, feil, avbryt, forslag) {
  const p = r ? `ri-${r.risiko_id}` : "ri";
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const fare = el("textarea", { id: `${p}-fare`, class: "felt-inp", rows: "2",
    required: "", maxlength: "500" });
  const fra = !r && forslag ? forslag : null;
  fare.value = r ? r.fare : String((fra && fra.fare) || "").slice(0, 500);
  const omrade = inp(`${p}-omrade`, { required: "", maxlength: "120",
    value: r ? r.omrade : String((fra && fra.omrade) || "").slice(0, 120) });
  const velg = (id, art, verdi) => {
    const s = el("select", { id, class: "felt-inp", required: "" });
    // INGEN FORHÅNDSVALGT VERDI: et standardsvar hun ikke la merke til,
    // er en vurdering ingen har gjort.
    s.append(el("option", { value: "", text: t("ui.risiko.velg") }));
    for (const n of [1, 2, 3]) {
      s.append(el("option", { value: String(n),
        text: t(`ui.risiko.${art}.${n}`) }));
    }
    s.value = verdi ? String(verdi) : "";
    return s;
  };
  const sann = velg(`${p}-s`, "sannsynlighet", r && r.sannsynlighet);
  const kons = velg(`${p}-k`, "konsekvens", r && r.konsekvens);
  const visning = el("p", { class: "muted", role: "status" });
  const regn = () => {
    if (!sann.value || !kons.value) { sett(visning); return; }
    const n = nivaa(Number(sann.value), Number(kons.value));
    sett(visning, el("strong", { class: `merke ${n.klasse}`,
      text: t(`ui.risiko.nivaa.${n.navn}`) }));
  };
  sann.addEventListener("change", regn);
  kons.addEventListener("change", regn);
  regn();
  const tiltak = el("textarea", { id: `${p}-tiltak`, class: "felt-inp",
    rows: "3", maxlength: "2000" });
  tiltak.value = r ? r.tiltak : "";
  const ansvarlig = inp(`${p}-ansvarlig`, { maxlength: "120",
    value: r ? r.ansvarlig : "" });
  const frist = inp(`${p}-frist`, { type: "date",
    value: r && r.frist ? r.frist : "" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t(r ? "ui.risiko.lagre" : "ui.risiko.legg_til") });
  const hurtig = el("div", { class: "av-hurtig", role: "group",
    "aria-label": t("ui.risiko.hurtig") });
  if (!r) {
    for (const n of FARER) {
      const k = el("button", { type: "button", class: "knapp liten",
        text: t(`ui.risiko.fare.${n}`) });
      k.addEventListener("click", () => {
        fare.value = t(`ui.risiko.fare.${n}`);
        omrade.focus();
      });
      hurtig.append(k);
    }
  }
  const knapper = el("div", { class: "knapperad" }, knapp);
  if (avbryt) {
    const a = el("button", { type: "button", class: "knapp",
      text: t("ui.risiko.avbryt") });
    a.addEventListener("click", avbryt);
    knapper.append(a);
  }
  const f = el("form", { class: `kv-skjema lev-skjema av-skjema${
    r ? " av-inline" : ""}`, novalidate: "" },
    // ALLE ANSATTE LESER RISIKOVURDERINGEN. Det som kom fra et avvik, må
    // hun lese over før det lagres — et navn hører ikke hjemme her.
    fra ? el("p", { class: "melding", text: t("ui.risiko.fra_avvik") }) : null,
    r ? null : el("p", { class: "muted", text: t("ui.risiko.ny_ingress") }),
    r ? null : hurtig,
    felt(`${p}-fare`, "ui.risiko.hva", fare, "ui.risiko.hva_hjelp"),
    felt(`${p}-omrade`, "ui.risiko.hvor", omrade, "ui.risiko.hvor_hjelp"),
    felt(`${p}-s`, "ui.risiko.sannsynlighet", sann),
    felt(`${p}-k`, "ui.risiko.konsekvens", kons), visning,
    felt(`${p}-tiltak`, "ui.risiko.tiltak", tiltak, "ui.risiko.tiltak_hjelp"),
    felt(`${p}-ansvarlig`, "ui.risiko.ansvarlig", ansvarlig),
    felt(`${p}-frist`, "ui.risiko.frist", frist, "ui.risiko.frist_hjelp"),
    knapper, melding);
  const si = (nokkel, node) => {
    melding.textContent = t(nokkel);
    meldLive(melding.textContent);
    node?.focus();
  };
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (knapp.disabled) return;
    if (!fare.value.trim()) return si("ui.risiko.feil.hva", fare);
    if (!omrade.value.trim()) return si("ui.risiko.feil.hvor", omrade);
    if (!sann.value) return si("ui.risiko.feil.sannsynlighet", sann);
    if (!kons.value) return si("ui.risiko.feil.konsekvens", kons);
    if (frist.value && !/^\d{4}-\d{2}-\d{2}$/.test(frist.value)) {
      return si("ui.risiko.feil.frist", frist);
    }
    const kropp = { fare: fare.value.trim(), omrade: omrade.value.trim(),
      sannsynlighet: Number(sann.value), konsekvens: Number(kons.value) };
    if (tiltak.value.trim()) kropp.tiltak = tiltak.value.trim();
    if (ansvarlig.value.trim()) kropp.ansvarlig = ansvarlig.value.trim();
    if (frist.value) kropp.frist = frist.value;
    if (r) kropp.risiko_id = r.risiko_id;
    knapp.disabled = true;
    return lagreRisiko(kropp).then((d) => ferdig(d))
      .catch((e) => { knapp.disabled = false; feil(e, melding); });
  });
  return f;
}

// Hva som står igjen å gjøre med risikoen, i ord.
export function tilstand(r) {
  if (r.status === "utfort") {
    return { merke: "utfort", klasse: "tillat",
      tekst: t("ui.risiko.t.utfort").replace("{dato}", dato(r.utfort_dato)) };
  }
  if (!r.tiltak) {
    return { merke: "mangler", klasse: "stopp",
      tekst: t("ui.risiko.t.mangler") };
  }
  if (r.frist && r.dogn_til_frist < 0) {
    return { merke: "over_frist", klasse: "stopp",
      tekst: t("ui.risiko.t.over_frist").replace("{dato}", dato(r.frist)) };
  }
  return { merke: "planlagt", klasse: "ukjent",
    tekst: r.frist ? t("ui.risiko.t.frist").replace("{dato}", dato(r.frist))
      : t("ui.risiko.t.uten_frist") };
}

function risikokort(r, ctx, handling, feil) {
  const n = nivaa(r.sannsynlighet, r.konsekvens);
  const s = tilstand(r);
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: r.fare }),
    el("p", { class: "muted", text: [r.omrade,
      `${t("ui.risiko.sannsynlighet_kort")}: ${
        t(`ui.risiko.sannsynlighet.${r.sannsynlighet}`).toLowerCase()}`,
      `${t("ui.risiko.konsekvens_kort")}: ${
        t(`ui.risiko.konsekvens.${r.konsekvens}`).toLowerCase()}`]
      .join(" · ") }),
    el("p", {}, el("strong", { class: `merke ${n.klasse}`,
      text: t(`ui.risiko.nivaa.${n.navn}`) }), " ",
    el("strong", { class: `merke ${s.klasse}`,
      text: t(`ui.risiko.merke.${s.merke}`) }), " ",
    el("span", { class: "muted", text: s.tekst })),
    r.tiltak ? el("p", {}, el("strong", { text: `${t("ui.risiko.tiltak")}: ` }),
      r.tiltak, r.ansvarlig ? el("span", { class: "muted",
        text: ` (${t("ui.risiko.ansvarlig_er").replace("{navn}",
          r.ansvarlig)})` }) : null) : null);
  if (!kan(ctx, "bestilling:opprett")) return kort;

  const rad = el("div", { class: "knapperad" });
  const under = el("div", { class: "av-under" });
  const lukk = () => { sett(under); rad.hidden = false; };
  const knapp = (nokkel, klasse, paa) => {
    const k = el("button", { type: "button", class: `knapp liten ${klasse}`,
      text: t(nokkel), "aria-label": `${t(nokkel)}: ${r.fare}` });
    k.addEventListener("click", paa);
    rad.append(k);
    return k;
  };
  if (r.status === "apen" && r.tiltak) {
    knapp("ui.risiko.utfort", "primar", (ev) => {
      ev.currentTarget.disabled = true;
      handling(settRisikostatus(r.risiko_id, { status: "utfort",
        dato: iDag() }), t("ui.risiko.er_utfort"));
    });
  }
  if (r.status === "utfort") {
    knapp("ui.risiko.aapne_igjen", "", (ev) => {
      ev.currentTarget.disabled = true;
      handling(settRisikostatus(r.risiko_id, { status: "apen" }),
        t("ui.risiko.er_aapnet"));
    });
  }
  knapp("ui.risiko.endre", r.status === "apen" && !r.tiltak ? "primar" : "",
    () => {
      rad.hidden = true;
      sett(under, skjema(r, () => handling(Promise.resolve(),
        t("ui.risiko.er_lagret")), feil, lukk));
      under.querySelector("textarea")?.focus();
    });
  knapp("ui.risiko.fjern", "", () => {
    const ja = el("button", { type: "button", class: "knapp liten fare",
      text: t("ui.risiko.fjern_bekreft") });
    const nei = el("button", { type: "button", class: "knapp liten",
      text: t("ui.risiko.avbryt") });
    nei.addEventListener("click", lukk);
    ja.addEventListener("click", () => {
      ja.disabled = true;
      handling(settRisikostatus(r.risiko_id, { status: "fjernet" }),
        t("ui.risiko.er_fjernet"));
    });
    rad.hidden = true;
    sett(under, el("p", { class: "muted", text: t("ui.risiko.fjern_hjelp") }),
      el("div", { class: "knapperad" }, ja, nei));
    ja.focus();
  });
  kort.append(rad, under);
  return kort;
}

// «VI HAR GÅTT GJENNOM DET» — datoen og hvem som var med.
function gjennomgangskjema(ferdig, feil) {
  const type = el("select", { id: "ri-g-type", class: "felt-inp" });
  for (const n of ["gjennomgang", "vernerunde"]) {
    type.append(el("option", { value: n, text: t(`ui.risiko.g.type.${n}`) }));
  }
  const naar = el("input", { id: "ri-g-dato", class: "felt-inp",
    type: "date", required: "", value: iDag(), max: iDag() });
  const hvem = el("input", { id: "ri-g-hvem", class: "felt-inp",
    required: "", maxlength: "500", autocomplete: "off" });
  const notat = el("textarea", { id: "ri-g-notat", class: "felt-inp",
    rows: "3", maxlength: "2000" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.risiko.g.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema av-skjema",
    novalidate: "" },
    el("p", { class: "muted", text: t("ui.risiko.g.ingress") }),
    felt("ri-g-type", "ui.risiko.g.type", type, "ui.risiko.g.type_hjelp"),
    felt("ri-g-dato", "ui.risiko.g.dato", naar),
    felt("ri-g-hvem", "ui.risiko.g.hvem", hvem, "ui.risiko.g.hvem_hjelp"),
    felt("ri-g-notat", "ui.risiko.g.notat", notat, "ui.risiko.g.notat_hjelp"),
    el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (knapp.disabled) return;
    const si = (nokkel, node) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      node.focus();
    };
    if (!/^\d{4}-\d{2}-\d{2}$/.test(naar.value) || naar.value > iDag()) {
      return si("ui.risiko.feil.dato", naar);
    }
    if (!hvem.value.trim()) return si("ui.risiko.feil.hvem", hvem);
    const kropp = { type: type.value, dato: naar.value,
      deltakere: hvem.value.trim() };
    if (notat.value.trim()) kropp.notat = notat.value.trim();
    knapp.disabled = true;
    return skrivRisikogjennomgang(kropp).then((d) => ferdig(d))
      .catch((e) => { knapp.disabled = false; feil(e, melding); });
  });
  return f;
}

const gjennomgangstekst = (g) => t("ui.risiko.g.linje")
  .replace("{type}", t(`ui.risiko.g.type.${g.type}`))
  .replace("{dato}", dato(g.dato)).replace("{hvem}", g.deltakere);

// UTSKRIFTEN: hele risikovurderingen som ett dokument (samme
// utskriftsregler som fristrapporten og avvikene).
export function visRisikorapport(hoved, d, tilbake, firmanavn) {
  const dok = globalThis.document;
  const aktive = d.risikoer || [];
  const skriv = el("button", { type: "button", class: "knapp primar",
    text: t("ui.risiko.rapport.skriv") });
  skriv.addEventListener("click", () => globalThis.print?.());
  const til = el("button", { type: "button", class: "knapp",
    text: t("ui.risiko.rapport.tilbake") });
  til.addEventListener("click", () => {
    dok?.body?.classList.remove("lf-skriver");
    tilbake();
  });
  const firma = d.firma && d.firma.navn ? [d.firma.navn, d.firma.orgnummer
    ? `${t("ui.lovfrister.orgnr")} ${d.firma.orgnummer}` : null]
    .filter(Boolean).join(" · ") : (firmanavn || "");
  const post = (r) => {
    const n = nivaa(r.sannsynlighet, r.konsekvens);
    const s = tilstand(r);
    return el("article", { class: "avv-post" },
      el("h3", { text: `${r.fare} — ${r.omrade}` }),
      // Nivået og tilstanden står som ORD, ikke som farge (WCAG 1.4.1).
      el("p", { class: "muted", text: [
        t(`ui.risiko.nivaa.${n.navn}`),
        `${t("ui.risiko.sannsynlighet_kort")}: ${
          t(`ui.risiko.sannsynlighet.${r.sannsynlighet}`).toLowerCase()}`,
        `${t("ui.risiko.konsekvens_kort")}: ${
          t(`ui.risiko.konsekvens.${r.konsekvens}`).toLowerCase()}`]
        .join(" · ") }),
      el("p", {}, el("strong", { text: `${t("ui.risiko.tiltak")}: ` }),
        r.tiltak || t("ui.risiko.t.mangler")),
      el("p", { class: "muted", text: [
        r.ansvarlig ? t("ui.risiko.ansvarlig_er").replace("{navn}",
          r.ansvarlig) : null,
        // Uten tiltak står det alt i linja over — ikke to ganger.
        r.tiltak || r.status === "utfort" ? s.tekst : null]
        .filter(Boolean).join(" · ") }));
  };
  sett(hoved, el("section", { class: "kort lf-rapport",
    "aria-labelledby": "ri-rapport-t" },
    utskriftslogo(),
    el("h2", { id: "ri-rapport-t", text: t("ui.risiko.rapport.tittel") }),
    firma ? el("p", { class: "avv-firma", text: firma }) : null,
    el("p", { class: "muted", text: t(aktive.length === 1
      ? "ui.risiko.rapport.ingress_en" : "ui.risiko.rapport.ingress")
      .replace("{n}", String(aktive.length))
      .replace("{dato}", dato(iDag())) }),
    el("div", { class: "knapperad ikke-print" }, skriv, til),
    ...aktive.map(post),
    el("h3", { text: t("ui.risiko.fane.gjennomgang") }),
    (d.gjennomganger || []).length
      ? el("ul", { class: "avv-tiltak" }, ...d.gjennomganger.map((g) =>
        el("li", {}, gjennomgangstekst(g),
          g.notat ? el("span", { class: "muted", text: ` ${g.notat}` })
            : null)))
      : el("p", { class: "muted", text: t("ui.risiko.g.ingen") })));
  dok?.body?.classList.add("lf-skriver");
  skriv.focus();
}

export function visRisiko(hoved, ctx) {
  const skriver = kan(ctx, "bestilling:opprett");
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel)?.click();
  };
  const hent = () => hentJson("/v1/risiko");
  // Forslaget fra Avvik står i skjemaet til det er lagret.
  let forslag = skriver ? hentForslag() : null;

  const tegn = (d, tekst, fane) => {
    const alle = d.risikoer || [];
    const apne = alle.filter((r) => r.status === "apen");
    const utfort = alle.filter((r) => r.status === "utfort");
    const gj = d.gjennomganger || [];
    const siste = gj[0] || null;
    const feil = (e, melding) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      const tekstfeil = t(e instanceof ApiFeil && e.status === 400
        ? "ui.risiko.feil.avvist" : "ui.risiko.feil.generell");
      (melding || kvittering).textContent = tekstfeil;
      meldLive(tekstfeil);
      if (!melding) hent().then((ny) => tegn(ny, tekstfeil)).catch(() => {});
    };
    const handling = (lofte, ok, tilFane) => lofte.then(hent)
      .then((ny) => tegn(ny, ok, tilFane)).catch((e) => feil(e));
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `ri-${navn}-t` },
        el("h2", { id: `ri-${navn}-t`, text: tittel }), ...barn);
    const kort = (r) => risikokort(r, ctx, handling, feil);
    const hoye = apne.filter((r) =>
      nivaa(r.sannsynlighet, r.konsekvens).navn === "hoy").length;
    const uten = apne.filter((r) => !r.tiltak).length;
    const gammel = siste && siste.dogn_siden > AAR_DOGN;
    const sistlinje = el("p", {},
      siste ? null : el("strong", { class: "merke stopp",
        text: t("ui.risiko.g.merke.aldri") }),
      gammel ? el("strong", { class: "merke stopp",
        text: t("ui.risiko.g.merke.gammel") }) : null,
      " ",
      el("span", { class: "muted", text: siste
        ? t("ui.risiko.g.sist").replace("{linje}", gjennomgangstekst(siste))
        : t("ui.risiko.g.ingen") }));
    const skrivUt = () => {
      const k = el("button", { type: "button", class: "knapp liten",
        text: t("ui.risiko.skriv_ut") });
      k.addEventListener("click", () => visRisikorapport(hoved, d,
        () => tegn(d), ctx.tenant));
      return el("div", { class: "knapperad" }, k);
    };
    sett(liste,
      seksjon("liste", t("ui.risiko.fane.risikoer"),
        alle.length ? nokkeltall([
          { tall: apne.length, tekst: t("ui.kpi.apne") },
          { tall: hoye, tekst: t("ui.kpi.hoy_risiko"), tone: hoye ? "stopp" : "" },
          uten ? { tall: uten, tekst: t("ui.kpi.uten_tiltak") } : null]) : null,
        alle.length ? el("p", { class: "muted sr-only", text: [
          t(apne.length === 1 ? "ui.risiko.antall_en" : "ui.risiko.antall")
            .replace("{n}", String(apne.length)),
          hoye ? t("ui.risiko.antall_hoy").replace("{n}", String(hoye)) : null,
          uten ? t("ui.risiko.antall_uten").replace("{n}", String(uten))
            : null].filter(Boolean).join(" ") }) : null,
        alle.length ? el("div", { class: "vakt-liste" },
          ...apne.map(kort), ...utfort.map(kort))
          : el("p", { text: t(skriver ? "ui.risiko.ingen"
            : "ui.risiko.ingen_leser") }),
        alle.length ? skrivUt() : null),
      skriver ? seksjon("ny", t("ui.risiko.fane.ny"), skjema(null,
        () => {
          forslag = null;
          return hent().then((ny) => tegn(ny, t("ui.risiko.lagt_til"),
            t("ui.risiko.fane.risikoer"))).catch((e) => feil(e));
        }, feil, null, forslag))
        : null,
      seksjon("gjennomgang", t("ui.risiko.fane.gjennomgang"), sistlinje,
        skriver ? gjennomgangskjema((svar) => hent().then((ny) => tegn(ny,
          t(svar && svar.paaminnelse === false
            ? "ui.risiko.g.er_lagret_uten" : "ui.risiko.g.er_lagret"),
          t("ui.risiko.fane.gjennomgang"))).catch((e) => feil(e)), feil)
          : null,
        gj.length ? el("ul", { class: "avv-tiltak" }, ...gj.map((g) =>
          el("li", {}, gjennomgangstekst(g),
            g.notat ? el("span", { class: "muted", text: ` ${g.notat}` })
              : null))) : null));
    sett(hoved,
      ...flateHode(t("ui.nav.risiko"), t("ui.risiko.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    // Uten risikoer er skjemaet det lederen skal se.
    const maal = fane || ((forslag || !alle.length) && skriver
      ? t("ui.risiko.fane.ny") : null);
    if (maal) setTimeout(() => visFane(maal), 0);
  };
  medStatus(hoved, ctx, hent, (d) => tegn(d));
}
