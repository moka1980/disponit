// LIKVIDITET (288) — hva som kommer inn og går ut de neste ukene.
//
// Eier 25/12: «Likviditet — enkel oversikt over hva som kommer inn og går
// ut de neste ukene, bygget på Utestående og det firmaet legger inn
// selv.» Spørsmålet hun har, er ett: rekker pengene til lønna?
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Uke for uke» — saldoen ved slutten av hver av de neste åtte ukene,
//                   og første uke den går under null. Saldoen på konto
//                   skrives inn her.
// * «Inn og ut»   — det firmaet selv har lagt inn: lønn, husleie, mva.
// * «Ny post»     — beløp, dato, og om den gjentas.
//
// DETTE ER IKKE EN PROGNOSE: det er en sum av det firmaet har skrevet inn
// og fakturaene i Utestående. Siden sier det — og sier hva som IKKE er
// regnet med (forfalte fakturaer).
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentPengeflyt, settPengesaldo,
         nyPengepost, slettPengepost } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, toTrinn } from "./felles.js";
import { kr, tilOre } from "./kundetilbud.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const kort = (iso) => (iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.` : "");
const iDagIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
    + `${String(d.getDate()).padStart(2, "0")}`;
};

// «-12 500,50» -> øre, også under null (kassekreditt). null = ikke et
// beløp.
export function tilSaldoOre(verdi) {
  const ren = String(verdi ?? "").replace(/\s/g, "").replace("−", "-");
  const minus = ren.startsWith("-");
  const ore = tilOre(minus ? ren.slice(1) : ren);
  if (ore === null) return null;
  return minus ? -ore : ore;
}

// Dommen over de åtte ukene, i ord.
export function dom(plan) {
  if (plan.under_null_fra) {
    return { klasse: "stopp", tekst: t("ui.pengeflyt.dom.under")
      .replace("{dato}", dato(plan.under_null_fra)) };
  }
  return { klasse: "tillat", tekst: t("ui.pengeflyt.dom.holder")
    .replace("{belop}", kr(plan.laveste.saldo_ore))
    .replace("{dato}", dato(plan.laveste.uke_fra)) };
}

