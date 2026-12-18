import { $, s, actions, forms, api, icon, badge, button, small, cap, blank, esc, field, select, area, modal,
  fmt, fullDate, dayText, items, group, tip, pill, submit, owner, rowActions, us, shift, showError, modelOption, consentField, convert, unitLabel } from './ui.js'

function ask() {
  const first = [s.db.days[0]?.day, s.db.items.at(-1)?.day, s.day].filter(Boolean).sort()[0]
  const memory = items('memory')
  const chat = items('chat').slice(0, s.filters.turns || 8)
  const log = items('journal', s.db.today)[0]
  const next = items('scheduled').filter(i => i.day >= s.db.today && !i.done && !i.paused).at(-1)
  const suggestions = ['Compare HRV and sleep', 'How is my recovery?', 'Review training progress', 'Summarize my nutrition']
  return `<div class="coach-layout"><section class="stack"><article class="panel stack">
    ${cap('Ask about your history', pill('Local by default'))}
    <p>Local analysis calculates trends, averages and correlations for the full selected period. Choose a model for open-ended coaching.</p>
    <form class="stack" data-form="ask">
      <div class="chips">${[['Daily report', 1], ['Weekly report', 7], ['Monthly report', 30], ['Full history', 0]].map(([name, days]) => button('report', name, '', 'btn compact', days)).join('')}</div>
      <div class="grid">${field('from', 'From', 'date', s.filters.askFrom || first, 'required')}${field('to', 'Through', 'date', s.filters.askTo || s.db.today, 'required')}</div>
      <div class="chips">${suggestions.map(v => button('suggest', v, '', 'btn compact', v)).join('')}</div>
      ${area('question', 'Question', '', 'id="question" maxlength="2000" placeholder="How do my HRV and sleep compare?" required')}
      <div class="form-row">${select('mode', 'Analysis engine', [['local', 'Local statistics'], ...modelOption()], s.filters.mode, 'data-change="ai-select"')}
      ${button('dictate', 'Dictate', 'mic')}${submit('Ask coach', 'send')}</div>
      ${consentField(s.filters.mode === s.db.capabilities.provider)}
      ${memory.length && s.db.capabilities.ai ? `<label class="check"><input name="memory" type="checkbox">Include excerpts from up to five recent memory files in model requests</label>` : ''}
    </form>
    ${s.db.capabilities.ai ? tip(`Model mode sends your question, goals, selected health summaries, recent log details and recent chat with this provider to ${esc(s.db.capabilities.provider_name)}. Clinical records and lab panels are excluded.`) :
      tip('For free-form replies, connect Claude or another provider in <a href="#settings">Settings</a>. Local statistics work without a model.')}
    </article>
    ${chat.map(i => `<article class="panel stack"><div class="row"><small>${fullDate(i.day)} · ${i.mode === 'local' ? 'Local statistics' : esc(s.db.capabilities.ai_choices?.find(c => c.id === i.mode)?.label || i.mode)}</small>
      ${small('delete', 'Delete conversation turn', 'trash', i.id)}</div><h3>${esc(i.question)}</h3><p class="prose">${esc(i.answer)}</p></article>`).join('')}
    ${chat.length < items('chat').length ? button('turns', 'Earlier questions', 'down') : ''}
    </section><section class="stack"><article class="panel stack">
      ${cap('Today’s check-in', badge('journal'))}
      <p>${log ? `Energy: ${fmt(log.energy)}/5 · Mood: ${fmt(log.mood)}/5` : 'How do you feel today? Keep a record of your energy, mood and habits.'}</p>
      <b>${esc(log?.goal || s.db.profile.focus)}</b>${button('checkin', log ? 'Update check-in' : 'Check in', 'check')}
      ${next ? `<p>Next: ${esc(next.title)} on ${fullDate(next.day)}.</p>` : ''}
    </article><article class="panel stack">
      ${cap('Planning tools')}<p>Use a local planner for structured workouts and meals you can edit.</p>
      ${button('make-plan', 'Training plan', 'training', 'btn', 'training')}${button('make-plan', 'Meal plan', 'nutrition', 'btn', 'meals')}
    </article>
    <small>For personal tracking only. Verify model replies against your data. For medical questions, talk to a qualified clinician.</small>
    </section></div>`
}

