"""Mocked CPU-only tests for extracted ComfyGenerationMixin high-level methods."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from comfy_headless.client import ComfyClient
from comfy_headless.exceptions import (
    ComfyUIOfflineError,
    InvalidParameterError,
    ValidationError,
)


def _make_client() -> ComfyClient:
    return ComfyClient(base_url="http://127.0.0.1:8188")


class TestInputRefAndCollectors:
    def test_resolve_input_ref_variants(self, tmp_path: Path) -> None:
        client = _make_client()
        assert client._resolve_input_ref({"ref": "sub/img.png"}) == "sub/img.png"
        assert client._resolve_input_ref({"name": "img.png"}) == "img.png"
        with pytest.raises(ValidationError):
            client._resolve_input_ref({})

        with patch.object(client, "upload_image", return_value={"ref": "up_img.png"}) as up_img:
            assert client._resolve_input_ref(b"\x89PNG", kind="image") == "up_img.png"
            up_img.assert_called_once()

        with patch.object(client, "upload_audio", return_value={"ref": "up_aud.wav"}) as up_aud:
            assert client._resolve_input_ref(bytearray(b"RIFF"), kind="audio") == "up_aud.wav"
            up_aud.assert_called_once()

        local_file = tmp_path / "sample.png"
        local_file.write_bytes(b"pngdata")
        with patch.object(client, "upload_image", return_value={"ref": "file_img.png"}):
            assert client._resolve_input_ref(local_file, kind="image") == "file_img.png"
        with patch.object(client, "upload_audio", return_value={"ref": "file_aud.wav"}):
            assert client._resolve_input_ref(str(local_file), kind="audio") == "file_aud.wav"

        assert client._resolve_input_ref("already_on_server.png", kind="image") == (
            "already_on_server.png"
        )
        with pytest.raises(InvalidParameterError):
            client._resolve_input_ref(12345, kind="image")

    def test_execute_and_collect_branches(self) -> None:
        client = _make_client()
        result: dict[str, Any] = {"success": False, "prompt_id": None, "error": None}
        with patch.object(client, "queue_prompt", return_value=None):
            assert client._execute_and_collect({}, result, True, 5.0, None) is None
            assert result["error"] == "Failed to queue prompt"

        result = {"success": False, "prompt_id": None, "error": None}
        with patch.object(client, "queue_prompt", return_value="pid-1"):
            assert client._execute_and_collect({}, result, False, 5.0, None) is None
            assert result["success"] is True
            assert result["prompt_id"] == "pid-1"

        result = {"success": False, "prompt_id": None, "error": None}
        with (
            patch.object(client, "queue_prompt", return_value="pid-2"),
            patch.object(client, "wait_for_completion", return_value=None),
        ):
            assert client._execute_and_collect({}, result, True, 5.0, None) is None
            assert "timed out" in str(result["error"])

        result = {"success": False, "prompt_id": None, "error": None}
        with (
            patch.object(client, "queue_prompt", return_value="pid-3"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={"status": {"status_str": "error", "messages": ["boom"]}},
            ),
        ):
            assert client._execute_and_collect({}, result, True, 5.0, None) is None
            assert result["error"] == "boom"

    def test_collect_output_files_and_text(self) -> None:
        history: dict[str, Any] = {
            "outputs": {
                "bad": "ignored",
                "1": {
                    "3d": [{"filename": "mesh.glb", "subfolder": "s", "type": "output"}, "skip"],
                    "audio": "not-a-list",
                    "text": ("caption one", 42, "caption two"),
                },
            }
        }
        files = ComfyClient._collect_output_files(history, ("3d", "audio"))
        assert files == [{"filename": "mesh.glb", "subfolder": "s", "type": "output"}]
        assert ComfyClient._collect_output_text(history) == ["caption one", "caption two"]
        assert ComfyClient._collect_output_files({"outputs": "bad"}, ("3d",)) == []
        assert ComfyClient._collect_output_text({"outputs": "bad"}) == []


class TestHighLevelGenerationMethods:
    def test_generate_3d_paths(self) -> None:
        client = _make_client()
        with patch.object(client, "ensure_online", side_effect=ComfyUIOfflineError("offline")):
            res = client.generate_3d("ref.png")
            assert not res["success"] and "offline" in str(res["error"])

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.three_d.build_3d_workflow",
                side_effect=ValidationError("bad preset"),
            ),
        ):
            res = client.generate_3d("ref.png", preset="bad")
            assert not res["success"] and "bad preset" in str(res["error"])

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.three_d.build_3d_workflow",
                return_value={"3": {"class_type": "KSampler", "inputs": {"seed": 7}}},
            ),
            patch.object(client, "queue_prompt", return_value="p-3d"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={
                    "status": {"completed": True},
                    "outputs": {"9": {"3d": [{"filename": "a.glb"}]}},
                },
            ),
        ):
            res = client.generate_3d("ref.png")
            assert res["success"] is True
            assert res["seed"] == 7
            assert res["meshes"][0]["filename"] == "a.glb"

        with (
            patch.object(client, "ensure_online"),
            patch("comfy_headless.three_d.build_3d_workflow", return_value={}),
            patch.object(client, "queue_prompt", return_value="p-empty"),
            patch.object(client, "wait_for_completion", return_value={"status": {}, "outputs": {}}),
        ):
            res = client.generate_3d("ref.png")
            assert res["success"] is False
            assert res["meshes"] == []

    def test_generate_audio_paths(self) -> None:
        client = _make_client()
        with patch.object(client, "ensure_online", side_effect=ComfyUIOfflineError("offline")):
            res = client.generate_audio("ambient synth")
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.audio.build_audio_workflow",
                side_effect=ValueError("bad tags"),
            ),
        ):
            res = client.generate_audio("")
            assert not res["success"] and "bad tags" in str(res["error"])

        with (
            patch.object(client, "ensure_online"),
            patch("comfy_headless.audio.build_audio_workflow", return_value={}),
            patch.object(client, "queue_prompt", return_value="p-aud"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={
                    "status": {"completed": True},
                    "outputs": {"5": {"audio": [{"filename": "song.flac"}]}},
                },
            ),
        ):
            res = client.generate_audio("lofi beat", seed=12)
            assert res["success"] is True
            assert res["audios"][0]["filename"] == "song.flac"

        with (
            patch.object(client, "ensure_online"),
            patch("comfy_headless.audio.build_audio_workflow", return_value={}),
            patch.object(client, "queue_prompt", return_value="p-aud2"),
            patch.object(client, "wait_for_completion", return_value={"status": {}, "outputs": {}}),
        ):
            res = client.generate_audio("lofi beat")
            assert res["success"] is False

    def test_separate_audio_paths(self) -> None:
        client = _make_client()
        with patch.object(client, "ensure_online", side_effect=ComfyUIOfflineError("offline")):
            res = client.separate_audio("track.wav")
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.audio.build_audio_separation_workflow",
                side_effect=ValueError("bad stems"),
            ),
        ):
            res = client.separate_audio("track.wav", stems=["vocals"])
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch("comfy_headless.audio.build_audio_separation_workflow", return_value={}),
            patch.object(client, "queue_prompt", return_value="p-sep"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={
                    "status": {"completed": True},
                    "outputs": {
                        "7": {
                            "audio": [
                                {"filename": "stem_vocals_001.flac"},
                                {"filename": "stem_drums_001.flac"},
                            ]
                        }
                    },
                },
            ),
        ):
            res = client.separate_audio("track.wav", stems=("vocals", "drums"))
            assert res["success"] is True
            assert [a["stem"] for a in res["audios"]] == ["vocals", "drums"]

    def test_run_inference_paths(self) -> None:
        client = _make_client()
        with patch.object(client, "ensure_online", side_effect=ComfyUIOfflineError("offline")):
            res = client.run_inference("img.png")
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.inference.build_inference_workflow",
                side_effect=ValueError("bad task"),
            ),
        ):
            res = client.run_inference("img.png", task="invalid")
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch("comfy_headless.inference.build_inference_workflow", return_value={}),
            patch.object(client, "queue_prompt", return_value="p-inf"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={
                    "status": {"completed": True},
                    "outputs": {
                        "4": {
                            "text": ["a red fox"],
                            "files": [{"filename": "out.txt"}],
                            "images": [{"filename": "mask.png"}],
                        }
                    },
                },
            ),
        ):
            res = client.run_inference("img.png", task="caption")
            assert res["success"] is True
            assert res["text"] == "a red fox"
            assert res["files"][0]["filename"] == "out.txt"
            assert res["images"][0]["filename"] == "mask.png"

        with (
            patch.object(client, "ensure_online"),
            patch("comfy_headless.inference.build_inference_workflow", return_value={}),
            patch.object(client, "queue_prompt", return_value="p-inf2"),
            patch.object(client, "wait_for_completion", return_value={"status": {}, "outputs": {}}),
        ):
            res = client.run_inference("img.png", task="caption")
            assert res["success"] is False

    def test_edit_image_paths(self) -> None:
        client = _make_client()
        with patch.object(client, "ensure_online", side_effect=ComfyUIOfflineError("offline")):
            res = client.edit_image("make it night", "img.png")
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.workflows.build_qwen_edit_workflow",
                side_effect=ValueError("too many images"),
            ),
        ):
            res = client.edit_image("edit", ["a.png", "b.png"])
            assert not res["success"]

        with (
            patch.object(client, "ensure_online"),
            patch(
                "comfy_headless.workflows.build_qwen_edit_workflow",
                return_value={"3": {"class_type": "KSampler", "inputs": {"seed": 99}}},
            ),
            patch.object(client, "queue_prompt", return_value="p-edit"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={
                    "status": {"completed": True},
                    "outputs": {"8": {"images": [{"filename": "edited.png"}]}},
                },
            ),
        ):
            res = client.edit_image("add clouds", ["img.png"])
            assert res["success"] is True
            assert res["seed"] == 99
            assert res["images"][0]["filename"] == "edited.png"

    def test_rerun_from_png_paths(self) -> None:
        client = _make_client()
        with patch(
            "comfy_headless.metadata.extract_prompt_graph",
            side_effect=ValidationError("not a png"),
        ):
            res = client.rerun_from_png(b"bad")
            assert not res["success"] and "not a png" in str(res["error"])

        with (
            patch("comfy_headless.metadata.extract_prompt_graph", return_value={"1": {}}),
            patch.object(client, "ensure_online", side_effect=ComfyUIOfflineError("offline")),
        ):
            res = client.rerun_from_png(b"png")
            assert not res["success"] and "offline" in str(res["error"])

        with (
            patch("comfy_headless.metadata.extract_prompt_graph", return_value={"1": {}}),
            patch.object(client, "ensure_online"),
            patch.object(client, "queue_prompt", return_value=None),
        ):
            res = client.rerun_from_png(b"png")
            assert res["error"] == "Failed to queue prompt"

        with (
            patch("comfy_headless.metadata.extract_prompt_graph", return_value={"1": {}}),
            patch.object(client, "ensure_online"),
            patch.object(client, "queue_prompt", return_value="p-no-wait"),
        ):
            res = client.rerun_from_png(b"png", wait=False)
            assert res["success"] is True and res["prompt_id"] == "p-no-wait"

        with (
            patch("comfy_headless.metadata.extract_prompt_graph", return_value={"1": {}}),
            patch.object(client, "ensure_online"),
            patch.object(client, "queue_prompt", return_value="p-to"),
            patch.object(client, "wait_for_completion", return_value=None),
        ):
            res = client.rerun_from_png(b"png", timeout=1.0)
            assert "timed out" in str(res["error"])

        with (
            patch("comfy_headless.metadata.extract_prompt_graph", return_value={"1": {}}),
            patch.object(client, "ensure_online"),
            patch.object(client, "queue_prompt", return_value="p-err"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={"status": {"status_str": "error", "messages": ["fail"]}},
            ),
        ):
            res = client.rerun_from_png(b"png")
            assert res["error"] == "fail"

        with (
            patch("comfy_headless.metadata.extract_prompt_graph", return_value={"1": {}}),
            patch.object(client, "ensure_online"),
            patch.object(client, "queue_prompt", return_value="p-ok"),
            patch.object(
                client,
                "wait_for_completion",
                return_value={
                    "status": {"completed": True},
                    "outputs": {
                        "1": {"images": [{"filename": "out.png"}]},
                        "2": {"gifs": [{"filename": "anim.mp4"}]},
                        "3": {"audio": [{"filename": "a.wav"}]},
                        "4": {"3d": [{"filename": "m.glb"}]},
                        "5": {"files": [{"filename": "f.txt"}], "text": ["hello"]},
                    },
                },
            ),
        ):
            res = client.rerun_from_png(b"png", extra_pnginfo={"tag": "v1"})
            assert res["success"] is True
            assert len(res["images"]) == 1
            assert len(res["videos"]) == 1
            assert len(res["audios"]) == 1
            assert len(res["meshes"]) == 1
            assert len(res["files"]) == 1
            assert res["texts"] == ["hello"]

        with (
            patch.object(client, "ensure_online"),
            patch.object(client, "queue_prompt", return_value="p-batch"),
            patch.object(
                client,
                "generate_image",
                side_effect=[{"success": True, "images": []}, RuntimeError("bad item")],
            ),
            patch.object(client, "estimate_vram_for_image", return_value=12.0),
            patch.object(client, "check_vram_available", return_value=False),
        ):
            progress = MagicMock()
            batch = client.generate_batch(
                ["p1", "p2"], seeds=[1], check_vram=True, on_progress=progress
            )
            assert batch["total"] == 2
            assert batch["success_count"] == 1
            assert len(batch["errors"]) == 1


class TestWorkflowStoreAndAssetsCoverage:
    def test_dag_validator_fetch_node_info_and_validate(self) -> None:
        from comfy_headless.workflow_store import DAGValidator, validate_workflow_dag

        validator = DAGValidator(comfyui_url="http://127.0.0.1:8188")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "CustomNode": {"output": ["IMAGE"]},
            "BadOutputNode": {"output": "not-a-list"},
        }
        with patch("requests.get", return_value=mock_resp):
            info = validator.fetch_node_info()
            assert info["CustomNode"] == ["IMAGE"]
            assert info["BadOutputNode"] == []
            # Cached hit
            assert validator.fetch_node_info() is info
            assert validator.get_node_outputs("CustomNode") == ["IMAGE"]

        with patch("requests.get", side_effect=RuntimeError("offline")):
            fallback = validator.fetch_node_info(force=True)
            assert "KSampler" in fallback

        assert DAGValidator().fetch_node_info()["KSampler"] == ["LATENT"]
        with patch("requests.get", return_value=mock_resp):
            errs = validate_workflow_dag(
                {
                    "1": {"class_type": "CustomNode", "inputs": {}},
                    "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 5]}},
                },
                comfyui_url="http://127.0.0.1:8188",
            )
            assert any("invalid output index" in e for e in errs)

    def test_client_assets_check_workflow_types_and_sniffer(self) -> None:
        from comfy_headless.client_assets import (
            _normalize_original_ref,
            _sniff_audio_extension,
            _sniff_image_extension,
        )

        client = _make_client()
        ok_resp = MagicMock()
        ok_resp.ok = True
        ok_resp.json.return_value = {
            "LoadImage": {"input": {"required": {}}, "output": ["IMAGE"]},
            "SaveAudio": {"input": {"required": {"audio": ["AUDIO"]}}, "output": []},
        }
        with patch.object(client, "_get", return_value=ok_resp):
            report = client.check_workflow_types(
                {
                    "1": {"class_type": "LoadImage", "inputs": {}},
                    "2": {"class_type": "SaveAudio", "inputs": {"audio": ["1", 0]}},
                }
            )
            assert report["checked"] is True
            assert len(report["errors"]) == 1

        with patch.object(client, "_get", side_effect=RuntimeError("boom")):
            assert client.check_workflow_types({})["checked"] is False

        assert _sniff_image_extension(b"\xff\xd8\xff\xe0") == ".jpg"
        assert _sniff_image_extension(b"RIFF1234WEBP") == ".webp"
        assert _sniff_image_extension(b"GIF89a") == ".gif"
        assert _sniff_image_extension(b"BM\x00\x00") == ".bmp"
        assert _sniff_image_extension(b"unknown") == ".png"
        assert _sniff_audio_extension(b"fLaC") == ".flac"
        assert _sniff_audio_extension(b"OggS") == ".ogg"
        assert _sniff_audio_extension(b"ID3\x03") == ".mp3"
        assert _sniff_audio_extension(b"\xff\xfb\x90\x00") == ".mp3"
        assert _sniff_audio_extension(b"RIFF1234WAVE") == ".wav"
        assert _normalize_original_ref("img.png")
        with pytest.raises(ValidationError):
            _normalize_original_ref({"name": ""})
