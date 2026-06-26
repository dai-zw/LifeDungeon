import subprocess
import base64
import re
import json
import time
import httpx
import uuid
import asyncio
from pathlib import Path
from typing import Callable, Optional

from .config import ALIYUN_DASHSCOPE_API_KEY, ALIYUN_DASHSCOPE_BASE_URL
from .logger import get_logger

_log = get_logger(__name__)


def check_ffmpeg() -> bool:
    try:
        subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def get_video_duration(file_path: str) -> float:
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
             '-of', 'default=noprint_wrappers=1:nokey=1', file_path],
            capture_output=True, text=True, check=True
        )
        return float(result.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
        return 60.0


def extract_audio(video_path: str, output_dir: str) -> Optional[str]:
    audio_path = str(Path(output_dir) / 'extracted_audio.pcm')
    try:
        subprocess.run(
            ['ffmpeg', '-y', '-i', video_path, '-vn', '-acodec', 'pcm_s16le',
             '-ar', '16000', '-ac', '1', '-f', 's16le', audio_path],
            capture_output=True, check=True
        )
        audio_file = Path(audio_path)
        if audio_file.exists() and audio_file.stat().st_size > 0:
            return audio_path
        return None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def extract_key_frames(video_path: str, output_dir: str, interval_sec: int = 2) -> dict:
    frames_dir = Path(output_dir) / 'frames'
    frames_dir.mkdir(parents=True, exist_ok=True)

    try:
        subprocess.run(
            ['ffmpeg', '-y', '-i', video_path, '-vf',
             f'fps=1/{interval_sec},scale=iw*min(480/iw\\,480/ih):ih*min(480/iw\\,480/ih)',
             '-q:v', '2', str(frames_dir / 'frame_%03d.jpg')],
            capture_output=True, check=True
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass

    files = sorted(
        [str(frames_dir / f) for f in frames_dir.iterdir() if f.suffix == '.jpg']
    )

    return {'framesDir': str(frames_dir), 'files': files}


async def transcribe_with_paraformer(audio_path: str) -> Optional[str]:
    """使用 DashScope WebSocket 实时语音识别 (paraformer-realtime-v2)

    协议: WebSocket → run-task → 等task-started → 发送PCM音频 → finish-task → 收result"""
    if not audio_path or not Path(audio_path).exists():
        return None

    import websockets

    audio_bytes = Path(audio_path).read_bytes()
    audio_size_kb = len(audio_bytes) / 1024
    duration_sec = len(audio_bytes) / 32000
    _log.info(f'[ASR] 开始识别 大小={audio_size_kb:.1f}KB 时长≈{duration_sec:.0f}s')
    start_time = time.time()

    task_id = str(uuid.uuid4())
    ws_url = f'wss://dashscope.aliyuncs.com/api-ws/v1/inference?api_key={ALIYUN_DASHSCOPE_API_KEY}'

    try:
        async with websockets.connect(ws_url,
                                       extra_headers={'Authorization': f'Bearer {ALIYUN_DASHSCOPE_API_KEY}'},
                                       open_timeout=15, close_timeout=120,
                                       ping_interval=30, ping_timeout=30) as ws:

            # 步骤1: 发送 run-task
            run_task = {
                'header': {
                    'action': 'run-task',
                    'task_id': task_id,
                    'streaming': 'duplex',
                },
                'payload': {
                    'task_group': 'audio',
                    'task': 'asr',
                    'function': 'recognition',
                    'model': 'paraformer-realtime-v2',
                    'parameters': {
                        'format': 'pcm',
                        'sample_rate': 16000,
                        'language_hints': ['zh'],
                    },
                    'input': {},
                },
            }
            await ws.send(json.dumps(run_task))
            _log.debug('[ASR] run-task 已发送')

            # 步骤2: 等待 task-started
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=10)
            except asyncio.TimeoutError:
                _log.error('[ASR] 等待 task-started 超时')
                return None

            if isinstance(raw, bytes):
                _log.error('[ASR] 收到意外二进制消息')
                return None

            data = json.loads(raw)
            event = data.get('header', {}).get('event', '')
            if event == 'task-failed':
                err = data.get('header', {}).get('status_text', '未知错误')
                _log.error(f'[ASR] run-task 失败: {err}')
                return None
            if event != 'task-started':
                _log.error(f'[ASR] 期望 task-started 但收到: {event}')
                return None
            _log.debug('[ASR] task-started 已收到')

            # 步骤3: 批量发送 PCM 音频（文件模式，全速发送）
            chunk_size = 64000  # ~2s worth of audio
            total_chunks = (len(audio_bytes) + chunk_size - 1) // chunk_size
            for i in range(0, len(audio_bytes), chunk_size):
                chunk = audio_bytes[i:i + chunk_size]
                await ws.send(chunk)
                # 每 50 个块暂停 1ms 让事件循环处理 keepalive
                if (i // chunk_size) % 50 == 0:
                    await asyncio.sleep(0.001)
                if total_chunks > 100 and (i // chunk_size) % 100 == 0:
                    pct = min(100, (i // chunk_size) * 100 // total_chunks)
                    _log.debug(f'[ASR] 发送进度 {pct}%')

            _log.debug(f'[ASR] 音频已全部发送 ({len(audio_bytes)} bytes)')

            # 步骤4: 发送 finish-task
            finish_task = {
                'header': {
                    'action': 'finish-task',
                    'task_id': task_id,
                    'streaming': 'duplex',
                },
                'payload': {'input': {}},
            }
            await ws.send(json.dumps(finish_task))
            _log.debug('[ASR] finish-task 已发送')

            # 步骤5: 接收结果
            all_sentences = []
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=120)
                except asyncio.TimeoutError:
                    _log.warning('[ASR] 等待识别结果超时')
                    break

                if isinstance(raw, bytes):
                    continue

                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                event_type = data.get('header', {}).get('event', '')
                payload = data.get('payload', {})

                if event_type == 'task-failed':
                    err = data.get('header', {}).get('status_text', '未知错误')
                    _log.error(f'[ASR] 任务失败: {err}')
                    return None

                if event_type == 'result-generated':
                    sentence = (payload.get('output', {}).get('sentence', {}) or {})
                    text = sentence.get('text', '')
                    is_end = sentence.get('sentence_end', False)
                    if is_end and text:
                        all_sentences.append(text)
                        _log.debug(f'[ASR] 句子: {text[:60]}')

                if event_type == 'task-finished':
                    _log.debug('[ASR] task-finished 收到')
                    break

            if all_sentences:
                full_text = '\n'.join(all_sentences)
                elapsed = round(time.time() - start_time, 1)
                _log.success(f'[ASR] 识别完成 ({elapsed}s) {len(all_sentences)}句 {len(full_text)}字')
                return full_text
            else:
                elapsed = round(time.time() - start_time, 1)
                _log.warning(f'[ASR] 未识别到文本 ({elapsed}s)')
                return None

    except ImportError:
        _log.error('[ASR] websockets 模块未安装')
        return None
    except Exception as e:
        _log.error(f'[ASR] 异常: {e}')
        import traceback
        _log.error(f'[ASR] 异常详情: {traceback.format_exc()}')
        return None


def split_transcript(transcript: str) -> list:
    if not transcript:
        return []

    raw = re.sub(r'[。！？.!\?]+', '\n', transcript)
    raw = re.sub(r'[，,；;]+', '，', raw)
    lines = [line.strip() for line in raw.split('\n') if line.strip()]

    segments = []
    for line in lines:
        sub_parts = re.split(r'[，,]', line)
        for part in sub_parts:
            trimmed = part.strip()
            if trimmed:
                segments.append(trimmed)

    return segments if segments else [transcript]


def _describe_frames(frames_dir: str, files: list) -> list:
    if not files:
        return []

    descriptions = []
    for file_path in files:
        match = re.search(r'frame_(\d+)', file_path)
        index = int(match.group(1)) if match else 0
        time_sec = (index - 1) * 2
        descriptions.append({
            'index': index,
            'timeSec': time_sec,
            'file': file_path,
            'description': f'关键帧 {index}（约{time_sec}秒处）',
        })

    return descriptions


async def process_video(
    video_path: str,
    on_progress: Optional[Callable] = None
) -> dict:
    results = {
        'videoPath': video_path,
        'duration': 0,
        'transcript': None,
        'transcriptLines': [],
        'audioPath': None,
        'frames': [],
        'hasFfmpeg': False,
        'ffmpegError': None,
    }

    has_ffmpeg = check_ffmpeg()
    results['hasFfmpeg'] = has_ffmpeg

    if not has_ffmpeg:
        results['ffmpegError'] = 'FFmpeg 未安装，无法提取音频和关键帧，请手动提供视频转录文本'
        return results

    output_dir = str(Path(video_path).parent)

    if on_progress:
        on_progress({'stage': 'probe', 'message': '正在读取视频信息...'})
    results['duration'] = get_video_duration(video_path)

    if on_progress:
        on_progress({'stage': 'audio', 'message': '正在提取音频...'})
    results['audioPath'] = extract_audio(video_path, output_dir)

    if on_progress:
        on_progress({'stage': 'frames', 'message': '正在提取关键帧...'})
    frame_result = extract_key_frames(video_path, output_dir, 2)
    results['frames'] = _describe_frames(frame_result['framesDir'], frame_result['files'])

    if results['audioPath']:
        if on_progress:
            on_progress({'stage': 'asr', 'message': '阿里云语音识别中...'})
        results['transcript'] = await transcribe_with_paraformer(results['audioPath'])
        if results['transcript']:
            results['transcriptLines'] = split_transcript(results['transcript'])

    return results
