# Development

```bash
.venv/bin/python -m unittest discover -s tests -v
node --test tests/*.test.mjs
```

On Windows use `.\.venv\Scripts\python.exe` in place of `.venv/bin/python`. The Node tests (Node 22.7+) cover the dashboard, predictor, report maths and SVG output; Node is not needed in production. Python tests use disposable databases, synthetic files and simulated providers, not personal accounts.

Project layout:

| Path | Contents |
| --- | --- |
| `openhealth/__init__.py`, `__main__.py` | Flask app factory, routes, and the `serve` / `backup` / `restore` / `watch` commands. |
| `openhealth/model.py`, `store.py`, `insights.py` | Input contract and validation, SQLite storage, and score calculations. |
| `openhealth/coros.py`, `ingest.py`, `overnight.py`, `running.py` | COROS sync, file importers, sleeping heart-rate matching and run stream processing. |
| `openhealth/corosble/`, `connectors/coroswatch.py` | Reading a COROS watch over Bluetooth: account key, protocol framing, decoders for the daily and activity files, the sync that files them, and the `watch` command for servers without Bluetooth. `python -m openhealth.corosble.probe` checks a new watch model without storing anything in a vault. |
| `openhealth/coach.py`, `coach_data.py` | Coach conversations, Markdown memory, local answers and scoped, read-only model lookups. |
| `openhealth/overview.py` | Greeting prompt, scoped daily generation permission and cached AI overviews. |
| `openhealth/providers.py`, `services.py`, `portable.py`, `backups.py`, `sample.py` | Model providers, optional network services, portable ZIPs, encrypted backup scheduling and the synthetic demo. |
| `desktop/` | Optional tray launcher, PyInstaller spec and update verification. No desktop dependencies are needed by the server. |
| `openhealth/static/` | The whole web UI: `index.html`, ES modules per page, stylesheets and local assets. No build step. |
| `tests/` | Python `unittest` suites and Node tests for the browser modules. |

Coach stores one editable Markdown body in the vault and projects the managed sections from live data. The first turn's ID identifies a conversation. Preserve turn order and IDs in backups: follow-ups, pins and learned notes depend on them. Keep attachments as references, resolved server-side, not copies of records in the chat request. `static/coach.js` owns the panel outside the page render tree; `static/mentions.js` searches the current vault's reference list.

UI conventions:

- **Type scale.** Font sizes and weights come from the `--text-*` and `--w-*` tokens at the top of `openhealth/static/style.css`. Use a token rather than a pixel value. Sizes that scale with their container or their number (rings, unit suffixes, the largest statistics) are the only exceptions.
- **Colour.** `theme` is the light/dark/system preference; `palette` selects a pair of color sets. Keep `model.PALETTES` and the light/dark selectors in `palettes.css` in sync. The dashboard and Settings previews use the same tokens. `style.css` derives component roles and `dark.css` adjusts elevation. Use the existing tone classes (`teal`, `blue`, `purple`, `orange`, `rose`, `neutral`); keep health meanings consistent when changing the brand color.
- **Fonts.** The interface uses Nunito, a variable font served from `openhealth/static/fonts` under the SIL Open Font License, with semibold as the body weight. Nothing is loaded from a font service; the device's system font is the fallback.
- **Navigation.** `sections` in `app.js` lists the sidebar groups, which the phone's More menu reuses. `nested` in `ui.js` lists pages that open as tabs of another page (Race predictor under Running, Custom charts under Trends).
- **Units.** Values are stored in metric. Convert only for display with the helpers in `ui.js`. Durations are shown as hours and minutes.
- **No inline scripts or third-party assets.** The Content-Security-Policy is `default-src 'self'`.

Dependency pins in `requirements.txt` are generated from `requirements.in` with `uv pip compile --python-version 3.11 --universal --no-emit-index-url requirements.in -o requirements.txt`. The wheel reads its dependency ranges from the same input. `GET /healthz` checks that the web process responds, not whether COROS has new data.

