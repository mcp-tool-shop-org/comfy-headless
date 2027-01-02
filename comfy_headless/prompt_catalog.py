"""Prompt sanitization, caching, A/B testing, few-shot examples, and keyword catalogs."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .config import settings
from .logging_config import get_logger

logger = get_logger(__name__)


def sanitize_prompt(prompt: str, max_length: int = 2000) -> str:
    """Sanitize user prompt to prevent injection attacks."""
    if not prompt:
        return ""

    prompt = prompt[:max_length]
    prompt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", prompt)

    # Filter potential injection patterns
    injection_patterns = [
        r"(?i)ignore\s+(previous|all|above)\s+instructions?",
        r"(?i)system\s*:\s*",
        r"(?i)assistant\s*:\s*",
        r"(?i)user\s*:\s*",
        r"(?i)<\|.*?\|>",
        r"(?i)\[INST\]",
        r"(?i)\[/INST\]",
    ]

    for pattern in injection_patterns:
        prompt = re.sub(pattern, "", prompt)

    return prompt.strip()


# =============================================================================
# DATA CLASSES
# =============================================================================


@dataclass
class PromptAnalysis:
    """Result of analyzing a user prompt."""

    original: str
    intent: str = "general"
    subjects: list[str] = field(default_factory=list)
    styles: list[str] = field(default_factory=list)
    mood: str = "neutral"
    complexity: float = 0.5
    suggested_aspect: str = "square"
    suggested_workflow: str = "txt2img_standard"
    suggested_preset: str = "quality"
    confidence: float = 0.5


@dataclass
class EnhancedPrompt:
    """Result of enhancing a prompt."""

    original: str
    enhanced: str
    negative: str
    additions: list[str] = field(default_factory=list)
    reasoning: str = ""
    # v2.4: Added versioning support
    version: str = "1.0.0"
    prompt_hash: str = ""
    created_at: float = field(default_factory=time.time)


# =============================================================================
# PROMPT CACHING (2026 Best Practice: LRU with OrderedDict)
# =============================================================================


class PromptCache:
    """
    Cache for prompt analysis and enhancement results.

    Based on 2026 best practices:
    - LRU eviction using OrderedDict (O(1) instead of O(n))
    - TTL-based expiration
    - Hash-based deduplication
    - Move-to-end on access for true LRU behavior
    """

    def __init__(self, max_size: int = 500, ttl_seconds: int = 600) -> None:
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        # Use OrderedDict for O(1) LRU eviction
        from collections import OrderedDict

        self._analysis_cache: OrderedDict[str, tuple[PromptAnalysis, float]] = OrderedDict()
        self._enhancement_cache: OrderedDict[str, tuple[EnhancedPrompt, float]] = OrderedDict()

    def _hash_prompt(self, prompt: str, style: str = "") -> str:
        """Create cache key from prompt."""
        content = f"{prompt.lower().strip()}:{style}"
        return hashlib.md5(content.encode()).hexdigest()[:12]

    def get_analysis(self, prompt: str) -> PromptAnalysis | None:
        """Get cached analysis if valid."""
        key = self._hash_prompt(prompt)
        if key not in self._analysis_cache:
            return None

        analysis, timestamp = self._analysis_cache[key]
        if time.time() - timestamp > self.ttl_seconds:
            del self._analysis_cache[key]
            return None

        # Move to end (most recently used)
        self._analysis_cache.move_to_end(key)
        logger.debug(f"Analysis cache hit: {key}")
        return analysis

    def set_analysis(self, prompt: str, analysis: PromptAnalysis) -> None:
        """Cache analysis result."""
        key = self._hash_prompt(prompt)
        self._evict_if_full()
        self._analysis_cache[key] = (analysis, time.time())
        self._analysis_cache.move_to_end(key)

    def get_enhancement(self, prompt: str, style: str) -> EnhancedPrompt | None:
        """Get cached enhancement if valid."""
        key = self._hash_prompt(prompt, style)
        if key not in self._enhancement_cache:
            return None

        enhanced, timestamp = self._enhancement_cache[key]
        if time.time() - timestamp > self.ttl_seconds:
            del self._enhancement_cache[key]
            return None

        # Move to end (most recently used)
        self._enhancement_cache.move_to_end(key)
        logger.debug(f"Enhancement cache hit: {key}")
        return enhanced

    def set_enhancement(self, prompt: str, style: str, enhanced: EnhancedPrompt) -> None:
        """Cache enhancement result."""
        key = self._hash_prompt(prompt, style)
        self._evict_if_full()
        self._enhancement_cache[key] = (enhanced, time.time())
        self._enhancement_cache.move_to_end(key)

    def _evict_if_full(self) -> None:
        """Evict oldest (LRU) entries if cache is full. O(1) operation."""
        total = len(self._analysis_cache) + len(self._enhancement_cache)
        while total >= self.max_size:
            # Evict from whichever cache is larger (pop first = oldest/LRU)
            if len(self._analysis_cache) >= len(self._enhancement_cache):
                if self._analysis_cache:
                    self._analysis_cache.popitem(last=False)  # O(1) pop oldest
            else:
                if self._enhancement_cache:
                    self._enhancement_cache.popitem(last=False)  # O(1) pop oldest
            total = len(self._analysis_cache) + len(self._enhancement_cache)

    def clear(self) -> None:
        """Clear all caches."""
        self._analysis_cache.clear()
        self._enhancement_cache.clear()

    def stats(self) -> dict[str, Any]:
        """Get cache statistics."""
        return {
            "analysis_entries": len(self._analysis_cache),
            "enhancement_entries": len(self._enhancement_cache),
            "max_size": self.max_size,
            "ttl_seconds": self.ttl_seconds,
        }


# Global cache instance
_prompt_cache = PromptCache()


def get_prompt_cache() -> PromptCache:
    """Get the global prompt cache."""
    return _prompt_cache


# =============================================================================
# PROMPT VERSIONING AND A/B TESTING (2026 Best Practice)
# =============================================================================


@dataclass
class PromptVersion:
    """
    A versioned prompt variant for A/B testing.

    Supports comparing different enhancement strategies.
    """

    id: str
    prompt: str
    version: str
    variant: str  # e.g., "A", "B", "control"
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "prompt": self.prompt,
            "version": self.version,
            "variant": self.variant,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }


class PromptABTester:
    """
    A/B testing for prompt enhancement strategies.

    Usage:
        tester = PromptABTester()
        tester.register_variant("A", enhance_v1)
        tester.register_variant("B", enhance_v2)
        result = tester.get_variant(prompt)  # Returns "A" or "B"
    """

    def __init__(self, traffic_split: dict[str, float] | None = None) -> None:
        """
        Initialize A/B tester.

        Args:
            traffic_split: e.g., {"A": 0.9, "B": 0.1} for 90/10 split
        """
        self.traffic_split = traffic_split or {"A": 0.5, "B": 0.5}
        self._variants: dict[str, Any] = {}
        self._results: list[dict[str, Any]] = []

    def register_variant(self, name: str, enhancer: Any) -> None:
        """Register an enhancement variant."""
        self._variants[name] = enhancer

    def get_variant(self, prompt: str) -> str:
        """
        Get variant for a prompt based on traffic split.

        Uses deterministic hashing for consistency.
        """
        # Hash prompt for deterministic assignment
        h = int(hashlib.md5(prompt.encode()).hexdigest(), 16)
        threshold = h % 100 / 100.0

        cumulative = 0.0
        for variant, weight in self.traffic_split.items():
            cumulative += weight
            if threshold < cumulative:
                return variant

        return list(self.traffic_split.keys())[0]

    def record_result(
        self, prompt: str, variant: str, success: bool, metrics: dict[str, Any] | None = None
    ) -> None:
        """Record A/B test result for analysis."""
        self._results.append(
            {
                "prompt_hash": hashlib.md5(prompt.encode()).hexdigest()[:8],
                "variant": variant,
                "success": success,
                "metrics": metrics or {},
                "timestamp": time.time(),
            }
        )

    def get_results_summary(self) -> dict[str, Any]:
        """Get summary of A/B test results."""
        summary = {}
        for variant in self.traffic_split:
            variant_results = [r for r in self._results if r["variant"] == variant]
            if variant_results:
                success_count = sum(1 for r in variant_results if r["success"])
                summary[variant] = {
                    "total": len(variant_results),
                    "success": success_count,
                    "success_rate": success_count / len(variant_results),
                }
            else:
                summary[variant] = {"total": 0, "success": 0, "success_rate": 0.0}
        return summary


# =============================================================================
# FEW-SHOT EXAMPLES (2026 Best Practice: Context engineering)
# =============================================================================

FEW_SHOT_ENHANCEMENT_EXAMPLES = [
    {
        "input": "a cat",
        "output": "a fluffy orange cat with bright green eyes, sitting gracefully, soft natural lighting, highly detailed fur texture, professional pet photography",
        "style": "detailed",
    },
    {
        "input": "sunset",
        "output": "a breathtaking golden sunset over calm ocean waters, dramatic clouds with orange and purple hues, god rays breaking through, cinematic composition, 8k photography",
        "style": "detailed",
    },
    {
        "input": "portrait of a woman",
        "output": "portrait of an elegant woman, soft rembrandt lighting, detailed skin texture, expressive eyes, shallow depth of field, professional studio photography",
        "style": "balanced",
    },
    {
        "input": "cyberpunk city",
        "output": "neon-lit cyberpunk cityscape at night, rain-slicked streets, holographic advertisements, towering skyscrapers, cinematic atmosphere, blade runner style",
        "style": "creative",
    },
]


def _load_custom_few_shot_examples() -> list[dict[str, str]]:
    """Load custom few-shot examples from config path if specified."""
    from pathlib import Path

    path = settings.ollama.few_shot_examples_path
    if not path:
        return []

    try:
        p = Path(path)
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                examples = json.load(f)
                if isinstance(examples, list):
                    logger.debug(f"Loaded {len(examples)} custom few-shot examples from {path}")
                    return examples
    except Exception as e:
        logger.warning(f"Failed to load custom few-shot examples from {path}: {e}")

    return []


# Cache for custom examples
_custom_few_shot_examples: list[dict[str, str]] | None = None


def get_few_shot_examples() -> list[dict[str, str]]:
    """Get all few-shot examples (custom + built-in)."""
    global _custom_few_shot_examples
    if _custom_few_shot_examples is None:
        _custom_few_shot_examples = _load_custom_few_shot_examples()

    # Custom examples take priority, then built-in
    return _custom_few_shot_examples + FEW_SHOT_ENHANCEMENT_EXAMPLES


def get_few_shot_prompt(style: str = "balanced") -> str:
    """
    Generate few-shot prompt examples for meta-prompting.

    Based on 2026 best practice: provide examples to guide LLM.
    Supports custom examples via COMFY_HEADLESS_OLLAMA__FEW_SHOT_EXAMPLES_PATH.
    """
    all_examples = get_few_shot_examples()
    examples = [e for e in all_examples if e.get("style") == style]
    if not examples:
        examples = all_examples[:2]

    prompt_parts = ["Here are examples of prompt enhancement:\n"]
    for ex in examples:
        prompt_parts.append(f"Input: {ex['input']}")
        prompt_parts.append(f"Output: {ex['output']}\n")

    return "\n".join(prompt_parts)


# =============================================================================
# CHAIN-OF-THOUGHT PROMPTS (2026 Best Practice)
# =============================================================================

CHAIN_OF_THOUGHT_TEMPLATE = """Analyze this image prompt step by step:

