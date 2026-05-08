import base64
import json
import logging
import os
import time
import threading
from abc import ABC, abstractmethod
from urllib.request import Request, urlopen
from urllib.error import URLError

from config import (
    SILICONFLOW_API_KEY, SILICONFLOW_BASE_URL, SILICONFLOW_MODEL,
    SILICONFLOW_IMAGE_SIZE, SILICONFLOW_POLL_INTERVAL, SILICONFLOW_MAX_POLL_TIME,
    SEEDANCE_API_KEY, SEEDANCE20_API_KEY, SEEDANCE_BASE_URL, SEEDANCE15_MODEL, SEEDANCE20_MODEL,
    VIDEO_OUTPUT_FOLDER,
)

logger = logging.getLogger(__name__)


class BaseVideoModel(ABC):
    """所有视频生成模型的基类。"""

    @abstractmethod
    def generate(self, image_paths: list[str], positive_prompt: str,
                 negative_prompt: str, task_id: str) -> str:
        """生成视频，返回本地视频相对路径 (如 video_output/{task_id}.mp4)。"""
        pass

    def _local_path(self, task_id: str) -> str:
        return os.path.join(VIDEO_OUTPUT_FOLDER, f"{task_id}.mp4")

    def _local_rel_path(self, task_id: str) -> str:
        return f"video_output/{task_id}.mp4"


# ─── SiliconFlow (Wan2.2) ─────────────────────────────────

