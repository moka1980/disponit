// KONTOSJEKK (282) — den enkle siden oppå kontoregisteret (M-42).
//
// Eier 25/12: «Bygg enkel side». En leverandør skriver at de har fått
// nytt kontonummer. Det er ofte svindel. Her fører firmaet inn nummeret,
// får sjekklista (ring tilbake på et nummer dere kjenner FRA FØR), og
// noterer hvem som bekreftet — før pengene går.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Kontonumre»     — leverandørene: de som IKKE er kontrollert først,
//                      med «betal ikke ennå» som ord og ikke bare farge.
// * «Nytt kontonummer» — fire felt: hvem, nummeret, hvordan det kom, og
//                      hvem som oppga det.
// * «Slik kontrollerer dere» — sjekklista, kort.
//
// NUMMERET VISES ALDRI IGJEN. Registeret lagrer bare masken; siden viser
// den, og kan ikke gjøre annet.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentKontosjekk, forKontosjekk,
         kontosjekkKontrollert } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, tomListe } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
export const KANALER = ["epost", "faktura", "telefon", "brev", "portal",
  "annet"];
// «Ringte et nummer vi hadde fra før» står først: det er den eneste
// kontrollen den som sendte e-posten ikke kan forfalske.
export const METODER = ["ringte_kjent_nummer", "fysisk_mote",
  "signert_dokument", "bankbekreftelse", "annet"];

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

// Hva som står på kortet — i ord.
export function statuslinje(l) {
  if (!l.konto_maske) return t("ui.kontosjekk.ingen_konto");
  if (l.kontrollert) {
    return t("ui.kontosjekk.kontrollert_linje")
      .replace("{dato}", dato(l.kontrollert_dato))
      .replace("{av}", l.kontrollert_av || "")
      .replace("{metode}", t(`ui.kontosjekk.metode.${l.metode}`,
        t("ui.kontosjekk.metode.annet")).toLowerCase());
  }
  return t(l.byttet ? "ui.kontosjekk.byttet_linje"
    : "ui.kontosjekk.ny_linje");
}

function leverandorkort(l, i, ctx, handling) {
  const venter = l.konto_maske && !l.kontrollert;
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: l.navn }),
    l.konto_maske ? el("p", { class: "muted", text: [
      t("ui.kontosjekk.konto").replace("{maske}", l.konto_maske),
      t("ui.kontosjekk.oppgitt").replace("{dato}", dato(l.oppgitt_dato))
        .replace("{av}", l.oppgitt_av || "")
        .replace("{kanal}", t(`ui.kontosjekk.kanal.${l.kanal}`,
          t("ui.kontosjekk.kanal.annet")).toLowerCase())].join(" · ") })
      : null,
    el("p", {},
      l.konto_maske ? el("strong", { class: `merke ${l.kontrollert
        ? "tillat" : "stopp"}`, text: t(l.kontrollert
        ? "ui.kontosjekk.merke.kontrollert"
        : l.byttet ? "ui.kontosjekk.merke.byttet"
          : "ui.kontosjekk.merke.ikke") }) : null,
      l.konto_maske ? " " : "",
      el("span", { class: venter ? "" : "muted", text: statuslinje(l) })));
  if (!venter || !l.oppgave_id || !kan(ctx, "bestilling:opprett")) {
    return kort;
  }
  const plass = el("div", {});
  const knapp = el("button", { type: "button", class: "knapp liten primar",
    text: t("ui.kontosjekk.kontroll.knapp"),
    "aria-label": `${t("ui.kontosjekk.kontroll.knapp")}: ${l.navn}` });
  knapp.addEventListener("click", () => {
    const metode = el("select", { id: `ks-${i}-metode`, class: "felt-inp" },
      ...METODER.map((m) => el("option", { value: m,
        text: t(`ui.kontosjekk.metode.${m}`) })));
    const av = el("input", { id: `ks-${i}-av`, class: "felt-inp",
      autocomplete: "off", maxlength: "300" });
    const notat = el("input", { id: `ks-${i}-notat`, class: "felt-inp",
      autocomplete: "off", maxlength: "2000" });
    const melding = el("p", { class: "melding", role: "status" });
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.kontosjekk.kontroll.lagre") });
    const avbryt = el("button", { type: "button", class: "knapp",
      text: t("ui.kontosjekk.avbryt") });
    avbryt.addEventListener("click", () => { sett(plass); knapp.focus(); });
    const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
      novalidate: "" },
    el("h4", { text: t("ui.kontosjekk.kontroll.tittel") }),
    felt(`ks-${i}-metode`, "ui.kontosjekk.kontroll.metode", metode),
    el("div", { class: "kt-to" },
      felt(`ks-${i}-av`, "ui.kontosjekk.kontroll.av", av,
        "ui.kontosjekk.kontroll.av_hjelp"),
      felt(`ks-${i}-notat`, "ui.kontosjekk.kontroll.notat", notat,
        "ui.kontosjekk.kontroll.notat_hjelp")),
    el("div", { class: "knapperad" }, lagre, avbryt), melding);
    f.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const si = (nokkel, fokus) => {
        melding.textContent = t(nokkel);
        meldLive(melding.textContent);
        fokus.focus();
      };
      if (!av.value.trim()) return si("ui.kontosjekk.feil.av", av);
      // Den som oppga nummeret, kan ikke være den som bekrefter det —
      // registeret nekter, og siden sier det før hun sender.
      if (av.value.trim().toLowerCase()
          === String(l.oppgitt_av || "").trim().toLowerCase()) {
        return si("ui.kontosjekk.feil.samme", av);
      }
      lagre.disabled = true;
      const k = { metode: metode.value, av: av.value.trim() };
      if (notat.value.trim()) k.notat = notat.value.trim();
      return handling(kontosjekkKontrollert(l.oppgave_id, k),
        t("ui.kontosjekk.kontroll.ok"));
    });
    sett(plass, f);
    metode.focus();
  });
  kort.append(el("div", { class: "knapperad" }, knapp), plass);
  return kort;
}

