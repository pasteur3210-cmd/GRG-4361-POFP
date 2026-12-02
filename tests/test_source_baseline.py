"""Non-hardware baseline checks for the as-received V1.3 source."""
from pathlib import Path
import ast

SOURCE = Path(__file__).resolve().parents[1] / "cycle_v1.3.py"


def test_source_parses():
    ast.parse(SOURCE.read_text(encoding="utf-8"))


def test_expected_control_methods_present():
    cls = next(n for n in ast.parse(SOURCE.read_text(encoding="utf-8")).body
               if isinstance(n, ast.ClassDef) and n.name == "PowerJigApp")
    methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert {"send_cmd_sync", "run_cycle_mode_thread", "run_single_port_test", "generate_csv_report"} <= methods