class SiliconFlowModel(BaseVideoModel):
    def __init__(self):
        self.api_key = SILICONFLOW_API_KEY
        self.base_url = SILICONFLOW_BASE_URL
        self.model = SILICONFLOW_MODEL
        self.image_size = SILICONFLOW_IMAGE_SIZE
        self.poll_interval = SILICONFLOW_POLL_INTERVAL
        self.max_poll_time = SILICONFLOW_MAX_POLL_TIME

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

    def _encode_image(self, image_path: str) -> str:
        with open(image_path, "rb") as f:
            return f"data:image/jpeg;base64,{base64.b64encode(f.read()).decode('utf-8')}"

    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        if not self.api_key:
            raise RuntimeError("SILICONFLOW_API_KEY 未配置")
        request_id = self._submit(image_paths[0], positive_prompt, negative_prompt)
        logger.info("Task %s submitted to SiliconFlow, requestId=%s", task_id, request_id)
        return self._poll(request_id, task_id)

    def _submit(self, image_path, prompt, negative_prompt) -> str:
        body = {
            "model": self.model,
            "prompt": prompt,
            "image_size": self.image_size,
            "image": self._encode_image(image_path),
        }
        if negative_prompt:
            body["negative_prompt"] = negative_prompt

        req = Request(
            f"{self.base_url}/video/submit",
            data=json.dumps(body).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            resp = urlopen(req, timeout=60)
            result = json.loads(resp.read().decode("utf-8"))
            request_id = result.get("requestId")
            if not request_id:
                raise RuntimeError(f"提交失败，响应: {result}")
            return request_id
        except URLError as e:
            raise RuntimeError(f"API 请求失败: {e}")

    def _poll(self, request_id, task_id) -> str:
        url = f"{self.base_url}/video/status"
        body = json.dumps({"requestId": request_id}).encode("utf-8")
        start = time.time()

        while time.time() - start < self.max_poll_time:
            try:
                req = Request(url, data=body, headers=self._headers(), method="POST")
                resp = urlopen(req, timeout=30)
                result = json.loads(resp.read().decode("utf-8"))
                status = result.get("status", "")

                if status == "Succeed":
                    video_url = None
                    results = result.get("results", {})
                    if isinstance(results, dict):
                        video_url = results.get("video") or results.get("url")
                        if not video_url:
                            videos = results.get("videos")
                            if isinstance(videos, list) and len(videos) > 0 and isinstance(videos[0], dict):
                                video_url = videos[0].get("url") or videos[0].get("video")
                    elif isinstance(results, list) and len(results) > 0:
                        first = results[0] if isinstance(results[0], dict) else {}
                        video_url = first.get("video") or first.get("url")
                    if not video_url:
                        raise RuntimeError(f"获取视频链接失败: {result}")
                    return self._download(video_url, task_id)

                elif status == "Failed":
                    raise RuntimeError(f"生成失败: {result.get('reason', '未知错误')}")

                logger.info("Task %s status=%s, waiting...", task_id, status)

            except URLError as e:
                logger.warning("轮询请求失败，重试: %s", e)

            time.sleep(self.poll_interval)

        raise RuntimeError(f"生成超时（{self.max_poll_time}秒）")

    def _download(self, video_url, task_id) -> str:
        local_path = self._local_path(task_id)
        req = Request(video_url, method="GET")
        resp = urlopen(req, timeout=120)
        with open(local_path, "wb") as f:
            f.write(resp.read())
        logger.info("Video downloaded: %s (%d bytes)", local_path, os.path.getsize(local_path))
        return self._local_rel_path(task_id)


# ─── Seedance（火山引擎）────────────────────────────────

class SeedanceModel(BaseVideoModel):
    """Seedance 图生视频（通过火山引擎 Ark API）。"""

    def __init__(self, model_name: str, api_key: str = None):
        self.api_key = api_key or SEEDANCE_API_KEY
        self.base_url = SEEDANCE_BASE_URL
        self.model_name = model_name
        self.poll_interval = 3
        self.max_poll_time = 300

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

    def _image_data_url(self, image_path: str) -> str:
        with open(image_path, "rb") as f:
            return f"data:image/jpeg;base64,{base64.b64encode(f.read()).decode('utf-8')}"

    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        if not self.api_key:
            raise RuntimeError("SEEDANCE_API_KEY 未配置")

        # Seedance 2.0 支持完整参考内容（多图+音视频），1.5 只支持单图
        is_v2 = "seedance-2-0" in self.model_name

        content = [{"type": "text", "text": positive_prompt}]

        if is_v2:
            for path in image_paths[:3]:
                content.append({
                    "type": "image_url",
                    "image_url": {"url": self._image_data_url(path)},
                    "role": "reference_image",
                })
        else:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._image_data_url(image_paths[0])},
            })

        body_dict = {
            "model": self.model_name,
            "content": content,
            "ratio": "9:16",
            "duration": 10,
            "watermark": False,
        }
        if is_v2:
            body_dict["generate_audio"] = True

        body = json.dumps(body_dict).encode("utf-8")
        req = Request(
            f"{self.base_url}/contents/generations/tasks",
            data=body, headers=self._headers(), method="POST",
        )

        try:
            resp = urlopen(req, timeout=60)
            result = json.loads(resp.read().decode("utf-8"))
            task_id_resp = result.get("id")
            if not task_id_resp:
                raise RuntimeError(f"Seedance 提交失败: {result}")
            logger.info("Task %s submitted to Seedance(%s), taskId=%s", task_id, self.model_name, task_id_resp)
        except URLError as e:
            raise RuntimeError(f"Seedance API 请求失败: {e}")

        # 轮询任务状态
        status_url = f"{self.base_url}/contents/generations/tasks/{task_id_resp}"
        start = time.time()
        while time.time() - start < self.max_poll_time:
            try:
                req = Request(status_url, headers=self._headers(), method="GET")
                resp = urlopen(req, timeout=30)
                result = json.loads(resp.read().decode("utf-8"))
                status = result.get("status", "")

                if status == "succeed":
                    contents = result.get("contents", [])
                    video_url = None
                    for c in contents:
                        if isinstance(c, dict):
                            video_url = c.get("url") or c.get("video_url") or (
                                c.get("content") or {}).get("url")
                            if video_url:
                                break
                    if not video_url:
                        raise RuntimeError(f"获取 Seedance 视频链接失败: {result}")
                    return self._download(video_url, task_id)

                elif status == "failed":
                    err = result.get("error", {})
                    error_msg = err.get("message", "未知错误") if isinstance(err, dict) else str(err)
                    raise RuntimeError(f"Seedance 生成失败: {error_msg}")

                logger.info("Seedance task %s status=%s, waiting...", task_id, status)

            except URLError as e:
                logger.warning("轮询失败，重试: %s", e)

            time.sleep(self.poll_interval)

        raise RuntimeError("Seedance 生成超时")

    def _download(self, video_url, task_id) -> str:
        local_path = self._local_path(task_id)
        req = Request(video_url, method="GET")
        resp = urlopen(req, timeout=120)
        with open(local_path, "wb") as f:
            f.write(resp.read())
        logger.info("Seedance video downloaded: %s (%d bytes)", local_path, os.path.getsize(local_path))
        return self._local_rel_path(task_id)


