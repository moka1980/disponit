import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { flateHode } from "./felles.js";
import { KUNDEROLLER, modulerFraIder, tenantTelling } from "../plattformdata.js";
import { hentFirmaidentitet, hentGodkjenningsregel, settFirmaidentitet,
         settGodkjenningsregel, lastOppFirmalogo,
         slettFirmalogo } from "../api.js";
import { ApiFeil, UautorisertFeil, loggUt, opprettInvitasjon,
         hentInvitasjoner, siOppAbonnement, hentEksport,
         hentFirmaKi, settFirmaKi,
         nyIdempotensnokkel } from "../api.js";
import { meldLive } from "../komponenter.js";
import { byggRuter, harRenMeny, kanForvaltePolicy } from "../sitekart.js";
import { siteModuleKort, siteStatusMerke } from "../sitekomponenter.js";

// Snarveiene er ett kort per rute økten har — aldri én lenke mer. Rekkefølgen
// er fast, så kortene ikke bytter plass når et scope mangler.
const SNARVEIER = [
  { nokkel: "oversikt", tittel: "ui.kundeadmin.handling.oversikt",
    tekst: "ui.kundeadmin.handling.oversikt_tekst" },
  { nokkel: "unntak", tittel: "ui.kundeadmin.handling.unntak",
    tekst: "ui.kundeadmin.handling.unntak_tekst" },
  { nokkel: "policy", tittel: "ui.kundeadmin.handling.policy",
    tekst: "ui.kundeadmin.handling.policy_tekst" },
];

function snarveier(ruter) {
  const kort = SNARVEIER.filter((s) => ruter.has(s.nokkel)).map((s) =>
    el("article", { class: "site-mini-card" },
      el("strong", { text: t(s.tittel) }),
      el("p", { text: t(s.tekst) }),
      el("a", { class: "lenkeknapp", href: `#/${s.nokkel}`,
        text: t("ui.kundeadmin.handling.ga_til") })));
  // En rolle uten leserettigheter i det hele tatt skal se det, ikke en tom rad.
  return kort.length
    ? kort
    : [el("p", { class: "muted", text: t("ui.kundeadmin.handling_ingen") })];
}

// Policykortet har TRE tilstander, ikke to. Den tredje er den som manglet:
// `godkjenner` kan hverken forvalte eller lese policy, og fikk likevel tilbudt
// lesevisningen. Da er det ærligere å forklare at rollen ikke har innsynet enn
// å lenke til noe som svarer 403.
function policykort(forvalter, ruter) {
  if (forvalter) {
    return el("article", { class: "kort" },
      el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.policy") }),
      el("h2", { text: t("ui.kundeadmin.policy_tittel") }),
      el("p", { text: t("ui.kundeadmin.policy_tekst") }),
      el("a", { class: "knapp primar", href: "#/policyadmin",
        text: t("ui.kundeadmin.policy_handling") }));
  }
  if (ruter.has("policy")) {
    return el("article", { class: "kort" },
      el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.policy") }),
      el("h2", { text: t("ui.kundeadmin.policy_lesing_tittel") }),
      el("p", { text: t("ui.kundeadmin.policy_lesing_tekst") }),
      el("a", { class: "knapp primar", href: "#/policy",
        text: t("ui.kundeadmin.policy_lesing_handling") }));
  }
  return el("article", { class: "kort" },
    el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.policy") }),
    el("h2", { text: t("ui.kundeadmin.policy_ingen_tittel") }),
    el("p", { text: t("ui.kundeadmin.policy_ingen_tekst") }));
}

// Rollene en admin kan gi bort. KUNDEROLLER er husets guide over
// KUNDEROLLER (leser/godkjenner/policyforvalter); `admin` står bevisst
// utenfor den — den er ikke en rolle guiden forklarer — men et firma må
// kunne ha mer enn én administrator, og grunnleggeren kan slutte. Derfor
// tilbys den her, eksplisitt og sist.
export const INVITERBARE = [...KUNDEROLLER.map((r) => r.id), "admin"];
// ROLLENE ET FIRMA MED DEN ENKLE MENYEN HAR BRUK FOR (eier 3/12: gjøre
// ferdig det som er bygget). «Godkjenner» og «policyforvalter» handler om
// unntak og policy — sider disse firmaene ikke har. Å tilby dem i
// invitasjonen, med en forklaring om «policyaktivering», var å be kunden
// velge mellom ord hun aldri møter igjen.
export const FIRMAROLLER = ["leser", "regnskapsforer", "admin"];

