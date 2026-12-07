# Releasing

How a new version of Signature Extractor is released. Work happens on `develop`; `main` only ever holds released
versions. A release is made only on the owner's command: nothing below is done automatically.

Version numbers (remark 84): `1.0` → tag `v1.0` (not `v1.0.0`); fixes add a third number (`v1.0.1`, `v1.0.2`),
features raise the second (`v1.1`). Below, `X.Y.Z` stands for the new version.

## 1. Version

Set the version in **`core/version.py`**, the only place it is written:

```python
VERSION = "X.Y.Z"
```

`RELEASE_TAG` (`"v" + VERSION`), the installer name (`SignatureExtractor-X.Y.Z-setup.exe`), the About dialog and
the update check all read it from there. `tests/test_packaging.py` checks the current version; update the
expected value there in the same commit.

## 2. Release notes

1. Copy `docs/release_notes/TEMPLATE.md` to `docs/release_notes/vX.Y.Z.md` (the file name is the tag).
2. Fill in both languages. Keep the hidden marker lines `<!-- lang:ru -->` and `<!-- lang:en -->` before the two
   blocks, and the headings exactly `**Что изменилось**` and `**What's changed**`. One change per `- ` line, short
   and user-facing. The update window (dialog 32) shows that list in the UI language; the «Установка» /
   "Installation" section is not shown in the app.
3. Do not add the SHA-256 line: CI appends it to the release body.
4. The owner approves the wording before the tag is pushed.

`tests/test_release_notes.py` checks that every notes file after v1.0.1 has a change list in both languages.
Remark 152: it also fails as soon as `core/version.py` names a version without its notes file, so a tag (which
the rulesets don't let you delete or move) is never pushed without notes.

## 3. Tests

```
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
python -m pytest -q tests
```

Run the full suite (the UI tests need a display; see [ARCHITECTURE.md](ARCHITECTURE.md#tests)). CI on Windows runs
ruff, the whole test suite (remark 146), the build and a smoke test of the built program. A manual run of the workflow
(**Actions → Build installer → Run workflow** on `develop`, or `gh workflow run build-installer.yml --ref develop`)
gives a test installer as the artifact `SignatureExtractor-X.Y.Z-setup`; nothing is published.

## 4. Merge into main

Commit the version and the notes on `develop`, push, wait for a green CI run, then fast-forward `main`:

```
git checkout main
git pull --ff-only
git merge --ff-only develop
git push origin main
```

If `--ff-only` refuses, `main` has commits that are not in `develop`; sort that out first, never force-push `main`.

Remark 145: GitHub rulesets protect `main` and the `v*` tags (**Settings → Rules → Rulesets**):

* `main`: no force-push and no deletion, for everyone; only a repository admin (the owner) may update it, so the
  fast-forward push above works for the owner and for nobody else;
* tags `v*`: no deletion and no moving an existing tag, for everyone; only a repository admin may create one.

A tag pushed by mistake therefore can't be deleted or moved; pick the next version instead (or, if it really
must go, switch the tag ruleset off for that one step on GitHub, then on again).

## 5. Tag

On `main`, create an annotated tag and push only that tag:

```
git tag -a vX.Y.Z -m "Signature Extractor X.Y.Z"
git push origin vX.Y.Z
```

## 6. Draft release (CI)

The tag push starts `.github/workflows/build-installer.yml`. It

* checks that the tag equals `"v" + VERSION` from `core/version.py` (otherwise the build fails);
* builds the installer and its `.sha256`, and signs it into `.sig` with the secret `UPDATE_SIGNING_KEY`
  (see [Update signing key](#update-signing-key)); the signature covers the version too (remark 145). Only a tag
  build is signed. **A tag build without the secret fails**, and the draft job refuses to create a release
  without the `.sig`;
* creates a **draft** release `vX.Y.Z` with these files and the body `docs/release_notes/vX.Y.Z.md` plus the
  SHA-256 line. Without the notes file the job fails.

CI never publishes. Check the draft on GitHub (files, notes, SHA-256), and install it once on Windows.

## 7. Publish

```
gh release edit vX.Y.Z --draft=false --latest
```

`--latest` matters: the app asks `releases/latest` for updates, so users see the new version only after this.
Check `gh release view vX.Y.Z` and, in an older installed version, «Проверить обновления».

## Update signing key

Remark 129: the app checks an Ed25519 signature (`SignatureExtractor-X.Y.Z-setup.exe.sig`) of a downloaded update
before it starts the installer. **The signature is mandatory** (remark 140): a release without a `.sig` asset, a
`.sig` that cannot be downloaded or read, or one that does not match the key built into the app means the update
is deleted and not installed («Не удалось проверить подлинность обновления»). So every release must carry the
`.sig`; never upload an installer to a release by hand without its `.sig`.

**Current key:** made on 2026-12-07. The private key is the repository secret `UPDATE_SIGNING_KEY`; the public
key is `UPDATE_PUBLIC_KEY` in `core/signing.py`. Remark 145: CI signs **only release (tag `v*`) builds**; pull
request and manual builds are never signed, so a signed installer exists only inside a release.

What is signed (remark 145): the bytes `Signature Extractor update` + newline + `version X.Y.Z` + newline + the
installer (`core.signing.UpdatePayload`). The `.sig` file has two lines: `version X.Y.Z` and the base64 of the
signature. The app checks the signature against the version of the release it is offered (the tag without `v`),
so an older signed installer can't be offered as a newer version. Never change this format: every installed
version would refuse every update.

For an update test with the test repository, sign the test build on your own computer:
`python packaging/sign_update.py sign SignatureExtractor-X.Y.Z-setup.exe --version X.Y.Z` with
`UPDATE_SIGNING_KEY` set in that shell only.

To make a new pair (first set-up, or when the key leaked or was lost), on the owner's own computer (never on a
shared machine, never in a chat):

1. `python packaging/sign_update.py keygen` writes the **private** key into `update_signing_key.secret` (never
   overwritten, never printed; `*.secret` is in `.gitignore`) and prints the **public** key.
2. GitHub → **Settings → Secrets and variables → Actions → New repository secret**: name `UPDATE_SIGNING_KEY`,
   value = the one line from that file.
3. Replace `UPDATE_PUBLIC_KEY` in `core/signing.py` with the printed public key (44 characters,
   ending in `=`), commit and push to `develop`.
4. Keep a backup of the key file in a password manager and nowhere else (not in the repository, not in a cloud
   folder, not in a chat), then remove the file from the disk. Whoever has it can sign updates; if it leaks, make
   a new pair and repeat steps 2–3.

`python packaging/sign_update.py pubkey` prints the public key of `$UPDATE_SIGNING_KEY`;
`python packaging/sign_update.py verify INSTALLER [--version X.Y.Z]` checks a `.sig` with the key built into the
app (by default against the version written in the `.sig`). `sign INSTALLER --version X.Y.Z` (used by CI; the
default version is `core/version.py`) refuses a key that does not belong to the built-in public key.

A new pair means versions with the old public key reject updates signed with the new one (the error
«Не удалось проверить подлинность обновления»); their users have to download the new version from GitHub once.

Versions up to 1.0.2 do not check signatures (they install any release whose SHA-256 matches); the check works
from the first version released with the key built in (the version after 1.0.2).
