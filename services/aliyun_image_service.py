import asyncio
import base64
import httpx
from pathlib import Path
from .config import (
    ALIYUN_DASHSCOPE_API_KEY, ALIYUN_DASHSCOPE_BASE_URL,
    IMAGE_MODEL, IMAGE_SIZE, REFERENCE_IMAGE_PATH,
)
from .logger import get_logger

_log = get_logger(__name__)

# ── 缓存参考图的 base64 编码 ──
_reference_image_b64 = None
_reference_image_mime = None


def _get_reference_image() -> tuple:
    """读取参考图并返回 (base64_encoded, mime_type)"""
    global _reference_image_b64, _reference_image_mime
    if _reference_image_b64 is not None:
        return _reference_image_b64, _reference_image_mime

    ref_path = Path(REFERENCE_IMAGE_PATH)
    if not ref_path.exists():
        _log.warn(f'[图片] 参考图不存在: {REFERENCE_IMAGE_PATH}，将不启用角色一致性')
        return None, None

    suffix = ref_path.suffix.lower()
    mime_map = {'.jpg': 'jpeg', '.jpeg': 'jpeg', '.png': 'png', '.bmp': 'bmp', '.webp': 'webp'}
    mime = mime_map.get(suffix, 'jpeg')

    data = ref_path.read_bytes()
    b64 = base64.b64encode(data).decode('ascii')
    _reference_image_b64 = b64
    _reference_image_mime = mime
    _log.info(f'[图片] 参考图已加载: {ref_path.name} ({len(data)}B, mime={mime})')
    return b64, mime


async def create_image_task(prompt, index, use_reference=True):
    """同步模式生成图片 — 直接返回图片 URL，无需轮询。

    去掉 X-DashScope-Async 头，API 会同步返回结果。
    """
    content = [{'text': prompt}]

    if use_reference:
        ref_b64, ref_mime = _get_reference_image()
        if ref_b64:
            content.append({
                'image': f'data:image/{ref_mime};base64,{ref_b64}'
            })
            _log.debug(f'[图片#{index}] 附带参考图 ({ref_mime})')

    body = {
        'model': IMAGE_MODEL,
        'input': {
            'messages': [
                {
                    'role': 'user',
                    'content': content,
                },
            ],
        },
        'parameters': {
            'size': IMAGE_SIZE,
            'n': 1,
            'prompt_extend': True,
            'watermark': False,
        },
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f'{ALIYUN_DASHSCOPE_BASE_URL}/api/v1/services/aigc/multimodal-generation/generation',
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {ALIYUN_DASHSCOPE_API_KEY}',
                # 不设置 X-DashScope-Async → 同步模式
            },
            json=body,
        )

    if response.status_code != 200:
        err_text = response.text[:300]
        _log.error(f'[图片#{index}] 生成失败: HTTP {response.status_code} {err_text}')
        raise Exception(f'通义万象 API 错误 [{response.status_code}]: {err_text}')

    data = response.json()
    if data.get('code'):
        _log.error(f'[图片#{index}] API 错误: {data["code"]} {data.get("message", "")}')
        raise Exception(f'通义万象 API 错误: {data["code"]} - {data.get("message", "")}')

    # 同步模式：image URL 直接在 output 里
    image_url = None
    choices = (data.get('output') or {}).get('choices') or []
    if choices:
        msg = choices[0].get('message', {})
        content_list = msg.get('content') or []
        if content_list and isinstance(content_list, list):
            image_url = content_list[0].get('image')

    if not image_url:
        _log.error(f'[图片#{index}] 未返回图片URL: {json.dumps(data, ensure_ascii=False)[:300]}')
        raise Exception('通义万象未返回图片URL')

    _log.info(f'[图片#{index}] 生成成功')
    return image_url


async def poll_image_task(task_id, max_attempts=60):
    """保留兼容，实际不再使用异步模式。"""
    raise NotImplementedError('已切换为同步模式，不需要轮询')


