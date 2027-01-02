"""
Comfy Headless - ComfyUI API Client
=====================================

Production-ready HTTP client for ComfyUI communication with:
- Connection pooling via requests.Session
- Automatic retry with exponential backoff
- Circuit breaker for failure resilience
- Structured logging
- Proper error handling

Usage:
    from comfy_headless import ComfyClient

    client = ComfyClient()
    if client.is_online():
        result = client.generate_image("a beautiful sunset")
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from typing import Any, Literal

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .client_assets import (  # noqa: F401
    UPLOAD_FOLDER_TYPES,
    ComfyAssetsMixin,
    _extract_workflow_seed,
    _normalize_original_ref,
    _normalize_upload_subfolder,
    _resolve_upload_payload,
    _safe_get_nested,
    _safe_json_parse,
    _sniff_audio_extension,
    _sniff_image_extension,
)
from .client_generation import ComfyGenerationMixin
from .config import settings
from .exceptions import (
    ComfyUIConnectionError,
    ComfyUIOfflineError,
)
from .logging_config import get_logger
from .retry import RateLimiter, get_circuit_breaker

# Lazy import for video module to avoid circular imports
_video_builder = None


def _get_video_builder() -> Any:
    """Lazy import of VideoWorkflowBuilder."""
    global _video_builder
    if _video_builder is None:
        from .video import get_video_builder

        _video_builder = get_video_builder()
    return _video_builder


logger = get_logger(__name__)

__all__ = ["ComfyClient"]


class ComfyClient(ComfyAssetsMixin, ComfyGenerationMixin):
    """
    HTTP client for ComfyUI API with production-ready features.

    Attributes:
        base_url: ComfyUI server URL
        client_id: Unique identifier for this client instance
    """

    def __init__(
        self,
        base_url: str | None = None,
        rate_limit: int | None = None,
        rate_limit_per_seconds: float = 1.0,
    ) -> None:
        """
        Initialize the ComfyUI client.

        Args:
            base_url: ComfyUI server URL (default from settings)
            rate_limit: Max requests per time window (None = no limit)
            rate_limit_per_seconds: Time window for rate limiting
        """
        self.base_url = (base_url or settings.comfyui.url).rstrip("/")
        self.client_id = str(uuid.uuid4())
        self._session: requests.Session | None = None
        self._circuit = get_circuit_breaker("comfyui")

        # Rate limiter (optional)
        self._rate_limiter: RateLimiter | None = None
        if rate_limit is not None and rate_limit > 0:
            self._rate_limiter = RateLimiter(rate=rate_limit, per_seconds=rate_limit_per_seconds)
            logger.debug(f"Rate limiter enabled: {rate_limit} req/{rate_limit_per_seconds}s")

        logger.info(
            "ComfyClient initialized",
            extra={"base_url": self.base_url, "client_id": self.client_id[:8]},
        )

    @property
    def session(self) -> requests.Session:
        """Get or create the HTTP session with connection pooling."""
        if self._session is None or not hasattr(self._session, "headers"):
            self._session = self._create_session()
        return self._session

    def _create_session(self) -> requests.Session:
        """Create a configured requests session."""
        session = requests.Session()

        # Configure retry for transient errors
        retry_strategy = Retry(
            total=settings.retry.max_retries,
            backoff_factor=settings.retry.backoff_base,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS", "POST"],
        )

        adapter = HTTPAdapter(
            max_retries=retry_strategy,
            pool_connections=10,
            pool_maxsize=20,
        )

        session.mount("http://", adapter)
        session.mount("https://", adapter)

        return session

    def close(self) -> None:
        """Close the HTTP session."""
        if self._session:
            self._session.close()
            self._session = None
            logger.debug("HTTP session closed")

    def __enter__(self) -> ComfyClient:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: object
    ) -> Literal[False]:
        self.close()
        return False

    # =========================================================================
    # INTERNAL REQUEST METHODS
    # =========================================================================

    def _request(
        self, method: str, endpoint: str, timeout: float | None = None, **kwargs: Any
    ) -> requests.Response:
        """
        Make an HTTP request with circuit breaker and rate limiter protection.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint (without base URL)
            timeout: Request timeout
            **kwargs: Additional request arguments

        Returns:
            Response object

        Raises:
            ComfyUIConnectionError: If connection fails
        """
        url = f"{self.base_url}{endpoint}"
        timeout = timeout or settings.comfyui.timeout_read

        # Apply rate limiting if configured
        if self._rate_limiter is not None and not self._rate_limiter.acquire(
            blocking=True, timeout=30.0
        ):
            logger.warning(f"Rate limit timeout for {endpoint}")
            raise ComfyUIConnectionError(
                message="Rate limit timeout - too many requests", url=self.base_url
            )

        try:
            with self._circuit:
                kwargs.setdefault("allow_redirects", False)
                response = self.session.request(method, url, timeout=timeout, **kwargs)
                return response

        except requests.exceptions.ConnectionError as e:
            logger.warning(f"Connection error: {endpoint}", extra={"error": str(e)})
            raise ComfyUIConnectionError(
                message=f"Failed to connect to ComfyUI at {self.base_url}",
                url=self.base_url,
                cause=e,
            ) from e
        except requests.exceptions.Timeout as e:
            logger.warning(f"Request timeout: {endpoint}", extra={"timeout": timeout})
            raise ComfyUIConnectionError(
                message=f"Request timed out after {timeout}s", url=url, cause=e
            ) from e
        except Exception as e:
            logger.error(f"Request failed: {endpoint}", extra={"error": str(e)})
            raise ComfyUIConnectionError(message=f"Request failed: {e}", url=url, cause=e) from e

    def _get(self, endpoint: str, **kwargs: Any) -> requests.Response:
        """Make a GET request."""
        return self._request("GET", endpoint, **kwargs)

    def _post(self, endpoint: str, **kwargs: Any) -> requests.Response:
        """Make a POST request."""
        return self._request("POST", endpoint, **kwargs)

    # =========================================================================
    # CONNECTION
    # =========================================================================

    def is_online(self) -> bool:
        """
        Check if ComfyUI is running and responsive.

        Uses a quick check that bypasses circuit breaker and session retries
        for fast UI initialization when ComfyUI is offline.

        Returns:
            True if ComfyUI is online, False otherwise
        """
        try:
            # Bypass session (which has retry adapter) - use raw requests
            # Use tuple timeout: (connect_timeout, read_timeout) for faster failure
            response = requests.get(
                f"{self.base_url}/system_stats",
                allow_redirects=False,
                timeout=(1.0, 1.0),  # Fast fail - 1 second connect, 1 second read
            )
            return response.status_code == 200
        except Exception:
            return False

    def get_system_stats(self) -> dict | None:
        """
        Get ComfyUI system stats including GPU and VRAM info.

        Returns:
            Dict with system stats or None if unavailable
        """
        try:
            response = self._get("/system_stats")
            if response.ok:
                return _safe_json_parse(response, "getting system stats")
        except ComfyUIConnectionError:
            # JSON parse error - already logged
            pass
        except Exception as e:
            logger.debug(f"Failed to get system stats: {e}")
        return None

    def get_vram_gb(self) -> float:
        """
        Get available GPU VRAM in gigabytes.

        Queries ComfyUI's /system_stats endpoint for GPU memory info.
        Falls back to 8GB if unable to detect.

        Returns:
            VRAM in GB (total, not free)
        """
        try:
            stats = self.get_system_stats()
            if stats:
                # ComfyUI returns devices array with vram_total in bytes
                devices = stats.get("devices", [])
                if devices:
                    vram_bytes = devices[0].get("vram_total", 0)
                    if vram_bytes > 0:
                        vram_gb = vram_bytes / (1024**3)
                        logger.debug(f"Detected VRAM: {vram_gb:.1f}GB")
                        return float(vram_gb)
        except Exception as e:
            logger.debug(f"VRAM detection failed: {e}")

        # Fallback to reasonable default
        logger.debug("Using default VRAM estimate: 8GB")
        return 8.0

    def get_free_vram_gb(self) -> float:
        """
        Get free GPU VRAM in gigabytes.

        Returns:
            Free VRAM in GB
        """
        try:
            stats = self.get_system_stats()
            if stats:
                devices = stats.get("devices", [])
                if devices:
                    vram_free = devices[0].get("vram_free", 0)
                    if vram_free > 0:
                        return float(vram_free) / (1024**3)
        except Exception as e:
            logger.debug(f"Free VRAM detection failed: {e}")
        return 0.0

    def ensure_online(self) -> None:
        """
        Ensure ComfyUI is online, raising an exception if not.

        Raises:
            ComfyUIOfflineError: If ComfyUI is not running
        """
        if not self.is_online():
            raise ComfyUIOfflineError(url=self.base_url)

    def check_vram_available(self, required_gb: float, raise_on_insufficient: bool = False) -> bool:
        """
        Check if sufficient VRAM is available for an operation.

        Args:
            required_gb: Required VRAM in gigabytes
            raise_on_insufficient: If True, raise InsufficientVRAMError

        Returns:
            True if sufficient VRAM available

        Raises:
            InsufficientVRAMError: If raise_on_insufficient=True and not enough VRAM
        """
        from .exceptions import InsufficientVRAMError

        free_vram = self.get_free_vram_gb()

        if free_vram <= 0:
            # Can't detect free VRAM, assume it's ok
            logger.debug("Cannot detect free VRAM, assuming sufficient")
            return True

        if free_vram < required_gb:
            logger.warning(
                "Insufficient VRAM", extra={"required_gb": required_gb, "available_gb": free_vram}
            )
            if raise_on_insufficient:
                raise InsufficientVRAMError(required_gb=required_gb, available_gb=free_vram)
            return False

        logger.debug(
            "VRAM check passed", extra={"required_gb": required_gb, "available_gb": free_vram}
        )
        return True

    def estimate_vram_for_image(
        self, width: int = 1024, height: int = 1024, batch_size: int = 1
    ) -> float:
        """
        Estimate VRAM required for image generation.

        Based on empirical measurements with SDXL.

        Args:
            width: Image width
            height: Image height
            batch_size: Number of images to generate

        Returns:
            Estimated VRAM in GB
        """
        # Base model VRAM (SDXL fp16)
        base_vram = 4.0

        # Additional VRAM per megapixel
        megapixels = (width * height) / 1_000_000
        latent_vram = megapixels * 1.5

        # Batch size multiplier (not linear, ~60% per additional image)
        batch_multiplier = 1 + (batch_size - 1) * 0.6

        total = (base_vram + latent_vram) * batch_multiplier

        logger.debug(
            f"VRAM estimate for {width}x{height}",
            extra={"estimated_gb": total, "batch_size": batch_size},
        )
        return total

    def estimate_vram_for_video(
        self, width: int = 512, height: int = 512, frames: int = 16, model: str = "animatediff"
    ) -> float:
        """
        Estimate VRAM required for video generation.

        Args:
            width: Video width
            height: Video height
            frames: Number of frames
            model: Video model type

        Returns:
            Estimated VRAM in GB
        """
        # Base model VRAM
        base_vram = 4.0

        # Resolution component
        megapixels = (width * height) / 1_000_000
        resolution_vram = megapixels * 1.5

        # Temporal component (per frame)
        frame_vram = frames * 0.3

        # Model-specific multipliers
        model_multipliers = {
            # AnimateDiff family
            "animatediff": 1.0,
            "animatediff_v3": 1.1,
            "animatediff_lightning": 0.8,
            # SVD
            "svd": 1.3,
            "svd_xt": 1.3,
            # CogVideoX
            "cogvideo": 1.5,
            "cogvideox": 1.5,
            # Hunyuan (original)
            "hunyuan": 2.0,
            # v2.5.0: Hunyuan 1.5
            "hunyuan_15": 1.8,  # 720p FP16
            "hunyuan_15_fast": 1.4,  # Distilled, 6-step
            "hunyuan_15_i2v": 1.8,
            # v2.5.0: LTX-Video 2
            "ltxv": 1.3,  # Fast and efficient
            "ltxv_i2v": 1.4,
            # v2.5.0: Wan
            "wan": 1.0,  # 1.3B variant (very efficient)
            "wan_14b": 1.6,  # 14B FP8
            "wan_fast": 2.0,  # Dual model approach
            "wan_i2v": 1.4,
            # v2.5.0: Mochi
            "mochi": 2.2,  # 10B parameters
            "mochi_fp8": 1.6,
        }
        multiplier = model_multipliers.get(model.lower(), 1.0)

        total = (base_vram + resolution_vram + frame_vram) * multiplier

        logger.debug(
            f"VRAM estimate for {width}x{height}x{frames}f",
            extra={"estimated_gb": total, "model": model},
        )
        return total

    def recommend_image_preset(self, intent: str = "general") -> str:
        """
        Recommend an image generation preset based on detected VRAM.

        Args:
            intent: Generation intent (portrait, landscape, quality, fast)

        Returns:
            Recommended preset name
        """
        vram = self.get_vram_gb()

        if vram < 6:
            return "draft"
        elif vram < 8:
            return "fast"
        elif vram < 12:
            if intent == "portrait":
                return "portrait"
            elif intent == "landscape":
                return "landscape"
            return "quality"
        else:  # 12GB+
            if intent in ("cinematic", "film"):
                return "cinematic"
            return "hd"

    def recommend_video_preset(self, intent: str = "general") -> str:
        """
        Recommend a video generation preset based on detected VRAM.

        Args:
            intent: Generation intent (portrait, action, cinematic, quality)

        Returns:
            Recommended preset name
        """
        vram = self.get_vram_gb()

        try:
            from .video import get_recommended_preset

            return get_recommended_preset(intent=intent, vram_gb=vram)
        except ImportError:
            # Fallback if video module unavailable
            # v2.5.0: Updated recommendations with new models
            if vram < 8:
                return "quick"  # AnimateDiff Lightning
            elif vram < 12:
                return "wan_1.3b"  # Wan 1.3B is efficient
            elif vram < 16:
                return "ltx_standard"  # LTX-Video is great at 16GB
            elif vram < 24:
                return "hunyuan15_720p"  # Hunyuan 1.5 at 720p
            else:
                return "hunyuan15_quality"  # Full quality Hunyuan 1.5

    # =========================================================================
    # MODELS & INFO
    # =========================================================================

    def get_queue(self) -> dict:
        """Get current queue status."""
        try:
            response = self._get("/queue")
            if response.ok:
                return _safe_json_parse(response, "getting queue status")
        except ComfyUIConnectionError:
            # JSON parse error - already logged
            pass
        except Exception as e:
            logger.debug(f"Failed to get queue: {e}")
        return {"queue_running": [], "queue_pending": []}

    def get_history(self, prompt_id: str | None = None) -> dict:
        """Get execution history, optionally for a specific prompt."""
        try:
            endpoint = f"/history/{prompt_id}" if prompt_id else "/history"
            response = self._get(endpoint)
            if response.ok:
                return _safe_json_parse(response, "getting history")
        except ComfyUIConnectionError:
            # JSON parse error - already logged
            pass
        except Exception as e:
            logger.debug(f"Failed to get history: {e}")
        return {}

    def cancel_current(self) -> bool:
        """Cancel the currently running job."""
        try:
            response = self._post("/interrupt")
            if response.ok:
                logger.info("Cancelled current job")
                return True
        except Exception as e:
            logger.warning(f"Failed to cancel job: {e}")
        return False

    def clear_queue(self) -> bool:
        """Clear all pending jobs from the queue."""
        try:
            response = self._post("/queue", json={"clear": True})
            if response.ok:
                logger.info("Cleared queue")
                return True
        except Exception as e:
            logger.warning(f"Failed to clear queue: {e}")
        return False

    # =========================================================================
    # PROMPT EXECUTION
    # =========================================================================

    def queue_prompt(self, workflow: dict, extra_pnginfo: dict | None = None) -> str | None:
        """
        Queue a workflow for execution.

        Args:
            workflow: ComfyUI workflow dict
            extra_pnginfo: Optional custom provenance. Anything in this dict
                is serialized by the save nodes as extra PNG text chunks
                alongside the default ``prompt``/``workflow`` keys -- the
                metadata profile's write path, no custom node needed. Read it
                back with ``comfy_headless.metadata.read_workflow_metadata``.
                Caveat: some hardened deployments strip unknown keys;
                round-trip test against the real target.

        Returns:
            prompt_id if successful, None otherwise

        Raises:
            QueueError: If queueing fails
        """
        # Input validation
        if not isinstance(workflow, dict):
            logger.error("Invalid workflow: must be a dictionary")
            return None

        try:
            payload: dict[str, Any] = {"prompt": workflow, "client_id": self.client_id}
            if extra_pnginfo:
                # Verified payload shape: execution.py reads
                # extra_data.get('extra_pnginfo') into the save nodes.
                payload["extra_data"] = {"extra_pnginfo": extra_pnginfo}
            response = self._post("/prompt", json=payload, timeout=settings.comfyui.timeout_queue)

            if response.ok:
                data = _safe_json_parse(response, "queueing prompt")
                prompt_id = data.get("prompt_id")
                if not isinstance(prompt_id, str):
                    logger.warning("Queue response missing prompt_id")
                    return None
                logger.info(
                    "Queued prompt", extra={"prompt_id": prompt_id[:8] if prompt_id else None}
                )
                return prompt_id
            else:
                error_msg = f"Queue failed with status {response.status_code}"
                logger.warning(error_msg, extra={"status": response.status_code})
                return None

        except ComfyUIConnectionError:
            raise
        except Exception as e:
            logger.error(f"Queue error: {e}", exc_info=True)
            return None

    @staticmethod
    def _estimate_history_progress(
        status: dict[str, Any], elapsed: float, timeout: float
    ) -> tuple[float, str]:
        time_progress = min(0.95, elapsed / timeout)
        if status.get("status_str", "processing") == "queued":
            return 0.05, "Queued"
        return max(0.1, time_progress), f"Processing ({elapsed:.0f}s)"

    def _estimate_queue_progress(self, prompt_id: str) -> tuple[float, str]:
        queue = self.get_queue()
        pending = queue.get("queue_pending", [])
        running = queue.get("queue_running", [])
        if any(
            isinstance(item, list) and len(item) > 1 and item[1] == prompt_id for item in running
        ):
            return 0.1, "Starting"
        for i, item in enumerate(pending):
            if isinstance(item, list) and len(item) > 1 and item[1] == prompt_id:
                return 0.02, f"Queue position {i + 1}"
        return 0.05, "Waiting"

    def _poll_prompt_once(
        self,
        prompt_id: str,
        elapsed: float,
        timeout: float,
        last_progress: float,
        on_progress: Callable[[float, str], None] | None,
    ) -> tuple[dict[str, Any] | None, float]:
        history = self.get_history(prompt_id)
        if prompt_id in history:
            entry: dict[str, Any] = history[prompt_id]
            status = entry.get("status", {})
            if status.get("completed", False):
                if on_progress:
                    on_progress(1.0, "Completed")
                logger.info(
                    "Generation completed",
                    extra={"prompt_id": prompt_id[:8], "elapsed": f"{elapsed:.1f}s"},
                )
                return entry, 1.0
            if status.get("status_str") == "error":
                if on_progress:
                    on_progress(last_progress, "Error")
                logger.warning(
                    "Generation failed",
                    extra={"prompt_id": prompt_id[:8], "status": status},
                )
                return entry, last_progress
            if on_progress:
                progress, status_msg = self._estimate_history_progress(status, elapsed, timeout)
                if progress > last_progress:
                    last_progress = progress
                    on_progress(progress, status_msg)
            return None, last_progress

        if on_progress:
            progress, status_msg = self._estimate_queue_progress(prompt_id)
            if progress > last_progress:
                last_progress = progress
                on_progress(progress, status_msg)
        return None, last_progress

    def wait_for_completion(
        self,
        prompt_id: str,
        timeout: float | None = None,
        poll_interval: float = 0.5,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> dict | None:
        """
        Wait for a prompt to complete.

        Args:
            prompt_id: The prompt ID to wait for
            timeout: Maximum wait time in seconds
            poll_interval: Time between status checks
            on_progress: Optional callback called with (progress: 0.0-1.0, status: str)

        Returns:
            History entry when complete, or None on timeout
        """
        timeout = timeout or settings.generation.generation_timeout
        start = time.time()
        logger.debug("Waiting for completion", extra={"prompt_id": prompt_id[:8]})
        last_progress = 0.0

        while time.time() - start < timeout:
            try:
                entry, last_progress = self._poll_prompt_once(
                    prompt_id, time.time() - start, timeout, last_progress, on_progress
                )
                if entry is not None:
                    return entry
            except Exception as e:
                logger.debug(f"Poll error: {e}")
            time.sleep(poll_interval)

        logger.warning(
            "Generation timed out", extra={"prompt_id": prompt_id[:8], "timeout": timeout}
        )
        return None
