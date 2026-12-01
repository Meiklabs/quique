<p align="center">
  <img src="desktop/build/logo.svg" width="220" alt="Quique, the lesser grison that gives the app its name">
</p>

<h1 align="center">Quique</h1>

<p align="center">Local meeting assistant by <a href="https://github.com/Meiklabs">Meik Labs</a>.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6F3000" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20(preview)-6F3000" alt="Windows and macOS (preview)">
</p>

Quique records your meetings, transcribes them **on your own machine** with
Whisper, tells the voices apart and, if you want, writes a summary with decisions
and action items. Audio never leaves your computer.

## Why "Quique"?

The **quique** (*Galictis cuja*, lesser grison) is a small, fierce mustelid of the
Chilean countryside, from the Atacama to Patagonia: grey back, black mask, a pale
band across the forehead, and a tireless hunter of rodents. In Chile, someone who
loses their temper gets *"enojado como quique"*. We wanted a small, alert animal
that listens closely and lets nothing slip past it.

## Features

- Records the meeting audio (WASAPI loopback) and your microphone as two tracks.
- Local transcription with Whisper, speaker diarization and names for each voice.
- Optional summary, decisions and analysis through OpenRouter (or another provider).
- Library with search, tags, notes and per-client glossaries.
- Google Calendar: names recordings after the event and can start them on its own.
- Optional upload of each meeting to Supabase.
- File transcription for audio and video (`txt`, `srt`, `vtt`, `json`).

**Status:** early release (`0.1.0`). Recording requires Windows; macOS builds open
but do not record yet. The UI is in Spanish.

## Quick start

Requirements: Python 3.11, Node 22 with pnpm, and [FFmpeg](https://ffmpeg.org)
on `PATH` (`winget install --id Gyan.FFmpeg --exact`). An NVIDIA GPU is
recommended; the engine falls back to CPU.

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env           # add your keys (see Configuration)

pnpm --dir desktop install
pnpm --dir desktop dev           # run the desktop app
```

`pnpm --dir desktop dist:win` builds the Windows installer in `desktop/dist`
(`dist:mac` on macOS). The builds are unsigned. The installer does not include
torch, so it uses the `.venv` above or the interpreter set in `MEIK_PYTHON`.

## Configuration

Everything is optional except what each feature needs. Edit it in **Ajustes** or
in `.env` (see [.env.example](.env.example)).

| Variable | Purpose |
|---|---|
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | Summaries and analysis |
| `WHISPER_MODEL`, `WHISPER_DEVICE` | Whisper model and `cuda`/`cpu` |
| `HF_TOKEN` | Diarization (accept the pyannote model terms on Hugging Face) |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Upload each meeting to Supabase |
| `MEIK_SILENCE_AUTOSTOP_MINUTES` | Stop after N minutes of silence (`0` disables it) |

Edit `whisper_glossary.txt` (or **Glosario** in the app) to teach Whisper your
terms: `Correct name | wrong variant, another variant`.

### Google Calendar

Create your own OAuth client: in the [Google Cloud console](https://console.cloud.google.com/),
enable the **Google Calendar API**, set up the consent screen with the scope
`calendar.events.readonly`, and create a **Desktop app** client. Paste its ID and
secret in **Integraciones → Google Calendar**. Tokens are encrypted with the OS
keychain and never reach the window.

## Command line

```bash
python main.py --gui                      # classic window (Tkinter)
python main.py --list-devices             # audio devices
python main.py --no-summary               # record and transcribe, fully local
python transcribe.py video.mp4 -m medium -f srt
python check_summary.py --no-call         # check the summary provider
```

Each meeting is saved under `outputs/<timestamp>/`: the audio as MP3, the raw and
improved transcripts, and the report.

## Privacy

Transcription is local. Summaries send the transcript text, never the audio, to
the configured provider; use `--no-summary` or turn summaries off to keep
everything on your machine. Keys entered in the app are encrypted with the OS keychain.

## Development

```bash
pip install -r requirements-dev.txt
python -m ruff check . ; python -m mypy ; python -m unittest discover -s tests
pnpm --dir desktop typecheck ; pnpm --dir desktop test ; pnpm --dir desktop e2e
```

The app talks to the Python engine (`meik_daemon.py`) over JSON lines on stdio.
`python meik_daemon.py --fake` runs it with synthetic audio, no GPU or API key;
the e2e tests use it. The logo lives in `quique-logo.svg`: after changing it, run
`pnpm --dir desktop icons`.

See [CONTRIBUTING.md](CONTRIBUTING.md) to contribute and [SECURITY.md](SECURITY.md)
to report vulnerabilities.

## License

[MIT](LICENSE). Whisper and the pyannote models have their own licenses and terms.
