"""Tests for the JAV v0.3.0 automatic code formatter."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from compiler.interpreter import Interpreter
from formatter import format_source

ROOT = Path(__file__).resolve().parent.parent


def _run_jav(source: str) -> list[str]:
    out: list[str] = []
    Interpreter(output_fn=out.append).run_source(source, filename="fmt.jav")
    return out


def test_formatter_indentation_spacing_and_comments() -> None:
    messy = """# Header comment
let   x  as   number=1+2*3  # inline comment
function add( a as number , b as number )->number
return   a+b
end



# After extra blanks
if  x is above 5
show "hi  # keep spaces // intact",add( 1 , 2 )
else
show -5
end
"""
    formatted = format_source(messy)
    expected = """# Header comment
let x as number = 1 + 2 * 3  # inline comment
function add(a as number, b as number) -> number
    return a + b
end

# After extra blanks
if x is above 5
    show "hi  # keep spaces // intact", add(1, 2)
else
    show -5
end
"""
    assert formatted == expected
    # Idempotent
    assert format_source(formatted) == formatted
    # Behavior preserved
    assert _run_jav(messy) == _run_jav(formatted)


def test_formatter_multiline_collections() -> None:
    source = """set person to {
name:"Javed",
age:16,
scores:[
10,
20,
]
}
show person.name, person.scores[1]
"""
    formatted = format_source(source)
    assert "    name: \"Javed\"," in formatted
    assert "        10," in formatted
    assert _run_jav(source) == _run_jav(formatted)


def test_formatter_preserves_unlexable_lines() -> None:
    bad = 'let a = "unclosed\nshow 1+2\n'
    formatted = format_source(bad, verify_parse=False)
    assert 'let a = "unclosed' in formatted
    assert "show 1 + 2" in formatted


def test_formatter_cli_check_and_write(tmp_path: Path) -> None:
    f = tmp_path / "messy.jav"
    f.write_text("set x to 1+2\nshow x\n", encoding="utf-8")

    check_before = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "format", str(f), "--check"],
        capture_output=True,
        text=True,
    )
    assert check_before.returncode == 1

    write_res = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "format", str(f), "--write"],
        capture_output=True,
        text=True,
    )
    assert write_res.returncode == 0
    assert f.read_text(encoding="utf-8") == "set x to 1 + 2\nshow x\n"

    check_after = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "format", str(f), "--check"],
        capture_output=True,
        text=True,
    )
    assert check_after.returncode == 0
