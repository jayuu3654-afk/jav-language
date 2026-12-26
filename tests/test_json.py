"""Automated tests for the `json` standard library module."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.errors import JavDataError, JavFileError, JavSecurityError, JavTypeError
from compiler.interpreter import Interpreter


def _run_in_sandbox(source: str, sandbox: Path) -> list[str]:
    out: list[str] = []
    interp = Interpreter(output_fn=out.append, sandbox_root=sandbox)
    interp.run_source(source, filename="json_test.jav")
    return out


def test_json_parse_and_stringify(tmp_path: Path) -> None:
    source = """
    import json

    set obj to json.parse with '{"name": "Javed", "scores": [10, 20], "active": true, "extra": null}'
    show obj.name
    show obj.scores[1]
    show obj.active
    show obj.extra

    set back to json.stringify with {a: 1, b: [true, nothing, "hi"]}
    show back
    """
    assert _run_in_sandbox(source, tmp_path) == [
        "Javed",
        "20",
        "true",
        "nothing",
        '{"a": 1, "b": [true, null, "hi"]}',
    ]


def test_json_read_and_write_file(tmp_path: Path) -> None:
    source = """
    import json

    set profile to {name: "Ali", age: 21, tags: ["dev", "jav"]}
    json.write_file with "data/profile.json", profile, 2
    set loaded to json.read_file with "data/profile.json"
    show loaded.name, loaded.age, loaded.tags[1]
    """
    assert _run_in_sandbox(source, tmp_path) == ["Ali 21 jav"]
    assert (tmp_path / "data" / "profile.json").is_file()


def test_json_invalid_and_edge_cases(tmp_path: Path) -> None:
    with pytest.raises(JavDataError) as exc1:
        _run_in_sandbox('import json\njson.parse with "{bad: 1}"', tmp_path)
    assert "Invalid JSON" in str(exc1.value)

    with pytest.raises(JavDataError) as exc2:
        _run_in_sandbox('import json\njson.parse with "[NaN]"', tmp_path)
    assert "not allowed" in str(exc2.value)

    with pytest.raises(JavDataError):
        _run_in_sandbox('import json\nset a to []\nappend with a, a\njson.stringify with a', tmp_path)

    with pytest.raises(JavTypeError):
        _run_in_sandbox('import json\nfunction f\n    return 1\nend\njson.stringify with f', tmp_path)

    bad_file = tmp_path / "broken.json"
    bad_file.write_text("{not valid", encoding="utf-8")
    with pytest.raises(JavDataError) as exc3:
        _run_in_sandbox('import json\njson.read_file with "broken.json"', tmp_path)
    assert "broken.json" in str(exc3.value)

    with pytest.raises(JavFileError):
        _run_in_sandbox('import json\njson.read_file with "missing.json"', tmp_path)

    with pytest.raises(JavSecurityError):
        _run_in_sandbox('import json\njson.read_file with "../outside.json"', tmp_path)
