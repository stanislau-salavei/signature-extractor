"""Remark 129: the Ed25519 key of the updates, and signing the installer.

    python packaging/sign_update.py keygen [--out FILE]   # once, on your own computer
    python packaging/sign_update.py sign INSTALLER [--version V]   # CI, tag builds; key from $UPDATE_SIGNING_KEY
    python packaging/sign_update.py verify INSTALLER [SIG] [--version V]   # with the key built into the app
    python packaging/sign_update.py pubkey                # the public key of $UPDATE_SIGNING_KEY

``keygen`` writes the PRIVATE key (base64 of 32 random bytes) into FILE (default
``update_signing_key.secret`` in the current folder; never overwritten, never printed) and prints the
PUBLIC key.  The private key goes into the repository secret ``UPDATE_SIGNING_KEY``; the public key
replaces ``UPDATE_PUBLIC_KEY`` in core/signing.py.  Keep a backup of the key file in a password manager and
nowhere else: whoever has it can sign updates.  See docs/RELEASING.md.

``sign`` writes ``INSTALLER.sig`` (remark 145: ``version V`` and the base64 of the signature of
core.signing.UpdatePayload, V = ``--version`` or core/version.py), checks it, and refuses a key that does not
belong to the public key built into the app (unless that is still the placeholder).  ``verify`` checks against
``--version``, else the version written in the .sig."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import signing as S  # noqa: E402
from core.version import VERSION  # noqa: E402

ENV = "UPDATE_SIGNING_KEY"
DEFAULT_OUT = "update_signing_key.secret"


def _seed_from_env() -> bytes:
    text = os.environ.get(ENV, "")
    if not text.strip():
        sys.exit(f"{ENV} is not set")
    try:
        return S.unb64(text, 32)
    except S.SignatureError as exc:
        sys.exit(f"{ENV} is not a base64 Ed25519 private key (32 bytes): {exc}")


def keygen(out: Path) -> int:
    if out.exists():
        sys.exit(f"{out} already exists; not overwritten")
    seed = S.new_seed()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(S.b64(seed) + "\n")
    print(f"Private key written to {out.resolve()} (do not commit, do not share).")
    print(f"1. GitHub → Settings → Secrets and variables → Actions → New repository secret: name {ENV},")
    print("   value = the one line in that file.")
    print("2. Public key for core/signing.py (UPDATE_PUBLIC_KEY):")
    print(f"   {S.b64(S.public_key(seed))}")
    return 0


def sign(installer: Path, version: str = None) -> int:
    seed = _seed_from_env()
    pub = S.public_key(seed)
    embedded = S.embedded_key()
    if embedded is not None and embedded != pub:
        sys.exit(f"{ENV} does not belong to UPDATE_PUBLIC_KEY in core/signing.py; nothing signed")
    if embedded is None:
        print("::warning title=Update key::core/signing.py still has the placeholder public key; "
              "the app does not check this signature yet")
    payload = S.UpdatePayload(version or VERSION, installer)
    sig = S.sign(seed, payload)
    if not S.verify(pub, payload, sig):
        sys.exit("the new signature does not verify")
    out = installer.with_name(installer.name + S.SIG_SUFFIX)
    out.write_text(S.sig_text(payload.version, sig), encoding="ascii")
    print(f"signed: {out.name} (version {payload.version})")
    return 0


def verify(installer: Path, sig_path: Path = None, version: str = None) -> int:
    key = S.embedded_key()
    if key is None:
        sys.exit("core/signing.py has the placeholder public key")
    sig_path = sig_path or installer.with_name(installer.name + S.SIG_SUFFIX)
    text = sig_path.read_text(encoding="ascii")
    version = version or S.signed_version(text)
    if not version:
        sys.exit(f"{sig_path.name} has no version line (signed before remark 145?); pass --version")
    ok = S.verify(key, S.UpdatePayload(version, installer), S.parse_signature(text))
    print(f"signature OK (version {version})" if ok else f"signature DOES NOT MATCH (version {version})")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", type=Path, default=Path(DEFAULT_OUT))
    s = sub.add_parser("sign")
    s.add_argument("installer", type=Path)
    s.add_argument("--version", help="the version of the release (default: core/version.py)")
    v = sub.add_parser("verify")
    v.add_argument("installer", type=Path)
    v.add_argument("sig", type=Path, nargs="?")
    v.add_argument("--version", help="the version to check (default: the one in the .sig)")
    sub.add_parser("pubkey")
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        return keygen(a.out)
    if a.cmd == "sign":
        return sign(a.installer, a.version)
    if a.cmd == "verify":
        return verify(a.installer, a.sig, a.version)
    print(S.b64(S.public_key(_seed_from_env())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
