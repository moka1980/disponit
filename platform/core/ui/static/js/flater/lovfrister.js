// LOVPÅLAGTE FRISTER (237) — Frist- og pliktvakten, fase 1.
//
// Eier 27/11: kjernen kunden betaler for er «Frist- og pliktvakt». Flaten
// svarer på ÉN ting først: hva må gjøres, og når? Derfor står fristene
// øverst (produktet), og firmaets opplysninger under (administrasjon) —
// eiers prinsipp om færrest klikk til produktet.
//
// FØRSTE GANG er det motsatt: uten opplysninger finnes det ingen frister,
// så oppsettet ER produktet. Én linje: org.nr. og «Hent fra
// Enhetsregisteret». Forslaget vises som tre valg hun kan rette, og ÉN
// primærknapp lagrer og lager fristene.
//
// FRISTENE BOR I M-21 (pliktregisteret): varslene 30/7/1 døgn før, i appen
// og på e-post, kommer derfra. «Marker som levert» er M-21s kvittering —
// samme dør, samme regel (en frist lukkes aldri av at tiden går).
//
// IKKE EN LANG LISTE: de neste 90 dagene står fram, resten av året ligger
// sammenklappet bak én knapp.
import { el, sett } from "../dom.js";
import { t } from "../i18n.js";
import { ApiFeil, UautorisertFeil, hentLovfrister, lagreLovfrister,
         slaaOppOrgnr, leverFrist, bortfallPlikt, leggTilEgenFrist,
         lagKalenderlenke, slettKalenderlenke, overtaFrister,
         settFristansvar, hentFristrapport, lastOppKvittering,
         hentKvittering, settUkesbrev, lastOppKvitteringsdel,
         fullforKvittering, nyIdempotensnokkel, hentMineFirmaer } from "../api.js";
import { meldLive, firmabytteSkjema } from "../komponenter.js";
import { flateHode, utskriftslogo } from "./felles.js";

//: Organisasjonsformene et lite firma oftest har, som Enhetsregisterets
//: koder i SMÅ bokstaver: klientpakken er offentlig, og porten
//: `ingen organisasjonsformer i de offentlige ressursene` holder store
//: selskapsformer ute av den. Serveren tar imot og svarer med store.
//: Enhetsregisteret kan si andre; da står koden som et eget valg.
export const ORGFORMER = ["as", "enk", "asa", "nuf", "da", "ans", "sa"];
//: Bransjene kunden kan velge uten org.nr. — næringshovedgrupper (SN), og
//: frisør for seg fordi personallisten gjelder nettopp den. Plattformeieren
//: bestemmer hvilke PLIKTER som følger av en kode (Pliktkatalog); listen
//: her er bare standardens egne grupper, med navn i språkfilene.
export const BRANSJER = ["41", "43", "42", "45", "47", "49", "55", "56",
  "10", "62", "68", "69", "70", "71", "81", "85", "86", "96.02", "96"];
const NAER_DOGN = 90;
// FULLMAKTENE (245). Siden leses med `frist:read`. Å kvittere en frist er
// `frist:lever` — det har regnskapsføreren. Alt som STYRER fristvakten
// (egne frister, fordeling, kalenderlenke, firmaets opplysninger) er
// `bestilling:opprett`, som bare administratoren har. En knapp serveren
// svarer 403 på, vises ikke.
const kan = (ctx, scope) => (ctx.scopes || []).includes(scope);

// KVITTERINGEN SOM FIL (248/250). En fil over DELSTORRELSE sendes i deler
// og settes sammen på serveren — hver forespørsel er liten, så et bilde
// fra mobilen går gjennom uten egne grenser i ingressen. Taket på hele
// fila er serverens (4 MB) og sies HER, ved feltet, før noe sendes. Typen
// dømmes av serveren på innholdet; `accept` er bare en hjelp i velgeren.
export const MAKS_VEDLEGG = 4000000;
export const DELSTORRELSE = 150000;
const VEDLEGGSTYPER = "application/pdf,image/png,image/jpeg";

// FileReader, ikke `Blob.arrayBuffer()`: den finnes i hver nettleser som
// har en filvelger, også de eldre.
export function filTilB64(fil) {
  return new Promise((ja, nei) => {
    const Leser = globalThis.FileReader
      || (globalThis.window && globalThis.window.FileReader);
    const leser = new Leser();
    leser.onerror = () => nei(leser.error || new Error("fillesing"));
    leser.onload = () => {
      const b = new Uint8Array(leser.result);
      let ut = "";
      for (let i = 0; i < b.length; i += 0x8000) {
        ut += String.fromCharCode(...b.subarray(i, i + 0x8000));
      }
      ja(globalThis.btoa(ut));
    };
    leser.readAsArrayBuffer(fil);
  });
}

// Hele opplastingen: én forespørsel for en liten fil, deler for en stor.
export function lastOppFil(pliktId, fil) {
  if (fil.size <= DELSTORRELSE) {
    return filTilB64(fil).then((b64) => lastOppKvittering({
      plikt_id: pliktId, filnavn: fil.name, innhold_b64: b64 }));
  }
  const antall = Math.ceil(fil.size / DELSTORRELSE);
  // Samme generator som idempotensnøklene (uuid, eller reserven uten
  // `crypto`). Id-en skiller to opplastinger; den er ingen hemmelighet.
  const opplasting = nyIdempotensnokkel().replace(/[^A-Za-z0-9_-]/g, "")
    .padEnd(16, "0").slice(0, 64);
  // Én del om gangen: rekkefølgen er lik på serveren uansett, men
  // parallelle deler ville bare konkurrert om den samme linja.
  let kjede = Promise.resolve();
  for (let nr = 0; nr < antall; nr++) {
    const del = fil.slice(nr * DELSTORRELSE, (nr + 1) * DELSTORRELSE);
    kjede = kjede.then(() => filTilB64(del)).then((b64) =>
      lastOppKvitteringsdel({ plikt_id: pliktId, opplasting, nr,
        innhold_b64: b64 }));
  }
  return kjede.then(() => fullforKvittering({ plikt_id: pliktId, opplasting,
    antall, filnavn: fil.name }));
}

function lastNed(pliktId, ctx) {
  return hentKvittering(pliktId).then(({ blob, filnavn }) => {
    const url = URL.createObjectURL(blob);
    const a = el("a", { href: url, download: filnavn, hidden: true });
    globalThis.document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
  });
}

// Filvelgeren: [input, hjelpetekst]. `velg()` gir fila, eller `false` når
// den er for stor (og sier det), eller `null` når ingen er valgt.
function vedleggsfelt(id) {
  const inn = el("input", { id, type: "file", class: "felt-inp",
    accept: VEDLEGGSTYPER, "aria-describedby": `${id}-h` });
  const hjelp = el("span", { id: `${id}-h`, class: "muted lf-vedlegg-h",
    text: t("ui.lovfrister.vedlegg.hjelp") });
  const velg = () => {
    const fil = inn.files && inn.files[0];
    if (!fil) return null;
    if (fil.size > MAKS_VEDLEGG) {
      hjelp.textContent = t("ui.lovfrister.vedlegg.for_stor");
      hjelp.classList.remove("muted");
      inn.setAttribute("aria-invalid", "true");
      inn.focus();
      return false;
    }
    return fil;
  };
  return { inn, hjelp, velg };
}
const GJENTAKELSER = ["engang", "aarlig", "kvartalsvis", "manedlig"];

function dato(iso) {
  return iso ? iso.slice(0, 10).split("-").reverse().join(".") : "";
}

