// Oversikt — dashbordet §2.3 beskriver for Sentrum:
// «KPI-kort + prioriterte varsler + siste aktiviteter».
//
// KPI-kortene er de fire telleverdiene fra /v1/oversikt (telling, ikke
// M-16-KPI-er — noten under kortene sier det). Prioriterte varsler er de ÅPNE
// unntakene: sakene som venter på et menneske er per definisjon det
// prioriterte. Siste aktiviteter er de ferskeste beslutningene.
//
// HVER BLOKK LASTER FOR SEG. Dashbordet er tre uavhengige spørsmål, og et
// 5xx på unntakslisten skal ikke rive bort beslutningstallene som alt står
// på skjermen — `medStatus` (hele-siden-varianten) ville gjort nettopp det.
// En blokk som feiler viser sin egen feiltilstand med «Prøv igjen» som bare
// laster DEN blokken på nytt.
//
// Tidssonen er UTC fra serveren; visning lokaliseres av Tidspunkt.
import { el, sett, ikon, MENYIKON } from "../dom.js";
import { t } from "../i18n.js";
import { hentJson, brukAnbefalteGrenser, nyIdempotensnokkel, UautorisertFeil,
         IngenTilgangFeil, opprettInvitasjon } from "../api.js";
import { Tidspunkt, Feiltilstand, TomTilstand, TilgangsVakt,
         BeslutningBadge, KategoriTag } from "../komponenter.js";
import { flateHode } from "./felles.js";
import { frakobletVarsel } from "./epost.js";
import { visningsToken, erGjeldendeVisning } from "../ruter.js";
import { byggRuter, harRenMeny, harTjeneste, kanForvaltePolicy }
  from "../sitekart.js";

function stat(klasse, tall, tekst) {
  return el("div", { class: `stat ${klasse}`.trim() },
    el("b", { text: String(tall) }),
    el("span", { text: tekst }));
}

// Hvilke saker som er ÅPNE avgjøres av serveren (`GET /v1/unntak?status=apen`),
// ikke her. To ting gikk galt da denne flaten svarte på det selv med en
// tillatelsesliste over statuser:
//
//   * listen var en KOPI av statusmaskinen i migrasjon 011, og kopien hadde
//     alt sakket etter — de fire godkjenningsstatusene fra PR-012
//     (`venter_godkjenning`, `venter_andre_godkjenner`, `godkjenning_klar`,
//     `venter_utførelse`) manglet, så saker som ventet på en godkjenner
//     forsvant fra «prioriterte varsler» mens de var på sitt mest prioriterte;
//   * og filtreringen skjedde ETTER serverens `LIMIT`. Var de åtte ferskeste
//     sakene løst eller avvist, viste dashbordet «ingenting venter» selv om
//     en eldre åpen sak lå rett bak sidegrensen.
//
// Begge forsvinner når spørsmålet stilles der dataene er.

// Én selvstendig dashbordblokk: overskrift + eget lastings-/feilløp.
// `tegnInnhold(data) -> node`. Feiler lastingen, får blokken sin egen
// Feiltilstand med «Prøv igjen» som kun berører denne blokken.
function blokk(ctx, tittel, lastFn, tegnInnhold) {
  const rot = el("section", { class: "dash-blokk", "aria-label": tittel },
    el("h2", { text: tittel }));
  const kropp = el("div", { class: "dash-kropp" });
  rot.append(kropp);
  const last = () => {
    sett(kropp, el("p", { class: "muted", text: t("ui.laster") }));
    lastFn().then((d) => sett(kropp, tegnInnhold(d)))
      .catch((e) => {
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert(); return; }
        if (e instanceof IngenTilgangFeil) { sett(kropp, TilgangsVakt({})); return; }
        sett(kropp, Feiltilstand({ paaProvIgjen: last }));
      });
  };
  last();
  return rot;
}

function lenkeknapp(tekst, hash) {
  const b = el("button", { class: "knapp liten", type: "button", text: tekst });
  b.addEventListener("click", () => { window.location.hash = hash; });
  return b;
}

function unntaksliste(rader) {
  const aapne = rader.slice(0, 5);
  if (!aapne.length) {
    return TomTilstand({ tittel: t("ui.dashbord.ingen_varsler"),
      tekst: t("ui.dashbord.ingen_varsler_tekst") });
  }
  const ul = el("ul", { class: "dash-liste" });
  for (const r of aapne) {
    ul.append(el("li", { class: "dash-rad" },
      el("span", { class: "dash-handling", text: r.handling }),
      document.createTextNode(" · "),
      KategoriTag(r.kategori),
      document.createTextNode(" · "),
      el("span", { class: "sub" }, Tidspunkt(r.ts))));
  }
  return el("div", {}, ul,
    lenkeknapp(t("ui.dashbord.til_unntak"), "#/unntak"));
}

function aktivitetsliste(rader) {
  const siste = rader.slice(0, 8);
  if (!siste.length) {
    return TomTilstand({ tittel: t("ui.dashbord.ingen_aktivitet"),
      tekst: t("ui.dashbord.ingen_aktivitet_tekst") });
  }
  const ul = el("ul", { class: "dash-liste" });
  for (const r of siste) {
    ul.append(el("li", { class: "dash-rad" },
      BeslutningBadge(r.policybeslutning),
      document.createTextNode(" "),
      el("span", { class: "dash-handling", text: r.handling }),
      document.createTextNode(" · "),
      el("span", { class: "sub" }, Tidspunkt(r.ts))));
  }
  return el("div", {}, ul,
    lenkeknapp(t("ui.dashbord.til_beslutninger"), "#/beslutninger"));
}

// «Kom i gang»: én rad per tildelt modul fra `/v1/oppsett`. Serveren har
// alt avgjort hvilke moduler økten får se; her slås bare ruten opp, så
// knappen fører rett til skjemaet som mangler. Blokken står ØVERST fordi
// en ny kunde ellers møter fire nuller og ingen vei videre.
function ruteForModul(ctx) {
  const kart = new Map();
  for (const r of byggRuter({ scopes: ctx.scopes || [] })) {
    if (r.modulflate != null && !kart.has(r.modulflate)) {
      kart.set(r.modulflate, r.nokkel);
    }
  }
  return kart;
}

