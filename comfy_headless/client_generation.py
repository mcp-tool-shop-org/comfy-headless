"""ComfyClient mixin for image, video, 3D, audio, inference, edit, and provenance generation."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .client_assets import _extract_workflow_seed, _safe_get_nested
from .config import settings
from .exceptions import (
    ComfyUIOfflineError,
    InvalidParameterError,
    ValidationError,
)
from .logging_config import LogContext, get_logger

logger = get_logger(__name__)

__all__ = ["ComfyGenerationMixin"]


class ComfyGenerationMixin:
    """High-level generation and workflow-execution methods for ComfyClient."""

    if TYPE_CHECKING:

        def ensure_online(self) -> None: ...
        def estimate_vram_for_image(
            self, width: int = 1024, height: int = 1024, batch_size: int = 1
        ) -> float: ...
        def check_vram_available(
            self, required_gb: float, raise_on_insufficient: bool = False
        ) -> bool: ...
        def get_checkpoints(self) -> list[str]: ...
        def get_motion_models(self) -> list[str]: ...
        def queue_prompt(
            self,
            workflow: dict[str, Any],
            *,
            extra_pnginfo: dict[str, Any] | None = None,
        ) -> str | None: ...
        def wait_for_completion(
            self,
            prompt_id: str,
            timeout: float | None = None,
            poll_interval: float = 0.5,
            on_progress: Callable[[float, str], None] | None = None,
        ) -> dict[str, Any] | None: ...
        def require_workflow_dependencies(self, workflow: dict) -> dict[str, Any]: ...
        def upload_image(
            self,
            path_or_bytes: str | Path | bytes | bytearray | memoryview,
            *,
            filename: str | None = None,
            subfolder: str = "",
            overwrite: bool = False,
            type: str = "input",
        ) -> dict: ...
        def upload_audio(
            self,
            path_or_bytes: str | Path | bytes | bytearray | memoryview,
            *,
            filename: str | None = None,
            subfolder: str = "",
            overwrite: bool = False,
            type: str = "input",
        ) -> dict: ...
        def get_file(
            self, filename: str, subfolder: str = "", folder_type: str = "output"
        ) -> bytes | None: ...

    def build_txt2img_workflow(
        self,
        prompt: str,
        negative_prompt: str = "",
        checkpoint: str = "",
        width: int = 1024,
        height: int = 1024,
        steps: int = 20,
        cfg: float = 7.0,
        sampler: str = "euler",
        scheduler: str = "normal",
        seed: int = -1,
        batch_size: int = 1,
    ) -> dict:
        """Build a basic txt2img workflow."""
        if seed == -1:
            seed = int(time.time() * 1000) % (2**32)

        if not checkpoint:
            checkpoints = self.get_checkpoints()
            checkpoint = checkpoints[0] if checkpoints else "model.safetensors"

        return {
            "3": {
                "class_type": "KSampler",
                "inputs": {
                    "cfg": cfg,
                    "denoise": 1.0,
                    "latent_image": ["5", 0],
                    "model": ["4", 0],
                    "negative": ["7", 0],
                    "positive": ["6", 0],
                    "sampler_name": sampler,
                    "scheduler": scheduler,
                    "seed": seed,
                    "steps": steps,
                },
            },
            "4": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {"ckpt_name": checkpoint},
            },
            "5": {
                "class_type": "EmptyLatentImage",
                "inputs": {"batch_size": batch_size, "height": height, "width": width},
            },
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["4", 1], "text": prompt},
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "clip": ["4", 1],
                    "text": negative_prompt or "bad quality, blurry, distorted",
                },
            },
            "8": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
            },
            "9": {
                "class_type": "SaveImage",
                "inputs": {"filename_prefix": "comfy_headless", "images": ["8", 0]},
            },
        }

    def build_video_workflow(
        self,
        prompt: str,
        negative_prompt: str = "",
        checkpoint: str = "",
        motion_model: str = "",
        width: int = 512,
        height: int = 512,
        frames: int = 16,
        fps: int = 8,
        steps: int = 20,
        cfg: float = 7.0,
        seed: int = -1,
        motion_scale: float = 1.0,
    ) -> dict:
        """Build an AnimateDiff video workflow."""
        if seed == -1:
            seed = int(time.time() * 1000) % (2**32)

        if not checkpoint:
            checkpoints = self.get_checkpoints()
            checkpoint = checkpoints[0] if checkpoints else "dreamshaper_8.safetensors"

        if not motion_model:
            motion_models = self.get_motion_models()
            motion_model = motion_models[0] if motion_models else "v3_sd15_mm.ckpt"

        return {
            "1": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {"ckpt_name": checkpoint},
            },
            "2": {
                "class_type": "ADE_LoadAnimateDiffModel",
                "inputs": {"model_name": motion_model},
            },
            "3": {
                "class_type": "ADE_ApplyAnimateDiffModel",
                "inputs": {
                    "model": ["1", 0],
                    "motion_model": ["2", 0],
                    "scale_multival": motion_scale,
                },
            },
            "4": {
                "class_type": "ADE_EmptyLatentImageLarge",
                "inputs": {"width": width, "height": height, "batch_size": frames},
            },
            "5": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": prompt, "clip": ["1", 1]},
            },
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": negative_prompt or "bad quality, blurry, distorted",
                    "clip": ["1", 1],
                },
            },
            "7": {
                "class_type": "KSampler",
                "inputs": {
                    "model": ["3", 0],
                    "positive": ["5", 0],
                    "negative": ["6", 0],
                    "latent_image": ["4", 0],
                    "seed": seed,
                    "steps": steps,
                    "cfg": cfg,
                    "sampler_name": "euler",
                    "scheduler": "normal",
                    "denoise": 1.0,
                },
            },
            "8": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["7", 0], "vae": ["1", 2]},
            },
            "9": {
                "class_type": "VHS_VideoCombine",
                "inputs": {
                    "images": ["8", 0],
                    "frame_rate": fps,
                    "loop_count": 0,
                    "filename_prefix": "comfy_headless_video",
                    "format": "video/h264-mp4",
                    "save_output": True,
                },
            },
        }

    # =========================================================================
    # HIGH-LEVEL GENERATION
    # =========================================================================

    def _build_image_generation_workflow(
        self,
        *,
        prompt: str,
        negative_prompt: str,
        preset: str,
        checkpoint: str,
        width: int,
        height: int,
        steps: int,
        cfg: float,
        sampler: str,
        scheduler: str,
        seed: int,
    ) -> tuple[dict[str, Any], int]:
        if preset:
            try:
                from .workflows import GENERATION_PRESETS, compile_workflow

                if preset in GENERATION_PRESETS:
                    compiled = compile_workflow(
                        prompt=prompt,
                        negative=negative_prompt,
                        preset=preset,
                        checkpoint=checkpoint or "auto",
                        sampler=sampler,
                        scheduler=scheduler,
                        seed=seed,
                    )
                    if compiled.is_valid:
                        wf = compiled.workflow
                        used_seed = _safe_get_nested(wf, "3", "inputs", "seed", default=seed)
                        logger.debug(f"Using WorkflowCompiler with preset '{preset}'")
                        return wf, used_seed
                    logger.warning(f"Workflow compilation errors: {compiled.errors}")
                else:
                    logger.warning(f"Unknown preset '{preset}', falling back to legacy")
            except Exception as e:
                logger.warning(f"WorkflowCompiler failed: {e}, using legacy builder")

        wf = self.build_txt2img_workflow(
            prompt=prompt,
            negative_prompt=negative_prompt,
            checkpoint=checkpoint,
            width=width,
            height=height,
            steps=steps,
            cfg=cfg,
            sampler=sampler,
            scheduler=scheduler,
            seed=seed,
        )
        return wf, _safe_get_nested(wf, "3", "inputs", "seed", default=seed)

    @staticmethod
    def _extract_history_images(history: dict[str, Any]) -> list[dict[str, Any]]:
        outputs = history.get("outputs", {})
        if not isinstance(outputs, dict):
            return []
        images: list[dict[str, Any]] = []
        for node_output in outputs.values():
            if not isinstance(node_output, dict):
                continue
            images_list = node_output.get("images")
            if not isinstance(images_list, list):
                continue
            for img in images_list:
                if isinstance(img, dict):
                    images.append(
                        {
                            "filename": img.get("filename"),
                            "subfolder": img.get("subfolder", ""),
                            "type": img.get("type", "output"),
                        }
                    )
        return images

    def generate_image(
        self,
        prompt: str,
        negative_prompt: str = "",
        preset: str = "",
        checkpoint: str = "",
        width: int = 1024,
        height: int = 1024,
        steps: int = 20,
        cfg: float = 7.0,
        sampler: str = "euler",
        scheduler: str = "normal",
        seed: int = -1,
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> dict[str, Any]:
        """High-level image generation with optional preset support."""
        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.generation_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "images": [],
                "error": None,
                "seed": seed,
                "preset": preset or None,
            }
            logger.info(
                "Starting image generation",
                extra={"width": width, "height": height, "steps": steps, "preset": preset},
            )
            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            workflow, used_seed = self._build_image_generation_workflow(
                prompt=prompt,
                negative_prompt=negative_prompt,
                preset=preset,
                checkpoint=checkpoint,
                width=width,
                height=height,
                steps=steps,
                cfg=cfg,
                sampler=sampler,
                scheduler=scheduler,
                seed=seed,
            )
            result["seed"] = used_seed

            prompt_id = self.queue_prompt(workflow)
            if not prompt_id:
                result["error"] = "Failed to queue prompt"
                return result
            result["prompt_id"] = prompt_id

            if not wait:
                result["success"] = True
                return result

            history = self.wait_for_completion(prompt_id, timeout=timeout, on_progress=on_progress)
            if not history:
                result["error"] = f"Generation timed out after {timeout}s"
                return result

            status = history.get("status", {})
            if status.get("status_str") == "error":
                error_msgs = status.get("messages", [["Unknown error"]])
                result["error"] = str(error_msgs[0] if error_msgs else "Unknown error")
                return result

            result["images"] = self._extract_history_images(history)
            result["success"] = len(result["images"]) > 0
            if result["success"]:
                logger.info("Generation complete", extra={"image_count": len(result["images"])})
            else:
                logger.warning("Generation produced no images")
            return result

    def generate_batch(
        self,
        prompts: list[str],
        negative_prompt: str = "",
        preset: str = "fast",
        checkpoint: str = "",
        width: int = 1024,
        height: int = 1024,
        steps: int = 20,
        cfg: float = 7.0,
        sampler: str = "euler",
        scheduler: str = "normal",
        seeds: list[int] | None = None,
        max_concurrent: int = 1,
        check_vram: bool = True,
        on_progress: Callable[[int, int, float, str], None] | None = None,
    ) -> dict[str, Any]:
        """
        Generate multiple images from a list of prompts.

        Args:
            prompts: List of prompts to generate
            negative_prompt: Shared negative prompt
            preset: Generation preset
            checkpoint: Model checkpoint
            width, height, steps, cfg, sampler, scheduler: Generation params
            seeds: Optional list of seeds (one per prompt, -1 for random)
            max_concurrent: Max concurrent generations (use 1 for sequential)
            check_vram: If True, check VRAM before starting
            on_progress: Callback(current_idx, total, progress, status)

        Returns:
            Dict with success, results (list of individual results), errors
        """
        import time as time_module

        total = len(prompts)
        if total == 0:
            return {"success": False, "results": [], "errors": ["No prompts provided"]}

        # Prepare seeds
        if seeds is None:
            seeds = [-1] * total
        elif len(seeds) < total:
            seeds = seeds + [-1] * (total - len(seeds))

        # Check VRAM if requested
        if check_vram:
            estimated = self.estimate_vram_for_image(width, height, max_concurrent)
            if not self.check_vram_available(estimated):
                logger.warning(
                    "Batch may exceed VRAM", extra={"estimated_gb": estimated, "batch_size": total}
                )

        results = []
        errors = []
        start_time = time_module.time()

        for idx, (prompt, seed) in enumerate(zip(prompts, seeds)):
            try:
                # Progress callback
                if on_progress:
                    on_progress(idx, total, 0.0, f"Starting {idx + 1}/{total}")

                # Wrap individual progress - bind loop vars as defaults (B023)
                def item_progress(
                    prog: float, status: str, idx: int = idx, total: int = total
                ) -> None:
                    if on_progress:
                        overall = (idx + prog) / total
                        on_progress(idx, total, overall, f"[{idx + 1}/{total}] {status}")

                result = self.generate_image(
                    prompt=prompt,
                    negative_prompt=negative_prompt,
                    preset=preset,
                    checkpoint=checkpoint,
                    width=width,
                    height=height,
                    steps=steps,
                    cfg=cfg,
                    sampler=sampler,
                    scheduler=scheduler,
                    seed=seed,
                    wait=True,
                    on_progress=item_progress,
                )

                results.append(result)

                if not result["success"]:
                    errors.append(f"Prompt {idx}: {result.get('error', 'Unknown error')}")

                # Final progress for this item
                if on_progress:
                    overall = (idx + 1) / total
                    status = "Complete" if result["success"] else "Failed"
                    on_progress(idx, total, overall, f"[{idx + 1}/{total}] {status}")

            except Exception as e:
                logger.error(f"Batch item {idx} failed: {e}")
                errors.append(f"Prompt {idx}: {str(e)}")
                results.append(
                    {
                        "success": False,
                        "error": str(e),
                        "images": [],
                        "prompt_id": None,
                        "seed": seed,
                    }
                )

        elapsed = time_module.time() - start_time
        success_count = sum(1 for r in results if r.get("success", False))

        logger.info(
            "Batch complete",
            extra={
                "total": total,
                "success": success_count,
                "failed": total - success_count,
                "elapsed": f"{elapsed:.1f}s",
            },
        )

        return {
            "success": success_count == total,
            "results": results,
            "errors": errors,
            "total": total,
            "success_count": success_count,
            "elapsed_seconds": elapsed,
        }

    def _build_video_generation_workflow(
        self,
        *,
        prompt: str,
        negative_prompt: str,
        preset: str,
        init_image: str | None,
        checkpoint: str,
        motion_model: str,
        width: int | None,
        height: int | None,
        frames: int | None,
        fps: int | None,
        steps: int | None,
        cfg: float | None,
        seed: int,
        motion_scale: float | None,
    ) -> tuple[dict[str, Any], int]:
        try:
            from .video import build_video_workflow

            optional_overrides: dict[str, Any] = {
                "checkpoint": checkpoint or None,
                "width": width,
                "height": height,
                "frames": frames,
                "fps": fps,
                "steps": steps,
                "cfg": cfg,
                "seed": None if seed == -1 else seed,
                "motion_scale": motion_scale,
            }
            overrides = {k: v for k, v in optional_overrides.items() if v is not None}
            workflow = build_video_workflow(
                prompt=prompt,
                negative=negative_prompt or "ugly, blurry, low quality, distorted",
                preset=preset,
                init_image=init_image,
                **overrides,
            )
            used_seed = (
                _extract_workflow_seed(workflow, default=seed)
                if isinstance(workflow, dict)
                else seed
            )
            return workflow, used_seed
        except Exception as e:
            logger.warning(f"VideoWorkflowBuilder failed, falling back to legacy: {e}")
            workflow = self.build_video_workflow(
                prompt=prompt,
                negative_prompt=negative_prompt,
                checkpoint=checkpoint,
                motion_model=motion_model,
                width=width or 512,
                height=height or 512,
                frames=frames or 16,
                fps=fps or 8,
                steps=steps or 20,
                cfg=cfg or 7.0,
                seed=seed,
                motion_scale=motion_scale or 1.0,
            )
            return workflow, _safe_get_nested(workflow, "7", "inputs", "seed", default=seed)

    @staticmethod
    def _extract_history_videos(history: dict[str, Any]) -> list[dict[str, Any]]:
        outputs = history.get("outputs", {})
        if not isinstance(outputs, dict):
            return []
        videos: list[dict[str, Any]] = []
        for node_output in outputs.values():
            if not isinstance(node_output, dict):
                continue
            keys: tuple[str, ...] = (
                ("gifs", "videos", "images") if node_output.get("animated") else ("gifs", "videos")
            )
            for key in keys:
                video_list = node_output.get(key)
                if not isinstance(video_list, list):
                    continue
                for vid in video_list:
                    if isinstance(vid, dict):
                        videos.append(
                            {
                                "filename": vid.get("filename"),
                                "subfolder": vid.get("subfolder", ""),
                                "type": vid.get("type", "output"),
                            }
                        )
        return videos

    def generate_video(
        self,
        prompt: str,
        negative_prompt: str = "",
        preset: str = "standard",
        init_image: str | None = None,
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        checkpoint: str = "",
        motion_model: str = "",
        width: int | None = None,
        height: int | None = None,
        frames: int | None = None,
        fps: int | None = None,
        steps: int | None = None,
        cfg: float | None = None,
        seed: int = -1,
        motion_scale: float | None = None,
    ) -> dict[str, Any]:
        """High-level video generation using multi-model VideoWorkflowBuilder."""
        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.video_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "videos": [],
                "error": None,
                "seed": seed,
                "preset": preset,
            }
            logger.info(
                "Starting video generation", extra={"preset": preset, "prompt_length": len(prompt)}
            )
            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            workflow, used_seed = self._build_video_generation_workflow(
                prompt=prompt,
                negative_prompt=negative_prompt,
                preset=preset,
                init_image=init_image,
                checkpoint=checkpoint,
                motion_model=motion_model,
                width=width,
                height=height,
                frames=frames,
                fps=fps,
                steps=steps,
                cfg=cfg,
                seed=seed,
                motion_scale=motion_scale,
            )
            result["seed"] = used_seed

            prompt_id = self.queue_prompt(workflow)
            if not prompt_id:
                result["error"] = "Failed to queue prompt"
                return result
            result["prompt_id"] = prompt_id

            if not wait:
                result["success"] = True
                return result

            history = self.wait_for_completion(prompt_id, timeout=timeout, on_progress=on_progress)
            if not history:
                result["error"] = f"Generation timed out after {timeout}s"
                return result

            status = history.get("status", {})
            if status.get("status_str") == "error":
                error_msgs = status.get("messages", [["Unknown error"]])
                result["error"] = str(error_msgs[0] if error_msgs else "Unknown error")
                return result

            result["videos"] = self._extract_history_videos(history)
            result["success"] = len(result["videos"]) > 0
            if result["success"]:
                logger.info(
                    "Video generation complete", extra={"video_count": len(result["videos"])}
                )
            return result

    def _resolve_input_ref(self, source: Any, kind: str = "image") -> str:
        """
        Turn any reasonable input-source spelling into a server-side ref.

        Accepts the dict returned by ``upload_image()``/``upload_audio()``,
        raw bytes (uploaded now), a local file path (uploaded now), or a
        string that is already a server-side ref (passed through).
        """
        if isinstance(source, dict):
            ref = source.get("ref") or source.get("name")
            if isinstance(ref, str) and ref:
                return ref
            raise ValidationError(
                "Input dict has no usable 'ref'/'name'",
                suggestions=["Pass the dict returned by upload_image()/upload_audio()"],
            )
        if isinstance(source, (bytes, bytearray, memoryview)):
            uploaded = self.upload_audio(source) if kind == "audio" else self.upload_image(source)
            return str(uploaded["ref"])
        if isinstance(source, (str, Path)):
            path = Path(source)
            try:
                is_file = path.is_file()
            except OSError:
                is_file = False
            if is_file:
                uploaded = self.upload_audio(path) if kind == "audio" else self.upload_image(path)
                return str(uploaded["ref"])
            return str(source)
        raise InvalidParameterError(
            parameter=kind,
            value=type(source).__name__,
            reason="expected an upload dict, local path, raw bytes, or server-side ref",
        )

    def _execute_and_collect(
        self,
        workflow: dict,
        result: dict[str, Any],
        wait: bool,
        timeout: float,
        on_progress: Callable[[float, str], None] | None,
    ) -> dict | None:
        """
        Queue a workflow and (optionally) wait; fill prompt_id/error on
        ``result``. Returns the history entry when execution completed, else
        None (result explains why; for wait=False, success is already set).
        """
        prompt_id = self.queue_prompt(workflow)
        if not prompt_id:
            result["error"] = "Failed to queue prompt"
            return None
        result["prompt_id"] = prompt_id

        if not wait:
            result["success"] = True
            return None

        history = self.wait_for_completion(prompt_id, timeout=timeout, on_progress=on_progress)
        if not history:
            result["error"] = f"Generation timed out after {timeout}s"
            return None

        status = history.get("status", {})
        if status.get("status_str") == "error":
            error_msgs = status.get("messages", [["Unknown error"]])
            result["error"] = str(error_msgs[0] if error_msgs else "Unknown error")
            return None
        return history

    @staticmethod
    def _collect_output_files(history: dict, keys: tuple[str, ...]) -> list[dict[str, Any]]:
        """
        Pull file entries ({filename, subfolder, type}) out of a history
        entry's outputs for the given keys ("images", "audio", "3d", "files",
        "gifs", "videos" -- each save-node family reports under its own key).
        """
        files: list[dict[str, Any]] = []
        outputs = history.get("outputs", {})
        if not isinstance(outputs, dict):
            return files
        for node_output in outputs.values():
            if not isinstance(node_output, dict):
                continue
            for key in keys:
                entries = node_output.get(key)
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if isinstance(entry, dict) and entry.get("filename"):
                        files.append(
                            {
                                "filename": entry.get("filename"),
                                "subfolder": entry.get("subfolder", ""),
                                "type": entry.get("type", "output"),
                            }
                        )
        return files

    @staticmethod
    def _collect_output_text(history: dict) -> list[str]:
        """
        Pull inline text results out of a history entry.

        SaveText reports the raw text under the "text" key (as a tuple)
        alongside the saved file, so most inference results need no second
        round-trip.
        """
        texts: list[str] = []
        outputs = history.get("outputs", {})
        if not isinstance(outputs, dict):
            return texts
        for node_output in outputs.values():
            if isinstance(node_output, dict):
                inline = node_output.get("text")
                if isinstance(inline, (list, tuple)):
                    texts.extend(t for t in inline if isinstance(t, str))
        return texts

    # =========================================================================
    # 3D GENERATION (v3.1.0)
    # =========================================================================

    def generate_3d(
        self,
        image: Any,
        preset: str = "standard",
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        **overrides: Any,
    ) -> dict[str, Any]:
        """
        High-level image-to-3D generation (Hunyuan3D-2, all core nodes).

        Args:
            image: The subject image -- a local path, raw bytes, an
                ``upload_image()`` result dict, or a server-side ref.
            preset: 3D preset (standard, draft, detail).
            wait: Whether to wait for completion.
            timeout: Generation timeout (defaults to the video timeout --
                mesh decode is slow).
            on_progress: Optional callback(progress, status).
            **overrides: Any ThreeDSettings field (steps, cfg, seed,
                octree_resolution, ...).

        Returns:
            Dict with success, prompt_id, meshes (GLB file entries for
            ``get_file()``), error, seed, preset.
        """
        from .three_d import build_3d_workflow

        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.video_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "meshes": [],
                "error": None,
                "seed": overrides.get("seed", -1),
                "preset": preset,
            }

            logger.info("Starting 3D generation", extra={"preset": preset})

            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            try:
                image_ref = self._resolve_input_ref(image, kind="image")
                workflow = build_3d_workflow(image_ref, preset=preset, **overrides)
            except (ValueError, ValidationError) as e:
                result["error"] = str(e)
                return result

            result["seed"] = _extract_workflow_seed(workflow, default=result["seed"])

            history = self._execute_and_collect(workflow, result, wait, timeout, on_progress)
            if history is None:
                return result

            # SaveGLB registers under the "3d" outputs key.
            result["meshes"] = self._collect_output_files(history, ("3d",))
            result["success"] = len(result["meshes"]) > 0

            if result["success"]:
                logger.info("3D generation complete", extra={"mesh_count": len(result["meshes"])})
            else:
                logger.warning("3D generation produced no meshes")

            return result

    # =========================================================================
    # AUDIO GENERATION (v3.1.0)
    # =========================================================================

    def generate_audio(
        self,
        tags: str,
        lyrics: str = "",
        negative_tags: str = "",
        preset: str = "music",
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        **overrides: Any,
    ) -> dict[str, Any]:
        """
        High-level text-to-music generation (ACE-Step 1.5, all core nodes).

        Args:
            tags: Style/genre tags -- the main prompt.
            lyrics: Optional lyrics; empty for instrumental.
            negative_tags: Tags to steer away from.
            preset: Audio preset (music, music_long, jingle, music_mp3, draft).
            **overrides: Any AudioSettings field (seconds, bpm, keyscale,
                format, quality, seed, ...).

        Returns:
            Dict with success, prompt_id, audios (file entries for
            ``get_file()``), error, seed, preset.
        """
        from .audio import build_audio_workflow

        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.video_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "audios": [],
                "error": None,
                "seed": overrides.get("seed", -1),
                "preset": preset,
            }

            logger.info("Starting audio generation", extra={"preset": preset})

            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            try:
                workflow = build_audio_workflow(
                    tags, lyrics=lyrics, negative_tags=negative_tags, preset=preset, **overrides
                )
            except (ValueError, ValidationError) as e:
                result["error"] = str(e)
                return result

            result["seed"] = _extract_workflow_seed(workflow, default=result["seed"])

            history = self._execute_and_collect(workflow, result, wait, timeout, on_progress)
            if history is None:
                return result

            # SaveAudioAdvanced registers under the "audio" outputs key.
            result["audios"] = self._collect_output_files(history, ("audio",))
            result["success"] = len(result["audios"]) > 0

            if result["success"]:
                logger.info(
                    "Audio generation complete", extra={"audio_count": len(result["audios"])}
                )
            else:
                logger.warning("Audio generation produced no files")

            return result

    def separate_audio(
        self,
        audio: Any,
        stems: tuple[str, ...] | list[str] | None = None,
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Split audio into stems (bass, drums, other, vocals).

        Requires the ``audio-separation-nodes-comfyui`` pack (declared in
        NODE_PACKS; ``check_workflow_dependencies`` names it when missing).

        Args:
            audio: Source audio -- local path, raw bytes, upload dict, or
                server-side ref.
            stems: Which stems to save (default: all four).

        Returns:
            Dict with success, prompt_id, audios (each entry carries a
            "stem" label recovered from its filename), error.
        """
        from .audio import SEPARATION_STEMS, build_audio_separation_workflow

        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.video_timeout
        stems = tuple(stems) if stems else SEPARATION_STEMS

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "audios": [],
                "error": None,
                "stems": list(stems),
            }

            logger.info("Starting audio separation", extra={"stems": list(stems)})

            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            try:
                audio_ref = self._resolve_input_ref(audio, kind="audio")
                workflow = build_audio_separation_workflow(audio_ref, stems=stems, **kwargs)
            except (ValueError, ValidationError) as e:
                result["error"] = str(e)
                return result

            history = self._execute_and_collect(workflow, result, wait, timeout, on_progress)
            if history is None:
                return result

            audios = self._collect_output_files(history, ("audio",))
            for entry in audios:
                name = entry.get("filename") or ""
                entry["stem"] = next((s for s in stems if f"_{s}" in name), None)
            result["audios"] = audios
            result["success"] = len(audios) > 0

            if result["success"]:
                logger.info("Audio separation complete", extra={"stem_count": len(audios)})

            return result

    # =========================================================================
    # INFERENCE (v3.1.0)
    # =========================================================================

    def run_inference(
        self,
        image: Any,
        task: str = "caption",
        text_input: str = "",
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        **overrides: Any,
    ) -> dict[str, Any]:
        """
        Non-generative inference: caption, tag, detect, segment, OCR.

        Requires the ``comfyui-florence2`` pack (plus
        ``comfyui-segment-anything-2`` for detect); both are declared in
        NODE_PACKS so ``check_workflow_dependencies`` names what's missing.

        Args:
            image: Input image -- local path, raw bytes, upload dict, or ref.
            task: caption | detailed_caption | more_detailed_caption | tag |
                detect | segment | ocr.
            text_input: Required for detect/segment: what to find.
            **overrides: Any InferenceSettings field (model, precision, ...).

        Returns:
            Dict with success, prompt_id, task, text (first inline result --
            the caption/tags/coordinates, no second round-trip needed),
            texts, files (saved text files), images (segment masks as PNGs),
            error.
        """
        from .inference import build_inference_workflow

        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.generation_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "task": task,
                "text": None,
                "texts": [],
                "files": [],
                "images": [],
                "error": None,
            }

            logger.info("Starting inference", extra={"task": task})

            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            try:
                image_ref = self._resolve_input_ref(image, kind="image")
                workflow = build_inference_workflow(
                    image_ref, task=task, text_input=text_input, **overrides
                )
            except (ValueError, ValidationError) as e:
                result["error"] = str(e)
                return result

            history = self._execute_and_collect(workflow, result, wait, timeout, on_progress)
            if history is None:
                return result

            result["texts"] = self._collect_output_text(history)
            result["text"] = result["texts"][0] if result["texts"] else None
            # SaveText also registers its written file under "files";
            # segment masks land under "images".
            result["files"] = self._collect_output_files(history, ("files",))
            result["images"] = self._collect_output_files(history, ("images",))
            result["success"] = bool(result["texts"] or result["files"] or result["images"])

            if result["success"]:
                logger.info("Inference complete", extra={"task": task})
            else:
                logger.warning("Inference produced no output", extra={"task": task})

            return result

    # =========================================================================
    # IMAGE EDIT (v3.1.0)
    # =========================================================================

    def edit_image(
        self,
        prompt: str,
        images: Any | list[Any],
        negative: str = "",
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Instruction-based image editing (Qwen-Image-Edit-2511).

        Args:
            prompt: The edit instruction.
            images: 1-3 reference images (local paths, bytes, upload dicts,
                or server-side refs; a single value is fine).
            negative: Negative prompt.
            **kwargs: Any build_qwen_edit_workflow parameter (unet, width,
                height, steps, cfg, shift, seed).

        Returns:
            Dict with success, prompt_id, images (file entries), error, seed.
        """
        from .workflows import build_qwen_edit_workflow

        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.generation_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "images": [],
                "error": None,
                "seed": kwargs.get("seed", -1),
            }

            logger.info("Starting image edit")

            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            sources = images if isinstance(images, (list, tuple)) else [images]
            try:
                refs = [self._resolve_input_ref(src, kind="image") for src in sources]
                workflow = build_qwen_edit_workflow(prompt, refs, negative=negative, **kwargs)
            except (ValueError, ValidationError) as e:
                result["error"] = str(e)
                return result

            result["seed"] = _extract_workflow_seed(workflow, default=result["seed"])

            history = self._execute_and_collect(workflow, result, wait, timeout, on_progress)
            if history is None:
                return result

            result["images"] = self._collect_output_files(history, ("images",))
            result["success"] = len(result["images"]) > 0

            if result["success"]:
                logger.info("Image edit complete", extra={"image_count": len(result["images"])})

            return result

    # =========================================================================
    # PROVENANCE RE-RUN (v3.1.0, metadata profile)
    # =========================================================================

    def rerun_from_png(
        self,
        source: str | Path | bytes | bytearray | memoryview,
        wait: bool = True,
        timeout: float | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        extra_pnginfo: dict | None = None,
    ) -> dict[str, Any]:
        """
        Re-run the exact graph embedded in a ComfyUI output PNG.

        The API-format graph is recoverable from any (metadata-enabled)
        output PNG independently of the GUI: this reads the ``prompt`` text
        chunk and re-POSTs it verbatim. Referenced input files (LoadImage
        refs etc.) must still exist on the server.

        Args:
            source: PNG path or bytes.
            extra_pnginfo: Optional custom provenance for the re-run's own
                outputs (see :meth:`queue_prompt`).

        Returns:
            Dict with success, prompt_id, seed, and every output family:
            images, videos, audios, meshes, files, texts, error.
        """
        from .metadata import extract_prompt_graph

        request_id = str(uuid.uuid4())[:8]
        timeout = timeout or settings.generation.video_timeout

        with LogContext(request_id):
            result: dict[str, Any] = {
                "success": False,
                "prompt_id": None,
                "images": [],
                "videos": [],
                "audios": [],
                "meshes": [],
                "files": [],
                "texts": [],
                "error": None,
                "seed": -1,
            }

            try:
                workflow = extract_prompt_graph(source)
            except ValidationError as e:
                result["error"] = str(e)
                return result

            logger.info("Re-running graph from PNG provenance", extra={"nodes": len(workflow)})

            try:
                self.ensure_online()
            except ComfyUIOfflineError as e:
                result["error"] = str(e)
                return result

            result["seed"] = _extract_workflow_seed(workflow, default=-1)

            prompt_id = self.queue_prompt(workflow, extra_pnginfo=extra_pnginfo)
            if not prompt_id:
                result["error"] = "Failed to queue prompt"
                return result
            result["prompt_id"] = prompt_id

            if not wait:
                result["success"] = True
                return result

            history = self.wait_for_completion(prompt_id, timeout=timeout, on_progress=on_progress)
            if not history:
                result["error"] = f"Generation timed out after {timeout}s"
                return result

            status = history.get("status", {})
            if status.get("status_str") == "error":
                error_msgs = status.get("messages", [["Unknown error"]])
                result["error"] = str(error_msgs[0] if error_msgs else "Unknown error")
                return result

            result["images"] = self._collect_output_files(history, ("images",))
            result["videos"] = self._collect_output_files(history, ("gifs", "videos"))
            result["audios"] = self._collect_output_files(history, ("audio",))
            result["meshes"] = self._collect_output_files(history, ("3d",))
            result["files"] = self._collect_output_files(history, ("files",))
            result["texts"] = self._collect_output_text(history)
            result["success"] = any(
                result[key] for key in ("images", "videos", "audios", "meshes", "files", "texts")
            )
            return result
