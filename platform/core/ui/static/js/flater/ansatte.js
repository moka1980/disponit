// NY ANSATT (283) — sjekklista når noen begynner i firmaet.
//
// Eier 25/12: «Bygg enkel side». Hun ansetter en lærling og vet ikke at
// arbeidsavtalen skal være skrevet innen sju dager. Her legger hun inn
// navn og startdato, og får lista — med fristene, og varsel før hver.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Sjekklister» — de som er i gang: hvert steg med fristen i ord, og
//                   «Gjort» på det som gjenstår.
// * «Ny ansatt»   — navn, stilling, første arbeidsdag og prøvetid — eller
//                   (284) en som SLUTTER, med siste arbeidsdag.
// * «Arkiv»       — listene som er ferdige.
//
// FLATEN KJENNER IKKE REGLENE. Stegene og fristene kommer fra API-et;
// siden viser dem og sier hvilken regel hvert steg kommer av.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentAnsatte, nyAnsatt, ansattSteg,
         arkiverAnsatt } from "../api.js";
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
export const KODER = ["forsikring", "opplaering", "arbeidsavtale",
  "a_melding", "provetid",
  // 284: når noen slutter.
  "sluttoppgjor", "sluttattest", "utstyr", "a_melding_slutt", "epost"];

// Fristen i ord: «om 6 dager», «i dag», «3 dager over».
export function fristtekst(dogn) {
  if (dogn < 0) {
    return t(dogn === -1 ? "ui.ansatte.over_en" : "ui.ansatte.over")
      .replace("{n}", String(-dogn));
  }
  if (dogn === 0) return t("ui.ansatte.i_dag");
  return t(dogn === 1 ? "ui.ansatte.om_en" : "ui.ansatte.om")
    .replace("{n}", String(dogn));
}

function stegrad(a, s, ctx, handling) {
  const navn = t(`ui.ansatte.steg.${s.kode}`, s.kode);
  const li = el("li", { class: "kvakt-rad" },
    el("div", { class: "kvakt-hvem" },
      el("strong", { text: navn }),
      el("span", { class: "muted", text: s.ferdig_dato
        ? t("ui.ansatte.gjort_dato").replace("{dato}", dato(s.ferdig_dato))
        // I ARKIVET løper ingen frist: «40 dager over» på en liste som er
        // lagt bort, er en alarm om noe ingen skal gjøre noe med.
        : !a.aktiv ? t("ui.ansatte.innen").replace("{dato}", dato(s.frist))
          : `${t("ui.ansatte.innen").replace("{dato}", dato(s.frist))} · ${
            fristtekst(s.dogn_til_frist)}` }),
      s.ferdig_dato || !a.aktiv ? null : el("span", { class: "muted",
        text: t(`ui.ansatte.hvorfor.${s.kode}`, "") })));
  if (!s.ferdig_dato && !a.aktiv) {
    li.prepend(el("strong", { class: "merke ukjent",
      text: t("ui.ansatte.merke.ikke_gjort") }));
  } else if (!s.ferdig_dato) {
    li.prepend(el("strong", { class: `merke ${s.dogn_til_frist < 0 ? "stopp"
      : s.dogn_til_frist <= 7 ? "unntak" : "ukjent"}`,
    text: t(s.dogn_til_frist < 0 ? "ui.ansatte.merke.over"
      : "ui.ansatte.merke.gjenstaar") }));
  } else {
    li.prepend(el("strong", { class: "merke tillat",
      text: t("ui.ansatte.merke.gjort") }));
  }
  if (a.aktiv && kan(ctx, "bestilling:opprett")) {
    const b = el("button", { type: "button",
      class: s.ferdig_dato ? "knapp liten" : "knapp liten primar",
      text: t(s.ferdig_dato ? "ui.ansatte.angre" : "ui.ansatte.gjort"),
      "aria-label": `${t(s.ferdig_dato ? "ui.ansatte.angre"
        : "ui.ansatte.gjort")}: ${navn} – ${a.navn}` });
    b.addEventListener("click", () => {
      b.disabled = true;
      handling(ansattSteg(a.ansatt_id, s.kode, !s.ferdig_dato),
        t(s.ferdig_dato ? "ui.ansatte.angret" : "ui.ansatte.steg_ok"));
    });
    li.append(el("div", { class: "knapperad" }, b));
  }
  return li;
}

function ansattkort(a, ctx, handling) {
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: a.stilling ? `${a.navn} · ${a.stilling}` : a.navn }),
    // 284: «Slutter» står som ORD på kortet — de to listene ligner, og
    // datoen betyr to forskjellige ting.
    a.type === "slutt" ? el("p", {}, el("strong", { class: "merke unntak",
      text: t("ui.ansatte.merke.slutter") })) : null,
    el("p", { class: "muted", text: [
      t(a.type === "slutt" ? "ui.ansatte.siste_dag" : "ui.ansatte.start")
        .replace("{dato}", dato(a.startdato)),
      a.type === "slutt" ? null
        : a.provetid_slutt ? t("ui.ansatte.provetid_til")
          .replace("{dato}", dato(a.provetid_slutt))
          : t("ui.ansatte.uten_provetid"),
      a.aktiv ? t(a.gjenstaar === 1 ? "ui.ansatte.gjenstaar_en"
        : a.gjenstaar ? "ui.ansatte.gjenstaar" : "ui.ansatte.alt_gjort")
        .replace("{n}", String(a.gjenstaar)) : null]
      .filter(Boolean).join(" · ") }),
    el("ul", { class: "kvakt-liste" },
      ...a.steg.map((s) => stegrad(a, s, ctx, handling))));
  if (a.aktiv && kan(ctx, "bestilling:opprett")) {
    const b = el("button", { type: "button", class: "knapp liten",
      text: t("ui.ansatte.arkiver"),
      "aria-label": `${t("ui.ansatte.arkiver")}: ${a.navn}` });
    b.addEventListener("click", () => {
      b.disabled = true;
      handling(arkiverAnsatt(a.ansatt_id), t("ui.ansatte.arkivert"));
    });
    kort.append(el("div", { class: "knapperad" }, b),
      a.gjenstaar ? el("p", { class: "hjelpetekst",
        text: t("ui.ansatte.arkiver_hjelp") }) : null);
  }
  return kort;
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