function saldoskjema(d, ctx, ferdig) {
  const inp = el("input", { id: "pf-saldo", class: "felt-inp",
    inputmode: "decimal", autocomplete: "off", maxlength: "20",
    "aria-describedby": "pf-saldo-h",
    value: d.saldo ? (d.saldo.saldo_ore / 100).toFixed(2).replace(".", ",")
      : "" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t(d.saldo ? "ui.pengeflyt.saldo.oppdater"
      : "ui.pengeflyt.saldo.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("div", { class: "felt" },
    el("label", { for: "pf-saldo", text: t("ui.pengeflyt.saldo.ledetekst") }),
    inp,
    el("p", { id: "pf-saldo-h", class: "hjelpetekst",
      text: t("ui.pengeflyt.saldo.hjelp") })),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const ore = tilSaldoOre(inp.value);
    if (ore === null) {
      melding.textContent = t("ui.pengeflyt.feil.saldo");
      meldLive(melding.textContent);
      inp.focus();
      return undefined;
    }
    knapp.disabled = true;
    return settPengesaldo(ore)
      .then((svar) => ferdig(svar, t("ui.pengeflyt.saldo.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t("ui.pengeflyt.feil.generell");
        meldLive(melding.textContent);
      });
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button")) x.disabled = true;
  }
  return f;
}

function uketabell(plan) {
  const celle = (tekst, klasse) => el("td", { class: klasse || "", text: tekst });
  return el("div", { class: "tabellrull" },
    el("table", { class: "tabell pf-tabell" },
      el("caption", { class: "sr-only", text: t("ui.pengeflyt.tabell") }),
      el("thead", {}, el("tr", {},
        el("th", { scope: "col", text: t("ui.pengeflyt.kol.uke") }),
        el("th", { scope: "col", class: "tall",
          text: t("ui.pengeflyt.kol.inn") }),
        el("th", { scope: "col", class: "tall",
          text: t("ui.pengeflyt.kol.ut") }),
        el("th", { scope: "col", class: "tall",
          text: t("ui.pengeflyt.kol.saldo") }))),
      el("tbody", {}, ...plan.uker.map((u) => el("tr", {},
        el("th", { scope: "row" },
          `${kort(u.fra)}–${kort(u.til)}`,
          u.linjer.length ? el("details", { class: "pf-linjer" },
            el("summary", { text: t(u.linjer.length === 1
              ? "ui.pengeflyt.linjer_en" : "ui.pengeflyt.linjer")
              .replace("{n}", String(u.linjer.length)) }),
            el("ul", { class: "site-list" }, ...u.linjer.map((x) =>
              el("li", { text: `${kort(x.dato)} ${x.tekst}: `
                + `${x.retning === "ut" ? "−" : "+"}${kr(x.belop_ore)}` }))))
            : null),
        celle(u.inn_ore ? kr(u.inn_ore) : "–", "tall"),
        celle(u.ut_ore ? kr(u.ut_ore) : "–", "tall"),
        el("td", { class: "tall" }, el("strong", {
          class: u.saldo_ore < 0 ? "pf-minus" : "",
          text: kr(u.saldo_ore) })))))));
}

function oversikt(d, ctx, ferdig) {
  if (!d.saldo) {
    return [el("p", { text: t("ui.pengeflyt.start") }),
      saldoskjema(d, ctx, ferdig)];
  }
  const p = d.plan;
  const dommen = dom(p);
  return [
    el("p", {}, el("strong", { class: `merke ${dommen.klasse}`,
      text: dommen.tekst })),
    el("p", { class: "muted", text: t("ui.pengeflyt.saldo.linje")
      .replace("{belop}", kr(d.saldo.saldo_ore))
      .replace("{dato}", dato(d.saldo.dato)) }),
    d.saldo.gammel ? el("p", {}, el("strong", { class: "merke unntak",
      text: t("ui.pengeflyt.saldo.gammel")
        .replace("{n}", String(d.saldo.dogn_gammel)) })) : null,
    uketabell(p),
    p.forfalt.antall ? el("p", { class: "muted",
      text: t(p.forfalt.antall === 1 ? "ui.pengeflyt.forfalt_en"
        : "ui.pengeflyt.forfalt")
        .replace("{n}", String(p.forfalt.antall))
        .replace("{belop}", kr(p.forfalt.sum_ore)) }) : null,
    d.fakturaer_lest === false ? el("p", { class: "muted",
      text: t("ui.pengeflyt.uten_fakturaer") }) : null,
    el("p", { class: "muted", text: t("ui.pengeflyt.forbehold") }),
    el("details", { class: "pf-saldo" },
      el("summary", { text: t("ui.pengeflyt.saldo.endre") }),
      saldoskjema(d, ctx, ferdig))];
}

function postskjema(ctx, ferdig) {
  const valg = (id, par) => el("select", { id, class: "felt-inp" },
    ...par.map(([v, n]) => el("option", { value: v, text: t(n) })));
  const retning = valg("pf-retning", [["ut", "ui.pengeflyt.retning.ut"],
    ["inn", "ui.pengeflyt.retning.inn"]]);
  const tekst = el("input", { id: "pf-tekst", class: "felt-inp",
    autocomplete: "off", maxlength: "120", required: "",
    "aria-describedby": "pf-tekst-h" });
  const belop = el("input", { id: "pf-belop", class: "felt-inp",
    inputmode: "decimal", autocomplete: "off", maxlength: "20",
    required: "" });
  const naar = el("input", { id: "pf-dato", class: "felt-inp", type: "date",
    required: "", value: iDagIso() });
  const gjentas = valg("pf-gjentas", [
    ["engang", "ui.pengeflyt.gjentas.engang"],
    ["maanedlig", "ui.pengeflyt.gjentas.maanedlig"],
    ["ukentlig", "ui.pengeflyt.gjentas.ukentlig"]]);
  const til = el("input", { id: "pf-til", class: "felt-inp", type: "date",
    "aria-describedby": "pf-til-h" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.pengeflyt.ny.lagre") });
  const felt = (id, ledetekst, kontroll, hjelp) =>
    el("div", { class: "felt" },
      el("label", { for: id, text: t(ledetekst) }), kontroll,
      hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst",
        text: t(hjelp) }) : null);
  const tilfelt = felt("pf-til", "ui.pengeflyt.ny.til", til,
    "ui.pengeflyt.ny.til_hjelp");
  // «Til og med» gir bare mening for en post som gjentas.
  const visTil = () => { tilfelt.hidden = gjentas.value === "engang"; };
  gjentas.addEventListener("change", visTil);
  visTil();
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("p", { class: "muted", text: t("ui.pengeflyt.ny.ingress") }),
  el("div", { class: "kt-to" },
    felt("pf-retning", "ui.pengeflyt.ny.retning", retning),
    felt("pf-tekst", "ui.pengeflyt.ny.tekst", tekst,
      "ui.pengeflyt.ny.tekst_hjelp")),
  el("div", { class: "kt-to" },
    felt("pf-belop", "ui.pengeflyt.ny.belop", belop),
    felt("pf-dato", "ui.pengeflyt.ny.dato", naar)),
  el("div", { class: "kt-to" },
    felt("pf-gjentas", "ui.pengeflyt.ny.gjentas", gjentas), tilfelt),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const si = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    if (!tekst.value.trim()) return si("ui.pengeflyt.feil.tekst", tekst);
    const ore = tilOre(belop.value);
    if (!ore) return si("ui.pengeflyt.feil.belop", belop);
    if (!naar.value) return si("ui.pengeflyt.feil.dato", naar);
    const k = { retning: retning.value, tekst: tekst.value.trim(),
      belop_ore: ore, dato: naar.value, gjentas: gjentas.value };
    if (gjentas.value !== "engang" && til.value) {
      if (til.value < naar.value) return si("ui.pengeflyt.feil.til", til);
      k.til_dato = til.value;
    }
    knapp.disabled = true;
    return nyPengepost(k)
      .then((svar) => ferdig(svar, t("ui.pengeflyt.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.pengeflyt.feil.skjema" : "ui.pengeflyt.feil.generell");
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

export function visPengeflyt(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const poster = d.poster || [];
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t("ui.pengeflyt.feil.generell"), t("ui.pengeflyt.fane.poster"));
    };
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `pf-${navn}-t` },
        el("h2", { id: `pf-${navn}-t`, text: tittel }), ...barn);
    const postrad = (p) => {
      const li = el("li", { class: "kvakt-rad" },
        el("strong", { class: `merke ${p.passert ? "ukjent"
          : p.retning === "inn" ? "tillat" : "unntak"}`,
        text: t(p.passert ? "ui.pengeflyt.merke.passert"
          : `ui.pengeflyt.merke.${p.retning}`) }),
        el("div", { class: "kvakt-hvem" },
          el("strong", { text: `${p.tekst} · ${kr(p.belop_ore)}` }),
          el("span", { class: "muted", text: [
            t(`ui.pengeflyt.naar.${p.gjentas}`)
              .replace("{dato}", dato(p.dato)),
            p.til_dato ? t("ui.pengeflyt.til_linje")
              .replace("{dato}", dato(p.til_dato)) : null]
            .filter(Boolean).join(" · ") })));
      if (kan(ctx, "bestilling:opprett")) {
        const b = el("button", { type: "button", class: "knapp liten",
          text: t("ui.pengeflyt.ta_bort"),
          "aria-label": `${t("ui.pengeflyt.ta_bort")}: ${p.tekst}` });
        toTrinn(b, () => {
          b.disabled = true;
          slettPengepost(p.post_id)
            .then((ny) => tegn(ny, t("ui.pengeflyt.tatt_bort"),
              t("ui.pengeflyt.fane.poster")))
            .catch(feil);
        }, "ui.felles.ja_ta_bort");
        li.append(el("div", { class: "knapperad" }, b));
      }
      return li;
    };
    sett(liste,
      seksjon("uker", t("ui.pengeflyt.fane.uker"),
        ...oversikt(d, ctx, (ny, ok) => tegn(ny, ok))),
      seksjon("poster", t("ui.pengeflyt.fane.poster"),
        el("p", { class: "muted", text: t("ui.pengeflyt.poster_tekst") }),
        poster.length ? el("ul", { class: "kvakt-liste" },
          ...poster.map(postrad))
          : el("p", { text: t("ui.pengeflyt.ingen_poster") })),
      seksjon("ny", t("ui.pengeflyt.fane.ny"), postskjema(ctx,
        (ny, ok) => tegn(ny, ok, t("ui.pengeflyt.fane.uker")))));
    sett(hoved,
      ...flateHode(t("ui.nav.pengeflyt"), t("ui.pengeflyt.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentPengeflyt(), (d) => tegn(d));
}
