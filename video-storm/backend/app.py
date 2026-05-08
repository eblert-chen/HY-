import json
import os
import uuid
from datetime import datetime, date

from flask import Flask, render_template, request, jsonify, session, send_file, abort, redirect

from config import (
    SECRET_KEY, UPLOAD_FOLDER, VIDEO_OUTPUT_FOLDER,
    ALLOWED_EXTENSIONS, MAX_IMAGE_SIZE, MAX_IMAGES, MIN_IMAGES,
    CREDITS_COST_PER_TASK, DAILY_CREDITS_LIMIT, MAX_TASKS_PER_DAY,
    RECHARGE_PLANS, VIDEO_RETENTION_DAYS, ADMIN_PHONE, VIDEO_MODELS,
)
from database import init_db, get_conn, get_setting, reset_daily_if_new_day
from database import CATEGORIES, TEMPLATE_DESCRIPTIONS, TEMPLATE_HASHTAGS, GENERAL_HASHTAGS, TEMPLATE_EMOJIS, IMAGE_GUIDES
from auth import send_verify_code, verify_code, login_or_register
from gpu_scheduler import enqueue_task, start_scheduler
from llm_api import generate_caption

app = Flask(__name__)
app.secret_key = SECRET_KEY

# 禁用页面缓存，确保前端 JS 始终加载最新版本
@app.after_request
def no_cache(response):
    if response.content_type and 'text/html' in response.content_type:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(VIDEO_OUTPUT_FOLDER, exist_ok=True)


# ─── Helpers ───────────────────────────────────────────────

def login_required():
    if "user_id" not in session:
        return jsonify({"error": "未登录"}), 401
    return None


def get_user():
    conn = get_conn()
    row = conn.execute("SELECT * FROM user WHERE id = ?", (session["user_id"],)).fetchone()
    conn.close()
    return dict(row) if row else None


def admin_required():
    err = login_required()
    if err:
        return err
    if session.get("role") != "admin":
        return jsonify({"error": "无权限"}), 403
    return None


def get_config(key: str, default: str) -> str:
    val = get_setting(key)
    return val if val else default


# ─── Pages ─────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("main.html")


@app.route("/login")
def login_page():
    return render_template("login.html")


# ─── Auth API ──────────────────────────────────────────────

@app.route("/api/auth/send-code", methods=["POST"])
def api_send_code():
    data = request.get_json()
    phone = data.get("phone", "")
    if not phone or len(phone) < 5:
        return jsonify({"error": "请输入手机号"}), 400
    result = send_verify_code(phone)
    return jsonify(result)


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json()
    phone = data.get("phone", "")
    code = data.get("code", "")
    if not phone or not code:
        return jsonify({"error": "请输入手机号和验证码"}), 400
    if not verify_code(phone, code):
        return jsonify({"error": "验证码错误"}), 400
    result = login_or_register(phone)
    return jsonify(result)


@app.route("/api/user/info")
def api_user_info():
    err = login_required()
    if err:
        return err
    user = get_user()
    if not user:
        return jsonify({"error": "用户不存在"}), 404
    user = reset_daily_if_new_day(user)
    return jsonify({
        "id": user["id"],
        "phone": user["phone"],
        "credits": user["credits"],
        "daily_used": user["daily_used"],
        "role": user.get("role", "user"),
    })


# ─── Templates API ─────────────────────────────────────────

@app.route("/api/categories")
def api_categories():
    conn = get_conn()
    rows = conn.execute("SELECT id, name, category, sub_category FROM template ORDER BY id").fetchall()
    conn.close()
    cats = {}
    for c in CATEGORIES:
        cats[c["id"]] = {**c, "templates": []}
    for row in rows:
        cid = row["category"]
        if cid in cats:
            cats[cid]["templates"].append({"id": row["id"], "name": row["name"], "sub_category": row["sub_category"]})
    return jsonify([v for v in cats.values() if v["templates"]])


@app.route("/api/templates")
def api_templates():
    conn = get_conn()
    rows = conn.execute("SELECT id, name, preview_path FROM template ORDER BY id").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/templates/<int:template_id>")
