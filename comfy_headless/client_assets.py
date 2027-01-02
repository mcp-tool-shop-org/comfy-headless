"""ComfyClient helpers and mixin for node inspection, dependency checks, and asset I/O."""

from __future__ import annotations

import json
import mimetypes
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import requests

from .config import settings
from .exceptions import (
    ComfyUIConnectionError,
    InvalidParameterError,
    MissingNodePackError,
    SecurityError,
    UploadError,
    ValidationError,
)
from .logging_config import LogContext, get_logger

logger = get_logger(__name__)

__all__ = [
    "ComfyAssetsMixin",
    "UPLOAD_FOLDER_TYPES",
    "_extract_workflow_seed",
    "_normalize_original_ref",
    "_normalize_upload_subfolder",
    "_resolve_upload_payload",
    "_safe_get_nested",
    "_safe_json_parse",
    "_sniff_audio_extension",
    "_sniff_image_extension",
]


def _safe_json_parse(response: requests.Response, context: str = "") -> dict:
    """
    Safely parse JSON from a response with proper error handling.

    Args:
        response: The requests Response object
        context: Description of what we were trying to do (for error messages)

    Returns:
        Parsed JSON as dict

    Raises:
        ComfyUIConnectionError: If JSON parsing fails
    """
    try:
        payload: dict = response.json()
        return payload
    except json.JSONDecodeError as e:
        logger.error(
            f"Invalid JSON response{f' ({context})' if context else ''}",
            extra={"error": str(e), "response_text": response.text[:200] if response.text else ""},
        )
        raise ComfyUIConnectionError(
            message=f"Invalid JSON response from ComfyUI{f' while {context}' if context else ''}",
            url=response.url,
            cause=e,
        ) from e


def _safe_get_nested(data: Any, *keys: str, default: Any = None) -> Any:
    """
    Safely navigate nested dictionaries without raising KeyError or TypeError.

    Args:
        data: The root dictionary to navigate
        *keys: Sequence of keys to traverse
        default: Value to return if path doesn't exist or has wrong type

    Returns:
        The value at the nested path, or default if not found

    Example:
        _safe_get_nested(workflow, "3", "inputs", "seed", default=-1)
    """
    current = data
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
        if current is None:
            return default
    return current


# Node types that carry the sampling seed, and the input each one uses.
# Kept here (rather than a single hardcoded class name) because the video
# builders emit several different sampler front-ends.
_SEED_INPUTS: dict[str, str] = {
    "KSampler": "seed",
    "KSamplerAdvanced": "noise_seed",
    "CogVideoSampler": "seed",
    "RandomNoise": "noise_seed",
    "SamplerCustom": "noise_seed",
}


def _extract_workflow_seed(workflow: dict, default: int = -1) -> int:
    """
    Pull the effective sampling seed back out of a built workflow.

    The video builders resolve ``seed=-1`` into a concrete random value while
    building, so this is how the caller learns which seed was actually used.

    Args:
        workflow: ComfyUI API-format workflow (node_id -> node_data)
        default: Value to return when no seed-carrying node is present

    Returns:
        The seed found on the first seed-carrying node, else ``default``.
    """
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        seed_input = _SEED_INPUTS.get(node.get("class_type", ""))
        if seed_input is None:
            continue
        found = _safe_get_nested(node, "inputs", seed_input, default=None)
        if isinstance(found, int):
            return found
    return default


# =============================================================================
# UPLOAD HELPERS
# =============================================================================

# Folder types accepted by ComfyUI's /upload/* routes.
UPLOAD_FOLDER_TYPES = ("input", "temp", "output")

# Magic-byte signatures used to pick an extension when raw bytes are uploaded
# without a filename. ComfyUI stores whatever name we send, and node COMBO
# lists filter by extension, so guessing well matters.
_IMAGE_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
    (b"BM", ".bmp"),
)

_AUDIO_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"fLaC", ".flac"),
    (b"ID3", ".mp3"),
    (b"\xff\xfb", ".mp3"),
    (b"\xff\xf3", ".mp3"),
    (b"\xff\xf2", ".mp3"),
    (b"OggS", ".ogg"),
)


