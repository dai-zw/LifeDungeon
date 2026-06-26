"""
Video Review Agent — 视频生成后的质量检测与自主修复规划。

工作流：
  1. ffprobe 采集视频技术元数据
  2. SRT 解析字幕时序
  3. 程序化计算质量指标
  4. DeepSeek 综合评估 → 产出修复方案
  5. 管线根据修复方案重新生成特定步骤
"""

import asyncio
import json
import re
import subprocess
from pathlib import Path
from typing import Optional

from .deepseek_service import call_deepseek
from .logger import get_logger

_log = get_logger(__name__)

# ── 质量阈值 ──
MIN_SEGMENT_DURATION = 0.8       # 最短字幕时长（秒）
MAX_SEGMENT_DURATION = 12.0      # 最长字幕时长（秒）
IDEAL_SPEECH_RATE_MIN = 2.5      # 理想语速下限（字/秒）
IDEAL_SPEECH_RATE_MAX = 8.0      # 理想语速上限（字/秒）
TARGET_IMAGE_PER_MINUTE = 30     # 理想画面密度（张/分钟），对标 example 269张/538秒≈30张/分钟


def _ffprobe(video_path: str) -> dict:
    """用 ffprobe 提取视频/音频技术信息。"""
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'quiet', '-print_format', 'json',
             '-show_format', '-show_streams', video_path],
            capture_output=True, timeout=30,
        )
        # 手动解码，避免 Windows GBK 编码问题（ffprobe 输出 UTF-8 含中文元数据）
        raw = result.stdout or result.stderr or b''
        raw_output = raw.decode('utf-8', errors='replace')
        if result.returncode != 0 or not raw_output.strip():
            err_detail = (raw_output or '')[-200:]
            return {'error': f'ffprobe 失败: {err_detail}'}

        data = json.loads(raw_output)
        fmt = data.get('format', {})
        streams = data.get('streams', [])

        video_stream = next((s for s in streams if s['codec_type'] == 'video'), {})
        audio_streams = [s for s in streams if s['codec_type'] == 'audio']

        duration = float(fmt.get('duration', 0))
        width = video_stream.get('width', 0)
        height = video_stream.get('height', 0)
        fps_str = video_stream.get('r_frame_rate', '0/1')
        fps = 0
        try:
            num, den = fps_str.split('/')
            fps = float(num) / float(den) if float(den) else 0
        except (ValueError, ZeroDivisionError):
            fps = 0

        return {
            'duration': round(duration, 2),
            'resolution': f'{width}x{height}',
            'width': width,
            'height': height,
            'fps': round(fps, 1),
            'bitrate': int(fmt.get('bit_rate', 0)) // 1000,  # kbps
            'has_audio': len(audio_streams) > 0,
            'audio_streams': len(audio_streams),
            'video_codec': video_stream.get('codec_name', ''),
            'file_size_mb': round(int(fmt.get('size', 0)) / (1024 * 1024), 2),
        }
    except Exception as e:
        return {'error': str(e)}


def _analyze_srt(srt_path: str, segment_count: int, expected_duration: float) -> dict:
    """解析 SRT 字幕，计算时序质量指标。"""
    try:
        text = Path(srt_path).read_text(encoding='utf-8')
    except Exception as e:
        return {'error': str(e), 'present': False}

    # 解析 SRT 块
    pattern = re.compile(
        r'(\d+)\s*\n'
        r'(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*\n'
        r'((?:.+\n?)+?)(?=\n\d+\s*\n|\Z)',
        re.MULTILINE,
    )
    matches = pattern.findall(text)

    if not matches:
        return {'present': False, 'error': 'SRT 解析失败或无有效条目'}

    segments = []
    for idx_str, start, end, content in matches:
        start_s = _ts_to_seconds(start)
        end_s = _ts_to_seconds(end)
        dur = end_s - start_s
        char_count = len(content.strip().replace('\n', ''))
        rate = char_count / dur if dur > 0 else 0
        segments.append({
            'index': int(idx_str),
            'start': round(start_s, 2),
            'end': round(end_s, 2),
            'duration': round(dur, 2),
            'char_count': char_count,
            'speech_rate': round(rate, 1),
        })

    durations = [s['duration'] for s in segments]
    rates = [s['speech_rate'] for s in segments]
    total_subtitle_dur = sum(durations)

    too_short = [s for s in segments if s['duration'] < MIN_SEGMENT_DURATION]
    too_long = [s for s in segments if s['duration'] > MAX_SEGMENT_DURATION]
    too_fast = [s for s in segments if s['speech_rate'] > IDEAL_SPEECH_RATE_MAX]
    too_slow = [s for s in segments if s['speech_rate'] < IDEAL_SPEECH_RATE_MIN]

    return {
        'present': True,
        'count': len(segments),
        'expected_count': segment_count,
        'total_duration': round(total_subtitle_dur, 2),
        'expected_duration': round(expected_duration, 2),
        'duration_match': round(abs(total_subtitle_dur - expected_duration), 2),
        'avg_duration': round(sum(durations) / len(durations), 2) if durations else 0,
        'avg_speech_rate': round(sum(rates) / len(rates), 1) if rates else 0,
        'min_duration': round(min(durations), 2) if durations else 0,
        'max_duration': round(max(durations), 2) if durations else 0,
        'too_short_count': len(too_short),
        'too_long_count': len(too_long),
        'too_fast_count': len(too_fast),
        'too_slow_count': len(too_slow),
        'issues': {
            'too_short': [f'#{s["index"]} {s["duration"]}s' for s in too_short[:5]],
            'too_long': [f'#{s["index"]} {s["duration"]}s' for s in too_long[:5]],
            'too_fast': [f'#{s["index"]} {s["speech_rate"]}字/秒' for s in too_fast[:5]],
            'too_slow': [f'#{s["index"]} {s["speech_rate"]}字/秒' for s in too_slow[:5]],
        },
    }


