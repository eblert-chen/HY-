"""生成 24 套模板的 MP4 视频预览。

用 PIL 渲染帧画面（渐变背景 + 中文字体），ffmpeg 合成视频（循环+缩放+淡入淡出）。
避开 drawtext 在 Windows 路径上的冒号解析问题。
"""
import subprocess
import os
import sys
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, "static", "previews")
W, H = 320, 180

FONT_CANDIDATES = [
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/Deng.ttf",
]
FONT_PATH = None
for f in FONT_CANDIDATES:
    if os.path.exists(f):
        FONT_PATH = f
        break

if not FONT_PATH:
    print("ERROR: No Chinese font found. Tried:", FONT_CANDIDATES)
    sys.exit(1)

TEMPLATES = [
    {"id": 1, "name": "乡村治愈慢生活", "desc": "暖色调 · 治愈田园",     "c1": (91, 140, 90),  "c2": (212, 167, 106)},
    {"id": 2, "name": "烟雨古风民宿",   "desc": "冷色调 · 诗意古风",     "c1": (122, 139, 139), "c2": (184, 197, 197)},
    {"id": 3, "name": "日出晚霞山水",   "desc": "暖金色 · 山水霞光",     "c1": (212, 117, 58),  "c2": (139, 92, 246)},
    {"id": 4, "name": "田园果园清新",   "desc": "清新透亮 · 田园果香",   "c1": (107, 143, 94),  "c2": (232, 212, 77)},
    {"id": 5, "name": "傍晚烟火人间",   "desc": "暖黄温柔 · 烟火人间",   "c1": (232, 101, 42),  "c2": (245, 166, 35)},
    {"id": 6, "name": "高级电影质感通用","desc": "电影级 · 沉浸氛围",     "c1": (45, 55, 72),    "c2": (74, 85, 104)},
    {"id": 7, "name": "酒楼大厅宴席风", "desc": "中式典雅 · 宴席大厅",   "c1": (139, 26, 26),   "c2": (212, 160, 23)},
    {"id": 8, "name": "明档后厨干净风", "desc": "明净卫生 · 后厨实景",   "c1": (226, 232, 240), "c2": (56, 161, 105)},
    {"id": 9, "name": "餐饮包厢雅致风", "desc": "雅致温馨 · 私人包厢",   "c1": (120, 53, 15),   "c2": (146, 64, 14)},
    {"id": 10, "name": "种植基地实拍",  "desc": "绿色盎然 · 种植基地",   "c1": (46, 125, 50),   "c2": (139, 195, 74)},
    {"id": 11, "name": "生态养殖实景",  "desc": "生态健康 · 养殖实拍",   "c1": (62, 100, 70),   "c2": (141, 170, 130)},
    {"id": 12, "name": "山水景区风光",  "desc": "层峦叠嶂 · 山水如画",   "c1": (21, 101, 192),  "c2": (144, 202, 249)},
    {"id": 13, "name": "人文古迹巡礼",  "desc": "千年古韵 · 人文沉淀",   "c1": (97, 75, 56),    "c2": (188, 153, 118)},
    {"id": 14, "name": "《舌尖》美食风","desc": "暖黄基调 · 美食纪录片", "c1": (191, 107, 41),   "c2": (237, 191, 116)},
    {"id": 15, "name": "烘焙咖啡简约风","desc": "暖色治愈 · 精品烘焙",   "c1": (180, 130, 80),   "c2": (237, 201, 147)},
    {"id": 16, "name": "茶室禅意风",    "desc": "素雅静穆 · 禅意空间",   "c1": (90, 80, 60),    "c2": (190, 170, 130)},
    {"id": 17, "name": "酒店大堂高级风","desc": "暖灰香槟 · 低调奢华",   "c1": (150, 135, 115),  "c2": (220, 208, 185)},
    {"id": 18, "name": "民宿庭院治愈风","desc": "清新绿意 · 治愈庭院",   "c1": (115, 160, 130),  "c2": (235, 215, 185)},
    {"id": 19, "name": "水产养殖基地",  "desc": "碧波粼粼 · 现代渔业",   "c1": (25, 120, 150),   "c2": (145, 200, 220)},
    {"id": 20, "name": "山林生态牧场",  "desc": "青山绿草 · 生态牧场",   "c1": (90, 150, 80),    "c2": (190, 215, 150)},
    {"id": 21, "name": "健身运动活力风","desc": "清透明亮 · 活力空间",   "c1": (55, 60, 75),    "c2": (145, 190, 210)},
    {"id": 22, "name": "科技办公现代风","desc": "通透简约 · 现代办公",   "c1": (80, 95, 110),    "c2": (195, 200, 200)},
    {"id": 23, "name": "网红打卡炫酷风", "desc": "冷暖冲击 · 网感出片",   "c1": (200, 65, 40),    "c2": (40, 80, 140)},
    {"id": 24, "name": "民宿泳池度假风", "desc": "蔚蓝清澈 · 度假风情",   "c1": (30, 140, 180),   "c2": (210, 190, 150)},
    {"id": 25, "name": "亲子舞蹈合拍",   "desc": "萌趣舞动 · 亲子合拍",   "c1": (232, 67, 147),   "c2": (108, 92, 231)},
    {"id": 26, "name": "萌宠跳舞卡点",   "desc": "魔性节奏 · 萌宠舞神",   "c1": (255, 183, 77),   "c2": (255, 102, 102)},
    {"id": 27, "name": "旅行卡点大片",   "desc": "电影质感 · 旅拍大片",   "c1": (44, 62, 80),    "c2": (52, 152, 219)},
    {"id": 28, "name": "美食卡点诱惑",   "desc": "馋哭预警 · 美食种草",   "c1": (211, 84, 0),    "c2": (241, 196, 15)},
    {"id": 29, "name": "亲子变装挑战",   "desc": "一秒变装 · 全家有戏",   "c1": (155, 89, 182),  "c2": (46, 204, 113)},
]


