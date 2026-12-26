"""JAV logical memory management, object model, limits, roots, and resources."""

from memory.allocator import JavAllocator
from memory.heap import JavHeap
from memory.limits import MemoryLimits
from memory.objects import (
    ManagedInstance,
    ManagedObjectHeader,
    ObjectKind,
    estimate_size_bytes,
    is_primitive,
)
from memory.resources import ResourceHandle, ResourceRegistry
from memory.roots import RootSet
from memory.statistics import MemoryStats

__all__ = [
    "ObjectKind",
    "ManagedObjectHeader",
    "ManagedInstance",
    "is_primitive",
    "estimate_size_bytes",
    "MemoryLimits",
    "MemoryStats",
    "JavHeap",
    "JavAllocator",
    "RootSet",
    "ResourceHandle",
    "ResourceRegistry",
]
