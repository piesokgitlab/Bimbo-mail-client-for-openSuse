# Piesok Mail — a mail client for openSUSE

*Slovensky: [inštalácia](docs/INSTALL_SK.md) · [používateľská príručka](docs/USER_GUIDE_SK.md)*

A desktop mail client for IMAP, POP3 and SMTP with OpenPGP and S/MIME encryption.
The interface comes in English and Slovak.

> **Current production version: 0.4.4.** The repository installs the newer 0.9.1, which has
> had less use. No version has had an independent security review. It can move and delete mail: keep a backup of anything important.

![Reading a message](docs/screenshots/black.png)

## Install on openSUSE Tumbleweed
    sudo zypper addrepo https://piesokgitlab.github.io/Bimbo-mail-client-for-openSuse/rpm/piesok-mail.repo
    sudo zypper refresh
    sudo zypper install piesok-mail

`zypper` asks you to trust the signing key on first use. Its fingerprint is
`CEA2 F8BC 54B8 DF5D EC9E EF7C 7DA4 2D50 B682 4950`.

## Documentation
| English | Slovensky |
|---|---|
| [Installation](docs/INSTALL.md) | [Inštalácia](docs/INSTALL_SK.md) |
| [User guide](docs/USER_GUIDE.md) | [Používateľská príručka](docs/USER_GUIDE_SK.md) |

![Writing a reply](docs/screenshots/compose.png)

## Feedback
Write to the address in this picture, or use **i → Write** in the application:

![Feedback address](docs/feedback.png)

## License
[MIT](LICENSE). Gmail, Websupport and WebHouse are trademarks of their owners;
this project is not affiliated with them.