function dagerTil(iso, idag = new Date()) {
  const [a, m, d] = iso.slice(0, 10).split("-").map(Number);
  const frist = Date.UTC(a, m - 1, d);
  const naa = Date.UTC(idag.getFullYear(), idag.getMonth(), idag.getDate());
  return Math.round((frist - naa) / 86400000);
}

// Status som ORD, aldri bare farge (WCAG 1.4.1).
export function statusTekst(f, idag) {
  if (f.status === "lukket") return [t("ui.lovfrister.status.levert"), "tillat"];
  if (f.status === "bortfalt") return [t("ui.lovfrister.status.bortfalt"), "ukjent"];
  const n = dagerTil(f.frist, idag);
  if (n < 0) {
    return [t("ui.lovfrister.status.forfalt").replace("{n}", String(-n)), "stopp"];
  }
  if (n === 0) return [t("ui.lovfrister.status.i_dag"), "stopp"];
  if (n <= 7) {
    return [t("ui.lovfrister.status.om").replace("{n}", String(n)), "unntak"];
  }
  return [t("ui.lovfrister.status.om").replace("{n}", String(n)), "ukjent"];
}

function profilSkjema(d, ctx, etter) {
  const p = d.profil || {};
  const melding = el("p", { class: "melding", role: "status" });
  const orgnr = el("input", { id: "lf-orgnr", class: "felt-inp",
    inputmode: "numeric", autocomplete: "off",
    value: p.orgnummer || d.orgnummer_firma || "" });
  const hent = el("button", { type: "button", class: "knapp",
    text: t("ui.lovfrister.hent") });
  const form = el("select", { id: "lf-orgform", class: "felt-inp" });
  const leggTilForm = (stor) => {
    const kode = String(stor || "").toLowerCase();
    if (![...form.options].some((o) => o.value === kode)) {
      form.append(el("option", { value: kode,
        text: t(`ui.lovfrister.orgform.${kode}`, kode) }));
    }
  };
  ORGFORMER.forEach(leggTilForm);
  if (p.orgform) {
    leggTilForm(p.orgform); form.value = p.orgform.toLowerCase();
  }
  const mva = el("input", { type: "checkbox", id: "lf-mva" });
  mva.checked = !!p.mva;
  const ansatte = el("input", { type: "checkbox", id: "lf-ansatte" });
  ansatte.checked = !!p.ansatte;
  let kilde = p.kilde || "manuell";
  // NÆRINGSKODEN (242) avgjør hvilke bransjeplikter firmaet får. Den
  // kommer fra Enhetsregisteret, men kan rettes — navnet følger bare med
  // når koden er registerets.
  // BRANSJEN VELGES, den tastes ikke (eier 29/11: «jeg har ennå ikke org
  // nr»). Et firma som ikke er registrert ennå, har ingenting å slå opp og
  // kjenner ikke næringskoden sin — men det vet hva det driver med.
  // Enhetsregisterets kode legges til som eget valg når den finnes.
  let naeringNavn = p.naering_navn || null;
  const naering = el("select", { id: "lf-naering", class: "felt-inp",
    "aria-describedby": "lf-naering-h" },
    el("option", { value: "", text: t("ui.lovfrister.naering_ingen") }),
    ...BRANSJER.map((k) => el("option", { value: k,
      text: t(`ui.lovfrister.bransjevalg.${k.replace(".", "_")}`) })));
  const velgNaering = (kode, navn) => {
    if (kode && ![...naering.options].some((o) => o.value === kode)) {
      naering.append(el("option", { value: kode,
        text: navn ? `${navn} (${kode})` : kode }));
    }
    naering.value = kode || "";
    naeringNavn = navn || null;
  };
  velgNaering(p.naeringskode, p.naering_navn);
  naering.addEventListener("change", () => {
    const valgt = naering.options[naering.selectedIndex];
    naeringNavn = naering.value ? valgt.textContent : null;
  });
  // UNDER OPPSTART (247): bedriften er ikke registrert ennå. Da finnes
  // ingen lovpålagte frister, men en rekke steg i riktig rekkefølge.
  const oppstart = el("input", { type: "checkbox", id: "lf-oppstart",
    "aria-describedby": "lf-oppstart-h" });
  oppstart.checked = p.oppstart === true;
  const funnet = el("p", { class: "muted lf-funnet", hidden: true });

  let avSegSelv = false;
  hent.addEventListener("click", () => {
    const nr = orgnr.value.replace(/\s+/g, "");
    if (!/^[0-9]{9}$/.test(nr)) {
      melding.textContent = t("ui.lovfrister.feil.orgnr");
      orgnr.setAttribute("aria-invalid", "true");
      orgnr.focus(); return;
    }
    orgnr.removeAttribute("aria-invalid");
    hent.disabled = true;
    melding.textContent = t("ui.lovfrister.henter");
    slaaOppOrgnr(nr)
      .then((x) => {
        const f = x.forslag;
        leggTilForm(f.orgform);
        form.value = String(f.orgform || "").toLowerCase();
        mva.checked = !!f.mva;
        ansatte.checked = !!f.ansatte;
        velgNaering(f.naeringskode, f.naering_navn);
        kilde = "brreg";
        funnet.hidden = false;
        funnet.textContent = t("ui.lovfrister.funnet")
          .replace("{navn}", f.navn || nr)
          + (f.naering_navn ? ` · ${f.naering_navn}` : "");
        melding.textContent = t("ui.lovfrister.sjekk");
        meldLive(melding.textContent);
        // Fokus flyttes bare når HUN trykket — ikke når oppslaget gikk
        // av seg selv ved sidelasting.
        if (!avSegSelv) lagre.focus();
        avSegSelv = false;
      })
      .catch((e) => {
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t(e instanceof ApiFeil && e.status === 404
          ? "ui.lovfrister.feil.ikke_funnet" : "ui.lovfrister.feil.register");
      })
      .finally(() => { hent.disabled = false; });
  });
  // FØRSTE GANG, MED KJENT ORG.NR.: oppslaget går av seg selv. Hun kom
  // hit for å få fristene, og nummeret står der alt — da er «Hent» et
  // trykk som bare ber henne bekrefte det åpenbare.
  if (!d.profil && /^[0-9]{9}$/.test(orgnr.value)) {
    queueMicrotask(() => { avSegSelv = true; hent.click(); });
  }
  // Rører hun et valg selv, er opplysningene hennes, ikke registerets.
  for (const x of [form, mva, ansatte]) {
    x.addEventListener("change", () => { kilde = "manuell"; });
  }

  const lagre = el("button", { type: "submit", class: "knapp primar",
    text: t(d.profil ? "ui.lovfrister.lagre" : "ui.lovfrister.lag") });
  const skjema = el("form", { class: "lf-oppsett", novalidate: "" },
    el("div", { class: "lf-orgrad" },
      el("div", { class: "felt" },
        el("label", { for: "lf-orgnr", text: t("ui.lovfrister.orgnr") }), orgnr),
      hent),
    funnet,
    // TO VALG PÅ ÉN RAD, AVKRYSSINGENE PÅ NESTE (eiers bilde 1/12:
    // bransjen hang langt til høyre og «under oppstart» midt mellom
    // feltene). Hjelpeteksten står under det den forklarer.
    el("div", { class: "lf-valg" },
      el("div", { class: "felt" },
        el("label", { for: "lf-orgform", text: t("ui.lovfrister.orgform") }),
        form),
      el("div", { class: "felt" },
        el("label", { for: "lf-naering", text: t("ui.lovfrister.naering") }),
        naering,
        el("p", { id: "lf-naering-h", class: "hjelpetekst",
          text: t("ui.lovfrister.naering_hjelp") }))),
    el("div", { class: "lf-kryss" },
      el("label", { class: "avkryssing", for: "lf-mva" }, mva,
        el("span", { text: t("ui.lovfrister.mva") })),
      el("label", { class: "avkryssing", for: "lf-ansatte" }, ansatte,
        el("span", { text: t("ui.lovfrister.ansatte") })),
      el("label", { class: "avkryssing", for: "lf-oppstart" }, oppstart,
        el("span", { text: t("ui.lovfrister.oppstart") }))),
    el("p", { id: "lf-oppstart-h", class: "hjelpetekst",
      text: t("ui.lovfrister.oppstart_hjelp") }),
    el("div", { class: "knapperad" }, lagre), melding);
  skjema.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const nr = orgnr.value.replace(/\s+/g, "");
    if (nr && !/^[0-9]{9}$/.test(nr)) {
      melding.textContent = t("ui.lovfrister.feil.orgnr");
      orgnr.focus(); return;
    }
    const kode = naering.value;
    lagre.disabled = true;
    lagreLovfrister({ orgnummer: nr || null, orgform: form.value.toUpperCase(),
                      mva: mva.checked, ansatte: ansatte.checked, kilde,
                      naeringskode: kode || null,
                      naering_navn: kode ? naeringNavn : null,
                      oppstart: oppstart.checked })
      .then((svar) => etter(svar, t("ui.lovfrister.lagret")
        .replace("{n}", String(svar.nye))))
      .catch((e) => {
        lagre.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        melding.textContent = t("ui.lovfrister.feil.lagre");
      });
  });
  return skjema;
}

