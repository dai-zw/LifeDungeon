"""
deepseek_service.py unit tests

Usage:
  cd backend-python
  pytest tests/test_deepseek_service.py -v -s
"""

import sys
import os
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from unittest.mock import AsyncMock, patch, MagicMock
import pytest


# ============================================================
# Mock logger and config modules BEFORE importing deepseek_service
# ============================================================

class FakeLogger:
    def debug(self, *a, **kw): pass
    def info(self, *a, **kw): pass
    def warning(self, *a, **kw): pass
    def error(self, *a, **kw): pass
    def success(self, *a, **kw): pass

_fake_logger = FakeLogger()

_config = types.ModuleType('services.config')
_config.DEEPSEEK_API_KEY = 'sk-test'
_config.DEEPSEEK_BASE_URL = 'https://api.deepseek.com'
_config.DEEPSEEK_MODEL = 'deepseek-v4-pro'

_logger = types.ModuleType('services.logger')
_logger.get_logger = lambda name: _fake_logger

_services_pkg = types.ModuleType('services')
_services_pkg.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'services')]

sys.modules['services'] = _services_pkg
sys.modules['services.config'] = _config
sys.modules['services.logger'] = _logger

import services.deepseek_service as ds


# ============================================================
# 1. get_emotion_score 纯函数测试
# ============================================================

class TestGetEmotionScore:
    def test_known_emotions(self):
        assert ds.get_emotion_score('好奇/震惊') == 8
        assert ds.get_emotion_score('震惊') == 8
        assert ds.get_emotion_score('好奇') == 7
        assert ds.get_emotion_score('代入') == 6
        assert ds.get_emotion_score('心酸') == 5
        assert ds.get_emotion_score('压抑') == 4
        assert ds.get_emotion_score('共鸣') == 6
        assert ds.get_emotion_score('揭秘') == 7
        assert ds.get_emotion_score('冲击') == 8
        assert ds.get_emotion_score('思考') == 6
        assert ds.get_emotion_score('温暖') == 8
        assert ds.get_emotion_score('留白') == 7

    def test_unknown_emotion_defaults_to_5(self):
        assert ds.get_emotion_score('不存在的情绪') == 5
        assert ds.get_emotion_score('') == 5

    def test_emotion_score_map_complete(self):
        assert len(ds.EMOTION_SCORE_MAP) == 12
        for v in ds.EMOTION_SCORE_MAP.values():
            assert 1 <= v <= 10


# ============================================================
# 2. call_deepseek 异步测试 (mock httpx)
# ============================================================

