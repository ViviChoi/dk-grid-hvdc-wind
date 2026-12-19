"""Task 5 app tests: AST import isolation, hygiene, XSS guards, AppTest & MetricColor."""

from __future__ import annotations

import ast
import html
import sys
import tomllib
from pathlib import Path

import pytest
from streamlit.proto import Metric_pb2
from streamlit.testing.v1 import AppTest

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "app"
PAGES_DIR = APP_DIR / "pages"

ALLOWED_THIRD_PARTY = frozenset({"numpy", "pandas", "plotly", "pyarrow", "streamlit", "utils"})
FORBIDDEN_MODULES = frozenset(
    {
        "pypsa",
        "pandapower",
        "linopy",
        "highspy",
        "scipy",
        "requests",
        "httpx",
        "urllib",
        "http",
        "socket",
        "yaml",
        "pyyaml",
        "dk_grid",
        "importlib",
        "subprocess",
        "shutil",
        "ctypes",
        "runpy",
        "pkgutil",
        "ssl",
        "ftplib",
        "xmlrpc",
    }
)
FORBIDDEN_DYNAMIC_CALLS = frozenset({"__import__", "exec", "eval", "compile", "import_module"})

HARDCODED_RUN_NUMERALS = (
    "15,585,864",
    "15585864",
    "13,950,638",
    "13950638",
    "79,584",
    "79584",
    "51,657",
    "51657",
    "35.09",
    "10.49",
    "137,101",
    "137101",
    "102.74",
    "23.86",
    "128.24",
    "37.91",
    "30.53",
    "44.08",
    "8.47",
    "77.35",
    "117,209",
    "117209",
    "2025-06-24",
    "2025-06-29",
    "2025-06-26",
    "-577.5",
    "-825.85",
    "22,222",
    "14,158",
    "5,376",
)

EXPECTED_FOOTER = (
    "Data: Energinet Energi Data Service (DK1 & DK2). "
    "Engine: PyPSA (Dual-Island SCLOPF & AC PF) & HiGHS. MIT License"
)

ALL_PAGES = [
    APP_DIR / "Home.py",
    PAGES_DIR / "1_Great_Belt_HVDC_Valve_Lab.py",
    PAGES_DIR / "2_Storm_Week_Dispatch_and_Curtailment.py",
    PAGES_DIR / "3_Contingency_Stress_and_AC_Audit.py",
    PAGES_DIR / "4_System_Operator_Notes.py",
]


def _app_py_files() -> list[Path]:
    return sorted(APP_DIR.rglob("*.py"))


def _metric_by_label(at: AppTest, label_substring: str):
    for m in at.metric:
        if label_substring in m.label:
            return m
    raise AssertionError(f"Metric matching {label_substring!r} not found in {[m.label for m in at.metric]}")


def test_app_files_present() -> None:
    expected = sorted(ALL_PAGES + [APP_DIR / "utils.py"])
    assert _app_py_files() == expected


def test_ast_strict_allowlist_no_relative_or_dynamic_imports() -> None:
    stdlib = set(sys.stdlib_module_names)
    allowed = stdlib | ALLOWED_THIRD_PARTY

    for py_file in _app_py_files():
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    assert top not in FORBIDDEN_MODULES, f"{py_file.name}: forbidden import {alias.name}"
                    assert top in allowed, f"{py_file.name}: disallowed import {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{py_file.name}: relative import forbidden"
                assert node.module is not None
                top = node.module.split(".", 1)[0]
                assert top not in FORBIDDEN_MODULES, f"{py_file.name}: forbidden from-import {node.module}"
                assert top in allowed, f"{py_file.name}: disallowed from-import {node.module}"
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    assert func.id not in FORBIDDEN_DYNAMIC_CALLS, f"{py_file.name}: dynamic call {func.id}"
                elif isinstance(func, ast.Attribute):
                    assert func.attr not in FORBIDDEN_DYNAMIC_CALLS, f"{py_file.name}: dynamic attr {func.attr}"


