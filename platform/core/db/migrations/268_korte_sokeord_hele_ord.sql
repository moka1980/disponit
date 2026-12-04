-- 268 — KORTE SØKEORD MÅ STÅ SOM HELE ORD.
--
-- Eier 4/12/2026 la inn «IT, TEKNOLOG, KI» i Nye firmaer og fikk 140
-- treff. Målt i produksjon: «it» sto i 134 av dem — som DELSTRENG
-- («aktivitet», «kapital», «eiendomsutvikling») — og som eget ord i 2.
-- «ki» ga 7 som delstreng, 0 som ord.
--
-- Delstreng er riktig for lange ord: «bygg» skal finne «nybygg» og
-- «byggmester», «rør» skal finne «rørlegger» og «vvs» «vvs-arbeid». For
-- TO bokstaver er det støy. REGELEN: et ord på høyst to tegn, bare
-- bokstaver og tall, må stå som et HELT ord (omgitt av noe som ikke er
-- bokstav eller tall — «IT-konsulent» og «KI/AI» teller). Alt annet er
-- delstreng, som før. (Tre tegn ble prøvd og forkastet: «rør» er tre.)
--
-- Treff som alt ligger der, regnes på nytt neste gang firmaet lagrer
-- profilen (261: «ny»-treffene slettes og regnes mot den nye regelen).

SET LOCAL ROLE disponit_m37_claimer;

CREATE OR REPLACE FUNCTION vakt_passer(p_sokeord TEXT[], p_steder TEXT[],
                                       p_naeringer TEXT[], p_tittel TEXT,
                                       p_tekst TEXT, p_part TEXT,
                                       p_sted TEXT, p_naering TEXT)
RETURNS BOOLEAN LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog AS $$
    SELECT (cardinality(p_sokeord) = 0 OR EXISTS (
                SELECT 1 FROM unnest(p_sokeord) o
                 WHERE CASE
                     WHEN length(o) <= 2 AND o ~ '^[[:alnum:]]+$' THEN
                         lower(o) = ANY (regexp_split_to_array(
                             lower(p_tittel || ' ' || p_tekst || ' '
                                   || p_part), '[^[:alnum:]]+'))
                     ELSE strpos(lower(p_tittel || ' ' || p_tekst || ' '
                                       || p_part), lower(o)) > 0
                     END))
       AND (cardinality(p_steder) = 0 OR p_sted = '' OR EXISTS (
                SELECT 1 FROM unnest(p_steder) s
                 WHERE strpos(lower(p_sted), lower(s)) > 0))
       AND (cardinality(p_naeringer) = 0 OR p_naering = '' OR EXISTS (
                SELECT 1 FROM unnest(p_naeringer) n,
                     unnest(string_to_array(p_naering, ',')) k
                 WHERE btrim(k) <> '' AND btrim(n) <> ''
                   AND (starts_with(btrim(k), btrim(n))
                        OR starts_with(btrim(n), btrim(k)))))
$$;

RESET ROLE;
