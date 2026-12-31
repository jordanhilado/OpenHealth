export const s = { db: null, day: '', page: 'overview', metric: 'hrv', range: 14, tabs: {}, filters: {} }
export const actions = {}, forms = {}, changes = {}
export const $ = (selector, root = document) => root.querySelector(selector)
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
export const icons = {
  overview: 'M3 4a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM14 4q0-1 1-1h5q1 0 1 1v5q0 1-1 1h-5q-1 0-1-1zM3 15q0-1 1-1h5q1 0 1 1v5q0 1-1 1H4q-1 0-1-1zM14 15q0-1 1-1h5q1 0 1 1v5q0 1-1 1h-5q-1 0-1-1z',
  trends: 'M3 3v17q0 1 1 1h17M6 15l5-6 4 3 6-8M17 4h4v4',
  activity: 'M2 13h5l3-10 4 18 3-11 2 3h3',
  heart: 'M3 14C-3 5 8 0 12 7c4-7 15-2 9 7l-9 8-5-4M3 13h5l2-4 3 7 2-4h3',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
  sleep: 'M20.8 14.1A9.1 9.1 0 0 1 9.9 3.2a9.1 9.1 0 1 0 10.9 10.9ZM17 2v6m-3-3h6m1 3v3m-1.5-1.5h3',
  bolt: 'm14 2-11 12h8l-1 8 11-13h-8z',
  age: 'M5 2c0 6 3 8 7 10s7 4 7 10M19 2c0 6-3 8-7 10s-7 4-7 10M6 5h12M8 8h8m-8 8h8M6 19h12',
  journal: 'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM8 3v18m4-13h4m-4 4h3',
  records: 'M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10L13 3Zm0 0v7h7m-11 5h6m-3-3v6',
  coach: 'M10 4c0 6-2 8-8 9 6 1 8 3 8 9 1-6 3-8 9-9-6-1-8-3-9-9ZM19 2v6m-3-3h6',
  training: 'm4 9 11 11m-6-16 11 11M2 12l10 10M12 2l10 10M6 6l-3 3 3 3m6-6L9 3 6 6m12 12 3-3-3-3m-6 6 3 3 3-3M9 12l3-3m0 6 3-3',
  calendar: 'M4 5h16q1 0 1 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 1-2ZM7 3v4m10-4v4M3 10h18',
  sources: 'M20 7v7M4 7v10c0 5 16 5 16 0v-3M4 12c0 5 16 5 16 0M20 7c0 5-16 5-16 0s16-5 16 0Z',
  watch: 'M8 6 9 2h6l1 4m0 12-1 4H9l-1-4M5 12a7 7 0 1 1 14 0 7 7 0 1 1-14 0Zm7-4v4l2 1',
  settings: 'M9 3h6l.6 2.4L18 7l2.5-.6 2 4-1.7 1.7v1.8l1.7 1.8-2.5 3.7-2.4-.8-2 1.2L15 22H9l-.7-2.5-2-1.3-2.3.7L2 15l1.6-1.6v-2.5L2 9l2-3 2.6.5 1.8-1L9 3Zm7 9.5a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z',
  sync: 'M20 5v6h-6M4 19v-6h6M4.5 9a8 8 0 0 1 15.3 1M19.5 15a8 8 0 0 1-15.3-1',
  right: 'm9 6 6 6-6 6', left: 'm15 6-6 6 6 6', down: 'm6 9 6 6 6-6',
  arrow: 'M4 12h16m-6-6 6 6-6 6', upRight: 'M5 19 19 5M6 5h13v13',
  plus: 'M12 5v14M5 12h14', close: 'm6 6 12 12M6 18 18 6', check: 'm4 12 5 5L20 6',
  lock: 'M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2ZM7 10V7a5 5 0 1 1 10 0v3m-5 5v2',
  shield: 'M12 2c-3 2-6 3-9 3v6q0 7 9 11 9-4 9-11V5q-5-1-9-3Zm-4 10 3 3 5-6',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  upload: 'M12 15V3m-5 5 5-5 5 5M4 16v4h16v-4',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v6m0-10v.5',
  walk: 'M5 14c-3-2-2-9 1-11 3-2 6 2 5 6l-1 6-5-1Zm0 3 5 1c0 5-6 4-5-1Zm10 1-1-6q0-6 3-5c4 0 6 11 2 11h-4Zm0 3h4',
  run: 'M18 4a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM6 9l4-2 4 1-4 7-4 3H2m11-9 3 4h5m-10 1 5 3-2 5',
  bike: 'M10 16a4 4 0 1 1-8 0 4 4 0 1 1 8 0Zm12 0a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM6 16l5-8h4l3 8M9 5h4M8 8l4 8h-2m5-8-1-4h3',
  flame: 'M13 2c1 6-5 7-3 12 1-3 4-4 5-6 8 6 4 14-3 14S1 15 6 9c0 2 1 3 2 3-1-3 2-8 5-10Z',
  breath: 'M3 8h10a3 3 0 1 0-3-3m-8 7h17a2.5 2.5 0 1 0-2.5-2.5M4 16h9a2.5 2.5 0 1 1-2.5 2.5',
  drop: 'M12 2C9 7 5 11 5 15a7 7 0 0 0 14 0c0-4-4-8-7-13Zm-3 13a3 3 0 0 0 3 3',
  target: 'M21 12a9 9 0 1 1-9-9m5 9a5 5 0 1 1-5-5m0 5 9-9m0 0-1 5-3-1-1-3Z',
  battery: 'M3 6h15q2 0 2 2v8q0 2-2 2H3q-2 0-2-2V8q0-2 2-2Zm20 4v4M6 10v4m4-4v4m4-4v4',
  mic: 'M9 6a3 3 0 1 1 6 0v6a3 3 0 1 1-6 0ZM5 11a7 7 0 0 0 14 0m-7 7v4m-3 0h6',
  trash: 'M4 6h16m-11 0V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
  edit: 'm16 4 4 4L8 20l-5 1 1-5Zm0 0 2-2 4 4-2 2',
  pin: 'M8 3h8l-1 8 4 4H5l4-4-1-8ZM12 15v7',
  menu: 'M3 6h18M3 12h18M3 18h18', more: 'M5 12h.1M12 12h.1M19 12h.1',
  play: 'M7 4v16l13-8Z', pause: 'M8 5v14M16 5v14',
  lab: 'M8 3h8m-6 0v7l-6 9q-1 2 2 2h12q3 0 2-2l-6-9V3m-7 12h10',
  code: 'm7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
  send: 'M3 4l18 8-18 8 3-8-3-8Zm3 8h14',
}
export const icon = (name, size = 20) => `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[name] || icons.activity}"/></svg>`
export const badge = (name, color = 'teal') => `<span class="badge ${color}">${icon(name)}</span>`
export const action = (act, value = '') => `data-action="${act}" data-value="${esc(value)}"`
export const button = (act, label, glyph = '', cls = 'btn', val = '') =>
  `<button type="button" class="${cls}" ${action(act, val)}>${glyph ? icon(glyph, 17) : ''}${esc(label)}</button>`