function invitasjonsdel(ctx) {
  const scopes = new Set(ctx.scopes || []);
  const kanInvitere = scopes.has("firma:inviter");
  const kanSe = scopes.has("security:read");
  if (!kanInvitere && !kanSe) return el("div", { hidden: true });

  const boks = el("div", { class: "kv-underdel" });
  // Idempotensnøkkelen lever i lukkingen, ikke i kallet: den skal overleve
  // et nytt klikk etter et tapt svar, og bare da.
  let idem = null;
  let idemFor = null;
  const melding = el("p", { class: "melding", role: "status" });
  const lenkeboks = el("div", {});
  const liste = el("div", {});

  const tegnListe = async () => {
    if (!kanSe) return;
    try {
      const d = await hentInvitasjoner();
      const inv = d.invitasjoner || [];
      sett(liste,
        el("h3", { text: t("ui.kundeadmin.invitasjoner") }),
        inv.length
          // ROLLEN FØRST, MED NAVNET KUNDEN KJENNER (28/12): koden
          // (`merke`) er bare til for å skille to like lenker, og står
          // dempet sist. Datoen står når serveren gir den.
          ? el("ul", { class: "site-list ka-inv" }, inv.map((i) => {
              const roller = (i.roller || []).map((r) => {
                const n = t(`ui.rolle.${r}`, r);
                return `${n.charAt(0).toUpperCase()}${n.slice(1)}`;
              }).join(", ");
              const dato = /^\d{4}-\d{2}-\d{2}/.test(i.opprettet || "")
                ? i.opprettet.slice(0, 10).split("-").reverse().join(".") : "";
              return el("li", {},
                el("strong", { text: roller }),
                dato ? el("span", { class: "muted", text: dato }) : null,
                el("span", { class: i.brukt ? "merke tillat" : "merke ukjent",
                  text: i.brukt ? t("ui.kundeadmin.invitasjon_brukt")
                    : t("ui.kundeadmin.invitasjon_apen") }),
                el("span", { class: "muted ka-inv-kode", text: i.merke }));
            }))
          : el("p", { class: "muted",
                      text: t("ui.kundeadmin.invitasjoner_tom") }));
    } catch {
      // Lista er et tillegg; feiler den, skal skjemaet fortsatt virke.
      sett(liste, "");
    }
  };

  if (kanInvitere) {
    const valg = harRenMeny(ctx)
      ? INVITERBARE.filter((id) => FIRMAROLLER.includes(id)) : INVITERBARE;
    const avkrysninger = valg.map((id) => {
      const inp = el("input", { type: "checkbox", id: `inv-${id}`,
                                value: id });
      // Stor forbokstav og luft: rollene er valg, ikke løpende tekst
      // (eiers bilde 1/12 — «leser» klistret inntil avkrysningsboksen).
      const navn = t(`ui.rolle.${id}`);
      return { id, inp,
        rad: el("label", { class: "avkryssing", for: `inv-${id}` }, inp,
          el("span", { text: navn.charAt(0).toUpperCase() + navn.slice(1) })) };
    });
    const knapp = el("button", { type: "submit", class: "knapp primar",
                                 text: t("ui.kundeadmin.inviter_knapp") });
    const skjema = el("form", { class: "kv-skjema", novalidate: "" },
      el("h3", { text: t("ui.kundeadmin.inviter") }),
      el("p", { class: "hjelpetekst",
                text: t("ui.kundeadmin.inviter_hjelp") }),
      el("fieldset", { class: "valgliste" },
        el("legend", { text: t("ui.kundeadmin.inviter_roller") }),
        ...avkrysninger.map((a) => a.rad)),
      el("div", { class: "knapperad" }, knapp), melding, lenkeboks);

    skjema.addEventListener("submit", async (e) => {
      e.preventDefault();
      melding.classList.remove("feil");
      sett(melding, "");
      const valgte = avkrysninger.filter((a) => a.inp.checked).map((a) => a.id);
      if (!valgte.length) {
        melding.classList.add("feil");
        sett(melding, t("ui.kundeadmin.inviter_ingen_rolle"));
        avkrysninger[0].inp.focus();
        return;
      }
      // ÉN NØKKEL PER ROLLEVALG, beholdt til opprettelsen lykkes
      // (CodeRabbit). Første utgave lot klienten lage en fersk nøkkel per
      // klikk: et tapt svar + nytt klikk ga da TO invitasjoner, og den ene
      // ble liggende ubrukt til den utløp. Endrer hun valget, er det en
      // annen operasjon og nøkkelen nullstilles.
      const valgnokkel = valgte.join(",");
      if (idemFor !== valgnokkel) {
        idemFor = valgnokkel;
        idem = nyIdempotensnokkel();
      }
      knapp.disabled = true;
      try {
        const svar = await opprettInvitasjon({ roller: valgte }, idem);
        idemFor = null;          // lykkes den, er neste klikk en ny lenke
        // LENKEN VISES ÉN GANG. Tokenet finnes ikke i basen og kan ikke
        // hentes igjen — derfor står den i et felt hun kan merke og
        // kopiere, ikke i en flyktig melding.
        const url = `${window.location.origin}/?visning=blimed`
          + `&t=${encodeURIComponent(svar.tenant)}`
          + `&k=${encodeURIComponent(svar.token)}`;
        const felt = el("input", { class: "felt-inp", readOnly: true,
                                   value: url, id: "inv-lenke" });
        sett(lenkeboks,
          el("label", { for: "inv-lenke",
                        text: t("ui.kundeadmin.inviter_lenke") }),
          felt,
          el("p", { class: "muted",
                    text: t("ui.kundeadmin.inviter_utloper")
                      .replace("{dato}", svar.utloper) }));
        felt.select();
        meldLive(t("ui.kundeadmin.inviter_lenke"));
        await tegnListe();
      } catch {
        melding.classList.add("feil");
        sett(melding, t("ui.kundeadmin.inviter_feil"));
      } finally {
        knapp.disabled = false;
      }
    });
    boks.append(skjema);
  }

  boks.append(liste);
  tegnListe();
  return boks;
}


