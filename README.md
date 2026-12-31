<p align="center"><img src="site/icon.svg" width="112" height="112" alt="A hanging brass gong"></p>

# The Gong Room

A collection of gongs, bells, bowls and drums for your Mac. One plays when you send a message in Codex, or when you start and stop recording in Agent Flow.

**[Play them all](https://ethansk.github.io/gong-room/)**

Each gong has two strikes. Codex alternates between the strikes you’ve chosen. Star your picks in Gong Room and one plays at random. They’re matched to sound about as loud as each other.

## Gongs in Agent Flow

In [Agent Flow](https://ethansk.github.io/AgentFlow/) 2.0.696 or later, open **Agent Flow → Sound Effects**. The switches at the top control recording starts, recording stops and Codex sends independently. Switching one off keeps your choices for next time. Quiet hours and the recorder’s mute button still apply to sends.

Install this skill and its hook to use Codex send. Each version of a gong has its own play button and can be chosen separately. Short sounds in your Agent Flow library work for sends too. Pick another row to hear it immediately. The star keeps a favourite handy.

In Agent Flow 2.0.697 or later, **Match gong pitch** is on by default. It brings the ringing note of each gong to the median pitch of the collection and keeps the original strike and length. Turn it off for the original pitches. **Vary pitch** still works for short sounds and for gongs when matching is off. Sends use the same choice even when Agent Flow is closed. If a matched recording isn’t ready yet, the original plays.

Older versions can still use the local Gong Room page to select whole gongs. The saved send setting is shared with Agent Flow.

## Gongs in Codex

Paste this into the Codex app:

```text
Install the Gong Room skill from https://github.com/EthanSK/gong-room and set it up to play a gong when I send you a message.
```

Or set it up yourself. You need Apple’s command line tools. Run `xcode-select --install` if you don’t have them.

1. Install Gong Room and open your page.

   ```sh
   git clone https://github.com/EthanSK/gong-room.git ~/.codex/skills/gong-room
   python3 ~/.codex/skills/gong-room/scripts/room.py --install --serve
   ```

2. Add this to `~/.codex/config.toml`. Change `you` to the name of your home folder.

   ```toml
   [[hooks.UserPromptSubmit]]

   [[hooks.UserPromptSubmit.hooks]]
   type = "command"
   command = "/usr/bin/python3 -I -B /Users/you/.codex/hooks/send_sound.py"
   async = true
   timeout = 7
   ```

3. Start a new chat. Codex asks you to review the hook before it runs.

A gong plays once your message appears in the chat. It works in the Codex desktop app and stays quiet for automated messages, background agents and Voice.

## Choose your gongs

Open [your Gong Room](http://127.0.0.1:49968/Gong-Room.html) and star the ones you want. Changes apply straight away.

- With no stars yet, you hear a starting set of 12.
- If you clear every star, sends are silent.

The page runs on your Mac and only your Mac can open it. After a restart, run this to use it again. Your gongs play without it.

```sh
python3 ~/.codex/skills/gong-room/scripts/room.py --serve
```

### Match loudness

**Match loudness** on your page sets how closely the sounds match, and your sends follow it. 0% keeps the original levels. 100% evens them out.

Each strike gets one steady gain, so nothing is squashed and long tails fade as they did before. A few deep gongs stay a little quieter, because any more gain could clip.

### Ring longer for longer messages

A short message gets a short ring and a long one lets the gong ring out. Each message is compared with your last 2,000, so the range fits how you write. For Codex sends, each strike fades out sooner if it has a long, faint tail. A quiet pause before a later swell keeps the swell in the measurement.

This is on by default. **Ring longer for longer messages** on your page turns it off, and [Agent Flow](https://ethansk.github.io/AgentFlow/) shares the switch for its start and stop sounds. Previews play in full.

It starts with a general guess and learns as you send. To start from the Codex messages already on your Mac, run this once:

```sh
python3 ~/.codex/skills/gong-room/scripts/message_length.py --calibrate
```

Only the number of words in each message is saved. Text you select, files you attach and anything Codex adds aren't counted. The ranges are in [length.json](assets/length.json).

### Hear it sooner

This builds a local player for sends, whether the page is open or closed. It uses the output time of the first audible sample in each gong to ask Soundpost to lower Spotify. If the player is unavailable, the Mac can still play the gong without lowering Spotify. Run it again after an update that changes the player.

```sh
python3 ~/.codex/skills/gong-room/scripts/enable_fast.py
```

### Lower Spotify on send

[Soundpost](https://ethansk.github.io/soundpost/) can lower Spotify briefly when a send gong plays. In Soundpost, turn on **Allow app connections**. In Gong Room, choose **Lower Spotify on send → Check again**. Allow **Sound Player → Lower Spotify briefly** in Soundpost, then check again. Your Spotify volume slider stays where you put it. Previews leave your music alone.

1. Run the player setup above. Run it again if you built the player before this feature was added.
2. Open **Lower Spotify on send** in [your local Gong Room](http://127.0.0.1:49968/Gong-Room.html). Allow the player in the app handling audio. Look for **Sound Player** in App Access. If you rebuild it, you may need to allow it again.
3. Click **Check again**. Choose how far Spotify drops, how fast it fades down, how long it stays down and how fast it comes back. **Reset** uses the audio app’s defaults. If **Set in Soundpost** is on, adjust these controls in **App Access → Sound Player → Volume and timing**. Turn it off there to use the local page again.

Gongs still play without either app. The player only asks for a brief dip. It never needs your microphone, Spotify credentials or a copy of the music.

## Update

```sh
git -C ~/.codex/skills/gong-room pull --ff-only
python3 ~/.codex/skills/gong-room/scripts/room.py --restart
```

Your stars stay as they are. When Codex uses the skill, it checks for a new version at most once a week and asks before installing it.

## If a gong doesn’t play

- Check that you have at least one star.
- Run `room.py --serve` again to unpack any missing sounds.
- Look at the last few lines of `~/.codex/hooks/send-sound-history.jsonl`. They say what happened and never include your messages.

## Remove

1. Delete the hook you added to `~/.codex/config.toml`.
2. Stop the page with `launchctl remove com.ethansk.codex.gong-room.49968`.
3. Delete `~/.codex/skills/gong-room`, `~/.codex/hooks/send-gongs`, `~/.codex/hooks/send_sound.py`, `~/.codex/hooks/tests/test_send_sound.py` and `~/.codex/hooks/send-sound-history.jsonl`.

Agent Flow goes back to its own copy.

## Privacy

The installed sounds play locally. Gong Room reads your chat on your Mac to see that a message was sent, and never saves or sends its text. It keeps the word counts of your last 2,000 messages in `~/.codex/hooks/send-gongs/.send-lengths.json`. Your stars stay in `assets/stars.json`, which Git ignores.

## Work on it

[SKILL.md](SKILL.md) explains how it fits together and how to add sounds. The tests use Python 3.11 or later and the Mac’s Swift compiler for the sharing card. They make no noise.

```sh
python3 -B -m unittest discover -s scripts/tests
```

After adding or replacing a sound, measure how loud it is:

```sh
python3 scripts/loudness.py
```

It only measures what changed, then saves each gain in `assets/rotation.json` and its measurements in `assets/loudness.json`. Commit both. [loudness.py](scripts/loudness.py) explains how it listens.

To see the website on your Mac:

```sh
python3 scripts/build_site.py _site
python3 -m http.server --bind 127.0.0.1 --directory _site
```

GitHub Actions publishes it from `main`.

## Inspirations

Many of the sounds are inspired by instruments from across Asia. The website can show them by place.

- **Wood and bronze** is the newest set. It includes Plum Wood (a Japanese mokugyō), Tea Garden (a Thai ranat ek), Silver Reed (Vietnamese stone bars), Lotus Pool (Indian water bowls) and Under the Banyan (a Javanese gong ageng).
- **Across Asia** includes Snow Gate (a Japanese temple bell), Twin Shadows (a Chinese bronze bell), Pine Courtyard (a Korean temple bell) and Cloud Forest (a gong inspired by Vietnam’s Central Highlands).

These are original sound effects, not recordings of the real instruments. The two strikes may come from separate generated hits or two edits of one hit with different contact and resonance. Playback changes speed slightly each time.

Explore [a Japanese dōtaku](https://www.kyohaku.go.jp/eng/collection/meihin/kouko/item07/), [a Chinese zhong](https://www.metmuseum.org/art/collection/search/44518), [Korean bronze bells](https://contents.history.go.kr/front/tz/view.do?levelId=tz_b19) and [the gong traditions of Vietnam’s Central Highlands](https://ich.unesco.org/en/RL/space-of-gong-culture-00120).

## Credits

Codex and Opus designed the collection. All the sounds were generated with OpenAI Sound, then trimmed, tuned and balanced.

Made by [Ethan S-K](https://github.com/EthanSK).
