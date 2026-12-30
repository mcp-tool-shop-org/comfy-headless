"""Shared Gradio launch policy and accessible component behavior."""

import os
from typing import Any

import gradio as gr

from .theme import create_comfy_theme, get_css


def launch_options(host: str, share: bool) -> dict[str, Any]:
    """Only the operator can authorize a public bind or tunnel."""
    user = os.getenv("COMFY_HEADLESS_UI_USER", "").strip()
    password = os.getenv("COMFY_HEADLESS_UI_PASSWORD", "")
    if (share or host not in {"127.0.0.1", "localhost", "::1"} or user or password) and not (
        user and password.strip()
    ):
        raise ValueError("Set COMFY_HEADLESS_UI_USER and COMFY_HEADLESS_UI_PASSWORD before sharing")
    return {"server_name": host, "share": share, "auth": (user, password) if user else None}


def status(*args: Any, **kwargs: Any) -> gr.Markdown:
    return gr.Markdown(*args, elem_classes=["live-status"], **kwargs)


# Tabs and accordions are mounted lazily. Observe inserted subtrees, not text changes.
ACCESSIBILITY_JS = """() => {
  const mark = root => {
    const nodes = [...root.querySelectorAll(".live-status")];
    if (root.matches?.(".live-status")) nodes.push(root);
    for (const el of nodes) {
      el.setAttribute("role", "status");
      el.setAttribute("aria-live", "polite");
      el.setAttribute("aria-atomic", "true");
    }
  };
  mark(document);
  new MutationObserver(changes => {
    for (const change of changes) for (const node of change.addedNodes)
      if (node.nodeType === 1) mark(node);
  }).observe(document.body, {childList:true, subtree:true});
}"""


def presentation() -> dict[str, Any]:
    return {"theme": create_comfy_theme(), "css": get_css(), "js": ACCESSIBILITY_JS}


def block_options() -> dict[str, Any]:
    return presentation() if gr.__version__.startswith("5.") else {}


def serve(app: gr.Blocks, **options: Any) -> None:
    if not gr.__version__.startswith("5."):
        options.update(presentation())
    app.launch(**options)
