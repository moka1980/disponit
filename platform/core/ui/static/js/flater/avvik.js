// AVVIK (274) — ansatte melder avvik og nestenulykker, lederen behandler.
//
// Eier 5/12: «Bygg ferdig hms og avviksmottak.»
//
// SIDEN ER NY, REGISTERET ER DET IKKE. Alt lagres i HMS- og
// avviksmottaket (M-53, migrasjon 127), med varslervernet og
// oppbevaringsreglene som bor der. Modulflaten «HMS» står urørt. Denne
// siden er den samme sannheten for to som aldri har sett et register:
//
// * DEN ANSATTE ser ett skjema: hva skjedde, hvor, når — og et kryss for
//   «meld anonymt». Hun ser ikke hva andre har meldt, og heller ikke
//   sine egne meldinger etterpå: en liste over «mine avvik» ville vært
//   en liste over hvem som meldte hva.
// * LEDEREN ser fanene «Åpne», «Meld avvik», «Behandlet» og «Oppsett»
//   (eier: «husk alltid bruke tabmeny i dashboard»). Et avvik lukkes
//   ved å skrive HVA SOM BLE GJORT — det finnes ingen annen vei.
//
// MOTTAKET MÅ SLÅS PÅ ÉN GANG, av lederen: hvor lenge avvik oppbevares
// er firmaets valg, og registeret tar ikke imot noe før det er gjort.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentJson, sendAvvik, settOppAvvik,
         registrerTiltak, settHmskrav } from "../api.js";
import { meldLive } from "../komponenter.js";
import { flateHode, medStatus, nokkeltall, tomListe, utskriftslogo }
  from "./felles.js";
import { leggIgjenRisikoforslag } from "./risiko.js";
import { harTjeneste } from "../sitekart.js";

const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);
export const dato = (iso) =>
  (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "");
