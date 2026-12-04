-- 267 — ETT DAGLIG SAMMENDRAG for alle vaktene.
--
-- Eier 4/12/2026, om det i Gradivon som har verdi for Disponits kunder:
-- «1 og 2». Punkt 1 var treff per ord (i flaten) og dette.
--
-- FØR: ett varsel per vakt per dag, sendt idet det første treffet kom.
-- Et firma med fire vakter fikk opptil fire e-poster om dagen, på
-- tilfeldige tidspunkter. NÅ: ÉN melding om morgenen (fra kl. 07, norsk
-- tid) som sier hva som er nytt i hver vakt.
--
-- HVA SOM ER «NYTT» står på TREFFET, ikke i et tidsvindu: `varslet`.
-- Et vindu («siste 24 timer») teller dobbelt når sveipen har stått, og
-- mister treff når den går tidlig. Et flagg kan ikke det.
--   * treff motoren finner            -> varslet = false
--   * treff hun fant selv ved lagring -> varslet = true (hun så dem)
--   * tatt med i et sammendrag        -> varslet = true
--   * vakten har «send meg beskjed» AV -> varslet = true med en gang
-- Eksisterende treff er alt sett eller alt varslet: DEFAULT true.

ALTER TABLE vakttreff ADD COLUMN varslet BOOLEAN NOT NULL DEFAULT true;

SET LOCAL ROLE disponit_m37_claimer;

CREATE OR REPLACE FUNCTION vakt_match_en(p_tenant TEXT, p_vakt TEXT)
RETURNS INT LANGUAGE plpgsql
SET search_path = pg_catalog AS $$
DECLARE v_p RECORD; v_n INT;
BEGIN
    SELECT p.sokeord, p.steder, p.naeringer INTO v_p
      FROM public.vaktprofil p
     WHERE p.tenant = p_tenant AND p.vakt = p_vakt;
    IF NOT FOUND THEN
        RETURN 0;
    END IF;
    INSERT INTO public.vakttreff (tenant, vakt, ekstern_id, varslet)
    SELECT p_tenant, p_vakt, v.ekstern_id, false
      FROM public.vaktpost v
     WHERE v.vakt = p_vakt AND v.synlig
       -- Et anbud, et nytt firma og en journalpost er nyheter. En
       -- støtteordning er åpen til den stenger.
       AND (p_vakt = 'tilskudd' OR v.dato > CURRENT_DATE - 60)
       AND (v.frist IS NULL OR v.frist > now())
       AND public.vakt_passer(v_p.sokeord, v_p.steder, v_p.naeringer,
                              v.tittel, v.tekst, v.part, v.sted, v.naering)
     ORDER BY v.dato DESC, v.ekstern_id
     LIMIT 200
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n;
END $$;