// ABONNEMENTET — kundens egen vei ut (201).
//
// Eier: «kunden kan avbryte prøveperioden og samme etter 30 dager ikke
// fortsette.» Et abonnement du ikke kommer ut av selv er ikke en
// prøveperiode, det er en binding.
//
// ADMIN ALENE (`firma:avslutt`). En `leser` som kunne si opp, kunne
// avsluttet firmaet på vei ut døra. Seksjonen finnes derfor ikke for andre
// — ikke som en deaktivert knapp, som bare ville fortalt henne at noen
// andre kan gjøre noe hun ikke kan.
//
// TO STEG, og «behold» har fokus. Dette er det mest inngripende en kunde
// kan gjøre, og den som traff knappen ved et uhell skal ikke kunne bekrefte
// med samme bevegelse.
// GODKJENNINGSREGELEN (227, ADR-010): fire øyne er firmaets eget valg.
// Kortet sier hva som gjelder NÅ, i én setning, og tilbyr den ene endringen
// som er mulig. Å GÅ TIL ÉN PERSON er en svekkelse og krever to: den ene
// foreslår, en annen bekrefter — og kortet sier hvem som står for tur.
export function godkjenningsregelDel(ctx, tittel = "ui.gkregel.tittel") {
  const scopes = new Set(ctx.scopes || []);
  if (!scopes.has("policy:read")) return el("div", { hidden: true });
  const kanEndre = scopes.has("policy:activate");
  const boks = el("section", { class: "kort godkjenningsregel",
    "aria-labelledby": "gkregel-tittel" });
  const innhold = el("div", {});
  const melding = el("p", { class: "melding", role: "status" });
  boks.append(
    el("h2", { id: "gkregel-tittel", text: t(tittel) }),
    innhold, melding);

  const send = (valg, knapp) => {
    knapp.disabled = true;
    melding.classList.remove("feil");
    settGodkjenningsregel(valg).then((r) => {
      tegn(r);
      const kv = t(`ui.gkregel.utfall.${r.utfall}`, "");
      sett(melding, kv);
      if (kv) meldLive(kv);
    }).catch((e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      knapp.disabled = false;
      melding.classList.add("feil");
      sett(melding, t("ui.gkregel.feil"));
    });
  };
  const knapp = (nokkel, valg, primar) => {
    const k = el("button", { type: "button",
      class: primar ? "knapp primar" : "knapp", text: t(nokkel) });
    k.addEventListener("click", () => send(valg, k));
    return k;
  };

  function tegn(r) {
    const deler = [el("p", { text: t(r.uavhengig_godkjenning
      ? "ui.gkregel.to" : "ui.gkregel.en") })];
    if (kanEndre) {
      if (!r.uavhengig_godkjenning) {
        deler.push(el("div", { class: "knapperad" },
          knapp("ui.gkregel.krev_to", true, false)));
      } else if (r.forslag_om_en && r.forslag_er_mitt) {
        deler.push(
          el("p", { class: "muted", text: t("ui.gkregel.mitt_forslag") }),
          el("div", { class: "knapperad" },
            knapp("ui.gkregel.trekk", true, false)));
      } else if (r.forslag_om_en) {
        deler.push(
          el("p", { text: t("ui.gkregel.andres_forslag") }),
          el("div", { class: "knapperad" },
            knapp("ui.gkregel.bekreft", false, true),
            knapp("ui.gkregel.avslaa", true, false)));
      } else {
        deler.push(
          el("p", { class: "muted", text: t("ui.gkregel.en_hjelp") }),
          el("div", { class: "knapperad" },
            knapp("ui.gkregel.foresla_en", false, false)));
      }
    }
    sett(innhold, ...deler);
  }

  hentGodkjenningsregel().then(tegn).catch((e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    boks.hidden = true;
  });
  return boks;
}

