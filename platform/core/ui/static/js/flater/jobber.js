// JOBBER (281) — den enkle siden oppå prosjektregisteret (M-25).
//
// Eier 25/12: «Bygg enkel side». Firmaet legger inn jobben (kunde, avtalt
// pris, frist) og milepælene. Disponit varsler før hver frist, og viser
// hva som er brukt mot avtalt pris.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Jobber»   — de som pågår: fristen i ord, brukt mot avtalt, og
//                milepælene med det ene som er neste steg.
// * «Ny jobb»  — kunde, hva jobben er, avtalt pris, frist og milepæler.
// * «Ferdige»  — jobbene som er avsluttet, med hva de endte på.
//
// FLATEN REGNER INGENTING SOM GJELDER. Brukt, dager til frist og hva som
// er over, kommer fra registeret; varslene ligger i Frister.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentJobber, registrerJobb,
         settJobbmilepaeler, jobbmilepaelFerdig, forJobbarbeid, jobbFerdig }
  from "../api.js";
import { meldLive } from "../komponenter.js";
import { nokkeltall, flateHode, medStatus, iSkuff, tomListe } from "./felles.js";
import { kr, tilOre } from "./kundetilbud.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const iDagIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
    + `${String(d.getDate()).padStart(2, "0")}`;
};

// «1,5» -> 90 minutter. Hele minutter, aldri flyttall videre: 1,5 time
// er 90, ikke 89,99999. null når det ikke er et antall timer (0–24).
export function tilMinutter(verdi) {
  const ren = String(verdi ?? "").replace(/\s/g, "").replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(ren)) return null;
  const [hele, des = ""] = ren.split(".");
  const min = Number(hele) * 60
    + Math.round(Number(des.padEnd(2, "0")) * 60 / 100);
  return min >= 1 && min <= 1440 ? min : null;
}

// 90 -> «1,5 t», 125 -> «2 t 5 min».
export function timetekst(minutter) {
  const m = Number(minutter) || 0;
  if (m % 30 === 0) return `${String(m / 60).replace(".", ",")} t`;
  const hele = Math.trunc(m / 60);
  return hele ? `${hele} t ${m % 60} min` : `${m} min`;
}

// Fristen i ord, for en jobb eller en milepæl.
export function fristtekst(dogn) {
  if (dogn < 0) {
    return t(dogn === -1 ? "ui.jobber.over_en" : "ui.jobber.over")
      .replace("{n}", String(-dogn));
  }
  if (dogn === 0) return t("ui.jobber.i_dag");
  return t(dogn === 1 ? "ui.jobber.igjen_en" : "ui.jobber.igjen")
    .replace("{n}", String(dogn));
}

