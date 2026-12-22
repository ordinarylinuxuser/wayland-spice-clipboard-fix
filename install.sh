#!/bin/bash
set -e

echo "Installing Wayland SPICE clipboard fix..."

if [ "$XDG_SESSION_TYPE" != "wayland" ]; then
    echo "Warning: Not running on Wayland session"
    read -p "Continue? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

echo "Installing dependencies..."
sudo pacman -S wl-clipboard xclip spice-vdagent gcc pkgconf gtk3

echo "Installing bridge and agent shim..."
./scripts/install-user.sh
# Earlier versions installed the bridge here.
sudo rm -f /usr/local/bin/wayland-spice-clipboard

echo "Setting up spice agent..."
if [ -f /usr/lib/systemd/user/spice-vdagent.service ]; then
    # The distro package already starts spice-vdagent -x as part of
    # graphical-session.target. A second copy via XDG autostart would fight
    # over the same vdagentd socket, so make sure none is left behind.
    echo "Distro provides spice-vdagent.service user unit; skipping XDG autostart entry"
    rm -f ~/.config/autostart/spice-vdagent-manual.desktop
else
    ./scripts/setup-spice-autostart.sh
fi

# spice-vdagentd is a static unit pulled in by udev/socket activation; just
# make sure it is running now.
sudo systemctl start spice-vdagentd.socket spice-vdagentd

echo "Installation complete!"
echo "Check status: systemctl --user status wayland-spice-clipboard.service"
echo "Monitor logs: journalctl --user -u wayland-spice-clipboard.service -f"
