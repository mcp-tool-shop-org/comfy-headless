"""Gradio UI helpers and tab builder for the Workflows tab."""

from __future__ import annotations

import copy
import json
from typing import Any

from .video import VIDEO_PRESETS
from .workflows import (
    GENERATION_PRESETS,
    ParameterDef,
    ParameterType,
    WorkflowCategory,
    WorkflowTemplate,
    get_library,
)


def get_workflow_list() -> list[list[Any]]:
    """Get list of available workflow templates."""
    library = get_library()
    templates = library.list_all()
    return [
        [
            t.id,
            t.name,
            t.category.value,
            t.description[:50] + "..." if len(t.description) > 50 else t.description,
            f"{t.min_vram_gb}GB",
            len(t.parameters),
        ]
        for t in templates
    ]


def on_workflow_select(evt: Any, data: Any) -> str:
    """Handle workflow row selection."""
    if evt.index is not None and len(data) > evt.index[0]:
        return str(data.iloc[evt.index[0], 0])
    return ""


def view_workflow_details(workflow_id: str) -> tuple[str, list[list[str]]]:
    """Get detailed info about a workflow."""
    if not workflow_id:
        return "*Select a workflow first*", []

    library = get_library()
    template = library.get(workflow_id)
    if not template:
        return f"*Workflow '{workflow_id}' not found*", []

    details = f"""
**{template.name}** (`{template.id}`)

**Category:** {template.category.value}
**Description:** {template.description}
**Minimum VRAM:** {template.min_vram_gb} GB
**Tags:** {", ".join(template.tags) if template.tags else "None"}

**Presets Available:** {len(template.presets)}
"""
    if template.presets:
        details += "\n" + "\n".join(
            f"- `{k}`: {v.description}" for k, v in template.presets.items()
        )

    params_data = [
        [
            name,
            param.type.value,
            "✓" if param.required else "",
            str(param.default) if param.default is not None else "—",
            param.description or param.label or "—",
        ]
        for name, param in template.parameters.items()
    ]
    return details, params_data


def get_presets_data() -> list[list[str]]:
    """Get all generation presets."""
    return [
        [
            name,
            info.get("description", ""),
            f"{info.get('width', 0)}x{info.get('height', 0)}",
            str(info.get("steps", 0)),
            str(info.get("cfg", 0)),
        ]
        for name, info in GENERATION_PRESETS.items()
    ]


def get_video_presets_data() -> list[list[str]]:
    """Get all video presets."""
    return [
        [
            name,
            f"{preset.width}x{preset.height}",
            str(preset.frames),
            str(preset.fps),
            str(preset.steps),
            preset.model.value if hasattr(preset.model, "value") else str(preset.model),
        ]
        for name, preset in VIDEO_PRESETS.items()
    ]


def validate_workflow_json(json_str: str) -> str:
    """Validate workflow JSON."""
    try:
        if not json_str.strip():
            return "⚠️ Please paste a workflow JSON"
        workflow = json.loads(json_str)
        if not isinstance(workflow, dict):
            return "❌ Invalid workflow: must be a JSON object"
        node_count = len(workflow)
        if node_count == 0:
            return "❌ Invalid workflow: no nodes found"

        class_types = {
            node["class_type"]
            for node in workflow.values()
            if isinstance(node, dict) and "class_type" in node
        }
        status_parts = [f"✅ Valid JSON with {node_count} nodes"]
        markers = (
            ("KSampler", "✓ Has KSampler"),
            ("Loader", "✓ Has Model Loader"),
            ("CLIP", "✓ Has CLIP nodes"),
            ("VAE", "✓ Has VAE nodes"),
        )
        for token, label in markers:
            if any(token in ct for ct in class_types):
                status_parts.append(label)
        return "\n".join(status_parts)
    except json.JSONDecodeError as e:
        return f"❌ Invalid JSON: {str(e)[:100]}"
    except Exception as e:
        return f"❌ Error: {str(e)[:100]}"


