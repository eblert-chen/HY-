import base64
import json
import logging
from urllib.request import Request, urlopen
from urllib.error import URLError

from config import DOUBAO_API_KEY, DOUBAO_API_URL, DOUBAO_MODEL, DOUBAO_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


def _encode_image(image_path: str) -> str:
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _build_content(template_name: str) -> str:
    text = f"请根据以下照片生成一段宣传视频文案，视频风格：{template_name or '通用'}"
    return f"{DOUBAO_SYSTEM_PROMPT}\n\n{text}"


def generate_caption(image_paths: list[str], template_name: str = "") -> str | None:
    """调用豆包视觉模型（Responses API），根据图片生成宣传文案。返回文案文本，失败返回 None。"""
    if not DOUBAO_API_KEY:
        logger.warning("DOUBAO_API_KEY not configured, skipping AI caption generation")
        return None

    try:
        max_images = min(len(image_paths), 5)
        content = [{"type": "input_text", "text": _build_content(template_name)}]
        for i in range(max_images):
            b64 = _encode_image(image_paths[i])
            content.append({
                "type": "input_image",
                "image_url": f"data:image/jpeg;base64,{b64}",
            })

        body = json.dumps({
            "model": DOUBAO_MODEL,
            "input": [{"role": "user", "content": content}],
        }).encode("utf-8")

        req = Request(DOUBAO_API_URL, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {DOUBAO_API_KEY}")

        resp = urlopen(req, timeout=30)
        result = json.loads(resp.read().decode("utf-8"))

        # Responses API 返回格式：output[].content[].text
        caption = None
        for output_item in result.get("output", []):
            for c in output_item.get("content", []):
                if c.get("type") == "output_text":
                    caption = c.get("text")
                    break
            if caption:
                break

        if not caption:
            logger.error("Unexpected API response: %s", json.dumps(result, ensure_ascii=False))
            return None

        logger.info("AI caption generated (%d chars)", len(caption))
        return caption.strip()

    except URLError as e:
        logger.error("Doubao API request failed: %s", e)
    except (KeyError, IndexError, json.JSONDecodeError) as e:
        logger.error("Doubao API response parse failed: %s", e)
    except Exception as e:
        logger.error("Unexpected error calling Doubao API: %s", e)

    return None
