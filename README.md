# Fisch Macro

An auto-fishing macro for **Fisch** (Roblox), made for Linux running **Sway** on Wayland, with Roblox running through **Sober**.

It casts, shakes and reels for you. It reads the reel bar straight off the screen and steers your bar to follow the fish. It can also ring the **Jingle Star Rod** bell, listening to the game's audio to check that the rings land.

---

## Features

- **Auto-cast**: holds left click for a random 0.7–1.4 seconds to cast.
- **Auto-shake**: spams Enter after each cast until the reel starts.
- **Auto-reel**: reads the reel bar and steers your bar onto the fish. It predicts the bar's momentum so it doesn't overshoot.
- **Jingle mode** (`--jingle`, the only rod ability supported so far, see [Supported rods](#supported-rods)): presses on a steady rhythm, so every press rings the Jingle Star Rod bell. It listens for the bell's pitch to count rings and hears the "boom" nerf sound.
- **Isolate mode**: the macro gets its own input seat, so it plays while you use your mouse and keyboard for other things. Game audio is muted on your headphones, but the macro still hears it.
- **Works on any monitor**: the reel area follows the Roblox window if you move or resize it.
- **Freeze-frame setup**: the screen freezes while you select the reel bar, so it holds still.
- **Recovers from stuck states**: if a cast doesn't register, it casts again after 20 seconds.

---

## Supported rods

Reeling, casting and shaking work with **any rod**. Rod **abilities** each need their own support, and so far only one is added:

| Rod | Ability | Status |
|---|---|---|
| Jingle Star Rod | Bell: ring it 10 times in a row with the right timing for +20% progress | ✅ Supported (`--jingle`) |

### Help add more rods!

I've only added the rods I own. **If you have other rods unlocked, please help add them!** Rods with special reel abilities (anything you have to click, time, or react to while reeling) are the most useful to add.

Ways to help:
- **Open an issue** with the rod's name, what its ability does, and what you see and hear when it triggers.
- **Send a recording**: run `./macro.py record` while using the rod, and share what the ability looks like on screen.
- **Add it yourself**: Jingle mode (the `BeatDriver` and `BellListener` classes in `macro.py`) shows how a rod ability can be handled, with steady presses plus audio feedback. Add a new `--rodname` option the same way and open a pull request.

---

## Requirements

| What | Why |
|---|---|
| Sway (Wayland) | window lookup, cursor control, input seats |
| Sober (`org.vinegarhq.Sober`) | runs Roblox |
| `grim` | screenshots of the reel bar |
| `ydotool` + `ydotoold` | the Enter key presses |
| `parec` (PipeWire/PulseAudio) | game audio, for jingle detection |
| Python 3 with `numpy`, `Pillow`, GTK3 (`python-gobject`) | image processing and the setup window |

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
2. After a 5-second countdown, the monitor Roblox is on freezes and the cursor becomes a crosshair.
3. Drag a box around the **whole reel bar**. Press Esc to cancel.

The area is saved in `reel_config.json` relative to the Roblox window, so it keeps working on any monitor and at any window size. Run setup again only if the bar stops being detected.

---

## Commands

| Command | What it does |
|---|---|
| `./macro.py` or `./macro.py run` | Start fishing |
| `./macro.py setup` | Pick the reel bar area |
| `./macro.py test-click` | Hold left click on Roblox for 1 second, to check clicks reach the game |
| `./macro.py listen` | Show live bell and boom detection from the game audio |
| `./macro.py isolate` | Give the macro its own input seat and mute the game for you |
| `./macro.py unisolate` | Undo isolate mode |
| `./macro.py record` | Record screen, audio and events for a while, for troubleshooting |

---

## Options

### Modes
| Option | Description |
|---|---|
| `--jingle` / `-jingle` | Ring the Jingle Star Rod bell while reeling |
| `--no-cast` | Don't auto-cast |
| `--no-shake` | Don't auto-shake |
| `--record` | Record screen, audio and an event log while fishing |

### Casting
| Option | Default | Description |
|---|---|---|
| `--cast-min` | 0.7 | Shortest cast hold, in seconds |
| `--cast-max` | 1.4 | Longest cast hold, in seconds |
| `--cast-delay` | 0.5 | Wait after a reel ends before casting again |
| `--recast-after` | 20 | Cast again if no reel shows up for this long |
| `--start-delay` | 3 | Wait before the first cast (normal mode) |

### Shaking
| Option | Default | Description |
|---|---|---|
| `--shake-start` | 0.25 | Wait after casting before the first Enter |
| `--shake-every` | 0.1 | Time between Enter presses |
| `--shake-time` | 15 | Stop shaking after this long with no reel |

### Reeling
| Option | Default | Description |
|---|---|---|
| `--lead` | 0.3 | Seconds ahead to predict the bar. Raise if it overshoots the fish, lower if it reacts late |
| `--gain` | 1.5 | How hard to steer in jingle mode |
| `--end-after` | 1.5 | How long the bar must be gone for the reel to count as over |
| `--fish-tolerance` | 25 | How close a color must be to count as the fish line |

### Audio
| Option | Default | Description |
|---|---|---|
| `--bell-level` | 80 | How loud the bell's pitch must be to count as a ring |
| `--source` | (game audio) | `listen` only: audio source, or a `.wav` file to test with |
| `--seconds` | 60 | `record` only: how long to record |

Example:

```sh
./macro.py --jingle --cast-delay 1.5
```

### Settings in the file

A few values are fixed in `macro.py` and have no option:

| Setting | Value | Meaning |
|---|---|---|
| `START_HOLD` | 1.75 | Seconds to hold at the start of every reel |
| `BEAT` | 0.4 | Seconds per press in jingle mode (the bell rhythm) |
| `FISH_COLOR` | 64, 72, 81 | RGB color of the fish line on the reel bar |

---

## How it works

### Reeling
Your bar in the reel minigame is white (pale yellow while catching), and the fish is a thin bluish line. Each frame, the macro screenshots the reel area, finds the longest solid white strip (that's your bar) and the bluish line (that's the fish). It holds click to move the bar right and lets go to move it left. The bar has momentum, so it steers by where the bar will be `--lead` seconds from now, not where it is now. Every reel starts with a 1.75-second hold.

### Jingle mode
The Jingle Star Rod's bell counts each mouse press as a ring and needs 10 well-timed rings in a row. In jingle mode, the macro presses once every 0.4 seconds while reeling. How long it holds each press is what steers the bar. It listens to the game audio for the bell's pitch (about 1200–1950 Hz) to count rings, and shows `bell: 4/10` and so on in the terminal. The loud, low "boom" (the nerf) is detected separately and shown as `BOOM heard`.

### Isolate mode
Sway lets each "seat" (a set of input devices) have its own cursor and focus. Isolate mode moves the macro's virtual input device to a new seat called `macro`. Roblox follows that seat, and your other apps stay on your normal seat. The macro then clicks with Sway's own seat commands, and your mouse is free.

Isolate mode also sends Roblox's audio to a private channel. You won't hear the game, but the macro can still listen for the jingle.

```sh
./macro.py isolate      # turn on
./macro.py --jingle     # fish, while using your PC normally
./macro.py unisolate    # turn off (or press Super+Shift+C to reload Sway)
```

Keep the Roblox window visible on a monitor. The macro reads the screen, so it can't play from the scratchpad or a hidden workspace.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Doesn't cast | Run `./macro.py test-click`. In normal mode, click into Roblox during the countdown |
| Gets stuck on "waiting for a bite" | A cast didn't register (often because the catch popup was still up). Try `--cast-delay 1.5` |
| Shake opens menus | Increase `--shake-start` or `--shake-every` |
| Bar overshoots the fish | Raise `--lead`, for example to 0.45 |
| Bar reacts too late | Lower `--lead`, for example to 0.2 |
| Reel bar not detected | Run `./macro.py setup` again |
| Bell rings not counted | Check with `./macro.py listen`, and adjust `--bell-level` |
| Mouse or keyboard acting strange after isolate | Run `./macro.py unisolate` or press Super+Shift+C |
| Cursor stuck or gone | Run `ydotool click 0x80` to release a stuck button |

---

## Files

| File | Purpose |
|---|---|
| `macro.py` | The program |
| `reel_config.json` | Saved reel bar area (created by `setup`) |
| `.isolate_state.json` | Marks that isolate mode is on (removed by `unisolate`) |
| `recordings/` | Created by `record` / `--record` |

---

## Disclaimer

Automating gameplay may break Roblox's Terms of Use or a game's rules. Use at your own risk.
