# Fisch Macro

An auto-fishing macro for **Fisch** (Roblox) on **Linux / Wayland**, with Roblox running through **Sober**.

It casts, shakes and reels for you. It reads the reel bar straight off the screen and steers your bar to follow the fish.

---

## Features

- **Auto-cast**: holds left click for a random 0.7–1.4 seconds.
- **Auto-shake**: spams Enter after each cast until the reel starts.
- **Auto-reel**: reads the reel bar and steers your bar onto the fish, predicting the bar's momentum so it doesn't overshoot.
- **Works on any monitor**: the reel area follows the Roblox window if you move or resize it.
- **Freeze-frame setup**: the screen freezes while you select the reel bar.
- **Recovers from stuck states**: if a cast doesn't register, it casts again after 20 seconds.
- **Isolate mode** (Sway only): the macro gets its own input seat, so you can use your PC while it fishes.
- **Unique rod support**: rod abilities can be automated too (see [Unique rods](#unique-rods)).

---

## Supported desktops

| Desktop | Status |
|---|---|
| **Sway** | ✅ Full support, including isolate mode |
| **Hyprland** | ✅ Supported (no isolate mode) |
| Other Wayland compositors | ❌ Not yet. The desktop-specific code is a few small functions in `macro.py` (`sober_rect`, `outputs`, `cursor_to`, `mouse_button`, `focus_output`, `focus_sober`, `sober_has_focus`), so adding one is easy. PRs welcome! |

---

## Unique rods

Casting, shaking and reeling work with **any rod**. Some rods also have a special ability during the reel, and each one needs its own support.

The only unique rod supported right now is the **Jingle Star Rod** (`--jingle`). It rings the rod's bell on a steady rhythm while reeling, and listens to the game audio to check that the rings land.

### Please add more rods!

If you have other rods unlocked, **please add support for them!** I only have the Jingle Star Rod, so I can't add rods I don't own.

- **Open an issue** with the rod's name, what its ability does, and what you see and hear when it triggers.
- **Share a recording**: run `./macro.py record` while using the rod.
- **Add it yourself** and open a pull request. Jingle mode (`BeatDriver` and `BellListener` in `macro.py`) shows one way to handle an ability. Add a new `--rodname` option the same way.

**I don't care if it's vibe coded.** If it works, send it in.

---

## ⚠️ Audio disclaimer

Rod abilities that use sound (like the Jingle Star Rod) listen to your computer's audio output. **Any other sound can confuse the detection.**

- **In Roblox / Fisch:** mute every sound in the game settings **except the rod's sound / music volume**.
- **On your computer:** mute other apps (music, videos, Discord, and so on) while the macro runs.
- **Or use isolate mode (Sway):** it moves Roblox's audio to a private channel, so other apps can't interfere. You still hear the game; add `--mute` to silence it for you (the macro still hears it).

---

## Requirements

| What | Why |
|---|---|
| Sway or Hyprland (Wayland) | window lookup, cursor control |
| Sober (`org.vinegarhq.Sober`) | runs Roblox |
| `grim` | screenshots of the reel bar |
| `ydotool` + `ydotoold` | key presses (and clicks on Hyprland) |
| `parec` (PipeWire/PulseAudio) | game audio, for rod abilities |
| Python 3 with `numpy`, `Pillow`, GTK3 (`python-gobject`) | image processing and the setup window |
| `gtk-layer-shell` (recommended) | lets the frozen setup picture sit on top without moving Roblox |

On Arch Linux:

```sh
sudo pacman -S grim ydotool python-numpy python-pillow python-gobject
systemctl --user enable --now ydotool
```

---

## Quick start

```sh
cd ~/fischmacro
./macro.py setup          # one time: pick the reel bar area
./macro.py                # start fishing
```

1. Open Fisch and equip your rod.
2. Run `./macro.py`, then click into the Roblox window within 3 seconds.
3. It casts, shakes and reels on its own. Press **Ctrl+C** in the terminal to stop.

---

## Setup (one time)

```sh
./macro.py setup
```

1. Get to a reel so the reel bar is on screen.
2. After a 3-second countdown, the monitor Roblox is on freezes and the cursor becomes a crosshair.
3. Drag a box around the **whole reel bar**. Press Esc to cancel.

The area is saved in `reel_config.json` relative to the Roblox window, so it keeps working on any monitor and at any window size.

> **Avoid white backgrounds.** Try not to have anything white or bright behind the reel bar while fishing. The bar is found by its white color, so a white background can confuse it.

---

## Saves

Keep several setups and switch between them, for example one per monitor or window size. Pick any name you like (`ocean` is just an example).

| Command | What it does |
|---|---|
| `./macro.py save ocean` | Keep the current setup as "ocean" |
| `./macro.py setup ocean` | Pick a new area and keep it as "ocean" |
| `./macro.py load ocean` | Switch to "ocean" (stays in use until you change it) |
| `./macro.py saves` | List your saves |

Using a name that already exists replaces the old save. Saves are stored in `reel_config.json`, which stays on your computer and is not uploaded to GitHub.

---

## Commands

Run `./macro.py --help` for the full list. In short:

| Command | What it does |
|---|---|
| `./macro.py` | Start fishing |
| `./macro.py setup` | Pick the reel bar area |
| `./macro.py save NAME` / `load NAME` / `saves` | Save, switch or list setups |
| `./macro.py test-click` | Hold left click on Roblox for 1 second, to check clicks work |
| `./macro.py listen` | Show live rod-sound detection from the game audio |
| `./macro.py isolate` / `unisolate` | Turn isolate mode on or off (Sway). `isolate --mute` also mutes the game for you |
| `./macro.py record` | Record screen and audio, for troubleshooting or adding rods |

## Options

| Group | Options |
|---|---|
| Modes | `--jingle`, `--no-cast`, `--no-shake`, `--record` |
| Casting | `--cast-min` [0.7], `--cast-max` [1.4], `--cast-delay` [0.5], `--recast-after` [20], `--afk-guard` [45], `--start-delay` [3] |
| Shaking | `--shake-start` [0.25], `--shake-every` [0.15], `--shake-time` [15] |
| Reeling | `--lead` [0.3], `--gain` [1.5], `--tap-every` [0.12], `--end-after` [1.5], `--fish-tolerance` [25] |
| Audio / tools | `--bell-level` [80], `--mute`, `--source`, `--seconds` [60] |

Times are in seconds. Example: `./macro.py --cast-delay 1.5`

A few values are fixed in `macro.py`: `START_HOLD` (1.75s hold at the start of every reel), `BEAT` (0.4s, the Jingle Star Rod rhythm) and `FISH_COLOR` (the fish line's color).

---

## How it works

**Reeling:** your bar is white (pale yellow while catching), and the fish is a thin bluish line. Each frame, the macro finds both in the reel area. It taps click quickly the whole time: longer taps move the bar right, shorter taps move it left. The bar has momentum, so it steers by where the bar will be a moment from now, not where it is now.

**Isolate mode (Sway):** Sway can give different input devices separate "seats", each with its own cursor and focus. Isolate mode moves the macro's virtual input device to a new seat. Roblox follows that seat, and your other apps stay on your normal one.

```sh
./macro.py isolate      # turn on (you still hear the game)
./macro.py isolate --mute   # turn on and mute the game for you
./macro.py              # fish while using your PC
./macro.py unisolate    # turn off (or reload Sway)
```

The macro reads the screen, so keep the Roblox window visible on a monitor.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Doesn't cast | Run `./macro.py test-click`. In normal mode, click into Roblox during the countdown |
| Stuck on "waiting for a bite" | A cast didn't register (often the catch popup). Try `--cast-delay 1.5` |
| Kicked for being AFK | The macro forces a cast if it sends no input for 45s (`--afk-guard`). If it still happens, run with `--record` and share the `events.log` |
| Shake opens menus | Increase `--shake-start` or `--shake-every` |
| Bar overshoots the fish | Raise `--lead`, for example to 0.45 |
| Reel bar not detected | Run `./macro.py setup` again |
| Rod sounds not detected / false triggers | See the [audio disclaimer](#️-audio-disclaimer), and check with `./macro.py listen` |
| Input acting strange after isolate | Run `./macro.py unisolate` or reload Sway |
| Mouse button stuck | Run `ydotool click 0x80` |

---

## Files

| File | Purpose |
|---|---|
| `macro.py` | The program |
| `reel_config.json` | Saved reel bar area |
| `.isolate_state.json` | Marks that isolate mode is on |
| `recordings/` | Created by `record` / `--record` |

---

## Disclaimer

Automating gameplay may break Roblox's Terms of Use or a game's rules. Use at your own risk.