// «Brukt 42 000,00 kr av 60 000,00 kr (70 %)». Uten avtalt pris: bare
// det som er brukt.
export function bruktTekst(j) {
  if (!j.avtalt_ore) {
    return t("ui.jobber.brukt_uten").replace("{brukt}", kr(j.brukt_ore));
  }
  return t("ui.jobber.brukt").replace("{brukt}", kr(j.brukt_ore))
    .replace("{avtalt}", kr(j.avtalt_ore))
    .replace("{pst}", String(Math.round(j.brukt_ore * 100 / j.avtalt_ore)));
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

// MILEPÆLRADENE: navn og frist, så mange hun vil. Brukes i «Ny jobb» og
// når milepælene til en jobb skrives på nytt.
function milepaelrader(prefiks, start = []) {
  const boks = el("div", { class: "kt-linjer" });
  let teller = 0;
  const leggTil = (m = {}) => {
    teller += 1;
    const n = teller;
    const navn = el("input", { id: `${prefiks}-m${n}-navn`,
      class: "felt-inp jb-m-navn", autocomplete: "off", maxlength: "300",
      value: m.navn || "" });
    const frist = el("input", { id: `${prefiks}-m${n}-frist`,
      class: "felt-inp jb-m-frist", type: "date", value: m.frist || "" });
    const fjern = el("button", { type: "button", class: "knapp liten",
      text: t("ui.jobber.milepael.fjern"),
      "aria-label": t("ui.jobber.milepael.fjern_aria")
        .replace("{n}", String(n)) });
    const rad = el("fieldset", { class: "kt-linje jb-milepael" },
      el("legend", { class: "sr-only", text: t("ui.jobber.milepael.navn_n")
        .replace("{n}", String(n)) }),
      felt(`${prefiks}-m${n}-navn`, "ui.jobber.milepael.navn", navn),
      felt(`${prefiks}-m${n}-frist`, "ui.jobber.milepael.frist", frist),
      el("div", { class: "kt-linjeslutt" }, fjern));
    fjern.addEventListener("click", () => rad.remove());
    boks.append(rad);
    return navn;
  };
  for (const m of start) leggTil(m);
  const ny = el("button", { type: "button", class: "knapp liten",
    text: t("ui.jobber.milepael.ny") });
  ny.addEventListener("click", () => leggTil().focus());
  // -> [{navn, frist}], eller null når en rad er halvt fylt ut. En rad
  // hun aldri skrev i, er ikke en feil — den er bare tom.
  const les = () => {
    const ut = [];
    for (const rad of boks.children) {
      const navn = rad.querySelector(".jb-m-navn").value.trim();
      const frist = rad.querySelector(".jb-m-frist").value;
      if (!navn && !frist) continue;
      if (!navn || !frist) return null;
      ut.push({ navn, frist });
    }
    return ut;
  };
  return { boks, ny, les };
}

// ETT LITE SKJEMA UNDER KORTET. `felter` bygger kontrollene og gir
// tilbake en funksjon som leser dem (-> verdien, eller `{ feil }`).
function underskjema(tittel, felter, lagretekst, send, avbryt) {
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t(lagretekst) });
  const lukk = el("button", { type: "button", class: "knapp",
    text: t("ui.jobber.avbryt") });
  lukk.addEventListener("click", avbryt);
  const { noder, les } = felter();
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("h4", { text: t(tittel) }), ...noder,
  el("div", { class: "knapperad" }, knapp, lukk), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const k = les();
    // En feil er `{ feil: nøkkel }` — ALDRI en ren streng: svaret fra et
    // tekstfelt er selv en streng, og ble lest som en feilnøkkel.
    if (k && typeof k === "object" && typeof k.feil === "string") {
      melding.textContent = t(k.feil);
      meldLive(melding.textContent);
      return;
    }
    knapp.disabled = true;
    send(k);
  });
  return f;
}