function nyttskjema(d, ctx, ferdig) {
  const navn = el("input", { id: "ks-navn", class: "felt-inp",
    autocomplete: "off", maxlength: "300", required: "",
    list: "ks-kjente" });
  const kjente = el("datalist", { id: "ks-kjente" },
    ...(d.leverandorer || []).map((l) => el("option", { value: l.navn })));
  const konto = el("input", { id: "ks-konto", class: "felt-inp",
    autocomplete: "off", inputmode: "numeric", maxlength: "64",
    required: "" });
  const kanal = el("select", { id: "ks-kanal", class: "felt-inp" },
    ...KANALER.map((k) => el("option", { value: k,
      text: t(`ui.kontosjekk.kanal.${k}`) })));
  const av = el("input", { id: "ks-av", class: "felt-inp",
    autocomplete: "off", maxlength: "300", required: "" });
  const notat = el("input", { id: "ks-notat", class: "felt-inp",
    autocomplete: "off", maxlength: "2000" });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.kontosjekk.ny.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  el("p", { class: "muted", text: t("ui.kontosjekk.ny.ingress") }),
  el("div", { class: "kt-to" },
    felt("ks-navn", "ui.kontosjekk.ny.navn", navn, "ui.kontosjekk.ny.navn_hjelp"),
    felt("ks-konto", "ui.kontosjekk.ny.konto", konto,
      "ui.kontosjekk.ny.konto_hjelp")),
  el("div", { class: "kt-to" },
    felt("ks-kanal", "ui.kontosjekk.ny.kanal", kanal),
    felt("ks-av", "ui.kontosjekk.ny.av", av, "ui.kontosjekk.ny.av_hjelp")),
  felt("ks-notat", "ui.kontosjekk.ny.notat", notat),
  kjente,
  el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const si = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    if (!navn.value.trim()) return si("ui.kontosjekk.feil.navn", navn);
    if (konto.value.replace(/[^0-9A-Za-z]/g, "").length < 8) {
      return si("ui.kontosjekk.feil.konto", konto);
    }
    if (!av.value.trim()) return si("ui.kontosjekk.feil.oppgitt_av", av);
    knapp.disabled = true;
    const k = { leverandor: navn.value.trim(), kontonummer: konto.value.trim(),
      kanal: kanal.value, oppgitt_av: av.value.trim() };
    if (notat.value.trim()) k.notat = notat.value.trim();
    return forKontosjekk(k)
      .then((svar) => ferdig(svar, t(svar.paaminnelse === false
        ? "ui.kontosjekk.ny.ok_uten_frist" : "ui.kontosjekk.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil
          && (e.status === 400 || e.status === 409)
          ? "ui.kontosjekk.feil.skjema" : "ui.kontosjekk.feil.generell");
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

export function visKontosjekk(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane) => {
    const alle = d.leverandorer || [];
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t(e instanceof ApiFeil && (e.status === 400
        || e.status === 409) ? "ui.kontosjekk.feil.avvist"
        : "ui.kontosjekk.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `ks-${navn}-t` },
        el("h2", { id: `ks-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("liste", t("ui.kontosjekk.fane.liste"),
        alle.length ? el("p", { class: "muted",
          text: t(s.ikke_kontrollert ? "ui.kontosjekk.sammendrag"
            : "ui.kontosjekk.sammendrag_ok")
            .replace("{n}", String(s.ikke_kontrollert || 0)) }) : null,
        alle.length ? el("div", { class: "vakt-liste" },
          ...alle.map((l, i) => leverandorkort(l, i, ctx, handling)))
          : tomListe(t("ui.kontosjekk.ingen"), "kontosjekk",
            t("ui.kontosjekk.fane.ny"))),
      seksjon("ny", t("ui.kontosjekk.fane.ny"), nyttskjema(d, ctx,
        (ny, ok) => tegn(ny, ok, t("ui.kontosjekk.fane.liste")))),
      seksjon("slik", t("ui.kontosjekk.fane.slik"),
        el("p", { text: t("ui.kontosjekk.slik.ingress") }),
        el("ol", { class: "site-list" },
          ...[1, 2, 3, 4].map((n) => el("li", {
            text: t(`ui.kontosjekk.slik.steg${n}`) }))),
        el("p", { class: "muted", text: t("ui.kontosjekk.slik.til_slutt") })));
    sett(hoved,
      ...flateHode(t("ui.nav.kontosjekk"), t("ui.kontosjekk.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentKontosjekk(), (d) => tegn(d));
}
