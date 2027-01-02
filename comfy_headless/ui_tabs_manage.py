"""Gradio UI helpers and tab builders for Queue & History, Models, and Settings tabs."""

from __future__ import annotations

import time
from typing import Any

from .config import settings
from .help_system import format_help_list, get_help, list_topics


def get_pending_jobs(ui_mod: Any) -> list[list[str]]:
    """Get pending jobs as table data."""
    if not ui_mod._is_online_cached():
        return [["ComfyUI offline", "—", "—"]]
    queue = ui_mod.client.get_queue()
    pending = queue.get("queue_pending", [])
    if not pending:
        return [["(No pending jobs)", "—", "—"]]
    rows: list[list[str]] = []
    for i, job in enumerate(pending[:10]):
        prompt_id = job[1] if len(job) > 1 else "unknown"
        rows.append(
            [
                str(i + 1),
                prompt_id[:12] + "..." if len(prompt_id) > 12 else prompt_id,
                "Waiting",
            ]
        )
    return rows


def get_enhanced_history(ui_mod: Any) -> list[list[str]]:
    """Get enhanced history with more details."""
    if not ui_mod._is_online_cached():
        return [["ComfyUI offline", "—", "—", "—", "—"]]

    history = ui_mod.client.get_history()
    rows: list[list[str]] = []
    for prompt_id, entry in list(history.items())[:25]:
        status = entry.get("status", {})
        outputs = entry.get("outputs", {})
        image_count = sum(
            len(out["images"])
            for out in outputs.values()
            if isinstance(out, dict) and "images" in out
        )
        video_count = sum(
            len(out.get("gifs", [])) + len(out.get("videos", []))
            for out in outputs.values()
            if isinstance(out, dict) and ("gifs" in out or "videos" in out)
        )
        if status.get("completed"):
            status_str = "✅ Done"
        elif status.get("status_str") == "error":
            status_str = "❌ Error"
        else:
            status_str = "⏳ Running"

        parts: list[str] = []
        if image_count > 0:
            parts.append(f"🖼️ {image_count}")
        if video_count > 0:
            parts.append(f"🎬 {video_count}")
        output_str = " ".join(parts) if parts else "—"
        rows.append([prompt_id[:10] + "...", status_str, output_str, "View"])

    return rows if rows else [["(No history yet)", "—", "—", "—"]]


def on_history_select(ui_mod: Any, evt: Any, data: Any) -> str:
    """Handle history row selection."""
    if evt.index is not None and len(data) > evt.index[0]:
        full_id = data.iloc[evt.index[0], 0]
        history = ui_mod.client.get_history()
        prefix = str(full_id).replace("...", "")
        for prompt_id in history:
            if prompt_id.startswith(prefix):
                return str(prompt_id)
    return ""


def view_history_details(ui_mod: Any, job_id: str) -> tuple[str, Any]:
    """View details of a history job."""
    gr = ui_mod.gr
    if not job_id:
        return "*Select a job first*", gr.update(visible=False)

    history = ui_mod.client.get_history()
    entry = history.get(job_id)
    if not entry:
        return f"*Job '{job_id}' not found*", gr.update(visible=False)

    status = entry.get("status", {})
    outputs = entry.get("outputs", {})
    prompt = entry.get("prompt", {})
    status_label = (
        "Completed"
        if status.get("completed")
        else "Error"
        if status.get("status_str") == "error"
        else "Running"
    )
    details = f"**Job ID:** `{job_id}`\n\n**Status:** {status_label}\n"
    images = [
        img
        for node_output in outputs.values()
        if isinstance(node_output, dict) and "images" in node_output
        for img in node_output["images"]
    ]
    details += f"\n**Images Generated:** {len(images)}"

    for node_data in prompt.values():
        if isinstance(node_data, dict):
            inputs = node_data.get("inputs", {})
            if "text" in inputs and len(str(inputs["text"])) > 5:
                details += f"\n\n**Prompt:** {str(inputs['text'])[:200]}..."
                break

    if images:
        details += f"\n\n*Preview: {images[0].get('filename')}*"
    return details, gr.update(visible=False)


