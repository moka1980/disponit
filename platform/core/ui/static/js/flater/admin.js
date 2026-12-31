import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, erPlattformeier, hentPlattformFirmaer,
         oppdaterPlattformFirma, opprettPlattformFirma,
         settPlattformFirmastatus, hentLeverandor, settLeverandor,
         hentJuridisk, lagreJuridiskUtkast, publiserJuridisk,
         hentInnstillinger, settInnstillinger, hentPliktkatalog,
         settPliktmal, settPliktfrist, slettPliktfrist,
         settPliktveiledning, hentOppstartssteg, settOppstartssteg,
         sendTestvarsel, hentRegelendringer, settRegelendring,
         hentKontaktmeldinger, settKontaktBehandlet, slettKontaktmelding,
         slettRegelendring, hentTjenester, hentPlattformvakter, settVaktnokkel, testVaktkilde, settTilskudd, slettTilskudd, hentKi, settKi, testKi, settTjeneste,
         settFirmatjeneste }
  from "../api.js";
import { tekstTilNoder } from "./juridisk.js";
import { meldLive } from "../komponenter.js";
import { flateHode } from "./felles.js";
import { FASEOVERSIKT, MODULOVERSIKT, modulmerke, planEtikett, plattformTelling }
  from "../plattformdata.js";
import { byggRuter, erPlattformdrift, kanForvaltePolicy } from "../sitekart.js";
import { siteFaseMerke, siteModuleKort } from "../sitekomponenter.js";


// ---------------------------------------------------------------------------
// PLATTFORMEIERENS FIRMAADMINISTRASJON (199).
//
// Eier: «Jeg er … eier … og skal også ha mulighet til å opprette nye firmaer,
// redigere og slette.»
//
// FULLMAKTEN ER IKKE ET SCOPE, og derfor kan ikke menyen avgjøre dette.
// Rutene krever `policy:read` bare for å slippe forbi den generelle porten;
// det er raden i `plattformeier` som bestemmer, og den kjenner bare serveren.
// Seksjonen spør derfor `/v1/plattform/meg` FØRST, og tegner ingenting hvis
// svaret er nei — ikke en tom tabell, ikke en «du mangler tilgang», bare
// ingenting. En seksjon som forteller deg at den finnes, er en opplysning om
// systemet den som ikke skal se den ikke trenger.
//
// Den bor på adminflaten fordi det er flaten som allerede heter «Plattform»
// i toppnavigasjonen. Én ekstra henting, og bare når noen åpner den siden.
//
// FANER (eier 27/11: «disse bør organiseres som tabmeny»): listen og
// opprettingen er to seksjoner med hver sin `h2`, så seksjonsfanene gjør dem
// til hver sin fane. Seksjonene returneres derfor som et PAR.
function plattformseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "pf-liste-t" });
  boks.hidden = true;
  const nyBoks = el("section", { class: "kort", "aria-labelledby": "pf-ny-t" });
  nyBoks.hidden = true;

  const meld = (nokkel, i = boks) => {
    const m = el("p", { class: "melding", role: "status", text: t(nokkel) });
    // Etter overskriften: seksjonsfanene leser fanetittelen fra `h2`-en,
    // og meldingen skal stå under den, ikke over.
    const h = i.querySelector(":scope > h2");
    if (h) h.after(m); else i.prepend(m);
    meldLive(t(nokkel));
  };

  const feilkode = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return null; }
    if (e instanceof ApiFeil && e.kode === "firma_finnes") return "ui.plattform.finnes";
    if (e instanceof ApiFeil && e.kode === "overgang_ulovlig") return "ui.plattform.ulovlig";
    return "ui.plattform.feilet";
  };

  // Lovlige overganger speiler 190s ENE tabell. Kopien her er ERGONOMI —
  // døra dømmer uansett, og en knapp som ikke finnes er bedre enn en 409.
  const HANDLINGER = {
    prove: [["aktiv", "ui.plattform.aktiver"], ["stengt", "ui.plattform.steng"]],
    aktiv: [["stengt", "ui.plattform.steng"]],
    utlopt: [["aktiv", "ui.plattform.aktiver"], ["stengt", "ui.plattform.steng"]],
    stengt: [["aktiv", "ui.plattform.gjenapne"]],
  };

  const tegnListe = (firmaer) => {
    if (!firmaer.length) {
      return el("p", { class: "sub", text: t("ui.plattform.tom") });
    }
    const tbody = el("tbody");
    for (const f of firmaer) {
      const handlinger = el("td");
      // HELE RADEN LÅSES, ikke bare knappen som ble trykket (CodeRabbit).
      // Med bare én knapp låst kunne «Aktiver» og «Steng» ligge ute
      // samtidig, og da er det nettverket — ikke brukeren — som avgjør
      // hvilken status firmaet ender på. Samme feilklasse som de to
      // kanalvalgene i varselflaten.
      const laas = (av) => {
        for (const b of handlinger.querySelectorAll("button")) b.disabled = av;
      };
      for (const [status, nokkel] of (HANDLINGER[f.status] || [])) {
        const knapp = el("button", {
          type: "button", text: t(nokkel),
          class: status === "stengt" ? "knapp liten fare" : "knapp liten" });
        knapp.addEventListener("click", () => {
          laas(true);
          settPlattformFirmastatus(f.tenant, status)
            // OPPFRISK FØRST, MELD ETTERPÅ (CodeRabbit). `last()` kaller
            // `sett(boks, …)`, som erstatter alt innholdet — meldte vi først,
            // ble kvitteringen vasket bort i samme åndedrag, og brukeren så
            // aldri at noe var lagret.
            .then(() => last()).then(() => meld("ui.plattform.endret"))
            .catch((e) => {
              const k = feilkode(e);
              if (k) { meld(k); laas(false); }
            });
        });
        handlinger.append(knapp);
      }
      // ENDRE NAVN, tredje verb i eiers krav. Raden bytter til et skjema i
      // stedet for å åpne en dialog: du ser fortsatt de andre firmaene mens
      // du retter ett, og «Avbryt» tar deg tilbake uten å ha rørt noe.
      const navncelle = el("td", { text: f.navn });
      const endre = el("button", { type: "button", class: "knapp liten",
        text: t("ui.plattform.endre") });
      endre.addEventListener("click", () => {
        const inn = el("input", { type: "text", value: f.navn, class: "felt",
          "aria-label": t("ui.plattform.felt.navn") });
        const lagre = el("button", { type: "button", class: "knapp liten primar",
          text: t("ui.plattform.lagre") });
        const avbryt = el("button", { type: "button", class: "knapp liten",
          text: t("ui.plattform.avbryt") });
        lagre.addEventListener("click", () => {
          const nytt = inn.value.trim();
          if (!nytt) { inn.focus(); return; }
          lagre.disabled = true;
          oppdaterPlattformFirma(f.tenant, { navn: nytt,
                                             orgnummer: f.orgnummer || null })
            .then(() => last()).then(() => meld("ui.plattform.endret"))
            .catch((e) => {
              const k = feilkode(e);
              if (k) { meld(k); lagre.disabled = false; }
            });
        });
        avbryt.addEventListener("click", () => {
          sett(navncelle, f.navn);
          endre.disabled = false;
          endre.focus();
        });
        sett(navncelle, inn, lagre, avbryt);
        endre.disabled = true;
        inn.focus();
      });
      handlinger.append(endre);

      tbody.append(el("tr", {},
        navncelle,
        el("td", { text: f.tenant }),
        el("td", { text: t(`ui.plattform.status.${f.status}`, f.status) }),
        // Prøvefristen er BARE relevant i prøveperioden. Å vise en gammel
        // dato på et aktivt firma ville sett ut som en frist som gjelder.
        el("td", { text: f.status === "prove" && f.prove_utloper
          ? f.prove_utloper.slice(0, 10) : "—" }),
        handlinger));
    }
    // `tablewrap` og `sr-only` er HUSETS navn — begge sto allerede i denne
    // fila og i `base.css`. Jeg fant på `tabellramme` og `visuelt-skjult`, og
    // ingen av dem finnes i noen CSS-fil: tabellen mistet sin vannrette
    // rulling på smal skjerm, og «skjult» bildetekst sto synlig og gjentok
    // overskriften rett over. Eier så det på skjermen; jeg hadde ikke sett
    // etter, fordi jsdom ikke laster CSS og porten derfor var blind.
    return el("div", { class: "tablewrap" },
      el("table", { class: "tabell" },
        el("caption", { class: "sr-only",
          text: t("ui.plattform.firmaer") }),
        el("thead", {}, el("tr", {},
          el("th", { scope: "col", text: t("ui.plattform.kol.navn") }),
          el("th", { scope: "col", text: t("ui.plattform.kol.tenant") }),
          el("th", { scope: "col", text: t("ui.plattform.kol.status") }),
          el("th", { scope: "col", text: t("ui.plattform.kol.prove") }),
          el("th", { scope: "col", text: t("ui.plattform.kol.handling") }))),
        tbody));
  };

  const nyttFirmaSkjema = (standardDogn) => {
    const felt = (id, nokkel, type = "text", verdi = "") => {
      const inn = el("input", { type, id, value: verdi, class: "felt" });
      return [el("label", { for: id, text: t(nokkel) }), inn, inn];
    };
    const [lNavn, iNavn] = felt("pf-navn", "ui.plattform.felt.navn");
    const [lTenant, iTenant] = felt("pf-tenant", "ui.plattform.felt.tenant");
    const [lOrg, iOrg] = felt("pf-org", "ui.plattform.felt.orgnummer");
    // STANDARDEN ER PLATTFORMENS INNSTILLING (236), ikke et tall i koden.
    const dognTekst = String(standardDogn);
    const [lProve, iProve] = felt("pf-prove", "ui.plattform.felt.prove",
                                  "number", dognTekst);
    iProve.min = "1"; iProve.max = "365";
    const knapp = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.plattform.opprett") });
    const skjema = el("form", { class: "skjema" },
      lNavn, iNavn, lTenant, iTenant, lOrg, iOrg, lProve, iProve,
      el("div", { class: "knapperad" }, knapp));
    skjema.addEventListener("submit", (ev) => {
      ev.preventDefault();
      knapp.disabled = true;
      opprettPlattformFirma({
        navn: iNavn.value.trim(),
        tenant: iTenant.value.trim(),
        orgnummer: iOrg.value.trim() || null,
        prove_dogn: Number(iProve.value) || standardDogn,
      })
        .then(() => {
          skjema.reset(); iProve.value = dognTekst;
          // Kvitteringen står i OPPRETT-fanen, der hun trykket; listen i
          // den andre fanen er oppfrisket når hun går dit.
          return last().then(() => meld("ui.plattform.opprettet", nyBoks));
        })
        .catch((e) => { const k = feilkode(e); if (k) meld(k, nyBoks); })
        .finally(() => { knapp.disabled = false; });
    });
    sett(nyBoks,
      el("h2", { id: "pf-ny-t", text: t("ui.plattform.nytt_firma") }),
      el("p", { text: t("ui.plattform.nytt_firma_tekst") }),
      skjema);
    nyBoks.hidden = false;
  };

  const last = () => hentPlattformFirmaer()
    .then((d) => {
      sett(boks,
        el("h2", { id: "pf-liste-t", text: t("ui.plattform.firmaer") }),
        el("p", { text: t("ui.plattform.firmaer_tekst") }),
        tegnListe(d.firmaer || []));
      boks.hidden = false;
    })
    .catch((e) => { if (feilkode(e)) boks.hidden = true; });

  // FØRST spørsmålet, så innholdet. Er svaret nei, gjøres ingen flere kall —
  // og seksjonene forblir `hidden`.
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return Promise.all([
        last(),
        hentInnstillinger()
          .then((x) => nyttFirmaSkjema(x.innstillinger.prove_dogn))
          .catch((e) => { if (feilkode(e)) nyttFirmaSkjema(30); }),
      ]);
    })
    .catch(() => {});

  return [boks, nyBoks];
}