export const small = (act, title, glyph, value = '') =>
  `<button type="button" class="icon-btn" title="${esc(title)}" aria-label="${esc(title)}" ${action(act, value)}>${icon(glyph, 18)}</button>`
export const moods = ['Awful', 'Low', 'Okay', 'Good', 'Great']
export const link = (page, label) => `<a class="text-link" href="#${page}">${esc(label)}${icon('right', 15)}</a>`
export const cap = (title, controls = '') => `<header class="section-title"><h2>${esc(title)}</h2>${controls}</header>`
export const blank = (glyph, title, desc = '', cta = '') => `<div class="empty">${badge(glyph)}<h3>${esc(title)}</h3><p>${esc(desc)}</p>${cta}</div>`
export const tip = html => `<div class="tip">${icon('info', 17)}<div>${html}</div></div>`
export const pill = (label, color = 'teal') => `<span class="pill ${color}">${esc(label)}</span>`
export const submit = (label = 'Save', glyph = '') => `<button type="submit" class="btn primary">${glyph ? icon(glyph, 17) : ''}${esc(label)}</button>`
export const field = (name, label, type = 'text', value = '', attrs = '') =>
  `<label class="field"><span>${esc(label)}</span><input name="${name}" type="${type}" value="${esc(value)}" ${attrs}></label>`