def check_workflow_dependencies_ui(ui_mod: Any, json_str: str) -> str:
    """Check if all required nodes are installed in ComfyUI."""
    if not json_str.strip():
        return "⚠️ Please paste a workflow JSON first"
    try:
        workflow = json.loads(json_str)
        if not isinstance(workflow, dict) or len(workflow) == 0:
            return "❌ Invalid workflow JSON"

        deps = ui_mod.client.check_workflow_dependencies(workflow)
        if not deps["installed"] and not deps["missing"]:
            return "⚠️ Could not connect to ComfyUI to check dependencies. Make sure ComfyUI is running."

        lines: list[str] = []
        if deps["all_installed"]:
            lines.append("## ✅ All Dependencies Installed!")
            lines.append(
                f"This workflow uses **{deps['unique_types']}** node types, all of which are installed."
            )
        else:
            lines.append("## ⚠️ Missing Dependencies")
            lines.append(
                f"This workflow requires **{len(deps['missing'])}** custom node(s) that are not installed:"
            )
            lines.append("")
            for node_type in deps["missing"]:
                node_info = ui_mod._get_node_source_hint(node_type)
                lines.append(f"- **{node_type}** {node_info}")
            lines.extend(
                [
                    "",
                    "### How to install missing nodes:",
                    "1. Open **ComfyUI Manager** (press 'M' in ComfyUI)",
                    "2. Search for the missing node name",
                    "3. Click **Install** and restart ComfyUI",
                ]
            )

        lines.extend(
            [
                "",
                "---",
                f"**Summary:** {len(deps['installed'])} installed, {len(deps['missing'])} missing, {deps['total_nodes']} total nodes",
            ]
        )
        if deps["installed"]:
            lines.extend(
                [
                    "",
                    "<details><summary>Installed nodes (click to expand)</summary>",
                    "",
                    *(f"- ✓ {node_type}" for node_type in deps["installed"]),
                    "</details>",
                ]
            )
        return "\n".join(lines)
    except json.JSONDecodeError as e:
        return f"❌ Invalid JSON: {str(e)[:100]}"
    except Exception as e:
        return f"❌ Error checking dependencies: {str(e)[:100]}"


def _detect_imported_parameters(workflow: dict[str, Any]) -> dict[str, ParameterDef]:
    parameters: dict[str, ParameterDef] = {}
    for node_id, node in workflow.items():
        if not isinstance(node, dict):
            continue
        class_type = node.get("class_type", "")
        inputs = node.get("inputs", {})
        if "CLIPTextEncode" in class_type and "text" in inputs:
            param_name = "prompt" if "positive" not in parameters else "negative"
            parameters[param_name] = ParameterDef(
                type=ParameterType.STRING,
                node_id=node_id,
                input_name="text",
                label=param_name.title(),
                description=f"Text input for {class_type}",
            )
        if "KSampler" in class_type:
            if "seed" in inputs:
                parameters["seed"] = ParameterDef(
                    type=ParameterType.INT,
                    node_id=node_id,
                    input_name="seed",
                    default=-1,
                    label="Seed",
                    description="Random seed (-1 for random)",
                )
            if "steps" in inputs:
                parameters["steps"] = ParameterDef(
                    type=ParameterType.INT,
                    node_id=node_id,
                    input_name="steps",
                    default=inputs.get("steps", 20),
                    min=1,
                    max=100,
                    label="Steps",
                )
            if "cfg" in inputs:
                parameters["cfg"] = ParameterDef(
                    type=ParameterType.FLOAT,
                    node_id=node_id,
                    input_name="cfg",
                    default=inputs.get("cfg", 7.0),
                    min=1.0,
                    max=20.0,
                    label="CFG Scale",
                )
    return parameters


def import_workflow(name: str, category: str, description: str, json_str: str) -> str:
    """Import a workflow as a template."""
    if not name.strip():
        return "❌ Please provide a workflow name"
    if not json_str.strip():
        return "❌ Please paste a workflow JSON"
    try:
        workflow = json.loads(json_str)
        if not isinstance(workflow, dict) or len(workflow) == 0:
            return "❌ Invalid workflow JSON"

        workflow_id = name.lower().replace(" ", "_").replace("-", "_")
        parameters = _detect_imported_parameters(workflow)
        template = WorkflowTemplate(
            id=workflow_id,
            name=name,
            description=description or f"Imported workflow: {name}",
            category=WorkflowCategory(category),
            workflow=workflow,
            parameters=parameters,
            min_vram_gb=8,
            tags=["imported", "custom"],
        )
        get_library().add(template)
        params_summary = "\n".join(f"  - {k}: {v.type.value}" for k, v in parameters.items())
        return f"""✅ **Workflow Imported Successfully!**

**ID:** `{workflow_id}`
**Name:** {name}
**Category:** {category}
**Parameters detected:** {len(parameters)}
{params_summary}

*The workflow is now available in the Browse tab and can be used for generation.*
"""
    except Exception as e:
        return f"❌ Import failed: {str(e)[:200]}"


