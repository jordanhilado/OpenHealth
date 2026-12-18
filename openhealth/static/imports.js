import { $, s, actions, forms, api, icon, button, esc, action, field, modal, owner, submit, tip } from './ui.js'

const guides = {
  apple: ['Apple Health', '', 'On iPhone, open Health → your picture → Export All Health Data. Save the ZIP to Files and choose it below, or use export.xml. The whole archive is retained, including unsupported categories.'],
  strava: ['Strava', 'https://support.strava.com/en-us/articles/15401919-how-do-i-export-my-strava-data', 'Request an account archive with activities.csv and original activities, or choose Export Original for one workout. FIT.GZ, TCX, GPX and exported streams JSON also work.'],
  garmin: ['Garmin Connect', 'https://support.garmin.com/en-US/?faq=W1TvTPW8JZ6LfJSfK512Q8', 'Choose Export Original, or use the FIT files under uploaded-files in your Garmin account export. Unpack nested ZIPs first. For a CSV, check the distance units below.'],
  trainingpeaks: ['TrainingPeaks', 'https://help.trainingpeaks.com/hc/en-us/articles/204985370-Data-Export', 'Export workout files in batches of up to 12 months. Select the FIT/TCX archive or a workout summary CSV. Only completed workouts are imported.'],
  coros: ['COROS', 'https://t.coros.com/', 'Open Training Hub → Activity List → Export Data. Choose FIT for full recordings and import the ZIP as it is. Use Connect COROS for automatic sync.'],
}

function guide(id) {
  const [name, url, instructions] = guides[id]
  return `<div><h3>${name}</h3><p>${instructions}</p>
    ${url ? `<a class="text-link" href="${url}" target="_blank" rel="noreferrer">${name} export ${icon('upRight', 14)}</a>` :
      button('apple-shortcut', 'Send steps with an iPhone shortcut instead', 'upRight', 'text-link')}</div>`
}

export function importSources() {
  return `<h3>Where is your data?</h3>
    <div class="chips">${Object.entries(guides).map(([id, [name]]) =>
      `<button type="button" class="btn compact" aria-pressed="false" ${action('import-source', id)}>${name}</button>`).join('')}</div>
    <div id="source-help" aria-live="polite"><p>Choose a source for instructions, or upload an export directly. No provider password needed.</p></div>`
}
actions['import-source'] = (id, selected) => {
  for (const b of selected.parentElement.children) {
    b.setAttribute('aria-pressed', String(b === selected))
    b.classList.toggle('primary', b === selected)
  }
  $('#source-help').innerHTML = guide(id)
}
actions['run-import'] = () => modal('Bring in training history', `<div class="stack">
  <p>Download your own records from the provider, then select the files here. No provider password is needed by OpenHealth.</p>
  ${['strava', 'garmin', 'trainingpeaks', 'coros'].map(guide).join('')}
  ${tip('CSV summaries add volume and load, not steady-stream measurements. You can also import a JSON report containing RUNS, DRIFT and WEEKS.')}
  <footer>${s.db.coros_connected ? button('fit-date', 'Get COROS FIT', 'watch') : ''}${button('import', 'Import files', 'upload', 'btn primary')}</footer></div>`)

actions['import-guide'] = () => modal('Import guide', `<div class="stack">
  ${guide('coros')}${guide('apple')}
  <h3>CSV / JSON</h3><p>UTF-8, YYYY-MM-DD, minutes, kilometers, kg, kcal, bpm, ms, blood glucose mg/dL. Use the column names below. Omit unavailable values.</p>
  <pre>day,steps,sleep,hrv,rhr,stress,spo2
${s.db.today},8400,452,62,52,31,98</pre>
  <pre>kind,day,title,value,unit,low,high
lab,${s.db.today},Ferritin,63,ng/mL,20,150</pre>
  <p>Also accepts clinical FHIR JSON, or the Personal API’s daily/workout JSON. See docs/data.md for the full schema.</p>
  ${button('import', 'Import files', 'upload', 'btn primary')}</div>`)

actions['apple-shortcut'] = async () => {
  if (!owner()) return
  const { url, qr } = await api('phone?shortcut=1')
  if (!url) return modal('Apple Health shortcut', `<div class="stack">
    <p>First give your phone a private HTTPS address for OpenHealth. A phone cannot send daily totals to this computer’s loopback address.</p>
    ${button('phone', 'Connect your phone', 'upRight', 'btn primary')}
    ${button('import', 'Import an Apple Health ZIP instead', 'upload')}</div>`, 'narrow')
  modal('Apple Health shortcut', `<form class="stack" data-form="apple-shortcut">
    <p>Send today’s step total from your iPhone without uploading your full history. This is a guided setup in Apple Shortcuts, not a background HealthKit connection.</p>
    <details><summary>Continue on your iPhone</summary>
      <div class="stack"><img class="phone-qr" src="${esc(qr)}" alt="Open this guide on your phone">
      <p>Scan, unlock your vault and continue there. The code never includes a token.</p></div></details>
    ${field('name', 'Name this connection', 'text', 'Apple Health', 'required maxlength="70"')}
    ${tip('Create a separate write-only token on the phone. It can send daily readings and workouts, not read them. Never share a shortcut containing a token.')}
    ${submit('Create write-only token', 'lock')}${button('clients', 'Manage existing tokens', 'code', 'text-link')}</form>`, 'narrow')
}
forms['apple-shortcut'] = async ({ name }) => {
  const { token } = await api('clients', { name, scope: 'write' })
  modal('Set up daily steps', `<div class="stack">
    <p>This token is shown only once. Save it privately. Revoke it under Data sources → Personal API if you lose it.</p>
    <pre>Bearer ${esc(token)}</pre>${button('copy-text', 'Copy Authorization value', 'code')}
    <h3>1. Get one daily total</h3>
    <p>In Shortcuts, use Find Health Samples for Steps starting today. Filter to one source to avoid double-counting. If there are samples, use Calculate Statistics → Sum. Format Current Date as <code>yyyy-MM-dd</code>.</p>
    <a class="btn" href="shortcuts://create-shortcut">Open a new shortcut ${icon('upRight', 16)}</a>
    <h3>2. Send the total</h3><p>Add Get Contents of URL. Choose POST and use this address:</p>
    <pre>${esc(location.origin)}/api/v1/ingest</pre>${button('copy-text', 'Copy address', 'code')}
    <p>Set the Authorization header to the private value above. Choose JSON for Request Body. Add <code>day</code> (Text: formatted date) and <code>steps</code> (Number: sum).</p>
    <h3>3. Check and schedule</h3><p>Run once, approve only the data you intend to send, and check Sync history. In Shortcuts → Automation, choose Time of Day → Daily. Each run updates that day’s total, not an increment.</p>
    ${button('close', 'Done', 'check', 'btn primary')}</div>`)
}