def api_template_detail(template_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM template WHERE id = ?", (template_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "模板不存在"}), 404
    return jsonify({
        "id": row["id"],
        "name": row["name"],
        "category": row["category"],
        "image_guides": IMAGE_GUIDES.get(row["id"], []),
    })


# ─── Models API ─────────────────────────────────────────────

@app.route("/api/models")
def api_models():
    return jsonify(VIDEO_MODELS)


# ─── Task API ──────────────────────────────────────────────

@app.route("/api/task/create", methods=["POST"])
def api_create_task():
    err = login_required()
    if err:
        return err

    user = get_user()
    user = reset_daily_if_new_day(user)
    daily_limit = int(get_setting("daily_credits_limit", str(DAILY_CREDITS_LIMIT)))
    max_tasks_per_day = int(get_setting("max_tasks_per_day", str(MAX_TASKS_PER_DAY)))

    files = request.files.getlist("images")
    template_id = request.form.get("template_id")
    model_id = request.form.get("model_id", "siliconflow")

    if not template_id:
        return jsonify({"error": "请选择模板"}), 400

    # 验证模型
    model_config = next((m for m in VIDEO_MODELS if m["id"] == model_id), None)
    if not model_config:
        return jsonify({"error": "无效的模型"}), 400
    model_cost = model_config["credits"]

    # 积分检查
    if user["credits"] < model_cost:
        return jsonify({"error": f"积分不足，生成需 {model_cost} 积分"}), 400

    # 每日积分上限检查
    if user["daily_used"] + model_cost > daily_limit:
        remain = max(0, daily_limit - user["daily_used"])
        return jsonify({"error": f"已达今日积分上限（{daily_limit}），当前剩余可用 {remain}"}), 400

    # 每日任务次数检查
    conn = get_conn()
    today = date.today().isoformat()
    today_task_count = conn.execute(
        "SELECT COUNT(*) FROM video_task WHERE user_id = ? AND date(created_at) = ?",
        (user["id"], today),
    ).fetchone()[0]
    conn.close()
    if today_task_count >= max_tasks_per_day:
        return jsonify({"error": f"今日任务次数已达上限（{max_tasks_per_day}次）"}), 400

    if len(files) < MIN_IMAGES:
        return jsonify({"error": f"请上传至少 {MIN_IMAGES} 张图片"}), 400
    if len(files) > MAX_IMAGES:
        return jsonify({"error": f"最多上传 {MAX_IMAGES} 张图片"}), 400

    # 验证文件类型和大小
    saved_paths = []
    for f in files:
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return jsonify({"error": f"不支持的文件格式: {ext}，仅支持 JPG/PNG/HEIC/WebP"}), 400

        data = f.read()
        if len(data) > MAX_IMAGE_SIZE:
            return jsonify({"error": f"图片 {f.filename} 超过 10MB 大小限制"}), 400
        f.seek(0)

        if ext == ".heic":
            from io import BytesIO
            from pillow_heif import open_heif
            from PIL import Image
            heif_file = open_heif(BytesIO(data))
            image = Image.frombytes(heif_file.mode, heif_file.size, heif_file.data)
            filename = f"{uuid.uuid4().hex[:12]}.jpg"
            save_path = os.path.join(UPLOAD_FOLDER, filename)
            image.save(save_path, "JPEG", quality=95)
        elif ext == ".webp":
            from PIL import Image
            from io import BytesIO
            image = Image.open(BytesIO(data)).convert("RGB")
            filename = f"{uuid.uuid4().hex[:12]}.jpg"
            save_path = os.path.join(UPLOAD_FOLDER, filename)
            image.save(save_path, "JPEG", quality=95)
        else:
            filename = f"{uuid.uuid4().hex[:12]}{ext}"
            save_path = os.path.join(UPLOAD_FOLDER, filename)
            f.save(save_path)
        saved_paths.append(save_path)

    # 使用模型对应的积分价格
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    task_id = uuid.uuid4().hex[:12]

    conn.execute(
        "INSERT INTO video_task (id, user_id, image_paths, template_id, status, credits_cost, model, created_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)",
        (task_id, user["id"], json.dumps(saved_paths), template_id, model_cost, model_id, now),
    )
    conn.execute("UPDATE user SET credits = credits - ?, daily_used = daily_used + ? WHERE id = ?",
                 (model_cost, model_cost, user["id"]))
    conn.commit()
    conn.close()

    enqueue_task(task_id)

    return jsonify({"task_id": task_id, "status": "queued", "message": "任务已提交"})


@app.route("/api/task/<task_id>")
def api_task_status(task_id):
    err = login_required()
    if err:
        return err
    conn = get_conn()
    row = conn.execute("SELECT * FROM video_task WHERE id = ?", (task_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "任务不存在"}), 404
    return jsonify({
        "id": row["id"],
        "status": row["status"],
        "template_id": row["template_id"],
        "video_path": row["video_path"],
        "compute_source": row["compute_source"],
        "error_msg": row["error_msg"],
        "model": row.get("model", "siliconflow"),
        "credits_cost": row["credits_cost"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
    })


@app.route("/api/task/<task_id>/video")
def api_task_video(task_id):
    err = login_required()
    if err:
        return err
    conn = get_conn()
    row = conn.execute("SELECT video_path FROM video_task WHERE id = ? AND user_id = ?",
                       (task_id, session["user_id"])).fetchone()
    conn.close()
    if not row or not row["video_path"]:
        abort(404)
    full_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), row["video_path"])
    if not os.path.exists(full_path):
        abort(404)
    return send_file(full_path, mimetype="video/mp4")


