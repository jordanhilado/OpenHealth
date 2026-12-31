# Getting data in and out

## Getting data out of Garmin Connect (Personal API)

Garmin’s official [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/) lets individuals read their own Garmin Connect data without a Partner API application or storing a Garmin password in OpenHealth.

1. Sign in to [Garmin Connect Web](https://connect.garmin.com/), open **Profile & Account → Account Settings → Personal API Key**, choose **Create Key**, pick an expiration period, and copy the key.
2. In OpenHealth, go to **Data sources → Connect Garmin Connect** and paste the key. It is encrypted at rest with `vault.key`, never included in backups, and exchanged automatically for 24-hour Bearer tokens.
3. OpenHealth immediately imports the last 14 days (daily summaries, sleep stages/score, HRV, weight, and activities), then walks backwards through older history a month at a time in the background. You can download original `.fit` recordings per activity (**Get route & full recording**) or automatically for new runs and rides in **Settings → Device sync**.

## Getting data out of Intervals.icu

[Intervals.icu](https://intervals.icu/) aggregates activities and daily wellness from **Wahoo, Polar, Suunto, Zwift, Hammerhead, Amazfit/Zepp, Oura, WHOOP, COROS, Apple Health** and file uploads.

1. Open [intervals.icu/settings](https://intervals.icu/settings) → **Developer Settings** and copy your personal **API Key** (no OAuth app registration required).
2. In OpenHealth, open **Data sources → Connect Intervals.icu** and paste the key (your Athlete ID is auto-detected if left blank).
3. OpenHealth syncs daily wellness and activities on the configured schedule and can download original `.fit` files when Intervals.icu holds them.

## Multi-device source priority

When you connect more than one device or import overlapping files, OpenHealth never sums totals across devices. Manual entries always win, and **Settings → Source priority** lets you choose a preferred source per metric category (**Sleep**, **HRV & Resting HR**, **Steps & Active Energy**, **Weight & VO₂**, and **Workouts**).

## Getting data out of COROS

[Build on COROS MCP](https://support.coros.com/hc/en-us/articles/53181619102996-Build-on-COROS-MCP) is a supported, self-service OAuth path for the authorizing account. It does not require approval for the [Partner API](https://support.coros.com/hc/en-us/articles/17085887816340-Submit-an-API-Application), a chatbot, or your COROS password in OpenHealth.

1. Pair and sync your COROS watch using the official COROS app. **Only data that reaches the COROS cloud can be polled.** OpenHealth cannot initiate the watch's Bluetooth transfer, improve its radio link, or see pending data on the watch. There is no webhook or two-way activity sync here.
2. Check the time zone in **Settings** against the COROS account. In **Data sources → Connect COROS**, select your account region, continue to COROS and authorize it there. OpenHealth registers the browser callback on your origin, uses authorization code + PKCE, and calls allowlisted read tools only. The provider's grant can be broader. Never paste a COROS password or token into OpenHealth.
3. The initial import requests 14 days, then the server works backwards through the rest of your COROS history one month at a time until it finds three empty months in a row. **Data sources** shows how far it has reached. A COROS rate limit pauses it for 30 minutes; it resumes after restarts and also runs for accounts connected before this feature existed. Days COROS pads with all-zero values (the watch wasn't worn) are skipped. The server polls every 30 minutes by default even with the browser closed. Change the interval or turn it off in **Settings**. Routine polls recheck yesterday and today; after downtime they can bridge up to 31 days. **Sync now** rechecks two days. **Sync dates** requests up to 31 days ending on any past date, internally split into seven-day windows. Availability depends on the account, region and provider.
4. Compare **last attempt**, **data last received** and **latest measurement day**. A successful poll can return unchanged readings. Expand a history row for counts, errors and original responses. If COROS itself is behind, check the phone first. If authorization expires, disconnect and reconnect. Disconnect stops polling and attempts token revocation; it never deletes historical records.

The [COROS tool catalog](https://github.com/coroslab/COROS-MCP/blob/main/docs/en/tools.md) includes both text and structured responses and can change. Daily health, sleep, HRV, workouts, EvoLab and wellness checks are mapped on a best-effort basis. Unknown responses are archived, not translated into fabricated values. **More data** requests additional individual read tools for raw archival, including high-resolution series, splits, routes, device information and training schedules. Use the tool's documented JSON arguments (usually dates as `YYYYMMDD`); use a returned cursor for another page. Embedded FIT files are also decoded when available. Only request files you want: COROS documents a shared 50-file quota per 24 hours. OpenHealth does not push workouts or edit your COROS account.

For second-by-second running analysis, use **Running → History → Get COROS FIT** for a date or **Get route & full recording** on an activity, or enable original FIT downloads in **Settings**. This is off by default. When enabled, synced run/ride dates without matching originals are requested newest-first, up to four dates per rolling 24 hours and five files per date, on top of any manual requests. Files may include other activities and GPS tracks. If the provider doesn't return a decodable attachment, inspect Sync history and import the original from Training Hub.

## Reading a COROS watch directly over Bluetooth

> **Experimental.** This has been tried on one watch, a PACE 3, and a firmware update can break it. If you use the COROS app, the [COROS connection](#getting-data-out-of-coros) is simpler and more complete: it needs no Bluetooth and has no gaps in daily history. This route is for keeping your own copy without relying on COROS's cloud.

**COROS Watch** is a second, separate source that reads the watch itself, with no cloud in between: activities with their heart rate, pace and route samples, sleep stages, HRV, steps, heart rate and stress. It is unofficial, built on the protocol work in [CorosLink](https://github.com/JunAkerBuilds/CorosLink), and not affiliated with or endorsed by COROS. It has been tested on a PACE 3 only.

It needs the Bluetooth extra on the computer that talks to the watch: `pip install 'openhealth-tracker[watch]'`, or `uv pip install bleak` in a source checkout. The computer must be within a few metres of the watch.

1. **Connect.** In **Data sources → Connect COROS Watch**, enter your COROS email, password and account region. A watch only answers a device that holds its account's watch key, so the server signs in to COROS once, the way the phone app does, to fetch that key. The password is sent to COROS only and is not stored. The key is encrypted with `vault.key`. This sign-in can sign the COROS app on your phone out; sign back in there afterwards.
2. **Free the watch.** A watch talks to one device at a time and stops advertising while the phone's COROS app is connected. Turn off the phone's Bluetooth, or switch off Bluetooth for the COROS app in the phone's settings, then wake the watch.
3. **Sync.** Choose **Sync now** on the card. The first read takes the newest 3 MB of the watch's activity store, which takes about four minutes; later reads take only what was added. With automatic sync on, the server also reads the watch whenever it finds it nearby and free, and stays quiet when it does not.

**When the server is somewhere else** (a home server, Docker, a cloud VM), run the reader on a computer that is near the watch:

```bash
openhealth watch --server https://health.example.org
```

It asks once for a personal app token with read and write permission (**Data sources → Personal API**), keeps it in your user configuration folder, reads the watch and uploads what it found. Add `--every 30` to keep it running and read every 30 minutes; `--forget` removes the saved token. The watch key stays on the server: the command only relays the watch's sign-in challenge, which the server signs. Plain `http://` is accepted for `localhost` only. A token with both permissions can therefore read your watch for this vault, so create one for this purpose and revoke it when you stop using it.

What to expect:

- **It only reads.** It never sets the clock, sends weather or notifications, or confirms a transfer, so the COROS app still receives everything the next time it syncs.
- **Activities are complete; daily history can have gaps.** The watch keeps months of activities and each read continues where the last one stopped. Its daily history (steps, heart rate, sleep) is different: the watch starts that file again each time the phone app collects it, so anything recorded between a read here and the phone's next sync is seen by the phone only. OpenHealth reports a step total, a night's sleep or a daily average only for a stretch it read without a gap, and otherwise leaves the value out.
- **Some sports are read more fully than others.** Runs (outdoor, indoor, track), hikes, walks, pool swims, strength, gym cardio, snowboarding, jump rope, basketball and pickleball were checked against COROS's own figures for time, distance, heart rate and calories; runs also for laps, elevation and training load. Other sports get their time, heart rate, distance and samples, and their calories only when the watch's totals can be read with confidence. A custom sport is named Workout, and an activity you discarded on the watch is left out. A run's ground contact, vertical oscillation and vertical ratio are read second by second.
- **A foot pod's readings arrive through the watch.** A COROS POD 2 pairs with the watch, not with OpenHealth, and what it measures is saved inside the watch's activity: pace, distance, cadence and stride length from the shoe, or ground contact, vertical oscillation, vertical ratio and left/right balance from the waist. Balance and the pod's temperature are read where the format is expected to hold them, and have not yet been checked against a run recorded with a pod. When scanning for a watch, pods, heart rate straps and bike computers are ignored.
- **Use it alongside the COROS connection if you have both.** By default the COROS cloud source ranks above the watch, so a watch reading fills in only where the cloud has none. Change that in **Settings → Source priority**.
- **Originals are kept.** Each raw read is archived under **Files & export**.
- On a Mac, the program that starts OpenHealth must be allowed to use Bluetooth (**System Settings → Privacy & Security → Bluetooth**). Start it from Terminal and allow the prompt. If the system refuses, OpenHealth stops trying on its own and says so in the sync history. Set `OPENHEALTH_BLUETOOTH=0` on a server that should never try.

## File imports

Use **Data sources → Import files**. Choose Apple Health, Strava, Garmin Connect, TrainingPeaks or COROS for export instructions, or drop files directly. Select one or more files, up to 500 MiB each. ZIP archives are processed in memory/streams, not extracted to paths. Limits: 2 GiB expanded, 15,000 members, 64 MiB per non-Apple-XML member. An unsuccessful file rolls back its changes. Each supported import stores the original upload by SHA-256, including unknown fields and any GPS tracks.

- [COROS Training Hub](https://support.coros.com/hc/en-us/articles/25002333092500-Requesting-a-Bulk-Export-of-COROS-Data): **Activity List → Export Data → FIT** (preferred: it carries the most detail) or TCX. Import the archive or individual files. Timed GPX tracks also work. Activity summaries, heart rate, route and elevation previews depend on what was recorded. The original file, not the downsampled preview, is the authoritative recording.
- [Apple Health](https://support.coros.com/hc/en-us/articles/360041549551-Connecting-Apple-Health-with-COROS-App): enable desired COROS categories, then in Health on iPhone choose the profile picture → **Export All Health Data**. Import the ZIP or `export.xml`. Steps, distances, energy, sleep stages, pulse, SDNN HRV, other supported measurements and workouts are summarized. Not every COROS field is sent to Health. The web app cannot access HealthKit in the background. The ZIP can contain **all** your Health data, including unsupported records. Keep it private.
- Labs: upload a FHIR JSON Bundle or individual resource. Dated numeric Observation quantities and supported clinical summaries are indexed. Unsupported resources remain in an accepted original. **Health records → Documents** stores PDF, text, images, XML or JSON without sending the file to a model. Scans/PDFs aren't automatically transcribed. Use structured data or enter notes to make the details available to [Coach](methods.md#coach). Review [sharing controls](setup.md#coach-data-sharing) before including medical information in a model request.
- UTF-8 CSV with a header or a JSON array of records. `day` is local `YYYY-MM-DD`; `date` is an alias. A row without `kind` is daily unless it contains `sport`. Use an `external_id` for stable workout updates. Never fill unknown readings with zeros.

```csv
day,steps,sleep,deep,rem,hrv,rhr,stress,spo2
2026-04-10,8040,472,82,113,56,52,26,98
```

```csv
kind,day,title,value,unit,low,high
lab,2026-04-10,Albumin,4.1,g/dL,3.5,5.0
```

Daily fields: `steps`, `hrv` (ms), `rhr`/`hr` (bpm), `sleep`/`deep`/`rem`/`light`/`awake`/`exercise` (minutes), `sleep_score`/`recovery`/`stress` (0–100), `spo2` (%), `respiration` (breaths/min), `weight` (kg), `vo2` (ml/kg/min), `distance` (km), `kcal` (active), `glucose` (mg/dL), `load` (device units). Activity fields: `sport`, `duration` (minutes), optional `time` (local HH:MM:SS), `title`, `distance` (km), `avg_hr`, `max_hr`, `kcal`, `elevation` (m), `cadence`, `power` (W), `effort` (1–10), `load`, `note`. An activity may also carry `stats`, a set of extra averages: running form as `ground_contact` (ms), `vertical_oscillation` and `step_length` (mm), `vertical_ratio` (%) and `balance` (% of ground time on the left foot), plus `avg_temp` (°C). FIT files and the watch add these themselves, including second-by-second form for the activity's charts. CSV/JSON also support `kind=lab`, `panel` or `record`; see `openhealth/model.py` for the contract. Round-trip the **ZIP**, not the derived reports.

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

## Personal API for your own apps

In **Data sources → Personal API**, issue a distinct read, write or read/write token per trusted app. Store it in the iOS Keychain or another protected client store. It is shown once, stored as a digest, and revocable. Never bundle a token inside a distributed app. Use `Authorization: Bearer <token>` over HTTPS. There is no cross-origin browser grant.

- `GET /api/v1/entries?kind=activity&from=2026-04-01&to=2026-04-30&limit=100&offset=0` returns source daily/activities as a JSON array. Notes, raw files, GPS previews, labs, profile, journal, Coach memory and conversations are not part of this grant.
- `GET /api/v1/days?from=2026-04-01&to=2026-04-30` returns merged daily measurements, their sources and available estimates. Date bounds are inclusive; the default page size is 100, max 1,000. Increment `offset` for subsequent pages.
- `/api/v1/watch` is what `openhealth watch` uses to [read a COROS watch for this server](#reading-a-coros-watch-directly-over-bluetooth). It needs a read/write token and a connected COROS Watch, and lets the holder sign in to that watch when near it.
- `POST /api/v1/ingest` with `Content-Type: application/json` accepts the example below. Send absolute daily totals, not increments. The source is named for the app. Reuse `external_id` for a corrected workout. The response reports `added`, `changed`, `unchanged`; failed batches are rolled back.

```json
{
  "days": [{"day":"2026-04-10","steps":8070,"sleep":471,"rhr":54}],
  "activities": [{"day":"2026-04-10","external_id":"run-42","time":"08:32:00","sport":"Running","duration":32.5,"distance":5.2}]
}
```

### Apple Health shortcut

1. [Connect your phone over HTTPS](setup.md#private-phone-access-with-tailscale). In **Data sources → Apple Health shortcut**, open the guide on your iPhone or scan **Continue on your iPhone** from your computer. The QR code opens the guide; it does not sign you in, install a shortcut or carry a token.
2. On the phone, create a write-only token. Keep the displayed Authorization value private. Open the blank shortcut editor from the guide.
3. Use **Find Health Samples** for today's steps from one source, skip empty results and use **Calculate Statistics → Sum**. Format the local date as `yyyy-MM-dd`. Compare the sum with the source: adding phone and watch samples together can double-count.
4. In [Get Contents of URL](https://support.apple.com/guide/shortcuts/apd58d46713f/ios), choose **POST**, copy the HTTPS endpoint and set the `Authorization` header to the complete `Bearer …` value. Choose JSON with a `day` text field and `steps` number field, inserting those two variables. The single-day form `{"day":"2026-04-10","steps":8070}` is equivalent to a one-element `days` array.
5. Run once and review **Sync history**. Set a daily time in Shortcuts → Automation. The phone needs permission and a connection on each run. Treat the shortcut as private, use protected storage for the token, and never share it with the token embedded. Revoke access in **Personal API → Manage tokens**.
