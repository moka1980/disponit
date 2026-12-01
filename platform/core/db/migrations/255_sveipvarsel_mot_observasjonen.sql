-- 255 — SVEIPVARSELET: en kvartersjobb ble meldt død hver eneste natt.
--
-- FEILEN (funnet 1.12.2026, i eierens egen varselliste): 115 regner en
-- sveip som taus når `sist_kjort < now() - vinduet`. Men `sist_kjort` er
-- et ØYEBLIKKSBILDE — observatøren leser tilstandsfilene én gang i
-- døgnet (07:30 UTC), mens regelen regnes mot klokka hver gang
-- varselsenderen går. `artefaktrydding` har et vindu på 3 timer, så fra
-- 10:30 UTC hver dag så en jobb som går feilfritt hvert kvarter død ut,
-- og plattformadmin fikk «1 har ikke kjørt innenfor sitt eget vindu»
-- ved hvert døgnskifte. Et varsel som kommer hver natt uansett, er et
-- varsel ingen leser den natten det er sant.
--
-- NÅ: tausheten måles mot DA VI SÅ ETTER (`observert`), ikke mot nå.
-- «Sist kjørt var mer enn vinduet før observasjonen» er det bildet
-- faktisk kan si noe om. At bildet selv er gammelt, er et EGET funn som
-- alt finnes (`uobservert`, 30 timer) — de to skal ikke blandes.
--
-- For de nattlige sveipene (vindu 30 t) endrer dette ingenting som
-- betyr noe: de observeres rett etter at stigen har gått.
--
-- `timer_siden` i lesedøren er fortsatt alderen NÅ — det er tallet et
-- menneske vil se. Bare `taus` er endret.
--
-- Begge funksjonene er ellers ORDRETT 115. `CREATE OR REPLACE` beholder
-- eier og EXECUTE-rettigheter.
-- ============================================================

SET LOCAL ROLE disponit_m37_claimer;

CREATE OR REPLACE FUNCTION sveipeflaaten(p_tenant TEXT)
RETURNS TABLE (sveip TEXT, sist_kjort TIMESTAMPTZ,
               sammenhengende_feil INT, forventet_timer INT,
               uten_tilstandsfil BOOLEAN, ulesbar BOOLEAN,
               timer_siden NUMERIC, taus BOOLEAN, i_alarm BOOLEAN,
               observert TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'sveipeflaaten');
    RETURN QUERY
    SELECT s.sveip, s.sist_kjort, s.sammenhengende_feil,
           s.forventet_timer, s.uten_tilstandsfil, s.ulesbar,
           CASE WHEN s.sist_kjort IS NULL THEN NULL
                ELSE round(
                    EXTRACT(EPOCH FROM (now() - s.sist_kjort))
                    / 3600.0, 1) END,
           -- TAUS: aldri kjørt, eller ikke kjørt innenfor sitt eget
           -- vindu. De to er samme funn for et menneske, og skilles av
           -- `uten_tilstandsfil` for den som vil vite hvilken.
           s.sist_kjort IS NULL
             OR s.sist_kjort < s.observert
                - make_interval(hours => s.forventet_timer),
           -- I ALARM: to sammenhengende feil, ELLER en teller vi
           -- ikke kan lese. `coalesce(..., 0)` alene ville lest en
           -- ukjent teller som «ingen feil» — det trygge svaret på en
           -- ulesbar fil er at vi ikke vet, ikke at alt er bra.
           coalesce(s.sammenhengende_feil, 0) >= 2 OR s.ulesbar,
           s.observert
      FROM public.sveipestatus s
     ORDER BY s.sveip;
END $$;