def build_queue_tab(ui_mod: Any) -> None:
    """Build the Queue & History tab and wire its handlers."""
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("Queue & History", id="history"):
        gr.Markdown("### 📋 Queue Manager")
        with gr.Row():
            with gr.Column(scale=3):
                queue_status_detailed = live_status(ui_mod._get_detailed_queue_status())
            with gr.Column(scale=1):
                refresh_queue_btn = gr.Button("🔄 Refresh", variant="secondary")

        with gr.Row():
            cancel_current_btn = gr.Button("⏹️ Cancel Current", variant="secondary", scale=1)
            clear_queue_btn = gr.Button("🗑️ Clear Queue", variant="secondary", scale=1)
        queue_action_status = live_status("")
        gr.Markdown("---")

        with gr.Accordion("🔄 Currently Running", open=True):
            current_job_info = live_status(ui_mod._get_current_job_info())
            gr.Markdown("")

        with gr.Accordion("⏳ Pending Jobs", open=False):
            pending_table = gr.Dataframe(
                headers=["#", "Job ID", "Status"],
                value=get_pending_jobs(ui_mod),
                label="Pending jobs",
                interactive=False,
            )

        gr.Markdown("---")
        gr.Markdown("### 📜 Generation History")
        gr.Markdown("*Recent generations from this session*")
        history_table = gr.Dataframe(
            headers=["Job ID", "Status", "Outputs", "Action"],
            value=get_enhanced_history(ui_mod),
            label="Job history",
            interactive=False,
            wrap=True,
        )
        with gr.Row():
            selected_history_id = gr.Textbox(
                label="Selected Job",
                placeholder="Enter a value or select a table row",
                interactive=True,
                scale=2,
            )
            view_history_btn = gr.Button("👁️ View Details", scale=1)

        with gr.Accordion("📋 Job Details", open=False):
            history_details = live_status("*Select a job to view details*")
            with gr.Row():
                history_preview = gr.Image(
                    label="Preview", type="filepath", height=256, visible=False
                )

        def refresh_all_queue() -> tuple[Any, ...]:
            return (
                ui_mod._get_detailed_queue_status(),
                ui_mod._get_current_job_info(),
                get_pending_jobs(ui_mod),
                get_enhanced_history(ui_mod),
                "",
            )

        def clear_queue_action() -> tuple[str, str]:
            ui_mod.client.clear_queue()
            return "✅ Queue cleared", ui_mod._get_detailed_queue_status()

        def cancel_current_action() -> tuple[str, str]:
            return ui_mod.cancel_generation(), ui_mod._get_current_job_info()

        def _on_select(evt: Any, data: Any) -> str:
            return on_history_select(ui_mod, evt, data)

        _on_select.__name__ = "on_history_select"
        if hasattr(gr, "SelectData"):
            _on_select.__annotations__["evt"] = gr.SelectData

        def _view_details(job_id: str) -> tuple[str, Any]:
            return view_history_details(ui_mod, job_id)

        refresh_queue_btn.click(
            refresh_all_queue,
            outputs=[
                queue_status_detailed,
                current_job_info,
                pending_table,
                history_table,
                queue_action_status,
            ],
        )
        clear_queue_btn.click(
            clear_queue_action, outputs=[queue_action_status, queue_status_detailed]
        )
        cancel_current_btn.click(
            cancel_current_action, outputs=[queue_action_status, current_job_info]
        )
        history_table.select(_on_select, inputs=[history_table], outputs=[selected_history_id])
        view_history_btn.click(
            _view_details, inputs=[selected_history_id], outputs=[history_details, history_preview]
        )


