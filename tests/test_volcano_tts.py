"""火山引擎 TTS 单元测试

测试覆盖：
- 速度/音量参数转换
- 情绪映射表
- 基础语音合成（无情绪）
- 情绪化语音合成
- synthesize_image_groups 逐组配音完整流程
- 音频拼接与时长提取
"""

import asyncio
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch, MagicMock

# 确保能导入 services 模块
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.volcano_tts_service import (
    synthesize_speech,
    synthesize_image_groups,
    _convert_speed,
    _convert_volume,
    EMOTION_MAP,
)


class TestSpeedVolumeConversion(unittest.TestCase):
    """速度/音量转换测试"""

    def test_speed_normal(self):
        """正常语速 1.0 → 0"""
        self.assertEqual(_convert_speed(1.0), 0)

    def test_speed_fast(self):
        """快速 1.5 → 50"""
        self.assertEqual(_convert_speed(1.5), 50)

    def test_speed_slow(self):
        """慢速 0.5 → -50"""
        self.assertEqual(_convert_speed(0.5), -50)

    def test_speed_max(self):
        """最快 2.0 → 100"""
        self.assertEqual(_convert_speed(2.0), 100)

    def test_speed_value_error_recovery(self):
        """边界值不抛异常"""
        self.assertIsInstance(_convert_speed(0.1), int)
        self.assertIsInstance(_convert_speed(3.0), int)

    def test_volume_default(self):
        """默认音量 50 → 25"""
        self.assertEqual(_convert_volume(50), 25)

    def test_volume_max(self):
        """最大音量 100 → 100"""
        self.assertEqual(_convert_volume(100), 100)

    def test_volume_min(self):
        """最小音量 0 → -50"""
        self.assertEqual(_convert_volume(0), -50)


class TestEmotionMapping(unittest.TestCase):
    """情绪映射表测试"""

    def test_all_mapped_emotions_are_valid(self):
        """所有映射值都是火山引擎有效情绪"""
        valid = {'surprised', 'sad', 'angry', 'fear', 'hate', 'excited',
                 'coldness', 'neutral', 'depressed', 'comfort', 'happy', 'shy'}
        for volcano_emo in EMOTION_MAP.values():
            self.assertIn(volcano_emo, valid,
                         f'无效情绪映射: {volcano_emo}')

    def test_common_emotions(self):
        """常用情绪映射"""
        self.assertEqual(EMOTION_MAP.get('震惊'), 'surprised')
        self.assertEqual(EMOTION_MAP.get('压抑'), 'depressed')
        self.assertEqual(EMOTION_MAP.get('温暖'), 'happy')
        self.assertEqual(EMOTION_MAP.get('绝望'), 'fear')
        self.assertEqual(EMOTION_MAP.get('心酸'), 'sad')
        self.assertEqual(EMOTION_MAP.get('中性'), 'neutral')

    def test_unknown_emotion_returns_none(self):
        """未知情绪不映射"""
        self.assertIsNone(EMOTION_MAP.get('暴怒'))
        self.assertIsNone(EMOTION_MAP.get(''))


class TestSynthesizeSpeech(unittest.TestCase):
    """基础语音合成测试（真实 API 调用）"""

    def setUp(self):
        self.output_dir = tempfile.mkdtemp()
        self.text_short = '你好，这是一段测试文本。'

    def tearDown(self):
        import shutil
        shutil.rmtree(self.output_dir, ignore_errors=True)

    def test_synthesize_short_text(self):
        """短文本合成（< 50 字）"""
        output_name = f'test_short_{uuid.uuid4().hex[:6]}.mp3'

        async def run():
            return await synthesize_speech(
                self.text_short, self.output_dir, output_name,
                speed=1.0, volume=50, timeout=60,
            )

        result = asyncio.run(run())

        self.assertIn('filePath', result)
        self.assertIn('duration', result)
        self.assertIn('size', result)
        self.assertTrue(os.path.exists(result['filePath']),
                       f'输出文件不存在: {result["filePath"]}')
        self.assertGreater(result['size'], 0, '音频文件不应为空')
        self.assertGreater(result['duration'], 0, '时长应大于0')
        print(f"  => 短文本合成: {result['duration']:.1f}s {result['size']}B")

    def test_synthesize_with_emotion(self):
        """情绪化合成：悲伤情绪"""
        output_name = f'test_emotion_{uuid.uuid4().hex[:6]}.mp3'

        async def run():
            return await synthesize_speech(
                '那一刻，他转过身去，眼泪掉了下来。',
                self.output_dir, output_name,
                speed=0.95, volume=48, emotion='心酸', emotion_scale=4,
                timeout=60,
            )

        result = asyncio.run(run())

        self.assertTrue(os.path.exists(result['filePath']))
        self.assertGreater(result['duration'], 0)
        print(f"  => 情绪合成(心酸): {result['duration']:.1f}s {result['size']}B")

    def test_synthesize_with_custom_voice(self):
        """自定义音色合成"""
        output_name = f'test_voice_{uuid.uuid4().hex[:6]}.mp3'

        async def run():
            return await synthesize_speech(
                '一百种人生副本，今天要解锁的是外卖骑手。',
                self.output_dir, output_name,
                voice='zh_male_gaolengchenwen_uranus_bigtts',
                speed=1.05, volume=55, timeout=60,
            )

        result = asyncio.run(run())

        self.assertTrue(os.path.exists(result['filePath']))
        self.assertGreater(result['duration'], 0)
        print(f"  => 自定义音色: {result['duration']:.1f}s {result['size']}B")