// DATAENE DINE (27/11). Kundens vei ut med det hun har lagt inn — én fil,
// det samme som appen viser, modul for modul. Admin alene (`firma:eksport`),
// og seksjonen finnes ikke for andre, som oppsigelsen under.
export function eksportdel(ctx) {
  if (!new Set(ctx.scopes || []).has("firma:eksport")) {
    return el("div", { hidden: true });
  }
  const melding = el("p", { class: "melding", role: "status" });
  const knapp = el("button", { type: "button", class: "knapp",
    text: t("ui.kundeadmin.eksport.knapp") });
  knapp.addEventListener("click", async () => {
    knapp.disabled = true;
    melding.textContent = t("ui.kundeadmin.eksport.lager");
    try {
      const { blob, filnavn } = await hentEksport();
      const url = URL.createObjectURL(blob);
      const a = el("a", { href: url, download: filnavn, hidden: true });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      melding.textContent = t("ui.kundeadmin.eksport.ferdig")
        .replace("{fil}", filnavn);
    } catch (e) {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert(); return; }
      melding.textContent = t("ui.kundeadmin.eksport.feil");
    } finally {
      knapp.disabled = false;
    }
  });
  return el("section", { class: "kort", "aria-labelledby": "eksport-tittel" },
    el("h2", { id: "eksport-tittel", text: t("ui.kundeadmin.eksport.tittel") }),
    el("p", { text: t("ui.kundeadmin.eksport.tekst") }),
    el("div", { class: "knapperad" }, knapp), melding);
}

function abonnementsdel(ctx) {
  // EGEN SCOPE-SJEKK, som `invitasjonsdel` over. Jeg la den foerst i
  // `visKundeadmin` og brukte en `scopes` som er definert i en HELT ANNEN
  // funksjon — `scopes is not defined`, og fem eksisterende tester falt med
  // meg. En seksjon som vet selv hvem den er for, kan ikke plasseres feil.
  if (!new Set(ctx.scopes || []).has("firma:avslutt")) {
    return el("div", { hidden: true });
  }
  const boks = el("section", { class: "kort" });
  const melding = el("p", { class: "melding", role: "alert" });

  const tegnStart = () => {
    const knapp = el("button", { type: "button", class: "knapp liten fare",
      text: t("ui.kundeadmin.si_opp") });
    knapp.addEventListener("click", tegnBekreft);
    sett(boks,
      el("h2", { text: t("ui.kundeadmin.abonnement") }),
      el("p", { text: t("ui.kundeadmin.si_opp_tekst") }),
      el("p", { class: "muted", text: t("ui.kundeadmin.si_opp_tips") }),
      el("div", { class: "knapperad" }, knapp), melding);
  };

  const tegnBekreft = () => {
    const ja = el("button", { type: "button", class: "knapp liten fare",
      text: t("ui.kundeadmin.si_opp_ja") });
    const nei = el("button", { type: "button", class: "knapp liten",
      text: t("ui.kundeadmin.si_opp_avbryt") });
    ja.addEventListener("click", () => {
      ja.disabled = true; nei.disabled = true;
      siOppAbonnement()
        .then(() => {
          sett(melding, t("ui.kundeadmin.si_opp_ferdig"));
          meldLive(t("ui.kundeadmin.si_opp_ferdig"));
          // ØKTEN ER IKKE LENGER GYLDIG for et stengt firma. Å la henne bli
          // stående på en flate som svarer 403 på hvert klikk ville vært en
          // verre avslutning enn å sende henne ut selv.
          //
          // `loggUt()` FØRST, så navigasjonen: økten skal tilbakekalles, ikke
          // bare forlates. Feiler utloggingen, sendes hun likevel ut —
          // poenget er at hun ikke blir stående. (Jeg skrev først
          // `ctx.paaUtlogging?.()`, en callback som ikke finnes noe sted;
          // den ville vært en stille ingenting.)
          loggUt().catch(() => {}).then(() => ctx.paaUautorisert?.());
        })
        .catch((e) => {
          if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
          sett(melding, t(e instanceof ApiFeil && e.kode === "overgang_ulovlig"
            ? "ui.kundeadmin.si_opp_umulig" : "ui.kundeadmin.si_opp_feilet"));
          meldLive(t("ui.kundeadmin.si_opp_feilet"));
          tegnStart();
        });
    });
    nei.addEventListener("click", tegnStart);
    // `melding` MÅ BLI MED (CodeRabbit). Uten den er elementet løsrevet fra
    // DOM-en i det bekreftelsen tegnes, og `sett(melding, …)` etterpå skriver
    // til et sted ingen ser. Kvitteringen «Abonnementet er sagt opp» ville
    // aldri kommet på skjermen — og porten min merket det ikke, fordi den
    // sjekket utloggingen og ikke teksten. Samme feilklasse som
    // plattformflaten hadde i går.
    sett(melding, "");
    sett(boks,
      el("h2", { text: t("ui.kundeadmin.abonnement") }),
      el("p", { class: "melding", role: "alert",
        text: t("ui.kundeadmin.si_opp_bekreft")
          .replace("{firma}", ctx.tenant || "") }),
      el("div", { class: "knapperad" }, ja, nei),
      melding);
    nei.focus();
  };

  tegnStart();
  return boks;
}