def lerp_color(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def render_frame(t):
    """Render a single 320×180 frame with gradient + text using PIL."""
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)

    # ---- horizontal gradient ----
    for x in range(W):
        color = lerp_color(t["c1"], t["c2"], x / W)
        draw.line([(x, 0), (x, H)], fill=color)

    # ---- semi-transparent bar behind text ----
    bar_y0 = (H - 80) // 2
    bar_overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bar_overlay_draw = ImageDraw.Draw(bar_overlay)
    for y in range(80):
        alpha = int(0.35 * 255)
        bar_overlay_draw.line([(0, bar_y0 + y), (W, bar_y0 + y)], fill=(0, 0, 0, alpha))
    img = Image.alpha_composite(img.convert("RGBA"), bar_overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    # ---- draw text ----
    font_large = ImageFont.truetype(FONT_PATH, 22)
    font_small = ImageFont.truetype(FONT_PATH, 14)

    # Name
    bbox = draw.textbbox((0, 0), t["name"], font=font_large)
    tw = bbox[2] - bbox[0]
    tx = (W - tw) // 2
    ty = (H - 22) // 2 - 20
    # shadow
    draw.text((tx + 2, ty + 2), t["name"], font=font_large, fill=(60, 60, 60))
    draw.text((tx, ty), t["name"], font=font_large, fill=(255, 255, 255))

    # Description
    bbox2 = draw.textbbox((0, 0), t["desc"], font=font_small)
    tw2 = bbox2[2] - bbox2[0]
    tx2 = (W - tw2) // 2
    ty2 = (H - 14) // 2 + 22
    draw.text((tx2 + 1, ty2 + 1), t["desc"], font=font_small, fill=(80, 80, 80))
    draw.text((tx2, ty2), t["desc"], font=font_small, fill=(230, 230, 230))

    return img


def generate_preview(t):
    frame_path = os.path.join(OUTPUT_DIR, f"_frame_{t['id']}.png")
    output_mp4 = os.path.join(OUTPUT_DIR, f"template_{t['id']}_preview.mp4")

    # Step 1: render frame with PIL
    img = render_frame(t)
    img.save(frame_path)

    # Step 2: ffmpeg — loop frame into 5s video with zoompan + fade
    # Note: format=yuv420p required before zoompan because PNG input is RGBA
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-loop", "1",
            "-i", frame_path,
            "-vf",
            "format=yuv420p,"
            "zoompan=z='zoom+0.001':d=120:fps=24:s=320x180,"
            "fade=in:0:24,fade=out:96:24",
            "-t", "5",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", "fast",
            "-crf", "23",
            output_mp4,
        ],
        check=True, capture_output=True,
    )

    os.remove(frame_path)
    return os.path.getsize(output_mp4) / 1024


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    total = len(TEMPLATES)
    print(f"Generating {total} preview videos...\n")

    for i, t in enumerate(TEMPLATES, 1):
        print(f"  [{i}/{total}] {t['name']}... ", end="", flush=True)
        try:
            kb = generate_preview(t)
            print(f"{kb:.0f} KB OK")
        except subprocess.CalledProcessError as e:
            print("FAILED")
            print(f"    stderr: {e.stderr.decode('utf-8', errors='replace')[-300:]}")
        except Exception as e:
            print(f"FAILED ({e})")

    print("\nDone!")


if __name__ == "__main__":
    main()
