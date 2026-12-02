-- 259 — AUTOMATISK E-POST BLIR IKKE EN ÅPEN HENVENDELSE.
--
-- Eier 2/12/2026: et varsel fra Google («New privacy settings…») sto som
-- åpen, uklassifisert henvendelse i køen til et nytt firma, ved siden av
-- det ene brevet fra en kunde. Stille avsendere (204) løser det bare for
-- avsendere firmaet selv har navngitt — og en ny kunde har ingen regler.
-- «vil ha alt i orden».
--
-- DOMMEN: en e-post som SELV sier at den er automatisk, klassifiseres
-- idet den kommer inn — «til info» eller «nyhetsbrev», med kilden
-- `regel`. Den ligger da i den stille gruppen under køen, som en
-- navngitt stille avsender ville gjort, og blir aldri et ubesvart-funn.
--
-- HVA SOM ER «AUTOMATISK» avgjøres av FAKTA I MELDINGEN, lest av
-- IMAP-innhenteren (`plan/epost_imap.py`, `automatisk_grunn`): listehoder
-- (`List-Unsubscribe`, `List-Id`), `Auto-Submitted`, `Precedence: bulk`,
-- eller en avsender som heter `noreply@…`. Ingen modell, ingen gjetning
-- om innholdet. Grunnen følger med inn i evidensen.
--
-- BROEN ER URØRT og dømmer fortsatt ikke (203). Innhenteren melder et
-- faktum til denne døren etter at broen har tatt meldingen imot,
-- og dommen — hvilken handlingstype, og at et menneskes klassifisering
-- aldri overstyres — står her, i M-17.
--
-- ET MENNESKE KAN ALLTID KLASSIFISERE OM. Og det som alt ligger i køen,
-- røres ikke: døren kalles bare for nye meldinger.

SET LOCAL ROLE disponit_kundeservice_eier;

CREATE FUNCTION m17_klassifiser_automatisk(
    p_tenant TEXT, p_henvendelse UUID, p_grunn TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_type TEXT; v_aktor TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm17_klassifiser_automatisk');
    IF p_grunn NOT IN ('liste', 'masseutsending', 'autosvar', 'noreply')
       OR p_grunn IS NULL THEN
        RAISE EXCEPTION 'm17_klassifiser_automatisk: ukjent grunn %', p_grunn
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    -- Bare en ÅPEN henvendelse utenfor unntakskøen — samme vilkår som
    -- stillereglene (204).
    IF NOT EXISTS (SELECT 1 FROM public.henvendelse h
                    WHERE h.tenant = p_tenant
                      AND h.henvendelse_id = p_henvendelse
                      AND h.lukket_ts IS NULL AND h.unntak_id IS NULL) THEN
        RETURN false;
    END IF;
    v_type := CASE WHEN p_grunn IN ('liste', 'masseutsending')
                   THEN 'nyhetsbrev' ELSE 'til_info' END;
    -- Aktøren settes for denne ene skrivingen og settes TILBAKE: døren
    -- kalles midt i innhenterens transaksjon, og resten av den er
    -- innhenterens.
    v_aktor := current_setting('disponit.aktor', true);
    PERFORM set_config('disponit.aktor', 'agent:autopost', true);
    INSERT INTO public.klassifisering
        (tenant, henvendelse_id, prioritet, tema, handlingstype,
         kilde, modell_digest, opprettet_av)
    VALUES (p_tenant, p_henvendelse, 'lav', 'annet', v_type,
            'regel', NULL, 'agent:autopost')
    ON CONFLICT (tenant, henvendelse_id) DO NOTHING;
    IF NOT FOUND THEN
        PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
        RETURN false;
    END IF;
    PERFORM public.m17_evidens(
        p_tenant, p_henvendelse, 'henvendelse.klassifisert',
        'agent:autopost',
        jsonb_build_object('prioritet', 'lav', 'tema', 'annet',
                           'handlingstype', v_type, 'kilde', 'regel',
                           'grunn', p_grunn));
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN true;
END $$;
REVOKE ALL ON FUNCTION m17_klassifiser_automatisk(TEXT, UUID, TEXT)
    FROM PUBLIC;

-- Innhenteren er planarbeideren (203): den får denne ene døren i tillegg
-- til inntaket. FUNKSJONSgrants overlever deployens nullstilling.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles
                WHERE rolname = 'disponit_plan_arbeider') THEN
        EXECUTE 'GRANT EXECUTE ON FUNCTION'
            ' m17_klassifiser_automatisk(TEXT, UUID, TEXT)'
            ' TO disponit_plan_arbeider';
    END IF;
END $$;

RESET ROLE;