// PLIKTKATALOGEN (237). Frist- og pliktvaktens kilde: hvilke lovpålagte
// plikter som finnes, hvem de gjelder for, hjemmelen — og fristene, AVLEST
// fra myndigheten (helg og helligdag flytter dem). Kundenes «Lovpålagte
// frister» lages herfra. Eier 27/11: «alt må betjenes via dashboard».
//
// Ikke en lang liste: ett kort per plikt, med «hvem gjelder den for» som
// brikker, fristene som brikker med ×, og en ny frist på ÉN linje.
const PLIKTFELT = [["nokkel", "text"], ["tittel", "text"],
  ["hjemmel", "text"], ["kilde_url", "url"]];

function datoNo(iso) {
  return iso ? iso.slice(0, 10).split("-").reverse().join(".") : "";
}

// KATALOGEN GÅR TOM FOR DATOER (252). Fristene er avlest, ikke regnet: når
// den siste datoen for en plikt er passert, slutter kundene å få den. En
// aktiv plikt med under 90 dager til sin siste frist merkes her — samme
// regel som ukevarselet til plattformeieren (`plattform_katalog_snart_tom`).
export const TOM_DAGER = 90;
export function sisteFrist(m) {
  return (m.frister || []).map((f) => f.frist).sort().at(-1) || null;
}
export function snartTom(m, idag = new Date()) {
  const siste = sisteFrist(m);
  if (!m.aktiv || !siste) return false;
  const [a, mnd, d] = siste.split("-").map(Number);
  const grense = Date.UTC(idag.getFullYear(), idag.getMonth(),
    idag.getDate()) + TOM_DAGER * 86400000;
  return Date.UTC(a, mnd - 1, d) < grense;
}

export function pliktkatalogseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "pk-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t(e instanceof ApiFeil && e.status === 400
      ? "ui.pliktkatalog.feil.form" : "ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  let myndigheter = [];

  const malSkjema = (m, ved) => {
    const id = (f) => `pk-${m ? m.nokkel : "ny"}-${f}`;
    const inn = {};
    const felt = PLIKTFELT.map(([f, type]) => {
      inn[f] = el("input", { id: id(f), type, class: "felt-inp",
        value: (m && m[f]) || "", autocomplete: "off" });
      if (f === "nokkel" && m) inn[f].readOnly = true;
      return el("div", { class: "felt" },
        el("label", { for: id(f), text: t(`ui.pliktkatalog.felt.${f}`) }),
        inn[f]);
    });
    const mynd = el("select", { id: id("myndighet"), class: "felt-inp" },
      ...myndigheter.map((x) => el("option", { value: x,
        text: t(`ui.pliktkatalog.myndighet.${x}`, x) })));
    if (m) mynd.value = m.myndighet;
    const former = el("input", { id: id("orgformer"), class: "felt-inp",
      value: m ? m.orgformer.join(", ") : "", autocomplete: "off" });
    const naeringer = el("input", { id: id("naeringskoder"), class: "felt-inp",
      value: m ? (m.naeringskoder || []).join(", ") : "", autocomplete: "off" });
    const boksFor = (f, nokkel, verdi) => {
      const b = el("input", { type: "checkbox", id: id(f) });
      b.checked = verdi;
      inn[f] = b;
      return el("label", { class: "avkryssing", for: id(f) }, b,
        el("span", { text: t(nokkel) }));
    };
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t(m ? "ui.pliktkatalog.lagre" : "ui.pliktkatalog.legg_til_plikt") });
    const avbryt = el("button", { type: "button", class: "knapp",
      text: t("ui.plattform.avbryt") });
    avbryt.addEventListener("click", () => ved(null));
    const skjema = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      ...felt,
      el("div", { class: "felt" },
        el("label", { for: id("myndighet"), text: t("ui.pliktkatalog.felt.myndighet") }),
        mynd),
      el("div", { class: "felt" },
        el("label", { for: id("orgformer"), text: t("ui.pliktkatalog.felt.orgformer") }),
        former,
        el("p", { class: "hjelpetekst", text: t("ui.pliktkatalog.hjelp.orgformer") })),
      el("div", { class: "felt" },
        el("label", { for: id("naeringskoder"),
          text: t("ui.pliktkatalog.felt.naeringskoder") }),
        naeringer,
        el("p", { class: "hjelpetekst",
          text: t("ui.pliktkatalog.hjelp.naeringskoder") })),
      boksFor("krever_mva", "ui.pliktkatalog.krever_mva", m ? m.krever_mva : false),
      boksFor("krever_ansatte", "ui.pliktkatalog.krever_ansatte",
              m ? m.krever_ansatte : false),
      boksFor("aktiv", "ui.pliktkatalog.aktiv", m ? m.aktiv : true),
      el("div", { class: "knapperad" }, lagre, avbryt));
    skjema.addEventListener("submit", (ev) => {
      ev.preventDefault();
      lagre.disabled = true;
      settPliktmal({
        nokkel: inn.nokkel.value.trim(), tittel: inn.tittel.value.trim(),
        hjemmel: inn.hjemmel.value.trim(), kilde_url: inn.kilde_url.value.trim(),
        myndighet: mynd.value,
        orgformer: former.value.split(/[\s,]+/).map((x) => x.trim().toUpperCase())
          .filter(Boolean),
        naeringskoder: naeringer.value.split(/[\s,]+/).map((x) => x.trim())
          .filter(Boolean),
        krever_mva: inn.krever_mva.checked,
        krever_ansatte: inn.krever_ansatte.checked, aktiv: inn.aktiv.checked,
      })
        .then((d) => ved(d, t("ui.pliktkatalog.lagret")))
        .catch((e) => { lagre.disabled = false; feil(e); });
    });
    return skjema;
  };

  const malKort = (m, tegn) => {
    const siste = sisteFrist(m);
    const tom = snartTom(m);
    const gjelder = [
      m.orgformer.length ? m.orgformer.join(", ") : t("ui.pliktkatalog.alle_former"),
      ...((m.naeringskoder || []).length
        ? [`${t("ui.pliktkatalog.bransjer")} ${m.naeringskoder.join(", ")}`] : []),
      ...(m.krever_mva ? [t("ui.pliktkatalog.krever_mva")] : []),
      ...(m.krever_ansatte ? [t("ui.pliktkatalog.krever_ansatte")] : []),
      t(`ui.pliktkatalog.myndighet.${m.myndighet}`, m.myndighet),
      ...(m.aktiv ? [] : [t("ui.pliktkatalog.inaktiv")]),
    ];
    const frister = el("ul", { class: "brikkerad" },
      ...m.frister.map((f) => {
        const x = el("button", { type: "button", class: "brikke-x",
          "aria-label": t("ui.pliktkatalog.slett_frist")
            .replace("{frist}", `${f.periode} ${datoNo(f.frist)}`),
          text: "×" });
        x.addEventListener("click", () => {
          x.disabled = true;
          slettPliktfrist({ nokkel: m.nokkel, frist: f.frist })
            .then((d) => tegn(d, t("ui.pliktkatalog.slettet")))
            .catch((e) => { x.disabled = false; feil(e); });
        });
        return el("li", { class: "brikke" },
          el("span", { class: "brikke-navn", text: datoNo(f.frist) }),
          el("span", { class: "muted", text: f.periode }), x);
      }));
    const pId = `pk-${m.nokkel}-periode`;
    const dId = `pk-${m.nokkel}-dato`;
    const periode = el("input", { id: pId, class: "felt-inp", autocomplete: "off" });
    const datoInn = el("input", { id: dId, type: "date", class: "felt-inp" });
    const leggTil = el("button", { type: "submit", class: "knapp",
      text: t("ui.pliktkatalog.legg_til_frist") });
    const nyFrist = el("form", { class: "kv-skjema-linje", novalidate: "" },
      el("div", { class: "felt" },
        el("label", { for: dId, text: t("ui.pliktkatalog.felt.frist") }), datoInn),
      el("div", { class: "felt" },
        el("label", { for: pId, text: t("ui.pliktkatalog.felt.periode") }), periode),
      leggTil);
    nyFrist.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (!datoInn.value) { datoInn.focus(); return; }
      if (!periode.value.trim()) { periode.focus(); return; }
      leggTil.disabled = true;
      settPliktfrist({ nokkel: m.nokkel, periode: periode.value.trim(),
                       frist: datoInn.value })
        .then((d) => tegn(d, t("ui.pliktkatalog.lagt_til")))
        .catch((e) => { leggTil.disabled = false; feil(e); });
    });
    const endre = el("button", { type: "button", class: "knapp liten",
      text: t("ui.pliktkatalog.endre") });
    // «SLIK GJØR DU DET» (240): stegene kunden ser under fristen. Én knapp
    // som sier hvor mange steg som står der; skjemaet åpnes først da.
    const v = m.veiledning || { steg: [], skjema_navn: null, skjema_url: null };
    const slikBoks = el("div", { class: "pk-slik" });
    const slikKnapp = el("button", { type: "button", class: "knapp liten",
      text: v.steg.length || v.skjema_url
        ? t("ui.pliktkatalog.slik.endre").replace("{n}", String(v.steg.length))
        : t("ui.pliktkatalog.slik.legg_til") });
    slikKnapp.addEventListener("click", () => {
      const sId = `pk-${m.nokkel}-steg`;
      const nId = `pk-${m.nokkel}-skjemanavn`;
      const uId = `pk-${m.nokkel}-skjemaurl`;
      const steg = el("textarea", { id: sId, class: "felt-inp", rows: "5" });
      steg.value = v.steg.join("\n");
      const navn = el("input", { id: nId, class: "felt-inp", autocomplete: "off",
        value: v.skjema_navn || "" });
      const url = el("input", { id: uId, class: "felt-inp", type: "url",
        autocomplete: "off", value: v.skjema_url || "" });
      const lagre = el("button", { type: "submit", class: "knapp primar",
        text: t("ui.pliktkatalog.slik.lagre") });
      const avbryt = el("button", { type: "button", class: "knapp",
        text: t("ui.plattform.avbryt") });
      avbryt.addEventListener("click", () => {
        sett(slikBoks, slikKnapp); slikKnapp.focus();
      });
      const skjema = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
        el("div", { class: "felt" },
          el("label", { for: sId, text: t("ui.pliktkatalog.slik.steg") }), steg,
          el("p", { class: "hjelpetekst", text: t("ui.pliktkatalog.slik.hjelp") })),
        el("div", { class: "felt" },
          el("label", { for: nId, text: t("ui.pliktkatalog.slik.skjema_navn") }),
          navn),
        el("div", { class: "felt" },
          el("label", { for: uId, text: t("ui.pliktkatalog.slik.skjema_url") }),
          url),
        el("div", { class: "knapperad" }, lagre, avbryt));
      skjema.addEventListener("submit", (ev) => {
        ev.preventDefault();
        const linjer = steg.value.split("\n").map((x) => x.trim()).filter(Boolean);
        // Grensene sies HER, ved feltet — ikke som et avslag fra serveren.
        const galt = linjer.length > 8 || linjer.some((x) => x.length > 300)
          ? "ui.pliktkatalog.slik.feil.steg"
          : (!!navn.value.trim() !== !!url.value.trim()
             || (url.value.trim() && !/^https:\/\/\S+$/.test(url.value.trim()))
            ? "ui.pliktkatalog.slik.feil.skjema" : null);
        if (galt) {
          melding.textContent = t(galt); meldLive(melding.textContent);
          (galt.endsWith("steg") ? steg : url).focus();
          return;
        }
        lagre.disabled = true;
        settPliktveiledning({ nokkel: m.nokkel, steg: linjer,
          skjema_navn: navn.value.trim() || null,
          skjema_url: url.value.trim() || null })
          .then((d) => tegn(d, t("ui.pliktkatalog.slik.lagret")))
          .catch((e) => { lagre.disabled = false; feil(e); });
      });
      sett(slikBoks, skjema);
      steg.focus();
    });
    slikBoks.append(slikKnapp);
    const kort = el("article", { class: "pk-mal" },
      el("div", { class: "pk-hode" },
        el("h3", { text: m.tittel }), endre),
      el("p", { class: "muted pk-hjemmel" }, `${m.hjemmel} · `,
        el("a", { href: m.kilde_url, target: "_blank", rel: "noopener",
          text: t("ui.lovfrister.kilde") })),
      el("ul", { class: "brikkerad" },
        ...gjelder.map((g) => el("li", { class: "brikke brikke-tekst", text: g }))),
      el("h4", { text: t("ui.pliktkatalog.frister").replace("{n}",
        String(m.frister.length)) }),
      ...(tom ? [el("p", { class: "pk-tom" },
        el("span", { class: "merke stopp", text: t("ui.pliktkatalog.tom.merke") }),
        ` ${t("ui.pliktkatalog.tom.tekst").replace("{dato}", datoNo(siste))}`)]
        : []),
      frister, nyFrist, slikBoks);
    endre.addEventListener("click", () => {
      sett(kort, malSkjema(m, (d, k) => (d ? tegn(d, k) : tegn())));
    });
    return kort;
  };

  let siste = null;
  const tegn = (d, kvittering) => {
    if (d) siste = d;
    const ny = el("button", { type: "button", class: "knapp",
      text: t("ui.pliktkatalog.ny_plikt") });
    const nyBoks = el("div");
    ny.addEventListener("click", () => {
      sett(nyBoks, malSkjema(null, (x, k) => (x ? tegn(x, k) : sett(nyBoks))));
    });
    sett(boks,
      el("h2", { id: "pk-tittel", text: t("ui.pliktkatalog.tittel") }),
      el("p", { text: t("ui.pliktkatalog.tekst") }),
      ...(siste.maler.some((m) => snartTom(m)) ? [el("div",
        { class: "banner fare" }, t("ui.pliktkatalog.tom.banner")
          .replace("{n}", String(siste.maler.filter((m) => snartTom(m)).length)))]
        : []),
      melding,
      el("div", { class: "pk-maler" }, ...siste.maler.map((m) => malKort(m, tegn))),
      el("div", { class: "knapperad" }, ny), nyBoks);
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentPliktkatalog().then((x) => {
        myndigheter = x.myndigheter || [];
        tegn(x);
      });
    })
    .catch(feil);
  return boks;
}

