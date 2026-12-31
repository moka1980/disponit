// UTESTÅENDE (278) — fakturaene kundene ikke har betalt.
//
// Eier 25/12: «Varsle + send med ett klikk». Firmaet legger inn fakturaen
// (kunde, beløp, forfall). Disponit sier ifra når den er forfalt, og en
// ferdig skrevet påminnelse går fra firmaets egen e-post når hun trykker.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Utestående»    — lista: de åpne først, eldste forfall øverst, og det
//                     som er gjort opp under.
// * «Ny faktura»    — skjemaet, også for å rette en åpen.
// * «Innstillinger» — avsender, signatur, betalingsopplysninger, og
//                     brevet slik kunden får det.
//
// FLATEN SENDER INGENTING, og bestemmer ikke NÅR det kan sendes: API-et
// sier for hver faktura hvorfor påminnelsen eventuelt er sperret
// (`purring_sperret`), og basen håndhever det samme.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentUtestaende, lagreUtestaende,
         purrUtestaende, settUtestaendeStatus, slettUtestaende,
         settUtestaendeOppsett } from "../api.js";
import { meldLive } from "../komponenter.js";
import { nokkeltall, flateHode, medStatus, toTrinn, iSkuff, tomListe } from "./felles.js";
import { kr, tilOre } from "./kundetilbud.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const pluss = (iso, dager) => {
  const d = new Date(iso);
  d.setDate(d.getDate() + dager);
  return dato(d.toISOString());
};

// Hva som står ved siden av merket — i ord, så hun ikke lurer på hva som
// har skjedd og hva som skjer videre.
export function purretekst(f) {
  if (f.status !== "apen") return "";
  if (f.i_ko) return t("ui.utestaende.sendes_tekst");
  if (f.feil_grunn) {
    return t(`ui.utestaende.feil.${f.feil_grunn}`,
      t("ui.utestaende.feil.ukjent"));
  }
  const deler = [];
  if (f.purret_antall > 0) {
    deler.push(t("ui.utestaende.purret")
      .replace("{dato}", dato(f.sist_purret_ts))
      .replace("{n}", String(f.purret_antall)));
  }
  const hvorfor = { ingen_adresse: "ui.utestaende.sperret.ingen_adresse",
    maks: "ui.utestaende.sperret.maks",
    ingen_postboks: "ui.utestaende.sperret.ingen_postboks" }[f.purring_sperret];
  if (hvorfor) deler.push(t(hvorfor));
  if (f.purring_sperret === "nylig") {
    deler.push(t("ui.utestaende.sperret.nylig")
      .replace("{dato}", pluss(f.sist_purret_ts, 7)));
  }
  return deler.join(" ");
}

function merke(f) {
  if (f.status === "betalt") {
    return el("strong", { class: "merke tillat",
      text: t("ui.utestaende.status.betalt")
        .replace("{dato}", dato(f.betalt_dato)) });
  }
  if (f.status === "avskrevet") {
    return el("strong", { class: "merke ukjent",
      text: t("ui.utestaende.status.avskrevet") });
  }
  if (f.dager_forfalt > 0) {
    return el("strong", { class: "merke stopp",
      text: t(f.dager_forfalt === 1 ? "ui.utestaende.status.forfalt_en"
        : "ui.utestaende.status.forfalt")
        .replace("{n}", String(f.dager_forfalt)) });
  }
  return el("strong", { class: "merke ukjent",
    text: t("ui.utestaende.status.venter") });
}

