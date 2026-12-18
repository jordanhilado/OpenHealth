import { $, s, actions, forms, changes, api, icon, badge, button, small, cap, esc, field, area, select,
  modal, close, fmt, fullDate, timestamp, group, tip, pill, submit, owner, rowActions,
  mutate, toast, original, confirmDialog, shift, durationField, duration, UNIT_CHOICES } from './ui.js'

function runList(list) {
  return list.map(r => `<details class="run"><summary><div class="line-item">
    ${badge(r.status === 'success' ? 'check' : r.status === 'running' ? 'sync' : 'info', { error: 'rose', partial: 'orange', running: 'blue' }[r.status])}
    <div class="grow"><b>${esc(r.source)}</b><small>${timestamp(r.started)} · ${r.added} new · ${r.changed} updated · ${r.unchanged} unchanged</small></div>
    ${pill(r.status, { error: 'rose', partial: 'orange', running: 'blue' }[r.status])}${icon('down', 17)}</div></summary>
    <p>${esc(r.detail || 'Completed.')}</p><div class="row"><small>Finished: ${r.ended ? timestamp(r.ended) : 'In progress'}</small>${original(r)}</div></details>`).join('')
}
// First-run checklist. It shows until the vault holds a daily reading or workout, then disappears on its own.
export function gettingStarted() {
  const { connected, sources = {}, profile: p, demo, syncing, poll, capabilities: c = {} } = s.db
  if (demo || Object.keys(sources).length) return ''
  const waiting = connected && (syncing || !poll)
  const data = !connected ? `Connect COROS for automatic sync${c.online ? '' : ' (off while this server runs offline)'}, or import an export from COROS, Apple Health, Strava or Garmin.`
    : waiting ? 'COROS is connected and the first import is running. The last 14 days arrive first, then older history in the background. This page updates on its own.'
    : 'COROS is connected, but no readings have arrived yet. Open the COROS app so your watch uploads, then choose Sync now. Sync history below shows what each attempt returned.'
  const steps = [
    [true, 'Create your vault', 'Done. Your passphrase cannot be recovered, so keep it in a password manager.', ''],
    [false, 'Bring in your data', data, connected ? (waiting ? '' : button('sync-now', 'Sync now', 'sync', 'btn primary'))
      : `${button('import', 'Import files', 'upload')}${c.online ? button('connect', 'Connect COROS', 'watch', 'btn primary') : ''}`],
    [false, 'Check your settings', `${p.units === 'us' ? 'Imperial' : 'Metric'} units · ${p.timezone.replaceAll('_', ' ')} · sleep goal ${duration(p.sleep_goal, false)} · ${fmt(p.step_goal)} steps a day.`,
      `<a class="btn" href="#settings">${icon('settings', 17)}Review settings</a>`],
  ]
  return `<article class="panel start">${cap('Get started', pill('1 of 3 done', 'neutral'))}
    <ol class="list">${steps.map(([done, title, text, cta], i) => `<li class="line-item">
      ${done ? badge('check') : `<span class="badge neutral" aria-hidden="true">${i + 1}</span>`}
      <div class="grow"><b>${title}</b><small>${esc(text)}</small></div>${cta ? `<div class="actions">${cta}</div>` : ''}</li>`).join('')}</ol></article>`
}
function syncWarning() {
  const { connected, sources, syncing, poll } = s.db
  if (!connected || syncing || !poll) return ''
  if (poll.status === 'error') return `<div class="warning">${icon('info', 17)}<span>The last sync failed. Open the newest entry in Sync history below for the reason.</span></div>`
  return sources.COROS ? '' : `<div class="warning">${icon('info', 17)}<span>The last sync finished without any readings. Check that your watch has uploaded to the COROS app, then sync again.</span></div>`
}
function integration() {
  const { connected, sources, profile: p, runs, demo, syncing, history } = s.db
  const coros = sources.COROS
  const last = s.db.poll
  return `${gettingStarted()}<div class="columns">
    <article class="panel stack"><div class="row">${badge('watch')}${pill(connected ? 'Connected' : 'Not connected', connected ? 'teal' : 'neutral')}</div>
      <h2>COROS</h2><p>Read workouts, sleep, HRV and daily health from your account. No Partner API approval or AI account needed.</p>
      ${connected ? `<div class="sync-stats"><span>Latest measurement day</span><b>${coros ? fullDate(coros.latest) : 'Not yet received'}</b>
        <span>Last attempt</span><b>${timestamp(last?.started)}</b><span>Data last received</span><b>${timestamp(s.db.received)}</b>
        <span>Automatic sync</span><b>${p.sync_minutes ? `Every ${p.sync_minutes} min` : 'Off'}</b>
        ${history ? `<span>History import</span><b>${history.done ? `Complete${coros ? ` · from ${fullDate(coros.first)}` : ''}`
          : !p.sync_minutes ? 'Paused while automatic sync is off' : history.wait ? 'Paused by COROS, retrying soon'
          : `In progress · reached ${fullDate(history.end)}`}</b>` : ''}</div>
        ${syncWarning()}<div class="actions">${button('disconnect', 'Disconnect', '', 'text-link')}${button('extra', 'More data', 'download')}
          ${button('sync-options', syncing ? 'Syncing…' : 'Sync dates', 'sync', `btn primary ${syncing ? 'spin' : ''}`)}</div>` :
        `<div class="grow"></div>${button('connect', 'Connect COROS', 'watch', 'btn primary')}`}
    </article>
    <article class="panel stack"><div class="row">${badge('upload', 'blue')}${pill('Local import', 'blue')}</div>
      <h2>Import health data</h2><p>Bring in a COROS Training Hub export, Apple Health archive, lab results or another app’s data.</p>
      <div class="chips">${['FIT', 'FIT.GZ', 'TCX', 'GPX', 'ZIP', 'XML', 'CSV', 'JSON'].map(k => pill(k, 'neutral')).join('')}</div>
      ${button('run-import', 'Strava, Garmin & TrainingPeaks history', 'run', 'text-link')}
      <div class="grow"></div><div class="row">${button('import-guide', 'Formats & templates', 'info', 'text-link')}${button('import', 'Import files', 'upload')}</div>
    </article></div>
    ${tip('Your watch must first sync to the COROS app and cloud. OpenHealth checks COROS for new uploads; it cannot trigger the watch’s Bluetooth sync. “Last attempt” is when OpenHealth last asked, and “Latest measurement day” is the newest day COROS returned.')}
    <article class="panel">${cap('Source coverage', button('raw', 'Browse data', 'sources', 'btn compact'))}
      ${Object.keys(sources).length ? Object.entries(sources).map(([name, val]) => `<div class="line-item">${badge('activity')}
        <div class="grow"><b>${esc(name)}</b><small>${fmt(val.count)} daily records and workouts · Last changed: ${demo ? 'Sample' : timestamp(val.updated)}</small></div>
        <span><small>Latest data</small><br><b>${fullDate(val.latest)}</b></span></div>`).join('') :
        '<p>No readings yet. Connect a source above or add a manual entry.</p>'}
      <p class="footnote">${fmt(s.db.duplicates)} cross-source workout matches counted once. Manual daily readings take precedence, then COROS. Totals from devices are never added together.</p>
    </article>
    <article class="panel">${cap('Sync history', button('history', 'Full history', 'clock', 'btn compact', '0'))}
      ${runs?.length ? runList(runs) : '<p>No sync attempts yet. Imports and COROS polls will appear here.</p>'}</article>`
}

