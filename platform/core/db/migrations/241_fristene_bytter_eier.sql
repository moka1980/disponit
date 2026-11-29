-- 241 — FRISTENE OVERLEVER AT EIEREN SLUTTER.
--
-- Fristvakten (237–240) la firmaets frister hos den som satte den opp.
-- Sluttet hun, skjedde to ting, begge stille: varslene gikk fortsatt til
-- henne, og nattsveipen (238) hoppet over firmaet (`nye = -1`). Firmaet
-- trodde det hadde en vakt, og hadde ingen.
--
-- NÅ, to veier:
--
-- * AV SEG SELV: finner nattsveipen at eieren ikke lenger er et aktivt
--   medlem, flyttes de åpne fristene til en aktiv administrator (den som
--   har vært med lengst), og hun blir firmaets nye frist-eier. Finnes det
--   ingen aktiv administrator, står firmaet over som før.
-- * MED ÉN KNAPP: «Send varslene til meg» på Frister-siden flytter alle
--   åpne frister til den innloggede (`lovfrister_overta`).
--
-- EIERBYTTET ER M-21s (096): registeret eier `plikt`, så døra som skriver
-- `eier_bruker_id` bor der, eies av `disponit_plikt_eier`, krever at den
-- nye eieren er et AKTIVT medlem (096s dom 1) og skriver evidens per
-- plikt. Bare ÅPNE plikter flyttes: en lukket eller bortfalt plikt er
-- historie, og historien sier hvem som eide den da.
--
-- Runtime får IKKE døra direkte. Den nås gjennom `lovfrister_overta`
-- (innloggeren selv) og nattsveipen.
-- ============================================================

SET LOCAL ROLE disponit_plikt_eier;

-- p_ny_eier NULL = velg en aktiv administrator. p_alle = også plikter som
-- alt har en aktiv eier (knappen); ellers bare de som har mistet sin
-- (sveipen). Svarer med hvem som ble eier (NULL: ingen å gi dem til) og
-- hvor mange plikter som ble flyttet.
CREATE FUNCTION m21_overfor_plikter(p_tenant TEXT, p_ny_eier TEXT,
                                    p_alle BOOLEAN, p_aktor TEXT)
