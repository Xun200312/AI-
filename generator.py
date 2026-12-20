"""AI 推論核心：支援本地 Ollama（預設、免 API Key）與雲端 Groq API，全程由 Pydantic 嚴格驗證。"""

from __future__ import annotations

import base64
import io
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

import httpx
from dotenv import load_dotenv
from groq import APIConnectionError, APIStatusError, AuthenticationError, Groq, RateLimitError
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ValidationError

from prompts import (
    PLATFORM_MODEL_MAP,
    build_image_analysis_prompt,
    build_single_platform_system_prompt,
    build_single_platform_user_prompt,
    build_system_prompt,
    build_user_prompt,
)
from schemas import PlatformName, SocialMediaPosts

load_dotenv()

ProviderName = Literal["ollama", "groq"]

# 預設本地模型（Ollama，完全免費、免 API Key）
DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
DEFAULT_OLLAMA_VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "gemma3:4b")
DEFAULT_OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")

# 可選雲端模型（Groq API）
DEFAULT_GROQ_MODEL = "llama-3.1-8b-instant"
DEFAULT_GROQ_VISION_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"

# 向後相容別名
DEFAULT_MODEL = DEFAULT_OLLAMA_MODEL
DEFAULT_VISION_MODEL = DEFAULT_OLLAMA_VISION_MODEL

TModel = TypeVar("TModel", bound=BaseModel)


@dataclass
class GenerationResult:
    """封裝生成結果、圖片視覺解析摘要與效能統計資訊。"""

    posts: SocialMediaPosts
    model: str
    provider: ProviderName
    elapsed_seconds: float
    attempts: int
    image_analysis: str = ""
    vision_model: str = ""


class PostGenerationError(RuntimeError):
    """貼文生成過程中的友善錯誤（供前端直接呈現給使用者）。"""


def _extract_json_text(raw_content: str) -> str:
    """安全清除可能殘留的 Markdown 程式碼區塊標記。"""
    text = raw_content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _encode_image_to_base64(image_path: str, max_side: int = 1024) -> str:
    """讀取商品圖片、自動修正方向並壓縮轉為純 JPEG Base64 字串。"""
    try:
        with Image.open(image_path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")

            if max(img.size) > max_side:
                img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=85, optimize=True)
            return base64.b64encode(buffer.getvalue()).decode("ascii")
    except (FileNotFoundError, UnidentifiedImageError, OSError) as exc:
        raise PostGenerationError(f"無法讀取上傳的商品圖片，請確認圖片格式是否正常（{exc}）。") from exc


def _encode_image_to_data_url(image_path: str, max_side: int = 1024) -> str:
    """回傳帶 MIME 前綴的 JPEG Data URL（供 Groq API 使用）。"""
    return f"data:image/jpeg;base64,{_encode_image_to_base64(image_path, max_side=max_side)}"


def _resolve_groq_api_key(api_key: str | None) -> str:
    """依序從表單參數與環境變數取得 Groq API Key。"""
    resolved = (api_key or "").strip() or os.getenv("GROQ_API_KEY", "").strip()
    if not resolved:
        raise PostGenerationError(
            "你選擇了 Groq 雲端模式，但尚未輸入 Groq API Key。若不想使用金鑰，請切換回「本地免費模式（Ollama）」。"
        )
    return resolved


def _handle_groq_api_error(exc: Exception) -> PostGenerationError:
    """將 Groq SDK 例外轉為對使用者友善的繁體中文提示。"""
    if isinstance(exc, AuthenticationError):
        return PostGenerationError("Groq API Key 驗證失敗，請確認金鑰是否正確且尚未過期。")
    if isinstance(exc, RateLimitError):
        return PostGenerationError("已達 Groq API 速率上限，請稍候幾秒後再試一次。")
    if isinstance(exc, APIConnectionError):
        return PostGenerationError("無法連線至 Groq 伺服器，請檢查網路連線狀態後再試。")
    if isinstance(exc, APIStatusError):
        return PostGenerationError(f"Groq API 回傳錯誤（HTTP {exc.status_code}）：{exc.message}")
    return PostGenerationError(f"呼叫 Groq API 時發生錯誤：{exc}")