// OPPSTART (247). Stegene et firma under oppstart får: fra stiftelse til
// registrert bedrift. Eieren retter teksten, rekkefølgen (dager) og hvem
// steget gjelder. Ett kort per steg; skjemaet åpnes først ved «Endre».
export function oppstartseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "os-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t(e instanceof ApiFeil && e.status === 400
      ? "ui.oppstart.feil.form" : "ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  const skjema = (s, ved) => {
    const id = (f) => `os-${s ? s.nokkel : "ny"}-${f}`;
    const felt = (f, type = "text", verdi = "") => el("input", { id: id(f),
      type, class: "felt-inp", autocomplete: "off", value: verdi });
    const inn = {
      nokkel: felt("nokkel", "text", s ? s.nokkel : ""),
      tittel: felt("tittel", "text", s ? s.tittel : ""),
      hjemmel: felt("hjemmel", "text", s ? s.hjemmel : ""),
      dager: felt("dager", "number", s ? String(s.dager) : "14"),
      orgformer: felt("orgformer", "text", s ? s.orgformer.join(", ") : ""),
      skjema_navn: felt("skjema_navn", "text", s ? s.skjema_navn : ""),
      skjema_url: felt("skjema_url", "url", s ? s.skjema_url : ""),
    };
    if (s) inn.nokkel.readOnly = true;
    inn.dager.min = "1"; inn.dager.max = "365";
    const steg = el("textarea", { id: id("steg"), class: "felt-inp", rows: "5" });
    steg.value = s ? s.steg.join("\n") : "";
    const aktiv = el("input", { type: "checkbox", id: id("aktiv") });
    aktiv.checked = s ? s.aktiv : true;
    const rad = (f, node, hjelp) => el("div", { class: "felt" },
      el("label", { for: id(f), text: t(`ui.oppstart.felt.${f}`) }), node,
      ...(hjelp ? [el("p", { class: "hjelpetekst", text: t(hjelp) })] : []));
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.oppstart.lagre") });
    const avbryt = el("button", { type: "button", class: "knapp",
      text: t("ui.plattform.avbryt") });
    avbryt.addEventListener("click", () => ved(null));
    const form = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      rad("nokkel", inn.nokkel), rad("tittel", inn.tittel),
      rad("hjemmel", inn.hjemmel),
      rad("dager", inn.dager, "ui.oppstart.hjelp.dager"),
      rad("orgformer", inn.orgformer, "ui.pliktkatalog.hjelp.orgformer"),
      rad("steg", steg, "ui.pliktkatalog.slik.hjelp"),
      rad("skjema_navn", inn.skjema_navn), rad("skjema_url", inn.skjema_url),
      el("label", { class: "avkryssing", for: id("aktiv") }, aktiv,
        el("span", { text: t("ui.pliktkatalog.aktiv") })),
      el("div", { class: "knapperad" }, lagre, avbryt));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const dager = Number(inn.dager.value);
      const linjer = steg.value.split("\n").map((x) => x.trim()).filter(Boolean);
      // Grensene sies HER, ved feltet — ikke som et avslag fra serveren.
      const galt = !Number.isInteger(dager) || dager < 1 || dager > 365
        ? ["ui.oppstart.feil.dager", inn.dager]
        : (linjer.length > 8 || linjer.some((x) => x.length > 300)
          ? ["ui.pliktkatalog.slik.feil.steg", steg]
          : (!/^https:\/\/\S+$/.test(inn.skjema_url.value.trim())
            || !inn.skjema_navn.value.trim()
            ? ["ui.pliktkatalog.slik.feil.skjema", inn.skjema_url] : null));
      if (galt) {
        melding.textContent = t(galt[0]); meldLive(melding.textContent);
        galt[1].focus(); return;
      }
      lagre.disabled = true;
      settOppstartssteg({
        nokkel: inn.nokkel.value.trim(), tittel: inn.tittel.value.trim(),
        hjemmel: inn.hjemmel.value.trim(), dager,
        orgformer: inn.orgformer.value.split(/[\s,]+/)
          .map((x) => x.trim().toUpperCase()).filter(Boolean),
        steg: linjer, skjema_navn: inn.skjema_navn.value.trim(),
        skjema_url: inn.skjema_url.value.trim(), aktiv: aktiv.checked,
      })
        .then((d) => ved(d, t("ui.oppstart.lagret")))
        .catch((e) => { lagre.disabled = false; feil(e); });
    });
    return form;
  };
  let siste = null;
  const tegn = (d, kvittering) => {
    if (d) siste = d;
    const kort = siste.steg.map((s) => {
      const endre = el("button", { type: "button", class: "knapp liten",
        text: t("ui.pliktkatalog.endre"),
        "aria-label": `${t("ui.pliktkatalog.endre")}: ${s.tittel}` });
      const k = el("article", { class: "pk-mal" },
        el("div", { class: "pk-hode" }, el("h3", { text: s.tittel }), endre),
        el("p", { class: "muted pk-hjemmel" }, `${s.hjemmel} · `,
          el("a", { href: s.skjema_url, target: "_blank", rel: "noopener",
            text: s.skjema_navn })),
        el("ul", { class: "brikkerad" },
          ...[t("ui.oppstart.dag").replace("{n}", String(s.dager)),
            s.orgformer.length ? s.orgformer.join(", ")
              : t("ui.pliktkatalog.alle_former"),
            t("ui.oppstart.antall_steg").replace("{n}", String(s.steg.length)),
            ...(s.aktiv ? [] : [t("ui.pliktkatalog.inaktiv")])]
            .map((x) => el("li", { class: "brikke brikke-tekst", text: x }))));
      endre.addEventListener("click", () => {
        sett(k, skjema(s, (x, kv) => (x ? tegn(x, kv) : tegn())));
      });
      return k;
    });
    const ny = el("button", { type: "button", class: "knapp",
      text: t("ui.oppstart.nytt") });
    const nyBoks = el("div");
    ny.addEventListener("click", () => {
      sett(nyBoks, skjema(null, (x, kv) => (x ? tegn(x, kv) : sett(nyBoks))));
    });
    sett(boks,
      el("h2", { id: "os-tittel", text: t("ui.oppstart.tittel") }),
      el("p", { text: t("ui.oppstart.tekst") }),
      melding,
      el("div", { class: "pk-maler" }, ...kort),
      el("div", { class: "knapperad" }, ny), nyBoks);
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentOppstartssteg().then((x) => tegn(x));
    })
    .catch(feil);
  return boks;
}

