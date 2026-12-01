<p align="center">
  <img src="desktop/build/logo.svg" width="220" alt="Quique, the lesser grison that gives the app its name">
</p>

<h1 align="center">Quique</h1>

<p align="center">Local meeting assistant and audio/video transcriptor by <a href="https://github.com/Meiklabs">Meik Labs</a>.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6F3000" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20(preview)-6F3000" alt="Windows and macOS (preview)">
</p>

Quique records your meetings, transcribes them **on your own machine** with
Whisper, tells the voices apart, and (optionally) turns the transcript into a
summary with decisions and action items. Audio never leaves your computer; only
the transcript text is sent to an LLM provider, and only if you ask for a summary.

## Why "Quique"?

The **quique** (*Galictis cuja*, lesser grison) is a small mustelid native to
South America and a familiar animal in the Chilean countryside, from the Atacama
to Patagonia. It has a long, slim body with short legs, a grizzled grey back and a
black face and belly separated by a pale band across the forehead. Quiques are
active by day, quick and tireless, and hunt rodents and rabbits in burrows and
stone walls, which is why they were sometimes kept on farms to keep pests away.

They are also famously fierce for their size: in Chile, someone who loses their
temper is said to get *"enojado como quique"* (as angry as a quique). We liked the
idea of a small, alert, persistent animal that listens closely and never lets
anything slip past it. That is what this app is meant to do in your meetings.

## Project status

Quique is an early public release (`0.1.0`). It works end to end on Windows:
capture, library, transcription, speaker naming, glossaries, search and Google
Calendar. Known limitations:

- **macOS** builds open, but they do not yet bundle the engine or record audio.
- **Google Calendar** requires you to create your own OAuth client (see
  *Google Calendar* below); there is no shared, verified Meik Labs client yet.
- The UI is in Spanish. Summaries default to Spanish unless the meeting is in
  another language.

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and,
for vulnerabilities, [SECURITY.md](SECURITY.md).

This repository contains two related workflows:

- `transcriptor.py`: the original file-based audio/video transcription CLI.
- `main.py`: an interactive local meeting assistant for recording, transcribing, and optionally summarizing Microsoft Teams meetings on Windows.

## Brand

The product is **Quique** (Meik Labs). The artwork is a quique in the
brand brown `#6F3000`; every icon in the repository comes from that one file.

| File | Role |
|---|---|
| `quique-logo.svg` | Master artwork, 2048×2048, transparent background. Edit only this. |
| `desktop/build/icon.svg` | App icon: rounded tile with the cropped head. Generated. |
| `desktop/build/icon.ico` | Windows icon, 16/24/32/48/64/128/256. Generated. |
| `desktop/build/icon.png` | 1024 px PNG for tooling that cannot read ICO. Generated. |
| `desktop/build/icons/*.png` | 16 to 1024 px set. Generated. |
| `desktop/build/logo.svg` | Full illustration, no tile, for the About window and docs. Generated. |
| `desktop/src/renderer/public/logo.svg` | Same illustration for the app shell. Generated. |
| `desktop/src/renderer/public/favicon.png` | 32 px favicon. Generated. |

Generated files are committed so a fresh clone builds without running Node, but
they are never edited by hand. After changing `quique-logo.svg`, regenerate them:

```bash
pnpm --dir desktop install
pnpm --dir desktop icons
```

`pnpm --dir desktop icons:check` fails when a committed asset no longer matches
the master artwork, so CI can catch a logo change that was not re-exported.

The app icon is the head cropped from the same drawing, not a separate design:
the full illustration loses all detail below 48 px, while the white crown, black
mask and brown plate still read at 16 px on both light and dark taskbars. The
crop is a `viewBox` change on the original paths, and the art is drawn past the
tile so the straight cut of the crop never shows inside the rounded square.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--accent` | `#6F3000` | `#C4956F` | Text, icons and actions on the app background |
| `--primary` / `--primary-ink` | `#6F3000` / `#FFFFFF` | `#C4956F` / `#1B1B1D` | Filled buttons |
| `--primary-hover` | `#662C00` | `#D2A581` | Button hover |
| `--accent-soft` | `#F1EAE6` | `#2E231C` | Selection, chips, subtle highlights |
| `--danger` | `#B63C4D` | `#F098A5` | Destructive actions and errors |

`#6F3000` reaches 10.01:1 on white and 9.26:1 on the `#F6F6F6` card surface, so
it is safe for body text. On the `#1B1B1D` dark surface it only reaches 1.72:1,
which is why the dark theme uses `#C4956F` (6.45:1) instead of the raw brand
brown.

## Desktop app (Electron, in progress)

`desktop/` holds the Electron front end, built as Quique. All five screens are
live: **Captura** picks the two audio sources the engine reports, shows the live
meters and options, records, and ends with the transcript, report and analysis;
**Reuniones** is the library, where each meeting opens with its audio player, its
Markdown documents in tabs, and the actions that change the folder, including
**Nombrar**, which gives each voice of the transcript a name ("Camila" instead of
"Participante 1") and rewrites the transcripts with it, and
**Eliminar**, which asks for confirmation before deleting the folder and everything
in it;
**Transcribir** takes a loose audio or video file to `txt`, `srt`, `vtt` or
`json`; **Glosario** edits the terms that bias the transcription, adding each new
term at the top of the list and filtering by term or variant while typing; and **Ajustes**
edits the configuration in place, with the API keys sealed by the OS keyring. The
first launch opens a three-step welcome instead: what the engine found on this
machine, which provider writes the summary and its key, and a summary of the
result. The Tkinter window below still exists and still works.

