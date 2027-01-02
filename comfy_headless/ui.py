"""
Comfy Headless - Gradio UI
Headless ComfyUI interface for image and video generation

Features:
- Template-based workflow compilation
- Multi-model video generation support
- 2026 Design Best Practices (Warm Neutral + Emerald themes)
"""

from __future__ import annotations

import random
import tempfile
import time

import gradio as gr

from .client import ComfyClient
from .config import settings
from .help_system import get_help_for_error
from .ui_controls import block_options, launch_options, serve
from .ui_controls import status as live_status  # noqa: F401
from .video import VIDEO_PRESETS
from .workflows import GENERATION_PRESETS

# Initialize client
client = ComfyClient()

# ============================================================================
# PROMPT STUDIO - LLM Enhancement
# ============================================================================

STYLE_MODIFIERS = {
    "Photorealistic": "photorealistic, ultra detailed, sharp focus, professional photography, 8K UHD",
    "Artistic": "artistic, painterly, expressive brushstrokes, fine art, masterpiece",
    "Anime": "anime style, cel shaded, vibrant colors, clean lines, Studio Ghibli inspired",
    "Fantasy": "fantasy art, magical, ethereal lighting, detailed illustration, concept art",
    "Sci-Fi": "sci-fi, futuristic, sleek design, technological, cyberpunk aesthetic",
    "Abstract": "abstract art, geometric shapes, bold colors, modern art, contemporary",
}

ENHANCEMENT_PROMPTS = {
    "Fast": """Enhance this image prompt by adding 2-3 quality tags. Keep it concise.
Original: {prompt}
Style: {style}
Enhanced prompt (just the prompt, no explanation):""",
    "Standard": """You are a Stable Diffusion prompt expert. Enhance this prompt with:
- Specific artistic details (lighting, atmosphere, composition)
- Technical quality tags (detailed, sharp focus, professional)
- Style-appropriate modifiers

Original: {prompt}
Style: {style}

Return ONLY the enhanced prompt, nothing else:""",
    "Cinematic": """You are a master cinematographer and Stable Diffusion expert. Transform this prompt into a cinematic masterpiece with:
- Dramatic lighting and atmosphere
- Professional composition (rule of thirds, leading lines)
- Film-quality descriptors (cinematic, award-winning, 8K)
- Mood and emotion enhancers

Original: {prompt}
Style: {style}

Return ONLY the enhanced prompt as a single paragraph:""",
}


def enhance_prompt_with_ollama(prompt: str, mode: str, style: str) -> tuple[str, str]:
    """
    Enhance a prompt using Ollama LLM.

    Returns: (enhanced_prompt, status_message)
    """
    import httpx

    if not prompt.strip():
        return "", "Please enter a prompt first"

    style_modifier = STYLE_MODIFIERS.get(style, "")
    system_prompt = ENHANCEMENT_PROMPTS.get(mode, ENHANCEMENT_PROMPTS["Standard"])

    try:
        # Call Ollama API
        response = httpx.post(
            "http://localhost:11434/api/generate",
            json={
                "model": "llama3.2",  # or qwen2.5, mistral, etc.
                "prompt": system_prompt.format(prompt=prompt, style=style_modifier),
                "stream": False,
            },
            timeout=60.0,
        )

        if response.status_code == 200:
            result = response.json()
            enhanced = result.get("response", "").strip()
            # Clean up any quotes or extra formatting
            enhanced = enhanced.strip("\"'")
            return enhanced, f"Enhanced with {mode} mode"
        else:
            return prompt, f"Ollama error: {response.status_code}"

    except httpx.ConnectError:
        return prompt, "Ollama not running - using original prompt"
    except Exception as e:
        return prompt, f"Error: {str(e)[:50]}"


# Cache for online status during UI construction to avoid repeated slow checks
# This is reset after create_ui() completes
_cached_online_status: bool | None = None


def _is_online_cached() -> bool:
    """
    Check if ComfyUI is online with caching for UI construction.

    During create_ui(), multiple components need to check online status.
    Without caching, each check takes up to 2 seconds when offline,
    causing the UI to hang for 18+ seconds total.
    """
    global _cached_online_status
    if _cached_online_status is not None:
        return _cached_online_status
    return client.is_online()