def _ollama_chat_request(
    payload: dict[str, Any],
    base_url: str = DEFAULT_OLLAMA_URL,
    timeout: float = 180.0,
) -> str:
    """呼叫本地 Ollama /api/chat 並回傳模型輸出文字。"""
    endpoint = f"{base_url.rstrip('/')}/api/chat"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(endpoint, json=payload)
    except httpx.ConnectError as exc:
        raise PostGenerationError(
            "無法連線至本地 Ollama 服務（http://127.0.0.1:11434）。"
            "請確認 Ollama 已啟動（可在開始功能表開啟 Ollama，或執行 ollama serve）。"
        ) from exc
    except httpx.TimeoutException as exc:
        raise PostGenerationError("本地模型推論逾時，請稍後再試一次。") from exc
    except httpx.HTTPError as exc:
        raise PostGenerationError(f"連線本地 Ollama 時發生錯誤：{exc}") from exc

    if resp.status_code == 404:
        model_name = payload.get("model", "")
        raise PostGenerationError(
            f"本地尚未下載模型 `{model_name}`，請在終端機執行 `ollama pull {model_name}` 後再試。"
        )
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("error", resp.text)
        except Exception:
            detail = resp.text
        raise PostGenerationError(f"Ollama 回傳錯誤（HTTP {resp.status_code}）：{detail}")

    data = resp.json()
    return (data.get("message", {}).get("content") or "").strip()


def analyze_product_image(
    image_path: str,
    provider: ProviderName = "ollama",
    api_key: str | None = None,
    product_name: str = "",
    selling_points: str = "",
    vision_model: str | None = None,
) -> tuple[str, str]:
    """解析商品圖片外觀、氛圍與視覺賣點，回傳 (分析摘要, 實際使用模型名稱)。"""
    prompt_text = build_image_analysis_prompt(
        product_name=product_name,
        selling_points=selling_points,
    )

    if provider == "ollama":
        model_name = vision_model or DEFAULT_OLLAMA_VISION_MODEL
        img_b64 = _encode_image_to_base64(image_path)
        analysis = _ollama_chat_request(
            {
                "model": model_name,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt_text,
                        "images": [img_b64],
                    }
                ],
                "stream": False,
                # 看圖完成後立即釋放顯存，讓後續 Llama-3.1-8B 能完整吃滿 GPU 加速
                "keep_alive": 0,
                "options": {
                    "temperature": 0.4,
                    "num_predict": 600,
                },
            }
        )
        if not analysis:
            raise PostGenerationError("本地視覺模型未回傳圖片解析內容，請換一張圖片再試。")
        return analysis, model_name

    # Groq 雲端視覺模式
    resolved_key = _resolve_groq_api_key(api_key)
    model_name = vision_model or DEFAULT_GROQ_VISION_MODEL
    data_url = _encode_image_to_data_url(image_path)
    client = Groq(api_key=resolved_key)

    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_text},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            temperature=0.4,
            max_tokens=600,
        )
    except (AuthenticationError, RateLimitError, APIConnectionError, APIStatusError) as exc:
        raise _handle_groq_api_error(exc) from exc

    analysis = (response.choices[0].message.content or "").strip()
    if not analysis:
        raise PostGenerationError("視覺模型未回傳圖片解析內容，請換一張商品圖片或稍後再試。")
    return analysis, model_name


def _call_structured_llm(
    response_model: type[TModel],
    system_prompt: str,
    user_prompt: str,
    provider: ProviderName,
    api_key: str | None,
    temperature: float,
    model: str | None,
    max_retries: int,
) -> tuple[TModel, str, float, int]:
    """統一呼叫 Ollama 或 Groq，並以 Pydantic 模型嚴格驗證（失敗自動重試）。"""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    if provider == "groq":
        resolved_key = _resolve_groq_api_key(api_key)
        model_name = model or DEFAULT_GROQ_MODEL
        groq_client = Groq(api_key=resolved_key)
    else:
        model_name = model or DEFAULT_OLLAMA_MODEL
        groq_client = None

    start_time = time.perf_counter()
    last_error: Exception | None = None
    json_schema = response_model.model_json_schema()

    for attempt in range(1, max_retries + 2):
        if provider == "ollama":
            raw_content = _ollama_chat_request(
                {
                    "model": model_name,
                    "messages": messages,
                    "format": json_schema,
                    "stream": False,
                    "keep_alive": "3m",
                    "options": {
                        "temperature": temperature,
                        "num_predict": 2048,
                    },
                }
            )
        else:
            assert groq_client is not None
            try:
                response = groq_client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=2048,
                    response_format={"type": "json_object"},
                )
            except (AuthenticationError, RateLimitError, APIConnectionError, APIStatusError) as exc:
                raise _handle_groq_api_error(exc) from exc
            raw_content = response.choices[0].message.content or ""

        cleaned_json = _extract_json_text(raw_content)

        try:
            validated = response_model.model_validate_json(cleaned_json)
            elapsed = time.perf_counter() - start_time
            return validated, model_name, elapsed, attempt
        except (ValidationError, json.JSONDecodeError) as exc:
            last_error = exc
            messages.append({"role": "assistant", "content": raw_content})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "你剛才輸出的 JSON 未通過 Pydantic 結構驗證，錯誤訊息如下：\n"
                        f"{exc}\n\n"
                        "請修正上述問題，並重新輸出完全符合 Schema 的合法 JSON 物件（繁體中文）。"
                    ),
                }
            )

    raise PostGenerationError(
        f"模型連續 {max_retries + 1} 次輸出未通過 Pydantic 格式驗證，請稍後重試。\n"
        f"詳細錯誤：{last_error}"
    )


