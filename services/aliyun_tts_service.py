import asyncio
import json
import time
import uuid
from pathlib import Path
import websockets
from .config import TTS_WS_URL, TTS_MODEL, TTS_VOICE, ALIYUN_DASHSCOPE_API_KEY
from .logger import get_logger

_log = get_logger(__name__)

# ── 协议常量 ──
MAX_TEXT_PER_CHUNK = 500  # 单次 continue-task 最大字符数
MAX_TOTAL_CHARS = 20000    # 单次合成任务最大总字符数


def _generate_task_id():
    return str(uuid.uuid4())


def _split_text(text, max_chars=MAX_TEXT_PER_CHUNK):
    """将长文本按句号/换行/逗号切分，每段不超过 max_chars 字"""
    if len(text) <= max_chars:
        return [text]

    chunks = []
    current = ''
    for ch in text:
        current += ch
        if len(current) >= max_chars and ch in '。！？\n，,；;':
            chunks.append(current)
            current = ''
    if current:
        chunks.append(current)

    # 合并过短的chunk
    merged = []
    buffer = ''
    for c in chunks:
        if len(buffer) + len(c) <= max_chars:
            buffer += c
        else:
            if buffer:
                merged.append(buffer)
            buffer = c
    if buffer:
        merged.append(buffer)

    return merged if merged else [text]


