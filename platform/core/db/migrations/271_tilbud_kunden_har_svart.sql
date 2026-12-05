-- 271 — TILBUD: en kunde som har svart, får ingen påminnelse.
--
-- 270 stoppet påminnelsen bare når firmaet selv merket tilbudet som
-- vunnet eller tapt. Svarer kunden «ja takk» på dag to, og firmaet ikke
-- rekker å merke det, ville hun fått «har dere bestemt dere?» på dag fem.
--
-- Svaret kommer inn i Kundeservice som en henvendelse, med avsenderens
-- adresse som hash — samme normalisering som tilbudets `kunde_hash`
-- (sha256 av adressen i små bokstaver). En liten lesedør hos
-- Kundeservice svarer JA/NEI på «har denne adressen skrevet til oss etter
-- dette tidspunktet?». Den gir ingenting annet fra seg: ikke emnet, ikke
-- teksten, ikke hvor mange.
--
-- Påminnelsen stopper; tilbudet står fortsatt som «sendt». Om svaret var
-- et ja, et nei eller et spørsmål, er det firmaet som vet.

SET LOCAL ROLE disponit_kundeservice_eier;

CREATE FUNCTION m17_avsender_har_skrevet(p_tenant TEXT, p_hash TEXT,
                                         p_etter TIMESTAMPTZ)
RETURNS BOOLEAN LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm17_avsender_har_skrevet');
    RETURN EXISTS (
        SELECT 1 FROM public.henvendelse h
         WHERE h.tenant = p_tenant AND h.avsender_hash = p_hash
           AND h.mottatt > p_etter);
END $$;

REVOKE ALL ON FUNCTION m17_avsender_har_skrevet(TEXT, TEXT, TIMESTAMPTZ)
    FROM PUBLIC;
-- Køen (claimeren) spør før den purrer; API-et spør for å si det på kortet.
GRANT EXECUTE ON FUNCTION m17_avsender_har_skrevet(TEXT, TEXT, TIMESTAMPTZ)
    TO disponit_m37_claimer;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION m17_avsender_har_skrevet(TEXT, TEXT,
            TIMESTAMPTZ) TO disponit;
    END IF;
END $$;

RESET ROLE;

SET LOCAL ROLE disponit_m37_claimer;

CREATE OR REPLACE FUNCTION kundetilbud_ko_purringer(p_naa TIMESTAMPTZ DEFAULT NULL)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_naa TIMESTAMPTZ := coalesce(p_naa, now()); v_tenanter TEXT[];
        v_t TEXT; v_n INT := 0; v_r INT; v_kontekst TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    PERFORM set_config('disponit.tenant', '', true);
    SELECT array_agg(DISTINCT t.tenant ORDER BY t.tenant) INTO v_tenanter
      FROM public.kundetilbud t
     WHERE t.status = 'sendt' AND t.purre AND t.purret_ts IS NULL;
    FOREACH v_t IN ARRAY coalesce(v_tenanter, ARRAY[]::TEXT[]) LOOP
        PERFORM set_config('disponit.tenant', v_t, true);
        INSERT INTO public.kundetilbud_sending (tenant, tilbud_id, art)
        SELECT t.tenant, t.tilbud_id, 'purring'
          FROM public.kundetilbud t
         WHERE t.tenant = v_t AND t.status = 'sendt' AND t.purre
           AND t.purret_ts IS NULL
           AND t.sendt_ts + make_interval(days => t.purredager) <= v_naa
           AND t.gyldig_til >= (v_naa AT TIME ZONE 'Europe/Oslo')::date
           -- 271: har kunden skrevet til firmaet etter at tilbudet gikk,
           -- er det firmaets tur — ikke en påminnelse til.
           AND NOT public.m17_avsender_har_skrevet(t.tenant, t.kunde_hash,
                                                   t.sendt_ts)
        ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_r = ROW_COUNT;
        v_n := v_n + v_r;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    RETURN v_n;
END $$;

-- Lista sier det også: «Kunden har skrevet til dere» — da er neste steg
-- firmaets. Hashen er firmaets egen og forlater ikke basen.
CREATE FUNCTION kundetilbud_svart(p_tenant TEXT)
RETURNS TABLE(tilbud_id UUID)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_svart');
    RETURN QUERY
    SELECT t.tilbud_id FROM public.kundetilbud t
     WHERE t.tenant = p_tenant AND t.status = 'sendt'
       AND public.m17_avsender_har_skrevet(t.tenant, t.kunde_hash,
                                           t.sendt_ts);
END $$;

REVOKE ALL ON FUNCTION kundetilbud_svart(TEXT) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION kundetilbud_svart(TEXT) TO disponit;
    END IF;
END $$;

RESET ROLE;