// Hva et kort sier når modulen ikke er klar, etter HVA som mangler.
// Serveren sender `mangler`; uten feltet er det grensene (den eldste formen).
const MANGLERTEKST = { register: "ui.oppsett.mangler_register",
  tilkobling: "ui.oppsett.mangler_tilkobling" };
const MANGLERKNAPP = { register: "ui.oppsett.registrer",
  tilkobling: "ui.oppsett.koble_til" };

function funnTekst(n) {
  if (n == null) return t("ui.oppsett.funn_ukjent");
  if (n === 0) return t("ui.oppsett.ingen_funn");
  return t(n === 1 ? "ui.oppsett.ett_funn" : "ui.oppsett.funn")
    .replace("{antall}", String(n));
}

// Feltnavnene er modulenes EGNE skjemaetiketter, så kunden leser de
// samme ordene her som inne i modulen.
const FELTETIKETT = {
  14: { mva_slingring_ore: "ui.faktura.terskel.slingring",
        belopsgrense_ore: "ui.faktura.terskel.belopsgrense",
        kontrollfrist_dogn: "ui.faktura.terskel.kontrollfrist",
        dublettvindu_dogn: "ui.faktura.terskel.dublettvindu" },
  24: { prisstigning_promille: "ui.leverandor.terskel.prisstigning",
        sla_brudd_grense: "ui.leverandor.terskel.bruddgrense",
        avtale_varsel_dogn: "ui.leverandor.terskel.varsel",
        maling_stillhet_dogn: "ui.leverandor.terskel.stillhet" },
  25: { budsjettvarsel_promille: "ui.prosjekt.terskel.budsjett",
        milepael_frist_dogn: "ui.prosjekt.terskel.milepaelfrist",
        stillhet_dogn: "ui.prosjekt.terskel.stillhet" },
  26: { rabattgrense_promille: "ui.prisbok.terskel.rabatt",
        utlop_varsel_dogn: "ui.prisbok.terskel.varsel",
        uten_pris_dogn: "ui.prisbok.terskel.utenpris" },
  27: { stille_dogn: "ui.lager.terskel.stille",
        uten_punkt_dogn: "ui.lager.terskel.punkt",
        telleintervall_dogn: "ui.lager.terskel.telle" },
  39: { normaltid_minutter_dag: "ui.lonn.terskel.dag",
        normaltid_minutter_uke: "ui.lonn.terskel.uke",
        avvik_minutter: "ui.lonn.terskel.avvik",
        uten_plan_dogn: "ui.lonn.terskel.uten_plan",
        vurderingsvindu_dogn: "ui.lonn.terskel.vindu" },
  41: { uavklart_dogn: "ui.betaling.terskel.uavklart",
        belopsavvik_ore: "ui.betaling.terskel.avvik",
        reautorisasjon_dogn: "ui.betaling.terskel.reautorisasjon" },
  42: { reverifikasjon_dogn: "ui.kontovakt.terskel.reverifikasjon",
        uverifisert_dogn: "ui.kontovakt.terskel.uverifisert" },
  47: { varselfrist_dogn: "ui.myndighet.krav.varsel",
        eskaleringsfrist_dogn: "ui.myndighet.krav.eskalering",
        regelvarsel_dogn: "ui.myndighet.krav.regelvarsel" },
  50: { slettevarsel_dogn: "ui.journal.krav.varsel",
        sletteplan_maks_dogn: "ui.journal.krav.maks",
        kildevarsel_dogn: "ui.journal.krav.kilde" },
  51: { frist_varsel_dogn: "ui.tilskudd.krav.frist",
        kildepost_gyldig_dogn: "ui.tilskudd.krav.kilde_gyldig",
        usikkerhet_prosent: "ui.tilskudd.krav.usikkerhet" },
  54: { avviksfrist_dogn: "ui.ehf.krav.avvik",
        utlopsvarsel_dogn: "ui.ehf.krav.utlop" },
};

export function feltverdi(felt, n, sprak = "nb") {
  const tall = (x, des = 0) => new Intl.NumberFormat(sprak,
    { maximumFractionDigits: des }).format(x);
  if (felt.endsWith("_dogn")) {
    return t("ui.oppsett.enhet.dogn").replace("{n}", tall(n));
  }
  if (felt.endsWith("_prosent")) {
    return t("ui.oppsett.enhet.prosent").replace("{n}", tall(n));
  }
  if (felt.endsWith("_promille")) {
    return t("ui.oppsett.enhet.prosent").replace("{n}", tall(n / 10, 1));
  }
  if (felt.endsWith("_ore")) {
    return t("ui.oppsett.enhet.kr").replace("{n}", tall(n / 100, 2));
  }
  if (felt.includes("minutter")) {
    return t("ui.oppsett.enhet.timer").replace("{n}", tall(n / 60, 2));
  }
  if (felt === "sla_brudd_grense") {
    return t("ui.leverandor.terskel.bruddgrense_verdi").replace("{n}", tall(n));
  }
  return tall(n);
}

function anbefaltListe(modul, anbefalt, sprak) {
  const dl = el("dl", { class: "oppsett-anbefalt" });
  for (const [felt, n] of Object.entries(anbefalt.kropp)) {
    dl.append(el("div", {},
      el("dt", { text: t((FELTETIKETT[modul] || {})[felt] || felt) }),
      el("dd", { text: feltverdi(felt, n, sprak) })));
  }
  return dl;
}