function memory() {
  return `<article class="panel">${cap('Long-term memory', `<div class="actions">${button('document', 'Add file', 'upload', 'btn compact', 'memory')}${button('entry', 'Add preference', 'plus', 'btn compact', 'memory')}</div>`)}
    <p>Keep goals, preferences and context in your own vault. Choose whether to send excerpts with each model request.</p>
    ${items('memory').map(i => `<div class="line-item"><div class="grow"><b>${esc(i.title)}</b><p class="prose">${esc(i.note)}</p></div>
      <div class="actions">${rowActions(i)}</div></div>`).join('') || blank('journal', 'No memory files', 'Add a note or upload plain text or Markdown.')}</article>`
}
function research() {
  return `<article class="panel stack">${cap('Medical research')}
    <form class="form-row" data-form="research">${field('query', 'Search PubMed via Europe PMC', 'search', '', 'required maxlength="300" placeholder="Sleep duration and running performance"')}${submit('Search', 'research')}</form>
    ${tip('Search sends only this query to Europe PMC. Leave out identifying information. Results are references, not medical guidance.')}
    <div id="references" aria-live="polite"></div></article>`
}
export function coach() {
  return group('coach', [['ask', 'Insights'], ['memory', 'Memory'], ['research', 'Research']]) +
    (s.tabs.coach === 'memory' ? memory() : s.tabs.coach === 'research' ? research() : ask())
}
actions.turns = () => { s.filters.turns = (s.filters.turns || 8) + 12; s.render() }
actions.checkin = () => { s.day = s.db.today; actions.entry('journal') }
actions.suggest = val => { $('#question').value = val; $('#question').focus() }
actions.report = value => {
  const today = s.db.today, days = Number(value)
  const first = [s.db.days[0]?.day, s.db.items.at(-1)?.day, today].filter(Boolean).sort()[0]
  $('form[data-form=ask] [name=from]').value = days ? shift(today, 1 - days) : first
  $('form[data-form=ask] [name=to]').value = today
  actions.suggest('Give me a health and training summary for the selected dates.')
}
forms.ask = async data => {
  if (!owner()) return
  await api('ask', { ...data, memory: !!data.memory, consent: !!data.consent })
  Object.assign(s.filters, { askFrom: data.from, askTo: data.to, mode: data.mode })
  await s.reload()
  $('.coach-layout section article:nth-child(2)')?.scrollIntoView({ block: 'nearest' })
}
forms.research = async data => {
  if (!owner()) return
  const refs = await api('research', data)
  $('#references').innerHTML = refs.length ? refs.map(r => `<a class="line-item" href="${esc(r.url)}" target="_blank" rel="noreferrer">
      ${badge('records')}<div class="grow"><b>${esc(r.title)}</b><small>${esc(r.journal)} · ${esc(r.year)}</small></div>${icon('upRight', 16)}</a>`).join('') :
    '<p>No matching references. Try broader terms.</p>'
}
actions.dictate = async () => {
  if (!owner()) return
  if (!s.db.capabilities.voice) {
    modal('Voice dictation', '<p>Configure OPENHEALTH_WHISPER with a self-hosted transcription server, or use your keyboard’s microphone to dictate into the question box.</p>')
    return
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('Recording requires a compatible browser on HTTPS or localhost.')
  modal('Voice dictation', `<div class="stack">${tip('Up to two minutes of audio go to your configured Whisper service when you transcribe. Audio is not saved by OpenHealth.')}
    ${button('record', 'Start recording', 'mic', 'btn primary')}</div>`)
}
actions.record = async (_, btn) => {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const release = () => stream.getTracks().forEach(t => t.stop())
  if (!btn.isConnected || !$('#modal').open) { release(); return }
  let recorder
  try { recorder = new MediaRecorder(stream) } catch (e) { release(); throw e }
  const chunks = []
  let send = false
  recorder.ondataavailable = e => chunks.push(e.data)
  recorder.onstop = async () => {
    release()
    clearTimeout(stop)
    if (!send) return
    const body = new FormData()
    body.append('file', new Blob(chunks, { type: recorder.mimeType }), 'dictation')
    try {
      const result = await api('transcribe', body)
      if (btn.isConnected && $('#question')) {
        $('#question').value = [$('#question').value, result.text].filter(Boolean).join(' ')
        $('#modal').close()
      }
    } catch (e) { showError(e) }
  }
  const stop = setTimeout(() => {
    if (recorder.state !== 'inactive') recorder.stop()
    btn.textContent = 'Limit reached · record again'
    btn.dataset.action = 'record'
  }, 120000)
  $('#modal').addEventListener('close', () => {
    if (recorder.state !== 'inactive') recorder.stop()
    release(); clearTimeout(stop)
  }, { once: true })
  try { recorder.start() } catch (e) { release(); clearTimeout(stop); throw e }
  btn.textContent = 'Stop & transcribe'
  btn.dataset.action = 'transcribe'
  actions.transcribe = () => {
    send = true
    btn.textContent = 'Transcribing…'
    btn.dataset.action = 'busy'
    recorder.stop()
  }
}
actions.busy = () => {}

function temperature(value) {
  return value == null ? '—' : `${fmt(us() ? value * 1.8 + 32 : value, 0)}°${us() ? 'F' : 'C'}`
}
function condition(code) {
  if (code == null) return 'No reading'
  if (code === 0) return 'Clear'
  if (code <= 3) return ['Clear', 'Mainly clear', 'Partly cloudy', 'Overcast'][code]
  if (code < 50) return 'Fog'
  if (code < 60) return 'Drizzle'
  if (code < 70) return 'Rain'
  if (code < 80 || code === 85 || code === 86) return 'Snow'
  if (code < 90) return 'Showers'
  return 'Thunderstorms'
}
export function weather() {
  const data = s.forecast, c = data?.current, d = data?.daily
  return `<article class="panel stack">${cap('Live weather & forecast')}
    <form class="form-row" data-form="weather">${field('city', 'City or postal code', 'search', s.city, 'required maxlength="100" placeholder="Seattle"')}${submit('Get forecast', 'weather')}</form>
    ${tip('Only the city or postal code and its approximate coordinates go to Open-Meteo. Your GPS tracks and health data stay private.')}
    </article>${data ? `<section class="panel insight"><h2>${temperature(c.temperature_2m)} · ${condition(c.weather_code)}</h2>
    <p>${esc(data.place)}<br>Feels like ${temperature(c.apparent_temperature)} · ${fmt(c.relative_humidity_2m)}% humidity<br>${fmt(convert(c.wind_speed_10m, 'km/h'))} ${unitLabel('km/h')} wind</p>
    <small>${esc(c.time?.replace('T', ' '))} · ${esc(data.timezone)}</small></section>
    <article class="panel">${cap('Next seven days')}${d.time.map((day, i) => `<div class="line-item">
      ${badge(d.weather_code[i] < 2 ? 'sun' : 'weather', d.weather_code[i] < 2 ? 'orange' : 'blue')}
      <div class="grow"><b>${dayText(day, { weekday: 'long' })}</b><small>${condition(d.weather_code[i])} · ${fmt(d.precipitation_probability_max[i])}% precipitation</small>
      <small>Sunrise ${esc(d.sunrise[i]?.slice(11))} · Sunset ${esc(d.sunset[i]?.slice(11))}</small></div>
      <b>${temperature(d.temperature_2m_min[i])} / ${temperature(d.temperature_2m_max[i])}</b></div>`).join('')}</article>` : ''}
    <small>Weather and geocoding by <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a> · CC BY 4.0 · Location data by GeoNames.</small>`
}
forms.weather = async ({ city }) => {
  if (!owner()) return
  s.forecast = await api('weather', { city })
  s.city = city
  s.render()
}
