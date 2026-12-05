-- 272 — AVTALER: firmaets løpende avtaler, åpnet for kundene.
--
-- Eier 5/12: «Ta lisenser og avtaler først. Bygg den helt ferdig.»
--
-- Registeret finnes (M-22, migrasjon 098): en avtale med leverandør,
-- dato, oppsigelsesfrist og kostnad, og en sveip som køer varsel 60, 30
-- og 7 dager før SISTE DAG DET KAN SIES OPP. Det som manglet, var en
-- side en kunde kan bruke uten opplæring. Den heter «Avtaler», og den
-- leser og skriver gjennom de samme dørene (`/v1/lisens`).
--
-- Denne migrasjonen legger tjenesten i katalogen, klar og i
-- standardpakken — som Frister og vaktene. Ingen tabell og ingen
-- funksjon er ny. Modulflaten «Lisenser og abonnementer» (`lisens`) står
-- som før, stengt for kundene.

INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('avtaler', true, true,
        'Husleie, forsikring, leasing og abonnementer på ett sted, med '
        'varsel før siste dag for å si opp. Én avtale som ikke fornyes '
        'ved en glipp, betaler abonnementet.', 'migrasjon:272')
ON CONFLICT (nokkel) DO NOTHING;
