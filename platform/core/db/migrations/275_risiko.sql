-- 275: Risikovurdering og vernerunde.
--
-- Eier 5/12: «BYGG Risikovurdering og vernerunde». Avvik (274) er det som
-- GIKK galt; dette er det som KAN gå galt. Internkontrollforskriften § 5
-- krever at firmaet kartlegger farene, vurderer risikoen, skriver ned
-- tiltak og plan, og holder det skriftlig og oppdatert. Arbeidstilsynet
-- krever ingen bestemt mal — så malen her er den minste som dekker de
-- fire stegene:
--
--   `risiko`             én fare: hvor, hva, hvor sannsynlig, hvor
--                        alvorlig, hva som gjøres, av hvem, innen når.
--   `risikogjennomgang`  «vi har gått gjennom det» — datoen, hvem som var
--                        med, og om det var en vernerunde. Raden er
--                        beviset på at arbeidstakerne medvirket, og den
--                        kan ikke endres etterpå.
--
-- Påminnelsen om neste gjennomgang er en vanlig frist i Frister (M-21),
-- lagt inn av API-et når en gjennomgang skrives. Ingen ny sveip.

INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('risiko', true, true,
        'Firmaet skriver ned farene i arbeidet, hva som gjøres med dem, '
        'og når det sist ble gått gjennom. Lovpålagt for alle med '
        'ansatte, og det første Arbeidstilsynet spør etter.',
        'migrasjon:275')
ON CONFLICT (nokkel) DO NOTHING;

CREATE TABLE risiko (
    tenant         TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    risiko_id      UUID NOT NULL,
    PRIMARY KEY (tenant, risiko_id),
    omrade         TEXT NOT NULL CHECK (omrade ~ '[^[:space:]]'
                                        AND length(omrade) <= 120),
    fare           TEXT NOT NULL CHECK (fare ~ '[^[:space:]]'
                                        AND length(fare) <= 500),
    -- 1 = lite, 2 = middels, 3 = stort. Tre trinn med vilje: en skala
    -- med fem gir en diskusjon om 3 eller 4, ikke en bedre vurdering.
    sannsynlighet  SMALLINT NOT NULL CHECK (sannsynlighet BETWEEN 1 AND 3),
    konsekvens     SMALLINT NOT NULL CHECK (konsekvens BETWEEN 1 AND 3),
    tiltak         TEXT NOT NULL DEFAULT '' CHECK (length(tiltak) <= 2000),
    ansvarlig      TEXT NOT NULL DEFAULT '' CHECK (length(ansvarlig) <= 120),
    frist          DATE,
    status         TEXT NOT NULL DEFAULT 'apen'
                   CHECK (status IN ('apen', 'utfort', 'fjernet')),
    utfort_dato    DATE,
    -- Et tiltak som er utført, er utført en dag — og bare da.
    CONSTRAINT risiko_utfort_har_dato CHECK (
        (status = 'utfort') = (utfort_dato IS NOT NULL)),
    -- «Utført» uten et tiltak er en påstand uten innhold.
    CONSTRAINT risiko_utfort_har_tiltak CHECK (
        status <> 'utfort' OR tiltak ~ '[^[:space:]]'),
    opprettet      TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av   TEXT NOT NULL CHECK (length(btrim(opprettet_av)) > 0),
    endret         TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av      TEXT NOT NULL CHECK (length(btrim(endret_av)) > 0)
);

