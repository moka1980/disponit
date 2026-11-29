-- 244 — HVEM GJØR HVA: fristene fordeles mellom dem som faktisk gjør dem.
--
-- Eier 29/11: «gjør punktene etter hverandre» — punkt 3. Alle firmaets
-- frister lå hos én person (den som satte opp fristvakten). I et lite
-- firma er det sjelden sant: regnskapsføreren sender MVA-meldingen og
-- a-meldingen, daglig leder holder generalforsamlingen. Den som gjør
-- jobben, skal ha varselet — og eieren skal SE at det er gjort, og av
-- hvem, uten å ringe og spørre.
--
-- FORDELINGEN ER PER PLIKT, IKKE PER FRIST (`firma_pliktansvar`): «Kari
-- tar a-meldingen» gjelder alle årets a-meldinger, også dem nattsveipen
-- legger inn senere. Egne frister (239) fordeles én og én.
--
-- EIERBYTTET ER M-21s (096/241): døra som skriver `eier_bruker_id` bor i
-- registeret, krever at den nye eieren er et AKTIVT medlem og skriver
-- evidens per plikt. Bare ÅPNE plikter flyttes.
--
-- SLUTTER DEN ANSVARLIGE, faller nye frister tilbake til firmaets
-- frist-eier, og nattsveipen (241) flytter de åpne til en administrator.
-- ============================================================

CREATE TABLE firma_pliktansvar (
    tenant    TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    nokkel    TEXT NOT NULL REFERENCES plattform_pliktmal (nokkel)
                  ON DELETE CASCADE,
    bruker_id TEXT NOT NULL REFERENCES brukeridentitet (bruker_id),
    endret    TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av TEXT NOT NULL CHECK (endret_av ~ '[^[:space:]]'),
    PRIMARY KEY (tenant, nokkel)
);
ALTER TABLE firma_pliktansvar ENABLE ROW LEVEL SECURITY;
ALTER TABLE firma_pliktansvar FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON firma_pliktansvar
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

REVOKE ALL ON TABLE firma_pliktansvar FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE firma_pliktansvar
    TO disponit_plattform_eier;

SET LOCAL ROLE disponit_plikt_eier;