def detect_model_type(model_name: str) -> str:
    """Detect model architecture type from filename."""
    name_lower = model_name.lower()
    patterns = (
        (("xl", "sdxl"), "SDXL"),
        (("flux",), "Flux"),
        (("sd3",), "SD3"),
        (("pony",), "Pony"),
        (("1.5", "v1-5", "sd15"), "SD1.5"),
        (("2.1", "v2-1"), "SD2.1"),
        (("anime",), "Anime"),
        (("realistic", "real"), "Realistic"),
    )
    for tokens, label in patterns:
        if any(tok in name_lower for tok in tokens):
            return label
    return "Unknown"


def detect_lora_type(lora_name: str) -> str:
    """Detect LoRA category from filename."""
    name_lower = lora_name.lower()
    patterns = (
        (("style",), "Style"),
        (("character", "char"), "Character"),
        (("concept",), "Concept"),
        (("pose",), "Pose"),
        (("detail",), "Detail"),
        (("lcm",), "LCM"),
    )
    for tokens, label in patterns:
        if any(tok in name_lower for tok in tokens):
            return label
    return "General"


def detect_motion_version(model_name: str) -> str:
    """Detect motion model version from filename."""
    name_lower = model_name.lower()
    for token, label in (("v3", "v3 (Latest)"), ("v2", "v2"), ("v1", "v1"), ("sdxl", "SDXL")):
        if token in name_lower:
            return label
    return "Standard"


def get_checkpoints_data(ui_mod: Any) -> list[list[str]]:
    """Get checkpoints with metadata."""
    if not ui_mod._is_online_cached():
        return [["ComfyUI offline", "—", "—"]]
    models = ui_mod.client.get_checkpoints() or []
    if not models:
        return [["(No checkpoints found)", "—", "—"]]
    return [[m, detect_model_type(m), "—"] for m in models]


def get_loras_data(ui_mod: Any) -> list[list[str]]:
    """Get LoRAs with metadata."""
    if not ui_mod._is_online_cached():
        return [["ComfyUI offline", "—"]]
    loras = ui_mod.client.get_loras() or []
    if not loras:
        return [["(No LoRAs found)", "—"]]
    return [[lora, detect_lora_type(lora)] for lora in loras]


def get_motion_data(ui_mod: Any) -> list[list[str]]:
    """Get motion models with version metadata."""
    if not ui_mod._is_online_cached():
        return [["ComfyUI offline", "—"]]
    models = ui_mod.client.get_motion_models() or []
    if not models:
        return [["(No motion models found)", "—"]]
    return [[m, detect_motion_version(m)] for m in models]


def get_model_summary(ui_mod: Any) -> str:
    """Get summary of all installed models."""
    if not ui_mod._is_online_cached():
        return "**ComfyUI Offline** - Connect to see model counts"
    checkpoints = len(ui_mod.client.get_checkpoints() or [])
    loras = len(ui_mod.client.get_loras() or [])
    motion = len(ui_mod.client.get_motion_models() or [])
    samplers = len(ui_mod.client.get_samplers() or [])
    schedulers = len(ui_mod.client.get_schedulers() or [])
    return (
        f"**Model Summary:** {checkpoints} checkpoints | {loras} LoRAs | "
        f"{motion} motion models | {samplers} samplers | {schedulers} schedulers"
    )


def filter_models(ui_mod: Any, search_text: str, type_filter: str) -> tuple[Any, Any, Any]:
    """Filter models based on search text and type filter."""
    checkpoints = get_checkpoints_data(ui_mod)
    loras = get_loras_data(ui_mod)
    motion = get_motion_data(ui_mod)
    if search_text:
        search_lower = search_text.lower()
        checkpoints = [c for c in checkpoints if search_lower in c[0].lower()]
        loras = [lora for lora in loras if search_lower in lora[0].lower()]
        motion = [m for m in motion if search_lower in m[0].lower()]
    return (
        checkpoints if type_filter in ("All Types", "Checkpoints") else [],
        loras if type_filter in ("All Types", "LoRAs") else [],
        motion if type_filter in ("All Types", "Motion Models") else [],
    )