CREATE TABLE risikogjennomgang (
    tenant           TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    gjennomgang_id   UUID NOT NULL,
    PRIMARY KEY (tenant, gjennomgang_id),
    dato             DATE NOT NULL,
    type             TEXT NOT NULL
                     CHECK (type IN ('gjennomgang', 'vernerunde')),
    -- HVEM SOM VAR MED. Risikovurderingen skal gjøres sammen med de
    -- ansatte; en gjennomgang uten deltakere dokumenterer ikke det.
    deltakere        TEXT NOT NULL CHECK (deltakere ~ '[^[:space:]]'
                                          AND length(deltakere) <= 500),
    notat            TEXT NOT NULL DEFAULT '' CHECK (length(notat) <= 2000),
    opprettet        TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av     TEXT NOT NULL CHECK (length(btrim(opprettet_av)) > 0)
);
CREATE INDEX risikogjennomgang_dato
    ON risikogjennomgang (tenant, dato DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['risiko', 'risikogjennomgang']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolasjon ON %I'
            ' USING (tenant = current_setting(''disponit.tenant'', true))'
            ' WITH CHECK (tenant = current_setting(''disponit.tenant'','
            ' true))', t);
        EXECUTE format('REVOKE ALL ON TABLE %I FROM PUBLIC', t);
    END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON TABLE risiko TO disponit_m37_claimer;
-- Gjennomgangen er et bevis: den skrives én gang og endres aldri.
GRANT SELECT, INSERT ON TABLE risikogjennomgang TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION risiko_liste(p_tenant TEXT)
RETURNS TABLE(risiko_id UUID, omrade TEXT, fare TEXT, sannsynlighet INT,
              konsekvens INT, tiltak TEXT, ansvarlig TEXT, frist DATE,
              status TEXT, utfort_dato DATE, dogn_til_frist INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'risiko_liste');
    RETURN QUERY
    SELECT r.risiko_id, r.omrade, r.fare, r.sannsynlighet::int,
           r.konsekvens::int, r.tiltak, r.ansvarlig, r.frist, r.status,
           r.utfort_dato, (r.frist - current_date)::int
      FROM public.risiko r
     WHERE r.tenant = p_tenant AND r.status <> 'fjernet'
     -- Det farligste først; innen samme nivå det som har ventet lengst.
     ORDER BY (r.status = 'apen') DESC,
              r.sannsynlighet * r.konsekvens DESC, r.opprettet,
              r.risiko_id
     LIMIT 300;
END $$;

-- Ny eller endret risiko. Samme id er en ENDRING: en risikovurdering
-- skal holdes oppdatert, så raden er ikke frosset. En fjernet risiko
-- kan ikke vekkes til live ved å lagre den på nytt.
CREATE FUNCTION risiko_lagre(p_tenant TEXT, p_risiko_id UUID, p_omrade TEXT,
                             p_fare TEXT, p_sannsynlighet INT,
                             p_konsekvens INT, p_tiltak TEXT,
                             p_ansvarlig TEXT, p_frist DATE, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_status TEXT; v_ny BOOLEAN;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'risiko_lagre');
    SELECT r.status INTO v_status FROM public.risiko r
     WHERE r.tenant = p_tenant AND r.risiko_id = p_risiko_id FOR UPDATE;
    IF FOUND AND v_status = 'fjernet' THEN
        RAISE EXCEPTION 'risiko_lagre: risikoen er fjernet'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF NOT FOUND AND (SELECT count(*) FROM public.risiko r
                       WHERE r.tenant = p_tenant
                         AND r.status <> 'fjernet') >= 300 THEN
        RAISE EXCEPTION 'risiko_lagre: lista er full (300)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.risiko (tenant, risiko_id, omrade, fare,
                               sannsynlighet, konsekvens, tiltak,
                               ansvarlig, frist, opprettet_av, endret_av)
    VALUES (p_tenant, p_risiko_id, btrim(p_omrade), btrim(p_fare),
            p_sannsynlighet, p_konsekvens, btrim(coalesce(p_tiltak, '')),
            btrim(coalesce(p_ansvarlig, '')), p_frist, p_aktor, p_aktor)
    ON CONFLICT (tenant, risiko_id) DO UPDATE SET
        omrade = EXCLUDED.omrade, fare = EXCLUDED.fare,
        sannsynlighet = EXCLUDED.sannsynlighet,
        konsekvens = EXCLUDED.konsekvens, tiltak = EXCLUDED.tiltak,
        ansvarlig = EXCLUDED.ansvarlig, frist = EXCLUDED.frist,
        endret = now(), endret_av = EXCLUDED.endret_av
    RETURNING (xmax = 0) INTO v_ny;
    RETURN v_ny;