// «Går av seg selv»: autopilotens handlinger og om kundens policy slår
// dem på. Serveren avgjør (samme regel som bestillingsveien: handlingen
// må være tillatt for `agent`); her vises bare svaret.
function automatikkDel(liste, ctx) {
  const tittel = el("h3", { class: "oppsett-under",
    text: t("ui.oppsett.auto.tittel") });
  if (liste === null) {
    return [tittel, el("p", { class: "muted",
      text: t("ui.oppsett.auto.ingen_policy") })];
  }
  if (!liste.length) return [];
  const rad = el("ul", { class: "brikkerad oppsett-auto",
    "aria-label": t("ui.oppsett.auto.tittel") });
  for (const a of liste) {
    const navn = t(`ui.oppsett.auto.${a.handling.replaceAll(".", "_")}`);
    rad.append(el("li", { class: `brikke brikke-tekst ${a.paa ? "paa" : "av"}` },
      el("span", { class: "brikke-navn", text: navn }),
      el("span", { class: a.paa ? "" : "muted",
        text: t(a.paa ? "ui.oppsett.auto.paa" : "ui.oppsett.auto.av") })));
  }
  const ut = [tittel, rad];
  if (liste.some((a) => !a.paa)) {
    const tekst = el("p", { class: "muted oppsett-auto-tekst",
      text: t("ui.oppsett.auto.av_tekst") });
    if (kanForvaltePolicy({ scopes: ctx.scopes || [] })) {
      tekst.append(" ", el("a", { href: "#/policyadmin",
        text: t("ui.oppsett.auto.endre") }));
    }
    ut.push(tekst);
  }
  return ut;
}

// FIRE ØYNE, SAGT DER KUNDEN STÅR. En policyendring må godkjennes av en
// annen enn den som skrev den. Har firmaet bare én som kan godkjenne, blir
// runden stående åpen — og før dette sa ingenting hvorfor, eller hvor en
// godkjenner legges til. Invitasjonen lages HER, med rollen som faktisk kan
// godkjenne (policyforvalter), så ingen må vite at den heter det.
function godkjenningDel(g, ctx) {
  if (!g) return [];
  // 227: uten krav om en uavhengig godkjenner er «bare én som kan
  // godkjenne» ikke et hinder — da sier kortet det heller ikke.
  const enHolder = g.uavhengig_godkjenning === false;
  const mangler = !enHolder && g.kan_godkjenne < 2;
  if (!mangler && !g.apen_runde) return [];
  const kort = el("div", { class: "kort oppsett-kort oppsett-godkjenning" });
  if (mangler) {
    kort.append(
      el("h3", { text: t("ui.oppsett.godkjenner.mangler_tittel") }),
      el("p", { class: "muted",
        text: t("ui.oppsett.godkjenner.mangler_tekst") }));
    if (g.invitasjon_ute) {
      kort.append(el("p", { text: t("ui.oppsett.godkjenner.invitasjon_ute") }));
    }
    if ((ctx.scopes || []).includes("firma:inviter")) {
      const knapp = el("button", { class: "knapp primar", type: "button",
        text: t(g.invitasjon_ute ? "ui.oppsett.godkjenner.ny_lenke"
          : "ui.oppsett.godkjenner.inviter") });
      const feil = el("p", { class: "oppsett-feil", role: "alert" });
      const lenkeboks = el("div", { class: "oppsett-lenke" });
      // Stabil over nye klikk til opprettelsen lykkes: et tapt svar skal
      // gi SAMME invitasjon, ikke to.
      let idem = nyIdempotensnokkel();
      knapp.addEventListener("click", () => {
        knapp.disabled = true;
        feil.textContent = "";
        opprettInvitasjon({ roller: ["policyforvalter"] }, idem).then((svar) => {
          idem = nyIdempotensnokkel();
          const url = `${window.location.origin}/?visning=blimed`
            + `&t=${encodeURIComponent(svar.tenant)}`
            + `&k=${encodeURIComponent(svar.token)}`;
          // LENKEN VISES ÉN GANG — tokenet lagres ikke og kan ikke hentes
          // igjen. Derfor et felt som kan merkes og kopieres.
          const felt = el("input", { class: "felt-inp", readOnly: true,
            value: url, id: "godkjenner-lenke" });
          // Kopiknappen finnes bare der nettleseren kan kopiere; feltet
          // er uansett merket, så Ctrl+C virker.
          let kopier = null;
          if (navigator.clipboard && navigator.clipboard.writeText) {
            kopier = el("button", { class: "knapp", type: "button",
              text: t("ui.oppsett.godkjenner.kopier") });
            kopier.addEventListener("click", () => {
              navigator.clipboard.writeText(url).then(() => {
                kopier.textContent = t("ui.oppsett.godkjenner.kopiert");
              }).catch(() => { felt.focus(); felt.select(); });
            });
          }
          sett(lenkeboks,
            el("label", { for: "godkjenner-lenke",
              text: t("ui.oppsett.godkjenner.lenke") }),
            felt, kopier && el("div", { class: "knapperad" }, kopier),
            el("p", { class: "muted",
              text: t("ui.oppsett.godkjenner.lenke_hjelp")
                .replace("{dato}", String(svar.utloper).slice(0, 10)) }));
          felt.focus();
          felt.select();
          knapp.disabled = false;
          knapp.textContent = t("ui.oppsett.godkjenner.ny_lenke");
        }).catch((e) => {
          if (e instanceof UautorisertFeil) { ctx.paaUautorisert(); return; }
          knapp.disabled = false;
          feil.textContent = t("ui.oppsett.godkjenner.feil");
        });
      });
      kort.append(el("div", { class: "knapperad" }, knapp), feil, lenkeboks);
    } else {
      kort.append(el("p", { text: t("ui.oppsett.godkjenner.be_admin") }));
    }
  }
  if (g.apen_runde) {
    kort.append(
      el(mangler ? "h4" : "h3",
        { text: t("ui.oppsett.godkjenner.venter_tittel") }),
      el("p", { class: "muted", text: t(mangler
        ? "ui.oppsett.godkjenner.venter_tekst_mangler"
        : "ui.oppsett.godkjenner.venter_tekst") }));
    if (kanForvaltePolicy(ctx)) {
      kort.append(el("div", { class: "knapperad" },
        el("a", { class: mangler ? "knapp" : "knapp primar",
          href: "#/policyadmin",
          text: t("ui.oppsett.godkjenner.apne") })));
    }
  }
  return [kort];
}

