-- 273: Avtaler — ett varsel per frist.
--
-- En avtale som ble lagt inn etter at flere varslingspunkter var passert
-- (fristen i morgen, punktene 60/30/7) fikk ett varsel PER punkt: tre
-- like meldinger og tre like e-poster i samme minutt. Eier prøvde det i
-- produksjon 5/12 og bestemte at de skal samles.
--
-- Regelen: det mest presserende passerte punktet gir varselet. De andre
-- passerte punktene i samme periode ankres mot det samme varselet, så
-- de er brukt opp og kan ikke fyre senere. Punkter som ennå ikke er
-- nådd, varsles som før når dagen kommer. Sveipen teller fortsatt hvert
-- punkt den har behandlet.
--
-- Funksjonen er 098s, ordrett, med den ene grenen lagt til. Eier og
-- rettigheter følger med (CREATE OR REPLACE).

SET LOCAL ROLE disponit_lisens_eier;

CREATE OR REPLACE FUNCTION m22_koe_for_tenant(p_tenant TEXT, p_grense INT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE r RECORD; v_n INT := 0; v_kanal TEXT; v_varsel BIGINT;
        v_samlet BIGINT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'm22_koe_for_tenant');
    PERFORM set_config('disponit.aktor', 'lisenssveip', true);
    FOR r IN
        SELECT l.lisens_id, l.leverandor, l.produkt, l.fornyelsesdato,
               l.beslutningsdato, l.oppsigelsesfrist_dogn,
               l.eier_bruker_id, v.dogn_for
          FROM public.lisens l
          JOIN public.lisensvarsling v
            ON v.tenant = l.tenant AND v.lisens_id = l.lisens_id
         WHERE l.tenant = p_tenant
           AND l.status = 'aktiv'
           -- DOM 3, i den ene linjen som bærer den: punktet måles mot
           -- BESLUTNINGSDATOEN, altså fornyelsen minus oppsigelsesfristen
           -- — ikke mot fornyelsen. En lisens med 90 døgns
           -- oppsigelsesfrist og 60 døgn til fornyelse har PASSERT alle
           -- sine punkter, og skal varsles nå. Regnet fra
           -- `l.fornyelsesdato` ville den ikke fått ett eneste varsel før
           -- valget var tatt for den.
           --
           -- Et punkt som ER passert treffer: en lisens som registreres
           -- for sent skal varsles, ikke ties i hjel.
           AND l.beslutningsdato - v.dogn_for <= current_date
           AND NOT EXISTS (
               SELECT 1 FROM public.lisensvarsel_sendt s
                WHERE s.tenant = l.tenant AND s.lisens_id = l.lisens_id
                  AND s.dogn_for = v.dogn_for
                  AND s.fornyelsesdato = l.fornyelsesdato)
         -- Nærmeste beslutning først, og det mest presserende punktet
         -- først innen hver lisens: treffer sveipen taket sitt, er det de
         -- viktigste varslene som er ute.
         ORDER BY l.beslutningsdato, l.lisens_id, v.dogn_for
         LIMIT greatest(coalesce(p_grense, 100), 1)
    LOOP
        -- PUNKTET LÅSES FØRST (091/096-formen). Låsen er det som gjør at
        -- varselet kan skrives FØR ankeret uten at to samtidige sveip
        -- begge rekker å køe: uten den måtte ankeret vært først, og da
        -- ville `varsel_ref` krevd en etterfølgende UPDATE — som
        -- append-only-vakten på ankeret (§2) med rette nekter. Låsen er
        -- transaksjonslokal og slippes med forpassets egen commit.
        PERFORM pg_advisory_xact_lock(
            2201098,
            hashtext(p_tenant || E'\x1f' || r.lisens_id::text
                     || E'\x1f' || r.dogn_for::text
                     || E'\x1f' || r.fornyelsesdato::text));
        -- …og re-les under låsen. Utvalget over ble lest før låsen, så
        -- en sveip som ventet her skal se det den andre nettopp skrev.
        CONTINUE WHEN EXISTS (
            SELECT 1 FROM public.lisensvarsel_sendt s
             WHERE s.tenant = p_tenant AND s.lisens_id = r.lisens_id
               AND s.dogn_for = r.dogn_for
               AND s.fornyelsesdato = r.fornyelsesdato);
        -- 273: ETT VARSEL PER FRIST, IKKE ETT PER PASSERTE PUNKT. Har et
        -- mer presserende punkt (lavere `dogn_for`) i SAMME periode alt
        -- fått varselet sitt, er dette punktet innhentet: en avtale som
        -- legges inn dagen før fristen skal gi én melding, ikke tre like.
        -- Punktet ankres likevel — mot varselet som dekker det — så det
        -- aldri kan fyre senere. Utvalget er sortert på `dogn_for`, så
        -- det mest presserende punktet er alltid behandlet først.
        SELECT s.varsel_ref INTO v_samlet
          FROM public.lisensvarsel_sendt s
         WHERE s.tenant = p_tenant AND s.lisens_id = r.lisens_id
           AND s.fornyelsesdato = r.fornyelsesdato
           AND s.dogn_for < r.dogn_for
         ORDER BY s.dogn_for LIMIT 1;
        IF v_samlet IS NOT NULL THEN
            INSERT INTO public.lisensvarsel_sendt
                (tenant, lisens_id, dogn_for, fornyelsesdato, varsel_ref)
            VALUES (p_tenant, r.lisens_id, r.dogn_for, r.fornyelsesdato,
                    v_samlet);
            PERFORM public.m22_evidens(
                p_tenant, r.lisens_id, 'lisens.utlopsvarsel_koet',
                'lisenssveip',
                jsonb_build_object('dogn_for', r.dogn_for,
                                   'fornyelsesdato', r.fornyelsesdato,
                                   'beslutningsdato', r.beslutningsdato,
                                   'varsel_ref', v_samlet,
                                   'samlet', true));
            v_n := v_n + 1;
            CONTINUE;
        END IF;
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = r.eier_bruker_id;
        -- `hendelse` bærer BÅDE punktet og fornyelsesdatoen: to perioder
        -- av samme lisens er to forskjellige varsler, ikke ett gjentatt
        -- (026s begrunnelse for leddet). Dagpresisjon holder her, til
        -- forskjell fra 096s mikrosekunder, fordi ankerets PK OGSÅ er en
        -- DATE — de to nøklene skiller nøyaktig like mange forekomster,
        -- og et `varsel_en_per_hendelse`-sammenstøt er derfor
        -- urepresenterbart.
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
            ressurs_id, hendelse, tekstnokkel, parametre, epost_status)
        VALUES (p_tenant, r.eier_bruker_id, 'lisensutlop', 'lisens',
                r.lisens_id::text,
                r.dogn_for::text || '@'
                    || to_char(r.fornyelsesdato, 'YYYY-MM-DD'),
                'varsel.lisensutlop',
                jsonb_build_object(
                    'produkt', r.produkt,
                    'leverandor', r.leverandor,
                    'dogn_for', r.dogn_for,
                    'fornyelsesdato',
                        to_char(r.fornyelsesdato, 'YYYY-MM-DD'),
                    'beslutningsdato',
                        to_char(r.beslutningsdato, 'YYYY-MM-DD')),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                          = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
        RETURNING id INTO v_varsel;
        -- ANKERET, I SAMME TRANSAKSJON og ferdig utfylt ved fødselen.
        -- Rekkefølgen (varsel → anker) er trygg fordi låsen over eier
        -- punktet: ruller transaksjonen tilbake, forsvinner BEGGE, og
        -- committer den, står begge. Et varsel uten anker og et anker
        -- uten varsel er dermed like urepresenterbare.
        INSERT INTO public.lisensvarsel_sendt
            (tenant, lisens_id, dogn_for, fornyelsesdato, varsel_ref)
        VALUES (p_tenant, r.lisens_id, r.dogn_for, r.fornyelsesdato,
                v_varsel);
        PERFORM public.m22_evidens(
            p_tenant, r.lisens_id, 'lisens.utlopsvarsel_koet', 'lisenssveip',
            jsonb_build_object('dogn_for', r.dogn_for,
                               'fornyelsesdato', r.fornyelsesdato,
                               'beslutningsdato', r.beslutningsdato,
                               'varsel_ref', v_varsel));
        v_n := v_n + 1;
    END LOOP;
    RETURN v_n;
END $$;

RESET ROLE;
