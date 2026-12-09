# MagicShare

**One mouse, one keyboard and one clipboard for a Windows PC and a Mac on the same network.**

Push the pointer past the edge of one screen and it appears on the other computer. Whatever you type goes to the machine that has the pointer, and anything you copy (text, images, files or whole folders) can be pasted on the other machine.

<p align="center">
  <img src="docs/hero.svg" alt="The pointer moves from the Windows PC to the Mac, the PC keyboard types on the Mac, and files copied on the Mac are pasted on the PC" width="900">
</p>

## Features

- **Shared mouse.** Moves, left/right/middle/extra buttons and scrolling all cross over. The mouse or trackpad of either machine can drive both.
- **Shared keyboard.** Keys typed on either keyboard go to the machine that currently has the pointer.
- **Shared clipboard.** Copy on one machine and paste on the other, in both directions:
  - **Text**, up to 1 million characters.
  - **Images**, such as screenshots or *Copy Image* in a browser, Preview or Paint.
  - **Files and folders** copied in Finder or Explorer, up to 200 MB per copy.
- **Shared sound.** Turn on *Sound* on a machine and everything it plays (music, videos, calls) moves to the other machine's speakers while the two are connected; that machine goes quiet. Each machine has its own switch.
- **Zero setup.** No server or client to pick: the first machine started waits, the second one finds it on the LAN automatically.
- **Safe on shared networks.** Machines only pair with a machine that uses the same password. The clipboard is encrypted, and a connected pair ignores any third machine.
- **12 languages.** English (default), Tiếng Việt, 中文, 日本語, 한국어, Español, Français, Deutsch, Português, Русский, ไทย, Bahasa Indonesia.

## Download

