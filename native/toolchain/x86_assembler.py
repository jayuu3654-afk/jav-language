"""Genuine two-pass x86-64 AT&T syntax assembler for JAV v2.0.0.

Directly encodes the System V AMD64 instruction subset emitted by
`X86_64SysVBackend` (plus `syscall`, `andq`, `orq`, `cqto`, `idivq`, full
`setCC`/`jCC`) into an `ELFObject` (`ET_REL`, `EM_X86_64`) without GNU `as`.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

from native.toolchain.elf_writer import (
    ELFObject,
    ELFRelocation,
    ELFSection,
    ELFSymbol,
    R_X86_64_64,
    R_X86_64_PC32,
    R_X86_64_PLT32,
    SHF_ALLOC,
    SHF_EXECINSTR,
    SHF_WRITE,
    SHT_NOBITS,
    SHT_PROGBITS,
    STB_GLOBAL,
    STB_LOCAL,
    STT_FUNC,
    STT_NOTYPE,
    STT_OBJECT,
)
from native.toolchain.errors import AssemblerError

_GP64 = {
    "%rax": 0, "%rcx": 1, "%rdx": 2, "%rbx": 3,
    "%rsp": 4, "%rbp": 5, "%rsi": 6, "%rdi": 7,
    "%r8": 8, "%r9": 9, "%r10": 10, "%r11": 11,
    "%r12": 12, "%r13": 13, "%r14": 14, "%r15": 15,
}
_GP8 = {
    "%al": 0, "%cl": 1, "%dl": 2, "%bl": 3,
    "%spl": 4, "%bpl": 5, "%sil": 6, "%dil": 7,
    "%r8b": 8, "%r9b": 9, "%r10b": 10, "%r11b": 11,
    "%r12b": 12, "%r13b": 13, "%r14b": 14, "%r15b": 15,
}
_XMM = {f"%xmm{i}": i for i in range(16)}

_SETCC = {
    "seto": 0x90, "setno": 0x91, "setb": 0x92, "setae": 0x93, "setnb": 0x93,
    "sete": 0x94, "setz": 0x94, "setne": 0x95, "setnz": 0x95,
    "setbe": 0x96, "seta": 0x97, "sets": 0x98, "setns": 0x99,
    "setp": 0x9A, "setnp": 0x9B, "setl": 0x9C, "setge": 0x9D,
    "setle": 0x9E, "setg": 0x9F,
}
_JCC = {
    "jo": 0x80, "jno": 0x81, "jb": 0x82, "jae": 0x83, "jnb": 0x83,
    "je": 0x84, "jz": 0x84, "jne": 0x85, "jnz": 0x85,
    "jbe": 0x86, "ja": 0x87, "js": 0x88, "jns": 0x89,
    "jp": 0x8A, "jnp": 0x8B, "jl": 0x8C, "jge": 0x8D,
    "jle": 0x8E, "jg": 0x8F,
}
_ALU_RR = {
    "addq": (0x01, 0),
    "orq":  (0x09, 1),
    "andq": (0x21, 4),
    "subq": (0x29, 5),
    "xorq": (0x31, 6),
    "cmpq": (0x39, 7),
}
_SSE_OP = {
    "addsd": 0x58,
    "mulsd": 0x59,
    "subsd": 0x5C,
    "divsd": 0x5E,
}

_MEM_RE = re.compile(r"^\s*([+-]?(?:0x[0-9a-fA-F]+|\d+)|[A-Za-z_.$][A-Za-z0-9_.$]*)?\s*\(\s*(%[a-z0-9]+)\s*\)\s*$")


def _rex(w: int = 0, r: int = 0, x: int = 0, b: int = 0) -> bytes:
    val = 0x40 | ((w & 1) << 3) | ((r & 1) << 2) | ((x & 1) << 1) | (b & 1)
    return bytes([val]) if val != 0x40 else b""


def _modrm(mod: int, reg: int, rm: int) -> int:
    return ((mod & 3) << 6) | ((reg & 7) << 3) | (rm & 7)


def _encode_mem(reg_field: int, base: int, disp: int, sym: str | None) -> tuple[bytes, bytes, int]:
    """Encode ModRM (+ optional SIB + disp). Returns (modrm_sib_disp, is_rip_rel, rel_offset_from_modrm_end)."""
    if base == -1:  # %rip-relative
        return bytes([_modrm(0, reg_field, 5)]) + struct.pack("<i", 0), b"", 4
    out = bytearray()
    if sym is not None:
        out.append(_modrm(2, reg_field, base))
        if (base & 7) == 4:
            out.append(0x24)
        out.extend(struct.pack("<i", 0))
        return bytes(out), b"", 4
    if disp == 0 and (base & 7) != 5:
        out.append(_modrm(0, reg_field, base))
        if (base & 7) == 4:
            out.append(0x24)
    elif -128 <= disp <= 127:
        out.append(_modrm(1, reg_field, base))
        if (base & 7) == 4:
            out.append(0x24)
        out.extend(struct.pack("<b", disp))
    else:
        out.append(_modrm(2, reg_field, base))
        if (base & 7) == 4:
            out.append(0x24)
        out.extend(struct.pack("<i", disp))
    return bytes(out), b"", 0


def _parse_int(tok: str, filename: str, line: int) -> int:
    try:
        return int(tok, 0)
    except ValueError as err:
        raise AssemblerError(f"Invalid integer literal '{tok}'.", filename=filename, line=line) from err


def _parse_mem(op: str, filename: str, line: int) -> tuple[int, int, str | None]:
    """Return (base_reg_or_-1_for_rip, disp, sym_name_or_None)."""
    m = _MEM_RE.match(op)
    if not m:
        raise AssemblerError(f"Invalid memory operand '{op}'.", filename=filename, line=line)
    disp_tok, base_tok = m.group(1), m.group(2)
    if base_tok == "%rip":
        if not disp_tok:
            raise AssemblerError("RIP-relative operand requires a symbol or displacement.", filename=filename, line=line)
        if re.match(r"^[+-]?(?:0x[0-9a-fA-F]+|\d+)$", disp_tok):
            return -1, _parse_int(disp_tok, filename, line), None
        return -1, 0, disp_tok
    if base_tok not in _GP64:
        raise AssemblerError(f"Invalid base register '{base_tok}'.", filename=filename, line=line)
    disp = 0
    sym = None
    if disp_tok:
        if re.match(r"^[+-]?(?:0x[0-9a-fA-F]+|\d+)$", disp_tok):
            disp = _parse_int(disp_tok, filename, line)
        else:
            sym = disp_tok
    return _GP64[base_tok], disp, sym


def _split_operands(rest: str) -> list[str]:
    if not rest.strip():
        return []
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    in_str = False
    esc = False
    for ch in rest:
        if in_str:
            cur.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
                cur.append(ch)
            elif ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth -= 1
                cur.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())
    return parts


def _strip_comment(line: str) -> str:
    in_str = False
    esc = False
    for i, ch in enumerate(line):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "#":
                return line[:i]
    return line


def _section_defaults(name: str) -> tuple[int, int]:
    if name == ".text":
        return SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR
    if name == ".rodata":
        return SHT_PROGBITS, SHF_ALLOC
    if name == ".data":
        return SHT_PROGBITS, SHF_ALLOC | SHF_WRITE
    if name == ".bss":
        return SHT_NOBITS, SHF_ALLOC | SHF_WRITE
    return SHT_PROGBITS, SHF_ALLOC


@dataclass
class _Fixup:
    section: str
    offset: int
    symbol: str
    rel_type: int
    addend: int
    insn_end: int
    is_branch_local: bool = False
    line: int = 0


def _encode_insn(
    mnem: str,
    ops: list[str],
    filename: str,
    line: int,
) -> tuple[bytes, tuple[str, int, int, int, bool] | None]:
    """Encode a single AT&T x86-64 instruction.

    Returns (encoded_bytes, optional fixup=(sym, patch_off_in_insn, rel_type, addend, is_branch_local)).
    """
    m = mnem.lower()

    if m == "ret":
        if ops:
            raise AssemblerError("'ret' takes no operands.", filename=filename, line=line)
        return b"\xc3", None
    if m == "nop":
        return b"\x90", None
    if m == "syscall":
        return b"\x0f\x05", None
    if m == "cqto" or m == "cqo":
        return b"\x48\x99", None

    if m == "pushq":
        if len(ops) != 1 or ops[0] not in _GP64:
            raise AssemblerError(f"Unsupported 'pushq' operand: {ops}", filename=filename, line=line)
        r = _GP64[ops[0]]
        return _rex(b=r >> 3) + bytes([0x50 + (r & 7)]), None

    if m == "popq":
        if len(ops) != 1 or ops[0] not in _GP64:
            raise AssemblerError(f"Unsupported 'popq' operand: {ops}", filename=filename, line=line)
        r = _GP64[ops[0]]
        return _rex(b=r >> 3) + bytes([0x58 + (r & 7)]), None

    if m == "negq":
        if len(ops) != 1 or ops[0] not in _GP64:
            raise AssemblerError(f"Unsupported 'negq' operand: {ops}", filename=filename, line=line)
        r = _GP64[ops[0]]
        return _rex(w=1, b=r >> 3) + bytes([0xF7, _modrm(3, 3, r)]), None

    if m == "idivq":
        if len(ops) != 1 or ops[0] not in _GP64:
            raise AssemblerError(f"Unsupported 'idivq' operand: {ops}", filename=filename, line=line)
        r = _GP64[ops[0]]
        return _rex(w=1, b=r >> 3) + bytes([0xF7, _modrm(3, 7, r)]), None

    if m in _SETCC:
        if len(ops) != 1 or ops[0] not in _GP8:
            raise AssemblerError(f"Unsupported '{m}' operand: {ops}", filename=filename, line=line)
        r = _GP8[ops[0]]
        return _rex(b=r >> 3) + bytes([0x0F, _SETCC[m], _modrm(3, 0, r)]), None

    if m == "movzbq":
        if len(ops) != 2 or ops[0] not in _GP8 or ops[1] not in _GP64:
            raise AssemblerError(f"Unsupported 'movzbq' operands: {ops}", filename=filename, line=line)
        src, dst = _GP8[ops[0]], _GP64[ops[1]]
        return _rex(w=1, r=dst >> 3, b=src >> 3) + bytes([0x0F, 0xB6, _modrm(3, dst, src)]), None

    if m == "movabsq":
        if len(ops) != 2 or not ops[0].startswith("$") or ops[1] not in _GP64:
            raise AssemblerError(f"Unsupported 'movabsq' operands: {ops}", filename=filename, line=line)
        imm = _parse_int(ops[0][1:], filename, line)
        r = _GP64[ops[1]]
        return _rex(w=1, b=r >> 3) + bytes([0xB8 + (r & 7)]) + struct.pack("<q", imm if imm < (1 << 63) else imm - (1 << 64)), None

    if m == "jmp":
        if len(ops) != 1:
            raise AssemblerError("'jmp' requires 1 target operand.", filename=filename, line=line)
        sym = ops[0]
        code = b"\xe9\x00\x00\x00\x00"
        return code, (sym, 1, R_X86_64_PC32, -4, True)

    if m in _JCC:
        if len(ops) != 1:
            raise AssemblerError(f"'{m}' requires 1 target operand.", filename=filename, line=line)
        sym = ops[0]
        code = bytes([0x0F, _JCC[m]]) + b"\x00\x00\x00\x00"
        return code, (sym, 2, R_X86_64_PC32, -4, True)

    if m == "call":
        if len(ops) != 1:
            raise AssemblerError("'call' requires 1 operand.", filename=filename, line=line)
        op = ops[0]
        if op.startswith("*"):
            reg_nm = op[1:].strip()
            if reg_nm not in _GP64:
                raise AssemblerError(f"Unsupported indirect call target '{op}'.", filename=filename, line=line)
            r = _GP64[reg_nm]
            return _rex(b=r >> 3) + bytes([0xFF, _modrm(3, 2, r)]), None
        return b"\xe8\x00\x00\x00\x00", (op, 1, R_X86_64_PLT32, -4, True)

    if m == "leaq":
        if len(ops) != 2 or ops[1] not in _GP64:
            raise AssemblerError(f"Unsupported 'leaq' operands: {ops}", filename=filename, line=line)
        base, disp, sym = _parse_mem(ops[0], filename, line)
        dst = _GP64[ops[1]]
        mrm, _, _ = _encode_mem(dst, base, disp, sym)
        code = _rex(w=1, r=dst >> 3, b=(0 if base == -1 else base >> 3)) + b"\x8d" + mrm
        if sym is not None:
            rel_t = R_X86_64_PC32
            patch_off = len(code) - 4
            return code, (sym, patch_off, rel_t, -4, False)
        return code, None

    if m == "shlq":
        if len(ops) == 2 and ops[0].startswith("$") and ops[1] in _GP64:
            imm = _parse_int(ops[0][1:], filename, line) & 0x3F
            dr = _GP64[ops[1]]
            return _rex(w=1, b=dr >> 3) + bytes([0xC1, _modrm(3, 4, dr), imm]), None
        raise AssemblerError(f"Unsupported 'shlq' operands: {ops}", filename=filename, line=line)

    if m == "movb":
        if len(ops) == 2 and ops[0] in _GP8 and "(" in ops[1]:
            base, disp, sym = _parse_mem(ops[1], filename, line)
            sr = _GP8[ops[0]]
            mrm, _, _ = _encode_mem(sr, base, disp, sym)
            code = _rex(r=sr >> 3, b=(0 if base == -1 else base >> 3)) + b"\x88" + mrm
            if sym is not None:
                return code, (sym, len(code) - 4, R_X86_64_PC32, -4, False)
            return code, None
        raise AssemblerError(f"Unsupported 'movb' operands: {ops}", filename=filename, line=line)

    if m == "movq":
        if len(ops) != 2:
            raise AssemblerError(f"Unsupported 'movq' operands: {ops}", filename=filename, line=line)
        s, d = ops[0], ops[1]
        if s in _GP64 and d in _GP64:
            sr, dr = _GP64[s], _GP64[d]
            return _rex(w=1, r=sr >> 3, b=dr >> 3) + bytes([0x89, _modrm(3, sr, dr)]), None
        if s.startswith("$") and d in _GP64:
            imm = _parse_int(s[1:], filename, line)
            dr = _GP64[d]
            if -2147483648 <= imm <= 2147483647:
                return _rex(w=1, b=dr >> 3) + bytes([0xC7, _modrm(3, 0, dr)]) + struct.pack("<i", imm), None
            return _rex(w=1, b=dr >> 3) + bytes([0xB8 + (dr & 7)]) + struct.pack("<Q", imm & 0xFFFFFFFFFFFFFFFF), None
        if s.startswith("$") and "(" in d:
            imm = _parse_int(s[1:], filename, line)
            if -2147483648 <= imm <= 2147483647:
                base, disp, sym = _parse_mem(d, filename, line)
                mrm, _, _ = _encode_mem(0, base, disp, sym)
                code = _rex(w=1, b=(0 if base == -1 else base >> 3)) + b"\xc7" + mrm + struct.pack("<i", imm)
                if sym is not None:
                    return code, (sym, len(code) - 8, R_X86_64_PC32, -8, False)
                return code, None
        if d in _GP64 and "(" in s:
            base, disp, sym = _parse_mem(s, filename, line)
            dr = _GP64[d]
            mrm, _, _ = _encode_mem(dr, base, disp, sym)
            code = _rex(w=1, r=dr >> 3, b=(0 if base == -1 else base >> 3)) + b"\x8b" + mrm
            if sym is not None:
                return code, (sym, len(code) - 4, R_X86_64_PC32, -4, False)
            return code, None
        if s in _GP64 and "(" in d:
            base, disp, sym = _parse_mem(d, filename, line)
            sr = _GP64[s]
            mrm, _, _ = _encode_mem(sr, base, disp, sym)
            code = _rex(w=1, r=sr >> 3, b=(0 if base == -1 else base >> 3)) + b"\x89" + mrm
            if sym is not None:
                return code, (sym, len(code) - 4, R_X86_64_PC32, -4, False)
            return code, None
        if s in _XMM and d in _GP64:
            xr, dr = _XMM[s], _GP64[d]
            return b"\x66" + _rex(w=1, r=xr >> 3, b=dr >> 3) + bytes([0x0F, 0x7E, _modrm(3, xr, dr)]), None
        if s in _GP64 and d in _XMM:
            sr, xr = _GP64[s], _XMM[d]
            return b"\x66" + _rex(w=1, r=xr >> 3, b=sr >> 3) + bytes([0x0F, 0x6E, _modrm(3, xr, sr)]), None
        raise AssemblerError(f"Unsupported 'movq' operands: {ops}", filename=filename, line=line)

    if m == "testq":
        if len(ops) == 2 and ops[0] in _GP64 and ops[1] in _GP64:
            sr, dr = _GP64[ops[0]], _GP64[ops[1]]
            return _rex(w=1, r=sr >> 3, b=dr >> 3) + bytes([0x85, _modrm(3, sr, dr)]), None
        raise AssemblerError(f"Unsupported 'testq' operands: {ops}", filename=filename, line=line)

    if m == "imulq":
        if len(ops) == 2 and ops[0] in _GP64 and ops[1] in _GP64:
            sr, dr = _GP64[ops[0]], _GP64[ops[1]]
            return _rex(w=1, r=dr >> 3, b=sr >> 3) + bytes([0x0F, 0xAF, _modrm(3, dr, sr)]), None
        raise AssemblerError(f"Unsupported 'imulq' operands: {ops}", filename=filename, line=line)

    if m in _ALU_RR:
        rr_op, imm_ext = _ALU_RR[m]
        if len(ops) != 2:
            raise AssemblerError(f"'{m}' requires 2 operands.", filename=filename, line=line)
        s, d = ops[0], ops[1]
        if s in _GP64 and d in _GP64:
            sr, dr = _GP64[s], _GP64[d]
            return _rex(w=1, r=sr >> 3, b=dr >> 3) + bytes([rr_op, _modrm(3, sr, dr)]), None
        if s.startswith("$") and d in _GP64:
            imm = _parse_int(s[1:], filename, line)
            dr = _GP64[d]
            if -128 <= imm <= 127:
                return _rex(w=1, b=dr >> 3) + bytes([0x83, _modrm(3, imm_ext, dr)]) + struct.pack("<b", imm), None
            if -2147483648 <= imm <= 2147483647:
                return _rex(w=1, b=dr >> 3) + bytes([0x81, _modrm(3, imm_ext, dr)]) + struct.pack("<i", imm), None
        raise AssemblerError(f"Unsupported '{m}' operands: {ops}", filename=filename, line=line)

    # SSE2 scalar double instructions
    if m == "movsd":
        if len(ops) == 2 and ops[0] in _XMM and ops[1] in _XMM:
            sr, dr = _XMM[ops[0]], _XMM[ops[1]]
            return b"\xf2" + _rex(r=dr >> 3, b=sr >> 3) + bytes([0x0F, 0x10, _modrm(3, dr, sr)]), None
        if len(ops) == 2 and "(" in ops[0] and ops[1] in _XMM:
            base, disp, sym = _parse_mem(ops[0], filename, line)
            dr = _XMM[ops[1]]
            mrm, _, _ = _encode_mem(dr, base, disp, sym)
            code = b"\xf2" + _rex(r=dr >> 3, b=(0 if base == -1 else base >> 3)) + b"\x0f\x10" + mrm
            if sym is not None:
                return code, (sym, len(code) - 4, R_X86_64_PC32, -4, False)
            return code, None
        if len(ops) == 2 and ops[0] in _XMM and "(" in ops[1]:
            base, disp, sym = _parse_mem(ops[1], filename, line)
            sr = _XMM[ops[0]]
            mrm, _, _ = _encode_mem(sr, base, disp, sym)
            code = b"\xf2" + _rex(r=sr >> 3, b=(0 if base == -1 else base >> 3)) + b"\x0f\x11" + mrm
            if sym is not None:
                return code, (sym, len(code) - 4, R_X86_64_PC32, -4, False)
            return code, None
        raise AssemblerError(f"Unsupported 'movsd' operands: {ops}", filename=filename, line=line)

    if m in _SSE_OP:
        if len(ops) == 2 and ops[0] in _XMM and ops[1] in _XMM:
            sr, dr = _XMM[ops[0]], _XMM[ops[1]]
            return b"\xf2" + _rex(r=dr >> 3, b=sr >> 3) + bytes([0x0F, _SSE_OP[m], _modrm(3, dr, sr)]), None
        raise AssemblerError(f"Unsupported '{m}' operands: {ops}", filename=filename, line=line)

    if m == "ucomisd":
        if len(ops) == 2 and ops[0] in _XMM and ops[1] in _XMM:
            sr, dr = _XMM[ops[0]], _XMM[ops[1]]
            return b"\x66" + _rex(r=dr >> 3, b=sr >> 3) + bytes([0x0F, 0x2E, _modrm(3, dr, sr)]), None
        raise AssemblerError(f"Unsupported 'ucomisd' operands: {ops}", filename=filename, line=line)

    if m == "xorpd":
        if len(ops) == 2 and ops[0] in _XMM and ops[1] in _XMM:
            sr, dr = _XMM[ops[0]], _XMM[ops[1]]
            return b"\x66" + _rex(r=dr >> 3, b=sr >> 3) + bytes([0x0F, 0x57, _modrm(3, dr, sr)]), None
        raise AssemblerError(f"Unsupported 'xorpd' operands: {ops}", filename=filename, line=line)

    if m == "cvtsi2sdq":
        if len(ops) == 2 and ops[0] in _GP64 and ops[1] in _XMM:
            sr, dr = _GP64[ops[0]], _XMM[ops[1]]
            return b"\xf2" + _rex(w=1, r=dr >> 3, b=sr >> 3) + bytes([0x0F, 0x2A, _modrm(3, dr, sr)]), None
        raise AssemblerError(f"Unsupported 'cvtsi2sdq' operands: {ops}", filename=filename, line=line)

    raise AssemblerError(f"Unsupported x86-64 instruction '{mnem}'.", filename=filename, line=line)


def assemble_x86_64(source: str, *, filename: str = "<stdin>") -> ELFObject:
    """Assemble AT&T x86-64 source text into an `ELFObject` (`ET_REL`, `EM_X86_64`)."""
    sections: dict[str, ELFSection] = {}
    globals_set: set[str] = set()
    sym_types: dict[str, int] = {}
    sym_sizes: dict[str, int] = {}
    labels: dict[str, tuple[str, int]] = {}
    fixups: list[_Fixup] = []

    def _get_sec(name: str) -> ELFSection:
        if name not in sections:
            st, sf = _section_defaults(name)
            align = 16 if name == ".text" else 8
            sections[name] = ELFSection(name=name, sh_type=st, sh_flags=sf, sh_addralign=align)
        return sections[name]

    cur_sec = _get_sec(".text")

    def _cur_off() -> int:
        return cur_sec.nobits_size if cur_sec.sh_type == SHT_NOBITS else len(cur_sec.data)

    def _emit_bytes(b: bytes) -> None:
        if cur_sec.sh_type == SHT_NOBITS:
            cur_sec.nobits_size += len(b)
        else:
            cur_sec.data.extend(b)

    for lineno, raw_line in enumerate(source.splitlines(), start=1):
        line = _strip_comment(raw_line).strip()
        if not line:
            continue

        # Handle labels (possibly followed by instruction on same line)
        while ":" in line:
            colon = line.find(":")
            prefix = line[:colon].strip()
            if re.match(r"^[A-Za-z_.$][A-Za-z0-9_.$]*$", prefix):
                if prefix in labels:
                    raise AssemblerError(f"Duplicate label '{prefix}'.", filename=filename, line=lineno)
                labels[prefix] = (cur_sec.name, _cur_off())
                line = line[colon + 1 :].strip()
                if not line:
                    break
            else:
                break
        if not line:
            continue

        parts = line.split(None, 1)
        head = parts[0]
        rest = parts[1] if len(parts) > 1 else ""

        if head.startswith("."):
            if head in (".cfi_startproc", ".cfi_endproc", ".cfi_def_cfa_offset", ".cfi_def_cfa_register", ".cfi_offset", ".loc", ".file"):
                continue
            if head == ".text":
                cur_sec = _get_sec(".text")
                continue
            if head == ".rodata":
                cur_sec = _get_sec(".rodata")
                continue
            if head == ".data":
                cur_sec = _get_sec(".data")
                continue
            if head == ".bss":
                cur_sec = _get_sec(".bss")
                continue
            if head == ".section":
                sec_name = _split_operands(rest)[0].strip()
                if sec_name.startswith(".rodata"):
                    sec_name = ".rodata"
                elif sec_name.startswith(".note.GNU-stack"):
                    continue
                cur_sec = _get_sec(sec_name)
                continue
            if head == ".globl" or head == ".global":
                for op in _split_operands(rest):
                    globals_set.add(op)
                continue
            if head == ".type":
                ops = _split_operands(rest)
                if len(ops) >= 2:
                    t = ops[1].lower()
                    sym_types[ops[0]] = STT_FUNC if "function" in t else (STT_OBJECT if "object" in t else STT_NOTYPE)
                continue
            if head == ".size":
                continue
            if head == ".p2align":
                ops = _split_operands(rest)
                pow2 = _parse_int(ops[0], filename, lineno)
                align = 1 << pow2
                cur_sec.sh_addralign = max(cur_sec.sh_addralign, align)
                off = _cur_off()
                pad = ((off + align - 1) & ~(align - 1)) - off
                if pad:
                    fill = b"\x90" if cur_sec.name == ".text" else b"\x00"
                    _emit_bytes(fill * pad)
                continue
            if head == ".byte":
                for op in _split_operands(rest):
                    v = _parse_int(op, filename, lineno) & 0xFF
                    _emit_bytes(bytes([v]))
                continue
            if head == ".zero" or head == ".skip":
                n = _parse_int(_split_operands(rest)[0], filename, lineno)
                if cur_sec.sh_type == SHT_NOBITS:
                    cur_sec.nobits_size += n
                else:
                    cur_sec.data.extend(b"\x00" * n)
                continue
            if head == ".quad":
                for op in _split_operands(rest):
                    if re.match(r"^[+-]?(?:0x[0-9a-fA-F]+|\d+)$", op):
                        v = _parse_int(op, filename, lineno)
                        if v < 0:
                            _emit_bytes(struct.pack("<q", v))
                        else:
                            _emit_bytes(struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF))
                    else:
                        off = _cur_off()
                        _emit_bytes(b"\x00" * 8)
                        fixups.append(_Fixup(cur_sec.name, off, op, R_X86_64_64, 0, off + 8, False, lineno))
                continue
            raise AssemblerError(f"Unsupported assembler directive '{head}'.", filename=filename, line=lineno)

        ops = _split_operands(rest)
        code, fx = _encode_insn(head, ops, filename, lineno)
        insn_start = _cur_off()
        _emit_bytes(code)
        if fx is not None:
            sym, patch_off, rel_t, addend, is_br = fx
            fixups.append(_Fixup(cur_sec.name, insn_start + patch_off, sym, rel_t, addend, insn_start + len(code), is_br, lineno))

    # Pass 2: resolve same-section branches directly, emit ELF relocations for everything else
    relocations: list[ELFRelocation] = []
    for fx in fixups:
        if fx.is_branch_local and fx.symbol in labels:
            tgt_sec, tgt_off = labels[fx.symbol]
            if tgt_sec == fx.section:
                rel = tgt_off - fx.insn_end
                if not (-2147483648 <= rel <= 2147483647):
                    raise AssemblerError(f"Relative branch overflow to '{fx.symbol}'.", filename=filename, line=fx.line)
                sec_data = sections[fx.section].data
                struct.pack_into("<i", sec_data, fx.offset, rel)
                continue
        relocations.append(ELFRelocation(fx.section, fx.offset, fx.symbol, fx.rel_type, fx.addend))

    symbols: list[ELFSymbol] = []
    for lbl, (sec_name, off) in labels.items():
        bind = STB_GLOBAL if lbl in globals_set else STB_LOCAL
        stype = sym_types.get(lbl, STT_FUNC if sec_name == ".text" else STT_OBJECT)
        symbols.append(ELFSymbol(lbl, sec_name, off, sym_sizes.get(lbl, 0), bind, stype))

    ordered_secs = [sections[n] for n in (".text", ".rodata", ".data", ".bss") if n in sections]
    for nm, sc in sections.items():
        if nm not in (".text", ".rodata", ".data", ".bss"):
            ordered_secs.append(sc)

    return ELFObject(sections=ordered_secs, symbols=symbols, relocations=relocations, filename=filename)