function backup() {
  return `<article class="panel stack">${cap('Export your data')}
    <p>A full backup contains your normalized records, profile, import history and original files. It excludes passwords, app tokens and COROS authorization.</p>
    <div class="row">${button('export', 'Full backup · ZIP', 'download', 'btn primary', 'zip')}${button('export', 'Records · JSON', 'download', 'btn', 'json')}${button('export', 'Daily metrics · CSV', 'download', 'btn', 'csv')}</div>
    ${tip('Downloads may contain sensitive health and location data. Encrypt them before using cloud storage. To restore, create an empty vault and run the restore command in the README.')}
    </article><article class="panel stack">${cap('Original files', pill(fmt(s.db.file_count || 0), 'neutral'))}
    <p>Download archived uploads, clinical attachments and unmodified COROS tool results, including fields not yet displayed.</p>
    <div class="row">${button('files', 'Browse files', 'sources', 'btn', '0')}${button('raw', 'View source rows', 'code')}</div></article>`
}
function apiPanel() {
  return `<article class="panel stack">${cap('Connected apps', button('create-token', 'New token', 'plus', 'btn compact'))}
    <p>Give a personal iOS app, script or automation its own revocable token. The API only covers daily metrics and workouts. Private notes, GPS samples, lab results, conversations and files are excluded.</p>
    <div>${button('clients', 'Manage tokens', 'code')}</div></article>
    <article class="panel stack">${cap('Personal API · v1')}
    <p>Send <code>Authorization: Bearer YOUR_TOKEN</code> from a trusted client over HTTPS. Use the Keychain on iOS, not a token embedded in app code.</p>
    <h3>Read measurements or calculated days</h3>
    <pre>GET /api/v1/entries?kind=activity&amp;limit=100&amp;offset=0
GET /api/v1/days?from=${shift(s.db.today, -6)}&amp;to=${s.db.today}</pre>
    <h3>Sync a daily summary or workout</h3>
    <pre>POST /api/v1/ingest
Content-Type: application/json

${esc(JSON.stringify({ days: [{ day: s.db.today, rhr: 56, hrv: 48, steps: 6302 }], activities: [
    { day: s.db.today, sport: 'Running', duration: 32, distance: 5.2, external_id: 'my-run-123' }] }, null, 2))}</pre>
    ${tip('Send cumulative totals per date, not increments. Reusing the same workout external_id updates that workout. Durations are minutes and distances are km.')}
    </article>`
}
export function sources() {
  const view = s.tabs.sources || 'connect'
  return group('sources', [['connect', 'Connections'], ['api', 'Personal API'], ['backup', 'Files & export']]) +
    (view === 'connect' ? integration() : view === 'api' ? apiPanel() : backup())
}
actions.connect = () => {
  if (!owner()) return
  modal('Connect COROS', `<form data-form="connect" class="stack">
    <p>Authorize OpenHealth directly with COROS. Your COROS password stays on their site. This connector calls read tools only.</p>
    ${select('region', 'Account region', [['us', 'United States & other regions'], ['eu', 'Europe'], ['cn', 'Mainland China']], s.db.region)}
    ${tip('After you approve, OpenHealth imports the last 14 days, then works back through your older history in the background. Original replies are saved locally. Automatic sync can be turned off in Settings.')}
    ${submit('Continue to COROS', 'arrow')}</form>`)
}
forms.connect = async data => { location.assign((await api('coros/authorize', data)).url) }
actions.disconnect = () => confirmDialog('Disconnect COROS?', 'Stop sync and remove stored authorization. Existing health data will stay in your vault.', 'Disconnect', async () => {
  const result = await api('coros/disconnect', {})
  close(); await s.reload()
  toast(result.revoked ? 'COROS disconnected' : 'Disconnected locally. Revoke access in COROS too.')
})
actions['sync-now'] = () => forms.sync({})
actions['sync-options'] = () => {
  if (s.db.syncing) return toast('A sync is already running.')
  modal('Sync COROS history', `<form class="stack" data-form="sync">${field('end', 'Last day', 'date', s.db.today, `max="${s.db.today}" required`)}
    ${field('days', 'Days to retrieve (1–31)', 'number', 7, 'min="1" max="31" required')}
    <p>Backfill earlier dates or refresh late uploads. Identical data will not create new entries.</p>${submit('Sync dates', 'sync')}</form>`)
}
forms.sync = async data => {
  await api('coros/sync', data)
  close(); await s.reload()
  toast('Sync started. Data sources shows the result when it finishes.')
}
actions.extra = () => modal('Archive more COROS data', `<form class="stack" data-form="extra">
  <p>Save additional read-only tool responses, including high-resolution samples. Responses are saved under Files & export, not substituted for daily readings.</p>
  ${select('tool', 'COROS read tool', s.db.extras)}
  ${area('params', 'Arguments (JSON)', JSON.stringify({ startDate: s.db.today.replaceAll('-', '') }), 'required')}
  <a class="text-link" href="https://github.com/coroslab/COROS-MCP/blob/main/docs/en/tools.md" target="_blank" rel="noreferrer">Tool arguments and limits ${icon('upRight', 15)}</a>
  ${tip('FIT downloads share a COROS limit of 50 files per 24 hours. Use a cursor in a new request for paged results.')}
  ${submit('Fetch and archive', 'download')}</form>`)
