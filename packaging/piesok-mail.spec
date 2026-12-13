Name:           piesok-mail
Version:        %{app_version}
Release:        1
Summary:        Desktop mail client for IMAP, POP3 and SMTP
License:        MIT
URL:            https://github.com/piesokgitlab/Bimbo-mail-client-for-openSuse
BuildArch:      noarch
Requires:       python313
Requires:       python313-pyside6
Requires:       qt6-printsupport-cups
Requires:       python313-gobject
Requires:       python313-cryptography
Requires:       typelib-1_0-Secret-1
# OpenPGP and S/MIME
Requires:       gpg2
Requires:       openssl
Requires:       pinentry-gui
# fonts for Chinese, Japanese, Korean, Hindi and Thai mail
Recommends:     google-noto-sans-cjk-fonts
Recommends:     google-noto-sans-devanagari-fonts
Recommends:     google-noto-sans-thai-fonts

%description
Piesok Mail: several mailboxes and aliases, rules, own folders, settings
export and import, light, colorful and black themes, English and Slovak.

%install
src=%{_topdir}/SOURCES/piesok-mail
install -d %{buildroot}%{_datadir}/piesok-mail/piesok_mail/ui
install -m644 $src/piesok_mail/*.py %{buildroot}%{_datadir}/piesok-mail/piesok_mail/
install -m644 $src/piesok_mail/ui/* %{buildroot}%{_datadir}/piesok-mail/piesok_mail/ui/
install -Dm755 $src/packaging/piesok-mail %{buildroot}%{_bindir}/piesok-mail
install -Dm644 $src/packaging/piesok-mail.desktop %{buildroot}%{_datadir}/applications/piesok-mail.desktop
install -Dm644 $src/piesok_mail/ui/icon.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/piesok-mail.svg

install -m644 $src/LICENSE $src/README.md %{buildroot}%{_datadir}/piesok-mail/

%files
%{_bindir}/piesok-mail
%{_datadir}/piesok-mail
%{_datadir}/applications/piesok-mail.desktop
%{_datadir}/icons/hicolor/scalable/apps/piesok-mail.svg