function fristRad(f, ctx, oppdater, idag, veiledning, meg) {
  const [tekst, art] = statusTekst(f, idag);
  const handling = el("div", { class: "lf-handling" });
  if (f.status === "apen" && f.registrert && kan(ctx, "frist:lever")) {
    const knapp = el("button", { type: "button", class: "knapp liten",
      text: t("ui.lovfrister.levert") });
    knapp.addEventListener("click", () => {
      const id = `lf-kv-${f.plikt_id}`;
      const inn = el("input", { id, class: "felt-inp", autocomplete: "off" });
      const ok = el("button", { type: "button", class: "knapp liten primar",
        text: t("ui.lovfrister.lagre_levert") });
      const nei = el("button", { type: "button", class: "knapp liten",
        text: t("ui.lovfrister.avbryt") });
      const fil = vedleggsfelt(`lf-fil-${f.plikt_id}`);
      nei.addEventListener("click", () => { sett(handling, knapp); knapp.focus(); });
      ok.addEventListener("click", () => {
        if (!inn.value.trim()) { inn.focus(); return; }
        const valgt = fil.velg();
        if (valgt === false) return;
        ok.disabled = true;
        // Kvitteringen først: en levert frist uten vedlegg er riktig; et
        // vedlegg på en frist som ikke ble levert, er det ikke.
        leverFrist(f.plikt_id, inn.value.trim())
          .then(() => (valgt ? lastOppFil(f.plikt_id, valgt) : null))
          .then(() => oppdater(t("ui.lovfrister.markert")))
          .catch((e) => {
            ok.disabled = false;
            if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
          });
      });
      sett(handling,
        el("label", { for: id, class: "sr-only",
          text: t("ui.lovfrister.kvittering") }), inn,
        el("label", { for: fil.inn.id, class: "sr-only",
          text: t("ui.lovfrister.vedlegg.felt") }), fil.inn, fil.hjelp,
        ok, nei);
      inn.placeholder = t("ui.lovfrister.kvittering");
      inn.focus();
    });
    handling.append(knapp);
  }
  // LEVERT (248): kvitteringen kan lastes ned, og legges ved i etterkant
  // av den som kan levere.
  if (f.status === "lukket" && f.vedlegg) {
    const ned = el("button", { type: "button", class: "knapp liten",
      text: t("ui.lovfrister.vedlegg.last_ned"),
      "aria-label": `${t("ui.lovfrister.vedlegg.last_ned")}: ${f.tittel}` });
    ned.addEventListener("click", () => lastNed(f.plikt_id, ctx));
    handling.append(ned);
  } else if (f.status === "lukket" && kan(ctx, "frist:lever")) {
    const legg = el("button", { type: "button", class: "knapp liten",
      text: t("ui.lovfrister.vedlegg.legg_ved"),
      "aria-label": `${t("ui.lovfrister.vedlegg.legg_ved")}: ${f.tittel}` });
    legg.addEventListener("click", () => {
      const fil = vedleggsfelt(`lf-fil-${f.plikt_id}`);
      const send = el("button", { type: "button",
        class: "knapp liten primar", text: t("ui.lovfrister.vedlegg.last_opp") });
      const nei = el("button", { type: "button", class: "knapp liten",
        text: t("ui.lovfrister.avbryt") });
      nei.addEventListener("click", () => { sett(handling, legg); legg.focus(); });
      send.addEventListener("click", () => {
        const valgt = fil.velg();
        if (valgt === null) { fil.inn.focus(); return; }
        if (valgt === false) return;
        send.disabled = true;
        lastOppFil(f.plikt_id, valgt)
          .then(() => oppdater(t("ui.lovfrister.vedlegg.lagret")))
          .catch((e) => {
            send.disabled = false;
            if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
            fil.hjelp.textContent = t("ui.lovfrister.vedlegg.feil");
            fil.hjelp.classList.remove("muted");
          });
      });
      sett(handling,
        el("label", { for: fil.inn.id, class: "sr-only",
          text: t("ui.lovfrister.vedlegg.felt") }), fil.inn, fil.hjelp,
        send, nei);
      fil.inn.focus();
    });
    handling.append(legg);
  }
  // EGNE FRISTER (239) kan fjernes — de er hennes. En lovpålagt frist kan
  // ikke: den gjelder enten hun liker det eller ei.
  if ((f.egen || f.oppstart) && f.status === "apen"
      && kan(ctx, "bestilling:opprett")) {
    const fjern = el("button", { type: "button", class: "knapp liten",
      text: t("ui.lovfrister.fjern"),
      "aria-label": `${t("ui.lovfrister.fjern")}: ${f.tittel}` });
    fjern.addEventListener("click", () => {
      fjern.disabled = true;
      bortfallPlikt(f.plikt_id, t("ui.lovfrister.fjernet_grunn"))
        .then(() => oppdater(t("ui.lovfrister.fjernet")))
        .catch((e) => {
          fjern.disabled = false;
          if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
        });
    });
    handling.append(fjern);
  }
  const [, mnd, dag] = f.frist.slice(0, 10).split("-");
  const om = f.egen
    ? el("span", { class: "muted" },
        el("span", { class: "sr-only",
          text: `${t("ui.lovfrister.frist")} ${dato(f.frist)}. ` }),
        el("span", { class: "tag", text: t("ui.lovfrister.egen") }),
        ` ${[f.gjentakelse && f.gjentakelse !== "engang"
          ? t(`ui.lovfrister.gjentakelse.${f.gjentakelse}`) : null,
          f.hjemmel].filter(Boolean).join(" · ")}`)
    : el("span", { class: "muted" },
        el("span", { class: "sr-only",
          text: `${t("ui.lovfrister.frist")} ${dato(f.frist)}. ` }),
        ...(f.oppstart
          ? [el("span", { class: "tag", text: t("ui.lovfrister.oppstart_tag") }),
            ` ${f.hjemmel} · `]
          : [`${f.periode} · ${f.hjemmel} · `]),
        el("a", { href: f.kilde_url, target: "_blank", rel: "noopener",
          text: t("ui.lovfrister.kilde") }));
  // HVEM (244): står en kollega på fristen, sies det — og er den levert,
  // sies det av hvem. Innloggerens egne frister merkes ikke.
  const hvemTekst = f.status === "lukket"
    ? (f.levert_av ? t("ui.lovfrister.levert_av").replace("{navn}", f.levert_av)
      : null)
    : (f.status === "apen" && f.eier && f.eier !== meg
      ? t("ui.lovfrister.ansvarlig").replace("{navn}",
        f.eier_navn || t("ui.lovfrister.varsler.kollega")) : null);
  if (hvemTekst) om.append(` · ${hvemTekst}`);
  // «SLIK GJØR DU DET» (240): fristvakten sa NÅR — dette sier HVA og
  // HVOR. Sammenklappet, så listen fortsatt er en liste; bare for frister
  // som ikke er levert.
  const slik = veiledning && f.status === "apen"
    ? slikGjorDu(f, veiledning) : [];
  return el("li", { class: "lf-rad" },
    el("div", { class: "lf-dato", "aria-hidden": "true" },
      el("strong", { text: dag }),
      el("span", { text: t(`ui.lovfrister.mnd.${Number(mnd)}`) })),
    el("div", { class: "lf-hva" }, el("strong", { text: f.tittel }), om,
      ...slik.slice(0, 1)),
    el("span", { class: `merke ${art}`, text: tekst }),
    handling, ...slik.slice(1));
}

