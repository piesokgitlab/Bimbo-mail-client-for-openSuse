#!/bin/sh
# Builds the RPM into ./dist
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
top=$(mktemp -d)
trap 'rm -rf "$top"' EXIT
mkdir -p "$top/SOURCES/piesok-mail" "$root/dist"
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$root/piesok_mail/__init__.py")
cp -r "$root/piesok_mail" "$root/packaging" "$root/LICENSE" "$root/README.md" "$top/SOURCES/piesok-mail/"
rpmbuild -bb --define "_buildhost localhost" --define "app_version $version" --define "_topdir $top" "$root/packaging/piesok-mail.spec" >"$top/build.log" 2>&1 || { cat "$top/build.log"; exit 1; }
cp "$top"/RPMS/noarch/*.rpm "$root/dist/"
ls "$root"/dist/*.rpm
