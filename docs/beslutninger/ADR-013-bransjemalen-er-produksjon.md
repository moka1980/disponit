# ADR-013 — Bransjemalen er gyldig policy fra registreringen

**Dato:** 1.12.2026 · **Besluttet av:** eier · **Endrer:** ADR-009 V2 og V3

## Det som skjedde

Eier registrerte et nytt firma i produksjon. Neste utrulling ble stoppet
av klarsjekken (ADR-009 V2): firmaet sto på bransjemalen, og malene bærer
`status: utkast`. To følger, begge gjelder hver kunde som registrerer seg
selv:

- policyen bandt ikke (produksjon laster bare policyer merket
  `produksjon`), så alt som trenger policy, virket ikke for firmaet;
- ingen utrulling slapp gjennom før firmaet selv hadde laget og godkjent
  et utkast i Policyadministrasjon — med to personer (V3), på en side
  kundens meny ikke lenger har.

## Dommen

**B1. Bransjemalen fødes som `produksjon`.** Malen er plattformens egen:
den ligger i repoet, valideres i CI, og kunden velger bare hvilken av tre
og hvilke ferdige fullmakter. Det er ikke et utkast noen har skrevet.

**B2. Kundens egne endringer går den styrte veien, som før.** ADR-009 V3
og ADR-010 står for alt som ikke er den urørte malen.

**B3. Firmaer som alt står på urørt mal, løftes av applikasjonen** — første
gang noen i firmaet åpner appen, gjennom gjenvalgsdøren (208/258) med de
samme vilkårene: én aktiv bootstrap-rad, ingen utkast, ingen attestasjon.
Ingen policy flyttes for hånd i databasen; den delen av V3 står.

**B4. Klarsjekken stopper ikke på urørt bransjemal.** Den sier fra (MERK)
og går videre. Alt annet i V2 er uendret.

## Det vi gir fra oss

Fire øyne på den FØRSTE policyen til et firma. Det var aldri reelt for et
enkeltpersonfirma: ADR-010 lar firmaet velge én person, og 208 lot det
allerede velge fullmakter på den urørte malen uten attestasjon.
