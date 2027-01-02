"""
Comfy Headless - Workflow System
================================

Template-based workflow compilation for ComfyUI.
Makes complex workflows accessible through simple parameters.

Features:
- Workflow templates with parameter injection
- Presets for common configurations
- Automatic model resolution
- VRAM-aware optimization
- Validation and error handling

v2.4.0 Enhancements (2026 Best Practices):
- Semantic versioning for workflows (SemVer)
- Workflow validation with JSON schema
- Hash-based change detection
- Immutable workflow snapshots
- Workflow caching with TTL
- DAG validation and cycle detection
- Node-level type checking
"""

from __future__ import annotations

import copy
import random
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .logging_config import get_logger

logger = get_logger(__name__)

__all__ = [
    # Enums
    "WorkflowCategory",
    "ParameterType",
    # Data classes
    "ParameterDef",
    "PresetDef",
    "WorkflowTemplate",
    "CompiledWorkflow",
    # Versioning
    "WorkflowVersion",
    "WorkflowSnapshot",
    # Snapshot management
    "SnapshotManager",
    "get_snapshot_manager",
    # Hashing and caching
    "compute_workflow_hash",
    "WorkflowCache",
    "get_workflow_cache",
    # DAG validation
    "DAGValidator",
    "validate_workflow_dag",
    # Presets
    "GENERATION_PRESETS",
    # Compiler
    "WorkflowCompiler",
    "get_compiler",
    # Optimizer
    "WorkflowOptimizer",
    "get_optimizer",
    # Library
    "TemplateLibrary",
    "get_library",
    # Built-in templates
    "create_txt2img_template",
    "create_txt2img_hires_template",
    "create_upscale_template",
    "create_inpaint_template",
    "create_qwen_txt2img_template",
    # Qwen / ControlNet builders (v3.1.0)
    "build_qwen_edit_workflow",
    "build_controlnet_workflow",
    "QWEN_TXT2IMG_UNETS",
    "QWEN_EDIT_UNETS",
    "UNION_CONTROL_TYPES",
    # Convenience functions
    "compile_workflow",
    "get_preset_info",
    "list_presets",
    # VRAM estimation constants (WorkflowOptimizer class attributes)
    # VRAM_BASE_MODEL_GB, VRAM_PER_MEGAPIXEL_GB, VRAM_PER_VIDEO_FRAME_GB
]


# =============================================================================
# ENUMS
# =============================================================================


class WorkflowCategory(str, Enum):
    TEXT_TO_IMAGE = "text-to-image"
    IMG_TO_IMG = "img-to-img"
    UPSCALE = "upscale"
    VIDEO = "video"
    INPAINT = "inpaint"