// [knappen, panelet]. Knappen sier om panelet er åpent (aria-expanded).
function slikGjorDu(f, v) {
  const id = `lf-slik-${f.plikt_id}`;
  const knapp = el("button", { type: "button", class: "knapp liten lf-slikknapp",
    "aria-expanded": "false", "aria-controls": id,
    text: t("ui.lovfrister.slik") });
  const panel = el("div", { id, class: "lf-slik", hidden: true },
    ...(v.steg.length ? [el("ol", {},
      ...v.steg.map((x) => el("li", { text: x })))] : []),
    ...(v.skjema_url ? [el("a", { class: "knapp liten primar",
      href: v.skjema_url, target: "_blank", rel: "noopener noreferrer",
      text: v.skjema_navn || t("ui.lovfrister.kilde") })] : []));
  knapp.addEventListener("click", () => {
    panel.hidden = !panel.hidden;
    knapp.setAttribute("aria-expanded", String(!panel.hidden));
  });
  return [knapp, panel];
}

// ÅRSRAPPORTEN: hver frist i året, hva som skjedde, når, av hvem og med
// hvilken kvittering. Til bank, revisor og styre. En TABELL med vilje —
// dette er et dokument som skal skrives ut, ikke en arbeidsflate. Utfallet
// står som ORD (WCAG 1.4.1). «Skriv ut» bruker nettleserens egen utskrift,
// der «lagre som PDF» alltid finnes.
const UTFALL = { levert: "tillat", levert_sent: "unntak", apen: "ukjent",
  forfalt: "stopp", bortfalt: "ukjent" };

export function visFristrapport(kropp, ctx, tilbake, aar) {
  const dok = globalThis.document;
  const vis = (r) => {
    const aarValg = el("div", { class: "knapperad ikke-print", role: "group",
      "aria-label": t("ui.lovfrister.rapport.velg_aar") },
      ...r.aar_valg.map((a) => {
        const b = el("button", { type: "button",
          class: a === r.aar ? "knapp liten primar" : "knapp liten",
          "aria-pressed": String(a === r.aar), text: String(a) });
        b.addEventListener("click", () => visFristrapport(kropp, ctx, tilbake, a));
        return b;
      }));
    const skriv = el("button", { type: "button", class: "knapp primar",
      text: t("ui.lovfrister.rapport.skriv_ut") });
    skriv.addEventListener("click", () => globalThis.print?.());
    const lukk = el("button", { type: "button", class: "knapp",
      text: t("ui.lovfrister.rapport.tilbake") });
    lukk.addEventListener("click", () => {
      dok?.body?.classList.remove("lf-skriver");
      tilbake();
    });
    const hvem = r.firma
      ? [r.firma.navn, r.firma.orgnummer
        ? `${t("ui.lovfrister.orgnr")} ${r.firma.orgnummer}` : null]
        .filter(Boolean).join(" · ") : "";
    const tall = ["levert", "levert_sent", "forfalt", "apen", "bortfalt"]
      .filter((u) => r.tall[u] > 0)
      .map((u) => el("li", { class: "brikke brikke-tekst",
        text: `${r.tall[u]} ${t(`ui.lovfrister.rapport.utfall.${u}`).toLowerCase()}` }));
    const rad = (x) => el("tr", {},
      el("td", { text: dato(x.frist) }),
      el("th", { scope: "row" }, x.tittel,
        ...(x.hjemmel ? [el("span", { class: "muted lf-rapport-hjemmel",
          text: x.hjemmel })] : [])),
      el("td", {}, el("span", { class: `merke ${UTFALL[x.utfall] || "ukjent"}`,
        text: t(`ui.lovfrister.rapport.utfall.${x.utfall}`) })),
      el("td", { text: x.levert ? dato(x.levert)
        : (x.bortfalt ? dato(x.bortfalt) : "") }),
      el("td", { text: x.levert_av || x.ansvarlig || "" }),
      el("td", {}, x.kvittering_ref || x.begrunnelse || "",
        ...(x.vedlegg ? [" ", (() => {
          const b = el("button", { type: "button",
            class: "knapp liten ikke-print",
            text: t("ui.lovfrister.vedlegg.last_ned"),
            "aria-label": `${t("ui.lovfrister.vedlegg.last_ned")}: ${x.tittel}` });
          b.addEventListener("click", () => lastNed(x.plikt_id, ctx));
          return b;
        })(), el("span", { class: "lf-vedlegg-merke",
          text: ` ${t("ui.lovfrister.vedlegg.finnes")}` })] : [])));
    sett(kropp, el("section", { class: "kort lf-rapport",
      "aria-labelledby": "lf-rapport-t" },
      utskriftslogo(),
      el("h2", { id: "lf-rapport-t", tabindex: "-1",
        text: t("ui.lovfrister.rapport.tittel").replace("{aar}", String(r.aar)) }),
      el("p", { class: "muted", text: [hvem,
        t("ui.lovfrister.rapport.laget").replace("{dato}", dato(r.laget))]
        .filter(Boolean).join(" · ") }),
      aarValg,
      r.rader.length ? el("ul", { class: "brikkerad" }, ...tall) : null,
      r.rader.length ? el("div", { class: "tabellrull", tabindex: "0",
        role: "region", "aria-labelledby": "lf-rapport-t" },
        el("table", { class: "tabell" },
          el("thead", {}, el("tr", {},
            ...["frist", "hva", "status", "dato", "hvem", "kvittering"]
              .map((k) => el("th", { scope: "col",
                text: t(`ui.lovfrister.rapport.kol.${k}`) })))),
          el("tbody", {}, ...r.rader.map(rad))))
        : el("p", { text: t("ui.lovfrister.rapport.tom") }),
      el("div", { class: "knapperad ikke-print" }, skriv, lukk)));
    dok?.body?.classList.add("lf-skriver");
    kropp.querySelector("#lf-rapport-t")?.focus();
  };
  return hentFristrapport(aar).then(vis).catch((e) => {
    if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
    sett(kropp, el("p", { class: "melding", role: "alert",
      text: t("ui.lovfrister.feil.last") }));
  });
}