def create_custom_workflow(
    name: str,
    base: str,
    desc: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    negative: str,
) -> str:
    """Create a custom workflow based on a template."""
    if not name.strip():
        return "❌ Please provide a workflow name"
    try:
        library = get_library()
        base_template = library.get(base)
        if not base_template:
            return f"❌ Base template '{base}' not found"

        workflow_id = name.lower().replace(" ", "_").replace("-", "_")
        new_workflow = copy.deepcopy(base_template.workflow)
        new_params = copy.deepcopy(base_template.parameters)
        defaults: dict[str, Any] = {
            "width": int(width),
            "height": int(height),
            "steps": int(steps),
            "cfg": float(cfg),
            "negative": negative,
        }
        for key, value in defaults.items():
            if key in new_params:
                new_params[key].default = value

        template = WorkflowTemplate(
            id=workflow_id,
            name=name,
            description=desc or f"Custom workflow based on {base}",
            category=base_template.category,
            workflow=new_workflow,
            parameters=new_params,
            presets=base_template.presets,
            min_vram_gb=base_template.min_vram_gb,
            tags=["custom", f"based-on-{base}"],
        )
        library.add(template)
        return f"""✅ **Workflow Created!**

**ID:** `{workflow_id}`
**Name:** {name}
**Based on:** {base}
**Defaults:** {width}x{height}, {steps} steps, CFG {cfg}

*Your workflow is now available in the Browse tab!*
"""
    except Exception as e:
        return f"❌ Creation failed: {str(e)[:200]}"


def _build_browse_subtab(ui_mod: Any) -> None:
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("📚 Browse", id="workflows-browse"):
        workflows_table = gr.Dataframe(
            headers=["ID", "Name", "Category", "Description", "Min VRAM", "Params"],
            value=get_workflow_list(),
            label="Available Workflows",
            interactive=False,
            wrap=True,
        )
        with gr.Row():
            selected_workflow_id = gr.Textbox(
                label="Selected Workflow",
                placeholder="Enter a value or select a table row",
                interactive=True,
                scale=2,
            )
            view_workflow_btn = gr.Button("👁️ View Details", scale=1)
            refresh_workflows_btn = gr.Button("🔄 Refresh", scale=1)

        with gr.Accordion("Workflow Details", open=False):
            workflow_details = live_status("*Select a workflow to view details*")
            workflow_params_table = gr.Dataframe(
                headers=["Parameter", "Type", "Required", "Default", "Description"],
                value=[],
                label="Parameters",
                interactive=False,
            )

        def _on_wf_select(evt: Any, data: Any) -> str:
            return on_workflow_select(evt, data)

        _on_wf_select.__name__ = "on_workflow_select"
        if hasattr(gr, "SelectData"):
            _on_wf_select.__annotations__["evt"] = gr.SelectData

        workflows_table.select(
            _on_wf_select, inputs=[workflows_table], outputs=[selected_workflow_id]
        )
        view_workflow_btn.click(
            view_workflow_details,
            inputs=[selected_workflow_id],
            outputs=[workflow_details, workflow_params_table],
        )
        refresh_workflows_btn.click(get_workflow_list, outputs=[workflows_table])


def _build_presets_subtab(ui_mod: Any) -> None:
    gr = ui_mod.gr
    with gr.Tab("⚡ Presets", id="workflows-presets"):
        gr.Markdown("**Generation Presets** - Quick settings for common use cases")
        gr.Dataframe(
            headers=["Preset", "Description", "Resolution", "Steps", "CFG"],
            value=get_presets_data(),
            label="Image presets",
            interactive=False,
        )
        gr.Markdown("""
**Usage Tips:**
- **Draft**: Quick previews, testing prompts
- **Fast**: Good balance for iteration
- **Quality**: Final renders, detailed work
- **HD**: Maximum quality, more VRAM needed
- **Portrait/Landscape/Cinematic**: Aspect ratio optimized
        """)
        gr.Markdown("---")
        gr.Markdown("**Video Presets** - Settings for video generation")
        gr.Dataframe(
            headers=["Preset", "Resolution", "Frames", "FPS", "Steps", "Model"],
            value=get_video_presets_data(),
            label="Video presets",
            interactive=False,
        )


