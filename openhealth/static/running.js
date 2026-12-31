import { $, s, actions, forms, changes, api, button, small, link, icon, pill, cap, blank, tip, action, select, field, area, submit,
  esc, fmt, dayText, fullDate, dateSpan, dayField, items, modal, close, toast, mutate, owner, us, convert, unconvert, unitLabel, unitSuffix, amount,
  paceText, paceUnit, reportMetric, reportMetricUnit, pageTabs, group } from './ui.js'
import { loadGraphs } from './training.js'
import { races, raceForecast, raceComparison, clock, parseClock } from './predictions.js'
import { defaults, dayNumber, isoDay, runningReport, performanceHistory, metricNames,
  catalogue, customSeries, formMetrics, formReport, formRating } from './fitness.js'
import { queuePlot, scatterPlot, loadPlot, mileagePlot, seasonPlot, customPlot, formPlot, seriesColors } from './plots.js'

const settings = () => ({ ...defaults, ...s.db.profile.runner, ...s.runPrefs })
const cutoff = () => s.day > s.db.today ? s.db.today : s.day
const models = [['auto', 'Auto · best available'], ['power', 'Power'], ['hr', 'Heart rate'], ['pace', 'Pace'], ['rpe', 'Perceived effort']]
const sportOptions = [['all', 'All activities'], ['run', 'Running'], ['bike', 'Cycling']]
const timeRanges = [[42, '6W'], [90, '90D'], [180, '6M'], [365, '1Y'], [0, 'All']]
const loadKeys = [['ctl', 'Fitness', 'CTL'], ['atl', 'Fatigue', 'ATL'], ['tsb', 'Form', 'TSB']]
// Each chart keeps its own window, in days (0 is all history): the full reports and the two Overview cards.
const spans = { loadRange: 180, runRange: 0, formRange: 90, gaitRange: 180 }
const range = (key = 'loadRange') => s.filters[key] ?? spans[key]
const rangeButtons = (key = 'loadRange') => `<div class="ranges">${timeRanges.map(([v, t]) =>
  `<button class="${range(key) === v ? 'selected' : ''}" ${action('pm-range', `${key} ${v}`)}>${t}</button>`).join('')}</div>`
const spanText = key => ({ 42: 'Last 6 weeks', 90: 'Last 90 days', 180: 'Last 6 months', 365: 'Last year', 0: 'All history' })[range(key)]
const metricLabel = cfg => cfg.metric === 'pace' ? `Pace at ${cfg.target} bpm`
  : cfg.metric === 'beats' ? `Heartbeats per ${us() ? 'mile' : 'kilometer'}` : metricNames[cfg.metric]
const metricNumber = (value, cfg) => `<span class="sport-num">${reportMetric(value, cfg.metric, false)}</span>${value == null ? '' :
  `<small>${reportMetricUnit(cfg.metric)}</small>`}`
const legend = entries => `<div class="plot-key">${entries.map(([label, cls]) =>
  `<span><i class="${cls}"></i>${label}</span>`).join('')}</div>`
const runKey = () => legend([['Road', 'road'], ['Trail', 'trail'], ['Treadmill', 'treadmill'],
  ['6-week median', 'solid'], ['Wider window', 'dashed']])
const loadStats = last => `<div class="load-stats">${loadKeys.map(([key, title, short], i) =>
  `<div><span><i style="background:${seriesColors[i]}"></i>${title} <small>${short}</small></span>
    <b class="sport-num">${last && key === 'tsb' && last[key] > 0 ? '+' : ''}${fmt(last?.[key])}</b></div>`).join('')}</div>`
const noRuns = () => blank('run', 'Add a recorded run', 'Import a FIT, TCX or Strava stream with time, speed or distance, and heart rate. Summary-only runs count for mileage.', button('run-import', 'Get running data', 'upload'))
const noLoad = () => blank('trends', 'No load for this selection', 'Choose another model, add an effort rating or import workouts with pace, heart rate or power.', button('run-config', 'Load settings', 'settings'))
const dateRange = list => list.length ? `${dayText(list[0].day, { month: 'short', year: 'numeric' })} – ${dayText(list.at(-1).day, { month: 'short', year: 'numeric' })}` : 'No runs'

export function runnerCards() {
  const cfg = settings(), report = runningReport(s.db, cfg, cutoff()), pm = performanceHistory(s.db, cfg, cutoff())
  const latest = report.trend.findLast(p => p.value != null), week = report.weeks.at(-1)
  const from = range('runRange') ? dayNumber(cutoff()) - range('runRange') : -Infinity, recent = p => p.t >= from
  const shown = { ...report, visible: report.visible.filter(recent), trend: report.trend.filter(recent) }
  const used = report.used.filter(recent)
  const rows = range('formRange') ? pm.rows.slice(-range('formRange')) : pm.rows
  return `<div class="columns runner-cards">
    <article class="panel">${cap('Running fitness', report.visible.length ? rangeButtons('runRange') : '')}
    ${report.visible.length ? `<div class="runner-metric"><div><span>${metricLabel(cfg)}</span>
      <div>${metricNumber(latest?.value, cfg)}</div></div>
      <div><span>Week to date</span><div><b class="sport-num">${fmt(convert(week?.value, 'mi'))}</b><small>${unitLabel('mi')}</small></div></div></div>
      ${shown.visible.length ? queuePlot('Running fitness over time', w => scatterPlot(shown, cfg, w, false, true)) :
        '<p class="no-plot">No runs with a fitness reading in this range.</p>'}
      <div class="row card-foot"><small>${fmt(used.length)} trend runs · ${used.length ? dateRange(used) : spanText('runRange')}</small>${link('running', 'Full report')}</div>` :
      `<div class="empty"><b>${week ? `${fmt(convert(week.value, 'mi'))} ${unitLabel('mi')} this week` : 'Your running report'}</b>
        <p>Use recorded runs with heart rate for pace, efficiency and cardiac drift.</p>${link('running', 'View running fitness')}</div>`}</article>
    <article class="panel">${cap('Fitness & form', pm.counted ? rangeButtons('formRange') : '')}
      ${pm.counted ? `${loadStats(pm.latest)}
        ${queuePlot('Fitness, fatigue and form', w => loadPlot(rows, pm.events, w, true))}
        <div class="row card-foot"><small>${spanText('formRange')} · ${cfg.ctl}d fitness / ${cfg.atl}d fatigue</small>${link('fitness', 'View chart')}</div>` :
        blank('activity', 'Training balance', 'See long-term fitness, fatigue and form from your workout history.', link('fitness', 'Open chart'))}
    </article></div>`
}

