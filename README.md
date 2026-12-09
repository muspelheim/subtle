# Subtle

A local app for Windows: three modes on one engine.

- **Meeting.** It listens to what plays in your headphones (Zoom, Teams, Meet)
  and to your microphone (the one Windows uses by default, or any from the
  list; if it is muted, Subtle says so). It shows live text, then the final
  version with speakers and a translation. After the meeting it writes notes:
  the summary, the decisions, what you promised and what was promised to you.
  Every meeting is searchable, and Claude can read them over MCP.
- **Dictation.** Hold the hotkey, speak, let go: the text is pasted into the
  active window, translated if you like (speak Russian, and English goes to
  Slack). In "Polished" mode slips of the tongue, "um" and "you know" are
  dropped, and "at three, no, at four" becomes "at four". At the bottom of the
  screen, above any window, you see what is happening and how long it takes:
  "Listening 4.2 s" with the microphone level, "Recognizing", "Polishing",
  after the models were unloaded "Loading speech models" and "Starting the
  language model", and at the end "Pasted in 0.45 s · recognize 0.03 s ·
  polish 0.38 s". The pill does not take the focus and does not show in a
  screen share. Every dictation is kept on the computer: word for word, as
  pasted, with the time of each step and the audio (the Dictation page; it can
  be turned off in Settings).
- **File.** A recorded meeting or interview (mp4, m4a, mp3, wav…) at the best
  quality: the final model, speakers across the whole file, a translation.