def _sniff_audio_extension(data: bytes) -> str:
    """Guess a file extension from audio magic bytes (defaults to .wav)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return ".wav"
    for magic, ext in _AUDIO_MAGIC:
        if data.startswith(magic):
            return ext
    return ".wav"


def _sniff_image_extension(data: bytes) -> str:
    """Guess a file extension from image magic bytes (defaults to .png)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    for magic, ext in _IMAGE_MAGIC:
        if data.startswith(magic):
            return ext
    return ".png"


def _normalize_upload_subfolder(subfolder: str | None) -> str:
    """
    Normalize a server-side subfolder and reject traversal attempts.

    ComfyUI interprets the subfolder relative to its input directory, so a
    caller-supplied value must never be able to climb out of it.

    Raises:
        SecurityError: If the subfolder looks like a traversal attempt
    """
    if not subfolder:
        return ""

    normalized = str(subfolder).replace("\\", "/").strip("/")
    if not normalized:
        return ""

    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts) or ":" in normalized:
        logger.warning("Rejected upload subfolder", extra={"upload_subfolder": str(subfolder)})
        raise SecurityError(
            "Invalid upload subfolder: possible traversal attempt",
            suggestions=["Use a simple relative subfolder name such as 'refs'"],
        )
    return "/".join(parts)


def _resolve_upload_payload(
    path_or_bytes: str | Path | bytes | bytearray | memoryview,
    filename: str | None,
) -> tuple[bytes, str]:
    """
    Read an upload source into (bytes, filename).

    Args:
        path_or_bytes: Local file path or raw image bytes
        filename: Explicit name to store on the server (optional)

    Returns:
        Tuple of (file bytes, filename to send)

    Raises:
        InvalidParameterError: If the source type is unsupported
        ValidationError: If the file cannot be read
    """
    if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
        data = bytes(path_or_bytes)
        name = filename or f"comfy_headless_{uuid.uuid4().hex[:8]}{_sniff_image_extension(data)}"
        return data, name

    if isinstance(path_or_bytes, (str, Path)):
        source = Path(path_or_bytes)
        try:
            data = source.read_bytes()
        except OSError as e:
            raise ValidationError(
                f"Unable to read image file: {source}",
                user_message="That image file could not be read",
                details={"path": str(source)},
                suggestions=["Check the path exists and is readable"],
                cause=e,
            ) from e
        return data, filename or source.name

    raise InvalidParameterError(
        parameter="path_or_bytes",
        value=type(path_or_bytes).__name__,
        reason="expected a file path or raw image bytes",
    )


def _normalize_original_ref(original_ref: dict | str) -> str:
    """
    Serialize the ``original_ref`` field for /upload/mask.

    Accepts either the dict returned by :meth:`ComfyClient.upload_image` or a
    bare filename, and emits the JSON blob ComfyUI expects.

    Raises:
        ValidationError: If no usable filename can be found
    """
    if isinstance(original_ref, str):
        name: str | None = original_ref
        subfolder: Any = ""
        folder_type: Any = "input"
    elif isinstance(original_ref, dict):
        name = original_ref.get("name") or original_ref.get("filename")
        subfolder = original_ref.get("subfolder", "")
        folder_type = original_ref.get("type", "input")
    else:
        raise ValidationError(
            f"Invalid original_ref type: {type(original_ref).__name__}",
            suggestions=["Pass the dict returned by upload_image(), or a filename string"],
        )

    if not isinstance(name, str) or not name:
        raise ValidationError(
            "original_ref must identify the base image by name",
            suggestions=["Pass the dict returned by upload_image(), or a filename string"],
        )

    return json.dumps(
        {
            "filename": name,
            "subfolder": subfolder if isinstance(subfolder, str) else "",
            "type": folder_type if isinstance(folder_type, str) and folder_type else "input",
        }
    )