RETURNS TABLE (ny_eier TEXT, flyttet INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_ny TEXT; v_n INT := 0; r RECORD;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm21_overfor_plikter');
    v_ny := p_ny_eier;
    IF v_ny IS NULL THEN
        SELECT bm.bruker_id INTO v_ny
          FROM public.brukermedlemskap bm
         WHERE bm.tenant = p_tenant AND bm.aktiv
           AND 'admin' = ANY (bm.roller)
         ORDER BY bm.id
         LIMIT 1;
        IF v_ny IS NULL THEN
            ny_eier := NULL; flyttet := 0;
            RETURN NEXT;
            RETURN;
        END IF;
    ELSIF NOT EXISTS (SELECT 1 FROM public.brukermedlemskap bm
                       WHERE bm.tenant = p_tenant
                         AND bm.bruker_id = v_ny AND bm.aktiv) THEN
        RAISE EXCEPTION 'm21_overfor_plikter: % er ikke et aktivt medlem'
            ' av tenanten — en plikt uten eier her er en plikt ingen gjør',
            v_ny USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR r IN
        SELECT p.plikt_id, p.eier_bruker_id
          FROM public.plikt p
         WHERE p.tenant = p_tenant AND p.status = 'apen'
           AND p.eier_bruker_id <> v_ny
           AND (coalesce(p_alle, false) OR NOT EXISTS (
                   SELECT 1 FROM public.brukermedlemskap bm
                    WHERE bm.tenant = p_tenant
                      AND bm.bruker_id = p.eier_bruker_id AND bm.aktiv))
         ORDER BY p.plikt_id
           FOR UPDATE OF p
    LOOP
        UPDATE public.plikt SET eier_bruker_id = v_ny
         WHERE tenant = p_tenant AND plikt_id = r.plikt_id;
        PERFORM public.m21_evidens(
            p_tenant, r.plikt_id, 'plikt.eier_byttet', p_aktor,
            jsonb_build_object('fra', r.eier_bruker_id, 'til', v_ny));
        v_n := v_n + 1;
    END LOOP;
    ny_eier := v_ny; flyttet := v_n;
    RETURN NEXT;
END $$;

REVOKE ALL ON FUNCTION m21_overfor_plikter(TEXT, TEXT, BOOLEAN, TEXT)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION m21_overfor_plikter(TEXT, TEXT, BOOLEAN, TEXT)
    TO disponit_plattform_eier;

RESET ROLE;

SET LOCAL ROLE disponit_plattform_eier;

-- KNAPPEN: innloggeren tar over alle åpne frister, og blir den nattsveipen
-- registrerer nye frister på.
CREATE FUNCTION lovfrister_overta(p_tenant TEXT, p_bruker_id TEXT,
                                  p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_overta: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF p_bruker_id IS NULL THEN
        RAISE EXCEPTION 'lovfrister_overta: mangler bruker'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT o.flyttet INTO v_n
      FROM public.m21_overfor_plikter(p_tenant, p_bruker_id, true,
                                      p_aktor) o;
    UPDATE public.firma_pliktprofil
       SET oppdatert_av = 'bruker:' || p_bruker_id
     WHERE tenant = p_tenant;
    RETURN v_n;
END $$;

-- SVEIPEN, som 238 — med én forskjell: en eier som har sluttet, er ikke
-- lenger en stille stopp. Fristene flyttes til en aktiv administrator, og
-- registreringen prøves igjen med henne som eier.
CREATE OR REPLACE FUNCTION lovfrister_synk(p_grense INT DEFAULT 50)
RETURNS TABLE (tenant TEXT, nye INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_endret TIMESTAMPTZ;
        v_tenanter TEXT[]; v_av TEXT[]; v_i INT; v_n INT; v_ny TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    PERFORM set_config('disponit.tenant', '', true);
    SELECT greatest((SELECT max(m.endret) FROM public.plattform_pliktmal m),
                    (SELECT max(f.endret) FROM public.plattform_pliktfrist f))
      INTO v_endret;
    SELECT array_agg(k.tenant ORDER BY k.rn), array_agg(k.av ORDER BY k.rn)
      INTO v_tenanter, v_av
      FROM (SELECT p.tenant, p.oppdatert_av AS av,
                   row_number() OVER (ORDER BY p.synket NULLS FIRST,
                                               p.tenant) AS rn
              FROM public.firma_pliktprofil p
             WHERE p.synket IS NULL
                OR p.synket < coalesce(v_endret, '-infinity')
                OR p.synket < now() - interval '20 hours'
             ORDER BY p.synket NULLS FIRST, p.tenant
             LIMIT greatest(coalesce(p_grense, 50), 1)) k;
    FOR v_i IN 1 .. coalesce(array_length(v_tenanter, 1), 0) LOOP
        PERFORM set_config('disponit.tenant', v_tenanter[v_i], true);
        BEGIN
            IF v_av[v_i] NOT LIKE 'bruker:%' THEN
                RAISE EXCEPTION 'lovfrister_synk: profilen har ingen eier'
                    USING ERRCODE = 'invalid_parameter_value';
            END IF;
            v_n := public.lovfrister_registrer(
                v_tenanter[v_i], substr(v_av[v_i], 8), 'system:lovfrister');
        EXCEPTION WHEN invalid_parameter_value THEN
            -- Eieren er ikke lenger et aktivt medlem (241): gi fristene
            -- til en aktiv administrator og prøv igjen.
            v_n := -1;
            BEGIN
                SELECT o.ny_eier INTO v_ny
                  FROM public.m21_overfor_plikter(
                           v_tenanter[v_i], NULL, false,
                           'system:lovfrister') o;
                IF v_ny IS NOT NULL THEN
                    UPDATE public.firma_pliktprofil
                       SET oppdatert_av = 'bruker:' || v_ny
                     WHERE firma_pliktprofil.tenant = v_tenanter[v_i];
                    v_n := public.lovfrister_registrer(
                        v_tenanter[v_i], v_ny, 'system:lovfrister');
                END IF;
            EXCEPTION WHEN invalid_parameter_value THEN
                v_n := -1;
            END;
            -- Stempelet settes uansett, så et firma uten noen å gi
            -- fristene til prøves igjen i morgen og ikke hvert femte
            -- minutt.
            UPDATE public.firma_pliktprofil SET synket = now()
             WHERE firma_pliktprofil.tenant = v_tenanter[v_i];
        END;
        IF v_n <> 0 THEN
            tenant := v_tenanter[v_i]; nye := v_n;
            RETURN NEXT;
        END IF;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
END $$;

REVOKE ALL ON FUNCTION lovfrister_overta(TEXT, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION lovfrister_overta(TEXT, TEXT, TEXT) TO disponit;

RESET ROLE;
