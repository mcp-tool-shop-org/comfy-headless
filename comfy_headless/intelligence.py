"""
Comfy Headless - Prompt Intelligence Engine
============================================

AI-powered prompt analysis, enhancement, and workflow recommendation.
Makes image generation accessible by understanding user intent.

Features:
- Intent detection (portrait, landscape, character, etc.)
- Style detection (photorealistic, anime, cinematic, etc.)
- Mood analysis
- Smart prompt enhancement
- Style-specific negative prompt generation
- Workflow recommendation based on analysis

v2.4.0 Enhancements (2026 Best Practices):
- Meta-prompting: Use LLM to improve prompts
- Prompt caching with prefix-based optimization
- Chain-of-thought reasoning for complex prompts
- Few-shot examples for better enhancement
- Prompt versioning and A/B testing support
- Structured input/output (JSON mode)
"""

from __future__ import annotations

import hashlib
import re
from typing import Literal

import httpx

from .config import settings
from .logging_config import get_logger
from .prompt_catalog import (
    CHAIN_OF_THOUGHT_TEMPLATE,
    FEW_SHOT_ENHANCEMENT_EXAMPLES,
    INTENT_KEYWORDS,
    MOOD_KEYWORDS,
    NEGATIVE_DEFAULTS,
    QUALITY_BOOSTERS,
    STYLE_KEYWORDS,
    STYLE_NEGATIVES,
    STYLE_QUALITY_BOOSTERS,
    EnhancedPrompt,
    PromptABTester,
    PromptAnalysis,
    PromptCache,
    PromptVersion,
    _custom_few_shot_examples,  # noqa: F401
    _load_custom_few_shot_examples,  # noqa: F401
    _prompt_cache,  # noqa: F401
    get_few_shot_examples,
    get_few_shot_prompt,
    get_prompt_cache,
    sanitize_prompt,
)
from .retry import get_circuit_breaker

logger = get_logger(__name__)

__all__ = [
    # Main classes
    "PromptIntelligence",
    "PromptAnalysis",
    "EnhancedPrompt",
    # Caching
    "PromptCache",
    "get_prompt_cache",
    # A/B Testing
    "PromptVersion",
    "PromptABTester",
    # Few-shot
    "FEW_SHOT_ENHANCEMENT_EXAMPLES",
    "get_few_shot_prompt",
    "get_few_shot_examples",
    "CHAIN_OF_THOUGHT_TEMPLATE",
    # Convenience functions
    "get_intelligence",
    "analyze_prompt",
    "enhance_prompt",
    "quick_enhance",
    "sanitize_prompt",
]


