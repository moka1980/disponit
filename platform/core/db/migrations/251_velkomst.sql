-- 251 — VELKOMSTEN: dagen etter at firmaet ble opprettet.
--
-- Eier 29/11: «ta de 5 etter dine forslag» — punkt 4. En ny kunde som
-- registrerte seg og ikke satte opp fristvakten samme dag, hørte aldri
-- fra oss igjen. Fristvarslene kommer bare til den som HAR frister.
--
-- NÅ: omtrent et døgn etter at firmaet ble opprettet, får hver aktive
-- administrator ÉN melding som peker til Frister-siden. Den går gjennom
-- den vanlige varselkøen (innboks og e-post, «kun portal» respekteres).
--
-- ÉN GANG PER FIRMA OG MOTTAKER: hendelsen er tom, så
-- `varsel_en_per_hendelse` gjør et gjenspill til en no-op. Vinduet er
-- 20–72 timer etter opprettelsen — et firma som er eldre enn det da
-- denne migrasjonen kjøres, får ingenting.
--
-- EIES AV `disponit_m37_claimer`, som prøveutløpssveipen (190/193): den
-- rollen har alt kryss-tenant-synet på `firma` og varselinnsettingen
-- (115). Varselarten er `fristoversikt` (243) — meldingen er en oversikt
-- over hvor fristene står, ikke en ny slags varsel.
-- ============================================================

SET LOCAL ROLE disponit_m37_claimer;

-- p_naa finnes for at porten skal kunne måle «dagen etter» uten å vente.
CREATE FUNCTION firma_koe_velkomst(p_grense INT DEFAULT 200,
                                   p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_naa TIMESTAMPTZ; f RECORD;
        b RECORD; v_kanal TEXT; v_rader INT; v_n INT := 0;
BEGIN
    v_naa := coalesce(p_naa, now());
    -- På dagtid (norsk tid): en velkomst skal ikke komme midt på natten.
    IF EXTRACT(HOUR FROM v_naa AT TIME ZONE 'Europe/Oslo')
       NOT BETWEEN 8 AND 17 THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    FOR f IN
        SELECT fi.tenant FROM public.firma fi
         WHERE fi.status IN ('prove', 'aktiv')
           AND fi.opprettet BETWEEN v_naa - interval '72 hours'
                                AND v_naa - interval '20 hours'
         ORDER BY fi.opprettet, fi.tenant
         LIMIT greatest(coalesce(p_grense, 200), 1)
    LOOP
        PERFORM set_config('disponit.tenant', f.tenant, true);
        PERFORM set_config('disponit.aktor', 'velkomst', true);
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
            INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                       ressurs_id, hendelse, tekstnokkel,
                                       parametre, epost_status)
            VALUES (f.tenant, b.bruker_id, 'fristoversikt', 'plikt',
                    'velkomst', '', 'varsel.velkomst', '{}'::jsonb,
                    CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                              = 'kun_portal'
                         THEN 'ikke_aktuelt' ELSE 'koet' END)
                ON CONFLICT DO NOTHING;
            GET DIAGNOSTICS v_rader = ROW_COUNT;
            v_n := v_n + v_rader;
        END LOOP;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION firma_koe_velkomst(INT, TIMESTAMPTZ) FROM PUBLIC;

-- SVEIPEN ER KRYSS-TENANT: ryddekontoen eier jobben der den finnes, og
-- runtime er da nektet. Der den mangler (CI, lokalt) faller den til
-- runtime, så driftsveien kan MÅLES (193-formen, ordrett).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION firma_koe_velkomst(INT, TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION firma_koe_velkomst(INT, TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION firma_koe_velkomst(INT, TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;
