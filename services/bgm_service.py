"""
BGM 服务：背景音乐选择、截取、混音

支持：
- 从本地 BGM 文件库选取
- 按视频时长截取/循环
- 与旁白音频混音（BGM 音量自动降低）
"""
import subprocess
from pathlib import Path
from .config import BGM_PATH, BGM_VOLUME_RATIO
from .logger import get_logger

_log = get_logger(__name__)


async def mix_audio_with_bgm(
    narration_path: str,
    output_path: str,
    total_duration: float,
    bgm_volume: float = None,
) -> str | None:
    """将旁白音频与 BGM 混合。

    Args:
        narration_path: 旁白 MP3 文件路径
        output_path: 混合后输出路径
        total_duration: 视频总时长（秒）
        bgm_volume: BGM 音量比例（0-1），默认从 config 读取

    Returns:
        混合后的音频文件路径，或 None（无 BGM 文件时）
    """
    bgm_path = BGM_PATH
    if not bgm_path or not Path(bgm_path).exists():
        _log.info(f'[BGM] 未配置或未找到 BGM 文件，跳过')
        return None

    volume = bgm_volume if bgm_volume is not None else BGM_VOLUME_RATIO

    # ── Step 1: 准备 BGM（截取/循环到视频时长） ──
    bgm_prepared = str(Path(output_path).parent / '_bgm_prepared.mp3')

    # 获取 BGM 时长
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
             '-of', 'default=noprint_wrappers=1:nokey=1', bgm_path],
            capture_output=True, text=True, check=True,
        )
        bgm_duration = float(result.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
        _log.warn(f'[BGM] 无法获取 BGM 时长，跳过')
        return None

    # 如果 BGM 长度不够，用 ffmpeg stream_loop 循环
    # 如果 BGM 比视频长，直接截取
    if bgm_duration < total_duration:
        loop_count = int(total_duration / bgm_duration) + 1
        subprocess.run(
            ['ffmpeg', '-y',
             '-stream_loop', str(loop_count), '-i', bgm_path,
             '-t', str(total_duration),
             '-c:a', 'libmp3lame', '-q:a', '2',
             bgm_prepared],
            capture_output=True, check=True,
        )
    else:
        subprocess.run(
            ['ffmpeg', '-y', '-i', bgm_path,
             '-t', str(total_duration),
             '-c:a', 'libmp3lame', '-q:a', '2',
             bgm_prepared],
            capture_output=True, check=True,
        )

    _log.info(f'[BGM] BGM 已准备: {total_duration:.1f}s (原始 {bgm_duration:.1f}s)')

    # ── Step 2: 混合旁白 + BGM ──
    # 使用 amix filter: narration 权重 1.0, BGM 权重 0.3 左右
    subprocess.run(
        ['ffmpeg', '-y',
         '-i', narration_path,
         '-i', bgm_prepared,
         '-filter_complex',
         f'[0:a]volume=1.0[narr];'
         f'[1:a]volume={volume}[bgm];'
         f'[narr][bgm]amix=inputs=2:duration=first:dropout_transition=2[out]',
         '-map', '[out]',
         '-c:a', 'libmp3lame', '-b:a', '192k',
         output_path],
        capture_output=True, check=True,
    )

    # 清理临时文件
    try:
        Path(bgm_prepared).unlink()
    except FileNotFoundError:
        pass

    _log.success(f'[BGM] 混音完成: nar_bgm.mp3')
    return str(output_path)