// KI-HJELP (260): firmaets eget ja til at henvendelser sendes til en
// KI-leverandør for å få forslag til svar. Bare administratoren
// (`firma:avslutt`), og bryteren lagres med en gang. Fanen finnes bare når
// plattformen HAR en leverandør å bruke.
export function kidel(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "fki-t" });
  boks.hidden = true;
  if (!new Set(ctx.scopes || []).has("firma:avslutt")) return boks;
  const melding = el("p", { class: "melding", role: "status" });
  const tegn = (d) => {
    if (!(d.leverandorer || []).length) return;
    const hvem = d.leverandorer
      .map((l) => t(`ui.ki.leverandor.${l}`)).join(", ");
    const bryter = el("input", { type: "checkbox", id: "fki-paa" });
    bryter.checked = d.paa === true;
    bryter.addEventListener("change", () => {
      bryter.disabled = true;
      settFirmaKi(bryter.checked).then((ny) => {
        tegn(ny);
        const tekst = t(ny.paa ? "ui.firma.ki.paa" : "ui.firma.ki.av");
        boks.querySelector(".melding").textContent = tekst;
        meldLive(tekst);
      }).catch((e) => {
        bryter.checked = !bryter.checked; bryter.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t("ui.firma.ki.feilet");
      });
    });
    sett(boks,
      el("h2", { id: "fki-t", text: t("ui.firma.ki.tittel") }),
      el("p", { text: t("ui.firma.ki.tekst") }),
      el("p", { class: "muted", text: t("ui.firma.ki.hvem")
        .replace("{hvem}", hvem) }),
      el("label", { class: "avkryssing", for: "fki-paa" }, bryter,
        el("span", { text: t("ui.firma.ki.bryter") })),
      melding);
    boks.hidden = false;
  };
  hentFirmaKi().then(tegn).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
  });
  return boks;
}