Prompt: {prompt}

Step 1 - Identify the main subject:
Step 2 - Detect the intended style (photo, anime, painting, etc.):
Step 3 - Determine the mood/atmosphere:
Step 4 - List missing visual details:
Step 5 - Enhanced prompt:

Output only the enhanced prompt on the last line."""


# =============================================================================
# INTENT KEYWORDS (Comprehensive)
# =============================================================================

INTENT_KEYWORDS = {
    "portrait": [
        "portrait",
        "face",
        "headshot",
        "person",
        "man",
        "woman",
        "girl",
        "boy",
        "character",
        "bust",
        "close-up",
        "closeup",
        "selfie",
        "profile",
        "model",
        "beauty",
        "mugshot",
        "id photo",
        "passport",
        "professional photo",
        "actor",
        "actress",
        "celebrity",
        "influencer",
        "eyes",
        "lips",
    ],
    "landscape": [
        "landscape",
        "scenery",
        "vista",
        "panorama",
        "mountain",
        "forest",
        "ocean",
        "beach",
        "city",
        "cityscape",
        "skyline",
        "nature",
        "outdoor",
        "environment",
        "horizon",
        "valley",
        "desert",
        "jungle",
        "countryside",
        "field",
        "meadow",
        "river",
        "lake",
        "waterfall",
        "sunset",
        "sunrise",
        "night sky",
        "aurora",
    ],
    "character": [
        "character",
        "warrior",
        "knight",
        "wizard",
        "mage",
        "hero",
        "villain",
        "anime",
        "manga",
        "fantasy",
        "rpg",
        "game character",
        "oc",
        "original character",
        "adventurer",
        "paladin",
        "rogue",
        "assassin",
        "samurai",
        "ninja",
        "pirate",
        "soldier",
        "commander",
        "princess",
        "prince",
        "queen",
        "king",
        "elf",
        "dwarf",
        "full body",
        "standing",
        "action pose",
        "dynamic pose",
    ],
    "scene": [
        "scene",
        "action",
        "battle",
        "fight",
        "dancing",
        "walking",
        "sitting",
        "standing",
        "running",
        "flying",
        "dramatic",
        "epic",
        "moment",
        "event",
        "celebration",
        "ceremony",
        "meeting",
        "conversation",
        "chase",
        "escape",
        "exploration",
        "discovery",
        "journey",
        "quest",
        "confrontation",
        "duel",
    ],
    "object": [
        "product",
        "item",
        "object",
        "food",
        "car",
        "vehicle",
        "weapon",
        "sword",
        "still life",
        "macro",
        "detail",
        "jewelry",
        "watch",
        "phone",
        "gadget",
        "furniture",
        "clothing",
        "fashion",
        "accessory",
        "tool",
        "instrument",
        "bottle",
        "glass",
        "cup",
        "plate",
        "book",
        "flower",
        "plant",
        "fruit",
    ],
    "abstract": [
        "abstract",
        "pattern",
        "texture",
        "fractal",
        "geometric",
        "surreal",
        "psychedelic",
        "trippy",
        "dream",
        "concept",
        "symbolic",
        "metaphor",
        "kaleidoscope",
        "mandala",
        "spiral",
        "wave",
        "flow",
        "energy",
        "aura",
        "vortex",
        "portal",
        "dimension",
        "cosmic",
        "infinite",
        "void",
    ],
    "architecture": [
        "building",
        "architecture",
        "interior",
        "room",
        "house",
        "castle",
        "temple",
        "church",
        "modern",
        "ancient",
        "ruins",
        "palace",
        "mansion",
        "skyscraper",
        "tower",
        "bridge",
        "monument",
        "statue",
        "cathedral",
        "mosque",
        "pagoda",
        "fortress",
        "bunker",
        "station",
        "airport",
    ],
    "creature": [
        "creature",
        "monster",
        "beast",
        "animal",
        "dragon",
        "phoenix",
        "unicorn",
        "griffin",
        "hydra",
        "kraken",
        "leviathan",
        "chimera",
        "cerberus",
        "pegasus",
        "dinosaur",
        "alien",
        "mutant",
        "kaiju",
        "titan",
        "colossus",
        "golem",
        "cat",
        "dog",
        "wolf",
        "lion",
        "tiger",
        "bear",
        "bird",
        "eagle",
    ],
}


# =============================================================================
# STYLE KEYWORDS (Comprehensive)
# =============================================================================

STYLE_KEYWORDS = {
    "photorealistic": [
        "photo",
        "photograph",
        "photorealistic",
        "realistic",
        "real",
        "raw",
        "dslr",
        "canon",
        "nikon",
        "sony",
        "35mm",
        "85mm",
        "50mm",
        "camera",
        "lens",
        "f/1.4",
        "f/2.8",
        "bokeh",
        "depth of field",
        "dof",
        "sharp",
        "crisp",
        "natural lighting",
        "studio lighting",
        "flash",
        "softbox",
        "reflector",
    ],
    "anime": [
        "anime",
        "manga",
        "waifu",
        "kawaii",
        "chibi",
        "cel shaded",
        "2d",
        "japanese",
        "light novel",
        "visual novel",
        "ghibli",
        "makoto shinkai",
        "kyoto animation",
        "trigger",
        "ufotable",
        "mappa",
        "wit studio",
        "shonen",
        "shoujo",
        "seinen",
        "isekai",
        "slice of life",
        "moe",
    ],
    "artistic": [
        "painting",
        "oil painting",
        "watercolor",
        "acrylic",
        "impressionist",
        "expressionist",
        "art nouveau",
        "baroque",
        "renaissance",
        "classical",
        "van gogh",
        "monet",
        "rembrandt",
        "picasso",
        "dali",
        "klimt",
        "mucha",
        "gouache",
        "pastel",
        "charcoal",
        "sketch",
        "drawing",
        "illustration",
    ],
    "digital_art": [
        "digital art",
        "cg",
        "3d render",
        "blender",
        "unreal engine",
        "octane",
        "ray tracing",
        "artstation",
        "deviantart",
        "concept art",
        "keyshot",
        "vray",
        "cinema 4d",
        "maya",
        "zbrush",
        "substance painter",
        "houdini",
        "cgi",
        "vfx",
        "matte painting",
        "environment art",
        "character design",
    ],
    "cinematic": [
        "cinematic",
        "movie",
        "film",
        "hollywood",
        "dramatic lighting",
        "volumetric",
        "atmospheric",
        "moody",
        "epic",
        "blockbuster",
        "imax",
        "anamorphic",
        "widescreen",
        "film grain",
        "color grading",
        "lut",
        "cinematography",
        "director",
        "movie still",
        "film still",
    ],
    "fantasy": [
        "fantasy",
        "magical",
        "mystical",
        "ethereal",
        "enchanted",
        "fairy tale",
        "mythology",
        "dragon",
        "elf",
        "dwarf",
        "tolkien",
        "dungeons and dragons",
        "world of warcraft",
        "elder scrolls",
        "dark souls",
        "witcher",
        "lotr",
        "hogwarts",
        "narnia",
        "middle earth",
        "fae",
        "faerie",
        "mythical",
    ],
    "scifi": [
        "sci-fi",
        "scifi",
        "science fiction",
        "futuristic",
        "cyberpunk",
        "steampunk",
        "dieselpunk",
        "solarpunk",
        "biopunk",
        "space",
        "alien",
        "robot",
        "mech",
        "android",
        "cyborg",
        "neon",
        "hologram",
        "laser",
        "star wars",
        "star trek",
        "blade runner",
        "ghost in the shell",
        "akira",
    ],
    "horror": [
        "horror",
        "dark",
        "gothic",
        "creepy",
        "scary",
        "nightmare",
        "grim",
        "sinister",
        "ominous",
        "evil",
        "demon",
        "zombie",
        "ghost",
        "spirit",
        "haunted",
        "cursed",
        "occult",
        "lovecraft",
        "eldritch",
        "cosmic horror",
        "body horror",
        "psychological horror",
        "slasher",
        "gore",
        "blood",
    ],
    "minimalist": [
        "minimalist",
        "minimal",
        "simple",
        "clean",
        "modern",
        "sleek",
        "geometric",
        "flat",
        "negative space",
        "white space",
        "swiss design",
        "bauhaus",
        "scandinavian",
        "japanese",
        "zen",
        "muji",
    ],
}


# =============================================================================
# MOOD KEYWORDS
# =============================================================================

MOOD_KEYWORDS = {
    "dramatic": [
        "dramatic",
        "intense",
        "powerful",
        "epic",
        "grand",
        "majestic",
        "imposing",
        "striking",
    ],
    "peaceful": [
        "peaceful",
        "calm",
        "serene",
        "tranquil",
        "relaxing",
        "gentle",
        "soothing",
        "quiet",
    ],
    "dark": [
        "dark",
        "moody",
        "ominous",
        "sinister",
        "gloomy",
        "mysterious",
        "shadowy",
        "foreboding",
    ],
    "bright": ["bright", "cheerful", "happy", "joyful", "vibrant", "lively", "colorful", "sunny"],
    "romantic": [
        "romantic",
        "love",
        "passionate",
        "intimate",
        "tender",
        "soft",
        "sensual",
        "amorous",
    ],
    "melancholic": [
        "melancholic",
        "sad",
        "lonely",
        "nostalgic",
        "wistful",
        "bittersweet",
        "somber",
    ],
    "energetic": [
        "energetic",
        "dynamic",
        "action",
        "motion",
        "fast",
        "explosive",
        "intense",
        "powerful",
    ],
    "ethereal": [
        "ethereal",
        "dreamy",
        "mystical",
        "otherworldly",
        "magical",
        "surreal",
        "heavenly",
    ],
    "cozy": ["cozy", "warm", "comfortable", "homey", "snug", "inviting", "intimate", "rustic"],
    "epic": [
        "epic",
        "legendary",
        "heroic",
        "monumental",
        "grandiose",
        "spectacular",
        "awe-inspiring",
    ],
}


# =============================================================================
# STYLE-SPECIFIC BOOSTERS
# =============================================================================

STYLE_QUALITY_BOOSTERS = {
    "photorealistic": [
        "8k uhd",
        "hyperrealistic",
        "photorealism",
        "ultra detailed photograph",
        "professional photography",
        "award winning photo",
        "national geographic",
    ],
    "anime": [
        "best quality anime",
        "detailed anime art",
        "beautiful anime style",
        "key visual",
        "official art",
        "clean lineart",
        "vibrant colors",
    ],
    "artistic": [
        "masterpiece painting",
        "museum quality",
        "fine art",
        "exhibition piece",
        "gallery artwork",
        "traditional media",
        "brush strokes visible",
    ],
    "digital_art": [
        "trending on artstation",
        "cgsociety",
        "8k render",
        "unreal engine 5",
        "octane render",
        "ray traced",
        "global illumination",
        "subsurface scattering",
    ],
    "cinematic": [
        "cinematic lighting",
        "film still",
        "movie scene",
        "dramatic composition",
        "volumetric lighting",
        "god rays",
        "lens flare",
        "motion blur",
    ],
    "fantasy": [
        "epic fantasy art",
        "magic atmosphere",
        "enchanted",
        "mythical",
        "legendary",
        "ancient magic",
        "mystical aura",
        "fantasy illustration",
    ],
    "scifi": [
        "sci-fi concept art",
        "futuristic design",
        "advanced technology",
        "cybernetic",
        "neon lights",
        "holographic",
        "chrome",
        "metallic",
    ],
    "horror": [
        "unsettling atmosphere",
        "creepy lighting",
        "dark shadows",
        "ominous presence",
        "eerie fog",
        "nightmare fuel",
        "disturbing",
    ],
}


# =============================================================================
# STYLE-SPECIFIC NEGATIVES
# =============================================================================

STYLE_NEGATIVES = {
    "photorealistic": [
        "cartoon",
        "anime",
        "illustration",
        "painting",
        "drawing",
        "sketch",
        "cgi",
        "3d render",
        "digital art",
        "artistic",
        "stylized",
        "unrealistic",
    ],
    "anime": [
        "realistic",
        "photorealistic",
        "3d",
        "photograph",
        "western",
        "disney",
        "pixar",
        "dreamworks",
        "uncanny valley",
        "hyperrealistic",
    ],
    "artistic": [
        "photorealistic",
        "photograph",
        "3d render",
        "cgi",
        "digital",
        "modern",
        "minimalist",
        "flat design",
        "vector",
        "clipart",
    ],
    "digital_art": [
        "traditional media",
        "oil painting",
        "watercolor",
        "sketch",
        "pencil",
        "charcoal",
        "crayon",
        "pastel",
        "messy",
        "rough",
    ],
    "cinematic": [
        "amateur",
        "home video",
        "low budget",
        "tv show",
        "sitcom",
        "documentary",
        "news footage",
        "security camera",
        "webcam",
    ],
    "fantasy": [
        "modern",
        "contemporary",
        "realistic",
        "mundane",
        "ordinary",
        "scientific",
        "technological",
        "urban",
        "industrial",
    ],
    "scifi": [
        "medieval",
        "ancient",
        "primitive",
        "magical",
        "fantasy",
        "steampunk",
        "low tech",
        "organic",
        "natural",
        "rustic",
    ],
    "horror": [
        "cheerful",
        "happy",
        "bright",
        "colorful",
        "cute",
        "kawaii",
        "wholesome",
        "family friendly",
        "cartoonish",
        "comedic",
    ],
}


# =============================================================================
# BASE NEGATIVE PROMPTS
# =============================================================================

NEGATIVE_DEFAULTS = [
    "ugly",
    "blurry",
    "low quality",
    "distorted",
    "deformed",
    "disfigured",
    "bad anatomy",
    "watermark",
    "signature",
    "text",
    "error",
    "cropped",
    "worst quality",
    "low resolution",
    "jpeg artifacts",
    "duplicate",
    "mutated",
    "out of frame",
    "extra limbs",
    "cloned face",
    "poorly drawn",
    "malformed",
    "missing limbs",
    "floating limbs",
]

QUALITY_BOOSTERS = [
    "masterpiece",
    "best quality",
    "highly detailed",
    "sharp focus",
    "professional",
    "stunning",
    "beautiful",
    "intricate details",
    "ultra detailed",
    "high resolution",
]


# =============================================================================
# PROMPT INTELLIGENCE ENGINE
# =============================================================================
