// TILBUD MED OPPFØLGING (270) — firmaets prisliste, tilbudene og
// påminnelsen som går av seg selv.
//
// Eier 5/12: «hva er neste modul kunden er villig til å betale for?» En
// håndverker skriver tilbud om kvelden og glemmer å følge dem opp. Her
// skriver hun det fra prislista si, sender det fra firmaets egen e-post,
// og kunden får ÉN vennlig påminnelse hvis hun ikke svarer.
//
// FIRE FANER (eier: «husk alltid bruke tabmeny i dashboard»). Flaten
// tegner fire seksjoner; seksjonsfaner.js gjør dem til faner:
//
// * «Tilbud»        — lista, med det ene som er neste steg på hvert kort.
// * «Nytt tilbud»   — skjemaet. Summen regnes mens hun skriver; den som
//                     gjelder, er basens.
// * «Prisliste»     — varene og timeprisene hun plukker linjer fra.
// * «Innstillinger» — avsender, signatur, påminnelse og mva.
//
// FLATEN SENDER INGENTING. «Send» legger tilbudet i kø; planarbeideren
// sender det innen fem minutter, og kortet sier hva som skjedde.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentKundetilbud, hentKundetilbudDetalj,
         lagreKundetilbud, sendKundetilbud, settKundetilbudStatus,
         slettKundetilbud, settPrislistevare, settKundetilbudOppsett }
  from "../api.js";
import { meldLive } from "../komponenter.js";
import { nokkeltall, flateHode, medStatus, iSkuff, tomListe } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");

// 1250000 -> «12 500,00 kr». Heltallsaritmetikk, aldri via /100.
export function kr(ore) {
  if (typeof ore !== "number" || !Number.isInteger(ore)) return "—";
  const a = Math.abs(ore);
  const hele = String(Math.trunc(a / 100)).replace(/\B(?=(\d{3})+$)/g, " ");
  return `${ore < 0 ? "-" : ""}${hele},${String(a % 100).padStart(2, "0")} kr`;
}

// «950», «950,50», «1 250.5» -> øre. null når det ikke er et beløp.
export function tilOre(verdi) {
  const ren = String(verdi ?? "").replace(/\s/g, "").replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(ren)) return null;
  const [hele, des = ""] = ren.split(".");
  return Number(hele) * 100 + Number(des.padEnd(2, "0"));
}

// «2,5» -> 2.5. null når det ikke er et antall med høyst to desimaler.
export function tilAntall(verdi) {
  const ren = String(verdi ?? "").replace(/\s/g, "").replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(ren)) return null;
  const n = Number(ren);
  return n > 0 ? n : null;
}

// Linjesummen, slik basen regner den: antall × pris, avrundet til hele øre.
export const linjesum = (antall, ore) =>
  Math.round(Math.round(antall * 100) * ore / 100);

const iDag = () => new Date();
const isoOm = (dager) => {
  const d = iDag();
  d.setDate(d.getDate() + dager);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
    + `${String(d.getDate()).padStart(2, "0")}`;
};

// Det Kundeservice la igjen da hun trykket «Lag tilbud» på en henvendelse.
// I MINNET, ikke i nettleserens lager: de to sidene er samme app (bare
// adressen etter # byttes), og et navn og et emne skal ikke bli liggende
// igjen etter at fanen er lukket. Brukes ÉN gang.
let fraHenvendelse = null;
export function leggIgjenUtkast(utkast) {
  fraHenvendelse = utkast && typeof utkast === "object" ? { ...utkast } : null;
}
function hentUtkast() {
  const u = fraHenvendelse;
  fraHenvendelse = null;
  return u;
}

function statusMerke(x) {
  const klasse = { vunnet: "tillat", tapt: "ukjent", feilet: "stopp",
    sendt: "unntak", sendes: "unntak", utkast: "ukjent" }[x.status] || "ukjent";
  let tekst = t(`ui.kundetilbud.status.${x.status}`);
  if (x.status === "sendt") tekst += ` ${dato(x.sendt_ts)}`;
  return el("strong", { class: `merke ${klasse}`, text: tekst });
}

