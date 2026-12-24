-- 283 — NY ANSATT for firmaene med den enkle menyen.
--
-- Eier 25/12/2026, om HR og medarbeider: «Bygg enkel side» — firmaet
-- legger inn navn og startdato og får en ferdig sjekkliste med frister,
-- og varsel før hver av dem.
--
-- HVORFOR IKKE M-40 (140): den bygger på lønnstakerregisteret (M-39),
-- malregisteret (M-5) og egne krav som må settes opp først. Et firma som
-- ansetter sin første lærling, har ingen av delene. M-40 står urørt;
-- dette er en egen, enkel tjeneste.
--
-- HVA DEN ER:
--   nyansatt        den som begynner: navn, stilling, startdato
--   nyansatt_steg   sjekklista: ett steg per ting som skal være gjort,
--                   med frist og når det ble gjort
--
-- STEGENE OG FRISTENE BESTEMMES AV API-ET (`api/ansatte.py`), som kjenner
-- reglene (arbeidsavtale innen sju dager, a-meldingen den 5. i måneden
-- etter, prøvetiden). Basen lagrer dem og nekter to like. Varslene er
-- vanlige frister i Frister (M-21), lagt inn av API-et — ingen ny sveip.
--
-- BARE ADMINISTRATOREN SER LISTA (API-et krever `security:read`): hvem
-- som er ansatt og når prøvetiden går ut, er personalopplysninger.

CREATE TABLE nyansatt (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    ansatt_id     UUID NOT NULL,
    navn          TEXT NOT NULL CHECK (navn ~ '[^[:space:]]'
                                       AND length(navn) <= 200),
    stilling      TEXT NOT NULL DEFAULT '' CHECK (length(stilling) <= 200),
    startdato     DATE NOT NULL,
    provetid_mnd  INT NOT NULL DEFAULT 6 CHECK (provetid_mnd BETWEEN 0 AND 6),
    status        TEXT NOT NULL DEFAULT 'aktiv'
                  CHECK (status IN ('aktiv', 'arkivert')),
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    arkivert_ts   TIMESTAMPTZ,
    CONSTRAINT nyansatt_pk PRIMARY KEY (tenant, ansatt_id)
);

CREATE TABLE nyansatt_steg (
    tenant       TEXT NOT NULL,
    ansatt_id    UUID NOT NULL,
    kode         TEXT NOT NULL CHECK (kode ~ '^[a-z_]{2,40}$'),
    rekkefolge   INT NOT NULL CHECK (rekkefolge BETWEEN 1 AND 50),
    frist        DATE NOT NULL,
    ferdig_dato  DATE,
    ferdig_av    TEXT,
    CONSTRAINT nyansatt_steg_pk PRIMARY KEY (tenant, ansatt_id, kode),
    CONSTRAINT nyansatt_steg_fk FOREIGN KEY (tenant, ansatt_id)
        REFERENCES nyansatt (tenant, ansatt_id) ON DELETE CASCADE,
    CONSTRAINT nyansatt_steg_ferdig_hel CHECK (
        (ferdig_dato IS NULL) = (ferdig_av IS NULL))
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['nyansatt', 'nyansatt_steg']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolasjon ON %I'
            ' USING (tenant = current_setting(''disponit.tenant'', true))'
            ' WITH CHECK (tenant = current_setting(''disponit.tenant'','
            ' true))', t);
        EXECUTE format('REVOKE ALL ON TABLE %I FROM PUBLIC', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %I'
                       ' TO disponit_m37_claimer', t);
    END LOOP;
END $$;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION ansatte_liste(p_tenant TEXT)
RETURNS TABLE(ansatt_id UUID, navn TEXT, stilling TEXT, startdato DATE,
              provetid_mnd INT, status TEXT, steg JSONB)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_idag DATE := (now() AT TIME ZONE 'Europe/Oslo')::date;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'ansatte_liste');
    RETURN QUERY
    SELECT a.ansatt_id, a.navn, a.stilling, a.startdato, a.provetid_mnd,
           a.status,
           coalesce((SELECT jsonb_agg(jsonb_build_object(
                         'kode', s.kode, 'frist', s.frist,
                         'ferdig_dato', s.ferdig_dato,
                         -- Regnet HER, i samme skann: flaten trekker
                         -- ikke to datoer fra hverandre.
                         'dogn_til_frist',
                             CASE WHEN s.ferdig_dato IS NULL
                                  THEN (s.frist - v_idag) END)
                         ORDER BY s.rekkefolge)
                       FROM public.nyansatt_steg s
                      WHERE s.tenant = a.tenant
                        AND s.ansatt_id = a.ansatt_id), '[]'::jsonb)
      FROM public.nyansatt a WHERE a.tenant = p_tenant
     -- De som er i gang først, nyeste start øverst.
     ORDER BY (a.status <> 'aktiv'), a.startdato DESC, a.navn
     LIMIT 300;
