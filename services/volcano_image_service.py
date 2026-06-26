"""
火山引擎图片生成服务 — 基于 doubao-seedream 模型
API: POST https://ark.cn-beijing.volces.com/api/v3/images/generations
文档: https://www.volcengine.com/docs/82379/1541523?lang=zh
"""
import asyncio
import base64
import httpx
from pathlib import Path
from .config import (
    VOLCANO_IMAGE_API_KEY, VOLCANO_IMAGE_BASE_URL,
    VOLCANO_IMAGE_MODEL, VOLCANO_IMAGE_SIZE, REFERENCE_IMAGE_PATH,
)
from .logger import get_logger

_log = get_logger(__name__)

# ── 封面常量 ──
COVER_FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'
COVER_TITLE = '小明带你体验100种人生副本'

# ── 缓存参考图 base64 ──
_reference_image_b64 = None
_reference_image_mime = None


def _get_reference_image() -> tuple:
    global _reference_image_b64, _reference_image_mime
    if _reference_image_b64 is not None:
        return _reference_image_b64, _reference_image_mime

    ref_path = Path(REFERENCE_IMAGE_PATH)
    if not ref_path.exists():
        _log.warn(f'[火山图片] 参考图不存在: {REFERENCE_IMAGE_PATH}，不启用角色一致性')
        return None, None

    suffix = ref_path.suffix.lower()
    mime_map = {'.jpg': 'jpeg', '.jpeg': 'jpeg', '.png': 'png', '.webp': 'webp', '.bmp': 'bmp'}
    mime = mime_map.get(suffix, 'jpeg')

    data = ref_path.read_bytes()
    b64 = base64.b64encode(data).decode('ascii')
    _reference_image_b64 = b64
    _reference_image_mime = mime
    _log.info(f'[火山图片] 参考图已加载: {ref_path.name} ({len(data)}B, mime={mime})')
    return b64, mime


async def create_image_task(prompt, index, use_reference=True):
    """调用火山引擎图片生成 API，直接返回图片 URL。

    seedream 模型天然同步返回，无需 task/轮询。
    """
    body = {
        'model': VOLCANO_IMAGE_MODEL,
        'prompt': prompt,
        'size': VOLCANO_IMAGE_SIZE,
        'watermark': False,
        'response_format': 'url',
    }

    if use_reference:
        ref_b64, ref_mime = _get_reference_image()
        if ref_b64:
            body['image'] = f'data:image/{ref_mime};base64,{ref_b64}'
            _log.debug(f'[火山图片#{index}] 附带参考图 ({ref_mime})')

    async with httpx.AsyncClient(timeout=180.0) as client:
        response = await client.post(
            f'{VOLCANO_IMAGE_BASE_URL}/api/v3/images/generations',
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {VOLCANO_IMAGE_API_KEY}',
            },
            json=body,
        )

    if response.status_code != 200:
        err_text = response.text[:300]
        _log.error(f'[火山图片#{index}] HTTP {response.status_code}: {err_text}')
        raise Exception(f'火山引擎图片 API 错误 [{response.status_code}]: {err_text}')

    data = response.json()
    if data.get('error'):
        err = data['error']
        _log.error(f'[火山图片#{index}] API 错误: {err.get("code")} {err.get("message","")}')
        raise Exception(f'火山引擎图片错误: {err.get("code")} - {err.get("message","")}')

    images = data.get('data') or []
    if not images or not images[0].get('url'):
        _log.error(f'[火山图片#{index}] 未返回图片URL: {json_str(data)[:300]}')
        raise Exception('火山引擎未返回图片URL')

    image_url = images[0]['url']
    _log.info(f'[火山图片#{index}] 生成成功')
    return image_url


async def poll_image_task(task_id, max_attempts=60):
    """保留兼容。火山引擎为同步模式，不需要轮询。"""
    raise NotImplementedError('火山引擎为同步模式，不需要轮询')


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
                'message': f'提交第 {i + 1}/{total} 张图片...',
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
                            'message': f'第 {i + 1}/{total} 张失败',
                            'fileName': 'FAILED',
                            'error': str(e),
                        })
                    _log.error(f'[火山图片#{i+1}] 3次重试均失败: {e}')
                else:
                    wait_sec = retries * 2
                    _log.warn(f'[火山图片#{i+1}] 第{retries}次重试，等待{wait_sec}s')
                    await asyncio.sleep(wait_sec)

    _log.info(f'[火山图片] 完成: {len(results)}/{total} 张成功')
    return results


