"""Attachment validation and metadata stripping (pure functions, no I/O).

Accepted: PNG and JPEG, identified by magic bytes (the declared type must agree). Text/EXIF/time chunks and
APPn/COM segments that commonly carry location, device and author metadata are removed. PDF is recognized but
refused until a vetted PDF sanitizer is wired in (PDF metadata cannot be stripped safely by hand).
"""

from __future__ import annotations

import struct

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"pHYs", b"sBIT", b"bKGD"}
JPEG_KEEP_APP = {0xE0, 0xEE}  # JFIF and Adobe (colour transform); drop EXIF/XMP/ICC/etc.


class FileRejected(ValueError):
    pass


def sniff(data: bytes) -> str:
    if data.startswith(PNG_SIG):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return "unknown"


def strip_png(data: bytes) -> bytes:
    out = bytearray(PNG_SIG)
    i = len(PNG_SIG)
    seen_end = False
    while i < len(data):
        if i + 8 > len(data):
            raise FileRejected("Truncated PNG")
        (length,) = struct.unpack(">I", data[i : i + 4])
        ctype = data[i + 4 : i + 8]
        end = i + 12 + length
        if end > len(data):
            raise FileRejected("Truncated PNG")
        if ctype in PNG_KEEP:
            out += data[i:end]
        i = end
        if ctype == b"IEND":
            seen_end = True
            break
    if not seen_end:
        raise FileRejected("Malformed PNG")
    return bytes(out)


def strip_jpeg(data: bytes) -> bytes:
    out = bytearray(b"\xff\xd8")
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            raise FileRejected("Malformed JPEG")
        marker = data[i + 1] if i + 1 < len(data) else -1
        if marker == 0xDA:  # start of scan: copy the rest (entropy-coded data + EOI)
            out += data[i:]
            return bytes(out)
        if i + 4 > len(data):
            raise FileRejected("Truncated JPEG")
        (length,) = struct.unpack(">H", data[i + 2 : i + 4])
        end = i + 2 + length
        if end > len(data) or length < 2:
            raise FileRejected("Truncated JPEG")
        is_app = 0xE0 <= marker <= 0xEF
        if not (is_app and marker not in JPEG_KEEP_APP) and marker != 0xFE:
            out += data[i:end]
        i = end
    raise FileRejected("Malformed JPEG")


def sanitize(data: bytes, declared_type: str) -> tuple[str, bytes]:
    kind = sniff(data)
    if kind == "application/pdf":
        raise FileRejected("PDF attachments are not accepted yet (metadata stripping not available)")
    if kind == "unknown" or kind != declared_type:
        raise FileRejected("Unsupported or mismatched file type")
    return kind, strip_png(data) if kind == "image/png" else strip_jpeg(data)