class ParameterType(str, Enum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    CHOICE = "choice"
    MODEL = "model"
    IMAGE = "image"


# =============================================================================
# DATA CLASSES
# =============================================================================


@dataclass
class ParameterDef:
    """Definition of a workflow parameter."""

    type: ParameterType
    node_id: str
    input_name: str
    required: bool = False
    default: Any = None
    min: float | None = None
    max: float | None = None
    choices: list[str] | None = None
    label: str | None = None
    description: str | None = None


@dataclass
class PresetDef:
    """A preset configuration."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class WorkflowTemplate:
    """A workflow template that can be compiled with parameters."""

    id: str
    name: str
    description: str
    category: WorkflowCategory
    workflow: dict[str, Any]
    parameters: dict[str, ParameterDef] = field(default_factory=dict)
    presets: dict[str, PresetDef] = field(default_factory=dict)
    min_vram_gb: int = 6
    tags: list[str] = field(default_factory=list)


@dataclass
class CompiledWorkflow:
    """A compiled workflow ready for execution."""

    template_id: str
    template_name: str
    workflow: dict[str, Any]
    parameters: dict[str, Any]
    is_valid: bool = True
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # v2.4: Added versioning and hashing
    version: str = "1.0.0"
    workflow_hash: str = ""
    compiled_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        """Compute hash after initialization."""
        if not self.workflow_hash and self.workflow:
            self.workflow_hash = compute_workflow_hash(self.workflow)


# =============================================================================
# WORKFLOW VERSIONING (2026 Best Practice: Semantic Versioning)
# =============================================================================


from .workflow_store import (  # noqa: E402
    DAGValidator,
    SnapshotManager,
    WorkflowCache,
    WorkflowSnapshot,
    WorkflowVersion,
    _dag_validator,
    compute_workflow_hash,
    get_snapshot_manager,
    get_workflow_cache,
    validate_workflow_dag,
)

GENERATION_PRESETS: dict[str, dict[str, Any]] = {
    "draft": {
        "description": "Fast preview - lower quality, quick results",
        "steps": 12,
        "cfg": 6.0,
        "width": 512,
        "height": 512,
    },
    "fast": {
        "description": "Good balance of speed and quality",
        "steps": 20,
        "cfg": 7.0,
        "width": 768,
        "height": 768,
    },
    "quality": {
        "description": "High quality for final renders",
        "steps": 30,
        "cfg": 7.5,
        "width": 1024,
        "height": 1024,
    },
    "hd": {
        "description": "Maximum quality, slower generation",
        "steps": 40,
        "cfg": 7.5,
        "width": 1024,
        "height": 1024,
    },
    "portrait": {
        "description": "Optimized for portraits",
        "steps": 30,
        "cfg": 7.0,
        "width": 768,
        "height": 1152,
    },
    "landscape": {
        "description": "Optimized for landscapes",
        "steps": 30,
        "cfg": 7.0,
        "width": 1152,
        "height": 768,
    },
    "cinematic": {
        "description": "Widescreen cinematic ratio",
        "steps": 35,
        "cfg": 7.5,
        "width": 1536,
        "height": 640,
    },
    "square": {
        "description": "Perfect square for social media",
        "steps": 25,
        "cfg": 7.0,
        "width": 1024,
        "height": 1024,
    },
}


# =============================================================================
# WORKFLOW COMPILER
# =============================================================================


class WorkflowCompiler:
    """
    Compiles workflow templates into executable ComfyUI workflows.

    This is the core of making complex workflows accessible - users provide
    simple parameters and presets, the compiler handles the complexity.

    v2.4 Enhancements:
    - Caching with TTL for repeated compilations
    - DAG validation before execution
    - Workflow hashing for change detection
    - Version tracking
    """

    def __init__(
        self,
        available_checkpoints: list[str] | None = None,
        use_cache: bool = True,
        validate_dag: bool = True,
    ) -> None:
        self.available_checkpoints = available_checkpoints or []
        self.preferred_checkpoints = [
            "dreamshaper_8.safetensors",
            "juggernautXL_v9Rundiffusionphoto2.safetensors",
            "sd_xl_base_1.0.safetensors",
            "v1-5-pruned-emaonly.safetensors",
        ]
        self.use_cache = use_cache
        self.validate_dag = validate_dag
        self._cache = get_workflow_cache()
        self._validator = _dag_validator

    def _resolve_compile_params(
        self,
        template: WorkflowTemplate,
        params: dict[str, Any],
        preset: str | None,
    ) -> tuple[dict[str, Any], list[str], list[str]]:
        warnings: list[str] = []
        final_params = {
            name: param_def.default
            for name, param_def in template.parameters.items()
            if param_def.default is not None
        }
        if preset:
            if preset in template.presets:
                final_params.update(template.presets[preset].parameters)
            elif preset in GENERATION_PRESETS:
                final_params.update(GENERATION_PRESETS[preset])
            else:
                warnings.append(f"Unknown preset '{preset}', using defaults")
        final_params.update(params)
        errors = [
            f"Missing required parameter: {name}"
            for name, param_def in template.parameters.items()
            if param_def.required and name not in final_params
        ]
        return final_params, warnings, errors

    def _inject_compile_params(
        self,
        template: WorkflowTemplate,
        workflow: dict[str, Any],
        final_params: dict[str, Any],
        warnings: list[str],
        errors: list[str],
    ) -> None:
        for name, value in final_params.items():
            if name not in template.parameters:
                continue
            param_def = template.parameters[name]
            validated_value, warning = self._validate_value(name, value, param_def)
            if warning:
                warnings.append(warning)
            if param_def.type == ParameterType.MODEL:
                validated_value = self._resolve_model(validated_value)
            elif name == "seed" and validated_value == -1:
                validated_value = random.randint(0, 2**32 - 1)
                final_params["seed"] = validated_value
            try:
                self._inject_parameter(workflow, param_def, validated_value)
            except Exception as e:
                errors.append(f"Failed to inject '{name}': {e}")

    def compile(
        self,
        template: WorkflowTemplate,
        params: dict[str, Any],
        preset: str | None = None,
        skip_cache: bool = False,
    ) -> CompiledWorkflow:
        """
        Compile a template with parameters into an executable workflow.

        Args:
            template: The workflow template
            params: User-provided parameters
            preset: Optional preset name to apply
            skip_cache: Bypass cache for this compilation

        Returns:
            CompiledWorkflow ready for ComfyUI
        """
        if self.use_cache and not skip_cache:
            cached = self._cache.get(template.id, params, preset)
            if cached:
                logger.debug(f"Using cached workflow: {template.id}")
                return cached

        workflow = copy.deepcopy(template.workflow)
        final_params, warnings, errors = self._resolve_compile_params(template, params, preset)
        if errors:
            return CompiledWorkflow(
                template_id=template.id,
                template_name=template.name,
                workflow=workflow,
                parameters=final_params,
                is_valid=False,
                errors=errors,
            )

        self._inject_compile_params(template, workflow, final_params, warnings, errors)
        errors.extend(self._validate_workflow(workflow))
        if self.validate_dag and not errors:
            errors.extend(self._validator.validate(workflow))

        compiled = CompiledWorkflow(
            template_id=template.id,
            template_name=template.name,
            workflow=workflow,
            parameters=final_params,
            is_valid=len(errors) == 0,
            warnings=warnings,
            errors=errors,
            version="1.0.0",
            workflow_hash=compute_workflow_hash(workflow),
            compiled_at=time.time(),
        )
        if self.use_cache and compiled.is_valid:
            self._cache.set(template.id, params, preset, compiled)
            logger.debug(f"Cached workflow: {template.id} (hash: {compiled.workflow_hash})")
        return compiled

    def _validate_value(
        self, name: str, value: Any, param_def: ParameterDef
    ) -> tuple[Any, str | None]:
        """Validate and coerce a parameter value."""
        warning = None

        # Type coercion
        if param_def.type == ParameterType.INT:
            try:
                value = int(value)
            except (ValueError, TypeError):
                warning = f"'{name}' should be int, using default"
                value = param_def.default or 0

        elif param_def.type == ParameterType.FLOAT:
            try:
                value = float(value)
            except (ValueError, TypeError):
                warning = f"'{name}' should be float, using default"
                value = param_def.default or 0.0

        elif param_def.type == ParameterType.BOOL:
            value = bool(value)

        elif (
            param_def.type == ParameterType.CHOICE
            and param_def.choices
            and value not in param_def.choices
        ):
            warning = f"'{name}' value '{value}' invalid, using default"
            value = param_def.default or param_def.choices[0]

        # Range validation
        if param_def.min is not None and value < param_def.min:
            warning = f"'{name}' below min {param_def.min}, clamping"
            value = param_def.min

        if param_def.max is not None and value > param_def.max:
            warning = f"'{name}' above max {param_def.max}, clamping"
            value = param_def.max

        return value, warning

    def _resolve_model(self, value: str) -> str:
        """Resolve model name, handling 'auto' selection."""
        if value == "auto" or not value:
            # Try preferred checkpoints first
            for cp in self.preferred_checkpoints:
                if cp in self.available_checkpoints:
                    return cp
            # Fall back to first available
            if self.available_checkpoints:
                return self.available_checkpoints[0]
            return "dreamshaper_8.safetensors"
        return value

    def _inject_parameter(
        self, workflow: dict[str, Any], param_def: ParameterDef, value: Any
    ) -> None:
        """Inject a parameter value into the workflow."""
        node_id = param_def.node_id
        input_name = param_def.input_name

        if node_id not in workflow:
            raise KeyError(f"Node '{node_id}' not found")

        node = workflow[node_id]
        if "inputs" not in node:
            node["inputs"] = {}

        node["inputs"][input_name] = value

    def _validate_workflow(self, workflow: dict[str, Any]) -> list[str]:
        """Validate workflow structure."""
        errors = []

        if not workflow:
            errors.append("Workflow is empty")
            return errors

        # Check node connections
        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue

            inputs = node.get("inputs", {})
            for _input_name, input_value in inputs.items():
                # Check if it's a connection [node_id, output_index]
                if isinstance(input_value, list) and len(input_value) == 2:
                    source_id = str(input_value[0])
                    if source_id not in workflow:
                        errors.append(f"Node '{node_id}' references missing node '{source_id}'")

        return errors


# =============================================================================
# WORKFLOW OPTIMIZER
# =============================================================================


class WorkflowOptimizer:
    """
    Optimizes workflows for available hardware.

    Key for making this accessible - automatically adjusts settings
    so users don't get OOM errors on their hardware.
    """

    def __init__(self, available_vram_gb: float = 8.0) -> None:
        self.available_vram_gb = available_vram_gb

    def optimize(
        self, workflow: dict[str, Any], estimated_vram_gb: float
    ) -> tuple[dict[str, Any], list[str]]:
        """
        Optimize workflow for available VRAM.

        Returns:
            Tuple of (optimized_workflow, list_of_changes_made)
        """
        optimized = copy.deepcopy(workflow)
        changes: list[str] = []

        if estimated_vram_gb <= self.available_vram_gb:
            return optimized, changes

        # Strategy 1: Reduce resolution
        for _node_id, node in optimized.items():
            if not isinstance(node, dict):
                continue

            if node.get("class_type") == "EmptyLatentImage":
                inputs = node.get("inputs", {})
                width = inputs.get("width", 1024)
                height = inputs.get("height", 1024)

                # Calculate reduction factor
                vram_ratio = estimated_vram_gb / self.available_vram_gb
                if vram_ratio > 1.5:
                    scale = 0.75
                elif vram_ratio > 1.2:
                    scale = 0.85
                else:
                    scale = 0.9

                new_width = int(width * scale) // 64 * 64  # Keep divisible by 64
                new_height = int(height * scale) // 64 * 64

                if new_width != width or new_height != height:
                    inputs["width"] = new_width
                    inputs["height"] = new_height
                    changes.append(
                        f"Reduced resolution: {width}x{height} -> {new_width}x{new_height}"
                    )

        return optimized, changes

    # =========================================================================
    # VRAM Estimation Constants
    # =========================================================================
    # These constants are empirically derived from typical ComfyUI workloads.
    # Actual VRAM usage varies based on model architecture, batch size, and
    # precision (fp16/fp32/bf16). These provide conservative estimates.

    # Base VRAM for model loading (GB) - SD 1.5/SDXL checkpoint in fp16
    VRAM_BASE_MODEL_GB = 4.0

    # VRAM per megapixel for latent diffusion (GB/MP)
    # Derived from: 1024x1024 image ≈ 1.5GB additional VRAM on SDXL
    VRAM_PER_MEGAPIXEL_GB = 1.5

    # VRAM per video frame (GB/frame)
    # AnimateDiff/SVD add ~300MB per frame due to temporal attention
    VRAM_PER_VIDEO_FRAME_GB = 0.3

    def estimate_vram(self, workflow: dict[str, Any]) -> float:
        """
        Estimate VRAM requirements for a workflow.

        This is a rough estimate based on resolution and model type.
        Uses empirically-derived constants for typical ComfyUI workloads.

        Constants:
            VRAM_BASE_MODEL_GB: Base VRAM for model loading (~4GB for SDXL fp16)
            VRAM_PER_MEGAPIXEL_GB: Additional VRAM per megapixel (~1.5GB/MP)
            VRAM_PER_VIDEO_FRAME_GB: Additional VRAM per video frame (~0.3GB/frame)
        """
        base_vram = self.VRAM_BASE_MODEL_GB

        for _node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue

            class_type = node.get("class_type", "")
            inputs = node.get("inputs", {})

            # Resolution-based VRAM
            if class_type == "EmptyLatentImage":
                width = inputs.get("width", 512)
                height = inputs.get("height", 512)
                megapixels = (width * height) / 1_000_000
                base_vram += megapixels * self.VRAM_PER_MEGAPIXEL_GB

            # Video adds significant VRAM
            if "AnimateDiff" in class_type or "Video" in class_type:
                frames = inputs.get("batch_size", inputs.get("frames", 16))
                base_vram += frames * self.VRAM_PER_VIDEO_FRAME_GB

        return base_vram


# =============================================================================
# BUILT-IN TEMPLATES
# =============================================================================


from .workflow_templates import (  # noqa: E402
    QWEN_EDIT_UNETS,
    QWEN_TXT2IMG_UNETS,
    UNION_CONTROL_TYPES,
    build_controlnet_workflow,
    build_qwen_edit_workflow,
    create_inpaint_template,
    create_qwen_txt2img_template,
    create_txt2img_hires_template,
    create_txt2img_template,
    create_upscale_template,
)


class TemplateLibrary:
    """
    Manages available workflow templates.

    This makes it easy to add new workflows without touching the UI.
    """

    def __init__(self) -> None:
        self._templates: dict[str, WorkflowTemplate] = {}
        self._load_builtin()

    def _load_builtin(self) -> None:
        """Load built-in templates."""
        templates = [
            create_txt2img_template(),
            create_txt2img_hires_template(),
            create_upscale_template(),
            create_inpaint_template(),
            create_qwen_txt2img_template(),
        ]
        for t in templates:
            self._templates[t.id] = t

    def get(self, template_id: str) -> WorkflowTemplate | None:
        """Get a template by ID."""
        return self._templates.get(template_id)

    def list_all(self, category: WorkflowCategory | None = None) -> list[WorkflowTemplate]:
        """List all templates, optionally filtered by category."""
        templates = list(self._templates.values())
        if category:
            templates = [t for t in templates if t.category == category]
        return sorted(templates, key=lambda t: t.name)

    def list_presets(self) -> dict[str, dict[str, Any]]:
        """List all generation presets."""
        return GENERATION_PRESETS.copy()

    def add(self, template: WorkflowTemplate) -> None:
        """Add a custom template."""
        self._templates[template.id] = template

    def get_for_intent(self, intent: str, styles: list[str] | None = None) -> WorkflowTemplate:
        """
        Get the best template for a given intent and styles.

        This is key for accessibility - users describe what they want,
        we pick the right workflow automatically.
        """
        # Simple matching for now - can be enhanced with ML
        if intent in ["portrait", "character"] or intent in ["landscape", "architecture"]:
            return self._templates["txt2img_standard"]
        elif "quality" in (styles or []) or "detailed" in (styles or []):
            return self._templates["txt2img_hires"]

        # Default
        return self._templates["txt2img_standard"]


# =============================================================================
# SINGLETON INSTANCES
# =============================================================================

_compiler: WorkflowCompiler | None = None
_library: TemplateLibrary | None = None
_optimizer: WorkflowOptimizer | None = None


def get_compiler(checkpoints: list[str] | None = None) -> WorkflowCompiler:
    """Get the workflow compiler."""
    global _compiler
    if _compiler is None:
        _compiler = WorkflowCompiler(checkpoints)
    elif checkpoints:
        _compiler.available_checkpoints = checkpoints
    return _compiler


def get_library() -> TemplateLibrary:
    """Get the template library."""
    global _library
    if _library is None:
        _library = TemplateLibrary()
    return _library


def get_optimizer(vram_gb: float = 8.0) -> WorkflowOptimizer:
    """Get the workflow optimizer."""
    global _optimizer
    if _optimizer is None or _optimizer.available_vram_gb != vram_gb:
        _optimizer = WorkflowOptimizer(vram_gb)
    return _optimizer


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================


def compile_workflow(
    prompt: str,
    negative: str = "",
    preset: str = "quality",
    template_id: str = "txt2img_standard",
    **kwargs: Any,
) -> CompiledWorkflow:
    """
    High-level workflow compilation.

    This is the main entry point for simple usage:

        workflow = compile_workflow(
            prompt="a beautiful sunset",
            preset="quality"
        )
    """
    library = get_library()
    compiler = get_compiler()

    template = library.get(template_id)
    if not template:
        template = library.get("txt2img_standard")
    if template is None:
        raise ValueError("Missing standard workflow template")
    params = {
        "prompt": prompt,
        "negative": negative or "ugly, blurry, low quality, distorted",
        **kwargs,
    }

    return compiler.compile(template, params, preset=preset)


def get_preset_info(preset_name: str) -> dict[str, Any] | None:
    """Get information about a preset."""
    return GENERATION_PRESETS.get(preset_name)


def list_presets() -> list[str]:
    """List available preset names."""
    return list(GENERATION_PRESETS.keys())