CREATE OR REPLACE FUNCTION varsle_sveip_uteblitt(p_tenant TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT := 0; b RECORD; v_kanal TEXT; v_rader INT; v_dag TEXT;
        v_tause TEXT[]; v_alarm TEXT[]; v_ulesbare TEXT[];
        v_sist_observert TIMESTAMPTZ; v_uobservert BOOLEAN;
BEGIN
    PERFORM set_config('disponit.tenant', p_tenant, true);
    PERFORM set_config('disponit.aktor', 'sveipvarsel', true);

    SELECT coalesce(array_agg(s.sveip ORDER BY s.sveip), ARRAY[]::TEXT[])
      INTO v_tause FROM public.sveipestatus s
     WHERE s.sist_kjort IS NULL
        OR s.sist_kjort < s.observert
           - make_interval(hours => s.forventet_timer);
    SELECT coalesce(array_agg(s.sveip ORDER BY s.sveip), ARRAY[]::TEXT[])
      INTO v_alarm FROM public.sveipestatus s
     WHERE coalesce(s.sammenhengende_feil, 0) >= 2;
    -- EGET SETT: «vi vet ikke» er ikke det samme som «den feiler», og
    -- et varsel som slo dem sammen ville gjort en korrupt fil til en
    -- feilrapport ingen kan verifisere.
    SELECT coalesce(array_agg(s.sveip ORDER BY s.sveip), ARRAY[]::TEXT[])
      INTO v_ulesbare FROM public.sveipestatus s WHERE s.ulesbar;

    -- HVEM OBSERVERER OBSERVATØREN (CodeRabbit).
    --
    -- Er tabellen TOM, er alle tre settene over tomme — og funksjonen
    -- ville returnert 0. En observatør som aldri har kjørt ville altså
    -- gitt nøyaktig samme svar som en frisk flåte: taushet om taushet,
    -- i den ene modulen som finnes for å bryte den.
    --
    -- Formen er 090s, ordrett: `max(...)` mot et vindu. 30 timer er
    -- samme tall som backupen bruker og av samme grunn — trygt over
    -- ett døgn for en jobb som går 08:35, godt under to.
    SELECT max(s.observert) INTO v_sist_observert
      FROM public.sveipestatus s;
    v_uobservert := v_sist_observert IS NULL
                    OR v_sist_observert < now() - interval '30 hours';

    IF cardinality(v_tause) = 0 AND cardinality(v_alarm) = 0
       AND cardinality(v_ulesbare) = 0 AND NOT v_uobservert THEN
        RETURN 0;
    END IF;

    -- Hendelsen er DØGNET (UTC), som i 090: en tilstand som vedvarer
    -- gir ett nytt varsel per dag — ikke ett per kjøring, og ikke evig
    -- stillhet etter det første.
    v_dag := to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD');
    FOR b IN
        SELECT bm.bruker_id FROM public.brukermedlemskap bm
         WHERE bm.tenant = p_tenant AND bm.aktiv
           AND 'admin' = ANY (bm.roller)
         ORDER BY bm.bruker_id
    LOOP
        -- Kanalvalget leses under SAMME advisory-lås som varsel.opprett
        -- (615774026 = varsel.KANALVALGNOKKEL) — 090s begrunnelse,
        -- uendret: ellers serialiserer en avmelding som skjer akkurat
        -- nå ikke mot denne innsettingen.
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(p_tenant || E'\x1f' || b.bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = b.bruker_id;
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                   ressurs_id, hendelse, tekstnokkel,
                                   parametre, epost_status)
        VALUES (p_tenant, b.bruker_id, 'sveip_uteblitt',
                'sveipestatus', 'plattform', v_dag,
                'varsel.sveip_uteblitt',
                jsonb_build_object(
                    'tause', array_to_string(v_tause, ', '),
                    'antall_tause', cardinality(v_tause),
                    'i_alarm', array_to_string(v_alarm, ', '),
                    'antall_alarm', cardinality(v_alarm),
                    'ulesbare', array_to_string(v_ulesbare, ', '),
                    'antall_ulesbare', cardinality(v_ulesbare),
                    'uobservert', v_uobservert,
                    'sist_observert', v_sist_observert),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                          = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
             ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    RETURN v_n;
END $$;

RESET ROLE;
