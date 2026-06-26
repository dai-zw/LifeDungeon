"""
字幕服务：根据 TTS 逐组配音数据生成 SRT 字幕文件

每个画面组的文案按配音时长自动拆分为字幕行，
平均每行约 3-5 秒，确保阅读舒适度。
"""
import re
import math
from pathlib import Path
from .logger import get_logger

_log = get_logger(__name__)


def _split_text_for_subtitle(text: str, duration_sec: float) -> list[tuple[str, float]]:
    """将一段文案按时长拆分为字幕行。

    规则：
    - 每行约 10-18 字，时长约 2-4 秒
    - 优先在标点处断句
    - 太短的句子合并，太长的句子拆分
    """
    if not text.strip():
        return [('', duration_sec)]

    # 按标点拆分
    clauses = re.split(r'([，。！？、；：,.!?;:])', text)
    raw_sentences = []
    buf = ''
    for part in clauses:
        if re.match(r'^[，。！？、；：,.!?;:]+$', part):
            buf += part
            raw_sentences.append(buf)
            buf = ''
        else:
            buf += part
    if buf.strip():
        raw_sentences.append(buf)

    raw_sentences = [s.strip() for s in raw_sentences if s.strip()]

    if not raw_sentences:
        return [(text, duration_sec)]

    # 计算总字数和每行目标字数
    total_chars = sum(len(s) for s in raw_sentences)
    chars_per_sec = total_chars / max(duration_sec, 0.5)
    
    # 目标每行 2-4 秒
    target_chars_per_line = max(8, min(18, chars_per_sec * 3))

    # 分组
    lines = []
    current = ''
    for s in raw_sentences:
        if not current:
            current = s
        elif len(current) + len(s) <= target_chars_per_line * 1.5:
            current += s
        else:
            lines.append(current)
            current = s
    if current:
        lines.append(current)

    if len(lines) == 0:
        return [(text, duration_sec)]

    # 按字数比例分配时长
    line_lengths = [len(l) for l in lines]
    total_len = sum(line_lengths)
    line_durations = [(l / total_len) * duration_sec for l in line_lengths]

    return list(zip(lines, line_durations))


def generate_srt_from_groups(
    group_audios: list[dict],
    output_path: str,
    fps: int = 30,
) -> str:
    """根据 TTS 逐组配音结果生成 SRT 字幕文件。

    Args:
        group_audios: 火山TTS返回的 groupAudios 列表
        output_path: SRT 文件输出路径
        fps: 视频帧率，用于计算帧号（可选）

    Returns:
        SRT 文件路径
    """
    entries = []
    time_acc = 0.0
    seq = 0

    for group in group_audios:
        text = group.get('combinedText', '')
        duration = group.get('duration', 3.0)
        seg_indices = group.get('segmentIndices', [])

        if not text.strip():
            time_acc += duration
            continue

        # ── Level 标题检测：提取 Level XXX 单独成页 ──
        level_match = re.search(
            r'(Level\s*(?:One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten|[一二三四五六七八九十\d]+))',
            text, re.IGNORECASE
        )
        level_title = ''
        remaining_text = text
        if level_match:
            # 找到Level标记所在的完整句子
            level_start = level_match.start()
            # 向前搜索句子开头
            sentence_start = level_start
            while sentence_start > 0 and text[sentence_start-1] not in '。！？\n':
                sentence_start -= 1
            # 向后搜索句子结尾
            sentence_end = level_match.end()
            while sentence_end < len(text) and text[sentence_end] not in '。！？\n':
                sentence_end += 1
            if sentence_end < len(text):
                sentence_end += 1  # include punctuation

            level_title = text[sentence_start:sentence_end].strip()
            # 简化标题：只保留 Level XXX 部分
            short_title = level_match.group(1).strip()
            # 生成独立Level字幕页（2-3秒）
            start = time_acc
            level_dur = min(3.0, duration * 0.15)  # Level标题占15%的组时长
            seq += 1
            start_ts = _format_srt_timestamp(start)
            end_ts = _format_srt_timestamp(start + level_dur)
            entries.append(f'{seq}\n{start_ts} --> {end_ts}\n{short_title}\n')
            time_acc += level_dur
            # 剩余文本（去掉Level句子）
            remaining_text = (text[:sentence_start] + text[sentence_end:]).strip()
            duration -= level_dur
            _log.info(f'[字幕] Level标题独立页: {short_title} ({level_dur:.1f}s)')

        # 处理剩余文本
        if remaining_text.strip():
            lines = _split_text_for_subtitle(remaining_text, duration)
        else:
            lines = []

        for sub_text, sub_dur in lines:
            start = time_acc
            end = time_acc + sub_dur
            seq += 1

            # SRT 格式
            start_ts = _format_srt_timestamp(start)
            end_ts = _format_srt_timestamp(end)

            entries.append(f'{seq}\n{start_ts} --> {end_ts}\n{sub_text}\n')
            time_acc += sub_dur

    srt_content = '\n'.join(entries)
    srt_path = Path(output_path)
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.write_text(srt_content, encoding='utf-8')

    _log.success(f'[字幕] SRT 生成完成: {seq} 条字幕 → {srt_path.name}')
    return str(srt_path)


def _format_srt_timestamp(seconds: float) -> str:
    """将秒数格式化为 SRT 时间戳 HH:MM:SS,mmm"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds - int(seconds)) * 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'