def on_checkpoint_select(evt: Any, data: Any) -> str:
    """Handle checkpoint row selection."""
    if evt.index is not None and len(data) > evt.index[0]:
        return str(data.iloc[evt.index[0], 0])
    return ""


def build_models_tab(ui_mod: Any) -> None:
    """Build the Models browser tab and wire its handlers."""
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("Models", id="models"):
        with gr.Row():
            gr.Markdown("### 🎨 Model Browser")
            models_status = live_status("", elem_id="models-status")

        with gr.Row():
            model_search = gr.Textbox(
                label="🔍 Search Models", placeholder="Type to filter models...", scale=3
            )
            model_type_filter = gr.Dropdown(
                choices=["All Types", "Checkpoints", "LoRAs", "Motion Models"],
                value="All Types",
                label="Filter by Type",
                scale=1,
            )
            refresh_models_btn = gr.Button("🔄 Refresh", scale=1)

        with gr.Accordion("📦 Checkpoints (Base Models)", open=True):
            checkpoints_table = gr.Dataframe(
                headers=["Model Name", "Type", "Size"],
                value=get_checkpoints_data(ui_mod),
                label="Checkpoints",
                interactive=False,
                wrap=True,
            )
            with gr.Row():
                selected_checkpoint = gr.Textbox(
                    label="Selected Checkpoint",
                    placeholder="Enter a value or select a table row",
                    interactive=True,
                    scale=3,
                )
                copy_button = gr.Button("Copy checkpoint name", scale=1)
                copy_button.click(
                    None,
                    inputs=[selected_checkpoint],
                    js="name => navigator.clipboard.writeText(name)",
                )

        with gr.Accordion("🎭 LoRA Models", open=False):
            loras_table = gr.Dataframe(
                headers=["LoRA Name", "Category"],
                value=get_loras_data(ui_mod),
                label="LoRAs",
                interactive=False,
                wrap=True,
            )
            gr.Markdown("*Select a LoRA to see details. LoRAs modify the base model's output.*")

        with gr.Accordion("🎬 Motion Models (AnimateDiff)", open=False):
            motion_table = gr.Dataframe(
                headers=["Motion Model", "Version"],
                value=get_motion_data(ui_mod),
                label="Motion models",
                interactive=False,
                wrap=True,
            )
            gr.Markdown("*Motion models control animation style in video generation.*")

        with gr.Accordion("⚙️ Samplers & Schedulers", open=False):
            with gr.Row():
                with gr.Column():
                    gr.Markdown("**Samplers** control the denoising algorithm")
                    samplers_list = gr.Dataframe(
                        headers=["Sampler", "Speed", "Quality"],
                        value=ui_mod._get_samplers_with_info(),
                        label="Samplers",
                        interactive=False,
                    )
                with gr.Column():
                    gr.Markdown("**Schedulers** control the noise schedule")
                    schedulers_list = gr.Dataframe(
                        headers=["Scheduler", "Best For"],
                        value=ui_mod._get_schedulers_with_info(),
                        label="Schedulers",
                        interactive=False,
                    )
            gr.Markdown("""
**Quick Guide:**
- **Fast generation**: `euler_ancestral` + `normal` (creative, varied)
- **Quality focus**: `dpmpp_2m_sde` + `karras` (detailed, consistent)
- **Balanced**: `dpmpp_2m` + `karras` (good default)
            """)

        gr.Markdown("---")
        with gr.Row():
            model_summary = live_status(get_model_summary(ui_mod))

        def _filter(search_text: str, type_filter: str) -> tuple[Any, Any, Any]:
            return filter_models(ui_mod, search_text, type_filter)

        _filter.__name__ = "filter_models"

        def _on_ckpt_select(evt: Any, data: Any) -> str:
            return on_checkpoint_select(evt, data)

        _on_ckpt_select.__name__ = "on_checkpoint_select"
        if hasattr(gr, "SelectData"):
            _on_ckpt_select.__annotations__["evt"] = gr.SelectData

        def refresh_all_models() -> tuple[Any, ...]:
            return (
                get_checkpoints_data(ui_mod),
                get_loras_data(ui_mod),
                get_motion_data(ui_mod),
                ui_mod._get_samplers_with_info(),
                ui_mod._get_schedulers_with_info(),
                get_model_summary(ui_mod),
                "✅ Models refreshed",
            )

        refresh_models_btn.click(
            refresh_all_models,
            outputs=[
                checkpoints_table,
                loras_table,
                motion_table,
                samplers_list,
                schedulers_list,
                model_summary,
                models_status,
            ],
        )
        model_search.change(
            _filter,
            inputs=[model_search, model_type_filter],
            outputs=[checkpoints_table, loras_table, motion_table],
        )
        model_type_filter.change(
            _filter,
            inputs=[model_search, model_type_filter],
            outputs=[checkpoints_table, loras_table, motion_table],
        )
        checkpoints_table.select(
            _on_ckpt_select, inputs=[checkpoints_table], outputs=[selected_checkpoint]
        )