async def synthesize_speech(text, output_dir, output_name, timeout=90, voice=None, speed=None, volume=None):
    """通过 CosyVoice WebSocket 协议合成语音。

    协议流程：
    1. WebSocket 连接 (Authorization: Bearer xxx)
    2. 发送 run-task
    3. 等待 task-started
    4. 循环发送 continue-task (分块)
    5. 发送 finish-task
    6. 接收音频流 → 合并写入文件
    7. 等待 task-finished
    """
    task_id = _generate_task_id()
    audio_chunks = []
    text_len = len(text)
    _log.info(f'[TTS] 开始合成 text_len={text_len} task_id={task_id[:8]}...')
    start_time = time.time()

    # ── 应用风格覆盖 ──
    tts_voice = voice or TTS_VOICE
    tts_speed = speed if speed is not None else 1.0
    tts_volume = volume if volume is not None else 50

    # ── 文本分块 ──
    text_chunks = _split_text(text)
    _log.info(f'[TTS] 文本分 {len(text_chunks)} 段 (模型={TTS_MODEL} 音色={tts_voice} '
              f'语速={tts_speed} 音量={tts_volume})')

    # ── 连接（仅 Header 认证，不传 URL query）──
    api_key_masked = ALIYUN_DASHSCOPE_API_KEY[:8] + '***' + ALIYUN_DASHSCOPE_API_KEY[-4:] if len(
        ALIYUN_DASHSCOPE_API_KEY) > 12 else '***'
    extra_headers = {'Authorization': f'Bearer {ALIYUN_DASHSCOPE_API_KEY}'}
    _log.info(f'[TTS] 连接: {TTS_WS_URL}  Auth=Bearer {api_key_masked}')

    try:
        connect_start = time.time()
        async with websockets.connect(
            TTS_WS_URL,
            extra_headers=extra_headers,
            close_timeout=timeout,
            open_timeout=20,
            ping_interval=30,
            ping_timeout=15,
        ) as ws:
            connect_elapsed = round(time.time() - connect_start, 1)
            _log.success(f'[TTS] WebSocket 已连接 ({connect_elapsed}s)')

            # ── Step 1: run-task ──
            run_task = {
                'header': {
                    'action': 'run-task',
                    'task_id': task_id,
                    'streaming': 'duplex',
                },
                'payload': {
                    'task_group': 'audio',
                    'task': 'tts',
                    'function': 'SpeechSynthesizer',
                    'model': TTS_MODEL,
                    'input': {},
                    'parameters': {
                        'voice': tts_voice,
                        'format': 'mp3',
                        'sample_rate': 24000,
                        'volume': tts_volume,
                        'rate': tts_speed,
                        'text_type': 'PlainText',
                    },
                },
            }
            await ws.send(json.dumps(run_task, ensure_ascii=False))
            _log.debug(f'[TTS] run-task 已发送')

            # ── Step 2: 等待 task-started ──
            started = False
            async for msg in ws:
                if isinstance(msg, bytes):
                    audio_chunks.append(msg)
                    continue
                try:
                    data = json.loads(msg)
                except json.JSONDecodeError:
                    continue

                event = (data.get('header') or {}).get('event', '')
                if event == 'task-started':
                    _log.debug(f'[TTS] task-started 已收到')
                    started = True
                    break
                elif event == 'task-failed':
                    status_text = (data.get('header') or {}).get('status_text', '未知错误')
                    _log.error(f'[TTS] run-task 失败: {status_text}')
                    raise Exception(f'TTS run-task 失败: {status_text}')

            if not started:
                raise Exception('TTS 未收到 task-started 事件')

            # ── Step 3: continue-task 逐段发送 ──
            for i, chunk in enumerate(text_chunks):
                continue_task = {
                    'header': {
                        'action': 'continue-task',
                        'task_id': task_id,
                        'streaming': 'duplex',
                    },
                    'payload': {
                        'input': {
                            'text': chunk,
                        },
                    },
                }
                await ws.send(json.dumps(continue_task, ensure_ascii=False))
                _log.debug(f'[TTS] continue-task #{i+1}/{len(text_chunks)}: {len(chunk)}字')

            # ── Step 4: finish-task ──
            finish_task = {
                'header': {
                    'action': 'finish-task',
                    'task_id': task_id,
                    'streaming': 'duplex',
                },
                'payload': {
                    'input': {},
                },
            }
            await ws.send(json.dumps(finish_task, ensure_ascii=False))
            _log.debug(f'[TTS] finish-task 已发送')

            # ── Step 5: 接收音频和事件 ──
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=timeout)
                if isinstance(msg, bytes):
                    audio_chunks.append(msg)
                else:
                    try:
                        data = json.loads(msg)
                    except json.JSONDecodeError:
                        continue
                    event = (data.get('header') or {}).get('event', '')
                    if event == 'task-finished':
                        _log.debug(f'[TTS] task-finished 收到')
                        break
                    elif event == 'task-failed':
                        status_text = (data.get('header') or {}).get('status_text', '未知错误')
                        _log.error(f'[TTS] 合成失败: {status_text}')
                        raise Exception(f'TTS 合成失败: {status_text}')
                    elif event == 'result-generated':
                        _log.debug(f'[TTS] result-generated')

            # ── Step 6: 保存音频 ──
            output_path = Path(output_dir) / output_name
            output_path.parent.mkdir(parents=True, exist_ok=True)
            combined = b''.join(audio_chunks)
            output_path.write_bytes(combined)
            elapsed = round(time.time() - start_time, 1)
            _log.success(f'[TTS] 合成完成 ({elapsed}s) → {output_name} ({len(combined)/1024:.1f}KB)')
            return {
                'filePath': str(output_path),
                'fileName': output_name,
                'size': len(combined),
            }

    except websockets.exceptions.InvalidStatus as e:
        _log.error(f'[TTS] WebSocket 握手被拒: HTTP {e.response.status_code}')
        _log.error(f'[TTS] 响应头: {dict(e.response.headers)}')
        _log.error(f'[TTS] 排查建议: '
                   f'1) API Key 是否为 DashScope 百炼平台的有效 Key '
                   f'2) 余额是否充足 '
                   f'3) 是否开通了 CosyVoice 服务')
        raise Exception(f'TTS 认证失败 (HTTP {e.response.status_code}): '
                        f'请检查 API Key 是否有效、DashScope 余额是否充足、'
                        f'是否开通了 CosyVoice 语音合成服务')
    except asyncio.TimeoutError:
        if audio_chunks:
            output_path = Path(output_dir) / output_name
            output_path.parent.mkdir(parents=True, exist_ok=True)
            combined = b''.join(audio_chunks)
            output_path.write_bytes(combined)
            _log.warn(f'[TTS] 超时但已收到部分音频 ({len(combined)/1024:.1f}KB)')
            return {
                'filePath': str(output_path),
                'fileName': output_name,
                'size': len(combined),
            }
        raise Exception('TTS 语音合成超时，未收到任何音频数据')
    except websockets.exceptions.ConnectionClosed as e:
        if audio_chunks:
            output_path = Path(output_dir) / output_name
            output_path.parent.mkdir(parents=True, exist_ok=True)
            combined = b''.join(audio_chunks)
            output_path.write_bytes(combined)
            _log.warn(f'[TTS] 连接提前关闭但已收到部分音频 ({len(combined)/1024:.1f}KB)')
            return {
                'filePath': str(output_path),
                'fileName': output_name,
                'size': len(combined),
            }
        raise Exception(f'TTS 连接意外关闭: {e}')


