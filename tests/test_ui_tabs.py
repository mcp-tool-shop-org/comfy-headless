"""Unit tests for extracted UI tab helpers in ui_tabs_generate, ui_tabs_workflows, ui_tabs_manage."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest


def _mock_ui_mod(*, online: bool = True) -> MagicMock:
    ui_mod = MagicMock()
    ui_mod._is_online_cached.return_value = online
    ui_mod.client.base_url = "http://localhost:8188"
    ui_mod.client.is_online.return_value = online
    ui_mod.client.get_queue.return_value = {
        "queue_running": [["0", "run-123456789012"]],
        "queue_pending": [["1", "pend-123456789012345"]],
    }
    ui_mod.client.get_history.return_value = {
        "job-complete-1": {
            "status": {"completed": True},
            "outputs": {"9": {"images": [{"filename": "out.png"}]}},
            "prompt": {"6": {"inputs": {"text": "a sunlit mountain landscape"}}},
        },
        "job-err-2": {
            "status": {"completed": False, "status_str": "error"},
            "outputs": {"10": {"videos": [{"filename": "clip.mp4"}]}},
            "prompt": {},
        },
        "job-run-3": {
            "status": {"completed": False, "status_str": "running"},
            "outputs": {},
            "prompt": {},
        },
    }
    ui_mod.client.get_checkpoints.return_value = ["sdxl_base.safetensors", "flux_dev.safetensors"]
    ui_mod.client.get_loras.return_value = ["anime_style.safetensors", "hero_char.safetensors"]
    ui_mod.client.get_motion_models.return_value = ["v3_sd15_mm.ckpt", "mm_sdxl.ckpt"]
    ui_mod.client.get_samplers.return_value = ["euler"]
    ui_mod.client.get_schedulers.return_value = ["normal"]
    ui_mod.client.get_system_stats.return_value = {
        "devices": [
            {
                "name": "RTX Test",
                "vram_total": 16 * 1024**3,
                "vram_free": 10 * 1024**3,
                "torch_vram_total": 4 * 1024**3,
            }
        ]
    }
    ui_mod._get_node_source_hint.return_value = "(custom pack)"
    ui_mod.gr.update.side_effect = lambda **kw: kw
    ui_mod.PRESETS = {"Quality (1024px)": "quality"}
    ui_mod.VIDEO_PRESET_NAMES = {"Standard": "standard"}
    return ui_mod


class _FakeTable:
    def __init__(self, rows: list[list[str]]) -> None:
        self._rows = rows

    def __len__(self) -> int:
        return len(self._rows)

    @property
    def iloc(self) -> _FakeTable:
        return self

    def __getitem__(self, key: tuple[int, int]) -> str:
        return self._rows[key[0]][key[1]]


class TestWorkflowsTabHelpers:
    def test_workflow_list_and_details(self) -> None:
        from comfy_headless.ui_tabs_workflows import (
            get_presets_data,
            get_video_presets_data,
            get_workflow_list,
            on_workflow_select,
            view_workflow_details,
        )

        wf_list = get_workflow_list()
        assert len(wf_list) >= 1
        assert len(get_presets_data()) >= 1
        assert len(get_video_presets_data()) >= 1

        table = _FakeTable([["txt2img_standard", "Standard"]])
        assert on_workflow_select(SimpleNamespace(index=[0, 0]), table) == "txt2img_standard"
        assert on_workflow_select(SimpleNamespace(index=None), table) == ""

        msg, params = view_workflow_details("")
        assert "Select a workflow" in msg and params == []

        msg, params = view_workflow_details("nonexistent_wf_id")
        assert "not found" in msg and params == []

        msg, params = view_workflow_details(wf_list[0][0])
        assert wf_list[0][0] in msg and len(params) > 0

    def test_validate_and_check_deps(self) -> None:
        from comfy_headless.ui_tabs_workflows import (
            check_workflow_dependencies_ui,
            validate_workflow_json,
        )

        assert "paste" in validate_workflow_json("  ")
        assert "must be a JSON object" in validate_workflow_json("[]")
        assert "no nodes" in validate_workflow_json("{}")
        assert "Invalid JSON" in validate_workflow_json("{bad")

        sample = json.dumps(
            {
                "1": {"class_type": "CheckpointLoaderSimple", "inputs": {}},
                "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "hi"}},
                "3": {"class_type": "KSampler", "inputs": {"seed": 1, "steps": 20, "cfg": 7.0}},
                "4": {"class_type": "VAEDecode", "inputs": {}},
            }
        )
        valid_msg = validate_workflow_json(sample)
        assert "Valid JSON with 4 nodes" in valid_msg
        assert "KSampler" in valid_msg and "Model Loader" in valid_msg
        assert "CLIP" in valid_msg and "VAE" in valid_msg

        ui_mod = _mock_ui_mod()
        assert "paste" in check_workflow_dependencies_ui(ui_mod, "")
        assert "Invalid workflow" in check_workflow_dependencies_ui(ui_mod, "{}")
        assert "Invalid JSON" in check_workflow_dependencies_ui(ui_mod, "{bad")

        ui_mod.client.check_workflow_dependencies.return_value = {
            "installed": [],
            "missing": [],
            "all_installed": False,
            "unique_types": 0,
            "total_nodes": 0,
        }
        assert "Could not connect" in check_workflow_dependencies_ui(ui_mod, sample)

        ui_mod.client.check_workflow_dependencies.return_value = {
            "installed": ["KSampler"],
            "missing": [],
            "all_installed": True,
            "unique_types": 1,
            "total_nodes": 4,
        }
        assert "All Dependencies Installed" in check_workflow_dependencies_ui(ui_mod, sample)

        ui_mod.client.check_workflow_dependencies.return_value = {
            "installed": ["KSampler"],
            "missing": ["CustomNodeX"],
            "all_installed": False,
            "unique_types": 2,
            "total_nodes": 4,
        }
        missing_msg = check_workflow_dependencies_ui(ui_mod, sample)
        assert "Missing Dependencies" in missing_msg and "CustomNodeX" in missing_msg

    def test_import_and_create_custom_workflow(self) -> None:
        from comfy_headless.ui_tabs_workflows import create_custom_workflow, import_workflow

        assert "provide a workflow name" in import_workflow("", "text-to-image", "", "{}")
        assert "paste a workflow JSON" in import_workflow("Demo", "text-to-image", "", "")
        assert "Invalid workflow JSON" in import_workflow("Demo", "text-to-image", "", "{}")

        sample = json.dumps(
            {
                "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "hi"}},
                "3": {"class_type": "KSampler", "inputs": {"seed": 1, "steps": 25, "cfg": 7.5}},
            }
        )
        res = import_workflow("Test Imported WF", "text-to-image", "desc", sample)
        assert "Workflow Imported Successfully" in res

        assert "provide a workflow name" in create_custom_workflow(
            "", "txt2img_standard", "", 512, 512, 20, 7.0, ""
        )
        assert "not found" in create_custom_workflow(
            "Custom", "missing_base_wf", "", 512, 512, 20, 7.0, ""
        )
        created = create_custom_workflow(
            "Test Custom WF", "txt2img_standard", "my wf", 768, 768, 22, 6.5, "blurry"
        )
        assert "Workflow Created" in created


class TestManageTabHelpers:
    def test_queue_and_history_helpers(self) -> None:
        from comfy_headless.ui_tabs_manage import (
            get_enhanced_history,
            get_pending_jobs,
            on_history_select,
            view_history_details,
        )

        offline_ui = _mock_ui_mod(online=False)
        assert get_pending_jobs(offline_ui)[0][0] == "ComfyUI offline"
        assert get_enhanced_history(offline_ui)[0][0] == "ComfyUI offline"

        ui_mod = _mock_ui_mod(online=True)
        pending = get_pending_jobs(ui_mod)
        assert pending[0][0] == "1" and pending[0][1].endswith("...")

        ui_mod.client.get_queue.return_value = {"queue_pending": []}
        assert "No pending" in get_pending_jobs(ui_mod)[0][0]

        hist = get_enhanced_history(ui_mod)
        assert len(hist) == 3
        table = _FakeTable([["job-comple...", "✅ Done"]])
        assert on_history_select(ui_mod, SimpleNamespace(index=[0, 0]), table) == "job-complete-1"
        assert on_history_select(ui_mod, SimpleNamespace(index=None), table) == ""

        d_empty, upd = view_history_details(ui_mod, "")
        assert "Select a job" in d_empty and upd == {"visible": False}

        d_miss, _ = view_history_details(ui_mod, "missing")
        assert "not found" in d_miss

        d_ok, _ = view_history_details(ui_mod, "job-complete-1")
        assert "Completed" in d_ok and "sunlit mountain" in d_ok and "out.png" in d_ok

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("my_sdxl_model.safetensors", "SDXL"),
            ("flux_dev.safetensors", "Flux"),
            ("sd3_medium.safetensors", "SD3"),
            ("ponyDiffusion.safetensors", "Pony"),
            ("v1-5-pruned.safetensors", "SD1.5"),
            ("v2-1-base.safetensors", "SD2.1"),
            ("anime_v2.safetensors", "Anime"),
            ("realisticVision.safetensors", "Realistic"),
            ("custom_other.safetensors", "Unknown"),
        ],
    )
    def test_detect_model_type(self, name: str, expected: str) -> None:
        from comfy_headless.ui_tabs_manage import detect_model_type

        assert detect_model_type(name) == expected

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("oil_style.safetensors", "Style"),
            ("hero_char.safetensors", "Character"),
            ("cyber_concept.safetensors", "Concept"),
            ("action_pose.safetensors", "Pose"),
            ("add_detail.safetensors", "Detail"),
            ("lcm_lora.safetensors", "LCM"),
            ("misc.safetensors", "General"),
        ],
    )
    def test_detect_lora_type(self, name: str, expected: str) -> None:
        from comfy_headless.ui_tabs_manage import detect_lora_type

        assert detect_lora_type(name) == expected

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("v3_sd15_mm.ckpt", "v3 (Latest)"),
            ("mm_sd_v15_v2.ckpt", "v2"),
            ("mm_v1.ckpt", "v1"),
            ("mm_sdxl.ckpt", "SDXL"),
            ("other.ckpt", "Standard"),
        ],
    )
    def test_detect_motion_version(self, name: str, expected: str) -> None:
        from comfy_headless.ui_tabs_manage import detect_motion_version

        assert detect_motion_version(name) == expected

    def test_models_data_filter_and_settings(self) -> None:
        from comfy_headless.ui_tabs_manage import (
            apply_timeout_settings,
            filter_models,
            get_checkpoints_data,
            get_loras_data,
            get_model_summary,
            get_motion_data,
            get_system_info,
            on_checkpoint_select,
            show_help,
            test_connection_detailed,
        )

        off = _mock_ui_mod(online=False)
        assert get_checkpoints_data(off)[0][0] == "ComfyUI offline"
        assert get_loras_data(off)[0][0] == "ComfyUI offline"
        assert get_motion_data(off)[0][0] == "ComfyUI offline"
        assert "Offline" in get_model_summary(off)
        assert "offline" in get_system_info(off)

        ui_mod = _mock_ui_mod(online=True)
        assert len(get_checkpoints_data(ui_mod)) == 2
        assert len(get_loras_data(ui_mod)) == 2
        assert len(get_motion_data(ui_mod)) == 2
        assert "2 checkpoints" in get_model_summary(ui_mod)

        ckpts, loras, motions = filter_models(ui_mod, "flux", "Checkpoints")
        assert len(ckpts) == 1 and loras == [] and motions == []

        table = _FakeTable([["sdxl_base.safetensors", "SDXL"]])
        assert on_checkpoint_select(SimpleNamespace(index=[0, 0]), table) == "sdxl_base.safetensors"
        assert on_checkpoint_select(SimpleNamespace(index=None), table) == ""

        assert "updated" in apply_timeout_settings(5, 30, 120, 300)
        assert "RTX Test" in get_system_info(ui_mod)
        assert "Select a topic" in show_help("")
        assert isinstance(show_help("prompts"), str)

        ok_resp = MagicMock(status_code=200)
        ok_resp.json.side_effect = [
            {
                "devices": [
                    {"name": "RTX Test", "vram_total": 16 * 1024**3, "vram_free": 8 * 1024**3}
                ]
            },
            {"queue_running": [], "queue_pending": []},
            {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [["m.safetensors"]]}}}},
        ]
        with patch("httpx.get", return_value=ok_resp):
            status, diag = test_connection_detailed(ui_mod)
            assert "Connected" in status and "RTX Test" in diag["value"]

        with patch("httpx.get", side_effect=httpx.ConnectError("refused")):
            status, _ = test_connection_detailed(ui_mod)
            assert "Offline" in status

        with patch("httpx.get", side_effect=httpx.TimeoutException("slow")):
            status, _ = test_connection_detailed(ui_mod)
            assert "Timeout" in status

    def test_tab_builders_wire_components(self) -> None:
        from comfy_headless.ui_tabs_generate import (
            build_image_tab,
            build_prompt_studio_sidebar,
            build_video_tab,
        )
        from comfy_headless.ui_tabs_manage import (
            build_models_tab,
            build_queue_tab,
            build_settings_tab,
        )
        from comfy_headless.ui_tabs_workflows import build_workflows_tab

        ui_mod = _mock_ui_mod(online=True)
        e_mode, s_cat, e_btn, e_stat = build_prompt_studio_sidebar(ui_mod)
        build_image_tab(ui_mod, e_mode, s_cat, e_btn, e_stat)
        build_video_tab(ui_mod)
        build_queue_tab(ui_mod)
        build_workflows_tab(ui_mod)
        build_models_tab(ui_mod)
        build_settings_tab(ui_mod)
        assert ui_mod.gr.Tab.call_count >= 10