def _probe_system_stats(url: str) -> tuple[str, list[str]]:
    import httpx

    diagnostics = [f"**Testing:** `{url}`\n"]
    start = time.time()
    try:
        response = httpx.get(f"{url.rstrip('/')}/system_stats", timeout=5.0)
        latency = (time.time() - start) * 1000
        if response.status_code != 200:
            diagnostics.append(f"⚠️ **Connection:** HTTP {response.status_code}")
            return "🟡 **Partial**", diagnostics
        diagnostics.append(f"✅ **Connection:** Success ({latency:.0f}ms)")
        devices = response.json().get("devices", [])
        if devices:
            gpu = devices[0]
            vram_total = gpu.get("vram_total", 0) / (1024**3)
            vram_free = gpu.get("vram_free", 0) / (1024**3)
            vram_used = vram_total - vram_free
            diagnostics.append(f"✅ **GPU:** {gpu.get('name', 'Unknown')}")
            diagnostics.append(
                f"✅ **VRAM:** {vram_used:.1f} / {vram_total:.1f} GB ({(vram_used / vram_total) * 100:.0f}% used)"
            )
        return "🟢 **Connected**", diagnostics
    except httpx.ConnectError:
        diagnostics.append("❌ **Connection:** Failed - ComfyUI not running or wrong URL")
        return "🔴 **Offline**", diagnostics
    except httpx.TimeoutException:
        diagnostics.append("❌ **Connection:** Timeout - Server not responding")
        return "🔴 **Timeout**", diagnostics
    except Exception as e:
        diagnostics.append(f"❌ **Connection:** Error - {str(e)[:50]}")
        return "🔴 **Error**", diagnostics


def test_connection_detailed(ui_mod: Any) -> tuple[str, Any]:
    """Test ComfyUI connection with detailed endpoint diagnostics."""
    import httpx

    url = ui_mod.client.base_url
    status, diagnostics = _probe_system_stats(url)
    try:
        response = httpx.get(f"{url.rstrip('/')}/queue", timeout=3.0)
        if response.status_code == 200:
            queue = response.json()
            diagnostics.append(
                f"✅ **Queue:** {len(queue.get('queue_running', []))} running, "
                f"{len(queue.get('queue_pending', []))} pending"
            )
    except Exception:
        diagnostics.append("⚠️ **Queue:** Could not fetch")

    try:
        response = httpx.get(f"{url.rstrip('/')}/object_info/CheckpointLoaderSimple", timeout=3.0)
        if response.status_code == 200:
            checkpoints = (
                response.json()
                .get("CheckpointLoaderSimple", {})
                .get("input", {})
                .get("required", {})
                .get("ckpt_name", [[]])[0]
            )
            diagnostics.append(f"✅ **Models:** {len(checkpoints)} checkpoints available")
    except Exception:
        diagnostics.append("⚠️ **Models:** Could not fetch")

    return status, ui_mod.gr.update(value="\n".join(diagnostics), visible=True)


