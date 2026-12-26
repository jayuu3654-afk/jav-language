"""Standalone stack-based Virtual Machine package for JAV bytecode."""

from vm.exceptions import format_vm_stack_trace
from vm.frames import CallFrame, ExceptionHandler
from vm.memory import JavClosure, JavIterator, Scope
from vm.stack import OperandStack
from vm.virtual_machine import VirtualMachine

__all__ = [
    "VirtualMachine",
    "OperandStack",
    "CallFrame",
    "ExceptionHandler",
    "Scope",
    "JavClosure",
    "JavIterator",
    "format_vm_stack_trace",
]
