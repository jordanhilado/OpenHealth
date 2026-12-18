// Loaded before the app so the saved appearance applies on first paint (the CSP allows no inline scripts).
// The vault's profile setting is authoritative; it is mirrored here so the lock screen matches too.
(() => {
  const media = matchMedia('(prefers-color-scheme: dark)')
  let current = localStorage.getItem('openhealth-theme') || 'system'
  const apply = () => {
    const dark = current === 'dark' || (current === 'system' && media.matches)
    document.documentElement.classList.toggle('dark', dark)
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#1f2023' : '#f2f2f7')
    // As a home-screen app on iPhone, a dark page runs edge to edge under the status bar. A light page asks for the
    // standard bar instead, because the translucent one always draws white symbols.
    document.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]')?.setAttribute('content', dark ? 'black-translucent' : 'default')
  }
  document.documentElement.classList.toggle('standalone', navigator.standalone === true || matchMedia('(display-mode: standalone)').matches)
  window.setTheme = choice => {
    current = ['light', 'dark', 'system'].includes(choice) ? choice : 'system'
    localStorage.setItem('openhealth-theme', current)
    apply()
  }
  media.addEventListener('change', apply)
  apply()
})()