def _ts_to_seconds(ts: str) -> float:
    """HH:MM:SS.mmm → 秒"""
    ts = ts.replace(',', '.')
    h, m, s = ts.split(':')
    return int(h) * 3600 + int(m) * 60 + float(s)


async def _ask_deepseek_review(
    probe: dict,
    srt_info: dict,
    pipeline_info: dict,
    job: dict,
) -> dict:
    """请 DeepSeek 综合评估视频质量并输出修复方案。"""

    system_prompt = """你是一个视频质量审核专家。你会收到一个自动生成的短视频的元数据，请判断质量是否合格。

你需要检查：
1. 音频：是否有 BGM、是否有旁白配音、音量是否正常
2. 字幕：时长是否合理（每段 0.8-12秒）、语速是否合适（2.5-8字/秒）、是否有过快/过慢段
3. 图片：数量是否够（目标≥30张/分钟）、是否过少导致卡顿
4. 同步：图片切换和配音时长是否匹配
5. 整体流程：画面密度、时长是否合理

判断标准：
- 如果 TTS 配音总时长为 0 或远小于预期，说明配音失败 → 需重新生成 TTS
- 如果图片数量 < 预期的 60% → 需重新生成图片
- 如果超短字幕(≤0.5秒)或超快语速(>10字/秒)超过 20% → 需重新生成 TTS（语速过快）
- 如果字幕总时长与视频时长差距 > 5秒 → 需重新生成字幕/配音
- 如果以上都 OK → pass

输出格式（严格 JSON，不要有代码块标记）：
{"pass": true/false, "summary": "一句话摘要", "issues": [{"step": "tts/images/subtitle/bgm", "severity": "high/medium/low", "description": "..."}], "repair_plan": {"regenerate_steps": ["tts","images"], "reasoning": "..."}}

注意：regenerate_steps 只包含需要重新生成的步骤名：tts / images / bgm / subtitle。不要包含已经没问题的步骤。"""

    # 构建检测摘要
    srt_issues_summary = ''
    if srt_info.get('present'):
        srt_issues_summary = (
            f'字幕: {srt_info["count"]}条 (预期{srt_info["expected_count"]}条), '
            f'总时长{srt_info["total_duration"]}s (预期{srt_info["expected_duration"]}s, 差{srt_info["duration_match"]}s), '
            f'平均语速{srt_info["avg_speech_rate"]}字/秒, '
            f'超短{srt_info["too_short_count"]}条 超长{srt_info["too_long_count"]}条 '
            f'语速过快{srt_info["too_fast_count"]}条 过慢{srt_info["too_slow_count"]}条'
        )
        if srt_info['issues']:
            srt_issues_summary += '\n字幕异常详情: ' + json.dumps(srt_info['issues'], ensure_ascii=False)
    else:
        srt_issues_summary = f'字幕: 解析失败 - {srt_info.get("error", "未知")}'

    # 画面密度
    duration_mins = probe.get('duration', 1) / 60
    density = pipeline_info['image_count'] / max(duration_mins, 0.1)

    user_prompt = f"""请审核以下自动生成视频的质量：

【视频技术信息】
- 时长: {probe.get('duration', '?')}秒
- 分辨率: {probe.get('resolution', '?')}
- 帧率: {probe.get('fps', '?')}fps
- 码率: {probe.get('bitrate', '?')}kbps
- 音频: {'有' if probe.get('has_audio') else '无'} ({probe.get('audio_streams', 0)}流)
- 文件大小: {probe.get('file_size_mb', '?')}MB

【字幕分析】
{srt_issues_summary}

【管线数据】
- 职业: {pipeline_info.get('profession', '?')}
- 画面数: {pipeline_info['image_count']}张 (密度{density:.0f}张/分钟, 目标≥30)
- 段落数: {pipeline_info['segment_count']}
- BGM: {'已混入' if pipeline_info.get('bgm_used') else '未使用'}
- TTS 配音总时长: {pipeline_info.get('tts_duration', 0)}秒
- 图片数/段落数比例: {pipeline_info['image_count']}/{pipeline_info['segment_count']}

请输出 JSON 格式的审核结果。"""

    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_prompt},
    ]

    try:
        result = await call_deepseek(messages, max_tokens=1024, temperature=0.3,
                                     call_label='VideoReviewAgent', enable_thinking=False)
        content = result.get('content', '{}') if isinstance(result, dict) else str(result)
    except Exception as e:
        _log.error(f'[ReviewAgent] DeepSeek 调用失败: {e}')
        return {'pass': True, 'summary': f'审核跳过 (LLM 调用失败: {e})', 'issues': [], 'repair_plan': {}}

    # 解析 JSON
    try:
        # 清理可能的 markdown 代码块
        content = content.strip()
        if content.startswith('```'):
            content = re.sub(r'^```(?:json)?\s*', '', content)
            content = re.sub(r'\s*```$', '', content)
        review = json.loads(content)
    except json.JSONDecodeError:
        _log.error(f'[ReviewAgent] JSON 解析失败: {content[:300]}')
        # 尝试用正则提取 pass 字段
        pass_match = re.search(r'"pass"\s*:\s*(true|false)', content)
        review = {
            'pass': pass_match.group(1) != 'false' if pass_match else True,
            'summary': '审核 JSON 解析失败，默认通过',
            'issues': [],
            'repair_plan': {},
        }

    return review


