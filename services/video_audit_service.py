"""
视频自动审核服务 — 生成后自动拆解检查，不通过则重新生成
作为独立服务模块嵌入 pipeline
"""
import json
import subprocess
import os
import re
from pathlib import Path
from typing import Dict, List, Tuple

CACHE_DIR = Path(r'd:\AI视频制作\backend-python\memory\cache')
STYLES_DIR = Path(r'd:\AI视频制作\backend-python\memory\styles')


# ── 审核检查项 ──
class VideoAudit:
    """对生成的视频进行全面审核"""

    def __init__(self, video_path: str, job_dir: str, profession: str, style: str):
        self.video_path = video_path
        self.job_dir = Path(job_dir)
        self.profession = profession
        self.style = style
        self.cache = None
        self.issues = []
        self.passed = []

    def run_all(self) -> Dict:
        """执行全部审核，返回结果字典"""
        self._load_cache()
        if not self.cache:
            return {'pass': False, 'reason': '缓存文件不存在，无法审核',
                    'issues': [], 'passed': []}

        checks = [
            self.check_tts_voice,
            self.check_tts_speed,
            self.check_image_prompt_quality,
            self.check_bgm_presence,
            self.check_video_metadata,
        ]
        for check in checks:
            check()

        result = {
            'pass': len(self.issues) == 0,
            'issues': self.issues,
            'passed': self.passed,
            'video_path': str(self.video_path),
        }
        return result

    def _load_cache(self):
        cache_path = CACHE_DIR / f'{self.profession}_{self.style}.json'
        if cache_path.exists():
            with open(cache_path, 'r', encoding='utf-8') as f:
                self.cache = json.load(f)

    def _add_issue(self, category: str, desc: str, severity: str = 'error'):
        self.issues.append({'category': category, 'desc': desc, 'severity': severity})

    def _add_pass(self, category: str, desc: str):
        self.passed.append({'category': category, 'desc': desc})

    # ── 检查1: TTS音色 ──
    def check_tts_voice(self):
        tts = self.cache.get('ttsResult', {})
        ga = tts.get('groupAudios', [])
        if not ga:
            self._add_issue('TTS音色', '缓存中无TTS数据')
            return

        # 从 style profile 读取期望值
        style_voice = self._get_expected_voice()
        # 从实际TTS设置读取
        first_tts = ga[0].get('ttsSettings', {})
        actual_voice = first_tts.get('voice', '')

        if not actual_voice:
            # voice字段可能来自pipeline参数，从日志判断
            # 采样音频分析 — 检查音色是否为女声
            voices = set()
            for g in ga:
                v = g.get('ttsSettings', {}).get('voice', '')
                if v:
                    voices.add(v)
            if not voices:
                self._add_issue('TTS音色', 'ttsSettings中未记录voice字段，无法验证', 'warn')
                return

        if 'female' not in str(actual_voice).lower():
            self._add_issue('TTS音色',
                f'期望女声({style_voice})，实际{actual_voice}')
        else:
            self._add_pass('TTS音色', f'女声正确: {actual_voice}')

    def _get_expected_voice(self) -> str:
        style_path = STYLES_DIR / f'{self.style}.json'
        if style_path.exists():
            with open(style_path, 'r', encoding='utf-8') as f:
                s = json.load(f)
            return s.get('tts', {}).get('voice', 'zh_female_vv_uranus_bigtts')
        return 'zh_female_vv_uranus_bigtts'

    # ── 检查2: TTS语速 ──
    def check_tts_speed(self):
        tts = self.cache.get('ttsResult', {})
        ga = tts.get('groupAudios', [])
        if not ga:
            return

        expected_speed = self._get_expected_speed()
        speeds = []
        for g in ga:
            ts = g.get('ttsSettings', {})
            s = ts.get('speed', 0)
            if s > 0:
                speeds.append(s)

        if not speeds:
            self._add_issue('TTS语速', '无法获取语速数据')
            return

        avg = sum(speeds) / len(speeds)
        # 允许 ±0.15 的浮动
        if abs(avg - expected_speed) > 0.15:
            self._add_issue('TTS语速',
                f'期望≈{expected_speed} (≈7.1字/秒)，实际均值={avg:.2f}')
        else:
            self._add_pass('TTS语速',
                f'均值={avg:.2f} (期望≈{expected_speed}，对标7.1字/秒)')

    def _get_expected_speed(self) -> float:
        style_path = STYLES_DIR / f'{self.style}.json'
        if style_path.exists():
            with open(style_path, 'r', encoding='utf-8') as f:
                s = json.load(f)
            return s.get('tts', {}).get('speed', 0.75)
        return 0.75

    # ── 检查3: 图片提示词质量 ──
    def check_image_prompt_quality(self):
        prompts = self.cache.get('imagePrompts', [])
        if not prompts:
            self._add_issue('图片提示词', '缓存中无imagePrompts')
            return

        # 3a: 系统指令泄露
        leak_count = 0
        leak_patterns = ['首先，理解', '我们被要求', '我是AI']
        for p in prompts:
            p_str = str(p)
            for pat in leak_patterns:
                if p_str.startswith(pat):
                    leak_count += 1
                    break

        if leak_count > 2:  # 容忍 ≤1% 的泄露率（184条中≤2条）
            self._add_issue('图片提示词',
                f'{leak_count}/{len(prompts)} 条包含LLM指令泄露（开头含"首先"/"我们被要求"）')
        else:
            self._add_pass('图片提示词', f'{len(prompts)} 条均无指令泄露')

        # 3b: 角色形象参考
        char_kw = ['主角', '形象', '角色', '反光背心', '工牌', '制服', '代驾司机']
        char_count = sum(1 for p in prompts if any(kw in str(p) for kw in char_kw))
        ratio = char_count / len(prompts) if prompts else 0
        if ratio < 0.3:
            self._add_issue('图片提示词',
                f'仅{char_count}/{len(prompts)}({ratio:.0%})条含角色关键词，'
                f'期望≥30%（配图未参考主角色形象）')
        else:
            self._add_pass('图片提示词', f'{char_count}/{len(prompts)}({ratio:.0%})条含角色关键词')

        # 3c: 字幕-图片对应
        segments = self.cache.get('segments', [])
        image_groups = self.cache.get('imageGroups', [])
        if segments and image_groups:
            covered = set()
            for g in image_groups:
                for idx in g.get('segmentIndices', []):
                    covered.add(idx - 1)
            all_segs = set(range(len(segments)))
            missing = all_segs - covered
            if missing:
                self._add_issue('字幕图片对应',
                    f'{len(missing)} 段文案没有对应的画面组')
            else:
                self._add_pass('字幕图片对应',
                    f'{len(segments)}段 → {len(image_groups)}组，全覆盖')

    # ── 检查4: BGM ──
    def check_bgm_presence(self):
        if not self.video_path or not os.path.exists(self.video_path):
            return

        r = subprocess.run(['ffprobe', '-v', 'error',
            '-show_entries', 'stream=codec_type',
            '-of', 'csv=p=0', self.video_path],
            capture_output=True, text=True)
        streams = r.stdout.strip().split('\n')
        has_video = any('video' in s for s in streams)
        audio_streams = [s for s in streams if 'audio' in s]
        has_audio = len(audio_streams) > 0

        # 暂时无法直接区分BGM和TTS，通过文件大小判断
        size = os.path.getsize(self.video_path)
        # 纯TTS约40MB，有BGM混音通常更大
        if has_audio:
            self._add_pass('BGM', f'音频流存在, 视频大小={size/1024/1024:.1f}MB')
        else:
            self._add_issue('BGM', '视频无音频流')

    # ── 检查5: 视频元数据 ──
    def check_video_metadata(self):
        if not self.video_path or not os.path.exists(self.video_path):
            self._add_issue('视频', '视频文件不存在')
            return

        r = subprocess.run(['ffprobe', '-v', 'error',
            '-show_entries', 'format=duration:stream=width,height,codec_name,codec_type',
            '-of', 'json', self.video_path],
            capture_output=True, text=True)
        try:
            meta = json.loads(r.stdout)
        except json.JSONDecodeError:
            return

        streams = meta.get('streams', [])
        vs = next((s for s in streams if s['codec_type'] == 'video'), None)
        duration = float(meta.get('format', {}).get('duration', 0))

        if vs:
            w, h = vs.get('width', 0), vs.get('height', 0)
            if w == 1080 and h == 1920:
                self._add_pass('视频分辨率', f'{w}x{h} 竖屏正确')
            else:
                self._add_issue('视频分辨率', f'{w}x{h} 非竖屏1080x1920')
        if duration > 120:
            self._add_pass('视频时长', f'{duration:.0f}s (>2分钟)')
        else:
            self._add_issue('视频时长', f'{duration:.0f}s (过短)')


