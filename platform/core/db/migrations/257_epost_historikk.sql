-- 257 — ELDRE E-POST ER KUNDENS VALG.
--
-- Eier 1/12/2026, etter å ha koblet til en postboks med tre meldinger og
-- sett at bare den fjerde kom inn: «vi kan ha den alternativ: 30 dager
-- som valg og hele eposten at kunden kan selv velge».
--
-- Innhentingen starter fortsatt FRA NÅ (229). Det nye er et ØNSKE på
-- kilden, satt fra E-post-siden: `30d` (siste 30 dager) eller `alt` (hele
-- postboksen). Innhenteren leser ønsket, flytter cursoren bakover og
-- nuller det i samme oppdatering. Derfra går hentingen som ellers: eldst
-- først, noen få per runde, og det som alt er hentet lagres ikke to
-- ganger (`ON CONFLICT DO NOTHING` i 088).
--
-- EGEN KOLONNE, ikke cursoren: web-API-rollen har med vilje ingen
-- tilgang til `delta_token` (kolonnegrantene i `migrer.py`). Ønsket er
-- kundens ord; cursoren er innhenterens.
ALTER TABLE epost_kilde
    ADD COLUMN IF NOT EXISTS historikk_onske TEXT
        CONSTRAINT epost_kilde_historikk_onske_gyldig
            CHECK (historikk_onske IN ('30d', 'alt'));
