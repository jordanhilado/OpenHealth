# Setup and operation

## Docker Compose

```bash
docker compose up -d --build
docker compose exec openhealth cat /data/setup-code
```

Enter the one-time code from your terminal in the setup form. The file disappears after setup. The non-root container stores the vault in the persistent `health` volume, not in the image. Stop with `docker compose down` **without** `-v` to keep the volume. Copy `.env.example` to `.env` to change any setting. Use one running instance per database. To give family members independent vaults, use separate deployments, volumes, origins and ports. There is no shared-user or billing system.

## First run

1. **Look around.** The first page is a demo with synthetic data. Nothing you do there is saved.
2. **Choose _Use my data_.** Enter a name, a passphrase of at least 12 characters, and your units.
   - **Name** is any first name or nickname. It is only used for the greeting and the profile menu, stays on your server and is not sent to AI providers.
   - **Passphrase** controls who can open the app. There is no recovery service, so save it in a password manager first. It does not encrypt the files on disk; see [Ownership and backup](#ownership-and-backup).
   - **Units** are imperial (mi, lb, ft, °F) or metric (km, kg, m, °C). Sleep is always shown in hours and minutes. Change units any time in **Settings → Display**; stored values are not altered.
3. **Follow the _Get started_ checklist.** It appears on Overview and Data sources until your first data arrives: connect COROS or import files, then review your time zone and goals.
4. **Keep the server running.** Automatic COROS sync runs inside the server process, even with the browser closed. If the process stops, the dashboard stops updating until you start it again.
5. **Lock the vault** from the profile menu when you are done on a shared computer.

The setup form on a default loopback install is intended for a trusted computer: create the owner before giving anyone access. On a non-loopback bind or external origin, setup also asks for the one-time `setup-code` written to the data folder.

## Configuration

Settings you change day to day (units, time zone, goals, appearance, sync interval, AI provider) live in the app under **Settings**. The server itself is configured with environment variables. All are optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENHEALTH_DATA` | `data` in the launch directory | Folder for the database, key and uploads. Use an absolute path if you start the app from different directories. |
| `OPENHEALTH_ORIGIN` | `http://127.0.0.1:8787` | Exact browser origin, no path. Required behind a reverse proxy, e.g. `https://health.example.org`. |
| `OPENHEALTH_PORT` | Port of the origin, else `8787` | Port the Python process listens on. |
| `OPENHEALTH_BIND` | `127.0.0.1` | Listen address. Leave on loopback and put a trusted HTTPS proxy in front. |
| `OPENHEALTH_OFFLINE` | `0` | `1` disables COROS, research and cloud model requests. |
| `OPENHEALTH_AI_PROVIDER`, `OPENHEALTH_AI_MODEL`, `OPENHEALTH_AI_KEY` | unset | Server-side defaults for a model provider. See [Optional services](#optional-services). |
| `OPENHEALTH_AZURE_URL`, `OPENHEALTH_COMPATIBLE_URL` | unset | HTTPS base URL for Azure OpenAI or an OpenAI-compatible endpoint. |
| `OPENHEALTH_OLLAMA`, `OPENHEALTH_MODEL` | unset, `gemma3:4b` | Local Ollama origin and model. |
| `OPENHEALTH_WHISPER`, `OPENHEALTH_WHISPER_MODEL` | unset, `whisper-1` | Whisper-compatible transcription server for the in-app recorder. |

Restart the server after changing any of them. To try the app without touching your vault, start a second instance on another port with its own folder:

```bash
OPENHEALTH_DATA=.preview/demo OPENHEALTH_PORT=8791 OPENHEALTH_ORIGIN=http://127.0.0.1:8791 .venv/bin/python -m openhealth
```

## Your iPhone, home server or cloud VM

The default host port listens only on loopback. On another device, `127.0.0.1` points to that device, **not** to your server. For access from a phone, set up private networking and a trusted HTTPS reverse proxy on the host (e.g. Caddy). Point it at `127.0.0.1:8787`, preserve the public Host header, and set `OPENHEALTH_ORIGIN` to the exact browser origin with no path, e.g. `https://health.example.org`. With Compose put this in a local `.env`, then run `docker compose up -d` again. Open that HTTPS address in Safari and optionally use **Add to Home Screen**. Do not expose the Python port directly.

The iPhone layout supports safe areas, touch controls, portrait/landscape rotation, scrollable tables, the on-screen keyboard and a home-screen icon. **More** opens the full navigation. Opened from the home screen, it runs edge to edge under the status bar, refreshes when you return to it, and reloads when you pull down at the top of a page or tap the tab you are already on. Installing the shortcut does not cache private measurements: you still need a connection to your server. For keyboard dictation, use the iOS keyboard microphone in a text field; the in-app voice recorder is a separate integration.

Example proxy configuration for a domain you control, restricted to your own private network:

```caddy
health.example.org {
    reverse_proxy 127.0.0.1:8787
}
```

Keep SQLite on persistent local storage, not a network share or live cloud-synced folder. Use a private encrypted disk and restrict access to the data directory, backups and proxy logs. Exclude OAuth callback query strings from logs. Run from the same directory each time or choose an absolute data path.

## Optional services

The app, forecasts and local statistics do not require a paid key. Remote model providers may charge for usage. The app never automatically switches to another provider after an error.

### Claude and other model APIs

1. For Claude Max, consult [Anthropic's API credits guide](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans). Eligible subscribers can link a Console organization under [Claude Settings → Billing](https://claude.ai/settings/billing). Check the organization's credit balance, renewal and auto-reload settings. Chat limits are separate from API usage.
2. Create a key in the linked [Claude Console](https://platform.claude.com/settings/keys). On your own trusted HTTPS or loopback instance go to **Settings → Connect AI → Claude (Anthropic)**. Enter the key, a model ID available to your account and the vault passphrase. Save. Never share the key in chat or commit it.
3. Select Claude explicitly in Coach or the training planner. Each cloud request needs confirmation. Plans need structured JSON support. Check generated drafts before saving. The race predictor does not send workouts to Claude.

OpenHealth supports the direct Anthropic Messages API, Google Gemini, OpenAI, Mistral, xAI, Groq, DeepSeek, OpenRouter and configurable Azure OpenAI / OpenAI-compatible chat endpoints. Model IDs and features depend on your account. For the last two, set `OPENHEALTH_AZURE_URL` or `OPENHEALTH_COMPATIBLE_URL` on the server to an HTTPS base including the version path (e.g. `https://your-resource.openai.azure.com/openai/v1`); the app adds `/chat/completions`. No custom destination can be supplied by the browser.

As an alternative to the form, set `OPENHEALTH_AI_PROVIDER=anthropic`, `OPENHEALTH_AI_MODEL=claude-sonnet-5-5` and `OPENHEALTH_AI_KEY` on the server. Compose reads those variables from an untracked `.env`. Direct Python runs also accept `ANTHROPIC_API_KEY` when `OPENHEALTH_AI_PROVIDER=anthropic` is explicitly set. Restart after environment changes. A key alone does not enable cloud inference. In-app configuration takes precedence. Choose **Disable AI** to remove the saved key and disable inference, or **Use server settings** to resume the environment defaults.

In-app provider keys are encrypted using the local vault key. They are not returned by the UI or included in portable backups. Coach requests include the question, selected summaries, recent log details and recent chat with that provider. Memory excerpts require an additional opt-in. For dictation use the iPhone keyboard or a separate Whisper-compatible service; the Claude integration does not transcribe audio.

### Local services and network settings

- `OPENHEALTH_OFFLINE=1` disables cloud model APIs, COROS and public research requests. Keep the Ollama and Whisper URLs unset for a strictly local, no-outbound installation. Links to references open only when clicked.
- `OPENHEALTH_OLLAMA`: [Ollama](https://docs.ollama.com/) origin, e.g. `http://127.0.0.1:11434` for a native install. Set `OPENHEALTH_MODEL` to an installed model (default `gemma3:4b`). Pick Ollama in Coach or the planner. Plans use a repeating model-generated week with local dates/progression; check the draft before saving.
- `OPENHEALTH_WHISPER`: base URL of a self-hosted service supporting `POST /v1/audio/transcriptions` with multipart audio and a `text` JSON response. Set `OPENHEALTH_WHISPER_MODEL` to the provider's installed model identifier. Microphone access requires a secure browser context and your permission.

For containers, `127.0.0.1` means the container itself. Use a reachable private service name or host address for model servers. Configure only destinations you trust. Requests can contain personal summaries, preferences, text or audio. OpenHealth doesn't retain audio uploads, but the receiving server may. Do not rely on generated advice for diagnosis, medication or other medical decisions.

## Ownership and backup

Use **Data sources → Files & export** for the ZIP backup, JSON records, derived CSV, individual original files or raw source rows. **Settings → Erase health data** removes the local health data, files and integration credentials; it does not erase external accounts, existing backups or snapshots. Removing one imported row won't prevent it from being imported again.

For automated backups, run the following with the same working directory/environment as the app. Choose a new output filename each time. Copy the completed archive to your encrypted backup system or a private cloud destination of your choice, not the live database.

```bash
.venv/bin/python -m openhealth backup "openhealth-$(date +%Y%m%d-%H%M%S).zip"
```

On Windows (PowerShell):

```powershell
.\.venv\Scripts\python.exe -m openhealth backup "openhealth-$(Get-Date -Format yyyyMMdd-HHmmss).zip"
```

To restore a trusted backup: create a fresh vault, set a new passphrase and stop the app without importing anything. Then run `python -m openhealth restore <backup.zip>` with the new environment's Python. The restore requires an empty, disconnected vault; it checks original-file hashes. Restart and authorize COROS and your apps again.

**Storage:** password hashes use scrypt; OAuth tokens and in-app model keys are encrypted using a server-owned key (`vault.key`), which must be kept alongside the live database. Health records, raw uploads and portable exports are **not encrypted by OpenHealth**. Protect the entire directory and all copies. This is personal software, not a managed health-records service.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Install fails, or packages will not build | You are probably not on Python 3.12. Run `python3 --version`. Use `uv venv --python 3.12` (uv downloads it) or install 3.12 and recreate `.venv`. |
| "Address already in use" | Another copy is running, or the port is taken. Stop the other process or set `OPENHEALTH_PORT` and a matching `OPENHEALTH_ORIGIN`. |
| "Host does not match OPENHEALTH_ORIGIN" | The address in the browser must match `OPENHEALTH_ORIGIN` (scheme, host and port). On a loopback install both `localhost` and `127.0.0.1` are accepted, but each keeps its own sign-in. Behind a proxy, set the public HTTPS origin and preserve the Host header. |
| Cannot open it from a phone | `127.0.0.1` only works on the computer running the server. See [Your iPhone, home server or cloud VM](#your-iphone-home-server-or-cloud-vm). |
| Setup asks what name to use | Anything you like. It only personalises the greeting and never leaves your server. |
| Forgot the passphrase | There is no recovery. Create a fresh vault in a new data folder and restore your latest backup ZIP into it. |
| COROS is connected but nothing shows | The first import takes a minute or two. **Data sources** shows *Last attempt*, *Latest measurement day* and how far the history import has reached. If the last sync finished without readings, open the COROS app on your phone so the watch uploads, then choose **Sync now**. |
| Only a few days of COROS history | The first import fetches 14 days, then the server walks backwards a month at a time while it stays running. Leave it running; a COROS rate limit pauses it for 30 minutes. |
| The dashboard looks stale | The server process must be running for automatic sync. Check **Data sources → Last attempt**. A recent attempt with an older *Latest measurement day* means COROS has nothing newer yet. |
| One day has no recovery, sleep or strain score | Scores are left empty rather than guessed when an input is missing. Recovery needs a sleep score plus three earlier readings from the same source within 28 days. Use **Data sources → Sync dates** to re-request that date. |
| Which COROS export should I import? | FIT. TCX and timed GPX also work but carry less detail. |
| A chart has gaps | Missing days are drawn as gaps, never as zero. Check **Data sources → Browse data** for that date. |
| A code change is not showing | JavaScript and CSS are served live, so reload the page. Python changes need a server restart. |