// NAVNET OG ORGANISASJONSNUMMERET. Et firma kan registrere seg uten
// organisasjonsnummer, og før denne delen fantes det ingen vei inn for
// kunden etterpå — utskriftene (frister, avvik, risiko) sto uten nummer.
// Bare administratoren (`firma:avslutt`); en tenant uten rad i
// firmaregisteret ser ikke delen.
// FIRMAETS LOGO (292, eier 28/12: «kundens egen logo»). Ett bilde, PNG
// eller JPEG, høyst 190 kB — vist øverst i menyen for alle i firmaet.
// Typen og størrelsen sjekkes her for å gi beskjed med en gang; serveren
// leser typen av fila selv og er den som sier nei.
export const LOGO_MAKS_BYTE = 190000;
export function logodel(ctx) {
  const bilde = el("img", { class: "fid-logo", alt: t("ui.firma.logo.alt"),
    hidden: "" });
  const fil = el("input", { id: "fid-logo-fil", type: "file",
    accept: "image/png,image/jpeg", "aria-describedby": "fid-logo-h" });
  const fjern = el("button", { type: "button", class: "knapp liten",
    text: t("ui.firma.logo.fjern"), hidden: "" });
  const melding = el("p", { class: "melding", role: "status" });
  const si = (nokkel) => {
    melding.textContent = t(nokkel);
    meldLive(melding.textContent);
  };
  const vis = () => {
    bilde.setAttribute("src", `/v1/firma/logo?v=${Date.now()}`);
  };
  bilde.addEventListener("load", () => { bilde.hidden = false; fjern.hidden = false; });
  bilde.addEventListener("error", () => { bilde.hidden = true; fjern.hidden = true; });
  const meldSkallet = () => document.dispatchEvent(
    new window.CustomEvent("disponit:firmalogo"));
  const feil = (e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    si(e && e.status === 400 ? "ui.firma.logo.feil.fil"
      : "ui.firma.logo.feil.generell");
  };
  fil.addEventListener("change", () => {
    const f = fil.files && fil.files[0];
    if (!f) return;
    if (!["image/png", "image/jpeg"].includes(f.type)) {
      fil.value = ""; return si("ui.firma.logo.feil.type");
    }
    if (f.size > LOGO_MAKS_BYTE) {
      fil.value = ""; return si("ui.firma.logo.feil.stor");
    }
    const leser = new window.FileReader();
    leser.onload = () => {
      const data = String(leser.result).split(",")[1] || "";
      lastOppFirmalogo(data).then(() => {
        fil.value = "";
        si("ui.firma.logo.lagret");
        vis();
        meldSkallet();
      }).catch(feil);
    };
    leser.onerror = () => si("ui.firma.logo.feil.generell");
    leser.readAsDataURL(f);
    return undefined;
  });
  fjern.addEventListener("click", () => {
    fjern.disabled = true;
    slettFirmalogo().then(() => {
      fjern.disabled = false;
      bilde.hidden = true; fjern.hidden = true;
      bilde.removeAttribute("src");
      si("ui.firma.logo.fjernet");
      meldSkallet();
    }).catch((e) => { fjern.disabled = false; feil(e); });
  });
  vis();
  return el("div", { class: "fid-logodel" },
    el("h3", { text: t("ui.firma.logo.tittel") }),
    el("p", { id: "fid-logo-h", class: "hjelpetekst",
      text: t("ui.firma.logo.hjelp") }),
    bilde,
    el("div", { class: "felt" },
      el("label", { for: "fid-logo-fil", text: t("ui.firma.logo.velg") }), fil),
    el("div", { class: "knapperad" }, fjern), melding);
}

export function identitetsdel(ctx) {
  const boks = el("section", { class: "kort", "aria-labelledby": "fid-t" });
  boks.hidden = true;
  if (!new Set(ctx.scopes || []).has("firma:avslutt")) return boks;
  const tegn = (d, tekst) => {
    if (!d || d.registrert !== true) return;
    const navn = el("input", { id: "fid-navn", class: "felt-inp",
      required: "", maxlength: "200", autocomplete: "organization",
      value: d.navn || "" });
    const org = el("input", { id: "fid-org", class: "felt-inp",
      inputmode: "numeric", autocomplete: "off", maxlength: "11",
      "aria-describedby": "fid-org-h", value: d.orgnummer || "" });
    const melding = el("p", { class: "melding", role: "status",
      text: tekst || "" });
    const knapp = el("button", { type: "submit", class: "knapp primar",
      text: t("ui.firma.identitet.lagre") });
    const si = (nokkel, node) => {
      melding.textContent = t(nokkel);
      meldLive(melding.textContent);
      node?.setAttribute("aria-invalid", "true");
      node?.focus();
    };
    const f = el("form", { class: "kv-skjema lev-skjema", novalidate: "" },
      el("div", { class: "felt" },
        el("label", { for: "fid-navn", text: t("ui.firma.identitet.navn") }),
        navn),
      el("div", { class: "felt" },
        el("label", { for: "fid-org", text: t("ui.firma.identitet.orgnr") }),
        org,
        el("p", { id: "fid-org-h", class: "hjelpetekst",
          text: t("ui.firma.identitet.orgnr_hjelp") })),
      el("div", { class: "knapperad" }, knapp), melding);
    f.addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (knapp.disabled) return;
      navn.removeAttribute("aria-invalid");
      org.removeAttribute("aria-invalid");
      const n = navn.value.trim();
      const nr = org.value.replace(/\s+/g, "");
      if (!n) return si("ui.firma.identitet.feil.navn", navn);
      if (nr && !/^[0-9]{9}$/.test(nr)) {
        return si("ui.firma.identitet.feil.orgnr", org);
      }
      knapp.disabled = true;
      return settFirmaidentitet({ navn: n, orgnummer: nr || null })
        .then((ny) => {
          const ok = t("ui.firma.identitet.lagret");
          tegn(ny, ok);
          meldLive(ok);
        })
        .catch((e) => {
          knapp.disabled = false;
          if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
          // 400 = ni sifre som ikke er et organisasjonsnummer.
          if (e && e.status === 400) {
            si("ui.firma.identitet.feil.orgnr", org);
          } else si("ui.firma.identitet.feil.generell");
        });
    });
    sett(boks,
      el("h2", { id: "fid-t", text: t("ui.firma.identitet.tittel") }),
      el("p", { class: "muted", text: t("ui.firma.identitet.tekst") }), f,
      logodel(ctx));
    boks.hidden = false;
  };
  hentFirmaidentitet().then((d) => tegn(d)).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
  });
  return boks;
}

