# Development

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
- **Navigation.** `sections` in `app.js` lists the sidebar groups, which the phone's More menu reuses. `nested` in `ui.js` lists pages that open as tabs of another page (Race predictor under Running, Custom charts under Trends).
- **Units.** Values are stored in metric. Convert only for display with the helpers in `ui.js`. Durations are shown as hours and minutes.
- **No inline scripts or third-party assets.** The Content-Security-Policy is `default-src 'self'`.

Dependency pins in `requirements.txt` are generated from `requirements.in` with `uv pip compile --python-version 3.12 --universal --no-emit-index-url requirements.in -o requirements.txt`. `GET /healthz` checks that the web process responds, not whether COROS has new data.

Optional mobile checks: in a test environment with the app requirements and `playwright` installed, run `python -m playwright install webkit` then `python -m unittest discover -s tests -p mobile_webkit.py -v`. This harness runs a disposable loopback vault at touch viewport sizes including 402 × 874 and 874 × 402 CSS pixels at 3×. It does not require API keys and is not a substitute for testing the exact Safari release, keyboard, home-screen mode or device hardware.

The README screenshot is `docs/screenshot.png`. `node tools/screenshot.mjs` renders it from the demo data with a fixed date, and the Screenshot workflow reruns that on every push to `main` that touches the app, committing the file only when the picture changed. Rendering differs slightly between operating systems, so leave the committed copy to the workflow.