function oppsettInnhold(d, ruter, ctx, paaLagret) {
  const moduler = (d.moduler || []).filter((m) => ruter.has(m.modul));
  const godkjenn = godkjenningDel(d.godkjenning, ctx);
  // Uten moduler OG uten noe å gjøre for godkjenningen er blokken tom.
  if (!moduler.length && !godkjenn.length) return null;
  if (!moduler.length) {
    return { tittel: t("ui.oppsett.tittel"), noder: godkjenn };
  }
  const mangler = moduler.filter((m) => m.tilgjengelig && m.klar === false);
  const klare = moduler.filter((m) => m.tilgjengelig && m.klar !== false);
  const borte = moduler.filter((m) => !m.tilgjengelig);
  const navn = (m) => t(`ui.nav.${ruter.get(m.modul)}`);
  const hash = (m) => `#/${ruter.get(m.modul)}`;

  const totalt = moduler.length;
  const ferdig = totalt - mangler.length;
  const ut = [el("p", { class: "oppsett-status" },
    el("span", { text: t("ui.oppsett.status")
      .replace("{klare}", String(ferdig)).replace("{totalt}", String(totalt)) })),
  el("progress", { class: "oppsett-fremdrift", max: String(totalt),
    value: String(ferdig), "aria-label": t("ui.oppsett.fremdrift") })];
  ut.push(...godkjenn);

  if (mangler.length) {
    const ul = el("ul", { class: "oppsett-flis" });
    for (const m of mangler) {
      const kort = el("li", { class: "kort oppsett-kort" },
        el("h3", { text: navn(m) }));
      if (m.anbefalt) {
        kort.append(
          el("p", { class: "muted", text: t("ui.oppsett.anbefalt_tekst") }),
          anbefaltListe(m.modul, m.anbefalt, ctx.sprak));
        const bruk = el("button", { class: "knapp primar", type: "button",
          text: t("ui.oppsett.bruk_anbefalt"),
          "aria-label": `${t("ui.oppsett.bruk_anbefalt")}: ${navn(m)}` });
        const feil = el("p", { class: "oppsett-feil", role: "alert" });
        // Stabil over nye klikk: et tapt svar skal spilles av, ikke skrives
        // på nytt som en ny versjon.
        const idem = nyIdempotensnokkel();
        bruk.addEventListener("click", () => {
          bruk.disabled = true;
          feil.textContent = "";
          brukAnbefalteGrenser(m.anbefalt, idem).then(() => {
            paaLagret(t("ui.oppsett.lagret").replace("{modul}", navn(m)));
          }).catch((e) => {
            if (e instanceof UautorisertFeil) { ctx.paaUautorisert(); return; }
            bruk.disabled = false;
            feil.textContent = t("ui.oppsett.lagring_feilet");
          });
        });
        kort.append(el("div", { class: "knapperad" }, bruk,
          el("a", { class: "oppsett-velg", href: hash(m),
            text: t("ui.oppsett.velg_selv"),
            "aria-label": `${t("ui.oppsett.velg_selv")}: ${navn(m)}` })),
          feil);
      } else {
        kort.append(
          // Et tomt REGISTER eller en manglende TILKOBLING er noe annet enn
          // manglende grenser: kunden skal legge inn det første eller koble
          // til, ikke velge et tall.
          el("p", { class: "muted", text: t(MANGLERTEKST[m.mangler]
            || "ui.oppsett.mangler_krav") }),
          el("a", { class: "knapp primar", href: hash(m),
            text: t(MANGLERKNAPP[m.mangler] || "ui.oppsett.sett_opp"),
            "aria-label": `${t(MANGLERKNAPP[m.mangler]
              || "ui.oppsett.sett_opp")}: ${navn(m)}` }));
      }
      ul.append(kort);
    }
    ut.push(ul);
  } else {
    ut.push(el("p", { class: "muted", text: t("ui.oppsett.alt_klart") }));
  }

  if (klare.length || borte.length) {
    const rad = el("ul", { class: "brikkerad oppsett-brikker",
      "aria-label": t("ui.oppsett.i_drift") });
    const sortert = [...klare].sort(
      (a, b) => (b.apne_funn || 0) - (a.apne_funn || 0));
    for (const m of sortert) {
      rad.append(el("li", {},
        el("a", { class: "brikke brikke-tekst", href: hash(m) },
          el("span", { class: "brikke-navn", text: navn(m) }),
          el("span", { class: m.apne_funn ? "" : "muted",
            text: funnTekst(m.apne_funn) }))));
    }
    for (const m of borte) {
      rad.append(el("li", {},
        el("a", { class: "brikke brikke-tekst", href: hash(m) },
          el("span", { class: "brikke-navn", text: navn(m) }),
          el("span", { class: "muted",
            text: t("ui.oppsett.utilgjengelig") }))));
    }
    ut.push(el("h3", { class: "oppsett-under", text: t("ui.oppsett.i_drift") }),
      rad);
  }
  if (d.automatikk !== undefined) ut.push(...automatikkDel(d.automatikk, ctx));
  return { tittel: (mangler.length || godkjenn.length)
    ? t("ui.oppsett.tittel") : t("ui.oppsett.tittel_klar"), noder: ut };
}

function oppsettBlokk(ctx) {
  const ruter = ruteForModul(ctx);
  const rot = el("section", { class: "kort dash-oppsett",
    "aria-labelledby": "oppsett-tittel" });
  // Statuslinjen står UTENFOR innholdet som tegnes på nytt, ellers ville
  // skjermleseren mistet meldingen i det øyeblikket den ble skrevet.
  const melding = el("p", { class: "oppsett-melding", role: "status" });
  const innholdsrot = el("div", { class: "oppsett-innhold" });
  rot.append(innholdsrot, melding);
  rot.hidden = true;
  const last = (tekst) => {
    hentJson("/v1/oppsett").then((d) => {
      const innhold = oppsettInnhold(d, ruter, ctx, last);
      if (!innhold) { rot.hidden = true; return; }
      sett(innholdsrot,
        el("h2", { id: "oppsett-tittel", text: innhold.tittel,
          tabindex: "-1" }),
        ...innhold.noder);
      rot.hidden = false;
      if (tekst) {
        melding.textContent = tekst;
        innholdsrot.querySelector("h2").focus();
      }
    }).catch((e) => {
      if (e instanceof UautorisertFeil) ctx.paaUautorisert();
      // Andre feil: blokken forblir som den er — dashbordet står uansett.
    });
  };
  last();
  return rot;
}

