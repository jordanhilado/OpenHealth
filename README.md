# OpenHealth

Self-hosted dashboard for your own health and training data. One Python process, SQLite, no build step, no account.

![The Overview page with demo data: strain, recovery and sleep rings, step and calorie goal cards, daily metrics, running and fitness charts, and race predictions](docs/screenshot.png)

- Recovery, sleep, strain and training load, with [the maths written down](docs/methods.md)
- Syncs with COROS, Garmin Connect (Personal API) and Intervals.icu (Wahoo, Polar, Suunto, Zwift, Oura, WHOOP & more) with zero developer API approval, reads a COROS watch directly over Bluetooth (experimental), or imports FIT, TCX, GPX, Apple Health, Strava, Garmin, TrainingPeaks, CSV, JSON and FHIR
- Running reports, running form from a watch or foot pod, and a race predictor that run in the browser
- [12 color themes](docs/setup.md#appearance) with light, dark and system modes
- A personal API for your own apps and shortcuts
- [Coach](docs/methods.md#coach): a side panel for your data, saved conversations and one editable `memory.md` profile
- Your data stays in one folder on your machine

## Quick start

**Windows or Mac:** look for a [signed desktop download](https://github.com/jordanhilado/OpenHealth/releases/latest). Install it, open OpenHealth, and your dashboard opens in your browser. No terminal, Python or Docker needed. [Choose the right installer](docs/setup.md#desktop). If there isn't a desktop release yet, use the source option below.

**From source on any computer:** install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run this to open the current main branch without Git or a separate Python install:

```bash
uvx --from https://github.com/jordanhilado/OpenHealth/archive/refs/heads/main.zip openhealth
```

Already have the source? In that folder, use `uvx --from . openhealth` instead.

**On an always-on computer:** use [a prebuilt image](docs/setup.md#docker-compose) after publication, or run these commands from the [downloaded and extracted](https://github.com/jordanhilado/OpenHealth/archive/refs/heads/main.zip) folder:

```bash
docker compose up --build --wait
docker compose exec openhealth cat /data/setup-code
```

Open <http://127.0.0.1:8787> on that computer. Explore the demo, then choose **Use my data**. For Docker, paste the one-time code from your terminal. Connect COROS or import a file in **Data sources**. Leave OpenHealth running for automatic sync.

See [installation options](docs/setup.md#installation) for no-clone installs, prebuilt images, plain Python and upgrades. Our distribution is **`openhealth-tracker`**; the PyPI name `openhealth` belongs to a different project.

**Want it on your phone?** Use [private Tailscale access](docs/setup.md#private-phone-access-with-tailscale), then **Settings → Connect your phone**. No public port or domain purchase is needed.

**No computer to leave on?** [Deploy to Render](https://render.com/deploy?repo=https://github.com/jordanhilado/OpenHealth) creates a **paid, publicly reachable** HTTPS service with a persistent disk. The host has access to the files. Review [the cloud setup and one-time code instructions](docs/setup.md#managed-hosting) before approving.

## Ask Coach

Open the sparkle button on any page, or choose **Ask Coach** on a workout or daily reading. Type `@` to select one or more records, then ask, for example, “How did my pace and heart rate compare?” Without attachments, Coach searches your history. **Coach** lists conversations you can resume, pin, rename or delete.

**Settings → Coach memory** opens `memory.md`. Edit your notes there or say “Remember that I prefer morning runs.” Settings, training plans and data sources stay in sync automatically.

Local statistics work without a key. For free-form chat, connect [Claude, another model API or Ollama](docs/setup.md#optional-services). Review the context before sending data to a model.

The Overview greeting can also summarize your day with AI. Choose **Generate AI overview** on the card, or use [Settings → AI overview](docs/setup.md#ai-overview) to edit the full system prompt and opt into daily generation.

## Configuration

Day-to-day settings live in the app. The server reads these optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENHEALTH_DATA` | Per-user app data | Folder for the database, key and uploads; [existing vaults](docs/setup.md#where-your-vault-lives) |
| `OPENHEALTH_ORIGIN` | `http://127.0.0.1:8787` | Exact browser origin; set it behind a reverse proxy |
| `OPENHEALTH_PORT` | `8787` | Port to listen on |
| `OPENHEALTH_BIND` | `127.0.0.1` | Listen address; keep it on loopback behind an HTTPS proxy |
| `OPENHEALTH_OFFLINE` | `0` | `1` blocks device sync, cloud models and desktop update checks. Leave Ollama and Whisper unset for no outbound requests. |

The AI, Ollama and Whisper variables are in [docs/setup.md](docs/setup.md#configuration).

## Backup

Save the one-time **recovery key** shown when you create your vault. It resets a forgotten passphrase; it is not a backup. Use **Settings → Encrypted backups** to turn on daily copies with a separate backup passphrase. Download a copy to another device.

For an **unencrypted** portable ZIP from the checkout:

```bash
uvx --from . openhealth backup openhealth-backup.zip
uvx --from . openhealth restore openhealth-backup.zip
```

Restore needs a fresh, empty vault. OpenHealth does not encrypt live health records on disk, so protect the data folder and every backup. [Recovery and restore instructions](docs/setup.md#ownership-and-backup).

## Docs

- [Setup and operation](docs/setup.md): phone and reverse-proxy access, AI providers, backup, troubleshooting
- [Getting data in and out](docs/data.md): COROS sync, file formats, the personal API
- [Features and methods](docs/methods.md): how every score, report and prediction is calculated
- [Development](docs/development.md): project layout and UI conventions

## Development

```bash
.venv/bin/python -m unittest discover -s tests
node --test tests/*.test.mjs
```

## License

[MIT](LICENSE). OpenHealth is not medical advice.