def _build_import_subtab(ui_mod: Any) -> None:
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("📥 Import", id="workflows-import"):
        gr.Markdown("**Import a ComfyUI Workflow**")
        gr.Markdown("*Paste a workflow JSON exported from ComfyUI to register it as a template*")
        with gr.Row():
            import_workflow_name = gr.Textbox(
                label="Workflow Name", placeholder="My Custom Workflow", scale=2
            )
            import_workflow_category = gr.Dropdown(
                choices=[c.value for c in WorkflowCategory],
                value=WorkflowCategory.TEXT_TO_IMAGE.value,
                label="Category",
                scale=1,
            )
        import_workflow_desc = gr.Textbox(
            label="Description", placeholder="What does this workflow do?", lines=2
        )
        gr.Markdown("*Paste your ComfyUI workflow JSON below (exported from ComfyUI API format)*")
        import_workflow_json = gr.Code(label="Workflow JSON", language="json", lines=15)
        with gr.Row():
            import_workflow_btn = gr.Button("📥 Import Workflow", variant="primary", scale=2)
            validate_workflow_btn = gr.Button("✅ Validate Only", scale=1)
            check_deps_btn = gr.Button("🔍 Check Dependencies", scale=1)
        import_status = live_status("")
        with gr.Accordion("📦 Dependency Details", open=False):
            deps_status = live_status("*Click 'Check Dependencies' to analyze the workflow*")

        def _check_deps(json_str: str) -> str:
            return check_workflow_dependencies_ui(ui_mod, json_str)

        validate_workflow_btn.click(
            validate_workflow_json, inputs=[import_workflow_json], outputs=[import_status]
        )
        import_workflow_btn.click(
            import_workflow,
            inputs=[
                import_workflow_name,
                import_workflow_category,
                import_workflow_desc,
                import_workflow_json,
            ],
            outputs=[import_status],
        )
        check_deps_btn.click(_check_deps, inputs=[import_workflow_json], outputs=[deps_status])


def _build_create_subtab(ui_mod: Any) -> None:
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("✨ Create", id="workflows-create"):
        gr.Markdown("**Create a Simple Workflow**")
        gr.Markdown("*Build a basic txt2img workflow with custom parameters*")
        with gr.Row():
            create_name = gr.Textbox(
                label="Workflow Name", placeholder="My txt2img Workflow", scale=2
            )
            create_base = gr.Dropdown(
                choices=["txt2img_standard", "txt2img_hires"],
                value="txt2img_standard",
                label="Base Template",
                scale=1,
            )
        create_desc = gr.Textbox(
            label="Description", placeholder="Describe what makes this workflow special...", lines=2
        )
        gr.Markdown("**Default Settings**")
        with gr.Row():
            create_width = gr.Slider(256, 2048, value=1024, step=64, label="Default Width")
            create_height = gr.Slider(256, 2048, value=1024, step=64, label="Default Height")
        with gr.Row():
            create_steps = gr.Slider(1, 100, value=25, step=1, label="Default Steps")
            create_cfg = gr.Slider(1, 20, value=7.0, step=0.5, label="Default CFG")
        create_negative = gr.Textbox(
            label="Default Negative Prompt",
            value="ugly, blurry, low quality, distorted, deformed",
            lines=2,
        )
        create_btn = gr.Button("✨ Create Workflow", variant="primary")
        create_status = live_status("")

        create_btn.click(
            create_custom_workflow,
            inputs=[
                create_name,
                create_base,
                create_desc,
                create_width,
                create_height,
                create_steps,
                create_cfg,
                create_negative,
            ],
            outputs=[create_status],
        )


def build_workflows_tab(ui_mod: Any) -> None:
    """Build the Workflows management tab and its 4 sub-tabs."""
    gr = ui_mod.gr
    with gr.Tab("Workflows", id="workflows"):
        gr.Markdown("### 🔧 Workflow Manager")
        gr.Markdown("*Browse, create, and manage ComfyUI workflows*")
        with gr.Tabs():
            _build_browse_subtab(ui_mod)
            _build_presets_subtab(ui_mod)
            _build_import_subtab(ui_mod)
            _build_create_subtab(ui_mod)