// Hva som skjer videre med et sendt tilbud — i ord, så hun ikke lurer.
function oppfolgingstekst(x) {
  if (x.status === "feilet") {
    return t(`ui.kundetilbud.feil.${x.feil_grunn}`,
      t("ui.kundetilbud.feil.ukjent"));
  }
  if (x.status === "sendes") return t("ui.kundetilbud.sendes_tekst");
  if (x.status !== "sendt") return "";
  // 271: kunden har skrevet til firmaet etter at tilbudet gikk. Da går
  // det ingen (flere) påminnelser — svaret ligger i Kundeservice.
  if (x.svart) return t("ui.kundetilbud.svart");
  if (x.purret_ts) {
    return t("ui.kundetilbud.purret").replace("{dato}", dato(x.purret_ts));
  }
  if (!x.purre) return t("ui.kundetilbud.purres_ikke");
  const d = new Date(x.sendt_ts);
  d.setDate(d.getDate() + x.purredager);
  return t("ui.kundetilbud.purres").replace("{dato}",
    dato(d.toISOString()));
}

function tilbudskort(x, ctx, handling) {
  const skriver = kan(ctx, "bestilling:opprett");
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: t("ui.kundetilbud.kort_tittel")
      .replace("{nr}", String(x.nummer)).replace("{tittel}", x.tittel) }),
    el("p", { class: "muted", text: [x.kunde_navn, x.kunde_maske,
      kr(x.sum_ore), t("ui.kundetilbud.gyldig").replace("{dato}",
        dato(x.gyldig_til))].join(" · ") }),
    el("p", {}, statusMerke(x), " ",
      el("span", { class: "muted", text: oppfolgingstekst(x) })));
  if (!skriver) return kort;
  const rad = el("div", { class: "knapperad" });
  const knapp = (nokkel, fn, klasse = "knapp liten") => {
    const b = el("button", { type: "button", class: klasse, text: t(nokkel),
      "aria-label": `${t(nokkel)}: ${x.tittel}` });
    b.addEventListener("click", () => { b.disabled = true; fn(b); });
    rad.append(b);
  };
  if (x.status === "utkast" || x.status === "feilet") {
    knapp("ui.kundetilbud.send", () => handling(sendKundetilbud(x.tilbud_id),
      t("ui.kundetilbud.lagt_i_ko")), "knapp liten primar");
    knapp("ui.kundetilbud.endre", () => handling.endre(x));
    knapp("ui.kundetilbud.slett", () => handling(slettKundetilbud(x.tilbud_id),
      t("ui.kundetilbud.slettet")), "knapp liten fare");
  } else if (x.status === "sendt") {
    knapp("ui.kundetilbud.vunnet", () => handling(settKundetilbudStatus(
      x.tilbud_id, "vunnet"), t("ui.kundetilbud.merket")),
    "knapp liten primar");
    knapp("ui.kundetilbud.tapt", () => handling(settKundetilbudStatus(
      x.tilbud_id, "tapt"), t("ui.kundetilbud.merket")));
  } else if (x.status === "vunnet" || x.status === "tapt") {
    knapp("ui.kundetilbud.angre", () => handling(settKundetilbudStatus(
      x.tilbud_id, "sendt"), t("ui.kundetilbud.merket")));
  }
  if (rad.children.length) kort.append(rad);
  return kort;
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

