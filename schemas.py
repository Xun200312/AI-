"""Pydantic 資料模型定義：限制與驗證 LLM 輸出的跨平台貼文 JSON 結構。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

PlatformName = Literal["facebook", "instagram", "threads"]


def _coerce_text(value: Any) -> str:
    """相容 8B 模型偶爾把段落或條列輸出成 list[str] 的情況，自動合併為乾淨字串。"""
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def _normalize_hashtags(tags: list[str] | str | None) -> list[str]:
    """確保所有 Hashtag 都為去空白且帶有 # 前綴的字串清單。"""
    if not tags:
        return []
    if isinstance(tags, str):
        raw_items = [item.strip() for item in tags.replace(",", " ").split() if item.strip()]
    else:
        raw_items = [str(item).strip() for item in tags if str(item).strip()]

    normalized: list[str] = []
    seen: set[str] = set()
    for tag in raw_items:
        clean = tag.lstrip("#").replace(" ", "")
        if not clean:
            continue
        formatted = f"#{clean}"
        if formatted.lower() not in seen:
            seen.add(formatted.lower())
            normalized.append(formatted)
    return normalized


class FacebookPost(BaseModel):
    """Facebook 貼文結構：豐富的故事行銷路線。"""

    title: str = Field(
        ...,
        min_length=1,
        description="吸睛且能引起共鳴的故事型標題（搭配 1~2 個貼切 Emoji）",
    )
    story_body: str = Field(
        ...,
        min_length=5,
        description=(
            "豐富的故事路線內文，包含生活情境切入、痛點共鳴、產品帶來的轉變，"
            "並自然融入所有核心賣點，適當分段並點綴少量有溫度的 Emoji"
        ),
    )
    call_to_action: str = Field(
        ...,
        min_length=1,
        description="引導粉絲留言、分享或點擊了解的互動結尾（可搭配 1~2 個互動 Emoji）",
    )
    hashtags: list[str] = Field(
        default_factory=list,
        description="3~5 個精準且不干擾閱讀的 Facebook 主題標籤（例如 #生活質感）",
    )

    @field_validator("title", "story_body", "call_to_action", mode="before")
    @classmethod
    def coerce_text_fields(cls, value: Any) -> str:
        return _coerce_text(value)

    @field_validator("hashtags", mode="before")
    @classmethod
    def validate_hashtags(cls, value: list[str] | str | None) -> list[str]:
        return _normalize_hashtags(value)

    def to_formatted_text(self) -> str:
        """組裝可直接複製張貼的 Facebook 完整貼文。"""
        parts = [self.title.strip(), "", self.story_body.strip(), "", self.call_to_action.strip()]
        if self.hashtags:
            parts.extend(["", " ".join(self.hashtags)])
        return "\n".join(parts)

    def stats_summary(self) -> str:
        """回傳字數與標籤統計摘要。"""
        body_len = len(self.title.strip()) + len(self.story_body.strip()) + len(self.call_to_action.strip())
        return f"正文約 {body_len} 字 · Hashtag {len(self.hashtags)} 個 · 風格：故事行銷"


