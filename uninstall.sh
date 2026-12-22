#!/bin/bash

echo "Removing Wayland SPICE clipboard fix..."

systemctl --user stop wayland-spice-clipboard.service 2>/dev/null || true
systemctl --user disable wayland-spice-clipboard.service 2>/dev/null || true

rm -f ~/.config/systemd/user/wayland-spice-clipboard.service
rm -f ~/.config/autostart/spice-vdagent-manual.desktop
rm -f ~/.config/systemd/user/spice-vdagent.service.d/no-primary.conf
rmdir ~/.config/systemd/user/spice-vdagent.service.d 2>/dev/null || true
rm -rf ~/.local/lib/wayland-spice-clipboard
sudo rm -f /usr/local/bin/wayland-spice-clipboard

systemctl --user daemon-reload
systemctl --user try-restart spice-vdagent.service 2>/dev/null || true

echo "Removal complete"
echo "Note: Dependencies left installed; spice-vdagent is back to its stock behaviour"