// SKJEMAET. `forste` er det som skal stå der når det åpnes: et utkast hun
// vil rette, det Kundeservice la igjen, eller ingenting.
function tilbudsskjema(d, ctx, forste, ferdig) {
  const o = d.oppsett || {};
  const varer = (d.prisliste || []).filter((v) => v.aktiv);
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const navn = inp("kt-navn", { required: "" });
  const epost = inp("kt-epost", { type: "email", inputmode: "email" });
  const tittel = inp("kt-tittel", { required: "" });
  const innledning = el("textarea", { id: "kt-innledning", rows: "3",
    class: "felt-inp" });
  const gyldig = inp("kt-gyldig", { type: "date", required: "" });
  const purre = el("input", { type: "checkbox", id: "kt-purre" });
  const melding = el("p", { class: "melding", role: "status" });
  const linjeboks = el("div", { class: "kt-linjer" });
  const sumlinje = el("p", { class: "kt-sum", "aria-live": "polite" });
  let redigerer = null;
  let teller = 0;

  const regn = () => {
    let sum = 0;
    let alle = true;
    for (const rad of linjeboks.children) {
      const a = tilAntall(rad.querySelector(".kt-antall").value);
      const p = tilOre(rad.querySelector(".kt-pris").value);
      const ut = rad.querySelector(".kt-linjesum");
      if (a === null || p === null) { ut.textContent = ""; alle = false; }
      else { const s = linjesum(a, p); ut.textContent = kr(s); sum += s; }
    }
    sumlinje.textContent = !linjeboks.children.length ? ""
      : o.mva === false ? t("ui.kundetilbud.sum").replace("{sum}", kr(sum))
        : t("ui.kundetilbud.sum_mva").replace("{sum}", kr(sum))
          .replace("{total}", kr(sum + Math.floor((sum * 25 + 50) / 100)));
    return alle;
  };

  const leggTilLinje = (l = {}) => {
    teller += 1;
    const n = teller;
    const tekst = inp(`kt-l${n}-tekst`, { class: "felt-inp kt-tekst",
      value: l.tekst || "" });
    const antall = inp(`kt-l${n}-antall`, { class: "felt-inp kt-antall",
      inputmode: "decimal", value: l.antall !== undefined
        ? String(l.antall).replace(".", ",") : "1" });
    const enhet = inp(`kt-l${n}-enhet`, { class: "felt-inp kt-enhet",
      value: l.enhet || "stk" });
    const pris = inp(`kt-l${n}-pris`, { class: "felt-inp kt-pris",
      inputmode: "decimal", value: l.enhetspris_ore !== undefined
        ? kr(l.enhetspris_ore).replace(" kr", "").replace(/\s/g, "") : "" });
    const fjern = el("button", { type: "button", class: "knapp liten",
      text: t("ui.kundetilbud.linje.fjern"),
      "aria-label": t("ui.kundetilbud.linje.fjern_aria")
        .replace("{n}", String(n)) });
    const rad = el("fieldset", { class: "kt-linje" },
      el("legend", { class: "sr-only", text: t("ui.kundetilbud.linje.navn")
        .replace("{n}", String(n)) }),
      felt(`kt-l${n}-tekst`, "ui.kundetilbud.linje.tekst", tekst),
      felt(`kt-l${n}-antall`, "ui.kundetilbud.linje.antall", antall),
      felt(`kt-l${n}-enhet`, "ui.kundetilbud.linje.enhet", enhet),
      felt(`kt-l${n}-pris`, "ui.kundetilbud.linje.pris", pris),
      el("div", { class: "kt-linjeslutt" },
        el("strong", { class: "kt-linjesum" }), fjern));
    fjern.addEventListener("click", () => { rad.remove(); regn(); });
    for (const x of [antall, pris]) x.addEventListener("input", regn);
    linjeboks.append(rad);
    regn();
    return tekst;
  };

  const erTom = (rad) => !rad.querySelector(".kt-tekst").value.trim()
    && !rad.querySelector(".kt-pris").value.trim();

  // PLUKK FRA PRISLISTA: ett valg legger til en ferdig linje.
  const velger = el("select", { id: "kt-vare", class: "felt-inp" },
    el("option", { value: "", text: t("ui.kundetilbud.velg_vare") }),
    ...varer.map((v) => el("option", { value: v.vare_id,
      text: `${v.navn} — ${kr(v.pris_ore)} / ${v.enhet}` })));
  velger.addEventListener("change", () => {
    const v = varer.find((x) => x.vare_id === velger.value);
    velger.value = "";
    if (!v) return;
    // Den tomme linja skjemaet åpner med, er en plassholder: den første
    // varen hun plukker, tar plassen dens i stedet for å havne under den.
    for (const rad of [...linjeboks.children]) {
      if (erTom(rad)) rad.remove();
    }
    leggTilLinje({ tekst: v.navn, enhet: v.enhet,
      enhetspris_ore: v.pris_ore }).focus();
  });
  const fri = el("button", { type: "button", class: "knapp liten",
    text: t("ui.kundetilbud.linje.ny") });
  fri.addEventListener("click", () => leggTilLinje().focus());

  const fyll = (x) => {
    redigerer = x.tilbud_id || null;
    navn.value = x.kunde_navn || "";
    epost.value = "";
    epost.placeholder = x.kunde_maske || "";
    tittel.value = x.tittel || "";
    innledning.value = x.innledning || "";
    gyldig.value = x.gyldig_til || isoOm(30);
    purre.checked = x.purre !== undefined ? !!x.purre : o.purre !== false;
    sett(linjeboks);
    teller = 0;
    for (const l of x.linjer || []) leggTilLinje(l);
    if (!(x.linjer || []).length) leggTilLinje();
    overskrift.textContent = redigerer
      ? t("ui.kundetilbud.rett").replace("{nr}", String(x.nummer))
      : t("ui.kundetilbud.nytt_ingress");
    melding.textContent = "";
  };
  const overskrift = el("p", { class: "muted" });

  const kropp = () => {
    // En linje hun aldri fylte ut, er ikke en feil — den er bare tom.
    const linjer = [...linjeboks.children].filter((rad) => !erTom(rad))
      .map((rad) => ({
        tekst: rad.querySelector(".kt-tekst").value.trim(),
        enhet: rad.querySelector(".kt-enhet").value.trim() || "stk",
        antall: tilAntall(rad.querySelector(".kt-antall").value),
        enhetspris_ore: tilOre(rad.querySelector(".kt-pris").value) }));
    const feil = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus?.focus();
      return null;
    };
    if (!navn.value.trim()) return feil("ui.kundetilbud.feil.navn", navn);
    if (!redigerer && !epost.value.trim()) {
      return feil("ui.kundetilbud.feil.epost", epost);
    }
    if (!tittel.value.trim()) return feil("ui.kundetilbud.feil.tittel", tittel);
    if (!gyldig.value) return feil("ui.kundetilbud.feil.gyldig", gyldig);
    if (!linjer.length || linjer.some((l) => !l.tekst || l.antall === null
        || l.enhetspris_ore === null)) {
      return feil("ui.kundetilbud.feil.linjer",
        linjeboks.querySelector("input"));
    }
    const k = { kunde_navn: navn.value.trim(), tittel: tittel.value.trim(),
      innledning: innledning.value.trim(), gyldig_til: gyldig.value,
      linjer, purre: purre.checked };
    if (epost.value.trim()) k.kunde_epost = epost.value.trim();
    if (redigerer) k.tilbud_id = redigerer;
    return k;
  };

  const lagre = el("button", { type: "submit", class: "knapp",
    text: t("ui.kundetilbud.lagre") });
  const lagreSend = el("button", { type: "button", class: "knapp primar",
    text: t("ui.kundetilbud.lagre_send") });
  const kjor = (ogSend) => {
    const k = kropp();
    if (!k) return;
    lagre.disabled = true; lagreSend.disabled = true;
    lagreKundetilbud(k)
      .then((svar) => (ogSend ? sendKundetilbud(svar.tilbud_id) : svar))
      .then((svar) => ferdig(svar, t(ogSend ? "ui.kundetilbud.lagt_i_ko"
        : "ui.kundetilbud.lagret")))
      .catch((e) => {
        lagre.disabled = false; lagreSend.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.kundetilbud.feil.skjema" : "ui.kundetilbud.feil.generell");
        meldLive(melding.textContent);
      });
  };
  lagreSend.addEventListener("click", () => kjor(true));

  const skjema = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  overskrift,
  el("div", { class: "kt-to" },
    felt("kt-navn", "ui.kundetilbud.kunde_navn", navn),
    felt("kt-epost", "ui.kundetilbud.kunde_epost", epost,
      "ui.kundetilbud.kunde_epost_hjelp")),
  el("div", { class: "kt-to" },
    felt("kt-tittel", "ui.kundetilbud.gjelder", tittel,
      "ui.kundetilbud.gjelder_hjelp"),
    felt("kt-gyldig", "ui.kundetilbud.gyldig_til", gyldig)),
  felt("kt-innledning", "ui.kundetilbud.innledning", innledning,
    "ui.kundetilbud.innledning_hjelp"),
  el("h3", { text: t("ui.kundetilbud.linjer") }),
  linjeboks,
  el("div", { class: "knapperad" },
    varer.length ? el("label", { class: "sr-only", for: "kt-vare",
      text: t("ui.kundetilbud.velg_vare") }) : null,
    varer.length ? velger : null, fri),
  sumlinje,
  el("label", { class: "avkryssing", for: "kt-purre" }, purre,
    el("span", { text: t("ui.kundetilbud.purre")
      .replace("{n}", String(o.purredager || 5)) })),
  el("div", { class: "knapperad" }, lagreSend, lagre), melding);
  skjema.addEventListener("submit", (ev) => { ev.preventDefault(); kjor(false); });
  fyll(forste || {});
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of skjema.querySelectorAll("input, button, select, textarea")) {
      x.disabled = true;
    }
  }
  return { skjema, fyll };
}

