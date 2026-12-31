// Full activity view: every stored field, the COROS summary, laps, splits, route and per-sample charts.
import { $, s, actions, api, button, curve, esc, fmt, units, distance, duration, fullDate, item, modal, tip, toast, pill,
  convert, unitLabel, us, paceText, paceUnit, localizeText, rowActions } from './ui.js'
import { statsGrid } from './overview.js'

const MILE = 1609.344
const splitLength = () => us() ? MILE : 1000
const volume = a => (a.blocks || []).reduce((v, b) => v + (b.sets ? b.sets * b.reps * b.kg : 0), 0)
const isFoot = a => /run|walk|hike|trail|track|treadmill/i.test(a.sport || '')
const clock = sec => {
  if (!(sec >= 0)) return '—'
  sec = Math.round(sec)
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), r = String(sec % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${r}` : `${m}:${r}`
}
const paceOf = (meters, seconds) => meters > 0 && seconds > 0 ? `${paceText(seconds / meters * 1000)} ${paceUnit()}` : '—'
const speedOf = mps => mps > 0 ? `${fmt(convert(mps * 3.6, 'km/h'), 1)} ${unitLabel('km/h')}` : '—'
const motion = (a, meters, seconds) => isFoot(a) ? paceOf(meters, seconds) : speedOf(meters / seconds)

// Trace columns: [seconds, hr, altitude, lat, lon, distance m, speed m/s, power, cadence], and for a recording with
// them [temperature °C, ground contact ms, vertical oscillation mm, vertical ratio %, balance % on the left foot].
const T = { t: 0, hr: 1, alt: 2, lat: 3, lon: 4, dist: 5, speed: 6, power: 7, cadence: 8, temp: 9, ground: 10, osc: 11,
  ratio: 12, balance: 13 }
const sides = left => `L ${fmt(left, 1)} · R ${fmt(100 - left, 1)}`

function speeds(trace) {
  // Prefer recorded speed; otherwise derive it from distance, smoothed over neighbouring samples.
  return trace.map((p, i) => {
    if (p[T.speed] != null) return p[T.speed]
    const a = trace[Math.max(0, i - 2)], b = trace[Math.min(trace.length - 1, i + 2)]
    return a[T.dist] != null && b[T.dist] != null && b[T.t] > a[T.t] ? (b[T.dist] - a[T.dist]) / (b[T.t] - a[T.t]) : null
  })
}
const smooth = (values, n = 2) => values.map((_, i) => {
  const near = values.slice(Math.max(0, i - n), i + n + 1).filter(v => v != null)
  return near.length ? near.reduce((x, y) => x + y, 0) / near.length : null
})

function stats(a) {
  const st = a.stats || {}
  const moving = a.duration * 60, meters = (a.distance || 0) * 1000
  const rows = [
    ['Distance', distance(a.distance)], ['Moving time', clock(moving)],
    ['Elapsed time', a.elapsed_seconds || st.elapsed ? clock(a.elapsed_seconds || st.elapsed) : '—'],
    [isFoot(a) ? 'Average pace' : 'Average speed', meters ? motion(a, meters, moving) : '—'],
    [isFoot(a) ? 'Fastest pace' : 'Max speed', st.max_speed ? (isFoot(a) ? paceOf(1000, 1000 / st.max_speed) : speedOf(st.max_speed)) : '—'],
    ['Average HR', units(a.avg_hr, 'bpm', 0)], ['Max HR', units(a.max_hr, 'bpm', 0)],
    ['Ascent', units(a.elevation, 'm', 0)], ['Descent', units(st.descent, 'm', 0)],
    ['Calories', units(a.kcal, 'kcal', 0)], ['Cadence', units(a.cadence, isFoot(a) ? 'spm' : 'rpm', 0)],
    ['Max cadence', units(st.max_cadence, isFoot(a) ? 'spm' : 'rpm', 0)],
    ['Average power', units(a.power, 'W', 0)], ['Max power', units(st.max_power, 'W', 0)],
    ['Normalized power', units(st.normalized_power, 'W', 0)], ['Best 20 min power', units(a.power20, 'W', 0)],
    ['Training stress', units(st.tss, 'TSS', 0)], ['Aerobic training effect', fmt(st.aerobic_te)],
    ['Anaerobic training effect', fmt(st.anaerobic_te)], ['Effort', units(a.effort, '/10')],
    ['Stride length', st.step_length ? units(st.step_length / 10, 'cm') : '—'],
    ['Ground contact', units(st.ground_contact, 'ms', 0)],
    ['Vertical oscillation', st.vertical_oscillation ? units(st.vertical_oscillation / 10, 'cm') : '—'],
    ['Vertical ratio', units(st.vertical_ratio, '%')], ['Left/right balance', st.balance ? sides(st.balance) : '—'],
    ['Steps', fmt(st.strides ? st.strides * 2 : null, 0)],
    ['Average temperature', st.avg_temp != null ? units(st.avg_temp, '°C', 0) : '—'],
    ['Steady portion', a.steady_min != null ? duration(a.steady_min) : '—'], ['Steady HR', units(a.steady_hr, 'bpm', 0)],
    ['Steady pace', a.raw_mps ? paceOf(1000, 1000 / a.raw_mps) : '—'],
    ['Grade-adjusted pace', a.gap_mps ? paceOf(1000, 1000 / a.gap_mps) : '—'],
    ['Cardiac drift', units(a.drift_pct, '%')], ['Volume', volume(a) ? units(volume(a), 'kg', 0) : '—'],
  ]
  return statsGrid(rows.filter(([, v]) => v && v !== '—'))
}

function route(trace) {
  const pts = trace.filter(p => p[T.lat] != null && p[T.lon] != null)
  if (pts.length < 2) return ''
  const w = 640, h = 380, pad = 22
  const lat0 = pts[0][T.lat] * Math.PI / 180
  const xs = pts.map(p => p[T.lon] * Math.cos(lat0)), ys = pts.map(p => p[T.lat])
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys)
  const scale = Math.min((w - 2 * pad) / (maxX - minX || 1e-5), (h - 2 * pad) / (maxY - minY || 1e-5))
  const ox = (w - (maxX - minX) * scale) / 2, oy = (h - (maxY - minY) * scale) / 2
  const X = i => ox + (xs[i] - minX) * scale, Y = i => h - oy - (ys[i] - minY) * scale
  // Colour each segment by speed: slow (blue) → fast (orange)
  const v = smooth(speeds(pts), 3), known = v.filter(x => x > .3).sort((a, b) => a - b)
  const lo = known[Math.floor(known.length * .05)] ?? 0, hi = known[Math.floor(known.length * .95)] ?? 1
  const color = x => {
    if (x == null || !(hi > lo)) return 'var(--brand)'
    const k = Math.max(0, Math.min(1, (x - lo) / (hi - lo)))
    return `hsl(${215 - 185 * k} 75% ${48 + 4 * k}%)`
  }
  let segs = ''
  for (let i = 1; i < pts.length; i++) segs += `<line x1="${X(i - 1).toFixed(1)}" y1="${Y(i - 1).toFixed(1)}" x2="${X(i).toFixed(1)}" y2="${Y(i).toFixed(1)}" stroke="${color(v[i])}"/>`
  let marks = ''
  const step = splitLength()
  for (let n = 1, i = 0; i < pts.length; i++) {
    if (pts[i][T.dist] != null && pts[i][T.dist] >= n * step) {
      marks += `<g class="route-mark"><circle cx="${X(i)}" cy="${Y(i)}" r="8"/><text x="${X(i)}" y="${Y(i) + 3.5}">${n}</text></g>`
      n++
    }
  }
  const last = pts.length - 1
  return `<section class="act-section"><h3>Route</h3>
    <svg viewBox="0 0 ${w} ${h}" class="route-map" role="img" aria-label="Recorded GPS route">
      <g stroke-width="4" stroke-linecap="round" fill="none">${segs}</g>${marks}
      <circle cx="${X(0)}" cy="${Y(0)}" r="7" class="route-start"/><circle cx="${X(last)}" cy="${Y(last)}" r="7" class="route-end"/></svg>
    <div class="route-key"><span><i class="route-start"></i>Start</span><span><i class="route-end"></i>Finish</span>
      <span><i class="route-ramp"></i>Slower → faster</span><span>Numbered markers every ${us() ? 'mile' : 'kilometer'}</span></div>
    <small>Drawn on this device from your recorded GPS. No map provider receives your coordinates.</small></section>`
}

function series(trace, label, values, { text, invert = false, color = 'teal' } = {}) {
  const pts = trace.map((p, i) => [p[T.t], values[i]]).filter(([, v]) => v != null && Number.isFinite(v))
  if (pts.length < 3) return ''
  const sorted = pts.map(p => p[1]).sort((a, b) => a - b)
  const lo = sorted[Math.floor(sorted.length * .01)], hi = sorted[Math.ceil(sorted.length * .99) - 1]
  const avg = pts.reduce((n, p) => n + p[1], 0) / pts.length
  const end = pts.at(-1)[0] || 1, W = 600, H = 120
  const y = v => {
    const k = (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo || 1)
    return 6 + (invert ? k : 1 - k) * (H - 12)
  }
  const line = curve(pts.map(([t, v]) => [+(t / end * W).toFixed(1), +y(v).toFixed(1)]))
  return `<div class="act-series ${color}"><div class="row"><b>${label}</b>
      <small>avg ${text(avg)} · range ${text(invert ? hi : lo)} – ${text(invert ? lo : hi)}</small></div>
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(label)} over time">
      <path d="${line}L${W} ${H}L0 ${H}Z" fill="currentColor" opacity=".12"/>
      <path d="${line}" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <div class="act-axis"><span>0:00</span><span>${clock(end / 2)}</span><span>${clock(end)}</span></div></div>`
}

function charts(a, trace) {
  const v = smooth(speeds(trace), 3)
  const foot = isFoot(a)
  const pace = v.map(x => x > (foot ? .8 : .5) ? x : null)
  return [
    series(trace, foot ? `Pace (${paceUnit()})` : `Speed (${unitLabel('km/h')})`, foot ? pace.map(x => x && 1000 / x) : pace.map(x => x && x * 3.6),
      foot ? { text: sec => paceText(sec), invert: true, color: 'blue' } : { text: k => fmt(convert(k, 'km/h')), color: 'blue' }),
    series(trace, 'Heart rate (bpm)', trace.map(p => p[T.hr]), { text: x => fmt(x, 0), color: 'rose' }),
    series(trace, `Elevation (${unitLabel('m')})`, trace.map(p => p[T.alt]), { text: x => fmt(convert(x, 'm'), 0), color: 'teal' }),
    series(trace, `Cadence (${foot ? 'spm' : 'rpm'})`, trace.map(p => p[T.cadence]), { text: x => fmt(x, 0), color: 'purple' }),
    series(trace, 'Power (W)', trace.map(p => p[T.power]), { text: x => fmt(x, 0), color: 'orange' }),
    foot ? series(trace, `Stride length (${unitLabel('cm')})`, trace.map((p, i) => v[i] > .8 && p[T.cadence] > 60 ? v[i] * 6000 / p[T.cadence] : null),
      { text: x => fmt(convert(x, 'cm'), us() ? 1 : 0), color: 'teal' }) : '',
    series(trace, 'Ground contact (ms)', trace.map(p => p[T.ground]), { text: x => fmt(x, 0), color: 'blue' }),
    series(trace, `Vertical oscillation (${unitLabel('cm')})`, trace.map(p => p[T.osc] == null ? null : p[T.osc] / 10),
      { text: x => fmt(convert(x, 'cm'), 1), color: 'purple' }),
    series(trace, 'Left/right balance (% on the left foot)', trace.map(p => p[T.balance]), { text: x => fmt(x, 1), color: 'rose' }),
    series(trace, `Temperature (${unitLabel('°C')})`, trace.map(p => p[T.temp]), { text: x => fmt(convert(x, '°C'), 0), color: 'orange' }),
  ].join('')
}

function splits(a, trace) {
  const pts = trace.filter(p => p[T.dist] != null)
  if (pts.length < 5 || pts.at(-1)[T.dist] < splitLength() * .5) return ''
  const step = splitLength(), rows = []
  let from = pts[0], bucket = []
  const close = (to, partial) => {
    const meters = to[T.dist] - from[T.dist], seconds = to[T.t] - from[T.t]
    const hr = bucket.filter(p => p[T.hr] != null)
    rows.push({ n: rows.length + 1, meters, seconds, partial,
      hr: hr.length ? hr.reduce((x, p) => x + p[T.hr], 0) / hr.length : null,
      climb: to[T.alt] != null && from[T.alt] != null ? to[T.alt] - from[T.alt] : null })
  }
  for (const p of pts) {
    bucket.push(p)
    if (p[T.dist] >= (rows.length + 1) * step) {
      // Interpolate the exact crossing so each split covers exactly one unit
      const prev = bucket.at(-2) || from, target = (rows.length + 1) * step
      const k = p[T.dist] > prev[T.dist] ? (target - prev[T.dist]) / (p[T.dist] - prev[T.dist]) : 1
      const cross = [...p]
      cross[T.t] = prev[T.t] + k * (p[T.t] - prev[T.t]); cross[T.dist] = target
      if (prev[T.alt] != null && p[T.alt] != null) cross[T.alt] = prev[T.alt] + k * (p[T.alt] - prev[T.alt])
      close(cross, false)
      from = cross; bucket = []
    }
  }
  if (pts.at(-1)[T.dist] - from[T.dist] > step * .05) close(pts.at(-1), true)
  const full = rows.filter(r => !r.partial).map(r => r.seconds / r.meters)
  const fastest = Math.max(...full) - Math.min(...full) > .001 ? Math.min(...full) : null
  return `<section class="act-section"><h3>Splits · per ${us() ? 'mile' : 'kilometer'}</h3><div class="table-scroll"><table class="act-table">
    <thead><tr><th>${us() ? 'Mile' : 'Km'}</th><th>${isFoot(a) ? 'Pace' : 'Speed'}</th><th>Time</th><th>Avg HR</th><th>Elev</th></tr></thead>
    <tbody>${rows.map(r => `<tr class="${r.seconds / r.meters === fastest ? 'best' : ''}"><td>${r.partial ? fmt(convert(r.meters / 1000, 'km'), 2) : r.n}</td>
      <td>${motion(a, r.meters, r.seconds)}</td><td>${clock(r.seconds)}</td><td>${fmt(r.hr, 0)}</td>
      <td>${r.climb == null ? '—' : `${r.climb >= 0 ? '+' : ''}${fmt(convert(r.climb, 'm'), 0)} ${unitLabel('m')}`}</td></tr>`).join('')}</tbody></table></div>
    <small>Computed from the recorded track.${fastest ? ' The fastest full split is highlighted.' : ''}</small></section>`
}

// Laps: COROS (pace s/km, stride cm, oscillation cm, ratio %) or FIT (speed m/s). Columns appear only when recorded.
function lapTable(a, laps, title) {
  if (!laps?.length) return ''
  const cols = [
    ['Distance', l => l.distance != null ? `${fmt(convert(l.distance / 1000, 'km'), 2)} ${unitLabel('km')}` : null],
    ['Time', l => l.seconds != null ? clock(l.seconds) : null],
    [isFoot(a) ? 'Pace' : 'Speed', l => l.pace ? `${paceText(l.pace)} ${paceUnit()}` : l.distance && l.seconds ? motion(a, l.distance, l.seconds) : null],
    ['Effort pace', l => l.adjusted_pace ? `${paceText(l.adjusted_pace)} ${paceUnit()}` : null],
    ['Avg HR', l => l.avg_hr != null ? fmt(l.avg_hr, 0) : null], ['Max HR', l => l.max_hr != null ? fmt(l.max_hr, 0) : null],
    ['Cadence', l => l.cadence != null ? fmt(l.cadence, 0) : null], ['Power', l => l.power != null ? `${fmt(l.power, 0)} W` : null],
    ['Stride', l => l.stride != null ? `${fmt(convert(l.stride, 'm'), 2)} ${unitLabel('m')}` : null],
    ['Ground contact', l => l.ground_contact != null ? `${fmt(l.ground_contact, 0)} ms` : null],
    ['Vert. osc.', l => l.vertical_oscillation != null ? `${fmt(convert(l.vertical_oscillation, 'cm'), 1)} ${unitLabel('cm')}` : null],
    ['Vert. ratio', l => l.vertical_ratio != null ? `${fmt(l.vertical_ratio, 1)}%` : null],
    ['L/R balance', l => l.balance != null ? sides(l.balance) : null],
    ['Form power', l => l.form_power != null ? `${fmt(l.form_power, 0)} W` : null],
    ['Elev +/−', l => l.ascent != null || l.descent != null ? `+${fmt(convert(l.ascent || 0, 'm'), 0)} / −${fmt(convert(l.descent || 0, 'm'), 0)} ${unitLabel('m')}` : null],
  ].filter(([, get]) => laps.some(l => get(l) != null))
  return `<section class="act-section"><h3>${title}</h3><div class="table-scroll"><table class="act-table">
    <thead><tr><th>Lap</th>${cols.map(([name]) => `<th>${name}</th>`).join('')}</tr></thead>
    <tbody>${laps.map((l, i) => `<tr><td>${i + 1}</td>${cols.map(([, get]) => `<td>${get(l) ?? '—'}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>`
}

function recoveryCurve(bpm) {
  if (!bpm?.length) return ''
  const lo = Math.min(...bpm), hi = Math.max(...bpm), W = 600, H = 90
  const line = curve(bpm.map((v, i) => [+(i / (bpm.length - 1 || 1) * W).toFixed(1), +(6 + (1 - (v - lo) / (hi - lo || 1)) * (H - 12)).toFixed(1)]))
  const at = s => bpm[s - 1]
  return `<div class="act-series rose"><div class="row"><b>Heart rate recovery</b>
      <small>${at(1)} bpm at stop${at(60) ? ` · ${at(60)} after 1 min (−${at(1) - at(60)})` : ''}${at(120) ? ` · ${at(120)} after 2 min (−${at(1) - at(120)})` : ''}</small></div>
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Heart rate after stopping">
      <path d="${line}" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <div class="act-axis"><span>Stop</span><span>${clock(bpm.length / 2)}</span><span>${clock(bpm.length)}</span></div></div>`
}

function providerPanel(a, d, hasTrace) {
  if (!d.available) return ''
  const name = d.provider || a.source || 'Provider'
  const summary = (d.summary || []).filter(([k]) => !/^(Workout Time|Distance|Calories)$/i.test(k))
  const info = (d.info || []).filter(([, v]) => !/not available/i.test(v))
  return `${summary.length ? `<section class="act-section"><h3>${esc(name)} analysis${d.location ? ` · ${esc(d.location)}` : ''}</h3>
      ${statsGrid(summary.map(([k, v]) => [k, esc(localizeText(v))]))}</section>` : ''}
    ${lapTable(a, d.laps, `Laps · ${esc(name)}`)}
    ${info.length || d.recovery ? `<section class="act-section"><h3>Conditions & equipment</h3>
      <div class="kv">${info.filter(([k]) => !/^Recovery/i.test(k)).map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(localizeText(v))}</b></div>`).join('')}</div>
      ${recoveryCurve(d.recovery)}</section>` : ''}
    ${!hasTrace && d.can_fit ? `<section class="act-section get-track">
      <p><b>GPS route and second-by-second data</b><br>${esc(name)} keeps these in the original activity file. Download it to see the route, splits and charts.</p>
      ${button('activity-fit', 'Get route & full recording', 'download', 'btn primary', a.id)}
      ${d.fit_note ? `<small>${esc(d.fit_note)}</small>` : ''}</section>` : ''}
    ${d.errors?.length ? tip(`Some ${esc(name)} details could not be loaded: ${esc(d.errors.join(' '))}`) : ''}
    <small class="muted">From ${esc(name)} · fetched ${esc(fullDate((d.fetched || '').slice(0, 10)))} · ${button('activity-refresh', 'Refresh', 'sync', 'btn compact', a.id)}</small>`
}

