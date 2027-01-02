// MALER (287) — firmaets egne brev og avtaler, med felt som fylles ut.
//
// Eier 25/12: «Dokumentmaler — firmaets egne maler for brev og avtaler,
// med felt som fylles ut.» Hun limer inn brevet hun alltid skriver, setter
// {kunde} der navnet skal stå, og neste gang fyller hun bare ut feltene.
//
// TRE FANER (eier: «husk alltid bruke tabmeny i dashboard»):
//
// * «Fyll ut»  — velg en mal, fyll ut feltene, se brevet, kopier eller
//                skriv ut. Det er dette hun åpner siden for.
// * «Maler»    — malene, med «Endre» og «Arkiver».
// * «Ny mal»   — navn og tekst. Kan starte fra et eksempel.
//
// UTFYLLINGEN LAGRES IKKE og sendes ikke til tjeneren: navnet på kunden
// blir i nettleseren.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentBrevmaler, lagreBrevmal,
         arkiverBrevmal } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, utskriftslogo } from "./felles.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const iDag = () => {
  const d = new Date();
  return `${String(d.getDate()).padStart(2, "0")}.`
    + `${String(d.getMonth() + 1).padStart(2, "0")}.${d.getFullYear()}`;
};
const FELT = /\{([A-Za-zÆØÅæøå0-9][A-Za-zÆØÅæøå0-9 _-]{0,39})\}/g;
const norm = (navn) => navn.split(/\s+/).join(" ").toLowerCase();

export const EKSEMPLER = ["bekreftelse", "attest", "prisendring"];

// Teksten med feltene satt inn. Et felt hun ikke har fylt ut, blir
// STÅENDE i klammer — et tomt hull i et brev oppdages ikke, det gjør
// «{kunde}».
export function fyllUt(tekst, verdier) {
  return tekst.replace(FELT, (hele, navn) => {
    const v = verdier[norm(navn)];
    return v ? v : hele;
  });
}

// Feltene som ikke er fylt ut ennå.
export function mangler(felt, verdier) {
  return felt.filter((f) => !verdier[norm(f)]);
}

function utfylling(d, ctx, tilArk) {
  const aktive = (d.maler || []).filter((m) => !m.arkivert);
  if (!aktive.length) {
    return [el("p", { text: t("ui.brevmaler.ingen") })];
  }
  const velg = el("select", { id: "bm-velg", class: "felt-inp" },
    ...aktive.map((m) => el("option", { value: m.mal_id, text: m.navn })));
  const feltboks = el("div", { class: "kt-to" });
  const brev = el("pre", { class: "ut-brev bm-brev", tabindex: "0",
    "aria-label": t("ui.brevmaler.fyll.brev") });
  const status = el("p", { class: "muted", role: "status" });
  const kopier = el("button", { type: "button", class: "knapp primar",
    text: t("ui.brevmaler.fyll.kopier") });
  const skriv = el("button", { type: "button", class: "knapp",
    text: t("ui.brevmaler.fyll.skriv_ut") });
  let verdier = {};
  const mal = () => aktive.find((m) => m.mal_id === velg.value);
  const oppdater = () => {
    const m = mal();
    brev.textContent = fyllUt(m.tekst, verdier);
    const igjen = mangler(m.felt, verdier);
    status.textContent = igjen.length
      ? t("ui.brevmaler.fyll.mangler").replace("{felt}", igjen.join(", "))
      : "";
  };
  const byggFelt = () => {
    const m = mal();
    // {dato} og {firma} fylles av seg selv — og kan overskrives.
    verdier = { dato: iDag() };
    if (d.firma) verdier.firma = d.firma;
    sett(feltboks, ...m.felt.map((navn, i) => {
      const id = `bm-f-${i}`;
      const inp = el("input", { id, class: "felt-inp", autocomplete: "off",
        maxlength: "500", value: verdier[norm(navn)] || "" });
      inp.addEventListener("input", () => {
        verdier[norm(navn)] = inp.value;
        oppdater();
      });
      return el("div", { class: "felt" },
        el("label", { for: id, text: navn }), inp);
    }));
    oppdater();
  };
  velg.addEventListener("change", byggFelt);
  kopier.addEventListener("click", () => {
    const si = (nokkel) => {
      status.textContent = t(nokkel);
      meldLive(status.textContent);
    };
    const kladd = globalThis.navigator?.clipboard;
    if (!kladd?.writeText) return si("ui.brevmaler.fyll.kopier_feil");
    return kladd.writeText(brev.textContent)
      .then(() => si("ui.brevmaler.fyll.kopiert"))
      .catch(() => si("ui.brevmaler.fyll.kopier_feil"));
  });
  skriv.addEventListener("click", () => tilArk(mal().navn,
    brev.textContent));
  byggFelt();
  return [
    el("p", { class: "muted", text: t("ui.brevmaler.fyll.ingress") }),
    el("div", { class: "felt" },
      el("label", { for: "bm-velg", text: t("ui.brevmaler.fyll.velg") }),
      velg),
    feltboks, brev,
    el("div", { class: "knapperad" }, kopier, skriv), status];
}