// REGELENDRINGER (254). Det kundene får under «Frister → Nytt for dere»
// og som varsel: hva som er nytt, hva de bør gjøre, når det gjelder fra,
// kilden — og HVEM det gjelder. Et UTKAST vises ikke for noen og varsler
// ingen; «Publiser» sender det til firmaene det gjelder.
export function regelseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "re-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t(e instanceof ApiFeil && e.status === 400
      ? "ui.regelendring.feil.form" : "ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  const liste = (v) => v.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);
  const skjema = (s, ved) => {
    const id = (f) => `re-${s ? s.endring_id.slice(0, 8) : "ny"}-${f}`;
    const felt = (f, type = "text", verdi = "") => el("input", { id: id(f),
      type, class: "felt-inp", autocomplete: "off", value: verdi });
    const inn = {
      tittel: felt("tittel", "text", s ? s.tittel : ""),
      gjelder_fra: felt("gjelder_fra", "date", s ? s.gjelder_fra : ""),
      kilde_navn: felt("kilde_navn", "text", s ? s.kilde_navn : ""),
      kilde_url: felt("kilde_url", "url", s ? s.kilde_url : ""),
      naeringskoder: felt("naeringskoder", "text",
        s ? s.naeringskoder.join(", ") : ""),
      orgformer: felt("orgformer", "text", s ? s.orgformer.join(", ") : ""),
    };
    const tekst = el("textarea", { id: id("tekst"), class: "felt-inp", rows: "4" });
    tekst.value = s ? s.tekst : "";
    const hva = el("textarea", { id: id("hva_gjore"), class: "felt-inp", rows: "3" });
    hva.value = s ? (s.hva_gjore || "") : "";
    const kryss = (f, pa) => {
      const b = el("input", { type: "checkbox", id: id(f) });
      b.checked = pa;
      return b;
    };
    const mva = kryss("mva", s ? s.krever_mva : false);
    const ansatte = kryss("ansatte", s ? s.krever_ansatte : false);
    const rad = (f, node, hjelp) => el("div", { class: "felt" },
      el("label", { for: id(f), text: t(`ui.regelendring.felt.${f}`) }), node,
      ...(hjelp ? [el("p", { class: "hjelpetekst", text: t(hjelp) })] : []));
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.regelendring.lagre") });
    const avbryt = el("button", { type: "button", class: "knapp",
      text: t("ui.plattform.avbryt") });
    avbryt.addEventListener("click", () => ved(null));
    const form = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      rad("tittel", inn.tittel), rad("gjelder_fra", inn.gjelder_fra),
      rad("tekst", tekst, "ui.regelendring.hjelp.tekst"),
      rad("hva_gjore", hva, "ui.regelendring.hjelp.hva_gjore"),
      rad("kilde_navn", inn.kilde_navn), rad("kilde_url", inn.kilde_url),
      rad("naeringskoder", inn.naeringskoder, "ui.pliktkatalog.hjelp.naeringskoder"),
      rad("orgformer", inn.orgformer, "ui.pliktkatalog.hjelp.orgformer"),
      el("label", { class: "avkryssing", for: id("ansatte") }, ansatte,
        el("span", { text: t("ui.pliktkatalog.krever_ansatte") })),
      el("label", { class: "avkryssing", for: id("mva") }, mva,
        el("span", { text: t("ui.pliktkatalog.krever_mva") })),
      el("div", { class: "knapperad" }, lagre, avbryt));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const galt = !inn.tittel.value.trim() ? inn.tittel
        : (!inn.gjelder_fra.value ? inn.gjelder_fra
          : (!tekst.value.trim() ? tekst
            : (!inn.kilde_navn.value.trim() ? inn.kilde_navn
              : (!/^https:\/\/\S+$/.test(inn.kilde_url.value.trim())
                ? inn.kilde_url : null))));
      if (galt) {
        melding.textContent = t("ui.regelendring.feil.form");
        meldLive(melding.textContent);
        galt.focus(); return;
      }
      lagre.disabled = true;
      settRegelendring({
        ...(s ? { endring_id: s.endring_id } : {}),
        tittel: inn.tittel.value.trim(), tekst: tekst.value.trim(),
        hva_gjore: hva.value.trim(), gjelder_fra: inn.gjelder_fra.value,
        kilde_navn: inn.kilde_navn.value.trim(),
        kilde_url: inn.kilde_url.value.trim(),
        naeringskoder: liste(inn.naeringskoder.value),
        orgformer: liste(inn.orgformer.value).map((x) => x.toUpperCase()),
        krever_mva: mva.checked, krever_ansatte: ansatte.checked,
        // Lagring endrer ikke OM den er publisert — det gjør knappen.
        publisert: s ? Boolean(s.publisert) : false,
      })
        .then((d) => ved(d, t("ui.regelendring.lagret")))
        .catch((e) => { lagre.disabled = false; feil(e); });
    });
    return form;
  };
  let siste = null;
  const tegn = (d, kvittering) => {
    if (d) siste = d;
    const kort = siste.endringer.map((s) => {
      const knapp = (nokkel, klasse = "knapp liten") => el("button", {
        type: "button", class: klasse, text: t(nokkel),
        "aria-label": `${t(nokkel)}: ${s.tittel}` });
      const endre = knapp("ui.pliktkatalog.endre");
      const publiser = knapp(s.publisert ? "ui.regelendring.trekk"
        : "ui.regelendring.publiser",
      s.publisert ? "knapp liten" : "knapp liten primar");
      const slett = knapp("ui.regelendring.slett");
      const hvem = [
        s.naeringskoder.length
          ? `${t("ui.lovfrister.bransje")} ${s.naeringskoder.join(", ")}`
          : t("ui.regelendring.alle_bransjer"),
        s.orgformer.length ? s.orgformer.join(", ") : null,
        s.krever_ansatte ? t("ui.pliktkatalog.krever_ansatte") : null,
        s.krever_mva ? t("ui.pliktkatalog.krever_mva") : null,
      ].filter(Boolean);
      const k = el("article", { class: "pk-mal" },
        el("div", { class: "pk-hode" }, el("h3", { text: s.tittel }),
          el("span", { class: `merke ${s.publisert ? "tillat" : "ukjent"}`,
            text: t(s.publisert ? "ui.regelendring.publisert"
              : "ui.regelendring.utkast") })),
        el("p", { text: s.tekst }),
        el("p", { class: "muted pk-hjemmel" },
          `${t("ui.regelvakt.gjaldt_fra").replace("{dato}",
            s.gjelder_fra.split("-").reverse().join("."))} · `,
          el("a", { href: s.kilde_url, target: "_blank", rel: "noopener",
            text: s.kilde_navn })),
        el("ul", { class: "brikkerad" },
          ...hvem.map((x) => el("li", { class: "brikke brikke-tekst", text: x }))),
        el("div", { class: "knapperad" }, publiser, endre,
          ...(s.publisert ? [] : [slett])));
      endre.addEventListener("click", () => {
        sett(k, skjema(s, (x, kv) => (x ? tegn(x, kv) : tegn())));
      });
      publiser.addEventListener("click", () => {
        publiser.disabled = true;
        settRegelendring({ ...s, publisert: !s.publisert })
          .then((x) => tegn(x, t(s.publisert ? "ui.regelendring.trukket"
            : "ui.regelendring.sendt")))
          .catch((e) => { publiser.disabled = false; feil(e); });
      });
      slett.addEventListener("click", () => {
        slett.disabled = true;
        slettRegelendring(s.endring_id)
          .then((x) => tegn(x, t("ui.regelendring.slettet")))
          .catch((e) => { slett.disabled = false; feil(e); });
      });
      return k;
    });
    const ny = el("button", { type: "button", class: "knapp",
      text: t("ui.regelendring.ny") });
    const nyBoks = el("div");
    ny.addEventListener("click", () => {
      sett(nyBoks, skjema(null, (x, kv) => (x ? tegn(x, kv) : sett(nyBoks))));
    });
    sett(boks,
      el("h2", { id: "re-tittel", text: t("ui.regelendring.tittel") }),
      el("p", { text: t("ui.regelendring.tekst") }),
      melding,
      el("div", { class: "knapperad" }, ny), nyBoks,
      el("div", { class: "pk-maler" }, ...kort));
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentRegelendringer().then((x) => tegn(x));
    })
    .catch(feil);
  return boks;
}

// HENVENDELSER (289). Det besøkende skriver i skjemaet på de offentlige
// sidene, lander her: ubehandlede først. Eieren svarer selv, på adressen
// eller nummeret avsenderen oppga, og merker meldingen behandlet.
export function kontaktseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "km-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t("ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  const dato = (iso) => {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(
      document.documentElement.lang || "nb",
      { day: "2-digit", month: "2-digit", year: "numeric",
        hour: "2-digit", minute: "2-digit" });
  };
  const tegn = (d, kvittering) => {
    const alle = d.meldinger || [];
    const nye = alle.filter((m) => !m.behandlet).length;
    const kort = alle.map((m) => {
      const knapp = (nokkel, klasse = "knapp liten") => el("button", {
        type: "button", class: klasse, text: t(nokkel),
        "aria-label": `${t(nokkel)}: ${m.navn}` });
      const merk = knapp(m.behandlet ? "ui.kontakt.aapne_igjen"
        : "ui.kontakt.behandlet", m.behandlet ? "knapp liten"
        : "knapp liten primar");
      const slett = knapp("ui.kontakt.slett", "knapp liten fare");
      merk.addEventListener("click", () => {
        merk.disabled = true;
        settKontaktBehandlet(m.melding_id, !m.behandlet)
          .then((x) => tegn(x, t(m.behandlet ? "ui.kontakt.aapnet"
            : "ui.kontakt.merket")))
          .catch((e) => { merk.disabled = false; feil(e); });
      });
      slett.addEventListener("click", () => {
        slett.disabled = true;
        slettKontaktmelding(m.melding_id)
          .then((x) => tegn(x, t("ui.kontakt.slettet")))
          .catch((e) => { slett.disabled = false; feil(e); });
      });
      return el("article", { class: "pk-mal" },
        el("div", { class: "pk-hode" },
          el("h3", { text: m.firma ? `${m.navn} · ${m.firma}` : m.navn }),
          el("span", { class: `merke ${m.behandlet ? "tillat" : "unntak"}`,
            text: t(m.behandlet ? "ui.kontakt.er_behandlet"
              : "ui.kontakt.ny") })),
        el("p", { class: "km-tekst", text: m.melding }),
        el("p", { class: "muted pk-hjemmel" },
          `${t("ui.kontakt.svar_til")}: `,
          // Bare en adresse blir en lenke; eldre meldinger kan ha et
          // telefonnummer eller fri tekst her.
          /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(m.svar_til)
            ? el("a", { href: `mailto:${m.svar_til}`, text: m.svar_til })
            : m.svar_til,
          ` · ${dato(m.mottatt)}`),
        el("div", { class: "knapperad" }, merk, slett));
    });
    sett(boks,
      el("h2", { id: "km-tittel",
        text: t("ui.kontakt.tittel").replace("{n}", String(nye)) }),
      el("p", { text: t("ui.kontakt.tekst") }),
      melding,
      alle.length ? el("div", { class: "pk-maler" }, ...kort)
        : el("p", { class: "muted", text: t("ui.kontakt.tom") }));
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentKontaktmeldinger().then((x) => tegn(x));
    })
    .catch(feil);
  return boks;
}

