# Setup and operation

## Installation

### Desktop

Look for the installer matching your computer in [GitHub Releases](https://github.com/jordanhilado/OpenHealth/releases/latest). If these files are not listed, use [the command line](#command-line) below. Don't bypass operating system signature warnings.

- **Windows x64:** run `OpenHealth-Windows-x64.exe`. Find OpenHealth in the notification area (possibly under hidden icons).
- **Mac:** open `OpenHealth-macOS-arm64.dmg` for Apple silicon or `OpenHealth-macOS-x64.dmg` for Intel. Drag OpenHealth to Applications, eject the disk image and open the app from Applications.

Select **Open dashboard** from the tray or menu bar to reopen the browser. Closing the tab leaves the server running. **Quit OpenHealth** stops sync and scheduled backups. Choose **Start at login** to run quietly next time you sign in. Turn it off before moving or removing the app.

Signed builds offer **Check and download update** and **Download updates automatically**. Automatic downloads are off by default. If enabled, the app checks GitHub at launch and daily. Checks send no vault data. A verified update takes effect on the next launch, not in the middle of an import. `OPENHEALTH_OFFLINE=1` disables update checks. The vault is [separate from the installation](#where-your-vault-lives); stop any existing server using it before opening the desktop app.

### Command line

**Try it locally.** [Install uv](https://docs.astral.sh/uv/getting-started/installation/), download and extract this repository, open a terminal there and run `uvx --from . openhealth`. An interactive local run opens your browser after the server starts. Add `--no-browser` to skip that. To stop, press Ctrl+C. Start again with the same command. There is no separate database or web server to install.

To run the current main branch without manually downloading the source (only if you trust the latest changes):

```bash
uvx --from https://github.com/jordanhilado/OpenHealth/archive/refs/heads/main.zip openhealth
```

**After a release is published**, check the [release](https://github.com/jordanhilado/OpenHealth/releases) and that [openhealth-tracker on PyPI](https://pypi.org/project/openhealth-tracker/) links to this repository first. Use `uvx openhealth-tracker` or `pipx run openhealth-tracker`. `uvx openhealth-tracker@latest` refreshes uv's cached tool. The similarly named `openhealth` distribution on PyPI is unrelated.

**Plain Python** (3.11 through 3.14) from the repository:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m openhealth
```

On Windows use `py -3.12` and `.\.venv\Scripts\python.exe` instead. For the commands below, `python -m openhealth` means the Python in that environment; you can also substitute the `uvx` command you used to start the app.

### Where your vault lives

`python -m openhealth data-dir` prints the exact path without creating anything. New local installs use `%LOCALAPPDATA%\OpenHealth` on Windows, `~/Library/Application Support/OpenHealth` on macOS, or `$XDG_DATA_HOME/openhealth` (normally `~/.local/share/openhealth`) on Linux. Docker uses `/data`.

**Upgrading from a checkout:** start in the original directory. If `data/openhealth.sqlite3` already exists there, OpenHealth continues using it. If both locations hold a database, OpenHealth asks you to set `OPENHEALTH_DATA` rather than guessing. For a legacy vault, set that variable to its absolute directory before launching elsewhere. To move a vault, stop the app, back it up, and move the entire folder including `vault.key` to an empty destination. Never merge two folders or run two instances against the same database.

## Docker Compose

From the checkout, build from source. `--wait` starts in the background and waits for the server to be ready:

```bash
docker compose up --build --wait
docker compose exec openhealth cat /data/setup-code
```

For a published `linux/amd64` or `linux/arm64` image, save [compose.yaml](../compose.yaml) alone in a new folder and run `docker compose up --no-build --pull always --wait` there instead of building. Use the same code command on first run. Set `OPENHEALTH_VERSION` in `.env` to a published tag such as `v0.1.0` to pin it instead of `latest`. Back up before updating. Keep the same Compose project name and folder so Docker reuses the same volume.

Alternatively, with Docker alone after publication:

```bash
docker run -d --name openhealth --restart unless-stopped -p 127.0.0.1:8787:8787 -v openhealth-data:/data ghcr.io/jordanhilado/openhealth:latest
docker exec openhealth python -m openhealth setup-code
```

Enter the one-time code from your terminal in the setup form. If you used `docker run`, wait for the app to open before retrieving the code. The file disappears after setup. The non-root container stores the vault in a persistent volume (`health` in Compose, `openhealth-data` in the standalone example), not in the image. These are separate installs. Stop Compose with `docker compose down` **without** `-v` to keep the volume. Copy `.env.example` to `.env` to change the Compose settings. Use one running instance per database. To give family members independent vaults, use separate deployments, volumes, origins and ports. There is no shared-user or billing system.

## First run

1. **Look around.** The first page is a demo with synthetic data. Nothing you do there is saved.
2. **Choose _Use my data_.** Enter a name, a passphrase of at least 12 characters, and your units.
   - **Name** is any first name or nickname. It is only used for the greeting and the profile menu, stays on your server and is not sent to AI providers.
   - **Passphrase** controls who can open the app. Save it in a password manager. Store the one-time **recovery key** shown next separately. Neither encrypts the live files on disk; see [Ownership and backup](#ownership-and-backup).
   - **Units** are imperial (mi, lb, ft, °F) or metric (km, kg, m, °C). Sleep is always shown in hours and minutes. Change units any time in **Settings → Display**; stored values are not altered.
3. **Follow the _Get started_ checklist.** It appears on Overview and Data sources until your first data arrives: connect COROS or import files, then review your time zone and goals.
4. **Keep the server running.** Automatic COROS sync runs inside the server process, even with the browser closed. If the process stops, the dashboard stops updating until you start it again.
5. **Lock the vault** from the profile menu when you are done on a shared computer.

The setup form on a default loopback install is intended for a trusted computer: create the owner before giving anyone access. On a non-loopback bind or external origin, setup also asks for the one-time `setup-code` written to the data folder.

## Appearance

In **Settings → Display**, choose **Light**, **Dark** or **System (match device)**. Then select a **Color theme** to preview it immediately. Each of the 12 palettes has a light and a dark version. System switches between them as your device changes appearance, without changing your palette. **Trailhead** is the default.

Choose **Save settings** to keep both choices in your vault. Leaving Settings without saving discards the preview. The demo lets you try a palette across pages until you reload. The dashboard, charts, heart logo and browser tab icon change together. Your browser remembers the saved appearance for the loading and lock screens; an already installed home-screen shortcut may keep the icon cached by your device.

## Configuration

Settings you change day to day (units, time zone, goals, appearance, sync interval, AI provider) live in the app under **Settings**. The server itself is configured with environment variables. All are optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENHEALTH_DATA` | [Per-user app data](#where-your-vault-lives) | Absolute folder for the database, key and uploads. Takes precedence over legacy and default paths. |
| `OPENHEALTH_BACKUPS` | `backups` inside the vault | Absolute server directory for scheduled encrypted copies. To use a different disk with Docker, mount it at `/data/backups` and give UID 10001 write access. |
| `OPENHEALTH_ORIGIN` | `http://127.0.0.1:8787` | Exact browser origin, no path. Required behind a reverse proxy, e.g. `https://health.example.org`. |
| `OPENHEALTH_PORT` | Port of the origin, else `8787` | Port the Python process listens on. |
| `OPENHEALTH_BIND` | `127.0.0.1` | Listen address. Leave on loopback and put a trusted HTTPS proxy in front. |
| `OPENHEALTH_SETUP_CODE` | Generated at first start | Managed hosts only: a random 24–256 character ASCII secret without spaces. Only used to initialize a required setup code. Leave unset for local runs. |
| `OPENHEALTH_OFFLINE` | `0` | `1` disables device sync over the internet, cloud model requests and desktop update checks. A connected [COROS watch](data.md#reading-a-coros-watch-directly-over-bluetooth) is still read over Bluetooth. |
| `OPENHEALTH_BLUETOOTH` | unset | `0` stops the server from using Bluetooth itself; read the watch with `openhealth watch` from another computer instead. |
| `OPENHEALTH_AI_PROVIDER`, `OPENHEALTH_AI_MODEL`, `OPENHEALTH_AI_KEY` | unset | Server-side defaults for a model provider. See [Optional services](#optional-services). |
| `OPENHEALTH_AZURE_URL`, `OPENHEALTH_COMPATIBLE_URL` | unset | HTTPS base URL for Azure OpenAI or an OpenAI-compatible endpoint. |
| `OPENHEALTH_OLLAMA`, `OPENHEALTH_MODEL` | unset, `gemma3:4b` | Local Ollama origin and model. |
| `OPENHEALTH_WHISPER`, `OPENHEALTH_WHISPER_MODEL` | unset, `whisper-1` | Whisper-compatible transcription server for the in-app recorder. |

Restart the server after changing any of them. To try the app without touching your vault, start a second instance on another port with its own folder:

```bash
OPENHEALTH_DATA=.preview/demo OPENHEALTH_PORT=8791 OPENHEALTH_ORIGIN=http://127.0.0.1:8791 .venv/bin/python -m openhealth
```

## Private phone access with Tailscale

Choose this instead of opening ports on your router. Install Tailscale on your phone and the computer you will use to open the dashboard. Sign in to the same private network. Enable [MagicDNS and HTTPS certificates](https://tailscale.com/kb/1153/enabling-https) and limit access to your own devices. Certificate names appear in public transparency logs; don't use personal information in hostnames.

**Docker Compose 2.24.4 or newer**

1. Keep [compose.yaml](../compose.yaml) and [compose.tailscale.yaml](../compose.tailscale.yaml) together. If upgrading an existing Compose install, back up and use its original folder. Don't run a second copy.
2. Create a one-use, **non-ephemeral** [Tailscale auth key](https://login.tailscale.com/admin/settings/keys). Put `TS_AUTHKEY=` followed by that key in a private `.env` alongside the two files. Don't share this file or the output of `docker compose config`.
3. Run these commands from that folder. From source, replace `--no-build` with `--build`.

```bash
docker compose -f compose.yaml -f compose.tailscale.yaml up --no-build --wait
docker compose -f compose.yaml -f compose.tailscale.yaml logs --tail 10 openhealth
docker compose -f compose.yaml -f compose.tailscale.yaml exec openhealth cat /data/setup-code
```

4. Open the **HTTPS** address in the OpenHealth log. The last command is only for a new vault. After enrollment remove the key from `.env`; keep the `tailscale` and `health` volumes. Use both `-f` options on subsequent commands. To return to computer-only access, stop this stack with both files and `down` (never `-v`), then start the base Compose file alone.

The overlay publishes **no host ports**. Tailscale Serve forwards private HTTPS to the app on shared loopback. Only the applied Serve configuration is shared read-only; OpenHealth reads its assigned `.ts.net` hostname, not your Tailscale keys or control socket. If the name changes, restart OpenHealth. Do not enable Funnel. If startup stalls, check the key, device approval and HTTPS settings.

**Without Docker**: on the host with Tailscale installed, run `tailscale serve --bg http://127.0.0.1:8787` and follow its prompts. Set `OPENHEALTH_ORIGIN` to the exact HTTPS origin it reports, then restart OpenHealth. Open the new address on the computer. A new vault now requires `python -m openhealth setup-code`.

**On either path**, choose **Settings → Connect your phone** and scan the QR code. It contains just the configured address. The phone still needs network access and the vault passphrase. No QR code is offered for a loopback address.

## Managed hosting

These are **paid, internet-facing** alternatives to keeping your own computer on. Use a trusted provider, protect the provider account and logs, allow only one instance, review resource and upload limits, and keep a separate backup. The provider can read the live files. Do not deploy on ephemeral storage.

- **[Deploy to Render](https://render.com/deploy?repo=https://github.com/jordanhilado/OpenHealth)**: review the service and 10 GB disk, region and charges before approving. When ready, copy the generated `OPENHEALTH_SETUP_CODE` from the service's **Environment** panel. Open the service HTTPS link and paste it once under **Use my data**. Remove the environment secret after setup. The [Blueprint](../render.yaml) uses the assigned origin, stores the vault under `/var/data/openhealth`, and turns off automatic deploys from upstream.
- **Fly.io**: in a checkout with [flyctl](https://fly.io/docs/flyctl/install/) signed in, run `fly launch --copy-config --ha=false --auto-stop=off --no-db`. Choose a unique name and region, and confirm the **fly** build target, one Machine and the persistent `health` disk in [fly.toml](../fly.toml). Open `https://YOUR-APP.fly.dev`. Retrieve the first code with `fly ssh console -C "cat /data/vault/setup-code"`. On first boot the Fly-specific image prepares the mounted directory and drops privileges before starting OpenHealth.

## Your iPhone, home server or cloud VM

The default host port listens only on loopback. On another device, `127.0.0.1` points to that device, **not** to your server. For access from a phone, set up private networking and a trusted HTTPS reverse proxy on the host (e.g. Caddy). Point it at `127.0.0.1:8787`, preserve the public Host header, and set `OPENHEALTH_ORIGIN` to the exact browser origin with no path, e.g. `https://health.example.org`. With Compose put this in a local `.env`, then run `docker compose up -d` again. Open that HTTPS address in Safari and optionally use **Add to Home Screen**. Do not expose the Python port directly.

**CasaOS**: after the matching GHCR release is public, import [the custom app manifest](../deploy/casaos/docker-compose.yml). Set `OPENHEALTH_ORIGIN` to your private proxy's HTTPS origin. Open that address, **not** the default LAN launcher link. In the OpenHealth container terminal run `cat /data/setup-code` for first setup. This is a manual import, not a store listing.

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
3. Select Claude explicitly in Coach or the training planner. Each cloud message or plan needs confirmation. Plans need structured JSON support. Check generated drafts before saving. The race predictor does not send workouts to Claude.

OpenHealth supports the direct Anthropic Messages API, Google Gemini, OpenAI, Mistral, xAI, Groq, DeepSeek, OpenRouter and configurable Azure OpenAI / OpenAI-compatible chat endpoints. Model IDs and features depend on your account. For the last two, set `OPENHEALTH_AZURE_URL` or `OPENHEALTH_COMPATIBLE_URL` on the server to an HTTPS base including the version path (e.g. `https://your-resource.openai.azure.com/openai/v1`); the app adds `/chat/completions`. No custom destination can be supplied by the browser.

As an alternative to the form, set `OPENHEALTH_AI_PROVIDER=anthropic`, `OPENHEALTH_AI_MODEL=claude-sonnet-5-5` and `OPENHEALTH_AI_KEY` on the server. Compose reads those variables from an untracked `.env`. Direct Python runs also accept `ANTHROPIC_API_KEY` when `OPENHEALTH_AI_PROVIDER=anthropic` is explicitly set. Restart after environment changes. A key alone does not enable cloud inference. In-app configuration takes precedence. Choose **Disable AI** to remove the saved key and disable inference, or **Use server settings** to resume the environment defaults.

In-app provider keys are encrypted using the local vault key. They are not returned by the UI or included in portable backups. For dictation use the iPhone keyboard or a separate Whisper-compatible service; the Claude integration does not transcribe audio.

### AI overview

The Overview greeting starts with a local summary. With a provider connected, choose **Generate AI overview** for the selected day. A colored quote line, **AI overview** label and timestamp identify the result. Use the refresh icon to update it after a sync. Manual cloud requests require confirmation.

Under **Settings → AI overview**, change or replace the entire system prompt and choose **Save overview**. **Restore default** puts the original four-to-five-sentence instructions back in the editor; save to apply them. The prompt is part of your profile and backups. It applies to the next overview, not Coach chat or training plans.

Automatic generation is optional. Enabling it authorizes one attempt per day with the selected provider and model when you open today's Overview with readings. Changing providers resets permission. Refreshing the page or visiting older dates doesn't repeat the call. If generation fails, you can retry manually. Cloud calls may incur charges.

The model receives your prompt, the date, goals and units, daily readings, baselines, workout summaries and the preceding seven days' averages. It doesn't get profile name or birth date fields, raw files, routes, medical documents, journals, conversations or `memory.md`. Avoid putting identifying information in your prompt or goal. The vault caches up to seven summaries separately from chat; the cache and automatic permission aren't included in backups.

### Coach data sharing

**Local stats** runs on your OpenHealth server. It can search your indexed records without an API key. Updating [memory.md](methods.md#coach) needs no background model call.

When you choose a model, expand **Context** before sending. The provider receives the question, units, goals, recent turns from the same conversation with compatible sharing settings and the same provider, and either your selections or summaries and matching examples. Daily metrics can include mood. Without selections the model can request a second call with results of up to three read-only lookups by record type, dates, text and measurement. These stay within your date and sharing choices. The model never receives database access. Each cloud message requires confirmation and can incur charges for up to two calls.

- **Selecting a record with `@` includes its details and notes**, even for journals and clinical records. Selections remain visible for follow-ups. Remove them to return to date search.
- With no selections, **Search notes, journals & health records** lets the model search private text, events, labs, panels and clinical record summaries. **Include memory.md excerpts** separately shares notes and profile context, including plan and source information.
- Long notes, workout steps and laps may be shortened. OpenHealth does not attach original file bytes, GPS tracks, provider keys, your profile name or your birth date. Text you enter or import can itself contain identifying information. Deleting local conversations does not remove copies held by a provider.

### Local services and network settings

- `OPENHEALTH_OFFLINE=1` disables cloud model APIs and device sync. Keep the Ollama and Whisper URLs unset for a strictly local, no-outbound installation. Links to references open only when clicked.
- `OPENHEALTH_OLLAMA`: [Ollama](https://docs.ollama.com/) origin, e.g. `http://127.0.0.1:11434` for a native install. Set `OPENHEALTH_MODEL` to an installed model (default `gemma3:4b`). Pick Ollama in Coach or the planner. Plans use a repeating model-generated week with local dates/progression; check the draft before saving.
- `OPENHEALTH_WHISPER`: base URL of a self-hosted service supporting `POST /v1/audio/transcriptions` with multipart audio and a `text` JSON response. Set `OPENHEALTH_WHISPER_MODEL` to the provider's installed model identifier. Microphone access requires a secure browser context and your permission.

For containers, `127.0.0.1` means the container itself. Use a reachable private service name or host address for model servers. Configure only destinations you trust. Requests can contain personal summaries, preferences, text or audio. OpenHealth doesn't retain audio uploads, but the receiving server may. Do not rely on generated advice for diagnosis, medication or other medical decisions.

## Ownership and backup

**Recovery key.** Anyone with this key can set a new passphrase. Use **Forgot passphrase? Use a recovery key** on the lock screen. A successful reset signs out other browsers and replaces the key. Save the replacement immediately. Changing a known passphrase does not replace the key. For an older vault or a lost key, go to **Settings → Manage vault** and confirm your current passphrase to create or replace it. There is no recovery service. Without either credential, restore a trusted backup into a fresh vault.

**Encrypted daily backups** are off by default. Choose **Settings → Encrypted backups → Set up daily backups** and save a separate backup passphrase somewhere safe. The first copy starts on the next scheduler tick (normally within 30 seconds). While the app runs it saves another every 24 hours, replacing the oldest of seven copies. Failed writes keep the previous file and retry after an hour. Refresh the status in Settings to see the latest result. **Download latest** to another device: the default folder is on the same disk as the vault. Turning off backups removes the saved backup key, not existing copies. Enabling them again starts a new set.

To restore an encrypted copy up to 500 MiB, create an empty vault and choose **Settings → Encrypted backups → Restore backup**. Supply the `.ohbackup` file, its original backup passphrase and the new vault's passphrase. For larger files, stop the app and run `python -m openhealth restore filename.ohbackup` (it prompts for the backup passphrase). Neither the vault passphrase nor the recovery key can decrypt a backup. Reconnect integrations after restoring.

**Unencrypted exports.** Use **Data sources → Files & export** for the ZIP backup, JSON records, derived CSV, individual original files or raw source rows. **Settings → Erase health data** removes local records, files and integration credentials and stops scheduled backups; it does not erase external accounts, existing backups or snapshots. Removing one imported row won't prevent it from being imported again.

The ZIP includes a readable `memory.md`. Restore rebuilds the profile from the saved notes, conversations and vault data, not from edits to this exported copy. Erasing health data clears Coach notes and conversations too.

For scripted ZIP exports, use the same environment as the app. Choose a new filename each time. Encrypt the archive before transferring it. Never sync the live database.

```bash
.venv/bin/python -m openhealth backup "openhealth-$(date +%Y%m%d-%H%M%S).zip"
```

On Windows (PowerShell):

```powershell
.\.venv\Scripts\python.exe -m openhealth backup "openhealth-$(Get-Date -Format yyyyMMdd-HHmmss).zip"
```

To restore a trusted backup: create a fresh vault, set a new passphrase and stop the app without importing anything. Then run `python -m openhealth restore <backup.zip>` with the new environment's Python. The restore requires an empty, disconnected vault; it checks original-file hashes. Restart and authorize COROS and your apps again.

**Storage:** password hashes use scrypt; only a digest of the random recovery key is stored. OAuth tokens, in-app model keys and the derived backup key are protected by the server-owned `vault.key`, which must stay with the live database. Scheduled copies encrypt the entire portable ZIP with AES-256-GCM and a scrypt-derived key. Live records, raw uploads, temporary ZIPs and manual exports are **not encrypted by OpenHealth**. Protect the entire directory, temporary storage and all copies. This is personal software, not a managed health-records service.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Install fails, or packages will not build | Use Python 3.11–3.14. From the checkout try `uvx --python 3.12 --from . openhealth` (uv downloads Python if needed). |
| "Address already in use" | Another copy is running, or the port is taken. Stop the other process or set `OPENHEALTH_PORT` and a matching `OPENHEALTH_ORIGIN`. |
| "Host does not match OPENHEALTH_ORIGIN" | The address in the browser must match `OPENHEALTH_ORIGIN` (scheme, host and port). On a loopback install both `localhost` and `127.0.0.1` are accepted, but each keeps its own sign-in. Behind a proxy, set the public HTTPS origin and preserve the Host header. |
| Cannot open it from a phone | `127.0.0.1` only works on the computer running the server. See [Your iPhone, home server or cloud VM](#your-iphone-home-server-or-cloud-vm). |
| Setup asks what name to use | Anything you like. It only personalises the greeting and never leaves your server. |
| Forgot the passphrase | Use the one-time recovery key on the lock screen. Without one, restore your latest backup into a new, empty vault. |
| COROS is connected but nothing shows | The first import takes a minute or two. **Data sources** shows *Last attempt*, *Latest measurement day* and how far the history import has reached. If the last sync finished without readings, open the COROS app on your phone so the watch uploads, then choose **Sync now**. |
| Only a few days of COROS history | The first import fetches 14 days, then the server walks backwards a month at a time while it stays running. Leave it running; a COROS rate limit pauses it for 30 minutes. |
| The dashboard looks stale | The server process must be running for automatic sync. Check **Data sources → Last attempt**. A recent attempt with an older *Latest measurement day* means COROS has nothing newer yet. |
| One day has no recovery, sleep or strain score | Scores are left empty rather than guessed when an input is missing. Recovery needs a sleep score plus three earlier readings from the same source within 28 days. Use **Data sources → Sync dates** to re-request that date. |
| Which COROS export should I import? | FIT. TCX and timed GPX also work but carry less detail. |
| A chart has gaps | Missing days are drawn as gaps, never as zero. Check **Data sources → Browse data** for that date. |
| A code change is not showing | Restart packaged or `uvx` runs. For a local checkout, run `uvx --refresh-package openhealth-tracker --from . openhealth` if necessary. Direct `python -m openhealth` runs serve JavaScript and CSS live; restart for Python changes. |
