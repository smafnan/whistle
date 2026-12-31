# Whistle on Linux

Whistle needs a 64-bit Intel or AMD computer and a system from 2022 or later (glibc 2.35:
Ubuntu 22.04, Debian 12, Fedora 36 and newer).

## Install

**Ubuntu, Debian, Mint:** open the `.deb` file with the software center, or run
`sudo apt install ./whistle_<version>_amd64.deb`. Whistle is then in the applications menu,
and `sudo apt remove whistle` removes it.

**Any other system:** make the `.AppImage` file executable (file properties, or
`chmod +x Whistle-*.AppImage`) and open it. If it does not start, run it once from a terminal
with `--appimage-extract-and-run`.

## X11 or Wayland

Which of the two a desktop uses is shown by `echo $XDG_SESSION_TYPE`.

| | X11 | Wayland |
| --- | --- | --- |
| Start | Hold **Right Ctrl** and speak | Press a shortcut you make in the system settings; press it again to finish |
| The text | Is written where the cursor is | Is on the clipboard: press **Ctrl+V** |

Wayland lets no app listen for a key or type into another one, so Whistle cannot do more
there by itself. To make the shortcut, open the keyboard settings of your desktop, add a
custom shortcut and give it the command `whistle --toggle` (for an AppImage, its full path
followed by `--toggle`). Ubuntu up to 24.04 also offers an X11 session: choose
*Ubuntu on Xorg* with the gear on the sign-in screen.

## Good to know

- Some desktops show no tray icons. Whistle then keeps its window: minimize it to go on
  dictating; closing it quits.
- A graphics processor is used through Vulkan (`mesa-vulkan-drivers` or the driver of its
  maker). Without one Whistle uses the processor.
- Settings and downloaded models are in `~/.local/share/whistle`.
