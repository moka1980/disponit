-- 263 — DE FIRE VAKTENE ER STANDARD FOR KUNDENE.
--
-- Eier 2/12/2026, etter å ha sett vaktene i sin egen meny: «de nye
-- tjenestene skal også kundene ha tilgang til, ikke bare admin».
--
-- 261/262 la dem inn i tjenestekatalogen LUKKET — en tjeneste er ikke
-- klar før noen har svart på «hvorfor skal kunden betale for dette?»
-- (256). Her er svaret for hver av dem, og de settes som standard, slik
-- de fire første ble i 256. Eieren kan endre teksten, eller slå en vakt
-- av for alle eller for ett firma, i Plattform → Tjenester.
--
-- BARE RADER SOM FORTSATT ER LUKKET RØRES: har eieren alt åpnet eller
-- skrevet om en av dem i dashbordet, står hennes valg.
UPDATE plattform_tjeneste t
   SET klar = true, standard = true, begrunnelse = v.begrunnelse,
       endret = now(), endret_av = 'migrasjon:263'
  FROM (VALUES
    ('firmavakt',
     'Firmaet får hver dag de nyregistrerte selskapene i sitt område og sin bransje — ferdige kundeemner, uten å lete i registeret selv.'),
    ('tilskuddsvakt',
     'Firmaet får vite om støtteordninger det kan søke på, med frist og varsel. Det slipper å følge med på hver enkelt ordning selv.'),
    ('anbudsvakt',
     'Firmaet får offentlige anbud som passer det de leverer, med varsel før fristen. Ett vunnet oppdrag betaler abonnementet mange ganger.'),
    ('innsynsvakt',
     'Firmaet får beskjed når kommunen eller staten journalfører noe om firmaet, en konkurrent eller et prosjekt — uten å søke i postlister selv.')
  ) AS v (nokkel, begrunnelse)
 WHERE t.nokkel = v.nokkel AND NOT t.klar;
