"""Genuine ELF64 relocatable object (ET_REL, EM_X86_64) writer & reader.

No GNU `as`, `ld`, or `objcopy` dependencies.
Relocation formulas (System V AMD64 ABI):
- R_X86_64_64    (1): S + A           (64-bit absolute)
- R_X86_64_PC32  (2): S + A - P       (32-bit signed PC-relative)
- R_X86_64_PLT32 (4): L + A - P       (32-bit signed PC-relative; equals S + A - P for static)
- R_X86_64_32   (10): S + A           (32-bit unsigned zero-extended)
- R_X86_64_32S  (11): S + A           (32-bit signed sign-extended)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from native.toolchain.errors import ELFError

# ELF constants
ELF_MAGIC = b"\x7fELF"
ELFCLASS64 = 2
ELFDATA2LSB = 1
EV_CURRENT = 1
ET_REL = 1
ET_EXEC = 2
EM_X86_64 = 62

# Section types
SHT_NULL = 0
SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_RELA = 4
SHT_NOBITS = 8

# Section flags
SHF_WRITE = 0x1
SHF_ALLOC = 0x2
SHF_EXECINSTR = 0x4
SHF_INFO_LINK = 0x40

# Symbol binding / type
STB_LOCAL = 0
STB_GLOBAL = 1
STT_NOTYPE = 0
STT_OBJECT = 1
STT_FUNC = 2
STT_SECTION = 3
SHN_UNDEF = 0

# x86-64 relocation types
R_X86_64_NONE = 0
R_X86_64_64 = 1
R_X86_64_PC32 = 2
R_X86_64_PLT32 = 4
R_X86_64_32 = 10
R_X86_64_32S = 11

# Program header constants
PT_LOAD = 1
PF_X = 1
PF_W = 2
PF_R = 4


def _align(val: int, align: int) -> int:
    if align <= 1:
        return val
    return (val + align - 1) & ~(align - 1)


@dataclass
class ELFSection:
    name: str
    sh_type: int
    sh_flags: int
    sh_addralign: int = 1
    data: bytearray = field(default_factory=bytearray)
    nobits_size: int = 0
    sh_addr: int = 0


@dataclass
class ELFSymbol:
    name: str
    section: str | None  # None => SHN_UNDEF
    value: int = 0
    size: int = 0
    bind: int = STB_LOCAL
    sym_type: int = STT_NOTYPE


@dataclass
class ELFRelocation:
    section: str
    offset: int
    symbol: str
    rel_type: int
    addend: int = 0


@dataclass
class ELFObject:
    sections: list[ELFSection] = field(default_factory=list)
    symbols: list[ELFSymbol] = field(default_factory=list)
    relocations: list[ELFRelocation] = field(default_factory=list)
    filename: str = "<object>"

    def get_section(self, name: str) -> ELFSection | None:
        for s in self.sections:
            if s.name == name:
                return s
        return None


def _build_strtab(names: list[str]) -> tuple[bytes, dict[str, int]]:
    buf = bytearray(b"\x00")
    offsets: dict[str, int] = {"": 0}
    for n in names:
        if n in offsets:
            continue
        offsets[n] = len(buf)
        buf.extend(n.encode("utf-8") + b"\x00")
    return bytes(buf), offsets


def write_elf64_rel(obj: ELFObject) -> bytes:
    """Serialize an `ELFObject` into a valid System V AMD64 `ET_REL` `.o` byte buffer."""
    # Section header order:
    # 0: NULL
    # 1..N: user sections (.text, .rodata, .data, .bss, ...)
    # then .rela.<sec> for each section with relocations
    # then .symtab, .strtab, .shstrtab
    user_secs = [s for s in obj.sections if s.name]
    sec_index_by_name = {s.name: i + 1 for i, s in enumerate(user_secs)}

    relos_by_sec: dict[str, list[ELFRelocation]] = {}
    for r in obj.relocations:
        if r.section not in sec_index_by_name:
            raise ELFError(f"Relocation targets unknown section '{r.section}'.", filename=obj.filename)
        relos_by_sec.setdefault(r.section, []).append(r)

    # Build ordered symbol list: NULL, locals (including section symbols), then globals
    local_syms: list[tuple[str, int, int, int, int, int]] = []  # (name, info, other, shndx, val, size)
    global_syms: list[tuple[str, int, int, int, int, int]] = []
    sym_idx: dict[str, int] = {}

    # Track section symbols for local/section relocations if referenced by section name
    sec_sym_map: dict[str, int] = {}
    defined_names: set[str] = {s.name for s in obj.symbols}
    for s in obj.symbols:
        if s.section is not None and s.section not in sec_index_by_name:
            raise ELFError(f"Symbol '{s.name}' references unknown section '{s.section}'.", filename=obj.filename)
        shndx = sec_index_by_name[s.section] if s.section is not None else SHN_UNDEF
        info = ((s.bind & 0xF) << 4) | (s.sym_type & 0xF)
        entry = (s.name, info, 0, shndx, s.value, s.size)
        if s.bind == STB_LOCAL:
            local_syms.append(entry)
        else:
            global_syms.append(entry)

    # Add section symbols for any section that doesn't already have one
    for sec in user_secs:
        shndx = sec_index_by_name[sec.name]
        if sec.name not in defined_names:
            info = (STB_LOCAL << 4) | STT_SECTION
            local_syms.insert(0, ("", info, 0, shndx, 0, 0))
            # Record index later after ordering

    # Re-build final symbol list: [NULL] + section_syms + other_locals + globals
    final_syms: list[tuple[str, int, int, int, int, int]] = [("", 0, 0, SHN_UNDEF, 0, 0)]
    for sec in user_secs:
        shndx = sec_index_by_name[sec.name]
        info = (STB_LOCAL << 4) | STT_SECTION
        sec_sym_map[sec.name] = len(final_syms)
        final_syms.append(("", info, 0, shndx, 0, 0))

    for s in obj.symbols:
        if s.bind == STB_LOCAL:
            shndx = sec_index_by_name[s.section] if s.section is not None else SHN_UNDEF
            info = ((s.bind & 0xF) << 4) | (s.sym_type & 0xF)
            sym_idx[s.name] = len(final_syms)
            final_syms.append((s.name, info, 0, shndx, s.value, s.size))

    first_global = len(final_syms)
    for s in obj.symbols:
        if s.bind != STB_LOCAL:
            shndx = sec_index_by_name[s.section] if s.section is not None else SHN_UNDEF
            info = ((s.bind & 0xF) << 4) | (s.sym_type & 0xF)
            sym_idx[s.name] = len(final_syms)
            final_syms.append((s.name, info, 0, shndx, s.value, s.size))

    # Any relocation symbol not yet declared becomes global SHN_UNDEF
    for r in obj.relocations:
        if r.symbol in sym_idx or r.symbol in sec_sym_map:
            continue
        info = (STB_GLOBAL << 4) | STT_NOTYPE
        sym_idx[r.symbol] = len(final_syms)
        final_syms.append((r.symbol, info, 0, SHN_UNDEF, 0, 0))

    # Build .strtab
    strtab_bytes, str_offsets = _build_strtab([t[0] for t in final_syms if t[0]])

    # Build .symtab
    symtab_bytes = bytearray()
    for name, info, other, shndx, val, size in final_syms:
        symtab_bytes.extend(struct.pack("<IBBHQQ", str_offsets[name], info, other, shndx, val, size))

    # Prepare section headers metadata
    @dataclass
    class _ShOut:
        name: str
        sh_type: int
        sh_flags: int
        sh_addr: int
        data: bytes
        sh_size: int
        sh_link: int
        sh_info: int
        sh_addralign: int
        sh_entsize: int

    shouts: list[_ShOut] = [
        _ShOut("", SHT_NULL, 0, 0, b"", 0, 0, 0, 0, 0),
    ]
    for s in user_secs:
        raw = bytes(s.data) if s.sh_type != SHT_NOBITS else b""
        sz = s.nobits_size if s.sh_type == SHT_NOBITS else len(raw)
        shouts.append(_ShOut(s.name, s.sh_type, s.sh_flags, 0, raw, sz, 0, 0, max(1, s.sh_addralign), 0))

    symtab_shndx = len(shouts)
    # Rela sections come right after user sections? Place symtab, strtab, rela, shstrtab cleanly
    rela_names = [f".rela{sn}" for sn in relos_by_sec]
    symtab_shndx = len(shouts)
    shouts.append(_ShOut(".symtab", SHT_SYMTAB, 0, 0, bytes(symtab_bytes), len(symtab_bytes), 0, first_global, 8, 24))
    strtab_shndx = len(shouts)
    shouts.append(_ShOut(".strtab", SHT_STRTAB, 0, 0, strtab_bytes, len(strtab_bytes), 0, 0, 1, 0))
    shouts[symtab_shndx].sh_link = strtab_shndx

    for sn, rlist in relos_by_sec.items():
        rdata = bytearray()
        for r in rlist:
            sidx = sym_idx.get(r.symbol)
            if sidx is None:
                sidx = sec_sym_map[r.symbol]
            r_info = (sidx << 32) | (r.rel_type & 0xFFFFFFFF)
            rdata.extend(struct.pack("<QQq", r.offset, r_info, r.addend))
        shouts.append(
            _ShOut(
                f".rela{sn}",
                SHT_RELA,
                SHF_INFO_LINK,
                0,
                bytes(rdata),
                len(rdata),
                symtab_shndx,
                sec_index_by_name[sn],
                8,
                24,
            )
        )

    shstr_names = [sh.name for sh in shouts] + [".shstrtab"]
    shstr_bytes, shstr_offs = _build_strtab(shstr_names)
    shstr_shndx = len(shouts)
    shouts.append(_ShOut(".shstrtab", SHT_STRTAB, 0, 0, shstr_bytes, len(shstr_bytes), 0, 0, 1, 0))

    # Layout file bytes
    out = bytearray(64)  # ELF64 header placeholder
    sh_offsets: list[int] = [0]
    for sh in shouts[1:]:
        if sh.sh_type == SHT_NOBITS:
            sh_offsets.append(len(out))
            continue
        pad_to = _align(len(out), max(1, sh.sh_addralign))
        if pad_to > len(out):
            out.extend(b"\x00" * (pad_to - len(out)))
        sh_offsets.append(len(out))
        out.extend(sh.data)

    e_shoff = _align(len(out), 8)
    if e_shoff > len(out):
        out.extend(b"\x00" * (e_shoff - len(out)))

    for i, sh in enumerate(shouts):
        out.extend(
            struct.pack(
                "<IIQQQQIIQQ",
                shstr_offs[sh.name],
                sh.sh_type,
                sh.sh_flags,
                sh.sh_addr,
                sh_offsets[i],
                sh.sh_size,
                sh.sh_link,
                sh.sh_info,
                sh.sh_addralign,
                sh.sh_entsize,
            )
        )

    e_ident = ELF_MAGIC + bytes([ELFCLASS64, ELFDATA2LSB, EV_CURRENT, 0]) + b"\x00" * 8
    ehdr = struct.pack(
        "<16sHHIQQQIHHHHHH",
        e_ident,
        ET_REL,
        EM_X86_64,
        EV_CURRENT,
        0,  # e_entry
        0,  # e_phoff
        e_shoff,
        0,  # e_flags
        64,  # e_ehsize
        0,  # e_phentsize
        0,  # e_phnum
        64,  # e_shentsize
        len(shouts),
        shstr_shndx,
    )
    out[:64] = ehdr
    return bytes(out)


def read_elf64_rel(data: bytes, *, filename: str = "<object>") -> ELFObject:
    """Parse and validate a System V AMD64 ELF64 `ET_REL` object."""
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        raise ELFError("Invalid ELF64 magic header.", filename=filename)
    if data[4] != ELFCLASS64 or data[5] != ELFDATA2LSB:
        raise ELFError("Unsupported ELF format (expected 64-bit little-endian).", filename=filename)
    (
        _ident, e_type, e_machine, _e_ver, _e_entry, _e_phoff, e_shoff,
        _e_flags, _e_ehsize, _e_phentsize, _e_phnum, e_shentsize, e_shnum, e_shstrndx,
    ) = struct.unpack_from("<16sHHIQQQIHHHHHH", data, 0)
    if e_type != ET_REL:
        raise ELFError(f"Expected ET_REL (1), got e_type={e_type}.", filename=filename)
    if e_machine != EM_X86_64:
        raise ELFError(f"Expected EM_X86_64 (62), got e_machine={e_machine}.", filename=filename)
    if e_shoff + e_shnum * e_shentsize > len(data):
        raise ELFError("Truncated ELF64 section header table.", filename=filename)

    raw_sh = [
        struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + i * e_shentsize)
        for i in range(e_shnum)
    ]

    def _cstr(tab: bytes, off: int) -> str:
        end = tab.find(b"\x00", off)
        return tab[off:end].decode("utf-8", errors="replace") if end >= 0 else ""

    if e_shstrndx >= e_shnum:
        raise ELFError("Invalid shstrtab section index.", filename=filename)
    shstr_hdr = raw_sh[e_shstrndx]
    shstrtab = data[shstr_hdr[4] : shstr_hdr[4] + shstr_hdr[5]]

    sec_names = [_cstr(shstrtab, sh[0]) for sh in raw_sh]
    sections: list[ELFSection] = []
    for i, sh in enumerate(raw_sh):
        nm = sec_names[i]
        sh_type, sh_flags, sh_addr, sh_off, sh_size, _sh_link, _sh_info, sh_align, _sh_ent = sh[1:]
        if i == 0 or sh_type in (SHT_SYMTAB, SHT_STRTAB, SHT_RELA):
            continue
        if sh_type == SHT_NOBITS:
            sections.append(ELFSection(nm, sh_type, sh_flags, max(1, sh_align), bytearray(), sh_size, sh_addr))
        else:
            if sh_off + sh_size > len(data):
                raise ELFError(f"Truncated section '{nm}'.", filename=filename)
            sections.append(ELFSection(nm, sh_type, sh_flags, max(1, sh_align), bytearray(data[sh_off : sh_off + sh_size]), 0, sh_addr))

    symbols: list[ELFSymbol] = []
    sym_names_by_idx: list[str] = []
    for i, sh in enumerate(raw_sh):
        if sh[1] != SHT_SYMTAB:
            continue
        sh_off, sh_size, sh_link = sh[4], sh[5], sh[6]
        str_hdr = raw_sh[sh_link]
        strtab = data[str_hdr[4] : str_hdr[4] + str_hdr[5]]
        count = sh_size // 24
        for j in range(count):
            st_name, st_info, _st_other, st_shndx, st_val, st_size = struct.unpack_from("<IBBHQQ", data, sh_off + j * 24)
            bind = st_info >> 4
            stype = st_info & 0xF
            nm = _cstr(strtab, st_name)
            if stype == STT_SECTION and st_shndx < e_shnum:
                sym_names_by_idx.append(sec_names[st_shndx])
            else:
                sym_names_by_idx.append(nm)
            if j == 0 or stype == STT_SECTION:
                continue
            sec_nm = sec_names[st_shndx] if 0 < st_shndx < e_shnum else None
            symbols.append(ELFSymbol(nm, sec_nm, st_val, st_size, bind, stype))

    relocations: list[ELFRelocation] = []
    for sh in raw_sh:
        if sh[1] != SHT_RELA:
            continue
        sh_off, sh_size, _sh_link, sh_info = sh[4], sh[5], sh[6], sh[7]
        target_sec = sec_names[sh_info] if 0 < sh_info < e_shnum else ""
        count = sh_size // 24
        for j in range(count):
            r_off, r_info, r_add = struct.unpack_from("<QQq", data, sh_off + j * 24)
            sidx = r_info >> 32
            rtype = r_info & 0xFFFFFFFF
            sym_nm = sym_names_by_idx[sidx] if sidx < len(sym_names_by_idx) else ""
            relocations.append(ELFRelocation(target_sec, r_off, sym_nm, rtype, r_add))

    return ELFObject(sections=sections, symbols=symbols, relocations=relocations, filename=filename)