function fakturakort(f, ctx, handling) {
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: t("ui.utestaende.kort_tittel")
      .replace("{nr}", f.fakturanr).replace("{kunde}", f.kunde_navn) }),
    el("p", { class: "muted", text: [kr(f.belop_ore),
      t("ui.utestaende.forfall").replace("{dato}", dato(f.forfall)),
      f.kunde_maske || t("ui.utestaende.uten_adresse"),
      f.merknad].filter(Boolean).join(" · ") }),
    el("p", {}, merke(f), " ",
      el("span", { class: "muted", text: purretekst(f) })));
  if (!kan(ctx, "bestilling:opprett")) return kort;
  const rad = el("div", { class: "knapperad" });
  const knapp = (nokkel, fn, klasse = "knapp liten") => {
    const b = el("button", { type: "button", class: klasse, text: t(nokkel),
      "aria-label": `${t(nokkel)}: ${t("ui.utestaende.kort_tittel")
        .replace("{nr}", f.fakturanr).replace("{kunde}", f.kunde_navn)}` });
    const utfor = () => { b.disabled = true; fn(b); };
    if (nokkel === "ui.utestaende.slett") toTrinn(b, utfor);
    else b.addEventListener("click", utfor);
    rad.append(b);
  };
  if (f.status === "apen") {
    const kanSende = f.purring_sperret === null;
    if (kanSende) {
      knapp("ui.utestaende.send", () => handling(
        purrUtestaende(f.faktura_id), t("ui.utestaende.lagt_i_ko")),
      "knapp liten primar");
    }
    knapp("ui.utestaende.betalt", () => handling(settUtestaendeStatus(
      f.faktura_id, "betalt"), t("ui.utestaende.merket_betalt")),
    kanSende ? "knapp liten" : "knapp liten primar");
    knapp("ui.utestaende.endre", () => handling.endre(f));
    if (f.purret_antall === 0 && !f.i_ko) {
      knapp("ui.utestaende.slett", () => handling(
        slettUtestaende(f.faktura_id), t("ui.utestaende.slettet")),
      "knapp liten fare");
    } else {
      knapp("ui.utestaende.avskriv", () => handling(settUtestaendeStatus(
        f.faktura_id, "avskrevet"), t("ui.utestaende.merket_avskrevet")));
    }
  } else {
    knapp("ui.utestaende.angre", () => handling(settUtestaendeStatus(
      f.faktura_id, "apen"), t("ui.utestaende.merket_apen")));
  }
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

function fakturaskjema(ctx, ferdig) {
  const inp = (id, attr = {}) => el("input", { id, class: "felt-inp",
    autocomplete: "off", ...attr });
  const nr = inp("ut-nr", { required: "", maxlength: "40" });
  const navn = inp("ut-navn", { required: "", maxlength: "200" });
  const epost = inp("ut-epost", { type: "email", inputmode: "email" });
  const belop = inp("ut-belop", { required: "", inputmode: "decimal" });
  const forfall = inp("ut-forfall", { type: "date", required: "" });
  const merknad = inp("ut-merknad", { maxlength: "500" });
  const melding = el("p", { class: "melding", role: "status" });
  const overskrift = el("p", { class: "muted" });
  const lagre = el("button", { type: "submit", class: "knapp primar" });
  const avbryt = el("button", { type: "button", class: "knapp",
    text: t("ui.utestaende.avbryt") });
  let redigerer = null;

  const fyll = (f) => {
    redigerer = f.faktura_id || null;
    nr.value = f.fakturanr || "";
    navn.value = f.kunde_navn || "";
    epost.value = "";
    epost.placeholder = f.kunde_maske || "";
    belop.value = f.belop_ore
      ? kr(f.belop_ore).replace(" kr", "").replace(/\s/g, "") : "";
    forfall.value = f.forfall || "";
    merknad.value = f.merknad || "";
    overskrift.textContent = t(redigerer ? "ui.utestaende.rett"
      : "ui.utestaende.ny_ingress").replace("{nr}", f.fakturanr || "");
    lagre.textContent = t(redigerer ? "ui.utestaende.lagre_endring"
      : "ui.utestaende.legg_til");
    avbryt.hidden = !redigerer;
    melding.textContent = "";
  };
  avbryt.addEventListener("click", () => fyll({}));

  const skjema = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  overskrift,
  el("div", { class: "kt-to" },
    felt("ut-nr", "ui.utestaende.fakturanr", nr),
    felt("ut-navn", "ui.utestaende.kunde_navn", navn)),
  el("div", { class: "kt-to" },
    felt("ut-belop", "ui.utestaende.belop", belop, "ui.utestaende.belop_hjelp"),
    felt("ut-forfall", "ui.utestaende.forfall_felt", forfall)),
  felt("ut-epost", "ui.utestaende.kunde_epost", epost,
    "ui.utestaende.kunde_epost_hjelp"),
  felt("ut-merknad", "ui.utestaende.merknad", merknad,
    "ui.utestaende.merknad_hjelp"),
  el("div", { class: "knapperad" }, lagre, avbryt), melding);

  skjema.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const feil = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus.focus();
    };
    const ore = tilOre(belop.value);
    if (!nr.value.trim()) return feil("ui.utestaende.feil.nr", nr);
    if (!navn.value.trim()) return feil("ui.utestaende.feil.navn", navn);
    if (ore === null || ore < 1) return feil("ui.utestaende.feil.belop", belop);
    if (!forfall.value) return feil("ui.utestaende.feil.forfall", forfall);
    const k = { fakturanr: nr.value.trim(), kunde_navn: navn.value.trim(),
      belop_ore: ore, forfall: forfall.value, merknad: merknad.value.trim() };
    if (epost.value.trim()) k.kunde_epost = epost.value.trim();
    if (redigerer) k.faktura_id = redigerer;
    lagre.disabled = true;
    return lagreUtestaende(k)
      .then((svar) => ferdig(svar, t(redigerer ? "ui.utestaende.endret"
        : "ui.utestaende.lagt_til")))
      .catch((e) => {
        lagre.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        const kode = e instanceof ApiFeil ? e.kode : "";
        melding.textContent = t(kode === "utestaende_finnes"
          ? "ui.utestaende.feil.finnes"
          : e instanceof ApiFeil && e.status === 400
            ? "ui.utestaende.feil.skjema" : "ui.utestaende.feil.generell");
        meldLive(melding.textContent);
      });
  });
  fyll({});
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of skjema.querySelectorAll("input, button")) x.disabled = true;
  }
  return { skjema, fyll, avbryt };
}