def test_no_user_paths_no_hardcoded_kpis_and_xss_guards() -> None:
    for py_file in _app_py_files():
        text = py_file.read_text(encoding="utf-8")
        assert "/Users/" not in text, f"{py_file.name}: contains absolute /Users/ path"
        for num in HARDCODED_RUN_NUMERALS:
            assert num not in text, f"{py_file.name}: contains hardcoded KPI/date {num!r}"
        assert "use_container_width" not in text, f"{py_file.name}: deprecated use_container_width used"

    utils_src = (APP_DIR / "utils.py").read_text(encoding="utf-8")
    assert "def safe_text(" in utils_src
    assert "html.escape(" in utils_src
    assert "_ALLOWED_CARD_COLORS" in utils_src
    assert "VERBATIM_FOOTER" in utils_src
    # Verify exact concatenated VERBATIM_FOOTER value via AST literal evaluation.
    utils_tree = ast.parse(utils_src, filename="utils.py")
    footer_value = None
    for node in utils_tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "VERBATIM_FOOTER":
                    footer_value = ast.literal_eval(node.value)
    assert footer_value == EXPECTED_FOOTER


def test_streamlit_config_toml() -> None:
    cfg_path = REPO_ROOT / ".streamlit" / "config.toml"
    assert cfg_path.is_file()
    cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    assert cfg["theme"]["primaryColor"] == "#0F4C81"
    assert cfg["theme"]["backgroundColor"] == "#FFFFFF"
    assert cfg["theme"]["secondaryBackgroundColor"] == "#F6F8FA"
    assert cfg["theme"]["textColor"] == "#1F2937"
    assert cfg["theme"]["font"] == "sans serif"
    assert cfg["server"]["headless"] is True
    assert cfg["browser"]["gatherUsageStats"] is False


def test_home_page_apptest_and_metric_colors() -> None:
    at = AppTest.from_file(str(ALL_PAGES[0]), default_timeout=20).run()
    assert not at.exception, f"Home exceptions: {at.exception}"
    assert not at.error

    # Lower curtailment and lower cost -> GREEN when negative (inverse semantics!).
    curt_m = _metric_by_label(at, "Curtailment (S2)")
    cost_m = _metric_by_label(at, "System Cost (S2)")
    buf_m = _metric_by_label(at, "BESS Buffer (0 MW)")
    conv_m = _metric_by_label(at, "AC Convergence")
    gb_m = _metric_by_label(at, "GB Util.")

    assert curt_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert cost_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert buf_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert conv_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert gb_m.proto.color == Metric_pb2.Metric.MetricColor.GRAY

    # Toggle core-only mode cleanly
    at.toggle(key="home_core_only").set_value(True).run()
    assert not at.exception, f"Home toggle exceptions: {at.exception}"


def test_hvdc_valve_lab_interactive_transitions_and_metric_colors() -> None:
    at = AppTest.from_file(str(ALL_PAGES[1]), default_timeout=25).run()
    assert not at.exception, f"Valve Lab initial exceptions: {at.exception}"
    assert not at.error

    # Switch through outage cases including narrow (50%) and single-point (0%)!
    # Verify Base N-0 optimal has 0 AC overloads -> GRAY (not red alarm!), and setpoint sanitization!
    opt_ovl_m = _metric_by_label(at, "AC Overloads")
    assert opt_ovl_m.value == "0"
    assert opt_ovl_m.proto.color == Metric_pb2.Metric.MetricColor.GRAY
    assert abs(float(at.session_state["mode_a_setpoint"]) - 100.0) < 1e-9

    at.selectbox(key="mode_a_outage").set_value("Base N-0").run()
    at.select_slider(key="mode_a_setpoint").set_value(-600.0).run()
    assert abs(float(at.session_state["mode_a_setpoint"]) - (-600.0)) < 1e-9

    # Narrowing to Great Belt 50% ([-300..+300]) must clamp -600 -> -300 cleanly!
    at.selectbox(key="mode_a_outage").set_value("Great Belt 50%").run()
    assert not at.exception
    assert abs(float(at.session_state["mode_a_setpoint"]) - (-300.0)) < 1e-9

    # Narrowing to Great Belt 0% ([0.0]) must clamp -300 -> 0.0 without select_slider crash!
    at.selectbox(key="mode_a_outage").set_value("Great Belt 0%").run()
    assert not at.exception
    assert abs(float(at.session_state["mode_a_setpoint"]) - 0.0) < 1e-9
    assert len(at.info) >= 1

    # Expanding to Outage: DK2_L03_1_3 retains valid 0.0 MW setpoint!
    at.selectbox(key="mode_a_outage").set_value("Outage: DK2_L03_1_3").run()
    assert not at.exception
    assert abs(float(at.session_state["mode_a_setpoint"]) - 0.0) < 1e-9

    at.selectbox(key="mode_a_outage").set_value("Base N-0").run()
    assert not at.exception

    # Click through all presets; Worst AC should show RED (worse = higher cost/curt/loading/overloads!)
    for btn_key in ["preset_gb50", "preset_gb0", "preset_hist", "preset_worst", "preset_opt"]:
        at.button(key=btn_key).click().run()
        assert not at.exception, f"{btn_key} failed: {at.exception}"

    # Verify inverse semantics on Worst AC preset (higher cost, loading & 1 overload -> RED!)
    at.button(key="preset_worst").click().run()
    assert not at.exception
    cost_m = _metric_by_label(at, "Hourly Cost")
    curt_m = _metric_by_label(at, "Wind Curtailment")
    dk2_m = _metric_by_label(at, "DK2 Max AC")
    worst_ovl_m = _metric_by_label(at, "AC Overloads")
    assert cost_m.proto.color == Metric_pb2.Metric.MetricColor.RED
    assert curt_m.proto.color == Metric_pb2.Metric.MetricColor.RED
    assert dk2_m.proto.color == Metric_pb2.Metric.MetricColor.RED
    assert worst_ovl_m.value == "1"
    assert worst_ovl_m.proto.color == Metric_pb2.Metric.MetricColor.RED

    # Return to Base N-0 and sweep slider
    at.button(key="preset_opt").click().run()
    at.select_slider(key="mode_a_setpoint").set_value(-400.0).run()
    assert not at.exception