forms.extra = async data => {
  const r = await api('coros/extra', { tool: data.tool, arguments: JSON.parse(data.params) })
  await s.reload()
  modal('Reply archived', `<div class="stack">${original(r)}<p>Open sync history for details about any imported FIT sessions.</p></div>`)
}
actions['import-guide'] = () => modal('Import guide', `<div class="stack">
  <h3>COROS</h3><p>In <a href="https://t.coros.com/" target="_blank" rel="noreferrer">Training Hub</a>, select Activity List → Export Data. Choose FIT (the watch’s full recording; TCX is a smaller fallback) and import the ZIP as it is. Use Connect COROS for daily readings.</p>
  <h3>Apple Health</h3><p>On iPhone, open Health → your profile picture → Export All Health Data. Select the ZIP or its export.xml. The full file is retained, including any unsupported categories. Export only what you want stored on this server.</p>
  <h3>CSV / JSON</h3><p>UTF-8, YYYY-MM-DD, minutes, kilometers, kg, kcal, bpm, ms, blood glucose mg/dL. Use the column names below. Omit unavailable values.</p>
  <pre>day,steps,sleep,hrv,rhr,stress,spo2
${s.db.today},8400,452,62,52,31,98</pre>
  <pre>kind,day,title,value,unit,low,high
lab,${s.db.today},Ferritin,63,ng/mL,20,150</pre>
  <p>Also accepts clinical FHIR JSON, or the Personal API’s daily/workout JSON. See README for the full schema.</p>
  ${button('import', 'Import files', 'upload', 'btn primary')}</div>`)
