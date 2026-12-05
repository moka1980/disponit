// AVTALER (272) — firmaets løpende avtaler, med varsel før siste dag for
// oppsigelse.
//
// Eier 5/12: «Ta lisenser og avtaler først. Bygg den helt ferdig.»
// Husleie, forsikring, leasing, abonnementer og programvare fornyes av
// seg selv hvis ingen sier dem opp i tide. Her legger firmaet inn
// avtalen én gang; så kommer varselet 60, 30 og 7 dager før SISTE DAG
// DET KAN SIES OPP — ikke før fornyelsen, da er det for sent.
//
// SIDEN ER NY, REGISTERET ER DET IKKE. Alt lagres i lisensregisteret
// (M-22, migrasjon 098) gjennom `/v1/lisens`; varslene køes av den
// samme sveipen. Modulflaten «Lisenser og abonnementer» står urørt.
// Denne siden er den samme sannheten med færre felt:
//
// * den som legger inn avtalen, får varselet — med mindre hun velger en
//   kollega (registeret krever en eier; siden foreslår henne selv),
// * oppsigelsesfristen velges i måneder, slik avtalen sier det,
// * «hvor ligger avtalen» kan stå tomt.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
// «Avtaler», «Ny avtale» og «Avsluttet».
//
// EN AVTALE KAN IKKE RETTES — det er registerets dom (navnet, fristen og
// kilden er frosset, så et varsel aldri kan gjemmes bak en endring). Er
// noe skrevet feil, avsluttes avtalen og legges inn på nytt.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentJson, hentMedlemmer, registrerLisens,
         fornyLisens, avsluttLisens } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
export const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");

// «12000.00» -> «12 000 kr». Strengen deles, den regnes ikke om: beløpet
// er et eksakt NUMERIC, og et flyttall hører ikke hjemme her.
export function kroner(streng) {
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(String(streng ?? ""));
  if (!m) return "";
  const hele = m[1].replace(/^0+(?=\d)/, "").replace(/\B(?=(\d{3})+$)/g, " ");
  const ore = (m[2] || "").padEnd(2, "0");
  return `${hele}${ore === "00" ? "" : `,${ore}`} kr`;
}

// «12 000», «12000,50» -> «12000.50». null når det ikke er et beløp.
export function tilBelop(verdi) {
  const ren = String(verdi ?? "").replace(/\s/g, "").replace(",", ".");
  if (!/^\d{1,11}(\.\d{1,2})?$/.test(ren)) return null;
  const [hele, des = ""] = ren.split(".");
  return `${Number(hele)}.${des.padEnd(2, "0")}`;
}

// Summen av årskostnadene i ØRE, med heltall hele veien.
export function sumOre(avtaler) {
  let sum = 0;
  for (const a of avtaler) {
    const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(String(a.kostnad_aar ?? ""));
    if (!m || (a.valuta && a.valuta !== "NOK")) continue;
    sum += Number(m[1]) * 100 + Number((m[2] || "").padEnd(2, "0"));
  }
  return sum;
}
const kronerFraOre = (ore) =>
  kroner(`${Math.trunc(ore / 100)}.${String(ore % 100).padStart(2, "0")}`);

// Oppsigelsesfristene avtaler faktisk har. Registeret teller døgn.
export const FRISTER = [["ingen", "ingen"], ["14", "14d"], ["30", "1m"],
  ["60", "2m"], ["90", "3m"], ["180", "6m"], ["365", "12m"]];

export const HURTIGVALG = ["leie", "forsikring", "leasing", "strom",
  "telefon", "program"];

// Samme dag neste år — det vanligste svaret på «når fornyes den igjen?».
export function etAarEtter(iso) {
  const [aa, mm, dd] = iso.split("-").map(Number);
  const d = new Date(Date.UTC(aa + 1, mm - 1, dd));
  // 29. februar finnes ikke neste år: da er det 28.
  if (d.getUTCMonth() !== mm - 1) d.setUTCDate(0);
  return d.toISOString().slice(0, 10);
}

