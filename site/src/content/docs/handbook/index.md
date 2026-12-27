---
title: Comfy Headless Handbook
description: The complete guide to driving ComfyUI from Python — image, video, 3D, audio, inference and provenance profiles, verified node graphs, and a clean API over the full ComfyUI feature set.
sidebar:
  order: 0
---

Welcome to the **Comfy Headless Handbook**. This guide takes you from zero to generating
images, video, 3D meshes, and audio through ComfyUI programmatically, without ever opening
a node graph.

<div class="ch-cta-row">
  <a class="ch-btn-primary" href="getting-started/">Getting Started →</a>
  <a class="ch-btn-secondary" href="profiles/">The Six Profiles</a>
  <a class="ch-home-link" href="../">← Comfy Headless Home</a>
</div>

## What Comfy Headless actually is

It is a **graph emitter and poller**. You call a Python function; it builds a ComfyUI
API-format JSON graph, submits it to `/prompt`, polls `/history` until the job finishes,
and fetches the generated files via `/view`.

<div class="ch-flow-grid">
  <div class="ch-card">
    <span class="ch-step-badge">Stage 1</span>
    <h3>Your Python Call</h3>
    <p>Invoke <code>generate_image()</code>, <code>generate_video()</code>, <code>generate_3d()</code>, <code>generate_audio()</code>, or <code>run_inference()</code> with a preset.</p>
  </div>
  <div class="ch-card">
    <span class="ch-step-badge">Stage 2</span>
    <h3>Build API-Format Graph</h3>
    <p>Composes a verified ComfyUI JSON graph using recorded core or pack-declared node types.</p>
  </div>
  <div class="ch-card">
    <span class="ch-step-badge">Stage 3</span>
    <h3>POST /prompt &amp; Poll /history</h3>
    <p>Submits the graph to your local or remote ComfyUI server and tracks progress via HTTP polling or WebSocket.</p>
  </div>
  <div class="ch-card">
    <span class="ch-step-badge">Stage 4</span>
    <h3>Retrieve via GET /view</h3>
    <p>Returns a consistent Python dict carrying output paths, metadata, and seed ready for <code>get_file()</code>.</p>
  </div>
</div>

<div class="ch-validation-note">
  <strong>Catalog Preflight:</strong> Every emitted node type is validated against live <code>GET /object_info</code> so missing custom packs raise a clear <code>MissingNodePackError</code> before you spend a run.
</div>

Holding that model in your head explains most of the library's behaviour. It does not wrap
ComfyUI's Python internals and does not run models itself — it composes node graphs and
hands them to a ComfyUI server you point it at. Everything it can do is something ComfyUI
can do; the value is that you express it in a function call instead of a canvas.

## Why v3.0 exists

Because the library emits node names, a node that ComfyUI has renamed or removed becomes a
shipped bug. The graph is rejected at submit time with an opaque error, and nothing warns
you beforehand.

In August 2026 every node type this library emits was audited against the live ComfyUI
catalog. **Nine no longer existed.** They had been wrapper-pack nodes mislabelled as core;
ComfyUI kept the generic sampler path and the per-family latent nodes, and dropped the
family-specific pipelines.

v3.0 removes them, rebuilds the affected graphs on verified nodes, and adds the machinery
so the rot is visible next time:

- Every emitted node type is recorded with its provenance — core, or which pack supplies it
- `check_workflow_dependencies()` reports what a target server is missing
- `require_workflow_dependencies()` raises a named error instead of letting `/prompt` fail
  cryptically
- A contract test builds every preset and asserts no removed node, no undeclared node, no
  dangling reference

If you take one habit from this handbook: **check dependencies before you spend a run.**

## What v3.1 adds

v3.1 grows the library from two workflow surfaces to **six profiles** — Image, Video,
3D, Inference, Metadata, Audio — on a shared addressing/typing layer that speaks
ComfyUI's own validation rules. Meshes (Hunyuan3D-2), music (ACE-Step 1.5), captions and
detections (Florence-2), and PNG provenance round-trips all ride the same routes the
library already used; no new endpoints, the same dict-returning call shape. See
[The Six Profiles](profiles/).

## Where to go next

| You want to | Read |
| :--- | :--- |
| Install and generate your first image | [Getting Started](getting-started/) |
| Learn the day-to-day API | [Usage](usage/) |
| Meshes, music, captions, provenance | [The Six Profiles](profiles/) |
| Pick a video model for your GPU | [Video Models](video-models/) |
| Configure URLs, timeouts, features | [Configuration](configuration/) |
| Look up an exact signature | [API Reference](api-reference/) |
| Understand the internals | [Architecture](architecture/) |
| You are new to all of this | [For Beginners](beginners/) |

## At a glance

<div class="ch-glance-grid">
  <div class="ch-card">
    <h3>Six Unified Profiles</h3>
    <p>Image (8 presets + Qwen-Image), Video (26 presets across 9 families), 3D (Hunyuan3D-2 → GLB), Audio (ACE-Step 1.5 → flac/mp3/opus), Inference, and PNG Provenance.</p>
  </div>
  <div class="ch-card">
    <h3>All-Core Defaults</h3>
    <p>Six of nine video families plus 3D and Audio run on stock ComfyUI core nodes with zero wrapper packs required.</p>
  </div>
  <div class="ch-card">
    <h3>Modular ~2 MB Core</h3>
    <p>Install only what you need: <code>[ai]</code>, <code>[websocket]</code>, <code>[ui]</code>, <code>[health]</code>, <code>[validation]</code>, and <code>[observability]</code> load lazily.</p>
  </div>
  <div class="ch-card">
    <h3>Python 3.10+ · MIT</h3>
    <p>Structured errors with code, message, and hint; defaults to <code>http://localhost:8188</code> with optional local <a href="https://ollama.com/">Ollama</a> prompt enhancement.</p>
  </div>
</div>
