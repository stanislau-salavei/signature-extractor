# Architecture

How Signature Extractor («Извлечение подписи») is built, for whoever changes the code. User documentation is in
[README.md](../README.md) / [README.ru.md](../README.ru.md); how a version is released is in
[RELEASING.md](RELEASING.md).

The program is a Windows desktop app in Python 3.13: CustomTkinter/Tk for the window, OpenCV + NumPy + Pillow for
the image work, pi-heif for HEIC, ezdxf for DXF. Every widget is drawn on Tk canvases in logical pixels
(`ui/theme.py`, `S(v)` turns them into device pixels), so the UI is the same at 100 / 125 / 150 % scaling.
Everything runs locally; the only network access is the update check against GitHub Releases.

## Layers

```
main.py ─► ui.app.App (window, pages, dialogs)      ◄─ Tk main thread only
              │  asks / changes                ▲ results delivered on the Tk thread (App._poll_worker)
              ▼                                │
           core.state.AppState            core.worker.Worker (one background thread, task queue)
           (screen, job, batch)                │ runs functions from
                                               ▼
           core.* (processing, export, batch, settings, updater …) — no Tk imports
```

* **`core/`** knows nothing about Tk. It can be imported and tested without a display. The tests check that
  (`tests/test_code_quality.py`).
* **`ui/app.py`, `App`** owns the Tk root, the pages, the dialogs, the worker and the settings. Its methods are
  split into mixins by topic (remark 136). `App` lists them first, so their methods win over the older mixins
  exactly as when they were in `App` itself:

  | mixin | file | what |
  |---|---|---|
  | `WindowStateMixin` | `ui/window_state.py` | window size between launches (remark 92), closing the window, «Закрыть во время сохранения» (127) |
  | `BatchFlowMixin` | `ui/batch_flow.py` | several photos: switching, removing, adding, «Применить ко всем» |
  | `EditFlowMixin` | `ui/edit_flow.py` | edits of one photo (frame, eraser, filters, rotation, undo/redo), screen 2 ⇄ 3 |
  | `OpenFlowMixin` | `ui/open_flow.py` | opening files (dialog, drop, clipboard, command line), loading and processing in the background |
  | `KeysMixin` | `ui/keys.py` | Ctrl shortcuts by physical key, so they work with any keyboard layout (remark 80) |
  | `ReportMixin` | `ui/report.py` | «Сообщить о проблеме» (a prefilled GitHub issue) |

* **`core/state.py`, `AppState`** holds which screen is open and what is loaded (the current `Job`, the `Batch`).
  `app.page`, `app.job` and `app.batch` are properties that read and write it (remark 82).
* **Pages** (`ui/pages/`) get the `App` as `self.app`. They read the state from it, call its methods
  (`app.edit(...)`, `app.go_export()`, `app.show_page(...)`) and translate texts with `app.t(...)`. Pages do
  not talk to each other directly.
* **`core/worker.py`, `Worker`** is a single background thread with a priority queue. `submit(channel, fn,
  on_done, on_error, priority)` runs `fn()` off the Tk thread. A newer submit on the same channel, or
  `cancel(channel)`, drops the older result. Results are delivered by `App._poll_worker`, which polls every 30 ms
  on the Tk thread and only while tasks are pending. Long work must go through the worker (or, for updates, the
  thread in `ui/updates.py`). Widgets must only be touched in `on_done` / `on_error`.

## Module map

### core/

