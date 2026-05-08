import logging
import threading
import time
from datetime import datetime
from typing import Optional
from queue import Queue

from config import (
    MAX_CONCURRENT_TASKS,
    LOCAL_GPU_THRESHOLD,
    LOCAL_GPU_WORK_START,
    LOCAL_GPU_WORK_END,
    CLOUD_AUTO_SHUTDOWN_MINUTES,
)
from database import get_conn
from model_api import get_model

logger = logging.getLogger(__name__)

_task_queue: Queue = Queue()
_running_tasks: dict[str, threading.Thread] = {}
_running_lock = threading.Lock()


def _local_available() -> bool:
    now = datetime.now()
    hour = now.hour

    if hour < LOCAL_GPU_WORK_START or hour >= LOCAL_GPU_WORK_END:
        logger.info("GPU schedule: outside work hours (%d:00-%d:00), prefer cloud", LOCAL_GPU_WORK_START, LOCAL_GPU_WORK_END)
        return False

    # Mock: 模拟读取 GPU 占用率
    import random
    gpu_usage = random.uniform(0, 100)
    available = gpu_usage < LOCAL_GPU_THRESHOLD * 100
    logger.info("GPU schedule: local GPU usage=%.1f%%, available=%s", gpu_usage, available)
    return available


def enqueue_task(task_id: str) -> None:
    _task_queue.put(task_id)
    logger.info("Task %s enqueued (queue size=%d)", task_id, _task_queue.qsize())


def _process_task(task_id: str, use_cloud: bool) -> None:
    source = "cloud" if use_cloud else "local"
    logger.info("Task %s starting on %s GPU", task_id, source)

    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM video_task WHERE id = ?", (task_id,)).fetchone()
        if not row:
            logger.error("Task %s not found in database", task_id)
            return

        import json
        image_paths = json.loads(row["image_paths"])
        template_row = conn.execute("SELECT * FROM template WHERE id = ?", (row["template_id"],)).fetchone()

        conn.execute("UPDATE video_task SET status='running', compute_source=? WHERE id=?", (source, task_id))
        conn.commit()
        conn.close()

        model_id = row.get("model", "siliconflow") or "siliconflow"
        model_instance = get_model(model_id)
        video_path = model_instance.generate(
            image_paths=image_paths,
            positive_prompt=template_row["positive_prompt"],
            negative_prompt=template_row["negative_prompt"],
            task_id=task_id,
        )

        conn = get_conn()
        conn.execute(
            "UPDATE video_task SET status='completed', video_path=?, completed_at=? WHERE id=?",
            (video_path, datetime.utcnow().isoformat(), task_id),
        )
        conn.commit()
        logger.info("Task %s completed on %s GPU, video=%s", task_id, source, video_path)

    except Exception as e:
        logger.error("Task %s failed: %s", task_id, str(e))
        conn = get_conn()
        row = conn.execute("SELECT credits_cost, user_id FROM video_task WHERE id = ?", (task_id,)).fetchone()
        if row:
            conn.execute("UPDATE user SET credits = credits + ? WHERE id = ?", (row["credits_cost"], row["user_id"]))
            conn.execute("UPDATE user SET daily_used = MAX(0, daily_used - ?) WHERE id = ?", (row["credits_cost"], row["user_id"]))
        conn.execute("UPDATE video_task SET status='failed', error_msg=? WHERE id=?", (str(e), task_id))
        conn.commit()
    finally:
        conn.close()
        with _running_lock:
            _running_tasks.pop(task_id, None)


def scheduler_loop() -> None:
    while True:
        try:
            with _running_lock:
                active_count = len(_running_tasks)

            if active_count < MAX_CONCURRENT_TASKS and not _task_queue.empty():
                task_id = _task_queue.get()
                use_cloud = not _local_available()
                t = threading.Thread(target=_process_task, args=(task_id, use_cloud), daemon=True)
                t.start()
                with _running_lock:
                    _running_tasks[task_id] = t

            time.sleep(2)
        except Exception as e:
            logger.error("Scheduler error: %s", e)
            time.sleep(5)


def start_scheduler() -> None:
    t = threading.Thread(target=scheduler_loop, daemon=True)
    t.start()
    logger.info("GPU scheduler started (max_concurrent=%d)", MAX_CONCURRENT_TASKS)