class ComfyAssetsMixin:
    """Node discovery, workflow dependency checking, and asset upload/download methods."""

    if TYPE_CHECKING:
        base_url: str
        client_id: str

        def _get(self, endpoint: str, **kwargs: Any) -> requests.Response: ...

        def _post(self, endpoint: str, **kwargs: Any) -> requests.Response: ...

        def is_online(self) -> bool: ...

    def _get_object_info(self, node_type: str, input_name: str) -> list[str]:
        """Get input options for a node type."""
        try:
            response = self._get(f"/object_info/{node_type}")
            if response.ok:
                data = _safe_json_parse(response, f"getting object info for {node_type}")
                # Safe dictionary navigation with bounds checking
                node_data = data.get(node_type, {})
                if not isinstance(node_data, dict):
                    return []
                input_data = node_data.get("input", {})
                if not isinstance(input_data, dict):
                    return []
                required_data = input_data.get("required", {})
                if not isinstance(required_data, dict):
                    return []
                options = required_data.get(input_name, [])
                # Options should be a list with at least one element (the options list)
                if isinstance(options, list) and len(options) > 0:
                    first_element = options[0]
                    if isinstance(first_element, list):
                        return first_element
                return []
        except ComfyUIConnectionError:
            # JSON parse error - already logged
            pass
        except Exception as e:
            logger.debug(f"Failed to get object info for {node_type}: {e}")
        return []

    def get_checkpoints(self) -> list[str]:
        """Get available checkpoint models."""
        return self._get_object_info("CheckpointLoaderSimple", "ckpt_name")

    def get_samplers(self) -> list[str]:
        """Get available samplers."""
        samplers = self._get_object_info("KSampler", "sampler_name")
        return samplers or ["euler", "euler_ancestral", "dpmpp_2m", "dpmpp_sde"]

    def get_schedulers(self) -> list[str]:
        """Get available schedulers."""
        schedulers = self._get_object_info("KSampler", "scheduler")
        return schedulers or ["normal", "karras", "exponential", "sgm_uniform"]

    def get_loras(self) -> list[str]:
        """Get available LoRA models."""
        return self._get_object_info("LoraLoader", "lora_name")

    def get_motion_models(self) -> list[str]:
        """Get available AnimateDiff motion models."""
        return self._get_object_info("ADE_LoadAnimateDiffModel", "model_name")

    def get_all_installed_nodes(self) -> list[str]:
        """
        Get all installed node types (class_types) in ComfyUI.

        This queries the /object_info endpoint to get all available nodes,
        which is useful for checking workflow dependencies.

        Returns:
            List of all installed node class_type names (e.g., ["KSampler", "CLIPTextEncode", ...])
        """
        try:
            response = self._get("/object_info")
            if response.ok:
                data = _safe_json_parse(response, "getting all object info")
                if isinstance(data, dict):
                    return list(data.keys())
        except ComfyUIConnectionError:
            # JSON parse error - already logged
            pass
        except Exception as e:
            logger.debug(f"Failed to get all installed nodes: {e}")
        return []

    def check_workflow_dependencies(self, workflow: dict) -> dict[str, Any]:
        """
        Check if all nodes in a workflow are installed in ComfyUI.

        Args:
            workflow: The ComfyUI workflow JSON (dict of node_id -> node_data)

        Returns:
            Dict with:
                - installed: List of installed node types used by the workflow
                - missing: List of missing node types
                - all_installed: bool indicating if all dependencies are met
                - details: Dict mapping class_type to list of node_ids using it
                - missing_packs: Dict mapping a missing class_type to the
                  custom node pack that provides it (or None if it should be
                  a core node / no pack is known)
                - required_packs: Dict mapping pack id -> class_types the
                  workflow uses from that pack, whether installed or not
        """
        # Extract all class_types from the workflow
        workflow_nodes: dict[str, list[str]] = {}
        for node_id, node in workflow.items():
            if isinstance(node, dict) and "class_type" in node:
                class_type = node["class_type"]
                if class_type not in workflow_nodes:
                    workflow_nodes[class_type] = []
                workflow_nodes[class_type].append(node_id)

        # Get all installed nodes
        installed_nodes = set(self.get_all_installed_nodes())

        # Check which are installed/missing
        installed = []
        missing = []

        for class_type in workflow_nodes:
            if class_type in installed_nodes:
                installed.append(class_type)
            else:
                missing.append(class_type)

        # Attach custom node pack provenance so a missing class_type can be
        # reported as "install pack Y" rather than just "not found".
        from .video import NODE_PACK_INFO, get_node_pack, required_node_packs

        missing_packs: dict[str, dict | None] = {}
        for class_type in missing:
            pack_id = get_node_pack(class_type)
            pack = NODE_PACK_INFO.get(pack_id) if pack_id else None
            missing_packs[class_type] = pack.to_dict() if pack else None

        return {
            "installed": sorted(installed),
            "missing": sorted(missing),
            "all_installed": len(missing) == 0,
            "details": workflow_nodes,
            "total_nodes": sum(len(ids) for ids in workflow_nodes.values()),
            "unique_types": len(workflow_nodes),
            "missing_packs": missing_packs,
            "required_packs": required_node_packs(workflow),
        }

    def require_workflow_dependencies(self, workflow: dict) -> dict[str, Any]:
        """
        Assert that every node type a workflow uses is installed.

        Same check as :meth:`check_workflow_dependencies`, but fails fast with
        a structured error naming the missing classes and the custom node
        packs that provide them, rather than letting ``POST /prompt`` reject
        the graph with an opaque validation message.

        Args:
            workflow: The ComfyUI workflow JSON (dict of node_id -> node_data)

        Returns:
            The same report dict, when nothing is missing.

        Raises:
            MissingNodePackError: If any node type is not installed.
        """
        report = self.check_workflow_dependencies(workflow)
        if not report["all_installed"]:
            raise MissingNodePackError(missing=report["missing_packs"])
        return report

    def check_workflow_types(self, workflow: dict) -> dict[str, Any]:
        """
        Client-side edge type validation against the live ``/object_info``.

        Uses the server's own acceptance rule (union-superset matching,
        transcribed in :mod:`comfy_headless.addressing`), so a MESH feeding a
        FILE_3D_* union input is never a false rejection. Only edges the
        server would provably reject are errors; partial type overlaps are
        warnings; unknown nodes are skipped (drift tolerance).

        Returns:
            Dict with:
                - checked: False when /object_info was unreachable (nothing
                  validated -- absence of errors then means nothing)
                - errors: edges the server would reject
                - warnings: accepted edges with partial type overlap
        """
        data: dict = {}
        try:
            response = self._get("/object_info")
            if response.ok:
                data = _safe_json_parse(response, "getting object info for type checking")
        except ComfyUIConnectionError:
            pass
        except Exception as e:
            logger.debug(f"Type-check fetch failed: {e}")

        if not isinstance(data, dict) or not data:
            return {"checked": False, "errors": [], "warnings": []}

        from .addressing import GraphTypeChecker, extract_object_info_types

        issues = GraphTypeChecker(extract_object_info_types(data)).check(workflow)

        def _as_dict(issue: Any) -> dict[str, Any]:
            return {
                "node_id": issue.node_id,
                "input_name": issue.input_name,
                "source_id": issue.source_id,
                "output_index": issue.output_index,
                "received": issue.received,
                "declared": issue.declared,
                "match": issue.match.value,
                "message": issue.message,
            }

        return {
            "checked": True,
            "errors": [_as_dict(i) for i in issues if i.severity == "error"],
            "warnings": [_as_dict(i) for i in issues if i.severity == "warning"],
        }

    # =========================================================================
    # QUEUE MANAGEMENT
    # =========================================================================

    def _upload_asset(
        self,
        endpoint: str,
        path_or_bytes: str | Path | bytes | bytearray | memoryview,
        *,
        filename: str | None = None,
        subfolder: str = "",
        overwrite: bool = False,
        folder_type: str = "input",
        extra_fields: dict[str, str] | None = None,
    ) -> dict:
        """
        Shared multipart uploader for /upload/image and /upload/mask.

        Args:
            endpoint: Upload route (e.g. "/upload/image")
            path_or_bytes: Local file path or raw image bytes
            filename: Name to store on the server (defaults to the source name)
            subfolder: Optional subfolder beneath the target folder
            overwrite: Replace an existing file instead of letting the server rename
            folder_type: "input" (default), "temp", or "output"
            extra_fields: Additional multipart form fields

        Returns:
            Dict with the server-reported name/subfolder/type plus a ready-to-use
            "ref" string for a LoadImage node.

        Raises:
            InvalidParameterError: If folder_type or the source type is invalid
            SecurityError: If the subfolder looks like a traversal attempt
            ValidationError: If the source cannot be read or is empty
            UploadError: If the server rejects the upload or answers unexpectedly
            ComfyUIConnectionError: If the connection fails
        """
        if folder_type not in UPLOAD_FOLDER_TYPES:
            raise InvalidParameterError(
                parameter="type",
                value=folder_type,
                reason="unsupported ComfyUI folder type",
                allowed_values=list(UPLOAD_FOLDER_TYPES),
            )

        safe_subfolder = _normalize_upload_subfolder(subfolder)
        data, raw_name = _resolve_upload_payload(path_or_bytes, filename)

        # Strip any directory component: only the basename is ever sent, so a
        # crafted filename cannot place the file outside the target folder.
        safe_name = Path(str(raw_name).replace("\\", "/")).name
        if not safe_name:
            raise ValidationError(
                "Upload filename cannot be empty",
                suggestions=["Pass filename='myimage.png' explicitly"],
            )
        if not data:
            raise ValidationError(
                "Refusing to upload empty image data",
                details={"filename": safe_name},
                suggestions=["Check the source file is not zero bytes"],
            )

        content_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        files = {"image": (safe_name, data, content_type)}

        form: dict[str, str] = {"type": folder_type}
        if safe_subfolder:
            form["subfolder"] = safe_subfolder
        if overwrite:
            # Only sent when True on purpose: some ComfyUI builds treat the mere
            # presence of this field as truthy, so a literal "false" could
            # silently clobber an existing file.
            form["overwrite"] = "true"
        if extra_fields:
            form.update(extra_fields)

        request_id = str(uuid.uuid4())[:8]

        with LogContext(request_id):
            # NOTE: logging's `extra` cannot carry reserved LogRecord attribute
            # names ("filename", "module", ...), hence the upload_* prefixes.
            logger.info(
                "Uploading asset to ComfyUI",
                extra={
                    "endpoint": endpoint,
                    "upload_filename": safe_name,
                    "upload_subfolder": safe_subfolder,
                    "upload_type": folder_type,
                    "upload_bytes": len(data),
                },
            )

            response = self._post(
                endpoint,
                files=files,
                data=form,
                timeout=settings.comfyui.timeout_image,
            )

            if not response.ok:
                raw_body = getattr(response, "text", "") or ""
                raise UploadError(
                    message=f"Upload failed with status {response.status_code}",
                    filename=safe_name,
                    subfolder=safe_subfolder or None,
                    endpoint=endpoint,
                    status_code=response.status_code,
                    request_id=request_id,
                    details={"response_body": raw_body[:200] if isinstance(raw_body, str) else ""},
                )

            try:
                payload = _safe_json_parse(response, f"uploading to {endpoint}")
            except ComfyUIConnectionError as e:
                raise UploadError(
                    message=f"ComfyUI returned a non-JSON response from {endpoint}",
                    filename=safe_name,
                    subfolder=safe_subfolder or None,
                    endpoint=endpoint,
                    request_id=request_id,
                    cause=e,
                    suggestions=["Confirm the server really is ComfyUI and not a proxy"],
                ) from e

            if not isinstance(payload, dict):
                raise UploadError(
                    message=f"Unexpected upload response shape from {endpoint}",
                    filename=safe_name,
                    subfolder=safe_subfolder or None,
                    endpoint=endpoint,
                    request_id=request_id,
                    details={"response_type": type(payload).__name__},
                )

            # The SERVER is authoritative about the stored name. With
            # overwrite=false a name collision makes ComfyUI store the file
            # under a new name (a counter is appended) and report it here, so
            # never assume it matches what was sent. Falling back to the local
            # filename would silently point the workflow at the wrong image.
            stored_name = payload.get("name") or payload.get("filename")
            if not isinstance(stored_name, str) or not stored_name:
                raise UploadError(
                    message=f"Upload response from {endpoint} did not report a stored filename",
                    filename=safe_name,
                    subfolder=safe_subfolder or None,
                    endpoint=endpoint,
                    request_id=request_id,
                    details={"response_keys": sorted(str(k) for k in payload)},
                    suggestions=[
                        "Expected JSON like {'name': ..., 'subfolder': ..., 'type': ...}",
                        "The server may be an incompatible or proxied ComfyUI build",
                    ],
                )

            raw_subfolder = payload.get("subfolder")
            stored_subfolder = raw_subfolder if isinstance(raw_subfolder, str) else safe_subfolder
            raw_type = payload.get("type")
            stored_type = raw_type if isinstance(raw_type, str) and raw_type else folder_type

            if stored_name != safe_name:
                logger.warning(
                    "ComfyUI stored the upload under a different name (collision rename)",
                    extra={"requested_name": safe_name, "stored_name": stored_name},
                )

            ref = f"{stored_subfolder}/{stored_name}" if stored_subfolder else stored_name
            logger.info("Upload complete", extra={"upload_ref": ref, "upload_type": stored_type})

            return {
                "name": stored_name,
                "subfolder": stored_subfolder,
                "type": stored_type,
                "ref": ref,
            }

    def upload_image(
        self,
        path_or_bytes: str | Path | bytes | bytearray | memoryview,
        *,
        filename: str | None = None,
        subfolder: str = "",
        overwrite: bool = False,
        type: str = "input",
    ) -> dict:
        """
        Upload an image into ComfyUI's input folder (POST /upload/image).

        This is how an image gets *into* ComfyUI for img2img, ControlNet, Edit,
        image-to-3D and image-to-video workflows. Feed the returned "ref" to a
        core LoadImage node:

            uploaded = client.upload_image("photo.png")
            workflow["1"] = {
                "class_type": "LoadImage",
                "inputs": {"image": uploaded["ref"]},
            }

        The name in the response is authoritative. With overwrite=False (the
        default) ComfyUI renames on collision rather than clobbering, so the
        stored name may differ from the one sent - always use the returned value.

        The upload can be verified by reading the file back off the server:

            client.get_image(uploaded["name"], uploaded["subfolder"], "input")

        Args:
            path_or_bytes: Local file path or raw image bytes
            filename: Name to store on the server (defaults to the source name;
                required in spirit for raw bytes, where a name is generated)
            subfolder: Optional subfolder beneath the target folder
            overwrite: Replace an existing file instead of letting the server rename
            type: "input" (default), "temp", or "output"

        Returns:
            Dict with "name", "subfolder", "type" as reported by the server, plus
            "ref" - the exact string to hand a LoadImage node.

        Raises:
            InvalidParameterError: If type or the source type is invalid
            SecurityError: If the subfolder looks like a traversal attempt
            ValidationError: If the source cannot be read or is empty
            UploadError: If the server rejects the upload or answers unexpectedly
            ComfyUIConnectionError: If the connection fails
        """
        return self._upload_asset(
            "/upload/image",
            path_or_bytes,
            filename=filename,
            subfolder=subfolder,
            overwrite=overwrite,
            folder_type=type,
        )

    def upload_mask(
        self,
        path_or_bytes: str | Path | bytes | bytearray | memoryview,
        original_ref: dict | str,
        *,
        filename: str | None = None,
        subfolder: str = "",
        overwrite: bool = False,
        type: str = "input",
    ) -> dict:
        """
        Upload a mask for an already-uploaded image (POST /upload/mask).

        Used for inpainting / mask-editing flows. ``original_ref`` identifies the
        base image the mask belongs to and accepts either the dict returned by
        :meth:`upload_image` or a bare filename.

            base = client.upload_image("photo.png")
            mask = client.upload_mask("mask.png", base)

        Args:
            path_or_bytes: Local file path or raw mask-image bytes
            original_ref: The base image (upload_image() result dict, or filename)
            filename: Name to store on the server (defaults to the source name)
            subfolder: Optional subfolder beneath the target folder
            overwrite: Replace an existing file instead of letting the server rename
            type: "input" (default), "temp", or "output"

        Returns:
            Same shape as :meth:`upload_image`.

        Raises:
            Same as :meth:`upload_image`, plus ValidationError if original_ref
            does not identify a base image.
        """
        return self._upload_asset(
            "/upload/mask",
            path_or_bytes,
            filename=filename,
            subfolder=subfolder,
            overwrite=overwrite,
            folder_type=type,
            extra_fields={"original_ref": _normalize_original_ref(original_ref)},
        )

    def upload_audio(
        self,
        path_or_bytes: str | Path | bytes | bytearray | memoryview,
        *,
        filename: str | None = None,
        subfolder: str = "",
        overwrite: bool = False,
        type: str = "input",
    ) -> dict:
        """
        Upload an audio file into ComfyUI's input folder.

        ComfyUI has no ``/upload/audio`` route -- ``POST /upload/image`` is
        the server's general input-file uploader (it stores whatever it is
        given without content-type validation; this is exactly how the GUI's
        LoadAudio widget uploads). Feed the returned "ref" to a core
        ``LoadAudio`` node, e.g. via ``separate_audio()``.

        For raw bytes without a ``filename``, the extension is sniffed from
        audio magic bytes (flac/mp3/ogg/wav) -- LoadAudio's file list filters
        by extension, so the name matters.

        Args / returns / raises: same shape as :meth:`upload_image`.
        """
        if isinstance(path_or_bytes, (bytes, bytearray, memoryview)) and not filename:
            data = bytes(path_or_bytes)
            filename = f"comfy_headless_{uuid.uuid4().hex[:8]}{_sniff_audio_extension(data)}"
        return self._upload_asset(
            "/upload/image",
            path_or_bytes,
            filename=filename,
            subfolder=subfolder,
            overwrite=overwrite,
            folder_type=type,
        )

    # =========================================================================
    # FILE DOWNLOADS
    # =========================================================================

    def get_image(
        self, filename: str, subfolder: str = "", folder_type: str = "output"
    ) -> bytes | None:
        """
        Download a generated image.

        Args:
            filename: Image filename
            subfolder: Subfolder within output directory
            folder_type: Folder type (usually "output")

        Returns:
            Image bytes or None if download fails
        """
        try:
            params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
            response = self._get("/view", params=params, timeout=settings.comfyui.timeout_image)
            if response.ok:
                logger.debug(f"Downloaded image: {filename}")
                return response.content
        except Exception as e:
            logger.warning(f"Failed to download image {filename}: {e}")
        return None

    def get_video(
        self, filename: str, subfolder: str = "", folder_type: str = "output"
    ) -> bytes | None:
        """Download a generated video."""
        try:
            params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
            response = self._get("/view", params=params, timeout=settings.comfyui.timeout_video)
            if response.ok:
                logger.debug(f"Downloaded video: {filename}")
                return response.content
        except Exception as e:
            logger.warning(f"Failed to download video {filename}: {e}")
        return None

    def get_file(
        self, filename: str, subfolder: str = "", folder_type: str = "output"
    ) -> bytes | None:
        """
        Download any generated output file (mesh, audio, text, ...).

        ``GET /view`` serves every output type -- SaveGLB, SaveAudioAdvanced
        and SaveText register their files in ``/history`` exactly like
        SaveImage does for PNGs, so meshes and audio come back through the
        same route. Pass the ``filename``/``subfolder``/``type`` entry from a
        ``generate_3d()``/``generate_audio()``/``run_inference()`` result.
        """
        try:
            params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
            response = self._get("/view", params=params, timeout=settings.comfyui.timeout_video)
            if response.ok:
                logger.debug(f"Downloaded file: {filename}")
                return response.content
        except Exception as e:
            logger.warning(f"Failed to download file {filename}: {e}")
        return None

    # =========================================================================
    # WORKFLOW BUILDERS
    # =========================================================================
