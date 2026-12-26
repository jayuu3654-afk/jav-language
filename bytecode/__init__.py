"""JAV bytecode format, compiler, verifier, serializer, and disassembler."""

from bytecode.code_object import CodeObject
from bytecode.compiler import BytecodeCompiler, compile_file, compile_source
from bytecode.disassembler import disassemble
from bytecode.instructions import Instruction, OpCode
from bytecode.optimizer import optimize_code_object
from bytecode.serializer import JBC_FORMAT_VERSION, JBC_MAGIC, dump_jbc, load_jbc
from bytecode.verifier import BytecodeVerificationError, verify_code_object

__all__ = [
    "OpCode",
    "Instruction",
    "CodeObject",
    "BytecodeCompiler",
    "compile_source",
    "compile_file",
    "optimize_code_object",
    "verify_code_object",
    "BytecodeVerificationError",
    "JBC_MAGIC",
    "JBC_FORMAT_VERSION",
    "dump_jbc",
    "load_jbc",
    "disassemble",
]
