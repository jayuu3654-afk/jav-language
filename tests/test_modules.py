"""Automated tests for standard-library and local JAV module imports."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.errors import JavImportError
from compiler.interpreter import Interpreter


def _run_with_capture(source: str, *, filename: str = "main.jav", search_paths: list[Path] | None = None) -> list[str]:
    out: list[str] = []
    interp = Interpreter(output_fn=out.append, search_paths=search_paths)
    interp.run_source(source, filename=filename)
    return out


def test_stdlib_modules() -> None:
    source = """
    import math
    import text as t
    import random
    import time

    show math.sqrt with 16
    show math.pow with 2, 4
    show math.floor with 3.7
    show math.ceil with 3.2
    show t.upper with "jav"
    show t.starts_with with "hello", "he"
    show t.ends_with with "hello", "lo"
    show t.contains with "hello", "ell"
    set r to random.number with 1, 5
    show r is at least 1 and r is at most 5
    show time.year() is at least 2024
    """
    assert _run_with_capture(source) == [
        "4.0",
        "16",
        "3",
        "4",
        "JAV",
        "true",
        "true",
        "true",
        "true",
        "true",
    ]


def test_import_local_jav_module(tmp_path: Path) -> None:
    helper = tmp_path / "helper.jav"
    helper.write_text(
        'set greeting to "Salam"\nfunction double with n\n    return n * 2\nend\n',
        encoding="utf-8",
    )
    main_file = tmp_path / "app.jav"
    source = 'import "helper.jav" as h\nshow h.greeting\nshow h.double with 21\n'
    out = _run_with_capture(source, filename=str(main_file), search_paths=[tmp_path])
    assert out == ["Salam", "42"]


def test_missing_module_raises_import_error() -> None:
    with pytest.raises(JavImportError) as exc_info:
        _run_with_capture("import nonexistent_mod")
    assert "Cannot find module" in str(exc_info.value)


def test_circular_import_detected(tmp_path: Path) -> None:
    mod_a = tmp_path / "a.jav"
    mod_b = tmp_path / "b.jav"
    mod_a.write_text('import "b.jav"\n', encoding="utf-8")
    mod_b.write_text('import "a.jav"\n', encoding="utf-8")
    with pytest.raises(JavImportError) as exc_info:
        _run_with_capture('import "a.jav"\n', filename=str(tmp_path / "entry.jav"), search_paths=[tmp_path])
    assert "Circular import" in str(exc_info.value)
