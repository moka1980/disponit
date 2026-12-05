-- 274: Avvik — kundens enkle side oppå HMS- og avviksmottaket (M-53).
--
-- M-53 (127) har registeret, varslervernet og oppbevaringsreglene. Det
-- som manglet for at et lite firma skal kunne BRUKE det:
--
--   1. En ansatt kunne ikke melde. Skriveveien krevde
--      `bestilling:opprett`, som bare administrator har. Den nye siden
--      melder gjennom `/v1/avvik` med scopet `avvik:meld`, som hver
--      ansatt har (autorisasjon.py). Døra er den samme: `m53_meld_avvik`.
--
--   2. Ingen fikk vite at noe var meldt. v1 «sender ingen melding».
--      `avvik_varsle_ledere` legger ETT varsel til hver administrator
--      når et avvik kommer inn. Varselet bærer type og sted — aldri hvem
--      som meldte. Funksjonen får ikke vite det heller.
--
--   3. Siden må vite om mottaket er slått på før den viser skjemaet.
--      `avvik_klar` svarer ja eller nei, ikke noe annet.
--
-- Ingen tabell i 127 er endret, og ingen dør der er rørt.

INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('avvik', true, true,
        'Ansatte melder avvik og nestenulykker fra mobilen, også '
        'anonymt. Lederen ser dem, skriver hva som ble gjort, og har '
        'dokumentasjonen når Arbeidstilsynet spør.', 'migrasjon:274')
ON CONFLICT (nokkel) DO NOTHING;

-- `avvik:meld` — speilet av `api/autorisasjon.py` (port 26 i
-- `test_gate14b` måler de to mot hverandre). Hver ansatt kan melde.
INSERT INTO rolle_scope (rolle, scope) VALUES
    ('leser',           'avvik:meld'),
    ('sikkerhet',       'avvik:meld'),
    ('admin',           'avvik:meld'),
    ('godkjenner',      'avvik:meld'),
    ('policyforvalter', 'avvik:meld')
ON CONFLICT DO NOTHING;

-- Varselarten, utvidet additivt (096/098/115/253/254/261-formen).
DO $$
DECLARE r RECORD; def TEXT;
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname = 'varsel_art_chk'
    LOOP
        CONTINUE WHEN r.def LIKE '%''avvik_meldt''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))', 'avvik_meldt'));
        IF def NOT LIKE '%''avvik_meldt''%' THEN
            RAISE EXCEPTION '274: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

SET LOCAL ROLE disponit_hms_eier;

-- ER MOTTAKET SLÅTT PÅ? Grensene er satt, og hver avvikstype har en
-- regel som gjelder i dag og holder seg under taket — nøyaktig det
-- `m53_meld_avvik` krever. Svaret er ett bit: en ansatt uten lesetilgang
-- til registeret skal kunne få det uten å få noe annet.
CREATE FUNCTION avvik_klar(p_tenant TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_maks INT; v_typer INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'avvik_klar');
    SELECT k.oppbevaring_maks_dogn INTO v_maks
      FROM public.hmskrav k WHERE k.tenant = p_tenant;
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT count(DISTINCT r.avvikstype) INTO v_typer
      FROM public.hmsregelverk r
     WHERE r.tenant = p_tenant
       AND public.m53_regel_gyldig(r.gyldig_fra, r.gyldig_til)
       AND r.oppbevaring_dogn <= v_maks
       AND r.avvikstype IN ('naerulykke', 'personskade', 'sykdom',
                            'materiell', 'psykososialt', 'varsel');
    RETURN v_typer = 6;
END $$;

REVOKE ALL ON FUNCTION avvik_klar(TEXT) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION avvik_klar(TEXT) TO disponit;
    END IF;
END $$;

RESET ROLE;

SET LOCAL ROLE disponit_m37_claimer;

-- ETT VARSEL TIL HVER ADMINISTRATOR NÅR ET AVVIK ER MELDT.
--
-- VARSLERVERNET: funksjonen tar ikke imot hvem som meldte, og kan derfor
-- ikke skrive det noe sted. `p_ikke_bruker` er den ENE brukeren som ikke
-- skal varsles om sin egen melding — API-et sender den bare for et
-- NAVNGITT avvik. For et anonymt avvik er den NULL, og da varsles alle
-- administratorer, også melderen om hun er en: et varsel som uteble hos
-- akkurat én, ville pekt på henne.
CREATE FUNCTION avvik_varsle_ledere(p_tenant TEXT, p_avvik_id UUID,
                                    p_typenavn TEXT, p_sted TEXT,
                                    p_ikke_bruker TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE b RECORD; v_kanal TEXT; v_n INT := 0; v_rader INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'avvik_varsle_ledere');
    FOR b IN
        SELECT bm.bruker_id FROM public.brukermedlemskap bm
         WHERE bm.tenant = p_tenant AND bm.aktiv
           AND 'admin' = ANY (bm.roller)
           AND (p_ikke_bruker IS NULL OR bm.bruker_id <> p_ikke_bruker)
         ORDER BY bm.bruker_id
    LOOP
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = b.bruker_id;
        INSERT INTO public.varsel
            (tenant, bruker_id, art, ressurs_type, ressurs_id,
             hendelse, tekstnokkel, parametre, epost_status)
        VALUES (p_tenant, b.bruker_id, 'avvik_meldt', 'plikt',
                'avvik:' || p_avvik_id::text, 'meldt',
                'varsel.avvik_meldt',
                jsonb_build_object('type', coalesce(p_typenavn, ''),
                                   'sted', coalesce(p_sted, '')),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                          = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
            ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION avvik_varsle_ledere(TEXT, UUID, TEXT, TEXT, TEXT)
    FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION
            avvik_varsle_ledere(TEXT, UUID, TEXT, TEXT, TEXT) TO disponit;
    END IF;
END $$;

RESET ROLE;