END $$;

-- «Tiltaket er utført», «åpne igjen» eller «fjern». Utført krever at et
-- tiltak er skrevet (CHECK-en over) og en dato som ikke ligger fram i tid.
CREATE FUNCTION risiko_sett_status(p_tenant TEXT, p_risiko_id UUID,
                                   p_status TEXT, p_dato DATE,
                                   p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_gml TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'risiko_sett_status');
    IF p_status NOT IN ('apen', 'utfort', 'fjernet') THEN
        RAISE EXCEPTION 'risiko_sett_status: ukjent status %', p_status
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT r.status INTO v_gml FROM public.risiko r
     WHERE r.tenant = p_tenant AND r.risiko_id = p_risiko_id FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    IF v_gml = 'fjernet' THEN
        RAISE EXCEPTION 'risiko_sett_status: risikoen er fjernet'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_status = 'utfort' AND (p_dato IS NULL OR p_dato > current_date) THEN
        RAISE EXCEPTION 'risiko_sett_status: utført krever en dato som'
            ' ikke ligger fram i tid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    UPDATE public.risiko r
       SET status = p_status,
           utfort_dato = CASE WHEN p_status = 'utfort' THEN p_dato END,
           endret = now(), endret_av = p_aktor
     WHERE r.tenant = p_tenant AND r.risiko_id = p_risiko_id;
    RETURN true;
END $$;

CREATE FUNCTION risiko_gjennomganger(p_tenant TEXT)
RETURNS TABLE(gjennomgang_id UUID, dato DATE, type TEXT, deltakere TEXT,
              notat TEXT, dogn_siden INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'risiko_gjennomganger');
    RETURN QUERY
    SELECT g.gjennomgang_id, g.dato, g.type, g.deltakere, g.notat,
           (current_date - g.dato)::int
      FROM public.risikogjennomgang g
     WHERE g.tenant = p_tenant
     ORDER BY g.dato DESC, g.opprettet DESC, g.gjennomgang_id
     LIMIT 50;
END $$;

-- Samme id to ganger er ett trykk for mye, ikke to gjennomganger.
CREATE FUNCTION risiko_gjennomgang_ny(p_tenant TEXT, p_gjennomgang_id UUID,
                                      p_dato DATE, p_type TEXT,
                                      p_deltakere TEXT, p_notat TEXT,
                                      p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'risiko_gjennomgang_ny');
    IF p_dato IS NULL OR p_dato > current_date THEN
        RAISE EXCEPTION 'risiko_gjennomgang_ny: datoen ligger fram i tid'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    INSERT INTO public.risikogjennomgang
        (tenant, gjennomgang_id, dato, type, deltakere, notat, opprettet_av)
    VALUES (p_tenant, p_gjennomgang_id, p_dato, p_type, btrim(p_deltakere),
            btrim(coalesce(p_notat, '')), p_aktor)
    ON CONFLICT (tenant, gjennomgang_id) DO NOTHING;
    GET DIAGNOSTICS v_rader = ROW_COUNT;
    RETURN v_rader = 1;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'risiko_liste(TEXT)',
        'risiko_lagre(TEXT, UUID, TEXT, TEXT, INT, INT, TEXT, TEXT, DATE,'
            ' TEXT)',
        'risiko_sett_status(TEXT, UUID, TEXT, DATE, TEXT)',
        'risiko_gjennomganger(TEXT)',
        'risiko_gjennomgang_ny(TEXT, UUID, DATE, TEXT, TEXT, TEXT, TEXT)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;
