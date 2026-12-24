-- 279 — PERSONVERNFORESPØRSLER for firmaene med den enkle menyen.
--
-- Eier 25/12/2026: «Bygg enkel side». Ingen ny tabell og ingen ny dør:
-- registeret er M-30 (099), og varselet er en vanlig frist i Frister
-- (M-21), lagt inn av API-et (`api/gdpr.py`). Samme forhold som Avtaler
-- har til lisensregisteret (272).
--
-- Det eneste basen trenger, er raden i tjenestekatalogen (256) — IKKE
-- klar og ikke i standardpakken. Eieren åpner den selv under Plattform →
-- Tjenester når han har prøvd den.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('gdpr', false, false, '', 'migrasjon:279')
ON CONFLICT (nokkel) DO NOTHING;
