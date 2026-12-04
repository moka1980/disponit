-- 266 — INNSYN SØKER MED EN GANG.
--
-- Eier 4/12/2026 la inn søkeord i Innsyn og fikk «Lagret. 0 nye treff.»
-- Det var sant og ubrukelig: Innsyn er SØKEDREVET — postene finnes ikke
-- hos oss før noen har søkt på ordet — og kilden hentes høyst hver sjette
-- time. Nye ord ble derfor ikke søkt på før opptil seks timer senere.
--
-- Nå nullstiller profillagringen klokka for innsynskilden, så neste runde
-- (innen fem minutter) søker på de nye ordene. Flaten sier det samme.
-- Ellers er funksjonen ordrett 261.

SET LOCAL ROLE disponit_m37_claimer;

CREATE OR REPLACE FUNCTION vakt_sett_profil(p_tenant TEXT, p_vakt TEXT,
                                 p_sokeord TEXT[], p_steder TEXT[],
                                 p_naeringer TEXT[], p_varsle BOOLEAN,
                                 p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'vakt_sett_profil');
    IF cardinality(coalesce(p_sokeord, '{}')) = 0
       AND cardinality(coalesce(p_steder, '{}')) = 0
       AND cardinality(coalesce(p_naeringer, '{}')) = 0 THEN
        RAISE EXCEPTION 'vakt_sett_profil: en profil uten noe kriterium'
                        ' ville truffet alt'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.vaktprofil (tenant, vakt, sokeord, steder, naeringer,
                                   varsle, endret_av)
    VALUES (p_tenant, p_vakt, coalesce(p_sokeord, '{}'),
            coalesce(p_steder, '{}'), coalesce(p_naeringer, '{}'),
            coalesce(p_varsle, true), p_aktor)
    ON CONFLICT (tenant, vakt) DO UPDATE SET
        sokeord = EXCLUDED.sokeord, steder = EXCLUDED.steder,
        naeringer = EXCLUDED.naeringer, varsle = EXCLUDED.varsle,
        endret = now(), endret_av = EXCLUDED.endret_av;
    -- Det hun ikke har tatt stilling til, regnes på nytt mot den nye
    -- profilen. Det hun har lagret eller forkastet, står.
    -- SØKEDREVET VAKT: de nye ordene er ikke søkt på ennå. Kilden hentes
    -- derfor ved første anledning (timeren går hvert femte minutt), ikke
    -- når seks timer er gått.
    IF p_vakt = 'innsyn' THEN
        UPDATE public.vaktkilde SET sist_hentet = NULL WHERE vakt = 'innsyn';
    END IF;
    DELETE FROM public.vakttreff
     WHERE tenant = p_tenant AND vakt = p_vakt AND status = 'ny';
    RETURN public.vakt_match_en(p_tenant, p_vakt);
END $$;

RESET ROLE;