// HVA SOM ER NESTE STEG, i ord. `dogn_til_beslutning` er regnet i basen.
export function tilstand(a) {
  const n = a.dogn_til_beslutning;
  const D = (s) => t(`ui.avtaler.${s}`)
    .replace("{siste}", dato(a.beslutningsdato))
    .replace("{fornyes}", dato(a.fornyelsesdato))
    .replace("{n}", String(Math.abs(n)));
  const harFrist = a.oppsigelsesfrist_dogn != null
    && a.oppsigelsesfrist_dogn > 0;
  if (a.fornyelsestype === "engang") {
    return n < 0 ? { merke: "utlopt", klasse: "ukjent", tekst: D("t.utlopt") }
      : { merke: "utloper", klasse: n <= 30 ? "unntak" : "tillat",
        tekst: D(n === 0 ? "t.utloper_i_dag"
          : n === 1 ? "t.utloper_i_morgen" : "t.utloper") };
  }
  if (n < 0) {
    // Fristen er ute. Fornyes den av seg selv, er valget tatt for dem.
    return { merke: "for_sent", klasse: "stopp", tekst: D(
      a.fornyelsestype === "automatisk" ? "t.for_sent_auto" : "t.for_sent") };
  }
  const klasse = n <= 7 ? "stopp" : n <= 30 ? "unntak" : "tillat";
  const merke = n <= 30 ? "snart" : "lopende";
  if (n === 0) return { merke, klasse, tekst: D("t.i_dag") };
  // «om 1 dager» er ikke norsk: én dag igjen heter «i morgen».
  const imorgen = n === 1 ? "_i_morgen" : "";
  return { merke, klasse,
    tekst: D((harFrist ? "t.si_opp" : "t.fornyes") + imorgen) };
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

function avtalekort(a, ctx, handling) {
  const skriver = kan(ctx, "bestilling:opprett");
  const s = tilstand(a);
  const biter = [a.leverandor];
  if (a.kostnad_aar != null) {
    biter.push(a.valuta && a.valuta !== "NOK"
      ? `${a.kostnad_aar} ${a.valuta} ${t("ui.avtaler.per_aar")}`
      : `${kroner(a.kostnad_aar)} ${t("ui.avtaler.per_aar")}`);
  }
  biter.push(t(`ui.avtaler.type.${a.fornyelsestype}`)
    .replace("{dato}", dato(a.fornyelsesdato)));
  // Hvem som får varselet, står bare når det er EN ANNEN enn henne selv.
  if (a.eier_navn && a.eier_bruker_id !== ctx.bruker_id) {
    biter.push(t("ui.avtaler.varsles").replace("{navn}", a.eier_navn));
  }
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: a.produkt }),
    el("p", { class: "muted", text: biter.join(" · ") }),
    el("p", {}, el("strong", { class: `merke ${s.klasse}`,
      text: t(`ui.avtaler.merke.${s.merke}`) }), " ",
    el("span", { class: "muted", text: s.tekst })));
  if (!skriver) return kort;

  // TO HANDLINGER, og begge spør om det ene de trenger — på kortet, ikke
  // i en dialog: «Fornyet» om den nye datoen, «Avslutt» om hvorfor.
  const rad = el("div", { class: "knapperad" });
  const under = el("div", { class: "av-under" });
  const lukk = () => { sett(under); rad.hidden = false; };
  const apne = (...barn) => {
    rad.hidden = true;
    sett(under, ...barn);
    under.querySelector("input, select")?.focus();
  };
  const fornyet = el("button", { type: "button", class: "knapp liten primar",
    text: t("ui.avtaler.fornyet"),
    "aria-label": `${t("ui.avtaler.fornyet")}: ${a.produkt}` });
  fornyet.addEventListener("click", () => {
    const id = `av-ny-${a.lisens_id}`;
    const ny = el("input", { id, class: "felt-inp", type: "date",
      required: "", value: etAarEtter(a.fornyelsesdato) });
    const ok = el("button", { type: "submit", class: "knapp liten primar",
      text: t("ui.avtaler.lagre") });
    const avbryt = el("button", { type: "button", class: "knapp liten",
      text: t("ui.avtaler.avbryt") });
    avbryt.addEventListener("click", lukk);
    const f = el("form", { class: "kv-skjema av-inline", novalidate: "" },
      felt(id, "ui.avtaler.ny_dato", ny, "ui.avtaler.ny_dato_hjelp"),
      el("div", { class: "knapperad" }, ok, avbryt));
    f.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (!ny.value || ny.value <= a.fornyelsesdato) {
        meldLive(t("ui.avtaler.feil.dato_fram"));
        ny.setCustomValidity(t("ui.avtaler.feil.dato_fram"));
        ny.reportValidity?.();
        ny.focus();
        return;
      }
      ok.disabled = true;
      handling(fornyLisens(a.lisens_id, ny.value),
        t("ui.avtaler.er_fornyet"));
    });
    ny.addEventListener("input", () => ny.setCustomValidity(""));
    apne(f);
  });
  const avslutt = el("button", { type: "button", class: "knapp liten",
    text: t("ui.avtaler.avslutt"),
    "aria-label": `${t("ui.avtaler.avslutt")}: ${a.produkt}` });
  avslutt.addEventListener("click", () => {
    const id = `av-hv-${a.lisens_id}`;
    const hvorfor = el("select", { id, class: "felt-inp" });
    for (const g of ["sagt_opp", "byttet", "ikke_i_bruk", "feil"]) {
      hvorfor.append(el("option", { value: g,
        text: t(`ui.avtaler.grunn.${g}`) }));
    }
    const ok = el("button", { type: "submit", class: "knapp liten fare",
      text: t("ui.avtaler.avslutt_bekreft") });
    const avbryt = el("button", { type: "button", class: "knapp liten",
      text: t("ui.avtaler.avbryt") });
    avbryt.addEventListener("click", lukk);
    const f = el("form", { class: "kv-skjema av-inline", novalidate: "" },
      felt(id, "ui.avtaler.hvorfor", hvorfor, "ui.avtaler.hvorfor_hjelp"),
      el("div", { class: "knapperad" }, ok, avbryt));
    f.addEventListener("submit", (ev) => {
      ev.preventDefault();
      ok.disabled = true;
      handling(avsluttLisens(a.lisens_id,
        t(`ui.avtaler.grunn.${hvorfor.value}`)), t("ui.avtaler.er_avsluttet"));
    });
    apne(f);
  });
  rad.append(fornyet, avslutt);
  kort.append(rad, under);
  return kort;
}