def format_error_with_suggestions(error_msg: str, error_code: str | None = None) -> str:
    """
    Format an error message with helpful suggestions.

    Args:
        error_msg: The base error message
        error_code: Optional error code like 'COMFYUI_OFFLINE' for help lookup

    Returns:
        Formatted error string with suggestions
    """
    suggestions = []

    # Try to get suggestions from help system
    if error_code:
        help_text = get_help_for_error(error_code)
        suggestions = [
            line.strip("- ") for line in help_text.split("\n") if line.strip().startswith("-")
        ][:3]

    # Build message
    if suggestions:
        tips = "\n".join(f"• {s}" for s in suggestions[:3])  # Max 3 suggestions
        return f"**Error**: {error_msg}\n\n**Try:**\n{tips}"

    return f"**Error**: {error_msg}"


# ============================================================================
# CONSTANTS
# ============================================================================

# Map friendly names to workflow presets
PRESETS = {
    "Draft (Fast)": "draft",
    "Fast (768px)": "fast",
    "Quality (1024px)": "quality",
    "HD (High Detail)": "hd",
    "Portrait": "portrait",
    "Landscape": "landscape",
    "Cinematic (Wide)": "cinematic",
    "Square": "square",
}

# Video preset friendly names
VIDEO_PRESET_NAMES = {
    "Quick (Lightning)": "quick",
    "Standard": "standard",
    "Quality": "quality",
    "Cinematic": "cinematic",
    "Portrait": "portrait",
    "Action (Dynamic)": "action",
    "SVD Short": "svd_short",
    "SVD Long": "svd_long",
    "CogVideoX": "cogvideo",
    "Hunyuan": "hunyuan",
    "Hunyuan Fast": "hunyuan_fast",
}

DEFAULT_NEGATIVE = "ugly, blurry, low quality, distorted, deformed, disfigured, bad anatomy, watermark, signature, text"

EXAMPLE_PROMPTS = [
    "A mystical forest with glowing mushrooms and fairy lights, fantasy art",
    "Portrait of an elegant woman with flowing hair, art nouveau style",
    "A steampunk city at sunset with airships in the sky",
    "Cyberpunk street scene with neon signs and rain reflections",
    "A cozy cabin in snowy mountains, warm light from windows",
    "Abstract fluid art with vibrant colors, macro photography",
]

# ============================================================================
# STATUS FUNCTIONS
# ============================================================================


def get_status() -> str:
    """Get ComfyUI connection status"""
    if not _is_online_cached():
        return "🔴 **Offline** - ComfyUI not running"

    stats = client.get_system_stats()
    if stats:
        devices = stats.get("devices", [])
        if devices:
            gpu = devices[0]
            vram_used = gpu.get("vram_total", 0) - gpu.get("vram_free", 0)
            vram_total = gpu.get("vram_total", 0)
            vram_pct = (vram_used / vram_total * 100) if vram_total > 0 else 0
            vram_used_gb = vram_used / (1024**3)
            vram_total_gb = vram_total / (1024**3)
            return f"🟢 **Online** | GPU: {gpu.get('name', 'Unknown')} | VRAM: {vram_used_gb:.1f}/{vram_total_gb:.1f} GB ({vram_pct:.0f}%)"

    return "🟢 **Online**"


def get_queue_status() -> str:
    """Get current queue status"""
    if not _is_online_cached():
        return "Offline"

    queue = client.get_queue()
    running = len(queue.get("queue_running", []))
    pending = len(queue.get("queue_pending", []))
    return f"Running: {running} | Pending: {pending}"


def _get_detailed_queue_status() -> str:
    """Get detailed queue status with formatting."""
    if not _is_online_cached():
        return "🔴 **ComfyUI Offline** - Start ComfyUI to see queue status"

    queue = client.get_queue()
    running = len(queue.get("queue_running", []))
    pending = len(queue.get("queue_pending", []))

    if running == 0 and pending == 0:
        return "🟢 **Queue Empty** - Ready for new jobs"
    elif running > 0:
        return f"🟡 **Processing** - {running} running, {pending} pending"
    else:
        return f"🔵 **Queued** - {pending} jobs waiting"


def _get_current_job_info() -> str:
    """Get info about the currently running job."""
    if not _is_online_cached():
        return "*ComfyUI offline*"

    queue = client.get_queue()
    running = queue.get("queue_running", [])

    if not running:
        return "*No job currently running*"

    # Get the first running job
    job = running[0]
    prompt_id = job[1] if len(job) > 1 else "unknown"

    return f"""**Currently Processing:**
- Job ID: `{prompt_id[:16]}...`
- Status: Running
"""