// ALLE FIRMAENE DINE. Regnskapsføreren med ti klienter ser hvem som har
// noe som haster, uten å bytte firma ti ganger. Bare for den som er medlem
// av mer enn ett firma — for alle andre er dette et kall og et kort for
// ingenting. «Åpne» er firmabyttet skallet alt har (en vanlig POST gjennom
// innloggingen), ikke en ny vei inn.
export function firmakort(ctx) {
  const rot = el("div", { class: "lf-firmaer" });
  if ((ctx.firmaer || []).length < 2) return rot;
  hentMineFirmaer().then((d) => {
    const firmaer = d.firmaer || [];
    if (firmaer.length < 2) return;
    sett(rot, el("section", { class: "kort", "aria-labelledby": "lf-firmaer-t" },
      el("h2", { id: "lf-firmaer-t", text: t("ui.lovfrister.firmaer.tittel") }),
      el("ul", { class: "lf-firmaliste" }, ...firmaer.map((f) => {
        const status = f.forfalt
          ? el("span", { class: "merke stopp",
            text: t("ui.lovfrister.firmaer.forfalt")
              .replace("{n}", String(f.forfalt)) })
          : el("span", { class: "merke tillat",
            text: t("ui.lovfrister.firmaer.a_jour") });
        const neste = f.neste
          ? `${dato(f.neste.frist)} · ${f.neste.tittel}`
          : t("ui.lovfrister.ingen_neste");
        let handling;
        if (f.her) {
          handling = el("span", { class: "muted",
            text: t("ui.lovfrister.firmaer.her") });
        } else if (ctx.providerId) {
          handling = firmabytteSkjema(f.tenant, ctx.providerId, "/");
          handling.append(el("button", { type: "submit", class: "knapp liten",
            text: t("ui.lovfrister.firmaer.apne"),
            "aria-label": `${t("ui.lovfrister.firmaer.apne")}: ${f.navn}` }));
        } else {
          handling = el("span");
        }
        return el("li", {},
          el("div", { class: "lf-firmanavn" },
            el("strong", { text: f.navn }),
            el("span", { class: "muted", text: neste })),
          status,
          el("span", { class: "muted", text: t("ui.lovfrister.firmaer.snart")
            .replace("{n}", String(f.snart)) }),
          handling);
      }))));
  }).catch((e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
  });
  return rot;
}

// MINE VARSLER (249). Varselinnboksen i skallet krever en fullmakt
// regnskapsføreren ikke har, så hun fikk varslene bare på e-post. Her står
// de siste fristvarslene hennes på siden hun bruker. Den som HAR innboksen,
// får ikke kortet — to steder for det samme er ett for mye.
export function varselkort(d, ctx) {
  const varsler = d.mine_varsler || [];
  if (!varsler.length || kan(ctx, "policy:read")) return null;
  const tekst = (v) => Object.entries(v.parametre || {}).reduce(
    (s, [k, x]) => s.replaceAll(`{${k}}`, String(x)), t(v.tekstnokkel));
  return el("section", { class: "kort", "aria-labelledby": "lf-varsler-t" },
    el("h2", { id: "lf-varsler-t", text: t("ui.lovfrister.mine_varsler") }),
    el("ul", { class: "lf-varselliste" },
      ...varsler.map((v) => el("li", {},
        el("span", { class: "muted", text: `${dato(v.opprettet)} ` }),
        tekst(v)))));
}

// UKESBREVET AV/PÅ (249). Firmaets valg, lagret med én gang — et kryss,
// ikke et skjema.
function ukesbrevvalg(d, ctx, etter) {
  const kryss = el("input", { type: "checkbox", id: "lf-ukesbrev" });
  kryss.checked = d.ukesbrev !== false;
  kryss.addEventListener("change", () => {
    kryss.disabled = true;
    settUkesbrev(kryss.checked)
      .then((svar) => etter(svar, t(kryss.checked
        ? "ui.lovfrister.ukesbrev.paa" : "ui.lovfrister.ukesbrev.av")))
      .catch((e) => {
        kryss.disabled = false;
        kryss.checked = !kryss.checked;
        if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
      });
  });
  return el("label", { class: "avkryssing lf-ukesbrev", for: "lf-ukesbrev" },
    kryss, el("span", { text: t("ui.lovfrister.ukesbrev.valg") }));
}

// HVEM GJØR HVA (244): fristene fordeles per plikt — «Kari tar
// a-meldingen» gjelder alle årets a-meldinger, også dem som kommer. Egne
// frister fordeles én og én. Sammenklappet: dette er oppsett, ikke
// produktet. Alene i firmaet? Da er det ingenting å fordele, og kortet
// viser veien til å invitere.
export function ansvarskort(d, ctx, etter) {
  const medlemmer = d.medlemmer || [];
  const deler = [el("h2", { id: "lf-ansvar-t",
    text: t("ui.lovfrister.ansvar.tittel") })];
  const aapne = (d.frister || []).filter((f) => f.status === "apen"
    && f.registrert);
  if (!aapne.length) return null;
  if (medlemmer.length < 2) {
    deler.push(el("p", { text: t("ui.lovfrister.ansvar.alene") }),
      el("div", { class: "knapperad" },
        el("a", { class: "knapp", href: "?visning=kundeadmin",
          text: t("ui.lovfrister.ansvar.inviter") })));
    return el("section", { class: "kort", "aria-labelledby": "lf-ansvar-t" },
      ...deler);
  }
  // Én linje per plikt (katalognøkkel), og én per egen frist.
  const sett1 = new Set();
  const linjer = [];
  for (const f of aapne) {
    const enkelt = f.egen || f.oppstart;
    const id = enkelt ? `p:${f.plikt_id}` : `n:${f.nokkel}`;
    if (sett1.has(id)) continue;
    sett1.add(id);
    linjer.push({ id, f, enkelt,
      valgt: (!enkelt && (d.ansvar || {})[f.nokkel]) || f.eier });
  }
  const liste = el("ul", { class: "lf-ansvar", hidden: true, id: "lf-ansvar-l" });
  const knapp = el("button", { type: "button", class: "knapp",
    "aria-expanded": "false", "aria-controls": "lf-ansvar-l",
    text: t("ui.lovfrister.ansvar.fordel") });
  knapp.addEventListener("click", () => {
    liste.hidden = !liste.hidden;
    knapp.setAttribute("aria-expanded", String(!liste.hidden));
  });
  linjer.forEach((l, i) => {
    const sid = `lf-ansvar-${i}`;
    const velg = el("select", { id: sid, class: "felt-inp" },
      ...medlemmer.map((m) => el("option", { value: m.bruker_id,
        text: (m.navn || t("ui.lovfrister.varsler.kollega"))
          + (m.bruker_id === d.meg ? ` (${t("ui.lovfrister.ansvar.meg")})` : "") })));
    // Står fristen hos en som har sluttet, er ingen valgt — hun må velge.
    if (medlemmer.some((m) => m.bruker_id === l.valgt)) velg.value = l.valgt;
    else velg.selectedIndex = -1;
    velg.addEventListener("change", () => {
      velg.disabled = true;
      settFristansvar(l.enkelt
        ? { plikt_id: l.f.plikt_id, bruker_id: velg.value }
        : { nokkel: l.f.nokkel, bruker_id: velg.value })
        .then((svar) => etter(svar, t("ui.lovfrister.ansvar.lagret")))
        .catch((e) => {
          velg.disabled = false;
          if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
        });
    });
    liste.append(el("li", {},
      el("label", { for: sid, text: l.f.tittel }), velg));
  });
  deler.push(el("p", { text: t("ui.lovfrister.ansvar.tekst") }),
    el("div", { class: "knapperad" }, knapp), liste);
  return el("section", { class: "kort", "aria-labelledby": "lf-ansvar-t" },
    ...deler);
}