const iDag = () => {
  const d = new Date();
  const to = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${to(d.getMonth() + 1)}-${to(d.getDate())}`;
};

// Rekkefølgen er den en ansatt leter i: det vanligste først.
export const TYPER = ["naerulykke", "personskade", "materiell", "sykdom",
  "psykososialt", "varsel"];
// Registeret krever en beskrivelse som er SKREVET (127: MIN_BESKRIVELSE).
export const MIN_TEKST = 16;
export const AAR = [3, 5, 10];
export const FRISTER = [7, 14, 30];

// Hvor mange dager avviket har ventet, og om fristen firmaet satte er ute.
export function ventetid(a, fristDogn, naa = iDag()) {
  const dager = Math.round((Date.parse(`${naa}T00:00:00Z`)
    - Date.parse(`${a.meldt_dato}T00:00:00Z`)) / 86400000);
  return { dager, over: Number.isFinite(fristDogn) && dager > fristDogn };
}

function felt(id, ledetekst, kontroll, hjelp) {
  if (hjelp) kontroll.setAttribute("aria-describedby", `${id}-h`);
  return el("div", { class: "felt" },
    el("label", { for: id, text: t(ledetekst) }), kontroll,
    hjelp ? el("p", { id: `${id}-h`, class: "hjelpetekst", text: t(hjelp) })
      : null);
}

// MELDESKJEMAET. Tre ting må fylles ut. Typen velges med ett trykk.
function meldeskjema(ctx, ferdig, feil) {
  let valgt = null;
  const typer = el("div", { class: "av-hurtig", role: "group",
    "aria-label": t("ui.avvik.type") });
  const knapper = TYPER.map((n) => {
    const k = el("button", { type: "button", class: "knapp liten",
      "aria-pressed": "false", text: t(`ui.avvik.type.${n}`) });
    k.addEventListener("click", () => {
      valgt = n;
      for (const x of knapper) {
        x.setAttribute("aria-pressed", String(x === k));
        x.classList.toggle("primar", x === k);
      }
      hva.focus();
    });
    typer.append(k);
    return k;
  });
  const hva = el("textarea", { id: "avv-hva", class: "felt-inp", rows: "4",
    required: "", maxlength: "4000" });
  const hvor = el("input", { id: "avv-hvor", class: "felt-inp",
    required: "", maxlength: "200", autocomplete: "off" });
  const naar = el("input", { id: "avv-naar", class: "felt-inp", type: "date",
    required: "", value: iDag(), max: iDag() });
  const anonym = el("input", { id: "avv-anonym", type: "checkbox" });
  const navn = el("input", { id: "avv-navn", class: "felt-inp",
    maxlength: "200", autocomplete: "name",
    value: ctx.navn || ctx.epost || "" });
  const navnfelt = felt("avv-navn", "ui.avvik.navn", navn,
    "ui.avvik.navn_hjelp");
  anonym.addEventListener("change", () => { navnfelt.hidden = anonym.checked; });
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.avvik.send") });
  const f = el("form", { class: "kv-skjema lev-skjema av-skjema",
    novalidate: "" },
    el("p", { class: "muted", text: t("ui.avvik.meld_ingress") }),
    el("p", { class: "felt-navn", text: t("ui.avvik.type") }), typer,
    felt("avv-hva", "ui.avvik.hva", hva, "ui.avvik.hva_hjelp"),
    felt("avv-hvor", "ui.avvik.hvor", hvor, "ui.avvik.hvor_hjelp"),
    felt("avv-naar", "ui.avvik.naar", naar),
    el("div", { class: "felt" },
      el("label", { class: "avkryssing", for: "avv-anonym" }, anonym, " ",
        el("span", { text: t("ui.avvik.anonym") })),
      el("p", { class: "hjelpetekst", text: t("ui.avvik.anonym_hjelp") })),
    navnfelt,
    el("div", { class: "knapperad" }, knapp), melding);
  const si = (nokkel, node) => {
    melding.textContent = t(nokkel);
    meldLive(melding.textContent);
    node?.focus();
  };
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (knapp.disabled) return;
    if (!valgt) return si("ui.avvik.feil.type", knapper[0]);
    if (hva.value.trim().length < MIN_TEKST) return si("ui.avvik.feil.hva", hva);
    if (!hvor.value.trim()) return si("ui.avvik.feil.hvor", hvor);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(naar.value) || naar.value > iDag()) {
      return si("ui.avvik.feil.naar", naar);
    }
    if (!anonym.checked && !navn.value.trim()) {
      return si("ui.avvik.feil.navn", navn);
    }
    const kropp = { avvikstype: valgt, beskrivelse: hva.value.trim(),
      sted: hvor.value.trim(), hendelsesdato: naar.value,
      anonym: anonym.checked };
    // ANONYMT: navnet sendes ikke. Ikke tomt — ikke sendt.
    if (!anonym.checked) kropp.melder_navn = navn.value.trim();
    knapp.disabled = true;
    return sendAvvik(kropp).then(() => ferdig(anonym.checked))
      .catch((e) => { knapp.disabled = false; feil(e, melding); });
  });
  return f;
}

// «SLÅ PÅ»: to valg med standardsvar, ett trykk.
function oppsettskjema(ferdig, feil) {
  const velg = (id, verdier, standard, nokkel) => {
    const s = el("select", { id, class: "felt-inp" });
    for (const v of verdier) {
      s.append(el("option", { value: String(v),
        text: t(nokkel).replace("{n}", String(v)) }));
    }
    s.value = String(standard);
    return s;
  };
  const aar = velg("avv-aar", AAR, 5, "ui.avvik.aar_valg");
  const frist = velg("avv-frist", FRISTER, 14, "ui.avvik.frist_valg");
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.avvik.slaa_paa") });
  const f = el("form", { class: "kv-skjema lev-skjema av-skjema",
    novalidate: "" },
    el("p", { class: "muted", text: t("ui.avvik.oppsett_ingress") }),
    felt("avv-aar", "ui.avvik.aar", aar, "ui.avvik.aar_hjelp"),
    felt("avv-frist", "ui.avvik.frist", frist, "ui.avvik.frist_hjelp"),
    el("div", { class: "knapperad" }, knapp), melding);
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (knapp.disabled) return;
    knapp.disabled = true;
    settOppAvvik({ oppbevaring_aar: Number(aar.value),
      tiltaksfrist_dogn: Number(frist.value) }).then(() => ferdig())
      .catch((e) => { knapp.disabled = false; feil(e, melding); });
  });
  return f;
}

function avvikskort(a, ctx, sammendrag, handling) {
  const apen = a.status === "apen";
  const v = ventetid(a, sammendrag.tiltaksfrist_dogn);
  const hvem = a.melderform === "anonym" ? t("ui.avvik.anonymt")
    : t("ui.avvik.meldt_av").replace("{hvem}",
      a.melder_navn || t("ui.avvik.uten_navn"));
  const merke = !apen ? ["tillat", "behandlet"]
    : v.over ? ["stopp", "over_frist"] : ["unntak", "venter"];
  const kort = el("article", { class: "kort vakt-treff" },
    el("h3", { text: t(`ui.avvik.type.${a.avvikstype}`) }),
    el("p", { class: "muted", text: [a.sted,
      t("ui.avvik.skjedde").replace("{dato}", dato(a.hendelsesdato)),
      hvem].join(" · ") }),
    el("p", { text: a.beskrivelse }),
    el("p", {}, el("strong", { class: `merke ${merke[0]}`,
      text: t(`ui.avvik.merke.${merke[1]}`) }), " ",
    el("span", { class: "muted", text: !apen
      ? t("ui.avvik.t.behandlet")
      : t(v.dager === 0 ? "ui.avvik.t.i_dag" : v.dager === 1
        ? "ui.avvik.t.i_gaar" : "ui.avvik.t.ventet")
        .replace("{n}", String(v.dager)) })));

  // HVA SOM BLE GJORT hentes når hun ber om det: de fleste kort leses
  // uten, og lista skal ikke koste ett kall per avvik.
  const under = el("div", { class: "av-under" });
  const rad = el("div", { class: "knapperad" });
  if (a.antall_tiltak > 0) {
    const vis = el("button", { type: "button", class: "knapp liten",
      text: t("ui.avvik.vis_tiltak").replace("{n}", String(a.antall_tiltak)),
      "aria-expanded": "false" });
    vis.addEventListener("click", () => {
      if (vis.getAttribute("aria-expanded") === "true") {
        vis.setAttribute("aria-expanded", "false");
        sett(under);
        return;
      }
      vis.disabled = true;
      hentJson(`/v1/hms/avvik/${encodeURIComponent(a.avvik_id)}/tiltak`)
        .then((d) => {
          vis.setAttribute("aria-expanded", "true");
          sett(under, el("ul", { class: "avv-tiltak" },
            ...(d.tiltak || []).map((x) => el("li", {},
              el("strong", { text: dato(x.utfort_dato) }), " — ",
              x.beskrivelse))));
        })
        .catch(() => meldLive(t("ui.avvik.feil.generell")))
        .finally(() => { vis.disabled = false; });
    });
    rad.append(vis);
  }
  if (apen && kan(ctx, "bestilling:opprett")) {
    const skriv = el("button", { type: "button", class: "knapp liten primar",
      text: t("ui.avvik.skriv_tiltak"),
      "aria-label": `${t("ui.avvik.skriv_tiltak")}: ${
        t(`ui.avvik.type.${a.avvikstype}`)}, ${a.sted}` });
    skriv.addEventListener("click", () => {
      const id = `avv-t-${a.avvik_id}`;
      const hva = el("textarea", { id, class: "felt-inp", rows: "3",
        required: "", maxlength: "4000" });
      const naar = el("input", { id: `${id}-d`, class: "felt-inp",
        type: "date", required: "", value: iDag(), max: iDag() });
      const ferdig = el("input", { id: `${id}-f`, type: "checkbox",
        checked: "" });
      ferdig.checked = true;
      const ok = el("button", { type: "submit", class: "knapp liten primar",
        text: t("ui.avvik.lagre") });
      const avbryt = el("button", { type: "button", class: "knapp liten",
        text: t("ui.avvik.avbryt") });
      avbryt.addEventListener("click", () => { sett(under); rad.hidden = false; });
      const f = el("form", { class: "kv-skjema av-inline", novalidate: "" },
        felt(id, "ui.avvik.tiltak_hva", hva, "ui.avvik.tiltak_hjelp"),
        felt(`${id}-d`, "ui.avvik.tiltak_naar", naar),
        el("div", { class: "felt" },
          el("label", { class: "avkryssing", for: `${id}-f` }, ferdig, " ",
            el("span", { text: t("ui.avvik.tiltak_ferdig") }))),
        el("div", { class: "knapperad" }, ok, avbryt));
      f.addEventListener("submit", (ev) => {
        ev.preventDefault();
        if (hva.value.trim().length < MIN_TEKST) {
          meldLive(t("ui.avvik.feil.tiltak"));
          hva.setCustomValidity(t("ui.avvik.feil.tiltak"));
          hva.reportValidity?.();
          hva.focus();
          return;
        }
        ok.disabled = true;
        handling(registrerTiltak(a.avvik_id, { beskrivelse: hva.value.trim(),
          lukker: ferdig.checked, utfort_dato: naar.value }),
        t(ferdig.checked ? "ui.avvik.er_behandlet" : "ui.avvik.er_lagret"));
      });
      hva.addEventListener("input", () => hva.setCustomValidity(""));
      rad.hidden = true;
      sett(under, f);
      hva.focus();
    });
    rad.append(skriv);
  }
  // AVVIKET VAR ÉN HENDELSE; FAREN ER DER FORTSATT. Ett trykk tar stedet
  // og beskrivelsen med til «Ny risiko», der hun velger sannsynlighet og
  // konsekvens selv. Er avviket anonymt eller et varsel om kritikkverdige
  // forhold, følger bare stedet med: risikovurderingen leses av alle
  // ansatte, og meldingens ord kan peke på den som skrev dem.
  if (kan(ctx, "bestilling:opprett") && harTjeneste(ctx, "risiko")) {
    const til = el("button", { type: "button", class: "knapp liten",
      text: t("ui.avvik.til_risiko"),
      "aria-label": `${t("ui.avvik.til_risiko")}: ${
        t(`ui.avvik.type.${a.avvikstype}`)}, ${a.sted}` });
    til.addEventListener("click", () => {
      const vernet = a.melderform === "anonym" || a.avvikstype === "varsel";
      leggIgjenRisikoforslag({ omrade: a.sted || "",
        fare: vernet ? "" : (a.beskrivelse || "") });
      window.location.hash = "#/risiko";
    });
    rad.append(til);
  }
  if (rad.children.length) kort.append(rad);
  kort.append(under);
  return kort;
}

// Fristen kan endres etterpå. Oppbevaringstiden kan ikke: reglene som
// bærer den er frosset i registeret, og siden sier det.
function oppsettfane(sammendrag, handling) {
  const frist = el("select", { id: "avv-frist2", class: "felt-inp" });
  const verdier = [...new Set([...FRISTER, sammendrag.tiltaksfrist_dogn])]
    .filter(Number.isFinite).sort((a, b) => a - b);
  for (const v of verdier) {
    frist.append(el("option", { value: String(v),
      text: t("ui.avvik.frist_valg").replace("{n}", String(v)) }));
  }
  frist.value = String(sammendrag.tiltaksfrist_dogn);
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.avvik.lagre") });
  const f = el("form", { class: "kv-skjema lev-skjema av-skjema",
    novalidate: "" },
    el("p", { text: t("ui.avvik.oppbevares").replace("{n}",
      String(Math.round(sammendrag.oppbevaring_maks_dogn / 365))) }),
    el("p", { class: "muted", text: t("ui.avvik.oppbevares_hjelp") }),
    felt("avv-frist2", "ui.avvik.frist", frist, "ui.avvik.frist_hjelp"),
    el("div", { class: "knapperad" }, knapp));
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (knapp.disabled) return;
    knapp.disabled = true;
    // ALLE FIRE GRENSENE sendes: registeret lagrer hele settet, og en
    // grense som ikke kom med, ville blitt overskrevet.
    handling(settHmskrav({
      oppbevaring_maks_dogn: sammendrag.oppbevaring_maks_dogn,
      oppbevaringsvarsel_dogn: sammendrag.oppbevaringsvarsel_dogn,
      tiltaksfrist_dogn: Number(frist.value),
      regelvarsel_dogn: sammendrag.regelvarsel_dogn }),
    t("ui.avvik.frist_lagret"), t("ui.avvik.fane.oppsett"));
  });
  return f;
}

// UTSKRIFTEN (eier 5/12: «slik at avvikene kan skrives ut også»). Alle
// avvikene med det som ble gjort, som ETT dokument — til tilsynet,
// verneombudet eller permen. «Skriv ut» bruker nettleserens egen
// utskrift, der «lagre som PDF» alltid finnes (samme form som
// fristrapporten, og samme utskriftsregler: `lf-skriver`/`lf-rapport`).
//
// Tiltakene hentes her, ett kall per avvik som har noen: dokumentet skal
// være helt, og det lages bare når noen ber om det.
export function visAvviksrapport(hoved, d, tilbake, firma) {
  const dok = globalThis.document;
  const alle = d.avvik || [];
  const lukk = () => {
    dok?.body?.classList.remove("lf-skriver");
    tilbake();
  };
  sett(hoved, el("p", { class: "muted", role: "status",
    text: t("ui.avvik.rapport.henter") }));
  return Promise.all(alle.map((a) => (a.antall_tiltak > 0
    ? hentJson(`/v1/hms/avvik/${encodeURIComponent(a.avvik_id)}/tiltak`)
      .then((x) => x.tiltak || [])
    : Promise.resolve([])))).then((tiltak) => {
    const apne = alle.filter((a) => a.status === "apen").length;
    const skriv = el("button", { type: "button", class: "knapp primar",
      text: t("ui.avvik.rapport.skriv") });
    skriv.addEventListener("click", () => globalThis.print?.());
    const til = el("button", { type: "button", class: "knapp",
      text: t("ui.avvik.rapport.tilbake") });
    til.addEventListener("click", lukk);
    const post = (a, i) => el("article", { class: "avv-post" },
      el("h3", { text: `${t(`ui.avvik.type.${a.avvikstype}`)} — ${a.sted}` }),
      el("p", { class: "muted", text: [
        t("ui.avvik.skjedde").replace("{dato}", dato(a.hendelsesdato)),
        t("ui.avvik.rapport.meldt").replace("{dato}", dato(a.meldt_dato)),
        a.melderform === "anonym" ? t("ui.avvik.anonymt")
          : t("ui.avvik.meldt_av").replace("{hvem}",
            a.melder_navn || t("ui.avvik.uten_navn")),
        // Tilstanden står som ORD, ikke som farge (WCAG 1.4.1).
        t(`ui.avvik.rapport.status.${a.status === "apen" ? "apen"
          : "behandlet"}`)].join(" · ") }),
      el("p", { text: a.beskrivelse }),
      tiltak[i].length
        ? el("div", {},
          el("p", {}, el("strong", { text: t("ui.avvik.rapport.tiltak") })),
          el("ul", { class: "avv-tiltak" }, ...tiltak[i].map((x) =>
            el("li", {}, el("strong", { text: dato(x.utfort_dato) }),
              " — ", x.beskrivelse))))
        : el("p", { class: "muted",
          text: t("ui.avvik.rapport.ingen_tiltak") }));
    sett(hoved, el("section", { class: "kort lf-rapport",
      "aria-labelledby": "avv-rapport-t" },
      utskriftslogo(),
      el("h2", { id: "avv-rapport-t", text: t("ui.avvik.rapport.tittel") }),
      // HVEM dokumentet gjelder: et ark uten firmanavn er ikke et bevis.
      firma && firma.navn ? el("p", { class: "avv-firma", text: [firma.navn,
        firma.orgnummer ? `${t("ui.lovfrister.orgnr")} ${firma.orgnummer}`
          : null].filter(Boolean).join(" · ") }) : null,
      el("p", { class: "muted", text: t("ui.avvik.rapport.ingress")
        .replace("{n}", String(alle.length)).replace("{apne}", String(apne))
        .replace("{behandlet}", String(alle.length - apne))
        .replace("{dato}", dato(iDag())) }),
      el("div", { class: "knapperad ikke-print" }, skriv, til),
      ...alle.map(post)));
    dok?.body?.classList.add("lf-skriver");
    skriv.focus();
  }).catch(() => {
    meldLive(t("ui.avvik.feil.generell"));
    lukk();
  });
}

export function visAvvik(hoved, ctx) {
  const leder = kan(ctx, "security:read");
  const kvittering = el("p", { class: "muted", role: "status" });
  const liste = el("div", { class: "kpi-kort-liste en-kolonne" });
  const visFane = (tittel) => {
    [...hoved.querySelectorAll('.seksjonsfaner [role="tab"]')]
      .find((f) => f.textContent.trim() === tittel)?.click();
  };
  // Lederen leser registeret; den ansatte får bare vite om mottaket er på.
  const hent = () => Promise.all([hentJson("/v1/avvik"),
    leder ? hentJson("/v1/hms") : Promise.resolve(null)]);

  const tegn = ([status, d], tekst, fane) => {
    const feil = (e, melding) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      const tekstfeil = t(e instanceof ApiFeil && e.status === 400
        ? "ui.avvik.feil.avvist" : "ui.avvik.feil.generell");
      (melding || kvittering).textContent = tekstfeil;
      meldLive(tekstfeil);
      if (!melding) hent().then((ny) => tegn(ny, tekstfeil)).catch(() => {});
    };
    const handling = (lofte, ok, tilFane) => lofte.then(hent)
      .then((ny) => tegn(ny, ok, tilFane)).catch((e) => feil(e));
    const seksjon = (navn, tittel, ...barn) =>
      el("section", { class: "kort", "aria-labelledby": `avv-${navn}-t` },
        el("h2", { id: `avv-${navn}-t`, text: tittel }), ...barn);
    const meldt = (anonym) => hent().then((ny) => tegn(ny,
      t(anonym ? "ui.avvik.er_meldt_anonymt" : "ui.avvik.er_meldt"),
      leder ? t("ui.avvik.fane.apne") : null)).catch((e) => feil(e));
    const kanMelde = kan(ctx, "avvik:meld");
    const meld = () => (kanMelde ? meldeskjema(ctx, meldt, feil)
      : el("p", { text: t("ui.avvik.kan_ikke_melde") }));

    if (!status.klar) {
      // IKKE SLÅTT PÅ. Lederen får knappen; den ansatte får vite hvem
      // som har den.
      sett(liste, seksjon("oppsett", t("ui.avvik.slaa_paa_tittel"),
        kan(ctx, "bestilling:opprett")
          ? oppsettskjema(() => hent().then((ny) => tegn(ny,
            t("ui.avvik.er_slaatt_paa"), t("ui.avvik.fane.meld")))
            .catch((e) => feil(e)), feil)
          : el("p", { text: t("ui.avvik.ikke_paa") })));
    } else if (!leder) {
      sett(liste, seksjon("meld", t("ui.avvik.fane.meld"), meld(),
        el("p", { class: "muted", text: t("ui.avvik.hvem_ser") })));
    } else {
      const alle = d.avvik || [];
      const apne = alle.filter((a) => a.status === "apen");
      const ferdige = alle.filter((a) => a.status !== "apen");
      const over = apne.filter((a) =>
        ventetid(a, d.sammendrag.tiltaksfrist_dogn).over).length;
      const kort = (a) => avvikskort(a, ctx, d.sammendrag, handling);
      // Ett dokument med alle avvikene — åpne og behandlede.
      const skrivUt = () => {
        const k = el("button", { type: "button", class: "knapp liten",
          text: t("ui.avvik.skriv_ut") });
        k.addEventListener("click", () => visAvviksrapport(hoved, d,
          // Uten et registrert firmanavn står navnet firmaet har i
          // Disponit — det samme som står øverst på siden.
          () => tegn([status, d]),
          status.firma || (ctx.tenant ? { navn: ctx.tenant } : null)));
        return el("div", { class: "knapperad" }, k);
      };
      sett(liste,
        seksjon("apne", t("ui.avvik.fane.apne"),
          apne.length ? nokkeltall([
            { tall: apne.length, tekst: t("ui.kpi.venter") },
            { tall: over, tekst: t("ui.kpi.over_fristen"),
              tone: over ? "stopp" : "" }]) : null,
          apne.length ? el("p", { class: "muted sr-only", text: [
            t(apne.length === 1 ? "ui.avvik.antall_en" : "ui.avvik.antall")
              .replace("{n}", String(apne.length)),
            over ? t("ui.avvik.antall_over").replace("{n}", String(over))
              .replace("{frist}", String(d.sammendrag.tiltaksfrist_dogn))
              : null].filter(Boolean).join(" ") }) : null,
          apne.length ? el("div", { class: "vakt-liste" }, ...apne.map(kort))
            : tomListe(t("ui.avvik.ingen_apne"), "avvik",
              t("ui.avvik.fane.meld")),
          alle.length ? skrivUt() : null),
        seksjon("meld", t("ui.avvik.fane.meld"), meld()),
        seksjon("behandlet", t("ui.avvik.fane.behandlet"),
          ferdige.length
            ? el("div", { class: "vakt-liste" }, ...ferdige.map(kort))
            : el("p", { text: t("ui.avvik.ingen_behandlet") }),
          alle.length ? skrivUt() : null),
        seksjon("oppsett", t("ui.avvik.fane.oppsett"),
          kan(ctx, "bestilling:opprett")
            ? oppsettfane(d.sammendrag, handling)
            : el("p", { text: t("ui.avvik.oppbevares").replace("{n}",
              String(Math.round(d.sammendrag.oppbevaring_maks_dogn / 365))) })));
    }
    sett(hoved,
      ...flateHode(t("ui.nav.avvik"), t("ui.avvik.undertittel")),
      kvittering, liste);
    kvittering.textContent = tekst || "";
    if (tekst) meldLive(tekst);
    if (fane) setTimeout(() => visFane(fane), 0);
  };
  medStatus(hoved, ctx, hent, (svar) => tegn(svar));
}