function nyttskjema(ctx, ferdig) {
  const navn = el("input", { id: "an-navn", class: "felt-inp",
    autocomplete: "off", maxlength: "200", required: "" });
  const stilling = el("input", { id: "an-stilling", class: "felt-inp",
    autocomplete: "off", maxlength: "200" });
  const start = el("input", { id: "an-start", class: "felt-inp",
    type: "date", required: "", value: iDagIso() });
  const provetid = el("select", { id: "an-provetid", class: "felt-inp" },
    ...[6, 3, 0].map((n) => el("option", { value: String(n),
      text: t(`ui.ansatte.ny.provetid_${n}`) })));
  // 284: BEGYNNER ELLER SLUTTER. Valget bytter ledeteksten på datoen og
  // skjuler prøvetiden — en som slutter, har ingen.
  const hva = el("select", { id: "an-type", class: "felt-inp" },
    el("option", { value: "start", text: t("ui.ansatte.ny.type_start") }),
    el("option", { value: "slutt", text: t("ui.ansatte.ny.type_slutt") }));
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.ansatte.ny.lagre") });
  const startfelt = felt("an-start", "ui.ansatte.ny.start", start);
  const provefelt = felt("an-provetid", "ui.ansatte.ny.provetid", provetid,
    "ui.ansatte.ny.provetid_hjelp");
  const bytt = () => {
    const slutter = hva.value === "slutt";
    startfelt.querySelector("label").textContent = t(slutter
      ? "ui.ansatte.ny.siste_dag" : "ui.ansatte.ny.start");
    provefelt.hidden = slutter;
  };
  hva.addEventListener("change", bytt);
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("p", { class: "muted", text: t("ui.ansatte.ny.ingress") }),
  felt("an-type", "ui.ansatte.ny.type", hva),
  el("div", { class: "kt-to" },
    felt("an-navn", "ui.ansatte.ny.navn", navn),
    felt("an-stilling", "ui.ansatte.ny.stilling", stilling)),
  el("div", { class: "kt-to" }, startfelt, provefelt),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const si = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    if (!navn.value.trim()) return si("ui.ansatte.feil.navn", navn);
    if (!start.value) return si("ui.ansatte.feil.start", start);
    knapp.disabled = true;
    const k = { navn: navn.value.trim(), startdato: start.value };
    if (hva.value === "slutt") k.type = "slutt";
    else k.provetid_mnd = Number(provetid.value);
    if (stilling.value.trim()) k.stilling = stilling.value.trim();
    return nyAnsatt(k)
      .then((svar) => ferdig(svar, t(svar.paaminnelse === false
        ? "ui.ansatte.ny.ok_uten_frist" : "ui.ansatte.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.ansatte.feil.skjema" : "ui.ansatte.feil.generell");
        meldLive(melding.textContent);
      });
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button, select")) {
      x.disabled = true;
    }
  }
  return f;
}

export function visAnsatte(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const alle = d.ansatte || [];
    const aktive = alle.filter((a) => a.aktiv);
    const arkiv = alle.filter((a) => !a.aktiv);
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t(e instanceof ApiFeil && e.status === 409
        ? "ui.ansatte.feil.arkivert" : "ui.ansatte.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `an-${navn}-t` },
        el("h2", { id: `an-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("liste", t("ui.ansatte.fane.liste"),
        aktive.length ? nokkeltall([
          { tall: aktive.length, tekst: t("ui.kpi.sjekklister") },
          { tall: s.gjenstaar || 0, tekst: t("ui.kpi.steg_gjenstaar") },
          { tall: s.over_fristen || 0, tekst: t("ui.kpi.over_fristen"),
            tone: s.over_fristen ? "stopp" : null }]) : null,
        aktive.length ? el("p", { class: "muted sr-only",
          text: t("ui.ansatte.sammendrag")
            .replace("{gjenstaar}", String(s.gjenstaar || 0))
            .replace("{over}", String(s.over_fristen || 0)) }) : null,
        aktive.length ? el("div", { class: "vakt-liste" },
          ...aktive.map((a) => ansattkort(a, ctx, handling)))
          : alle.length ? el("p", { text: t("ui.ansatte.ingen_aktive") })
            : tomListe(t("ui.ansatte.ingen"), "ansatte",
              t("ui.ansatte.fane.ny"))),
      seksjon("ny", t("ui.ansatte.fane.ny"), nyttskjema(ctx,
        (ny, ok) => tegn(ny, ok, t("ui.ansatte.fane.liste")))),
      seksjon("arkiv", t("ui.ansatte.fane.arkiv"),
        arkiv.length ? el("div", { class: "vakt-liste" },
          ...arkiv.map((a) => ansattkort(a, ctx, handling)))
          : el("p", { text: t("ui.ansatte.ingen_arkiv") })));
    sett(hoved,
      ...flateHode(t("ui.nav.ansatte"), t("ui.ansatte.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentAnsatte(), (d) => tegn(d));
}