actions.import = () => {
  if (!owner()) return
  modal('Import health data', `<form class="stack" data-form="import">
    <label class="drop-zone">${icon('upload', 30)}<b>Drop files here or choose files</b>
      <small>FIT, FIT.GZ, TCX, GPX, ZIP, XML, CSV or JSON · up to 500 MiB each</small>
      <input required type="file" name="files" multiple accept=".fit,.gz,.tcx,.gpx,.xml,.zip,.csv,.json"></label>
    ${select('csv_units', 'Garmin / single-distance Strava CSV units', [['metric', 'Kilometers'], ['us', 'Miles']], s.db.profile.units)}
    ${tip('Originals are kept on this server, including GPS and any unmapped fields. Repeat uploads update matching records instead of adding them twice.')}
    <div id="import-results" class="stack tight" aria-live="polite"></div>
    <footer>${button('import-guide', 'View formats', 'info', 'text-link')}${submit('Import files', 'upload')}</footer></form>`)
  const zone = $('.drop-zone')
  zone.ondragover = e => { e.preventDefault(); zone.classList.add('over') }
  zone.ondragleave = () => zone.classList.remove('over')
  zone.ondrop = e => { e.preventDefault(); zone.classList.remove('over'); $('input', zone).files = e.dataTransfer.files }
}
forms.import = async (_, form, fd) => {
  const output = $('#import-results')
  output.replaceChildren()
  for (const file of fd.getAll('files')) {
    const p = document.createElement('p')
    p.textContent = `Reading ${file.name}…`
    output.append(p)
    const body = new FormData()
    body.append('file', file)
    body.append('csv_units', fd.get('csv_units'))
    try {
      if (file.size > 500 * 1024 ** 2) throw new Error('Over 500 MiB. Split this file into smaller exports.')
      const result = await api('import', body)
      p.textContent = `${file.name}: ${result.added} added, ${result.changed} updated, ${result.unchanged} unchanged. ${result.notes.join(' ')}`
    } catch (e) {
      p.className = 'error'
      p.textContent = `${file.name}: ${e.message}`
    }
  }
  form.reset()
  await s.reload()
  if (s.db.days.length) output.insertAdjacentHTML('beforeend', button('latest', 'See latest measurements', 'arrow'))
}
actions.latest = () => { s.day = s.db.days.at(-1).day; close(); location.hash = 'overview'; s.render() }
actions.export = fmt => { if (owner()) location.assign(`/api/export/${fmt}`) }
actions.clients = async () => {
  if (!owner()) return
  const list = await api('clients')
  modal('Personal access tokens', `<div class="stack">${list.map(c => `<div class="line-item">
    <div class="grow"><b>${esc(c.name)} · ${esc(c.scope)}</b><small>Last used: ${timestamp(c.used)}</small></div>
    ${button('revoke', 'Revoke', 'trash', 'btn compact', c.id)}</div>`).join('') || '<p>No apps have access.</p>'}
    ${button('create-token', 'New token', 'plus')}</div>`)
}
actions['create-token'] = () => {
  if (!owner()) return
  modal('Create personal token', `<form data-form="token" class="stack">
    ${field('name', 'App name', 'text', '', 'maxlength="70" required')}
    ${select('scope', 'Permission', [['read', 'Read metrics and workouts'], ['write', 'Write from this app only'], ['both', 'Read and write']])}
    ${submit('Create token', 'lock')}</form>`)
}
forms.token = async data => {
  const r = await api('clients', data)
  modal('Save this token now', `<div class="stack"><p>Only displayed once. Store it privately in your app.</p><pre>${esc(r.token)}</pre>${button('close', 'Done', 'check', 'btn primary')}</div>`)
}
actions.revoke = id => confirmDialog('Revoke access?', 'The client loses access immediately. Its imported entries will stay.', 'Revoke', async () => {
  await api(`clients/${id}`, undefined, 'DELETE')
  await actions.clients()
})
function pager(act, offset, length, page = 50) {
  return `<footer>${offset ? button(act, 'Previous', 'left', 'btn', Math.max(0, offset - page)) : ''}
    ${length === page ? button(act, 'Next', 'right', 'btn', offset + page) : ''}</footer>`
}
actions.files = async (n = 0) => {
  if (!owner()) return
  const list = await api(`files?offset=${n}`)
  modal('Original files', `<div class="stack">${list.map(f => `<div class="line-item"><div class="grow"><b>${esc(f.name)}</b>
    <small>${esc(f.category)} · ${fmt(f.size / 1024)} KiB · ${timestamp(f.created)}</small></div>
    ${original({ file: f.sha })}${small('delete-file', 'Delete original', 'trash', f.sha)}</div>`).join('') || '<p>No more originals.</p>'}
    ${pager('files', +n, list.length)}</div>`, 'wide')
}
actions['delete-file'] = sha => confirmDialog('Remove original file?', 'This removes the uploaded bytes, not the measurements and notes extracted from them.', 'Delete file',
  () => mutate(`files/${sha}`, undefined, 'Original removed', 'DELETE'))
