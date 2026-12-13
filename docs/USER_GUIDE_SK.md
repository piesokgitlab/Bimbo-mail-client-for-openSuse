# Používateľská príručka

*[English](USER_GUIDE.md)*

## Pridanie schránky
1. Kliknite na **Pridať schránku** a vyberte poskytovateľa.
2. Zadajte e-mailovú adresu a heslo. Pri prednastavených poskytovateľoch sa servery doplnia
   samy; **Upraviť** ich zobrazí, **Iný – manuálne nastavenie** umožní zadať vlastné.
3. Kliknite na **Otestovať pripojenie** a potom **Uložiť**.

**Gmail** vyžaduje *heslo aplikácie* (so zapnutým dvojstupňovým overením), nie bežné heslo.
Prihlásenie cez Google (OAuth) nie je podporované.

Názvy serverov sa môžu líšiť podľa domény. Ak sa prednastavenie nepripojí, pozrite si
ovládací panel poskytovateľa.

## Aliasy
V nastavení schránky použite **Pridať alias** (zobrazované meno a adresa). Alias odosiela
cez SMTP server danej schránky. Poskytovateľ musí adresu povoliť; Gmail neoverenú adresu
nahradí vašou gmailovou.

## Písanie správ
V poli **Od** sú všetky schránky aj aliasy, takže môžete odpovedať z inej adresy, než na ktorú
správa prišla. Kópia sa uloží do Odoslaných tej schránky, cez ktorej server bola odoslaná.
**Kontakty** pri poli príjemcu otvoria adresy z vašej pošty. Rozpísaná správa sa pri odchode
uloží do Konceptov.

## Prílohy a tlač
Súbory priložíte tlačidlom **Priložiť**, alebo ich pretiahnete zo správcu súborov na správu,
ktorú píšete. Otvorený mail vytlačíte tlačidlom s tlačiarňou alebo `Ctrl+P`; to isté tlačidlo
ponúka **Uložiť ako PDF**. Prílohy sú na strane iba vymenované, netlačia sa. Vytlačenú alebo
uloženú kópiu šifrovaného mailu prečíta každý, kto ju má.

## Formátovanie a podpisy
Editor ponúka štýly odsekov, písma, veľkosti, farbu textu a zvýraznenie, zarovnanie, zoznamy,
odsadenie a odkazy. So správou sa posiela iba *názov* písma: kto ho nemá, uvidí podobné.

Podpisy (**Nastavenia → Podpisy**) sa nastavujú pre každú adresu a alias. Do nových správ sa
vkladajú automaticky, voliteľne aj do odpovedí a preposlaných, a menia sa podľa poľa **Od**.
Obrázky v podpise nie sú podporované.

## Šifrovanie a podpisovanie
Podporované sú **OpenPGP** (s vašou kľúčenkou GnuPG, takže kľúče zdieľate s Kleopatrou)
aj **S/MIME**. Nič sa nešifruje ani nepodpisuje, kým to nezapnete pri konkrétnej správe.

1. **Nastavenia → Šifrovanie**: vytvorte kľúč alebo importujte svoj. Jeden kľúč môže slúžiť
   viacerým adresám.
2. **Zálohujte súkromný kľúč.** Bez neho už šifrované správy neprečítate.
3. Dajte ostatným svoj verejný kľúč (**Exportovať verejný**, alebo pri písaní **Priložiť môj
   verejný kľúč**).
4. Ak chcete niekomu šifrovať, importujte jeho kľúč a pred potvrdením si s ním telefonicky
   alebo osobne porovnajte **odtlačok**.
5. Pri písaní zaškrtnite **Podpísať** a/alebo **Šifrovať** a vyberte OpenPGP alebo S/MIME.

Pri prijatej správe vidíte pruh: či je šifrovaná a či je podpis overený, nepotvrdený alebo
neplatný. Odpoveď na šifrovaný mail má šifrovanie zapnuté. Predmet a adresy sa nešifrujú.
Hľadanie v šifrovaných správach nefunguje a webové rozhranie ich bez doplnku neprečíta.
S/MIME sa nedá použiť so skrytou kópiou.

## Obrázky v správach
Obrázky z internetu sú blokované, kým nekliknete na **Načítať obrázky**, pretože ich
stiahnutie môže odosielateľovi prezradiť, že ste správu otvorili. V **Nastavenia → Obrázky**
zapnete automatické sťahovanie pre jednotlivé schránky (aliasy sa riadia svojou schránkou).
V Nevyžiadanej pošte, v Koši a pri šifrovaných správach sa automaticky nesťahujú.

## Priečinky a pravidlá
Znak **+** pri schránke vytvorí priečinok. Pri jeho odstránení sa správy najprv presunú do
Doručenej pošty.

Pravidlá (**Nastavenia → Pravidlá**) vyhodnocujú odosielateľa, príjemcu, predmet, text alebo
prílohu a vedia správu presunúť, označiť štítkom, vlajkou, pripnúť ju alebo označiť ako
prečítanú. Nová pošta sa spracúva automaticky, kým aplikácia beží; **Spustiť na doručenú
poštu** ich uplatní na existujúce správy.

## Export a import
**Nastavenia → Export / Import** uloží schránky, pravidlá a predvoľby do súboru. So šifrovaním
(heslo aspoň 8 znakov) možno pridať aj heslá k schránkam. Schránky s rovnakou adresou sa pri
importe aktualizujú. Šifrovacie kľúče súčasťou exportu nie sú.

## Systémová lišta
Zatvorením okna aplikácia beží ďalej v lište. Ukončíte ju pravým tlačidlom na ikonu, alebo
klávesmi `Ctrl+Q`.

## Klávesové skratky
| Kláves | Akcia |
|---|---|
| `n` | Nová správa |
| `r` | Odpovedať |
| `Ctrl+P` | Tlačiť |
| `j` / `k`, šípky | Ďalšia / predošlá správa |
| `e` | Archivovať |
| `Delete` | Odstrániť |
| `/` | Hľadať |
| `F5` | Synchronizovať |
| `Esc` | Zavrieť okno |
| `Ctrl+Q` | Ukončiť |

## Obmedzenia
- Synchronizuje sa 300 najnovších správ každého priečinka.
- Hľadá sa iba v stiahnutých správach.
- Koncepty zostávajú v tomto počítači.
- POP3 nikdy nemaže správy zo servera.

## Súkromie a bezpečnosť
- Heslá sú v peňaženke systému, nikdy v súbore s nastaveniami.
- Nechajte zapnuté TLS: bez neho idú heslo aj pošta po sieti v čitateľnej podobe.
- Šifrovanie chráni iba obsah; predmet, odosielateľ a príjemcovia zostávajú čitateľní.
- Priložené a otvorené prílohy sú do odoslania alebo reštartu aplikácie obyčajné súbory
  v jej súkromnom priečinku.
- Importujte iba vlastné súbory s nastaveniami.
- Aplikácia neprešla nezávislým bezpečnostným auditom.