function avsluttetkort(a) {
  return el("article", { class: "kort vakt-treff" },
    el("h3", { text: a.produkt }),
    el("p", { class: "muted", text: [a.leverandor,
      a.kostnad_aar != null && (!a.valuta || a.valuta === "NOK")
        ? `${kroner(a.kostnad_aar)} ${t("ui.avtaler.per_aar")}` : null,
      t("ui.avtaler.avsluttet_dato").replace("{dato}", dato(a.avsluttet))]
      .filter(Boolean).join(" · ") }),
    el("p", {}, el("strong", { class: "merke ukjent",
      text: t("ui.avtaler.merke.avsluttet") }), " ",
    el("span", { class: "muted", text: a.avslutt_begrunnelse || "" })));
}

// SKJEMAET. Fire ting må fylles ut; resten har et fornuftig standardsvar.
function skjema(ctx, medlemmer, ferdig, feil) {
  const skriver = kan(ctx, "bestilling:opprett");
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const hva = inp("av-hva", { required: "", maxlength: "200" });
  const hvem = inp("av-hvem", { required: "", maxlength: "200" });
  const fornyes = inp("av-dato", { type: "date", required: "" });
  const frist = el("select", { id: "av-frist", class: "felt-inp" });
  for (const [verdi, navn] of FRISTER) {
    frist.append(el("option", { value: verdi,
      text: t(`ui.avtaler.frist.${navn}`) }));
  }
  // INGEN FORHÅNDSVALGT FRIST. Fristen bestemmer når varselet kommer, og
  // den kan ikke rettes etterpå — et standardsvar hun ikke la merke til,
  // ville gitt et varsel på feil dag.
  frist.prepend(el("option", { value: "", text: t("ui.avtaler.frist.velg") }));
  frist.value = "";
  const type = el("select", { id: "av-type", class: "felt-inp" });
  for (const f of ["automatisk", "manuell", "engang"]) {
    type.append(el("option", { value: f, text: t(`ui.avtaler.valg.${f}`) }));
  }
  const kostnad = inp("av-kostnad", { inputmode: "decimal" });
  const kilde = inp("av-kilde", { maxlength: "500" });
  // HVEM FÅR VARSELET. Hun som legger inn avtalen, med mindre hun velger
  // en kollega. Er hun alene i firmaet, er det ingenting å velge.
  const eier = el("select", { id: "av-eier", class: "felt-inp" });
  const andre = medlemmer.filter((m) => m.bruker_id !== ctx.bruker_id);
  eier.append(el("option", { value: ctx.bruker_id || "",
    text: t("ui.avtaler.meg") }));
  for (const m of andre) {
    eier.append(el("option", { value: m.bruker_id,
      text: m.navn || t("ui.eier.uten_navn") }));
  }
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.avtaler.legg_til") });
  // HURTIGVALG: de vanligste avtalene, ett trykk. Teksten kan rettes
  // etterpå («Leie av lokale» → «Leie av lokale, Storgata 12»).
  const hurtig = el("div", { class: "av-hurtig", role: "group",
    "aria-label": t("ui.avtaler.hurtig") });
  for (const n of HURTIGVALG) {
    const k = el("button", { type: "button", class: "knapp liten",
      text: t(`ui.avtaler.hurtig.${n}`) });
    k.addEventListener("click", () => {
      hva.value = t(`ui.avtaler.hurtig.${n}`);
      hvem.focus();
    });
    hurtig.append(k);
  }
  const f = el("form", { class: "kv-skjema lev-skjema av-skjema",
    novalidate: "" },
    el("p", { class: "muted", text: t("ui.avtaler.ny_ingress") }),
    hurtig,
    felt("av-hva", "ui.avtaler.hva", hva),
    felt("av-hvem", "ui.avtaler.hvem", hvem, "ui.avtaler.hvem_hjelp"),
    felt("av-dato", "ui.avtaler.dato", fornyes, "ui.avtaler.dato_hjelp"),
    felt("av-frist", "ui.avtaler.oppsigelse", frist,
      "ui.avtaler.oppsigelse_hjelp"),
    felt("av-kostnad", "ui.avtaler.kostnad", kostnad,
      "ui.avtaler.kostnad_hjelp"),
    // DET FÅ TRENGER, står samlet og lukket: fire felt er nok for de
    // fleste avtaler.
    el("details", { class: "av-flere" },
      el("summary", { text: t("ui.avtaler.flere") }),
      felt("av-type", "ui.avtaler.skjer", type),
      andre.length ? felt("av-eier", "ui.avtaler.varsel_til", eier) : null,
      felt("av-kilde", "ui.avtaler.kilde", kilde, "ui.avtaler.kilde_hjelp")),
    el("div", { class: "knapperad" }, knapp), melding);
  const si = (nokkel, node) => {
    melding.textContent = t(nokkel);
    meldLive(melding.textContent);
    node?.focus();
  };
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (knapp.disabled) return;
    if (!hva.value.trim()) return si("ui.avtaler.feil.hva", hva);
    if (!hvem.value.trim()) return si("ui.avtaler.feil.hvem", hvem);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(fornyes.value)) {
      return si("ui.avtaler.feil.dato", fornyes);
    }
    if (frist.value === "") return si("ui.avtaler.feil.frist", frist);
    const belop = kostnad.value.trim() ? tilBelop(kostnad.value) : "";
    if (belop === null) return si("ui.avtaler.feil.kostnad", kostnad);
    const kropp = { produkt: hva.value.trim(), leverandor: hvem.value.trim(),
      eier_bruker_id: eier.value, fornyelsesdato: fornyes.value,
      fornyelsestype: type.value,
      // Registeret krever en henvisning. Står feltet tomt, sier vi det
      // som er sant: avtalen ble lagt inn her.
      kilde: kilde.value.trim() || t("ui.avtaler.kilde_standard") };
    if (frist.value !== "ingen") {
      kropp.oppsigelsesfrist_dogn = Number(frist.value);
    }
    if (belop) { kropp.kostnad_aar = belop; kropp.valuta = "NOK"; }
    knapp.disabled = true;
    return registrerLisens(kropp).then(() => ferdig())
      .catch((e) => { knapp.disabled = false; feil(e, melding); });
  });
  if (!skriver) {
    for (const k of f.querySelectorAll("input, select, button")) {
      k.disabled = true;
    }
  }
  return f;
}