// HVEM FÅR VARSLENE (241)? Varselet går til den som eier fristen. Er det
// innloggeren, står den vanlige setningen. Er det en kollega, står navnet
// — og har kollegaen sluttet, sies det som en advarsel, med ÉN knapp som
// retter det. Nattsveipen retter det også av seg selv; knappen er for den
// som ser det først.
export function varsellinje(d, ctx, etter) {
  const v = d.varsler || { mottakere: [], uten_mottaker: 0 };
  const andre = v.mottakere.filter((m) => !m.meg);
  if (!andre.length) {
    return el("p", { class: "muted", text: t("ui.lovfrister.varsel_tekst") });
  }
  const navn = (liste) => liste
    .map((m) => m.navn || t("ui.lovfrister.varsler.kollega")).join(", ");
  const sluttet = andre.filter((m) => !m.aktiv);
  const knapp = el("button", { type: "button",
    class: sluttet.length ? "knapp liten primar" : "knapp liten",
    text: t("ui.lovfrister.varsler.overta") });
  knapp.addEventListener("click", () => {
    knapp.disabled = true;
    overtaFrister()
      .then((svar) => etter(svar, t("ui.lovfrister.varsler.overtatt")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
      });
  });
  const tekst = sluttet.length
    ? t("ui.lovfrister.varsler.sluttet")
      .replace("{navn}", navn(sluttet))
      .replace("{n}", String(v.uten_mottaker))
    : t("ui.lovfrister.varsler.til").replace("{navn}", navn(andre));
  return el("div", { class: "lf-varsler" },
    ...(sluttet.length ? [el("span", { class: "merke stopp",
      text: t("ui.lovfrister.varsler.merke") })] : []),
    el("p", { class: sluttet.length ? "" : "muted", text: tekst }),
    ...(kan(ctx, "bestilling:opprett") ? [knapp] : []));
}

// «+ EGEN FRIST» (239): leieavtalen, forsikringen, domenet. Én linje —
// dato, hva, hvor ofte — og fristen står i samme liste som de lovpålagte,
// med de samme varslene.
function egenSkjema(ctx, etter) {
  const dId = "lf-egen-dato";
  const tId = "lf-egen-tittel";
  const gId = "lf-egen-gjentakelse";
  const datoInn = el("input", { id: dId, type: "date", class: "felt-inp" });
  const tittel = el("input", { id: tId, class: "felt-inp", maxlength: "200",
    autocomplete: "off" });
  const gjenta = el("select", { id: gId, class: "felt-inp" },
    ...GJENTAKELSER.map((g) => el("option", { value: g,
      text: t(`ui.lovfrister.gjentakelse.${g}`) })));
  const knapp = el("button", { type: "submit", class: "knapp primar",
    text: t("ui.lovfrister.egen_lagre") });
  const feil = el("p", { class: "skjema-hjelp", role: "status" });
  const skjema = el("form", { class: "kv-skjema-linje lf-egen", novalidate: "" },
    el("div", { class: "felt" },
      el("label", { for: dId, text: t("ui.lovfrister.frist") }), datoInn),
    el("div", { class: "felt" },
      el("label", { for: tId, text: t("ui.lovfrister.egen_tittel") }), tittel),
    el("div", { class: "felt" },
      el("label", { for: gId, text: t("ui.lovfrister.egen_gjentas") }), gjenta),
    knapp, feil);
  skjema.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (!datoInn.value) { datoInn.focus(); return; }
    if (!tittel.value.trim()) { tittel.focus(); return; }
    knapp.disabled = true;
    leggTilEgenFrist({ tittel: tittel.value.trim(), frist: datoInn.value,
                       gjentakelse: gjenta.value })
      .then((svar) => etter(svar, t("ui.lovfrister.egen_lagret")))
      .catch((e) => {
        knapp.disabled = false;
        if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
        feil.textContent = t("ui.lovfrister.feil.lagre");
      });
  });
  return skjema;
}

// Hvor abonnementet legges inn, per kalender: [tekstnøkkel, adresse, ny fane].
export function kalendermal(vert, sti) {
  const webcal = `webcal://${vert}${sti}`;
  const https = encodeURIComponent(`https://${vert}${sti}`);
  const outlook = (domene) => `https://${domene}/calendar/0/addfromweb`
    + `?url=${https}&name=Disponit`;
  return [
    ["ui.lovfrister.kal.google",
      `https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcal)}`,
      true],
    ["ui.lovfrister.kal.outlook_jobb", outlook("outlook.office.com"), true],
    ["ui.lovfrister.kal.outlook_privat", outlook("outlook.live.com"), true],
    ["ui.lovfrister.kal.apne", webcal, false],
  ];
}

// KALENDERLENKEN (239): fristene i Outlook og Google Kalender. Lenken er
// nøkkelen — den vises ÉN gang (bare hashen lagres), kan byttes og kan
// slås av. Derfor tre tilstander: av, nettopp laget (med lenken), på.
function kalenderkort(d, sti, ctx, etter) {
  const feil = (e) => {
    if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
  };
  const lag = (nokkel, klasse = "knapp") => {
    const b = el("button", { type: "button", class: klasse, text: t(nokkel) });
    b.addEventListener("click", () => {
      b.disabled = true;
      lagKalenderlenke()
        .then((svar) => etter(svar, t("ui.lovfrister.kal.laget"), svar.sti))
        .catch((e) => { b.disabled = false; feil(e); });
    });
    return b;
  };
  const deler = [el("h2", { id: "lf-kal-t", text: t("ui.lovfrister.kal.tittel") })];
  const aktiv = d.kalender && d.kalender.aktiv;
  if (sti) {
    const vindu = globalThis.location || {};
    const url = `${vindu.origin || ""}${sti}`;
    const felt = el("input", { id: "lf-kal-url", class: "felt-inp", readonly: "",
      value: url });
    felt.addEventListener("focus", () => felt.select());
    const kopier = el("button", { type: "button", class: "knapp primar",
      text: t("ui.lovfrister.kal.kopier") });
    const kvitt = el("span", { class: "muted", role: "status" });
    kopier.addEventListener("click", () => {
      const ferdig = () => { kvitt.textContent = t("ui.lovfrister.kal.kopiert"); };
      const utklipp = globalThis.navigator && globalThis.navigator.clipboard;
      if (utklipp && utklipp.writeText) {
        utklipp.writeText(url).then(ferdig).catch(() => felt.select());
      } else { felt.select(); }
    });
    deler.push(
      el("p", { text: t("ui.lovfrister.kal.ny_tekst") }),
      el("div", { class: "lf-kalrad" },
        el("label", { for: "lf-kal-url", class: "sr-only",
          text: t("ui.lovfrister.kal.lenke") }), felt, kopier,
        ),
      kvitt,
      // ÉN KNAPP PER KALENDER. `webcal:` alene åpner et PROGRAM på maskinen
      // — den som har kalenderen i nettleseren (Google, Outlook på nett),
      // fikk bare «velg et program» (eier 28/11). Nettkalenderne tar imot
      // abonnementet på sin egen adresse.
      el("p", { id: "lf-kal-velg", text: t("ui.lovfrister.kal.velg") }),
      el("div", { class: "lf-kalrad", role: "group",
        "aria-labelledby": "lf-kal-velg" },
        ...kalendermal(vindu.host || "", sti).map(([nokkel, href, ny]) =>
          el("a", { class: "knapp", href,
            ...(ny ? { target: "_blank", rel: "noopener noreferrer" } : {}),
            text: t(nokkel) }))),
      el("p", { class: "hjelpetekst", text: t("ui.lovfrister.kal.advarsel") }));
  } else if (aktiv) {
    const av = el("button", { type: "button", class: "knapp",
      text: t("ui.lovfrister.kal.av") });
    av.addEventListener("click", () => {
      av.disabled = true;
      slettKalenderlenke()
        .then((svar) => etter(svar, t("ui.lovfrister.kal.slatt_av")))
        .catch((e) => { av.disabled = false; feil(e); });
    });
    deler.push(
      el("p", { text: t("ui.lovfrister.kal.aktiv")
        .replace("{dato}", dato(d.kalender.opprettet)) }),
      el("div", { class: "knapperad" }, lag("ui.lovfrister.kal.ny"), av));
  } else {
    deler.push(
      el("p", { text: t("ui.lovfrister.kal.tekst") }),
      el("div", { class: "knapperad" }, lag("ui.lovfrister.kal.lag")));
  }
  return el("section", { class: "kort", "aria-labelledby": "lf-kal-t" }, ...deler);
}