async def generate_cover_image(profession, output_dir, profession_context='', use_reference=True):
    """生成封面主图：火山引擎出图 + Pillow 叠文字"""
    _log.info(f'[封面] 开始生成: {profession}')

    cover_prompt = (
        f'电影级竖屏动画海报，{profession}职业主题背景，'
        f'画面中心为主角卡通角色（参考图形象），{profession_context}，'
        f'日系动画电影风格，吉卜力/新海诚质感，细腻手绘笔触，'
        f'电影级光影，高饱和度色彩，竖屏9:16构图，'
        f'画面简洁有力，背景虚化突出主体'
    )

    try:
        image_url = await create_image_task(cover_prompt, 'cover', use_reference=use_reference)
        cover_path = str(Path(output_dir) / 'frame_000_raw.png')
        await download_image(image_url, cover_path)

        final_path = str(Path(output_dir) / 'frame_000.png')
        _overlay_cover_text(cover_path, final_path, profession)
        _log.success(f'[封面] 完成: frame_000.png')

        return {
            'filePath': final_path,
            'fileName': 'frame_000.png',
        }
    except Exception as e:
        _log.warn(f'[封面] 生成失败，回退纯文字封面: {e}')
        final_path = str(Path(output_dir) / 'frame_000.png')
        _generate_text_only_cover(profession, output_dir)
        return {
            'filePath': final_path,
            'fileName': 'frame_000.png',
        }


def _overlay_cover_text(input_path, output_path, profession):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.open(input_path).convert('RGBA')
    width, height = img.size

    draw = ImageDraw.Draw(img)

    try:
        font_title = ImageFont.truetype(COVER_FONT_PATH, int(width * 0.065))
        font_subtitle = ImageFont.truetype(COVER_FONT_PATH, int(width * 0.05))
    except Exception:
        font_title = ImageFont.load_default()
        font_subtitle = ImageFont.load_default()

    overlay_top = Image.new('RGBA', (width, int(height * 0.18)), (0, 0, 0, 120))
    img.paste(overlay_top, (0, 0), overlay_top)

    overlay_bottom = Image.new('RGBA', (width, int(height * 0.15)), (0, 0, 0, 140))
    img.paste(overlay_bottom, (0, int(height * 0.85)), overlay_bottom)

    title_text = COVER_TITLE
    title_bbox = draw.textbbox((0, 0), title_text, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    title_x = (width - title_w) // 2
    title_y = int(height * 0.08)
    draw.text((title_x, title_y), title_text, fill=(255, 215, 0, 255), font=font_title)

    prof_text = f'本期解锁：{profession}'
    prof_bbox = draw.textbbox((0, 0), prof_text, font=font_subtitle)
    prof_w = prof_bbox[2] - prof_bbox[0]
    prof_x = (width - prof_w) // 2
    prof_y = int(height * 0.82)
    draw.text((prof_x, prof_y), prof_text, fill=(255, 255, 255, 240), font=font_subtitle)

    line_y = int(height * 0.78)
    line_margin = int(width * 0.15)
    draw.line([(line_margin, line_y), (width - line_margin, line_y)],
              fill=(255, 215, 0, 100), width=2)

    img.save(output_path, 'PNG')
    _log.info(f'[封面] 文字叠加完成: {output_path}')


def _generate_text_only_cover(profession, output_dir):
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

    title_text = COVER_TITLE
    title_bbox = draw.textbbox((0, 0), title_text, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    title_x = (width - title_w) // 2
    title_y = 200
    draw.text((title_x, title_y), title_text, fill=(255, 215, 0, 255), font=font_title)

    prof_text = f'本期解锁：{profession}'
    prof_bbox = draw.textbbox((0, 0), prof_text, font=font_sub)
    prof_w = prof_bbox[2] - prof_bbox[0]
    prof_x = (width - prof_w) // 2
    prof_y = 450
    draw.text((prof_x, prof_y), prof_text, fill=(180, 180, 180, 255), font=font_sub)

    output_path = str(Path(output_dir) / 'frame_000.png')
    img.save(output_path, 'PNG')
    _log.info(f'[封面] 纯文字封面已生成: {output_path}')


def json_str(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)