Get the latest build from [**Releases**](https://github.com/TechGuyVN/MagicShare/releases):

| System | File | First run |
|---|---|---|
| macOS (Apple Silicon) | `MagicShare-macOS.zip` | Unzip, then right-click `MagicShare.app` → **Open** (the app is not signed by Apple). Allow **Accessibility**, **Input Monitoring** and **Local Network** when asked. |
| Windows | `MagicShare.exe` | If SmartScreen warns you, click **More info → Run anyway**. Allow it through the firewall when asked. |

Both machines must run the same version.

## Quick start

1. Open MagicShare on both computers.
2. Type the **same shared password** on both.
3. Set **Other machine is on the** to match your desk: by default the Mac is to the right of the PC.
4. Click **Start** on both. The dot turns green when they are connected.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/app-dark.png">
    <img src="docs/app-light.png" alt="The MagicShare window on Windows: connection settings and feature switches on the left; status, Start/Stop button and log on the right" width="760">
  </picture>
</p>

The window follows the system light or dark mode. On a Mac there is one more switch, **Windows Ctrl = Mac Command**.

The status dot means: **grey** stopped · **yellow** running, not connected yet · **green** connected · **red** stopped because of an error (see the log).

Good to know:

- **Other machine IP** is optional. Fill it in on one machine only if your network blocks discovery. Each machine shows its own IP at the top of the window.
- If both machines are set to the same side, the second one flips its side automatically.
- **Several pairs on one network:** give each pair its own password. Machines only see partners with the same password.
- Turning a feature on or off while running restarts the connection to apply it.
- Turn on **Start automatically when the app opens** to skip the Start button next time.
- Use the **language menu** (top right) to switch languages. The change applies at once and is remembered.

### macOS permissions

MagicShare asks for each permission it needs and opens the right page in **System Settings → Privacy & Security**:

| Permission | Why |
|---|---|
| **Accessibility** | Move the pointer and type on this Mac. |
| **Input Monitoring** | Read this Mac's mouse and keyboard to send them to the PC. |
| **Local Network** | Find the PC and talk to it (macOS 15 and later). |
| **Screen & System Audio Recording** (*System Audio Recording Only*) | Only with *Sound* on: send this Mac's sound to the PC. |

Once everything is allowed, the app restarts its engine by itself; you do not need to click Start again.

## Keyboard details

- Keys are mapped by **physical position**, so the **receiving** machine's layout and input method decide which character appears.
- By default the Windows **Ctrl** key acts as the Mac **Command** key, and the Windows key acts as **Control**. Ctrl+C, Ctrl+V and Ctrl+Z then work the same on both machines. Turn this off on the Mac with the *Windows Ctrl = Mac Command* switch, `--no-ctrl-cmd`, or `"ctrl_is_cmd": false`.
- Right after connecting, and before you touch either mouse, each keyboard types on its own machine.
- Using a machine's own mouse or trackpad on purpose (a clear move, a click or a scroll) brings the keyboard back to that machine. A light bump on the trackpad does not count.

## Clipboard details

- When the clipboard holds several things, **files win over text, and text wins over images**. Copying cells in Excel therefore pastes the text, not a picture of the cells.
- Received files are unpacked into a temporary folder (`MagicShare-received` in the system temp folder) and put on the clipboard, so you can paste them anywhere. The last 5 transfers are kept.
- Large copies are compressed, encrypted and sent in small pieces between mouse events, so the pointer does not stutter. A new copy replaces one that is still being sent.
- Items that password managers mark as sensitive are never sent.

## Sound details

- The machine with *Sound* turned on captures what it plays and mutes its own speakers; the other machine plays it on its default output. Turn *Sound* on for both machines to send each one's sound to the other.
- Sound is sent as uncompressed 48 kHz stereo (about 2 Mbit/s, only while something is playing), encrypted like the clipboard, with about 0.1 s of delay. Use it for media and notifications rather than for lip-synced video.
- Sending a Mac's sound needs macOS 14.2 or later. Any Mac can play sound coming from the PC.
- On Windows the speakers are unmuted again when sharing stops, even if the app was closed abruptly (on the next start).

## How it works

Absolute coordinates are never sent, so screens with different resolutions work together:

<p align="center">
  <img src="docs/screens.svg" alt="The pointer leaves the 1920x1080 screen at 25% of its height and enters the 1440x900 screen at 25% of its height" width="900">
</p>

1. When they connect, the machines tell each other their screen sizes.
2. When the pointer crosses an edge, the machine sends **how far down the edge** it was (0 = top, 1 = bottom). The other machine multiplies that by its own screen height.
3. After that only **movements** (dx, dy) are sent. The receiving machine adds them to its pointer position, in its own units, and keeps the pointer on its own screen.

Windows works in real pixels: the app is DPI-aware, so 125% or 150% display scaling does not shift anything. macOS works in points, so Retina screens are handled correctly.

## Run from source

You need Python 3.8 or later on both machines. Windows needs no extra packages; macOS needs `pip3 install -r requirements.txt`.

**With the window (recommended):** double-click the launcher on each machine.

- **Windows:** `start-windows.bat`
- **macOS:** `start-mac.command`. The first run installs the libraries and needs internet. If it does not start, run `chmod +x start-mac.command` in Terminal. When running from source, macOS asks for the permissions for **Terminal** instead of MagicShare.

**From the command line:**

```sh
# Both machines; the first one started becomes the server
python magicmouse.py --password your-secret

# Or choose the role, IP and side yourself
python magicmouse.py server --side right --password your-secret
python3 magicmouse.py client 192.168.1.10 --side left --password your-secret
```

`--side` is where the **other** machine sits relative to this one. Press `Ctrl+C` to quit. On Windows, allow Python to accept connections on port 24900 when the firewall asks.

## Configuration

The window saves its settings to `config.json`. On the command line you can copy `config.example.json` to `config.json` instead of typing options; command-line options override the file.

| Key | Meaning | Default |
|---|---|---|
| `mode` | `auto`, `server` or `client` | `auto` |
| `host` | IP of the other machine (optional). For `server`: the IP to listen on | discover |
| `port` | TCP and UDP port | `24900` |
| `side` | which side the other machine is on: `left` or `right` | Windows: `right`, Mac: `left` |
| `password` | shared password | empty (not safe) |
| `keyboard` | share the keyboard | `true` |
| `ctrl_is_cmd` | Mac only: Windows Ctrl = Mac Command | `true` |
| `clipboard` | share the clipboard (text, images, files) | `true` |
| `sound` | move this machine's sound to the other machine (command line: `--sound`) | `false` |
| `speed` | pointer speed while this machine is being controlled; `"auto"` follows the ratio of the two screen heights | `1.0` |
| `lang` | language of the window and log: `en`, `vi`, `zh`, `ja`, `ko`, `es`, `fr`, `de`, `pt`, `ru`, `th`, `id` (command line: `--lang`) | `en` |

Settings and the log (`magicmouse.log`) are stored in:

- the project folder, when running from source;
- `%APPDATA%\MagicShare` (Windows) or `~/Library/Application Support/MagicShare` (macOS), for the packaged app.

## Build the app

Build on the system you are targeting:

- **Windows:** double-click `build-windows.bat` → `dist\MagicShare.exe`, a single file of about 10 MB.
- **macOS:** double-click `build-mac.command` → `dist/MagicShare.app`.

The build machine needs Python 3 with tkinter and internet access to download PyInstaller; the machines that run the app need nothing. You can also build by hand: `python -m pip install pyinstaller`, then `python build.py`.

On macOS, `build-mac.command` creates a local code-signing certificate once (`mac-signing-cert.sh`, stored in your login keychain) and signs the app with it. Permissions you grant are therefore kept across rebuilds. To remove the certificate, delete *MagicShare Local Signing* in Keychain Access.

## Limitations

- The connection is authenticated with the password and the clipboard is encrypted, but **mouse and keyboard events are not encrypted**. Use a long password and a trusted network.
- `Ctrl+Alt+Del` and `Win+L` are always handled by Windows itself. Media keys, `Fn`, Num Lock and Print Screen are not forwarded. While a password field is focused on the Mac (Secure Input), macOS does not let apps read the keyboard.
- On Windows, when a window running as Administrator is in front, MagicShare cannot read or move the pointer unless it also runs as Administrator.
- With several screens on one machine, the crossing edge is the outer edge of the whole desktop.
- If the connection drops while you control the other machine, the pointer comes back within 5 seconds.
- Some antivirus programs may flag the packaged `.exe` because it installs mouse and keyboard hooks.

## Contributing translations

Each language is one file in [`mm/locales/`](mm/locales). To add one, create `mm/locales/<code>.py` with a `STRINGS` dictionary (English → translation), then add the code to `LANGS` and `CATALOGS` in [`mm/i18n.py`](mm/i18n.py). The tests check that every message is translated and that its `%s` / `%d` placeholders match.

## Tests

```sh
python -m unittest discover -s tests
```