class InstagramPost(BaseModel):
    """Instagram 貼文結構：視覺排版與滿滿 Hashtag。"""

    hook: str = Field(
        ...,
        min_length=1,
        description="第一行黃金吸睛金句（搭配 1~2 個吸睛 Emoji，讓人想點開『更多』）",
    )
    formatted_body: str = Field(
        ...,
        min_length=5,
        description=(
            "具備視覺美感的 IG 排版內文：使用貼合商品的 Emoji 作為條列符號、搭配留白換行與簡短句型，"
            "讓核心賣點一目了然"
        ),
    )
    visual_suggestion: str = Field(
        ...,
        min_length=1,
        description="建議搭配的照片或 Reels 拍攝／構圖方向（方便小編準備素材）",
    )
    hashtags: list[str] = Field(
        ...,
        min_length=1,
        description="10~15 個高流量、高相關的繁體中文與英文 Hashtag（品牌、產品、情境、受眾）",
    )

    @field_validator("hook", "formatted_body", "visual_suggestion", mode="before")
    @classmethod
    def coerce_text_fields(cls, value: Any) -> str:
        return _coerce_text(value)

    @field_validator("hashtags", mode="before")
    @classmethod
    def validate_hashtags(cls, value: list[str] | str | None) -> list[str]:
        return _normalize_hashtags(value)

    def to_formatted_text(self) -> str:
        """組裝可直接複製張貼的 Instagram 完整貼文。"""
        hashtag_block = " ".join(self.hashtags)
        return f"{self.hook.strip()}\n\n{self.formatted_body.strip()}\n\n.\n.\n.\n{hashtag_block}"

    def stats_summary(self) -> str:
        """回傳字數與標籤統計摘要。"""
        body_len = len(self.hook.strip()) + len(self.formatted_body.strip())
        return f"正文約 {body_len} 字 · Hashtag {len(self.hashtags)} 個 · 風格：視覺排版"


class ThreadsPost(BaseModel):
    """Threads（脆）貼文結構：短短的幽默接地氣風格。"""

    short_post: str = Field(
        ...,
        min_length=5,
        description=(
            "約 40~120 字的短篇幽默貼文，口吻自然、有反差感或微吐槽，"
            "自然穿插 1~3 個趣味 Emoji，像真人脆友聊天，不堆疊 Hashtag"
        ),
    )
    reply_hook: str = Field(
        ...,
        min_length=1,
        description="適合小編自己搶頭香補充在留言區的『加碼神回』或產品小彩蛋（可搭配 1 個 Emoji）",
    )

    @field_validator("short_post", "reply_hook", mode="before")
    @classmethod
    def coerce_text_fields(cls, value: Any) -> str:
        return _coerce_text(value)

    def to_formatted_text(self) -> str:
        """組裝可直接複製張貼的 Threads 主文與建議置頂留言。"""
        return (
            f"{self.short_post.strip()}\n\n"
            f"---\n"
            f"建議搶頭香留言：\n{self.reply_hook.strip()}"
        )

    def stats_summary(self) -> str:
        """回傳字數統計摘要。"""
        post_len = len(self.short_post.strip())
        return f"主文 {post_len} 字 · 附留言加碼梗 · 風格：短篇幽默"


class SocialMediaPosts(BaseModel):
    """跨平台社群貼文總集合（作為 LLM JSON 輸出的頂層 Schema）。"""

    facebook: FacebookPost = Field(..., description="Facebook 故事行銷版本貼文")
    instagram: InstagramPost = Field(..., description="Instagram 視覺排版與豐富 Hashtag 版本貼文")
    threads: ThreadsPost = Field(..., description="Threads 短篇幽默風格版本貼文")

    def to_markdown_export(
        self,
        product_name: str,
        campaign_goal: str = "",
        image_analysis: str = "",
    ) -> str:
        """匯出成整齊的 Markdown 企劃文件內容。"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        goal_line = f"- **貼文目的**：{campaign_goal}\n" if campaign_goal else ""
        visual_block = (
            f"## 商品圖片視覺解析\n\n{image_analysis.strip()}\n\n---\n\n"
            if image_analysis.strip()
            else ""
        )
        return (
            f"# {product_name} — 跨平台社群行銷貼文\n\n"
            f"- **生成時間**：{timestamp}\n"
            f"{goal_line}\n"
            f"---\n\n"
            f"{visual_block}"
            f"## Facebook（故事路線）\n\n"
            f"{self.facebook.to_formatted_text()}\n\n"
            f"---\n\n"
            f"## Instagram（視覺排版 + Hashtag）\n\n"
            f"{self.instagram.to_formatted_text()}\n\n"
            f"> **配圖／拍攝建議**：{self.instagram.visual_suggestion}\n\n"
            f"---\n\n"
            f"## Threads（短篇幽默）\n\n"
            f"{self.threads.to_formatted_text()}\n"
        )
