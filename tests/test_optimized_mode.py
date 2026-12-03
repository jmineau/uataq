"""
Argument checks still raise under ``python -O``.

``python -O`` strips ``assert`` statements, so a check written as one is skipped
and a bad argument is dropped without a word. The cases run in one fresh
interpreter started with ``-O``.
"""

import subprocess
import sys

CASES = {
    "TimeRange with both a range and a start": (
        "from uataq.timerange import TimeRange\n"
        "TimeRange('2024', start='2023-01-01')\n",
        "Cannot specify both",
    ),
    "Instrument.read_data with an unknown level": (
        "import uataq\n"
        "inst = uataq.get_site('WBB').instruments['teledyne_t400']\n"
        "inst.read_data('lin', 'gold', '2025-06')\n",
        "Invalid data level",
    ),
    "LGR_UGGA_File.get_files with a level other than raw": (
        "from uataq.filesystem.groupspaces import lin\n"
        "lin.LGR_UGGA_File.get_files('WBB', 'lgr_ugga', 'qaqc')\n",
        "Only raw data",
    ),
}


def test_checks_raise_value_error_under_optimized_mode():
    program = "import sys\nif __debug__:\n    sys.exit('not running under -O')\n"
    for name, (code, _) in CASES.items():
        program += (
            "try:\n"
            + "".join(f"    {line}\n" for line in code.splitlines())
            + "except ValueError as error:\n"
            f"    print({name!r}, 'ValueError:', error)\n"
            "else:\n"
            f"    print({name!r}, 'nothing was raised')\n"
        )
    result = subprocess.run(
        [sys.executable, "-O", "-c", program],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == len(CASES), result.stdout
    for line, (name, (_, message)) in zip(lines, CASES.items(), strict=True):
        assert line.startswith(f"{name} ValueError:"), line
        assert message in line, line