const toolbar = tabs => `<div class="report-toolbar row">${tabs}
  <div class="actions">${button('run-import', 'History', 'upload', 'btn compact')}${button('run-config', 'Settings', 'settings', 'btn compact')}</div></div>`
function metricControls(cfg) {
  return `<div class="panel report-controls">
    <div class="metric-tabs">${Object.entries(metricNames).map(([id, name]) =>
      `<button class="${cfg.metric === id ? 'selected' : ''}" aria-pressed="${cfg.metric === id}" ${action('run-metric', id)}>${name}</button>`).join('')}</div>
    ${cfg.metric === 'pace' ? `<label class="target-control">Target heart rate
      <input type="range" min="135" max="175" step="5" value="${cfg.target}" data-change="target">
      <output>${cfg.target} bpm</output></label>` : ''}
    <div class="chips">${[['include_treadmill', 'Include treadmills in trend'], ['show_excluded', 'Show excluded runs']].map(([key, name]) =>
      `<label class="check"><input type="checkbox" data-change="run-flag" name="${key}" ${cfg[key] ? 'checked' : ''}>${name}</label>`).join('')}</div></div>`
}
function summaryCards(report, cfg) {
  const { start, now, change, speed, overlap } = report.summary
  if (!start) return ''
  const paceMode = cfg.metric === 'pace', efficiency = cfg.metric === 'efficiency'
  const better = efficiency ? change > 0 : change < 0
  const description = !change ? 'No change' : paceMode ? `${better ? 'faster' : 'slower'} · ${Math.abs(Math.round(speed))}% ${better ? 'more' : 'less'} speed`
    : efficiency ? `${better ? 'higher' : 'lower'} efficiency` : `${better ? 'fewer' : 'more'} beats per ${us() ? 'mile' : 'kilometer'}`
  const value = paceMode ? (change ? paceText(Math.abs(change) / 1.609344) : '0:00') : efficiency
    ? `${change > 0 ? '+' : ''}${convert(change, 'yd/min/bpm').toFixed(2)}` : fmt(Math.abs(convert(change, 'beats/mi')), 0)
  return `<div class="report-stats">${[[start, 'Start'], [now, 'Now']].map(([period, label]) => `
    <article class="panel"><span>${label} · ${period.n} runs</span><div>${metricNumber(period.value, cfg)}</div>
      <small>${dateSpan(period.from, period.to)}</small></article>`).join('')}
    <article class="panel ${better ? 'improved' : ''}"><span>Change</span><div><b class="sport-num">${value}</b></div><small>${description}</small></article></div>
    ${overlap ? '<small>The first and most recent 90-day windows overlap. More history will separate them.</small>' : ''}`
}
function seasons(report, cfg) {
  const fitAt = (f, sec) => {  // sec: pace in the displayed unit
    if (!f) return 'Not enough runs'
    const v = (us() ? 1609.344 : 1000) / sec
    return v < f.low || v > f.high ? 'No runs this fast' : `${Math.round(f.intercept + f.slope * v)} bpm`
  }
  return `<article class="panel report-panel">${cap('Heart rate vs. pace, by season')}
    <p>Steady outdoor runs · bpm vs. grade-adjusted pace per ${us() ? 'mile' : 'kilometer'}</p>
    ${report.periods.some(p => p.runs.length) ? queuePlot('Heart rate versus speed by season', w => seasonPlot(report.periods, cfg, w)) :
      blank('trends', 'No steady outdoor runs in these seasons', `The four half-year seasons run from ${dayText(report.periods[0].from, { month: 'long', year: 'numeric' })} to ${dayText(report.periods.at(-1).to, { month: 'long', year: 'numeric' })}.`)}
    <div class="season-grid">${report.periods.map(p => `<div class="season-chip">
      <b><i style="background:${p.color}"></i>${p.label}</b>
      <small>${p.runs.length} runs${p.fit ? ` · ${fmt(p.fit.intercept)} + ${fmt(p.fit.slope)} × m/s` : ''}</small>
      ${(us() ? [480, 420] : [300, 260]).map(sec => `<div>${paceText(sec / (us() ? 1.609344 : 1))}${paceUnit()} <span>${fitAt(p.fit, sec)}</span></div>`).join('')}</div>`).join('')}</div>
    <small>Fits require 8 runs and span each period’s 10th–90th percentile speeds only. No extrapolation.</small></article>`
}
function durability(report, cfg) {
  const { start, now, overlap } = report.driftStats
  const phrase = p => `${fmt(p.value)}% median drift · ${fmt(p.lowDrift * 100, 0)}% below 5% (${p.n} runs)`
  return `<article class="panel report-panel">${cap('Aerobic durability', pill(`${report.long.length} long runs`, 'blue'))}
    <p>Drop in grade-adjusted speed per heartbeat between equal halves of steady running.</p>
    ${legend([['Training', 'road'], ['Race', 'race'], ['0–5% reference band', 'band'], ['8-week median', 'solid']])}
    ${start ? `${queuePlot('Long run cardiac drift', w => scatterPlot(report, cfg, w, true))}
      <div class="drift-note"><span>First 120 days: <b>${phrase(start)}</b></span><span>Last 120 days: <b>${phrase(now)}</b></span></div>
      ${overlap ? '<small>These two 120-day windows overlap.</small>' : ''}` :
      blank('clock', 'No qualifying long runs', 'Requires at least 55 usable minutes after warm-up, with heart rate and speed throughout.')}</article>`
}
function methodology(report) {
  return `<article class="panel"><details class="report-detail"><summary>How this report works</summary>
    <p>Covers every recorded run up to the selected date. Mileage includes every recorded run with distance. Efficiency analysis requires at least 8 minutes after removing the first 5 minutes, gaps over 30 seconds, stops, speeds below 2 m/s and missing HR. Summary rows alone do not establish steady effort.</p>
    <p>Outdoors, the Minetti running-cost curve converts smoothed grades to equivalent flat speed. An available grade-adjusted distance scales the curve for that run. With no elevation or grade, flat ground is assumed (${report.used.filter(r => r.basis === 'flat').length} trend runs). Treadmill speed is unadjusted.</p>
    <p>Stream runs with time-weighted speed CV above 16% are uneven. With 12 comparable runs, unusually high or low adjusted speed per heartbeat above 86 bpm is flagged outside 4.5 scaled median absolute deviations. Supplied report flags take precedence.</p>
    <p>Fixed-HR pace rescales adjusted speed by (target − H₀) / (run HR − H₀). H₀ defaults to 86 bpm, not your resting HR. ${report.fit ? `Your outdoor fit has an intercept of ${fmt(report.fit.intercept)} bpm.` : 'At least 8 outdoor efforts at varying speeds are needed for an intercept.'} Heartbeats per mile uses HR × adjusted seconds per mile / 60. Efficiency is adjusted yards per minute divided by HR.</p>
    <p>The trend samples weekly, using ±21 days and at least 4 runs. Windows widen in one-week increments to ±70 days, then break. Drift uses ±28 to ±63 days and 3 runs. Wider windows are dashed. The first and last tiles compare 90 calendar days anchored to eligible runs. Seasons are the four half-years ending with the selected date.</p>
    <p>Of ${report.all.length} runs, ${report.noData} lack qualifying speed/HR data and ${report.noMiles} lack distance. ${report.all.filter(r => r.basis === 'report').length} use preprocessed report data. See docs/methods.md for assumptions, sources and import formats.</p>
    </details></article>`
}
function months(report, cfg) {
  return `<article class="panel"><details class="report-detail"><summary>Monthly breakdown · ${report.monthly.length} months</summary>
    <div class="table-scroll"><table><thead><tr><th>Month</th><th>Runs</th><th>${metricLabel(cfg)}</th><th>Median HR</th><th>Median GAP</th></tr></thead>
    <tbody>${report.monthly.map(m => `<tr><td>${dayText(m.month + '-01', { month: 'short', year: 'numeric' })}</td><td>${m.n}</td>
    <td>${reportMetric(m.value, cfg.metric)}</td><td>${fmt(m.hr)} bpm</td><td>${paceText(m.pace / 1.609344)} ${paceUnit()}</td></tr>`).join('')}</tbody></table></div>
    </details></article>`
}
export function running() {
  const cfg = settings(), report = runningReport(s.db, cfg, cutoff())
  const peak = report.weeks.reduce((max, point) => !max || point.value > max.value ? point : max, null)
  return `${toolbar(pageTabs('running'))}${metricControls(cfg)}${summaryCards(report, cfg)}
    <article class="panel report-panel">${cap('Running fitness over time', pill(`${report.used.length} of ${report.all.length} runs`))}
    <p>${metricLabel(cfg)} · ${dateRange(report.all)} · Up is fitter</p>${runKey()}
    ${report.visible.length ? queuePlot('Fitness scatter and rolling median', w => scatterPlot(report, cfg, w)) : noRuns()}
    ${report.noData ? `<small>${report.noData} runs lack the required steady readings. Import the original activity files for more detail.</small>` : ''}</article>
    ${seasons(report, cfg)}${durability(report, cfg)}
    <article class="panel report-panel">${cap('Mileage and fitness')}
    ${peak ? `<p>Peak week: <b>${fmt(convert(peak.value, 'mi'))} ${unitLabel('mi')}</b> · ${fullDate(isoDay(peak.t))}. All runs contribute, even without heart rate.</p>
      ${queuePlot('Weekly mileage and fitness on the same time axis', w => mileagePlot(report, cfg, w))}` : '<p>Import a workout with distance to see mileage.</p>'}</article>
    ${months(report, cfg)}${methodology(report)}`
}

