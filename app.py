"""Gradio 前端網頁介面：AI 跨平台社群行銷貼文自動生成系統（極簡素雅版，免 API Key 本地運行）。"""

from __future__ import annotations

import base64
import inspect
import json
import os
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import gradio as gr
import httpx
from pydantic import BaseModel
import uvicorn

from generator import (
    DEFAULT_OLLAMA_URL,
    PostGenerationError,
    ProviderName,
    generate_social_posts,
    regenerate_platform_post,
)
from schemas import PlatformName, SocialMediaPosts

load_dotenv()

IS_CLOUD_ENV = bool(
    os.getenv("SPACE_ID")
    or os.getenv("RENDER")
    or os.getenv("RAILWAY_ENVIRONMENT")
    or os.getenv("DEPLOY_MODE", "").lower() == "cloud"
)
HAS_SERVER_GROQ_KEY = bool(os.getenv("GROQ_API_KEY", "").strip())
DEFAULT_PROVIDER_KEY: ProviderName = "groq" if IS_CLOUD_ENV else "ollama"
DEFAULT_PROVIDER_LABEL = (
    "雲端高速（Groq API）" if DEFAULT_PROVIDER_KEY == "groq" else "本地免費（Ollama · 免 API Key）"
)

CAMPAIGN_GOALS = [
    "新品上市",
    "限時優惠促銷",
    "品牌故事／日常分享",
    "痛點解決／開箱體驗",
]

PROVIDER_LABEL_TO_KEY: dict[str, ProviderName] = {
    "本地免費（Ollama · 免 API Key）": "ollama",
    "雲端高速（Groq API）": "groq",
}

PLATFORM_LABEL_TO_KEY: dict[str, PlatformName] = {
    "Facebook（故事路線）": "facebook",
    "Instagram（排版 + Hashtag）": "instagram",
    "Threads（短篇幽默）": "threads",
}

MINIMAL_CSS = """
.gradio-container {
    max-width: 1180px !important;
    margin: 0 auto !important;
}
.minimal-header {
    padding: 8px 0 16px 0;
    border-bottom: 1px solid var(--border-color-primary);
    margin-bottom: 12px;
}
.minimal-header h1 {
    font-size: 1.5rem !important;
    font-weight: 600 !important;
    letter-spacing: -0.01em;
    margin: 0 0 4px 0 !important;
}
.minimal-header p {
    font-size: 0.9rem !important;
    color: var(--body-text-color-subdued) !important;
    margin: 0 !important;
}
.meta-caption {
    font-size: 0.85rem !important;
    color: var(--body-text-color-subdued) !important;
    margin-bottom: 2px !important;
}
"""

EXAMPLES = [
    [
        "雲朵生吐司（日本麵粉手工烘焙）",
        "新品上市",
        "- 100% 日本凱撒琳麵粉與法國發酵奶油製作\n- 不加一滴水、不加防腐劑，隔天直接撕開吃依然濕潤\n- 每日限量 50 條，下午 3 點準時出爐\n- 適合當早餐、下午茶或送禮",
        "25~40 歲注重生活質感的上班族與小家庭",
        "溫暖療癒、帶點日常小確幸",
    ],
    [
        "AirSilent Pro 降噪藍牙耳機",
        "痛點解決／開箱體驗",
        "- 48dB 主動式深度降噪，捷運通勤瞬間靜音\n- 單次充電續航 10 小時，搭配充電盒共 40 小時\n- 單耳僅 4.2 克，久戴不壓耳\n- IPX5 生活防水，運動流汗也安心",
        "每日通勤的大學生、上班族與遠距工作者",
        "俐落自然、貼近通勤族痛點",
    ],
    [
        "冰感 UPF50+ 防曬連帽外套",
        "限時優惠促銷",
        "- 實測 UPF50+ 有效阻隔 99% 紫外線\n- 涼感紗線，穿上去體感降溫不悶熱\n- 隱藏式馬尾洞與指洞設計，騎車手背也防曬\n- 可收納成掌心大小，隨手放包包",
        "台灣夏天騎機車通勤族與戶外旅行愛好者",
        "輕鬆實用、懂台灣酷暑的日常",
    ],
]

