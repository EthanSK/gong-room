---
name: gong-room
description: Manage Gong Room on a Mac. Use for “the last gong sound”, “I don’t like that gong”, or identifying, removing or subtracting a Codex send gong across chats. Also use to install, choose, add, fix or recover gongs, bowls and bells, Agent Flow recording cues, the local picker, the UserPromptSubmit sound or its public website. Completion alerts, speech reminders and Hey Mac are separate.
---

# Gong Room

Look after the gongs, the page for choosing them and the sound that confirms a Codex send.

## Continuous improvement

If `../skill-factory/references/continuous-improvement.md` is installed, read and follow it when improving this skill. Keep personal choices private.

## Skill usage announcement

- Tell the user before you act on this skill. Name it and say why it applies, unless they asked for silence.
- If `user-preferences.md` exists beside this file, read it when a choice is open or was settled before. It's private and Git ignores it.

## Weekly public updates

On the first use of this skill in a task, or the next use after a week in a long one, follow [public updates](references/public-updates.md). It checks for a newer version at most once a week.

- Respect an opt-out, offline mode and permission limits.
- Ask before installing an update, then say what changed. Checking isn't permission to install.
- Keep local edits. Never force, reset or discard them, and never write to a plugin cache.
- An update never allows this skill's own actions, such as adding a hook or playing a sound.

## Install

Gong Room needs a Mac with Apple's command line tools, which include Git and Python 3. Keep it at `~/.codex/skills/gong-room`. Agent Flow also finds it in `~/.agents/skills` and `~/.claude/skills`.

```sh
git clone https://github.com/EthanSK/gong-room.git ~/.codex/skills/gong-room
python3 -I -B ~/.codex/skills/gong-room/scripts/room.py --install --serve
```

`--install` links the send sound into `~/.codex/hooks`. It stops if another file is already there. `--serve` unpacks the sounds and opens the page's local address. Run it again after the Mac restarts to use the page. Sends and Agent Flow don't need the page open.

To play a gong on Codex sends, add this to `~/.codex/config.toml` with the user's agreement. Use the full path to their home folder, and keep every other hook and trust setting. Codex asks them to review a new hook before it runs.

```toml
[[hooks.UserPromptSubmit]]

[[hooks.UserPromptSubmit.hooks]]
type = "command"
command = "/usr/bin/python3 -I -B /Users/you/.codex/hooks/send_sound.py"
async = true
timeout = 7
```

An existing install may use a different Python 3. Leave a working command alone.

`enable_fast.py` is optional. It builds a local player for sends with the page open or closed. Without it, sends use the Mac’s own `afplay` without asking to lower music. Never fall back after an ambiguous exit because the gong may already have played.

## Choose gongs

