-- 246 — REGISTRERINGEN ÅPNES OG STENGES I PLATTFORMADMIN.
--
-- Eier 17/9: testperiode — registreringen er skjult på forsiden «før alt
-- er på plass». Bryteren var en konstant i klienten
-- (`REGISTRERING_AAPEN = false`), så å åpne var en kodeendring. Eier
-- 27/11: «alt må betjenes via dashboard … ikke gjennom koden».
--
-- NÅ: ett felt på plattformens innstillingsrad (236). STANDARDEN ER
-- STENGT — migrasjonen åpner ingenting. Forsiden leser feltet fra
-- `GET /v1/registrering/valg` og viser «Prøv gratis» og registreringskortet
-- bare når det er sant.
--
-- NYE DØRER, ingen endrede: 236s dører beholder signaturen sin.
-- ============================================================

ALTER TABLE plattform_innstilling
    ADD COLUMN registrering_aapen BOOLEAN NOT NULL DEFAULT false;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION plattform_registrering_aapen()
RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT coalesce((SELECT i.registrering_aapen
                       FROM public.plattform_innstilling i WHERE i.id = 1),
                    false)
$$;

CREATE FUNCTION plattform_registrering_aapen_sett(p_bruker_id TEXT,
                                                  p_aapen BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_registrering_aapen_sett');
    IF p_aapen IS NULL THEN
        RAISE EXCEPTION 'plattform_registrering_aapen_sett: mangler verdi'
            USING ERRCODE = 'check_violation';
    END IF;
    UPDATE public.plattform_innstilling
       SET registrering_aapen = p_aapen, endret = now(),
           endret_av = 'bruker:' || p_bruker_id
     WHERE id = 1 AND registrering_aapen IS DISTINCT FROM p_aapen;
END $$;

REVOKE ALL ON FUNCTION plattform_registrering_aapen() FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_registrering_aapen_sett(TEXT, BOOLEAN)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_registrering_aapen() TO disponit;
GRANT EXECUTE ON FUNCTION plattform_registrering_aapen_sett(TEXT, BOOLEAN)
    TO disponit;

RESET ROLE;