class TestCallDeepseek:

    @pytest.mark.asyncio
    async def test_successful_call_returns_content(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'choices': [{'message': {'content': '你好，世界'}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15},
        }

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        messages = [{'role': 'user', 'content': 'hi'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            result = await ds.call_deepseek(messages)

        assert result == '你好，世界'

    @pytest.mark.asyncio
    async def test_successful_call_with_thinking_enabled(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'choices': [{
                'message': {
                    'content': '结果',
                    'reasoning_content': '我思考了...',
                }
            }],
            'usage': {'prompt_tokens': 5, 'completion_tokens': 2, 'total_tokens': 7},
        }

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        messages = [{'role': 'user', 'content': 'test'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            result = await ds.call_deepseek(messages, enable_thinking=True)

        assert result == '结果'

    @pytest.mark.asyncio
    async def test_fallback_to_reasoning_when_content_empty(self):
        """content 为空时自动使用 reasoning_content"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'choices': [{'message': {'content': '', 'reasoning_content': '这是思考过程'}}],
            'usage': {},
        }

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        messages = [{'role': 'user', 'content': 'test'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            result = await ds.call_deepseek(messages)

        assert result == '这是思考过程'

    @pytest.mark.asyncio
    async def test_http_error_raises_exception(self):
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = 'Internal Server Error'

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        messages = [{'role': 'user', 'content': 'test'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            with pytest.raises(Exception) as exc_info:
                await ds.call_deepseek(messages)

        assert '500' in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_network_error_raises(self):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.side_effect = Exception('Connection refused')

        messages = [{'role': 'user', 'content': 'test'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            with pytest.raises(Exception) as exc_info:
                await ds.call_deepseek(messages)

        assert 'Connection refused' in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_on_log_callback_is_called(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'choices': [{'message': {'content': 'ok'}}],
            'usage': {},
        }

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        log_calls = []

        def on_log(level, step, message, detail):
            log_calls.append((level, step, message))

        messages = [{'role': 'user', 'content': 'hi'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            await ds.call_deepseek(messages, on_log=on_log)

        assert len(log_calls) >= 5  # 请求前 3 条 + 响应 2 条
        assert any('>>>' in msg for _, _, msg in log_calls)
        assert any('<<<' in msg for _, _, msg in log_calls)

    @pytest.mark.asyncio
    async def test_call_label_in_request(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'choices': [{'message': {'content': 'ok'}}],
            'usage': {},
        }

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        log_calls = []

        def on_log(level, step, message, detail):
            log_calls.append(message)

        messages = [{'role': 'user', 'content': 'hi'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            await ds.call_deepseek(messages, on_log=on_log, call_label='自定义标签')

        assert any('自定义标签' in msg for msg in log_calls)

    @pytest.mark.asyncio
    async def test_missing_choices_handled_gracefully(self):
        """choices 为空数组时不崩溃"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'choices': [],
            'usage': {},
        }

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_response

        messages = [{'role': 'user', 'content': 'test'}]

        with patch('httpx.AsyncClient', return_value=mock_client):
            result = await ds.call_deepseek(messages)

        assert result == ''


# ============================================================
# 3. generate_script_with_llm 异步测试 (mock call_deepseek)
# ============================================================

FAKE_SCRIPT_JSON = json.dumps({
    'segments': [
        {'text': '凌晨五点，城市还没醒', 'emotion': '代入', 'durationSec': 3.0},
        {'text': '我已经爬上了50米高空', 'emotion': '心酸', 'durationSec': 3.5},
        {'text': '每天工作12小时，腿都是肿的', 'emotion': '压抑', 'durationSec': 3.0},
        {'text': '厕所？用瓶子和塑料袋解决', 'emotion': '震惊', 'durationSec': 3.0},
        {'text': '夏天驾驶舱温度超过50度', 'emotion': '冲击', 'durationSec': 3.0},
        {'text': '但我看过最多的日出', 'emotion': '温暖', 'durationSec': 3.0},
        {'text': '比任何人都多', 'emotion': '留白', 'durationSec': 2.5},
        {'text': '你愿意在高空生活一天吗', 'emotion': '思考', 'durationSec': 3.0},
    ],
})

FAKE_SCRIPT_JSON_WITH_NOISE = f'解释一下：{FAKE_SCRIPT_JSON}\n以上是生成的脚本。'


class TestGenerateScriptWithLLM:

    @pytest.mark.asyncio
    async def test_profession_from_top_level(self):
        profession_data = {
            'profession': '塔吊司机',
            'data': {
                'work_hours': '早6晚6',
                'income': '8000-12000',
                'pain_points': ['高空作业', '腿肿'],
                'warm_moment': '日出最美',
                'secrets': ['看工人偷懒'],
                'iconic_items': ['对讲机', '望远镜'],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            result = await ds.generate_script_with_llm(profession_data)

        assert result['profession'] == '塔吊司机'
        assert result['usedLLM'] is True
        assert result['model'] == 'deepseek-v4-pro'
        assert len(result['segments']) == 8

    @pytest.mark.asyncio
    async def test_profession_from_nested_data(self):
        """profession 在 data 里面也能提取"""
        profession_data = {
            'data': {
                'profession': '外卖骑手',
                'work_hours': '早6-凌晨2',
                'income': '5000-9000',
                'pain_points': ['恶劣天气'],
                'warm_moment': '客户说谢谢',
                'secrets': ['抄近道'],
                'iconic_items': ['头盔', '保温箱'],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            result = await ds.generate_script_with_llm(profession_data)

        assert result['profession'] == '外卖骑手'

    @pytest.mark.asyncio
    async def test_unknown_profession_default(self):
        profession_data = {
            'data': {
                'work_hours': '未知',
                'income': '未知',
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            result = await ds.generate_script_with_llm(profession_data)

        assert result['profession'] == '未知职业'

    @pytest.mark.asyncio
    async def test_segment_fields_populated(self):
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            result = await ds.generate_script_with_llm(profession_data)

        seg = result['segments'][0]
        assert seg['index'] == 1
        assert seg['startTime'] == 0.0
        assert seg['endTime'] == 3.0
        assert 'emotion' in seg
        assert 'emotionScore' in seg
        assert seg['rhythm'] in ('快', '中', '慢')
        assert seg['charCount'] == len(seg['text'])

    @pytest.mark.asyncio
    async def test_total_duration_calculated(self):
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            result = await ds.generate_script_with_llm(profession_data)

        expected_duration = 3.0 + 3.5 + 3.0 + 3.0 + 3.0 + 3.0 + 2.5 + 3.0
        assert result['totalDuration'] == round(expected_duration, 1)

    @pytest.mark.asyncio
    async def test_rhythm_classification(self):
        """<=10 → 快, 11-18 → 中, >18 → 慢"""
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        segs = {
            'segments': [
                {'text': '八个字八个字八字', 'emotion': '中性', 'durationSec': 2.0},
                {'text': '十五个字的文案测试用例', 'emotion': '中性', 'durationSec': 2.0},
                {'text': '这是一个多于十八个汉字的非常长的超长文案文本', 'emotion': '中性', 'durationSec': 2.0},
            ],
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = json.dumps(segs, ensure_ascii=False)
            result = await ds.generate_script_with_llm(profession_data)

        assert result['segments'][0]['rhythm'] == '快', f'got {result["segments"][0]["rhythm"]} for {len(segs["segments"][0]["text"])} chars'
        assert result['segments'][1]['rhythm'] == '中', f'got {result["segments"][1]["rhythm"]} for {len(segs["segments"][1]["text"])} chars'
        assert result['segments'][2]['rhythm'] == '慢', f'got {result["segments"][2]["rhythm"]} for {len(segs["segments"][2]["text"])} chars'

    @pytest.mark.asyncio
    async def test_retry_on_json_parse_failure(self):
        """第一次返回非 JSON → 重试；第二次成功"""
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = [
                '这不是 JSON，只是一段随便说的话。没有花括号。',
                FAKE_SCRIPT_JSON,
            ]
            result = await ds.generate_script_with_llm(profession_data)

        assert mock_call.call_count == 2
        assert len(result['segments']) == 8

    @pytest.mark.asyncio
    async def test_retry_on_llm_error(self):
        """call_deepseek 抛异常 → 重试 → 成功"""
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = [
                Exception('API 暂时不可用'),
                FAKE_SCRIPT_JSON,
            ]
            result = await ds.generate_script_with_llm(profession_data)

        assert mock_call.call_count == 2
        assert len(result['segments']) == 8

    @pytest.mark.asyncio
    async def test_all_three_attempts_fail_raises(self):
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = [Exception('失败1'), Exception('失败2'), Exception('失败3')]
            with pytest.raises(Exception) as exc_info:
                await ds.generate_script_with_llm(profession_data)

        assert mock_call.call_count == 3

    @pytest.mark.asyncio
    async def test_json_with_extra_text_parsed(self):
        """DeepSeek 返回内容前后有额外文字（如 markdown 代码块标记），仍能解析 JSON"""
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON_WITH_NOISE
            result = await ds.generate_script_with_llm(profession_data)

        assert len(result['segments']) == 8

    @pytest.mark.asyncio
    async def testempty_segments_raises(self):
        """segments 为空数组也应该抛异常"""
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '', 'income': '',
                'pain_points': [], 'warm_moment': '',
                'secrets': [], 'iconic_items': [],
            },
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = [
                json.dumps({'segments': []}),
                json.dumps({'segments': []}),
                json.dumps({'segments': []}),
            ]
            with pytest.raises(Exception) as exc_info:
                await ds.generate_script_with_llm(profession_data)

        assert '未能生成有效脚本' in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_on_log_callback_for_script_generation(self):
        profession_data = {
            'profession': '测试',
            'data': {
                'work_hours': '9-5', 'income': '5000',
                'pain_points': ['累', '苦'], 'warm_moment': '谢谢',
                'secrets': ['秘密'], 'iconic_items': ['工具'],
            },
        }

        def on_log(level, step, message, detail):
            pass

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            await ds.generate_script_with_llm(profession_data, on_log=on_log)

        assert mock_call.call_args[1]['on_log'] is on_log

    @pytest.mark.asyncio
    async def test_missing_all_fields_produces_script(self):
        """缺失所有可选字段时不应崩溃"""
        profession_data = {
            'data': {},
        }

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = FAKE_SCRIPT_JSON
            result = await ds.generate_script_with_llm(profession_data)

        assert result['profession'] == '未知职业'
        assert len(result['segments']) == 8


# ============================================================
# 4. generate_image_prompt_with_llm 异步测试
# ============================================================

class TestGenerateImagePrompt:

    @pytest.mark.asyncio
    async def test_returns_stripped_prompt(self):
        segment = {'text': '凌晨五点，城市还没醒', 'emotion': '代入'}

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = '  一个测试提示词  '
            result = await ds.generate_image_prompt_with_llm(
                segment, '塔吊司机', 'documentary', index=1
            )

        assert result == '一个测试提示词'

    @pytest.mark.asyncio
    async def test_different_visual_styles(self):
        segment = {'text': '测试文案', 'emotion': '温暖'}

        for style in ('documentary', 'cinematic', 'illustration'):
            with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
                mock_call.return_value = style
                result = await ds.generate_image_prompt_with_llm(
                    segment, '测试职业', style
                )
                assert result == style

    @pytest.mark.asyncio
    async def test_unknown_style_falls_back_to_documentary(self):
        segment = {'text': '测试文案', 'emotion': '温暖'}

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = '纪实风格提示词'
            result = await ds.generate_image_prompt_with_llm(
                segment, '测试职业', 'unknown_style'  # 不存在的风格
            )

        assert result == '纪实风格提示词'

    @pytest.mark.asyncio
    async def test_passes_correct_params_to_call_deepseek(self):
        segment = {'text': '测试文案', 'emotion': '思考'}

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = 'test prompt'
            await ds.generate_image_prompt_with_llm(
                segment, '外卖骑手', 'cinematic', index=5
            )

        call_kwargs = mock_call.call_args
        assert call_kwargs[1]['temperature'] == 0.9
        assert call_kwargs[1]['max_tokens'] == 300
        assert call_kwargs[1]['enable_thinking'] is False
        assert '提示词#5' in call_kwargs[1]['call_label']

    @pytest.mark.asyncio
    async def test_on_log_passed_through(self):
        segment = {'text': '测试', 'emotion': '好奇'}

        def on_log(level, step, message, detail):
            pass

        with patch.object(ds, 'call_deepseek', new_callable=AsyncMock) as mock_call:
            mock_call.return_value = 'prompt'
            await ds.generate_image_prompt_with_llm(
                segment, '职业', 'documentary', on_log=on_log
            )

        assert mock_call.call_args[1]['on_log'] is on_log
