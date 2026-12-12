# Inštalácia

*[English](INSTALL.md)*

## Požiadavky
- openSUSE Tumbleweed so systémovou lištou (vyskúšané iba na KDE Plasma)
- KWallet alebo GNOME Keyring na heslá
- práva správcu

## Inštalácia
    sudo zypper addrepo https://piesokgitlab.github.io/Bimbo-mail-client-for-openSuse/rpm/piesok-mail.repo
    sudo zypper refresh
    sudo zypper install piesok-mail

Pri prvom použití `zypper` zobrazí podpisový kľúč a spýta sa, či mu veríte. Prijmite ho
iba vtedy, ak je odtlačok:

    CEA2 F8BC 54B8 DF5D EC9E EF7C 7DA4 2D50 B682 4950

Potrebné balíky aj písma pre ázijské abecedy sa nainštalujú spolu s aplikáciou.

## Prvé spustenie
Spustite **Piesok Mail** z ponuky aplikácií. Kliknite na **Pridať schránku**, zadajte adresu
a heslo, **Otestovať pripojenie** a potom **Uložiť**. Ak sa zobrazí výzva, povoľte prístup
k peňaženke. Jazyk rozhrania prepnete tlačidlom **EN/SK** vpravo hore.

Spúšťanie po prihlásení: Systémové nastavenia → Automatické spúšťanie → pridať **Piesok Mail**.

## Aktualizácia
    sudo zypper refresh
    sudo zypper update piesok-mail

Aktualizácie prídu aj s bežným `sudo zypper dup`. Potom aplikáciu ukončite (ikona v lište →
**Ukončiť**) a spustite znova. Schránky a pošta zostanú zachované.

## Odinštalovanie
    sudo zypper remove piesok-mail
    sudo zypper removerepo piesok-mail

Vaše údaje zostanú. Ak ich chcete zmazať tiež:

    rm -r ~/.config/piesok-mail ~/.local/share/piesok-mail

Uložené heslá nájdete v správcovi peňaženky (položky s názvom *Piesok Mail*).

## Riešenie problémov
| Problém | Čo skúsiť |
|---|---|
| Prázdne okno alebo pád po spustení | `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu piesok-mail` |
| „Peňaženka s heslami nie je dostupná“ | Zapnite a odomknite KWallet alebo GNOME Keyring |
| Gmail odmieta heslo | Použite heslo aplikácie (musí byť zapnuté dvojstupňové overenie) |
| Prednastavený poskytovateľ sa nepripojí | Porovnajte názvy serverov s ovládacím panelom poskytovateľa |
| Okno je zavreté, ale aplikácia beží | Je v lište: pravé tlačidlo → **Ukončiť**, alebo `Ctrl+Q` |
