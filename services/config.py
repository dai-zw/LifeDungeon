"""
LifeDungeon 全局配置 —— 所有敏感信息从环境变量读取
使用时复制 .env.example 为 .env 并填入真实 Key
"""
import os
from pathlib import Path

# 尝试加载 .env 文件（可选依赖 python-dotenv）
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── 项目根目录 ──
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASE_DIR = PROJECT_ROOT

# ── DeepSeek ──
DEEPSEEK_API_KEY = os.getenv('DEEPSEEK_API_KEY', 'your-deepseek-api-key')
DEEPSEEK_BASE_URL = os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
DEEPSEEK_MODEL = os.getenv('DEEPSEEK_MODEL', 'deepseek-v4-pro')

# ── 火山引擎 TTS ──
VOLCANO_API_KEY = os.getenv('VOLCANO_API_KEY', 'your-volcano-tts-key')
VOLCANO_TTS_URL = os.getenv('VOLCANO_TTS_URL', 'https://openspeech.bytedance.com/api/v3/tts/unidirectional')
VOLCANO_RESOURCE_ID = os.getenv('VOLCANO_RESOURCE_ID', 'seed-tts-2.0')
VOLCANO_VOICE = os.getenv('VOLCANO_VOICE', 'zh_female_vv_uranus_bigtts')

# ── 火山引擎图片生成 ──
VOLCANO_IMAGE_API_KEY = os.getenv('VOLCANO_IMAGE_API_KEY', 'your-volcano-image-key')
VOLCANO_IMAGE_BASE_URL = os.getenv('VOLCANO_IMAGE_BASE_URL', 'https://ark.cn-beijing.volces.com')
VOLCANO_IMAGE_MODEL = os.getenv('VOLCANO_IMAGE_MODEL', 'doubao-seedream-5-0-260128')
VOLCANO_IMAGE_SIZE = os.getenv('VOLCANO_IMAGE_SIZE', '1600x2848')
REFERENCE_IMAGE_PATH = str(PROJECT_ROOT / '主角色形象' / '主角色形象.jpg')

# ── 阿里云 DashScope (备用) ──
ALIYUN_DASHSCOPE_API_KEY = os.getenv('ALIYUN_DASHSCOPE_API_KEY', 'your-aliyun-key')
ALIYUN_DASHSCOPE_BASE_URL = os.getenv('ALIYUN_DASHSCOPE_BASE_URL', 'https://dashscope.aliyuncs.com')

# ── 兼容旧引用 ──
IMAGE_MODEL = VOLCANO_IMAGE_MODEL
IMAGE_SIZE = VOLCANO_IMAGE_SIZE

TTS_MODEL = os.getenv('TTS_MODEL', 'cosyvoice-v3-flash')
TTS_VOICE = os.getenv('TTS_VOICE', 'longanyang')
TTS_WS_URL = os.getenv('TTS_WS_URL', 'wss://dashscope.aliyuncs.com/api-ws/v1/inference')

CHARACTER_IMAGE_PATH = str(PROJECT_ROOT / '主角色形象' / '主角色形象.jpg')

# ── BGM ──
BGM_RELATIVE_PATH = os.getenv('BGM_RELATIVE_PATH', 'bgm/default.mp3')
BGM_PATH = str(PROJECT_ROOT / BGM_RELATIVE_PATH) if not os.path.isabs(BGM_RELATIVE_PATH) else BGM_RELATIVE_PATH
BGM_VOLUME_RATIO = float(os.getenv('BGM_VOLUME_RATIO', '0.10'))

# ── 输出目录 ──
OUTPUT_DIR = str(PROJECT_ROOT / 'output')
EXAMPLE_DIR = str(PROJECT_ROOT / 'example')

__all__ = [
    'BASE_DIR', 'PROJECT_ROOT',
    'DEEPSEEK_API_KEY', 'DEEPSEEK_BASE_URL', 'DEEPSEEK_MODEL',
    'ALIYUN_DASHSCOPE_API_KEY', 'ALIYUN_DASHSCOPE_BASE_URL',
    'TTS_MODEL', 'TTS_VOICE', 'TTS_WS_URL',
    'IMAGE_MODEL', 'IMAGE_SIZE', 'REFERENCE_IMAGE_PATH',
    'CHARACTER_IMAGE_PATH', 'OUTPUT_DIR', 'EXAMPLE_DIR',
    'VOLCANO_API_KEY', 'VOLCANO_TTS_URL', 'VOLCANO_RESOURCE_ID', 'VOLCANO_VOICE',
    'VOLCANO_IMAGE_API_KEY', 'VOLCANO_IMAGE_BASE_URL',
    'VOLCANO_IMAGE_MODEL', 'VOLCANO_IMAGE_SIZE',
    'BGM_PATH', 'BGM_VOLUME_RATIO', 'BGM_RELATIVE_PATH',
]
