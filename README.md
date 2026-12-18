# OpenHealth

OpenHealth is a self-hosted web app for one person's health and training data. It runs as one Python process with SQLite and a responsive, no-build JavaScript UI. No subscription, hosted account, analytics, CDN, cloud database, AI service or background queue is required.

- **Private by default.** Everything stays in one folder on your own machine. Outbound requests (COROS, weather, research, AI) are optional and can all be switched off.
- **Try it before you commit.** The first page shows synthetic demo data. Creating your vault starts with no records, and demo data is never mixed in.
- **Bring your own data.** Connect COROS for automatic sync, or import FIT, TCX, GPX, Apple Health, Strava, Garmin, TrainingPeaks, CSV, JSON and FHIR files.
- **Transparent maths.** Recovery, sleep, strain, race predictions and running reports are documented heuristics you can read in this file and in the code.

## Contents

- [Quick start](#quick-start)
- [First run](#first-run)
- [Configuration](#configuration)
- [Your iPhone, home server or cloud VM](#your-iphone-home-server-or-cloud-vm)
- [Getting data out of COROS](#getting-data-out-of-coros)
- [File imports](#file-imports)
- [Steps, sleep and health history](#steps-sleep-and-health-history)
- [Running and performance reports](#running-and-performance-reports)
- [Personal API for your own apps](#personal-api-for-your-own-apps)
- [Features and limits](#features-and-limits)
- [Optional services](#optional-services)
- [Ownership and backup](#ownership-and-backup)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

## Quick start

You need **Python 3.12**. Newer or older interpreters are not tested, and the pinned dependencies in `requirements.txt` are resolved for 3.12. Check with `python3 --version`; if it prints something else, the uv route below downloads 3.12 for you.

Run every command from the project root (the folder that contains this README). The first install needs package access; after that the app works offline.

**With [uv](https://docs.astral.sh/uv/) (macOS, Linux or Windows, recommended):**

```bash
uv venv --python 3.12
uv pip sync requirements.txt
uv run --no-project python -m openhealth
```

**With plain Python on macOS or Linux:**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m openhealth
```

**With plain Python on Windows (PowerShell):**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m openhealth
```

The server prints its address and data folder, for example `OpenHealth: http://127.0.0.1:8787 | Data: /path/to/OpenHealth/data`. Open that address in a browser. Stop the server with Ctrl+C.

### Docker Compose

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
| `OPENHEALTH_OFFLINE` | `0` | `1` disables COROS, weather, research and cloud model requests. |
| `OPENHEALTH_AI_PROVIDER`, `OPENHEALTH_AI_MODEL`, `OPENHEALTH_AI_KEY` | unset | Server-side defaults for a model provider. See [Optional services](#optional-services). |
| `OPENHEALTH_AZURE_URL`, `OPENHEALTH_COMPATIBLE_URL` | unset | HTTPS base URL for Azure OpenAI or an OpenAI-compatible endpoint. |
| `OPENHEALTH_OLLAMA`, `OPENHEALTH_MODEL`, `OPENHEALTH_VISION_MODEL` | unset, `gemma3:4b`, `gemma3:4b` | Local Ollama origin and models. |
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

## Getting data out of COROS

[Build on COROS MCP](https://support.coros.com/hc/en-us/articles/53181619102996-Build-on-COROS-MCP) is a supported, self-service OAuth path for the authorizing account. It does not require approval for the [Partner API](https://support.coros.com/hc/en-us/articles/17085887816340-Submit-an-API-Application), a chatbot, or your COROS password in OpenHealth.

1. Pair and sync your COROS watch using the official COROS app. **Only data that reaches the COROS cloud can be polled.** OpenHealth cannot initiate the watch's Bluetooth transfer, improve its radio link, or see pending data on the watch. There is no webhook or two-way activity sync here.
2. Check the time zone in **Settings** against the COROS account. In **Data sources → Connect COROS**, select your account region, continue to COROS and authorize it there. OpenHealth registers the browser callback on your origin, uses authorization code + PKCE, and calls allowlisted read tools only. The provider's grant can be broader. Never paste a COROS password or token into OpenHealth.
3. The initial import requests 14 days, then the server works backwards through the rest of your COROS history one month at a time until it finds three empty months in a row. **Data sources** shows how far it has reached. A COROS rate limit pauses it for 30 minutes; it resumes after restarts and also runs for accounts connected before this feature existed. Days COROS pads with all-zero values (the watch wasn't worn) are skipped. The server polls every 30 minutes by default even with the browser closed. Change the interval or turn it off in **Settings**. Routine polls recheck yesterday and today; after downtime they can bridge up to 31 days. **Sync now** rechecks two days. **Sync dates** requests up to 31 days ending on any past date, internally split into seven-day windows. Availability depends on the account, region and provider.
4. Compare **last attempt**, **data last received** and **latest measurement day**. A successful poll can return unchanged readings. Expand a history row for counts, errors and original responses. If COROS itself is behind, check the phone first. If authorization expires, disconnect and reconnect. Disconnect stops polling and attempts token revocation; it never deletes historical records.

The [COROS tool catalog](https://github.com/coroslab/COROS-MCP/blob/main/docs/en/tools.md) includes both text and structured responses and can change. Daily health, sleep, HRV, workouts, EvoLab and wellness checks are mapped on a best-effort basis. Unknown responses are archived, not translated into fabricated values. **More data** requests additional individual read tools for raw archival, including high-resolution series, splits, routes, device information and training schedules. Use the tool's documented JSON arguments (usually dates as `YYYYMMDD`); use a returned cursor for another page. Embedded FIT files are also decoded when available. Only request files you want: COROS documents a shared 50-file quota per 24 hours. OpenHealth does not push workouts or edit your COROS account.

For second-by-second running analysis, use **Running → History → Get COROS FIT** for a date or **Get route & full recording** on an activity, or enable original FIT downloads in **Settings**. This is off by default. When enabled, synced run/ride dates without matching originals are requested newest-first, up to four dates per rolling 24 hours and five files per date, on top of any manual requests. Files may include other activities and GPS tracks. If the provider doesn't return a decodable attachment, inspect Sync history and import the original from Training Hub.

## File imports

Use **Data sources → Import files**. Select one or more files, up to 500 MiB each. ZIP archives are processed in memory/streams, not extracted to paths. Limits: 2 GiB expanded, 15,000 members, 64 MiB per non-Apple-XML member. An unsuccessful file rolls back its changes. Each supported import stores the original upload by SHA-256, including unknown fields and any GPS tracks.

- [COROS Training Hub](https://support.coros.com/hc/en-us/articles/25002333092500-Requesting-a-Bulk-Export-of-COROS-Data): **Activity List → Export Data → FIT** (preferred: it carries the most detail) or TCX. Import the archive or individual files. Timed GPX tracks also work. Activity summaries, heart rate, route and elevation previews depend on what was recorded. The original file, not the downsampled preview, is the authoritative recording.
- [Apple Health](https://support.coros.com/hc/en-us/articles/360041549551-Connecting-Apple-Health-with-COROS-App): enable desired COROS categories, then in Health on iPhone choose the profile picture → **Export All Health Data**. Import the ZIP or `export.xml`. Steps, distances, energy, sleep stages, pulse, SDNN HRV, other supported measurements and workouts are summarized. Not every COROS field is sent to Health. The web app cannot access HealthKit in the background. The ZIP can contain **all** your Health data, including unsupported records. Keep it private.
- Labs: upload a FHIR JSON Bundle or individual resource. Dated numeric Observation quantities and supported clinical summaries are indexed. Unsupported resources remain in an accepted original. In **Health records → Documents**, store PDF, text, images, XML or JSON without sending them to a model. Scans/PDFs aren't automatically transcribed; use structured data or manual values.
- UTF-8 CSV with a header or a JSON array of records. `day` is local `YYYY-MM-DD`; `date` is an alias. A row without `kind` is daily unless it contains `sport`. Use an `external_id` for stable workout updates. Never fill unknown readings with zeros.

```csv
day,steps,sleep,deep,rem,hrv,rhr,stress,spo2
2026-04-10,8040,472,82,113,56,52,26,98
```

```csv
kind,day,title,value,unit,low,high
lab,2026-04-10,Albumin,4.1,g/dL,3.5,5.0
```

Daily fields: `steps`, `hrv` (ms), `rhr`/`hr` (bpm), `sleep`/`deep`/`rem`/`light`/`awake`/`exercise` (minutes), `sleep_score`/`recovery`/`stress` (0–100), `spo2` (%), `respiration` (breaths/min), `weight` (kg), `vo2` (ml/kg/min), `distance` (km), `kcal` (active), `glucose` (mg/dL), `load` (device units). Activity fields: `sport`, `duration` (minutes), optional `time` (local HH:MM:SS), `title`, `distance` (km), `avg_hr`, `max_hr`, `kcal`, `elevation` (m), `cadence`, `power` (W), `effort` (1–10), `load`, `note`. CSV/JSON also support `kind=lab`, `panel`, `record` or `meal`; see `openhealth/model.py` for the contract. Round-trip the **ZIP**, not the derived reports.

Import files and the personal API always use the metric units listed above, whatever **Settings → Display → Units** shows on screen.

**Merging:** Later values for the same date and source update only supplied daily fields. Manual readings win, then COROS, then file/app data and Apple Health; inspect raw rows to see alternatives. Apple daily totals use one source per field, preferring COROS, and overlap in sleep intervals is counted once. Counts are not equivalent to Apple's proprietary device prioritization. Equivalent sports on the same day from different sources within 60 seconds of the same start are treated as one workout. If a start time is absent, duration and distance must closely match. This is a heuristic: inspect **Browse data** before removing an unexpected match. Changing the time zone does not retroactively re-date existing records.

### Historical workout data

For these providers **download your own exports**, then choose **Running → History → Import files**. These are not background account connections. Summary rows add volume and can contribute to training load, not steady-stream analysis. Where activities match across sources, OpenHealth favors records with steady streams or power data. Reimport old originals to regenerate stream-derived fields.

- [Strava](https://support.strava.com/en-us/articles/15401919-how-do-i-export-my-strava-data): request your account archive or use Export Original. The English `activities.csv` index is matched to FIT, TCX, GPX and gzip-compressed originals by filename. Avoid uploading unnecessary personal documents: the entire original ZIP is archived locally.
- [Garmin Connect](https://support.garmin.com/en-US/?faq=W1TvTPW8JZ6LfJSfK512Q8): use Export Original or the activity FIT files in the uploaded-files portion of your data export. Unpack nested ZIPs first. English activity summary CSV is also supported. Choose the correct distance units for Garmin CSV or Strava CSV with a single distance column. A second distance column in standard Strava exports is interpreted as meters.
- [TrainingPeaks](https://help.trainingpeaks.com/hc/en-us/articles/204985370-Data-Export): export workout files in batches of up to 12 months, or a CSV with `WorkoutDay`, `WorkoutType`, `TimeTotalInHours` and `DistanceInMeters`. Only completed workouts with a duration are used.

## Steps, sleep and health history

Tap **Steps**, **HRV** or **Sleep low** in Overview, or open **Trends**. Pick a day, rolling week, month, three months, year, all history or an inclusive custom range. The arrows move through periods; tap a date to drill down. Daily totals include recorded zeroes, never invented zeroes for missing days. The steps panel shows total, average per recorded day, goal days and coverage. **CSV** downloads the selected daily values for the period. Day view can show hourly steps when available.

Choose **Sleep & heart** to align sleep duration, HRV and the lowest sleeping heart rate by wake-up date. Add, replace or remove metrics to compare up to four tracks on a shared timeline. Scroll the daily table to inspect readings and sources. The correlation panel supports same-day and next-day pairings.

- `sleep_hr_min` (bpm) is a source's explicitly labeled sleeping minimum or the lowest timestamped pulse during recorded asleep stages. OpenHealth excludes awake intervals. It never substitutes resting HR, the lowest pulse of the entire day or an arbitrary nighttime window. Sampling frequency affects this number.
- In **Settings**, opt into matching COROS sleep stages with detailed HR series. Then use **Data sources → Sync dates** to backfill. This makes additional calls and archives the replies. Unsupported formats or missing samples leave a gap rather than an invented minimum.
- Importing Apple Health XML with sleep and pulse samples computes the minimum across midnight, preferring the sleep device's pulse. Reimport existing exports to pick up the new fields. Apple step counts use the local hour of each sample's start. Only one source supplies a given day's total.
- You can enter the sleeping minimum manually, via CSV, or via the personal API. Daily JSON can include `step_hours`, a 24-element array of whole counts starting at local midnight, `null` for absent hours. The sum must match `steps` if both are supplied.


## Running and performance reports

Overview includes mini charts for **Running** and **Fitness & form**. The reports use responsive hand-drawn SVG with touch, pointer and keyboard inspection. Use the date picker to look back. Use the report's **Settings** to change thresholds and save the current controls; demo adjustments are temporary. **Settings → Appearance** switches every page between light, dark and matching the device (the default).

### Race predictor

**Overview → Race predictor → View details** shows 5K, 10K, half marathon (21.0975 km) and marathon (42.195 km) finish times, paces, ranges and supporting evidence for the chosen date. Everything runs in the browser, without a model subscription or API key. Use **Log result** for official elapsed times. Results correct a matching imported recording without adding another workout to your load. To compare vendors, enter the pre-race forecasts you actually received; these are only used for comparison.

**In plain English:** A recent race at a similar distance is the strongest clue. The predictor learns your slowdown over longer distances, checks recent training for faster continuous efforts and adjusts long-distance extrapolations for endurance. It learns from previous misses, not from other services' predicted times.

1. Start with the [Riegel relationship](https://pmc.ncbi.nlm.nih.gov/articles/PMC5000509/) `T2 = T1 × (D2/D1)^k`. The prior is 1.07. Comparable race pairs within 120 days adjust the exponent toward your observed median, with shrinkage and limits against outliers.
2. Emphasize confirmed races in the past year, with a 90-day weight half-life and more weight for similar distances. Check the most recent 120 days of runs and the strongest effort from each of up to three outings. Reimport timed originals to compute best continuous splits from 400 m through a marathon. Stops cost elapsed time; gaps over 30 seconds split recordings. When supported by enough speeds, estimate [critical speed](https://pmc.ncbi.nlm.nih.gov/articles/PMC7664951/) from a distance–time regression. Indoor and trail performances get less weight.
3. Changes in steady speed at comparable HR, VO₂ max and 20-minute power can adjust older results by up to 6%. Combine estimates in log time, limiting the effect of individual outliers. For longer projections, account for eight-week mileage, longest run and cardiac drift. Compare with previous errors at the same distance and shrink the correction toward zero when evidence is thin.
4. **How close were the estimates?** recreates each supported race using records dated strictly before race day. The displayed median absolute percentage error is retrospective, not a saved historical forecast. Vendor comparisons show only paired races. Results can change when you correct old data or thresholds. Sleep, HRV and recovery flags widen the approximate range, not the race target.

The weighting, corrections and ranges are OpenHealth heuristics, not the published studies' full models or calibrated confidence intervals. The estimate assumes a flat road and reasonable conditions. Short training history, easy-only efforts, missing uploads, GPS error, race conditions and fueling matter. No forecast is shown without a usable performance. There is no claim of greater accuracy than COROS or Strava without matched outcomes.

### Running

The report covers every recorded run up to the selected date. Choose pace at 135–175 bpm (default 150), heartbeats/mile or efficiency. Toggle treadmills and excluded runs independently. Expand the monthly table and methods below the mileage chart.

- Stream processing happens **before** route preview downsampling. Remove the first 300 seconds, pauses, gaps over 30 seconds, walking below 2 m/s, speeds over 12 m/s and missing/invalid HR. At least 8 remaining minutes are required. Drift needs 55 minutes and compares adjusted distance per heartbeat between equal-duration halves.
- Outdoors, use the supplied smoothed grade or a slope over about 50 meters, limited to ±45%. The [Minetti running-cost curve](https://doi.org/10.1152/japplphysiol.01177.2001) converts movement into equivalent flat speed. A supplied `grade_adjusted_distance` in meters scales the per-run curve. Without grade or altitude, flat terrain is assumed. Treadmill GAP equals raw speed. This isn't Strava's proprietary calibration.
- A time-weighted adjusted speed coefficient of variation above 16% flags an uneven effort. With 12 or more comparable outdoor runs, adjusted speed divided by HR above 86 bpm is screened at 4.5 scaled median absolute deviations. These are documented OpenHealth assumptions, not recovered hidden rules. Supplied report flags override estimates.
- With `v` = grade-adjusted m/s, `h` = steady HR, `H₀` = 86 by default and `T` = target HR: normalized seconds per mile = `1609.34 × (h − H₀) / (v × (T − H₀))`; beats per mile = `h × 1609.34 / (60 × v)`; efficiency = `v × 1.09361 × 60 / h`. H₀ can be changed or estimated from the outdoor least-squares intercept. It isn't your resting pulse.
- Start and now compare 90-day medians of eligible runs. The weekly trend expands from ±21 to ±70 days to find 4 runs; drift uses ±28 to ±63 days for 3 runs and compares 120-day medians. Dashed segments use expanded windows; gaps remain gaps. Pace and beats/mile axes are inverted so fitter is higher. Seasonal HR fits require 8 outdoor runs and read off only within the 10th–90th percentile speed range. Seasons are the four half-years (January–June, July–December) ending with the one that contains the selected date. Only events you save yourself are annotated on the charts.

For raw Strava-shaped JSON, provide `{"activity": {...}, "streams": {...}}` with `activity.start_date` (ISO with zone), `sport_type`, `name`, `distance` (meters), `moving_time` (seconds), and optional `workout_type` and `grade_adjusted_distance`. Streams may be keyed arrays, keyed `{ "data": [...] }` objects, or a list of `{ "type": "...", "data": [...] }`. Use strictly increasing elapsed seconds in `time` and equally long `heartrate`, `distance` or `velocity_smooth`, optional `altitude`, `grade_smooth`, `moving`, `watts` and `latlng` arrays. Personal API workouts can also contain `streams`. Raw API input is reduced, not archived; import a file if you need the original bytes.

If the precomputed report rows are available, import them as **JSON**, not executable HTML. Illustrative format only:

```json
{
  "RUNS": [["2025-04-12", 1, 12.5, 3.3, 3.0, 142, true, false, true, "Trail run"]],
  "DRIFT": [["2025-04-12", 95, 1.5, 12.5, true, true]],
  "WEEKS": [["2025-04-07", 28.1]]
}
```

`RUNS` = date, terrain (0 road, 1 trail, 2 treadmill), miles, GAP m/s, raw m/s, mean HR, steady, outlier, race, name. Duration is estimated from distance/raw speed. `DRIFT` = date, steady minutes, drift %, miles, race, steady, matched by date and distance. `WEEKS` = Monday and total miles, overriding the report subtotal without adding its runs twice. The demo is generated independently. Exact comparisons require the original rows, flags, date range and H₀.

### Fitness & form

- Full history feeds the Performance Management Chart even when viewing a shorter interval. Daily stress sums `100 × hours × relative intensity²` per activity. Auto chooses power, then running pace, HR or RPE. Explicit models skip activities missing the required inputs; the chart reports coverage. Power uses a fourth-power mean of 30-second rolling means or average watts divided by FTP. Pace uses adjusted or average speed relative to threshold. HR uses `(HR − rest) / (threshold HR − rest)` floored at zero. RPE uses effort/7. Set your own thresholds; the initial values are not personal measurements.
- From zero, each daily [fitness (CTL)](https://help.trainingpeaks.com/hc/en-us/articles/204071884-Fitness-CTL) and fatigue (ATL) update is `previous + (load − previous) / days`, default 42 and 7 days. [Form (TSB)](https://help.trainingpeaks.com/hc/en-us/articles/204071764-Form-TSB) uses yesterday's CTL minus yesterday's ATL. Missing days act like rest. Event annotations stay private.
- eFTP = 95% of the highest continuous 20-minute mean power in the preceding 90 days including today, tracked separately for running and cycling. The best recorded effort isn't necessarily maximal. This cycling field-test approximation is especially uncertain for running. You can override both thresholds. Displayed power zones update with the active threshold.
- **Custom charts** saves up to four synchronized series per chart from over 140 measurements and derived series, including sport splits and rolling totals. A series can be empty if your device doesn't provide it. Saved definitions always use current data.

## Personal API for your own apps

In **Data sources → Personal API**, issue a distinct read, write or read/write token per trusted app. Store it in the iOS Keychain or another protected client store. It is shown once, stored as a digest, and revocable. Never bundle a token inside a distributed app. Use `Authorization: Bearer <token>` over HTTPS. There is no cross-origin browser grant.

- `GET /api/v1/entries?kind=activity&from=2026-04-01&to=2026-04-30&limit=100&offset=0` returns source daily/activities as a JSON array. Notes, raw files, GPS previews, labs, profile, journal and chat are not part of this grant.
- `GET /api/v1/days?from=2026-04-01&to=2026-04-30` returns merged daily measurements, their sources and available estimates. Date bounds are inclusive; the default page size is 100, max 1,000. Increment `offset` for subsequent pages.
- `POST /api/v1/ingest` with `Content-Type: application/json` accepts the example below. Send absolute daily totals, not increments. The source is named for the app. Reuse `external_id` for a corrected workout. The response reports `added`, `changed`, `unchanged`; failed batches are rolled back.

```json
{
  "days": [{"day":"2026-04-10","steps":8070,"sleep":471,"rhr":54}],
  "activities": [{"day":"2026-04-10","external_id":"run-42","time":"08:32:00","sport":"Running","duration":32.5,"distance":5.2}]
}
```

For example, an iPhone Shortcut can read the health samples you permit, aggregate a local day's step count, and use **Get Contents of URL** to POST a `days` array with a write-only token. Check the automation's sharing settings; do not share an embedded token.

## Features and limits

This is an independent, from-scratch implementation. It does not reproduce any commercial app's software or scoring models, is not medical advice, and makes no claim of equivalent accuracy.

| Area | What OpenHealth provides |
| --- | --- |
| Daily tracking | Recovery, sleep, strain, stress, energy bank, health monitor, activity details, trends, personal records, workouts, nutrition, hydration, habits and cycle journal. No Apple Watch app, proprietary widgets or smart alarm. |
| Custom analysis | Full-history date filters, trend charts, same-day or next-day comparisons, Pearson correlations, local statistical answers and optional model chat. Long histories go to the model as summaries, not every sample. Summaries are descriptive, not causal. |
| Accountability | Check-ins, streaks, local focus, daily/weekly/monthly report prompts, a due banner on Overview and an optional repeating calendar reminder in Journal. Import the downloaded ICS in your calendar for alerts when the app is closed. Editing an imported event is separate. |
| Coaching & memory | Optional Claude, other model APIs or Ollama with recent same-provider turns, goals and selected history. Save notes and TXT/Markdown memory. Only send excerpts with the memory box checked. No lab panels or clinical attachments are included. |
| Research & forecasts | Explicit searches return references via Europe PMC with PubMed links. City lookup, current conditions and a seven-day forecast use Open-Meteo. No background location or map requests. |
| Cardio & strength | Reusable timed intervals and exercises, guided sessions, scheduling, volume, effort and cardio graphs. Build multi-week plans by goal, experience, days and time; review, edit, pause, resume, complete or remove future sessions. |
| Food & meal planning | Manual logs, macro totals, editable photo/text estimates with a configured model, local menus and optional model-designed weekly meal ideas. Templates are examples, not a complete diet. Check portions and allergens. |
| Voice | Explicit recording in Coach goes to your configured Whisper-compatible server. Review the text before asking. No accuracy guarantee relative to iOS dictation. |
| Health records & biological age | Structured labs, reference intervals, documents and two independent research estimates below. No claim to reproduce any commercial blended score or to predict lifespan. |

### How scores work

OpenHealth favors an available source score. With missing inputs it leaves a gap rather than simulating a measurement. See `openhealth/insights.py` and the metric detail dialogs.

- Sleep score is percent of goal capped at 100, multiplied by `0.8 + 0.2 × sleep efficiency` (minutes asleep divided by asleep plus recorded awake time).
- Recovery requires a sleep score and at least one comparable vital with three prior observations from the same source in 28 days. Weights: sleep 45%, HRV 35%, resting pulse 20%, renormalized over present values. Vital scores are bounded 0–100: `75 + 125 × (HRV / median − 1)` and `75 + 4 × (median resting pulse − resting pulse)`. These are transparent heuristics, not validated readiness predictions.
- Estimated session load is minutes × effort (1–10), falling back to `(average HR − 70) / 13` bounded to 1–10 or 3 without HR. Strain is `21 × (1 − exp(−effort / 320))`, taking the higher of steps/100 and summed session load (or exercise minutes × 3 when no sessions exist). Energy is recovery minus `55 × strain / 21` minus 20% of reported stress, bounded 0–100. No stress input, no energy estimate.
- **Movement age:** [Lu et al., MoveIt! Age](https://pmc.ncbi.nlm.nih.gov/articles/PMC12972362/) uses age, peak daily steps and their sample standard deviation over seven days. Add a birth date locally in **Health records → Biological age**. Uses completed calendar days only; requires seven consecutive positive totals from the same source. It cannot verify wear time. The model was not developed on COROS watches, and mobility, sensor placement or unusual activity can distort the output. A change in estimated years does not mean you aged that much.
- **Blood age:** [Levine et al.](https://pubmed.ncbi.nlm.nih.gov/29676998/) clinical PhenoAge, using the [original coefficients](https://github.com/dayoonkwon/BioAge/blob/master/R/phenoage_calc.R), not a DNA clock. Enter age at draw and all nine same-draw markers: `albumin` g/L, `creatinine` µmol/L, `glucose` mmol/L, `crp` mg/dL (strictly positive), `lymph` %, `mcv` fL, `rdw` CV %, `alp` U/L and `wbc` 10^9/L. Recognized lab names or LOINC codes with known units can prefill a draft by date. Ambiguous duplicates and unknown units stay blank. Verify units and collection times against the original before saving.

**Overview → Biological age** is the fourth pillar beside recovery, sleep and strain. Select it for details, dates and model inputs. It shows the movement estimate for the selected completed week when available, otherwise the latest blood panel on or before that day. The blue tick ring is decorative, not progress toward an age target. Without either estimate the card stays empty and links to setup.

Both age features are limited here to ages 20–85. They describe population associations, not an individual's true age, diagnosis or treatment. They are intentionally not combined. Do not use them to make medical decisions.

## Optional services

The app, forecasts and local statistics do not require a paid key. Remote model providers may charge for usage. The app never automatically switches to another provider after an error.

### Claude and other model APIs

1. For Claude Max, consult [Anthropic's API credits guide](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans). Eligible subscribers can link a Console organization under [Claude Settings → Billing](https://claude.ai/settings/billing). Check the organization's credit balance, renewal and auto-reload settings. Chat limits are separate from API usage.
2. Create a key in the linked [Claude Console](https://platform.claude.com/settings/keys). On your own trusted HTTPS or loopback instance go to **Settings → Connect AI → Claude (Anthropic)**. Enter the key, a model ID available to your account and the vault passphrase. Save. Never share the key in chat or commit it.
3. Select Claude explicitly in Coach or a planner, or use **Nutrition → AI food log**. Each cloud request needs confirmation. Images require a vision model and plans need structured JSON support. Check generated drafts before saving. The race predictor does not send workouts to Claude.

OpenHealth supports the direct Anthropic Messages API, Google Gemini, OpenAI, Mistral, xAI, Groq, DeepSeek, OpenRouter and configurable Azure OpenAI / OpenAI-compatible chat endpoints. Model IDs and features depend on your account. For the last two, set `OPENHEALTH_AZURE_URL` or `OPENHEALTH_COMPATIBLE_URL` on the server to an HTTPS base including the version path (e.g. `https://your-resource.openai.azure.com/openai/v1`); the app adds `/chat/completions`. No custom destination can be supplied by the browser.

As an alternative to the form, set `OPENHEALTH_AI_PROVIDER=anthropic`, `OPENHEALTH_AI_MODEL=claude-sonnet-5-5` and `OPENHEALTH_AI_KEY` on the server. Compose reads those variables from an untracked `.env`. Direct Python runs also accept `ANTHROPIC_API_KEY` when `OPENHEALTH_AI_PROVIDER=anthropic` is explicitly set. Restart after environment changes. A key alone does not enable cloud inference. In-app configuration takes precedence. Choose **Disable AI** to remove the saved key and disable inference, or **Use server settings** to resume the environment defaults.

In-app provider keys are encrypted using the local vault key. They are not returned by the UI or included in portable backups. Coach requests include the question, selected summaries, recent log details and recent chat with that provider. Memory excerpts require an additional opt-in. For dictation use the iPhone keyboard or a separate Whisper-compatible service; the Claude integration does not transcribe audio.

### Local services and network settings

- `OPENHEALTH_OFFLINE=1` disables cloud model APIs, COROS, weather and public research requests. Keep the Ollama and Whisper URLs unset for a strictly local, no-outbound installation. Links to references open only when clicked.
- `OPENHEALTH_OLLAMA`: [Ollama](https://docs.ollama.com/) origin, e.g. `http://127.0.0.1:11434` for a native install. Set `OPENHEALTH_MODEL` and `OPENHEALTH_VISION_MODEL` to installed models (default `gemma3:4b`); image input requires a vision-capable model. Pick Ollama in Coach or the planner. Plans use a repeating model-generated week with local dates/progression; check the draft before saving.
- `OPENHEALTH_WHISPER`: base URL of a self-hosted service supporting `POST /v1/audio/transcriptions` with multipart audio and a `text` JSON response. Set `OPENHEALTH_WHISPER_MODEL` to the provider's installed model identifier. Microphone access requires a secure browser context and your permission.

For containers, `127.0.0.1` means the container itself. Use a reachable private service name or host address for model servers. Configure only destinations you trust. Requests can contain personal summaries, preferences, text, audio or meal photos. OpenHealth doesn't retain audio or meal image uploads, but the receiving server may. Do not rely on generated advice for diagnosis, medication or other medical decisions.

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

## Development

```bash
.venv/bin/python -m unittest discover -s tests -v
node --test tests/*.test.mjs
```

On Windows use `.\.venv\Scripts\python.exe` in place of `.venv/bin/python`. The Node tests (Node 22.7+) cover the dashboard, predictor, report maths and SVG output; Node is not needed in production. Python tests use disposable databases, synthetic files and simulated providers, not personal accounts.

Project layout:

| Path | Contents |
| --- | --- |
| `openhealth/__init__.py`, `__main__.py` | Flask app factory, routes, and the `serve` / `backup` / `restore` commands. |
| `openhealth/model.py`, `store.py`, `insights.py` | Input contract and validation, SQLite storage, and score calculations. |
| `openhealth/coros.py`, `ingest.py`, `overnight.py`, `running.py` | COROS sync, file importers, sleeping heart-rate matching and run stream processing. |
| `openhealth/providers.py`, `services.py`, `portable.py`, `sample.py` | Model providers, optional network services, backup/restore, and the synthetic demo data. |
| `openhealth/static/` | The whole web UI: `index.html`, ES modules per page, and three stylesheets. No build step. |
| `tests/` | Python `unittest` suites and Node tests for the browser modules. |

UI conventions:

- **Type scale.** Font sizes and weights come from the `--text-*` and `--w-*` tokens at the top of `openhealth/static/style.css`. Use a token rather than a pixel value. Sizes that scale with their container or their number (rings, unit suffixes, the largest statistics) are the only exceptions.
- **Colour.** Light values live in `:root` in `style.css`; `dark.css` only overrides tokens. Use the tone classes (`teal`, `blue`, `purple`, `orange`, `rose`, `neutral`) instead of new colours.
- **Fonts.** The interface uses Nunito, a variable font served from `openhealth/static/fonts` under the SIL Open Font License, with semibold as the body weight. Nothing is loaded from a font service; the device's system font is the fallback.
- **Units.** Values are stored in metric. Convert only for display with the helpers in `ui.js`. Durations are shown as hours and minutes.
- **No inline scripts or third-party assets.** The Content-Security-Policy is `default-src 'self'`.

Dependency pins in `requirements.txt` are generated from `requirements.in` with `uv pip compile --python-version 3.12 --universal --no-emit-index-url requirements.in -o requirements.txt`. `GET /healthz` checks that the web process responds, not whether COROS has new data.

Optional mobile checks: in a test environment with the app requirements and `playwright` installed, run `python -m playwright install webkit` then `python -m unittest discover -s tests -p mobile_webkit.py -v`. This harness runs a disposable loopback vault at touch viewport sizes including 402 × 874 and 874 × 402 CSS pixels at 3×. It does not require API keys and is not a substitute for testing the exact Safari release, keyboard, home-screen mode or device hardware.

## License

MIT-licensed application code; see [LICENSE](LICENSE). Public weather data: [Open-Meteo](https://open-meteo.com/) and GeoNames. External services and optional model weights have their own terms.
