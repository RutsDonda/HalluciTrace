import re

import codecheck


def test_version_is_semver_string() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", codecheck.__version__)