// TJENESTER (256). Eier 1.12: «dashboard til kunder kun de tingene som har
// verdi … krysse hvilken tjeneste hver kunde kan få … vi må alltid sjekke
// hvorfor skal kunden betale for denne tjenesten».
//
// KATALOGEN: en tjeneste blir «klar for kunder» først når eieren har
// skrevet hvorfor kunden skal betale for den. De som ikke er klare står
// som små knapper nederst — 56 kort ville vært en liste, ikke et valg.
export function tjenesteseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "tj-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t(e instanceof ApiFeil && e.status === 400
      ? "ui.tjeneste.feil.begrunnelse" : "ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  const navn = (n) => t(`ui.nav.${n}`);
  let siste = null;
  const skjemaplass = el("div", { class: "pk-maler" });
  const skjema = (s) => {
    const id = (f) => `tj-${s.nokkel}-${f}`;
    const tekst = el("textarea", { id: id("hvorfor"), class: "felt-inp",
      rows: "3", maxlength: "400" });
    tekst.value = s.begrunnelse || "";
    const kryss = (f, pa) => {
      const b = el("input", { type: "checkbox", id: id(f) });
      b.checked = pa;
      return b;
    };
    const klar = kryss("klar", s.klar);
    const standard = kryss("standard", s.standard);
    // Standard uten klar finnes ikke: krysset følger med.
    standard.addEventListener("change", () => {
      if (standard.checked) klar.checked = true;
    });
    klar.addEventListener("change", () => {
      if (!klar.checked) standard.checked = false;
    });
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.tjeneste.lagre") });
    const avbryt = el("button", { type: "button", class: "knapp",
      text: t("ui.plattform.avbryt") });
    avbryt.addEventListener("click", () => sett(skjemaplass));
    const form = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      el("h3", { text: navn(s.nokkel) }),
      el("div", { class: "felt" },
        el("label", { for: id("hvorfor"), text: t("ui.tjeneste.hvorfor") }),
        tekst,
        el("p", { class: "hjelpetekst", text: t("ui.tjeneste.hvorfor_hjelp") })),
      el("label", { class: "avkryssing", for: id("klar") }, klar,
        el("span", { text: t("ui.tjeneste.klar") })),
      el("label", { class: "avkryssing", for: id("standard") }, standard,
        el("span", { text: t("ui.tjeneste.standard") })),
      ...(s.bare_meny ? [el("p", { class: "hjelpetekst",
        text: t("ui.tjeneste.bare_meny") })] : []),
      el("div", { class: "knapperad" }, lagre, avbryt));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (klar.checked && tekst.value.trim().length < 20) {
        melding.textContent = t("ui.tjeneste.feil.begrunnelse");
        meldLive(melding.textContent);
        tekst.focus(); return;
      }
      lagre.disabled = true;
      settTjeneste({ nokkel: s.nokkel, klar: klar.checked,
        standard: standard.checked, begrunnelse: tekst.value.trim() })
        .then((d) => { sett(skjemaplass); tegn(d, t("ui.tjeneste.lagret")); })
        .catch((e) => { lagre.disabled = false; feil(e); });
    });
    return form;
  };
  const aapne = (s) => {
    sett(skjemaplass, skjema(s));
    skjemaplass.querySelector("textarea")?.focus();
  };
  const tegn = (d, kvittering) => {
    if (d) siste = d;
    const klare = siste.tjenester.filter((s) => s.klar);
    const andre = siste.tjenester.filter((s) => !s.klar);
    const kort = klare.map((s) => {
      const endre = el("button", { type: "button", class: "knapp liten",
        text: t("ui.pliktkatalog.endre"),
        "aria-label": `${t("ui.pliktkatalog.endre")}: ${navn(s.nokkel)}` });
      endre.addEventListener("click", () => aapne(s));
      const avvik = [
        s.ekstra_paa ? t("ui.tjeneste.ekstra_paa")
          .replace("{n}", String(s.ekstra_paa)) : null,
        s.ekstra_av ? t("ui.tjeneste.ekstra_av")
          .replace("{n}", String(s.ekstra_av)) : null,
      ].filter(Boolean);
      return el("article", { class: "pk-mal" },
        el("div", { class: "pk-hode" }, el("h3", { text: navn(s.nokkel) }),
          el("span", { class: `merke ${s.standard ? "tillat" : "ukjent"}`,
            text: t(s.standard ? "ui.tjeneste.merke.standard"
              : "ui.tjeneste.merke.utvalgte") })),
        el("p", { text: s.begrunnelse }),
        ...(avvik.length ? [el("ul", { class: "brikkerad" },
          ...avvik.map((x) => el("li", { class: "brikke brikke-tekst",
            text: x })))] : []),
        el("div", { class: "knapperad" }, endre));
    });
    const knapper = andre.map((s) => {
      const b = el("button", { type: "button", class: "knapp liten",
        text: navn(s.nokkel) });
      b.addEventListener("click", () => aapne(s));
      return b;
    });
    sett(boks,
      el("h2", { id: "tj-tittel", text: t("ui.tjeneste.tittel") }),
      el("p", { text: t("ui.tjeneste.tekst") }),
      melding, skjemaplass,
      el("div", { class: "pk-maler" }, ...kort),
      el("h3", { text: t("ui.tjeneste.ikke_klare")
        .replace("{n}", String(andre.length)) }),
      el("p", { class: "hjelpetekst", text: t("ui.tjeneste.ikke_klare_tekst") }),
      el("div", { class: "knapperad" }, ...knapper));
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentTjenester().then((x) => tegn(x));
    })
    .catch(feil);
  return boks;
}

// KI-MODELLER (260). Eier 2/12: «vi må ha flere modeller, ikke bare
// Claude». Ett kort per leverandør: nøkkel, modell, av/på og rekkefølge —
// og «Test», så eieren ser at det virker FØR noe slås på.
//
// NØKKELEN SKRIVES INN HER OG VISES ALDRI IGJEN. Feltet er tomt hver gang;
// står det en nøkkel lagret, sier kortet det med ord.
export function kiseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "ki-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const si = (tekst) => { melding.textContent = tekst; meldLive(tekst); };
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    si(t(e instanceof ApiFeil && e.status === 400
      ? "ui.ki.feil.skjema" : "ui.plattform.feilet"));
  };
  const kort = (l, tegn) => {
    const id = (f) => `ki-${l.leverandor}-${f}`;
    const modell = el("input", { id: id("modell"), class: "felt-inp",
      list: id("forslag"), autocomplete: "off", spellcheck: "false",
      value: l.modell || "" });
    const forslag = el("datalist", { id: id("forslag") },
      ...(l.forslag || []).map((m) => el("option", { value: m })));
    // `new-password`, ikke `off`: nettlesere overser `off` på passordfelt
    // og fyller inn et lagret passord (eiers bilde 2/12 — feltet sto med
    // prikker etter lagring). Et nytt «Lagre» ville da sendt nettleserens
    // passord som ny nøkkel.
    const nokkel = el("input", { id: id("nokkel"), class: "felt-inp",
      type: "password", autocomplete: "new-password", spellcheck: "false",
      placeholder: t(l.har_nokkel ? "ui.ki.nokkel_lagret"
        : "ui.ki.nokkel_mangler") });
    const aktiv = el("input", { type: "checkbox", id: id("aktiv") });
    aktiv.checked = l.aktiv;
    const rekke = el("select", { id: id("rekke"), class: "felt-inp" },
      ...[1, 2, 3].map((n) => el("option", { value: String(n),
        text: t(`ui.ki.rekke.${n}`) })));
    rekke.value = String(Math.min(l.rekkefolge || 1, 3));
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.ki.lagre") });
    const test = el("button", { type: "button", class: "knapp",
      text: t("ui.ki.test") });
    const utfall = el("p", { class: "muted", role: "status" });
    const form = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      el("h3", { text: t(`ui.ki.leverandor.${l.leverandor}`) }),
      el("p", { class: "muted", text: (l.aktiv ? t("ui.ki.er_paa")
        : t("ui.ki.er_av")) + " " + t("ui.ki.bruk")
        .replace("{kall}", String(l.kall_30d))
        .replace("{feil}", String(l.feil_30d))
        .replace("{inn}", String(l.inn_30d))
        .replace("{ut}", String(l.ut_30d)) }),
      el("div", { class: "felt" },
        el("label", { for: id("nokkel"), text: t("ui.ki.nokkel") }), nokkel,
        el("p", { class: "hjelpetekst", text: t("ui.ki.nokkel_hjelp") })),
      el("div", { class: "felt" },
        el("label", { for: id("modell"), text: t("ui.ki.modell") }),
        modell, forslag,
        el("p", { class: "hjelpetekst",
          text: t(`ui.ki.modell_hjelp.${l.leverandor}`) })),
      el("div", { class: "felt" },
        el("label", { for: id("rekke"), text: t("ui.ki.rekke") }), rekke),
      el("label", { class: "avkryssing", for: id("aktiv") }, aktiv,
        el("span", { text: t("ui.ki.aktiv") })),
      el("div", { class: "knapperad" }, lagre, test), utfall);
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const kropp = { leverandor: l.leverandor, aktiv: aktiv.checked,
        modell: modell.value.trim(), rekkefolge: Number(rekke.value) };
      // Tomt felt = behold nøkkelen som står. Verdien forlater feltet
      // i samme øyeblikk som den er sendt.
      if (nokkel.value.trim()) kropp.nokkel = nokkel.value.trim();
      nokkel.value = "";
      if (aktiv.checked && !kropp.modell) {
        si(t("ui.ki.feil.modell")); modell.focus(); return;
      }
      if (aktiv.checked && !kropp.nokkel && !l.har_nokkel) {
        si(t("ui.ki.feil.nokkel")); nokkel.focus(); return;
      }
      lagre.disabled = true;
      settKi(kropp).then((d) => tegn(d, t("ui.ki.lagret")))
        .catch((e) => { lagre.disabled = false; feil(e); });
    });
    test.addEventListener("click", () => {
      test.disabled = true;
      utfall.textContent = t("ui.ki.tester");
      testKi(l.leverandor).then((d) => {
        utfall.textContent = d.ok
          ? t("ui.ki.test_ok").replace("{modell}", d.modell || "")
            .replace("{ms}", String(d.ms))
          : t(`ui.ki.kode.${d.kode}`, t("ui.ki.kode.leverandor_feil"));
        meldLive(utfall.textContent);
      }).catch((e) => { utfall.textContent = ""; feil(e); })
        .finally(() => { test.disabled = false; });
    });
    return form;
  };
  // Dagsgrensen følger med i lesesvaret, ikke i lagresvaret: den huskes.
  let dagsgrense = "";
  const tegn = (d, kvittering) => {
    if (d.dagsgrense) dagsgrense = String(d.dagsgrense);
    sett(boks,
      el("h2", { id: "ki-tittel", text: t("ui.ki.tittel") }),
      el("p", { text: t("ui.ki.tekst").replace("{n}", dagsgrense) }),
      melding,
      el("div", { class: "pk-maler" },
        ...(d.leverandorer || []).map((l) => kort(l, tegn))));
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentKi().then((x) => tegn(x));
    })
    .catch(feil);
  return boks;
}

