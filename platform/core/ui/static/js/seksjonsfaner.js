// Seksjonsfaner — en lang flate blir faner (eiers krav 6/9: «unngå lange
// lister og deling med tabeller, bruk fanemeny»).
//
// 48 av flatene tegner innholdet sitt som en stabel av `section.kpi-kort`
// med hver sin `h2` inne i én `.kpi-kort-liste`: sammendrag, funn,
// prognoser, tiltak, poster, modeller — og så tre–fire skjemaer. På en
// telefon er det en rulle på flere skjermhøyder før den siste handlingen.
//
// Denne modulen rører IKKE flatene. Den ser på det de tegnet, og når en
// liste har minst `MINST` slike seksjoner, legger den en fanerad (WAI-ARIA
// tabs) foran lista og viser ÉN seksjon om gangen. Flatens egne
// `hidden`-paneler (skjemaer som åpnes fra en knapp) er ikke seksjoner i
// denne forstand: de var skjult da fanene ble bygget, og de får stå der
// flaten legger dem, uansett hvilken fane som er valgt.
//
// Tegnes flaten på nytt — og det gjør de fleste etter hver handling —
// bygges fanene på nytt av det som nå står der, og den valgte fanen
// huskes på TITTEL, ikke på node: noden er ny, tittelen er den samme.
//
// Ingen innerHTML (V6), ingen tekst utenom locale (ui.shell.seksjoner).
import { el } from "./dom.js";
import { t } from "./i18n.js";

const MINST = 3;
let teller = 0;

// Tittelen er seksjonens egen overskrift: `h2` i de fleste flatene, `h3`
// i de femten som nivådeler under en felles h2.
function overskrift(seksjon) {
  return seksjon.querySelector(":scope > h2, :scope > h3");
}

// En seksjon er ethvert direkte barn av lista som bærer sin egen
// overskrift: `section.kpi-kort` (lesedelene) og skjemaboksene med `h3`
// (skrivedelene). Et barn uten overskrift — detaljpanelet som fylles ved
// klikk, en kvitteringslinje — er ikke en fane og står der flaten la det.
// SEKSJONENE FANENE SELV SKJULTE TELLER MED (CodeRabbit). En flate som
// bytter en tabell inne i én seksjon utløser en ny tegning, og uten dette
// leddet ville de andre seksjonene — skjult av fanene, ikke av flaten —
// falt ut av settet, og faneraden krympet til den ene som sto framme.
function seksjonene(liste) {
  return [...liste.children].filter((n) =>
    n.nodeType === 1 && overskrift(n)
    && (!n.hidden || n.dataset.seksjonsfane === "skjult"));
}

function tittelFor(seksjon) {
  return (overskrift(seksjon).textContent || "").trim();
}