END $$;

-- NY ANSATT med sjekklista i ett kall. `p_steg` er API-ets liste:
-- [{kode, frist}], i rekkefølge. Samme id to ganger er ett trykk for
-- mye, ikke to ansatte. -> ny.
CREATE FUNCTION ansatte_ny(p_tenant TEXT, p_ansatt_id UUID, p_navn TEXT,
                           p_stilling TEXT, p_startdato DATE,
                           p_provetid_mnd INT, p_steg JSONB, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT; v_i INT := 0; v_s JSONB;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'ansatte_ny');
    IF jsonb_typeof(coalesce(p_steg, '[]')) <> 'array'
       OR jsonb_array_length(coalesce(p_steg, '[]')) NOT BETWEEN 1 AND 50
    THEN
        RAISE EXCEPTION 'ansatte_ny: sjekklista har 1–50 steg'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(727000283, hashtext(p_tenant));
    IF (SELECT count(*) FROM public.nyansatt a
         WHERE a.tenant = p_tenant) >= 2000 THEN
        RAISE EXCEPTION 'ansatte_ny: lista er full (2000)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.nyansatt (tenant, ansatt_id, navn, stilling,
                                 startdato, provetid_mnd, opprettet_av)
    VALUES (p_tenant, p_ansatt_id, btrim(p_navn),
            btrim(coalesce(p_stilling, '')), p_startdato,
            coalesce(p_provetid_mnd, 6), p_aktor)
    ON CONFLICT (tenant, ansatt_id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    IF v_n = 0 THEN
        RETURN false;
    END IF;
    FOR v_s IN SELECT * FROM jsonb_array_elements(p_steg) LOOP
        v_i := v_i + 1;
        INSERT INTO public.nyansatt_steg (tenant, ansatt_id, kode,
                                          rekkefolge, frist)
        VALUES (p_tenant, p_ansatt_id, v_s ->> 'kode', v_i,
                (v_s ->> 'frist')::date);
    END LOOP;
    RETURN true;
END $$;

-- ET STEG ER GJORT — eller likevel ikke (p_ferdig = false). -> fristen
-- steget hadde, eller NULL når det ikke finnes hos firmaet.
CREATE FUNCTION ansatte_steg(p_tenant TEXT, p_ansatt_id UUID, p_kode TEXT,
                             p_ferdig BOOLEAN, p_aktor TEXT)
RETURNS DATE LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_frist DATE; v_status TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'ansatte_steg');
    SELECT a.status INTO v_status FROM public.nyansatt a
     WHERE a.tenant = p_tenant AND a.ansatt_id = p_ansatt_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF v_status <> 'aktiv' THEN
        RAISE EXCEPTION 'ansatte_steg: sjekklista er arkivert'
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    UPDATE public.nyansatt_steg s
       SET ferdig_dato = CASE WHEN p_ferdig
                              THEN (now() AT TIME ZONE 'Europe/Oslo')::date
                         END,
           ferdig_av = CASE WHEN p_ferdig THEN p_aktor END
     WHERE s.tenant = p_tenant AND s.ansatt_id = p_ansatt_id
       AND s.kode = p_kode
    RETURNING s.frist INTO v_frist;
    RETURN v_frist;
END $$;

-- ARKIVER: sjekklista er ferdig, eller den ansatte begynte ikke likevel.
CREATE FUNCTION ansatte_arkiver(p_tenant TEXT, p_ansatt_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'ansatte_arkiver');
    UPDATE public.nyansatt a
       SET status = 'arkivert', arkivert_ts = now()
     WHERE a.tenant = p_tenant AND a.ansatt_id = p_ansatt_id
       AND a.status = 'aktiv';
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'ansatte_liste(TEXT)',
        'ansatte_ny(TEXT, UUID, TEXT, TEXT, DATE, INT, JSONB, TEXT)',
        'ansatte_steg(TEXT, UUID, TEXT, BOOLEAN, TEXT)',
        'ansatte_arkiver(TEXT, UUID)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;

-- I tjenestekatalogen (256) — IKKE klar og ikke i standardpakken. Eieren
-- åpner den selv under Plattform → Tjenester når han har prøvd den.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('ansatte', false, false, '', 'migrasjon:283')
ON CONFLICT (nokkel) DO NOTHING;