On a Mac with Agent Flow 2.0.696 or later, use **Agent Flow → Sound Effects** for normal sound choices. No browser is needed. For a standalone installation or an explicit request for the page, open the [local picker](http://127.0.0.1:49968/Gong-Room.html). Leave other tabs and any playing sound alone.

The page, the [send hook](scripts/send_sound.py) and Agent Flow share `assets/stars.json`. A bare ID selects both strikes. An ID ending in `:A` or `:B` selects just that recording. `cue:<id>` selects a short sound from the installed Agent Flow library. Preserve all unrelated choices, including unknown ones. An empty list means silence. A missing file means the starting set in the [catalogue](assets/rotation.json). The hook works with the browser closed.

The star file belongs to the user. Never commit, replace or tidy it. Compare it with the catalogue and `GET /api/stars` after any library change. A new sound is only for listening until they star it.

**Match loudness** on the local page adjusts previews as you listen. Releasing the slider saves the amount on this Mac and rebuilds the playback files from the originals. At 0% you hear the original levels. At 100% the strikes match as closely as their peak levels allow. The public website has its own preview slider and cannot change the Mac.

For louder or quieter **Codex sends** on this Mac, use the private `~/.codex/hooks/send-gongs/.send-volume.json` setting. Save one whole percentage from 1 to 100 as a JSON number. Remove the override to inherit the catalogue volume. It applies once after matching on the next send, including the fallback player. Leave previews, Agent Flow, Spotify and system output levels alone. Check `volume` in the send history (1 means 100%).

## Gongs in Agent Flow

[Agent Flow](https://ethansk.github.io/AgentFlow/) includes recording sounds offline. The installed hook adds the Codex send controls. In **Agent Flow → Sound Effects**, switch Codex sends, recording starts and recording stops on or off independently at the top. Keep the user's picks when switching any of them off. Choosing a sound for an event adds a favourite. Removing a favourite leaves its uses alone. User-requested — 2026-12-31.

The app, the hook and the optional local page share one private `~/.codex/hooks/send-gongs/.send-mode.json` choice (`"on"`, `"off"`, or legacy `"follow"`). On older installations only, **Use picks and gongs** controlled sends alongside recordings. A missing file or `"follow"` still honours that saved preference until a send choice is made. An invalid choice stays silent. The hook claims each send before checking the switch so skipped sends never replay. Verify against `send_gong_enabled(AUDIO)`. The website is unnecessary.

The recorder bar’s speaker button also mutes Codex sends. Agent Flow owns the marker at `~/Library/Application Support/AgentFlow/.sound-effects-muted`. When it exists, the hook logs `muted` and skips all players. Leave the stars, pitch and volume alone. Previews still work.

It reads these paths, so keep them and their formats stable:

- `assets/rotation.json` and `assets/stars.json` in this folder. Agent Flow changes one star at a time and takes the `assets/.stars.lock` file lock first, like the page does.
- `~/.codex/hooks/send-gongs/<file>.wav`, unpacked by `room.py`.

## How a send plays

Codex starts UserPromptSubmit before it sends. The hook waits up to two seconds for a matching new message in the local chat, then plays once for that message ID. It can't confirm that a server received the message. It ignores automated turns, background agents and Voice. Quiet hours and the recorder’s speaker mute take priority over every send choice.

Check the last few statuses in `~/.codex/hooks/send-sound-history.jsonl` for accepted, started, quiet, muted, gongs-off or no-stars. A started player doesn't prove the speaker made a sound. Never log prompts, and never send a test message.

### The last gong sound

“The last gong” means the one just before the feedback, even in another chat. Assume “the previous message, not this one” unless the user points elsewhere. They shouldn't have to repeat that distinction.

- Run `python3 -I -B scripts/send_sound.py --recent` from this skill. It lists starts across chats, newest first, with local time, name, strike and pitch. For dictation use the last start before the user began speaking. Skip the feedback send and any sends during dictation or later. Counting back one row can pick the wrong sound.
- For typed feedback use the preceding start before the feedback send. If the user names a chat or the timing is close, match the private log’s `message` to the local user message’s `client_id` and check the time. Exclude quiet, skipped and accepted-only events. If still ambiguous, ask before changing anything.
- Identify the sound without replaying it. For “subtract it” or another removal request, remove only the sound heard and verify the other selections stayed the same. Keep the other strike selected if it was selected and the user only rejected this version. Remove both for an explicit whole-gong request. Leave recording cues, volume and the catalogue alone. Identification alone never changes the selection.

### Pitch variation

Already high gongs should get less upward pitch variation. The analyser measures where half the audible energy of each strike falls below that frequency. The upper limit tapers between 350 and 700 Hz, then only downward shifts are allowed. The original recording and downward range stay intact. Sends and both preview pages use the same generated `upCents` limit. User-requested — 2026-12-27.

### Lower Spotify on send

This optional control uses [Soundpost](https://ethansk.github.io/soundpost/), a standalone Mac menu bar app. Its version 1 connection also works with older hosts during migration. The service owns access, limits, defaults and recovery. The local player asks for a dip once, at the output time of its first audible sample. A process launch is too early. In App Access, it appears as Sound Player. The internal SendPlayer path stays the same. It never changes the Spotify slider or asks for audio. Previews never send a dip. Short Agent Flow sounds use the Mac’s own `afplay` player at send volume and do not request a dip.

Run `~/.codex/hooks/send-gongs/SendPlayer --status` for a silent check. If missing or out of date, rebuild with `python3 scripts/enable_fast.py`. The default local signature identifies this exact build. Use `--identity` only with a configured signing identity. A rebuild can require fresh permission. Respect any existing denial. If the host is off or unavailable, sends still play. Don't change output devices, start Spotify or begin a call to test it.

If the dip is unavailable, use the same player’s `--settings` to read the host’s reason without playing anything. `unstable` means Soundpost stopped switching playback to protect the music. Check send mode separately. A disabled gong never asks for a dip, and a ready connection alone does not prove a dip occurred.

Under **Lower Spotify on send** on the local page, **Check again** reads the host's settings. **Reset** clears only the player's overrides. When **Set in Soundpost** is on, its Volume and timing controls take over until switched off. Keep the private `.dip.json` and `.match.json` beside the installed player when rebuilding the sound cache.

## Add sounds

Generate isolated effects with a sound tool. Use the gongs the user starred, and the actual audio, as references. Keep the unstarred ones. Add one new ZIP per batch to `assets/packs`, with a WAV and an MP3 for every strike and no folders inside. WAVs are 48 kHz, 16-bit stereo.

Each catalogue record has a permanent unique ID, maker, name, description in `subtitle`, pack name, `cents` limit, `new` flag, row number and two strikes. Each strike has a file name without its ending, a duration and 48 waveform heights from 0 to 15. Update `new` and the row numbers without changing old IDs. Keep raw takes, generation state and private notes out of this folder.

Run `python3 -B scripts/loudness.py` from this folder to measure new or changed WAVs. Commit the generated `assets/loudness.json` measurements and the updated `gainDb` and `upCents` entries in `assets/rotation.json` together. Check freshness with `python3 -B scripts/loudness.py --check`.

The page's source is in `assets/web`. [room.py](scripts/room.py) builds it and the sounds into `~/.codex/hooks/send-gongs`, and [serve.py](scripts/serve.py) serves them to this Mac only. Use `--restart` after changing the catalogue, page or server. Then check both formats, the full list, saving and reloading stars with test settings, and keyboard playback. Look at the finished page and fix what your change caused.

```sh
python3 -B -m unittest discover -s ~/.codex/skills/gong-room/scripts/tests
```

The tests need Python 3.11 or later. They play nothing and use their own settings.

## Public website

The [website](https://ethansk.github.io/gong-room/) lets anyone play the gongs. Its source is in `site`. [build_site.py](scripts/build_site.py) adds the catalogue and MP3s from the packs, so never keep a second copy of either. Only the files it names are published. A star list, a private path or an unexpected file stops the build.

`.github/workflows/site.yml` tests, builds and publishes it from `main`. The site never contacts the local page. Keep it working as plain links when its script fails.

## Recover

The unpacked sounds and the hook links can be rebuilt. The star file and `user-preferences.md` can't, and they aren't in the public repository, so restore them from the user's own backup. Then run `room.py --install --serve` with the Python 3 from their hook command. Look at any different file already in `~/.codex/hooks` before replacing it, and check that the UserPromptSubmit command still points to `~/.codex/hooks/send_sound.py`.

Copying private choices to another Mac is a separate decision for the user.

## Message-length sounds

Ethan asked to use past-message telemetry so “long messages get long gong sounds”. **Ring longer for longer messages** on the local page shares one saved choice with Agent Flow's **Longer sounds for longer messages**. It is on by default; previews still play in full. User-requested — 2026-12-27.

`assets/length.json` owns the ranges. Agent Flow derives its offline copy with `scripts/vendor-gong-room.py --length /path/to/gong-room`; change the original and regenerate rather than editing both. The private `assets/length-choice.json` owns the switch.

For Codex sends, a long message can let the gong ring out without a long tail with “pretty much nothing happening”. The loudness meter checks each strike for later swells before it sets `ringSeconds` in the catalogue. With length matching on, that is the longest ring for that strike. A missing or null value keeps the original range. Previews and the recordings stay complete. User-requested — 2026-12-29.

`python3 -I -B scripts/message_length.py --calibrate` reads local Codex history and retains only the latest 2,000 authored word counts in the private `.send-lengths.json` beside the player. It excludes captured context and machine envelopes, and deduplicates forked messages by client ID. Count replies across chat origins. Never publish the private counts or message text.

Agent Flow compares completed recordings by their audio duration because its saved word counts may include context. Start sounds can only estimate from recent recordings; never describe them as knowing the next message's length. After changing the native player, rebuild with the existing signing identity and restart the local page before verifying both warm and cold playback. Use silent fixtures or direct previews, never test Codex messages.