@app.route("/api/task/<task_id>/share-info")
def api_task_share_info(task_id):
    err = login_required()
    if err:
        return err
    conn = get_conn()
    row = conn.execute("SELECT * FROM video_task WHERE id = ? AND user_id = ?",
                       (task_id, session["user_id"])).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "任务不存在"}), 404
    if row["status"] != "completed":
        conn.close()
        return jsonify({"error": "任务尚未完成"}), 400

    template_id = row["template_id"]
    tpl_name = conn.execute("SELECT name FROM template WHERE id=?", (template_id,)).fetchone()
    conn.close()
    name = tpl_name["name"] if tpl_name else "视频"

    emoji = TEMPLATE_EMOJIS.get(template_id, "🎬")
    desc = TEMPLATE_DESCRIPTIONS.get(template_id, "")
    tags = TEMPLATE_HASHTAGS.get(template_id, [])
    all_tags = tags + GENERAL_HASHTAGS

    caption = f"{emoji} {name}\n\n{desc}\n\n{' '.join(all_tags)}"

    return jsonify({
        "task_id": task_id,
        "template_name": name,
        "caption": caption,
        "hashtags": all_tags,
        "video_path": row["video_path"],
    })


@app.route("/api/task/<task_id>/ai-describe", methods=["POST"])
def api_task_ai_describe(task_id):
    err = login_required()
    if err:
        return err
    conn = get_conn()
    row = conn.execute("SELECT * FROM video_task WHERE id = ? AND user_id = ?",
                       (task_id, session["user_id"])).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "任务不存在"}), 404
    if row["status"] != "completed":
        conn.close()
        return jsonify({"error": "任务尚未完成"}), 400

    template_row = conn.execute("SELECT name FROM template WHERE id=?", (row["template_id"],)).fetchone()
    conn.close()
    template_name = template_row["name"] if template_row else ""

    image_paths = json.loads(row["image_paths"])
    caption = generate_caption(image_paths, template_name)

    if caption is None:
        return jsonify({"error": "AI 文案生成失败，请检查 API 配置"}), 500

    return jsonify({"caption": caption})


@app.route("/api/tasks")
def api_user_tasks():
    err = login_required()
    if err:
        return err
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, template_id, status, compute_source, error_msg, created_at, completed_at "
        "FROM video_task WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/task/<task_id>", methods=["DELETE"])
