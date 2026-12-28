// KUNDEVAKTEN (253) — følg med på kundene og leverandørene, av seg selv.
//
// Eier 29/11: «vi må lage noe som de ikke kan få andre steder». En chatbot
// svarer når du spør. Den slår ikke opp i Brønnøysundregistrene hver natt
// og sier ifra den dagen kunden din går konkurs.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Sjekk et firma» — inngangen. Org.nr. inn, ett trykk, og svaret står
//   der: det hun bør vite øverst, i ord, og fakta under.
// * «Følger med på» — firmaene vakten slår opp hver natt.
// * «Hendelser» — det som har endret seg, nyeste først.
//
// INGEN SCORE. Flaten sier hva registrene SIER — «konkurs åpnet», «ikke
// levert årsregnskap» — aldri hva firmaet er godt for, og den sier det
// rett ut under svaret. Status står som ORD, aldri bare farge (WCAG 1.4.1).
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentKundevakt, sjekkFirma, folgFirma,
         leggTilEgenFrist } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);

function dato(iso) {
  return iso ? iso.slice(0, 10).split("-").reverse().join(".") : "";
}

// 2 400 000 → «2,4 mill. kr». Regnskapstall leses som størrelser, ikke
// som eksakte beløp.
export function belop(n, valuta = "NOK") {
  if (typeof n !== "number") return "–";
  const enhet = valuta === "NOK" ? "kr" : valuta;
  const abs = Math.abs(n);
  const fortegn = n < 0 ? "−" : "";
  if (abs >= 1e9) return `${fortegn}${(abs / 1e9).toFixed(1).replace(".", ",")} mrd. ${enhet}`;
  if (abs >= 1e6) return `${fortegn}${(abs / 1e6).toFixed(1).replace(".", ",")} mill. ${enhet}`;
  return `${fortegn}${Math.round(abs).toLocaleString("nb-NO")} ${enhet}`;
}

// Det verste flagget bestemmer merket. [tekst, merkeklasse].
export function statusFor(m) {
  const flagg = m.flagg || [];
  if (flagg.some((f) => f.niva === "rod")) {
    return [t("ui.kundevakt.status.rod"), "stopp"];
  }
  if (flagg.length) return [t("ui.kundevakt.status.gul"), "unntak"];
  if (!m.tilstand) return [t("ui.kundevakt.status.ukjent"), "ukjent"];
  return [t("ui.kundevakt.status.gronn"), "tillat"];
}

function flaggtekst(f) {
  return t(`ui.kundevakt.flagg.${f.kode}`).replace("{aar}", f.aar || "");
}

function hendelsestekst(h) {
  return t(`ui.kundevakt.hendelse.${h.art}`)
    .replace("{navn}", h.navn || t("ui.kundevakt.firmaet"))
    .replace("{fra}", h.fra || "–").replace("{til}", h.til || "–");
}

// Svaret på «Sjekk et firma»: det hun bør vite øverst, fakta under.
function svarkort(m, ctx, etter) {
  const [status, art] = statusFor(m);
  const s = m.tilstand || {};
  const fakta = [
    s.orgform ? t(`ui.lovfrister.orgform.${s.orgform.toLowerCase()}`, s.orgform) : null,
    s.stiftet ? t("ui.kundevakt.fakta.stiftet").replace("{dato}", dato(s.stiftet)) : null,
    typeof s.ansatte === "number"
      ? t("ui.kundevakt.fakta.ansatte").replace("{n}", String(s.ansatte)) : null,
    t(s.mva ? "ui.kundevakt.fakta.mva" : "ui.kundevakt.fakta.ikke_mva"),
    s.siste_aarsregnskap
      ? t("ui.kundevakt.fakta.aarsregnskap").replace("{aar}", s.siste_aarsregnskap) : null,
    s.daglig_leder
      ? t("ui.kundevakt.fakta.daglig_leder").replace("{navn}", s.daglig_leder) : null,
    s.naering || null,
    s.adresse || null,
  ].filter(Boolean);
  const r = s.regnskap;
  const knapper = [];
  if (kan(ctx, "bestilling:opprett")) {
    if (m.fulgt) {
      knapper.push(el("span", { class: "merke tillat",
        text: t("ui.kundevakt.folges") }));
    } else {
      for (const [rolle, klasse] of [["kunde", "knapp primar"],
        ["leverandor", "knapp"]]) {
        const b = el("button", { type: "button", class: klasse,
          text: t(`ui.kundevakt.folg.${rolle}`) });
        b.addEventListener("click", () => {
          b.disabled = true;
          folgFirma({ motpart_id: m.motpart_id, fulgt: true, rolle })
            .then((d) => etter(d, t("ui.kundevakt.folger_naa")
              .replace("{navn}", m.navn), "fulgte"))
            .catch((e) => {
              b.disabled = false;
              if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
            });
        });
        knapper.push(b);
      }
    }
  }
  return el("div", { class: "kvakt-svar" },
    el("h3", { id: "kvakt-svar-t", tabindex: "-1", text: m.navn }),
    el("p", { class: "muted", text: `${t("ui.lovfrister.orgnr")} ${m.organisasjonsnummer}` }),
    el("p", { class: "kvakt-status" },
      el("span", { class: `merke ${art}`, text: status })),
    ...(m.flagg && m.flagg.length ? [el("ul", { class: "kvakt-flagg" },
      ...m.flagg.map((f) => el("li", { text: flaggtekst(f) })))] : []),
    el("ul", { class: "brikkerad" },
      ...fakta.map((x) => el("li", { class: "brikke brikke-tekst", text: x }))),
    ...(r && r.aar ? [el("p", { class: "kvakt-regnskap", text:
      t("ui.kundevakt.regnskap")
        .replace("{aar}", r.aar)
        .replace("{inntekter}", belop(r.driftsinntekter, r.valuta))
        .replace("{resultat}", belop(r.aarsresultat, r.valuta))
        .replace("{egenkapital}", belop(r.egenkapital, r.valuta)) })] : []),
    el("div", { class: "knapperad" }, ...knapper),
    el("p", { class: "hjelpetekst", text: t("ui.kundevakt.forbehold") }));
}

