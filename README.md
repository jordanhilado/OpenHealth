# OpenHealth

Self-hosted dashboard for your own health and training data. One Python process, SQLite, no build step, no account.

![The Overview page with demo data: strain, recovery, sleep, steps and calories rings, daily metrics, running and fitness charts, and race predictions](docs/screenshot.png)

- Recovery, sleep, strain and training load, with [the maths written down](docs/methods.md)
- Syncs with COROS, or imports FIT, TCX, GPX, Apple Health, Strava, Garmin, TrainingPeaks, CSV, JSON and FHIR
- Running reports and a race predictor that run in the browser
- A personal API for your own apps and shortcuts
- Optional AI coach (Claude, other model APIs or Ollama); everything else works offline
- Your data stays in one folder on your machine

## Quick start

Needs Python 3.12. With [uv](https://docs.astral.sh/uv/):

```bash
uv venv --python 3.12
uv pip sync requirements.txt
uv run --no-project python -m openhealth
```

With plain Python (on Windows, use `py -3.12` and `.\.venv\Scripts\python.exe`):

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m openhealth
```

With Docker:

```bash
docker compose up -d --build
docker compose exec openhealth cat /data/setup-code
```

Open <http://127.0.0.1:8787>. The first page is a demo with synthetic data. Choose **Use my data** to create your own vault; Docker also asks for the setup code printed above. There is no passphrase recovery, so save it in a password manager.

## Configuration

Day-to-day settings live in the app. The server reads these optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENHEALTH_DATA` | `data` | Folder for the database, key and uploads |
| `OPENHEALTH_ORIGIN` | `http://127.0.0.1:8787` | Exact browser origin; set it behind a reverse proxy |
| `OPENHEALTH_PORT` | `8787` | Port to listen on |
| `OPENHEALTH_BIND` | `127.0.0.1` | Listen address; keep it on loopback behind an HTTPS proxy |
| `OPENHEALTH_OFFLINE` | `0` | `1` disables every outbound request |

The AI, Ollama and Whisper variables are in [docs/setup.md](docs/setup.md#configuration).

## Backup

```bash
.venv/bin/python -m openhealth backup openhealth-backup.zip
.venv/bin/python -m openhealth restore openhealth-backup.zip
```

Restore needs a fresh, empty vault. OpenHealth does not encrypt health records on disk, so protect the data folder and every backup.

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
