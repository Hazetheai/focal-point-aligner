"""ONNX Runtime for the Mac (1.32) sends data about its use to Microsoft unless ORT_DISABLE_TELEMETRY=1 is there before it loads."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("module", ["api.app", "arrange_auto"])
def test_reports_are_off_before_onnx_runtime_can_load(module, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    env["FPA_PREFS"] = str(tmp_path / "config.json")
    code = f"import sys, os, {module}; print(os.environ.get('ORT_DISABLE_TELEMETRY'), 'onnxruntime' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["1", "False"], out.stderr[-500:]