| module | role |
|---|---|
| `processing.py` | the extraction pipeline per photo: `ProcessParams` → `process()` → `ProcessResult` (mask, crop, preview). Re-exports the names moved out in remark 136, so `core.processing.X` still works |
| `image_io.py` | reading photos: supported types, the 50 MB limit, EXIF orientation, DPI, HEIC, reduced JPEG decoding of very large photos (132); size read from the header first, above 500 MP refused, every other format reduced to the working size right after decoding (143) |
| `ink.py` | the automatic ink colour (Lab groups of dark pixels; blue/violet ink vs. grey print) |
| `auto_frame.py` | the automatic crop frame: ink groups, table cells, long lines |
| `doubts.py` | «Требует внимания»: when the result is uncertain (remark 48) |
| `ruling.py`, `tinted.py` | removing plain ruling (72); yellow/tinted paper (73) |
| `rotation.py` | 90° turns of the photo (123) |
| `centerline.py` | stroke centrelines for DXF |
| `export.py` | output sizes, colours, PNG/SVG/DXF writers, file names |
| `export_preview.py` | what screen 3 shows, computed and cached outside the UI (117) |
| `batch.py` | `Job` (one photo + undo history), `Batch` (the strip), `SaveSession` (saving many files) |
| `history.py` | the undo/redo stack |
| `state.py` | `AppState`, see above |
| `worker.py` | `Worker`, see above |
| `settings.py` | `%APPDATA%\Signature Extractor\settings.json`: defaults, atomic write, recovery of a damaged file (128), several windows: each writes only its changed keys into the re-read file under `settings.lock` (144) |
| `i18n.py` | the RU/EN text table and Russian plurals |
| `logs.py` | the rotating log file, one per window: `signature_extractor_<date>_<time>_<pid>.log` (81, 177) |
| `updater.py` | update check, download, SHA-256 and signature check (stage 5, 129, 138) |
| `signing.py` | Ed25519 verification in pure Python and the built-in public key (129); the signed payload includes the version (145) |
| `release_notes.py` | the «What's changed» list of a release for the update dialog (124) |
| `window_geom.py` | window size between launches, no Tk (92) |
| `version.py` | `VERSION`, the repository and licence addresses (the only place they are written) |

### ui/

| module | role |
|---|---|
| `app.py` + the mixins above | the main window |
| `shell.py` | the header: stepper and the ⋯ menu button |
| `pages/import_page.py` | screen 1: drop zone, tips, «processing» state |
| `pages/process_page.py`, `pages/preview.py` | screen 2: toolbar, preview (before/after, frame, eraser, eyedropper, zoom), filter cards, photo strip |
| `pages/export_page.py`, `pages/export/` | screen 3: option cards, preview box, saving (`save_flow.py`) |
| `pages/settings_page.py` | «Параметры» (Win11-style cards; one layout method per card) |
| `pages/help_page.py` | «Справка» |
| `dialogs/` | content dialogs (`content.py` is the shared frame), colours, sizes, about, the update dialog |
| `widgets/` | canvas-drawn controls: `base.py` (`Box`, focus hooks), `controls.py`, `overlay.py` (menus, popups, tooltips), `scroll.py`, `batch.py` (info bar, strip) |
| `focus.py` | keyboard focus: Tab order, the focus ring, Enter/Space, arrows in groups (134) |
| `gfx.py` | anti-aliased shapes with PIL, cached |
| `theme.py` | colour tokens (light/dark), fonts, `S()` |
| `updates.py` | the UI side of updates: silent start-up check, «Проверить обновления», download, install |
| `platform_win.py` | Windows integration: DPI awareness, title bar colours, work area, system theme |
| `smoke.py` | the self-check of the built program in CI (`SE_SMOKE_REPORT`) |

### packaging/

`build.py` builds the installer (PyInstaller onedir + Inno Setup 6, `installer.iss`) and its `.sha256`.
`sign_update.py` makes the update signing key and signs the installer (see RELEASING.md).
`requirements-win.lock` pins the Windows build with hashes; `tests/test_build_pins.py` keeps it in step with
`constraints-win.txt`. The CI workflow is `.github/workflows/build-installer.yml`.

## Main flow: open → process → export

1. **Open** (`ui/open_flow.py`): a file dialog, a drop, a paste or the command line ends up in
   `open_paths(paths)`. One photo becomes a `Job`; several become a `Batch` of `Job`s (files over 50 MB are listed
   as skipped). Screen 1 shows the «processing» state.