def test_storm_week_dispatch_page_apptest() -> None:
    at = AppTest.from_file(str(ALL_PAGES[2]), default_timeout=25).run()
    assert not at.exception, f"Dispatch initial exceptions: {at.exception}"
    assert not at.error

    cost_m = _metric_by_label(at, "Total Cost (168 h)")
    curt_m = _metric_by_label(at, "Wind Curtailment")
    cyc_m = _metric_by_label(at, "Low-Value Cycling Eliminated")
    val_m = _metric_by_label(at, "Retained vs Eliminated Value")
    imb_m = _metric_by_label(at, "Unclipped Imb. Net Profit")
    assert cost_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert curt_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert cyc_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert val_m.proto.color == Metric_pb2.Metric.MetricColor.GRAY
    assert imb_m.proto.color == Metric_pb2.Metric.MetricColor.GREEN

    for sid in ["s1_rigid_hvdc_baseline", "s3b_dynamic_hvdc_bess_deg0", "s4_gb0_no_bess"]:
        at.selectbox(key="dispatch_scenario").set_value(sid).run()
        assert not at.exception, f"Dispatch failed on {sid}: {at.exception}"

    at.checkbox(key="dispatch_s1_overlay").set_value(False).run()
    at.checkbox(key="dispatch_neg_bands").set_value(False).run()
    assert not at.exception


def test_contingency_and_ac_audit_page_apptest() -> None:
    at = AppTest.from_file(str(ALL_PAGES[3]), default_timeout=25).run()
    assert not at.exception, f"Contingency/AC initial exceptions: {at.exception}"
    assert not at.error

    cost_cliff = _metric_by_label(at, "Cost Cliff (0 MW Split)")
    buf_300 = _metric_by_label(at, "BESS Buffer (300 MW)")
    buf_0 = _metric_by_label(at, "BESS Buffer (0 MW)")
    gap_m = _metric_by_label(at, "Max AC–DC Gap")
    ovl_m = _metric_by_label(at, "Mode A Overloads")

    # Positive jump with delta_color="inverse" renders RED; positive BESS buffer renders GREEN.
    assert cost_cliff.proto.color == Metric_pb2.Metric.MetricColor.RED
    assert buf_300.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert buf_0.proto.color == Metric_pb2.Metric.MetricColor.GREEN
    assert gap_m.proto.color == Metric_pb2.Metric.MetricColor.RED
    assert ovl_m.proto.color == Metric_pb2.Metric.MetricColor.RED

    for sid in ["s1_rigid_hvdc_baseline", "s4_gb0_bess_deg20"]:
        at.selectbox(key="ac_audit_scenario").set_value(sid).run()
        assert not at.exception, f"AC Audit failed on {sid}: {at.exception}"


def test_operator_notes_page_apptest() -> None:
    at = AppTest.from_file(str(ALL_PAGES[4]), default_timeout=20).run()
    assert not at.exception, f"Operator Notes exceptions: {at.exception}"
    assert not at.error
    joined_md = "\n".join(m.value for m in at.markdown)
    assert "DAY #1" in joined_md
    assert "DAY #2" in joined_md
    assert "DAY #3" in joined_md
    assert "Caveat:</strong> ADR-006 transit-corridor caveat:" not in joined_md
    assert EXPECTED_FOOTER in html.unescape(joined_md)
