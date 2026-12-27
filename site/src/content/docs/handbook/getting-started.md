---
title: Getting Started
description: Install Comfy Headless, point it at a ComfyUI server, and generate your first image, video, 3D mesh, or track.
sidebar:
  order: 1
---

## Install

Requires **Python 3.10+** and a running **ComfyUI** server (defaults to `http://localhost:8188`). Optional AI prompt enhancement uses local Ollama.

```bash
# Recommended for most users (core + AI prompt enhancement + WebSocket progress)
pip install comfy-headless[standard]
```

Other install footprints (see [Configuration](../configuration/) for the full extras table):

```bash
# Core client only (~2 MB, zero heavy dependencies)
pip install comfy-headless

# Everything, including the Gradio web UI
pip install comfy-headless[full]
```

## Verify the install

```bash
comfy-headless --version
comfy-headless --check       # which optional features are active
comfy-headless --diagnose    # version, Python, features, resolved config
```

`--diagnose` is the fastest way to answer "why isn't this working" — it prints the
resolved ComfyUI URL alongside feature availability.

## Prerequisites

| Requirement | Notes |
| :--- | :--- |
| **Python 3.10+** | Checked at install time |
| **A running ComfyUI** | Comfy Headless is a client — it does not render anything itself (`http://localhost:8188` default) |
| **Ollama *(optional)*** | Only needed for local AI prompt enhancement (`[ai]` extra) |

## Your first image

```python
from comfy_headless import ComfyClient

client = ComfyClient()                  # http://localhost:8188
result = client.generate_image("a beautiful sunset over mountains")

print(result["success"])                # True
print(result["images"])                 # list of output paths
print(result["seed"])                   # the seed actually used
```

Every generation call returns a **dict**, not a custom result object. Common keys are
`success`, `prompt_id`, `error`, `seed`, `preset`, and the profile's output key:
`images`, `videos`, `meshes`, `audios`, or `text`.

### Pointing at a different server

```python
client = ComfyClient("http://192.168.1.50:8188")
```

Or set it in the environment, which is usually better for anything scripted:

```bash
export COMFY_HEADLESS_COMFYUI__URL=http://192.168.1.50:8188
```

Note the `__` double underscore — it separates the config section from the key. See
[Configuration](../configuration/).

## Check the server is reachable

```python
if not client.is_online():
    raise SystemExit("ComfyUI is not responding")

print(client.get_vram_gb(), "GB total VRAM")
print(client.get_free_vram_gb(), "GB free")
```

`client.ensure_online()` does the same thing but raises `ComfyUIOfflineError` instead of
returning a boolean.

## Use a preset

Presets set resolution, steps, and CFG together, and override any individual values you
also pass:

```python
result = client.generate_image("a mountain lake at dawn", preset="hd")
```

Available: `draft`, `fast`, `quality`, `hd`, `portrait`, `landscape`, `cinematic`,
`square`.

```python
from comfy_headless import list_presets
print(list_presets())
```

## Your first video

```python
result = client.generate_video(
    "a slow pan across a mountain range",
    preset="ltx_quality",
)
print(result["videos"])
```

Video is selected **by preset**, not by model name — there is no `model` argument. If you
are unsure which preset your GPU can handle:

```python
from comfy_headless import get_recommended_preset
print(get_recommended_preset(vram_gb=16))
```

See [Video Models](../video-models/) for the full list and what each family needs.

## Your first mesh, track, and caption

The same client covers the remaining profiles — every call returns the same dict shape,
and `get_file()` fetches any binary output. See [The Six Profiles](../profiles/) for full
details.

### 3D Mesh (all core nodes)

```python
result = client.generate_3d("character.png", preset="detail")
open("character.glb", "wb").write(client.get_file(**result["meshes"][0]))
```

### Audio & Music (all core nodes, MIT weights)

```python
result = client.generate_audio(tags="lo-fi, jazz, mellow", seconds=30)
open("track.flac", "wb").write(client.get_file(**result["audios"][0]))
```

### Image Inference (requires `comfyui-florence2` pack)

```python
result = client.run_inference("photo.png", task="caption")
print(result["text"])
```

## Before you spend a long run

Video and inference graphs can require custom node packs. Ask first — or fail fast with
`MissingNodePackError` — rather than discovering a missing node at submit time:

```python
workflow = client.build_video_workflow("a cat walking")

# Inspect missing packs as a dict
report = client.check_workflow_dependencies(workflow)
if report["missing_packs"]:
    print("Install these first:", report["missing_packs"])

# Or enforce automatically (raises MissingNodePackError if anything is missing)
client.require_workflow_dependencies(workflow)
```

## Troubleshooting

| Symptom | Likely cause |
| :--- | :--- |
| `ComfyUIOfflineError` | ComfyUI isn't running, or the URL is wrong — check `--diagnose` |
| `MissingNodePackError` | The graph needs a custom node pack this server doesn't have |
| `GenerationTimeoutError` | Model still loading, or the job is genuinely slow — raise `timeout` |
| AI functions missing | Install `[ai]` and start Ollama |
| Import error on `launch` | Install `[ui]` |

## Next

- [Usage](../usage/) — the day-to-day API
- [For Beginners](../beginners/) — a gentler introduction if the above moved too fast