// UTSKRIFTEN: brevet alene på arket (samme utskriftsregler som
// fristrapporten og beredskapslista).
export function visBrevark(hoved, tittel, tekst, tilbake) {
  const dok = globalThis.document;
  const skriv = el("button", { type: "button", class: "knapp primar",
    text: t("ui.brevmaler.ark.skriv") });
  skriv.addEventListener("click", () => globalThis.print?.());
  const til = el("button", { type: "button", class: "knapp",
    text: t("ui.brevmaler.ark.tilbake") });
  til.addEventListener("click", () => {
    dok?.body?.classList.remove("lf-skriver");
    tilbake();
  });
  dok?.body?.classList.add("lf-skriver");
  sett(hoved, el("section", { class: "kort lf-rapport",
    "aria-labelledby": "bm-ark-t" },
    utskriftslogo(),
    el("h2", { id: "bm-ark-t", class: "ikke-print", text: tittel }),
    el("div", { class: "knapperad ikke-print" }, skriv, til),
    el("pre", { class: "bm-ark", text: tekst })));
  skriv.focus();
}

function malskjema(ctx, mal, ferdig, avbryt) {
  const navn = el("input", { id: "bm-navn", class: "felt-inp",
    autocomplete: "off", maxlength: "120", required: "",
    value: mal?.navn || "", "aria-describedby": "bm-navn-h" });
  const tekst = el("textarea", { id: "bm-tekst", class: "felt-inp",
    rows: "14", maxlength: "20000", required: "",
    "aria-describedby": "bm-tekst-h" });
  tekst.value = mal?.tekst || "";
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t(mal ? "ui.brevmaler.ny.lagre_endring" : "ui.brevmaler.ny.lagre") });
  const rad = el("div", { class: "knapperad" }, knapp);
  if (mal) {
    const nei = el("button", { type: "button", class: "knapp",
      text: t("ui.brevmaler.ny.avbryt") });
    nei.addEventListener("click", avbryt);
    rad.append(nei);
  }
  // START FRA ET EKSEMPEL — bare for en ny mal, og aldri over noe hun
  // alt har skrevet.
  let eksempel = null;
  if (!mal) {
    const velg = el("select", { id: "bm-eks", class: "felt-inp" },
      el("option", { value: "", text: t("ui.brevmaler.eks.ingen") }),
      ...EKSEMPLER.map((k) => el("option", { value: k,
        text: t(`ui.brevmaler.eks.${k}.navn`) })));
    velg.addEventListener("change", () => {
      if (!velg.value) return;
      if (tekst.value.trim()) {
        melding.textContent = t("ui.brevmaler.eks.opptatt");
        meldLive(melding.textContent);
        velg.value = "";
        return;
      }
      navn.value = t(`ui.brevmaler.eks.${velg.value}.navn`);
      tekst.value = t(`ui.brevmaler.eks.${velg.value}.tekst`);
    });
    eksempel = el("div", { class: "felt" },
      el("label", { for: "bm-eks", text: t("ui.brevmaler.eks.velg") }), velg);
  }
  const f = el("form", { class: "kv-skjema lev-skjema kt-skjema",
    novalidate: "" },
  mal ? el("h3", { text: t("ui.brevmaler.ny.endrer")
    .replace("{navn}", mal.navn) }) : null,
  eksempel,
  el("div", { class: "felt" },
    el("label", { for: "bm-navn", text: t("ui.brevmaler.ny.navn") }), navn,
    el("p", { id: "bm-navn-h", class: "hjelpetekst",
      text: t("ui.brevmaler.ny.navn_hjelp") })),
  el("div", { class: "felt" },
    el("label", { for: "bm-tekst", text: t("ui.brevmaler.ny.tekst") }), tekst,
    el("p", { id: "bm-tekst-h", class: "hjelpetekst",
      text: t("ui.brevmaler.ny.tekst_hjelp") })),
  rad, melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const si = (nokkel, fokus) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      fokus?.focus();
    };
    if (!navn.value.trim()) return si("ui.brevmaler.feil.navn", navn);
    if (!tekst.value.trim()) return si("ui.brevmaler.feil.tekst", tekst);
    knapp.disabled = true;
    const k = { navn: navn.value.trim(), tekst: tekst.value };
    if (mal) k.mal_id = mal.mal_id;
    return lagreBrevmal(k)
      .then((svar) => ferdig(svar, t(mal ? "ui.brevmaler.ny.ok_endret"
        : "ui.brevmaler.ny.ok")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 400
          ? "ui.brevmaler.feil.skjema" : "ui.brevmaler.feil.generell");
        meldLive(melding.textContent);
      });
  });
  if (!kan(ctx, "bestilling:opprett")) {
    for (const x of f.querySelectorAll("input, button, textarea, select")) {
      x.disabled = true;
    }
  }
  return f;
}