def generate_social_posts(
    product_name: str,
    selling_points: str,
    campaign_goal: str = "新品上市",
    target_audience: str = "",
    brand_tone: str = "",
    image_path: str | None = None,
    temperature: float = 0.75,
    provider: ProviderName = "ollama",
    api_key: str | None = None,
    model: str | None = None,
    vision_model: str | None = None,
    max_retries: int = 2,
) -> GenerationResult:
    """一次生成並驗證三平台貼文；預設使用本地 Ollama（免 API Key），可選 Groq 雲端 API。"""
    has_image = bool(image_path and str(image_path).strip())
    if not has_image:
        if not product_name or not product_name.strip():
            raise PostGenerationError("請輸入「產品名稱」，或上傳一張商品圖片。")
        if not selling_points or not selling_points.strip():
            raise PostGenerationError("請輸入至少一項「核心賣點」，或上傳商品圖片讓 AI 看圖構思。")

    total_start = time.perf_counter()
    image_analysis = ""
    used_vision_model = ""

    if has_image:
        image_analysis, used_vision_model = analyze_product_image(
            image_path=str(image_path),
            provider=provider,
            api_key=api_key,
            product_name=product_name or "",
            selling_points=selling_points or "",
            vision_model=vision_model,
        )

    posts, used_model, _, attempts = _call_structured_llm(
        response_model=SocialMediaPosts,
        system_prompt=build_system_prompt(),
        user_prompt=build_user_prompt(
            product_name=product_name or "",
            selling_points=selling_points or "",
            campaign_goal=campaign_goal,
            target_audience=target_audience,
            brand_tone=brand_tone,
            image_analysis=image_analysis,
        ),
        provider=provider,
        api_key=api_key,
        temperature=temperature,
        model=model,
        max_retries=max_retries,
    )
    total_elapsed = time.perf_counter() - total_start

    return GenerationResult(
        posts=posts,
        model=used_model,
        provider=provider,
        elapsed_seconds=total_elapsed,
        attempts=attempts,
        image_analysis=image_analysis,
        vision_model=used_vision_model,
    )


def regenerate_platform_post(
    platform: PlatformName,
    current_posts: SocialMediaPosts,
    product_name: str,
    selling_points: str,
    instruction: str = "",
    campaign_goal: str = "新品上市",
    image_analysis: str = "",
    temperature: float = 0.8,
    provider: ProviderName = "ollama",
    api_key: str | None = None,
    model: str | None = None,
    max_retries: int = 2,
) -> GenerationResult:
    """針對單一平台（facebook / instagram / threads）進行微調重寫，保留其餘平台貼文。"""
    if platform not in PLATFORM_MODEL_MAP:
        raise PostGenerationError(f"不支援的平台：{platform}")

    current_section = getattr(current_posts, platform)
    target_model = PLATFORM_MODEL_MAP[platform]

    updated_section, used_model, elapsed, attempts = _call_structured_llm(
        response_model=target_model,
        system_prompt=build_single_platform_system_prompt(platform),
        user_prompt=build_single_platform_user_prompt(
            platform=platform,
            product_name=product_name or "",
            selling_points=selling_points or "",
            current_post_json=current_section.model_dump_json(indent=2),
            instruction=instruction,
            campaign_goal=campaign_goal,
            image_analysis=image_analysis,
        ),
        provider=provider,
        api_key=api_key,
        temperature=temperature,
        model=model,
        max_retries=max_retries,
    )

    updated_posts = current_posts.model_copy(update={platform: updated_section})
    return GenerationResult(
        posts=updated_posts,
        model=used_model,
        provider=provider,
        elapsed_seconds=elapsed,
        attempts=attempts,
        image_analysis=image_analysis,
    )
