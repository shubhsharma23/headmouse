# HeadMouse (macOS and Windows)

Control your cursor with your head, using the webcam and microphone.

| You do | It does |
|---|---|
| Move your head | Moves the cursor, like a trackpad |
| Raise your eyebrows | Left click |
| Fast double blink (both eyes) | Double left click |
| Smile (a clear, relaxed smile) | Right click |
| Clap once | Pause / resume tracking |

Preview window keys:

| Key | Does |
|---|---|
| `]` / `[` | Faster / slower cursor |
| `=` / `-` | More responsive / steadier |
| `r` | Reset tracking |
| `p` | Pause / resume |
| `q` or Esc | Quit (prints your tuned values so you can keep them) |

Clicks land where the cursor was just before the gesture, so your face moving doesn't pull you off the icon.

## How the cursor moves

It works like a trackpad: the cursor moves by how much you turn your head, and it speeds up when you turn faster.

- **Slow, small turns** give fine control for aiming at icons.
- **Quick turns** travel far. About 20 degrees in half a second crosses most of a 1440 px screen.
- **Holding still** keeps the cursor still. The program measures how noisy your camera is and ignores jitter inside that small zone. It adapts to your lighting by itself.
- **Smooth output:** the camera updates about 30 times a second, but the cursor is moved about 120 times a second so it glides instead of stepping.
- If your head ends up turned to one side, bring it back slowly and the cursor moves back only a little (like lifting a finger on a trackpad).
- Your real mouse still works; the cursor picks up from wherever it is.

Press `]` / `[` while using it until the speed feels right, then quit with `q`. It prints the values to paste at the top of `headmouse.py`.

## Setup

MediaPipe needs Python 3.9 - 3.12 (not 3.13+).

### macOS

```bash
cd headmouse-folder
/opt/homebrew/bin/python3.12 -m venv .venv      # Intel Mac: /usr/local/bin/python3.12
source .venv/bin/activate
pip install -r requirements.txt
python headmouse.py
```

Grant these to the app you run it from (Terminal, iTerm, VS Code...) in **System Settings > Privacy & Security**:
**Camera**, **Accessibility** (to move the cursor and click) and **Microphone** (to hear the clap).
If the cursor doesn't move, turn Accessibility off and on, then restart the terminal.

### Windows

Install Python 3.12 first (python.org installer with "Add python.exe to PATH" ticked, or `winget install Python.Python.3.12`). Then in PowerShell:

```powershell
cd headmouse-folder
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python headmouse.py
```

- If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope Process Bypass` once and try again. Or use Command Prompt instead: `.venv\Scripts\activate.bat`.
- Allow camera and microphone access in **Settings > Privacy & security > Camera / Microphone** (including "Let desktop apps access your camera/microphone").
- Windows doesn't need an Accessibility permission. To click inside windows that run as administrator, start the terminal as administrator too.
- If the wrong camera opens, change `CAMERA_INDEX` at the top of `headmouse.py`.

The first run downloads a small face model (~4 MB) next to the script.

Each time you come back later: `cd` into the folder, activate the venv (the `source` / `Activate.ps1` line), then `python headmouse.py`.

## Tuning (top of headmouse.py)

The preview shows live bars for **brow**, **blink**, **smile**, **mic** and **speed**, each with a red line at its trigger level. The line of text at the bottom shows your sensitivity, smoothing and the camera noise it measured (lower is better; good light helps most).

**Cursor speed**
- Whole thing too slow or fast: `[` / `]`, or `SENSITIVITY`.
- Slow, careful turns move too little or too much: `GAIN_SLOW` (default 20 px per degree).
- Fast turns don't travel far enough: raise `GAIN_FAST` (90), or lower `SPEED_RISE` (60) so it speeds up sooner.
- Up/down needs too much head movement: raise `SENS_Y` (1.0 -> 1.3).
- Cursor moves the wrong way: `INVERT_X` / `INVERT_Y` = `True`.

**Cursor steadiness**
- Shaky while holding still: press `-` a few times (or lower `SMOOTH_MIN_CUTOFF`), or raise `HOLD_K` (1.1 -> 1.5). Better lighting on your face helps too.
- Feels laggy or floaty: press `=`, or raise `SMOOTH_BETA` (0.15 -> 0.25), or lower `OUTPUT_TAU` (0.025 -> 0.015).
- Cursor sticks at the start of tiny moves: lower `HOLD_K`.

**Eyebrows (left click)**
- Doesn't trigger: lower `BROW_ON` (0.40 -> 0.30), or raise your brows higher.
- Clicks by accident: raise `BROW_ON` or `BROW_HOLD`.

**Double blink (double left click)**
- Doesn't trigger: lower `BLINK_ON`, or raise `BLINK_GAP_MAX`.
- Natural double blinks click: raise `BLINK_MIN_CLOSED` (0.10) and lower `BLINK_GAP_MAX` (0.40).

**Smile (right click)**
- Doesn't trigger: lower `SMILE_ON` (0.35 -> 0.28).
- Clicks while you talk or laugh: raise `SMILE_ON` (0.50) or `SMILE_HOLD`.
- Don't want smile clicks? Set `SMILE_ON = 2.0`.

**Clap (pause/resume)**
- The `mic` bar shows loudness; the red line is the clap threshold.
- Doesn't trigger: lower `CLAP_MIN_LEVEL` (0.06 -> 0.04) or `CLAP_RATIO`.
- Triggers on other noises: raise them, or set `CLAP_COUNT = 2` for a double clap.
- Head-shake pause is still available: set `SHAKE_ENABLED = True`.

## Notes

- Camera and microphone data never leave your computer; nothing is saved or sent.
- The cursor pauses briefly only when a click gesture is almost at its trigger level, so normal head movement is never blocked.
