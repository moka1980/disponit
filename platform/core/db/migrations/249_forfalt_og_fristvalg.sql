-- 249 — FORFALT UTEN Å VÆRE LEVERT: eieren får vite det. Og ukesbrevet
-- kan slås av.
--
-- Eier 29/11: «ta de 5 etter dine forslag» — punkt 1 og en del av punkt 3.
--
-- FORFALT. Fristvarslene (096) går til den som har ansvaret, 30, 7 og 1
-- døgn FØR. Etter fristen kommer ingenting — og etter 244 er den som har
-- ansvaret ofte en annen enn eieren. Glemmer regnskapsføreren en frist,
-- fikk eieren først vite det når hun selv åpnet siden. Nå: dagen etter at
-- en frist er passert uten kvittering, får HVER aktive administrator i
-- firmaet ett varsel, og den ansvarlige ett (om hun ikke alt er
-- administrator). Ett per frist per mottaker — hendelsen er fristen selv.
--
-- BARE FERSKT FORFALTE (de siste sju dagene): en frist som har stått
-- forfalt i måneder, er ikke en nyhet, og den første kjøringen etter
-- denne migrasjonen skal ikke sende en flom. Ukesbrevet (243) minner om
-- de gamle hver mandag.
--
-- UKESBREVET AV/PÅ PER FIRMA (`firma_fristvalg`). 243 hadde bare brukerens
-- eget «kun portal». Et firma som ikke vil ha mandagsbrevet, slår det av
-- på Frister-siden. PÅ er standarden.
--
-- BEGGE SVEIPENE BOR I M-21 (096) og kalles fra evidensreaperen, som 243.
-- ============================================================