export function visKundevakt(hoved, ctx = {}) {
  const melding = el("p", { class: "melding", role: "status" });
  const faner = el("div", { class: "kpi-kort-liste en-kolonne" });
  sett(hoved, ...flateHode(t("ui.kundevakt.tittel"),
                           t("ui.kundevakt.undertittel")), melding, faner);
  const styr = kan(ctx, "bestilling:opprett");
  // Svaret på siste sjekk lever utenfor omtegningen: listen under kan
  // tegnes på nytt uten at svaret hun nettopp fikk, forsvinner.
  let sisteSvar = null;

  const feil = (e, nokkel) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t(nokkel);
    meldLive(melding.textContent);
  };

  const tegn = (d, kvittering) => {
    const etter = (ny, k) => tegn(ny, k);
    const fulgte = (d.motparter || []).filter((m) => m.fulgt);

    // --- 1. Sjekk et firma ---
    const orgnr = el("input", { id: "kv-orgnr", class: "felt-inp",
      inputmode: "numeric", autocomplete: "off",
      "aria-describedby": "kv-orgnr-h" });
    const sjekk = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.kundevakt.sjekk.knapp") });
    const svarBoks = el("div", {});
    if (sisteSvar) {
      const fersk = (d.motparter || []).find(
        (m) => m.motpart_id === sisteSvar.motpart_id) || sisteSvar;
      sett(svarBoks, svarkort(fersk, ctx, etter));
    }
    const skjema = el("form", { class: "kvakt-sjekk", novalidate: "" },
      el("div", { class: "felt" },
        el("label", { for: "kv-orgnr", text: t("ui.lovfrister.orgnr") }), orgnr),
      sjekk);
    skjema.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const nr = orgnr.value.replace(/\s+/g, "");
      if (!/^[0-9]{9}$/.test(nr)) {
        melding.textContent = t("ui.lovfrister.feil.orgnr");
        orgnr.setAttribute("aria-invalid", "true");
        orgnr.focus(); return;
      }
      orgnr.removeAttribute("aria-invalid");
      sjekk.disabled = true;
      melding.textContent = t("ui.kundevakt.sjekk.henter");
      sjekkFirma(nr)
        .then((x) => {
          sisteSvar = x.motpart;
          melding.textContent = "";
          sett(svarBoks, svarkort(x.motpart, ctx, etter));
          meldLive(`${x.motpart.navn}: ${statusFor(x.motpart)[0]}`);
          svarBoks.querySelector("#kvakt-svar-t")?.focus();
        })
        .catch((e) => feil(e, e instanceof ApiFeil && e.status === 404
          ? "ui.lovfrister.feil.ikke_funnet" : "ui.lovfrister.feil.register"))
        .finally(() => { sjekk.disabled = false; });
    });
    const sjekkFane = el("section", { class: "kort", "aria-labelledby": "kvakt-sjekk-t" },
      el("h2", { id: "kvakt-sjekk-t", text: t("ui.kundevakt.sjekk.tittel") }),
      el("p", { id: "kv-orgnr-h", text: t("ui.kundevakt.sjekk.tekst") }),
      ...(styr ? [skjema] : [el("p", { class: "muted",
        text: t("ui.kundevakt.bare_admin") })]),
      svarBoks);

    // --- 2. Følger med på ---
    const rad = (m) => {
      const [status, art] = statusFor(m);
      const viktigst = (m.flagg || [])[0];
      const slutt = el("button", { type: "button", class: "knapp liten",
        text: t("ui.kundevakt.slutt"),
        "aria-label": `${t("ui.kundevakt.slutt")}: ${m.navn}` });
      slutt.addEventListener("click", () => {
        slutt.disabled = true;
        folgFirma({ motpart_id: m.motpart_id, fulgt: false })
          .then((ny) => etter(ny, t("ui.kundevakt.sluttet").replace("{navn}", m.navn)))
          .catch((e) => {
            slutt.disabled = false;
            if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
          });
      });
      return el("li", { class: "kvakt-rad" },
        el("div", { class: "kvakt-hvem" },
          el("strong", { text: m.navn }),
          el("span", { class: "muted" },
            el("span", { class: "tag", text: t(`ui.kundevakt.rolle.${m.rolle}`) }),
            ` ${viktigst ? flaggtekst(viktigst)
              : (m.sist_sjekket ? t("ui.kundevakt.sist_sjekket")
                .replace("{dato}", dato(m.sist_sjekket)) : "")}`)),
        el("span", { class: `merke ${art}`, text: status }),
        ...(styr ? [slutt] : []));
    };
    const fulgtFane = el("section", { class: "kort", "aria-labelledby": "kv-fulgt-t" },
      el("h2", { id: "kv-fulgt-t",
        text: t("ui.kundevakt.fulgt.tittel").replace("{n}", String(fulgte.length)) }),
      fulgte.length
        ? el("p", { class: "muted", text: t("ui.kundevakt.fulgt.tekst") })
        : el("p", { text: t("ui.kundevakt.fulgt.tom") }),
      ...(fulgte.length ? [el("ul", { class: "kvakt-liste" }, ...fulgte.map(rad))] : []));

    // --- 3. Hendelser ---
    const ALVOR = { kritisk: "stopp", viktig: "unntak", info: "ukjent" };
    const hendelse = (h) => {
      const deler = [
        el("div", { class: "kvakt-hvem" },
          el("strong", { text: hendelsestekst(h) }),
          el("span", { class: "muted", text: dato(h.oppdaget) })),
        el("span", { class: `merke ${ALVOR[h.alvor] || "ukjent"}`,
          text: t(`ui.kundevakt.alvor.${h.alvor}`) })];
      // KONKURS: kravet må meldes til bostyreren. Ett trykk legger en
      // frist i fristvakten — med varsler, som alle andre frister.
      if (h.art === "konkurs" && styr) {
        const b = el("button", { type: "button", class: "knapp liten",
          text: t("ui.kundevakt.krav.knapp") });
        b.addEventListener("click", () => {
          b.disabled = true;
          const om = new Date(Date.now() + 14 * 86400000);
          const frist = [om.getFullYear(), String(om.getMonth() + 1).padStart(2, "0"),
            String(om.getDate()).padStart(2, "0")].join("-");
          leggTilEgenFrist({ tittel: t("ui.kundevakt.krav.tittel")
            .replace("{navn}", h.navn || "").slice(0, 200), frist,
            gjentakelse: "engang" })
            .then(() => {
              melding.textContent = t("ui.kundevakt.krav.lagt_til")
                .replace("{dato}", dato(frist));
              meldLive(melding.textContent);
            })
            .catch((e) => {
              b.disabled = false;
              if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
            });
        });
        deler.push(b);
      }
      return el("li", { class: "kvakt-rad" }, ...deler);
    };
    const hendelser = d.hendelser || [];
    // Følger firmaet noen, er det DEM hun vil se når hun kommer hit.
    if (fulgte.length && !sisteSvar) fulgtFane.dataset.startfane = "ja";
    const hendelseFane = el("section", { class: "kort", "aria-labelledby": "kv-hend-t" },
      el("h2", { id: "kv-hend-t",
        text: t("ui.kundevakt.hendelser.tittel").replace("{n}", String(hendelser.length)) }),
      hendelser.length
        ? el("ul", { class: "kvakt-liste" }, ...hendelser.map(hendelse))
        : el("p", { text: t("ui.kundevakt.hendelser.tom") }));

    sett(faner, sjekkFane, fulgtFane, hendelseFane);
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
  };

  hentKundevakt()
    .then((d) => tegn(d))
    .catch((e) => feil(e, "ui.lovfrister.feil.last"));
}