actions.history = async n => {
  if (!owner()) return
  const list = await api(`history?offset=${n}`)
  modal('Sync history', `${runList(list) || '<p>No more attempts.</p>'}${pager('history', +n, list.length)}`, 'wide')
}
actions.raw = async (n = 0) => {
  if (!owner()) return
  const list = await api(`entries?offset=${n}&limit=30`)
  modal('Source records', `<p>All saved values before dashboard merging, newest date first.</p>
    ${list.map(i => `<details class="run"><summary>${fullDate(i.day)} · ${esc(i.kind)} · ${esc(i.source)}</summary>
      <pre>${esc(JSON.stringify(i, null, 2))}</pre><footer>${rowActions(i, !['chat', 'event', 'custom_chart', 'race_result'].includes(i.kind))}</footer></details>`).join('') || '<p>No more entries.</p>'}
    ${pager('raw', +n, list.length, 30)}`, 'wide')
}

export function settings() {
  const p = s.db.profile, c = s.db.capabilities
  return `<article class="panel">${cap('Preferences')}
    <form data-form="profile" class="stack prefs">
      <div class="grid">
      <h3 class="full group-title">Profile</h3>
      ${field('name', 'Name', 'text', p.name, 'required maxlength="45"')}
      ${field('timezone', 'Time zone', 'text', p.timezone, 'required list="zones"')}
      ${field('birth_date', 'Birth date (optional, for movement age)', 'date', p.birth_date, `max="${s.db.today}"`)}
      <small class="full">Your name is only used for the greeting and profile menu. Match the time zone to your COROS account; a change applies to new imports, not to days already stored.</small>
      <h3 class="full group-title">Goals</h3>
      ${durationField('sleep_goal', 'Sleep goal', p.sleep_goal)}
      ${field('step_goal', 'Step goal', 'number', p.step_goal, 'min="100" required')}
      ${select('diet', 'Meal preference', ['Any', 'Vegetarian', 'Vegan'], p.diet)}
      ${area('focus', 'Current goal', p.focus, 'maxlength="500"')}
      <h3 class="full group-title">Display</h3>
      ${select('units', 'Units', UNIT_CHOICES, p.units || 'us')}
      ${select('theme', 'Appearance', [['light', 'Light'], ['dark', 'Dark'], ['system', 'Match device']], p.theme || 'system')}
      <h3 class="full group-title">COROS sync</h3>
      ${select('sync_minutes', 'Check COROS for new data', [[0, 'Off'], [15, 'Every 15 minutes'], [30, 'Every 30 minutes'], [60, 'Every hour'], [180, 'Every 3 hours']], p.sync_minutes)}
      <small class="full">Runs on the server, even with the browser closed. Turning it off also pauses the history import.</small>
      <label class="check full"><input name="auto_fit" type="checkbox" ${p.auto_fit ? 'checked' : ''}>Also download the original recording (FIT) for new runs and rides</label>
      <small class="full">Adds GPS routes, laps and second-by-second charts. Up to five activities per date and four dates per 24 hours; these count toward COROS’s 50-file daily quota.</small>
      <label class="check full"><input name="sleep_samples" type="checkbox" ${p.sleep_samples ? 'checked' : ''}>Match COROS sleep stages with heart rate samples during sync</label>
      <small class="full">Downloads detailed sleep and pulse data for the synced dates. The lowest sleeping heart rate is only shown when sleep intervals can be identified.</small></div>
      <datalist id="zones">${['UTC', ...(Intl.supportedValuesOf?.('timeZone') || [])].map(z => `<option value="${esc(z)}"></option>`).join('')}</datalist>
      <footer>${submit('Save settings', 'check')}</footer>
    </form></article>
    <article class="panel stack">${cap('AI provider', button('provider', c.ai ? 'Change provider' : 'Connect AI', 'coach', 'btn compact'))}
      <p>${c.ai ? `${esc(c.provider_name)} · <b>${esc(c.model)}</b>` : 'Use local statistics alone, or connect Claude, Ollama or another model for coaching, meal estimates and personalized planning.'}</p>
      ${c.provider_error ? tip(esc(c.provider_error)) : ''}
      <small>Race forecasts, health charts and scores run locally. Cloud model requests require your permission. Dictation uses a separate speech service or your iPhone keyboard.</small>
    </article>
    <article class="panel stack">${cap('Privacy & integrations')}
    ${[['Whisper · dictation', c.voice], ['Web services · COROS, weather, research', c.online]].map(([name, on]) =>
      `<div class="row"><span>${name}</span>${pill(s.db.demo ? 'Demo' : on ? 'Enabled' : 'Off', on ? 'teal' : 'neutral')}</div>`).join('')}
    <p>No tracking scripts or cloud account. Optional endpoints are controlled on the server. Keep the database on an encrypted volume and use HTTPS on other devices.</p>
    <div class="row">${button('export', 'Back up vault', 'download')}${button('clients', 'App tokens', 'code')}</div></article>
    <article class="panel stack">${cap('Manage vault')}
    <div class="row">${button('password', 'Change passphrase', 'lock')}${s.db.demo ? button('setup', 'Use my data', 'arrow') : button('logout', 'Lock vault', 'lock')}
    ${button('erase', 'Erase health data', 'trash', 'btn danger')}</div></article>`
}
forms.profile = async data => {
  if (!owner()) return
  const goal = Number(data.sleep_goal)
  if (data.sleep_goal === '' || goal < 180 || goal > 840) throw new Error('Sleep goal must be between 3h 0m and 14h 0m.')
  await mutate('profile', { ...data, sync_minutes: Number(data.sync_minutes), auto_fit: !!data.auto_fit, sleep_samples: !!data.sleep_samples }, 'Settings saved')
}
actions.provider = () => {
  if (!owner()) return
  const c = s.db.capabilities
  const choices = c.ai_choices.map(p => [p.id, p.label])
  if (c.ollama) choices.push(['ollama', 'Ollama · server configuration'])
  choices.push(['off', 'Disable AI and remove saved key'], ['server', 'Remove saved key and use server settings'])
  modal('AI provider', `<form class="stack" data-form="provider">
    ${select('provider', 'Provider', choices, c.provider || 'anthropic', 'data-change="provider"')}
    <div class="stack" id="provider-fields"></div>
    ${field('password', 'Confirm vault passphrase', 'password', '', 'required autocomplete="current-password"')}
    <small>Saving replaces the previous vault key for AI. No request is sent to a model until you explicitly use it.</small>
    <footer>${button('close', 'Cancel')}${submit('Save provider', 'lock')}</footer></form>`)
  changes.provider($('[name=provider]', $('#modal')))
}
changes.provider = el => {
  const c = s.db.capabilities, p = c.ai_choices.find(item => item.id === el.value)
  $('#provider-fields').innerHTML = !p ? '' : `
    ${field('model', 'Model ID', 'text', c.provider === p.id ? c.model : p.model, 'required autocapitalize="none" spellcheck="false" maxlength="150"')}
    ${field('api_key', `${p.label} API key`, 'password', '', 'required autocomplete="off" autocapitalize="none" spellcheck="false"')}
    ${p.id === 'anthropic' ? tip('Claude Max: link your Console organization in <a href="https://claude.ai/settings/billing" target="_blank" rel="noreferrer">Billing</a>, then create a <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noreferrer">Claude API key</a> there. API credits and usage are separate from chat limits.') : ''}
    <small>Use only your own key. It is encrypted on this server, never shown again or included in exported backups. Provider terms and billing apply.</small>`
}
forms.provider = async data => {
  await api('inference', data)
  s.filters.mode = 'local'
  close(); await s.reload()
  toast('Provider settings saved')
}
actions.password = () => {
  if (!owner()) return
  modal('Change passphrase', `<form data-form="password" class="stack">${field('current', 'Current passphrase', 'password', '', 'required autocomplete="current-password"')}
    ${field('password', 'New passphrase', 'password', '', 'required minlength="12" autocomplete="new-password"')}
    ${field('confirm', 'Repeat new passphrase', 'password', '', 'required autocomplete="new-password"')}
    ${submit('Change and sign out other sessions', 'lock')}</form>`)
}
forms.password = data => {
  if (data.confirm !== data.password) throw new Error('Passphrases do not match.')
  return mutate('password', data, 'Passphrase changed')
}
actions.erase = () => {
  if (!owner()) return
  modal('Erase all health data?', `<form data-form="erase" class="stack">
    <p>This permanently removes records, files, tokens, history and integrations from this vault. Your sign-in, name and time zone stay. It does not delete remote data or backups.</p>
    ${field('password', 'Passphrase', 'password', '', 'autocomplete="current-password" required')}
    ${field('confirm', 'Type ERASE to confirm', 'text', '', 'required pattern="ERASE"')}
    <footer>${button('close', 'Cancel')}<button type="submit" class="btn danger">Erase data</button></footer></form>`)
}
forms.erase = async data => {
  const r = await api('erase', data)
  close(); s.filters = {}; s.forecast = null; s.city = ''
  await s.reload()
  toast(r.revoked ? 'Health data erased' : 'Erased locally. Revoke access in COROS too.')
}