class PromptIntelligence:
    """
    AI-powered prompt analysis and enhancement.

    This is the core of making image generation accessible - it understands
    what users want and helps them express it better.

    v2.4 Enhancements:
    - Caching for analysis and enhancement results
    - Few-shot prompting for better AI enhancement
    - Chain-of-thought reasoning
    - Meta-prompting support
    """

    def __init__(
        self,
        ollama_url: str | None = None,
        model: str | None = None,
        use_cache: bool = True,
        use_few_shot: bool = False,  # v2.5: Default to False for concise output
        verbose: bool = False,  # v2.5: New flag for verbose AI responses
    ) -> None:
        self.ollama_url = ollama_url or settings.ollama.url
        self.model = model or settings.ollama.model
        self._client: httpx.Client | None = None
        self._circuit = get_circuit_breaker("ollama")
        # v2.4: Caching and few-shot support
        self.use_cache = use_cache
        self.use_few_shot = use_few_shot
        self.verbose = verbose  # v2.5: Controls prompt length
        self._cache = get_prompt_cache()

        logger.debug(
            "PromptIntelligence initialized",
            extra={"ollama_url": self.ollama_url, "model": self.model},
        )

    def _get_client(self) -> httpx.Client:
        """Get HTTP client with proper timeout configuration."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.Client(
                timeout=httpx.Timeout(
                    connect=settings.ollama.timeout_connect,
                    read=settings.ollama.timeout_enhancement,
                    write=10.0,
                    pool=5.0,
                )
            )
        return self._client

    def _ollama_request_with_retry(
        self, endpoint: str, json_data: dict, timeout: float | None = None, max_retries: int = 3
    ) -> dict | None:
        """
        Make an Ollama API request with retry logic.

        Uses exponential backoff for transient failures.

        Args:
            endpoint: API endpoint (e.g., "/api/generate")
            json_data: Request body
            timeout: Request timeout (default from settings)
            max_retries: Maximum retry attempts

        Returns:
            Response JSON or None on failure
        """
        from .retry import retry_with_backoff

        url = f"{self.ollama_url}{endpoint}"
        timeout = timeout or settings.ollama.timeout_enhancement

        @retry_with_backoff(
            max_attempts=max_retries,
            backoff_base=1.0,
            backoff_max=10.0,
            exceptions=(httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout),
        )
        def _do_request() -> dict:
            client = self._get_client()
            response = client.post(url, json=json_data, timeout=timeout)
            response.raise_for_status()
            payload: dict = response.json()
            return payload

        try:
            response_data: dict = _do_request()
            return response_data
        except Exception as e:
            logger.warning(f"Ollama request failed after {max_retries} retries: {e}")
            return None

    def close(self) -> None:
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            self._client.close()
            self._client = None

    def __enter__(self) -> PromptIntelligence:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: object
    ) -> Literal[False]:
        self.close()
        return False

    def check_ollama(self) -> bool:
        """Check if Ollama is available."""
        try:
            client = self._get_client()
            r = client.get(f"{self.ollama_url}/api/tags", timeout=settings.ollama.timeout_connect)
            return r.status_code == 200
        except Exception as e:
            logger.debug(f"Ollama check failed: {e}")
            return False

    # =========================================================================
    # KEYWORD-BASED ANALYSIS (Fast, no AI required)
    # =========================================================================

    @staticmethod
    def _score_keyword_map(
        prompt_lower: str,
        keyword_map: dict[str, list[str]],
        *,
        weighted: bool = True,
    ) -> dict[str, int]:
        scores: dict[str, int] = {}
        for label, keywords in keyword_map.items():
            score = sum(
                (len(kw.split()) if weighted else 1) for kw in keywords if kw in prompt_lower
            )
            if score > 0:
                scores[label] = score
        return scores

    @staticmethod
    def _suggest_aspect_for_intent(intent: str) -> str:
        if intent in ("portrait", "character"):
            return "portrait"
        if intent in ("landscape", "architecture"):
            return "landscape"
        if intent == "scene":
            return "widescreen"
        return "square"

    def analyze_keywords(self, prompt: str, skip_cache: bool = False) -> PromptAnalysis:
        """Fast keyword-based analysis without AI."""
        # v2.4: Check cache first
        if self.use_cache and not skip_cache:
            cached = self._cache.get_analysis(prompt)
            if cached:
                logger.debug("Using cached analysis")
                return cached

        prompt_lower = prompt.lower()
        intent_scores = self._score_keyword_map(prompt_lower, INTENT_KEYWORDS, weighted=True)
        intent = max(intent_scores, key=intent_scores.__getitem__) if intent_scores else "general"

        style_scores = self._score_keyword_map(prompt_lower, STYLE_KEYWORDS, weighted=True)
        detected_styles = sorted(style_scores, key=style_scores.__getitem__, reverse=True)[:3]

        mood_scores = self._score_keyword_map(prompt_lower, MOOD_KEYWORDS, weighted=False)
        mood = max(mood_scores, key=mood_scores.__getitem__) if mood_scores else "neutral"

        subjects = self._extract_subjects(prompt)
        suggested_aspect = self._suggest_aspect_for_intent(intent)

        word_count = len(prompt.split())
        has_quality = any(q in prompt_lower for q in QUALITY_BOOSTERS)
        complexity = min(
            1.0,
            (word_count / 30) * (1.5 if has_quality else 1.0) * (1.2 if detected_styles else 1.0),
        )
        total_matches = (
            sum(intent_scores.values()) + sum(style_scores.values()) + sum(mood_scores.values())
        )
        confidence = min(0.85, 0.4 + (total_matches * 0.05))
        suggested_workflow, suggested_preset = self._suggest_workflow(
            intent, detected_styles, complexity
        )

        analysis = PromptAnalysis(
            original=prompt,
            intent=intent,
            subjects=subjects,
            styles=detected_styles,
            mood=mood,
            complexity=complexity,
            suggested_aspect=suggested_aspect,
            suggested_workflow=suggested_workflow,
            suggested_preset=suggested_preset,
            confidence=confidence,
        )
        if self.use_cache:
            self._cache.set_analysis(prompt, analysis)
        return analysis

    def _extract_subjects(self, prompt: str) -> list[str]:
        """Extract likely subjects from prompt."""
        subjects = []
        skip_words = {
            "a",
            "an",
            "the",
            "with",
            "and",
            "or",
            "in",
            "on",
            "at",
            "by",
            "highly",
            "detailed",
            "quality",
            "best",
            "beautiful",
            "stunning",
            "masterpiece",
            "realistic",
            "style",
            "art",
            "artwork",
            "of",
            "is",
        }

        words = re.findall(r"\b[a-zA-Z]+\b", prompt.lower())
        seen = set()

        for word in words:
            if word not in skip_words and len(word) > 2 and word not in seen:
                for intent_keywords in INTENT_KEYWORDS.values():
                    if word in intent_keywords:
                        subjects.append(word)
                        seen.add(word)
                        break

        return subjects[:5]

    def _suggest_workflow(
        self, intent: str, styles: list[str], complexity: float
    ) -> tuple[str, str]:
        """Suggest workflow and preset based on analysis."""
        workflow = "txt2img_standard"
        preset = "quality"

        # High complexity or quality-focused styles -> hi-res
        if complexity > 0.7 or "digital_art" in styles or "cinematic" in styles:
            workflow = "txt2img_hires"

        # Intent-based preset selection
        if intent == "portrait":
            preset = "portrait"
        elif intent == "landscape":
            preset = "landscape"
        elif intent in ["scene", "architecture"]:
            preset = "cinematic" if "cinematic" in styles else "landscape"

        # Style-based adjustments
        if "anime" in styles:
            preset = "quality"  # Anime doesn't need hi-res fix usually
            workflow = "txt2img_standard"

        return workflow, preset

    # =========================================================================
    # PROMPT ENHANCEMENT
    # =========================================================================

    def enhance(
        self,
        prompt: str,
        style: str = "balanced",
        analysis: PromptAnalysis | None = None,
        skip_cache: bool = False,
    ) -> EnhancedPrompt:
        """
        Enhance a prompt with quality terms and style-specific additions.

        Styles:
        - minimal: Add only 2-3 essential terms
        - balanced: Add 4-6 specific details
        - detailed: Rich enhancement with many details
        - creative: Artistic interpretation
        """
        # v2.4: Check cache first
        if self.use_cache and not skip_cache:
            cached = self._cache.get_enhancement(prompt, style)
            if cached:
                logger.debug("Using cached enhancement")
                return cached

        if analysis is None:
            analysis = self.analyze_keywords(prompt)

        enhanced = self._enhance_prompt(prompt, style, analysis)
        negative = self._generate_negative(prompt, analysis)
        additions = self._diff_prompts(prompt, enhanced)

        # v2.4: Add hash for versioning
        prompt_hash = hashlib.md5(f"{prompt}:{style}".encode()).hexdigest()[:12]

        result = EnhancedPrompt(
            original=prompt,
            enhanced=enhanced,
            negative=negative,
            additions=additions,
            reasoning=f"Enhanced with {style} style for {analysis.intent} intent",
            prompt_hash=prompt_hash,
        )

        # v2.4: Cache the result
        if self.use_cache:
            self._cache.set_enhancement(prompt, style, result)

        return result

    def _enhance_prompt(self, prompt: str, style: str, analysis: PromptAnalysis) -> str:
        """Enhance the prompt based on style preference."""

        # Base style additions
        style_additions = {
            "minimal": [],
            "balanced": ["highly detailed", "professional quality"],
            "detailed": [
                "masterpiece",
                "best quality",
                "highly detailed",
                "intricate details",
                "sharp focus",
                "8k",
            ],
            "creative": [
                "artistic",
                "creative composition",
                "beautiful lighting",
                "aesthetic",
                "expressive",
            ],
        }

        additions = list(style_additions.get(style, style_additions["balanced"]))

        # Add style-specific quality boosters
        primary_style = analysis.styles[0] if analysis.styles else None
        if primary_style and primary_style in STYLE_QUALITY_BOOSTERS:
            additions.extend(STYLE_QUALITY_BOOSTERS[primary_style][:3])

        # Intent-specific additions
        intent_additions = {
            "portrait": ["beautiful lighting", "detailed face", "expressive eyes", "skin texture"],
            "landscape": [
                "scenic vista",
                "atmospheric perspective",
                "natural lighting",
                "majestic scale",
            ],
            "character": ["full body shot", "dynamic pose", "detailed costume", "character design"],
            "scene": [
                "cinematic composition",
                "dramatic lighting",
                "storytelling",
                "environmental detail",
            ],
            "object": [
                "studio lighting",
                "product photography",
                "clean background",
                "sharp details",
            ],
            "architecture": ["architectural photography", "symmetrical composition", "grand scale"],
            "creature": [
                "creature design",
                "anatomical detail",
                "texture detail",
                "menacing presence",
            ],
            "abstract": [
                "artistic interpretation",
                "color harmony",
                "visual flow",
                "conceptual depth",
            ],
        }

        if analysis.intent in intent_additions:
            additions.extend(intent_additions[analysis.intent][:3])

        # Mood-specific additions
        mood_additions = {
            "dramatic": ["dramatic lighting", "cinematic", "high contrast"],
            "peaceful": ["soft lighting", "serene atmosphere", "gentle tones"],
            "dark": ["moody lighting", "dark atmosphere", "shadows"],
            "bright": ["bright colors", "vibrant", "high key lighting"],
            "ethereal": ["ethereal glow", "dreamy atmosphere", "soft focus"],
            "epic": ["epic scale", "grandiose", "awe-inspiring"],
            "cozy": ["warm lighting", "intimate atmosphere", "golden hour"],
        }

        if analysis.mood in mood_additions:
            additions.extend(mood_additions[analysis.mood][:2])

        # Filter duplicates and existing terms
        prompt_lower = prompt.lower()
        unique_additions = []
        seen = set()
        for a in additions:
            a_lower = a.lower()
            if a_lower not in prompt_lower and a_lower not in seen:
                unique_additions.append(a)
                seen.add(a_lower)

        enhanced = f"{prompt}, {', '.join(unique_additions[:8])}" if unique_additions else prompt

        return enhanced

    def _generate_negative(self, _prompt: str, analysis: PromptAnalysis) -> str:
        """Generate an appropriate negative prompt."""
        negatives = list(NEGATIVE_DEFAULTS)

        # Add style-specific negatives
        primary_style = analysis.styles[0] if analysis.styles else None
        if primary_style and primary_style in STYLE_NEGATIVES:
            negatives.extend(STYLE_NEGATIVES[primary_style])

        # Intent-specific negatives
        intent_negatives = {
            "portrait": [
                "bad hands",
                "missing fingers",
                "extra fingers",
                "bad face",
                "asymmetrical eyes",
            ],
            "landscape": ["people", "person", "human", "text", "words", "letters", "watermark"],
            "character": ["bad anatomy", "wrong proportions", "missing limbs", "extra limbs"],
            "object": ["background clutter", "distracting elements", "text", "watermark"],
            "architecture": ["distorted perspective", "warped lines", "floating elements"],
        }

        if analysis.intent in intent_negatives:
            negatives.extend(intent_negatives[analysis.intent])

        # Remove duplicates
        seen = set()
        unique_negatives = []
        for n in negatives:
            if n not in seen:
                seen.add(n)
                unique_negatives.append(n)

        return ", ".join(unique_negatives[:25])

    def _diff_prompts(self, original: str, enhanced: str) -> list[str]:
        """Find what was added during enhancement."""
        original_terms = {t.strip().lower() for t in original.split(",")}
        enhanced_terms = {t.strip().lower() for t in enhanced.split(",")}
        additions = enhanced_terms - original_terms
        return [a for a in additions if a]

    # =========================================================================
    # AI-POWERED ENHANCEMENT (Optional, requires Ollama)
    # =========================================================================

    def enhance_with_ai(
        self,
        prompt: str,
        enhancement_style: str = "balanced",
        use_few_shot: bool | None = None,
        use_chain_of_thought: bool = False,
    ) -> tuple[str, str, str]:
        """
        AI-powered prompt enhancement using Ollama.

        v2.4 Enhancements:
        - Few-shot examples for better results
        - Chain-of-thought reasoning option
        - Meta-prompting support

        Args:
            prompt: The prompt to enhance
            enhancement_style: "minimal", "balanced", "detailed", or "creative"
            use_few_shot: Include few-shot examples (default: self.use_few_shot)
            use_chain_of_thought: Use step-by-step reasoning

        Returns: (enhanced_prompt, negative_prompt, info)
        """
        if not prompt.strip():
            return "", ", ".join(NEGATIVE_DEFAULTS), "Enter a prompt first"

        if not self.check_ollama():
            # Fall back to keyword-based enhancement
            enhanced = self.enhance(prompt, enhancement_style)
            return enhanced.enhanced, enhanced.negative, "Ollama offline - used keyword enhancement"

        safe_prompt = sanitize_prompt(prompt)

        # Determine if we should use few-shot
        should_use_few_shot = use_few_shot if use_few_shot is not None else self.use_few_shot

        # v2.5: Concise style instructions (match workflows UI behavior)
        style_instructions = {
            "minimal": "Add 2-3 quality terms only.",
            "balanced": "Add lighting, composition, quality details. Stay concise.",
            "detailed": "Add textures, lighting, atmosphere. Under 150 chars added.",
            "creative": "Artistic interpretation with mood and style.",
        }

        instruction = style_instructions.get(enhancement_style, style_instructions["balanced"])

        # v2.5: Simplified system prompt for concise output
        if self.verbose and should_use_few_shot:
            # Verbose mode: include few-shot examples
            system_parts = [f"You enhance image generation prompts. {instruction}"]
            system_parts.append("\n" + get_few_shot_prompt(enhancement_style))
            system_parts.append("Output ONLY the enhanced prompt. Stay under 300 characters.")
            system_prompt = "\n".join(system_parts)
        else:
            # Concise mode (default): minimal system prompt
            system_prompt = f"""Enhance this image prompt. {instruction}