def api_delete_task(task_id):
    err = login_required()
    if err:
        return err

    conn = get_conn()
    row = conn.execute(
        "SELECT id, status, video_path FROM video_task WHERE id = ? AND user_id = ?",
        (task_id, session["user_id"]),
    ).fetchone()

    if not row:
        conn.close()
        return jsonify({"error": "任务不存在"}), 404

    if row["status"] in ("queued", "running"):
        conn.close()
        return jsonify({"error": "任务正在处理中，暂不支持删除"}), 400

    video_path = row["video_path"]
    conn.execute("DELETE FROM video_task WHERE id = ? AND user_id = ?", (task_id, session["user_id"]))
    conn.commit()
    conn.close()

    if video_path:
        full_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), video_path)
        try:
            if os.path.exists(full_path):
                os.remove(full_path)
        except Exception:
            pass

    return jsonify({"success": True, "message": "记录已删除"})


# ─── Order / Payment API ───────────────────────────────────

@app.route("/api/plans")
def api_plans():
    return jsonify(RECHARGE_PLANS)


@app.route("/api/order/create", methods=["POST"])
def api_create_order():
    err = login_required()
    if err:
        return err
    data = request.get_json()
    plan_name = data.get("plan_name", "")
    plan = next((p for p in RECHARGE_PLANS if p["name"] == plan_name), None)
    if not plan:
        return jsonify({"error": "无效的套餐"}), 400

    conn = get_conn()
    order_id = uuid.uuid4().hex[:16]
    now = datetime.utcnow().isoformat()
    conn.execute(
        "INSERT INTO credit_order (id, user_id, plan_name, amount, credits_amount, status, created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?)",
        (order_id, session["user_id"], plan["name"], plan["price"], plan["credits"], now),
    )
    conn.commit()
    conn.close()
    return jsonify({"order_id": order_id, "amount": plan["price"], "credits": plan["credits"]})


@app.route("/api/order/<order_id>/pay")
def api_pay_page(order_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM credit_order WHERE id = ?", (order_id,)).fetchone()
    conn.close()
    if not row:
        abort(404)
    return render_template("pay.html", order=dict(row))


@app.route("/api/order/<order_id>/confirm", methods=["POST"])
def api_confirm_payment(order_id):
    err = login_required()
    if err:
        return err
    conn = get_conn()
    row = conn.execute("SELECT * FROM credit_order WHERE id = ? AND user_id = ?",
                       (order_id, session["user_id"])).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "订单不存在"}), 404
    if row["status"] != "pending":
        conn.close()
        return jsonify({"error": "订单已处理"}), 400

    conn.execute("UPDATE credit_order SET status='paid' WHERE id=?", (order_id,))
    conn.execute("UPDATE user SET credits = credits + ? WHERE id = ?", (row["credits_amount"], session["user_id"]))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "充值成功"})


# ─── Static file routes for uploads/videos ─────────────────

@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_file(os.path.join(UPLOAD_FOLDER, filename))


@app.route("/video_output/<filename>")
def video_output(filename):
    return send_file(os.path.join(VIDEO_OUTPUT_FOLDER, filename))


# ─── User Profile Page ────────────────────────────────────

@app.route("/profile")
def profile_page():
    if not session.get("user_id"):
        return redirect("/login")
    return render_template("profile.html")


@app.route("/api/user/profile")
def api_user_profile():
    err = login_required()
    if err:
        return err
    user = get_user()
    if not user:
        return jsonify({"error": "用户不存在"}), 404
    # Count tasks
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM video_task WHERE user_id = ?", (user["id"],)).fetchone()[0]
    completed = conn.execute("SELECT COUNT(*) FROM video_task WHERE user_id = ? AND status = 'completed'", (user["id"],)).fetchone()[0]
    failed = conn.execute("SELECT COUNT(*) FROM video_task WHERE user_id = ? AND status = 'failed'", (user["id"],)).fetchone()[0]
    recent = conn.execute(
        "SELECT id, template_id, status, credits_cost, error_msg, created_at, completed_at "
        "FROM video_task WHERE user_id = ? ORDER BY created_at DESC LIMIT 10",
        (user["id"],)
    ).fetchall()
    conn.close()
    return jsonify({
        "id": user["id"],
        "phone": user["phone"],
        "credits": user["credits"],
        "daily_used": user["daily_used"],
        "daily_limit": int(get_setting("daily_credits_limit", "50")),
        "role": user.get("role", "user"),
        "created_at": user.get("created_at"),
        "last_login_at": user.get("last_login_at"),
        "stats": {
            "total": total,
            "completed": completed,
            "failed": failed,
        },
        "recent_tasks": [dict(r) for r in recent],
    })


