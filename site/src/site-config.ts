import type { SiteConfig } from '@mcptoolshop/site-theme';

export const config: SiteConfig = {
  title: 'comfy-headless',
  description:
    'Drive ComfyUI from Python. Builds and runs ComfyUI API-format graphs — image, video, 3D, audio, inference and provenance profiles, verified node types, and a clean API with no node canvas.',
  logoBadge: 'CH',
  brandName: 'comfy-headless',
  handbookUrl: 'handbook/',
  handbookLabel: 'Handbook',
  repoUrl: 'https://github.com/mcp-tool-shop-org/comfy-headless',
  packageUrl: 'https://pypi.org/project/comfy-headless/',
  packageLabel: 'PyPI',
  footerText:
    'MIT Licensed — built by <a href="https://github.com/mcp-tool-shop-org" style="color:var(--color-muted);text-decoration:underline">mcp-tool-shop-org</a>',

  hero: {
    badge: 'v3.1.2 · Python 3.10+ · MIT',
    headline: 'Drive ComfyUI from Python.',
    headlineAccent: 'No node graph.',
    description:
      'Build and run ComfyUI API-format graphs across six profiles — image, video, 3D, audio, inference, and provenance — with 26 video presets across 9 model families and every emitted node verified against the live ComfyUI catalog.',
    primaryCta: { href: '#quickstart', label: 'Quick start' },
    secondaryCta: { href: 'handbook/', label: 'Read the Handbook' },
    previews: [
      {
        label: 'Install',
        code: 'pip install comfy-headless[standard]',
      },
      {
        label: 'Generate image',
        code: 'ComfyClient().generate_image("a sunset over mountains", preset="hd")',
      },
      {
        label: 'Generate video',
        code: 'ComfyClient().generate_video("slow mountain pan", preset="ltx_quality")',
      },
    ],
  },

  sections: [
    {
      kind: 'features',
      id: 'features',
      title: 'Everything ComfyUI, none of the node graph',
      subtitle: 'A clean Python API over the full ComfyUI workflow catalog.',
      features: [
        {
          title: 'Six workflow profiles',
          desc: 'Image (SDXL + Qwen-Image txt2img, edit, ControlNet), video, 3D meshes (Hunyuan3D-2), audio (ACE-Step 1.5 music + stems), inference (caption, detect, segment, OCR), and PNG provenance on one client.',
        },
        {
          title: 'Verified node graphs',
          desc: 'Every emitted node type is checked against the live ComfyUI catalog. Dependency checks name the missing node and pack before you spend a run.',
        },
        {
          title: '26 video presets, 9 families',
          desc: 'LTX-Video, Hunyuan 1.5 (t2v & true i2v), Wan, Mochi, SVD, AnimateDiff, and CogVideoX with curated resolution, frame count, and step defaults — six families run on stock core nodes.',
        },
        {
          title: 'AI prompt intelligence',
          desc: 'Optional local Ollama analysis detects intent, style, and subject, then enhances prompts and matching negatives without leaving your workstation.',
        },
        {
          title: 'Modular by design',
          desc: 'The core package is ~2 MB with zero heavy dependencies. AI, WebSocket progress, Gradio UI, health checks, validation, and tracing load lazily via opt-in extras.',
        },
        {
          title: 'Structured errors & retries',
          desc: 'Every exception carries a machine-readable code, clear message, and remediation hint, backed by circuit-breaker retries and WebSocket progress hooks.',
        },
      ],
    },
    {
      kind: 'data-table',
      id: 'extras',
      title: 'Installation extras',
      subtitle: 'Install only the capabilities your workflow needs.',
      columns: ['Extra', 'What it adds'],
      rows: [
        ['`comfy-headless`', 'Core client, graph builders, presets — ~2 MB, no heavy deps'],
        ['`comfy-headless[standard]`', 'Recommended: core + local Ollama AI + WebSocket progress'],
        ['`comfy-headless[ai]`', 'Prompt analysis and enhancement via local Ollama'],
        ['`comfy-headless[websocket]`', 'Real-time generation progress over WebSocket'],
        ['`comfy-headless[ui]`', 'Gradio web interface (Ocean Mist theme, localhost:7861)'],
        ['`comfy-headless[health]`', 'System health checks and VRAM monitoring'],
        ['`comfy-headless[validation]`', 'Pydantic-backed configuration validation'],
        ['`comfy-headless[observability]`', 'OpenTelemetry tracing'],
        ['`comfy-headless[full]`', 'Everything above'],
      ],
    },
    {
      kind: 'code-cards',
      id: 'quickstart',
      title: 'Quick start',
      subtitle: 'Copy-ready Python and CLI recipes across all six profiles.',
      cards: [
        {
          title: 'Install & launch web UI',
          code: '# Recommended install\npip install comfy-headless[standard]\n\n# Optional Gradio UI (requires [ui])\ncomfy-headless   # -> http://localhost:7861',
        },
        {
          title: 'Generate an image (local or remote)',
          code: 'from comfy_headless import ComfyClient\n\n# Defaults to http://localhost:8188 (or set COMFY_HEADLESS_COMFYUI__URL)\nclient = ComfyClient()\nresult = client.generate_image(\n    "a photorealistic forest at golden hour",\n    preset="hd",\n)\nprint(result["images"])',
        },
        {
          title: 'Generate video sized to your GPU',
          code: 'from comfy_headless import ComfyClient, get_recommended_preset\n\nclient = ComfyClient()\npreset = get_recommended_preset(vram_gb=16)\nresult = client.generate_video(\n    "a slow pan across a mountain range",\n    preset=preset,\n)\nprint(result["videos"])',
        },
        {
          title: 'Generate a 3D mesh',
          code: '# Hunyuan3D-2, all core nodes — no wrapper packs\nresult = client.generate_3d("character.png", preset="detail")\nglb = client.get_file(**result["meshes"][0])\nopen("character.glb", "wb").write(glb)',
        },
        {
          title: 'Generate music',
          code: '# ACE-Step 1.5 — MIT weights, all core nodes\nresult = client.generate_audio(\n    tags="lo-fi, jazz, mellow, rainy night",\n    preset="music",\n    seconds=30,\n)\nflac = client.get_file(**result["audios"][0])',
        },
        {
          title: 'Ask about an image',
          code: '# Requires comfyui-florence2 custom pack on ComfyUI\nr = client.run_inference("photo.png", task="caption")\nprint(r["text"])\n\nr = client.run_inference("photo.png", task="detect", text_input="the red car")\nprint(r["text"])  # bounding boxes as JSON',
        },
        {
          title: 'Re-run a PNG’s graph',
          code: 'from comfy_headless import extract_prompt_graph\n\ngraph = extract_prompt_graph("output.png")\nresult = client.rerun_from_png("output.png")',
        },
        {
          title: 'Preflight dependencies before a run',
          code: 'workflow = client.build_video_workflow("a cat walking")\n\nreport = client.check_workflow_dependencies(workflow)\nprint(report["missing_packs"])  # empty means ready\n\n# Or fail fast with MissingNodePackError\nclient.require_workflow_dependencies(workflow)',
        },
      ],
    },
    {
      kind: 'features',
      id: 'design',
      title: 'Built for every level',
      subtitle: 'From quick experiments to headless production pipelines.',
      features: [
        {
          title: 'For users',
          desc: 'Curated presets and optional local Ollama prompt enhancement produce reliable renders without manual prompt engineering or node wiring.',
        },
        {
          title: 'For developers',
          desc: 'Clean dict-returning Python API with full escape hatches to raw ComfyUI JSON graphs, structured errors, and WebSocket callbacks.',
        },
        {
          title: 'For pipelines',
          desc: 'Headless operation, modular ~2 MB core install, and environment-driven configuration fit cleanly into CI, batch renderers, and automation.',
        },
      ],
    },
  ],
};
