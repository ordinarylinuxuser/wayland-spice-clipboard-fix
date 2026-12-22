# Technical Details

## Architecture

spice-vdagent was designed for X11 and cannot access Wayland clipboard directly.

Solution: Bridge process that copies from Wayland to X11 clipboard.

## Implementation

### Display Detection
1. Use DISPLAY from the environment, or :0
2. Wait up to 30 seconds for that X server to accept connections

### Clipboard Sync
- `wl-paste --watch` reports each Wayland clipboard change (needs a compositor with the data-control protocol, such as KWin)
- Compare with previous content to avoid redundant syncing
- Skip content that spice-vdagent or an X11 app already holds on the X11 clipboard, so a host copy is not sent back to the host
- Forward changes to X11 clipboard
- When the clipboard offers an image, that image (image/png, then jpeg, bmp, or tiff) decides what is new and goes along with any text. Copying a file in a file manager is not a picture.
- Log activity for debugging

### Formats
`src/x11-offer.c` owns the X11 clipboard with every format of the copy (text, HTML, copied files, the hint that keeps passwords out of clipboard history). KWin mirrors the X11 clipboard back to Wayland, so with a single-format tool like `xclip` the guest's own clipboard would be reduced to that format. When a copy includes a supported picture, other `image/*` conversions of it are left out. The host receives the text and the picture; SPICE carries nothing else.

### PRIMARY Selection
`src/vdagent-no-primary.c` is preloaded into spice-vdagent through a systemd drop-in. It swaps PRIMARY for an unused selection in `gtk_clipboard_get()`, so the agent never reads or sets highlighted text. `tests/test-no-primary.py` checks this on a private Xvfb display without touching the live agent.

### Error Handling
- Service restarts on failures
- X11 connection validation
- Graceful handling of clipboard access errors

## Performance

- Memory usage: 2-6MB
- CPU impact: minimal, brief spikes during sync operations
- Event-driven: idle until the clipboard changes

## Security

- Runs as user process
- Has access to clipboard content (like other clipboard managers)
- No network or filesystem access beyond clipboard operations
