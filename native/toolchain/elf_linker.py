"""Genuine Linux x86-64 static ELF64 linker (`ET_REL` + `.a` -> `ET_EXEC`).

Zero GNU `ld` or GCC calls.
Supports:
- Merging `.text`, `.rodata`, `.data`, `.bss` with proper section alignment.
- Global & local symbol resolution with duplicate & unresolved symbol diagnostics.
- Relocation resolution with overflow validation:
  - R_X86_64_64    (S + A)
  - R_X86_64_PC32  (S + A - P)
  - R_X86_64_PLT32 (S + A - P)
  - R_X86_64_32    (S + A)
  - R_X86_64_32S   (S + A)
- Emitting page-aligned RX (`.text` + `.rodata`) and RW (`.data` + `.bss`) `PT_LOAD` segments.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

from native.toolchain.archive import ARCHIVE_MAGIC, read_archive
from native.toolchain.elf_writer import (
    ELFCLASS64,
    ELFDATA2LSB,
    ELFObject,
    ELF_MAGIC,
    EM_X86_64,
    ET_EXEC,
    EV_CURRENT,
    PF_R,
    PF_W,
    PF_X,
    PT_LOAD,
    R_X86_64_32,
    R_X86_64_32S,
    R_X86_64_64,
    R_X86_64_PC32,
    R_X86_64_PLT32,
    STB_GLOBAL,
    read_elf64_rel,
)
from native.toolchain.errors import LinkerError

_PAGE_SIZE = 0x1000
_BASE_ADDR = 0x400000


def _align(val: int, align: int) -> int:
    if align <= 1:
        return val
    return (val + align - 1) & ~(align - 1)


def _apply_reloc(buf: bytearray, off: int, rtype: int, sym_addr: int, addend: int, pc_addr: int, sym_name: str) -> None:
    if rtype == R_X86_64_64:
        val = sym_addr + addend
        if not (0 <= val <= 0xFFFFFFFFFFFFFFFF):
            raise LinkerError(f"R_X86_64_64 relocation overflow for symbol '{sym_name}'.")
        struct.pack_into("<Q", buf, off, val)
    elif rtype in (R_X86_64_PC32, R_X86_64_PLT32):
        val = sym_addr + addend - pc_addr
        if not (-2147483648 <= val <= 2147483647):
            raise LinkerError(f"PC32/PLT32 relocation overflow for symbol '{sym_name}'.")
        struct.pack_into("<i", buf, off, val)
    elif rtype == R_X86_64_32:
        val = sym_addr + addend
        if not (0 <= val <= 0xFFFFFFFF):
            raise LinkerError(f"R_X86_64_32 relocation overflow for symbol '{sym_name}'.")
        struct.pack_into("<I", buf, off, val)
    elif rtype == R_X86_64_32S:
        val = sym_addr + addend
        if not (-2147483648 <= val <= 2147483647):
            raise LinkerError(f"R_X86_64_32S relocation overflow for symbol '{sym_name}'.")
        struct.pack_into("<i", buf, off, val)
    else:
        raise LinkerError(f"Unsupported relocation type {rtype} for symbol '{sym_name}'.")


def link_elf64_exec(
    objects: list[ELFObject],
    *,
    entry_symbol: str = "_start",
    archives: list[tuple[str, bytes]] | None = None,
) -> bytes:
    """Link ELF64 relocatable objects (+ optional `.a` archives) into a static Linux `ET_EXEC` binary."""
    if not objects:
        raise LinkerError("No input object files supplied to linker.")

    loaded = list(objects)

    # Pull needed members lazily from static archives
    if archives:
        archive_objs: list[ELFObject] = []
        for arch_name, arch_bytes in archives:
            for mem_name, mem_bytes in read_archive(arch_bytes, filename=arch_name):
                if mem_bytes.startswith(ELF_MAGIC):
                    archive_objs.append(read_elf64_rel(mem_bytes, filename=f"{arch_name}({mem_name})"))
        added = True
        while added:
            added = False
            defined = {
                s.name for o in loaded for s in o.symbols if s.section is not None and s.bind == STB_GLOBAL
            }
            needed = {r.symbol for o in loaded for r in o.relocations} - defined
            needed = {n for n in needed if not n.startswith(".")}
            for aobj in list(archive_objs):
                adef = {s.name for s in aobj.symbols if s.section is not None and s.bind == STB_GLOBAL}
                if adef & needed:
                    loaded.append(aobj)
                    archive_objs.remove(aobj)
                    added = True
                    break

    # Layout merged sections: RX segment (.text, .rodata), RW segment (.data, .bss)
    text_buf = bytearray()
    rodata_buf = bytearray()
    data_buf = bytearray()
    bss_size = 0

    # Per-object section placement: (obj_idx, sec_name) -> offset inside merged section
    sec_offsets: dict[tuple[int, str], int] = {}

    for oi, obj in enumerate(loaded):
        for sec in obj.sections:
            if sec.name == ".text":
                off = _align(len(text_buf), max(1, sec.sh_addralign))
                text_buf.extend(b"\x90" * (off - len(text_buf)))
                sec_offsets[(oi, ".text")] = off
                text_buf.extend(sec.data)
            elif sec.name == ".rodata":
                off = _align(len(rodata_buf), max(1, sec.sh_addralign))
                rodata_buf.extend(b"\x00" * (off - len(rodata_buf)))
                sec_offsets[(oi, ".rodata")] = off
                rodata_buf.extend(sec.data)
            elif sec.name == ".data":
                off = _align(len(data_buf), max(1, sec.sh_addralign))
                data_buf.extend(b"\x00" * (off - len(data_buf)))
                sec_offsets[(oi, ".data")] = off
                data_buf.extend(sec.data)
            elif sec.name == ".bss":
                off = _align(bss_size, max(1, sec.sh_addralign))
                sec_offsets[(oi, ".bss")] = off
                bss_size = off + sec.nobits_size

    # File/virtual addresses:
    # Header + 2 PHDRs = 64 + 2*56 = 176 bytes -> start .text at offset 0x1000
    rx_file_off = _PAGE_SIZE
    rx_vaddr = _BASE_ADDR + rx_file_off
    text_vaddr = rx_vaddr
    rodata_rel = _align(len(text_buf), 16)
    rodata_vaddr = text_vaddr + rodata_rel
    rx_buf = bytearray(text_buf)
    if rodata_rel > len(rx_buf):
        rx_buf.extend(b"\x00" * (rodata_rel - len(rx_buf)))
    rx_buf.extend(rodata_buf)
    rx_filesz = len(rx_buf)

    rw_file_off = _align(rx_file_off + rx_filesz, _PAGE_SIZE)
    rw_vaddr = _BASE_ADDR + rw_file_off
    data_vaddr = rw_vaddr
    bss_rel = _align(len(data_buf), 16)
    bss_vaddr = data_vaddr + bss_rel
    rw_filesz = len(data_buf)
    rw_memsz = bss_rel + bss_size

    def _sec_vaddr(oi: int, sec_name: str) -> int:
        off = sec_offsets.get((oi, sec_name), 0)
        if sec_name == ".text":
            return text_vaddr + off
        if sec_name == ".rodata":
            return rodata_vaddr + off
        if sec_name == ".data":
            return data_vaddr + off
        if sec_name == ".bss":
            return bss_vaddr + off
        raise LinkerError(f"Unsupported section '{sec_name}' in executable link.")

    # Build global & per-object local symbol tables
    global_syms: dict[str, int] = {}
    local_syms: dict[tuple[int, str], int] = {}

    for oi, obj in enumerate(loaded):
        for s in obj.symbols:
            if s.section is None:
                continue
            addr = _sec_vaddr(oi, s.section) + s.value
            if s.bind == STB_GLOBAL:
                if s.name in global_syms:
                    raise LinkerError(f"Duplicate global symbol '{s.name}'.", filename=obj.filename)
                global_syms[s.name] = addr
            else:
                local_syms[(oi, s.name)] = addr

    if entry_symbol not in global_syms:
        raise LinkerError(f"Entry symbol '{entry_symbol}' not found.")
    entry_addr = global_syms[entry_symbol]

    # Apply relocations
    for oi, obj in enumerate(loaded):
        for r in obj.relocations:
            if r.symbol in (".text", ".rodata", ".data", ".bss"):
                sym_addr = _sec_vaddr(oi, r.symbol)
            elif (oi, r.symbol) in local_syms:
                sym_addr = local_syms[(oi, r.symbol)]
            elif r.symbol in global_syms:
                sym_addr = global_syms[r.symbol]
            else:
                raise LinkerError(f"Undefined symbol '{r.symbol}'.", filename=obj.filename)

            if r.section == ".text":
                buf_off = sec_offsets[(oi, ".text")] + r.offset
                pc_addr = rx_vaddr + buf_off
                _apply_reloc(rx_buf, buf_off, r.rel_type, sym_addr, r.addend, pc_addr, r.symbol)
            elif r.section == ".rodata":
                buf_off = rodata_rel + sec_offsets[(oi, ".rodata")] + r.offset
                pc_addr = rx_vaddr + buf_off
                _apply_reloc(rx_buf, buf_off, r.rel_type, sym_addr, r.addend, pc_addr, r.symbol)
            elif r.section == ".data":
                buf_off = sec_offsets[(oi, ".data")] + r.offset
                pc_addr = rw_vaddr + buf_off
                _apply_reloc(data_buf, buf_off, r.rel_type, sym_addr, r.addend, pc_addr, r.symbol)
            else:
                raise LinkerError(f"Relocation in unsupported section '{r.section}'.", filename=obj.filename)

    # Assemble final ELF64 ET_EXEC binary
    out = bytearray(rw_file_off + rw_filesz)
    e_ident = ELF_MAGIC + bytes([ELFCLASS64, ELFDATA2LSB, EV_CURRENT, 0]) + b"\x00" * 8
    ehdr = struct.pack(
        "<16sHHIQQQIHHHHHH",
        e_ident,
        ET_EXEC,
        EM_X86_64,
        EV_CURRENT,
        entry_addr,
        64,   # e_phoff
        0,    # e_shoff
        0,    # e_flags
        64,   # e_ehsize
        56,   # e_phentsize
        2,    # e_phnum
        64,   # e_shentsize
        0,    # e_shnum
        0,    # e_shstrndx
    )
    ph_rx = struct.pack("<IIQQQQQQ", PT_LOAD, PF_R | PF_X, rx_file_off, rx_vaddr, rx_vaddr, rx_filesz, rx_filesz, _PAGE_SIZE)
    ph_rw = struct.pack("<IIQQQQQQ", PT_LOAD, PF_R | PF_W, rw_file_off, rw_vaddr, rw_vaddr, rw_filesz, rw_memsz, _PAGE_SIZE)

    out[:64] = ehdr
    out[64:120] = ph_rx
    out[120:176] = ph_rw
    out[rx_file_off : rx_file_off + rx_filesz] = rx_buf
    out[rw_file_off : rw_file_off + rw_filesz] = data_buf
    return bytes(out)


def link_files(input_paths: list[Path], output_path: Path, *, entry_symbol: str = "_start") -> Path:
    """Read `.o` and `.a` files from disk and write an executable ELF64 binary."""
    objects: list[ELFObject] = []
    archives: list[tuple[str, bytes]] = []
    for p in input_paths:
        raw = p.read_bytes()
        if raw.startswith(ARCHIVE_MAGIC):
            archives.append((str(p), raw))
        else:
            objects.append(read_elf64_rel(raw, filename=str(p)))
    exe_bytes = link_elf64_exec(objects, entry_symbol=entry_symbol, archives=archives)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(exe_bytes)
    os.chmod(output_path, 0o755)
    return output_path
