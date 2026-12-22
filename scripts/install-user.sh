#!/bin/bash
#
# Build and install the bridge and the spice-vdagent shim for the current user,
# then start them. No root needed; run it again after changing the sources.
set -e

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
libdir="$HOME/.local/lib/wayland-spice-clipboard"
units="$HOME/.config/systemd/user"

build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
read -ra gtk < <(pkg-config --cflags --libs gtk+-3.0)
gcc -O2 -Wall -o "$build/x11-offer" "$repo/src/x11-offer.c" "${gtk[@]}"
gcc -O2 -Wall -shared -fPIC -o "$build/vdagent-no-primary.so" "$repo/src/vdagent-no-primary.c" -ldl
cp "$repo/scripts/wayland-spice-clipboard" "$build/"

mkdir -p "$libdir" "$units"
for file in "$build"/*; do
    # Rename into place: the old files may be running.
    install -m 755 "$file" "$libdir/.new"
    mv -f "$libdir/.new" "$libdir/$(basename "$file")"
done

# Drop any enable symlink from a previous install (the unit used to be
# WantedBy=default.target; it is now WantedBy=graphical-session.target).
systemctl --user disable --now wayland-spice-clipboard.service 2>/dev/null || true
cp "$repo/systemd/wayland-spice-clipboard.service" "$units/"
if [ -f /usr/lib/systemd/user/spice-vdagent.service ]; then
    mkdir -p "$units/spice-vdagent.service.d"
    cp "$repo/systemd/spice-vdagent.service.d/no-primary.conf" "$units/spice-vdagent.service.d/"
fi
systemctl --user daemon-reload
systemctl --user try-restart spice-vdagent.service 2>/dev/null || true
systemctl --user enable --now wayland-spice-clipboard.service

echo "Installed for $USER in $libdir"
