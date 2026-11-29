-- 243 — UKESBREVET: ukens frister, hver mandag.
--
-- Eier 29/11: «gjør punktene etter hverandre» — punkt 2. Fristvarslene
-- (096) kommer ett og ett, 30, 7 og 1 døgn før. Det er riktig for den ene
-- fristen, men ingen ser HELE uka — og et firma med femten frister i
-- året hører fra oss femten ganger tre, aldri samlet.
--
-- NÅ: hver mandag morgen får den som eier åpne frister ÉN melding med det
-- som forfaller de neste 14 dagene og det som alt er forfalt. Den står i
-- innboksen i Disponit og går på e-post som alle andre varsler — samme
-- kø, samme sender, samme valg («kun portal» gir ingen e-post).
--
-- IKKE ET BREV UTEN INNHOLD: har eieren ingenting som forfaller og
-- ingenting forfalt, sendes ingenting. Et ukesbrev som sier «ingenting»
-- hver mandag, er det folk lager en filterregel for.
--
-- ÉN GANG PER UKE: hendelsen er ISO-uka. Sveipen kalles hvert femte
-- minutt (evidensreaperen), men køer bare i vinduet mandag 06–12 norsk
-- tid, og `varsel_en_per_hendelse` gjør et gjenspill til en no-op.
--
-- BOR I M-21 (096): registeret eier `plikt`, og bare dørenes eier leser
-- det. Formen er `m21_koe_fristvarsler` sin, ordrett: kryss-tenant-synet
-- brukes bare til å finne tenantene, og hver innsetting skjer med
-- konteksten bundet til radens tenant.
-- ============================================================

-- VARSELENUMET, utvidet additivt (096/098/115-formen).
DO $$
DECLARE r RECORD; def TEXT; ny TEXT := 'fristoversikt';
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
            RAISE EXCEPTION '243: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

SET LOCAL ROLE disponit_plikt_eier;

-- Ett firma, én uke. p_uke er hendelsen («2026-W49»), p_idag datoen brevet
-- regnes fra (norsk tid). Svarer med antall brev som ble køet.
CREATE FUNCTION m21_ukesbrev_for_tenant(p_tenant TEXT, p_uke TEXT,
                                        p_idag DATE)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE b RECORD; v_kanal TEXT; v_rader INT; v_n INT := 0;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm21_ukesbrev_for_tenant');
    PERFORM set_config('disponit.aktor', 'ukesbrev', true);
    FOR b IN
        SELECT x.eier_bruker_id,
               count(*) FILTER (WHERE x.dato >= p_idag) AS kommer,
               count(*) FILTER (WHERE x.dato < p_idag) AS forfalt,
               -- De ti første, forfalte først (de er eldst). Tittelen er
               -- kundens egen tekst — samme som fristvarselet alt bærer.
               (SELECT string_agg(to_char(y.dato, 'DD.MM') || ' ' || y.tittel,
                                  ' · ' ORDER BY y.dato, y.plikt_id)
                  FROM (SELECT p2.plikt_id, p2.tittel,
                               (p2.frist_ts AT TIME ZONE 'Europe/Oslo')::date
                                   AS dato
                          FROM public.plikt p2
                         WHERE p2.tenant = p_tenant AND p2.status = 'apen'
                           AND p2.eier_bruker_id = x.eier_bruker_id
                           AND (p2.frist_ts AT TIME ZONE 'Europe/Oslo')::date
                               <= p_idag + 14
                         ORDER BY p2.frist_ts, p2.plikt_id
                         LIMIT 10) y) AS liste
          FROM (SELECT p.eier_bruker_id,
                       (p.frist_ts AT TIME ZONE 'Europe/Oslo')::date AS dato
                  FROM public.plikt p
                 WHERE p.tenant = p_tenant AND p.status = 'apen'
                   AND (p.frist_ts AT TIME ZONE 'Europe/Oslo')::date
                       <= p_idag + 14) x
          -- Bare til den som fortsatt er med: et brev til en som har
          -- sluttet, er et brev ingen leser (241 flytter fristene).
          JOIN public.brukermedlemskap bm
            ON bm.tenant = p_tenant AND bm.bruker_id = x.eier_bruker_id
           AND bm.aktiv
         GROUP BY x.eier_bruker_id
         ORDER BY x.eier_bruker_id
    LOOP
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(p_tenant || E'\x1f' || b.eier_bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = b.eier_bruker_id;
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                   ressurs_id, hendelse, tekstnokkel,
                                   parametre, epost_status)
        VALUES (p_tenant, b.eier_bruker_id, 'fristoversikt', 'plikt',
                'ukesbrev', p_uke, 'varsel.fristoversikt',
                jsonb_build_object(
                    'kommer', b.kommer, 'forfalt', b.forfalt,
                    'liste', b.liste
                        || CASE WHEN b.kommer + b.forfalt > 10
                                THEN ' · +' || (b.kommer + b.forfalt - 10)
                                ELSE '' END),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal') = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
            ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    RETURN v_n;
END $$;

-- SVEIPEN. p_naa finnes for at porten skal kunne måle en mandag uten å
-- vente på en. Bare timerrollen har EXECUTE.
CREATE FUNCTION m21_koe_ukesbrev(p_grense INT DEFAULT 500,
                                 p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_tenanter TEXT[]; v_t TEXT;
        v_lokal TIMESTAMP; v_n INT := 0;
BEGIN
    v_lokal := coalesce(p_naa, now()) AT TIME ZONE 'Europe/Oslo';
    -- Mandag (ISO-dag 1) mellom 06 og 12 norsk tid.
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
        v_n := v_n + public.m21_ukesbrev_for_tenant(
            v_t, to_char(v_lokal, 'IYYY-"W"IW'), v_lokal::date);
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION m21_ukesbrev_for_tenant(TEXT, TEXT, DATE) FROM PUBLIC;
REVOKE ALL ON FUNCTION m21_koe_ukesbrev(INT, TIMESTAMPTZ) FROM PUBLIC;

-- SVEIPEN ER KRYSS-TENANT: ryddekontoen eier jobben der den finnes, og
-- runtime er da nektet. Der den mangler (CI, lokalt) faller den til
-- runtime, så driftsveien kan MÅLES (193-formen, ordrett).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION m21_koe_ukesbrev(INT, TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION m21_koe_ukesbrev(INT, TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION m21_koe_ukesbrev(INT, TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;