# ─── Admin Pages ──────────────────────────────────────────

@app.route("/admin")
def admin_dashboard():
    if session.get("role") != "admin":
        return render_template("login.html")
    return render_template("admin_dashboard.html")


@app.route("/admin/users")
def admin_users():
    if session.get("role") != "admin":
        return render_template("login.html")
    return render_template("admin_users.html")


@app.route("/admin/templates")
def admin_templates():
    if session.get("role") != "admin":
        return render_template("login.html")
    return render_template("admin_templates.html")


@app.route("/admin/settings")
def admin_settings():
    if session.get("role") != "admin":
        return render_template("login.html")
    return render_template("admin_settings.html")


# ─── Admin API ────────────────────────────────────────────

@app.route("/api/admin/stats")
def api_admin_stats():
    err = admin_required()
    if err:
        return err
    conn = get_conn()
    today = date.today().isoformat()
    total_users = conn.execute("SELECT COUNT(*) FROM user").fetchone()[0]
    new_today = conn.execute("SELECT COUNT(*) FROM user WHERE date(created_at) = ?", (today,)).fetchone()[0]
    total_tasks = conn.execute("SELECT COUNT(*) FROM video_task").fetchone()[0]
    tasks_today = conn.execute("SELECT COUNT(*) FROM video_task WHERE date(created_at) = ?", (today,)).fetchone()[0]
    total_revenue = conn.execute("SELECT COALESCE(SUM(amount),0) FROM credit_order WHERE status='paid'").fetchone()[0]
    total_credits_spent = conn.execute("SELECT COALESCE(SUM(credits_cost),0) FROM video_task WHERE status='completed'").fetchone()[0]
    conn.close()
    return jsonify({
        "total_users": total_users,
        "new_users_today": new_today,
        "total_tasks": total_tasks,
        "tasks_today": tasks_today,
        "total_revenue": float(total_revenue),
        "total_credits_spent": total_credits_spent,
    })


