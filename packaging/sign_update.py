"""Remark 129: the Ed25519 key of the updates, and signing the installer.

    python packaging/sign_update.py keygen [--out FILE]   # once, on your own computer
    python packaging/sign_update.py sign INSTALLER        # CI; the key comes from $UPDATE_SIGNING_KEY
    python packaging/sign_update.py verify INSTALLER [SIG] # with the public key built into the app
    python packaging/sign_update.py pubkey                # the public key of $UPDATE_SIGNING_KEY

``keygen`` writes the PRIVATE key (base64 of 32 random bytes) into FILE (default
``update_signing_key.secret`` in the current folder; never overwritten, never printed) and prints the
PUBLIC key.  The private key goes into the repository secret ``UPDATE_SIGNING_KEY``; the public key
replaces ``UPDATE_PUBLIC_KEY`` in core/signing.py.  Keep the file offline (or delete it once the secret is
saved): whoever has it can sign updates.  See docs/RELEASING.md.

``sign`` writes ``INSTALLER.sig`` (one line: base64 of the signature), checks it, and refuses a key that
does not belong to the public key built into the app (unless that is still the placeholder)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import signing as S  # noqa: E402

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


def sign(installer: Path) -> int:
    seed = _seed_from_env()
    pub = S.public_key(seed)
    embedded = S.embedded_key()
    if embedded is not None and embedded != pub:
        sys.exit(f"{ENV} does not belong to UPDATE_PUBLIC_KEY in core/signing.py; nothing signed")
    if embedded is None:
        print("::warning title=Update key::core/signing.py still has the placeholder public key; "
              "the app does not check this signature yet")
    sig = S.sign(seed, installer)
    if not S.verify(pub, installer, sig):
        sys.exit("the new signature does not verify")
    out = installer.with_name(installer.name + S.SIG_SUFFIX)
    out.write_text(S.b64(sig) + "\n", encoding="ascii")
    print(f"signed: {out.name}")
    return 0


def verify(installer: Path, sig_path: Path = None) -> int:
    key = S.embedded_key()
    if key is None:
        sys.exit("core/signing.py has the placeholder public key")
    sig_path = sig_path or installer.with_name(installer.name + S.SIG_SUFFIX)
    ok = S.verify(key, installer, S.parse_signature(sig_path.read_text(encoding="ascii")))
    print("signature OK" if ok else "signature DOES NOT MATCH")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", type=Path, default=Path(DEFAULT_OUT))
    s = sub.add_parser("sign")
    s.add_argument("installer", type=Path)
    v = sub.add_parser("verify")
    v.add_argument("installer", type=Path)
    v.add_argument("sig", type=Path, nargs="?")
    sub.add_parser("pubkey")
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        return keygen(a.out)
    if a.cmd == "sign":
        return sign(a.installer)
    if a.cmd == "verify":
        return verify(a.installer, a.sig)
    print(S.b64(S.public_key(_seed_from_env())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