async function loadDetail(a, hasTrace, refresh = false) {
  const box = $('#act-provider')
  if (!box || a.source === 'Manual') return
  const sources = (s.db.connectors || []).map(c => c.source)
  if (!s.db.connected && !sources.includes(a.source)) return
  box.innerHTML = '<p class="muted">Loading activity details…</p>'
  try {
    const d = await api(`activities/${a.id}/detail${refresh ? '?refresh=1' : ''}`)
    if ($('#act-provider') === box) box.innerHTML = providerPanel(a, d, hasTrace)
  } catch (err) {
    box.innerHTML = tip(`Provider details unavailable: ${esc(err.message)}`)
  }
}

export async function openActivity(id) {
  const a = item(id)
  const trace = a.has_trace || a.trace ? (await api(`entries/${id}`)).trace || [] : []
  const when = `${fullDate(a.day)}${a.time ? ` · ${esc(a.time.slice(0, 5))}` : ''}`
  modal(a.title || a.sport, `<div class="stack activity-view">
    <div class="row"><p class="act-meta">${esc(a.sport)} · ${when} · ${esc(a.source)}${a.run_type ? ` · ${esc(a.run_type)}` : ''}
      ${a.race ? pill('Race', 'orange') : ''}${a.also ? ` · also in ${esc(a.also.join(', '))}` : ''}</p>
      ${button('coach-attach', 'Ask Coach', 'coach', 'btn compact', `entry:${a.id}`)}</div>
    ${stats(a)}
    ${route(trace)}
    ${trace.length > 2 ? `<section class="act-section"><h3>Over time</h3>${charts(a, trace)}</section>` : ''}
    ${splits(a, trace)}
    ${lapTable(a, a.laps, 'Laps · recorded')}
    <div id="act-provider"></div>
    ${a.gap_basis || a.steady === false || a.estimated_duration ? `<p class="muted">${a.gap_basis ? `Grade adjustment: ${esc(a.gap_basis)}` : ''}${a.steady === false ? ' · Uneven pace' : ''}${a.estimated_duration ? ' · Duration estimated from speed' : ''}</p>` : ''}
    ${a.note ? `<p>${esc(a.note)}</p>` : ''}
    ${(a.blocks || []).map((b, n) => `<div class="row step"><span>${n + 1}. ${esc(b.label)}</span>
      <b>${b.sets ? `${b.sets} × ${b.reps} · ${b.kg ? `${fmt(convert(b.kg, 'kg'))} ${unitLabel('kg')}` : 'Bodyweight'}` : duration(b.minutes, false)}</b></div>`).join('')}
    <footer>${rowActions(a)}</footer></div>`, 'activity')
  loadDetail(a, trace.some(p => p[T.lat] != null))
}

actions.activity = id => openActivity(id)
actions['activity-refresh'] = id => loadDetail(item(id), false, true)
actions['activity-fit'] = async (id, btn) => {
  if (btn) { btn.disabled = true; btn.textContent = 'Downloading original FIT…' }
  try {
    const result = await api(`activities/${id}/fit`, {})
    const day = item(id)?.day
    await s.reload()
    const added = result.run ? result.run.added + result.run.changed : 0
    toast(added ? 'Route and recording imported' : 'Provider returned no readable FIT file for this activity')
    const fresh = s.db.items.find(e => e.kind === 'activity' && e.source === 'FIT' && e.day === day && e.trace)
    openActivity(fresh?.id || id)
  } catch (err) {
    toast(err.message)
    if (btn) { btn.disabled = false; btn.textContent = 'Get route & full recording' }
  }
}
