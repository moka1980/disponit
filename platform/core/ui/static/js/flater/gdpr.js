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
// * «Brudd» (285)     — personopplysninger på avveie: 72 timer til
//                       Datatilsynet, og hva firmaet kom fram til.
//
// FLATEN REGNER INGEN FRISTER. Fristen og dagene som er igjen kommer fra
// registeret; varselet før fristen ligger i Frister.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentGdpr, registrerGdpr, svarGdpr,
         avslaaGdpr, forlengGdpr, meldGdprbrudd, avgjorGdprbrudd }
  from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, tomListe } from "./felles.js";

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

// ---------------------------------------------------------------------
// 285: PERSONVERNBRUDD — 72 timer til Datatilsynet
// ---------------------------------------------------------------------

const klokke = (lokal) => (lokal
  ? `${dato(lokal)} kl. ${lokal.slice(11, 16)}` : "");
const naaLokal = () => {
  const d = new Date();
  const to = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${to(d.getMonth() + 1)}-${to(d.getDate())}`
    + `T${to(d.getHours())}:${to(d.getMinutes())}`;
};

// Fristen i ord: «41 timer igjen», «under 1 time igjen», «6 timer over».
export function timetekst(timer) {
  if (timer < 0) {
    return t(timer === -1 ? "ui.gdpr.brudd.over_en" : "ui.gdpr.brudd.over")
      .replace("{n}", String(-timer));
  }
  if (timer === 0) return t("ui.gdpr.brudd.under_en");
  return t(timer === 1 ? "ui.gdpr.brudd.igjen_en" : "ui.gdpr.brudd.igjen")
    .replace("{n}", String(timer));
}

function bruddkort(b, i, ctx, handling) {
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: b.hva.length > 80 ? `${b.hva.slice(0, 77)}…` : b.hva }),
    el("p", { class: "muted", text: [
      t("ui.gdpr.brudd.oppdaget").replace("{naar}", klokke(b.oppdaget)),
      t("ui.gdpr.brudd.frist").replace("{naar}", klokke(b.frist)),
      b.berorte ? t("ui.gdpr.brudd.berorte_linje")
        .replace("{hvem}", b.berorte) : null]
      .filter(Boolean).join(" · ") }),
    b.hva.length > 80 ? el("p", { text: b.hva }) : null);
  if (b.status !== "apen") {
    kort.append(
      el("p", {}, el("strong", { class: `merke ${b.status === "meldt"
        ? "tillat" : "ukjent"}`,
      text: t(`ui.gdpr.brudd.status.${b.status}`)
        .replace("{naar}", klokke(b.avgjort)) })),
      el("p", {}, el("strong", { text: t("ui.gdpr.brudd.vurdering") }),
        " ", b.begrunnelse || ""));
    return kort;
  }
  kort.append(el("p", {}, el("strong", {
    class: `merke ${b.timer_til_frist < 24 ? "stopp" : "unntak"}`,
    text: timetekst(b.timer_til_frist) })));
  if (!kan(ctx, "bestilling:opprett")) return kort;
  const plass = el("div", {});
  const rad = el("div", { class: "knapperad" });
  for (const [utfall, klasse] of [["meldt", "knapp liten primar"],
    ["ikke_meldepliktig", "knapp liten"]]) {
    const knapp = el("button", { type: "button", class: klasse,
      text: t(`ui.gdpr.brudd.knapp.${utfall}`) });
    knapp.addEventListener("click", () => {
      sett(plass, tekstskjema(`gd-b-${utfall}-${i}`, { sak_id: b.brudd_id },
        { ledetekst: `ui.gdpr.brudd.${utfall}.ledetekst`,
          hjelp: `ui.gdpr.brudd.${utfall}.hjelp`,
          knapp: `ui.gdpr.brudd.${utfall}.lagre`,
          tom: "ui.gdpr.brudd.tom", ok: `ui.gdpr.brudd.${utfall}.ok`,
          maks: 2000 },
        (id, tekst, ok) => handling(avgjorGdprbrudd(id, utfall, tekst), ok),
        () => { sett(plass); knapp.focus(); }));
      plass.querySelector("textarea").focus();
    });
    rad.append(knapp);
  }
  kort.append(rad, plass);
  return kort;
}

function bruddskjema(ctx, ferdig) {
  const naar = el("input", { id: "gd-b-naar", class: "felt-inp",
    type: "datetime-local", required: "", value: naaLokal(),
    max: naaLokal(), "aria-describedby": "gd-b-naar-h" });
  const hva = el("textarea", { id: "gd-b-hva", class: "felt-inp", rows: "3",
    maxlength: "2000", required: "", "aria-describedby": "gd-b-hva-h" });
  const berorte = el("input", { id: "gd-b-berorte", class: "felt-inp",
    autocomplete: "off", maxlength: "500",
    "aria-describedby": "gd-b-berorte-h" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.gdpr.brudd.ny.lagre") });
  const feltet = (id, ledetekst, kontroll, hjelp) =>
    el("div", { class: "felt" },
      el("label", { for: id, text: t(ledetekst) }), kontroll,
      el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) }));
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("h3", { text: t("ui.gdpr.brudd.ny.tittel") }),
  feltet("gd-b-hva", "ui.gdpr.brudd.ny.hva", hva, "ui.gdpr.brudd.ny.hva_hjelp"),
  el("div", { class: "kt-to" },
    feltet("gd-b-naar", "ui.gdpr.brudd.ny.naar", naar,
      "ui.gdpr.brudd.ny.naar_hjelp"),
    feltet("gd-b-berorte", "ui.gdpr.brudd.ny.berorte", berorte,
      "ui.gdpr.brudd.ny.berorte_hjelp")),
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const si = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    if (!hva.value.trim()) return si("ui.gdpr.brudd.feil.hva", hva);
    if (!naar.value || naar.value > naaLokal()) {
      return si("ui.gdpr.brudd.feil.naar", naar);
    }
    knapp.disabled = true;
    const k = { oppdaget: naar.value, hva: hva.value.trim() };
    if (berorte.value.trim()) k.berorte = berorte.value.trim();
    return meldGdprbrudd(k)
      .then((svar) => ferdig(svar, t(svar.paaminnelse === false
        ? "ui.gdpr.brudd.ny.ok_uten_frist" : "ui.gdpr.brudd.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.gdpr.brudd.feil.skjema" : "ui.gdpr.feil.generell");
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
          : alle.length ? el("p", { text: t("ui.gdpr.ingen_apne") })
            : tomListe(t("ui.gdpr.ingen"), "gdpr",
              t("ui.gdpr.fane.ny"))),
      seksjon("ny", t("ui.gdpr.fane.ny"), nyttskjema(ctx,
        (ny, ok) => tegn(ny, ok, t("ui.gdpr.fane.liste")))),
      // Egen fane: tre seksjoner er det som gir faner (seksjonsfaner.js),
      // og det som er avsluttet, skal ikke stå i veien for det som venter.
      seksjon("avsluttet", t("ui.gdpr.avsluttet"),
        lukket.length ? el("div", { class: "vakt-liste" },
          ...lukket.map((s, i) => sakskort(s, apne.length + i, ctx,
            handling)))
          : el("p", { text: t("ui.gdpr.ingen_avsluttet") })),
      // 285: PERSONVERNBRUDD. Egen fane: en annen frist (72 timer), og en
      // annen mottaker (Datatilsynet).
      seksjon("brudd", t("ui.gdpr.fane.brudd"),
        el("p", { text: t("ui.gdpr.brudd.slik") }),
        (d.brudd || []).length ? el("div", { class: "vakt-liste" },
          ...(d.brudd || []).map((b, i) => bruddkort(b, i, ctx, handling)))
          : el("p", { class: "muted", text: t("ui.gdpr.brudd.ingen") }),
        bruddskjema(ctx, (ny, ok) => tegn(ny, ok,
          t("ui.gdpr.fane.brudd")))));
    sett(hoved,
      ...flateHode(t("ui.nav.gdpr"), t("ui.gdpr.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentGdpr(), (d) => tegn(d));
}
