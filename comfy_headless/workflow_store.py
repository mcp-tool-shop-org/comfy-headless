"""Workflow versioning, snapshots, caching, and DAG validation."""

from __future__ import annotations

import copy
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .logging_config import get_logger

if TYPE_CHECKING:
    from .workflows import CompiledWorkflow, WorkflowCompiler

logger = get_logger(__name__)

__all__ = [
    "WorkflowVersion",
    "WorkflowSnapshot",
    "SnapshotManager",
    "get_snapshot_manager",
    "compute_workflow_hash",
    "WorkflowCache",
    "get_workflow_cache",
    "DAGValidator",
    "validate_workflow_dag",
    "_dag_validator",
]


@dataclass
class WorkflowVersion:
    """
    Semantic version for workflows (SemVer).

    - Major: Breaking changes (restructured nodes, removed parameters)
    - Minor: Backward-compatible additions (new optional parameters)
    - Patch: Bug fixes, small clarifications
    """

    major: int = 1
    minor: int = 0
    patch: int = 0
    label: str = ""  # e.g., "beta", "rc1"

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        return f"{base}-{self.label}" if self.label else base

    @classmethod
    def parse(cls, version_str: str) -> WorkflowVersion:
        """Parse version string like '1.2.3' or '1.2.3-beta'."""
        label = ""
        if "-" in version_str:
            version_str, label = version_str.split("-", 1)
        parts = version_str.split(".")
        return cls(
            major=int(parts[0]) if len(parts) > 0 else 1,
            minor=int(parts[1]) if len(parts) > 1 else 0,
            patch=int(parts[2]) if len(parts) > 2 else 0,
            label=label,
        )

    def bump_major(self) -> WorkflowVersion:
        return WorkflowVersion(self.major + 1, 0, 0)

    def bump_minor(self) -> WorkflowVersion:
        return WorkflowVersion(self.major, self.minor + 1, 0)

    def bump_patch(self) -> WorkflowVersion:
        return WorkflowVersion(self.major, self.minor, self.patch + 1)

    def __lt__(self, other: WorkflowVersion) -> bool:
        return (self.major, self.minor, self.patch) < (other.major, other.minor, other.patch)