// «NYTT FOR DERE» (254): regelendringene som gjelder NETTOPP dette
// firmaet — valgt av plattformen etter bransje, ansatte, MVA og
// organisasjonsform. Hver endring sier hva som er nytt, hva hun bør
// gjøre, og hvor det står. Ett trykk gjør den til en frist med varsler.
export function regelkort(d, ctx, melding) {
  const endringer = d.regelendringer || [];
  const styr = kan(ctx, "bestilling:opprett");
  const idag = new Date().toISOString().slice(0, 10);
  const kort = (e) => {
    const deler = [
      el("h3", { text: e.tittel }),
      el("p", { class: "muted", text: t(e.gjelder_fra > idag
        ? "ui.regelvakt.gjelder_fra" : "ui.regelvakt.gjaldt_fra")
        .replace("{dato}", dato(e.gjelder_fra)) }),
      el("p", { text: e.tekst })];
    if (e.hva_gjore) {
      deler.push(el("p", {},
        el("strong", { text: `${t("ui.regelvakt.hva_gjore")} ` }), e.hva_gjore));
    }
    const knapper = [el("a", { class: "knapp liten", href: e.kilde_url,
      target: "_blank", rel: "noopener",
      text: t("ui.regelvakt.les_hos").replace("{kilde}", e.kilde_navn) })];
    if (styr) {
      const b = el("button", { type: "button", class: "knapp liten",
        text: t("ui.regelvakt.lag_frist"),
        "aria-label": `${t("ui.regelvakt.lag_frist")}: ${e.tittel}` });
      b.addEventListener("click", () => {
        b.disabled = true;
        // Fristen er datoen regelen gjelder fra — eller om en uke når
        // den alt gjelder: da er det en påminnelse om å rydde opp.
        const om = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);
        const frist = e.gjelder_fra > idag ? e.gjelder_fra : om;
        leggTilEgenFrist({ tittel: e.tittel.slice(0, 200), frist,
          gjentakelse: "engang" })
          .then(() => {
            melding.textContent = t("ui.regelvakt.frist_lagt_til")
              .replace("{dato}", dato(frist));
            meldLive(melding.textContent);
          })
          .catch((x) => {
            b.disabled = false;
            if (x instanceof UautorisertFeil) ctx.paaUautorisert?.();
          });
      });
      knapper.push(b);
    }
    deler.push(el("div", { class: "knapperad" }, ...knapper));
    return el("li", { class: "rv-kort" }, ...deler);
  };
  return el("section", { class: "kort", "aria-labelledby": "lf-nytt-t",
    // «Nytt for dere» er nyheter, ikke «lag noe nytt»: ingen hovedknapp.
    "data-hovedknapp": "nei" },
    el("h2", { id: "lf-nytt-t",
      text: t("ui.regelvakt.tittel").replace("{n}", String(endringer.length)) }),
    el("p", { class: "muted", text: t(endringer.length
      ? "ui.regelvakt.tekst" : "ui.regelvakt.tom") }),
    ...(endringer.length
      ? [el("ul", { class: "rv-liste" }, ...endringer.map(kort))] : []));
}