export function visBrevmaler(hoved, ctx) {
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    const fane = [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel);
    fane?.click();
  };
  const tegn = (d, tekst, fane, endrer) => {
    const maler = d.maler || [];
    const feil = (e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      tegn(d, t("ui.brevmaler.feil.generell"), t("ui.brevmaler.fane.maler"));
    };
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `bm-${navn}-t` },
        el("h2", { id: `bm-${navn}-t`, text: tittel }), ...barn);
    const malkort = (m) => {
      const kort = el("article", { class: "kort vakt-treff" },
        el("h3", { text: m.navn }),
        el("p", { class: "muted", text: [
          m.felt.length ? t("ui.brevmaler.felt_linje")
            .replace("{felt}", m.felt.join(", "))
            : t("ui.brevmaler.ingen_felt"),
          t("ui.brevmaler.endret").replace("{dato}", dato(m.endret))]
          .join(" · ") }),
        m.arkivert ? el("p", {}, el("strong", { class: "merke ukjent",
          text: t("ui.brevmaler.arkivert") })) : null);
      if (kan(ctx, "bestilling:opprett")) {
        const rad = el("div", { class: "knapperad" });
        if (!m.arkivert) {
          const endre = el("button", { type: "button", class: "knapp liten",
            text: t("ui.brevmaler.endre"),
            "aria-label": `${t("ui.brevmaler.endre")}: ${m.navn}` });
          endre.addEventListener("click", () => tegn(d, "",
            t("ui.brevmaler.fane.ny"), m));
          rad.append(endre);
        }
        const ark = el("button", { type: "button", class: "knapp liten",
          text: t(m.arkivert ? "ui.brevmaler.hent_fram"
            : "ui.brevmaler.arkiver"),
          "aria-label": `${t(m.arkivert ? "ui.brevmaler.hent_fram"
            : "ui.brevmaler.arkiver")}: ${m.navn}` });
        ark.addEventListener("click", () => {
          ark.disabled = true;
          arkiverBrevmal(m.mal_id, !m.arkivert)
            .then((ny) => tegn(ny, t(m.arkivert ? "ui.brevmaler.hentet_fram"
              : "ui.brevmaler.arkivert_ok"), t("ui.brevmaler.fane.maler")))
            .catch(feil);
        });
        rad.append(ark);
        kort.append(rad);
      }
      return kort;
    };
    sett(liste,
      seksjon("fyll", t("ui.brevmaler.fane.fyll"),
        ...utfylling(d, ctx, (tittel, brevtekst) => visBrevark(hoved, tittel,
          brevtekst, () => tegn(d)))),
      seksjon("maler", t("ui.brevmaler.fane.maler"),
        maler.length ? el("div", { class: "vakt-liste" },
          ...maler.map(malkort))
          : el("p", { text: t("ui.brevmaler.ingen") })),
      seksjon("ny", t("ui.brevmaler.fane.ny"),
        el("p", { class: "muted", text: t("ui.brevmaler.ny.ingress") }),
        malskjema(ctx, endrer || null,
          (ny, ok) => tegn(ny, ok, t("ui.brevmaler.fane.fyll")),
          () => tegn(d, "", t("ui.brevmaler.fane.maler")))));
    sett(hoved,
      ...flateHode(t("ui.nav.brevmaler"), t("ui.brevmaler.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    // Uten maler er «Ny mal» det eneste hun kan gjøre her.
    const start = fane || (maler.length ? null : t("ui.brevmaler.fane.ny"));
    if (start) setTimeout(() => visFane(start), 0);
  };
  medStatus(hoved, ctx, () => hentBrevmaler(), (d) => tegn(d));
}
