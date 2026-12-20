"""Which build a decompile checkout is of, read from the heading of its README.

A module of its own because libraries need it as much as command-line tools do,
and a library reaching into a tool for one regex would invert the dependency.
"""

import re
from pathlib import Path

_HEADING = re.compile(r"^#\s.*`(\d+\.\d+\.\d+\.\d+-\w+)`", re.MULTILINE)


def build_of(directory):
    """The build named by the README in `directory`, or None without one that names any."""
    readme = Path(directory) / "README.md"
    if not readme.is_file():
        return None
    match = _HEADING.search(readme.read_text(errors="replace"))
    return match[1] if match else None