// VAKTENE (261): kildenes tilstand, og STØTTEORDNINGENE eieren selv
// legger inn. Det finnes ingen samlet åpen kilde for tilskudd, så
// katalogen er hennes — som pliktkatalogen. En ordning er et UTKAST til
// hun krysser av «Synlig for firmaene».
export function vaktseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "vk-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t(e instanceof ApiFeil && e.status === 400
      ? "ui.vaktadmin.feil.skjema" : "ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  const skjemaplass = el("div", { class: "pk-maler" });
  let tegn;
  const skjema = (o) => {
    const id = (f) => `vk-${f}`;
    const inn = (f, verdi, type = "text") => el("input", { id: id(f),
      class: "felt-inp", type, autocomplete: "off", value: verdi || "" });
    const tittel = inn("tittel", o.tittel);
    const part = inn("part", o.part);
    const url = inn("url", o.url, "url");
    const frist = inn("frist", o.frist, "date");
    const sted = inn("sted", o.sted);
    const naering = inn("naering", o.naering);
    const tekst = el("textarea", { id: id("tekst"), class: "felt-inp",
      rows: "4", maxlength: "4000" });
    tekst.value = o.tekst || "";
    const synlig = el("input", { type: "checkbox", id: id("synlig") });
    synlig.checked = o.synlig === true;
    // «tittel» og «tekst» er også seksjonens egne nøkler; feltene har
    // derfor sine egne (`_felt`).
    const navn = (f) => t(f === "tittel" || f === "tekst"
      ? `ui.vaktadmin.${f}_felt` : `ui.vaktadmin.${f}`);
    const rad = (f, node, hjelp) => el("div", { class: "felt" },
      el("label", { for: id(f), text: navn(f) }), node,
      hjelp ? el("p", { class: "hjelpetekst",
        text: t(`ui.vaktadmin.${f}_hjelp`) }) : null);
    const lagre = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.vaktadmin.lagre") });
    const avbryt = el("button", { type: "button", class: "knapp",
      text: t("ui.plattform.avbryt") });
    avbryt.addEventListener("click", () => sett(skjemaplass));
    const form = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      el("h3", { text: t(o.ekstern_id ? "ui.vaktadmin.endre"
        : "ui.vaktadmin.ny") }),
      rad("tittel", tittel), rad("part", part), rad("url", url, true),
      rad("tekst", tekst), rad("frist", frist, true),
      rad("sted", sted, true), rad("naering", naering, true),
      el("label", { class: "avkryssing", for: id("synlig") }, synlig,
        el("span", { text: t("ui.vaktadmin.synlig") })),
      el("div", { class: "knapperad" }, lagre, avbryt));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (!tittel.value.trim() || !part.value.trim()
          || !/^https:\/\/\S+$/.test(url.value.trim())) {
        melding.textContent = t("ui.vaktadmin.feil.skjema");
        meldLive(melding.textContent);
        return;
      }
      lagre.disabled = true;
      settTilskudd({ ...(o.ekstern_id ? { ekstern_id: o.ekstern_id } : {}),
        tittel: tittel.value.trim(), part: part.value.trim(),
        url: url.value.trim(), tekst: tekst.value.trim(),
        frist: frist.value || null, sted: sted.value.trim(),
        naering: naering.value.trim(), synlig: synlig.checked })
        .then((d) => { sett(skjemaplass); tegn(d, t("ui.vaktadmin.lagret")); })
        .catch((e) => { lagre.disabled = false; feil(e); });
    });
    return form;
  };
  const aapne = (o) => {
    sett(skjemaplass, skjema(o));
    skjemaplass.querySelector("input")?.focus();
  };
  tegn = (d, kvittering) => {
    // NØKKELEN for en kilde som krever det (Doffin): skrives inn her,
    // forlater feltet når den er sendt, og vises aldri igjen.
    const nokkelfelt = (d.kilder || []).filter((k) => k.trenger_nokkel)
      .map((k) => {
        const inp = el("input", { id: `vk-nokkel-${k.vakt}`,
          class: "felt-inp", type: "password",
          autocomplete: "new-password",
          spellcheck: "false", placeholder: t(k.har_nokkel
            ? "ui.ki.nokkel_lagret" : "ui.ki.nokkel_mangler") });
        const lagre = el("button", { type: "submit", class: "knapp primar",
          text: t("ui.vaktadmin.nokkel_lagre") });
        const test = el("button", { type: "button", class: "knapp",
          text: t("ui.ki.test") });
        const utfall = el("p", { class: "muted", role: "status" });
        const form = el("form", { class: "kv-skjema lev-skjema",
          novalidate: "" },
          el("div", { class: "felt" },
            el("label", { for: `vk-nokkel-${k.vakt}`,
              text: t(`ui.vaktadmin.nokkel.${k.vakt}`) }), inp,
            el("p", { class: "hjelpetekst",
              text: t(`ui.vaktadmin.nokkel_hjelp.${k.vakt}`) })),
          el("div", { class: "knapperad" }, lagre, test), utfall);
        form.addEventListener("submit", (ev) => {
          ev.preventDefault();
          const verdi = inp.value.trim();
          inp.value = "";
          if (!verdi) { inp.focus(); return; }
          lagre.disabled = true;
          settVaktnokkel({ vakt: k.vakt, nokkel: verdi })
            .then((ny) => tegn(ny, t("ui.vaktadmin.nokkel_lagret")))
            .catch((e) => { lagre.disabled = false; feil(e); });
        });
        test.addEventListener("click", () => {
          test.disabled = true;
          utfall.textContent = t("ui.ki.tester");
          testVaktkilde(k.vakt).then((r) => {
            utfall.textContent = r.ok
              ? t("ui.vaktadmin.test_ok").replace("{n}", String(r.antall))
              : t(`ui.ki.kode.${r.kode}`, t("ui.ki.kode.leverandor_feil"));
            meldLive(utfall.textContent);
          }).catch((e) => { utfall.textContent = ""; feil(e); })
            .finally(() => { test.disabled = false; });
        });
        return form;
      });
    const kilder = (d.kilder || []).map((k) => el("li", {},
      el("strong", { text: t(`ui.vaktadmin.kilde.${k.vakt}`) }), " ",
      k.sist_hentet
        ? t("ui.vaktadmin.kilde_status")
          .replace("{naar}", k.sist_hentet.slice(0, 16).replace("T", " "))
          .replace("{utfall}", t(`ui.vaktadmin.utfall.${k.sist_utfall}`,
            k.sist_utfall || ""))
          .replace("{n}", String(k.poster))
        : t("ui.vaktadmin.kilde_aldri")));
    const kort = (d.tilskudd || []).map((o) => {
      const endre = el("button", { type: "button", class: "knapp liten",
        text: t("ui.pliktkatalog.endre"),
        "aria-label": `${t("ui.pliktkatalog.endre")}: ${o.tittel}` });
      endre.addEventListener("click", () => aapne(o));
      const slett = el("button", { type: "button", class: "knapp liten fare",
        text: t("ui.vaktadmin.slett"),
        "aria-label": `${t("ui.vaktadmin.slett")}: ${o.tittel}` });
      slett.addEventListener("click", () => {
        slett.disabled = true;
        slettTilskudd(o.ekstern_id)
          .then((ny) => tegn(ny, t("ui.vaktadmin.slettet")))
          .catch((e) => { slett.disabled = false; feil(e); });
      });
      return el("article", { class: "pk-mal" },
        el("h3", { text: o.tittel }),
        el("p", { class: "muted", text: [o.part,
          o.synlig ? t("ui.vaktadmin.er_synlig") : t("ui.vaktadmin.er_utkast"),
          o.frist ? t("ui.vakt.frist").replace("{dato}",
            o.frist.split("-").reverse().join(".")) : null]
          .filter(Boolean).join(" · ") }),
        el("div", { class: "knapperad" }, endre, slett));
    });
    const ny = el("button", { type: "button", class: "knapp primar",
      text: t("ui.vaktadmin.ny") });
    ny.addEventListener("click", () => aapne({}));
    sett(boks,
      el("h2", { id: "vk-tittel", text: t("ui.vaktadmin.tittel") }),
      el("p", { text: t("ui.vaktadmin.tekst") }),
      el("ul", { class: "site-list" }, ...kilder),
      ...nokkelfelt,
      el("h3", { text: t("ui.vaktadmin.tilskudd")
        .replace("{n}", String(kort.length)) }),
      el("p", { class: "hjelpetekst", text: t("ui.vaktadmin.tilskudd_tekst") }),
      el("div", { class: "knapperad" }, ny),
      melding, skjemaplass,
      el("div", { class: "pk-maler" }, ...kort));
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentPlattformvakter().then((x) => tegn(x));
    })
    .catch(feil);
  return boks;
}

// KUNDENES TJENESTER (256). Velg et firma, kryss av hva det skal ha.
// Krysset lagres med en gang — ingen «Lagre»-knapp å glemme. Et firma
// uten egne kryss følger standardpakken.
export function firmatjenesteseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "ftj-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t("ui.plattform.feilet");
    meldLive(melding.textContent);
  };
  const navn = (n) => t(`ui.nav.${n}`);
  const liste = el("div", { class: "pk-maler" });
  const velger = el("select", { id: "ftj-firma", class: "felt-inp" });
  const tegnFirma = (firma, kvittering) => {
    const rader = firma.tjenester.map((s) => {
      const id = `ftj-${s.nokkel}`;
      const b = el("input", { type: "checkbox", id });
      b.checked = s.paa;
      const sett_ = (paa) => {
        b.disabled = true;
        settFirmatjeneste({ tenant: firma.tenant, nokkel: s.nokkel, paa })
          .then((d) => tegnFirma(d.firma, t("ui.firmatjeneste.lagret")))
          .catch((e) => { b.disabled = false; b.checked = s.paa; feil(e); });
      };
      b.addEventListener("change", () => sett_(b.checked));
      const tilbake = el("button", { type: "button", class: "knapp liten",
        text: t("ui.firmatjeneste.til_standard"),
        "aria-label": `${t("ui.firmatjeneste.til_standard")}: ${navn(s.nokkel)}` });
      tilbake.addEventListener("click", () => sett_(null));
      return el("div", { class: "pk-hode" },
        el("label", { class: "avkryssing", for: id }, b,
          el("span", { text: navn(s.nokkel) })),
        el("div", { class: "knapperad" },
          el("span", { class: `merke ${s.overstyrt ? "ukjent" : "tillat"}`,
            text: t(s.overstyrt ? "ui.firmatjeneste.eget_valg"
              : "ui.firmatjeneste.folger_standard") }),
          ...(s.overstyrt ? [tilbake] : [])));
    });
    sett(liste, ...rader);
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
  };
  const last = () => {
    if (!velger.value) { sett(liste); return; }
    hentTjenester(velger.value).then((d) => tegnFirma(d.firma)).catch(feil);
  };
  velger.addEventListener("change", last);
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentPlattformFirmaer().then((f) => {
        sett(velger,
          el("option", { value: "", text: t("ui.firmatjeneste.velg") }),
          ...f.firmaer.map((x) => el("option", { value: x.tenant,
            text: x.navn || x.tenant })));
        sett(boks,
          el("h2", { id: "ftj-tittel", text: t("ui.firmatjeneste.tittel") }),
          el("p", { text: t("ui.firmatjeneste.tekst") }),
          el("div", { class: "felt" },
            el("label", { for: "ftj-firma", text: t("ui.firmatjeneste.firma") }),
            velger),
          melding, liste);
        boks.hidden = false;
      });
    })
    .catch(feil);
  return boks;
}

// INNSTILLINGER (236). Eier 27/11: «gjøre de siste innstillingene som
// fortsatt ligger i koden mulig å endre i plattformadmin». Prøveperiodens
// lengde og hvilke bransjemaler en ny kunde kan velge sto i
// `firmaregistrering.py`; nå står de her. Malene selv er policyfiler — her
// velges bare hvilke som tilbys.
export function innstillingsseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "innst-tittel" });
  boks.hidden = true;
  const tegn = (d) => {
    const i = d.innstillinger;
    const melding = el("p", { class: "melding", role: "status" });
    const dogn = el("input", { id: "innst-dogn", type: "number",
      class: "felt-inp", min: "1", max: "365", inputmode: "numeric",
      value: String(i.prove_dogn), required: true });
    const bokser = (d.alle_bransjer || []).map((b) => {
      const boks = el("input", { type: "checkbox", id: `innst-b-${b}`,
        name: "bransjer", value: b });
      boks.checked = i.bransjer.includes(b);
      return el("label", { class: "avkryssing", for: `innst-b-${b}` },
        boks, el("span", { text: t(`ui.firmareg.bransje.${b}`) }));
    });
    // 246: REGISTRERINGEN PÅ FORSIDEN. Av = testperiode: de som alt er
    // kunder logger inn, men forsiden inviterer ingen nye.
    const aapen = el("input", { type: "checkbox", id: "innst-aapen",
      "aria-describedby": "innst-aapen-h" });
    aapen.checked = i.registrering_aapen === true;
    const knapp = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.innstillinger.lagre") });
    const skjema = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      el("div", { class: "felt" },
        el("label", { class: "avkryssing", for: "innst-aapen" }, aapen,
          el("span", { text: t("ui.innstillinger.aapen") })),
        el("p", { id: "innst-aapen-h", class: "hjelpetekst",
          text: t("ui.innstillinger.aapen_hjelp") })),
      el("div", { class: "felt" },
        el("label", { for: "innst-dogn", text: t("ui.innstillinger.dogn") }),
        dogn,
        el("p", { class: "hjelpetekst", text: t("ui.innstillinger.dogn_hjelp") })),
      el("fieldset", { class: "felt" },
        el("legend", { text: t("ui.innstillinger.bransjer") }),
        ...bokser,
        el("p", { class: "hjelpetekst",
          text: t("ui.innstillinger.bransjer_hjelp") })),
      el("div", { class: "knapperad" }, knapp), melding);
    skjema.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const n = Number(dogn.value);
      // SAMME REGLER SOM BASEN (236), sagt ved feltet før innsending.
      if (!Number.isInteger(n) || n < 1 || n > 365) {
        melding.textContent = t("ui.innstillinger.feil.dogn");
        dogn.setAttribute("aria-invalid", "true");
        dogn.focus(); return;
      }
      dogn.removeAttribute("aria-invalid");
      const valgte = bokser.map((l) => l.querySelector("input"))
        .filter((b) => b.checked).map((b) => b.value);
      if (!valgte.length) {
        melding.textContent = t("ui.innstillinger.feil.bransjer");
        bokser[0]?.querySelector("input").focus(); return;
      }
      knapp.disabled = true;
      settInnstillinger({ prove_dogn: n, bransjer: valgte,
                          registrering_aapen: aapen.checked })
        .then((x) => {
          tegn({ ...d, innstillinger: x.innstillinger });
          const m = boks.querySelector(".melding");
          m.textContent = t("ui.innstillinger.lagret");
          meldLive(m.textContent);
        })
        .catch((e) => {
          knapp.disabled = false;
          if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
          melding.textContent = t(e instanceof ApiFeil && e.status === 400
            ? "ui.innstillinger.feil.form" : "ui.plattform.feilet");
        });
    });
    // TEST AV E-POSTVARSLENE. Senderen kan stå med et gyldig oppsett og en
    // tom kø i ukevis — den eneste måten å vite at varslene kommer fram,
    // er å sende ett. Til eieren selv, gjennom samme kø som kundenes.
    const testMelding = el("p", { class: "melding", role: "status" });
    const test = el("button", { type: "button", class: "knapp",
      text: t("ui.innstillinger.test.knapp") });
    test.addEventListener("click", () => {
      test.disabled = true;
      sendTestvarsel()
        .then((x) => {
          testMelding.textContent = t(x.epost
            ? "ui.innstillinger.test.sendt" : "ui.innstillinger.test.kun_portal");
          meldLive(testMelding.textContent);
        })
        .catch((e) => {
          if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
          testMelding.textContent = t("ui.plattform.feilet");
        })
        .finally(() => { test.disabled = false; });
    });
    sett(boks,
      el("h2", { id: "innst-tittel", text: t("ui.innstillinger.tittel") }),
      el("p", { text: t("ui.innstillinger.tekst") }),
      skjema,
      el("h3", { text: t("ui.innstillinger.test.tittel") }),
      el("p", { text: t("ui.innstillinger.test.tekst") }),
      el("div", { class: "knapperad" }, test), testMelding);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentInnstillinger().then(tegn);
    })
    .catch((e) => { if (e instanceof UautorisertFeil) ctx.paaUautorisert?.(); });
  return boks;
}