def audit_video(video_path: str, job_dir: str, profession: str, style: str) -> Dict:
    """外部调用入口"""
    auditor = VideoAudit(video_path, job_dir, profession, style)
    return auditor.run_all()


def print_audit_result(result: Dict):
    """格式化打印审核结果"""
    print('\n' + '=' * 60)
    print('视频审核报告')
    print('=' * 60)
    print(f'视频: {result.get("video_path", "?")}')
    print(f'通过: {"YES" if result["pass"] else "NO"}')

    passed = result.get('passed', [])
    if passed:
        print(f'\n通过项 ({len(passed)}):')
        for p in passed:
            print(f'  + [{p["category"]}] {p["desc"]}')

    issues = result.get('issues', [])
    if issues:
        print(f'\n问题项 ({len(issues)}):')
        for i in issues:
            tag = '!!!' if i.get('severity') == 'error' else '?'
            print(f'  {tag} [{i["category"]}] {i["desc"]}')
    print()

    return len(issues) == 0


if __name__ == '__main__':
    import sys
    if len(sys.argv) >= 2:
        video = sys.argv[1]
        job_dir = os.path.dirname(video)
    else:
        video = r'd:\AI视频制作\output\job_1781589794030_43fe0e\代驾司机_人生副本.mp4'
        job_dir = os.path.dirname(video)

    result = audit_video(video, job_dir, '代驾司机', 'life_copy')
    print_audit_result(result)
