"""Static code analyzer for JAV (never executes user code)."""

from analyzer.static_analyzer import (
    Diagnostic,
    StaticAnalyzer,
    analyze_file,
    analyze_path,
    analyze_source,
)

__all__ = [
    "Diagnostic",
    "StaticAnalyzer",
    "analyze_source",
    "analyze_file",
    "analyze_path",
]