function prisliste(d, ctx, handling) {
  const skriver = kan(ctx, "bestilling:opprett");
  const melding = el("p", { class: "melding", role: "status" });
  const skjema = (v, idp) => {
    const navn = el("input", { id: `${idp}-navn`, class: "felt-inp",
      autocomplete: "off", value: v?.navn || "" });
    const enhet = el("input", { id: `${idp}-enhet`, class: "felt-inp",
      autocomplete: "off", value: v?.enhet || "stk" });
    const pris = el("input", { id: `${idp}-pris`, class: "felt-inp",
      inputmode: "decimal", autocomplete: "off", value: v
        ? kr(v.pris_ore).replace(" kr", "").replace(/\s/g, "") : "" });
    const knapp = el("button", { type: "submit", class: "knapp primar",
      text: t(v ? "ui.kundetilbud.vare.lagre" : "ui.kundetilbud.vare.legg_til") });
    const f = el("form", { class: "kv-skjema kv-skjema-linje kt-vareform",
      novalidate: "" },
      felt(`${idp}-navn`, "ui.kundetilbud.vare.navn", navn),
      felt(`${idp}-enhet`, "ui.kundetilbud.vare.enhet", enhet),
      felt(`${idp}-pris`, "ui.kundetilbud.vare.pris", pris),
      el("div", { class: "felt" }, knapp));
    f.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const ore = tilOre(pris.value);
      if (!navn.value.trim() || ore === null) {
        melding.textContent = t("ui.kundetilbud.vare.feil");
        meldLive(melding.textContent);
        (navn.value.trim() ? pris : navn).focus();
        return;
      }
      knapp.disabled = true;
      handling(settPrislistevare({ ...(v ? { vare_id: v.vare_id } : {}),
        navn: navn.value.trim(), enhet: enhet.value.trim() || "stk",
        pris_ore: ore, aktiv: v ? v.aktiv : true }),
      t("ui.kundetilbud.vare.lagret"));
    });
    return f;
  };
  const rader = (d.prisliste || []).map((v, i) => {
    const li = el("li", { class: "kvakt-rad" },
      el("div", { class: "kvakt-hvem" },
        el("strong", { text: v.navn }),
        el("span", { class: "muted", text: `${kr(v.pris_ore)} / ${v.enhet}`
          + (v.aktiv ? "" : ` · ${t("ui.kundetilbud.vare.skjult")}`) })));
    if (skriver) {
      const endre = el("button", { type: "button", class: "knapp liten",
        text: t("ui.kundetilbud.endre"),
        "aria-label": `${t("ui.kundetilbud.endre")}: ${v.navn}` });
      const plass = el("div", { class: "kt-vareskjema" });
      endre.addEventListener("click", () => {
        if (plass.children.length) { sett(plass); return; }
        sett(plass, skjema(v, `kt-v${i}`));
        plass.querySelector("input").focus();
      });
      const bytt = el("button", { type: "button", class: "knapp liten",
        text: t(v.aktiv ? "ui.kundetilbud.vare.skjul"
          : "ui.kundetilbud.vare.vis"),
        "aria-label": `${t(v.aktiv ? "ui.kundetilbud.vare.skjul"
          : "ui.kundetilbud.vare.vis")}: ${v.navn}` });
      bytt.addEventListener("click", () => {
        bytt.disabled = true;
        handling(settPrislistevare({ ...v, aktiv: !v.aktiv }),
          t("ui.kundetilbud.vare.lagret"));
      });
      li.append(el("div", { class: "knapperad" }, endre, bytt), plass);
    }
    return li;
  });
  return [
    el("p", { text: t("ui.kundetilbud.prisliste_tekst") }),
    rader.length ? el("ul", { class: "kvakt-liste" }, ...rader)
      : el("p", { class: "muted", text: t("ui.kundetilbud.prisliste_tom") }),
    skriver ? el("h3", { text: t("ui.kundetilbud.vare.ny") }) : null,
    skriver ? skjema(null, "kt-ny") : null, melding];
}