function jobbkort(j, i, ctx, handling) {
  const tittel = t("ui.jobber.kort_tittel").replace("{navn}", j.navn)
    .replace("{kunde}", j.kunde);
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: tittel }));
  if (!j.aktiv) {
    kort.append(
      el("p", { class: "muted", text: [bruktTekst(j),
        timetekst(j.minutter)].join(" · ") }),
      el("p", {}, el("strong", { class: "merke tillat",
        text: t("ui.jobber.ferdig_merke") })));
    return kort;
  }
  const overPris = j.avtalt_ore && j.brukt_ore > j.avtalt_ore;
  kort.append(
    el("p", { class: "muted", text: [
      t("ui.jobber.frist").replace("{dato}", dato(j.frist)),
      bruktTekst(j), timetekst(j.minutter)].join(" · ") }),
    el("p", {},
      el("strong", { class: `merke ${j.dogn_til_frist < 0 ? "stopp"
        : j.dogn_til_frist <= 7 ? "unntak" : "ukjent"}`,
      text: fristtekst(j.dogn_til_frist) }),
      overPris ? " " : "",
      overPris ? el("strong", { class: "merke stopp",
        text: t("ui.jobber.over_pris") }) : ""));
  const skriver = kan(ctx, "bestilling:opprett");
  const plass = el("div", {});
  // UNDERSKJEMAENE ÅPNER I SKUFFEN (28/12): timer, milepæler og «ferdig»
  // fylles ut ved siden av jobben, ikke inne i kortet. Sendes skjemaet,
  // lukkes skuffen — svaret tegner lista på nytt.
  let skuff = null;
  const lukk = () => { const s = skuff; skuff = null; s?.lukk(); };
  const aapne = (skjema) => {
    lukk();
    const tittel = skjema.querySelector("h4");
    const navn = tittel ? tittel.textContent : j.navn;
    tittel?.remove();
    skuff = iSkuff(skjema, `${navn} · ${j.navn}`, () => { skuff = null; });
    skjema.addEventListener("submit", () => {
      // Underskjemaet slår av knappen sin bare når innholdet er gyldig.
      if (skjema.querySelector('[type="submit"]')?.disabled) lukk();
    });
  };

  // MILEPÆLENE: de som gjenstår først, med fristen i ord.
  if (j.milepaeler.length) {
    kort.append(el("ul", { class: "kvakt-liste" },
      ...j.milepaeler.map((m) => {
        const li = el("li", { class: "kvakt-rad" },
          el("div", { class: "kvakt-hvem" },
            el("strong", { text: m.navn }),
            el("span", { class: "muted", text: m.ferdig
              ? t("ui.jobber.milepael.ferdig_tekst")
                .replace("{dato}", dato(m.ferdig)).replace("{hva}", m.hva)
              : `${dato(m.frist)} · ${fristtekst(-m.dogn_over_frist)}` })));
        if (skriver && !m.ferdig) {
          const b = el("button", { type: "button", class: "knapp liten",
            text: t("ui.jobber.milepael.ferdig"),
            "aria-label": `${t("ui.jobber.milepael.ferdig")}: ${m.navn}` });
          b.addEventListener("click", () => aapne(underskjema(
            "ui.jobber.milepael.ferdig_tittel", () => {
              const hva = el("textarea", { id: `jb-${i}-hva`,
                class: "felt-inp", rows: "2", maxlength: "500" });
              return { noder: [felt(`jb-${i}-hva`,
                "ui.jobber.milepael.hva", hva, "ui.jobber.milepael.hva_hjelp")],
              les: () => (hva.value.trim() ? hva.value.trim()
                : { feil: "ui.jobber.feil.hva" }) };
            }, "ui.jobber.milepael.lagre",
            (hva) => handling(jobbmilepaelFerdig(j.jobb_id, m.nr, hva),
              t("ui.jobber.milepael.ok")), lukk)));
          li.append(el("div", { class: "knapperad" }, b));
        }
        return li;
      })));
  }
  if (!skriver) return kort;
  const rad = el("div", { class: "knapperad" });
  const knapp = (nokkel, fn, klasse = "knapp liten") => {
    const b = el("button", { type: "button", class: klasse, text: t(nokkel),
      "aria-label": `${t(nokkel)}: ${tittel}` });
    b.addEventListener("click", fn);
    rad.append(b);
  };
  knapp("ui.jobber.arbeid.knapp", () => aapne(underskjema(
    "ui.jobber.arbeid.tittel", () => {
      const naar = el("input", { id: `jb-${i}-dato`, class: "felt-inp",
        type: "date", value: iDagIso(), max: iDagIso() });
      const timer = el("input", { id: `jb-${i}-timer`, class: "felt-inp",
        inputmode: "decimal", autocomplete: "off" });
      const kost = el("input", { id: `jb-${i}-kost`, class: "felt-inp",
        inputmode: "decimal", autocomplete: "off" });
      const hva = el("input", { id: `jb-${i}-arb`, class: "felt-inp",
        autocomplete: "off", maxlength: "2000" });
      return { noder: [
        el("div", { class: "kt-to" },
          felt(`jb-${i}-dato`, "ui.jobber.arbeid.dato", naar),
          felt(`jb-${i}-timer`, "ui.jobber.arbeid.timer", timer,
            "ui.jobber.arbeid.timer_hjelp")),
        el("div", { class: "kt-to" },
          felt(`jb-${i}-kost`, "ui.jobber.arbeid.kostnad", kost,
            "ui.jobber.arbeid.kostnad_hjelp"),
          felt(`jb-${i}-arb`, "ui.jobber.arbeid.hva", hva))],
      les: () => {
        const min = tilMinutter(timer.value);
        const ore = kost.value.trim() ? tilOre(kost.value) : 0;
        if (!naar.value || naar.value > iDagIso()) return { feil: "ui.jobber.feil.dato" };
        if (min === null) return { feil: "ui.jobber.feil.timer" };
        if (ore === null) return { feil: "ui.jobber.feil.kostnad" };
        if (!hva.value.trim()) return { feil: "ui.jobber.feil.hva_arbeid" };
        return { dato: naar.value, minutter: min, kostnad_ore: ore,
          hva: hva.value.trim() };
      } };
    }, "ui.jobber.arbeid.lagre",
    (k) => handling(forJobbarbeid(j.jobb_id, k), t("ui.jobber.arbeid.ok")),
    lukk)), "knapp liten primar");
  knapp("ui.jobber.milepaeler.knapp", () => aapne(underskjema(
    "ui.jobber.milepaeler.tittel", () => {
      const rader = milepaelrader(`jb-${i}`,
        j.milepaeler.filter((m) => !m.ferdig));
      return { noder: [
        el("p", { class: "muted", text: t("ui.jobber.milepaeler.tekst") }),
        rader.boks, el("div", { class: "knapperad" }, rader.ny)],
      les: () => {
        const liste = rader.les();
        if (liste === null) return { feil: "ui.jobber.feil.milepael" };
        if (!liste.length) return { feil: "ui.jobber.feil.ingen_milepael" };
        return liste;
      } };
    }, "ui.jobber.milepaeler.lagre",
    (liste) => handling(settJobbmilepaeler(j.jobb_id, liste),
      t("ui.jobber.milepaeler.ok")), lukk)));
  knapp("ui.jobber.ferdig.knapp", () => aapne(underskjema(
    "ui.jobber.ferdig.tittel", () => {
      const merknad = el("textarea", { id: `jb-${i}-merk`, class: "felt-inp",
        rows: "2", maxlength: "2000" });
      return { noder: [felt(`jb-${i}-merk`, "ui.jobber.ferdig.merknad",
        merknad, "ui.jobber.ferdig.merknad_hjelp")],
      les: () => (merknad.value.trim() ? merknad.value.trim()
        : { feil: "ui.jobber.feil.merknad" }) };
    }, "ui.jobber.ferdig.lagre",
    (merknad) => handling(jobbFerdig(j.jobb_id, merknad),
      t("ui.jobber.ferdig.ok")), lukk)));
  kort.append(rad, plass);
  return kort;
}

