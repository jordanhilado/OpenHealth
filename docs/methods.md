# Features and methods

## Features and limits

This is an independent, from-scratch implementation. It does not reproduce any commercial app's software or scoring models, is not medical advice, and makes no claim of equivalent accuracy.

| Area | What OpenHealth provides |
| --- | --- |
| Daily tracking | Recovery, sleep, strain, stress, energy bank, health monitor, activity details, trends, personal records, workouts and a mood journal. Overview shows rings for strain, recovery and sleep. Steps and Calories are stacked beside Biological age and fill from left to right as you approach your daily goals (10,000 steps and 1,000 active kcal unless changed in Settings). The greeting uses local readings or an optional [AI overview](setup.md#ai-overview). No Apple Watch app, proprietary widgets or smart alarm. |
| Custom analysis | Full-history date filters, trend charts, same-day or next-day comparisons, Pearson correlations, local statistical answers and optional model chat. Long histories go to the model as summaries, not every sample. Summaries are descriptive, not causal. |
| Journal | One entry a day: a mood from 1 to 5 and free-text thoughts. Mood can be charted against any other metric. |
| [Coach](#coach) | A side panel for local statistics or optional model chat, with `@` selections, saved conversations and one editable Markdown profile. |
| Cardio & strength | Reusable timed intervals and exercises, guided sessions, scheduling, volume, effort and cardio graphs. Build multi-week plans by goal, experience, days and time; review, edit, pause, resume, complete or remove future sessions. |
| Voice | Explicit recording in Coach goes to your configured Whisper-compatible server. Review the text before asking. No accuracy guarantee relative to iOS dictation. |
| Health records & biological age | Structured labs, reference intervals, documents and two independent research estimates below. No claim to reproduce any commercial blended score or to predict lifespan. |

### Coach

Open **Coach → New chat** or the sparkle button in any page header. On wide screens the panel stays beside the page while you navigate. **Ask Coach** on a daily reading, activity or planned session attaches that data for you.

- **Search history.** Ask “Which was my longest run in 2025?” or “Compare sleep and HRV over the past 30 days.” **All dates** also lets you set an inclusive range. Local stats use recorded values, not zeroes for missing days. A correlation requires at least five paired days with variation in both readings. Local replies are rule-based summaries, not general-purpose dialogue.
- **Focus on specific data.** Type `@` or tap **@**. Search by date, metric, activity name, sport or source. Pick up to 12 records, then **Done**. Use the arrow keys and Enter to select, Shift+Enter to keep choosing, or Escape to close the picker. **Days** includes merged readings like sleep and HRV. **Other** includes journal entries, plans, races, labs, panels and document notes. **Sources** shows individual daily and activity records before merging. Those can overlap.
- **Continue a conversation.** Selections replace date search until you remove them. Coach looks up each selection again when you send, so edits take effect. Remove a missing selection if the underlying record was deleted. The clock button and **Coach** both list conversations, pinned first. Reopen, pin, unpin, rename or delete a whole conversation there. Older single questions appear as separate chats.

**One memory document.** Open `memory.md` from the panel, the Coach page or **Settings → Coach memory**. Edit the Markdown notes or download the complete document. The other sections come from your saved goals, display and training preferences, scheduled workouts, completion and pause status, and the sources and dates of data in the vault. Change those facts in Settings, Training plan or Data sources, not in a second copy. Old memory notes and Markdown uploads are combined into the notes section; any archived originals remain under Files.

Coach saves explicit “Remember that …” requests and recognizes first-person statements such as “I prefer morning runs” or “I'm training for a 10K.” When you use a model, it can also select a first-person training preference from your message. Only your words are saved, never invented facts, model advice or imported text. Say “Forget …” with the same wording to remove a learned note, or edit it directly. Deleting a conversation removes notes learned only from it, not your edits, notes supported by another chat, or health records. Removing a note does not rewrite old messages.

For open-ended questions, see [model setup and sharing controls](setup.md#coach-data-sharing). Coach uses indexed data, not the contents of archived uploads. Verify any advice against the original records.

### How scores work

OpenHealth favors an available source score. With missing inputs it leaves a gap rather than simulating a measurement. See `openhealth/insights.py` and the metric detail dialogs.

- Sleep score is percent of goal capped at 100, multiplied by `0.8 + 0.2 × sleep efficiency` (minutes asleep divided by asleep plus recorded awake time).
- Recovery requires a sleep score and at least one comparable vital with three prior observations from the same source in 28 days. Weights: sleep 45%, HRV 35%, resting pulse 20%, renormalized over present values. Vital scores are bounded 0–100: `75 + 125 × (HRV / median − 1)` and `75 + 4 × (median resting pulse − resting pulse)`. These are transparent heuristics, not validated readiness predictions.
- Estimated session load is minutes × effort (1–10), falling back to `(average HR − 70) / 13` bounded to 1–10 or 3 without HR. Strain is `21 × (1 − exp(−effort / 320))`, taking the higher of steps/100 and summed session load (or exercise minutes × 3 when no sessions exist). Energy is recovery minus `55 × strain / 21` minus 20% of reported stress, bounded 0–100. No stress input, no energy estimate.
- **Movement age:** [Lu et al., MoveIt! Age](https://pmc.ncbi.nlm.nih.gov/articles/PMC12972362/) uses age, peak daily steps and their sample standard deviation over seven days. Add a birth date locally in **Health records → Biological age**. Uses completed calendar days only; requires seven consecutive positive totals from the same source. It cannot verify wear time. The model was not developed on COROS watches, and mobility, sensor placement or unusual activity can distort the output. A change in estimated years does not mean you aged that much.
- **Blood age:** [Levine et al.](https://pubmed.ncbi.nlm.nih.gov/29676998/) clinical PhenoAge, using the [original coefficients](https://github.com/dayoonkwon/BioAge/blob/master/R/phenoage_calc.R), not a DNA clock. Enter age at draw and all nine same-draw markers: `albumin` g/L, `creatinine` µmol/L, `glucose` mmol/L, `crp` mg/dL (strictly positive), `lymph` %, `mcv` fL, `rdw` CV %, `alp` U/L and `wbc` 10^9/L. Recognized lab names or LOINC codes with known units can prefill a draft by date. Ambiguous duplicates and unknown units stay blank. Verify units and collection times against the original before saving.

**Overview → Biological age** is the fourth pillar beside recovery, sleep and strain. Select it for details, dates and model inputs. It shows the movement estimate for the selected completed week when available, otherwise the latest blood panel on or before that day. The blue tick ring is decorative, not progress toward an age target. Without either estimate the card stays empty and links to setup.

Both age features are limited here to ages 20–85. They describe population associations, not an individual's true age, diagnosis or treatment. They are intentionally not combined. Do not use them to make medical decisions.

## Running and performance reports

Overview includes mini charts for **Running** and **Fitness & form**, each with its own range from six weeks to all history. The reports use responsive hand-drawn SVG with touch, pointer and keyboard inspection. Use the date picker to look back. Use the report's **Settings** to change thresholds and save the current controls; demo adjustments are temporary. **Settings → Appearance** switches every page between light, dark and matching the device (the default).

### Race predictor

**Running → Race predictor** (or **View details** on the Overview card) shows 5K, 10K, half marathon (21.0975 km) and marathon (42.195 km) finish times, paces, ranges and supporting evidence for the chosen date. Everything runs in the browser, without a model subscription or API key. Use **Log result** for official elapsed times. Results correct a matching imported recording without adding another workout to your load. To compare vendors, enter the pre-race forecasts you actually received; these are only used for comparison.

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

### Running form

**Running → Running form** follows how you run rather than how fit you are: cadence, stride length, ground contact, vertical oscillation, vertical ratio and left/right balance, one value per run.

- **Where the readings come from.** A watch records cadence on every run and, on models that support it, estimates ground contact, vertical oscillation and vertical ratio at the wrist. A foot pod changes what is measured and where. On the shoe, a [COROS POD 2](https://support.coros.com/hc/en-us/articles/45569234539540-POD-2-Advanced-Running-Metrics-Explained) measures pace, distance, cadence and stride length at the foot, indoors too, and records air temperature away from the skin. At the waist it measures ground contact, oscillation and ratio directly and adds left/right balance, which no wrist can measure. The pod's values replace the watch's in the same fields, so runs before and after adding one are not exactly comparable.
- **Sources.** The values are each run's averages from the watch read over Bluetooth, an original FIT file, or Garmin. A COROS cloud summary on its own carries none; open the activity for COROS's per-lap figures, or download its original file. When two recordings of one run exist, the second fills in whatever the first lacks.
- **Stride length** is the distance per step. When a recording does not state it, it is average speed divided by cadence. COROS calls vertical oscillation *stride height* and vertical ratio *stride ratio*.
- **Balance** is stored as the share of ground time on the left foot. Devices that write it in tenths or hundredths of a percent are converted, and a value outside 30–70% is not treated as a balance.
- **Ratings** use the bands COROS publishes for its pod. Ground contact: under 210 ms excellent, 210–240 very good, 240–270 good, 270–300 average, above that poor. Vertical oscillation: under 5 cm, 5–8, 8–12, 12–15. Vertical ratio: under 6%, 6–8, 8–10, 10–12. Balance within 50.5% on either foot is balanced; beyond 51.5% is far more time on one foot. A value is rated as displayed.
- **Comparisons.** The tiles compare the median of the last 30 days with the 90 days before. The chart draws each run and the same rolling median as the fitness report (±21 days and 4 runs, widening to ±70). Form follows pace, so **Form by pace** splits the runs in range into thirds by average pace and gives each third's medians; recordings slower than 1.5 m/s are left out of the split.
- An activity recorded with these readings also charts stride length, ground contact, vertical oscillation, balance and temperature over the run, and lists balance per lap. **Custom charts** offer the same averages per day, and Coach is given them with each run.
- A temperature is whatever the recording device measured. On the wrist it reads warm; a pod reads the air.

### Fitness & form

- Full history feeds the Performance Management Chart even when viewing a shorter interval. Daily stress sums `100 × hours × relative intensity²` per activity. Auto chooses power, then running pace, HR or RPE. Explicit models skip activities missing the required inputs; the chart reports coverage. Power uses a fourth-power mean of 30-second rolling means or average watts divided by FTP. Pace uses adjusted or average speed relative to threshold. HR uses `(HR − rest) / (threshold HR − rest)` floored at zero. RPE uses effort/7. Set your own thresholds; the initial values are not personal measurements.
- From zero, each daily [fitness (CTL)](https://help.trainingpeaks.com/hc/en-us/articles/204071884-Fitness-CTL) and fatigue (ATL) update is `previous + (load − previous) / days`, default 42 and 7 days. [Form (TSB)](https://help.trainingpeaks.com/hc/en-us/articles/204071764-Form-TSB) uses yesterday's CTL minus yesterday's ATL. Missing days act like rest. Event annotations stay private unless you include them in a model request.
- eFTP = 95% of the highest continuous 20-minute mean power in the preceding 90 days including today, tracked separately for running and cycling. The best recorded effort isn't necessarily maximal. This cycling field-test approximation is especially uncertain for running. You can override both thresholds. Displayed power zones update with the active threshold.
- **Trends → Custom charts** saves up to four synchronized series per chart from over 140 measurements and derived series, including sport splits and rolling totals. A series can be empty if your device doesn't provide it. Saved definitions always use current data.