Everything runs on your computer: speech recognition with
[transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) (the engine
of [Handy](https://github.com/cjpais/Handy), `handy-computer/*` GGUF models
checked against their SHA-256), translation with the built-in language model
Gemma 4 E4B in [llama.cpp](https://github.com/ggml-org/llama.cpp). Nothing else
needs installing: the models and llama.cpp download themselves.
Translation, dictation polishing and notes can go to an API with your own key
(see "Your own API key"); speech recognition always stays on the computer.

![The Meeting page during a call: each line in English, with its Spanish translation below](landing/assets/img/meeting.webp)

## Install

Subtle is for Windows only for now: there are no macOS or Linux builds.

**Download:**
[Subtle-x64-setup.exe](https://updates.subtle.appkin.dev/latest/Subtle-x64-setup.exe)
(about 50 MB). It always gives the latest version.

You need:

- Windows 10 or Windows 11, 64-bit (x64);
- ideally a graphics card with Vulkan: the language model takes about 3 GB of
  its memory, speech recognition about 1.6 GB. Without one everything runs on
  the processor, more slowly (see "Speed and hardware");
- about 7 GB of disk for the models;
- a headset: with speakers the microphone hears the call a second time.

1. **Windows may ask you to confirm.** The installer is not code-signed, so
   SmartScreen can say "Windows protected your PC" and name an unknown
   publisher. Click **More info**, then **Run anyway**.
2. **It installs for your account only,** in `%LOCALAPPDATA%\Subtle`, without
   asking for administrator rights.
3. **The first start** downloads the speech models (~1.6 GB), the final one
   first: after it, dictation works (until then the pill shows the download's
   percentage). An interrupted download goes on where it stopped, and each
   file is checked against its SHA-256 before it is used. The first start asks
   two things: the language to translate meetings into (Windows' language is
   filled in: its display languages, then its keyboard layouts; "Off" for an
   English-only Windows) and where the language model runs: Gemma 4 E4B on the
   computer (5.2 GB and llama.cpp 40 MB, downloaded after the speech models;
   recommended with 6 GB or more of graphics memory), your own API key, Claude
   Code or Codex if it finds one, or "Later". Until a model is chosen nothing
   more downloads: meetings and files are not translated, there are no notes,
   and a dictation is pasted only if it needs no translation. Everything
   together takes ~5 GB of graphics memory. The empty meeting page shows how
   to try it without a call (any video with speech, and Start) and the
   dictation key; the Dictation page has a box to try dictation in.
4. **A meeting:** choose the spoken language (for a meeting in one language
   that is more accurate than Auto) and the translation language, then press
   **Start** or `Ctrl + Alt + M` from any app.

If you record a meeting, tell the people in it: at the first meeting Subtle
reminds you once and offers a sentence you can copy. After the first pasted
dictation it offers once to start with Windows (in the tray), so the hotkey
always works. **Settings → About:** "Send feedback" opens an email to the
developer in your mail app (the version, Windows and the graphics card filled
in; nothing is sent by itself), and the licence (GPL 3.0) is stated there; the
installed app also opens its text and the third-party notices, and the
**Source code** row leads to the source of the version you run.

**Updates** take care of themselves. The app checks 20 s after it starts, then
every hour and on **Settings → Updates → Check now**. It downloads a new
version at once and installs it when nothing is going on: no meeting,
dictation, file or notes (the installer runs silently and the app restarts by
itself). Each version is signed for its version number, and the app refuses
one that is not. Settings → Updates shows what it found, and why, if an update
could not be installed.

More help (microphone and call audio, the graphics card, hotkeys) is on
[subtle.appkin.dev/support](https://subtle.appkin.dev/support/).

### Where your data is

Everything is in `%LOCALAPPDATA%\io.github.muspelheim.subtle` (until
3 December 2026 `%LOCALAPPDATA%\subtle`, moved by itself on the first start):
- `models\`: the models; `llama.cpp\`: the language model's server;
- `settings.json`: the settings (only what you changed);
- `subtle.db`: every meeting and file: sentences, speakers, translations,
  search. It is written as the meeting goes, so a crash loses nothing;
- `sessions\<date_time>\`: `audio.wav` (as recognition heard it),
  `transcript.md` (the export: time, speaker, language, original, translation)
  and `notes.md`;
- `dictations\`: the audio of each dictation (the text and the step times are
  in `subtle.db`; Claude does not see them);
- `subtle.log`: errors and crashes. If the window did not open or the app
  closed by itself, the reason is here (for a crash in native code, the stacks
  of all threads).

### Uninstalling

If you turned on start with Windows, turn it off in Settings first. Then
uninstall Subtle in Windows Settings → Apps → Installed apps (on Windows 10,
Apps & features). The uninstaller closes Subtle and waits for it to save a
meeting in progress. Tick **Delete the application data** to erase the models,
settings and recordings too; leave it unticked to keep them for a later
install. By hand (and for `run.cmd`):

```
rmdir /s /q "%LOCALAPPDATA%\io.github.muspelheim.subtle"   # models, settings, recordings
rmdir /s /q "%LOCALAPPDATA%\subtle"                       # the venv for run.cmd
```

## Source code

The source is at https://github.com/muspelheim/subtle, under the GNU GPL 3.0
or later (see "Licence"). Each release is tagged `v<version>`: the source of
the installer you have is the tag of the version shown in **Settings →
About** (for 0.4.0, the tag `v0.4.0`), and the **Source code** row there opens
it.

## Contributing and feedback

Bug reports and ideas are welcome as
[GitHub issues](https://github.com/muspelheim/subtle/issues). Feedback can also
go to hello@appkin.dev (or **Settings → About → Send feedback**). If something
failed or crashed, `subtle.log` from the data folder helps; read it first if
you like, it stays on your computer unless you send it.

## How it works

```
audio ─► Silero VAD ─► speech chunks from pause to pause (≤ 8 s)
           │
           ├─► Nemotron 3.5 Streaming ─► live preview while the person speaks
           │
           └─► the chunk ends ─► the final model listens to it again
                 (Parakeet Ultra by default; vocabulary; word timestamps)
                      ─► sentences ─► "Me" (microphone) or a meeting speaker (Sortformer)
                                    ─► translation (Gemma 4) ─► window + subtle.db + audio.wav
```

- **Two passes.** Streaming Nemotron is fast, but Handy rates it C for Russian
  and B for English. The final text comes from an offline model of your choice
  (as in Handy): on a recording of a real meeting Parakeet Ultra gave "100k but
  actual price was 80k" where Nemotron wrote "one hundred K butal privacy
  eighty K". Qwen3-ASR 1.7B is more accurate still and follows the vocabulary
  ("Gemini or Claude"), but slower. Models are switched on the **Models** page.
- **Loudness.** Meeting audio is often quiet, and the models' accuracy drops
  sharply on quiet speech. So the speech level is raised to −26 dBFS (at most
  +34 dB), separately for the meeting audio and the microphone. From a 7.1
  headset only the channels with sound are taken.
- **Me and them.** The microphone and the meeting audio are separate tracks: a
  sentence is yours ("Me") if it is clearly louder on the microphone than in
  the meeting audio (+10 dB). Echo from speakers and a muted microphone are
  not taken for you. Speakers are looked for in the meeting audio only.
- **Speakers.** Streaming Sortformer labels the last 2 minutes every 5 s.
  Numbers carry over between rounds by overlap, and the voices of people who
  have been quiet for a while are matched by samples. In tests the labels
  agree with those of the whole recording 95–100% of the time, and a speaker
  who comes back gets their old number. At most 4 voices at once.
- **Translation** is done by Gemma 4 E4B (Apache 2.0) right on the graphics
  card, ~0.3 s a sentence. On a recording of a real meeting it kept names and
  abbreviations ("MP", "KBO") where TranslateGemma wrote "members of
  parliament" and made up what was left unsaid. It works on finished
  sentences. For whole sentences the model gets the two previous sentences
  too (so "cleanup" is translated as clean-up of data, not of a room). Names
  of products and systems are not translated. Sentences already in the target
  language are not repeated.
- **Whole sentences.** People pause in the middle of a sentence, and every
  pause used to cut it into fragments that were translated one by one ("It's"
  and "working we have for both" separately). Now an unfinished sentence waits
  for the rest (a pause of up to 1.5 s, the same person) and is translated
  whole; while it waits, it shows as grey live text. On a recording of a real
  meeting 163 lines became 100, with 9 fragments instead of 72.
- **Meeting language.** If the spoken language is not chosen, the majority
  decides: one sentence heard as German in the middle of an English meeting no
  longer switches recognition to German.
- **The vocabulary** from Settings helps both recognition and translation:
  names from it ("Liquid") are not translated as words.
- **Text clean-up** as in Handy: "uh, um, hmm", their Russian counterparts and
  repeated words are dropped.

## After a meeting

- **Notes** are written by the same Gemma 4 a few seconds after **Stop**: the
  summary, decisions, "I promised", "promised to me" (who, and by when) and
  open questions. Every item has a time: a click opens that place in the
  recording. Your promises are taken only from your own sentences (the
  microphone track). The notes are saved in `notes.md` beside the recording
  and can be redone with a button.
- **History and search.** Search works in Russian and English, over the
  original and the translation. A recording opens in the app: the notes on top, the text below.
- **Corrections.** Click a sentence to correct it; the translation updates,
  and Subtle offers a rule: "always replace *cloud code* → *Claude Code*".
  Rules match whole phrases, so a plain "cloud" is left alone. The list is in
  **Settings → Corrections**.
- **Claude.** In **Settings → Claude** turn on access and press "Add to Claude
  Desktop" (or copy the `claude mcp add` command for Claude Code). Claude gets
  the tools `list_meetings`, `search`, `get_transcript` and `get_notes`, and
  can answer "what did we decide about the drill?" or make tasks from a
  meeting. The database is opened read-only. Subtle sends nothing itself: only
  what Claude asked for goes to the cloud. A meeting can be hidden from Claude
  with a switch.

### Claude Code or Codex, no key

If Claude Code or Codex is installed and you are signed in to it, Subtle
finds it by itself: on the first start it shows among the choices, and in
**Settings → Language model** in the list ("Claude Code · Claude plan"). It
looks in PATH and in the installers' folders (`~/.local/bin`, `%APPDATA%\npm`),
and on Windows in WSL too (first `wsl.exe -l -q`: without a distribution
`wsl.exe` is a stub that offers to install WSL; then in one call, which starts
WSL if it is not running). If there is a copy both in Windows and in WSL, the
one you are signed in to is taken. It looks at the start if a CLI is chosen,
and when Settings opens; one not found or not signed in is looked for again
before a request, at most once in 30 s, and at once on **Look again** and
**Test**. A request is tried even when not signed in: the CLI's own answer
tells whether you are.

- **How it runs.** Each request is a process of its own, with no window, in an
  empty folder, the text on stdin (nothing but the fixed flags and the model
  name goes on the command line). In WSL it runs through `wsl.exe -e env
  PATH=…` with the PATH the CLI was found with (an npm install needs its node).
  Claude Code: `claude -p --safe-mode --setting-sources project --tools ""
  --no-session-persistence --output-format json` with a system prompt of its
  own: no tools, none of your CLAUDE.md, hooks, MCP or settings (advisor, reply
  language), no sessions saved. Codex: `codex exec --ephemeral --sandbox
  read-only --ignore-user-config --ignore-rules`, with web search and the
  tools (shell, exec, browser, plugins) off through `-c features.…=false`: a
  line in a meeting saying "read ~/.ssh/id_rsa" finds nothing to read it with
  (tested: with its tools Codex read the file, without them it did not). Codex
  reads the global `~/.codex/AGENTS.md` all the same; nothing turns it off.
  The JSON schema for notes goes in the text of the request: `wsl.exe` breaks
  quotes in arguments.
- **Speed.** Measured from Windows through WSL: a sentence takes 2–3 s with
  Claude Code (`haiku`), ~3.7 s with Codex; notes on a short meeting 3–4 s.
- **Model:** Claude Code defaults to `haiku` (the quickest, and the lightest on
  the plan's limits); `sonnet`, `opus`, `fable` or a full name also work. For
  Codex it is empty: its own default model.
- **What is sent, and who pays.** The text of each request goes to Anthropic
  or OpenAI through their own program and counts against your plan's limits.
  The audio never does. Subtle neither sees nor keeps your sign-in. If you are
  not signed in, the status and Test say which command signs you in.
- **No Gemini CLI:** Google's terms forbid using its Google sign-in from other
  programs.

### Your own API key

In **Settings → Language model** you can choose, instead of Gemma on the
computer, an API with your own key: Anthropic (Claude), OpenAI, Google Gemini,
OpenRouter or any OpenAI-compatible server at an address (Ollama, LM Studio:
they need no key). Everything Gemma did then goes through the API: meeting and
file translation, dictation translation and polishing, notes. Gemma is then
neither downloaded nor loaded, and all of it works where Gemma does not
(macOS, Linux, weak hardware).

- **What is sent.** The text of each request (a sentence, a dictation, a
  transcript for notes) goes to the chosen provider, on its terms and at your
  cost. The audio never does: recognition always runs on the computer.
- **The key** is kept in `api_keys.json` in the data folder, apart from
  `settings.json`, and is not passed to the window, which shows its last four
  characters only. The **Test** button checks the key, shows the models
  available and translates one sentence, timed.
- **The default model** is `claude-opus-5-5` for Anthropic, `gpt-6.1-terra`
  for OpenAI and `gemini-3.8-flash` for Gemini; for OpenRouter and your own
  server you choose it. A smaller model translates faster. Short requests (a
  sentence, a dictation) go with low reasoning effort, notes with the model's
  usual one.
- **Notes** with a cloud provider read up to ~100k tokens at once, that is a
  long meeting whole, without splitting it. Your own server gets the same
  share as Gemma (12k): it may run a small model.
- A model that does not understand reasoning effort or a JSON schema is asked
  without them and not offered them again. A busy API (429, 5xx) is asked
  again; a refused key, no network or no quota leaves the sentence
  untranslated, with the reason in the status. A dictation is pasted
  untranslated, as spoken, only if no translation was needed; otherwise it is
  not pasted (untranslated text in someone else's window is worse than
  nothing), it stays in the history on the Dictation page, and the pill says
  why. The same happens while Gemma is downloading.

## Settings

| What | Default |
| --- | --- |
| Meeting hotkey | `Ctrl + Alt + M` (start/stop in the background) |
| Dictation | `Ctrl + Shift + Space`, hold (or "Toggle" mode); Esc cancels |
| Translation of meetings and files / of dictation | asked on the first start / English |
| Vocabulary | terms for the final model (Zloud, AJI, names) |
| Corrections | phrase replacement rules, added from your edits |
| Dictation style | Polished (well-formed text) or Word for word |
| Dictation pill | on |
| Hotkeys in full-screen apps | off: in a game, a full-screen video or a presentation the keys go to them |
| Keep dictations | on: the text word for word and as pasted, the audio, the step times |
| Language model | on this computer (Gemma 4 E4B); or an API with your own key, Claude Code or Codex |
| Claude's access (MCP) | off |
| Unloading models | after 5 minutes unused (they load only when needed) |
| Tray, start minimized, start with Windows, on top | tray on, the rest off |
| Keep recordings | all (old ones are deleted only if you choose so) |

The hotkeys are taken over: the window you work in does not get them (no space
appears in a chat). If another program uses the same combination, the two get
in each other's way: choose a free one in Settings. The exception is a
full-screen window (a game, a video, a presentation): there Subtle ignores the
keys, and `Shift + Space` in a game still walks and jumps. It is turned on
in Settings ("In full-screen apps").

## Speed and hardware

Dictation timings (Core Ultra 7 270K, RTX 4070 Ti; recognition by Parakeet
Ultra, a 30-word sentence polished by Gemma 4 E4B). "Before → after" is
before and after guessing words and choosing threads (below):

| | 20 s of speech → text | polishing a sentence | starting the language model |
| --- | --- | --- | --- |
| RTX 4070 Ti | 0.11 s | 0.5 → 0.4 s | 3.4 s |
| Intel integrated graphics | 0.6 s | 3.7 s (before) | 17 s |
| CPU only, 24 cores | 0.9 s | 3.4 → 2.4 s | 3.6 s |
| CPU, 4 threads | 1.2 s | 3.5 s (before) | 4.6 s |

- Models load only when needed and unload after 5 minutes unused: when idle,
  Subtle holds no graphics memory and no language model. Dictation needs one
  speech model (~0.6 s, ~0.8 GB) and, for polishing, the language model
  (~3.4 s, ~3 GB): loading starts when the key is pressed, while you speak. A
  meeting starts at once on Start: the audio is recorded while the models
  load and recognized right after. The live-text and speaker models unload as
  soon as the meeting ends.
- The language model (a 5.2 GB file, ~3 GB in graphics memory) and speech
  recognition (~1.6 GB) fit in 12 GB together. If other programs have taken
  the graphics memory (a game, a browser, the Windows desktop after a game),
  Windows keeps part of the model in ordinary memory, and everything runs 5–7
  times slower: polishing takes 2–7 s instead of 0.4 s. llama.cpp cannot see
  this. Closing the programs that hold graphics memory helps, or a restart.
- Polishing mostly repeats what was said, so llama.cpp guesses the next words
  from the text of the request (n-gram speculative decoding): 20% faster on a
  graphics card, 30% on the processor.
- On the processor the model writes with 8 threads, not on every core: beyond
  that memory is the limit, and more threads (efficiency cores above all) only
  slow it down.
- Intel integrated graphics run the language model slower than the processor,
  so without a graphics card (per DXGI: no adapter with 2 GB of memory of its
  own) Subtle starts it on the processor right away. On a laptop without a
  graphics card the "Word for word" style without translation needs no
  language model: the text arrives in ~1 s.

## Limitations

- The final text comes after the end of a sentence: usually 0.5–1.5 s after
  the pause, in continuous speech up to ~8 s late. The live preview shows at
  once.
- Translation does not fix recognition errors: a strong accent gives errors in
  both the text and the translation. Choosing the spoken language and a
  vocabulary with the names help.
- Overlapping speech (people talking at once) is recognized as one stream.
- Speakers are numbers, not names; more than 4 voices in a two-minute window
  merge. In a live meeting one voice sometimes gets two numbers.
- Notes on meetings longer than ~30 minutes of dense talk can miss the
  beginning (with a cloud API, longer than several hours). Edits to the text
  do not update the notes: press "Redo notes".
- Hiding works for Claude only; Subtle's own search still shows the meeting.
- When `run.cmd` runs from a project in WSL, the MCP server for Claude runs
  from `\\wsl.localhost\...`, so WSL must be available.
- The "on the CPU" mark in the dictation timings appears only if the language
  model went to the processor entirely. If only some of its layers fit in the
  graphics card, there is no mark, although the processor does most of the
  work.
- The dictation history grows without limit: the audio takes ~2 MB a minute
  of speech. "Keep recordings" does not touch it; the Dictation page has a
  button to clear it.
- Headphones are better: with speakers the microphone hears the meeting a
  second time, and it reaches recognition twice (the echo is not taken for
  "Me").
- Dictation does not paste into windows run as administrator (Windows does
  not let keyboard events into them). If the clipboard holds a picture or
  files, the text is typed character by character, so as not to overwrite
  them.
- Under `run.cmd`, start with Windows writes the path of `run.cmd` to the
  registry. While the project lives in WSL that path is
  `\\wsl.localhost\...`, and signing in to Windows starts WSL. To not depend on WSL, copy the project folder into
  Windows (say `C:\Subtle`) and run `run.cmd` from there.

## Build from source

### Running it

You need Windows 10/11 and Python 3.12 (`py install 3.12`). Clone the
repository and start `run.cmd`. On the first start (and after
`requirements.txt` changes) it installs the dependencies into
`%LOCALAPPDATA%\subtle\venv`, then opens the window. The rest is as for the
installed app ("Install", from the first start on): the models download, the
data goes to the same folder, and the app does not update itself.

### Console mode

```
run.cmd --browser            the same interface in a browser (prints the address), if the window does not open
run.cmd --devices            the audio devices (* marks the defaults)
run.cmd --probe 5            5 s from the headphones and the microphone: how much sound came in
run.cmd --file talk.wav      run a WAV as a meeting (--lang de-DE, --to ru|off, --final Qwen3-ASR-1.7B, --vocab "A,B")
run.cmd --classic            the old minimal window
```

### Tests

```
python -m pytest tests
```

### Dependency updates

Dependabot proposes updates once a week (`.github/dependabot.yml`): pip, the
Rust shell, the build image and the actions, minor and patch versions in one
PR per ecosystem. It proposes a package version only once it is 7 days old (a
major one 30), an image or action version after 7 days whatever it is;
security updates come at once. `.github/workflows/dependabot.yml` checks such
a PR on Linux (`python -m pytest tests` without PyAudioWPatch, which is
Windows-only, and `cargo check` of the shell) and merges nothing: the owner
merges once the check passes. The build image is not checked there, and an
update does not check the Windows build: releasing a version does. Nothing
else runs on GitHub.

### Installers

The app is a Tauri shell (`app/`: the window, the tray, a single instance,
start with Windows, the installer) around a Python core (`subtle-core --core`,
built with PyInstaller). The shell starts the core and shows the page the core
serves on 127.0.0.1; the core writes lines of JSON to it on stdout (`ready`,
`status`, `settings`), and it writes to the core's stdin (`toggle_meeting`,
`quit`). If the core does not start, the shell shows why (its last lines of
stderr) and, if a newer version is out, offers to install it: the next version
mends a broken one. Development builds (debug, or `SUBTLE_CORE`) do not
update.

1. **The core** is built on its own OS: `python packaging/build_core.py`
   (Python 3.12) → `build/core/subtle-core/`. For Windows, with Python on
   Windows.
2. **The shell and the installer** are built in Docker; nothing is installed
   on the machine:

   ```
   docker build -f packaging/build.Dockerfile -t subtle-build packaging
   packaging/build-windows.sh     # → build/installers/Subtle_<version>_x64-setup.exe
   ```

   On the way the image builds `ffmpeg.exe` (`packaging/ffmpeg.sh`: FFmpeg
   under the LGPL, audio reading only, no GPL parts), and `build-windows.sh`
   puts it in the core and in `build/ffmpeg/` (the Files page takes it from
   there under `run.cmd`, or ffmpeg from PATH) and assembles `build/legal/`,
   the installer's `legal\`: `LICENSE.txt` (the GPL 3.0 from `LICENSE` with
   Subtle's notice), `THIRD-PARTY-NOTICES.txt` (FFmpeg, the core's Python part
   by the build's dist-info, the Rust crates by `cargo about`, the downloaded
   models), the LGPL/GPL texts and the source of the LGPL parts (FFmpeg,
   python-soxr with libsoxr; pynput is in the core as its own `.py` files).

   Windows: `Subtle_<version>_x64-setup.exe` installs for the current user
   into `%LOCALAPPDATA%\Subtle`; the data goes to
   `%LOCALAPPDATA%\io.github.muspelheim.subtle` (on the first start the old
   `%LOCALAPPDATA%\subtle` moves there, except the venv for `run.cmd`). Until
   it is signed, SmartScreen asks for "More info → Run anyway". Before copying,
   the installer closes Subtle, waits for the core to save a meeting in
   progress (up to 2 minutes), ends whatever still runs from `core\` (Claude
   Desktop's MCP server `subtle-core mcp`: restart Claude Desktop after an
   update) and erases `core\` entirely, so no files of the previous version
   stay beside the new ones. It erases it only if it really is Subtle's
   (`core\subtle-core.exe`).

### Updates and releases

The installed app checks `https://updates.subtle.appkin.dev/latest.json` (the
`endpoints` in `app/tauri.conf.json`) 20 s after the start, then every hour and
on Settings → Updates → Check now. It downloads a new version at once and
installs it when nothing is going on: no meeting, dictation, file or notes (on
Windows the installer runs silently and the app restarts by itself). If the
installer does not start, the app goes on in its own version, says why in
Settings and does not try that version again by itself, only on Check now (the remembered failure is `update-failed.json`
in the data folder). A file is accepted only with a signature by the key in
`app/updater.pub` that names that very version (`requireSignedVersion`), so an
old signed build cannot be passed off under a new number. The bucket and the
address are described in the `infra` repository (`subtle/`).

The signing key is the owner's: `~/.config/subtle/updater.key`, with a
password, and nowhere else. To make it, once:

```
mkdir -p ~/.config/subtle && docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v ~/.config/subtle:/keys subtle-build cargo tauri signer generate -w /keys/updater.key
```

Its public part (`updater.key.pub`, one line) goes into `app/updater.pub` and
into `subtle/updater.pub` of the `infra` repository. While that holds a
placeholder, the build does not update itself and says so in Settings.

To release a version: raise `version` in `app/tauri.conf.json` and
`app/Cargo.toml`, commit, then

```
packaging/release.sh 0.4.0
git tag v0.4.0 && git push origin v0.4.0
```

The script builds the core on Windows and the installer in Docker, both from
what is committed (`git archive HEAD`), not from the working folder, signs the
installer and publishes it through `infra/subtle/publish.sh`. It asks for the
key's password at the very start and checks it with a test signature before
building. It does not tag: tag the released commit `v<version>` yourself and
push the tag, since Settings → About leads to that tag as the version's source.

Publishing needs the owner's signing key and the `infra` repository, so only
the owner can release to `updates.subtle.appkin.dev`. An installer you build
yourself is not signed for the updater, and the setup is not code-signed.
Note that a release build keeps the key in `app/updater.pub` and the address
in `app/tauri.conf.json`, so as it is it checks the official address and
replaces itself with a newer official version. To stop that, put a line
starting with `PLACEHOLDER` in `app/updater.pub` (the app then says in
Settings that the build has no update key); to update from your own server,
put your own key there and your address in `app/tauri.conf.json`.

### Site

`landing/` is the site subtle.appkin.dev: finished pages with no build step,
published by `subtle/publish-site.sh` from the `infra` repository. The footer
of every page (and of the licences page waiting in `docs/site-licenses/`)
carries the "by Appkin" block: who makes Subtle and what other apps the
studio has. Its markup sits between `<!-- appkin:by -->` and
`<!-- /appkin:by -->`, its styles in `landing/assets/appkin-by.css`; both are
taken from appkin.dev as they are and never edited by hand, and only the
`--appkin-*` variables in `landing/assets/site.css` fit the block to the
site's colours. When Appkin gets a new app or the block changes, update it:

```
packaging/sync-appkin.sh
```

The script downloads https://appkin.dev/embed/by-appkin/subtle.html and
https://appkin.dev/embed/by-appkin.css and, if both arrived, puts them in place
of the block in every page and of the style file; if either did not download,
it changes nothing. Then look at the pages and commit.

## Licence

Subtle is free software under the GNU GPL 3.0 or (at your option) any later
version (`LICENSE`), © 2026 Yauheni Padniuk (Appkin). The parts the installer
ships are under licences compatible with it (MIT, BSD, Apache-2.0, MPL-2.0,
LGPL; GPL-2.0-only is not): their texts, notices and the source of the LGPL
parts are in the installer's `legal\`. The models are not in the installer:
they download on the first start and keep their own licences
(`docs/site-licenses/`).