IDLE_STATUS = (
    "已就緒（雲端模式）。輸入產品資訊或上傳商品圖片，再點擊「生成三平台貼文」。"
    if IS_CLOUD_ENV
    else "已就緒（免 API Key 本地模式）。輸入產品資訊或上傳商品圖片，再點擊「生成三平台貼文」。"
)
IDLE_OVERVIEW = "*生成後將在此一次預覽 Facebook、Instagram 與 Threads 的完整文案。*"
IDLE_IMAGE_ANALYSIS = "*尚未上傳商品圖片。上傳圖片後，AI 會在此顯示從圖片中觀察到的外觀、質感與氛圍重點。*"


def _textbox_with_copy(**kwargs: Any) -> gr.Textbox:
    """相容 Gradio 5 / 6 的複製按鈕參數建立 Textbox。"""
    params = inspect.signature(gr.Textbox.__init__).parameters
    if "show_copy_button" in params:
        kwargs["show_copy_button"] = True
    elif "buttons" in params:
        kwargs["buttons"] = ["copy"]
    return gr.Textbox(**kwargs)


def _get_export_dir() -> Path:
    """取得 Gradio 允許存取的匯出暫存目錄。"""
    try:
        base = Path(gr.utils.get_upload_folder())
    except Exception:
        base = Path(tempfile.gettempdir())
    export_dir = base / "ai_social_posts_exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    return export_dir


