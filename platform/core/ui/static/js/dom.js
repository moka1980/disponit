// Trygg DOM-bygging (klarsignal V6): API- og locale-tekst går ALLTID inn som
// tekstnode via `text:` eller barn — ALDRI innerHTML. Det finnes ingen
// innerHTML-vei i dette modultreet; en statisk grep-port håndhever det.

export function el(tag, attrs = {}, ...barn) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;      // eneste vei for dynamisk tekst
    else if (k === "html") throw new Error("innerHTML er forbudt (V6)");
    else n.setAttribute(k, v === true ? "" : String(v));
  }
  for (const b of barn.flat()) {
    if (b == null || b === false) continue;
    n.append(b.nodeType ? b : document.createTextNode(String(b)));
  }
  return n;
}

// Tøm og sett nytt innhold uten innerHTML.
export function sett(node, ...barn) {
  node.replaceChildren();
  for (const b of barn.flat()) {
    if (b == null || b === false) continue;
    node.append(b.nodeType ? b : document.createTextNode(String(b)));
  }
  return node;
}


// --------------------------------------------------------------------
// IKONER.
// --------------------------------------------------------------------
//
// `el()` bruker `createElement`, som ikke kan lage SVG — et `<svg>` laget
// slik havner i HTML-navnerommet og tegnes ikke. Derfor denne egne veien.
//
// EMOJI ER IKKE IKONER. De er skriftavhengige, ser forskjellige ut på
// hver plattform, kan ikke styres av designtokens, og leses opp med sitt
// eget navn av skjermlesere. Et navigasjonsikon skal være en vektor.
//
// STIENE STÅR I EN TABELL HER, ikke i kallet: en `d`-attributt som kommer
// utenfra ville vært en vei til vilkårlig SVG i dokumentet, og det er
// nøyaktig den døra V6 stengte for HTML.
const SVGNS = "http://www.w3.org/2000/svg";

export const IKONSTIER = {
  // Alle 24×24, `stroke`-baserte, samme visuelle vekt.
  oversikt: "M3 12h6v9H3zM10 3h4v18h-4zM15 8h6v13h-6z",
  moduler: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  varsler: "M12 3a6 6 0 0 0-6 6v4l-2 3h16l-2-3V9a6 6 0 0 0-6-6zM9 19a3 3 0 0 0 6 0",
  mer: "M5 12h.01M12 12h.01M19 12h.01",
  // 256: kundens rene meny har tjenestene sine nederst på telefonen.
  frister: "M5 5h14v15H5zM5 10h14M9 3v4M15 3v4",
  vakt: "M12 3l8 3v6c0 4.5-3.4 7.7-8 9-4.6-1.3-8-4.5-8-9V6z",
  // Venstremenyen i kundens panel (27/12): ett ikon per side, samme strek.
  firma: "M4 21V5l8-2v18M12 9h8v12M2 21h20M8 8h.01M8 12h.01M8 16h.01M16 13h.01M16 17h.01",
  oye: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  brev: "M3 6h18v12H3zM3 7l9 6 9-6",
  samtale: "M4 5h16v11H9l-5 4z",
  dokument: "M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5",
  koffert: "M3 8h18v12H3zM9 8V5h6v3M3 13h18",
  kvittering: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  kurve: "M3 20h18M5 16l4-5 4 3 6-8",
  hake: "M12 3l8 3v6c0 4.5-3.4 7.7-8 9-4.6-1.3-8-4.5-8-9V6zM9 12l2 2 4-4",
  avtale: "M6 3h12v18H6zM9 8h6M9 12h6M9 16h3",
  folk: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M17 11a3 3 0 1 0-1-5.8M18 14.5a5.5 5.5 0 0 1 3.5 5.5",
  mote: "M5 5h14v15H5zM5 10h14M9 3v4M15 3v4M9 15l2 2 4-4",
  mal: "M5 4h14v16H5zM9 9h6M9 13h6M9 17h2",
  varseltrekant: "M12 4l9 16H3zM12 10v4M12 17h.01",
  puls: "M3 12h4l3-7 4 14 3-7h4",
  laas: "M6 11h12v9H6zM9 11V8a3 3 0 0 1 6 0v3",
  sok: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
  telefon: "M6 3h4l1 5-2 1a12 12 0 0 0 6 6l1-2 5 1v4a2 2 0 0 1-2 2C10 21 3 14 3 5a2 2 0 0 1 2-2z",
};

// Hvilket ikon hver side har i venstremenyen. En side uten rad her får
// ikke noe ikon — menyen virker like fullt.
export const MENYIKON = {
  oversikt: "oversikt", lovfrister: "frister", varsler: "varsler", firma: "firma",
  kundeadmin: "firma",
  kundevakt: "oye", epost: "brev", kundeservice: "samtale", kundetilbud: "dokument",
  jobber: "koffert", utestaende: "kvittering", pengeflyt: "kurve", kontosjekk: "hake",
  avtaler: "avtale", ansatte: "folk", moter: "mote", brevmaler: "mal",
  avvik: "varseltrekant", risiko: "puls", gdpr: "laas", beredskap: "telefon",
  firmavakt: "vakt", anbudsvakt: "vakt", tilskuddsvakt: "vakt", innsynsvakt: "vakt",
};

// `aria-hidden` fordi ikonet ALDRI står alene: hver oppføring bærer sin
// egen tekst ved siden av (skillens `nav-label-icon`), og et ikon som
// også leses opp ville sagt det samme to ganger.
export function ikon(navn, { storrelse = 24 } = {}) {
  const d = IKONSTIER[navn];
  if (!d) throw new Error(`ukjent ikon: ${navn}`);
  const s = document.createElementNS(SVGNS, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("width", String(storrelse));
  s.setAttribute("height", String(storrelse));
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "1.75");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("aria-hidden", "true");
  s.setAttribute("focusable", "false");
  s.classList.add("ikon");
  const p = document.createElementNS(SVGNS, "path");
  p.setAttribute("d", d);
  s.append(p);
  return s;
}