2. **Process**: `process_job(job)` submits `core.processing.process(photo, params, state)` to the worker. Other
   batch photos are queued at a lower priority in the background. When the first result arrives, `show_page`
   opens screen 2 (`process_page`).
3. **Edit** (`ui/edit_flow.py`): every change (sensitivity, ink colour, frame, eraser, rotation …) goes through
   `App.edit(**changes)`. It builds a new immutable `EditState`, pushes it to the photo's history (undo/redo)
   and processes the photo again. Stale results are dropped by the worker channel.
4. **Export** (`go_export`): screen 3 reads the processed mask. The preview and the file sizes come from
   `core.export_preview` through the worker. «Сохранить» / «Сохранить в папку…» (`pages/export/save_flow.py`)
   write PNG/SVG/DXF with `core.export`; a batch goes through `SaveSession` («Если файл уже есть», numbering).

Settings (`core.settings`) are read at start and written atomically on every change. Language and theme changes
rebuild the texts in place (`Registry.refresh_all`).

## Texts (i18n)

All visible texts are in **`i18n/strings_ru_en.csv`**: columns `id, screen(s), Russian, English, note`, UTF-8
with BOM. Code never contains UI text; it calls `app.t("section.key", name=value)` (or `app.tn(key, n)` for
counts).

To add a text:

1. Add a row with a new `id` (`<area>.<what>`, e.g. `update.not_genuine.title`), both languages, and a note:
   where it is shown, the remark number and date, and `PROPOSED, awaiting approval` until the owner approves the
   wording. Then remove `PROPOSED` and add `Approved <date>`.
2. Russian plurals: the Russian cell holds the «few» form; the other forms go in the note as `one: …` /
   `many: …` (see `core/i18n.py`). English uses `one: … | other: …`.
3. The table is compared with the original prompt table (`docs/prompt_v2/i18n/strings_ru_en.csv`, never
   edited). Every new, changed or removed row must be listed in `tests/i18n_prompt_diff.py` (`ADDED`,
   `CHANGED`, `REMOVED`).
4. Run `tests/test_i18n_texts.py`. It checks the CSV format, the prompt diff, that every key used in the code
   exists, and the text rules (no final period in short labels, no «AI» …).

## Tests

```
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
python -m pytest -q tests
```

The UI tests need a display. On Linux run them under Xvfb (`DISPLAY=:91`). Set `SE_NO_UPDATE_CHECK=1`, and set
`SE_FONT_ALIASES=1` with a fonts.conf that maps Segoe UI to an installed font, so text widths are stable.
Tests that need real photos (`SE_R48_DIR`, `SE_PRIVATE_DIR`, `tests/data/*.png` that are not in git) skip
without them.

Layout (remark 137): **one test file per module or screen**: `test_processing.py`, `test_export.py`,
`test_open_flow.py`, `test_save_flow.py`, `test_settings_page.py`, `test_updater.py`, `test_focus.py` …
Cross-cutting checks are in `test_code_quality.py` (ruff, every `except` logs, lazy imports, no Tk in `core`),
`test_i18n_texts.py` and `test_packaging.py` (installer, workflow, build pins). Test names keep the remark or
stage they come from (e.g. `test_r92_…`), so a behaviour can be traced back to the request.

Shared pieces:

* `tests/conftest.py`: `app` (one window per test module, 1280×720), `app_small` (the same window at
  1024×616), `settings_app` (1024×768 with «Параметры» open), `settings_mod` (a reloaded `core.settings`
  with a temporary `%APPDATA%`).
* `tests/ui_helpers.py`: `fresh_app`, `pump`, `descendants`, `open_photo`, `signature_sheet`.

Only one Tk root may live at a time in a test process: images are bound to the first root. Tests that need
another window size resize the shared `app` instead of creating a second one.

CI (`build-installer.yml`, Windows) runs ruff, the whole test suite (remark 146), the build, a smoke test of the built
program and the installer screenshots. The full suite also runs locally before every push.
