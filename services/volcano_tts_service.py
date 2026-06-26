"""火山引擎 TTS 服务 — 豆包语音合成大模型 2.0 (HTTP Chunked 单向流式)

优势：
- HTTP POST + stream=True，无需 WebSocket 握手
- X-Api-Key 简单鉴权，不搞 Bearer 签名
- 内建 emotion 参数 (happy/sad/angry/surprised/fear/depressed 等)
- 返回 base64 音频块，拼接后直接写 mp3
"""

import json
import base64
import time
import uuid
import subprocess
from pathlib import Path
import requests

from .logger import get_logger

_log = get_logger('volcano_tts')

# ── 配置 ──
from .config import (
    VOLCANO_API_KEY,
    VOLCANO_TTS_URL,
    VOLCANO_RESOURCE_ID,
    VOLCANO_VOICE,
)

# ── 情绪映射：LLM 情绪 → 火山引擎 emotion ──
EMOTION_MAP = {
    '好奇': 'surprised',
    '震惊': 'surprised',
    '代入': 'neutral',
    '心酸': 'sad',
    '压抑': 'depressed',
    '共鸣': 'comfort',
    '揭秘': 'excited',
    '冲击': 'surprised',
    '思考': 'neutral',
    '温暖': 'happy',
    '留白': 'coldness',
    '绝望': 'fear',
    '恐惧': 'fear',
    '兴奋': 'excited',
    '期待': 'excited',
    '认命': 'neutral',
    '麻木': 'coldness',
    '愤怒': 'angry',
    '中性': 'neutral',
    '悲伤': 'sad',
    '激动': 'excited',
}

# ── 语速/音量范围转换：LLM(0.5~2.0) → 火山(-50~100) ──
def _convert_speed(llm_speed: float) -> int:
    """LLM 语速 0.5-2.0 倍 → 火山 -50 到 100"""
    if llm_speed >= 1.0:
        return int((llm_speed - 1.0) * 100)
    else:
        return int((llm_speed - 1.0) * 100)

def _convert_volume(llm_volume: float) -> int:
    """LLM 音量 0-100 → 火山 -50 到 100"""
    return int((llm_volume / 100 * 150) - 50)


async def synthesize_speech(
    text: str,
    output_dir: str,
    output_name: str,
    voice: str = None,
    speed: float = 1.0,
    volume: float = 50,
    emotion: str = None,
    emotion_scale: int = 4,
    timeout: int = 90,
) -> dict:
    """通过火山引擎 HTTP Chunked 单向流式接口合成语音。

    返回: {'filePath': str, 'fileName': str, 'size': int, 'duration': float}
    """
    import asyncio

    text_len = len(text)
    _log.info(f'[火山TTS] 开始合成 text_len={text_len}')

    speaker = voice or VOLCANO_VOICE
    speech_rate = _convert_speed(speed)
    loudness_rate = _convert_volume(volume)
    volcano_emotion = EMOTION_MAP.get(emotion) if emotion else None

    headers = {
        'X-Api-Key': VOLCANO_API_KEY,
        'X-Api-Resource-Id': VOLCANO_RESOURCE_ID,
        'X-Api-Request-Id': str(uuid.uuid4()),
        'Content-Type': 'application/json',
        'Accept-Encoding': 'identity',
    }

    payload = {
        'req_params': {
            'text': text,
            'speaker': speaker,
            'audio_params': {
                'format': 'mp3',
                'sample_rate': 24000,
                'speech_rate': speech_rate,
                'loudness_rate': loudness_rate,
            },
        },
    }

    # 暂不传 emotion（seed-tts-2.0 + 该音色可能不支持 emotion 参数导致 55000000）
    _log.info(f'[火山TTS] 语速={speech_rate} 音量={loudness_rate}')

    start_time = time.time()

    try:
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            lambda: requests.post(
                VOLCANO_TTS_URL,
                headers=headers,
                json=payload,
                stream=True,
                timeout=(20, timeout),
            )
        )

        if response.status_code != 200:
            error_body = response.text[:500] if response.text else '(empty)'
            _log.error(f'[火山TTS] HTTP {response.status_code}: {error_body}')
            raise Exception(f'火山TTS HTTP {response.status_code}: {error_body[:200]}')

        # ── 解析 chunked 响应，收集 base64 音频块 ──
        audio_chunks = []
        for line in response.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue

            code = data.get('code', -1)

            # code=20000000 是成功结束标记，不是错误
            if code == 20000000:
                break

            # code=0 是正常数据行，其他非零为错误
            if code != 0:
                msg = data.get('message', '未知错误')
                _log.error(f'[火山TTS] 返回错误: code={code} msg={msg}')
                raise Exception(f'火山TTS 错误: {msg}')

            # 收集音频数据 (base64 在 data 字段)
            audio_b64 = data.get('data', '')
            if audio_b64:
                try:
                    audio_chunks.append(base64.b64decode(audio_b64))
                except Exception:
                    pass

        if not audio_chunks:
            raise Exception('火山TTS 未返回任何音频数据')

        # ── 拼接并写入文件 ──
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        file_path = str(output_path / output_name)

        audio_bytes = b''.join(audio_chunks)
        with open(file_path, 'wb') as f:
            f.write(audio_bytes)

        elapsed = round(time.time() - start_time, 1)
        size = len(audio_bytes)

        # ── ffprobe 提取精确时长 ──
        duration = 0.0
        try:
            proc = await loop.run_in_executor(
                None,
                lambda: subprocess.run(
                    ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                     '-of', 'default=noprint_wrappers=1:nokey=1', file_path],
                    capture_output=True, text=True, check=True,
                )
            )
            duration = float(proc.stdout.strip())
        except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
            duration = text_len / 5.0  # 估算 fallback

        _log.success(f'[火山TTS] 合成完成: {output_name} {size}B {duration:.1f}s ({elapsed}s)')
        return {
            'filePath': file_path,
            'fileName': output_name,
            'size': size,
            'duration': round(duration, 2),
        }

    except Exception as e:
        _log.error(f'[火山TTS] 合成失败: {e}')
        raise