// EN FRAKOBLET POSTBOKS SIES DER MAN SER FØRST (27/11). Varselet på
// E-post-flaten nådde bare den som gikk dit; uten dette stoppet
// innhentingen stille til noen lurte på hvorfor det var tomt. Samme
// komponent som E-post-flaten — samme tekst, samme knapp. Ingen boks når
// alt er koblet til, og ingen når brukeren ikke kan se e-postkildene.
function postboksvarsel(hoved, ctx) {
  const rot = el("div", { class: "dash-postboks" });
  if (!(ctx.scopes || []).includes("epost:read")) return rot;
  // 256: firmaet har ikke E-post — da finnes det ingen postboks å melde om.
  if (!harTjeneste(ctx, "epost")) return rot;
  const minRute = visningsToken(hoved);
  const eier = () => erGjeldendeVisning(hoved, minRute);
  hentJson("/v1/epost/kilder").then((d) => {
    if (!eier()) return;
    const v = frakobletVarsel(d.kilder || [],
      (ctx.scopes || []).includes("epost:kilde:administrer"), ctx, eier);
    if (v) sett(rot, v);
  }).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert();
    // Andre feil: ingen boks — dashbordet står uansett.
  });
  return rot;
}

// NESTE LOVPÅLAGTE FRIST (237/238). Fristvakten er det kunden betaler for
// (eier 27/11), så den står ØVERST på dashbordet: én linje med neste
// frist, hvor mange som kommer de neste 30 dagene, og hva som er forfalt.
// Har firmaet ikke satt den opp, er linjen veien dit — to trykk.
// Feiler hentingen, står ingenting: dashbordet er der uansett.
export function fristkort(hoved, ctx) {
  const rot = el("div", { class: "dash-frist" });
  if (!(ctx.scopes || []).includes("decisions:read")) return rot;
  if (!harTjeneste(ctx, "lovfrister")) return rot;
  const minRute = visningsToken(hoved);
  hentJson("/v1/lovfrister").then((d) => {
    if (!erGjeldendeVisning(hoved, minRute)) return;
    const lenke = (nokkel) => el("a", { class: "lenkeknapp",
      href: "#/lovfrister", text: t(nokkel) });
    if (!d.profil) {
      sett(rot, el("div", { class: "banner info dash-fristlinje" },
        el("span", { text: t("ui.dashbord.frist.start") }),
        lenke("ui.dashbord.frist.start_knapp")));
      return;
    }
    const idag = new Date();
    const dager = (iso) => {
      const [a, m, dd] = iso.slice(0, 10).split("-").map(Number);
      return Math.round((Date.UTC(a, m - 1, dd) - Date.UTC(idag.getFullYear(),
        idag.getMonth(), idag.getDate())) / 86400000);
    };
    const aapne = (d.frister || []).filter((f) => f.status === "apen");
    const forfalt = aapne.filter((f) => dager(f.frist) < 0).length;
    const neste = aapne.find((f) => dager(f.frist) >= 0);
    const snart = aapne.filter((f) => {
      const n = dager(f.frist); return n >= 0 && n <= 30;
    }).length;
    const dato = (iso) => iso.slice(0, 10).split("-").reverse().join(".");
    const deler = [];
    if (forfalt) {
      deler.push(el("span", { class: "merke stopp",
        text: t("ui.dashbord.frist.forfalt").replace("{n}", String(forfalt)) }));
    }
    deler.push(el("span", {}, neste
      ? el("strong", { text: `${dato(neste.frist)} · ${neste.tittel}` })
      : t("ui.lovfrister.ingen_neste")));
    if (neste) {
      deler.push(el("span", { class: "muted",
        text: t("ui.dashbord.frist.snart").replace("{n}", String(snart)) }));
    }
    sett(rot, el("div", { class: `banner ${forfalt ? "fare" : "info"}`
      + " dash-fristlinje" },
      el("span", { class: "dash-fristtekst" },
        el("span", { class: "muted", text: t("ui.dashbord.frist.neste") }),
        ...deler),
      lenke("ui.dashbord.frist.se_alle")));
  }).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert();
  });
  return rot;
}

// 256: KUNDENS FORSIDE. Tjenestene firmaet har, som store valg — ett
// trykk til hver. Beslutningstall, unntakskø og moduloppsett hører til
// tjenester hun ikke har, og en forside full av nuller er ingen forside.
const SNARVEIER = ["lovfrister", "kundevakt", "epost", "kundeservice",
  "kundetilbud", "utestaende", "pengeflyt", "jobber", "kontosjekk", "avtaler", "avvik", "risiko", "gdpr", "ansatte", "moter", "brevmaler", "beredskap", "firmavakt", "tilskuddsvakt", "anbudsvakt", "innsynsvakt"];

// HVA SOM VENTER, PÅ KORTET (eier 3/12: «brukervennlig dashboard»). Et
// kort som bare sier hva tjenesten ER, må åpnes for å vite om det er noe
// der. Vaktene og Kundeservice sier det selv: «3 nye», «Ingen nye» eller
// «Ikke satt opp» — og da heter lenken «Sett opp».
// Hvert kort spør for seg. Feiler ett, står kortet som før.
const VAKTKORT = ["firmavakt", "tilskuddsvakt", "anbudsvakt", "innsynsvakt"];

