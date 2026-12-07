"""Remark 129: Ed25519 signature of the update installer (RFC 8032, pure Python, no extra dependency).

CI signs ``SignatureExtractor-<ver>-setup.exe`` of a release (tag) build with the private key from the GitHub
secret ``UPDATE_SIGNING_KEY`` (packaging/sign_update.py) and publishes the signature next to it as
``SignatureExtractor-<ver>-setup.exe.sig``.  The app checks it with :data:`UPDATE_PUBLIC_KEY` before starting
the installer (core/updater.py, ``check_signature``).

Remark 145: the version is signed too.  The signed bytes are :class:`UpdatePayload` = ``PAYLOAD_HEADER`` +
``"version <ver>\n"`` + the installer, and the ``.sig`` file is two lines, ``version <ver>`` and the base64 of
the 64-byte signature.  The app checks the signature against the version of the release it is offered, so an
old signed installer can't be passed off as a newer version.

The real key is built in since 2026-12-07.  The signature is mandatory (remark 140): a release without a
``.sig`` asset, or with a ``.sig`` that does not match the key, is never installed (docs/RELEASING.md).

Only verification runs in the app; signing and key generation are used by packaging/sign_update.py."""
from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
from pathlib import Path
from typing import BinaryIO, Iterable, Optional, Tuple, Union

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------------------------------------
# The public key of the update signing key pair (made with ``python packaging/sign_update.py keygen``,
# 2026-12-07); its private key is the repository secret UPDATE_SIGNING_KEY.  base64 of 32 bytes.
UPDATE_PUBLIC_KEY = "iTTpC7hT2LpZ1seHsq+8tYzLifzxK4OLb7GCRWHBNf8="
# ---------------------------------------------------------------------------------------------------------

SIG_SUFFIX = ".sig"
CHUNK = 1024 * 1024

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = (-121665 * pow(121666, P - 2, P)) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)


class SignatureError(ValueError):
    """Malformed key or signature."""


PAYLOAD_HEADER = b"Signature Extractor update\n"     # remark 145: never change (old apps check against it)


class UpdatePayload:
    """Remark 145: the signed bytes — :data:`PAYLOAD_HEADER`, ``version <ver>`` and the installer (read in
    chunks, as often as needed)."""

    def __init__(self, version: str, installer: Union[str, Path, bytes]):
        version = str(version).strip()
        if not version or not version.isascii() or any(c.isspace() for c in version):
            raise SignatureError(f"bad version {version!r}")
        self.version = version
        self.installer = installer if isinstance(installer, (bytes, bytearray)) else Path(installer)

    def chunks(self) -> Iterable[bytes]:
        yield PAYLOAD_HEADER + f"version {self.version}\n".encode("ascii")
        yield from _chunks(self.installer)


def sig_text(version: str, signature: bytes) -> str:
    """The ``.sig`` file of remark 145."""
    return f"version {version}\n{b64(signature)}\n"


def _inv(x: int) -> int:
    return pow(x, P - 2, P)


# points in extended coordinates (X, Y, Z, T), x = X/Z, y = Y/Z, x*y = T/Z
def _add(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % P
    b = (p[1] + p[0]) * (q[1] + q[0]) % P
    c = 2 * p[3] * q[3] * D % P
    d = 2 * p[2] * q[2] % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _mul(s: int, p):
    q = (0, 1, 1, 0)                       # neutral element
    while s > 0:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p)
        s >>= 1
    return q


def _equal(p, q) -> bool:
    return (p[0] * q[2] - q[0] * p[2]) % P == 0 and (p[1] * q[2] - q[1] * p[2]) % P == 0


def _recover_x(y: int, sign: int) -> Optional[int]:
    if y >= P:
        return None
    x2 = (y * y - 1) * _inv(D * y * y + 1) % P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P != 0:
        x = x * SQRT_M1 % P
    if (x * x - x2) % P != 0:
        return None
    if (x & 1) != sign:
        x = P - x
    return x


_GY = 4 * _inv(5) % P
_GX = _recover_x(_GY, 0)
G = (_GX, _GY, 1, _GX * _GY % P)


def _compress(p) -> bytes:
    zi = _inv(p[2])
    x, y = p[0] * zi % P, p[1] * zi % P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s: bytes):
    if len(s) != 32:
        raise SignatureError("a point is 32 bytes")
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        raise SignatureError("not a point on the curve")
    return (x, y, 1, x * y % P)


def _secret_expand(seed: bytes) -> Tuple[int, bytes]:
    if len(seed) != 32:
        raise SignatureError("a private key is 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def _chunks(message: Union[bytes, BinaryIO, Path, UpdatePayload]) -> Iterable[bytes]:
    if isinstance(message, UpdatePayload):
        yield from message.chunks()
        return
    if isinstance(message, (bytes, bytearray)):
        yield bytes(message)
        return
    if isinstance(message, (str, Path)):
        with open(message, "rb") as f:
            yield from iter(lambda: f.read(CHUNK), b"")
        return
    yield from iter(lambda: message.read(CHUNK), b"")


def _hash(prefix: bytes, message) -> int:
    h = hashlib.sha512(prefix)
    for c in _chunks(message):
        h.update(c)
    return int.from_bytes(h.digest(), "little")


def public_key(seed: bytes) -> bytes:
    a, _ = _secret_expand(seed)
    return _compress(_mul(a, G))


def sign(seed: bytes, message) -> bytes:
    """``message`` = bytes or a file path (read twice, in chunks)."""
    a, prefix = _secret_expand(seed)
    A = _compress(_mul(a, G))
    r = _hash(prefix, message) % L
    R = _compress(_mul(r, G))
    h = _hash(R + A, message) % L
    s = (r + h * a) % L
    return R + int.to_bytes(s, 32, "little")


def verify(public: bytes, message, signature: bytes) -> bool:
    """RFC 8032 verification; ``message`` = bytes or a file path (read once, in chunks)."""
    if len(public) != 32 or len(signature) != 64:
        return False
    try:
        A = _decompress(public)
        R = _decompress(signature[:32])
    except SignatureError as exc:
        log.debug("signature rejected: %s", exc)
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= L:
        return False
    h = _hash(signature[:32] + public, message) % L
    return _equal(_mul(s, G), _add(R, _mul(h, A)))


def new_seed() -> bytes:
    return os.urandom(32)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str, size: int) -> bytes:
    try:
        data = base64.b64decode((text or "").strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SignatureError("not base64") from exc
    if len(data) != size:
        raise SignatureError(f"expected {size} bytes, got {len(data)}")
    return data


def embedded_key(text: str = None) -> Optional[bytes]:
    """The public key of the app, or None if the value is not a key (e.g. a placeholder); updates are then
    never installed (remark 140)."""
    text = UPDATE_PUBLIC_KEY if text is None else text
    try:
        return unb64(text, 32)
    except SignatureError as exc:
        log.warning("no valid embedded update key (%s); updates cannot be verified", exc)
        return None


def _sig_lines(text: str):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    version = next((ln[len("version "):].strip() for ln in lines if ln.startswith("version ")), None)
    rest = [ln for ln in lines if not ln.startswith("version ")]
    if not rest:
        raise SignatureError("empty signature file")
    return version, rest[0]


def parse_signature(text: str) -> bytes:
    """The ``.sig`` asset: base64 of 64 bytes on the first non-empty line that is not ``version …``."""
    return unb64(_sig_lines(text)[1], 64)


def signed_version(text: str) -> Optional[str]:
    """Remark 145: the ``version …`` line of a ``.sig`` (None if it has none)."""
    return _sig_lines(text)[0]
