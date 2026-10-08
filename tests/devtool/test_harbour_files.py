"""The files that the console copies from the efimera-ticket repository.

The admin design "Harbour" has one token file for the three admin tools. The console keeps a copy
of it, of the Inter font and of the licence of the font. A copy that changes is no longer the
shared design, thus this test holds each copy to a recorded checksum.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

HARBOUR_DIR = Path(__file__).resolve().parents[2] / "devtool" / "static" / "harbour"
TOKENS_PATH = HARBOUR_DIR / "tokens.css"
FONT_PATH = HARBOUR_DIR / "fonts" / "inter-latin-wght-normal.woff2"
LICENCE_PATH = HARBOUR_DIR / "fonts" / "OFL.txt"

# Where the three files came from: the efimera-ticket repository (inertialabsxyz/efimera-ticket),
# branch `staging`, at this commit. It is the last commit that changed them.
#   src/styles/admin/tokens.css                          -> devtool/static/harbour/tokens.css
#   src/styles/admin/fonts/inter-latin-wght-normal.woff2 -> devtool/static/harbour/fonts/
#   src/styles/admin/fonts/OFL.txt                       -> devtool/static/harbour/fonts/
# To take a new version: copy the files again, byte for byte, then change the commit and the
# three checksums here, in one commit. Do not edit a copy. The commit is also written in
# devtool/static/styles.css, in test_console_style.py and in docs/deployment.md ("The design of
# the console").
SOURCE_COMMIT = "2915302363733eee314ead0dcbea0ed0e5a502a3"
SHA256 = {
    TOKENS_PATH: "12820ec5aaf0731a507d4306d71da7878aa25e72e4bfaeb8fa78f7b798ae2f08",
    FONT_PATH: "3100e775e8616cd2611beecfa23a4263d7037586789b43f035236a2e6fbd4c62",
    LICENCE_PATH: "3b0a5fca3d17942cde889069889dedbbbd075e9b599968c82a95f4d944e9b345",
}


def test_the_token_file_and_the_font_are_the_recorded_copies() -> None:
    # The copy is byte for byte. A change to a value, to a comment or to the end of a line makes
    # a different checksum. If this test fails after a new copy on purpose, update SOURCE_COMMIT
    # and SHA256 together.
    assert re.fullmatch(r"[0-9a-f]{40}", SOURCE_COMMIT)
    for path, expected in SHA256.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, path.name


def test_the_font_is_a_woff2_file_and_its_licence_is_next_to_it() -> None:
    assert FONT_PATH.read_bytes()[:4] == b"wOF2"
    assert LICENCE_PATH.parent == FONT_PATH.parent
    assert "SIL OPEN FONT LICENSE" in LICENCE_PATH.read_text(encoding="utf-8").upper()