// KUNDENS «FIRMA» (eier 1/12: «ryddig dashboard for kunden … enkel å
// bruke»). Den gamle flaten under forteller om moduler, plattformløfter og
// planlagte integrasjoner — vårt språk, og ingenting kunden kan GJØRE noe
// med. Her står bare det firmaet selv styrer, som faner: hvem som har
// tilgang, godkjenningen, dataene og abonnementet. Hver del skjuler seg
// selv for den som mangler fullmakten.
function visFirma(hoved, ctx) {
  sett(hoved,
    ...flateHode(t("ui.firma.tittel"), t("ui.firma.undertittel")),
    el("div", { class: "kpi-kort-liste en-kolonne" },
      el("section", { class: "kort", "aria-labelledby": "firma-brukere-t" },
        el("h2", { id: "firma-brukere-t", text: t("ui.firma.brukere") }),
        el("ul", { class: "site-list" },
          FIRMAROLLER.map((id) => {
            const navn = t(`ui.rolle.${id}`);
            return el("li", {}, el("strong", { text:
              `${navn.charAt(0).toUpperCase()}${navn.slice(1)}:` }), " ",
              t(`ui.firma.rolle.${id}`));
          })),
        invitasjonsdel(ctx)),
      // Fanenavnet er ETT ord; hva som godkjennes, står i fanen.
      godkjenningsregelDel(ctx, "ui.firma.godkjenning"),
      identitetsdel(ctx),
      kidel(ctx),
      eksportdel(ctx),
      abonnementsdel(ctx)));
}