@app.route("/api/admin/users")
def api_admin_users():
    err = admin_required()
    if err:
        return err
    search = request.args.get("search", "").strip()
    page = int(request.args.get("page", 1))
    per_page = 20
    offset = (page - 1) * per_page
    conn = get_conn()
    if search:
        rows = conn.execute(
            "SELECT id, phone, credits, role, daily_used, created_at, last_login_at FROM user WHERE phone LIKE ? ORDER BY id DESC LIMIT ? OFFSET ?",
            (f"%{search}%", per_page, offset),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM user WHERE phone LIKE ?", (f"%{search}%",)).fetchone()[0]
    else:
        rows = conn.execute(
            "SELECT id, phone, credits, role, daily_used, created_at, last_login_at FROM user ORDER BY id DESC LIMIT ? OFFSET ?",
            (per_page, offset),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM user").fetchone()[0]
    conn.close()
    return jsonify({
        "users": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "per_page": per_page,
    })


@app.route("/api/admin/users/<int:user_id>")
def api_admin_user_detail(user_id):
    err = admin_required()
    if err:
        return err
    conn = get_conn()
    row = conn.execute("SELECT id, phone, credits, role, daily_used, created_at, last_login_at FROM user WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "用户不存在"}), 404
    return jsonify(dict(row))


@app.route("/api/admin/users/<int:user_id>/credits", methods=["POST"])
def api_admin_user_credits(user_id):
    err = admin_required()
    if err:
        return err
    data = request.get_json()
    amount = int(data.get("amount", 0))
    if amount == 0:
        return jsonify({"error": "积分变化量不能为 0"}), 400
    conn = get_conn()
    row = conn.execute("SELECT id FROM user WHERE id = ?", (user_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "用户不存在"}), 404
    if amount > 0:
        conn.execute("UPDATE user SET credits = credits + ? WHERE id = ?", (amount, user_id))
    else:
        conn.execute("UPDATE user SET credits = MAX(0, credits + ?) WHERE id = ?", (amount, user_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": f"积分已修改（{'加' if amount > 0 else '减'} {abs(amount)}）"})


@app.route("/api/admin/users/<int:user_id>/tasks")
def api_admin_user_tasks(user_id):
    err = admin_required()
    if err:
        return err
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, template_id, status, compute_source, credits_cost, error_msg, created_at, completed_at "
        "FROM video_task WHERE user_id = ? ORDER BY created_at DESC LIMIT 50", (user_id,)
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/admin/templates", methods=["GET", "POST"])
def api_admin_templates():
    err = admin_required()
    if err:
        return err

    if request.method == "GET":
        conn = get_conn()
        rows = conn.execute("SELECT * FROM template ORDER BY id").fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])

    # POST — 新增模板
    data = request.get_json()
    name = data.get("name", "").strip()
    category = data.get("category", "general").strip()
    positive = data.get("positive_prompt", "").strip()
    negative = data.get("negative_prompt", "").strip()
    if not name or not positive or not negative:
        return jsonify({"error": "名称和正负提示词不能为空"}), 400
    if category not in {c["id"] for c in CATEGORIES}:
        return jsonify({"error": "无效的行业分类"}), 400
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO template (name, category, positive_prompt, negative_prompt) VALUES (?, ?, ?, ?)",
        (name, category, positive, negative),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return jsonify({"id": new_id, "message": "模板已创建"}), 201


@app.route("/api/admin/templates/<int:template_id>", methods=["GET", "PUT", "DELETE"])
def api_admin_template_detail(template_id):
    err = admin_required()
    if err:
        return err

    conn = get_conn()

    if request.method == "GET":
        row = conn.execute("SELECT * FROM template WHERE id = ?", (template_id,)).fetchone()
        conn.close()
        if not row:
            return jsonify({"error": "模板不存在"}), 404
        return jsonify(dict(row))

    if request.method == "DELETE":
        conn.execute("DELETE FROM template WHERE id = ?", (template_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "模板已删除"})

    # PUT — 更新
    data = request.get_json()
    row = conn.execute("SELECT id FROM template WHERE id = ?", (template_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "模板不存在"}), 404
    fields = {}
    for key in ("name", "category", "positive_prompt", "negative_prompt"):
        if key in data:
            fields[key] = data[key].strip() if isinstance(data[key], str) else data[key]
    if not fields:
        conn.close()
        return jsonify({"error": "没有要更新的字段"}), 400
    if "category" in fields and fields["category"] not in {c["id"] for c in CATEGORIES}:
        conn.close()
        return jsonify({"error": "无效的行业分类"}), 400
    set_clause = ", ".join(f"{k}=?" for k in fields)
    values = list(fields.values()) + [template_id]
    conn.execute(f"UPDATE template SET {set_clause} WHERE id=?", values)
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "模板已更新"})


@app.route("/api/admin/settings", methods=["GET", "PUT"])
def api_admin_settings():
    err = admin_required()
    if err:
        return err

    if request.method == "GET":
        conn = get_conn()
        rows = conn.execute("SELECT key, value FROM setting ORDER BY key").fetchall()
        conn.close()
        return jsonify({r["key"]: r["value"] for r in rows})

    # PUT — 更新设置
    data = request.get_json()
    conn = get_conn()
    for key, val in data.items():
        conn.execute("INSERT OR REPLACE INTO setting (key, value) VALUES (?, ?)", (key, str(val)))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "设置已保存"})


# ─── Startup ───────────────────────────────────────────────

if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    start_scheduler()
    app.run(host="0.0.0.0", port=5001, debug=True)