function nyttskjema(ctx, ferdig) {
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const kunde = inp("jb-kunde", { required: "", maxlength: "300" });
  const navn = inp("jb-navn", { required: "", maxlength: "300" });
  const pris = inp("jb-pris", { inputmode: "decimal" });
  const frist = inp("jb-frist", { type: "date", required: "" });
  const rader = milepaelrader("jb-ny");
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.jobber.ny.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("p", { class: "muted", text: t("ui.jobber.ny.ingress") }),
  el("div", { class: "kt-to" },
    felt("jb-kunde", "ui.jobber.ny.kunde", kunde),
    felt("jb-navn", "ui.jobber.ny.navn", navn, "ui.jobber.ny.navn_hjelp")),
  el("div", { class: "kt-to" },
    felt("jb-pris", "ui.jobber.ny.pris", pris, "ui.jobber.ny.pris_hjelp"),
    felt("jb-frist", "ui.jobber.ny.frist", frist)),
  el("h3", { text: t("ui.jobber.ny.milepaeler") }),
  el("p", { class: "muted", text: t("ui.jobber.ny.milepaeler_tekst") }),
  rader.boks, el("div", { class: "knapperad" }, rader.ny),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const feil = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus?.focus();
    };
    const ore = pris.value.trim() ? tilOre(pris.value) : 0;
    const liste = rader.les();
    if (!kunde.value.trim()) return feil("ui.jobber.feil.kunde", kunde);
    if (!navn.value.trim()) return feil("ui.jobber.feil.navn", navn);
    if (ore === null) return feil("ui.jobber.feil.pris", pris);
    if (!frist.value) return feil("ui.jobber.feil.frist", frist);
    if (liste === null) {
      return feil("ui.jobber.feil.milepael", rader.boks.querySelector("input"));
    }
    const k = { kunde: kunde.value.trim(), navn: navn.value.trim(),
      avtalt_ore: ore, frist: frist.value };
    if (liste.length) k.milepaeler = liste;
    knapp.disabled = true;
    return registrerJobb(k)
      .then((svar) => ferdig(svar, t(svar.paaminnelse === false
        ? "ui.jobber.ny.ok_uten_frist" : "ui.jobber.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil
          && (e.status === 400 || e.status === 409)
          ? "ui.jobber.feil.skjema" : "ui.jobber.feil.generell");
        meldLive(melding.textContent);
      });
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button")) x.disabled = true;
  }
  return f;
}