export function visKundeadmin(hoved, ctx = {}) {
  if (harRenMeny(ctx)) return visFirma(hoved, ctx);
  // Flaten er åpen for hele kundeøkten, men policyADMINISTRASJONEN er det
  // ikke: uten `policy:write`/`policy:activate` peker snarveien på en flate
  // ruteren nekter, med aktiveringsknapper som uansett gir 403. Leseren får
  // lesevisningen `#/policy` i stedet — samme mønster som admin-flaten.
  const forvalter = kanForvaltePolicy(ctx);
  // ...men LESEVISNINGEN er heller ikke gratis. Snarveiene herfra bygges derfor
  // av de rutene økten FAKTISK har, ikke av en egen liste: `policy:read` er sitt
  // eget scope, og `godkjenner` har det ikke — for den økten pekte fallbacken på
  // en flate ruteren nekter, bak et endepunkt som svarer 403. Samme gjelder
  // `#/unntak` for `policyforvalter`, som mangler `exceptions:read`. Én kilde
  // (`byggRuter`) betyr at en lenke herfra ikke kan overleve at ruten forsvinner.
  const ruter = new Set(byggRuter(ctx).map((r) => r.nokkel));
  // Kundens arbeidsflate viser KUNDENS moduler, ikke plattformkatalogen: uten
  // dette meldte en kunde med to tildelte moduler tre aktive, og viste M-37 og
  // M-38 som om de var kundens. Tildelingen kommer fra den autentiserte veien
  // (`ctx.moduler` = modul-ID-er for DENNE økten), ikke fra en tabell i
  // klientpakken — bundelen og locale-settet serveres uten sesjonssjekk.
  // `null` = tildelingen er ukjent, og da sier flaten det i stedet for å gjette.
  const mine = modulerFraIder(ctx.moduler);
  const moduler = mine || [];
  const telling = tenantTelling(moduler);
  const aktive = moduler.filter((mod) => mod.status === "i_drift");
  // «Under arbeid» dekker både `klargjort` (godkjent, ikke satt i drift) og
  // `bygges`: for kunden er begge det samme — modulen er ikke i drift ennå.
  const underArbeid = moduler.filter((mod) => mod.status === "klargjort"
    || mod.status === "bygges");

  sett(hoved,
    ...flateHode(t("ui.kundeadmin.tittel"), t("ui.kundeadmin.undertittel")),
    // Kundens egen vei ut. Seksjonen skjuler seg selv for den som mangler
    // scopet.
    eksportdel(ctx),
    abonnementsdel(ctx),
    el("div", { class: "site-grid site-grid-3" },
      el("section", { class: "kort site-hero-card" },
        el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.workspace") }),
        el("h2", { text: ctx.tenant || t("ui.kundeadmin.standard_tenant") }),
        el("p", { text: t("ui.kundeadmin.workspace_tekst") }),
        el("div", { class: "site-kpi-row" },
          el("div", { class: "site-kpi" },
            el("strong", { text: String(aktive.length) }),
            el("span", { text: t("ui.kundeadmin.kpi.aktive_moduler") })),
          el("div", { class: "site-kpi" },
            el("strong", { text: String(underArbeid.length) }),
            el("span", { text: t("ui.kundeadmin.kpi.under_arbeid") })),
          el("div", { class: "site-kpi" },
            el("strong", { text: String(telling.planlagt) }),
            el("span", { text: t("ui.kundeadmin.kpi.planlagt") })))),
      el("section", { class: "kort" },
        el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.brukere") }),
        el("h2", { text: t("ui.kundeadmin.brukere_tittel") }),
        el("ul", { class: "site-list" },
          KUNDEROLLER.map((rolle) =>
            el("li", {}, el("strong", { text: t(rolle.navn_nokkel) }), " ",
              t(rolle.tekst_nokkel))),
        ),
        // 194/195: INVITASJONEN STÅR HER, i seksjonen om brukere, og ikke
        // som en egen flate. Rolleguiden over forklarer hva rollene
        // BETYR; skjemaet under er stedet man faktisk bruker den. En egen
        // flate ville skilt forklaringen fra handlingen.
        invitasjonsdel(ctx)),
      el("section", { class: "kort" },
        el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.integrasjoner") }),
        el("h2", { text: t("ui.kundeadmin.integrasjoner_tittel") }),
        el("ul", { class: "site-list" },
          el("li", {}, t("ui.kundeadmin.integrasjon.regnskap")),
          el("li", {}, t("ui.kundeadmin.integrasjon.epost")),
          el("li", {}, t("ui.kundeadmin.integrasjon.bank")),
          el("li", {}, t("ui.kundeadmin.integrasjon.idp"))))),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.plattform") }),
          el("h2", { text: t("ui.kundeadmin.plattform_tittel") }))),
      el("div", { class: "site-grid site-grid-3" },
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.kundeadmin.plattform.status_tittel") }),
          el("p", { text: t("ui.kundeadmin.plattform.status_tekst") })),
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.kundeadmin.plattform.policy_tittel") }),
          el("p", { text: t("ui.kundeadmin.plattform.policy_tekst") })),
        el("article", { class: "site-mini-card" },
          el("strong", { text: t("ui.kundeadmin.plattform.utvidelse_tittel") }),
          el("p", { text: t("ui.kundeadmin.plattform.utvidelse_tekst") })))),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.moduler") }),
          el("h2", { text: t("ui.kundeadmin.moduler_tittel") })),
        el("span", { class: "site-inline-note", text: t("ui.kundeadmin.moduler_note") })),
      mine
        ? el("div", { class: "site-card-grid" },
          moduler.map((mod) => siteModuleKort(mod)))
        : el("p", { class: "muted", text: t("ui.kundeadmin.moduler_ukjent") })),
    el("section", { class: "kort site-section" },
      el("div", { class: "site-section-head" },
        el("div", {},
          el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.handlinger") }),
          el("h2", { text: t("ui.kundeadmin.handlinger_tittel") }))),
      el("div", { class: "site-card-grid" },
        ...snarveier(ruter))),
    el("section", { class: "site-grid site-grid-2" },
      policykort(forvalter, ruter),
      el("article", { class: "kort" },
        el("p", { class: "site-eyebrow", text: t("ui.kundeadmin.neste") }),
        el("h2", { text: t("ui.kundeadmin.neste_tittel") }),
        el("p", { text: t("ui.kundeadmin.neste_tekst") }),
        el("div", { class: "site-inline-badges" },
          siteStatusMerke("i_drift"),
          siteStatusMerke("klargjort"),
          siteStatusMerke("bygges"),
          siteStatusMerke("planlagt")))),
    godkjenningsregelDel(ctx));
}
