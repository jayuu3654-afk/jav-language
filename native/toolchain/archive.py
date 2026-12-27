"""Genuine GNU `ar` static archive (`!<arch>\n`) writer & reader.

Supports standard member headers, 2-byte alignment, and long member names
via the `//` extended filename table. Independently verifiable with `ar t`.
"""

from __future__ import annotations

import time

from native.toolchain.errors import ArchiveError

ARCHIVE_MAGIC = b"!<arch>\n"


def write_archive(members: list[tuple[str, bytes]]) -> bytes:
    """Create a valid static `.a` archive containing `(name, data)` members."""
    out = bytearray(ARCHIVE_MAGIC)
    long_names = bytearray()
    long_offsets: dict[str, int] = {}

    for name, _ in members:
        if len(name) > 15:
            if name not in long_offsets:
                long_offsets[name] = len(long_names)
                long_names.extend(name.encode("utf-8") + b"/\n")

    ts = int(time.time())

    def _emit_member(hdr_name: str, data: bytes) -> None:
        hdr = f"{hdr_name:<16}{ts:<12}{'0':<6}{'0':<6}{'100644':<8}{len(data):<10}`\n"
        out.extend(hdr.encode("ascii"))
        out.extend(data)
        if len(data) & 1:
            out.extend(b"\n")

    if long_names:
        _emit_member("//", bytes(long_names))

    for name, data in members:
        hdr_name = f"/{long_offsets[name]}" if name in long_offsets else f"{name}/"
        _emit_member(hdr_name, data)

    return bytes(out)


def read_archive(data: bytes, *, filename: str = "<archive>") -> list[tuple[str, bytes]]:
    """Parse a static `.a` archive and return `(member_name, member_bytes)` pairs."""
    if not data.startswith(ARCHIVE_MAGIC):
        raise ArchiveError("Invalid archive magic (expected '!<arch>\\n').", filename=filename)
    pos = len(ARCHIVE_MAGIC)
    long_tab = b""
    members: list[tuple[str, bytes]] = []
    while pos < len(data):
        if pos + 60 > len(data):
            raise ArchiveError("Truncated archive member header.", filename=filename)
        hdr = data[pos : pos + 60]
        if hdr[58:60] != b"`\n":
            raise ArchiveError("Invalid archive member header terminator.", filename=filename)
        raw_name = hdr[:16].decode("ascii", errors="replace").strip()
        try:
            size = int(hdr[48:58].decode("ascii").strip())
        except ValueError as err:
            raise ArchiveError("Invalid archive member size field.", filename=filename) from err
        pos += 60
        if pos + size > len(data):
            raise ArchiveError(f"Truncated archive member '{raw_name}'.", filename=filename)
        payload = data[pos : pos + size]
        pos += size
        if pos & 1:
            pos += 1

        if raw_name == "//":
            long_tab = payload
            continue
        if raw_name in ("/", "/SYM64/"):
            continue
        if raw_name.startswith("/") and raw_name[1:].isdigit():
            off = int(raw_name[1:])
            end = long_tab.find(b"/\n", off)
            if end < 0:
                end = long_tab.find(b"\n", off)
            nm = long_tab[off:end].decode("utf-8", errors="replace") if end >= 0 else raw_name
        else:
            nm = raw_name.rstrip("/")
        members.append((nm, payload))
    return members