export function visJobber(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const alle = d.jobber || [];
    const aktive = alle.filter((j) => j.aktiv);
    const ferdige = alle.filter((j) => !j.aktiv);
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t(e instanceof ApiFeil && (e.status === 400
        || e.status === 409) ? "ui.jobber.feil.avvist"
        : "ui.jobber.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `jb-${navn}-t` },
        el("h2", { id: `jb-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("liste", t("ui.jobber.fane.liste"),
        aktive.length ? nokkeltall([
          { tall: s.aktive || 0, tekst: t("ui.kpi.paagaar") },
          { tall: s.over_fristen || 0, tekst: t("ui.kpi.over_fristen"),
            tone: s.over_fristen ? "stopp" : null },
          { tall: s.over_pris || 0, tekst: t("ui.kpi.over_pris"),
            tone: s.over_pris ? "stopp" : null }]) : null,
        aktive.length ? el("p", { class: "muted sr-only",
          text: t("ui.jobber.sammendrag")
            .replace("{aktive}", String(s.aktive || 0))
            .replace("{over_fristen}", String(s.over_fristen || 0))
            .replace("{over_pris}", String(s.over_pris || 0)) }) : null,
        aktive.length ? el("div", { class: "vakt-liste" },
          ...aktive.map((j, i) => jobbkort(j, i, ctx, handling)))
          : alle.length ? el("p", { text: t("ui.jobber.ingen_aktive") })
            : tomListe(t("ui.jobber.ingen"), "jobber",
              t("ui.jobber.fane.ny"))),
      seksjon("ny", t("ui.jobber.fane.ny"), nyttskjema(ctx,
        (ny, ok) => tegn(ny, ok, t("ui.jobber.fane.liste")))),
      seksjon("ferdige", t("ui.jobber.fane.ferdige"),
        ferdige.length ? el("div", { class: "vakt-liste" },
          ...ferdige.map((j, i) => jobbkort(j, aktive.length + i, ctx,
            handling)))
          : el("p", { text: t("ui.jobber.ingen_ferdige") })));
    sett(hoved,
      ...flateHode(t("ui.nav.jobber"), t("ui.jobber.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentJobber(), (d) => tegn(d));
}
