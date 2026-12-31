# Fischro

An auto-fishing macro for **Fisch** (Roblox) on **Linux / Wayland**, with Roblox running through **Sober**.

It casts, shakes and reels for you. It reads the reel bar straight off the screen and steers your bar to follow the fish.

---

## Features

- **Auto-cast**: holds left click and lets go for a perfect cast, or after a random 0.7–1.4 seconds if the power meter can't be seen.
- **Perfect casts** (on by default, `--no-perfect` turns them off): finds the power meter, follows it up and down and lets go when it's at the very top. It normally lets go at the first top. Only if it couldn't read the meter well enough by then, it keeps holding and takes the next one. From where the meter stops it learns how long a click takes on your PC, and remembers that.
- **Best camera** (on by default, `--no-best-camera` leaves your camera alone): before the first cast it puts the camera close behind you, looking 30° down, so the whole meter is in view and as big as it can be. Look at the water before you start. If the meter is still too small or too big, it zooms; if it can't be found, it moves a little.
- **Auto-shake**: spams Enter after each cast until the reel starts.
- **Auto-reel**: reads the reel bar and keeps your bar on the fish for a perfect catch. It learns how fast your bar moves while it plays. The status line shows how many casts and catches were perfect.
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
| **Hyprland** | ✅ Supported. Use the [game window](#how-it-works) to fish while using your PC |
| **GNOME, KDE, niri, others** | 🧪 Experimental, through the [game window](#how-it-works) |

---

## Unique rods

Casting, shaking and reeling work with **any rod**. Some rods also have a special ability during the reel, and each one needs its own support.

| Rod | Option | What it does |
|---|---|---|
| **Jingle Star Rod** | `--jingle` | Rings the rod's bell on a steady rhythm while reeling, and listens to the game audio to check that the rings land. |
| **Pinion's Aria** | `--pinion` | Watches the falling notes and gets the bar under each one before it lands, staying as close to the fish as it can. Finds the reel by itself (no setup) and doesn't need sound. |

**Halibut Harpoon** (`--rod "Halibut Harpoon"`, automatic in the GUI): looks for the circle that shows where the harpoons will land (blue, or green with the kraken reel skin; it finds out by itself which skin you use), and keeps both the fish and that spot in the bar until they have landed. If they can't both fit, it covers as much of the spot as it can without losing the fish. The log says how much progress every volley gave. `--no-harpoons` turns this off.

**Lullaby** (`--rod Lullaby`, automatic in the GUI): only clicks while the metronome is on a colored part, since any other click is a miss (-5% progress). In between it holds the click and picks the moment to let go, which is never punished, to keep the fish in the bar. It learns the rhythm from the lights in the first 2 seconds of every reel, so it works with any mode, and doesn't click until it knows it. If clicks land late, raise `--lullaby-lag`.

### Rods with a minigame

The GUI turns these on by itself for the picked rod, or add `--rod "Dreambreaker"`. `--no-minigame` turns it off, so the macro only follows the fish.

| Rod | What the macro does |
|---|---|
| Dreambreaker | Notices when the controls turn around (past 40% progress) and steers the other way |
| Requiem | Clicks as often as is safe with the fish in the bar. If the line snaps, raise `--requiem-gap` |
| Maelstrom, Cupid's Bow | Fills the meter and lets go between 80% and 100% |
| Lemonade Serenade, Santa's Wishkeeper | Squeezes out drops and catches them with the bar |
| Acidgrinder, Snowman Rod, Sand Castle Caster | Holds as much as it can to charge the meter |
| Noiseform | Gets the bar on the right zone before the beam |
| Oppressor * | Gets the bar under the ball and parries |
| MiguRod * | Keeps the bar away from the slashes and presses for the counterattack |
| Stellarwave Melody | Clicks the star signs in the right order |
| Meteoric Rod | Dodges the meteors |
| Fallen Divinity, Santa's Miracle Rod, Nevermoor, Starshell Rod | Catches what falls down |
| Fruitline, Candy Cane-Clobber, Krampus-Kutter * | Picks up what appears above the reel |
| Remembrance | Keeps the black fish out of the bar |
| D.R.E.D. | Keeps both fish in the bar when they fit |
| Poseidon's Lance | Keeps the fish in the middle of the bar |
| Black Fairy *, Record Breaker * | Presses the special key when it's ready |
| Floatie Rod | Follows the reel while it floats up |

\* Uses the special action key: Shift, unless you set another one with `--special-key`. It has to be the same as in Fisch's settings.

**None of these were tested in the live game yet.** They were made from the [Official Fisch Wiki](https://fischipedia.org) and tested on made-up reels. How sure each one is:

- **Checked on clips of the real minigame:** Dreambreaker (only reading its progress), Noiseform, Oppressor, MiguRod, Stellarwave Melody. For Lemonade Serenade and Acidgrinder only finding the reel was checked.
- **Checked on pictures only:** Maelstrom, Requiem, Snowman Rod, Nevermoor, Remembrance, Poseidon's Lance.
- **Made from the description only:** all the others. Expect these to need fixes: a recording (`./macro.py record`) helps a lot.

Not covered: Bellona's Waraxe (two reels at once), Soulseamed Felina's stitches, Silly Fun Happy Rod's effects, and the abilities of the Ancient Idol Rod and the Steampunk Rod.

### Rods with a recolored reel

Some rods change the colors of the reel. The macro knows the colors of 35 of them: the GUI uses them by itself, or add `--rod "Apollo's Sunshot"`. They were measured from pictures on the [Official Fisch Wiki](https://fischipedia.org) (CC BY-NC-SA 4.0) and tested on made-up reels, not with every rod in the game. Fish once with a normal rod first, so the macro has measured where the reel is. Apollo's Sunshot was measured in the game itself. It's clicked the whole time instead of held, because once its meter is full every new press on the fish adds 9% progress. The Duskwire's reel is black on black, so it goes by the white fish line and the bar's gray fade instead; that was checked against real reels. Skins that change the reel aren't covered.

### Please add more rods!

If you have other rods unlocked, **please add support for them!** I only have the Jingle Star Rod and Pinion's Aria, so I can't add rods I don't own.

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
./macro.py                # start fishing
```

1. Open Fisch and equip your rod.
2. Run `./macro.py`, then click into the Roblox window within 3 seconds.
3. It casts, shakes and reels on its own. Press **Ctrl+C** in the terminal to stop.

---

## GUI

```sh
sudo pacman -S pyside6    # one time
./gui.py
```

The first start downloads every rod's picture and stats from the [Fisch Wiki](https://fischipedia.org) (about 36 MB, saved in `wiki_data/`). When the game gets new rods, press **Update from wiki** in the settings.

- Press **+ Add rods** and click the rods you have.
- Click one of your rods to pick it, then set its enchants and options on the right. Everything saves by itself.
- **Auto-detect rod** reads your rod and its enchants from the game's hotbar and picks it for you, adding it if needed. It checks every few seconds while the macro is stopped, and again when you press Start. The hotbar must be visible. It needs `sudo pacman -S tesseract tesseract-data-eng`.
- The enchant menus only offer what fits that slot. Sovereign enchants take both slots, and picking one shows the affix menus.
- What your enchants add is shown in gold next to each stat. Boosts that only count sometimes (weather, perfect catches) are listed under the enchants on the right instead.
- Pinion's Aria and Jinglestar Rod use their special mode automatically.
- A rod says **Customized** once you change one of its options.
- **Delete rod** (or the Del key) takes a rod off your list. With no rods, an **Unset Rod** fishes with the default options.
- The gear at the top right opens the settings: colors, **Update from wiki**, and **Sway only features**, which adds a **Isolate current** button next to the gear.
- **Isolated window** (top left, red while it's on) opens Roblox in its own window, so you can use your PC while it fishes (see [Game window](#how-it-works)). **Isolate current** does the same for the Roblox that is already open, on Sway only.
- **Config file** switches between whole sets of rods and options (saved in `configs/`).
- Press **Start**, then click into Roblox within 3 seconds. **Stop** ends it.
- Or press **F8** while you're in the game: it starts and stops the macro. Pick another key (or none) in the settings. It works on Sway, on Hyprland and in the isolated window, as long as Fischro is open. If you switch rods, press it twice so the macro starts again with the new rod.

Rod data and pictures are from the Official Fisch Wiki, [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The font is Source Sans 3 (SIL Open Font License).

---

## Setup (optional)

The macro finds the reel bar by itself at your first reel, and remembers it (`auto_box` in `reel_config.json`). You only need the steps below if it can't find it. An area you picked is used instead, unless you add `--auto-area` (the GUI has a checkbox for it).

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
| `./macro.py window` / `close-window` | Open or close Roblox in its own window (any desktop) |
| `./macro.py isolate` / `unisolate` | Turn isolate mode on or off (Sway). `isolate --mute` also mutes the game for you |
| `./macro.py record` | Record screen and audio, for troubleshooting or adding rods |

## Options

| Group | Options |
|---|---|
| Modes | `--jingle`, `--pinion`, `--no-perfect`, `--no-best-camera`, `--no-cast`, `--no-shake`, `--auto-area`, `--rod`, `--no-harpoons`, `--no-minigame`, `--special-key` [shift], `--record` |
| Casting | `--cast-lead` [learned by itself], `--zoom` [3], `--tilt` [30 degrees], `--turn-time` [1.5], `--cast-min` [0.7], `--cast-max` [1.4], `--cast-delay` [0.2], `--recast-after` [20], `--afk-guard` [45], `--start-delay` [3] |
| Shaking | `--shake-start` [0.25], `--shake-every` [0.15], `--shake-time` [15] |
| Reeling | `--tapping` (steer by tapping quickly, like before; `--lead` [0.3], `--gain` [1.5] and `--tap-every` [0.12] are for that), `--end-after` [1], `--requiem-gap` [0.5], `--fish-tolerance` [25] |
| Audio / tools | `--bell-level` [80], `--mute`, `--source`, `--seconds` [60] |

Times are in seconds. Example: `./macro.py --cast-delay 1.5`

A few values are fixed in `macro.py`: `START_HOLD` (1.75s hold at the start of a reel, only with `--jingle` or `--tapping`), `BEAT` (0.4s, the Jingle Star Rod rhythm) and `FISH_COLOR` (the fish line's color).

---

## How it works

**Reeling:** your bar is white (pale yellow while catching), and the fish is a thin bluish line. Each frame, the macro finds both in the reel area. It taps click quickly the whole time: longer taps move the bar right, shorter taps move it left. The bar has momentum, so it steers by where the bar will be a moment from now, not where it is now.

**Game window (any desktop, experimental):** opens a small Sway inside a normal window, with Roblox running in it. That Sway has its own cursor and keyboard, so the macro doesn't touch your real ones. You need `sway` installed, but you don't log in to it, and `ydotool` isn't needed. It adds about 20 MB of memory.

The mouse sensitivity (half speed by default), scroll speed, size and sound of this window are in the GUI's settings, or use `--sensitivity`, `--scroll-speed`, `--window-size` and `--mute` with `./macro.py window`. If Roblox is still running, add `--close-roblox` to close it first. A small mouse fix (`window_mouse.c`) is built the first time, which needs a C compiler such as `gcc`. Without it the camera turns far too fast.

```sh
./macro.py window         # close Roblox first; it reopens inside the window
./macro.py                # fish while using your PC
./macro.py close-window
```

Keep the window visible: a hidden or minimized game may stop updating.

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
| It casts with No cast on | Stop and start the macro after ticking it. It's the same for all rods |
| Casts aren't perfect | Make sure the whole meter beside your character is in view. The first cast can miss while it learns how long a click takes on your PC. If it keeps missing, run with `--record` and look for `cast` in the `events.log` |
| The camera ends up in a bad spot | Run `./macro.py position` and adjust `--zoom`, `--tilt` and `--turn-time` (1.5 is meant to be half a turn) |
| Stuck on "waiting for a bite" | A cast didn't register (often the catch popup). Try `--cast-delay 1.5` |
| Kicked for being AFK | The macro forces a cast if it sends no input for 45s (`--afk-guard`). If it still happens, run with `--record` and share the `events.log` |
| Shake opens menus | Increase `--shake-start` or `--shake-every` |
| Bar overshoots the fish with `--tapping` | Raise `--lead`, for example to 0.45 |
| Reel bar not detected | Run `./macro.py setup` again |
| Rod sounds not detected / false triggers | See the [audio disclaimer](#️-audio-disclaimer), and check with `./macro.py listen` |
| Input acting strange after isolate | Run `./macro.py unisolate` or reload Sway |
| Mouse button stuck | Run `ydotool click 0x80` |

---

## Files

| File | Purpose |
|---|---|
| `macro.py` | The program |
| `gui.py` | The window for it |
| `rodreader.py` | Reads your equipped rod from the game's hotbar |
| `wiki.py` | Downloads rod pictures, stats and enchant colors for the GUI |
| `wiki_data/`, `configs/` | Created by the GUI: downloaded data and your config files |
| `steering.py` | Steers the reel bar by holding and letting go |
| `casting.py` | Holds and lets go for a perfect cast |
| `meter.py` | Finds and reads the power meter |
| `camera.py` | Works out how far to tilt and zoom the camera |
| `lullaby.py` | Reads the Lullaby's metronome and plans the clicks |
| `harpoons.py` | Finds the Halibut Harpoon's circles and counts the hits |
| `hotkey.py` | The key that starts and stops the macro |
| `minigames.py`, `signs.json` | Plays the minigames of special rods; the shapes of the star signs |
| `skins.py`, `skins.json` | Reel colors of recolored rods |
| `reel_config.json` | Saved reel bar area and cast timing |
| `recordings/` | Created by `record` / `--record` |

---

## Disclaimer

Automating gameplay may break Roblox's Terms of Use or a game's rules. Use at your own risk.