def _write_export_files(
    posts: SocialMediaPosts,
    product_name: str,
    campaign_goal: str,
    image_analysis: str = "",
) -> tuple[str, str]:
    """將驗證後的貼文寫入暫存 .md 與 .json 檔供前端下載。"""
    export_dir = _get_export_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    md_path = export_dir / f"social_posts_{stamp}.md"
    json_path = export_dir / f"social_posts_{stamp}.json"

    md_path.write_text(
        posts.to_markdown_export(
            product_name=product_name,
            campaign_goal=campaign_goal,
            image_analysis=image_analysis,
        ),
        encoding="utf-8",
    )
    json_payload: dict[str, Any] = posts.model_dump()
    if image_analysis.strip():
        json_payload["image_analysis"] = image_analysis.strip()
    json_path.write_text(
        json.dumps(json_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(md_path), str(json_path)


def _render_posts_outputs(
    posts: SocialMediaPosts,
    product_name: str,
    campaign_goal: str,
    status_md: str,
    image_analysis: str,
    history: list[dict[str, Any]],
) -> tuple[Any, ...]:
    """統一將 SocialMediaPosts 物件渲染為介面各元件的輸出值。"""
    display_name = product_name.strip() or "商品圖片企劃"
    fb_text = posts.facebook.to_formatted_text()
    ig_text = posts.instagram.to_formatted_text()
    ig_visual = posts.instagram.visual_suggestion
    threads_text = posts.threads.to_formatted_text()

    fb_stats = posts.facebook.stats_summary()
    ig_stats = posts.instagram.stats_summary()
    threads_stats = posts.threads.stats_summary()

    overview_md = posts.to_markdown_export(
        product_name=display_name,
        campaign_goal=campaign_goal,
        image_analysis=image_analysis,
    )
    analysis_md = image_analysis.strip() or IDLE_IMAGE_ANALYSIS
    md_path, json_path = _write_export_files(
        posts,
        product_name=display_name,
        campaign_goal=campaign_goal,
        image_analysis=image_analysis,
    )

    history_choices = [item["label"] for item in history]
    selected_history = history_choices[0] if history_choices else None

    return (
        status_md,
        fb_stats,
        fb_text,
        ig_stats,
        ig_text,
        ig_visual,
        threads_stats,
        threads_text,
        overview_md,
        analysis_md,
        posts.model_dump(),
        gr.update(value=md_path, interactive=True),
        gr.update(value=json_path, interactive=True),
        posts.model_dump(),
        image_analysis,
        history,
        gr.update(choices=history_choices, value=selected_history),
    )


def _error_outputs(
    error_md: str,
    current_state: dict[str, Any] | None,
    current_analysis: str,
    history: list[dict[str, Any]],
) -> tuple[Any, ...]:
    """發生錯誤時彈出明確警告並保留既有狀態。"""
    print(f"[AI Social Posts] {error_md}", file=sys.stderr, flush=True)
    try:
        gr.Warning(error_md)
    except Exception:
        pass
    history_choices = [item["label"] for item in history]
    return (
        f"⚠️ **{error_md}**",
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        gr.update(),
        current_state,
        current_analysis,
        history,
        gr.update(choices=history_choices),
    )


def _handle_generate(
    product_image: str | None,
    product_name: str,
    campaign_goal: str,
    selling_points: str,
    target_audience: str,
    brand_tone: str,
    temperature: float,
    provider_label: str,
    api_key: str,
    current_state: dict[str, Any] | None,
    current_analysis: str,
    history: list[dict[str, Any]],
) -> tuple[Any, ...]:
    """一次生成三個平台貼文（支援看商品圖構思）並記錄至工作階段歷史。"""
    provider = PROVIDER_LABEL_TO_KEY.get(provider_label, "ollama")
    try:
        result = generate_social_posts(
            product_name=product_name,
            selling_points=selling_points,
            campaign_goal=campaign_goal,
            target_audience=target_audience,
            brand_tone=brand_tone,
            image_path=product_image,
            temperature=temperature,
            provider=provider,
            api_key=api_key,
        )
    except PostGenerationError as exc:
        return _error_outputs(f"生成失敗：{exc}", current_state, current_analysis, history)
    except Exception as exc:
        traceback.print_exc()
        return _error_outputs(
            f"發生未預期錯誤：`{type(exc).__name__}: {exc}`",
            current_state,
            current_analysis,
            history,
        )

    timestamp = datetime.now().strftime("%H:%M:%S")
    display_name = product_name.strip() or "看圖生成商品"
    mode_tag = "看圖＋" if result.image_analysis else ""
    label = f"[{timestamp}] {display_name}（{mode_tag}{campaign_goal}）"
    new_entry = {
        "label": label,
        "product_name": display_name,
        "campaign_goal": campaign_goal,
        "selling_points": (selling_points or "").strip(),
        "image_analysis": result.image_analysis,
        "posts": result.posts.model_dump(),
    }
    updated_history = [new_entry, *history][:20]

    provider_tag = "本地 Ollama" if result.provider == "ollama" else "Groq 雲端"
    vision_note = f"視覺 `{result.vision_model}` + " if result.vision_model else ""
    status_md = (
        f"生成完成（{provider_tag}）· {vision_note}文案 `{result.model}` · "
        f"耗時 {result.elapsed_seconds:.2f} 秒 · Pydantic 驗證通過（第 {result.attempts} 次）"
    )
    return _render_posts_outputs(
        posts=result.posts,
        product_name=display_name,
        campaign_goal=campaign_goal,
        status_md=status_md,
        image_analysis=result.image_analysis,
        history=updated_history,
    )


def _handle_rewrite_platform(
    platform_label: str,
    rewrite_instruction: str,
    product_name: str,
    campaign_goal: str,
    selling_points: str,
    temperature: float,
    provider_label: str,
    api_key: str,
    current_state: dict[str, Any] | None,
    current_analysis: str,
    history: list[dict[str, Any]],
) -> tuple[Any, ...]:
    """僅針對使用者選擇的單一平台進行微調重寫（保留既有圖片解析語境）。"""
    if not current_state:
        return _error_outputs(
            "請先生成一次三平台貼文，再進行單平台微調重寫。",
            current_state,
            current_analysis,
            history,
        )

    platform_key = PLATFORM_LABEL_TO_KEY.get(platform_label)
    if not platform_key:
        return _error_outputs("請選擇有效的目標平台。", current_state, current_analysis, history)

    provider = PROVIDER_LABEL_TO_KEY.get(provider_label, "ollama")
    try:
        current_posts = SocialMediaPosts.model_validate(current_state)
        result = regenerate_platform_post(
            platform=platform_key,
            current_posts=current_posts,
            product_name=product_name,
            selling_points=selling_points,
            instruction=rewrite_instruction,
            campaign_goal=campaign_goal,
            image_analysis=current_analysis,
            temperature=temperature,
            provider=provider,
            api_key=api_key,
        )
    except PostGenerationError as exc:
        return _error_outputs(f"微調失敗：{exc}", current_state, current_analysis, history)
    except Exception as exc:
        traceback.print_exc()
        return _error_outputs(
            f"發生未預期錯誤：`{type(exc).__name__}: {exc}`",
            current_state,
            current_analysis,
            history,
        )

    timestamp = datetime.now().strftime("%H:%M:%S")
    display_name = product_name.strip() or "看圖生成商品"
    label = f"[{timestamp}] {display_name}（微調 {platform_key.upper()}）"
    new_entry = {
        "label": label,
        "product_name": display_name,
        "campaign_goal": campaign_goal,
        "selling_points": (selling_points or "").strip(),
        "image_analysis": current_analysis,
        "posts": result.posts.model_dump(),
    }
    updated_history = [new_entry, *history][:20]

    status_md = (
        f"已完成 {platform_label} 微調重寫 · 耗時 {result.elapsed_seconds:.2f} 秒 · "
        f"Pydantic 驗證通過（第 {result.attempts} 次）"
    )
    return _render_posts_outputs(
        posts=result.posts,
        product_name=display_name,
        campaign_goal=campaign_goal,
        status_md=status_md,
        image_analysis=current_analysis,
        history=updated_history,
    )


def _handle_load_history(
    selected_label: str | None,
    current_state: dict[str, Any] | None,
    current_analysis: str,
    history: list[dict[str, Any]],
) -> tuple[Any, ...]:
    """從本次工作階段歷史紀錄載入先前的生成結果。"""
    if not selected_label:
        return _error_outputs(IDLE_STATUS, current_state, current_analysis, history)

    matched = next((item for item in history if item["label"] == selected_label), None)
    if not matched:
        return _error_outputs("找不到對應的歷史紀錄。", current_state, current_analysis, history)

    posts = SocialMediaPosts.model_validate(matched["posts"])
    status_md = f"已載入歷史紀錄：{selected_label}"
    return _render_posts_outputs(
        posts=posts,
        product_name=matched["product_name"],
        campaign_goal=matched["campaign_goal"],
        status_md=status_md,
        image_analysis=matched.get("image_analysis", ""),
        history=history,
    )


def _handle_clear(history: list[dict[str, Any]]) -> tuple[Any, ...]:
    """清空表單、商品圖片與右側顯示（保留歷史紀錄）。"""
    history_choices = [item["label"] for item in history]
    return (
        None,
        "",
        CAMPAIGN_GOALS[0],
        "",
        "",
        "",
        IDLE_STATUS,
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        IDLE_OVERVIEW,
        IDLE_IMAGE_ANALYSIS,
        {},
        gr.update(value=None, interactive=False),
        gr.update(value=None, interactive=False),
        None,
        "",
        gr.update(choices=history_choices, value=None),
    )


def _build_minimal_theme() -> gr.themes.ThemeClass:
    """建立極簡素雅的單色中性主題。"""
    return gr.themes.Monochrome(
        radius_size=gr.themes.sizes.radius_sm,
        spacing_size=gr.themes.sizes.spacing_md,
    )


def create_app() -> gr.Blocks:
    """建構極簡素雅風格的 Gradio Blocks 應用介面。"""
    blocks_params = inspect.signature(gr.Blocks.__init__).parameters
    blocks_kwargs: dict[str, Any] = {"title": "AI 跨平台社群行銷貼文生成系統"}
    if "theme" in blocks_params:
        blocks_kwargs["theme"] = _build_minimal_theme()
    if "css" in blocks_params:
        blocks_kwargs["css"] = MINIMAL_CSS

    with gr.Blocks(**blocks_kwargs) as demo:
        current_posts_state = gr.State(value=None)
        current_analysis_state = gr.State(value="")
        history_state = gr.State(value=[])

        header_sub = (
            "資深企劃 AI 小編發文器 · 線上免費使用 · 看圖構思 · Pydantic 結構化驗證"
            if IS_CLOUD_ENV
            else "資深企劃 AI 小編發文器 · 免 API Key 本地運行 · 看圖構思 · Pydantic 結構化驗證"
        )
        gr.HTML(
            f"""
            <div class="minimal-header">
                <h1>AI 跨平台社群行銷貼文生成系統</h1>
                <p>{header_sub} · <a href="/html" style="color:inherit;text-decoration:underline;">極簡 HTML 版</a></p>
            </div>
            """
        )

        with gr.Row(equal_height=False):
            # 左欄：商品圖片與資訊輸入
            with gr.Column(scale=5):
                product_image = gr.Image(
                    label="商品圖片（選填，上傳後 AI 會看圖構思貼文）",
                    type="filepath",
                    height=200,
                )
                product_name = gr.Textbox(
                    label="產品 / 服務名稱",
                    placeholder="例如：雲朵生吐司、降噪藍牙耳機（有傳圖也可留空由 AI 辨識）",
                    lines=1,
                )
                campaign_goal = gr.Dropdown(
                    choices=CAMPAIGN_GOALS,
                    value=CAMPAIGN_GOALS[0],
                    label="貼文目的",
                )
                selling_points = gr.Textbox(
                    label="核心賣點",
                    placeholder="輸入 2~5 個產品重點（每行一項；若有上傳商品圖也可選填）",
                    lines=5,
                )

                with gr.Accordion("進階設定（受眾、語氣、推論引擎）", open=False):
                    target_audience = gr.Textbox(
                        label="目標受眾（選填）",
                        placeholder="留空則由 AI 依產品屬性自動判斷",
                    )
                    brand_tone = gr.Textbox(
                        label="品牌語氣（選填）",
                        placeholder="例如：溫暖日常、專業俐落、輕鬆幽默",
                    )
                    temperature = gr.Slider(
                        minimum=0.2,
                        maximum=1.2,
                        value=0.75,
                        step=0.05,
                        label="創意度（Temperature）",
                    )
                    provider_dropdown = gr.Dropdown(
                        choices=list(PROVIDER_LABEL_TO_KEY.keys()),
                        value=DEFAULT_PROVIDER_LABEL,
                        label="推論來源",
                        visible=not (IS_CLOUD_ENV and HAS_SERVER_GROQ_KEY),
                    )
                    api_key = gr.Textbox(
                        label="Groq API Key（僅切換至 Groq 雲端模式且伺服器未設定時需要）",
                        placeholder="免填（已由系統提供）" if (not IS_CLOUD_ENV or HAS_SERVER_GROQ_KEY) else "請填入 Groq API Key",
                        type="password",
                        visible=not (IS_CLOUD_ENV and HAS_SERVER_GROQ_KEY),
                    )

                with gr.Row():
                    generate_btn = gr.Button("生成三平台貼文", variant="primary", scale=3)
                    clear_btn = gr.Button("清除", variant="secondary", scale=1)

                gr.Examples(
                    label="快速範例（文字）",
                    examples=EXAMPLES,
                    inputs=[
                        product_name,
                        campaign_goal,
                        selling_points,
                        target_audience,
                        brand_tone,
                    ],
                )

            # 右欄：生成結果與工具
            with gr.Column(scale=7):
                status_box = gr.Markdown(value=IDLE_STATUS, elem_classes=["meta-caption"])

                with gr.Tabs():
                    with gr.Tab("Facebook"):
                        fb_stats = gr.Markdown(value="", elem_classes=["meta-caption"])
                        fb_output = _textbox_with_copy(
                            label="Facebook（故事路線）",
                            lines=15,
                            interactive=True,
                        )

                    with gr.Tab("Instagram"):
                        ig_stats = gr.Markdown(value="", elem_classes=["meta-caption"])
                        ig_output = _textbox_with_copy(
                            label="Instagram（視覺排版 + Hashtag）",
                            lines=13,
                            interactive=True,
                        )
                        ig_visual_output = _textbox_with_copy(
                            label="配圖 / Reels 拍攝建議",
                            lines=2,
                            interactive=False,
                        )

                    with gr.Tab("Threads"):
                        threads_stats = gr.Markdown(value="", elem_classes=["meta-caption"])
                        threads_output = _textbox_with_copy(
                            label="Threads（短篇幽默與建議留言）",
                            lines=10,
                            interactive=True,
                        )

                    with gr.Tab("三平台總覽"):
                        overview_output = gr.Markdown(value=IDLE_OVERVIEW)

                    with gr.Tab("圖片解析"):
                        image_analysis_output = gr.Markdown(value=IDLE_IMAGE_ANALYSIS)

                    with gr.Tab("JSON 結構"):
                        gr.Markdown(
                            "經過 **Pydantic** 模型驗證後的標準化 JSON 資料結構：",
                            elem_classes=["meta-caption"],
                        )
                        json_output = gr.JSON(label="SocialMediaPosts")

                    with gr.Tab("歷史紀錄"):
                        history_dropdown = gr.Dropdown(
                            choices=[],
                            value=None,
                            allow_custom_value=True,
                            label="本次工作階段生成紀錄",
                            info="選擇任一紀錄即可切換回當時的三平台文案",
                        )

                with gr.Row():
                    download_md_btn = gr.DownloadButton(
                        label="匯出 Markdown (.md)",
                        variant="secondary",
                        interactive=False,
                    )
                    download_json_btn = gr.DownloadButton(
                        label="匯出 JSON (.json)",
                        variant="secondary",
                        interactive=False,
                    )

                with gr.Accordion("單平台微調重寫", open=False):
                    with gr.Row():
                        rewrite_platform = gr.Dropdown(
                            choices=list(PLATFORM_LABEL_TO_KEY.keys()),
                            value="Threads（短篇幽默）",
                            label="選擇平台",
                            scale=2,
                        )
                        rewrite_instruction = gr.Textbox(
                            label="調整方向（選填）",
                            placeholder="例如：再幽默一點、字數精簡一些、多描寫商品外觀",
                            scale=3,
                        )
                    rewrite_btn = gr.Button("僅重寫此平台", variant="secondary")

        shared_outputs = [
            status_box,
            fb_stats,
            fb_output,
            ig_stats,
            ig_output,
            ig_visual_output,
            threads_stats,
            threads_output,
            overview_output,
            image_analysis_output,
            json_output,
            download_md_btn,
            download_json_btn,
            current_posts_state,
            current_analysis_state,
            history_state,
            history_dropdown,
        ]

        generate_btn.click(
            fn=_handle_generate,
            inputs=[
                product_image,
                product_name,
                campaign_goal,
                selling_points,
                target_audience,
                brand_tone,
                temperature,
                provider_dropdown,
                api_key,
                current_posts_state,
                current_analysis_state,
                history_state,
            ],
            outputs=shared_outputs,
        )

        rewrite_btn.click(
            fn=_handle_rewrite_platform,
            inputs=[
                rewrite_platform,
                rewrite_instruction,
                product_name,
                campaign_goal,
                selling_points,
                temperature,
                provider_dropdown,
                api_key,
                current_posts_state,
                current_analysis_state,
                history_state,
            ],
            outputs=shared_outputs,
        )

        history_dropdown.select(
            fn=_handle_load_history,
            inputs=[history_dropdown, current_posts_state, current_analysis_state, history_state],
            outputs=shared_outputs,
        )

        clear_btn.click(
            fn=_handle_clear,
            inputs=[history_state],
            outputs=[
                product_image,
                product_name,
                campaign_goal,
                selling_points,
                target_audience,
                brand_tone,
                status_box,
                fb_stats,
                fb_output,
                ig_stats,
                ig_output,
                ig_visual_output,
                threads_stats,
                threads_output,
                overview_output,
                image_analysis_output,
                json_output,
                download_md_btn,
                download_json_btn,
                current_posts_state,
                current_analysis_state,
                history_dropdown,
            ],
        )

    return demo


class GenerateRequest(BaseModel):
    product_name: str = ""
    campaign_goal: str = "新品上市"
    selling_points: str = ""
    target_audience: str = ""
    brand_tone: str = ""
    temperature: float = 0.75
    provider: ProviderName = "ollama"
    api_key: str = ""
    image_data_url: str | None = None


class RewriteRequest(BaseModel):
    platform: PlatformName
    current_posts: dict[str, Any]
    product_name: str = ""
    campaign_goal: str = "新品上市"
    selling_points: str = ""
    instruction: str = ""
    image_analysis: str = ""
    temperature: float = 0.8
    provider: ProviderName = "ollama"
    api_key: str = ""


def _decode_data_url_to_temp_file(data_url: str | None) -> Path | None:
    """將 HTML 前端傳來的 Base64 Data URL 存為暫存圖檔供視覺模型讀取。"""
    if not data_url or not data_url.strip():
        return None
    raw = data_url.strip()
    if "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        img_bytes = base64.b64decode(raw)
    except Exception as exc:
        raise PostGenerationError(f"商品圖片編碼格式無效：{exc}") from exc

    temp_path = _get_export_dir() / f"upload_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.img"
    temp_path.write_bytes(img_bytes)
    return temp_path


def _serialize_generation_response(
    posts: SocialMediaPosts,
    product_name: str,
    campaign_goal: str,
    model: str,
    provider: ProviderName,
    elapsed_seconds: float,
    attempts: int,
    image_analysis: str,
    vision_model: str,
) -> dict[str, Any]:
    display_name = product_name.strip() or "商品圖片企劃"
    return {
        "posts": posts.model_dump(),
        "formatted": {
            "facebook": posts.facebook.to_formatted_text(),
            "instagram": posts.instagram.to_formatted_text(),
            "threads": posts.threads.to_formatted_text(),
        },
        "stats": {
            "facebook": posts.facebook.stats_summary(),
            "instagram": posts.instagram.stats_summary(),
            "threads": posts.threads.stats_summary(),
        },
        "markdown_export": posts.to_markdown_export(
            product_name=display_name,
            campaign_goal=campaign_goal,
            image_analysis=image_analysis,
        ),
        "image_analysis": image_analysis,
        "model": model,
        "vision_model": vision_model,
        "provider": provider,
        "elapsed_seconds": elapsed_seconds,
        "attempts": attempts,
    }


def create_server_app() -> FastAPI:
    """建立結合 CORS REST API、獨立 index.html 與 Gradio 介面的 FastAPI 應用。"""
    api = FastAPI(title="AI 跨平台社群行銷貼文生成系統 API")
    api.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @api.get("/api/v1/health")
    def health() -> dict[str, Any]:
        ollama_ready = False
        models: list[str] = []
        if not IS_CLOUD_ENV:
            try:
                resp = httpx.get(f"{DEFAULT_OLLAMA_URL.rstrip('/')}/api/tags", timeout=2.0)
                if resp.status_code == 200:
                    models = [m.get("name", "") for m in resp.json().get("models", [])]
                    ollama_ready = len(models) > 0
            except Exception:
                pass
        ready = HAS_SERVER_GROQ_KEY if IS_CLOUD_ENV else (ollama_ready or HAS_SERVER_GROQ_KEY)
        return {
            "status": "ok",
            "is_cloud": IS_CLOUD_ENV,
            "default_provider": DEFAULT_PROVIDER_KEY,
            "has_server_groq_key": HAS_SERVER_GROQ_KEY,
            "ollama_ready": ollama_ready,
            "ready": ready,
            "models": models,
        }

    @api.post("/api/v1/generate")
    def api_generate(req: GenerateRequest) -> dict[str, Any]:
        temp_img: Path | None = None
        try:
            temp_img = _decode_data_url_to_temp_file(req.image_data_url)
            result = generate_social_posts(
                product_name=req.product_name,
                selling_points=req.selling_points,
                campaign_goal=req.campaign_goal,
                target_audience=req.target_audience,
                brand_tone=req.brand_tone,
                image_path=str(temp_img) if temp_img else None,
                temperature=req.temperature,
                provider=req.provider,
                api_key=req.api_key,
            )
            return _serialize_generation_response(
                posts=result.posts,
                product_name=req.product_name,
                campaign_goal=req.campaign_goal,
                model=result.model,
                provider=result.provider,
                elapsed_seconds=result.elapsed_seconds,
                attempts=result.attempts,
                image_analysis=result.image_analysis,
                vision_model=result.vision_model,
            )
        except PostGenerationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc
        finally:
            if temp_img and temp_img.exists():
                temp_img.unlink(missing_ok=True)

    @api.post("/api/v1/rewrite")
    def api_rewrite(req: RewriteRequest) -> dict[str, Any]:
        try:
            current_posts = SocialMediaPosts.model_validate(req.current_posts)
            result = regenerate_platform_post(
                platform=req.platform,
                current_posts=current_posts,
                product_name=req.product_name,
                selling_points=req.selling_points,
                instruction=req.instruction,
                campaign_goal=req.campaign_goal,
                image_analysis=req.image_analysis,
                temperature=req.temperature,
                provider=req.provider,
                api_key=req.api_key,
            )
            return _serialize_generation_response(
                posts=result.posts,
                product_name=req.product_name,
                campaign_goal=req.campaign_goal,
                model=result.model,
                provider=result.provider,
                elapsed_seconds=result.elapsed_seconds,
                attempts=result.attempts,
                image_analysis=result.image_analysis,
                vision_model=result.vision_model,
            )
        except PostGenerationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc

    @api.get("/html")
    def serve_html() -> FileResponse:
        html_path = Path(__file__).parent / "index.html"
        return FileResponse(html_path, media_type="text/html; charset=utf-8")

    demo = create_app()
    mount_params = inspect.signature(gr.mount_gradio_app).parameters
    mount_kwargs: dict[str, Any] = {
        "allowed_paths": [str(_get_export_dir())],
    }
    if "theme" in mount_params:
        mount_kwargs["theme"] = _build_minimal_theme()
    if "css" in mount_params:
        mount_kwargs["css"] = MINIMAL_CSS

    return gr.mount_gradio_app(api, demo, path="/", **mount_kwargs)


def main() -> None:
    """啟動統一伺服器（同時提供 Gradio 介面、獨立 index.html 與 REST API）。"""
    server_app = create_server_app()
    host = os.getenv("HOST", "0.0.0.0" if IS_CLOUD_ENV else "127.0.0.1")
    port = int(os.getenv("PORT", os.getenv("GRADIO_SERVER_PORT", "7860")))
    print(f"Gradio 介面：http://127.0.0.1:{port}", flush=True)
    print(f"獨立 HTML 版：http://127.0.0.1:{port}/html（亦可直接雙擊 index.html 開啟）", flush=True)
    uvicorn.run(server_app, host=host, port=port)


if __name__ == "__main__":
    main()