async def synthesize_full_script(segments, output_dir, on_progress=None, voice=None, speed=None, volume=None):
    """合成完整脚本文案为单个 MP3（兼容旧接口）。

    将所有 segment 文本拼接后一次性合成。
    """
    full_text = ''.join(s['text'] for s in segments)
    audio_file_name = 'narration.mp3'

    if on_progress:
        on_progress({
            'stage': 'tts',
            'message': f'正在合成配音 ({len(full_text)}字)...',
        })

    result = await synthesize_speech(
        full_text, output_dir, audio_file_name,
        timeout=max(120, len(full_text) // 20),
        voice=voice, speed=speed, volume=volume,
    )
    return result


async def synthesize_image_groups(image_groups, output_dir, on_progress=None, voice=None):
    """逐组配音：每个画面组合成一段独立音频，返回时长用于精确视频对齐。

    这是解决"语音+文案+画面"统一的方案：
    - 每个 image_group 包含该画面覆盖的文案 + TTS 参数（情绪/语速/语调）
    - 逐组合成后，用 ffprobe 提取精确时长
    - 视频合成时每个画面显示对应的精确时长

    返回:
      result: {
        'mergedAudioPath': 'narration.mp3',      # 拼接后的完整音频
        'totalDuration': 123.45,                  # 总时长(秒)
        'groupAudios': [
          { 'fileName': 'grp_001.mp3', 'duration': 15.3, 'ttsSettings': {...} },
          ...
        ]
      }
    """
    import subprocess
    group_count = len(image_groups)
    _log.info(f'[TTS] 逐组配音开始: {group_count} 个画面组')

    audio_dir = Path(output_dir) / 'group_audio'
    audio_dir.mkdir(parents=True, exist_ok=True)

    group_audios = []

    for i, group in enumerate(image_groups):
        text = group.get('combinedText', '')
        tts = group.get('ttsSettings', {})
        g_voice = voice or TTS_VOICE
        g_speed = tts.get('speed', 1.0)
        g_volume = tts.get('volume', 50)
        instruction = tts.get('instruction', '')
        emotion = group.get('dominantEmotion', '')
        char_count = len(text)

        if on_progress:
            on_progress({
                'stage': 'tts',
                'message': f'配音组 {i+1}/{group_count}: {char_count}字 [{emotion}] 语速={g_speed}',
            })

        file_name = f'grp_{str(i+1).zfill(3)}.mp3'
        _log.info(f'[TTS] 组{i+1}/{group_count}: {char_count}字 [{emotion}] '
                  f'语速={g_speed} 语调={tts.get("tone","")} instruction={instruction[:30] if instruction else "-"}')

        try:
            result = await synthesize_speech(
                text, str(audio_dir), file_name,
                timeout=max(60, char_count // 10),
                voice=g_voice, speed=g_speed, volume=g_volume,
            )

            # ── 提取精确时长 ──
            duration = 0.0
            try:
                proc = subprocess.run(
                    ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                     '-of', 'default=noprint_wrappers=1:nokey=1', result['filePath']],
                    capture_output=True, text=True, check=True,
                )
                duration = float(proc.stdout.strip())
            except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
                duration = char_count / 6.0  # 估算 fallback

            group_audios.append({
                'fileName': file_name,
                'filePath': result['filePath'],
                'duration': round(duration, 2),
                'ttsSettings': tts,
                'dominantEmotion': emotion,
                'charCount': char_count,
            })

            _log.info(f'[TTS] 组{i+1}: {file_name} duration={duration:.1f}s')

        except Exception as e:
            _log.error(f'[TTS] 组{i+1} 合成失败: {e}')
            # 填入占位时长
            group_audios.append({
                'fileName': f'grp_{str(i+1).zfill(3)}.mp3',
                'filePath': '',
                'duration': round(char_count / 6.0, 2),
                'ttsSettings': tts,
                'dominantEmotion': emotion,
                'charCount': char_count,
                'error': str(e),
            })

    # ── 拼接所有音频为完整 narration.mp3 ──
    total_duration = sum(g['duration'] for g in group_audios)
    merged_path = str(Path(output_dir) / 'narration.mp3')

    valid_audios = [g for g in group_audios if g.get('filePath')]
    if len(valid_audios) > 1:
        concat_list = audio_dir / 'concat.txt'
        concat_lines = [f"file '{Path(a['filePath']).resolve().as_posix()}'" for a in valid_audios]
        concat_list.write_text('\n'.join(concat_lines), encoding='utf-8')
        try:
            subprocess.run(
                ['ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', str(concat_list),
                 '-c', 'copy', merged_path],
                capture_output=True, check=True,
            )
            _log.success(f'[TTS] 音频拼接完成: narration.mp3 ({total_duration:.1f}s)')
        except subprocess.CalledProcessError as e:
            _log.error(f'[TTS] 音频拼接失败: {e.stderr.decode()[:200] if e.stderr else e}')
            # 回退：重命名为第一个音频
            if valid_audios:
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
    'synthesize_full_script',
    'synthesize_image_groups',
]