function kortstatus(n, ctx) {
  if (VAKTKORT.includes(n)) {
    return hentJson(`/v1/${n}`).then((d) => {
      if (!d.profil) return { oppsett: true };
      const nye = (d.treff || []).filter((x) => x.status === "ny").length;
      return { antall: nye, tekst: nye ? "ui.start.nye" : "ui.start.ingen_nye" };
    });
  }
  if (n === "kundetilbud") {
    // 270: tilbudene som er sendt og venter på kundens svar.
    return hentJson("/v1/kundetilbud").then((d) => {
      const venter = Number((d.sammendrag || {}).venter) || 0;
      return { antall: venter,
        tekst: venter ? "ui.start.venter_svar" : "ui.start.ingen_venter" };
    });
  }
  if (n === "avtaler") {
    // 272: avtalene der siste dag for oppsigelse er innen 60 dager —
    // samme vindu som det første varselet.
    return hentJson("/v1/lisens").then((d) => {
      const aktive = (d.lisenser || []).filter((a) => a.status === "aktiv");
      if (!aktive.length) return { oppsett: true };
      const snart = aktive.filter((a) => a.dogn_til_beslutning >= 0
        && a.dogn_til_beslutning <= 60).length;
      return { antall: snart,
        tekst: snart ? "ui.start.frist_snart" : "ui.start.ingen_frist_snart" };
    });
  }
  if (n === "avvik") {
    // 274: lederen ser hvor mange avvik som venter. En ansatt ser ikke
    // registeret, og kortet hennes sier derfor ingenting om det.
    if (!(ctx.scopes || []).includes("security:read")) return null;
    return hentJson("/v1/hms").then((d) => {
      if (!(d.sammendrag || {}).har_krav) return { oppsett: true };
      const apne = (d.avvik || []).filter((a) => a.status === "apen").length;
      return { antall: apne,
        tekst: apne ? "ui.start.apne" : "ui.start.ingen_apne" };
    });
  }
  if (n === "utestaende") {
    // 278: fakturaene som er forfalt og ikke betalt.
    return hentJson("/v1/utestaende").then((d) => {
      if (!(d.fakturaer || []).length) return { oppsett: true };
      const forfalte = Number((d.sammendrag || {}).forfalte) || 0;
      return { antall: forfalte,
        tekst: forfalte ? "ui.start.forfalte" : "ui.start.ingen_forfalte" };
    });
  }
  if (n === "kontosjekk") {
    // 282: kontonumre som er ført inn og ikke kontrollert.
    if (!(ctx.scopes || []).includes("okonomi:read")) return null;
    return hentJson("/v1/kontosjekk").then((d) => {
      const s = d.sammendrag || {};
      if (!s.leverandorer) return { oppsett: true };
      return { antall: s.ikke_kontrollert || 0,
        tekst: s.ikke_kontrollert ? "ui.start.ikke_kontrollert"
          : "ui.start.alle_kontrollert" };
    });
  }
  if (n === "jobber") {
    // 281: aktive jobber som er over fristen. Bare den som ser økonomien.
    if (!(ctx.scopes || []).includes("okonomi:read")) return null;
    return hentJson("/v1/jobber").then((d) => {
      const s = d.sammendrag || {};
      if (!(d.jobber || []).length) return { oppsett: true };
      if (s.over_fristen) {
        return { antall: s.over_fristen, tekst: "ui.start.over_fristen" };
      }
      return { antall: s.aktive || 0,
        tekst: s.aktive ? "ui.start.aktive_jobber"
          : "ui.start.ingen_aktive_jobber" };
    });
  }
  if (n === "ansatte") {
    // 283: steg på sjekklistene som gjenstår. Bare administratoren.
    if (!(ctx.scopes || []).includes("security:read")) return null;
    return hentJson("/v1/ansatte").then((d) => {
      const s = d.sammendrag || {};
      if (!s.aktive) return { oppsett: true };
      if (s.over_fristen) {
        return { antall: s.over_fristen, tekst: "ui.start.over_fristen" };
      }
      return { antall: s.gjenstaar || 0,
        tekst: s.gjenstaar ? "ui.start.steg_gjenstaar"
          : "ui.start.alt_gjort" };
    });
  }
  if (n === "pengeflyt") {
    // 288: rekker pengene de neste åtte ukene? Bare administratoren.
    if (!(ctx.scopes || []).includes("security:read")) return null;
    return hentJson("/v1/pengeflyt").then((d) => {
      const s = d.sammendrag || {};
      if (!s.har_saldo) return { oppsett: true };
      return { antall: s.under_null ? 1 : 0,
        tekst: s.under_null ? "ui.start.under_null"
          : "ui.start.pengene_rekker" };
    });
  }
  if (n === "brevmaler") {
    // 287: hvor mange maler firmaet har.
    return hentJson("/v1/brevmaler").then((d) => {
      const s = d.sammendrag || {};
      if (!s.maler) return { oppsett: true };
      // Et antall maler er ikke noe som venter: rolig tekst, ikke merke.
      return { antall: 0, n: s.maler, tekst: "ui.start.maler_klare" };
    });
  }
  if (n === "moter") {
    // 286: oppgavene fra møtene som gjenstår.
    return hentJson("/v1/moter").then((d) => {
      const s = d.sammendrag || {};
      if (!s.moter) return { oppsett: true };
      if (s.over_fristen) {
        return { antall: s.over_fristen, tekst: "ui.start.over_fristen" };
      }
      return { antall: s.apne || 0,
        tekst: s.apne ? "ui.start.oppgaver_gjenstaar"
          : "ui.start.alt_gjort" };
    });
  }
  if (n === "beredskap") {
    // 280: lista finnes ikke ennå, eller bør sees over.
    return hentJson("/v1/beredskap").then((d) => {
      const s = d.sammendrag || {};
      if (!s.punkter) return { oppsett: true };
      return { antall: s.boer_sees_over ? 1 : 0,
        tekst: s.boer_sees_over ? "ui.start.boer_sees_over"
          : "ui.start.sett_over" };
    });
  }
  if (n === "gdpr") {
    // 279: forespørsler som venter på svar. Bare administratoren ser dem.
    if (!(ctx.scopes || []).includes("security:read")) return null;
    return hentJson("/v1/gdpr").then((d) => {
      const s = d.sammendrag || {};
      // 285: et brudd som ikke er avgjort, haster mest (72 timer).
      if (s.brudd_apne) {
        return { antall: s.brudd_apne, tekst: "ui.start.brudd_venter" };
      }
      if (s.over_fristen) {
        return { antall: s.over_fristen, tekst: "ui.start.over_fristen" };
      }
      return { antall: s.apne || 0,
        tekst: s.apne ? "ui.start.venter_svar" : "ui.start.ingen_venter" };
    });
  }
  if (n === "risiko") {
    // 275: åpne risikoer på høyeste nivå (sannsynlighet × konsekvens ≥ 6).
    return hentJson("/v1/risiko").then((d) => {
      const alle = d.risikoer || [];
      if (!alle.length) return { oppsett: true };
      const hoye = alle.filter((r) => r.status === "apen"
        && r.sannsynlighet * r.konsekvens >= 6).length;
      return { antall: hoye,
        tekst: hoye ? "ui.start.hoy_risiko" : "ui.start.ingen_hoy_risiko" };
    });
  }
  if (n === "kundeservice") {
    return hentJson("/v1/kundeservice").then((d) => {
      const apne = Number((d.sammendrag || {}).apne) || 0;
      return { antall: apne,
        tekst: apne ? "ui.start.apne" : "ui.start.ingen_apne" };
    });
  }
  return null;
}

