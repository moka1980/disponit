-- 248 — KVITTERINGEN SOM FIL: vedlegg på en levert frist.
--
-- Eier 29/11: «gjør punktene etter hverandre» — punkt 4. En levert frist
-- bar en referanse kunden skrev selv («AR-663201»). Banken og revisoren
-- vil se selve kvitteringen fra Altinn, ikke et nummer noen har tastet.
--
-- ÉN FIL PER FRIST, i basen (`fristkvittering`). Lite med vilje: taket er
-- 190 000 byte, som holder for en kvittering i PDF og ligger innenfor
-- plattformens alminnelige grense for en forespørsel (256 KiB, også i
-- ingressen). Et større tak er en ny rute i nginx-malen, og den rulles ut
-- for seg — ikke av den vanlige deployen.
--
-- TRE TYPER, målt på innholdet og ikke på filnavnet: PDF, PNG, JPEG.
-- Fila serveres ALLTID som nedlasting (octet-stream, nosniff), aldri
-- rendret på appens origin — en kundeopplastet fil er ikke kode.
--
-- KAN BYTTES, IKKE SLETTES: feil fil lastes opp på nytt. Raden sier hvem
-- som lastet opp og når, og sha256 av innholdet.
-- ============================================================

CREATE TABLE fristkvittering (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    plikt_id      UUID NOT NULL,
    filnavn       TEXT NOT NULL CHECK (filnavn ~ '^[^/\\[:cntrl:]]{1,120}$'),
    mediatype     TEXT NOT NULL CHECK (mediatype IN (
                      'application/pdf', 'image/png', 'image/jpeg')),
    innhold       BYTEA NOT NULL CHECK (octet_length(innhold)
                                        BETWEEN 1 AND 190000),
    sha256        TEXT NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    lastet_opp    TIMESTAMPTZ NOT NULL DEFAULT now(),
    lastet_opp_av TEXT NOT NULL CHECK (lastet_opp_av ~ '[^[:space:]]'),
    PRIMARY KEY (tenant, plikt_id)
);
ALTER TABLE fristkvittering ENABLE ROW LEVEL SECURITY;
ALTER TABLE fristkvittering FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON fristkvittering
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

REVOKE ALL ON TABLE fristkvittering FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE fristkvittering
    TO disponit_plattform_eier;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION fristkvittering_sett(p_tenant TEXT, p_plikt_id UUID,
                                     p_filnavn TEXT, p_mediatype TEXT,
                                     p_innhold BYTEA, p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'fristkvittering_sett: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    INSERT INTO public.fristkvittering
        (tenant, plikt_id, filnavn, mediatype, innhold, sha256, lastet_opp,
         lastet_opp_av)
    VALUES (p_tenant, p_plikt_id, p_filnavn, p_mediatype, p_innhold,
            encode(sha256(p_innhold), 'hex'), now(), p_aktor)
    ON CONFLICT (tenant, plikt_id) DO UPDATE SET
        filnavn = EXCLUDED.filnavn, mediatype = EXCLUDED.mediatype,
        innhold = EXCLUDED.innhold, sha256 = EXCLUDED.sha256,
        lastet_opp = EXCLUDED.lastet_opp,
        lastet_opp_av = EXCLUDED.lastet_opp_av;
END $$;

-- Hva som finnes, uten innholdet — til listen og årsrapporten.
CREATE FUNCTION fristkvittering_liste(p_tenant TEXT)
RETURNS TABLE(plikt_id UUID, filnavn TEXT, storrelse INT,
              lastet_opp TIMESTAMPTZ)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'fristkvittering_liste: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY
        SELECT k.plikt_id, k.filnavn, octet_length(k.innhold), k.lastet_opp
          FROM public.fristkvittering k WHERE k.tenant = p_tenant;
END $$;

CREATE FUNCTION fristkvittering_les(p_tenant TEXT, p_plikt_id UUID)
RETURNS TABLE(filnavn TEXT, mediatype TEXT, innhold BYTEA)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'fristkvittering_les: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY
        SELECT k.filnavn, k.mediatype, k.innhold
          FROM public.fristkvittering k
         WHERE k.tenant = p_tenant AND k.plikt_id = p_plikt_id;
END $$;

REVOKE ALL ON FUNCTION fristkvittering_sett(TEXT, UUID, TEXT, TEXT, BYTEA,
    TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION fristkvittering_liste(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION fristkvittering_les(TEXT, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fristkvittering_sett(TEXT, UUID, TEXT, TEXT, BYTEA,
    TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION fristkvittering_liste(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION fristkvittering_les(TEXT, UUID) TO disponit;

RESET ROLE;