// OM DISPONIT (234). Eier 27/11: «det må være et skjema for admin også slik
// at admin kan selv legge inn/redigere slike info … alt kan gjøres
// selvbetjent i dashboard både for admin og kunder.» Navnet, org.nr.,
// adressen, kontakten og vernetinget sto før i en fil i koden; nå står de
// her, og vilkårssidene og prøvebanneret leser dem. Samme dør som
// firmalisten: seksjonen finnes bare for plattformeieren.
export function leverandorseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "lev-tittel" });
  boks.hidden = true;
  const FELT = [
    ["navn", "ui.omdisponit.felt.navn", "text", true],
    ["orgnummer", "ui.omdisponit.felt.orgnummer", "text", false],
    ["adresse", "ui.omdisponit.felt.adresse", "text", false],
    ["kontakt_epost", "ui.omdisponit.felt.kontakt", "email", false],
    ["verneting", "ui.omdisponit.felt.verneting", "text", false],
  ];
  const tegn = (lev) => {
    const melding = el("p", { class: "melding", role: "status" });
    const inn = {};
    const rader = FELT.map(([navn, nokkel, type, paakrevd]) => {
      const id = `lev-${navn}`;
      inn[navn] = el("input", { id, type, class: "felt-inp",
        value: (lev && lev[navn]) || "", autocomplete: "off" });
      if (paakrevd) inn[navn].required = true;
      return el("div", { class: "felt" },
        el("label", { for: id, text: t(nokkel) }), inn[navn],
        ...(navn === "orgnummer" ? [el("p", { class: "hjelpetekst",
          text: t("ui.omdisponit.hjelp.orgnummer") })] : []));
    });
    const knapp = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.omdisponit.lagre") });
    const skjema = el("form", { class: "kv-skjema lev-skjema" }, ...rader,
      el("div", { class: "knapperad" }, knapp), melding);
    skjema.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const kropp = {};
      for (const [navn] of FELT) kropp[navn] = inn[navn].value.trim() || null;
      if (kropp.orgnummer) kropp.orgnummer = kropp.orgnummer.replace(/\s+/g, "");
      // SAMME REGLER SOM BASEN (234), sagt FØR innsending og ved feltet:
      // en 400 som bare sier «feilformet» gir henne ingenting å rette.
      if (kropp.orgnummer && !/^[0-9]{9}$/.test(kropp.orgnummer)) {
        melding.textContent = t("ui.omdisponit.feil.orgnummer");
        inn.orgnummer.focus(); return;
      }
      if (kropp.kontakt_epost
          && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(kropp.kontakt_epost)) {
        melding.textContent = t("ui.omdisponit.feil.kontakt");
        inn.kontakt_epost.focus(); return;
      }
      knapp.disabled = true;
      settLeverandor(kropp)
        .then((d) => {
          tegn(d.leverandor);
          const m = boks.querySelector(".melding");
          m.textContent = t("ui.omdisponit.lagret");
          meldLive(m.textContent);
        })
        .catch((e) => {
          knapp.disabled = false;
          if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
          melding.textContent = t(e instanceof ApiFeil && e.status === 400
            ? "ui.omdisponit.feil.form" : "ui.plattform.feilet");
        });
    });
    sett(boks,
      el("h2", { id: "lev-tittel", text: t("ui.omdisponit.tittel") }),
      el("p", { text: t(lev ? "ui.omdisponit.tekst"
        : "ui.omdisponit.tekst_tom") }),
      skjema);
    boks.hidden = false;
  };
  erPlattformeier()
    .then((d) => {
      if (!(d && d.eier === true)) return null;
      return hentLeverandor().then((x) => tegn(x.leverandor));
    })
    .catch((e) => { if (e instanceof UautorisertFeil) ctx.paaUautorisert?.(); });
  return boks;
}

// VILKÅR OG PERSONVERN (235). Eier: «alt må betjenes via dashboard …
// ikke gjennom koden». Per dokument: hva som gjelder nå (og hvor mange
// firmaer som har godtatt det), et utkast man redigerer, en forhåndsvisning
// som er NØYAKTIG den offentlige siden, og «Publiser». Publiseringen er
// enveis — en publisert versjon endres aldri, fordi firmaer har godtatt
// nettopp de ordene — så den bekreftes i to trinn, som oppsigelsen.
function dato(iso) {
  return iso ? iso.slice(0, 10).split("-").reverse().join(".") : "";
}

export function juridiskseksjon(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "jur-tittel" });
  boks.hidden = true;
  const melding = el("p", { class: "melding", role: "status" });
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    melding.textContent = t("ui.juridiskadmin.feil");
    meldLive(melding.textContent);
  };

  const dokKort = (d, felt) => {
    const g = d.gjeldende;
    const u = d.utkast;
    const id = `jur-${d.dok}`;
    const tekst = el("textarea", { id, class: "felt-inp jur-tekst", rows: "14",
      spellcheck: "true" });
    tekst.value = (u || g || {}).tekst || "";
    const status = el("p", { class: "muted", text: g
      ? t("ui.juridiskadmin.gjeldende").replace("{v}", String(g.versjon))
        .replace("{dato}", dato(g.publisert))
        .replace("{n}", String(g.samtykker))
      : t("ui.juridiskadmin.ikke_publisert") });
    const utkastinfo = el("p", { class: "muted", text: u
      ? t("ui.juridiskadmin.utkast").replace("{v}", String(u.versjon))
      : t("ui.juridiskadmin.ingen_utkast") });
    const forhand = el("div", { class: "jur-forhand", hidden: true });
    const lagre = el("button", { type: "button", class: "knapp",
      text: t("ui.juridiskadmin.lagre") });
    const vis = el("button", { type: "button", class: "knapp",
      text: t("ui.juridiskadmin.forhandsvis"), "aria-expanded": "false" });
    const publiser = el("button", { type: "button", class: "knapp primar",
      text: t("ui.juridiskadmin.publiser") });
    publiser.disabled = !u;
    const rad = el("div", { class: "knapperad" }, lagre, vis, publiser);

    lagre.addEventListener("click", () => {
      if (!tekst.value.trim()) { tekst.focus(); return; }
      lagre.disabled = true;
      lagreJuridiskUtkast(d.dok, tekst.value)
        .then(() => last(t("ui.juridiskadmin.lagret")))
        .catch(feil).finally(() => { lagre.disabled = false; });
    });
    vis.addEventListener("click", () => {
      const apen = forhand.hidden;
      forhand.hidden = !apen;
      vis.setAttribute("aria-expanded", String(apen));
      if (apen) {
        // Feltene fylles inn på serveren ved lesing; her vises navnene,
        // så eieren ser hvor de står.
        sett(forhand, ...tekstTilNoder(tekst.value));
      }
    });
    publiser.addEventListener("click", () => {
      // TO TRINN: «Publiser» bytter til en bekreftelse med «Avbryt» i fokus.
      const ja = el("button", { type: "button", class: "knapp primar",
        text: t("ui.juridiskadmin.publiser_ja") });
      const nei = el("button", { type: "button", class: "knapp",
        text: t("ui.juridiskadmin.avbryt") });
      const sporsmal = el("p", { class: "advarsel",
        text: t("ui.juridiskadmin.publiser_sporsmal") });
      nei.addEventListener("click", () => {
        sett(rad, lagre, vis, publiser); publiser.focus();
      });
      ja.addEventListener("click", () => {
        ja.disabled = true; nei.disabled = true;
        publiserJuridisk(d.dok)
          .then(() => last(t("ui.juridiskadmin.publisert")))
          .catch((e) => { ja.disabled = false; nei.disabled = false; feil(e); });
      });
      sett(rad, sporsmal, ja, nei);
      nei.focus();
    });
    return el("section", { class: "jur-dok", "aria-labelledby": `${id}-t` },
      el("h3", { id: `${id}-t` },
        t(`ui.juridisk.dok.${d.dok}`), " ",
        el("a", { href: `/${d.dok}`, target: "_blank", rel: "noopener",
          text: t("ui.juridiskadmin.se_siden") })),
      status, utkastinfo,
      el("div", { class: "felt jur-felt" },
        el("label", { for: id, text: t("ui.juridiskadmin.tekst") }), tekst,
        el("p", { class: "hjelpetekst", text: t("ui.juridiskadmin.felt")
          .replace("{felt}", felt.map((f) => `{{${f}}}`).join(", ")) })),
      rad, forhand);
  };

  const last = (kvittering) => hentJuridisk().then((d) => {
    sett(boks,
      el("h2", { id: "jur-tittel", text: t("ui.juridiskadmin.tittel") }),
      el("p", { text: t("ui.juridiskadmin.tekst_inn") }),
      ...(d.dokumenter || []).map((x) => dokKort(x, d.felt || [])),
      melding);
    boks.hidden = false;
    if (kvittering) { melding.textContent = kvittering; meldLive(kvittering); }
  });

  erPlattformeier()
    .then((d) => { if (d && d.eier === true) return last(); return null; })
    .catch(feil);
  return boks;
}