def refresh_models() -> list[str]:
    """Get available checkpoints. Returns (choices, interactive) for Gradio."""
    if not _is_online_cached():
        return ["ComfyUI offline - start to load models"]
    return client.get_checkpoints() or ["(No models found)"]


def get_models_update() -> dict:
    """Get models with interactive state for dropdown update."""
    if not _is_online_cached():
        return gr.update(choices=["ComfyUI offline"], value=None, interactive=False)
    models = client.get_checkpoints() or ["(No models found)"]
    return gr.update(choices=models, value=models[0] if models else None, interactive=True)


def refresh_samplers() -> list[str]:
    """Get available samplers"""
    if not _is_online_cached():
        return ["euler", "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_sde"]
    return client.get_samplers() or ["euler", "euler_ancestral"]


def refresh_schedulers() -> list[str]:
    """Get available schedulers"""
    if not _is_online_cached():
        return ["normal", "karras", "exponential", "sgm_uniform"]
    return client.get_schedulers() or ["normal", "karras"]


# Sampler/Scheduler info for the Models tab
SAMPLER_INFO = {
    "euler": ("Fast", "Good"),
    "euler_ancestral": ("Fast", "Creative"),
    "dpmpp_2m": ("Medium", "Excellent"),
    "dpmpp_2m_sde": ("Medium", "Excellent"),
    "dpmpp_sde": ("Slow", "Excellent"),
    "ddim": ("Fast", "Good"),
    "uni_pc": ("Fast", "Good"),
    "lcm": ("Very Fast", "Good"),
}

SCHEDULER_INFO = {
    "normal": "General use",
    "karras": "Detailed images",
    "exponential": "Smooth transitions",
    "sgm_uniform": "SDv2 models",
    "simple": "Basic",
    "ddim_uniform": "DDIM sampler",
}


def _get_samplers_with_info() -> list:
    """Get samplers with speed/quality info."""
    samplers = refresh_samplers()
    result = []
    for s in samplers:
        info = SAMPLER_INFO.get(s, ("Medium", "Good"))
        result.append([s, info[0], info[1]])
    return result


def _get_schedulers_with_info() -> list:
    """Get schedulers with usage info."""
    schedulers = refresh_schedulers()
    result = []
    for s in schedulers:
        info = SCHEDULER_INFO.get(s, "General")
        result.append([s, info])
    return result


# Common custom node packs and their prefixes
CUSTOM_NODE_SOURCES = {
    # AnimateDiff
    "ADE_": ("ComfyUI-AnimateDiff-Evolved", "Kosinkadink/ComfyUI-AnimateDiff-Evolved"),
    "AnimateDiff": ("ComfyUI-AnimateDiff-Evolved", "Kosinkadink/ComfyUI-AnimateDiff-Evolved"),
    # Impact Pack
    "Impact": ("ComfyUI Impact Pack", "ltdrdata/ComfyUI-Impact-Pack"),
    "SAM": ("ComfyUI Impact Pack", "ltdrdata/ComfyUI-Impact-Pack"),
    "SEGS": ("ComfyUI Impact Pack", "ltdrdata/ComfyUI-Impact-Pack"),
    "Detector": ("ComfyUI Impact Pack", "ltdrdata/ComfyUI-Impact-Pack"),
    # ControlNet
    "ControlNet": ("ComfyUI ControlNet Aux", "Fannovel16/comfyui_controlnet_aux"),
    "Aux": ("ComfyUI ControlNet Aux", "Fannovel16/comfyui_controlnet_aux"),
    # IPAdapter
    "IPAdapter": ("ComfyUI IPAdapter Plus", "cubiq/ComfyUI_IPAdapter_plus"),
    # Video
    "VHS_": ("ComfyUI-VideoHelperSuite", "Kosinkadink/ComfyUI-VideoHelperSuite"),
    "Video": ("ComfyUI-VideoHelperSuite", "Kosinkadink/ComfyUI-VideoHelperSuite"),
    # Flux
    "Flux": ("x-flux-comfyui", "XLabs-AI/x-flux-comfyui"),
    # CogVideo
    "CogVideo": ("ComfyUI-CogVideoXWrapper", "kijai/ComfyUI-CogVideoXWrapper"),
    # Hunyuan
    "Hunyuan": ("ComfyUI-HunyuanVideoWrapper", "kijai/ComfyUI-HunyuanVideoWrapper"),
    # LTX Video
    "LTX": ("ComfyUI-LTXVideo", "Lightricks/ComfyUI-LTXVideo"),
    # WAN
    "WAN": ("ComfyUI-WAN", "Wan-Video/ComfyUI-WAN"),
    # Efficiency nodes
    "Efficient": ("efficiency-nodes-comfyui", "jags111/efficiency-nodes-comfyui"),
    # WAS Suite
    "WAS": ("was-node-suite-comfyui", "WASasquatch/was-node-suite-comfyui"),
    # ComfyUI Essentials
    "Essentials": ("ComfyUI_essentials", "cubiq/ComfyUI_essentials"),
    # Frame Interpolation
    "FILM": ("ComfyUI-Frame-Interpolation", "Fannovel16/ComfyUI-Frame-Interpolation"),
    "RIFE": ("ComfyUI-Frame-Interpolation", "Fannovel16/ComfyUI-Frame-Interpolation"),
}


