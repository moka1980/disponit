-- 287 — MALER: firmaets egne brev og avtaler, med felt som fylles ut.
--
-- Eier 25/12/2026: «Dokumentmaler — firmaets egne maler for brev og
-- avtaler, med felt som fylles ut.»
--
-- HVORFOR IKKE M-5 (dokumentmal, 094): den har malfamilier, versjoner som
-- publiseres og trekkes tilbake, deklarerte felt og låste klausuler. Et
-- lite firma vil lime inn brevet de alltid skriver, sette {kunde} der
-- navnet skal stå, og fylle ut. Den modulen står urørt.
--
--   brevmal   navnet og teksten. Feltene er det som står i {klammer} i
--             teksten — de leses ut av API-et, ikke lagret for seg.
--
-- UTFYLLINGEN LAGRES IKKE. Den skjer i nettleseren: navnet på kunden
-- hun fyller inn, kommer aldri til tjeneren.

CREATE TABLE brevmal (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    mal_id        UUID NOT NULL,
    navn          TEXT NOT NULL CHECK (navn ~ '[^[:space:]]'
                                       AND length(navn) <= 120),
    tekst         TEXT NOT NULL CHECK (tekst ~ '[^[:space:]]'
                                       AND length(tekst) <= 20000),
    arkivert      BOOLEAN NOT NULL DEFAULT false,
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    endret        TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av     TEXT NOT NULL,
    CONSTRAINT brevmal_pk PRIMARY KEY (tenant, mal_id)
);

ALTER TABLE brevmal ENABLE ROW LEVEL SECURITY;
ALTER TABLE brevmal FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON brevmal
    USING (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));
REVOKE ALL ON TABLE brevmal FROM PUBLIC;
-- En mal arkiveres, den slettes ikke: brevet fra i fjor skal kunne
-- finnes igjen.
GRANT SELECT, INSERT, UPDATE ON TABLE brevmal TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION brevmaler_liste(p_tenant TEXT)
RETURNS TABLE(mal_id UUID, navn TEXT, tekst TEXT, arkivert BOOLEAN,
              endret TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'brevmaler_liste');
    RETURN QUERY
    SELECT b.mal_id, b.navn, b.tekst, b.arkivert, b.endret
      FROM public.brevmal b WHERE b.tenant = p_tenant
     ORDER BY b.arkivert, lower(b.navn), b.mal_id;
END $$;

-- NY ELLER ENDRET. -> true når malen er ny. Høyst 200 maler per firma.
CREATE FUNCTION brevmaler_lagre(p_tenant TEXT, p_mal_id UUID, p_navn TEXT,
                                p_tekst TEXT, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_ny BOOLEAN;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'brevmaler_lagre');
    PERFORM pg_advisory_xact_lock(727000287, hashtext(p_tenant));
    IF NOT EXISTS (SELECT 1 FROM public.brevmal b
                    WHERE b.tenant = p_tenant AND b.mal_id = p_mal_id)
       AND (SELECT count(*) FROM public.brevmal b
             WHERE b.tenant = p_tenant) >= 200 THEN
        RAISE EXCEPTION 'brevmaler_lagre: lista er full (200)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.brevmal (tenant, mal_id, navn, tekst, opprettet_av,
                                endret_av)
    VALUES (p_tenant, p_mal_id, btrim(p_navn), p_tekst, p_aktor, p_aktor)
    ON CONFLICT (tenant, mal_id) DO UPDATE SET
        navn = EXCLUDED.navn, tekst = EXCLUDED.tekst,
        endret = now(), endret_av = EXCLUDED.endret_av
    RETURNING (xmax = 0) INTO v_ny;
    RETURN v_ny;
END $$;

-- ARKIVER, eller hent fram igjen. -> false når malen ikke er firmaets.
CREATE FUNCTION brevmaler_arkiver(p_tenant TEXT, p_mal_id UUID,
                                  p_arkivert BOOLEAN, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'brevmaler_arkiver');
    UPDATE public.brevmal b
       SET arkivert = p_arkivert, endret = now(), endret_av = p_aktor
     WHERE b.tenant = p_tenant AND b.mal_id = p_mal_id;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'brevmaler_liste(TEXT)',
        'brevmaler_lagre(TEXT, UUID, TEXT, TEXT, TEXT)',
        'brevmaler_arkiver(TEXT, UUID, BOOLEAN, TEXT)']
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
VALUES ('brevmaler', false, false, '', 'migrasjon:287')
ON CONFLICT (nokkel) DO NOTHING;