To run the desktop app from the repository root, keep this command running in a
terminal while you use the app:

```bash
pnpm --dir desktop dev
```

```bash
pnpm --dir desktop install
pnpm --dir desktop build      # out/main, out/preload, out/renderer
pnpm --dir desktop test       # vitest: framing, interpreter lookup, protocol, tokens, levels, meetings, settings store
pnpm --dir desktop e2e        # Playwright against the fake engine
pnpm --dir desktop dist       # NSIS installer in desktop/dist
pnpm --dir desktop dist:dir   # unpacked folder, no installer
```

The installer ships Electron and the Python engine — but not torch. The app runs
`meik_daemon.py` with the interpreter you point it at with `MEIK_PYTHON`, or with
the `.venv` inside the project:

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If the engine cannot start, the window says exactly that, with copy buttons, the
project and log paths, and a retry. `MEIK_PYTHON` points at a different
interpreter, `MEIK_ROOT` at another project root, and `MEIK_FAKE=1` runs the
whole app against synthetic audio and transcripts. `MEIK_PAGE=dev` opens the
component page directly, which is where the design system can be checked in both
themes; `?dev=1` does the same from a reload.

### Installers

| Platform | Command | Output |
|---|---|---|
| Windows | `pnpm --dir desktop dist:win` | `desktop/dist/Quique-0.1.0-setup.exe` (NSIS x64) |
| macOS | `pnpm --dir desktop dist:mac` | `Quique-0.1.0-arm64.dmg`, `Quique-0.1.0-x64.dmg` and the two `.zip` equivalents |
| Either | `pnpm --dir desktop dist` | The same, for the host platform |

The macOS targets can only be built **on macOS** — electron-builder refuses the
cross-build, and the `.dmg` needs `hdiutil`. On Windows the command stops with
"Build for macOS is supported only on macOS". The `Desktop` workflow in GitHub
Actions builds both: *Actions → Desktop → Run workflow* leaves the Windows
installer and the macOS disk images as artifacts.

Neither build is signed: there is no certificate in this project. Windows'
SmartScreen warns once, and macOS blocks the app until you right-click → **Open**,
or run `xattr -dr com.apple.quarantine /Applications/Quique.app`.

One caveat that matters on a Mac: **recording a meeting requires Windows**, because
the meeting audio is captured with WASAPI loopback. The macOS build runs, and
transcribing files, the meetings library, the glossary and the settings all work
there; the capture screen says so instead of listing audio sources that cannot be
recorded.

While a meeting records, minimising the window brings up a 320×116 pill in the
bottom-right corner of the work area: elapsed time, one bar per channel and a
"Volver" button back to the window. It never takes focus, so the app being used
in the background keeps it, and it disappears when the capture stops or the
window is restored. If the engine asks "does the meeting continue?" while the
window is minimised, the pill offers the same two answers.

The meeting audio never reaches the renderer as a filesystem path: it is served
by the main process on a scheme of its own, `meik-audio://audio/<meeting>/<file>`,
which answers `Range` requests — that is what makes seeking work inside a 23 MB
MP3 — and refuses anything outside the output root. Ctrl+K searches the library
by title and date as you type, and asks the engine for matches inside the
transcripts. Ctrl+F jumps to the library filter from any section, Ctrl+, opens
Settings and Ctrl+Shift+S collapses the rail.

Two workflows guard the two halves: `ci.yml` runs ruff, mypy and the Python
suite; `desktop.yml` runs the icon check, `tsc`, vitest and the build on every
change under `desktop/`, `core/` or `meik_daemon.py`, with the Playwright suite
in a manual job because it needs a virtual environment with torch.

### Design system

Tokens live in `desktop/src/renderer/src/styles/tokens.css`. Every colour is
declared once with `light-dark(<light>, <dark>)`, so the two palettes cannot
drift and the OS preference needs no duplicated block; setting
`data-theme="light"` or `"dark"` on `<html>` forces one of them.

`desktop/test/tokens.test.ts` reads that file and fails if any pair drops below
its threshold: 4.5:1 for text on every surface, 3:1 for a control boundary, and
"visible but subtle" for hairlines. It is how the `#6F3000` → `#C4956F` change in
the dark theme stays justified instead of becoming folklore.

Components (`desktop/src/renderer/src/components/`): `Button`/`IconButton`,
`Card`, `EmptyState`, `Skeleton`, `DescriptionRow`, `StatusPill`, `Toast`,
`Select`, `TextInput`, `Switch`, `Tabs`, `Dialog`, `ConfirmDialog`,
`SearchDialog`, `Meter`, `Markdown`, `AudioPlayer`, `Sidebar`, `Toolbar`, `Shell`
and the icon set. Dialogs are native `<dialog>` elements, which brings the focus
trap, Escape and the top layer without a library; tabs use the WAI-ARIA
roving-tabindex pattern, and an inactive panel stays mounted but hidden so
switching back to a long transcript does not parse it again. The meters scale on
decibels, not on linear amplitude, and take their "silent" and "very quiet"
thresholds from the engine's `settings.levels`, so a bar never disagrees with a
warning. `Markdown` maps every element to the tokens instead of using a
typography plugin, which keeps the palette the single source of colour.

The glossary screen writes the real glossary file, so `WHISPER_GLOSSARY_PATH`
exists as an override and the e2e points it at a temporary copy.