export function visAdmin(hoved, ctx = {}) {
  const telling = plattformTelling();
  const forvalter = kanForvaltePolicy(ctx);
  // Snarveiene nederst peker bare på ruter økten har. En ren plattformdriftsøkt
  // bærer ikke kundens tenant-lokale lesescopes, og lesefallbacken til `#/policy`
  // er heller ikke gratis: `policy:read` er sitt eget scope.
  const ruter = new Set(byggRuter(ctx).map((r) => r.nokkel));
  // Tenanttabellen er kontrollplan på tvers av kunder, og krever
  // plattformdrift. En tenantbundet ops-økt (`security:read`) ser bare sin
  // egen rad — ikke hver eneste andre kundes plan, moduler og neste steg.
  const plattformdrift = erPlattformdrift(ctx);
  // Radene kommer UTENFRA — fra en autentisert, server-autorisert vei — og
  // ligger ikke i klientpakken. `/ui/{sti}` og `/ui/locale/{sprak}` serveres
  // uten sesjonssjekk, så et tenantregister i bundelen (eller som
  // `site.tenant.*`-nøkler i locale-settet) ville vært nedlastbart anonymt
  // uansett hva denne scope-sjekken velger å rendre. Tom liste = vi vet ikke,
  // og da sier flaten det.
  const rader = Array.isArray(ctx.tenanter) ? ctx.tenanter : [];
  const tenanter = plattformdrift
    ? rader
    : rader.filter((rad) => rad.id === ctx.tenant || rad.navn === ctx.tenant);

  // MIN PROFIL (eiervedtak 1/9). Identiteten sto sentrert i topplinjen på
  // hver eneste side — e-post, en 64-tegns prinsipal-id, rollelisten og et
  // ruteantall, uten ledetekster. Eier: «masse unødvendig informasjon der
  // oppe, bør alt plasseres under admin/profil» og «det er rotete med
  // bid…». Den står her nå, som en definisjonsliste: hver verdi har en
  // ledetekst som sier hva den ER, i stedet for å være en streng man må
  // gjette på.
  //
  // Prinsipal-id-en er den som betyr noe for fire-øyne (`(issuer, sub)`,
  // ikke e-posten), så den står ubeskåret her — dette er stedet den hører
  // hjemme, der det er plass til å forklare den.
  const profilRader = [
    [t("ui.profil.epost"), ctx.epost],
    [t("ui.profil.bruker_id"), ctx.bruker_id],
    [t("ui.profil.roller"), Array.isArray(ctx.roller) && ctx.roller.length
      ? ctx.roller.map((r) => t(`ui.rolle.${r}`, r)).join(", ") : null],
    [t("ui.profil.tenant"), ctx.tenant],
    [t("ui.profil.ruter"), String(ruter.size)],
  ].filter(([, v]) => v);
  const profil = el("section", { class: "kort" },
    el("h2", { text: t("ui.profil.tittel") }),
    el("dl", { class: "kv-liste" },
      ...profilRader.flatMap(([n, v]) => [
        el("dt", { text: n }),
        el("dd", { class: "celle-tekst", text: v }),
      ])));

  // FANER, IKKE EN LANG SIDE (eier 27/11: «når man klikker plattform, siden
  // blir lang … disse bør organiseres som tabmeny»). Hver seksjon er et
  // direkte barn av `.kpi-kort-liste` med sin egen `h2`, og seksjonsfanene
  // (seksjonsfaner.js) gjør dem til faner — én om gangen, med piltaster.
  // Driftsbildet under (status, utrulling, moduler, tenanter, snarveier) er
  // samlet i ÉN fane; det var resten av den lange siden.
  //
  // Plattformeierens seksjoner tegner seg selv NÅR serveren har sagt at
  // kalleren er plattformeier. Til da er de `hidden`, og for alle andre
  // forblir de det for alltid — og en skjult seksjon er ingen fane.
  const drift = el("section", { "aria-labelledby": "admin-drift-t" },
    el("h2", { id: "admin-drift-t", class: "sr-only",
      text: t("ui.admin.drift_fane") }),
    el("div", { class: "site-grid site-grid-3" },
      el("section", { class: "kort site-hero-card" },
        el("p", { class: "site-eyebrow", text: t("ui.admin.status") }),
        el("h2", { text: t("ui.admin.status_tittel") }),
        el("p", { text: t("ui.admin.status_tekst") }),
        el("div", { class: "site-kpi-row" },
          el("div", { class: "site-kpi" },
            el("strong", { text: `${telling.iDrift}/${telling.totalt}` }),
            el("span", { text: t("ui.admin.kpi.i_drift") })),
          el("div", { class: "site-kpi" },
            el("strong", { text: String(telling.underArbeid) }),
            el("span", { text: t("ui.admin.kpi.under_arbeid") })),
          el("div", { class: "site-kpi" },
            el("strong", { text: String(tenanter.length) }),
            el("span", { text: t("ui.admin.kpi.tenanter") })))),
      el("section", { class: "kort" },
        el("p", { class: "site-eyebrow", text: t("ui.admin.utrulling") }),
        el("h2", { text: t("ui.admin.utrulling_tittel") }),
        el("ol", { class: "site-list site-list-ordered" },
          el("li", { text: t("ui.admin.utrulling.ci") }),
          el("li", { text: t("ui.admin.utrulling.staging") }),
          el("li", { text: t("ui.admin.utrulling.kanari") }),
          el("li", { text: t("ui.admin.utrulling.rollback") }))),
      el("section", { class: "kort" },
        el("p", { class: "site-eyebrow", text: t("ui.admin.tillit") }),
        el("h2", { text: t("ui.admin.tillit_tittel") }),
        el("ul", { class: "site-list" },
          el("li", { text: t("ui.admin.tillit.p1") }),
          el("li", { text: t("ui.admin.tillit.p2") }),
          el("li", { text: t("ui.admin.tillit.p3") })))),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.admin.kontrollplan") }),
          el("h2", { text: t("ui.admin.kontrollplan_tittel") }))),
      el("div", { class: "site-grid site-grid-3" },
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.admin.kontrollplan.release_tittel") }),
          el("p", { text: t("ui.admin.kontrollplan.release_tekst") })),
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.admin.kontrollplan.tenant_tittel") }),
          el("p", { text: t("ui.admin.kontrollplan.tenant_tekst") })),
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.admin.kontrollplan.port_tittel") }),
          el("p", { text: t("ui.admin.kontrollplan.port_tekst") })))),
    // Modulregisteret sto på den PUBLIKE forsiden, med badges og et
    // «0/45 i drift» som første tall en besøkende møtte. Statusen er ekte og
    // skal fortsatt være bindende — men den er et driftsbilde, ikke et
    // salgsargument, så den leses her, av dem som styrer utrullingen.
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("site.moduler") }),
          el("h2", { text: t("site.moduler_tittel") })),
        el("span", { class: "site-inline-note", text: t("site.moduler_note") })),
      el("div", { class: "site-card-grid" },
        MODULOVERSIKT.map((mod) => siteModuleKort(mod)))),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.admin.faser") }),
          el("h2", { text: t("ui.admin.faser_tittel") })),
        el("span", { class: "site-inline-note", text: t("ui.admin.faser_note") })),
      el("div", { class: "site-card-grid" },
        FASEOVERSIKT.map((fase) =>
          el("article", { class: "site-module-card" },
            el("div", { class: "site-module-head" },
              el("strong", { text: t(fase.navn_nokkel) }),
              siteFaseMerke(fase.status)),
            el("p", { text: t(fase.tekst_nokkel) }))))),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.admin.tenanter") }),
          el("h2", { text: plattformdrift
            ? t("ui.admin.tenanter_tittel")
            : t("ui.admin.tenanter_egen_tittel") })),
        plattformdrift
          ? null
          : el("span", { class: "site-inline-note",
            text: t("ui.admin.tenanter_egen_note") })),
      tenanter.length
        ? el("div", { class: "tablewrap" },
          el("table", {},
            el("caption", { class: "sr-only", text: plattformdrift
              ? t("ui.admin.tenanter_tittel")
              : t("ui.admin.tenanter_egen_tittel") }),
            el("thead", {},
              el("tr", {},
                el("th", { scope: "col", text: t("ui.admin.kol.tenant") }),
                el("th", { scope: "col", text: t("ui.admin.kol.plan") }),
                el("th", { scope: "col", text: t("ui.admin.kol.moduler") }),
                el("th", { scope: "col", text: t("ui.admin.kol.neste") }))),
            el("tbody", {},
              tenanter.map((tenant) =>
                el("tr", {},
                  // Verdiene er DATA fra den autentiserte veien, ikke
                  // locale-nøkler: kundenavn er ikke oversettelser, og en
                  // `t()` her ville vært en invitasjon til å legge dem
                  // tilbake i det offentlige locale-settet.
                  el("td", {}, el("strong", { text: tenant.navn || "" })),
                  // Unntaket er `plan`: den kommer som KODE fra et lukket
                  // vokabular, og etiketten er chrome. `neste` er fritekst per
                  // kunde og er allerede oversatt av serveren — den kan ikke
                  // ligge i det anonymt nedlastbare locale-settet.
                  el("td", { text: planEtikett(tenant.plan) }),
                  el("td", { text: Array.isArray(tenant.moduler)
                    ? tenant.moduler.map(modulmerke).join(", ") : "" }),
                  el("td", { text: tenant.neste || "" }))))))
        : el("p", { class: "muted", text: t("ui.admin.tenanter_ukjent") })),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.admin.handlinger") }),
          el("h2", { text: t("ui.admin.handlinger_tittel") }))),
      el("div", { class: "site-card-grid" },
        // Kundeadmin er en leseflate og ligger i basisrutene — snarveien dit
        // gjelder derfor alle. PolicyADMINISTRASJONEN krever forvaltning:
        // admin-flaten åpnes av `security:read`, og rollene `admin`/`sikkerhet`
        // har bare `policy:read`, så snarveien ville pekt på en flate ruteren
        // nekter dem, med mutasjonsknapper som uansett gir 403.
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.admin.handling.kundeadmin") }),
          el("p", { text: t("ui.admin.handling.kundeadmin_tekst") }),
          el("a", { class: "lenkeknapp", href: "#/kundeadmin",
            text: t("ui.admin.handling.ga_til") })),
        ...(forvalter ? [
          el("article", { class: "site-mini-card" },
            el("strong", { text: t("ui.admin.handling.policyadmin") }),
            el("p", { text: t("ui.admin.handling.policyadmin_tekst") }),
            el("a", { class: "lenkeknapp", href: "#/policyadmin",
              text: t("ui.admin.handling.ga_til") })),
        // Leserettighet skal fortsatt komme til policy — bare til
        // lesevisningen, ikke til aktiveringsflaten. Uten `policy:read` finnes
        // ingen av delene, og da er ingen snarvei riktigere enn en som 403-er.
        ] : ruter.has("policy") ? [
          el("article", { class: "site-mini-card" },
            el("strong", { text: t("ui.admin.handling.policy_lesing") }),
            el("p", { text: t("ui.admin.handling.policy_lesing_tekst") }),
            el("a", { class: "lenkeknapp", href: "#/policy",
              text: t("ui.admin.handling.ga_til") })),
        ] : []),
        ...(ruter.has("unntak") ? [
          el("article", { class: "site-mini-card" },
            el("strong", { text: t("ui.admin.handling.unntak") }),
            el("p", { text: t("ui.admin.handling.unntak_tekst") }),
            el("a", { class: "lenkeknapp", href: "#/unntak",
              text: t("ui.admin.handling.ga_til") })),
        ] : []))));

  sett(hoved,
    ...flateHode(t("ui.admin.tittel"), t("ui.admin.undertittel")),
    // FIRMAENE FØRST, PROFILEN SIST (eier 3/12: «brukervennlig dashboard»).
    // Panelet åpnet på «Min profil» — bruker-ID, tenant og et ruteantall
    // — som er det eieren trenger sjeldnest. Første fane er det hun kom
    // for: firmaene.
    el("div", { class: "kpi-kort-liste en-kolonne" },
      ...plattformseksjon(ctx),
      kontaktseksjon(ctx),
      innstillingsseksjon(ctx),
      pliktkatalogseksjon(ctx),
      oppstartseksjon(ctx),
      regelseksjon(ctx),
      tjenesteseksjon(ctx),
      firmatjenesteseksjon(ctx),
      kiseksjon(ctx),
      vaktseksjon(ctx),
      leverandorseksjon(ctx),
      juridiskseksjon(ctx),
      drift,
      profil));
}
