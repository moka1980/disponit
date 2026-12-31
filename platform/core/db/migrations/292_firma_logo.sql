-- 292 — FIRMAETS EGEN LOGO i panelet.
--
-- Eier 28/12: «kundens egen logo» — firmaet laster den opp én gang, og den
-- står øverst i menyen. Ett bilde per firma.
--
-- BARE RASTER, BARE SMÅTT. PNG eller JPEG, høyst 190 000 byte (ruten tar
-- 256 KiB, og bildet kommer base64-kodet). Aldri SVG: en SVG er et
-- dokument som kan bære skript. Typen kontrolleres to steder — ruten leser
-- filas første byte, og CHECK-en her holder typen innenfor de to.
--
-- DØRENE eies av `disponit_m37_claimer` og krever tenantkontekst, som 288:
-- et firma leser og skriver bare sin egen rad.
-- ============================================================

CREATE TABLE firma_logo (
    tenant     TEXT PRIMARY KEY CHECK (length(btrim(tenant)) > 0),
    mime       TEXT NOT NULL CONSTRAINT firma_logo_mime
                   CHECK (mime IN ('image/png', 'image/jpeg')),
    data       BYTEA NOT NULL CONSTRAINT firma_logo_storrelse
                   CHECK (octet_length(data) BETWEEN 8 AND 190000),
    endret     TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av  TEXT NOT NULL CHECK (endret_av ~ '[^[:space:]]')
);

ALTER TABLE firma_logo ENABLE ROW LEVEL SECURITY;
ALTER TABLE firma_logo FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON firma_logo
    USING (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));
REVOKE ALL ON TABLE firma_logo FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE firma_logo
    TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION firma_logo_les(p_tenant TEXT)
RETURNS TABLE(mime TEXT, data BYTEA, endret TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'firma_logo_les');
    RETURN QUERY SELECT l.mime, l.data, l.endret
                   FROM public.firma_logo l WHERE l.tenant = p_tenant;
END $$;

CREATE FUNCTION firma_logo_sett(p_tenant TEXT, p_mime TEXT, p_data BYTEA,
                                p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'firma_logo_sett');
    INSERT INTO public.firma_logo (tenant, mime, data, endret_av)
    VALUES (p_tenant, p_mime, p_data, p_aktor)
    ON CONFLICT (tenant) DO UPDATE SET
        mime = EXCLUDED.mime, data = EXCLUDED.data,
        endret = now(), endret_av = EXCLUDED.endret_av;
END $$;

CREATE FUNCTION firma_logo_slett(p_tenant TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'firma_logo_slett');
    DELETE FROM public.firma_logo l WHERE l.tenant = p_tenant;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'firma_logo_les(TEXT)',
        'firma_logo_sett(TEXT, TEXT, BYTEA, TEXT)',
        'firma_logo_slett(TEXT)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;