The settings screen writes what it edits to `settings.json` in the profile, not to
`.env`: a packaged app lives in a read-only install directory, and the engine
reads its environment before the dotenv, so the injected value wins. Every value
the form saves reaches the engine as an environment variable when it restarts,
and the fields nobody touched keep coming from `.env`. The list of writable
fields is a whitelist shared by both sides (`shared/config.ts`) — a compromised
renderer cannot set `PATH`. API keys take a different route: they are sealed with
`safeStorage` (DPAPI on Windows, the Keychain on a Mac), stored in
`secrets.json`, never returned to the window — only their last four characters
are — and injected as the variables the summarizer already reads.

The OpenRouter model is a text field with the published catalog behind it: the
main process fetches `openrouter.ai/api/v1/models` (not the engine, whose JSON-line
loop also owns the microphones), keeps it 24 hours in the profile, and falls back
to the cached list when the network is gone. The field shows the price per million
tokens and the context window of whatever is selected, and it still accepts an
identifier the catalog does not know — models launch daily. The e2e passes
`MEIK_MODELS_FILE` so no test depends on the network.

The welcome lives in `onboarding.json` in the profile, not in the settings: it is
not a preference the user edits, and it has to survive a configuration that a test
or an old build rewrote. Its first step asks the engine for `settings.get` — the
welcome is the only screen on a fresh profile, so nobody else would — and that is
why a missing FFmpeg shows there and not four screens later. The last step
restarts the engine before handing over the app, because the provider chosen in
the middle step only counts once the process has read its environment. The e2e
launcher marks the welcome as seen by default and opts out with `firstRun`, so
every other test runs as a returning user.

### Integraciones

A section of its own, above Ajustes: one card per service, all the same size —
the name is cut to one line and the summary to two, with an ellipsis. The logo is
in its brand colour only while the integration is **connected**; otherwise it is
grey. A card that can be set up (Google Calendar, Supabase) opens its page; the
rest say *Próximamente* on the card and in a tooltip, and do nothing when clicked.
The catalog is `desktop/src/renderer/src/lib/integrations.ts`.

