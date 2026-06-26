import re
import json
from pathlib import Path
from .deepseek_service import call_deepseek


def parse_copywriting(transcript, duration):
    lines = [l.strip() for l in transcript.split('\n') if l.strip()]
    total_seconds = duration or 60

    time_per_line = total_seconds / len(lines)
    segments = []

    for index, line in enumerate(lines):
        start_time = index * time_per_line
        end_time = start_time + time_per_line

        emotion = '中性'
        emotion_score = 5

        if '？' in line or '?' in line or '竟然' in line or '你没想到' in line:
            emotion = '悬念/好奇'
            emotion_score = 7
        if '凌晨' in line or '深夜' in line or '累' in line or '哭' in line:
            emotion = '代入/压抑'
            emotion_score = 3
        if '温暖' in line or '谢谢' in line or '眼泪' in line or '妈妈' in line:
            emotion = '温暖/感动'
            emotion_score = 8
        if '每秒' in line or '不到' in line or (re.search(r'\d+', line) and '凌晨' not in line):
            emotion = '震惊/冲击'
            emotion_score = 9

        rhythm = '中'
        char_count = len(line)
        if char_count <= 8:
            rhythm = '快'
        if char_count >= 18:
            rhythm = '慢'

        segments.append({
            'index': index + 1,
            'startTime': round(start_time, 1),
            'endTime': round(end_time, 1),
            'text': line.strip(),
            'emotion': emotion,
            'emotionScore': emotion_score,
            'rhythm': rhythm,
            'charCount': char_count
        })

    return segments