CREATE OR REPLACE FUNCTION vakt_sett_profil(p_tenant TEXT, p_vakt TEXT,
                                 p_sokeord TEXT[], p_steder TEXT[],
                                 p_naeringer TEXT[], p_varsle BOOLEAN,
                                 p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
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
    v_n := public.vakt_match_en(p_tenant, p_vakt);
    -- Det hun fant NÅ, ser hun på skjermen. Det skal ikke komme igjen i
    -- morgendagens sammendrag.
    UPDATE public.vakttreff SET varslet = true
     WHERE tenant = p_tenant AND vakt = p_vakt AND NOT varslet;
    RETURN v_n;
END $$;

DROP FUNCTION vakt_sveip(INT);

-- `p_naa` er testsnittet for klokka; NULL = nå.
CREATE FUNCTION vakt_sveip(p_grense INT DEFAULT 500,
                           p_naa TIMESTAMPTZ DEFAULT NULL)
RETURNS TABLE(firmaer INT, nye INT, varsler INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; f RECORD; b RECORD;
        v_kanal TEXT; v_tittel TEXT; v_rader INT; v_profiler JSONB;
        v_naa TIMESTAMPTZ := coalesce(p_naa, now());
        v_lokal TIMESTAMP; v_tall JSONB; v_sum INT;
        v_laget INT; v_admins INT;
BEGIN
    firmaer := 0; nye := 0; varsler := 0;
    v_lokal := v_naa AT TIME ZONE 'Europe/Oslo';
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    PERFORM set_config('disponit.tenant', '', true);
    -- Lista leses FERDIG mens konteksten er tom (kryss-tenant-policyen);
    -- løkkene under bytter kontekst per firma.
    SELECT coalesce(jsonb_agg(jsonb_build_object(
               'tenant', x.tenant, 'vakt', x.vakt, 'varsle', x.varsle)), '[]')
      INTO v_profiler
      FROM (SELECT p.tenant, p.vakt, p.varsle FROM public.vaktprofil p
             ORDER BY p.tenant, p.vakt
             LIMIT greatest(coalesce(p_grense, 500), 1)) x;

    -- 1. TREFFENE: hvert firma med en profil får regnet nye treff.
    FOR f IN
        SELECT e->>'tenant' AS tenant, e->>'vakt' AS vakt,
               (e->>'varsle')::boolean AS varsle
          FROM jsonb_array_elements(v_profiler) e
    LOOP
        PERFORM set_config('disponit.tenant', f.tenant, true);
        PERFORM set_config('disponit.aktor', 'vakt', true);
        firmaer := firmaer + 1;
        nye := nye + public.vakt_match_en(f.tenant, f.vakt);
        -- Vil hun ikke ha beskjed om denne vakten, er treffene «varslet»
        -- med en gang — ellers ville de veltet ut den dagen hun slår
        -- beskjeden på.
        IF NOT f.varsle THEN
            UPDATE public.vakttreff SET varslet = true
             WHERE tenant = f.tenant AND vakt = f.vakt AND NOT varslet;
        END IF;
    END LOOP;

    -- 2. SAMMENDRAGET: fra kl. 07 norsk tid, ÉN melding per administrator
    -- per dag, med tallet for hver vakt. Før sju venter treffene.
    IF extract(hour FROM v_lokal) >= 7 THEN
        FOR f IN
            SELECT DISTINCT e->>'tenant' AS tenant
              FROM jsonb_array_elements(v_profiler) e
             WHERE (e->>'varsle')::boolean
             ORDER BY 1
        LOOP
            PERFORM set_config('disponit.tenant', f.tenant, true);
            PERFORM set_config('disponit.aktor', 'vakt', true);
            SELECT jsonb_build_object(
                       'anbud',    count(*) FILTER (WHERE t.vakt = 'anbud'),
                       'tilskudd', count(*) FILTER (WHERE t.vakt = 'tilskudd'),
                       'nyefirma', count(*) FILTER (WHERE t.vakt = 'nyefirma'),
                       'innsyn',   count(*) FILTER (WHERE t.vakt = 'innsyn')),
                   count(*)::int
              INTO v_tall, v_sum
              FROM public.vakttreff t
             WHERE t.tenant = f.tenant AND t.status = 'ny' AND NOT t.varslet;
            CONTINUE WHEN v_sum = 0;
            SELECT v.tittel INTO v_tittel
              FROM public.vakttreff t
              JOIN public.vaktpost v ON v.vakt = t.vakt
                                    AND v.ekstern_id = t.ekstern_id
             WHERE t.tenant = f.tenant AND t.status = 'ny' AND NOT t.varslet
             ORDER BY t.funnet DESC, t.ekstern_id LIMIT 1;
            v_laget := 0; v_admins := 0;
            FOR b IN
                SELECT bm.bruker_id FROM public.brukermedlemskap bm
                 WHERE bm.tenant = f.tenant AND bm.aktiv
                   AND 'admin' = ANY (bm.roller)
                 ORDER BY bm.bruker_id
            LOOP
                PERFORM pg_advisory_xact_lock(
                    615774026, hashtext(f.tenant || E'\x1f' || b.bruker_id));
                SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
                 WHERE vv.tenant = f.tenant AND vv.bruker_id = b.bruker_id;
                INSERT INTO public.varsel
                    (tenant, bruker_id, art, ressurs_type, ressurs_id,
                     hendelse, tekstnokkel, parametre, epost_status)
                VALUES (f.tenant, b.bruker_id, 'vakt_treff', 'plikt',
                        'vakt:samlet', to_char(v_lokal::date, 'YYYY-MM-DD'),
                        'varsel.vakt.samlet',
                        v_tall || jsonb_build_object(
                            'antall', v_sum,
                            'tittel', coalesce(v_tittel, '')),
                        CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                                  = 'kun_portal'
                             THEN 'ikke_aktuelt' ELSE 'koet' END)
                    ON CONFLICT DO NOTHING;
                GET DIAGNOSTICS v_rader = ROW_COUNT;
                varsler := varsler + v_rader;
                v_laget := v_laget + v_rader;
                v_admins := v_admins + 1;
            END LOOP;
            -- Tatt med i en melding (eller ingen å sende til): varslet.
            -- Var dagens melding alt laget for alle, venter treffene til
            -- i morgen.
            IF v_laget > 0 OR v_admins = 0 THEN
                UPDATE public.vakttreff SET varslet = true
                 WHERE tenant = f.tenant AND status = 'ny' AND NOT varslet;
            END IF;
        END LOOP;
    END IF;

    PERFORM set_config('disponit.tenant', '', true);
    DELETE FROM public.vaktpost v
     WHERE v.vakt <> 'tilskudd' AND v.dato < CURRENT_DATE - 120
       AND NOT EXISTS (SELECT 1 FROM public.vakttreff t
                        WHERE t.vakt = v.vakt
                          AND t.ekstern_id = v.ekstern_id
                          AND t.status = 'lagret');
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN NEXT;
END $$;

REVOKE ALL ON FUNCTION vakt_sveip(INT, TIMESTAMPTZ) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION vakt_sveip(INT, TIMESTAMPTZ)
            TO disponit_domener;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION vakt_sveip(INT, TIMESTAMPTZ) TO disponit;
    END IF;
END $$;

RESET ROLE;
