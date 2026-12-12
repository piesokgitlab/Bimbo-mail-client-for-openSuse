# Installation

*[Slovensky](INSTALL_SK.md)*

## Requirements
- openSUSE Tumbleweed with a system tray (tried on KDE Plasma only)
- KWallet or GNOME Keyring for passwords
- administrator rights

## Install
    sudo zypper addrepo https://piesokgitlab.github.io/Bimbo-mail-client-for-openSuse/rpm/piesok-mail.repo
    sudo zypper refresh
    sudo zypper install piesok-mail

On first use `zypper` shows the signing key and asks whether to trust it. Accept it only
if the fingerprint is:

    CEA2 F8BC 54B8 DF5D EC9E EF7C 7DA4 2D50 B682 4950

The required packages and fonts for Asian scripts are installed with it.

## First start
Start **Piesok Mail** from the application menu. Click **Add account**, enter your address
and password, **Test connection**, then **Save**. Allow access to the wallet if asked.

To start it after login: System Settings → Autostart → add **Piesok Mail**.

## Update
    sudo zypper refresh
    sudo zypper update piesok-mail

Updates also arrive with your usual `sudo zypper dup`. Afterwards quit the application
(tray icon → **Quit**) and start it again. Accounts and mail are kept.

## Uninstall
    sudo zypper remove piesok-mail
    sudo zypper removerepo piesok-mail

Your data stays. To delete it as well:

    rm -r ~/.config/piesok-mail ~/.local/share/piesok-mail

Saved passwords are in your wallet manager (entries named *Piesok Mail*).

## Troubleshooting
| Problem | What to try |
|---|---|
| Blank window or crash on start | `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu piesok-mail` |
| "The password wallet is not available" | Enable and unlock KWallet or GNOME Keyring |
| Gmail refuses the password | Use an app password (2-step verification must be on) |
| A preset does not connect | Compare the server names with your provider's control panel |
| Window closed but the app still runs | It is in the tray: right-click → **Quit**, or `Ctrl+Q` |