def analyze_structure(segments, total_duration):
    total = total_duration or 60
    hook_end = 5
    body_end = total - 7

    hook = [s for s in segments if s['endTime'] <= hook_end]
    ending = [s for s in segments if s['startTime'] >= body_end]
    body = [s for s in segments if s['startTime'] > hook_end and s['endTime'] < body_end]

    body_part1 = body[:max(1, (len(body) + 1) // 2)]
    body_part2 = body[max(1, (len(body) + 1) // 2):]

    return {
        'hook': {
            'duration': f'0-{hook_end}秒',
            'pattern': ' | '.join(s['text'] for s in hook),
            'emotion': hook[0]['emotion'] if hook else '未知',
            'visual': '特写+强烈对比色调/数字冲击'
        },
        'body': {
            'part1': {
                'duration': f'{hook_end}-{int(total * 0.4)}秒',
                'pattern': ' | '.join(s['text'] for s in body_part1),
                'emotion': body_part1[0]['emotion'] if body_part1 else '代入',
                'visual': '环境全景+人物剪影/中景'
            },
            'part2': {
                'duration': f'{int(total * 0.4)}-{body_end}秒',
                'pattern': ' | '.join(s['text'] for s in body_part2),
                'emotion': body_part2[-1]['emotion'] if body_part2 else '共鸣',
                'visual': '特写手部/面部+环境虚化'
            }
        },
        'ending': {
            'duration': f'{body_end}-{total}秒',
            'pattern': ' | '.join(s['text'] for s in ending),
            'emotion': '温暖/唏嘘/思考',
            'visual': '背影/空镜/夕阳/暗调'
        }
    }


def extract_template(segments, total_duration):
    structure = analyze_structure(segments, total_duration)

    return {
        'template_name': '人生副本视频模板V1',
        'duration': f'{total_duration or 60}秒',
        'structure': structure,
        'copywriting_rules': [
            '每句不超过15个字',
            '每15秒必须出现1个具体数字',
            '每30秒必须出现1个反常识细节',
            '结尾必须是问句或半句话',
            '钩子前3秒要用悬念或数字冲击'
        ],
        'visual_rules': {
            'total_images': 18,
            'display_duration': '3-4秒/张',
            'transition': '轻微缩放或淡入淡出',
            'tone': {
                'dawn': '冷蓝色调',
                'noon': '暖黄色调',
                'night': '暗紫色调'
            },
            'composition': '特写30% + 中景40% + 全景30%'
        },
        'audio_rules': {
            'bgm': '抒情钢琴或轻电子，音量20%',
            'voice': '温暖男声或知性女声，语速每分钟220字',
            'sound_effects': '仅在转场和强调时使用'
        },
        'segments': segments
    }


def generate_improvements(segments, duration):
    strengths = []
    improvements = []

    has_hook = any(
        s['startTime'] <= 5 and ('？' in s['text'] or '?' in s['text'] or s['emotion'] == '震惊/冲击')
        for s in segments
    )
    has_number = any(re.search(r'\d+', s['text']) for s in segments)
    has_question_end = len(segments) > 0 and (
        '？' in segments[-1]['text'] or '?' in segments[-1]['text']
    )

    if has_hook:
        strengths.append('钩子设计有力，开场抓人')
    else:
        improvements.append('建议强化钩子设计，前3秒增加悬念或数字冲击')

    if has_number:
        strengths.append('文案中包含具体数字，增强真实感')
    else:
        improvements.append('建议在文案中插入具体数字，增加可信度')

    if has_question_end:
        strengths.append('结尾提问留白，促进互动')
    else:
        improvements.append('建议结尾使用问句，增加评论区互动')

    avg_length = sum(s['charCount'] for s in segments) / len(segments) if segments else 0
    if avg_length <= 15:
        strengths.append('文案简洁有力，符合短视频阅读习惯')
    else:
        improvements.append('部分文案偏长，建议控制在15字以内')

    has_contrast = any('不是' in s['text'] or '其实是' in s['text'] for s in segments)
    if has_contrast:
        strengths.append('运用反差手法，增强戏剧性')

    return {'strengths': strengths[:3], 'improvements': improvements[:2]}


async def deep_analyze(transcript, duration, frame_descriptions, on_log=None):
    def log(level, step, message, detail=None):
        if on_log:
            on_log(level, step, message, detail)

    log('info', 'analyze', '调用 DeepSeek 深度分析视频文案...', {'transcriptLength': len(transcript)})

    system_prompt = '''你是一位专业的短视频分析专家。分析给定的短视频文案，输出JSON格式的结构分析。

输出格式（严格JSON）：
{
  "structure": {
    "hook": { "summary": "钩子核心手法", "strength": "强/中/弱", "technique": "用了什么技巧" },
    "body": { "flow": "叙事流描述", "turning_point": "转折点位置", "emotional_curve": "情绪变化轨迹" },
    "ending": { "summary": "结尾手法", "cta_type": "提问/留白/反转/其他" }
  },
  "emotions": [{ "lineIndex": 从1开始, "text": "原文", "emotion": "情绪标签", "score": 1-10分 }],
  "visual_suggestions": [{ "lineIndex": 从1开始, "scene": "建议画面", "camera": "镜头建议", "tone": "色调" }],
  "improvements": { "strengths": ["优点1", "优点2", "优点3"], "weaknesses": ["可改进1", "可改进2"] },
  "reusable_patterns": ["可复用的创作模式1", "模式2"],
  "template_notes": "这个视频模板的核心特点总结（50字以内）"
}

情绪标签可选：好奇/震惊、代入、心酸、压抑、共鸣、揭秘、冲击、思考、温暖、留白
镜头建议可选：特写、中景、全景、低角度、俯拍、跟拍
色调可选：冷蓝、暖黄、暗紫、自然光、高对比、低饱和'''

    lines_count = len([l for l in transcript.split('\n') if l.strip()])

    frame_text = ''
    if frame_descriptions and len(frame_descriptions) > 0:
        frame_text = '关键帧描述：\n' + '\n'.join(frame_descriptions[:10])

    user_prompt = f'分析以下短视频文案（{duration or 60}秒，共{lines_count}句）：\n\n{transcript}\n\n{frame_text}\n\n请输出JSON格式的分析结果。'

    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_prompt},
    ]

    result = None
    for attempt in range(2):
        try:
            if attempt > 0:
                log('warn', 'analyze', '深度分析重试...', None)
            raw = await call_deepseek(messages, temperature=0.5, max_tokens=3000,
                                      on_log=on_log, call_label='视频分析',
                                      enable_thinking=True)
            json_match = re.search(r'\{[\s\S]*\}', raw)
            if json_match:
                result = json.loads(json_match.group(0))
                break
            log('warn', 'analyze', 'JSON解析失败，重试...', {'rawSnippet': raw[:200]})
        except Exception as e:
            log('warn', 'analyze', f'深度分析失败(尝试{attempt + 1}/2): {str(e)}', None)
            if attempt == 1:
                log('warn', 'analyze', '回退到规则分析模式', None)
                return None

    if result:
        emotions_count = len(result.get('emotions', []))
        patterns_count = len(result.get('reusable_patterns', []))
        log('success', 'analyze',
            f'深度分析完成: {emotions_count} 情绪点, {patterns_count} 可复用模式',
            {
                'templateNotes': result.get('template_notes'),
                'hookTechnique': (result.get('structure') or {}).get('hook', {}).get('technique'),
            })

    return result


def merge_analysis(base, deep):
    if not deep:
        return base

    if deep.get('emotions') and len(deep['emotions']) > 0:
        base['segments'] = [
            {**seg, **({'emotion': match['emotion'], 'emotionScore': match['score']}
                       if (match := next((e for e in deep['emotions'] if e.get('lineIndex') == i + 1), None))
                       else {})}
            for i, seg in enumerate(base['segments'])
        ]

    improvements = {
        'strengths': deep.get('improvements', {}).get('strengths', base['improvements']['strengths']),
        'improvements': deep.get('improvements', {}).get('weaknesses', base['improvements']['improvements']),
    }

    if deep.get('template_notes'):
        base['template']['copywriting_rules'].append(f"模版洞察: {deep['template_notes']}")

    if deep.get('reusable_patterns') and len(deep['reusable_patterns']) > 0:
        deep_analysis = {
            'patterns': deep['reusable_patterns'],
            'templateNotes': deep.get('template_notes'),
            'hookTechnique': (deep.get('structure') or {}).get('hook', {}).get('technique'),
            'emotionalCurve': (deep.get('structure') or {}).get('body', {}).get('emotional_curve'),
        }
        base['deepAnalysis'] = deep_analysis

        if deep.get('visual_suggestions') and len(deep['visual_suggestions']) > 0:
            deep_analysis['visuals'] = [
                {'lineIndex': v.get('lineIndex'), 'scene': v.get('scene'),
                 'camera': v.get('camera'), 'tone': v.get('tone')}
                for v in deep['visual_suggestions']
            ]

    return {**base, 'improvements': improvements}


async def analyze_from_text(transcript, keyframe_descriptions=None, duration=None, on_log=None):
    def log(level, step, message, detail=None):
        if on_log:
            on_log(level, step, message, detail)

    segments = parse_copywriting(transcript, duration)
    structure = analyze_structure(segments, duration)
    template = extract_template(segments, duration)
    improvements = generate_improvements(segments, duration)

    dominant = get_dominant_emotion(segments)
    log('info', 'analyze',
        f'规则分析完成: {len(segments)}段, 主导情绪: {dominant}',
        {'totalSegments': len(segments), 'dominantEmotion': dominant})

    avg_score = sum(s['emotionScore'] for s in segments) / len(segments) if segments else 0

    return {
        'segments': segments,
        'structure': structure,
        'template': template,
        'visualAnalysis': keyframe_descriptions or [],
        'improvements': improvements,
        'summary': {
            'totalSegments': len(segments),
            'totalDuration': duration or 60,
            'averageEmotionScore': round(avg_score, 1),
            'dominantEmotion': dominant
        },
        'deepAnalysis': None,
    }


async def full_analysis(transcript, keyframe_descriptions=None, bgm_style='抒情钢琴/轻电子',
                        voice_style='温暖男声', duration=60, on_log=None):
    def log(level, step, message, detail=None):
        if on_log:
            on_log(level, step, message, detail)

    lines = [l for l in transcript.split('\n') if l.strip()]
    log('info', 'analyze',
        f'开始视频分析: {duration or 60}秒, {len(lines)}句文案',
        {'duration': duration, 'lines': len(lines),
         'hasFrames': bool(keyframe_descriptions and len(keyframe_descriptions) > 0)})

    base_analysis = await analyze_from_text(transcript, keyframe_descriptions, duration, log)

    log('info', 'analyze', '调用 DeepSeek 深度分析...', None)
    deep_result = await deep_analyze(transcript, duration, keyframe_descriptions, log)

    merged = merge_analysis(base_analysis, deep_result)

    audio_analysis = {
        'bgm': bgm_style or '抒情钢琴/轻电子',
        'voice': voice_style or '温暖男声',
        'voiceSpeed': '每分钟220字',
        'bgmVolume': '20%',
        'soundEffectUsage': '转场处使用轻微嗖声，强调处使用叮声'
    }

    visual_mapping = []
    for seg in merged['segments']:
        idx = seg['index'] - 1
        visual_style = (
            keyframe_descriptions[idx]
            if keyframe_descriptions and idx < len(keyframe_descriptions)
            else generate_default_visual(seg)
        )
        visual_mapping.append({
            'segmentIndex': seg['index'],
            'timeRange': f"{seg['startTime']}-{seg['endTime']}秒",
            'text': seg['text'],
            'visual': visual_style,
            'emotion': seg['emotion']
        })

    mode = 'deep' if merged.get('deepAnalysis') else 'rule'
    log('success', 'analyze',
        f"分析完成: {mode}模式, {len(merged['segments'])}段, 情绪值{merged['summary']['averageEmotionScore']}",
        {'mode': mode, 'patterns': (merged.get('deepAnalysis') or {}).get('patterns')})

    return {**merged, 'audioAnalysis': audio_analysis, 'visualMapping': visual_mapping}


def get_dominant_emotion(segments):
    emotions = {}
    for s in segments:
        emotions[s['emotion']] = emotions.get(s['emotion'], 0) + 1
    sorted_emotions = sorted(emotions.items(), key=lambda x: x[1], reverse=True)
    return sorted_emotions[0][0] if sorted_emotions else '中性'


def generate_default_visual(segment):
    emotion = segment['emotion']
    if emotion == '震惊/冲击':
        return '特写镜头，高对比度，数字元素突出'
    if emotion == '代入/压抑':
        return '环境全景，人物背影，低饱和度冷色调'
    if emotion == '温暖/感动':
        return '人物中景，暖光，浅景深，柔和色调'
    if emotion == '悬念/好奇':
        return '局部特写，暗调，留白构图'
    return '中景，自然光，纪实风格'


async def extract_template_from_transcript(transcript):
    segments = parse_copywriting(transcript, 60)
    return extract_template(segments, 60)