def _get_node_source_hint(node_type: str) -> str:
    """Get a hint about where a custom node might come from."""
    for prefix, (pack_name, _repo) in CUSTOM_NODE_SOURCES.items():
        if prefix in node_type:
            return f"→ likely from **{pack_name}**"

    # Generic hint for unknown nodes
    if "_" in node_type:
        # Might be from a custom pack
        prefix = node_type.split("_")[0]
        return f"→ search for '{prefix}' in ComfyUI Manager"

    return "→ search in ComfyUI Manager"


def refresh_motion_models() -> list[str]:
    """Get available motion models for AnimateDiff"""
    if not _is_online_cached():
        return ["ComfyUI offline - start to load models"]
    models = client.get_motion_models()
    return models if models else ["v3_sd15_mm.ckpt", "mm_sd_v15_v2.ckpt"]


def get_motion_models_update() -> dict:
    """Get motion models with interactive state for dropdown update."""
    if not _is_online_cached():
        return gr.update(choices=["ComfyUI offline"], value=None, interactive=False)
    models = client.get_motion_models() or ["v3_sd15_mm.ckpt", "mm_sd_v15_v2.ckpt"]
    return gr.update(choices=models, value=models[0] if models else None, interactive=True)


# ============================================================================
# GENERATION FUNCTIONS
# ============================================================================


def apply_preset(preset_name: str) -> tuple[int, int, int]:
    """Apply a preset's settings"""
    # Map friendly name to preset key
    preset_key = PRESETS.get(preset_name, "quality")
    preset = GENERATION_PRESETS.get(preset_key, GENERATION_PRESETS["quality"])
    return (
        int(preset.get("width", 1024)),
        int(preset.get("height", 1024)),
        int(preset.get("steps", 25)),
    )


def apply_video_preset(preset_name: str) -> tuple[int, int, int, int, int]:
    """Apply a video preset's settings"""
    # Map friendly name to preset key
    preset_key = VIDEO_PRESET_NAMES.get(preset_name, "standard")
    preset = VIDEO_PRESETS.get(preset_key)
    if preset:
        return (
            preset.width,
            preset.height,
            preset.frames,
            preset.fps,
            preset.steps,
        )
    # Default fallback
    return 512, 512, 16, 8, 20


def random_prompt() -> str:
    """Get a random example prompt"""
    return random.choice(EXAMPLE_PROMPTS)


