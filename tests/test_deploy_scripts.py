"""The AWS scripts are run by hand in a lab session; this only catches a syntax error before then."""
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


@pytest.mark.parametrize("script", ["up.sh", "down.sh"])
def test_script_parses(script):
    subprocess.run(["bash", "-n", str(DEPLOY / script)], check=True)