function innstillinger(d, ctx, handling) {
  const o = d.oppsett || {};
  const navn = el("input", { id: "kt-o-navn", class: "felt-inp",
    autocomplete: "organization", value: o.avsender_navn || "" });
  const sign = el("textarea", { id: "kt-o-sign", class: "felt-inp",
    rows: "3" });
  sign.value = o.signatur || "";
  const purre = el("input", { type: "checkbox", id: "kt-o-purre" });
  purre.checked = o.purre !== false;
  const dager = el("input", { id: "kt-o-dager", class: "felt-inp",
    type: "number", min: "2", max: "30", value: String(o.purredager || 5) });
  const mva = el("input", { type: "checkbox", id: "kt-o-mva" });
  mva.checked = o.mva !== false;
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.kundetilbud.oppsett.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
    felt("kt-o-navn", "ui.kundetilbud.oppsett.navn", navn,
      "ui.kundetilbud.oppsett.navn_hjelp"),
    felt("kt-o-sign", "ui.kundetilbud.oppsett.signatur", sign,
      "ui.kundetilbud.oppsett.signatur_hjelp"),
    el("label", { class: "avkryssing", for: "kt-o-purre" }, purre,
      el("span", { text: t("ui.kundetilbud.oppsett.purre") })),
    felt("kt-o-dager", "ui.kundetilbud.oppsett.dager", dager,
      "ui.kundetilbud.oppsett.dager_hjelp"),
    el("label", { class: "avkryssing", for: "kt-o-mva" }, mva,
      el("span", { text: t("ui.kundetilbud.oppsett.mva") })),
    el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const n = Number(dager.value);
    if (!Number.isInteger(n) || n < 2 || n > 30) {
      melding.textContent = t("ui.kundetilbud.oppsett.feil_dager");
      meldLive(melding.textContent);
      dager.focus();
      return;
    }
    knapp.disabled = true;
    handling(settKundetilbudOppsett({ avsender_navn: navn.value.trim(),
      signatur: sign.value.trim(), purre: purre.checked, purredager: n,
      mva: mva.checked }), t("ui.kundetilbud.oppsett.lagret"));
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button, textarea")) {
      x.disabled = true;
    }
  }
  return f;
}