def generate_image(
    prompt: str,
    negative_prompt: str,
    checkpoint: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    sampler: str,
    scheduler: str,
    seed: int,
    progress: gr.Progress = gr.Progress(),
) -> tuple:
    """Generate an image and return it with metadata"""

    if not prompt.strip():
        return None, format_error_with_suggestions("Please enter a prompt", "INVALID_PROMPT")

    if not client.is_online():
        return None, format_error_with_suggestions("ComfyUI is not running", "COMFYUI_OFFLINE")

    # Use random seed if -1
    actual_seed = seed if seed != -1 else random.randint(0, 2**32 - 1)

    progress(0.1, desc="Building workflow...")

    # Build and queue workflow
    workflow = client.build_txt2img_workflow(
        prompt=prompt,
        negative_prompt=negative_prompt or DEFAULT_NEGATIVE,
        checkpoint=checkpoint if checkpoint and checkpoint != "(ComfyUI offline)" else "",
        width=int(width),
        height=int(height),
        steps=int(steps),
        cfg=float(cfg),
        sampler=sampler,
        scheduler=scheduler,
        seed=actual_seed,
    )

    progress(0.2, desc="Queuing prompt...")
    prompt_id = client.queue_prompt(workflow)

    if not prompt_id:
        return None, format_error_with_suggestions("Failed to queue prompt", "QUEUE_ERROR")

    # Poll for completion
    progress(0.3, desc="Generating...")
    start_time = time.time()
    timeout = 300

    while time.time() - start_time < timeout:
        history = client.get_history(prompt_id)

        if prompt_id in history:
            entry = history[prompt_id]
            status = entry.get("status", {})

            if status.get("status_str") == "error":
                error_msg = status.get("messages", [["Unknown error"]])[0]
                return None, format_error_with_suggestions(
                    f"Generation failed: {error_msg}", "GENERATION_FAILED"
                )

            if status.get("completed", False):
                # Extract images
                outputs = entry.get("outputs", {})
                for _node_id, node_output in outputs.items():
                    if "images" in node_output:
                        for img in node_output["images"]:
                            filename = img.get("filename")
                            subfolder = img.get("subfolder", "")

                            progress(0.9, desc="Downloading image...")
                            image_bytes = client.get_image(filename, subfolder)

                            if image_bytes:
                                # Save to temp file for Gradio
                                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                                    f.write(image_bytes)
                                    temp_path = f.name

                                elapsed = time.time() - start_time
                                metadata = f"""**Generation Complete** ({elapsed:.1f}s)
- Seed: `{actual_seed}`
- Model: `{checkpoint}`
- Size: {width}x{height}
- Steps: {steps} | CFG: {cfg}
- Sampler: {sampler} ({scheduler})"""

                                progress(1.0, desc="Done!")
                                return temp_path, metadata

                return None, format_error_with_suggestions("No images in output", "NO_OUTPUT")

        # Update progress based on elapsed time (estimate)
        elapsed = time.time() - start_time
        est_progress = min(0.3 + (elapsed / 60) * 0.6, 0.85)
        progress(est_progress, desc=f"Generating... ({elapsed:.0f}s)")
        time.sleep(0.5)

    return None, format_error_with_suggestions("Generation timed out", "GENERATION_TIMEOUT")


def cancel_generation() -> str:
    """Cancel current generation"""
    if client.cancel_current():
        return "Cancelled current job"
    return "Failed to cancel (nothing running?)"


def generate_video(
    prompt: str,
    negative_prompt: str,
    checkpoint: str,
    motion_model: str,
    width: int,
    height: int,
    frames: int,
    fps: int,
    steps: int,
    cfg: float,
    motion_scale: float,
    seed: int,
    progress: gr.Progress = gr.Progress(),
) -> tuple:
    """Generate a video and return it with metadata"""

    if not prompt.strip():
        return None, format_error_with_suggestions("Please enter a prompt", "INVALID_PROMPT")

    if not client.is_online():
        return None, format_error_with_suggestions("ComfyUI is not running", "COMFYUI_OFFLINE")

    # Use random seed if -1
    actual_seed = seed if seed != -1 else random.randint(0, 2**32 - 1)

    progress(0.1, desc="Building video workflow...")

    # Build and queue workflow
    workflow = client.build_video_workflow(
        prompt=prompt,
        negative_prompt=negative_prompt or DEFAULT_NEGATIVE,
        checkpoint=checkpoint if checkpoint and checkpoint != "(ComfyUI offline)" else "",
        motion_model=motion_model if motion_model and motion_model != "(ComfyUI offline)" else "",
        width=int(width),
        height=int(height),
        frames=int(frames),
        fps=int(fps),
        steps=int(steps),
        cfg=float(cfg),
        seed=actual_seed,
        motion_scale=float(motion_scale),
    )

    progress(0.2, desc="Queuing prompt...")
    prompt_id = client.queue_prompt(workflow)

    if not prompt_id:
        return None, format_error_with_suggestions("Failed to queue prompt", "QUEUE_ERROR")

    # Poll for completion
    progress(0.3, desc="Generating video...")
    start_time = time.time()
    timeout = 600  # 10 minutes for video

    while time.time() - start_time < timeout:
        history = client.get_history(prompt_id)

        if prompt_id in history:
            entry = history[prompt_id]
            status = entry.get("status", {})

            if status.get("status_str") == "error":
                error_msg = status.get("messages", [["Unknown error"]])[0]
                return None, format_error_with_suggestions(
                    f"Generation failed: {error_msg}", "GENERATION_FAILED"
                )

            if status.get("completed", False):
                # Extract videos (VHS_VideoCombine outputs to 'gifs' key)
                outputs = entry.get("outputs", {})
                for _node_id, node_output in outputs.items():
                    if "gifs" in node_output:
                        for vid in node_output["gifs"]:
                            filename = vid.get("filename")
                            subfolder = vid.get("subfolder", "")

                            progress(0.9, desc="Downloading video...")
                            video_bytes = client.get_video(filename, subfolder)

                            if video_bytes:
                                # Save to temp file for Gradio
                                suffix = ".mp4" if filename.endswith(".mp4") else ".webm"
                                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
                                    f.write(video_bytes)
                                    temp_path = f.name

                                elapsed = time.time() - start_time
                                metadata = f"""**Video Complete** ({elapsed:.1f}s)
- Seed: `{actual_seed}`
- Model: `{checkpoint}`
- Motion: `{motion_model}`
- Size: {width}x{height} @ {frames} frames
- Steps: {steps} | CFG: {cfg} | Motion: {motion_scale}x"""

                                progress(1.0, desc="Done!")
                                return temp_path, metadata

                return None, format_error_with_suggestions("No video in output", "NO_OUTPUT")

        # Update progress based on elapsed time
        elapsed = time.time() - start_time
        est_progress = min(0.3 + (elapsed / 120) * 0.6, 0.85)
        progress(est_progress, desc=f"Generating video... ({elapsed:.0f}s)")
        time.sleep(1.0)

    return None, format_error_with_suggestions("Video generation timed out", "GENERATION_TIMEOUT")