export function visAvtaler(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  // Lista GJENBRUKES mellom tegninger, så den valgte fanen overlever et
  // trykk (seksjonsfaner.js husker valget per liste-node).
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  let medlemmer = [];
  const visFane = (tittel) => {
    [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel)?.click();
  };
  const hent = () => hentJson("/v1/lisens");

  const tegn = (d, tekst, fane) => {
    const alle = d.lisenser || [];
    const aktive = alle.filter((a) => a.status === "aktiv");
    const avsluttet = alle.filter((a) => a.status !== "aktiv");
    const feil = (e, melding) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      const tekstfeil = t(e instanceof ApiFeil && e.status === 409
        ? "ui.avtaler.feil.tilstand" : "ui.avtaler.feil.generell");
      (melding || kvittering).textContent = tekstfeil;
      meldLive(tekstfeil);
      if (!melding) hent().then((ny) => tegn(ny, tekstfeil)).catch(() => {});
    };
    // Hver handling leser registeret på nytt: svaret på en skriving er en
    // kvittering, ikke lista.
    const handling = (lofte, ok) => lofte.then(hent)
      .then((ny) => tegn(ny, ok)).catch((e) => feil(e));
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `av-${navn}-t` },
        el("h2", { id: `av-${navn}-t`, text: tittel }), ...barn);
    const sum = sumOre(aktive);
    const neste = aktive.find((a) => a.dogn_til_beslutning >= 0);
    sett(liste,
      seksjon("liste", t("ui.avtaler.fane.avtaler"),
        aktive.length ? el("p", { class: "muted", text: [
          t(aktive.length === 1 ? "ui.avtaler.antall_en"
            : "ui.avtaler.antall").replace("{n}", String(aktive.length)),
          sum ? t("ui.avtaler.sum").replace("{sum}", kronerFraOre(sum)) : null,
          neste ? t("ui.avtaler.neste").replace("{hva}", neste.produkt)
            .replace("{dato}", dato(neste.beslutningsdato)) : null]
          .filter(Boolean).join(" ") }) : null,
        aktive.length ? el("div", { class: "vakt-liste" },
          ...aktive.map((a) => avtalekort(a, ctx, handling)))
          : el("p", { text: t("ui.avtaler.ingen") })),
      seksjon("ny", t("ui.avtaler.fane.ny"), skjema(ctx, medlemmer,
        () => hent().then((ny) => tegn(ny, t("ui.avtaler.lagt_til"),
          t("ui.avtaler.fane.avtaler"))).catch((e) => feil(e)), feil)),
      seksjon("avsluttet", t("ui.avtaler.fane.avsluttet"),
        avsluttet.length ? el("div", { class: "vakt-liste" },
          ...avsluttet.map(avsluttetkort))
          : el("p", { text: t("ui.avtaler.ingen_avsluttet") })));
    sett(hoved,
      ...flateHode(t("ui.nav.avtaler"), t("ui.avtaler.undertittel")),
      el("p", { class: "muted", text: t("ui.avtaler.varselregel") }),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    // Uten avtaler er skjemaet det hun skal se.
    const maal = fane || (!alle.length ? t("ui.avtaler.fane.ny") : null);
    if (maal) setTimeout(() => visFane(maal), 0);
  };
  // Kollegene hentes sammen med lista. Feiler det, står hun selv som
  // mottaker — det er standardsvaret uansett.
  medStatus(hoved, ctx, () => Promise.all([hent(),
    hentMedlemmer().catch(() => ({ medlemmer: [] }))]),
  ([d, m]) => {
    medlemmer = Array.isArray(m && m.medlemmer) ? m.medlemmer : [];
    tegn(d);
  });
}