-- VARSELENUMET, utvidet additivt (096/098/115/243-formen).
DO $$
DECLARE r RECORD; def TEXT; ny TEXT := 'frist_forfalt';
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname = 'varsel_art_chk'
    LOOP
        CONTINUE WHEN r.def LIKE '%''' || ny || '''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))', ny));
        IF def NOT LIKE '%''' || ny || '''%' THEN
            RAISE EXCEPTION '249: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

CREATE TABLE firma_fristvalg (
    tenant    TEXT PRIMARY KEY CHECK (length(btrim(tenant)) > 0),
    ukesbrev  BOOLEAN NOT NULL DEFAULT true,
    endret    TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av TEXT NOT NULL CHECK (endret_av ~ '[^[:space:]]')
);
ALTER TABLE firma_fristvalg ENABLE ROW LEVEL SECURITY;
ALTER TABLE firma_fristvalg FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON firma_fristvalg
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

REVOKE ALL ON TABLE firma_fristvalg FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE firma_fristvalg
    TO disponit_plattform_eier;
-- Ukesbrevsveipen leser valget med konteksten bundet til firmaet.
GRANT SELECT ON TABLE firma_fristvalg TO disponit_plikt_eier;

SET LOCAL ROLE disponit_plikt_eier;

-- Ett firma. p_idag er datoen forfallet regnes fra (norsk tid).
CREATE FUNCTION m21_forfalt_for_tenant(p_tenant TEXT, p_idag DATE)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE r RECORD; v_kanal TEXT; v_rader INT; v_n INT := 0;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm21_forfalt_for_tenant');
    PERFORM set_config('disponit.aktor', 'forfaltvarsel', true);
    FOR r IN
        SELECT p.plikt_id, p.tittel, p.frist_ts, m.bruker_id,
               coalesce(nullif(btrim(coalesce(e.profil->>'visningsnavn', '')),
                               ''), '–') AS ansvarlig
          FROM public.plikt p
          LEFT JOIN public.brukeridentitet e
            ON e.bruker_id = p.eier_bruker_id
          -- Mottakerne: hver aktive administrator, og den ansvarlige selv.
          JOIN public.brukermedlemskap m
            ON m.tenant = p_tenant AND m.aktiv
           AND ('admin' = ANY (m.roller) OR m.bruker_id = p.eier_bruker_id)
         WHERE p.tenant = p_tenant AND p.status = 'apen'
           AND (p.frist_ts AT TIME ZONE 'Europe/Oslo')::date
               BETWEEN p_idag - 7 AND p_idag - 1
         ORDER BY p.frist_ts, p.plikt_id, m.bruker_id
    LOOP
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(p_tenant || E'\x1f' || r.bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = r.bruker_id;
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                   ressurs_id, hendelse, tekstnokkel,
                                   parametre, epost_status)
        VALUES (p_tenant, r.bruker_id, 'frist_forfalt', 'plikt',
                r.plikt_id::text,
                to_char(r.frist_ts AT TIME ZONE 'UTC',
                        'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
                'varsel.frist_forfalt',
                jsonb_build_object(
                    'tittel', r.tittel,
                    'frist', to_char(r.frist_ts AT TIME ZONE 'Europe/Oslo',
                                     'DD.MM.YYYY'),
                    'ansvarlig', r.ansvarlig),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal') = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
            ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    RETURN v_n;
END $$;

-- SVEIPEN. Mellom 07 og 19 norsk tid — et varsel om at noe er forfalt,
-- skal ikke komme midt på natten. p_naa finnes for porten.
CREATE FUNCTION m21_koe_forfalt(p_grense INT DEFAULT 500,
                                p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_tenanter TEXT[]; v_t TEXT;
        v_lokal TIMESTAMP; v_n INT := 0;
BEGIN
    v_lokal := coalesce(p_naa, now()) AT TIME ZONE 'Europe/Oslo';
    IF EXTRACT(HOUR FROM v_lokal) NOT BETWEEN 7 AND 18 THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    PERFORM set_config('disponit.tenant', '', true);
    SELECT array_agg(DISTINCT p.tenant ORDER BY p.tenant)
      INTO v_tenanter
      FROM public.plikt p
     WHERE p.status = 'apen'
       AND p.frist_ts < coalesce(p_naa, now())
       AND p.frist_ts > coalesce(p_naa, now()) - interval '9 days';
    FOREACH v_t IN ARRAY COALESCE(v_tenanter, ARRAY[]::TEXT[]) LOOP
        EXIT WHEN v_n >= greatest(coalesce(p_grense, 500), 1);
        PERFORM set_config('disponit.tenant', v_t, true);
        v_n := v_n + public.m21_forfalt_for_tenant(v_t, v_lokal::date);
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

-- UKESBREVSVEIPEN, som 243 — men et firma som har slått brevet av, hoppes
-- over. Valget leses med konteksten bundet til firmaet.
CREATE OR REPLACE FUNCTION m21_koe_ukesbrev(p_grense INT DEFAULT 500,
                                            p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_tenanter TEXT[]; v_t TEXT;
        v_lokal TIMESTAMP; v_n INT := 0;
BEGIN
    v_lokal := coalesce(p_naa, now()) AT TIME ZONE 'Europe/Oslo';
    IF EXTRACT(ISODOW FROM v_lokal) <> 1
       OR EXTRACT(HOUR FROM v_lokal) NOT BETWEEN 6 AND 11 THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    PERFORM set_config('disponit.tenant', '', true);
    SELECT array_agg(DISTINCT p.tenant ORDER BY p.tenant)
      INTO v_tenanter
      FROM public.plikt p
     WHERE p.status = 'apen'
       AND p.frist_ts <= coalesce(p_naa, now()) + interval '15 days';
    FOREACH v_t IN ARRAY COALESCE(v_tenanter, ARRAY[]::TEXT[]) LOOP
        EXIT WHEN v_n >= greatest(coalesce(p_grense, 500), 1);
        PERFORM set_config('disponit.tenant', v_t, true);
        CONTINUE WHEN EXISTS (SELECT 1 FROM public.firma_fristvalg v
                               WHERE v.tenant = v_t AND NOT v.ukesbrev);
        v_n := v_n + public.m21_ukesbrev_for_tenant(
            v_t, to_char(v_lokal, 'IYYY-"W"IW'), v_lokal::date);
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION m21_forfalt_for_tenant(TEXT, DATE) FROM PUBLIC;
REVOKE ALL ON FUNCTION m21_koe_forfalt(INT, TIMESTAMPTZ) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION m21_koe_forfalt(INT, TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION m21_koe_forfalt(INT, TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION m21_koe_forfalt(INT, TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION firma_fristvalg_les(p_tenant TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'firma_fristvalg_les: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN coalesce((SELECT v.ukesbrev FROM public.firma_fristvalg v
                      WHERE v.tenant = p_tenant), true);
END $$;

CREATE FUNCTION firma_fristvalg_sett(p_tenant TEXT, p_ukesbrev BOOLEAN,
                                     p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'firma_fristvalg_sett: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    INSERT INTO public.firma_fristvalg (tenant, ukesbrev, endret, endret_av)
    VALUES (p_tenant, coalesce(p_ukesbrev, true), now(), p_aktor)
    ON CONFLICT (tenant) DO UPDATE SET
        ukesbrev = EXCLUDED.ukesbrev, endret = EXCLUDED.endret,
        endret_av = EXCLUDED.endret_av;
END $$;

REVOKE ALL ON FUNCTION firma_fristvalg_les(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION firma_fristvalg_sett(TEXT, BOOLEAN, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION firma_fristvalg_les(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION firma_fristvalg_sett(TEXT, BOOLEAN, TEXT)
    TO disponit;

RESET ROLE;