-- De navngitte pliktene får ny eier. Ukjente id-er og plikter som ikke er
-- åpne, hoppes over — svaret er antallet som faktisk ble flyttet.
CREATE FUNCTION m21_sett_eier(p_tenant TEXT, p_plikt_ider UUID[],
                              p_ny_eier TEXT, p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT := 0; r RECORD;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm21_sett_eier');
    IF p_ny_eier IS NULL OR NOT EXISTS (
            SELECT 1 FROM public.brukermedlemskap bm
             WHERE bm.tenant = p_tenant
               AND bm.bruker_id = p_ny_eier AND bm.aktiv) THEN
        RAISE EXCEPTION 'm21_sett_eier: % er ikke et aktivt medlem av'
            ' tenanten — en plikt uten eier her er en plikt ingen gjør',
            coalesce(p_ny_eier, '<null>')
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR r IN
        SELECT p.plikt_id, p.eier_bruker_id
          FROM public.plikt p
         WHERE p.tenant = p_tenant AND p.status = 'apen'
           AND p.plikt_id = ANY (coalesce(p_plikt_ider, '{}'))
           AND p.eier_bruker_id <> p_ny_eier
         ORDER BY p.plikt_id
           FOR UPDATE OF p
    LOOP
        UPDATE public.plikt SET eier_bruker_id = p_ny_eier
         WHERE tenant = p_tenant AND plikt_id = r.plikt_id;
        PERFORM public.m21_evidens(
            p_tenant, r.plikt_id, 'plikt.eier_byttet', p_aktor,
            jsonb_build_object('fra', r.eier_bruker_id, 'til', p_ny_eier));
        v_n := v_n + 1;
    END LOOP;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION m21_sett_eier(TEXT, UUID[], TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION m21_sett_eier(TEXT, UUID[], TEXT, TEXT)
    TO disponit_plattform_eier;

RESET ROLE;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION firma_pliktansvar_les(p_tenant TEXT)
RETURNS TABLE(nokkel TEXT, bruker_id TEXT)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'firma_pliktansvar_les: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY
        SELECT a.nokkel, a.bruker_id FROM public.firma_pliktansvar a
         WHERE a.tenant = p_tenant ORDER BY a.nokkel;
END $$;

-- «Kari tar a-meldingen»: de åpne fristene for plikten flyttes NÅ, og
-- valget huskes for dem som kommer.
CREATE FUNCTION lovfrister_sett_ansvar(p_tenant TEXT, p_nokkel TEXT,
                                       p_bruker_id TEXT, p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_ider UUID[]; v_n INT;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_sett_ansvar: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.plattform_pliktmal m
                    WHERE m.nokkel = p_nokkel) THEN
        RAISE EXCEPTION 'lovfrister_sett_ansvar: ukjent plikt %',
            coalesce(p_nokkel, '<null>')
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT coalesce(array_agg(public.lovfrister_plikt_id(
               p_tenant, f.nokkel, f.frist)), '{}')
      INTO v_ider
      FROM public.plattform_pliktfrist f WHERE f.nokkel = p_nokkel;
    -- M-21 dømmer om den nye eieren er et aktivt medlem.
    v_n := public.m21_sett_eier(p_tenant, v_ider, p_bruker_id, p_aktor);
    INSERT INTO public.firma_pliktansvar
        (tenant, nokkel, bruker_id, endret, endret_av)
    VALUES (p_tenant, p_nokkel, p_bruker_id, now(), p_aktor)
    ON CONFLICT (tenant, nokkel) DO UPDATE SET
        bruker_id = EXCLUDED.bruker_id, endret = EXCLUDED.endret,
        endret_av = EXCLUDED.endret_av;
    RETURN v_n;
END $$;

-- Én egen frist (239) får en ny ansvarlig.
CREATE FUNCTION lovfrister_sett_ansvar_egen(p_tenant TEXT, p_plikt_id UUID,
                                            p_bruker_id TEXT, p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_sett_ansvar_egen: p_tenant er ikke'
                        ' kallerens kontekst'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN public.m21_sett_eier(p_tenant, ARRAY[p_plikt_id], p_bruker_id,
                                p_aktor);
END $$;

-- «Send varslene til meg» (241) nullstiller også fordelingen: den som tar
-- alt, har tatt alt — også det som kommer.
CREATE OR REPLACE FUNCTION lovfrister_overta(p_tenant TEXT, p_bruker_id TEXT,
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
    DELETE FROM public.firma_pliktansvar WHERE tenant = p_tenant;
    UPDATE public.firma_pliktprofil
       SET oppdatert_av = 'bruker:' || p_bruker_id
     WHERE tenant = p_tenant;
    RETURN v_n;
END $$;

-- REGISTRERINGEN, som 242 — men hver frist går til den som har ansvaret
-- for plikten. Er hun ikke lenger et aktivt medlem (M-21 nekter), går
-- fristen til firmaets frist-eier i stedet.
CREATE OR REPLACE FUNCTION lovfrister_registrer(p_tenant TEXT, p_eier TEXT,
                                                p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_p RECORD; v_idag DATE; v_ny BOOLEAN; v_n INT := 0; r RECORD;
        v_eier TEXT;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_registrer: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT p.orgform, p.mva, p.ansatte, p.naeringskode INTO v_p
      FROM public.firma_pliktprofil p WHERE p.tenant = p_tenant;
    IF NOT FOUND THEN
        RETURN 0;
    END IF;
    v_idag := (now() AT TIME ZONE 'Europe/Oslo')::date;
    FOR r IN
        SELECT m.nokkel, m.tittel, m.hjemmel, m.kilde_url, f.periode, f.frist,
               a.bruker_id AS ansvarlig
          FROM public.plattform_pliktmal m
          JOIN public.plattform_pliktfrist f ON f.nokkel = m.nokkel
          LEFT JOIN public.firma_pliktansvar a
            ON a.tenant = p_tenant AND a.nokkel = m.nokkel
         WHERE m.aktiv
           AND (cardinality(m.orgformer) = 0
                OR v_p.orgform = ANY (m.orgformer))
           AND (NOT m.krever_mva OR v_p.mva)
           AND (NOT m.krever_ansatte OR v_p.ansatte)
           AND (cardinality(m.naeringskoder) = 0
                OR EXISTS (SELECT 1 FROM unnest(m.naeringskoder) AS k (kode)
                            WHERE v_p.naeringskode LIKE k.kode || '%'))
           AND f.frist BETWEEN v_idag AND v_idag + 400
         ORDER BY f.frist, m.nokkel
    LOOP
        v_eier := coalesce(r.ansvarlig, p_eier);
        LOOP
            BEGIN
                v_ny := public.m21_registrer_plikt(
                    p_tenant,
                    public.lovfrister_plikt_id(p_tenant, r.nokkel, r.frist),
                    left(r.tittel || ' – ' || r.periode, 200), v_eier,
                    left(r.hjemmel || ' — ' || r.kilde_url, 500),
                    (r.frist + time '23:59') AT TIME ZONE 'Europe/Oslo',
                    'engang', NULL, p_aktor);
                EXIT;
            EXCEPTION
                WHEN unique_violation THEN
                    v_ny := false;
                    EXIT;
                WHEN invalid_parameter_value THEN
                    -- Den ansvarlige har sluttet: prøv firmaets
                    -- frist-eier. Er det HUN som mangler, er det 241s sak
                    -- og feilen går videre.
                    IF v_eier IS NOT DISTINCT FROM p_eier THEN
                        RAISE;
                    END IF;
                    v_eier := p_eier;
            END;
        END LOOP;
        IF v_ny THEN
            v_n := v_n + 1;
        END IF;
    END LOOP;
    UPDATE public.firma_pliktprofil SET synket = now()
     WHERE tenant = p_tenant;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION firma_pliktansvar_les(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION lovfrister_sett_ansvar(TEXT, TEXT, TEXT, TEXT)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION lovfrister_sett_ansvar_egen(TEXT, UUID, TEXT, TEXT)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION firma_pliktansvar_les(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION lovfrister_sett_ansvar(TEXT, TEXT, TEXT, TEXT)
    TO disponit;
GRANT EXECUTE ON FUNCTION lovfrister_sett_ansvar_egen(TEXT, UUID, TEXT, TEXT)
    TO disponit;

RESET ROLE;