function innstillinger(d, ctx, handling) {
  const o = d.oppsett || {};
  const navn = el("input", { id: "ut-o-navn", class: "felt-inp",
    autocomplete: "organization", maxlength: "120",
    value: o.avsender_navn || "" });
  const betaling = el("textarea", { id: "ut-o-betaling", class: "felt-inp",
    rows: "2", maxlength: "300" });
  betaling.value = o.betalingsinfo || "";
  const sign = el("textarea", { id: "ut-o-sign", class: "felt-inp",
    rows: "3", maxlength: "500" });
  sign.value = o.signatur || "";
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.utestaende.oppsett.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
    felt("ut-o-navn", "ui.utestaende.oppsett.navn", navn,
      "ui.utestaende.oppsett.navn_hjelp"),
    felt("ut-o-betaling", "ui.utestaende.oppsett.betaling", betaling,
      "ui.utestaende.oppsett.betaling_hjelp"),
    felt("ut-o-sign", "ui.utestaende.oppsett.signatur", sign,
      "ui.utestaende.oppsett.signatur_hjelp"),
    el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    knapp.disabled = true;
    handling(settUtestaendeOppsett({ avsender_navn: navn.value.trim(),
      betalingsinfo: betaling.value.trim(), signatur: sign.value.trim() }),
    t("ui.utestaende.oppsett.lagret"));
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button, textarea")) {
      x.disabled = true;
    }
  }
  // BREVET SLIK KUNDEN FÅR DET — serverens egen tekst, med firmaets
  // oppsett og en oppdiktet faktura. Hun sender med ett trykk; da skal hun
  // ha sett hva som går ut.
  return [f,
    el("h3", { text: t("ui.utestaende.oppsett.eksempel") }),
    el("p", { class: "muted", text: t("ui.utestaende.oppsett.eksempel_tekst") }),
    el("pre", { class: "ut-brev", tabindex: "0",
      "aria-label": t("ui.utestaende.oppsett.eksempel"),
      text: d.eksempel || "" })];
}

