-- 282 — KONTOSJEKK for firmaene med den enkle menyen.
--
-- Eier 25/12/2026, om Kontovakt: «Bygg enkel side». Ingen ny tabell og
-- ingen ny dør: registeret er M-42 (110), og påminnelsen er en vanlig
-- frist i Frister (M-21), lagt inn av API-et (`api/kontosjekk.py`). Samme
-- forhold som Personvern har til M-30 (279) og Jobber til M-25 (281).
--
-- Det eneste basen trenger, er raden i tjenestekatalogen (256) — IKKE
-- klar og ikke i standardpakken. Eieren åpner den selv under Plattform →
-- Tjenester når han har prøvd den.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('kontosjekk', false, false, '', 'migrasjon:282')
ON CONFLICT (nokkel) DO NOTHING;