@dataclass
class WorkflowSnapshot:
    """
    Immutable snapshot of a compiled workflow for version control.

    Supports rollback, comparison, and audit trails.
    """

    id: str
    version: WorkflowVersion
    workflow: dict[str, Any]
    parameters: dict[str, Any]
    workflow_hash: str
    created_at: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize snapshot for storage."""
        return {
            "id": self.id,
            "version": str(self.version),
            "workflow": self.workflow,
            "parameters": self.parameters,
            "workflow_hash": self.workflow_hash,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkflowSnapshot:
        """Deserialize snapshot from storage."""
        return cls(
            id=data["id"],
            version=WorkflowVersion.parse(data["version"]),
            workflow=data["workflow"],
            parameters=data["parameters"],
            workflow_hash=data["workflow_hash"],
            created_at=data["created_at"],
            metadata=data.get("metadata", {}),
        )

    def diff(self, other: WorkflowSnapshot) -> dict[str, Any]:
        """
        Compare this snapshot with another.

        Returns a dict showing differences in parameters and workflow structure.
        """
        diffs: dict[str, Any] = {
            "version_changed": str(self.version) != str(other.version),
            "hash_changed": self.workflow_hash != other.workflow_hash,
            "parameter_changes": {},
            "node_changes": {"added": [], "removed": [], "modified": []},
        }

        # Parameter differences
        all_params = set(self.parameters.keys()) | set(other.parameters.keys())
        for param in all_params:
            old_val = self.parameters.get(param)
            new_val = other.parameters.get(param)
            if old_val != new_val:
                diffs["parameter_changes"][param] = {
                    "old": old_val,
                    "new": new_val,
                }

        # Node differences
        old_nodes = set(self.workflow.keys())
        new_nodes = set(other.workflow.keys())

        diffs["node_changes"]["added"] = list(new_nodes - old_nodes)
        diffs["node_changes"]["removed"] = list(old_nodes - new_nodes)

        for node_id in old_nodes & new_nodes:
            if self.workflow[node_id] != other.workflow[node_id]:
                diffs["node_changes"]["modified"].append(node_id)

        return diffs


class SnapshotManager:
    """
    Manages workflow snapshots for version control and rollback.

    Provides:
    - Automatic snapshot creation on compilation
    - Persistent storage (JSON files)
    - Rollback to previous versions
    - Snapshot comparison and diff
    - Retention policies (max snapshots per workflow)
    """

    def __init__(
        self,
        storage_path: str | None = None,
        max_snapshots_per_workflow: int = 10,
        auto_snapshot: bool = True,
    ) -> None:
        """
        Initialize the snapshot manager.

        Args:
            storage_path: Directory for snapshot storage. Defaults to temp dir.
            max_snapshots_per_workflow: Max snapshots to keep per workflow ID.
            auto_snapshot: Whether to auto-snapshot on compilation.
        """
        from pathlib import Path

        if storage_path:
            self.storage_path = Path(storage_path)
        else:
            from .config import get_temp_dir

            self.storage_path = get_temp_dir() / "snapshots"

        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.max_snapshots = max_snapshots_per_workflow
        self.auto_snapshot = auto_snapshot

        # In-memory index for quick lookups
        self._index: dict[str, list[str]] = {}  # workflow_id -> [snapshot_ids]
        self._load_index()

    def _load_index(self) -> None:
        """Load snapshot index from disk."""
        index_file = self.storage_path / "index.json"
        if index_file.exists():
            try:
                with open(index_file) as f:
                    self._index = json.load(f)
            except Exception as e:
                logger.warning(f"Failed to load snapshot index: {e}")
                self._index = {}
        else:
            self._index = {}

    def _save_index(self) -> None:
        """Save snapshot index to disk."""
        index_file = self.storage_path / "index.json"
        try:
            with open(index_file, "w") as f:
                json.dump(self._index, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save snapshot index: {e}")

    def _generate_snapshot_id(self, workflow_id: str) -> str:
        """Generate a unique snapshot ID."""
        import uuid

        timestamp = int(time.time())
        short_uuid = uuid.uuid4().hex[:8]
        return f"{workflow_id}_{timestamp}_{short_uuid}"

    def create_snapshot(
        self,
        compiled: CompiledWorkflow,
        metadata: dict[str, Any] | None = None,
    ) -> WorkflowSnapshot:
        """
        Create a snapshot from a compiled workflow.

        Args:
            compiled: The compiled workflow to snapshot
            metadata: Optional metadata (author, reason, etc.)

        Returns:
            The created snapshot
        """
        snapshot_id = self._generate_snapshot_id(compiled.template_id)

        # Determine version
        existing = self.list_snapshots(compiled.template_id)
        if existing:
            latest = existing[-1]
            # Bump patch version if hash changed, otherwise same version
            if latest.workflow_hash != compiled.workflow_hash:
                version = latest.version.bump_patch()
            else:
                version = latest.version
        else:
            version = WorkflowVersion(1, 0, 0)

        snapshot = WorkflowSnapshot(
            id=snapshot_id,
            version=version,
            workflow=copy.deepcopy(compiled.workflow),
            parameters=copy.deepcopy(compiled.parameters),
            workflow_hash=compiled.workflow_hash,
            created_at=time.time(),
            metadata=metadata or {},
        )

        # Save to disk
        self._save_snapshot(snapshot)

        # Update index
        if compiled.template_id not in self._index:
            self._index[compiled.template_id] = []
        self._index[compiled.template_id].append(snapshot_id)
        self._save_index()

        # Enforce retention policy
        self._enforce_retention(compiled.template_id)

        logger.debug(
            f"Created snapshot {snapshot_id} for {compiled.template_id}",
            extra={"version": str(version), "hash": compiled.workflow_hash},
        )

        return snapshot

    def _save_snapshot(self, snapshot: WorkflowSnapshot) -> None:
        """Save a snapshot to disk."""
        snapshot_file = self.storage_path / f"{snapshot.id}.json"
        with open(snapshot_file, "w") as f:
            json.dump(snapshot.to_dict(), f, indent=2)

    def _load_snapshot(self, snapshot_id: str) -> WorkflowSnapshot | None:
        """Load a snapshot from disk."""
        snapshot_file = self.storage_path / f"{snapshot_id}.json"
        if not snapshot_file.exists():
            return None
        try:
            with open(snapshot_file) as f:
                data = json.load(f)
            return WorkflowSnapshot.from_dict(data)
        except Exception as e:
            logger.warning(f"Failed to load snapshot {snapshot_id}: {e}")
            return None

    def _enforce_retention(self, workflow_id: str) -> None:
        """Remove old snapshots beyond the retention limit."""
        snapshot_ids = self._index.get(workflow_id, [])
        if len(snapshot_ids) <= self.max_snapshots:
            return

        # Remove oldest snapshots
        to_remove = snapshot_ids[: -self.max_snapshots]
        for snapshot_id in to_remove:
            self.delete_snapshot(snapshot_id)

        self._index[workflow_id] = snapshot_ids[-self.max_snapshots :]
        self._save_index()

    def get_snapshot(self, snapshot_id: str) -> WorkflowSnapshot | None:
        """Get a snapshot by ID."""
        return self._load_snapshot(snapshot_id)

    def list_snapshots(
        self,
        workflow_id: str,
        limit: int | None = None,
    ) -> list[WorkflowSnapshot]:
        """
        List all snapshots for a workflow.

        Args:
            workflow_id: The workflow template ID
            limit: Maximum number of snapshots to return (most recent)

        Returns:
            List of snapshots, sorted by creation time (oldest first)
        """
        snapshot_ids = self._index.get(workflow_id, [])
        if limit:
            snapshot_ids = snapshot_ids[-limit:]

        snapshots = []
        for sid in snapshot_ids:
            snapshot = self._load_snapshot(sid)
            if snapshot:
                snapshots.append(snapshot)

        return sorted(snapshots, key=lambda s: s.created_at)

    def get_latest(self, workflow_id: str) -> WorkflowSnapshot | None:
        """Get the most recent snapshot for a workflow."""
        snapshots = self.list_snapshots(workflow_id, limit=1)
        return snapshots[-1] if snapshots else None

    def rollback(
        self,
        snapshot_id: str,
        _compiler: WorkflowCompiler | None = None,
    ) -> CompiledWorkflow | None:
        """
        Rollback to a previous snapshot.

        Args:
            snapshot_id: The snapshot to restore
            compiler: Optional compiler for re-compilation

        Returns:
            A CompiledWorkflow from the snapshot, or None if not found
        """
        snapshot = self.get_snapshot(snapshot_id)
        if not snapshot:
            logger.warning(f"Snapshot not found: {snapshot_id}")
            return None

        # Extract workflow ID from snapshot ID
        parts = snapshot_id.rsplit("_", 2)
        workflow_id = parts[0] if len(parts) >= 3 else "unknown"

        from .workflows import CompiledWorkflow

        compiled = CompiledWorkflow(
            template_id=workflow_id,
            template_name=f"Restored from {snapshot_id}",
            workflow=copy.deepcopy(snapshot.workflow),
            parameters=copy.deepcopy(snapshot.parameters),
            is_valid=True,
            version=str(snapshot.version),
            workflow_hash=snapshot.workflow_hash,
            compiled_at=time.time(),
        )

        logger.info(
            f"Rolled back to snapshot {snapshot_id}", extra={"version": str(snapshot.version)}
        )

        return compiled

    def compare(
        self,
        snapshot_id_a: str,
        snapshot_id_b: str,
    ) -> dict[str, Any] | None:
        """
        Compare two snapshots.

        Args:
            snapshot_id_a: First snapshot ID
            snapshot_id_b: Second snapshot ID

        Returns:
            Diff dictionary or None if either snapshot not found
        """
        snapshot_a = self.get_snapshot(snapshot_id_a)
        snapshot_b = self.get_snapshot(snapshot_id_b)

        if not snapshot_a or not snapshot_b:
            return None

        return snapshot_a.diff(snapshot_b)

    def delete_snapshot(self, snapshot_id: str) -> bool:
        """Delete a snapshot."""
        snapshot_file = self.storage_path / f"{snapshot_id}.json"
        if snapshot_file.exists():
            try:
                snapshot_file.unlink()
                logger.debug(f"Deleted snapshot: {snapshot_id}")
                return True
            except Exception as e:
                logger.warning(f"Failed to delete snapshot {snapshot_id}: {e}")
                return False
        return False

    def stats(self) -> dict[str, Any]:
        """Get snapshot manager statistics."""
        total_snapshots = sum(len(ids) for ids in self._index.values())
        return {
            "storage_path": str(self.storage_path),
            "workflow_count": len(self._index),
            "total_snapshots": total_snapshots,
            "max_per_workflow": self.max_snapshots,
            "auto_snapshot": self.auto_snapshot,
        }


# Global snapshot manager instance
_snapshot_manager: SnapshotManager | None = None


def get_snapshot_manager(
    storage_path: str | None = None,
    max_snapshots: int = 10,
) -> SnapshotManager:
    """Get the global snapshot manager."""
    global _snapshot_manager
    if _snapshot_manager is None:
        _snapshot_manager = SnapshotManager(
            storage_path=storage_path,
            max_snapshots_per_workflow=max_snapshots,
        )
    return _snapshot_manager


# =============================================================================
# WORKFLOW HASHING AND CACHING
# =============================================================================


def compute_workflow_hash(workflow: dict[str, Any]) -> str:
    """
    Compute a deterministic hash for a workflow.

    Used for change detection and caching.
    """
    # Sort keys for deterministic serialization
    serialized = json.dumps(workflow, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode()).hexdigest()[:16]


class WorkflowCache:
    """
    LRU cache for compiled workflows with TTL support.

    Reduces compilation overhead for repeated requests.
    """

    def __init__(self, max_size: int = 100, ttl_seconds: int = 300) -> None:
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[CompiledWorkflow, float]] = {}
        self._access_order: list[str] = []

    def _make_key(self, template_id: str, params: dict[str, Any], preset: str | None) -> str:
        """Create cache key from compilation inputs."""
        params_hash = hashlib.md5(json.dumps(params, sort_keys=True).encode()).hexdigest()[:8]
        return f"{template_id}:{preset or 'none'}:{params_hash}"

    def get(
        self, template_id: str, params: dict[str, Any], preset: str | None = None
    ) -> CompiledWorkflow | None:
        """Get cached workflow if valid."""
        key = self._make_key(template_id, params, preset)

        if key not in self._cache:
            return None

        workflow, timestamp = self._cache[key]

        # Check TTL
        if time.time() - timestamp > self.ttl_seconds:
            del self._cache[key]
            if key in self._access_order:
                self._access_order.remove(key)
            logger.debug(f"Cache expired: {key}")
            return None

        # Update access order (LRU)
        if key in self._access_order:
            self._access_order.remove(key)
        self._access_order.append(key)

        logger.debug(f"Cache hit: {key}")
        return workflow

    def set(
        self,
        template_id: str,
        params: dict[str, Any],
        preset: str | None,
        workflow: CompiledWorkflow,
    ) -> None:
        """Cache a compiled workflow."""
        key = self._make_key(template_id, params, preset)

        # Evict if at capacity
        while len(self._cache) >= self.max_size and self._access_order:
            oldest_key = self._access_order.pop(0)
            if oldest_key in self._cache:
                del self._cache[oldest_key]
                logger.debug(f"Cache evicted: {oldest_key}")

        self._cache[key] = (workflow, time.time())
        self._access_order.append(key)
        logger.debug(f"Cache set: {key}")

    def invalidate(self, template_id: str | None = None) -> None:
        """Invalidate cache entries."""
        if template_id:
            # Invalidate specific template
            keys_to_remove = [k for k in self._cache if k.startswith(f"{template_id}:")]
            for key in keys_to_remove:
                del self._cache[key]
                if key in self._access_order:
                    self._access_order.remove(key)
            logger.debug(f"Cache invalidated for template: {template_id}")
        else:
            # Clear all
            self._cache.clear()
            self._access_order.clear()
            logger.debug("Cache cleared")

    def stats(self) -> dict[str, Any]:
        """Get cache statistics."""
        return {
            "size": len(self._cache),
            "max_size": self.max_size,
            "ttl_seconds": self.ttl_seconds,
        }


# Global cache instance
_workflow_cache = WorkflowCache()


def get_workflow_cache() -> WorkflowCache:
    """Get the global workflow cache."""
    return _workflow_cache


# =============================================================================
# DAG VALIDATION (2026: Node-level type checking)
# =============================================================================


class DAGValidator:
    """
    Validates workflow DAG structure.

    Checks:
    - No cycles (must be acyclic)
    - All referenced nodes exist
    - Node type constraints
    - Input/output compatibility

    Node output types can be fetched dynamically from ComfyUI or use
    the static fallback list.
    """

    # Known node types and their outputs (static fallback)
    NODE_OUTPUTS = {
        "CheckpointLoaderSimple": ["MODEL", "CLIP", "VAE"],
        "CLIPTextEncode": ["CONDITIONING"],
        "EmptyLatentImage": ["LATENT"],
        "KSampler": ["LATENT"],
        "VAEDecode": ["IMAGE"],
        "VAEEncode": ["LATENT"],
        "SaveImage": [],
        "LatentUpscale": ["LATENT"],
        "LoadImage": ["IMAGE", "MASK"],
        "ImageScale": ["IMAGE"],
        "ImageUpscaleWithModel": ["IMAGE"],
        "UpscaleModelLoader": ["UPSCALE_MODEL"],
        "SetLatentNoiseMask": ["LATENT"],
        "ControlNetLoader": ["CONTROL_NET"],
        "ControlNetApply": ["CONDITIONING"],
        "LoraLoader": ["MODEL", "CLIP"],
        "ADE_LoadAnimateDiffModel": ["MOTION_MODEL_ADE"],
        # Add more as needed
    }

    # Cache for dynamically fetched node info
    _dynamic_node_cache: dict[str, list[str]] | None = None
    _cache_timestamp: float = 0.0
    _cache_ttl: float = 300.0  # 5 minutes

    def __init__(self, comfyui_url: str | None = None) -> None:
        """
        Initialize DAGValidator.

        Args:
            comfyui_url: Optional ComfyUI URL for dynamic node fetching.
                        If None, uses static NODE_OUTPUTS only.
        """
        self.comfyui_url = comfyui_url

    def fetch_node_info(self, force: bool = False) -> dict[str, list[str]]:
        """
        Fetch node type information from ComfyUI.

        Caches results for 5 minutes to avoid repeated requests.

        Args:
            force: Force refresh even if cache is valid

        Returns:
            Dict mapping node class types to their output types
        """
        import time

        # Check cache
        if (
            not force
            and self._dynamic_node_cache is not None
            and time.time() - self._cache_timestamp < self._cache_ttl
        ):
            return self._dynamic_node_cache

        if not self.comfyui_url:
            return self.NODE_OUTPUTS.copy()

        try:
            import requests

            from .config import settings

            response = requests.get(
                f"{self.comfyui_url}/object_info", timeout=settings.comfyui.timeout_connect
            )

            if response.status_code == 200:
                data = response.json()
                node_outputs: dict[str, list[str]] = {}

                for node_type, info in data.items():
                    # Extract output types from the node info
                    output_info = info.get("output", [])
                    if isinstance(output_info, list):
                        node_outputs[node_type] = output_info
                    else:
                        node_outputs[node_type] = []

                self._dynamic_node_cache = node_outputs
                self._cache_timestamp = time.time()

                logger.debug(
                    "Fetched node info from ComfyUI", extra={"node_count": len(node_outputs)}
                )
                return node_outputs

        except Exception as e:
            logger.debug(f"Failed to fetch node info: {e}")

        # Fallback to static list
        return self.NODE_OUTPUTS.copy()

    def get_node_outputs(self, class_type: str) -> list[str] | None:
        """Get output types for a node class."""
        # Try dynamic cache first
        if self._dynamic_node_cache and class_type in self._dynamic_node_cache:
            return self._dynamic_node_cache[class_type]

        # Fall back to static list
        return self.NODE_OUTPUTS.get(class_type)

    def validate(self, workflow: dict[str, Any]) -> list[str]:
        """Validate workflow and return list of errors."""
        errors = []

        if not workflow:
            return ["Workflow is empty"]

        # Check for cycles
        cycle_error = self._check_cycles(workflow)
        if cycle_error:
            errors.append(cycle_error)

        # Validate node references
        errors.extend(self._validate_references(workflow))

        # Validate node types (if class_type present)
        errors.extend(self._validate_node_types(workflow))

        return errors

    def _check_cycles(self, workflow: dict[str, Any]) -> str | None:
        """Check for cycles in the DAG using DFS."""
        # Build adjacency list
        graph: dict[str, set[str]] = {node_id: set() for node_id in workflow}

        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs", {})
            for input_value in inputs.values():
                # Connection format: [source_node_id, output_index]
                if isinstance(input_value, list) and len(input_value) == 2:
                    source_id = str(input_value[0])
                    if source_id in workflow:
                        graph[node_id].add(source_id)

        # DFS cycle detection
        visited = set()
        rec_stack = set()

        def has_cycle(node: str) -> bool:
            visited.add(node)
            rec_stack.add(node)

            for neighbor in graph.get(node, []):
                if neighbor not in visited:
                    if has_cycle(neighbor):
                        return True
                elif neighbor in rec_stack:
                    return True

            rec_stack.remove(node)
            return False

        for node in graph:
            if node not in visited and has_cycle(node):
                return "Workflow contains a cycle (not a valid DAG)"

        return None

    def _validate_references(self, workflow: dict[str, Any]) -> list[str]:
        """Validate all node references exist."""
        errors = []
        node_ids = set(workflow.keys())

        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue

            inputs = node.get("inputs", {})
            for input_name, input_value in inputs.items():
                if isinstance(input_value, list) and len(input_value) == 2:
                    source_id = str(input_value[0])
                    if source_id not in node_ids:
                        errors.append(
                            f"Node '{node_id}' input '{input_name}' references "
                            f"non-existent node '{source_id}'"
                        )

        return errors

    def _validate_node_types(self, workflow: dict[str, Any]) -> list[str]:
        """Validate node class types and connections."""
        errors = []

        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                continue

            class_type = node.get("class_type")
            if not class_type:
                continue

            # Check if we know this node type (using dynamic or static info)
            outputs = self.get_node_outputs(class_type)
            if outputs is not None:
                inputs = node.get("inputs", {})

                for _input_name, input_value in inputs.items():
                    if isinstance(input_value, list) and len(input_value) == 2:
                        source_id = str(input_value[0])
                        output_idx = input_value[1]

                        source_node = workflow.get(source_id)
                        if source_node:
                            source_type = source_node.get("class_type")
                            source_outputs = self.get_node_outputs(source_type)
                            if source_outputs is not None and output_idx >= len(source_outputs):
                                errors.append(
                                    f"Node '{node_id}' references invalid output "
                                    f"index {output_idx} from '{source_id}' "
                                    f"(has {len(source_outputs)} outputs)"
                                )

        return errors


# Global validator (no ComfyUI URL by default - uses static list)
_dag_validator = DAGValidator()


def validate_workflow_dag(workflow: dict[str, Any], comfyui_url: str | None = None) -> list[str]:
    """
    Validate workflow DAG structure.

    Args:
        workflow: The workflow to validate
        comfyui_url: Optional ComfyUI URL for dynamic node info fetching

    Returns:
        List of validation errors (empty if valid)
    """
    if comfyui_url:
        # Use dynamic validator with URL
        validator = DAGValidator(comfyui_url=comfyui_url)
        validator.fetch_node_info()  # Pre-fetch node info
        return validator.validate(workflow)

    return _dag_validator.validate(workflow)


# =============================================================================
# GENERATION PRESETS
# =============================================================================