Optional WebKit checks: in a test environment with the app requirements and `playwright` installed, run `python -m playwright install webkit` then `python -m unittest discover -s tests -p mobile_webkit.py -v`. This harness uses a disposable loopback vault to check Coach motion and reduced motion on desktop, touch layouts including 402 × 874 and 874 × 402 CSS pixels at 3×, and palette switching and rendered contrast (4.5:1 for text, 3:1 for chart marks and the logo). It does not require API keys and is not a substitute for testing the exact Safari release, keyboard, home-screen mode or device hardware.

The README screenshot is `docs/screenshot.png`. `node tools/screenshot.mjs` renders it from the demo data with a fixed date, and the Screenshot workflow reruns that on every push to `main` that touches the app, committing the file only when the picture changed. Rendering differs slightly between operating systems, so leave the committed copy to the workflow.

## Releasing

`uv build` builds the sdist and a wheel from it. Test locally with `uvx --from . openhealth --version`. The distribution is **openhealth-tracker**, not the unrelated `openhealth` package. Its entry points and `python -m openhealth` run the same CLI.

Before the first publication, create a pending PyPI Trusted Publisher for `openhealth-tracker`, GitHub repository `jordanhilado/OpenHealth`, workflow `packages.yml`, environment `pypi`. Protect the environment and release tags. No PyPI API token is used. Allow Actions to publish GHCR packages and make the image public after its first push.

Set `__version__` in `openhealth/__init__.py`, run **Packages** manually or on a pull request, and publish a stable GitHub release tagged `v` plus that version. Only a matching, non-prerelease publication in the upstream repository publishes the tested distributions and `ghcr.io/jordanhilado/openhealth` (`linux/amd64` and `linux/arm64`, release tag and `latest`). Pull requests and manual runs never push packages.

### Desktop builds

Use the **Desktop** workflow's manual dispatch to check unsigned packaging on Windows, Apple silicon and Intel Macs without publishing. For a local build on a target platform, use a separate Python 3.12 environment with `python -m pip install -r desktop/requirements.txt`. Set `OPENHEALTH_VERSION` to `openhealth.__version__`, then run:

```bash
python -m PyInstaller desktop/OpenHealth.spec
python -m unittest discover -s tests -p desktop_bundle.py
```

The bundle test starts the frozen app on a temporary loopback port with an isolated vault. To build an installer, use `vpk` matching the version of `velopack` in the desktop requirements; the commands are in [desktop.yml](../.github/workflows/desktop.yml). Do not distribute unsigned builds. The package ID intentionally differs from the vault directory so updating or uninstalling the app does not remove records.

### Signing desktop releases

Restrict the `desktop-release` GitHub environment to trusted release tags and require approval. Configure the following **before** setting the repository variable `DESKTOP_RELEASES` to `true`:

- **Windows:** configure Azure Artifact Signing with a GitHub OIDC federated identity restricted to that environment and the certificate profile signer role. Set `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` and `AZURE_SIGNING_METADATA` (the [signing metadata JSON](https://docs.velopack.io/packaging/signing#signing-via-azure-artifact-signing), never an access token) as variables.
- **macOS:** set `APPLE_TEAM_ID` and `APPLE_APPLICATION_IDENTITY` (`Developer ID Application: Your Name`) as variables. Add `APPLE_CERTIFICATE` (base64 Developer ID Application P12), `APPLE_P12_PASSWORD`, `APPLE_ID` and `APPLE_PASSWORD` (app-specific) as secrets for signing and notarization.
- **Updates:** generate an Ed25519 key pair offline. Use the base64-encoded 32-byte raw public key as the repository variable `OPENHEALTH_UPDATE_PUBLIC_KEY` and the base64-encoded 32-byte private seed as the protected environment secret `OPENHEALTH_UPDATE_PRIVATE_KEY`. Keep an offline copy; changing the public key breaks the update path for existing installs. Do not put the seed in a checkout or build environment.

The release workflow checks the version against the tag, tests the frozen app, verifies Windows signatures and macOS notarization, and signs the package identity, platform, version, filename and SHA-256 digest. It attaches installers and per-platform update feeds only after all three builds succeed. The launcher checks signatures before asking Velopack to download and verify the full package. Builds without a publisher key have no update menu.