export function visKundetilbud(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  // Lista GJENBRUKES mellom tegninger, så den valgte fanen overlever et
  // trykk (seksjonsfaner.js husker valget per liste-node).
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  let utkast = hentUtkast();

  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };

  const tegn = (d, tekst, fane) => {
    const tilbud = d.tilbud || [];
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      // Meldingen går GJENNOM tegningen: `tegn` setter kvitteringslinja,
      // og en melding satt før den ble visket ut i samme øyeblikk (målt
      // 25/12: «serveren sa nei» sto aldri på skjermen).
      tegn(d, t(e instanceof ApiFeil && e.status === 409
        ? "ui.kundetilbud.feil.tilstand" : "ui.kundetilbud.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    let skjemaet = null;
    // «ENDRE» ÅPNER SKJEMAET I SKUFFEN (28/12), som Utestående.
    let skuff = null;
    const lukkSkuff = () => { const s = skuff; skuff = null; s?.lukk(); };
    handling.endre = (x) => hentKundetilbudDetalj(x.tilbud_id)
      .then((detalj) => {
        skjemaet.fyll(detalj);
        skuff = iSkuff(skjemaet.skjema,
          t("ui.sok.tilbud").replace("{nr}", String(detalj.nummer ?? x.nummer)),
          () => { if (skuff) { skuff = null; skjemaet.fyll({}); } });
      }).catch(feil);
    skjemaet = tilbudsskjema(d, ctx, utkast, (ny, ok) => {
      lukkSkuff();
      tegn(ny, ok, t("ui.kundetilbud.fane.tilbud"));
    });
    const haddeUtkast = !!utkast;
    utkast = null;
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `kt-${navn}-t` },
        el("h2", { id: `kt-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("tilbud", t("ui.kundetilbud.fane.tilbud"),
        tilbud.length ? nokkeltall([
          { tall: s.venter || 0, tekst: t("ui.kpi.venter_svar"),
            under: kr(s.sum_venter_ore || 0) },
          { tall: s.vunnet || 0, tekst: t("ui.kpi.vunnet"),
            under: kr(s.sum_vunnet_ore || 0) },
          { tall: s.utkast || 0, tekst: t("ui.kpi.utkast") }]) : null,
        tilbud.length ? el("p", { class: "muted sr-only",
          text: t("ui.kundetilbud.sammendrag")
            .replace("{venter}", String(s.venter || 0))
            .replace("{sum_venter}", kr(s.sum_venter_ore || 0))
            .replace("{vunnet}", String(s.vunnet || 0))
            .replace("{sum_vunnet}", kr(s.sum_vunnet_ore || 0)) }) : null,
        tilbud.length ? el("div", { class: "vakt-liste" },
          ...tilbud.map((x) => tilbudskort(x, ctx, handling)))
          : tomListe(t("ui.kundetilbud.ingen"), "kundetilbud",
            t("ui.kundetilbud.fane.nytt"))),
      seksjon("nytt", t("ui.kundetilbud.fane.nytt"), skjemaet.skjema),
      seksjon("prisliste", t("ui.kundetilbud.fane.prisliste"),
        ...prisliste(d, ctx, handling)),
      seksjon("oppsett", t("ui.kundetilbud.fane.oppsett"),
        innstillinger(d, ctx, handling)));
    sett(hoved,
      ...flateHode(t("ui.nav.kundetilbud"), t("ui.kundetilbud.undertittel")),
      // UTEN POSTBOKS KAN INGENTING SENDES. Det sies FØR hun har skrevet
      // et tilbud, med veien dit.
      d.postboks ? el("p", { class: "muted",
        text: t("ui.kundetilbud.sendes_fra").replace("{postboks}",
          d.postboks) })
        : el("div", { class: "banner guard" },
          el("span", { text: t("ui.kundetilbud.ingen_postboks") }), " ",
          el("a", { class: "lenkeknapp", href: "#/epost",
            text: t("ui.kundetilbud.koble_til") })),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    // Kom hun fra en henvendelse, eller har hun ingen tilbud ennå, er
    // skjemaet det hun skal se.
    const maal = fane || (haddeUtkast ? t("ui.kundetilbud.fane.nytt") : null);
    if (maal) setTimeout(() => visFane(maal), 0);
  };
  medStatus(hoved, ctx, () => hentKundetilbud(), (d) => tegn(d));
}
