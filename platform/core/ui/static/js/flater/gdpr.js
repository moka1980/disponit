// PERSONVERNFORESPØRSLER (279) — den enkle siden oppå M-30.
//
// Eier 25/12: «Bygg enkel side». Noen ber om å få se, rette eller slette
// opplysningene firmaet har om dem. Firmaet har én måned på å svare. Her
// fører hun inn forespørselen, ser fristen, og skriver hva som ble svart.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Forespørsler»    — de som venter på svar, med fristen i ord.
// * «Ny forespørsel»  — tre felt: hva de ber om, hvem, og når den kom.
// * «Avsluttet»       — det som er besvart eller avslått, med svaret.
//
// FLATEN REGNER INGEN FRISTER. Fristen og dagene som er igjen kommer fra
// registeret; varselet før fristen ligger i Frister.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentGdpr, registrerGdpr, svarGdpr,
         avslaaGdpr, forlengGdpr } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
export const TYPER = ["innsyn", "sletting", "retting", "begrensning",
  "portabilitet", "innsigelse"];
const iDagIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
    + `${String(d.getDate()).padStart(2, "0")}`;
};

// Fristen i ord: «12 dager igjen», «siste frist i dag», «3 dager over».
export function fristtekst(s) {
  const n = s.dogn_til_frist;
  if (n < 0) {
    return t(n === -1 ? "ui.gdpr.over_en" : "ui.gdpr.over")
      .replace("{n}", String(-n));
  }
  if (n === 0) return t("ui.gdpr.i_dag");
  return t(n === 1 ? "ui.gdpr.igjen_en" : "ui.gdpr.igjen")
    .replace("{n}", String(n));
}

function merke(s) {
  if (s.status === "besvart") {
    return el("strong", { class: "merke tillat",
      text: t("ui.gdpr.status.besvart").replace("{dato}", dato(s.lukket)) });
  }
  if (s.status === "avvist") {
    return el("strong", { class: "merke ukjent",
      text: t("ui.gdpr.status.avvist") });
  }
  const klasse = s.dogn_til_frist < 0 ? "stopp"
    : s.dogn_til_frist <= 7 ? "unntak" : "ukjent";
  return el("strong", { class: `merke ${klasse}`, text: fristtekst(s) });
}

// ETT LITE SKJEMA UNDER KORTET: en tekst og en knapp. Brukes for svar,
// avslag og forlengelse — de tre tingene som krever at hun skriver noe.
function tekstskjema(id, s, valg, send, avbryt) {
  const felt = el("textarea", { id, class: "felt-inp", rows: "3",
    maxlength: String(valg.maks), required: "",
    "aria-describedby": `${id}-h` });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t(valg.knapp) });
  const lukk = el("button", { type: "button", class: "knapp",
    text: t("ui.gdpr.avbryt") });
  lukk.addEventListener("click", avbryt);
  const f = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
    el("div", { class: "felt" },
      el("label", { for: id, text: t(valg.ledetekst) }), felt,
      el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(valg.hjelp) })),
    el("div", { class: "knapperad" }, knapp, lukk), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (!felt.value.trim()) {
      melding.textContent = t(valg.tom);
      meldLive(melding.textContent);
      felt.focus();
      return;
    }
    knapp.disabled = true;
    send(s.sak_id, felt.value.trim(), t(valg.ok));
  });
  return f;
}

const SKJEMA = {
  svar: { ledetekst: "ui.gdpr.svar.ledetekst", hjelp: "ui.gdpr.svar.hjelp",
    knapp: "ui.gdpr.svar.lagre", tom: "ui.gdpr.svar.tom",
    ok: "ui.gdpr.svar.ok", maks: 200, api: svarGdpr },
  avslaa: { ledetekst: "ui.gdpr.avslaa.ledetekst",
    hjelp: "ui.gdpr.avslaa.hjelp", knapp: "ui.gdpr.avslaa.lagre",
    tom: "ui.gdpr.avslaa.tom", ok: "ui.gdpr.avslaa.ok", maks: 2000,
    api: avslaaGdpr },
  forleng: { ledetekst: "ui.gdpr.forleng.ledetekst",
    hjelp: "ui.gdpr.forleng.hjelp", knapp: "ui.gdpr.forleng.lagre",
    tom: "ui.gdpr.forleng.tom", ok: "ui.gdpr.forleng.ok", maks: 2000,
    api: forlengGdpr },
};