export function visUtestaende(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  // Lista GJENBRUKES mellom tegninger, så den valgte fanen overlever et
  // trykk (seksjonsfaner.js husker valget per liste-node).
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });

  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };

  const tegn = (d, tekst, fane) => {
    const alle = d.fakturaer || [];
    const apne = alle.filter((f) => f.status === "apen");
    const lukket = alle.filter((f) => f.status !== "apen");
    const s = d.sammendrag || {};
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      // Meldingen går GJENNOM tegningen: `tegn` setter kvitteringslinja,
      // og en melding satt før den ble visket ut i samme øyeblikk (målt
      // 25/12: «serveren sa nei» sto aldri på skjermen).
      tegn(d, t(e instanceof ApiFeil && e.status === 409
        ? "ui.utestaende.feil.tilstand" : "ui.utestaende.feil.generell"));
    };
    const handling = (lofte, ok) => lofte.then((ny) => tegn(ny, ok))
      .catch(feil);
    // «ENDRE» ÅPNER SKJEMAET I SKUFFEN (28/12), ved siden av lista. Lukkes
    // skuffen uten lagring, tømmes skjemaet igjen — ellers sto «Ny faktura»
    // igjen med den gamle fakturaen i.
    let skuff = null;
    const lukkSkuff = () => { const s = skuff; skuff = null; s?.lukk(); };
    const skjemaet = fakturaskjema(ctx, (ny, ok) => {
      lukkSkuff();
      tegn(ny, ok, t("ui.utestaende.fane.liste"));
    });
    handling.endre = (f) => {
      skjemaet.fyll(f);
      skuff = iSkuff(skjemaet.skjema,
        t("ui.sok.faktura").replace("{nr}", f.fakturanr || ""),
        () => { if (skuff) { skuff = null; skjemaet.fyll({}); } });
      // «Avbryt» i skjemaet lukker skuffen (og tømmer skjemaet selv).
      skjemaet.avbryt.addEventListener("click", lukkSkuff, { once: true });
    };
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `ut-${navn}-t` },
        el("h2", { id: `ut-${navn}-t`, text: tittel }), ...barn);
    sett(liste,
      seksjon("liste", t("ui.utestaende.fane.liste"),
        alle.length ? nokkeltall([
          { tall: s.apne || 0, tekst: t("ui.kpi.ubetalt"),
            under: kr(s.sum_apne_ore || 0) },
          { tall: s.forfalte || 0, tekst: t("ui.kpi.forfalt"),
            under: kr(s.sum_forfalt_ore || 0),
            tone: s.forfalte ? "stopp" : null }]) : null,
        alle.length ? el("p", { class: "muted sr-only",
          text: t("ui.utestaende.sammendrag")
            .replace("{apne}", String(s.apne || 0))
            .replace("{sum_apne}", kr(s.sum_apne_ore || 0))
            .replace("{forfalte}", String(s.forfalte || 0))
            .replace("{sum_forfalt}", kr(s.sum_forfalt_ore || 0)) }) : null,
        apne.length ? el("div", { class: "vakt-liste" },
          ...apne.map((f) => fakturakort(f, ctx, handling)))
          : alle.length ? el("p", { text: t("ui.utestaende.ingen_apne") })
            : tomListe(t("ui.utestaende.ingen"), "utestaende",
              t("ui.utestaende.fane.ny")),
        lukket.length ? el("h3", { text: t("ui.utestaende.gjort_opp") })
          : null,
        lukket.length ? el("div", { class: "vakt-liste" },
          ...lukket.map((f) => fakturakort(f, ctx, handling))) : null),
      seksjon("ny", t("ui.utestaende.fane.ny"), skjemaet.skjema),
      seksjon("oppsett", t("ui.utestaende.fane.oppsett"),
        ...innstillinger(d, ctx, handling)));
    sett(hoved,
      ...flateHode(t("ui.nav.utestaende"), t("ui.utestaende.undertittel")),
      // UTEN POSTBOKS KAN INGENTING SENDES — varslene kommer like fullt.
      d.postboks ? el("p", { class: "muted",
        text: t("ui.utestaende.sendes_fra").replace("{postboks}",
          d.postboks) })
        : el("div", { class: "banner guard" },
          el("span", { text: t("ui.utestaende.ingen_postboks") }), " ",
          el("a", { class: "lenkeknapp", href: "#/epost",
            text: t("ui.utestaende.koble_til") })),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, () => hentUtestaende(), (d) => tegn(d));
}
