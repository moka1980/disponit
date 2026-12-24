-- 281 — JOBBER for firmaene med den enkle menyen.
--
-- Eier 25/12/2026, om Prosjekter og kontrakter: «Bygg enkel side». Ingen
-- ny tabell og ingen ny dør: registeret er M-25 (107), og varslene er
-- vanlige frister i Frister (M-21), lagt inn av API-et (`api/jobber.py`).
-- Samme forhold som Personvern har til M-30 (279).
--
-- Det eneste basen trenger, er raden i tjenestekatalogen (256) — IKKE
-- klar og ikke i standardpakken. Eieren åpner den selv under Plattform →
-- Tjenester når han har prøvd den.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('jobber', false, false, '', 'migrasjon:281')
ON CONFLICT (nokkel) DO NOTHING;
