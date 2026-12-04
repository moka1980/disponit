-- 269 — INNSYN: lenkene som ga 404.
--
-- Eier 4/12/2026 trykket «Åpne i eInnsyn» på et treff og fikk «404 Finner
-- ikke siden». Adressen var gjettet (`/journalpost/jp_…`); einnsyn.no
-- lenker med saksmappas og journalpostens EKSTERNE id-er
-- (`drift/vakter.py`, `innsyn_lenke`).
--
-- Postene som alt ligger der, bærer den gale adressen. De tømmes — et
-- treff uten lenke er bedre enn et som gir 404 — og kilden hentes på nytt
-- ved første anledning, så de får riktig adresse (sju dager tilbake).

UPDATE vaktpost SET url = '' WHERE vakt = 'innsyn';
UPDATE vaktkilde SET sist_hentet = NULL WHERE vakt = 'innsyn';
