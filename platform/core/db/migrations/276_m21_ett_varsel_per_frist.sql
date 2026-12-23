-- 276: M-21 (lovfrister) — ett varsel per frist.
--
-- #696 (273) løste problemet for M-22 (avtaler): en avtale som ble lagt
-- inn etter at flere varslingspunkter var passert, fikk ett varsel per
-- punkt — tre like meldinger og tre like e-poster i samme minutt.
-- Eier 23/12: SAMME HULL står igjen for lovfristene. Katalogen (M-21)
-- rullet inn frister med punktene 60/30/7 alt passert, og firmaet fikk
-- tre varsler for samme frist.
--
-- Regelen er 273s, ordrett: det mest presserende passerte punktet gir
-- varselet; de andre passerte punktene i samme periode ankres mot det
-- samme varselet, så de er brukt opp og kan ikke fyre senere. Punkter
-- som ennå ikke er nådd, varsles som før når dagen kommer. Sveipen
-- teller fortsatt hvert punkt den har behandlet.
--
-- Funksjonen er 096s, ordrett, med den ene grenen lagt til. Eier og
-- rettigheter følger med (CREATE OR REPLACE).

SET LOCAL ROLE disponit_plikt_eier;

CREATE OR REPLACE FUNCTION m21_koe_for_tenant(p_tenant TEXT, p_grense INT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE r RECORD; v_n INT := 0; v_kanal TEXT; v_varsel BIGINT;
        v_samlet BIGINT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm21_koe_for_tenant');
    PERFORM set_config('disponit.aktor', 'fristsveip', true);
    FOR r IN
        SELECT p.plikt_id, p.tittel, p.frist_ts, p.eier_bruker_id,
               v.dogn_for
          FROM public.plikt p
          JOIN public.pliktvarsling v
            ON v.tenant = p.tenant AND v.plikt_id = p.plikt_id
         WHERE p.tenant = p_tenant
           AND p.status = 'apen'
           -- Punktet er NÅDD. En frist som alt er passert treffer alle
           -- sine punkter — en plikt som registreres for sent skal
           -- varsles, ikke ties i hjel.
           AND p.frist_ts - (v.dogn_for * interval '1 day') <= now()
           AND NOT EXISTS (
               SELECT 1 FROM public.pliktvarsel_sendt s
                WHERE s.tenant = p.tenant AND s.plikt_id = p.plikt_id
                  AND s.dogn_for = v.dogn_for AND s.frist_ts = p.frist_ts)
         -- Nærmeste frist først, og det mest presserende punktet først
         -- innen hver plikt: treffer sveipen taket sitt, er det de
         -- viktigste varslene som er ute.
         ORDER BY p.frist_ts, p.plikt_id, v.dogn_for
         LIMIT greatest(coalesce(p_grense, 100), 1)
    LOOP
        -- PUNKTET LÅSES FØRST (091-formen). Låsen er det som gjør at
        -- varselet kan skrives FØR ankeret uten at to samtidige sveip
        -- begge rekker å køe: uten den måtte ankeret vært først, og da
        -- ville `varsel_ref` krevd en etterfølgende UPDATE — som
        -- append-only-vakten på ankeret (§2) med rette nekter. Låsen er
        -- transaksjonslokal og slippes med forpassets egen commit.
        PERFORM pg_advisory_xact_lock(
            2101096,
            hashtext(p_tenant || E'\x1f' || r.plikt_id::text
                     || E'\x1f' || r.dogn_for::text
                     || E'\x1f' || r.frist_ts::text));
        -- …og re-les under låsen. Utvalget over ble lest før låsen, så
        -- en sveip som ventet her skal se det den andre nettopp skrev.
        CONTINUE WHEN EXISTS (
            SELECT 1 FROM public.pliktvarsel_sendt s
             WHERE s.tenant = p_tenant AND s.plikt_id = r.plikt_id
               AND s.dogn_for = r.dogn_for AND s.frist_ts = r.frist_ts);
        -- 276: ETT VARSEL PER FRIST, IKKE ETT PER PASSERTE PUNKT. Har et
        -- mer presserende punkt (lavere `dogn_for`) i SAMME periode alt
        -- fått varselet sitt, er dette punktet innhentet: en plikt som
        -- registreres dagen før fristen skal gi én melding, ikke tre
        -- like. Punktet ankres likevel — mot varselet som dekker det —
        -- så det aldri kan fyre senere. Utvalget er sortert på
        -- `dogn_for`, så det mest presserende punktet er alltid
        -- behandlet først.
        SELECT s.varsel_ref INTO v_samlet
          FROM public.pliktvarsel_sendt s
         WHERE s.tenant = p_tenant AND s.plikt_id = r.plikt_id
           AND s.frist_ts = r.frist_ts
           AND s.dogn_for < r.dogn_for
         ORDER BY s.dogn_for LIMIT 1;
        IF v_samlet IS NOT NULL THEN
            INSERT INTO public.pliktvarsel_sendt
                (tenant, plikt_id, dogn_for, frist_ts, varsel_ref)
            VALUES (p_tenant, r.plikt_id, r.dogn_for, r.frist_ts,
                    v_samlet);
            PERFORM public.m21_evidens(
                p_tenant, r.plikt_id, 'plikt.fristvarsel_koet',
                'fristsveip',
                jsonb_build_object('dogn_for', r.dogn_for,
                                   'frist_ts', r.frist_ts,
                                   'varsel_ref', v_samlet,
                                   'samlet', true));
            v_n := v_n + 1;
            CONTINUE;
        END IF;
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = r.eier_bruker_id;
        -- `hendelse` bærer BÅDE punktet og fristen: to forekomster av
        -- samme plikt er to forskjellige varsler, ikke ett gjentatt
        -- (026s begrunnelse for leddet, ordrett).
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
            ressurs_id, hendelse, tekstnokkel, parametre, epost_status)
        VALUES (p_tenant, r.eier_bruker_id, 'pliktfrist', 'plikt',
                r.plikt_id::text,
                r.dogn_for::text || '@'
                    -- Mikrosekundpresisjon i UTC: leddet må skille to
                    -- forekomster like nøyaktig som ankerets PK gjør
                    -- det, ellers ville to nære frister kollidert i
                    -- `varsel_en_per_hendelse` og felt hele sveipen.
                    || to_char(r.frist_ts AT TIME ZONE 'UTC',
                               'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
                'varsel.pliktfrist',
                jsonb_build_object('tittel', r.tittel,
                                   'dogn_for', r.dogn_for,
                                   'frist', to_char(
                                       r.frist_ts AT TIME ZONE 'UTC',
                                       'YYYY-MM-DD')),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                          = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
        RETURNING id INTO v_varsel;
        -- ANKERET, I SAMME TRANSAKSJON og ferdig utfylt ved fødselen.
        -- Rekkefølgen (varsel → anker) er trygg fordi låsen over eier
        -- punktet: ruller transaksjonen tilbake, forsvinner BEGGE, og
        -- committer den, står begge. Et varsel uten anker og et anker
        -- uten varsel er dermed like urepresenterbare.
        INSERT INTO public.pliktvarsel_sendt
            (tenant, plikt_id, dogn_for, frist_ts, varsel_ref)
        VALUES (p_tenant, r.plikt_id, r.dogn_for, r.frist_ts, v_varsel);
        PERFORM public.m21_evidens(
            p_tenant, r.plikt_id, 'plikt.fristvarsel_koet', 'fristsveip',
            jsonb_build_object('dogn_for', r.dogn_for,
                               'frist_ts', r.frist_ts,
                               'varsel_ref', v_varsel));
        v_n := v_n + 1;
    END LOOP;
    RETURN v_n;
END $$;

RESET ROLE;