// «I DAG» (eier 27/12: «profesjonelt kundepanel»). Flisene under sier hva
// firmaet HAR; denne bolken sier hva som VENTER — bare det, ett tall per
// kort, i menyens rekkefølge. Er ingenting ventende, sier den det i én
// setning. Hvert kort er én lenke rett til siden.
function sideikon(n, storrelse = 20) {
  return MENYIKON[n]
    ? el("span", { class: "start-ikon" }, ikon(MENYIKON[n], { storrelse }))
    : el("span", { class: "start-ikon" });
}

function idagKort(n, x) {
  const mal = t(x.tekst);
  const medTall = mal.startsWith("{n} ");
  const tall = String(x.n ?? x.antall);
  // ÉN RAD, ÉN KNAPP (eier 28/12: «profesjonell side»): hva det gjelder,
  // hvor mye som venter, og veien dit — hele raden er lenken.
  return el("li", { "data-side": n },
    el("a", { class: "idag-kort", href: `#/${n}` },
      sideikon(n),
      el("span", { class: "idag-tekst" },
        el("span", { class: "idag-hvor", text: t(`ui.nav.${n}`) }),
        el("span", { class: "idag-linje" },
          medTall ? el("strong", { class: "idag-tall", text: tall }) : null,
          medTall ? " " : null,
          el("span", { class: "idag-hva",
            text: medTall ? mal.slice(4) : mal.replace("{n}", tall) }))),
      el("span", { class: "idag-gaa", "aria-hidden": "true",
        text: t("ui.start.aapne") })));
}

// FRISTENE I EN EGEN KOLONNE (28/12). De fire neste lovpålagte fristene
// som en liten kalender: dag og måned til venstre, hva det er og hvor
// lenge til. Forfalte står først og er røde. Har firmaet ikke satt opp
// fristene, er panelet veien dit. Feiler hentingen, står panelet tomt.
function fristpanel(hoved, ctx) {
  const rot = el("section", { class: "start-frister", hidden: "",
    "aria-labelledby": "start-frister-t" });
  if (!(ctx.scopes || []).includes("decisions:read")) return rot;
  if (!harTjeneste(ctx, "lovfrister")) return rot;
  const minRute = visningsToken(hoved);
  const hode = el("h2", { id: "start-frister-t",
    text: t("ui.start.frister") });
  const alle = () => el("a", { class: "lenkeknapp", href: "#/lovfrister",
    text: t("ui.dashbord.frist.se_alle") });
  hentJson("/v1/lovfrister").then((d) => {
    if (!erGjeldendeVisning(hoved, minRute)) return;
    rot.hidden = false;
    if (!d.profil) {
      sett(rot, hode,
        el("p", { class: "muted", text: t("ui.dashbord.frist.start") }),
        el("a", { class: "lenkeknapp", href: "#/lovfrister",
          text: t("ui.dashbord.frist.start_knapp") }));
      return;
    }
    const naa = new Date();
    const dager = (iso) => {
      const [a, m, dd] = iso.slice(0, 10).split("-").map(Number);
      return Math.round((Date.UTC(a, m - 1, dd) - Date.UTC(naa.getFullYear(),
        naa.getMonth(), naa.getDate())) / 86400000);
    };
    const aapne = (d.frister || []).filter((f) => f.status === "apen")
      .sort((a, b) => a.frist.localeCompare(b.frist)).slice(0, 4);
    if (!aapne.length) {
      sett(rot, hode,
        el("p", { class: "muted", text: t("ui.lovfrister.ingen_neste") }),
        alle());
      return;
    }
    const sprak = document.documentElement.lang || "nb";
    const rader = aapne.map((f) => {
      const n = dager(f.frist);
      const [a, m, dd] = f.frist.slice(0, 10).split("-").map(Number);
      const mnd = new Date(Date.UTC(a, m - 1, dd)).toLocaleDateString(sprak,
        { month: "short", timeZone: "UTC" }).replace(".", "");
      const naar = n < 0 ? t("ui.start.frist_forfalt")
        : n === 0 ? t("ui.start.frist_idag")
          : n === 1 ? t("ui.start.frist_imorgen")
            : t("ui.start.frist_om").replace("{n}", String(n));
      return el("li", { class: n < 0 ? "start-frist forfalt" : "start-frist" },
        el("span", { class: "start-frist-dato", "aria-hidden": "true" },
          el("strong", { text: String(dd) }), el("span", { text: mnd })),
        el("span", { class: "start-frist-tekst" },
          el("span", { class: "start-frist-hva", text: f.tittel }),
          el("span", { class: "start-frist-naar",
            text: `${f.frist.slice(0, 10).split("-").reverse().join(".")} · ${naar}` })));
    });
    sett(rot, hode, el("ul", { class: "start-fristliste" }, ...rader), alle());
  }).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert();
  });
  return rot;
}