// Running form: what a watch estimates at the wrist and a pod measures at the shoe or the waist.
const formNotes = {
  cadence: 'Steps per minute, averaged over each run. It rises with pace, so compare runs of a similar effort.',
  stride: 'Distance covered by each step: speed divided by cadence. A pod on the shoe measures both at the foot.',
  ground: 'Time each foot spends on the ground per step. Shorter usually goes with faster, more economical running.',
  osc: 'How far the body rises and falls with each step, which COROS calls stride height. Lower wastes less energy.',
  ratio: 'Vertical oscillation as a share of stride length, which COROS calls stride ratio. Lower is more efficient.',
  balance: 'Share of ground time on each foot, recorded only with a pod worn at the waist. Shaded: within 50.5% on either foot.',
}
const side = value => `L ${fmt(value, 1)} · R ${fmt(100 - value, 1)}`
function formText(key, value, unit = true) {
  if (value == null) return '—'
  const m = formMetrics[key]
  if (key === 'balance') return unit ? side(value) : `${fmt(value, 1)}%`
  const digits = m.unit === 'cm' && us() ? 1 : m.digits
  return `${fmt(convert(value, m.unit), digits)}${unit ? `${m.unit === '%' ? '' : ' '}${unitLabel(m.unit)}` : ''}`
}
function formTiles(report, key) {
  const { recent, before } = report, m = formMetrics[key]
  if (!recent && !before) return ''
  const number = p => key === 'balance' ? `<span class="sport-num">${fmt(p.value, 1)}</span><small>% left · ${fmt(100 - p.value, 1)}% right</small>`
    : `<span class="sport-num">${formText(key, p.value, false)}</span><small>${unitLabel(m.unit)}</small>`
  const tile = (label, p) => `<article class="panel"><span>${label}${p ? ` · ${p.n} runs` : ''}</span>
    <div>${p ? number(p) : '<b class="sport-num">—</b>'}</div>
    <small>${p ? formRating(key, p.value) ?? dateSpan(p.from, p.to) : 'No runs with this reading'}</small></article>`
  const change = recent && before ? recent.value - before.value : null
  const even = p => Math.abs(p.value - 50)
  const better = change == null ? false : key === 'balance' ? even(recent) < even(before) - .05 : m.lower && change < 0
  const amount = change == null ? '—' : key === 'balance' ? `${fmt(Math.abs(even(recent) - even(before)), 1)} pts`
    : `${change > 0 ? '+' : change < 0 ? '−' : ''}${formText(key, Math.abs(change))}`
  const meaning = change == null ? 'Needs runs in both periods' : key === 'balance'
    ? (Math.abs(even(recent) - even(before)) < .05 ? 'No change' : even(recent) < even(before) ? 'closer to even' : 'further from even')
    : !change ? 'No change' : `${change > 0 ? 'higher' : 'lower'} than the 90 days before`
  return `<div class="report-stats">${tile('Last 30 days', recent)}${tile('90 days before', before)}
    <article class="panel ${better ? 'improved' : ''}"><span>Change</span><div><b class="sport-num">${amount}</b></div><small>${meaning}</small></article></div>`
}
function formByPace(report) {
  if (!report.thirds.length) return ''
  const keys = Object.keys(formMetrics).filter(key => report.thirds.some(t => t.values[key] != null))
  return `<article class="panel report-panel">${cap('Form by pace')}
    <p>${spanText('gaitRange')}, split into thirds by average pace. Cadence, stride and ground contact all change with speed, so each third is compared with itself. Values are medians.</p>
    <div class="table-scroll"><table class="act-table"><thead><tr><th>Runs</th><th>Pace</th>${keys.map(key => `<th>${formMetrics[key].short || formMetrics[key].label}</th>`).join('')}</tr></thead>
    <tbody>${report.thirds.map(t => `<tr><td>${t.label} · ${t.n}</td>
      <td>${paceText(1000 / t.slow)} – ${paceText(1000 / t.fast)} ${paceUnit()}</td>
      ${keys.map(key => `<td>${formText(key, t.values[key])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></article>`
}
function formRuns(report) {
  const keys = Object.keys(formMetrics), list = report.shown.filter(r => keys.some(key => r[key] != null)).slice(-12).reverse()
  if (!list.length) return ''
  return `<article class="panel report-panel">${cap('Recent runs')}
    <div class="table-scroll"><table class="act-table"><thead><tr><th>Run</th><th>Pace</th>${keys.map(key => `<th>${formMetrics[key].short || formMetrics[key].label}</th>`).join('')}</tr></thead>
    <tbody>${list.map(r => `<tr><td><button class="run-link" ${action('activity', r.id)}><b>${esc(r.name)}</b><small>${dayText(r.day, { month: 'short', day: 'numeric', year: 'numeric' })}</small></button></td>
      <td>${r.speed ? `${paceText(1000 / r.speed)} ${paceUnit()}` : '—'}</td>
      ${keys.map(key => `<td>${formText(key, r[key])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></article>`
}
export function form() {
  const key = s.filters.formMetric || 'cadence', m = formMetrics[key]
  const report = formReport(s.db, cutoff(), key, range('gaitRange'))
  const lacking = report.runs.filter(r => Object.keys(formMetrics).every(name => r[name] == null)).length
  const opts = { text: (v, full) => formText(key, v, !!full), band: key === 'balance' ? [49.5, 50.5] : null }
  return `${toolbar(pageTabs('running'))}
    <div class="panel report-controls"><div class="metric-tabs">${Object.entries(formMetrics).map(([id, v]) =>
      `<button class="${key === id ? 'selected' : ''}" aria-pressed="${key === id}" ${action('form-metric', id)}>${v.label}</button>`).join('')}</div>
      ${rangeButtons('gaitRange')}</div>
    ${formTiles(report, key)}
    <article class="panel report-panel">${cap(`${m.label} over time`, pill(`${report.rows.length} of ${report.shown.length} runs`))}
      <p>${formNotes[key]}</p>${runKey()}
      ${report.rows.length ? queuePlot(`${m.label} per run and rolling median`, w => formPlot(report, opts, w)) :
        blank('run', `No runs with ${m.label.toLowerCase()} in this range`, key === 'balance'
          ? 'Balance is measured by a pod worn at the waist. It appears here after the first run recorded that way.'
          : 'Sync a watch, import the original activity file, or choose a longer range.', button('run-import', 'Get running data', 'upload'))}
      ${key === 'balance' && report.rows.length ? '<small>Shown as the left foot’s share. Above 50% is more time on the left.</small>' : ''}</article>
    ${formByPace(report)}${formRuns(report)}
    <article class="panel"><details class="report-detail"><summary>Where these readings come from</summary>
      <p>Each value is one run’s average, as recorded by the watch, the original activity file or the provider. Of ${report.runs.length} runs, ${fmt(report.counts.cadence, 0)} have cadence, ${fmt(report.counts.ground, 0)} ground contact, ${fmt(report.counts.osc, 0)} vertical oscillation and ${fmt(report.counts.balance, 0)} left/right balance. ${lacking ? `${fmt(lacking, 0)} have none of these: a summary-only import carries no running form.` : ''}</p>
      <p>A watch estimates ground contact, vertical oscillation and vertical ratio at the wrist. A pod on the shoe measures pace, distance, cadence and stride length at the foot, indoors as well, and records air temperature away from skin. Worn at the waist it measures ground contact, oscillation and ratio directly and adds left/right balance. Runs recorded before and after adding a pod are not exactly comparable.</p>
      <p>Stride length is the distance per step. When a recording does not state it, it is average speed divided by cadence.</p>
      <p>Ratings use the bands COROS publishes for its pod. Ground contact: under 210 ms excellent, 210–240 very good, 240–270 good, 270–300 average. Vertical oscillation: under 5 cm, 5–8, 8–12, 12–15. Vertical ratio: under 6%, 6–8, 8–10, 10–12. Balance within 50.5% on either foot is balanced, and beyond 51.5% is far more time on one foot.</p>
      <p>The tiles compare the median of the last 30 days with the 90 days before. The line is a rolling median over ±21 days and at least 4 runs, widening to ±70 days, where it is dashed.</p>
    </details></article>`
}

let cached
function forecast() {
  const day = cutoff()
  if (cached?.db !== s.db || cached.day !== day) cached = { db: s.db, day, report: raceForecast(s.db, day) }
  return cached.report
}
function predictedPace(p) {
  return `${paceText(p.seconds / p.km)} ${paceUnit()}`
}
export function forecastCard(detail = false) {
  const report = forecast()
  const content = report.predictions.map(p =>
    `<div class="finish"><b>${p.name}</b><strong>${clock(p.seconds)}</strong>
      <span>${p.seconds ? predictedPace(p) : 'No estimate'}</span>
      ${detail && p.seconds ? `<small>${clock(p.low)} – ${clock(p.high)}</small>${pill(p.support, 'neutral')}` : ''}</div>`).join('')
  return `<article class="panel forecast">${cap(detail ? 'Projected finish times' : 'Race predictor',
    detail ? button('race-result', 'Log result', 'plus', 'btn compact') : link('races', 'View details'))}
    <div class="finishes">${content}</div>
    <p class="footnote">${report.predictions.some(p => p.seconds) ?
      `Flat road · as of ${fullDate(report.end)} · ${report.raceCount} recent results and ${report.runCount} runs. ${detail ? 'Ranges describe estimate uncertainty, not guaranteed finish times.' : ''}` :
      'Log a recent race result or import timed runs with distance. No prediction is made from steps alone.'}</p></article>`
}

export function predictor() {
  const p = forecast()
  const comparison = [['coros', 'COROS'], ['strava', 'Strava']].map(([k, name]) => ({ name, ...raceComparison(p.errors, k) }))
  const scores = raceComparison(p.errors, 'seconds')
  const results = [...p.results].reverse()
  return `${toolbar(pageTabs('running'))}${forecastCard(true)}
    <article class="panel stack">${cap('How predictions work', pill('On this device'))}
      <p>Recent races matter most, especially at a similar distance. OpenHealth learns how much you slow down over longer races, starting with the Riegel time–distance formula. It checks that estimate against your best continuous efforts and steady pace at a comparable heart rate.</p>
      <p>For longer races, weekly distance, your longest run and late-run heart rate drift help temper optimistic estimates. Previous prediction errors can correct the next forecast. Sleep and recovery affect the displayed range, not the target pace.</p>
      <div class="model-facts">
        <span>Weekly distance · 8 weeks<b>${p.observed ? `${fmt(convert(p.weekly, 'km'))} ${unitLabel('km')}` : 'Limited history'}</b></span>
        <span>Longest run · 8 weeks<b>${p.longest ? `${fmt(convert(p.longest, 'km'))} ${unitLabel('km')}` : '—'}</b></span>
        <span>Fatigue exponent<b>${p.slope.toFixed(3)}</b></span>
        <span>Critical speed<b>${p.critical ? `${paceText(1000 / p.critical.speed)} ${paceUnit()}` : 'Not enough efforts'}</b></span>
        <span>Long-run drift<b>${p.drift != null ? fmt(p.drift) + '%' : '—'}</b></span>
        <span>Pace at 150 bpm<b>${p.aerobic ? `${paceText(1000 / p.aerobic)} ${paceUnit()}` : '—'}</b></span>
        <span>Median VO₂ max<b>${p.vo2 ? fmt(p.vo2) + ' ml/kg/min' : '—'}</b></span>
        <span>20-minute power · p85<b>${p.power ? fmt(p.power) + ' W' : '—'}</b></span>
      </div>
      ${p.flags.length ? tip(esc(p.flags.join(' '))) : ''}
      <details><summary>Model inputs and limits</summary><p>Rolling 120-day training history and 365 days of races. A confirmed time takes precedence over a matching activity. Critical speed is fitted to the distance–time curve when at least three efforts span short and long distances. The initial fatigue exponent is 1.07. It adapts to race pairs within 120 days.</p>
      <p>When comparable readings exist, changes in steady speed, VO₂ max and running power can adjust prior results by up to 6%. Use official elapsed times. Estimated workout durations and short efforts are not treated as finishes. Indoor and trail runs carry less weight. Heat, hills, fueling and incomplete uploads can change your actual finish. The range is a heuristic, not a statistical confidence interval.</p>
      <p><a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC5000509/" target="_blank" rel="noreferrer">Race distance and volume research</a> · <a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC7664951/" target="_blank" rel="noreferrer">Critical speed research</a></p></details>
    </article>
    <article class="panel stack">${cap('How close were the estimates?')}
      <p>${scores.count ? `<b>${fmt(scores.openhealth)}% median absolute error</b> over ${scores.count} past races.` : 'Add results at two or more dates to start measuring error.'} Each estimate is rebuilt with data dated before that race. No future result is included.</p>
      ${comparison.map(v => `<div class="row step"><b>${v.name}</b><span>${v.count ? `OpenHealth ${fmt(v.openhealth)}% vs. ${v.name} ${fmt(v.provider)}% · ${v.count} matched` : 'No paired forecasts yet'}</span></div>`).join('')}
      <small>Lower is better. Comparisons use the same races and the pre-race forecasts you enter, never invented competitor times.</small>
    </article>
    <article class="panel">${cap('Race history', button('race-result', 'Log result', 'plus', 'btn compact'))}
      ${results.map(r => {
        const error = p.errors.find(e => e.day === r.day && e.km === r.km)
        return `<div class="line-item"><div class="grow"><b>${esc(r.title || races.find(([km]) => r.km === km)?.[1] || 'Run')}</b>
          <small>${fullDate(r.day)} · ${fmt(convert(r.km, 'km'), 2)} ${unitLabel('km')} · ${r.inferred ? 'From activity' : 'Recorded finish'}</small>
          <small>${error ? `Prior estimate ${clock(error.seconds)} · ${fmt(Math.abs(error.seconds / r.seconds - 1) * 100)}% error` : 'No earlier estimate'}</small></div>
          <b>${clock(r.seconds)}</b><div class="actions">${small('race-result', r.inferred ? 'Confirm race time' : 'Edit finish', 'edit', r.id)}
          ${!r.inferred ? small('delete', 'Remove result', 'trash', r.id) : ''}</div></div>`
      }).join('') || blank('run', 'No recorded finishes', 'Add an official result to anchor the forecast.')}</article>`
}

actions['race-result'] = id => {
  if (!owner()) return
  const r = forecast().results.find(v => v.id === id)
  const km = races.find(([km]) => km === r?.km)?.[0] || 5
  const input = (k, name, value) => field(k, name, 'text', value ? clock(value) : '', `placeholder="MM:SS or H:MM:SS" autocorrect="off" ${k === 'seconds' ? 'required' : ''}`)
  modal('Race result', `<form class="stack" data-form="race-result" data-id="${esc(r && !r.inferred ? r.id : '')}">
    ${field('title', 'Race name (optional)', 'text', r?.title, 'maxlength="100"')}
    <div class="grid">${field('day', 'Race date', 'date', r?.day || cutoff(), `max="${s.db.today}" required`)}
    ${select('distance', 'Distance', races, km)}</div>
    ${input('seconds', 'Official elapsed finish time', r?.seconds)}
    <p>Optional: add forecasts recorded before this race to compare accuracy. They do not influence the model.</p>
    <div class="grid">${input('coros', 'COROS prediction', r?.coros)}${input('strava', 'Strava prediction', r?.strava)}</div>
    <small>Saved separately from workouts, so an imported run will not count twice toward training load.</small>
    ${submit('Save result', 'check')}</form>`)
}
forms['race-result'] = (data, form) => {
  const id = form.dataset.id
  for (const k of ['seconds', 'coros', 'strava']) data[k] = parseClock(data[k])
  return mutate(id ? `entries/${id}` : 'entries', { ...data, kind: 'race_result' }, 'Race result saved', id ? 'PUT' : 'POST')
}

function annotationsPanel(pm) {
  const userEvents = [...pm.events]
  return `<article class="panel">${cap('Timeline events', button('event', 'Add event', 'plus', 'btn compact'))}
    ${userEvents.length ? userEvents.reverse().map(a => `<div class="line-item">
      ${pill(a.category, a.category === 'Race' ? 'orange' : a.category === 'Illness' ? 'rose' : 'blue')}
      <div class="grow"><b>${esc(a.title)}</b><small>${fullDate(a.day)} · ${esc(a.note)}</small></div>
      ${small('event', 'Edit event', 'edit', a.id)}${small('remove-event', 'Remove event', 'trash', a.id)}</div>`).join('') :
      '<p>Mark race days, illness and other milestones on your charts. A Race event marks that day’s long runs as races.</p>'}</article>`
}
function zones(pm, cfg) {
  return `<article class="panel report-panel">${cap('Power thresholds', pill('90 days', 'neutral'))}
    <p>Estimated FTP uses 95% of your best continuous 20-minute average. It is a proxy, particularly for running. An easy session is not a maximal test.</p>
    <div class="columns">${['run', 'bike'].map(sport => {
      const estimate = pm.latest?.[`${sport}_eftp`], manual = cfg[`${sport}_ftp`]
      const watts = manual || estimate
      const edges = [.55, .75, .90, 1.05, 1.2, 1.5].map(x => Math.round(watts * x))
      return `<div class="season-chip"><b>${sport === 'run' ? 'Running' : 'Cycling'} · ${watts ? `${watts} W` : 'No threshold'}</b>
        <small>${manual ? `Manual override · eFTP ${estimate ?? '—'} W` : estimate ? 'Automatic eFTP' : 'Add a power stream or set a threshold.'}</small>
        ${watts ? `<div class="zones">${[...edges, null].map((top, k) => `<span>Z${k + 1} <b>${k ? edges[k - 1] + 1 : 0}${top ? `–${top}` : '+'} W</b></span>`).join('')}</div>` : ''}</div>`
    }).join('')}</div></article>`
}
export function fitness() {
  const cfg = settings(), pm = performanceHistory(s.db, cfg, cutoff())
  const rows = range() ? pm.rows.slice(-range()) : pm.rows
  const head = toolbar(group('fitness', [['balance', 'Fitness & form'], ['load', 'Load & volume']]))
  if (s.tabs.fitness === 'load') return head + loadGraphs()
  return `${head}<article class="panel report-panel">
    <div class="row">${cap('Performance management')}${rangeButtons()}</div>
    <div class="form-row">${select('model', 'Training load model', models, cfg.model, 'data-change="load-model"')}
      ${select('discipline', 'Activities', sportOptions, cfg.discipline, 'data-change="load-model"')}</div>
    ${pm.counted ? `${loadStats(pm.latest)}
      ${queuePlot('Fitness, fatigue and training stress balance', w => loadPlot(rows, pm.events, w))}
      <p>${dateRange(rows)} · ${cfg.ctl}-day fitness and ${cfg.atl}-day fatigue · Form is yesterday’s fitness minus fatigue.</p>` : noLoad()}
    <small>${fmt(pm.counted)} workouts scored across history · ${fmt(pm.skipped)} without usable inputs ·
      ${Object.entries(pm.methods).map(([k, v]) => `${k.toUpperCase()} ${v}`).join(' / ') || 'No usable sessions'}</small>
    <details><summary>How training balance is calculated</summary>
      <p>Daily stress = 100 × hours × relative intensity². Auto chooses power, then running pace, heart rate or RPE, in order. Manual models skip activities without the selected inputs. Missing days decay like rest days; incomplete history can understate load.</p>
      <p>Power uses 30-second weighted power or average watts divided by the sport threshold. Pace uses grade-adjusted speed when present, otherwise average speed. HR uses the fraction of resting-to-threshold heart rate; RPE uses a reference effort of 7/10. The thresholds are editable starting values, not measurements.</p>
      <p>Starting at zero, each day adds (today’s load − yesterday’s average) / time constant to each average. Changing the displayed range never resets the model. Treat form as context, not a race prediction.</p>
    </details></article>
    ${zones(pm, cfg)}${annotationsPanel(pm)}`
}

function chooseSeries(ids) {
  const groups = new Map()
  for (const m of catalogue) {
    if (!groups.has(m.group)) groups.set(m.group, [])
    groups.get(m.group).push(m)
  }
  return [0, 1, 2, 3].map(i => `<label class="field"><span>Series ${i + 1}</span>
    <select name="series" data-change="chart-series"><option value="">Not used</option>
      ${[...groups].map(([name, list]) => `<optgroup label="${esc(name)}">${list.map(m =>
        `<option value="${m.id}" ${ids[i] === m.id ? 'selected' : ''}>${esc(m.label)}${esc(unitSuffix(m.unit))}</option>`).join('')}</optgroup>`).join('')}
    </select></label>`).join('')
}
export function charts() {
  const cfg = settings(), end = cutoff()
  const pm = performanceHistory(s.db, cfg, end), report = runningReport(s.db, cfg, end)
  const ids = s.chartIds || ['run_miles_7', 'ctl', 'tsb']
  const series = customSeries(s.db, pm, report, cfg, end, ids).map(m => ({ ...m, unit: unitLabel(m.unit), text: m.unit === 'duration' ? v => amount(v, 'duration') : null,
    points: m.points.map(p => ({ ...p, value: convert(p.value, m.unit) })) }))
  if (range()) for (const metric of series) metric.points = metric.points.filter(p => p.t > dayNumber(end) - range())
  const saved = items('custom_chart')
  return `<div class="report-toolbar row">${pageTabs('trends')}</div><article class="panel report-panel">${cap('Build a custom chart', pill(`${catalogue.length} metrics`, 'blue'))}
    <p>Choose up to four measurements. Each line has its own scale, with a shared date cursor. Missing measurements are left blank.</p>
    <div class="grid series-fields">${chooseSeries(ids)}</div>
    <div class="row">${rangeButtons()}${button('save-chart', 'Save chart', 'plus', 'btn compact')}</div>
    ${series[0]?.points.length ? queuePlot('Custom metric comparison', w => customPlot(series, w)) : blank('trends', 'Choose metrics with data in this range')}</article>
    <article class="panel">${cap('Saved charts')}${saved.map(c => `<div class="line-item">
      <button class="grow" ${action('open-chart', c.id)}><b>${esc(c.title)}</b><small>${esc(c.series.map(id => catalogue.find(m => m.id === id)?.label || id).join(' · '))}</small></button>
      ${small('remove-event', 'Remove chart', 'trash', c.id)}</div>`).join('') || '<p>Save a comparison to return to it later.</p>'}</article>`
}

function setOptions(changes) {
  s.runPrefs = { ...s.runPrefs, ...changes }
  s.render()
}
actions['run-metric'] = metric => setOptions({ metric })
actions['form-metric'] = metric => { s.filters.formMetric = metric; s.render() }
changes.target = input => setOptions({ target: Number(input.value) })
changes['run-flag'] = input => setOptions({ [input.name]: input.checked })
changes['load-model'] = input => setOptions({ [input.name]: input.value })
changes['chart-series'] = () => {
  s.chartIds = [...new Set([...document.querySelectorAll('.series-fields select')].map(el => el.value).filter(Boolean))]
  s.render()
}
actions['pm-range'] = value => {
  const [key, days] = value.split(' ')
  s.filters[key] = Number(days); s.render()
}
actions['open-chart'] = id => { s.chartIds = items('custom_chart').find(i => i.id === id).series; s.render() }
actions['save-chart'] = () => {
  if (!owner()) return
  if (s.chartIds?.length === 0) throw new Error('Choose a series first.')
  modal('Save chart', `<form data-form="chart" class="stack">${field('title', 'Chart name', 'text', '', 'required maxlength="100"')}${submit('Save chart')}</form>`, 'narrow')
}
forms.chart = data => mutate('entries', { ...data, day: s.db.today, kind: 'custom_chart', series: s.chartIds || ['run_miles_7', 'ctl', 'tsb'] }, 'Chart saved')
actions.event = id => {
  if (!owner()) return
  const row = items('event').find(e => e.id === id) || {}
  modal('Timeline event', `<form data-form="event" class="stack" data-id="${esc(row.id)}">
    ${dayField(row.day)}${select('category', 'Event type', ['Race', 'Illness', 'Other'], row.category)}
    ${field('title', 'Label', 'text', row.title, 'required maxlength="80"')}${area('note', 'Notes', row.note)}
    ${submit('Save event')}</form>`)
}
forms.event = (data, form) => {
  const id = form.dataset.id
  return mutate(id ? `entries/${id}` : 'entries', { ...data, kind: 'event' }, 'Event saved', id ? 'PUT' : 'POST')
}
actions['remove-event'] = id => actions.delete(id)
actions['run-config'] = () => {
  const cfg = settings(), fit = runningReport(s.db, cfg, cutoff()).fit
  const input = (key, label, min, max) => field(key, label, 'number', cfg[key], `min="${min}" max="${max}" ${key.endsWith('_ftp') ? 'placeholder="Auto eFTP"' : 'required'}`)
  modal('Running & load settings', `<form class="stack" data-form="run-config"><div class="grid">
    ${select('model', 'Load model', models, cfg.model)}${select('discipline', 'Activities for load', sportOptions, cfg.discipline)}
    ${input('ctl', 'Fitness constant (days)', 2, 365)}${input('atl', 'Fatigue constant (days)', 1, 180)}
    ${input('rest', 'Resting HR (bpm)', 20, 130)}${input('threshold_hr', 'Threshold HR (bpm)', 80, 230)}
    ${input('run_ftp', 'Running FTP (W)', 1, 3000)}${input('bike_ftp', 'Cycling FTP (W)', 1, 3000)}
    ${field('threshold_pace', `Threshold pace ${paceUnit()}`, 'text', paceText(cfg.threshold_pace / 1.609344), `required placeholder="${us() ? '8:00' : '5:00'}"`)}
    ${input('baseline', 'Speed-fit baseline H₀ (bpm)', 0, 130)}
    </div>${tip(`The reference report uses H₀ = 86. ${fit ? `Outdoor least-squares fit: ${fmt(fit.intercept)} + ${fmt(fit.slope)} × speed.` : 'A personal fit needs at least eight usable outdoor runs at varying speeds.'}`)}
    ${fit && fit.intercept >= 0 && fit.intercept <= 130 ? button('apply-fit', 'Use fitted baseline', 'trends', 'btn compact', Math.round(fit.intercept)) : ''}
    <small>${s.db.demo ? 'Changes apply to this preview only.' : 'Save the current report controls as defaults for this vault.'}</small>
    <footer>${submit(s.db.demo ? 'Apply' : 'Save settings')}</footer></form>`)
}
actions['apply-fit'] = v => { $('input[name=baseline]').value = v }
forms['run-config'] = async data => {
  const matched = /^(\d{1,2}):([0-5]\d)$/.exec(data.threshold_pace.trim())
  if (!matched) throw new Error('Use minutes:seconds for threshold pace.')
  data.threshold_pace = Math.round((Number(matched[1]) * 60 + Number(matched[2])) * (us() ? 1 : 1.609344))  // stored per mile
  if (data.threshold_pace < 180 || data.threshold_pace > 1800) throw new Error(`Enter a pace between ${paceText(180 / 1.609344)} and ${paceText(1800 / 1.609344)} ${paceUnit()}.`)
  const cfg = settings()
  for (const [k, v] of Object.entries(data)) cfg[k] = ['model', 'discipline'].includes(k) ? v : v === '' ? null : Number(v)
  if (cfg.ctl <= cfg.atl || cfg.rest >= cfg.threshold_hr) throw new Error('Use CTL > ATL and threshold HR > resting HR.')
  if (s.db.demo) { close(); setOptions(cfg); return }
  await api('profile', { runner: cfg })
  s.runPrefs = null; close(); await s.reload(); toast('Report settings saved')
}
actions['fit-date'] = () => {
  modal('Get COROS FIT files', `<form class="stack" data-form="fit-date">${dayField(cutoff())}
    <p>Request up to five activities from this day. COROS limits FIT downloads and links to 50 files per 24 hours.</p>
    ${submit('Download and analyze', 'download')}</form>`)
}
forms['fit-date'] = async ({ day }) => {
  const date = day.replaceAll('-', '')
  await api('coros/extra', { tool: 'downloadActivityFitFiles', arguments: { startDate: date, endDate: date, limit: 5 } })
  await s.reload()
  const result = s.db.runs.find(r => r.source === 'COROS: downloadActivityFitFiles')
  modal('FIT request', `<p>${esc(result?.detail || `${result?.added || 0} added · ${result?.changed || 0} updated · ${result?.unchanged || 0} unchanged`)}</p>
    <footer>${link('sources', 'Sync history')}</footer>`)
}