def apply_timeout_settings(t_connect: int, t_read: int, t_image: int, t_video: int) -> str:
    """Apply timeout settings."""
    settings.comfyui.timeout_connect = t_connect
    settings.comfyui.timeout_read = t_read
    settings.comfyui.timeout_image = t_image
    settings.comfyui.timeout_video = t_video
    return "✅ Timeout settings updated"


def get_system_info(ui_mod: Any) -> str:
    """Render GPU and VRAM stats from the configured ComfyUI server."""
    if not ui_mod.client.is_online():
        return "ComfyUI is offline - start ComfyUI and test connection above"
    stats = ui_mod.client.get_system_stats()
    if not stats:
        return "Could not fetch system stats"
    info: list[str] = []
    for device in stats.get("devices", []):
        info.append(f"**{device.get('name', 'GPU')}**")
        vram_total = device.get("vram_total", 0) / (1024**3)
        vram_free = device.get("vram_free", 0) / (1024**3)
        info.append(f"- VRAM: {vram_total - vram_free:.1f} / {vram_total:.1f} GB")
        info.append(f"- Torch VRAM: {device.get('torch_vram_total', 0) / (1024**3):.1f} GB")
    return "\n".join(info) if info else "No GPU info available"


def show_help(topic: str) -> str:
    """Return help text for a topic."""
    return get_help(topic) if topic else "Select a topic above"


def build_settings_tab(ui_mod: Any) -> None:
    """Build the Settings & Help tab and wire its handlers."""
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("Settings", id="settings"):
        gr.Markdown("### 🔌 Connection & Status")
        gr.Markdown("The backend is configured by the operator at startup.")
        connection_status = live_status("Not tested")
        test_connection_btn = gr.Button("Test configured connection")
        connection_diagnostics = live_status("", visible=False)

        def _test_conn() -> tuple[str, Any]:
            return test_connection_detailed(ui_mod)

        _test_conn.__name__ = "test_connection_detailed"

        test_connection_btn.click(
            _test_conn, inputs=[], outputs=[connection_status, connection_diagnostics]
        )

        gr.Markdown("### ⏱️ Timeout Settings")
        with gr.Row():
            timeout_connect = gr.Slider(
                1,
                30,
                value=settings.comfyui.timeout_connect,
                step=1,
                label="Connect Timeout (s)",
                info="Time to wait for initial connection",
            )
            timeout_read = gr.Slider(
                5,
                120,
                value=settings.comfyui.timeout_read,
                step=5,
                label="Read Timeout (s)",
                info="Time to wait for response",
            )
        with gr.Row():
            timeout_image = gr.Slider(
                30,
                300,
                value=settings.comfyui.timeout_image,
                step=10,
                label="Image Generation Timeout (s)",
                info="Max time for image generation",
            )
            timeout_video = gr.Slider(
                60,
                600,
                value=settings.comfyui.timeout_video,
                step=30,
                label="Video Generation Timeout (s)",
                info="Max time for video generation",
            )
        apply_timeouts_btn = gr.Button("💾 Apply Timeout Settings")
        timeout_status = live_status("")
        apply_timeouts_btn.click(
            apply_timeout_settings,
            inputs=[timeout_connect, timeout_read, timeout_image, timeout_video],
            outputs=[timeout_status],
        )

        gr.Markdown("---")
        gr.Markdown("### 💻 System Info")

        def _sys_info() -> str:
            return get_system_info(ui_mod)

        system_info = live_status(_sys_info())
        refresh_system_btn = gr.Button("🔄 Refresh System Info")
        refresh_system_btn.click(_sys_info, outputs=[system_info])

        gr.Markdown("---")
        gr.Markdown("### ❓ Help & Documentation")
        with gr.Accordion("Quick Help", open=False):
            gr.Markdown(format_help_list())
            help_topic = gr.Dropdown(
                choices=list_topics(), label="Select Topic", info="Choose a topic to learn more"
            )
            help_detail = live_status("")
            help_topic.change(show_help, inputs=[help_topic], outputs=[help_detail])
