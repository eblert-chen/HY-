import random
from datetime import datetime

from flask import session

from config import ADMIN_PHONE
from database import get_conn, get_setting

# 内存存储验证码，生产环境应使用 Redis
_verify_codes: dict[str, str] = {}


def send_verify_code(phone: str) -> dict:
    code = "123456"
    _verify_codes[phone] = code
    print(f"[MOCK SMS] Code for {phone}: {code}")
    return {"success": True, "message": "验证码已发送"}


def verify_code(phone: str, code: str) -> bool:
    saved = _verify_codes.get(phone)
    return saved is not None and saved == code


def login_or_register(phone: str) -> dict:
    conn = get_conn()
    now = datetime.utcnow().isoformat()

    cursor = conn.execute("SELECT id, role FROM user WHERE phone = ?", (phone,))
    row = cursor.fetchone()

    if row:
        user_id = row["id"]
        role = row["role"]
        conn.execute("UPDATE user SET last_login_at = ? WHERE id = ?", (now, user_id))
    else:
        role = "admin" if phone == ADMIN_PHONE else "user"
        new_credits = int(get_setting("new_user_credits", "100"))
        cursor = conn.execute(
            "INSERT INTO user (phone, credits, role, created_at, last_login_at) VALUES (?, ?, ?, ?, ?)",
            (phone, new_credits, role, now, now),
        )
        user_id = cursor.lastrowid

    conn.commit()
    conn.close()

    session["user_id"] = user_id
    session["phone"] = phone
    session["role"] = role

    return {"user_id": user_id, "phone": phone}
