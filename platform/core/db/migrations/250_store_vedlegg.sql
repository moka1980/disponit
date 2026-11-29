-- 250 — STØRRE KVITTERINGER: opplasting i deler.
--
-- 248 tok imot en kvittering på høyst 190 000 byte, fordi én forespørsel
-- til plattformen er høyst 256 KiB (også i ingressen). Det holder for en
-- PDF fra Altinn, men ikke for et bilde tatt med mobilen — og det er slik
-- mange tar vare på en kvittering.
--
-- NÅ: fila sendes i DELER på høyst 190 000 byte hver, og settes sammen i
-- basen. Taket på den ferdige fila er 4 MB. Ingen endring i ingressen —
-- hver del er en vanlig forespørsel.
--
-- DELENE ER MIDLERTIDIGE (`fristkvittering_del`). De slettes når fila er
-- satt sammen, og deler som er eldre enn en time, ryddes ved neste
-- opplasting i samme firma. Et firma kan ha høyst 60 deler liggende.
--
-- TYPEN LESES AV DEN FERDIGE FILA, i basen: PDF, PNG eller JPEG, på de
-- første bytene. API-et gjør samme kontroll på første del, så en feil type
-- avvises før resten er sendt.
-- ============================================================

ALTER TABLE fristkvittering
    DROP CONSTRAINT fristkvittering_innhold_check;
ALTER TABLE fristkvittering
    ADD CONSTRAINT fristkvittering_innhold_check
    CHECK (octet_length(innhold) BETWEEN 1 AND 4000000);

CREATE TABLE fristkvittering_del (
    tenant     TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    plikt_id   UUID NOT NULL,
    opplasting TEXT NOT NULL CHECK (opplasting ~ '^[A-Za-z0-9_-]{16,64}$'),
    nr         INT NOT NULL CHECK (nr BETWEEN 0 AND 29),
    innhold    BYTEA NOT NULL CHECK (octet_length(innhold)
                                     BETWEEN 1 AND 190000),
    opprettet  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, plikt_id, opplasting, nr)
);
ALTER TABLE fristkvittering_del ENABLE ROW LEVEL SECURITY;
ALTER TABLE fristkvittering_del FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON fristkvittering_del
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

REVOKE ALL ON TABLE fristkvittering_del FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE fristkvittering_del
    TO disponit_plattform_eier;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION fristkvittering_del_sett(p_tenant TEXT, p_plikt_id UUID,
                                         p_opplasting TEXT, p_nr INT,
                                         p_innhold BYTEA)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'fristkvittering_del_sett: p_tenant er ikke'
                        ' kallerens kontekst'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    -- Avbrutte opplastinger ryddes her, av den neste som laster opp.
    DELETE FROM public.fristkvittering_del
     WHERE tenant = p_tenant AND opprettet < now() - interval '1 hour';
    IF (SELECT count(*) FROM public.fristkvittering_del
         WHERE tenant = p_tenant) >= 60 THEN
        RAISE EXCEPTION 'fristkvittering_del_sett: for mange deler ligger'
                        ' uferdige' USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.fristkvittering_del
        (tenant, plikt_id, opplasting, nr, innhold)
    VALUES (p_tenant, p_plikt_id, p_opplasting, p_nr, p_innhold)
    ON CONFLICT (tenant, plikt_id, opplasting, nr) DO UPDATE SET
        innhold = EXCLUDED.innhold, opprettet = now();
END $$;

-- Delene 0 … p_antall-1 settes sammen til én fil. Svarer med typen.
CREATE FUNCTION fristkvittering_fullfor(p_tenant TEXT, p_plikt_id UUID,
                                        p_opplasting TEXT, p_antall INT,
                                        p_filnavn TEXT, p_aktor TEXT)
RETURNS TEXT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_fil BYTEA; v_n INT; v_type TEXT;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'fristkvittering_fullfor: p_tenant er ikke'
                        ' kallerens kontekst'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT count(*), string_agg(d.innhold, ''::bytea ORDER BY d.nr)
      INTO v_n, v_fil
      FROM public.fristkvittering_del d
     WHERE d.tenant = p_tenant AND d.plikt_id = p_plikt_id
       AND d.opplasting = p_opplasting;
    IF p_antall IS NULL OR p_antall < 1 OR v_n <> p_antall
       OR EXISTS (SELECT 1 FROM public.fristkvittering_del d
                   WHERE d.tenant = p_tenant AND d.plikt_id = p_plikt_id
                     AND d.opplasting = p_opplasting
                     AND d.nr >= p_antall) THEN
        RAISE EXCEPTION 'fristkvittering_fullfor: delene er ikke komplette'
                        ' (% av %)', v_n, p_antall
            USING ERRCODE = 'check_violation';
    END IF;
    v_type := CASE
        WHEN substring(v_fil from 1 for 5) = '\x255044462d'::bytea
            THEN 'application/pdf'
        WHEN substring(v_fil from 1 for 8) = '\x89504e470d0a1a0a'::bytea
            THEN 'image/png'
        WHEN substring(v_fil from 1 for 3) = '\xffd8ff'::bytea
            THEN 'image/jpeg'
    END;
    IF v_type IS NULL THEN
        RAISE EXCEPTION 'fristkvittering_fullfor: bare PDF, PNG eller JPEG'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.fristkvittering
        (tenant, plikt_id, filnavn, mediatype, innhold, sha256, lastet_opp,
         lastet_opp_av)
    VALUES (p_tenant, p_plikt_id, p_filnavn, v_type, v_fil,
            encode(sha256(v_fil), 'hex'), now(), p_aktor)
    ON CONFLICT (tenant, plikt_id) DO UPDATE SET
        filnavn = EXCLUDED.filnavn, mediatype = EXCLUDED.mediatype,
        innhold = EXCLUDED.innhold, sha256 = EXCLUDED.sha256,
        lastet_opp = EXCLUDED.lastet_opp,
        lastet_opp_av = EXCLUDED.lastet_opp_av;
    DELETE FROM public.fristkvittering_del
     WHERE tenant = p_tenant AND plikt_id = p_plikt_id
       AND opplasting = p_opplasting;
    RETURN v_type;
END $$;

REVOKE ALL ON FUNCTION fristkvittering_del_sett(TEXT, UUID, TEXT, INT, BYTEA)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION fristkvittering_fullfor(TEXT, UUID, TEXT, INT, TEXT,
    TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fristkvittering_del_sett(TEXT, UUID, TEXT, INT,
    BYTEA) TO disponit;
GRANT EXECUTE ON FUNCTION fristkvittering_fullfor(TEXT, UUID, TEXT, INT, TEXT,
    TEXT) TO disponit;

RESET ROLE;
