-- 291 — HENVENDELSENE SLETTES AV SEG SELV.
--
-- Kontaktskjemaet (289) lagrer navn og e-postadresse til folk som ikke er
-- kunder. De lå til plattformeieren slettet dem for hånd — og det gjør man
-- ikke. Opplysninger vi ikke trenger lenger, skal ikke ligge.
--
-- NÅ: en melding som er merket BEHANDLET, slettes 90 døgn etterpå. En
-- melding ingen har behandlet, slettes ett år etter at den kom. Sveipen
-- (`drift/evidensreaper.py`) kaller døra hvert femte minutt.
--
-- Døra eies av `disponit_plattform_eier`, som har tabellen. EXECUTE går
-- til timerrollen, som for 252 og 290: runtime når den ikke når
-- timerrollen finnes.
-- ============================================================

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION plattform_kontakt_rydd(p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    DELETE FROM public.plattform_kontaktmelding k
     WHERE (k.behandlet IS NOT NULL
            AND k.behandlet < coalesce(p_naa, now()) - interval '90 days')
        OR k.mottatt < coalesce(p_naa, now()) - interval '365 days';
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION plattform_kontakt_rydd(TIMESTAMPTZ) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION plattform_kontakt_rydd(TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION plattform_kontakt_rydd(TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION plattform_kontakt_rydd(TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;
