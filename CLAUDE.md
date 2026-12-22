# Wayland SPICE clipboard fix

Bash bridge plus two small C programs that make clipboard sharing work between a KDE Wayland guest and a SPICE host. See `docs/TECHNICAL.md` for how it works.

## Git remotes

This checkout is a fork. Pushes, pull requests, and merges stay on the fork.

- `origin`: `https://github.com/ordinarylinuxuser/wayland-spice-clipboard-fix.git` — the only push target
- `upstream`: `https://github.com/chrisbelson/wayland-spice-clipboard-fix.git` — fetch only

Never push to `upstream` or to `chrisbelson/wayland-spice-clipboard-fix`. Do not open or merge pull requests against that repository.

```bash
git fetch upstream
git push -u origin HEAD
gh pr create --repo ordinarylinuxuser/wayland-spice-clipboard-fix
```

```bash
# wrong: writes to the original repo
git push upstream HEAD
git push origin HEAD   # only if origin still points at chrisbelson
```

## Install

`./scripts/install-user.sh` builds and installs everything for the current user and restarts both services. `./install.sh` also installs the packages, with sudo.

## Tests

Both run in private sessions and do not touch the live clipboard. They can run at the same time.

```bash
python3 tests/test-no-primary.py   # shim: agent ignores highlighted text
python3 tests/test-bridge.py       # bridge: text, images and other formats, both directions
```
