"""分析 example.mp4 的语速 — 通用脚本"""
import os, subprocess, json, re, statistics

_basedir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(_basedir, 'example', 'example.mp4')
AUDIO_OUT = os.path.join(_basedir, 'example', 'extracted_audio.wav')
SRT_OUT = os.path.join(_basedir, 'example', 'subtitles.srt')

# 1. ffprobe 获取基本信息
result = subprocess.run([
    'ffprobe', '-v', 'quiet', '-print_format', 'json',
    '-show_format', '-show_streams', EXAMPLE
], capture_output=True, text=True)
info = json.loads(result.stdout)

fmt = info['format']
video = [s for s in info['streams'] if s['codec_type'] == 'video'][0]
audio = [s for s in info['streams'] if s['codec_type'] == 'audio'][0]

print(f"时长: {fmt['duration']}s ({float(fmt['duration'])/60:.1f}min)")
print(f"视频: {video['width']}x{video['height']} {video['r_frame_rate']}")
print(f"音频: {audio['codec_name']} {audio['sample_rate']}Hz {audio['channels']}ch")

# 2. 提取音频到临时文件
subprocess.run([
    'ffmpeg', '-y', '-i', EXAMPLE,
    '-vn', '-acodec', 'pcm_s16le', '-ar', '16000', '-ac', '1', AUDIO_OUT
], capture_output=True)

# 3. 用 ffmpeg silenceremove 找出非静音段时长
result = subprocess.run([
    'ffmpeg', '-i', AUDIO_OUT,
    '-af', 'silencedetect=n=-30dB:d=0.3',
    '-f', 'null', '-'
], capture_output=True, text=True, bufsize=10**7)

stderr = result.stderr
print()

# 解析 silence 段
non_silence_starts = []
non_silence_ends = []
for line in stderr.split('\n'):
    m_start = re.search(r'silence_start:\s*([\d.]+)', line)
    m_end = re.search(r'silence_end:\s*([\d.]+)', line)
    if m_start:
        non_silence_ends.append(float(m_start.group(1)))
    if m_end:
        non_silence_starts.append(float(m_end.group(1)))

# 计算总说话时长
total_dur = float(fmt['duration'])
total_speech = 0.0
pairs = list(zip(non_silence_starts, non_silence_ends[:len(non_silence_starts)]))
for s, e in pairs:
    total_speech += (e - s)
print(f"总说话时长: {total_speech:.1f}s")
print(f"占比: {total_speech/total_dur*100:.1f}%")

# 4. 统计SRT字幕
if os.path.exists(SRT_OUT):
    with open(SRT_OUT, encoding='utf-8') as f:
        srt_text = f.read()
else:
    sub_result = subprocess.run([
        'ffmpeg', '-i', EXAMPLE,
        '-map', '0:s:0?', SRT_OUT
    ], capture_output=True)
    if os.path.exists(SRT_OUT):
        with open(SRT_OUT, encoding='utf-8') as f:
            srt_text = f.read()
    else:
        print("无SRT字幕文件")
        srt_text = ""

# 5. 统计字幕字数
if srt_text:
    text_only = re.sub(r'\d+\n[\d:,]+ --> [\d:,]+\n', '', srt_text)
    text_only = re.sub(r'<[^>]+>', '', text_only).strip()
    chars = len(text_only.replace('\n', '').replace(' ', ''))

    entries = re.findall(r'(\d+)\n([\d:,]+) --> ([\d:,]+)\n(.+?)(?=\n\n|\Z)', srt_text, re.DOTALL)

    def parse_time(t):
        parts = t.replace(',', ':').split(':')
        return float(parts[0])*3600 + float(parts[1])*60 + float(parts[2])

    total_srt_dur = sum(parse_time(e) - parse_time(s) for _, s, e, _ in entries)

    print(f"\n字幕条目: {len(entries)} 条")
    print(f"字幕总时长: {total_srt_dur:.1f}s")
    print(f"总字数: {chars}")
    rate = chars / total_srt_dur if total_srt_dur > 0 else 0
    print(f"字幕语速: {rate:.1f} 字/秒")

    rates = []
    for _, start, end, text_entry in entries:
        text_entry = re.sub(r'<[^>]+>', '', text_entry).strip()
        ch = len(text_entry.replace(' ', ''))
        dur = parse_time(end) - parse_time(start)
        if dur > 0 and ch > 0:
            rates.append(ch / dur)
    if rates:
        print(f"字幕语速: min={min(rates):.1f} max={max(rates):.1f} avg={statistics.mean(rates):.1f} median={statistics.median(rates):.1f}")

print("\n分析完成")
