-- 289 — KONTAKTSKJEMAET PÅ DE OFFENTLIGE SIDENE.
--
-- Eier 28/12: «uten å skrive vår e-postadresse, kun at det fylles et skjema
-- fra kunden til oss». En besøkende som ville vite mer, hadde ingen vei
-- videre; en adresse på siden gir spam. Meldingen lagres her, og
-- plattformeieren leser den i plattformadmin («Henvendelser»).
--
-- DØRA ER ÅPEN FOR ALLE — den er et skjema på forsiden. Vernet ligger i
-- døra selv, ikke i ruten:
--   * lengdene er CHECK-er (ruten kontrollerer de samme for å gi feltet
--     tilbake, men basen er den som sier nei);
--   * høyst tre meldinger i timen fra samme avsender (en MAC av
--     IP-prefikset — adressen selv lagres aldri), og høyst 200 i døgnet i
--     alt. Over grensa reiser døra `program_limit_exceeded`, og ruten
--     svarer 429.
-- LESING, «behandlet» og sletting er EIERENS (`plattform_krev_eier`, 199).
-- ============================================================

CREATE TABLE plattform_kontaktmelding (
    melding_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mottatt       TIMESTAMPTZ NOT NULL DEFAULT now(),
    navn          TEXT NOT NULL CONSTRAINT kontakt_navn
                      CHECK (navn ~ '[^[:space:]]'
                             AND char_length(navn) <= 120),
    svar_til      TEXT NOT NULL CONSTRAINT kontakt_svar_til
                      CHECK (svar_til ~ '[^[:space:]]'
                             AND char_length(svar_til) <= 200),
    firma         TEXT CONSTRAINT kontakt_firma
                      CHECK (firma IS NULL OR char_length(firma) <= 160),
    melding       TEXT NOT NULL CONSTRAINT kontakt_melding
                      CHECK (melding ~ '[^[:space:]]'
                             AND char_length(melding) <= 4000),
    avsender_mac  TEXT NOT NULL CONSTRAINT kontakt_avsender_mac
                      CHECK (avsender_mac ~ '^[0-9a-f]{64}$'),
    behandlet     TIMESTAMPTZ,
    behandlet_av  TEXT
);
CREATE INDEX kontaktmelding_mottatt ON plattform_kontaktmelding (mottatt DESC);
CREATE INDEX kontaktmelding_avsender
    ON plattform_kontaktmelding (avsender_mac, mottatt DESC);
REVOKE ALL ON TABLE plattform_kontaktmelding FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE plattform_kontaktmelding
    TO disponit_plattform_eier;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION plattform_kontakt_send(
        p_navn TEXT, p_svar_til TEXT, p_firma TEXT, p_melding TEXT,
        p_avsender_mac TEXT)
RETURNS UUID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_id UUID;
BEGIN
    IF (SELECT count(*) FROM public.plattform_kontaktmelding k
         WHERE k.avsender_mac = p_avsender_mac
           AND k.mottatt > now() - interval '1 hour') >= 3
       OR (SELECT count(*) FROM public.plattform_kontaktmelding k
            WHERE k.mottatt > now() - interval '1 day') >= 200 THEN
        RAISE EXCEPTION 'plattform_kontakt_send: for mange meldinger'
            USING ERRCODE = 'program_limit_exceeded';
    END IF;
    INSERT INTO public.plattform_kontaktmelding
        (navn, svar_til, firma, melding, avsender_mac)
    VALUES (btrim(p_navn), btrim(p_svar_til),
            nullif(btrim(coalesce(p_firma, '')), ''), btrim(p_melding),
            p_avsender_mac)
    RETURNING melding_id INTO v_id;
    RETURN v_id;
END $$;

CREATE FUNCTION plattform_kontaktmeldinger(p_bruker_id TEXT)
RETURNS TABLE(melding_id UUID, mottatt TIMESTAMPTZ, navn TEXT,
              svar_til TEXT, firma TEXT, melding TEXT, behandlet TIMESTAMPTZ)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_kontaktmeldinger');
    RETURN QUERY
        SELECT k.melding_id, k.mottatt, k.navn, k.svar_til, k.firma,
               k.melding, k.behandlet
          FROM public.plattform_kontaktmelding k
         ORDER BY (k.behandlet IS NOT NULL), k.mottatt DESC
         LIMIT 200;
END $$;

CREATE FUNCTION plattform_kontakt_behandlet(p_bruker_id TEXT,
                                            p_melding_id UUID,
                                            p_behandlet BOOLEAN)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_kontakt_behandlet');
    UPDATE public.plattform_kontaktmelding k
       SET behandlet = CASE WHEN p_behandlet THEN now() END,
           behandlet_av = CASE WHEN p_behandlet
                               THEN 'bruker:' || p_bruker_id END
     WHERE k.melding_id = p_melding_id;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

CREATE FUNCTION plattform_kontakt_slett(p_bruker_id TEXT, p_melding_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_kontakt_slett');
    DELETE FROM public.plattform_kontaktmelding k
     WHERE k.melding_id = p_melding_id;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

REVOKE ALL ON FUNCTION plattform_kontakt_send(TEXT, TEXT, TEXT, TEXT, TEXT)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_kontaktmeldinger(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_kontakt_behandlet(TEXT, UUID, BOOLEAN)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_kontakt_slett(TEXT, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_kontakt_send(TEXT, TEXT, TEXT, TEXT, TEXT)
    TO disponit;
GRANT EXECUTE ON FUNCTION plattform_kontaktmeldinger(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_kontakt_behandlet(TEXT, UUID, BOOLEAN)
    TO disponit;
GRANT EXECUTE ON FUNCTION plattform_kontakt_slett(TEXT, UUID) TO disponit;

RESET ROLE;