Output ONLY the enhanced prompt, nothing else. Keep under 300 total characters."""

        # v2.4: Use chain-of-thought if requested
        if use_chain_of_thought:
            user_prompt = CHAIN_OF_THOUGHT_TEMPLATE.format(prompt=safe_prompt)
        else:
            user_prompt = f"Enhance this prompt:\n{safe_prompt}"

        # Use retry-enabled Ollama request
        response_data = self._ollama_request_with_retry(
            endpoint="/api/generate",
            json_data={
                "model": self.model,
                "prompt": user_prompt,
                "system": system_prompt,
                "stream": False,
                "options": {
                    "temperature": 0.7,
                    "num_predict": 300 if use_chain_of_thought else 200,
                },
            },
            timeout=settings.ollama.timeout_enhancement,
            max_retries=settings.retry.max_retries,
        )

        if response_data:
            enhanced = response_data.get("response", "").strip()

            # v2.4: For chain-of-thought, extract final line
            if use_chain_of_thought and "\n" in enhanced:
                enhanced = enhanced.strip().split("\n")[-1]

            enhanced = enhanced.strip("\"'")

            # v2.5: Enforce character limit (300 chars max)
            if len(enhanced) > 300:
                # Truncate at last comma before limit to keep clean formatting
                truncated = enhanced[:300]
                last_comma = truncated.rfind(",")
                enhanced = truncated[:last_comma] if last_comma > len(prompt) else truncated
                logger.debug(f"Truncated enhanced prompt to {len(enhanced)} chars")

            # Generate smart negative
            analysis = self.analyze_keywords(prompt)
            negative = self._generate_negative(prompt, analysis)

            added_words = len(enhanced.split()) - len(prompt.split())
            mode = (
                "CoT" if use_chain_of_thought else ("few-shot" if should_use_few_shot else "basic")
            )
            info = f"Added ~{added_words} words | Style: {enhancement_style} | Mode: {mode}"

            logger.debug(
                "AI enhancement complete",
                extra={"style": enhancement_style, "added_words": added_words, "mode": mode},
            )

            return enhanced, negative, info

        # Fall back to keyword enhancement if Ollama failed
        logger.warning("AI enhancement failed after retries, using keyword fallback")
        enhanced = self.enhance(prompt, enhancement_style)
        return enhanced.enhanced, enhanced.negative, "AI unavailable, used keyword enhancement"

    def analyze_with_ai(self, prompt: str) -> str:
        """Quick AI analysis of the prompt with retry support."""
        if not prompt.strip():
            return "Enter a prompt..."

        if not self.check_ollama():
            # Fall back to keyword analysis
            analysis = self.analyze_keywords(prompt)
            return f"**Intent**: {analysis.intent}\n**Styles**: {', '.join(analysis.styles) or 'general'}\n**Mood**: {analysis.mood}\n**Suggested**: {analysis.suggested_preset} preset"

        safe_prompt = sanitize_prompt(prompt)

        # Use retry-enabled request
        response_data = self._ollama_request_with_retry(
            endpoint="/api/generate",
            json_data={
                "model": self.model,
                "prompt": f"In exactly 2 lines, analyze this image prompt. Line 1: detected style/genre. Line 2: suggested improvements (brief).\n\nPrompt: {safe_prompt}",
                "system": "You analyze image generation prompts. Be extremely concise - max 2 short lines.",
                "stream": False,
                "options": {"temperature": 0.3, "num_predict": 80},
            },
            timeout=settings.ollama.timeout_analysis,
            max_retries=2,  # Faster timeout for analysis
        )

        if response_data:
            result: str = response_data.get("response", "").strip()
            logger.debug("AI analysis complete")
            return result

        # Fallback to keyword analysis
        analysis = self.analyze_keywords(prompt)
        return f"**Intent**: {analysis.intent}\n**Styles**: {', '.join(analysis.styles) or 'general'}\n**Mood**: {analysis.mood}\n**Suggested**: {analysis.suggested_preset} preset"

    def generate_variations(self, prompt: str, count: int = 4) -> list[str]:
        """Generate prompt variations with retry support."""
        fallback_variations = [
            f"{prompt}, golden hour lighting",
            f"{prompt}, dramatic atmosphere",
            f"{prompt}, close-up view",
            f"{prompt}, wide angle shot",
        ][:count]

        if not self.check_ollama():
            logger.debug("Using fallback variations (Ollama offline)")
            return fallback_variations

        safe_prompt = sanitize_prompt(prompt)

        # Use retry-enabled request
        response_data = self._ollama_request_with_retry(
            endpoint="/api/generate",
            json_data={
                "model": self.model,
                "prompt": f"Generate {count} variations of this image prompt. Vary: perspective, lighting, mood. One per line, numbered.\n\nOriginal: {safe_prompt}",
                "system": "Generate prompt variations. Output numbered list only, no explanations.",
                "stream": False,
                "options": {"temperature": 0.8, "num_predict": 400},
            },
            timeout=settings.ollama.timeout_enhancement,
            max_retries=2,
        )

        if response_data:
            text = response_data.get("response", "")
            variations = []
            for line in text.split("\n"):
                line = re.sub(r"^\d+[\.\)]\s*", "", line.strip())
                if line and len(line) > 10:
                    variations.append(line)
            logger.debug(f"Generated {len(variations)} variations")
            return variations[:count] if variations else fallback_variations

        return fallback_variations


# =============================================================================
# SINGLETON INSTANCE
# =============================================================================

_intelligence: PromptIntelligence | None = None


def get_intelligence() -> PromptIntelligence:
    """Get the singleton prompt intelligence instance."""
    global _intelligence
    if _intelligence is None:
        _intelligence = PromptIntelligence()
    return _intelligence


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================


def analyze_prompt(prompt: str) -> PromptAnalysis:
    """Analyze a prompt and return recommendations."""
    intel = get_intelligence()
    return intel.analyze_keywords(prompt)


def enhance_prompt(prompt: str, style: str = "balanced") -> EnhancedPrompt:
    """Enhance a prompt with quality terms."""
    intel = get_intelligence()
    return intel.enhance(prompt, style)


def quick_enhance(prompt: str, style: str = "balanced") -> tuple[str, str]:
    """Quick enhancement returning (enhanced, negative)."""
    intel = get_intelligence()
    result = intel.enhance(prompt, style)
    return result.enhanced, result.negative
