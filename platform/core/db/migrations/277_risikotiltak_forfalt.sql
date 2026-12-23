-- 277: Risiko — varsel når fristen for et tiltak er gått ut.
--
-- 275 lot lederen skrive et tiltak med ansvarlig og frist. Gikk fristen
-- ut, sto det «over fristen» på Risiko-siden — og ingen fikk vite det
-- uten å åpne siden. Et tiltak ingen blir minnet om, er et tiltak som
-- blir stående.
--
-- NÅ: dagen etter fristen får hver aktive administrator ETT varsel
-- (innboks og e-post; «kun portal» respekteres). Den ansvarlige er
-- fritekst i 275 og kan ikke varsles selv — navnet står i meldingen.
--
-- ÉN GANG PER TILTAK OG FRIST: hendelsen er fristdatoen, så
-- `varsel_en_per_hendelse` gjør et gjenspill til en no-op, og en frist
-- som flyttes gir et nytt varsel når DEN går ut. Vinduet er sju dager
-- (249-formen): tiltak som alt var eldre enn det da migrasjonen ble
-- kjørt, varsles ikke i ettertid.
--
-- EIES AV `disponit_m37_claimer`, som 275s dører. Sveipen er kryss-tenant
-- på M-21s form (096/249): ÉN policy lar claimeren lese `risiko` når
-- ingen tenantkontekst er satt — bare for å finne HVILKE firmaer som har
-- noe forfalt. Selve varslingen skjer med konteksten bundet til ett firma
-- om gangen. Firmalisten hentes ikke fra `firma`: eldre tenanter har
-- ingen rad der (190), og skal varsles like fullt.

CREATE POLICY risiko_sveip_tenantliste ON risiko
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);

-- Varselarten, utvidet additivt (096/098/115/253/254/261/274-formen).
DO $$
DECLARE r RECORD; def TEXT;
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname = 'varsel_art_chk'
    LOOP
        CONTINUE WHEN r.def LIKE '%''risikotiltak_forfalt''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))',
                                     'risikotiltak_forfalt'));
        IF def NOT LIKE '%''risikotiltak_forfalt''%' THEN
            RAISE EXCEPTION '277: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

SET LOCAL ROLE disponit_m37_claimer;

-- Ett firma. p_idag er datoen forfallet regnes fra (norsk tid).
CREATE FUNCTION risiko_forfalt_for_tenant(p_tenant TEXT, p_idag DATE)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE r RECORD; v_kanal TEXT; v_rader INT; v_n INT := 0;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant,
                                       'risiko_forfalt_for_tenant');
    FOR r IN
        SELECT x.risiko_id, x.fare, x.omrade, x.frist,
               coalesce(nullif(x.ansvarlig, ''), '–') AS ansvarlig,
               m.bruker_id
          FROM public.risiko x
          JOIN public.brukermedlemskap m
            ON m.tenant = p_tenant AND m.aktiv
           AND 'admin' = ANY (m.roller)
         WHERE x.tenant = p_tenant AND x.status = 'apen'
           -- Uten et skrevet tiltak er det ingenting som er forsinket —
           -- siden sier «mangler tiltak», ikke «over fristen».
           AND x.tiltak ~ '[^[:space:]]'
           AND x.frist BETWEEN p_idag - 7 AND p_idag - 1
         ORDER BY x.frist, x.risiko_id, m.bruker_id
    LOOP
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(p_tenant || E'\x1f' || r.bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = r.bruker_id;
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                   ressurs_id, hendelse, tekstnokkel,
                                   parametre, epost_status)
        VALUES (p_tenant, r.bruker_id, 'risikotiltak_forfalt', 'plikt',
                'risiko:' || r.risiko_id::text,
                to_char(r.frist, 'YYYY-MM-DD'),
                'varsel.risikotiltak_forfalt',
                jsonb_build_object(
                    'fare', r.fare, 'omrade', r.omrade,
                    'frist', to_char(r.frist, 'DD.MM.YYYY'),
                    'ansvarlig', r.ansvarlig),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal') = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
            ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    RETURN v_n;
END $$;

-- SVEIPEN. Mellom 07 og 19 norsk tid — et varsel om at noe er forsinket,
-- skal ikke komme midt på natten. p_naa finnes for porten.
CREATE FUNCTION risiko_koe_forfalt(p_grense INT DEFAULT 500,
                                   p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_lokal TIMESTAMP;
        v_tenanter TEXT[]; v_t TEXT; v_n INT := 0;
BEGIN
    v_lokal := coalesce(p_naa, now()) AT TIME ZONE 'Europe/Oslo';
    IF EXTRACT(HOUR FROM v_lokal) NOT BETWEEN 7 AND 18 THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    -- TENANTLISTEN MATERIALISERES FØR konteksten bindes (096-lærdommen):
    -- policyen over leser nøyaktig den GUC-en løkka setter.
    PERFORM set_config('disponit.tenant', '', true);
    SELECT array_agg(DISTINCT x.tenant ORDER BY x.tenant)
      INTO v_tenanter
      FROM public.risiko x
     WHERE x.status = 'apen'
       AND x.frist BETWEEN v_lokal::date - 7 AND v_lokal::date - 1;
    FOREACH v_t IN ARRAY COALESCE(v_tenanter, ARRAY[]::TEXT[]) LOOP
        EXIT WHEN v_n >= greatest(coalesce(p_grense, 500), 1);
        PERFORM set_config('disponit.tenant', v_t, true);
        PERFORM set_config('disponit.aktor', 'risikovarsel', true);
        v_n := v_n + public.risiko_forfalt_for_tenant(v_t, v_lokal::date);
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION risiko_forfalt_for_tenant(TEXT, DATE) FROM PUBLIC;
REVOKE ALL ON FUNCTION risiko_koe_forfalt(INT, TIMESTAMPTZ) FROM PUBLIC;

-- SVEIPEN ER KRYSS-TENANT: ryddekontoen eier jobben der den finnes, og
-- runtime er da nektet. Der den mangler (CI, lokalt) faller den til
-- runtime, så driftsveien kan MÅLES (193-formen, ordrett).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION risiko_koe_forfalt(INT, TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION risiko_koe_forfalt(INT, TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION risiko_koe_forfalt(INT, TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;
