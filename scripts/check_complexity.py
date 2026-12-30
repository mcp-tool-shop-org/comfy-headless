"""Enforce a McCabe ceiling of 15 and prevent growth in existing larger functions."""

import json
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
limits = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
report = subprocess.run(
    [
        sys.executable,
        "-m",
        "ruff",
        "check",
        "--select",
        "C901",
        "--output-format=json",
        "--config",
        "lint.mccabe.max-complexity=15",
        "comfy_headless",
    ],
    cwd=root,
    text=True,
    capture_output=True,
)
if report.returncode not in (0, 1):
    raise SystemExit(report.stderr)
failures = []
for issue in json.loads(report.stdout):
    match = re.fullmatch(r"`(.+)` is too complex \((\d+) > 15\)", issue["message"])
    if not match:
        raise SystemExit(issue["message"])
    key = Path(issue["filename"]).relative_to(root).as_posix() + "/" + match[1]
    if int(match[2]) > limits.get(key, 15):
        failures.append(f"{key} exceeds {limits.get(key, 15)} with {match[2]}")
if failures:
    raise SystemExit("\n".join(failures))