class TestSynthesizeImageGroups(unittest.TestCase):
    """逐组配音完整流程测试（真实 API 调用）"""

    def setUp(self):
        self.output_dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.output_dir, ignore_errors=True)

    def test_three_groups(self):
        """3 组不同情绪的画面配音"""

        image_groups = [
            {
                'segmentIndices': [1, 2],
                'combinedText': '一百种人生副本，今天要解锁的是外卖骑手。凌晨三点，全城还在睡觉。',
                'dominantEmotion': '代入',
                'charCount': 34,
                'ttsSettings': {'speed': 1.05, 'volume': 55, 'tone': '平稳叙事'},
                'sceneDesc': '骑手凌晨出发',
            },
            {
                'segmentIndices': [3, 4],
                'combinedText': '平台给你的倒计时比红灯还短。暴雨天不准请假，摔倒了先看餐洒没洒。',
                'dominantEmotion': '压抑',
                'charCount': 36,
                'ttsSettings': {'speed': 0.95, 'volume': 48, 'tone': '低沉压抑'},
                'sceneDesc': '雨夜配送',
            },
            {
                'segmentIndices': [5, 6],
                'combinedText': '有人在备注里写了五个字：不着急，注意安全。',
                'dominantEmotion': '温暖',
                'charCount': 24,
                'ttsSettings': {'speed': 0.90, 'volume': 50, 'tone': '温暖柔和'},
                'sceneDesc': '感人瞬间',
            },
        ]

        async def run():
            return await synthesize_image_groups(image_groups, self.output_dir)

        result = asyncio.run(run())

        # ─ 结构校验 ─
        self.assertIn('filePath', result)
        self.assertIn('totalDuration', result)
        self.assertIn('groupAudios', result)
        self.assertIn('groupCount', result)
        self.assertEqual(result['groupCount'], 3)

        # ─ 文件校验 ─
        self.assertTrue(os.path.exists(result['filePath']),
                       f'拼接音频不存在: {result["filePath"]}')
        self.assertEqual(Path(result['filePath']).name, 'narration.mp3')

        # ─ 逐组校验 ─
        self.assertEqual(len(result['groupAudios']), 3)
        for i, ga in enumerate(result['groupAudios']):
            with self.subTest(group=i + 1):
                self.assertIn('fileName', ga)
                self.assertIn('filePath', ga)
                self.assertIn('duration', ga)
                self.assertIn('dominantEmotion', ga)
                self.assertIn('charCount', ga)
                self.assertGreater(ga['duration'], 0,
                                   f'组{i+1} 时长应为正数')
                if ga.get('filePath'):
                    self.assertTrue(os.path.exists(ga['filePath']),
                                   f'组{i+1} 音频不存在: {ga["filePath"]}')

        # ─ 时长合理性 ─
        total_grp_duration = sum(g['duration'] for g in result['groupAudios'])
        self.assertAlmostEqual(result['totalDuration'], total_grp_duration,
                              delta=0.5, msg='总时长应等于各组时长之和')

        print(f"  => 总时长: {result['totalDuration']:.1f}s")
        for ga in result['groupAudios']:
            print(f"     {ga['fileName']}: {ga['duration']:.1f}s "
                  f"[{ga['dominantEmotion']}] {ga['charCount']}字")

    def test_empty_groups(self):
        """空组列表不崩溃"""

        async def run():
            return await synthesize_image_groups([], self.output_dir)

        result = asyncio.run(run())

        self.assertEqual(result['groupCount'], 0)
        self.assertEqual(result['totalDuration'], 0)


class TestSynthesizeImageGroupsSingle(unittest.TestCase):
    """单组配音（边界情况）"""

    def setUp(self):
        self.output_dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.output_dir, ignore_errors=True)

    def test_single_group(self):
        """只有一组时正确返回且不拼接失败"""

        image_groups = [{
            'segmentIndices': [1],
            'combinedText': '一百种人生副本，今天要解锁的是快递员。',
            'dominantEmotion': '中性',
            'charCount': 21,
            'ttsSettings': {'speed': 1.0, 'volume': 50, 'tone': '中性'},
            'sceneDesc': '',
        }]

        async def run():
            return await synthesize_image_groups(image_groups, self.output_dir)

        result = asyncio.run(run())

        self.assertEqual(result['groupCount'], 1)
        self.assertEqual(len(result['groupAudios']), 1)
        self.assertGreater(result['totalDuration'], 0)
        self.assertTrue(os.path.exists(result['filePath']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
