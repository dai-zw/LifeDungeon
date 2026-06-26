import subprocess
import asyncio
import time
import shutil
from pathlib import Path
from typing import List, Optional

from .logger import get_logger
from .config import BGM_VOLUME_RATIO

_log = get_logger(__name__)


def check_ffmpeg() -> bool:
    try:
        subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


async def compose_video(
    image_files: List[str],
    audio_file: Optional[str],
    output_path: str,
    total_duration: Optional[float] = None,
    frame_durations: Optional[List[float]] = None,
    srt_path: Optional[str] = None,
    bgm_path: Optional[str] = None,
    transition_duration: float = 0.35,
    fps: int = 30,
    subtitle_font_size: int = 14,
) -> dict:
    """合成视频。使用 concat demuxer（文件列表）合并片段，避免 filter_complex 多输入限制。

    管线：图片→片段 → concat合并 → 音频混音 → 字幕叠加 → 最终输出
    """
    if not image_files:
        raise ValueError('没有可用的图片文件')

    image_count = len(image_files)
    has_audio = audio_file and Path(audio_file).exists()
    has_srt = srt_path and Path(srt_path).exists()
    has_bgm = bgm_path and Path(bgm_path).exists()

    _log.info(f'[合成] 开始  图片={image_count}张  '
              f'音频={"有" if has_audio else "无"}  '
              f'字幕={"有" if has_srt else "无"}  '
              f'BGM={"有" if has_bgm else "无"}')

    start_time = time.time()
    output_dir = Path(output_path).parent
    temp_dir = output_dir / 'temp_compose'
    temp_dir.mkdir(parents=True, exist_ok=True)

    # ── 确定逐帧时长 ──
    audio_duration = total_duration or 40.0
    if has_audio:
        try:
            result = subprocess.run(
                ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                 '-of', 'default=noprint_wrappers=1:nokey=1', audio_file],
                capture_output=True, text=True, check=True,
            )
            audio_duration = float(result.stdout.strip())
        except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
            audio_duration = total_duration or 40.0

    if frame_durations and len(frame_durations) == image_count:
        durations = list(frame_durations)
    else:
        per_dur = max(2.0, (audio_duration - transition_duration * (image_count - 1)) / image_count)
        durations = [per_dur] * image_count

    _log.info(f'[合成] {len(image_files)}段, 时长=[{", ".join(f"{d:.1f}" for d in durations[:8])}...] '
             f'共{sum(durations):.1f}s')

    # ═══════════════════════════════════════
    # Step 1: 图片 → 独立视频片段
    # ═══════════════════════════════════════
    segment_files = []
    for i, img_file in enumerate(image_files):
        seg_path = temp_dir / f'seg_{i:03d}.mp4'
        seg_dur = max(durations[i], 0.1)  # 最短 0.1s

        zoom_expr = f"zoompan=z='min(zoom+0.0008,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920"

        subprocess.run(
            ['ffmpeg', '-y',
             '-loop', '1', '-i', img_file,
             '-vf',
             f"scale=1080:1920:force_original_aspect_ratio=increase,"
             f"crop=1080:1920,"
             f"{zoom_expr},"
             f"fps={fps},format=yuv420p",
             '-t', str(seg_dur),
             '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '25',
             '-pix_fmt', 'yuv420p',
             '-an',
             str(seg_path)],
            capture_output=True, check=True,
        )
        segment_files.append(seg_path)

    # ═══════════════════════════════════════
    # Step 2: concat demuxer 合并（无限输入）
    # ═══════════════════════════════════════
    concat_txt = temp_dir / 'concat.txt'
    lines = []
    for seg in segment_files:
        lines.append(f"file '{seg.resolve().as_posix()}'")
    concat_txt.write_text('\n'.join(lines), encoding='utf-8')

    merged_video = temp_dir / 'merged.mp4'
    _log.info(f'[合成] concat 合并 {len(segment_files)} 段...')

    concat_args = [
        'ffmpeg', '-y',
        '-f', 'concat', '-safe', '0', '-i', str(concat_txt),
        '-c:v', 'copy',  # stream copy, 无损
        str(merged_video),
    ]
    proc = await asyncio.create_subprocess_exec(
        *concat_args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        err = stderr.decode('utf-8', errors='replace')[-300:]
        _log.error(f'[合成] concat 失败: {err}')
        raise RuntimeError(f'视频拼接失败: {err}')

    _log.info(f'[合成] concat 完成 → merged.mp4')

    # ═══════════════════════════════════════
    # Step 3: 音频混音 + 视频 → 中间品
    # ═══════════════════════════════════════
    if has_audio or has_bgm:
        audio_inputs = []
        audio_filter = ''

        if has_audio:
            audio_inputs.extend(['-i', audio_file])
        if has_bgm:
            audio_inputs.extend(['-stream_loop', '-1', '-i', bgm_path])

        if has_audio and has_bgm:
            audio_filter = (
                '[1:a]volume=1.0[a1];'
                f'[2:a]volume={BGM_VOLUME_RATIO}[b1];'
                '[a1][b1]amix=inputs=2:duration=first:dropout_transition=2[afinal]'
            )
            audio_map = ['-map', '0:v', '-map', '[afinal]']
            _log.info(f'[合成] 旁白 + BGM 混音')
        elif has_audio:
            audio_map = ['-map', '0:v', '-map', '1:a']
            _log.info(f'[合成] 仅旁白（无BGM）')
        else:
            audio_filter = '[1:a]volume=0.8[a1];[a1]anull[afinal]'
            audio_map = ['-map', '0:v', '-map', '[afinal]']
            _log.info(f'[合成] 仅BGM（无旁白）')

        intermediate_video = temp_dir / 'intermediate.mp4'

        audio_args = ['ffmpeg', '-y', '-i', str(merged_video)]
        audio_args.extend(audio_inputs)
        if audio_filter:
            audio_args.extend(['-filter_complex', audio_filter])
        audio_args.extend(audio_map)
        audio_args.extend([
            '-c:v', 'copy',
            '-c:a', 'aac', '-b:a', '192k',
            '-shortest', '-map_metadata', '-1',
            str(intermediate_video),
        ])

        proc2 = await asyncio.create_subprocess_exec(
            *audio_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _stdout2, stderr2 = await proc2.communicate()

        if proc2.returncode != 0:
            err = stderr2.decode('utf-8', errors='replace')[-300:]
            _log.error(f'[合成] 音频混音失败: {err}')
            raise RuntimeError(f'音频混音失败: {err}')

        _log.info(f'[合成] 音频混音完成 → intermediate.mp4')
        current_video = intermediate_video
        # 删除 merged.mp4
        try:
            Path(merged_video).unlink()
        except FileNotFoundError:
            pass
    else:
        current_video = merged_video

    # ═══════════════════════════════════════
    # Step 4: 字幕叠加
    # ═══════════════════════════════════════
    if has_srt:
        # 复制 SRT 到 temp_compose，用 cwd 切工作目录避免 ffmpeg Windows 中文路径解析问题
        srt_safe = temp_dir / 'subtitles.srt'
        shutil.copy2(srt_path, str(srt_safe))
        subtitle_args = ['ffmpeg', '-y', '-i', str(current_video)]
        subtitle_args.extend([
            '-vf', f"subtitles='subtitles.srt':force_style='FontName=SimHei,"
                  f"FontSize={subtitle_font_size},"
                  f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                  f"Outline=2,Shadow=1,Alignment=2'",
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
            '-pix_fmt', 'yuv420p',
        ])
        if has_audio or has_bgm:
            subtitle_args.extend(['-c:a', 'copy'])
        subtitle_args.extend(['-map_metadata', '-1', output_path])

        _log.info(f'[合成] 叠加字幕...')
        proc3 = await asyncio.create_subprocess_exec(
            *subtitle_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(temp_dir),  # ffmpeg 在 temp_compose 目录执行，SRT 路径仅用文件名
        )
        _stdout3, stderr3 = await proc3.communicate()

        if proc3.returncode != 0:
            err = stderr3.decode('utf-8', errors='replace')[-300:]
            _log.error(f'[合成] 字幕叠加失败: {err}')
            raise RuntimeError(f'字幕叠加失败: {err}')

        _log.info(f'[合成] 字幕已叠加')
        # 删除中间文件
        try:
            Path(current_video).unlink()
        except FileNotFoundError:
            pass
    else:
        shutil.move(str(current_video), output_path)

    # ── 清理 ──
    for seg in segment_files:
        try:
            seg.unlink()
        except FileNotFoundError:
            pass
    try:
        concat_txt.unlink()
    except FileNotFoundError:
        pass

    elapsed = round(time.time() - start_time, 1)
    _log.success(f'[合成] 完成 ({elapsed}s) → {Path(output_path).name}')

    return {
        'outputPath': output_path,
        'duration': audio_duration,
        'imageCount': image_count,
        'hasAudio': has_audio or has_bgm,
        'hasSubtitles': has_srt,
        'hasBGM': has_bgm,
    }
