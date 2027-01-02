"""Video generation enums, settings, presets, model metadata, and preset recommendation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

__all__ = [
    "VideoModel",
    "VideoFormat",
    "MotionStyle",
    "VideoSettings",
    "VideoModelInfo",
    "VIDEO_PRESETS",
    "VIDEO_MODEL_INFO",
    "get_video_preset",
    "list_video_presets",
    "list_video_models",
    "get_recommended_preset",
]


class VideoModel(str, Enum):
    """Available video generation models."""

    # AnimateDiff family
    ANIMATEDIFF_V2 = "animatediff_v2"
    ANIMATEDIFF_V3 = "animatediff_v3"
    ANIMATEDIFF_LIGHTNING = "animatediff_lightning"

    # Stable Video Diffusion
    SVD = "svd"
    SVD_XT = "svd_xt"

    # CogVideoX
    COGVIDEOX = "cogvideox"

    # Hunyuan Video (Tencent)
    HUNYUAN = "hunyuan"
    HUNYUAN_15 = "hunyuan_15"  # v2.5.0: Hunyuan 1.5 with new encoders
    HUNYUAN_15_FAST = "hunyuan_15_fast"  # v2.5.0: 6-step distilled variant
    HUNYUAN_15_I2V = "hunyuan_15_i2v"  # v2.5.0: Image-to-video variant

    # LTX-Video (Lightricks) - v2.5.0
    LTXV = "ltxv"  # LTX-Video 2 text-to-video
    LTXV_I2V = "ltxv_i2v"  # LTX-Video 2 image-to-video

    # Wan (Alibaba/WaveSpeed) - v2.5.0
    WAN = "wan"  # Wan 2.1/2.2 standard
    WAN_FAST = "wan_fast"  # Wan 2.2 4-step with LoRA
    WAN_I2V = "wan_i2v"  # Wan image-to-video

    # Mochi (Genmo) - v2.5.0
    MOCHI = "mochi"  # Mochi 1 (best text adherence)


class VideoFormat(str, Enum):
    """Output video formats."""

    MP4 = "mp4"
    GIF = "gif"
    WEBM = "webm"
    FRAMES = "frames"


class MotionStyle(str, Enum):
    """Motion intensity presets."""

    STATIC = "static"  # Minimal movement
    SUBTLE = "subtle"  # Gentle, slow movements
    MODERATE = "moderate"  # Normal motion
    DYNAMIC = "dynamic"  # Fast, energetic movement
    EXTREME = "extreme"  # Maximum motion


# =============================================================================
# VIDEO SETTINGS
# =============================================================================


@dataclass
class VideoSettings:
    """Settings for video generation."""

    model: VideoModel = VideoModel.ANIMATEDIFF_V3
    width: int = 512
    height: int = 512
    frames: int = 16
    fps: int = 8
    steps: int = 20
    cfg: float = 7.0
    seed: int = -1
    motion_scale: float = 1.0
    motion_style: MotionStyle = MotionStyle.MODERATE
    checkpoint: str | None = "dreamshaper_8.safetensors"
    format: VideoFormat = VideoFormat.MP4
    interpolate: bool = False  # Use RIFE to double frames

    # v2.5.0: New fields for advanced models
    variant: str | None = None  # Model variant (e.g., "1.3b", "14b", "distilled")
    upscale: bool = False  # Enable super-resolution (Hunyuan 1.5)
    shift: float | None = None  # ModelSamplingSD3 shift override
    precision: str = "fp16"  # Model precision (fp16, fp8, bf16)

    # v3.1.0: video terminator. "vhs" = VHS_VideoCombine (pack, the long-
    # standing default); "core" = CreateVideo -> SaveVideo (no pack needed;
    # SaveVideo's dynamic-combo codec is emitted via the addressing layer).
    # With "core" the output registers in /history under "images" (with an
    # "animated" flag), not "gifs" -- ComfyClient.generate_video handles both.
    output: str = "vhs"

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model.value,
            "width": self.width,
            "height": self.height,
            "frames": self.frames,
            "fps": self.fps,
            "steps": self.steps,
            "cfg": self.cfg,
            "seed": self.seed,
            "motion_scale": self.motion_scale,
            "motion_style": self.motion_style.value,
            "checkpoint": self.checkpoint,
            "format": self.format.value,
            "interpolate": self.interpolate,
            "variant": self.variant,
            "upscale": self.upscale,
            "shift": self.shift,
            "precision": self.precision,
            "output": self.output,
        }


# =============================================================================
# VIDEO PRESETS
# =============================================================================

VIDEO_PRESETS: dict[str, VideoSettings] = {
    # AnimateDiff presets
    "quick": VideoSettings(
        model=VideoModel.ANIMATEDIFF_LIGHTNING,
        width=512,
        height=512,
        frames=16,
        fps=8,
        steps=4,
        cfg=2.0,
        motion_style=MotionStyle.MODERATE,
    ),
    "standard": VideoSettings(
        model=VideoModel.ANIMATEDIFF_V3,
        width=512,
        height=512,
        frames=16,
        fps=8,
        steps=20,
        motion_style=MotionStyle.MODERATE,
    ),
    "quality": VideoSettings(
        model=VideoModel.ANIMATEDIFF_V3,
        width=768,
        height=768,
        frames=24,
        fps=12,
        steps=25,
        motion_style=MotionStyle.MODERATE,
        interpolate=True,
    ),
    "cinematic": VideoSettings(
        model=VideoModel.ANIMATEDIFF_V3,
        width=768,
        height=432,  # 16:9
        frames=32,
        fps=24,
        steps=30,
        motion_style=MotionStyle.SUBTLE,
        interpolate=True,
    ),
    "portrait": VideoSettings(
        model=VideoModel.ANIMATEDIFF_V3,
        width=512,
        height=768,  # 2:3
        frames=24,
        fps=12,
        steps=25,
        motion_style=MotionStyle.SUBTLE,
    ),
    "action": VideoSettings(
        model=VideoModel.ANIMATEDIFF_V3,
        width=512,
        height=512,
        frames=24,
        fps=16,
        steps=25,
        motion_style=MotionStyle.DYNAMIC,
        motion_scale=1.3,
    ),
    # SVD presets (image-to-video)
    "svd_short": VideoSettings(
        model=VideoModel.SVD,
        width=1024,
        height=576,
        frames=14,
        fps=6,
        steps=25,
        checkpoint=None,
    ),
    "svd_long": VideoSettings(
        model=VideoModel.SVD_XT,
        width=1024,
        height=576,
        frames=25,
        fps=6,
        steps=25,
        checkpoint=None,
    ),
    # CogVideoX preset
    "cogvideo": VideoSettings(
        model=VideoModel.COGVIDEOX,
        width=720,
        height=480,
        frames=48,
        fps=8,
        steps=50,
        checkpoint=None,
    ),
    # Hunyuan presets (original)
    "hunyuan": VideoSettings(
        model=VideoModel.HUNYUAN,
        width=1280,
        height=720,
        frames=45,
        fps=15,
        steps=30,
        cfg=6.0,  # embedded guidance (t2v checkpoint is guidance-distilled)
        shift=7.0,
        checkpoint=None,
    ),
    "hunyuan_fast": VideoSettings(
        model=VideoModel.HUNYUAN,
        width=848,
        height=480,
        frames=33,
        fps=15,
        steps=20,
        cfg=6.0,  # embedded guidance (t2v checkpoint is guidance-distilled)
        shift=7.0,
        checkpoint=None,
    ),
    # =========================================================================
    # v2.5.0: NEW VIDEO MODELS
    # =========================================================================
    # Hunyuan Video 1.5 presets (Tencent - improved quality, new encoders)
    "hunyuan15_720p": VideoSettings(
        model=VideoModel.HUNYUAN_15,
        width=1280,
        height=720,
        frames=121,
        fps=24,
        steps=20,
        cfg=6.0,
        shift=9.0,  # Shift for 720p T2V
        checkpoint=None,
    ),
    "hunyuan15_quality": VideoSettings(
        model=VideoModel.HUNYUAN_15,
        width=1280,
        height=720,
        frames=121,
        fps=24,
        steps=50,
        cfg=6.0,
        shift=9.0,
        checkpoint=None,
    ),
    "hunyuan15_fast": VideoSettings(
        model=VideoModel.HUNYUAN_15_FAST,
        width=848,
        height=480,
        frames=81,
        fps=24,
        steps=6,
        cfg=1.0,  # Distilled model uses CFG=1
        shift=5.0,  # 480p distilled shift, per Hunyuan's published table
        variant="distilled",
        checkpoint=None,
    ),
    "hunyuan15_1080p": VideoSettings(
        model=VideoModel.HUNYUAN_15,
        width=1920,
        height=1080,
        frames=121,
        fps=24,
        steps=20,
        cfg=6.0,
        shift=9.0,
        upscale=True,  # Uses super-resolution pipeline
        checkpoint=None,
    ),
    "hunyuan15_i2v": VideoSettings(
        model=VideoModel.HUNYUAN_15_I2V,
        width=848,
        height=480,
        frames=81,
        fps=24,
        steps=20,
        cfg=6.0,
        shift=5.0,  # 480p row of Hunyuan's published shift table
        checkpoint=None,
    ),
    "hunyuan15_i2v_fast": VideoSettings(
        model=VideoModel.HUNYUAN_15_I2V,
        width=848,
        height=480,
        frames=81,
        fps=24,
        steps=6,
        cfg=1.0,  # cfg-distilled i2v checkpoint uses CFG=1
        shift=5.0,
        variant="distilled",
        checkpoint=None,
    ),
    # LTX-Video 2 presets (Lightricks - fast, high quality)
    "ltx_quick": VideoSettings(
        model=VideoModel.LTXV,
        width=768,
        height=512,
        frames=97,
        fps=24,
        steps=20,
        cfg=3.0,  # LTXV uses low CFG
        checkpoint=None,
    ),
    "ltx_standard": VideoSettings(
        model=VideoModel.LTXV,
        width=768,
        height=512,
        frames=97,
        fps=24,
        steps=30,
        cfg=3.0,
        checkpoint=None,
    ),
    "ltx_quality": VideoSettings(
        model=VideoModel.LTXV,
        width=1280,
        height=720,
        frames=97,
        fps=24,
        steps=30,
        cfg=3.0,
        checkpoint=None,
    ),
    # Wan presets (Alibaba - efficient, great quality)
    "wan_1.3b": VideoSettings(
        model=VideoModel.WAN,
        width=832,
        height=480,
        frames=33,
        fps=16,
        steps=30,
        cfg=6.0,
        shift=8.0,  # Wan T2V shift
        variant="1.3b",
        checkpoint=None,
    ),
    "wan_14b": VideoSettings(
        model=VideoModel.WAN,
        width=640,
        height=640,
        frames=81,
        fps=16,
        steps=20,
        cfg=3.5,
        shift=8.0,
        variant="14b",
        precision="fp8",
        checkpoint=None,
    ),
    "wan_fast": VideoSettings(
        model=VideoModel.WAN_FAST,
        width=640,
        height=640,
        frames=81,
        fps=16,
        steps=4,
        cfg=1.0,  # 4-step with LoRA
        shift=5.0,  # Shift=5 for fast mode
        variant="14b_fast",
        checkpoint=None,
    ),
    "wan_quality": VideoSettings(
        model=VideoModel.WAN,
        width=1280,
        height=720,
        frames=81,
        fps=24,
        steps=30,
        cfg=3.5,
        shift=8.0,
        variant="14b",
        precision="fp8",
        checkpoint=None,
    ),
    # Mochi presets (Genmo - best text adherence, EXPERIMENTAL)
    "mochi": VideoSettings(
        model=VideoModel.MOCHI,
        width=848,
        height=480,
        frames=162,
        fps=30,
        steps=64,
        cfg=4.5,
        precision="bf16",
        checkpoint=None,
    ),
    "mochi_short": VideoSettings(
        model=VideoModel.MOCHI,
        width=848,
        height=480,
        frames=81,
        fps=30,
        steps=50,
        cfg=4.5,
        precision="fp8",
        checkpoint=None,
    ),
}


# =============================================================================
# VIDEO MODEL INFO
# =============================================================================


@dataclass
class VideoModelInfo:
    """Information about a video model."""

    id: str
    name: str
    description: str
    model: VideoModel
    text_to_video: bool = True
    image_to_video: bool = False
    min_vram_gb: int = 8
    estimated_time_seconds: int = 30
    max_frames: int = 32
    max_width: int = 768
    max_height: int = 768
    presets: list[str] = field(default_factory=list)
    # Custom node packs this family's workflows depend on. Empty == core only.
    # Every id here is a key of NODE_PACK_INFO.
    requires_packs: list[str] = field(default_factory=list)


VIDEO_MODEL_INFO: dict[str, VideoModelInfo] = {
    "animatediff": VideoModelInfo(
        id="animatediff",
        name="AnimateDiff",
        description="Animate any Stable Diffusion checkpoint. Great balance of quality and speed.",
        model=VideoModel.ANIMATEDIFF_V3,
        text_to_video=True,
        image_to_video=False,
        min_vram_gb=8,
        estimated_time_seconds=30,
        max_frames=32,
        max_width=768,
        max_height=768,
        presets=["quick", "standard", "quality", "cinematic", "portrait", "action"],
        requires_packs=[
            "comfyui-animatediff-evolved",
            "comfyui-frame-interpolation",  # only when interpolate=True
            "comfyui-videohelpersuite",
        ],
    ),
    "animatediff_lightning": VideoModelInfo(
        id="animatediff_lightning",
        name="AnimateDiff Lightning",
        description="Ultra-fast 4-step video generation. Lower quality but very quick.",
        model=VideoModel.ANIMATEDIFF_LIGHTNING,
        text_to_video=True,
        image_to_video=False,
        min_vram_gb=6,
        estimated_time_seconds=10,
        max_frames=24,
        max_width=768,
        max_height=768,
        presets=["quick"],
        requires_packs=["comfyui-animatediff-evolved", "comfyui-videohelpersuite"],
    ),
    "svd": VideoModelInfo(
        id="svd",
        name="Stable Video Diffusion",
        description="Generate video from a single image. High quality motion.",
        model=VideoModel.SVD_XT,
        text_to_video=False,
        image_to_video=True,
        min_vram_gb=12,
        estimated_time_seconds=60,
        max_frames=25,
        max_width=1024,
        max_height=576,
        presets=["svd_short", "svd_long"],
        requires_packs=["comfyui-videohelpersuite"],
    ),
    "cogvideo": VideoModelInfo(
        id="cogvideo",
        name="CogVideoX",
        description="High quality text-to-video with longer durations.",
        model=VideoModel.COGVIDEOX,
        text_to_video=True,
        image_to_video=False,
        min_vram_gb=16,
        estimated_time_seconds=120,
        max_frames=48,
        max_width=720,
        max_height=480,
        presets=["cogvideo"],
        requires_packs=["comfyui-cogvideoxwrapper", "comfyui-videohelpersuite"],
    ),
    "hunyuan": VideoModelInfo(
        id="hunyuan",
        name="Hunyuan Video",
        description="State-of-the-art text-to-video from Tencent. Best quality, needs 24GB+ VRAM.",
        model=VideoModel.HUNYUAN,
        text_to_video=True,
        image_to_video=False,
        min_vram_gb=24,
        estimated_time_seconds=180,
        max_frames=45,
        max_width=1280,
        max_height=720,
        presets=["hunyuan", "hunyuan_fast"],
        requires_packs=[
            "comfyui-frame-interpolation",  # only when interpolate=True
            "comfyui-videohelpersuite",
        ],
    ),
    # =========================================================================
    # v2.5.0: NEW VIDEO MODEL INFO
    # =========================================================================
    "hunyuan_15": VideoModelInfo(
        id="hunyuan_15",
        name="Hunyuan Video 1.5",
        description="Improved Hunyuan with new encoders (Qwen 2.5 VL + ByT5). 720p/1080p via SR.",
        model=VideoModel.HUNYUAN_15,
        text_to_video=True,
        image_to_video=True,
        min_vram_gb=14,
        estimated_time_seconds=120,
        max_frames=121,
        max_width=1920,
        max_height=1080,
        presets=[
            "hunyuan15_720p",
            "hunyuan15_quality",
            "hunyuan15_fast",
            "hunyuan15_1080p",
            "hunyuan15_i2v",
            "hunyuan15_i2v_fast",
        ],
        requires_packs=["comfyui-videohelpersuite"],
    ),
    "ltxv": VideoModelInfo(
        id="ltxv",
        name="LTX-Video 2",
        description="Lightricks fast video model. Up to 4K, excellent quality/speed ratio.",
        model=VideoModel.LTXV,
        text_to_video=True,
        image_to_video=True,
        min_vram_gb=12,
        estimated_time_seconds=30,
        max_frames=97,
        max_width=1920,
        max_height=1080,
        presets=["ltx_quick", "ltx_standard", "ltx_quality"],
        requires_packs=["comfyui-videohelpersuite"],
    ),
    "wan": VideoModelInfo(
        id="wan",
        name="Wan 2.1/2.2",
        description="Alibaba MoE video model. 1.3B efficient or 14B high-quality variants.",
        model=VideoModel.WAN,
        text_to_video=True,
        image_to_video=True,
        min_vram_gb=6,  # 1.3B variant
        estimated_time_seconds=90,
        max_frames=81,
        max_width=1280,
        max_height=720,
        presets=["wan_1.3b", "wan_14b", "wan_fast", "wan_quality"],
        requires_packs=["comfyui-videohelpersuite"],
    ),
    "mochi": VideoModelInfo(
        id="mochi",
        name="Mochi 1",
        description="Genmo 10B model. Best text adherence, 480p@30fps. Requires 12GB+ VRAM.",
        model=VideoModel.MOCHI,
        text_to_video=True,
        image_to_video=False,
        min_vram_gb=12,
        estimated_time_seconds=180,
        max_frames=162,
        max_width=848,
        max_height=480,
        presets=["mochi", "mochi_short"],
        requires_packs=["comfyui-videohelpersuite"],
    ),
}


# =============================================================================


def get_video_preset(name: str) -> VideoSettings | None:
    """Get a video preset by name."""
    return VIDEO_PRESETS.get(name)


def list_video_presets() -> list[str]:
    """List available video preset names."""
    return list(VIDEO_PRESETS.keys())


def list_video_models() -> dict[str, VideoModelInfo]:
    """List available video models with their info."""
    return VIDEO_MODEL_INFO.copy()


_FAST_PRESET_ORDER: tuple[str, ...] = (
    "quick",
    "wan_fast",
    "hunyuan15_fast",
    "ltx_quick",
    "wan_1.3b",
)
_BEST_PRESET_ORDER: tuple[str, ...] = (
    "hunyuan15_quality",
    "mochi",
    "hunyuan15_720p",
    "wan_quality",
    "ltx_quality",
    "hunyuan",
    "quality",
    "cinematic",
)
_CINEMATIC_PRESET_ORDER: tuple[str, ...] = ("hunyuan15_720p", "ltx_quality", "cinematic")
_DEFAULT_PRESET_ORDER: tuple[str, ...] = ("ltx_standard", "wan_1.3b", "standard")


def _vram_candidate_presets(vram_gb: float) -> list[str]:
    if vram_gb < 12:
        return ["wan_1.3b", "ltx_quick", "quick", "standard", "portrait", "action"]
    if vram_gb < 16:
        return [
            "ltx_standard",
            "ltx_quality",
            "wan_14b",
            "mochi_short",
            "standard",
            "quality",
            "cinematic",
            "portrait",
            "action",
        ]
    if vram_gb < 24:
        return [
            "hunyuan15_720p",
            "hunyuan15_fast",
            "ltx_quality",
            "wan_quality",
            "wan_fast",
            "quality",
            "cinematic",
            "svd_short",
            "svd_long",
            "cogvideo",
        ]
    return list(VIDEO_PRESETS.keys())


def _first_in_candidates(order: tuple[str, ...], candidates: list[str]) -> str | None:
    for preset in order:
        if preset in candidates:
            return preset
    return None


def _select_preset_for_intent(intent: str, candidates: list[str]) -> str | None:
    if intent in ("portrait", "character", "person"):
        return "portrait" if "portrait" in candidates else None
    if intent in ("landscape", "scene", "environment", "cinematic", "film"):
        return _first_in_candidates(_CINEMATIC_PRESET_ORDER, candidates)
    if intent in ("action", "dynamic", "motion"):
        return _first_in_candidates(("action", "ltx_standard"), candidates)
    return None


def get_recommended_preset(
    intent: str = "general", quality: str = "standard", vram_gb: float = 8.0
) -> str:
    """
    Get recommended video preset based on intent and hardware.

    v2.5.0: Updated with new models (LTX, Wan, Hunyuan 1.5)
    """
    if vram_gb < 8:
        return "quick" if quality == "fast" else "wan_1.3b"

    candidates = _vram_candidate_presets(vram_gb)
    if quality == "fast":
        return _first_in_candidates(_FAST_PRESET_ORDER, candidates) or candidates[0]
    if quality == "best":
        match = _first_in_candidates(_BEST_PRESET_ORDER, candidates)
        if match:
            return match

    intent_match = _select_preset_for_intent(intent, candidates)
    if intent_match:
        return intent_match
    return _first_in_candidates(_DEFAULT_PRESET_ORDER, candidates) or (
        candidates[0] if candidates else "standard"
    )