function sakskort(s, i, ctx, handling) {
  const tittel = t("ui.gdpr.kort_tittel")
    .replace("{type}", t(`ui.gdpr.type.${s.type}`)).replace("{hvem}", s.hvem);
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: tittel }),
    el("p", { class: "muted", text: [
      t("ui.gdpr.mottatt").replace("{dato}", dato(s.mottatt)),
      t(s.forlenget ? "ui.gdpr.frist_forlenget" : "ui.gdpr.frist")
        .replace("{dato}", dato(s.frist))].join(" · ") }),
    el("p", {}, merke(s)));
  if (s.status !== "apen") {
    kort.append(el("p", {},
      el("strong", { text: t(s.status === "besvart" ? "ui.gdpr.svarte"
        : "ui.gdpr.avslo") }), " ", s.svar || ""));
    return kort;
  }
  if (s.forlenget && s.forlengelse_begrunnelse) {
    kort.append(el("p", { class: "muted",
      text: t("ui.gdpr.forlenget_fordi")
        .replace("{grunn}", s.forlengelse_begrunnelse) }));
  }
  if (!kan(ctx, "bestilling:opprett")) return kort;
  const plass = el("div", {});
  const rad = el("div", { class: "knapperad" });
  const knapp = (hva, nokkel, klasse = "knapp liten") => {
    const b = el("button", { type: "button", class: klasse, text: t(nokkel),
      "aria-label": `${t(nokkel)}: ${tittel}` });
    b.addEventListener("click", () => {
      const valg = SKJEMA[hva];
      sett(plass, tekstskjema(`gd-${hva}-${i}`, s, valg,
        (id, tekst, ok) => handling(valg.api(id, tekst), ok),
        () => { sett(plass); b.focus(); }));
      plass.querySelector("textarea").focus();
    });
    rad.append(b);
  };
  knapp("svar", "ui.gdpr.knapp.svar", "knapp liten primar");
  if (!s.forlenget) knapp("forleng", "ui.gdpr.knapp.forleng");
  knapp("avslaa", "ui.gdpr.knapp.avslaa");
  kort.append(rad, plass);
  return kort;
}

function nyttskjema(ctx, ferdig) {
  const type = el("select", { id: "gd-type", class: "felt-inp" },
    ...TYPER.map((x) => el("option", { value: x,
      text: t(`ui.gdpr.typevalg.${x}`) })));
  const hvem = el("input", { id: "gd-hvem", class: "felt-inp",
    autocomplete: "off", maxlength: "200", required: "",
    "aria-describedby": "gd-hvem-h" });
  const mottatt = el("input", { id: "gd-mottatt", class: "felt-inp",
    type: "date", required: "", value: iDagIso(), max: iDagIso(),
    "aria-describedby": "gd-mottatt-h" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.gdpr.ny.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("p", { class: "muted", text: t("ui.gdpr.ny.ingress") }),
  el("div", { class: "felt" },
    el("label", { for: "gd-type", text: t("ui.gdpr.ny.type") }), type),
  el("div", { class: "kt-to" },
    el("div", { class: "felt" },
      el("label", { for: "gd-hvem", text: t("ui.gdpr.ny.hvem") }), hvem,
      el("p", { id: "gd-hvem-h", class: "hjelpetekst",
        text: t("ui.gdpr.ny.hvem_hjelp") })),
    el("div", { class: "felt" },
      el("label", { for: "gd-mottatt", text: t("ui.gdpr.ny.mottatt") }),
      mottatt,
      el("p", { id: "gd-mottatt-h", class: "hjelpetekst",
        text: t("ui.gdpr.ny.mottatt_hjelp") }))),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const feil = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    if (!hvem.value.trim()) return feil("ui.gdpr.feil.hvem", hvem);
    if (!mottatt.value || mottatt.value > iDagIso()) {
      return feil("ui.gdpr.feil.mottatt", mottatt);
    }
    knapp.disabled = true;
    return registrerGdpr({ type: type.value, hvem: hvem.value.trim(),
      mottatt: mottatt.value })
      .then((svar) => ferdig(svar, t(svar.paaminnelse === false
        ? "ui.gdpr.ny.ok_uten_frist" : "ui.gdpr.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil
          && (e.status === 400 || e.status === 409)
          ? "ui.gdpr.feil.skjema" : "ui.gdpr.feil.generell");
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

export function visGdpr(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const alle = d.saker || [];
    const apne = alle.filter((s) => s.status === "apen");
    const lukket = alle.filter((s) => s.status !== "apen");
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t(e instanceof ApiFeil && e.status === 409
        ? "ui.gdpr.feil.tilstand" : "ui.gdpr.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `gd-${navn}-t` },
        el("h2", { id: `gd-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("liste", t("ui.gdpr.fane.liste"),
        el("p", { class: "muted", text: t("ui.gdpr.slik") }),
        apne.length ? el("div", { class: "vakt-liste" },
          ...apne.map((s, i) => sakskort(s, i, ctx, handling)))
          : el("p", { text: t(alle.length ? "ui.gdpr.ingen_apne"
            : "ui.gdpr.ingen") })),
      seksjon("ny", t("ui.gdpr.fane.ny"), nyttskjema(ctx,
        (ny, ok) => tegn(ny, ok, t("ui.gdpr.fane.liste")))),
      // Egen fane: tre seksjoner er det som gir faner (seksjonsfaner.js),
      // og det som er avsluttet, skal ikke stå i veien for det som venter.
      seksjon("avsluttet", t("ui.gdpr.avsluttet"),
        lukket.length ? el("div", { class: "vakt-liste" },
          ...lukket.map((s, i) => sakskort(s, apne.length + i, ctx,
            handling)))
          : el("p", { text: t("ui.gdpr.ingen_avsluttet") })));
    sett(hoved,
      ...flateHode(t("ui.nav.gdpr"), t("ui.gdpr.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentGdpr(), (d) => tegn(d));
}