function tjenestekort(hoved, ctx) {
  const ruter = new Set(byggRuter(ctx).map((r) => r.nokkel));
  const minRute = visningsToken(hoved);
  const sider = SNARVEIER.filter((n) => ruter.has(n));
  const idagListe = el("ul", { class: "idag-liste" });
  const idagTom = el("p", { class: "muted idag-tom", text: t("ui.laster") });
  const idag = el("section", { class: "idag", "aria-labelledby": "idag-t" },
    el("h2", { id: "idag-t", text: t("ui.start.idag") }), idagTom, idagListe);
  const leggIIdag = (n, x) => {
    const li = idagKort(n, x);
    const nr = sider.indexOf(n);
    const etter = [...idagListe.children]
      .find((k) => sider.indexOf(k.dataset.side) > nr);
    idagListe.insertBefore(li, etter || null);
    idagTom.hidden = true;
  };
  const lop = [];
  const ikkeListe = el("div", { class: "start-kortliste start-ikke-liste" });
  const ikke = el("section", { class: "start-ikke", hidden: "",
    "aria-labelledby": "start-ikke-t" },
    el("h2", { id: "start-ikke-t", text: t("ui.start.ikke_i_bruk") }), ikkeListe);
  const kort = sider.map((n) => {
    let artikkel = null;
    const venter = kortstatus(n, ctx);
    // Bare kortene som HAR et tall, holder av plass til det.
    const status = venter ? el("p", { class: "start-status" }) : null;
    const lenke = el("a", { class: "lenkeknapp", href: `#/${n}`,
      text: t("ui.start.aapne"),
      "aria-label": `${t("ui.start.aapne")}: ${t(`ui.nav.${n}`)}` });
    const lop_ = venter?.then((x) => {
      if (!erGjeldendeVisning(hoved, minRute)) return;
      if (x.oppsett) {
        // IKKE TATT I BRUK står for seg, nederst og kompakt (eier 27/12:
        // «profesjonelt og konsistent»): flisene over er det firmaet
        // bruker, ikke en vegg av «Ikke satt opp».
        ikkeListe.append(artikkel);
        ikke.hidden = false;
        sett(status, el("span", { class: "merke ukjent",
          text: t("ui.start.ikke_satt_opp") }));
        lenke.textContent = t("ui.start.sett_opp");
        lenke.setAttribute("aria-label",
          `${t("ui.start.sett_opp")}: ${t(`ui.nav.${n}`)}`);
        return;
      }
      const tekst = t(x.tekst).replace("{n}", String(x.n ?? x.antall));
      if (x.antall) leggIIdag(n, x);
      sett(status, x.antall
        ? el("span", { class: "merke unntak", text: tekst })
        : el("span", { class: "muted", text: tekst }));
    }).catch((e) => {
      if (e instanceof UautorisertFeil) ctx.paaUautorisert();
    });
    if (lop_) lop.push(lop_);
    artikkel = el("article", { class: "kort start-kort" },
      sideikon(n),
      el("h2", { text: t(`ui.nav.${n}`) }),
      el("p", { text: t(`ui.start.${n}`) }), status, lenke);
    return artikkel;
  });
  // Først når ALLE kortene har svart, vet vi at ingenting venter.
  Promise.all(lop).then(() => {
    if (!erGjeldendeVisning(hoved, minRute)) return;
    if (!idagListe.children.length) {
      idagTom.textContent = t("ui.start.idag_tom");
    }
  });
  // TO KOLONNER PÅ BRED SKJERM: det som venter til venstre, fristene til
  // høyre. Under står tjenestene firmaet bruker, som kompakte fliser.
  const ramme = el("div", { class: "start-ramme" },
    el("div", { class: "start-to" }, idag, fristpanel(hoved, ctx)),
    el("section", { class: "start-tjenester",
      "aria-labelledby": "start-tjenester-t" },
      el("h2", { id: "start-tjenester-t", text: t("ui.start.tjenester") }),
      el("div", { class: "start-kortliste" }, ...kort)), ikke);
  return ramme;
}

export function visOversikt(hoved, ctx) {
  if (harRenMeny(ctx) && !harTjeneste(ctx, "beslutninger")) {
    // Datoen står over tittelen: siden handler om I DAG.
    const dato = new Date().toLocaleDateString(
      document.documentElement.lang || "nb",
      { weekday: "long", day: "numeric", month: "long" });
    sett(hoved,
      el("p", { class: "start-dato",
        text: dato.charAt(0).toLocaleUpperCase() + dato.slice(1) }),
      ...flateHode(t("ui.oversikt.tittel"), t("ui.start.undertittel")),
      postboksvarsel(hoved, ctx),
      tjenestekort(hoved, ctx));
    return;
  }
  // KPI-kortene beholder heltside-semantikken de alltid har hatt: feiler
  // selve helsebildet, feiler siden — det er dashbordets rygg. De to
  // listene under er blokker med egne løp.
  sett(hoved,
    ...flateHode(t("ui.oversikt.tittel"), t("ui.oversikt.undertittel")),
    fristkort(hoved, ctx),
    postboksvarsel(hoved, ctx),
    oppsettBlokk(ctx),
    el("div", { class: "dash-kpi" }));

  const kpi = hoved.querySelector(".dash-kpi");
  const lastKpi = () => {
    sett(kpi, el("p", { class: "muted", text: t("ui.laster") }));
    hentJson("/v1/oversikt").then((d) => {
      sett(kpi,
        el("div", { class: "cards" },
          stat("tillat", d.tillatt, t("ui.oversikt.tillatt")),
          stat("stopp", d.stoppet, t("ui.oversikt.stoppet")),
          stat("unntak", d.unntak, t("ui.oversikt.unntak")),
          stat("", d.totalt, t("ui.oversikt.totalt"))),
        el("p", { class: "muted" },
          `${t("ui.oversikt.oppdatert")}: `, Tidspunkt(d.vindu_slutt),
          ` (${d.tidssone})`),
        el("p", { class: "legend muted",
          text: t("ui.oversikt.telling_note") }));
    }).catch((e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert(); return; }
      // 403 er en tilstand PÅ flaten, aldri en innlogging (speiler medStatus).
      if (e instanceof IngenTilgangFeil) { sett(kpi, TilgangsVakt({})); return; }
      sett(kpi, Feiltilstand({ paaProvIgjen: lastKpi }));
    });
  };
  lastKpi();

  hoved.append(el("div", { class: "dash-grid" },
    blokk(ctx, t("ui.dashbord.varsler"),
      () => hentJson("/v1/unntak", { limit: 8, status: "apen" }),
      (d) => unntaksliste(d.saker || [])),
    blokk(ctx, t("ui.dashbord.aktivitet"),
      () => hentJson("/v1/beslutninger", { limit: 8 }),
      (d) => aktivitetsliste(d.rader || []))));
}