The logos are the official marks from [Simple Icons](https://simpleicons.org)
(CC0), generated into `lib/brandMarks.ts`; Outlook, Teams and Slack come from
release 9.21.0 because later releases dropped them at their owners' request. They
are trademarks of their owners, shown only to name the service a card connects
to.

**Supabase** writes every finished meeting to the client's
`consultoria_reuniones`. Its page edits the URL, client, type, source and the name
that replaces «Yo»; the service role key is sealed like the API keys. Saving
restarts the engine, which reads them as `SUPABASE_*` variables. The e2e launcher
empties those variables and the engine never uploads a `--fake` capture, so no
test can write to a real registry configured in `.env`.

### Google Calendar

Read only (`calendar.events.readonly`). With the calendar connected:

- **Captura** lists the next twelve hours under *Próximas reuniones*. The event
  that is on (or starts within 15 minutes) names the recording: the start button
  says «Se titulará …» and *No vincular* opts out. *Grabar esta* records any of
  them under its name.
- When an event **with a Meet, Teams or Zoom link** starts, the app either asks
  (a banner, plus an OS notification when the window is not in view), starts
  recording by itself with the sources chosen in Captura, or does nothing — the
  choice is on its integration page.
- **Reuniones** gains *Titular con el calendario*: one read of the period the
  library covers, and each meeting without an event is linked to the one it was
  recorded in (closest start wins). The detail shows the event and *Desvincular*.

The title order is: a name written by hand, then the calendar event, then the
model's proposal, then the first sentence of the transcript. A meeting named by
its event does not spend a provider call on a title.

OAuth runs in the main process (`desktop/src/main/calendar.ts`), not in the
engine: the system browser opens Google's consent page and returns to a one-shot
server on `127.0.0.1` with PKCE. The refresh token and the client secret are
sealed with `safeStorage` in `calendar.json` in the profile; the window never sees
a token. The engine only stores the event a meeting belongs to, in its
`meeting.json`.

**Creating the OAuth client** (once, in the Google account that owns the app):

1. [Google Cloud console](https://console.cloud.google.com/) → create or pick a project.
2. *APIs & Services → Library* → enable **Google Calendar API**.
3. *APIs & Services → OAuth consent screen* (Google Auth Platform) → *External*,
   app name **Quique**, support e-mail; under *Data access* add the scope
   `.../auth/calendar.events.readonly`; under *Audience* add your own address as a
   test user while the app is in *Testing*.
4. *Clients → Create client* → type **Desktop app** → copy the **Client ID** and
   the **Client secret**.
5. Quique → Integraciones → Google Calendar → paste both → *Usar estas credenciales* →
   *Conectar con Google*.

In *Testing*, only the listed test users can connect and Google expires the
refresh token after seven days. Publishing the consent screen *In production*
removes the expiry; `calendar.events.readonly` is a sensitive scope, so until the
app is verified Google shows an "unverified app" warning and caps it at 100
users — a public release needs the verification. `MEIK_GOOGLE_CLIENT_ID` and
`MEIK_GOOGLE_CLIENT_SECRET` ship a default client with a build; what the user
pastes wins. The e2e points `MEIK_CALENDAR_FILE` at a Google events payload, which
the app reads as a connected calendar with no network.

## Meeting Assistant

The meeting assistant records Windows system audio through an available loopback/stereo-mix capture device and records your microphone as a second stream. When stopped, it mixes both sources into a 16 kHz mono WAV file, transcribes it locally with `faster-whisper`, and can optionally generate a Markdown report through OpenRouter. Only after transcription and report generation finish, the app converts every WAV in the meeting folder to MP3 for storage. It validates each MP3 before removing its WAV source; if conversion or validation fails, the WAV is kept and the app reports a warning.

### Desktop control panel

Run the meeting assistant with a desktop window:

```bash
python main.py --gui
```

The window lets you choose the WASAPI output and microphone, start and stop recording, and monitor each source's live audio level and meeting duration. It reports when a source is silent or unusually quiet. The interface uses a light palette and Segoe UI. When minimized during a recording, a small status window shows the elapsed time and can restore the main window. Transcription and the optional summary/analysis start after recording stops; transcription is not live. The summary checkbox is enabled by default and uses the provider configured in `.env`. Next to it, **Guardar transcripción mejorada** runs an extra cleanup pass and saves `transcript_cleaned.md`, the glossary-corrected copy of the raw transcript that also feeds the report and analysis; it is hidden for providers without a cleanup pass (Google).

A capture left running after the meeting ends keeps writing digital silence, so
the window also watches for it: once no source has carried audio for the
configured limit, it shows a countdown in the window and in the minimized status
window, then stops the recording and processes it like a manual stop. The
**Detener la grabacion tras 10 min sin audio** checkbox turns the automatic stop
off while recording, and `MEIK_SILENCE_AUTOSTOP_MINUTES` (`0` disables it) sets
the limit. A recording that never captured audio is never stopped automatically,
so starting early and waiting for the meeting is safe; audio counts only when a
block is louder than the room-tone floor used for the silent-channel warning.

Because the auto-stop is meant for a meeting that ended, and not for a long
pause, the window also asks **¿Continúa la reunión?** once it has gone two
minutes without human voice: answering **Sí** keeps recording and asks again only
after another two minutes of voice silence, while **Detener y procesar** closes
the recording. Voice means energy inside the 200-3400 Hz speech band, so room
tone, fan noise, and keyboard clicks do not count. The prompt repeats only while
the voice silence lasts, and the checkbox **Preguntar si la reunion continua tras 2
min sin voz** turns it off.

The same watchdog guards the session limits: it warns when free disk space drops
below `MEIK_MIN_FREE_DISK_GB`, stops before the volume fills up
(`MEIK_CRITICAL_FREE_DISK_GB`), and warns one hour before the
`MEIK_MAX_RECORDING_HOURS` cap before stopping at it. Every threshold lives in
`.env`, so the policy can change without touching the window.

Warnings are written to `logs/transcriptor.log` next to the app (rotating, three
files of 2 MB; `MEIK_LOG_DIR` moves it, and `%LOCALAPPDATA%\MeikLabs\Transcriptor\logs`
is used when the project folder is read-only). This matters because the desktop
shortcut runs `pythonw.exe`, where `stderr` does not exist: without the file, a
dead capture channel left no trace at all. Uncaught errors from the main thread
and from worker threads are logged there too.

WASAPI loopback only delivers audio while the captured output is rendering it. If
the meeting moves to another output device, or the app stops playing it, the
capture thread parks in its read call and the system track silently freezes while
the microphone keeps recording. Recorded sessions on this machine lost their
system track after 24 and 78 minutes and one never received a single packet, so
the app now reports it live once the system channel has gone
`MEIK_LOOPBACK_STALL_SECONDS` without delivering data, and **reopens the loopback
stream** on the same endpoint so capture resumes instead of staying dead (up to
ten attempts, one second apart). The final capture report names the minute where
the audio stopped and how many times the stream had to be reopened, so the gaps
are visible in the meeting record.

An endpoint can also deliver data that carries no voice at all: one recorded
meeting captured 24 minutes of digital silence plus a handful of one-second beeps
because the meeting was playing on a different output. The system track looked
alive, the transcript came out with only the local microphone, and the missing
participant went unnoticed. The window now warns **SIN VOZ DE REUNION** after
`MEIK_SYSTEM_VOICE_NOTICE_SECONDS` (90 s) when the meeting channel delivers data
but no speech-band voice while the microphone does carry voice. Before a meeting,
check that both meters move: the meeting-audio meter must react when somebody
else talks.

WASAPI device indexes can change when audio devices connect or disconnect. At
recording start, the app resolves the selected output again by its full name
using the same audio engine that opens the stream. If that output has disappeared
or cannot be identified uniquely, recording fails explicitly instead of switching
to another output. Click **Actualizar dispositivos**, select the output used by
Teams and your microphone, then retry.

If an audio device disconnects or a stream fails during shutdown, the app attempts
to close every capture source and finalize both raw WAV files before reporting
the error or attempting MP3 optimization. Captured audio may be incomplete; a
failed capture is not presented as a completed meeting. A loopback read failure
is logged and reported when recording stops. No missing audio is reconstructed.

The **Reuniones** tab lists completed meetings and saved recordings awaiting
transcription, with their title, date, and recorded audio duration. Pendingrecordings show **Pendiente** in the transcription column and use the folder name
until a transcript or manual title exists. Without mixed audio, duration is the
longest available source track, not a guarantee that every source was captured
for that long. Select a meeting and choose **Cambiar nombre** to set a manual
title; the override is saved in `meeting_title.txt` inside that meeting's output
folder and remains after restarting the app. Otherwise, titles are taken from
the transcript locally, without another AI request. Select a meeting to preview
its `transcript_raw.md` file and copy its contents; use **Abrir archivo MD** to open
it externally. **Ver resumen** opens `meeting_report.md` when one was generated.
Use **Actualizar** to refresh the list.

Each meeting folder keeps three separate outputs: `transcript_raw.md` (exactly
what Whisper heard), `transcript_cleaned.md` (the glossary-corrected copy) and
`meeting_report.md` (the summary). The **Cruda**, **Mejorada** and **Resumen**
columns show which of them exist, and clicking a cell opens that file. When an
improved copy exists, the preview header shows **Ver mejorada** / **Ver cruda**
to switch the preview between both texts, and **Copiar** copies the one on
screen. The improved copy is the text used to build the report, so the summary
never sees the uncorrected spellings.

#### Recovering a recording without a transcript

1. Open **Reuniones**, click **Actualizar**, and select a **Pendiente** recording.
2. Click **Transcribir grabación** and confirm the listed audio files.
3. Wait for local processing to finish. The library refreshes and opens the
   transcript preview; `transcript_raw.txt`, `transcript_raw.md`, and
   `transcript_segments.md` are saved in the original meeting folder.

Recovery uses the configured Whisper model, language, GPU/CPU fallback, glossary,
and participant diarization settings. Tracks longer than 20 minutes are
transcribed in consecutive chunks (FFmpeg cuts each window) and the timestamps are
joined back together: a single pass over a two-hour track lets the decoder drift
into repetition loops, while the same audio as short files transcribes cleanly.
Without FFmpeg installed, the track is transcribed in one pass.
A microphone-only recording is transcribed
as **Yo** without participant diarization. It prefers separate microphone/system
tracks (WAV, or MP3 when WAV is absent), avoiding duplicate derived system tracks;
if only `meeting_audio.wav` or `meeting_audio.mp3` exists, it uses that mix.
Only captured audio can be recovered; interrupted recordings can be incomplete.
Recovery does not record again, generate summaries, call the summary provider,
optimize audio, or delete/replace original audio. Existing Markdown transcripts
are not overwritten. If processing fails, the error is shown and the recording
can be selected again for a retry.

Recording, audio optimization, device refresh, another transcription, and app
exit are blocked during processing. Do not process or modify the same meeting
from another app instance at the same time.

To retry storage optimization after fixing FFmpeg, select a meeting with remaining WAV files and click **Optimizar / Reintentar MP3**. Confirm the conversion; it runs in the background without repeating transcription or summaries. The result and any warnings appear in the library. Recording, device refresh, and application exit are blocked while optimization runs. The action is unavailable during recording or post-processing. Do not optimize the same meeting from multiple app instances.

On Windows, a desktop shortcut can launch the window directly. It should target the environment's `pythonw.exe`, use `main.py --gui` as its arguments, and set this project directory as its working directory.
Set the shortcut icon to this project's `icon.ico`. The GUI sets its own Windows application identity before creating any windows and uses `icon.ico` as the default window icon, so its running taskbar button is not grouped with Python. Restart the app after updating; an old pinned Python shortcut may need to be unpinned and replaced with the app's shortcut.

### Meeting Assistant Setup

Install dependencies:

```bash
pip install -r requirements.txt
```

#### FFmpeg on Windows

The supported setup uses a separately installed FFmpeg, not a bundled executable.
Install a build with `libmp3lame` using PowerShell:

```powershell
winget install --id Gyan.FFmpeg --exact
```

Open a new terminal (and restart the app) so the updated `PATH` is inherited, then verify:

```powershell
ffmpeg -version
ffmpeg -hide_banner -encoders | Select-String libmp3lame
```

PyAV (`av`, installed with the Python requirements) validates MP3 output but does
not replace the FFmpeg executable. Missing FFmpeg or codec support leaves the WAV
intact and reports a warning. Install/fix FFmpeg and use **Optimizar / Reintentar MP3**
to retry. These instructions describe the source/virtual-environment deployment;
an installer or standalone EXE is not provided.

#### Manual acceptance check on the target Windows computer

1. Launch from the desktop shortcut after fully closing the previous instance.
   Check the taskbar icon, minimize/restore, and the Windows running indicator.
2. In a Teams test call, select the same output device in Teams and the assistant.
   Verify both audio meters respond; record 30–60 seconds with participant consent.
3. Minimize and restore several times: the compact timer must appear only during
   recording and disappear on restore/stop.
4. Stop and check transcription, optional report, MP3 playback, and library duration.
   WAV removal must occur only after processing finishes and MP3 validation succeeds.
5. Repeat with summaries disabled. For the missing-FFmpeg scenario, use a test
   environment without FFmpeg: verify the warning and WAV retention, then install
   FFmpeg and retry from the library without changing the transcript/report.
6. On a clean Windows installation, repeat setup and these checks. Automated tests
   use synthetic audio and mocked transcription/providers; they do not certify a
   live Teams call, a clean installation, or the visible Explorer taskbar.

#### Transcription and summaries

For NVIDIA/CUDA acceleration, install a PyTorch/CUDA stack compatible with your driver and GPU before using `faster-whisper`. The app defaults to `device="cuda"` and `compute_type="float16"`, with CPU fallback enabled through configuration. If WhisperX/diarization fails because CUDA is unavailable (for example, `Torch not compiled with CUDA enabled`), the app retries once on CPU with `int8` when `WHISPER_ALLOW_CPU_FALLBACK=true`.

Copy `.env.example` to `.env` and add your OpenRouter key to enable summaries:

```env
SUMMARY_PROVIDER=openrouter
OPENROUTER_API_KEY=your_openrouter_key_here
OPENROUTER_MODEL=nvidia/nemotron-3-ultra-550b-a55b

WHISPER_MODEL=large-v3
WHISPER_DEVICE=cuda
WHISPER_COMPUTE_TYPE=float16
WHISPER_ALLOW_CPU_FALLBACK=true
WHISPER_ENABLE_DIARIZATION=true
MEIK_LANGUAGE=es
MEIK_SILENCE_AUTOSTOP_MINUTES=10
MEIK_VOICE_PROMPT_MINUTES=2
MEIK_LOOPBACK_STALL_SECONDS=15
MEIK_SYSTEM_VOICE_NOTICE_SECONDS=90
MEIK_MAX_RECORDING_HOURS=8
MEIK_MIN_FREE_DISK_GB=2
MEIK_CRITICAL_FREE_DISK_GB=0.5
HF_HUB_DISABLE_SYMLINKS_WARNING=1
# Required for diarization: accept the pyannote/speaker-diarization-3.1,
# pyannote/segmentation-3.0, and pyannote/speaker-diarization-community-1
# model terms on Hugging Face and create a read token:
# HF_TOKEN=your_huggingface_token_here
# Optional: send every finished meeting to the client's Supabase registry.
# SUPABASE_URL=
# SUPABASE_SERVICE_ROLE_KEY=
```

The desktop assistant diarizes remote voices in the system-audio track and
keeps microphone speech labeled as **Yo**. It assigns temporary labels such as
**Participante 1** and **Participante 2** for each meeting; these are not
real-world identity recognition and are not remembered across meetings.
WhisperX diarization requires `HF_TOKEN` with access to the
`pyannote/speaker-diarization-3.1`, `pyannote/segmentation-3.0`, and
`pyannote/speaker-diarization-community-1` models. The last model is also
requested by the current `pyannote.audio` dependency. If you do not want
diarization, set `WHISPER_ENABLE_DIARIZATION=false`. Restart the app after
changing `.env`.

Recording and transcription work without an OpenRouter key. Only the optional summary and meeting analysis send transcript text to OpenRouter. To avoid external processing, uncheck the summary option in the desktop panel or pass `--no-summary` in CLI mode.

#### Supabase registry of client meetings

When `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are set, every finished
meeting is written to `consultoria_reuniones` in the client's Supabase project.
The row is built from what the pipeline already saved:

| Column | Source |
|---|---|
| `fecha`, `hora_inicio`, `hora_fin` | the `outputs/YYYYMMDD_HHMMSS` folder plus the audio duration |
| `titulo` | `meeting_title.txt`, or the first substantial sentence of the transcript |
| `transcripcion` | `transcript_cleaned.md` when the cleanup pass ran, otherwise `transcript_raw.txt` |
| `resumen` | `meeting_report.md` followed by `meeting_analysis.md` |
| `participantes` | the speaker labels in the transcript (`Yo`, `Participante N`) |
| `hash_transcripcion` | MD5 of the stored transcript, which is what the table is unique on |
| `cliente`, `tipo`, `fuente` | `SUPABASE_CLIENTE`, `SUPABASE_TIPO`, `SUPABASE_FUENTE` |

Because the table is unique on `(cliente, hash_transcripcion)`, uploading the
same meeting twice updates its row instead of duplicating it, and `procesada`
is never sent, so an upload cannot undo the flag the consulting pipeline sets.

```env
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your_service_role_key
MEIK_USER_NAME=Ana Pérez   # replaces the local "Yo" label in `participantes`
# SUPABASE_CLIENTE=default          # default
# SUPABASE_TIPO=gerencia           # table CHECK: gerencia, equipo, otra
# SUPABASE_FUENTE=manual           # table CHECK: zoom, manual, teams, meet, otra
# SUPABASE_SYNC_ENABLED=false      # turn the automatic upload off
```

The upload runs at the end of the capture pipeline and never fails the meeting:
if it cannot reach Supabase, the meeting stays on disk and the failure is
reported. To upload a folder that is already on disk:

```bash
python main.py --upload-meeting outputs/20261126_091017
echo '{"cmd":"meetings.upload","payload":{"dir":"20261126_091017"}}' | python meik_daemon.py
```

The service role key bypasses row-level security, so keep it in `.env` only and
never commit it.

Check the summary provider without sending any meeting content:

```bash
python check_summary.py            # key, budget, model, and one real call
python check_summary.py --no-call  # skip the paid call
```

It reports the masked key, the remaining budget, whether the configured model is
still in the OpenRouter catalogue (with its context and output limits), and the
result of one tiny completion. Use it first when a summary fails.

Transient provider failures (HTTP 408/425/429/5xx, timeouts and dropped
connections) are retried up to four times with exponential backoff, honouring
`Retry-After`. A long meeting is dozens of sequential calls, so without that
retry a single blip anywhere in the chain discarded the whole report. Client
errors (400/401/402/404) are never retried, because they will not fix themselves.

OpenRouter requests disable optional model reasoning so the output budget is used
for report text. Fragment extraction allows 1200 output tokens, final reports and
analyses 4096, and optional cleanup 2048. If a provider returns
`finish_reason=length`, even with nonempty text, the app discards that incomplete
response, logs a warning and retries the same request once with four times the
original token limit (at least 4096). If it is still truncated, generation fails
explicitly without writing/replacing the report. Truncated intermediate fragments
are never passed to the final report. This retry can increase API usage/cost.
Internal reasoning is never used as a substitute for a report.
Other empty responses are not retried. If generation still fails, the error
includes the model, finish reason, and available output/reasoning token counts;
provider errors returned inside HTTP 200 responses are also reported explicitly.
Restart the desktop app after updating to load these changes.

OpenRouter receives the actual contents of `whisper_glossary.txt` for extraction,
reports, analysis, comparisons, and optional cleanup, using the same
`WHISPER_GLOSSARY` / `WHISPER_GLOSSARY_PATH` overrides as transcription.
It is instructed to use canonical spellings only when the context supports the
same term, leave ambiguous names uncertain, and distinguish explicit commitments
from suggestions. This guides generation; it is not a guarantee of factual
accuracy. Existing raw transcripts and previously generated reports are not
automatically corrected: regenerate reports to apply the glossary.
For deterministic spelling corrections, glossary lines can use
`Canonical name | incorrect variant, another variant` (for example,
`Nimbus | Nimbos`). Whisper receives only canonical names. OpenRouter normalizes
these explicit aliases case-insensitively at whole-term boundaries before requests
and after responses, without modifying the raw transcript. No fuzzy replacements
or company/acronym equivalences are inferred. `WHISPER_GLOSSARY` overrides the file
with plain prompt text and does not load its alias mappings. The `--cleanup` flag
makes the CLI save the same `transcript_cleaned.md` and build the report from it.
The **Glosario** tab edits this file without touching the code: add a term with its
incorrect variants (for example `Andesur | ANDESUL` or `Ignacio | Inacio`), edit or
delete existing entries, then **Guardar cambios**. Saving keeps the comment header,
rejects duplicate terms and conflicting aliases, and refreshes the Whisper prompt so
the next recording already uses the new terms; summaries reread the file on every
run. **Recargar** discards unsaved edits and reads the file again, **Abrir archivo**
opens it externally, and closing the window with pending edits asks whether to save
them first. When `WHISPER_GLOSSARY` is set in `.env` the tab shows a warning, because
transcription ignores the file until that variable is removed. Existing transcripts
and reports are not rewritten; regenerate them to apply new terms.

The first transcription may download the `faster-whisper` model from Hugging Face. An unauthenticated HF Hub warning is normal; configure `HF_TOKEN` only if downloads are rate-limited or slow. The Windows symlink cache warning is harmless and disabled by default in the app.

List devices:

```bash
python main.py --list-devices
```

Look for a device marked `system-capture-candidate`, such as `Mezcla estéreo` / `Stereo Mix`. If Windows does not expose one, enable Stereo Mix in the Windows sound control panel or install a virtual loopback device.

Record and transcribe, skipping external summarization:

```bash
python main.py --no-summary
```

Choose devices explicitly:

```bash
python main.py --system-device 12 --mic-device 3 --no-summary
```

Change the silence auto-stop limit (minutes, `0` disables it; defaults to
`MEIK_SILENCE_AUTOSTOP_MINUTES` or 10):

```bash
python main.py --silence-stop-minutes 15
```

Validate selected devices without starting a recording:

```bash
python main.py --system-device 20 --mic-device 14 --check-devices
```

Run full recording, transcription, and OpenRouter summary:

```bash
python main.py --provider openrouter
```

Outputs are saved under `outputs/<timestamp>/`:
- MP3 equivalents of `meeting_audio.wav`, `microphone_raw.wav`, and captured system-loopback WAVs after successful optimization
- `transcript_raw.txt`
- `transcript_raw.md`
- `transcript_segments.md`
- `meeting_report.md` when summarization is enabled

The app needs the FFmpeg command-line tool with `libmp3lame` available on `PATH` for WAV-to-MP3 storage optimization. If it is unavailable or conversion fails, processing results remain usable and the original WAV files are retained.

### Development

Install the test and lint tooling (`requirements-test.txt` is the subset needed to
import the app and run the suite, so CI does not download torch/whisperx):

```bash
pip install -r requirements-dev.txt
```

Run the same checks as the Windows CI workflow (`.github/workflows/ci.yml`):

```bash
python -m ruff check .
python -m mypy
python -m unittest discover -s tests -v
```

`core/summarizer.py` is excluded from mypy while its provider clients are typed;
`core`, `main.py`, `meeting_gui.py` and `meik_daemon.py` are checked. The
recording policy lives in `core/capture_watch.py` (pure Python, no Tk), so the
timing rules are covered without a window or an audio device.

### Engine protocol

`meik_daemon.py` is the meeting engine without a window: the upcoming Electron
front end spawns it and talks JSON-lines over stdio, one object per line.

```bash
python meik_daemon.py --selftest   # emits ready + devices and exits
python meik_daemon.py --fake       # synthetic audio, transcription and summary
echo '{"cmd":"hello"}' | python meik_daemon.py --fake
```

Commands arrive as `{"cmd": "...", "payload": {...}}` and events leave as
`{"event": "...", "payload": {...}}`. `stdout` carries protocol frames only;
logs go to `stderr` and `logs/transcriptor.log`. `--fake` needs no GPU, no
microphone and no API key, which is what the front end is developed against.

Every slow command (`capture.start`, `capture.stop`, `meetings.transcribe`,
`meetings.optimize`) runs on a worker thread, so `state.get` still answers while
a meeting is being processed. The command and event types are defined in
[desktop/src/shared](desktop/src/shared).

> Privacy note: transcription is local. Summarization sends transcript text to the configured external provider (OpenRouter by default); use `--no-summary` for fully local processing.

---

# Original File Transcriptor

A Python script to transcribe audio and video files into Spanish text using OpenAI's Whisper model. Supports MP4, MOV (iPhone videos), and other common formats.

## Features

- 🎯 Transcribe audio and video files to Spanish text
- 📹 Video support: MP4, MOV (iPhone), M4V, AVI, MKV, and more
- 🎵 Audio support: MP3, WAV, M4A, FLAC, OGG, and more
- 📝 Multiple output formats: TXT, SRT, VTT, JSON
- 🎚️ Multiple model sizes for different accuracy/speed tradeoffs
- ⏱️ Includes timestamps in subtitle formats
- 🔄 Automatic audio extraction from video files

## Prerequisites

- Python 3.8 or higher
- FFmpeg (required by Whisper and for video processing)

### Installing FFmpeg

**Windows:**
```bash
# Using Chocolatey
choco install ffmpeg

# Or download from: https://ffmpeg.org/download.html
```

**macOS:**
```bash
brew install ffmpeg
```

**Linux:**
```bash
sudo apt update && sudo apt install ffmpeg
```

## Setup

1. **Create a virtual environment:**
```bash
python -m venv venv
```

2. **Activate the virtual environment:**

Windows:
```bash
venv\Scripts\activate
```

macOS/Linux:
```bash
source venv/bin/activate
```

3. **Install dependencies:**
```bash
pip install -r requirements.txt
```

## Usage

### Basic Usage

Transcribe an audio or video file to Spanish text:
```bash
# Audio file
python transcriptor.py audio.mp3

# Video file (automatic audio extraction)
python transcriptor.py video.mp4

# iPhone video
python transcriptor.py iphone_video.mov
```

This will create a file named `<filename>_transcription.txt` in the same directory as your media file.

### Advanced Options

**Use a different model size:**
```bash
python transcriptor.py video.mp4 --model medium
```

Available models (from fastest to most accurate):
- `tiny` - Fastest, least accurate
- `base` - Good balance (default)
- `small` - Better accuracy
- `medium` - High accuracy
- `large` - Best accuracy, slowest

**Save as subtitle format:**
```bash
# SRT format (for most video players)
python transcriptor.py video.mp4 --format srt

# VTT format (for web)
python transcriptor.py video.mp4 --format vtt

# JSON format (with detailed metadata)
python transcriptor.py video.mp4 --format json
```

**Specify output directory:**
```bash
python transcriptor.py video.mp4 --output ./transcriptions
```

### Complete Examples

```bash
# Transcribe iPhone video with high accuracy
python transcriptor.py iphone_video.mov --model medium --format srt --output ./transcriptions

# Transcribe MP4 video as subtitle file
python transcriptor.py my_video.mp4 --model medium --format srt --output ./transcriptions

# Transcribe audio file
python transcriptor.py my_podcast.mp3 --model medium --format srt --output ./transcriptions
```

## Supported Formats

### Video Formats
- MP4
- MOV (iPhone videos)
- M4V
- AVI
- MKV
- FLV
- WMV
- WebM
- 3GP

### Audio Formats
Whisper supports most common audio formats:
- MP3
- WAV
- M4A
- FLAC
- OGG
- Opus
- WMA
- AAC
- ALAC
- And many more...

## Model Sizes & Performance

| Model  | Parameters | Size | Speed | Accuracy |
|--------|-----------|------|-------|----------|
| tiny   | 39M       | ~75 MB | Fastest | Basic |
| base   | 74M       | ~140 MB | Fast | Good |
| small  | 244M      | ~460 MB | Moderate | Better |
| medium | 769M      | ~1.5 GB | Slow | High |
| large  | 1550M     | ~3 GB | Slowest | Best |

**Note:** The first time you use a model, it will be downloaded automatically.

## Output Formats

### TXT (Plain Text)
Simple text file with the complete transcription.

### SRT (SubRip Subtitle)
Standard subtitle format with timestamps, compatible with most video players.

### VTT (WebVTT)
Web-compatible subtitle format, ideal for HTML5 video.

### JSON
Complete transcription data including:
- Full text
- Segmented text with timestamps
- Language detection
- Metadata

## Tips

1. **For better accuracy:** Use the `medium` or `large` model
2. **For faster processing:** Use the `tiny` or `base` model
3. **For long recordings:** Consider using `base` or `small` to balance speed and accuracy
4. **Audio quality matters:** Clear audio with minimal background noise produces better results

## Troubleshooting

**"FFmpeg not found" error:**
- Make sure FFmpeg is installed and available in your PATH
- Restart your terminal after installing FFmpeg

**Out of memory error:**
- Try using a smaller model (`tiny` or `base`)
- Process shorter audio segments

**Slow transcription:**
- Use a smaller model for faster processing
- Consider using a GPU-enabled version of PyTorch if you have an NVIDIA GPU

## License

Quique is released under the [MIT License](LICENSE). It uses OpenAI's Whisper
model and pyannote for diarization, which have their own licenses and model terms;
check [Whisper](https://github.com/openai/whisper) and the pyannote model cards on
Hugging Face.

## Credits

- [OpenAI Whisper](https://github.com/openai/whisper) - The underlying transcription model