export function seksjonsfaner(hoved) {
  // Observatøren hentes fra dokumentets EGET vindu: i testriggen finnes
  // den på jsdom-vinduet, ikke som global, og en modul som leter i
  // globalen ville stille gjort ingenting nettopp der portene måler den.
  const vindu = hoved.ownerDocument && hoved.ownerDocument.defaultView;
  const Observator = (vindu && vindu.MutationObserver)
    || (typeof MutationObserver !== "undefined" ? MutationObserver : null);
  if (!Observator) return () => {};
  // Valgt tittel per liste-node. Flatene gjenbruker `kropp`-noden mellom
  // tegninger, så valget overlever en oppfrisking av innholdet.
  const valgt = new WeakMap();
  let travelt = false;
  let planlagt = false;

  function tegnListe(liste) {
    const seksjoner = seksjonene(liste);
    const gammel = liste.previousElementSibling;
    const harFaner = gammel && gammel.classList.contains("seksjonsfaner");
    if (seksjoner.length < MINST) {
      if (harFaner) gammel.remove();
      delete liste.dataset.faner;
      // Hovedknappen i sidetoppen pekte på en fane som ikke finnes lenger.
      if (hoved.querySelector(".kpi-kort-liste") === liste) {
        hoved.querySelector(":scope > .side-handling")?.remove();
      }
      for (const s of [...liste.children]) {
        if (s.nodeType === 1 && s.dataset.seksjonsfane === "skjult") {
          s.hidden = false; delete s.dataset.seksjonsfane;
        }
      }
      return;
    }
    const perSeksjon = seksjoner.map(tittelFor);
    // ÉN FANE PER TITTEL. «Modeller» (lista) og «Modeller» (skjemaet som
    // fyller den) er samme emne for brukeren; fanen viser begge.
    const titler = [...new Set(perSeksjon)];
    let aktiv = valgt.get(liste);
    // En flate kan si hvilken fane som skal stå framme FØRSTE gang
    // (`data-startfane="ja"`): Kundevakt åpner på firmaene hun følger,
    // ikke på et tomt skjema. Valget hun selv gjør etterpå, vinner.
    if (!titler.includes(aktiv)) {
      const start = seksjoner.findIndex((s) => s.dataset.startfane === "ja");
      aktiv = start >= 0 ? perSeksjon[start] : titler[0];
    }
    valgt.set(liste, aktiv);

    const merke = `seksjonsfaner${++teller}`;
    const knapper = [];
    const tablist = el("div", { class: "seksjonsfaner-liste", role: "tablist",
      "aria-label": t("ui.shell.seksjoner") });

    function vis(tittel, flyttFokus) {
      valgt.set(liste, tittel);
      travelt = true;
      try {
        seksjoner.forEach((s, i) => {
          const her = perSeksjon[i] === tittel;
          s.hidden = !her;
          s.dataset.seksjonsfane = her ? "vist" : "skjult";
        });
        titler.forEach((tt, i) => {
          const her = tt === tittel;
          knapper[i].setAttribute("aria-selected", her ? "true" : "false");
          knapper[i].setAttribute("tabindex", her ? "0" : "-1");
        });
        // TASTATURET MÅ INN I RADEN. Fanen som er løftet til hovedknappen,
        // er skjult på bred skjerm; står den valgt, er radens eneste
        // tabulatorstopp usynlig, og ingen fane kan nås med Tab. Da er
        // også den første vanlige fanen et stopp — uansett bredde, så
        // regelen ikke avhenger av når vinduet sist endret størrelse.
        const valgtKnapp = knapper[titler.indexOf(tittel)];
        if (valgtKnapp?.dataset.handling === "ja") {
          knapper.find((k) => k.dataset.handling !== "ja")
            ?.setAttribute("tabindex", "0");
        }
        if (flyttFokus) knapper[titler.indexOf(tittel)].focus();
      } finally { travelt = false; }
    }

    seksjoner.forEach((s, i) => {
      if (!s.id) s.id = `${merke}-panel-${i}`;
      s.setAttribute("role", "tabpanel");
      s.setAttribute("aria-labelledby",
        `${merke}-fane-${titler.indexOf(perSeksjon[i])}`);
    });
    titler.forEach((tittel, i) => {
      const faneId = `${merke}-fane-${i}`;
      const paneler = seksjoner.filter((s, j) => perSeksjon[j] === tittel)
        .map((s) => s.id).join(" ");
      const kn = el("button", { type: "button", class: "seksjonsfane",
        id: faneId, role: "tab", "aria-controls": paneler, text: tittel });
      // DEN VALGTE FANEN SKAL SYNES: på telefon ruller raden sidelengs,
      // og en fane valgt utenfor kanten så ut som om ingenting skjedde.
      kn.addEventListener("click", () => {
        vis(tittel, false);
        kn.scrollIntoView?.({ block: "nearest", inline: "center" });
      });
      kn.addEventListener("keydown", (e) => {
        let ny = null;
        let steg = 1;
        if (e.key === "ArrowRight") ny = (i + 1) % titler.length;
        else if (e.key === "ArrowLeft") {
          ny = (i - 1 + titler.length) % titler.length; steg = -1;
        } else if (e.key === "Home") ny = 0;
        else if (e.key === "End") { ny = titler.length - 1; steg = -1; }
        if (ny === null) return;
        e.preventDefault();
        // En fane som er flyttet til hovedknappen i sidetoppen, er skjult på
        // bred skjerm: piltastene hopper over den.
        for (let n = 0; n < titler.length && erSkjult(knapper[ny]); n++) {
          ny = (ny + steg + titler.length) % titler.length;
        }
        vis(titler[ny], true);
      });
      knapper.push(kn);
      tablist.append(kn);
    });

    const rad = el("div", { class: "seksjonsfaner" }, tablist);
    // FOKUS FØLGER MED OVER EN NY TEGNING (CodeRabbit). Sto tastaturet på
    // en fane da flaten tegnet om, er den knappen borte fra dokumentet og
    // fokus faller til <body>. Den valgte fanen i den nye raden tar over.
    const aktivtElement = liste.ownerDocument.activeElement;
    const fokusTittel = harFaner && gammel.contains(aktivtElement)
      ? (aktivtElement.textContent || "").trim() : null;
    if (harFaner) gammel.replaceWith(rad);
    else liste.before(rad);
    liste.dataset.faner = "ja";
    hovedknapp(liste, seksjoner, perSeksjon, titler, knapper, vis);
    vis(aktiv, false);
    if (fokusTittel !== null) {
      // Samme fane som før om den finnes, ellers den valgte.
      const i = titler.indexOf(fokusTittel);
      knapper[i >= 0 ? i : titler.indexOf(aktiv)].focus();
    }
  }

  // ÉN HOVEDKNAPP ØVERST TIL HØYRE (eier 27/12): «Nytt tilbud», «Ny
  // faktura», «Meld avvik». Det er fanen som lager noe nytt, løftet opp i
  // sidetoppen så den står på samme sted på hver side. Seksjonen kjennes
  // på overskriftens id (`…-ny-t`, `…-nytt-t`, `…-meld-t`); fanen står
  // fortsatt i raden for den smale flaten og for skjermleseren.
  function hovedknapp(liste, seksjoner, perSeksjon, titler, knapper, vis) {
    if (hoved.querySelector(".kpi-kort-liste") !== liste) return;
    const tittel1 = hoved.querySelector(":scope > h1");
    const gammel = hoved.querySelector(":scope > .side-handling");
    const nr = seksjoner.findIndex((sek) =>
      sek.dataset.hovedknapp !== "nei"
      && /-(ny|nytt|meld)-t$/.test(overskrift(sek).id || ""));
    // Seksjonen merkes også: overskriften dens er den eneste som sier hva
    // skjemaet er når fanen er skjult, så stilarket lar den stå synlig.
    seksjoner.forEach((sek, i) => {
      if (tittel1 && nr >= 0 && perSeksjon[i] === perSeksjon[nr]) {
        sek.dataset.handling = "ja";
      } else delete sek.dataset.handling;
    });
    if (!tittel1 || nr < 0) { gammel?.remove(); return; }
    const tittel = perSeksjon[nr];
    knapper[titler.indexOf(tittel)].dataset.handling = "ja";
    // Sto fokus på den gamle knappen da flaten tegnet om, skal det stå på
    // den nye — ellers faller tastaturbrukeren tilbake til toppen av siden.
    const haddeFokus = !!gammel
      && gammel.contains(hoved.ownerDocument.activeElement);
    const knapp = el("button", { type: "button", class: "knapp primar",
      text: tittel });
    knapp.addEventListener("click", () => {
      vis(tittel, false);
      seksjoner[nr].querySelector("input, select, textarea")?.focus();
    });
    const boks = el("div", { class: "side-handling" }, knapp);
    if (gammel) gammel.replaceWith(boks); else tittel1.before(boks);
    if (haddeFokus) knapp.focus();
  }
  function erSkjult(knapp) {
    if (knapp.dataset.handling !== "ja" || !vindu?.getComputedStyle) return false;
    return vindu.getComputedStyle(knapp).display === "none";
  }
  function tegn() {
    if (!hoved.isConnected) return;
    travelt = true;
    try {
      const lister = [...hoved.querySelectorAll(".kpi-kort-liste")];
      for (const liste of lister) tegnListe(liste);
      // En fanerad som mistet lista si (flaten byttet innhold) skal bort.
      for (const rad of hoved.querySelectorAll(".seksjonsfaner")) {
        const neste = rad.nextElementSibling;
        if (!neste || !neste.classList.contains("kpi-kort-liste")) rad.remove();
      }
    } finally {
      mo.takeRecords();
      travelt = false;
    }
  }

  function planlegg() {
    if (travelt || planlagt) return;
    planlagt = true;
    queueMicrotask(() => { planlagt = false; tegn(); });
  }

  const mo = new Observator(planlegg);
  mo.observe(hoved, { childList: true, subtree: true });
  return () => mo.disconnect();
}