async def synthesize_image_groups(
    image_groups: list,
    output_dir: str,
    on_progress=None,
    voice: str = None,
) -> dict:
    """逐组配音。每个画面组合成一段独立音频，返回时长用于精确视频对齐。

    这是解决"语音+文案+画面"统一的方案。

    返回:
      {
        'filePath': 'narration.mp3',
        'totalDuration': 123.45,
        'groupAudios': [
          {'fileName': 'grp_001.mp3', 'duration': 15.3, 'ttsSettings': {...}, ...},
          ...
        ]
      }
    """
    group_count = len(image_groups)
    _log.info(f'[火山TTS] 逐组配音开始: {group_count} 个画面组')

    audio_dir = Path(output_dir) / 'group_audio'
    audio_dir.mkdir(parents=True, exist_ok=True)

    group_audios = []

    for i, group in enumerate(image_groups):
        text = group.get('combinedText', '')
        tts = group.get('ttsSettings', {})
        g_voice = voice or VOLCANO_VOICE
        g_speed = tts.get('speed', 1.0)
        g_volume = tts.get('volume', 50)
        emotion = group.get('dominantEmotion', '')
        char_count = len(text)

        # 情绪强度：高潮情绪偏强，留白偏弱
        emotion_scale = 4
        if emotion in ('震惊', '冲击', '兴奋', '绝望', '恐惧'):
            emotion_scale = 5
        elif emotion in ('温暖', '共鸣'):
            emotion_scale = 3
        elif emotion in ('留白', '麻木'):
            emotion_scale = 2

        if on_progress:
            on_progress({
                'stage': 'tts',
                'message': f'配音组 {i+1}/{group_count}: {char_count}字 [{emotion}] 语速={g_speed}',
            })

        file_name = f'grp_{str(i+1).zfill(3)}.mp3'
        _log.info(f'[火山TTS] 组{i+1}/{group_count}: {char_count}字 [{emotion}] '
                  f'语速={g_speed} 情绪强度={emotion_scale}')

        try:
            result = await synthesize_speech(
                text, str(audio_dir), file_name,
                voice=g_voice, speed=g_speed, volume=g_volume,
                emotion=emotion, emotion_scale=emotion_scale,
                timeout=max(60, char_count // 5),
            )

            group_audios.append({
                'fileName': file_name,
                'filePath': result['filePath'],
                'duration': result['duration'],
                'ttsSettings': tts,
                'dominantEmotion': emotion,
                'charCount': char_count,
                'combinedText': text,
            })

            _log.info(f'[火山TTS] 组{i+1}: {file_name} duration={result["duration"]:.1f}s')

        except Exception as e:
            _log.error(f'[火山TTS] 组{i+1} 合成失败: {e}')
            group_audios.append({
                'fileName': file_name,
                'filePath': '',
                'duration': round(char_count / 5.0, 2),
                'ttsSettings': tts,
                'dominantEmotion': emotion,
                'charCount': char_count,
                'combinedText': text,
                'error': str(e),
            })

    # ── 拼接所有音频 ──
    total_duration = sum(g['duration'] for g in group_audios)
    merged_path = str(Path(output_dir) / 'narration.mp3')

    valid_audios = [g for g in group_audios if g.get('filePath')]
    if len(valid_audios) == 0:
        _log.error(f'[火山TTS] 全部 {group_count} 组配音失败，无有效音频')
        return {
            'filePath': None,
            'fileName': None,
            'totalDuration': 0,
            'groupAudios': group_audios,
            'groupCount': group_count,
        }
    if len(valid_audios) > 1:
        concat_list = audio_dir / 'concat.txt'
        concat_lines = [
            f"file '{Path(a['filePath']).resolve().as_posix()}'"
            for a in valid_audios
        ]
        concat_list.write_text('\n'.join(concat_lines), encoding='utf-8')
        try:
            subprocess.run(
                ['ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', str(concat_list),
                 '-c', 'copy', merged_path],
                capture_output=True, check=True,
            )
            _log.success(f'[火山TTS] 音频拼接完成: narration.mp3 ({total_duration:.1f}s)')
        except subprocess.CalledProcessError as e:
            _log.error(f'[火山TTS] 音频拼接失败: {e.stderr.decode()[:200] if e.stderr else e}')
            import shutil
            shutil.copy(valid_audios[0]['filePath'], merged_path)
    elif len(valid_audios) == 1:
        import shutil
        shutil.copy(valid_audios[0]['filePath'], merged_path)

    if on_progress:
        on_progress({
            'stage': 'tts',
            'message': f'配音完成: {group_count}组 {total_duration:.1f}秒',
        })

    return {
        'filePath': merged_path,
        'fileName': 'narration.mp3',
        'totalDuration': round(total_duration, 2),
        'groupAudios': group_audios,
        'groupCount': group_count,
    }


__all__ = [
    'synthesize_speech',
    'synthesize_image_groups',
]