export function visLovfrister(hoved, ctx = {}) {
  const melding = el("p", { class: "melding", role: "status" });
  const kropp = el("div", { class: "lf" });
  sett(hoved, ...flateHode(t("ui.lovfrister.tittel"),
                           t("ui.lovfrister.undertittel")), melding, kropp);

  // Hentes ÉN gang per sidevisning, ikke for hver omtegning av listen.
  const firmaer = firmakort(ctx);
  const tegn = (d, kvittering, sti) => {
    const idag = new Date();
    const etter = (s, k, nySti) => tegn(s, k, nySti);
    const frister = d.frister || [];
    const styr = kan(ctx, "bestilling:opprett");
    // UTEN OPPSETT står oppsettet øverst — men egne frister og kalenderen
    // virker uansett: hun trenger ikke et org.nr. for å huske leieavtalen.
    const start = d.profil || !styr ? null
      : el("section", { class: "kort", "aria-labelledby": "lf-start-t" },
        el("h2", { id: "lf-start-t", text: t("ui.lovfrister.start_tittel") }),
        el("p", { text: t("ui.lovfrister.start_tekst") }),
        profilSkjema(d, ctx, etter));

    const aapne = frister.filter((f) => f.status === "apen");
    const forfalt = aapne.filter((f) => dagerTil(f.frist, idag) < 0);
    const neste = aapne.find((f) => dagerTil(f.frist, idag) >= 0);
    const snart = aapne.filter((f) => {
      const n = dagerTil(f.frist, idag);
      return n >= 0 && n <= 30;
    });
    const kpi = frister.length ? el("div", { class: "site-kpi-row lf-kpi" },
      el("div", { class: "site-kpi" },
        el("strong", { text: neste ? dato(neste.frist) : "—" }),
        el("span", { text: neste ? neste.tittel : t("ui.lovfrister.ingen_neste") })),
      el("div", { class: "site-kpi" },
        el("strong", { text: String(snart.length) }),
        el("span", { text: t("ui.lovfrister.kpi.snart") })),
      el("div", { class: "site-kpi" },
        el("strong", { text: String(forfalt.length) }),
        el("span", { text: t("ui.lovfrister.kpi.forfalt") }))) : null;

    const naer = frister.filter((f) => dagerTil(f.frist, idag) <= NAER_DOGN
      && (f.status === "apen" || dagerTil(f.frist, idag) >= -30));
    const senere = frister.filter((f) => !naer.includes(f));
    const oppdater = (k) => hentLovfrister().then((x) => tegn(x, k));
    const liste = (rader) => el("ol", { class: "lf-liste" },
      ...rader.map((f) => fristRad(f, ctx, oppdater, idag,
        f.egen ? null : (d.veiledning || {})[f.nokkel], d.meg)));

    const nyeBoks = d.profil && d.nye_i_katalogen > 0 ? (() => {
      const knapp = el("button", { type: "button", class: "knapp primar liten",
        text: t("ui.lovfrister.legg_til_nye") });
      knapp.addEventListener("click", () => {
        knapp.disabled = true;
        lagreLovfrister({ ...d.profil })
          .then((s) => tegn(s, t("ui.lovfrister.lagret")
            .replace("{n}", String(s.nye))))
          .catch(() => { knapp.disabled = false; });
      });
      return el("div", { class: "banner info lf-nye" },
        el("span", { text: d.nye_i_katalogen === 1
          ? t("ui.lovfrister.nye_en")
          : t("ui.lovfrister.nye").replace("{n}", String(d.nye_i_katalogen)) }),
        knapp);
    })() : null;

    const senereDel = senere.length ? (() => {
      const vis = el("button", { type: "button", class: "knapp liten",
        "aria-expanded": "false",
        text: t("ui.lovfrister.vis_senere").replace("{n}", String(senere.length)) });
      const boks = el("div", { hidden: true }, liste(senere));
      vis.addEventListener("click", () => {
        boks.hidden = !boks.hidden;
        vis.setAttribute("aria-expanded", String(!boks.hidden));
      });
      return el("div", { class: "lf-senere" }, vis, boks);
    })() : null;

    const rapportKnapp = el("button", { type: "button", class: "knapp liten",
      text: t("ui.lovfrister.rapport.knapp") });
    rapportKnapp.addEventListener("click", () => {
      melding.textContent = "";
      visFristrapport(kropp, ctx,
        () => hentLovfrister().then((x) => tegn(x)));
    });
    const egenKnapp = el("button", { type: "button", class: "knapp liten",
      "aria-expanded": "false", text: t("ui.lovfrister.egen_ny") });
    const egenBoks = el("div", { hidden: true });
    egenKnapp.addEventListener("click", () => {
      if (egenBoks.hidden) sett(egenBoks, egenSkjema(ctx, etter));
      egenBoks.hidden = !egenBoks.hidden;
      egenKnapp.setAttribute("aria-expanded", String(!egenBoks.hidden));
      if (!egenBoks.hidden) egenBoks.querySelector("input").focus();
    });

    const p = d.profil;
    // BRANSJEN MANGLER (242): firmaer som satte opp fristvakten før
    // næringskoden fantes, får den med ETT trykk — og bransjepliktene med.
    const bransjeBoks = p && !p.naeringskode && p.orgnummer ? (() => {
      const knapp = el("button", { type: "button", class: "knapp primar liten",
        text: t("ui.lovfrister.bransje_hent") });
      const boks = el("div", { class: "banner info lf-nye" },
        el("span", { text: t("ui.lovfrister.bransje_mangler") }), knapp);
      knapp.addEventListener("click", () => {
        knapp.disabled = true;
        slaaOppOrgnr(p.orgnummer)
          .then((x) => {
            if (!x.forslag.naeringskode) {
              boks.querySelector("span").textContent
                = t("ui.lovfrister.bransje_ukjent");
              return null;
            }
            return lagreLovfrister({ ...p,
              naeringskode: x.forslag.naeringskode,
              naering_navn: x.forslag.naering_navn })
              .then((svar) => tegn(svar, t("ui.lovfrister.lagret")
                .replace("{n}", String(svar.nye))));
          })
          .catch((e) => {
            knapp.disabled = false;
            if (e instanceof UautorisertFeil) ctx.paaUautorisert?.();
          });
      });
      return boks;
    })() : null;
    // …og uten org.nr. er det ingenting å slå opp. Linjen står der likevel
    // (eier 29/11: «jeg finner ikke Hent bransjen») og åpner skjemaet der
    // org.nr. eller næringskoden legges inn.
    const bransjeUtenOrgnr = p && !p.naeringskode && !p.orgnummer ? (() => {
      const knapp = el("button", { type: "button", class: "knapp primar liten",
        text: t("ui.lovfrister.bransje_legg_inn") });
      knapp.addEventListener("click", () => {
        const endre = kropp.querySelector("#lf-profil-endre");
        if (endre && endre.getAttribute("aria-expanded") !== "true") endre.click();
        const felt = kropp.querySelector("#lf-naering");
        felt?.scrollIntoView?.({ block: "center" });
        felt?.focus();
      });
      return el("div", { class: "banner info lf-nye" },
        el("span", { text: t("ui.lovfrister.bransje_uten_orgnr") }), knapp);
    })() : null;
    const profilDel = p ? (() => {
      const linje = [p.orgnummer ? `${t("ui.lovfrister.orgnr")} ${p.orgnummer}` : null,
        t(`ui.lovfrister.orgform.${p.orgform.toLowerCase()}`, p.orgform),
        p.mva ? t("ui.lovfrister.er_mva") : t("ui.lovfrister.ikke_mva"),
        p.ansatte ? t("ui.lovfrister.har_ansatte") : t("ui.lovfrister.ingen_ansatte"),
        p.oppstart ? t("ui.lovfrister.oppstart_brikke") : null,
        p.naeringskode ? `${t("ui.lovfrister.bransje")} ${p.naeringskode}`
          + (p.naering_navn ? ` ${p.naering_navn}` : "") : null,
        t(`ui.lovfrister.kilde.${p.kilde}`)].filter(Boolean);
      const endre = el("button", { type: "button", class: "knapp liten",
        id: "lf-profil-endre",
        "aria-expanded": "false", text: t("ui.lovfrister.endre") });
      const endreBoks = el("div", { hidden: true });
      endre.addEventListener("click", () => {
        if (endreBoks.hidden) sett(endreBoks, profilSkjema(d, ctx, etter));
        endreBoks.hidden = !endreBoks.hidden;
        endre.setAttribute("aria-expanded", String(!endreBoks.hidden));
      });
      return el("section", { class: "kort", "aria-labelledby": "lf-profil-t" },
        el("h2", { id: "lf-profil-t", text: t("ui.lovfrister.profil_tittel") }),
        el("ul", { class: "brikkerad" },
          ...linje.map((x) => el("li", { class: "brikke brikke-tekst", text: x }))),
        ...(styr ? [el("div", { class: "knapperad" }, endre), endreBoks] : []));
    })() : null;

    sett(kropp,
      firmaer,
      start,
      varselkort(d, ctx),
      kpi,
      styr ? nyeBoks : null,
      styr ? bransjeBoks : null,
      styr ? bransjeUtenOrgnr : null,
      // FANER (eier 29/11: «husk alltid bruke tabmeny i dashboard»).
      // Hver seksjon med sin egen `h2` som direkte barn blir en fane
      // (`seksjonsfaner.js`); det som står over, gjelder hele siden.
      el("div", { class: "kpi-kort-liste en-kolonne" },
        el("section", { class: "kort", "aria-labelledby": "lf-frister-t" },
          el("h2", { id: "lf-frister-t", text: t("ui.lovfrister.frister_tittel") }),
          el("div", { class: "knapperad" },
            ...(frister.length ? [rapportKnapp] : []),
            ...(styr ? [egenKnapp] : [])),
          egenBoks,
          varsellinje(d, ctx, etter),
          styr && frister.length ? ukesbrevvalg(d, ctx, etter) : null,
          naer.length ? liste(naer)
            : el("p", { text: t(frister.length ? "ui.lovfrister.ingen_naer"
              : "ui.lovfrister.ingen_ennaa") }),
          senereDel),
        regelkort(d, ctx, melding),
        styr ? kalenderkort(d, sti, ctx, etter) : null,
        styr ? ansvarskort(d, ctx, etter) : null,
        profilDel));
    melding.textContent = kvittering || "";
    if (kvittering) meldLive(kvittering);
  };

  hentLovfrister()
    .then((d) => tegn(d))
    .catch((e) => {
      if (e instanceof UautorisertFeil) { ctx.paaUautorisert?.(); return; }
      melding.textContent = t("ui.lovfrister.feil.last");
    });
}