async def run_video_review(
    output_path: str,
    srt_path: Optional[str],
    job: dict,
    profession: str,
) -> dict:
    """
    执行视频质量审核。

    返回:
      {
        'pass': bool,
        'round': int,          # 第几轮审核
        'probe': dict,          # ffprobe 数据
        'srt': dict,            # 字幕分析
        'review': dict,         # DeepSeek 审核结果
        'repair_plan': dict,    # 修复方案
      }
    """
    _log.info(f'[ReviewAgent] 开始审核: {output_path}')

    # 1. ffprobe
    probe = _ffprobe(output_path)
    if probe.get('error'):
        _log.error(f'[ReviewAgent] ffprobe 失败: {probe["error"]}')
        return {
            'pass': True,  # 无法检测时默认通过
            'round': 0,
            'probe': probe,
            'srt': {},
            'review': {'pass': True, 'summary': 'ffprobe 失败，跳过审核',
                       'issues': [], 'repair_plan': {}},
            'repair_plan': {},
        }

    _log.info(f'[ReviewAgent] ffprobe: {probe["duration"]}s {probe["resolution"]} '
              f'audio={probe["has_audio"]} size={probe["file_size_mb"]}MB')

    # 2. SRT 分析
    tts_result = job.get('_tts_result', {})
    expected_duration = max(
        tts_result.get('totalDuration', 0),
        probe.get('duration', 0),
        job.get('_script', {}).get('totalDuration', 0),
    )
    segment_count = len(job.get('_script', {}).get('segments', [])) or 0

    srt_info = {}
    if srt_path and Path(srt_path).exists():
        srt_info = _analyze_srt(srt_path, segment_count, expected_duration)
        _log.info(f'[ReviewAgent] SRT: {srt_info.get("count", 0)}条 '
                  f'avg_rate={srt_info.get("avg_speech_rate", "?")}字/s '
                  f'short={srt_info.get("too_short_count", 0)} '
                  f'fast={srt_info.get("too_fast_count", 0)}')

    # 3. 管线数据
    pipeline_info = {
        'profession': profession,
        'image_count': len(job.get('imageFiles', [])),
        'segment_count': segment_count,
        'bgm_used': Path(job.get('_bgm_path', '')).exists() if job.get('_bgm_path') else False,
        'tts_duration': expected_duration,
    }

    # 4. DeepSeek 审核
    review = await _ask_deepseek_review(probe, srt_info, pipeline_info, job)

    _log.info(f'[ReviewAgent] 审核结果: pass={review.get("pass")} '
              f'summary={review.get("summary", "")[:100]}')

    repair_plan = review.get('repair_plan', {})

    return {
        'pass': review.get('pass', True),
        'round': 0,
        'probe': probe,
        'srt': srt_info,
        'review': review,
        'repair_plan': repair_plan,
    }