# ─── Mock Models ─────────────────────────────────────────

class MockModel(BaseVideoModel):
    """Mock 基础类，模拟视频生成，后期替换为真实 API。"""

    def __init__(self, delay: int = 6):
        self.delay = delay

    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        logger.info("MockModel(%s) generating video for task %s (delay=%ds)...",
                    self.__class__.__name__, task_id, self.delay)
        time.sleep(self.delay)
        # 创建一个空白测试视频（实际用 ffmpeg 生成一个小 mp4）
        local_path = self._local_path(task_id)
        self._create_dummy_video(local_path)
        logger.info("MockModel generated %s", local_path)
        return self._local_rel_path(task_id)

    def _create_dummy_video(self, path: str):
        """用 ffmpeg 生成一个 3 秒的纯色测试视频，没有 ffmpeg 就写入一个空文件。"""
        try:
            import subprocess
            subprocess.run([
                "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=720x1280:d=3",
                "-c:v", "libx264", "-preset", "ultrafast", path
            ], capture_output=True, timeout=30)
        except Exception:
            # ffmpeg 不可用时写一个假文件
            with open(path, "wb") as f:
                f.write(b"dummy video content")


class KlingMockModel(MockModel):
    """模拟 Kling 可灵（带音频支持）。"""
    def __init__(self):
        super().__init__(delay=8)


class KuailemaMockModel(MockModel):
    """模拟 快乐马。"""
    def __init__(self):
        super().__init__(delay=5)


class Seedance15MockModel(MockModel):
    """模拟 Seedance 1.5。"""
    def __init__(self):
        super().__init__(delay=7)


class Seedance20MockModel(MockModel):
    """模拟 Seedance 2.0。"""
    def __init__(self):
        super().__init__(delay=9)


# ─── 真实模型占位（等有 API Key 后实现）───────────────

class KlingModel(BaseVideoModel):
    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        raise RuntimeError("Kling API Key 未配置，请在 config.py 中设置 KLING_API_KEY")


class KuailemaModel(BaseVideoModel):
    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        raise RuntimeError("快乐马 API Key 未配置")


class Seedance15Model(BaseVideoModel):
    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        raise RuntimeError("Seedance API Key 未配置")


class Seedance20Model(BaseVideoModel):
    def generate(self, image_paths, positive_prompt, negative_prompt, task_id) -> str:
        raise RuntimeError("Seedance API Key 未配置")


# ─── 工厂 ────────────────────────────────────────────────

def get_model(model_id: str) -> BaseVideoModel:
    """根据 model_id 返回对应的模型实例。"""
    models = {
        "siliconflow": SiliconFlowModel(),
        "kuailema": KuailemaMockModel(),
        "seedance15": SeedanceModel(SEEDANCE15_MODEL),
        "seedance20": SeedanceModel(SEEDANCE20_MODEL, api_key=SEEDANCE20_API_KEY),
        "kling": KlingMockModel(),
        "seedance20": Seedance20MockModel(),
    }
    model = models.get(model_id)
    if not model:
        raise ValueError(f"不支持的模型: {model_id}")
    return model