async def download_image(url, file_path):
    _log.debug(f'[下载] {Path(file_path).name}')
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.get(url)

    if response.status_code != 200:
        _log.error(f'[下载] HTTP {response.status_code}')
        raise Exception(f'下载图片失败 [{response.status_code}]')

    file_path = Path(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(response.content)
    _log.info(f'[下载] 完成 {Path(file_path).name} ({len(response.content)}B)')

    return str(file_path)


async def generate_image(prompt, index, output_dir, use_reference=True):
    """同步模式：直接获取图片 URL 然后下载"""
    image_url = await create_image_task(prompt, index, use_reference=use_reference)
    file_name = f'frame_{str(index).zfill(3)}.png'
    file_path = str(Path(output_dir) / file_name)
    await download_image(image_url, file_path)
    return {'filePath': file_path, 'fileName': file_name}


async def generate_all_images(prompts, output_dir, on_progress=None, use_reference=True):
    results = []
    total = len(prompts)

    for i in range(total):
        if on_progress:
            on_progress({
                'stage': 'image',
                'current': i + 1,
                'total': total,
                'message': f'提交第 {i + 1}/{total} 张图片任务...',
                'taskId': '',
                'fileName': '',
            })

        retries = 0
        succeeded = False
        while retries < 3 and not succeeded:
            try:
                result = await generate_image(prompts[i], i + 1, output_dir, use_reference=use_reference)
                results.append(result)
                succeeded = True

                if on_progress:
                    on_progress({
                        'stage': 'image',
                        'current': i + 1,
                        'total': total,
                        'message': f'第 {i + 1}/{total} 张完成: {result["fileName"]}',
                        'fileName': result['fileName'],
                    })
            except Exception as e:
                retries += 1
                if retries >= 3:
                    if on_progress:
                        on_progress({
                            'stage': 'image',
                            'current': i + 1,
                            'total': total,
                            'message': f'第 {i + 1} 张失败(已重试3次): {e}',
                            'taskId': '',
                            'fileName': '',
                        })
                await asyncio.sleep(3)

    return results


# ── 封面图生成 ──

COVER_FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'
COVER_TITLE = '小明带你体验100种人生副本'


async def generate_cover_image(profession, output_dir, profession_context='', use_reference=True):
    """生成封面主图。

    1. 用 wan2.6-image 生成职业主题背景 + 主角色形象
    2. 用 Pillow 叠加中文标题文字
    3. 保存为 frame_000.png
    """
    _log.info(f'[封面] 开始生成: {profession}')

    # ── Step 1: 生成背景图 ──
    cover_prompt = (
        f'电影级竖屏海报，{profession}职业主题背景，'
        f'画面中心为主角人物，{profession_context}，'
        f'上方和下方各留出30%的纯色暗调留白区域用于放置文字，'
        f'纪实摄影风格，冷峻灰调，高对比度，竖屏9:16构图，'
        f'画面简洁有力，背景虚化突出主体'
    )

    try:
        image_url = await create_image_task(cover_prompt, 'cover', use_reference=use_reference)
        cover_path = str(Path(output_dir) / 'frame_000_raw.png')
        await download_image(image_url, cover_path)

        # ── Step 2: 叠加工艺文字 ──
        final_path = str(Path(output_dir) / 'frame_000.png')
        _overlay_cover_text(cover_path, final_path, profession)
        _log.success(f'[封面] 完成: frame_000.png')

        return {
            'filePath': final_path,
            'fileName': 'frame_000.png',
            'isCover': True,
        }
    except Exception as e:
        _log.error(f'[封面] 生成失败: {e}')
        # 回退：仅文字封面
        return _generate_text_only_cover(profession, output_dir)


def _overlay_cover_text(input_path, output_path, profession):
    """用 Pillow 在封面上叠加中文标题"""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.open(input_path).convert('RGBA')
    width, height = img.size

    draw = ImageDraw.Draw(img)

    # ── 加载字体 ──
    try:
        font_title = ImageFont.truetype(COVER_FONT_PATH, int(width * 0.065))
        font_subtitle = ImageFont.truetype(COVER_FONT_PATH, int(width * 0.05))
    except Exception:
        font_title = ImageFont.load_default()
        font_subtitle = ImageFont.load_default()

    # ── 上半部半透明遮罩 ──
    overlay_top = Image.new('RGBA', (width, int(height * 0.35)), (0, 0, 0, 160))
    img.paste(overlay_top, (0, 0), overlay_top)

    # ── 下半部半透明遮罩 ──
    overlay_bottom = Image.new('RGBA', (width, int(height * 0.25)), (0, 0, 0, 180))
    img.paste(overlay_bottom, (0, int(height * 0.75)), overlay_bottom)

    # ── 主标题：居中偏上 ──
    title_text = COVER_TITLE
    title_bbox = draw.textbbox((0, 0), title_text, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    title_x = (width - title_w) // 2
    title_y = int(height * 0.08)
    draw.text((title_x, title_y), title_text, fill=(255, 215, 0, 255), font=font_title)

    # ── 职业名：下半部居中 ──
    prof_text = f'本期解锁：{profession}'
    prof_bbox = draw.textbbox((0, 0), prof_text, font=font_subtitle)
    prof_w = prof_bbox[2] - prof_bbox[0]
    prof_x = (width - prof_w) // 2
    prof_y = int(height * 0.82)
    draw.text((prof_x, prof_y), prof_text, fill=(255, 255, 255, 240), font=font_subtitle)

    # ── 底部引导线 ──
    line_y = int(height * 0.78)
    line_margin = int(width * 0.15)
    draw.line([(line_margin, line_y), (width - line_margin, line_y)],
              fill=(255, 215, 0, 100), width=2)

    img.save(output_path, 'PNG')
    _log.info(f'[封面] 文字叠加完成: {output_path}')


def _generate_text_only_cover(profession, output_dir):
    """纯文字封面（API 生成失败时的回退）"""
    from PIL import Image, ImageDraw, ImageFont

    width, height = 960, 1696
    img = Image.new('RGBA', (width, height), (18, 18, 22, 255))
    draw = ImageDraw.Draw(img)

    try:
        font_title = ImageFont.truetype(COVER_FONT_PATH, 58)
        font_sub = ImageFont.truetype(COVER_FONT_PATH, 42)
    except Exception:
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    # 标题
    title_text = COVER_TITLE
    title_bbox = draw.textbbox((0, 0), title_text, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    draw.text(((width - title_w) // 2, 600), title_text,
              fill=(255, 215, 0, 255), font=font_title)

    # 职业
    prof_text = f'本期解锁：{profession}'
    prof_bbox = draw.textbbox((0, 0), prof_text, font=font_sub)
    prof_w = prof_bbox[2] - prof_bbox[0]
    draw.text(((width - prof_w) // 2, 750), prof_text,
              fill=(200, 200, 200, 255), font=font_sub)

    # 装饰线
    draw.line([(200, 720), (760, 720)], fill=(255, 215, 0, 120), width=2)

    file_path = str(Path(output_dir) / 'frame_000.png')
    img.save(file_path, 'PNG')
    _log.warn(f'[封面] 使用纯文字回退封面: {file_path}')
    return {
        'taskId': 'cover_fallback',
        'filePath': file_path,
        'fileName': 'frame_000.png',
        'isCover': True,
    }
