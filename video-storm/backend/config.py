import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 积分规则
CREDITS_COST_PER_TASK = 10
DAILY_CREDITS_LIMIT = 50
MAX_TASKS_PER_DAY = 5

# 充值套餐
RECHARGE_PLANS = [
    {"name": "体验套餐", "price": 9.9, "credits": 100},
    {"name": "月度基础套餐", "price": 29.9, "credits": 200},
    {"name": "商用进阶套餐", "price": 49.9, "credits": 350},
    {"name": "年度省心套餐", "price": 169, "credits": 1500},
]

# GPU 调度
LOCAL_GPU_THRESHOLD = 0.9
LOCAL_GPU_WORK_START = 9
LOCAL_GPU_WORK_END = 19
MAX_CONCURRENT_TASKS = 3
CLOUD_AUTO_SHUTDOWN_MINUTES = 5

# 硅基流动 API（Wan2.2 视频生成）
SILICONFLOW_API_KEY = "sk-pokvpvtdfpogkidfclowbdhzuwrqqkmxodbsqczpqpbvtwls"
SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"
SILICONFLOW_MODEL = "Wan-AI/Wan2.2-I2V-A14B"
SILICONFLOW_IMAGE_SIZE = "720x1280"
SILICONFLOW_POLL_INTERVAL = 3
SILICONFLOW_MAX_POLL_TIME = 300

# Kling API（可灵视频生成）
KLING_API_KEY = ""
KLING_BASE_URL = "https://api.klingai.com"
KLING_MODEL = "kling-v1"

# Seedance API（火山引擎，与豆包同平台）
SEEDANCE_API_KEY = os.environ.get("SEEDANCE_API_KEY") or "ark-8d10b723-39d3-403e-ab7b-556dc1be575d-7b1fb"
SEEDANCE_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
SEEDANCE15_MODEL = "doubao-seedance-1-5-pro-251215"
SEEDANCE20_MODEL = "doubao-seedance-2-0-260128"

# 快乐马 API
KUALEMA_API_KEY = ""
KUALEMA_BASE_URL = "https://api.kuailema.com"

# Seedance 2.0 单独的 Key
SEEDANCE20_API_KEY = os.environ.get("SEEDANCE20_API_KEY") or "ark-f6c38c03-e61e-4fb9-b464-ef97a7c37bac-b8c6c"

# 可用模型列表（用户可选的）
VIDEO_MODELS = [
    {"id": "siliconflow", "name": "Wan2.2 标准", "credits": 10, "has_audio": False, "desc": "快速生成，适合日常使用"},
    {"id": "seedance15", "name": "Seedance 1.5", "credits": 15, "has_audio": True, "desc": "轻量快速，自带配乐"},
    {"id": "seedance20", "name": "Seedance 2.0", "credits": 22, "has_audio": True, "desc": "最新模型，效果出众"},
    {"id": "kling", "name": "可灵 Pro", "credits": 20, "has_audio": True, "desc": "高清画质，自带背景音乐"},
    {"id": "kuailema", "name": "快乐马", "credits": 12, "has_audio": True, "desc": "效果不错，自带配乐"},
]

# 文件存储
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
VIDEO_OUTPUT_FOLDER = os.path.join(BASE_DIR, "video_output")
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
MAX_IMAGES = 8
MIN_IMAGES = 1

# 模拟生成延迟（秒），模拟 AI 推理耗时
SIMULATE_GENERATION_DELAY = 8

# 视频保留天数
VIDEO_RETENTION_DAYS = 7

# Session
SECRET_KEY = "local-video-tool-secret-key-change-in-production"

# 管理员
ADMIN_PHONE = "13800000000"

# 豆包大模型 API（用于图生文案）
# 优先从环境变量 DOUBAO_API_KEY 读取，如果没设置再用这里的值
DOUBAO_API_KEY = os.environ.get("DOUBAO_API_KEY") or "ark-6d61bd9a-9798-4aaa-8dec-a32b430858b7-b8e8e"
DOUBAO_API_URL = "https://ark.cn-beijing.volces.com/api/v3/responses"
DOUBAO_MODEL = "doubao-seed-2-0-pro-260215"
# AI 图生文案的提示词（你可以在这里修改，让豆包按你的要求生成文案）
DOUBAO_SYSTEM_PROMPT = """你是一个社交媒体文案专家，专门为普通用户生成适合抖音、小红书、朋友圈发布的短视频文案。

你的工作流程：
1. 仔细分析用户上传的照片，识别照片类型和场景
2. 根据照片内容和选择的视频风格，生成一段吸引人的短视频文案

文案要求：
- 长度 60-120 字，中文
- 开头要有吸引力，适合短视频平台的口吻
- 语言自然接地气，像真人发的推荐/分享内容
- 根据照片类型调整语气：
  - 亲子类：温暖治愈、记录成长的美好
  - 宠物类：可爱有趣、萌宠日常
  - 旅行类：自由浪漫、探索世界
  - 探店类：种草安利、发现宝藏
- 末尾换行附上 4-6 个相关话题标签

整体风格要真实、自然、有分享欲，不要太官方太广告。"""