export const area = (name, label, value = '', attrs = '') =>
  `<label class="field full"><span>${esc(label)}</span><textarea name="${name}" rows="3" ${attrs}>${esc(value)}</textarea></label>`
export const select = (name, label, options, value = '', attrs = '') =>
  `<label class="field"><span>${esc(label)}</span><select name="${name}" ${attrs}>${options.map(opt => {
    const [id, title] = Array.isArray(opt) ? opt : [opt, opt]
    return `<option value="${esc(id)}" ${String(id) === String(value) ? 'selected' : ''}>${esc(title)}</option>`
  }).join('')}</select></label>`
export const fileField = (accept, label = 'Choose file', required = true) =>
  `<label class="field full"><span>${esc(label)}</span><input type="file" name="file" accept="${accept}" ${required ? 'required' : ''}></label>`
export function modelOption() {
  const c = s.db.capabilities
  return c.ai ? [[c.provider, `${c.provider_name} · ${c.model}`]] : []
}
export function consentField(enabled = false, detail = '') {
  const c = s.db.capabilities
  if (!c.remote) return ''
  return `<label class="check cloud-consent" ${enabled ? '' : 'hidden'}><input type="checkbox" name="consent" ${enabled ? 'required' : 'disabled'}>
    <span>Send this request to ${esc(c.provider_name)} (${esc(c.destination)}). ${detail ? esc(detail) + ' ' : ''}API charges may apply.</span></label>`
}
changes['ai-select'] = el => {
  const box = $('.cloud-consent', el.form)
  if (!box) return
  const input = $('input', box)
  box.hidden = input.disabled = el.value !== s.db.capabilities.provider
  input.checked = false
  input.required = !box.hidden
}
// Values are stored in one canonical unit (mostly metric; running reports work in miles).
// Display converts to the profile's units: [imperial label, factor, metric label, factor, offset].
const MI = 1.609344
const CONVERT = {
  km: ['mi', 1 / MI, 'km', 1], m: ['ft', 3.28084, 'm', 1], kg: ['lb', 2.2046226, 'kg', 1],
  cm: ['in', 1 / 2.54, 'cm', 1], 'km/h': ['mph', 1 / MI, 'km/h', 1], 'm/s': ['mph', 2.2369363, 'km/h', 3.6],
  '°C': ['°F', 1.8, '°C', 1, 32], mi: ['mi', 1, 'km', MI], 's/mi': ['s/mi', 1, 's/km', 1 / MI],
  's/km': ['s/mi', MI, 's/km', 1], 'beats/mi': ['beats/mi', 1, 'beats/km', 1 / MI],
  'yd/min/bpm': ['yd/min/bpm', 1, 'm/min/bpm', 0.9144],
}
export const us = () => (s.db?.profile?.units ?? 'us') === 'us'
export const UNIT_CHOICES = [['us', 'Imperial · mi, lb, ft, °F'], ['metric', 'Metric · km, kg, m, °C']]
// 'duration' values (sleep) are stored in minutes and always shown as Xh Ym, so they carry no unit label.
export const unitLabel = unit => unit === 'duration' ? '' : CONVERT[unit]?.[us() ? 0 : 2] ?? unit
export const unitSuffix = unit => unitLabel(unit) ? ` (${unitLabel(unit)})` : ''
export const convert = (value, unit) => {
  const c = CONVERT[unit]
  if (value == null || !c) return value
  return us() ? value * c[1] + (unit === '°C' ? 32 : 0) : value * c[3]
}
export const unconvert = (value, unit) => {  // a number typed in display units back to the stored unit
  const c = CONVERT[unit]
  if (value == null || value === '' || !c) return value
  return us() ? (Number(value) - (unit === '°C' ? 32 : 0)) / c[1] : Number(value) / c[3]
}
export const units = (value, unit, precision) => value == null ? '—' : unit === 'duration' ? duration(value) : `${fmt(convert(value, unit), precision)}<small> ${unitLabel(unit)}</small>`
// Plain-text value in display units: no unit for tables and axes (amount), with the unit for tooltips (valueText).
export const amount = (value, unit, precision) => unit === 'duration' ? duration(value, false) : fmt(convert(value, unit), precision)
export const valueText = (value, unit, precision) => value == null || unit === 'duration' ? amount(value, unit, precision) : `${amount(value, unit, precision)} ${unitLabel(unit)}`
export const paceUnit = () => us() ? '/mi' : '/km'
// Rewrites metric quantities inside provider text (e.g. COROS summaries) into the profile's units.
export function localizeText(text) {
  if (!us()) return text
  const n = (v, unit, digits = 1) => `${fmt(convert(Number(v), unit), digits)} ${unitLabel(unit)}`
  return String(text)
    .replace(/(\d+):(\d{2})\s*\/km/g, (_, m, sec) => `${paceText(Number(m) * 60 + Number(sec))} /mi`)
    .replace(/(-?\d+(?:\.\d+)?)\s*km\/h/g, (_, v) => n(v, 'km/h'))
    .replace(/(-?\d+(?:\.\d+)?)\s*km\b/g, (_, v) => n(v, 'km', 2))
    .replace(/(-?\d+(?:\.\d+)?)\s*°C/g, (_, v) => `${fmt(convert(Number(v), '°C'), 0)} °F`)
    .replace(/(-?\d+(?:\.\d+)?)\s*cm\b/g, (_, v) => n(v, 'cm'))
    .replace(/(-?\d+(?:\.\d+)?)\s*m\b(?![\/²])/g, (_, v) => n(v, 'm', Number(v) < 10 ? 1 : 0))
    .replace(/(-?\d+(?:\.\d+)?)\s*kg\b/g, (_, v) => n(v, 'kg'))
}
export const paceFromSpeed = metersPerSecond => metersPerSecond > 0 ? paceText(1000 / metersPerSecond) : '—'
// Running-report fitness metrics are computed per mile; show them in the profile's units.
const REPORT_UNITS = { pace: 's/mi', beats: 'beats/mi', efficiency: 'yd/min/bpm' }
export const reportMetricUnit = metric => metric === 'pace' ? paceUnit() : unitLabel(REPORT_UNITS[metric])
export function reportMetric(value, metric, withUnit = true) {
  if (!Number.isFinite(value)) return '—'
  const text = metric === 'pace' ? paceText(value / MI) : metric === 'beats'
    ? Math.round(convert(value, 'beats/mi')).toLocaleString('en-US') : convert(value, REPORT_UNITS[metric]).toFixed(2)
  return withUnit ? `${text} ${reportMetricUnit(metric)}` : text
}
export const paceText = secondsPerKm => {  // m:ss per mile or km
  if (!(secondsPerKm > 0) || !Number.isFinite(secondsPerKm)) return '—'
  const sec = Math.round(secondsPerKm * (us() ? MI : 1))
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`
}
// A smooth line through [x, y] points (x ascending). Each bend is eased so the curve never rises above or dips
// below the two values it joins, so no peak or trough is invented between measurements.
export function curveSegments(points) {
  const n = points.length
  if (n < 2) return []
  const r = v => Math.round(v * 100) / 100
  const dx = [], slope = []
  for (let i = 0; i < n - 1; i++) {
    dx.push(points[i + 1][0] - points[i][0])
    slope.push(dx[i] > 0 ? (points[i + 1][1] - points[i][1]) / dx[i] : 0)
  }
  const tangent = points.map((_, i) => {
    if (!i || i === n - 1) return 0
    const a = slope[i - 1], b = slope[i]
    return a * b <= 0 ? 0 : 3 * (dx[i - 1] + dx[i]) / ((2 * dx[i] + dx[i - 1]) / a + (dx[i] + 2 * dx[i - 1]) / b)
  })
  const edge = (s, next) => {
    const m = (3 * s - next) / 2
    return m * s <= 0 ? 0 : Math.abs(m) > 3 * Math.abs(s) ? 3 * s : m
  }
  tangent[0] = n > 2 ? edge(slope[0], tangent[1]) : slope[0]
  tangent[n - 1] = n > 2 ? edge(slope[n - 2], tangent[n - 2]) : slope[n - 2]
  return dx.map((d, i) => {
    const [x, y] = points[i], [x2, y2] = points[i + 1]
    if (d <= 0) return `L${r(x2)} ${r(y2)}`
    return `C${r(x + d / 3)} ${r(y + tangent[i] * d / 3)} ${r(x2 - d / 3)} ${r(y2 - tangent[i + 1] * d / 3)} ${r(x2)} ${r(y2)}`
  })
}
export const curve = points => points.length ? `M${points[0][0]} ${points[0][1]}${curveSegments(points).join('')}` : ''
export const fmt = (value, precision = 1) => value == null ? '—' : Number(value).toLocaleString('en-US', { maximumFractionDigits: precision })
export const num = (name, label, value = '', attrs = '') => field(name, label, 'number', value, `step="any" min="0" ${attrs}`)
// A number typed in the profile's units; the submit handler converts it back to the stored unit.
export const measure = (name, label, value, unit, attrs = '') => num(name, `${label} (${unitLabel(unit)})`,
  value == null || value === '' ? '' : +convert(Number(value), unit).toFixed(2), `data-unit="${unit}" ${attrs}`)
// A duration typed as hours and minutes; the submit handler combines the two boxes into minutes.
export const durationField = (name, label, minutes) => {
  const m = minutes == null || minutes === '' ? null : Math.round(Number(minutes))
  const box = (part, max, value, word) => `<label><input name="${name}" type="number" data-duration="${part}" min="0" max="${max}" step="1" inputmode="numeric" value="${value ?? ''}" aria-label="${esc(label)} ${word}"><span>${part}</span></label>`
  return `<div class="field" role="group" aria-label="${esc(label)}"><span>${esc(label)}</span><div class="duration-inputs">${box('h', 23, m == null ? null : Math.floor(m / 60), 'hours')}${box('m', 59, m == null ? null : m % 60, 'minutes')}</div></div>`
}
export const dayField = (day = s.day) => field('day', 'Date', 'date', day, 'required')
export const dayOf = iso => new Date(`${iso}T12:00:00Z`)
export const shift = (day, diff) => new Date(+dayOf(day) + diff * 86400000).toISOString().slice(0, 10)
export const dayText = (day, opts = { month: 'short', day: 'numeric' }) => dayOf(day).toLocaleDateString('en-US', { ...opts, timeZone: 'UTC' })
export const fullDate = d => dayText(d, { month: 'long', year: 'numeric', day: 'numeric' })
// Date ranges use short months at both ends so the two dates read as one span.
export const shortDate = d => dayText(d, { month: 'short', day: 'numeric', year: 'numeric' })
export const dateSpan = (from, to) => `${from.slice(0, 4) === to.slice(0, 4) ? dayText(from) : shortDate(from)} – ${shortDate(to)}`
export const timestamp = str => str ? new Date(str).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }) : 'Never'
export const duration = (min, html = true) => {
  if (min == null) return '—'
  const h = Math.floor(Math.round(min) / 60), m = Math.round(min) % 60
  if (h === 0 && min > 0 && min < 1) return `${fmt(min * 60, 0)}s`
  return html ? `${h ? `${h}<small>h</small> ` : ''}${m}<small>m</small>` : `${h ? `${h}h ` : ''}${m}m`
}
export const distance = km => km == null ? '—' : `${fmt(convert(km, 'km'), 2)} ${unitLabel('km')}`
export const dayData = (day = s.day) => s.db.days.find(d => d.day === day) || { day, sources: {}, baseline: {} }
export const items = (kind, day = '') => s.db.items.filter(i => i.kind === kind && (!day || i.day === day))
export const item = id => s.db.items.find(i => i.id === id)
export function ageReadings() {
  const end = s.day >= s.db.today ? shift(s.db.today, -1) : s.day
  const movement = s.db.movement?.find(i => i.day === end)
  const panels = items('panel').filter(i => i.day <= s.day && i.day <= s.db.today)
  return { end, movement, panels }
}
export const average = values => values.length ? values.reduce((a, b) => a + b, 0) / values.length : null
export const rangeData = (length = s.range, end = s.day) => {
  const all = new Map(s.db.days.map(d => [d.day, d]))
  return Array.from({ length }, (_, i) => {
    const day = shift(end, i + 1 - length)
    return all.get(day) || { day }
  })
}
// Pages that open as tabs of another page. The sidebar and the page title show the parent.
export const nested = {
  running: [['running', 'Fitness report'], ['form', 'Running form'], ['races', 'Race predictor']],
  trends: [['trends', 'History'], ['charts', 'Custom charts']],
}
export const parentPage = page => Object.keys(nested).find(key => nested[key].some(([id]) => id === page)) || page
export const pageTabs = parent => `<div class="tabs">${nested[parent].map(([page, label]) =>
  `<a href="#${page}" class="${s.page === page ? 'selected' : ''}">${esc(label)}</a>`).join('')}</div>`
export const group = (page, opts) => `<div class="tabs">${opts.map(([id, label], i) =>
  `<button class="${(s.tabs[page] ?? opts[0][0]) === id ? 'selected' : ''}" ${action('tab', `${page}:${id}`)}>${esc(label)}</button>`).join('')}</div>`
export const original = row => row.file ? `<a class="text-link" href="/api/files/${esc(row.file)}" download>${icon('download', 15)} Original</a>` : ''
export const rowActions = (i, edit = true) => `${original(i)}${edit && ['Manual', 'Planner', 'Sample'].includes(i.source) ? small('edit', 'Edit record', 'edit', i.id) : ''}${small('delete', 'Delete record', 'trash', i.id)}`

export async function api(path, body, method) {
  const form = body instanceof FormData
  const response = await fetch('/api/' + path, {
    method: method ?? (body === undefined ? 'GET' : 'POST'),
    headers: { 'X-OpenHealth': '1', ...(!form && body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: form ? body : JSON.stringify(body), cache: 'no-store',
  })
  const result = response.headers.get('content-type')?.includes('json') ? await response.json() : null
  if (response.status === 401 && path !== 'login') location.reload()
  if (!response.ok) throw new Error(result?.error || `Request failed (${response.status}).`)
  return result
}
export function modal(title, body, cls = '') {
  const el = $('#modal')
  if (el.open) el.close()
  el.className = cls
  el.innerHTML = `<div class="modal-head"><h2 id="modal-title">${esc(title)}</h2>${small('close', 'Close', 'close')}</div><div class="modal-body">${body}</div>`
  el.showModal()
  el.scrollTop = 0
  $('.modal-body [autofocus]', el)?.focus()
}
export function close() { $('#modal').close() }
export function bindDialog(el, cleanup) {
  // Dragging a selection past the edge shouldn't count as clicking the backdrop.
  let pressedOutside = false
  const beyond = e => {
    if (e.target !== el) return false
    const box = el.getBoundingClientRect()
    return e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom
  }
  el.addEventListener('pointerdown', e => { pressedOutside = beyond(e) })
  el.addEventListener('click', e => {
    if (pressedOutside && beyond(e)) el.close()
    pressedOutside = false
  })
  el.addEventListener('close', async () => {
    await Promise.allSettled(el.getAnimations().map(a => a.finished))
    if (!el.open) cleanup()
  })
}
let noticeTimeout
export function toast(message) {
  const el = $('#notice')
  el.textContent = message
  el.classList.add('show')
  clearTimeout(noticeTimeout)
  noticeTimeout = setTimeout(() => el.classList.remove('show'), 4800)
}
export function showError(error, root = $('#modal[open] .modal-body') || $('main') || $('#app')) {
  if (!root.isConnected) root = $('#modal[open] .modal-body') || $('main') || $('#app')
  let alert = $('.error', root)
  if (!alert) {
    alert = document.createElement('div')
    alert.className = 'error'
    alert.setAttribute('role', 'alert')
    root.prepend(alert)
  }
  alert.textContent = error.message || String(error)
  alert.scrollIntoView({ block: 'nearest' })
}
export function owner() {
  if (!s.db.demo) return true
  actions.setup()
  return false
}
export async function mutate(path, body, message = 'Saved', method) {
  if (!owner()) return
  const result = await api(path, body, method)
  close()
  await s.reload()
  toast(message)
  return result
}
export function confirmDialog(title, info, label, fn) {
  modal(title, `<p>${esc(info)}</p><footer>${button('close', 'Cancel')}${button('confirm', label, '', 'btn danger')}</footer>`)
  actions.confirm = fn
}