# ============================================================================
# HISTORY FUNCTIONS
# ============================================================================


def get_history_list() -> list[list[str]]:
    """Get generation history as table data"""
    if not _is_online_cached():
        return []

    history = client.get_history()
    rows = []

    for prompt_id, entry in list(history.items())[:20]:  # Last 20
        status = entry.get("status", {})
        outputs = entry.get("outputs", {})

        # Count images
        image_count = 0
        for node_output in outputs.values():
            if "images" in node_output:
                image_count += len(node_output["images"])

        status_str = (
            "✅"
            if status.get("completed")
            else "❌"
            if status.get("status_str") == "error"
            else "⏳"
        )

        rows.append(
            [
                prompt_id[:8] + "...",
                status_str,
                str(image_count),
            ]
        )

    return rows


# ============================================================================
# BUILD UI
# ============================================================================


def create_ui() -> gr.Blocks:
    """Create the Gradio interface with 2026 design best practices."""
    global _cached_online_status

    import datetime
    import sys

    from .ui_tabs_generate import (
        build_image_tab,
        build_prompt_studio_sidebar,
        build_video_tab,
    )
    from .ui_tabs_manage import (
        build_models_tab,
        build_queue_tab,
        build_settings_tab,
    )
    from .ui_tabs_workflows import build_workflows_tab

    # Cache online status once at start of UI construction
    # This prevents 9+ slow network checks (2 sec each) when ComfyUI is offline
    _cached_online_status = client.is_online()
    try:
        _ui_version = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        print(f"UI Version: {_ui_version}")
        ui_mod = sys.modules[__name__]

        with gr.Blocks(title=f"Comfy Headless v{_ui_version}", **block_options()) as app:
            gr.Markdown("# Comfy Headless")
            enhance_mode, style_category, enhance_btn, enhance_status = build_prompt_studio_sidebar(
                ui_mod
            )

            with gr.Tabs():
                build_image_tab(ui_mod, enhance_mode, style_category, enhance_btn, enhance_status)
                build_video_tab(ui_mod)
                build_queue_tab(ui_mod)
                build_workflows_tab(ui_mod)
                build_models_tab(ui_mod)
                build_settings_tab(ui_mod)
    finally:
        # Clear cache after UI construction - subsequent calls should check live status
        _cached_online_status = None
    interface: gr.Blocks = app
    return interface


# ============================================================================
# MAIN
# ============================================================================


def launch(port: int = 7861, share: bool = False) -> None:
    options = launch_options(settings.ui.host, share)
    serve(create_ui(), server_port=port, inbrowser=True, **options)


if __name__ == "__main__":
    import os

    launch(port=int(os.environ.get("GRADIO_SERVER_PORT", 7870)))
