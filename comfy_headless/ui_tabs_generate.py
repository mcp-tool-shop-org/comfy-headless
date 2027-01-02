"""Gradio UI builders for the Prompt Studio sidebar, Image tab, and Video tab."""

from __future__ import annotations

from typing import Any


def build_prompt_studio_sidebar(ui_mod: Any) -> tuple[Any, Any, Any, Any]:
    """Build the Prompt Studio right sidebar."""
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Sidebar(position="right", open=False, elem_id="prompt-studio-sidebar"):
        gr.Markdown("## Prompt Studio")
        gr.Markdown("Enhance your prompts with AI assistance.")

        enhance_mode = gr.Radio(
            choices=["Fast", "Standard", "Cinematic"],
            value="Standard",
            label="Enhancement Mode",
        )

        with gr.Accordion("Style Presets", open=False):
            style_category = gr.Dropdown(
                choices=[
                    "Photorealistic",
                    "Artistic",
                    "Anime",
                    "Fantasy",
                    "Sci-Fi",
                    "Abstract",
                ],
                value="Photorealistic",
                label="Style Category",
            )

        enhance_btn = gr.Button("Enhance Prompt", variant="primary")
        enhance_status = live_status("")

        gr.Markdown("---")
        gr.Markdown("*Powered by local LLM via Ollama*")

    return enhance_mode, style_category, enhance_btn, enhance_status


def build_image_tab(
    ui_mod: Any,
    enhance_mode: Any,
    style_category: Any,
    enhance_btn: Any,
    enhance_status: Any,
) -> None:
    """Build the Image generation tab and wire its handlers."""
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("Image", id="image"):
        with gr.Row():
            with gr.Column(scale=1):
                prompt = gr.Textbox(label="Prompt", lines=3)
                negative_prompt = gr.Textbox(
                    label="Negative Prompt",
                    placeholder="Optional: things to avoid in the image...",
                    lines=2,
                )

                with gr.Accordion("Settings", open=True):
                    preset = gr.Dropdown(
                        choices=list(ui_mod.PRESETS.keys()),
                        value="Quality (1024px)",
                        label="Preset",
                    )
                    with gr.Row():
                        width = gr.Slider(256, 2048, value=768, step=64, label="Width")
                        height = gr.Slider(256, 2048, value=768, step=64, label="Height")

                    steps = gr.Slider(1, 100, value=25, step=1, label="Steps")
                    cfg = gr.Slider(1, 20, value=7.0, step=0.5, label="CFG Scale")

                    with gr.Row():
                        sampler = gr.Dropdown(
                            choices=ui_mod.refresh_samplers(),
                            value="euler_ancestral",
                            label="Sampler",
                        )
                        scheduler = gr.Dropdown(
                            choices=ui_mod.refresh_schedulers(),
                            value="normal",
                            label="Scheduler",
                        )

                    checkpoint = gr.Dropdown(
                        choices=ui_mod.refresh_models(),
                        label="Model",
                        allow_custom_value=True,
                    )
                    seed = gr.Number(value=-1, label="Seed (-1 = random)", precision=0)

                with gr.Row():
                    generate_btn = gr.Button(
                        "Generate",
                        variant="primary",
                        elem_classes=["generate-btn"],
                        scale=3,
                    )
                    cancel_btn = gr.Button("Cancel", scale=1)

            with gr.Column(scale=1):
                output_image = gr.Image(label="Output", type="filepath", height=512)
                output_info = live_status("")

        preset.change(ui_mod.apply_preset, inputs=[preset], outputs=[width, height, steps])
        generate_btn.click(
            ui_mod.generate_image,
            inputs=[
                prompt,
                negative_prompt,
                checkpoint,
                width,
                height,
                steps,
                cfg,
                sampler,
                scheduler,
                seed,
            ],
            outputs=[output_image, output_info],
        )
        cancel_btn.click(ui_mod.cancel_generation, outputs=[output_info])
        enhance_btn.click(
            ui_mod.enhance_prompt_with_ollama,
            inputs=[prompt, enhance_mode, style_category],
            outputs=[prompt, enhance_status],
        )


def build_video_tab(ui_mod: Any) -> None:
    """Build the Video generation tab and wire its handlers."""
    gr = ui_mod.gr
    live_status = ui_mod.live_status

    with gr.Tab("Video", id="video"):
        with gr.Row():
            with gr.Column(scale=1):
                video_prompt = gr.Textbox(
                    label="Prompt",
                    placeholder="Describe the video you want to generate...",
                    lines=3,
                )
                video_negative = gr.Textbox(
                    label="Negative Prompt",
                    placeholder="Optional: things to avoid in the video...",
                    lines=2,
                )

                with gr.Accordion("Video Settings", open=True):
                    video_preset = gr.Dropdown(
                        choices=list(ui_mod.VIDEO_PRESET_NAMES.keys()),
                        value="Standard",
                        label="Video Preset",
                        info="Quick settings for different video styles",
                    )
                    with gr.Row():
                        video_width = gr.Slider(256, 1024, value=512, step=64, label="Width")
                        video_height = gr.Slider(256, 1024, value=512, step=64, label="Height")
                    with gr.Row():
                        video_frames = gr.Slider(8, 32, value=16, step=1, label="Frames")
                        video_fps = gr.Slider(4, 24, value=8, step=1, label="FPS")

                    video_steps = gr.Slider(1, 50, value=20, step=1, label="Steps")
                    video_cfg = gr.Slider(1, 15, value=7.0, step=0.5, label="CFG Scale")
                    video_motion_scale = gr.Slider(
                        0.5, 2.0, value=1.0, step=0.1, label="Motion Scale"
                    )
                    video_checkpoint = gr.Dropdown(
                        choices=ui_mod.refresh_models(),
                        label="Base Model",
                        allow_custom_value=True,
                    )
                    video_motion_model = gr.Dropdown(
                        choices=ui_mod.refresh_motion_models(),
                        label="Motion Model",
                        allow_custom_value=True,
                    )
                    video_seed = gr.Number(value=-1, label="Seed (-1 = random)", precision=0)

                with gr.Row():
                    video_generate_btn = gr.Button(
                        "Generate Video",
                        variant="primary",
                        elem_classes=["generate-btn"],
                        scale=3,
                    )
                    video_cancel_btn = gr.Button("Cancel", scale=1)

            with gr.Column(scale=1):
                output_video = gr.Video(label="Output", height=512)
                video_output_info = live_status("")

        video_preset.change(
            ui_mod.apply_video_preset,
            inputs=[video_preset],
            outputs=[video_width, video_height, video_frames, video_fps, video_steps],
        )
        video_generate_btn.click(
            ui_mod.generate_video,
            inputs=[
                video_prompt,
                video_negative,
                video_checkpoint,
                video_motion_model,
                video_width,
                video_height,
                video_frames,
                video_fps,
                video_steps,
                video_cfg,
                video_motion_scale,
                video_seed,
            ],
            outputs=[output_video, video_output_info],
        )
        video_cancel_btn.click(ui_mod.cancel_generation, outputs=[video_output_info])
