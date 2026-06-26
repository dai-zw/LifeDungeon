"""
记忆模块 - 提供缓存记忆、长期记忆和风格方案管理

目录结构:
  memory/
    cache/                  # 缓存记忆：相同职业+风格的中间结果
    long_term/              # 长期记忆：成功视频的完整产出
      index.json            # 长期记忆索引
    styles/                 # 风格方案
      default.json          # 默认风格
      {自定义}.json          # 用户自定义风格
"""
import json
import time
import uuid
import shutil
from pathlib import Path
from datetime import datetime
from .logger import get_logger

_log = get_logger(__name__)

MEMORY_DIR = Path(__file__).resolve().parent.parent / 'memory'
CACHE_DIR = MEMORY_DIR / 'cache'
LONG_TERM_DIR = MEMORY_DIR / 'long_term'
STYLES_DIR = MEMORY_DIR / 'styles'

# ─── 初始化目录 ────────────────────────────────────────────
for _d in [CACHE_DIR, LONG_TERM_DIR, STYLES_DIR]:
    _d.mkdir(parents=True, exist_ok=True)


# ═══════════════════════════════════════════════════════════════
# 第一部分：缓存记忆（相同内容避免重复生成）
# ═══════════════════════════════════════════════════════════════

def _cache_key(profession: str, visual_style: str) -> str:
    """生成缓存 key，去掉空格和标点"""
    key = f"{profession}_{visual_style}".strip().lower()
    key = key.replace(' ', '_').replace('/', '_').replace('\\', '_')
    return key


def _cache_path(profession: str, visual_style: str) -> Path:
    return CACHE_DIR / f'{_cache_key(profession, visual_style)}.json'


def load_cache(profession: str, visual_style: str) -> dict | None:
    """读取缓存，返回 None 表示无缓存"""
    path = _cache_path(profession, visual_style)
    if not path.exists():
        return None
    try:
        cache = json.loads(path.read_text(encoding='utf-8'))
        age_hours = (time.time() - cache.get('cachedAt', 0)) / 3600
        if age_hours > 720:  # 30天过期
            path.unlink(missing_ok=True)
            return None
        _log.info(f'[记忆] 命中缓存 {profession}/{visual_style} (已缓存{age_hours:.1f}h)')
        return cache
    except Exception as e:
        _log.warning(f'[记忆] 缓存读取失败: {e}')
        path.unlink(missing_ok=True)
        return None


def save_cache(profession: str, visual_style: str, data: dict):
    """保存中间结果到缓存"""
    path = _cache_path(profession, visual_style)
    data['cachedAt'] = time.time()
    data['profession'] = profession
    data['visualStyle'] = visual_style
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    _log.info(f'[记忆] 已缓存 {profession}/{visual_style}')


def list_cache() -> list[dict]:
    """列出所有缓存"""
    items = []
    for p in sorted(CACHE_DIR.glob('*.json')):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
            items.append({
                'profession': d.get('profession', ''),
                'visualStyle': d.get('visualStyle', ''),
                'cachedAt': d.get('cachedAt', 0),
                'segmentsCount': len(d.get('script', {}).get('segments', [])),
            })
        except Exception:
            pass
    return sorted(items, key=lambda x: x['cachedAt'], reverse=True)


def delete_cache(profession: str, visual_style: str) -> bool:
    path = _cache_path(profession, visual_style)
    if path.exists():
        path.unlink()
        return True
    return False


def clear_all_cache():
    for p in CACHE_DIR.glob('*.json'):
        p.unlink(missing_ok=True)


# ═══════════════════════════════════════════════════════════════
# 第二部分：长期记忆（成功视频作为跨职业风格参考）
# ═══════════════════════════════════════════════════════════════

INDEX_PATH = LONG_TERM_DIR / 'index.json'


def _load_index() -> dict:
    if INDEX_PATH.exists():
        try:
            return json.loads(INDEX_PATH.read_text(encoding='utf-8'))
        except Exception:
            pass
    return {'entries': []}


def _save_index(index: dict):
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')


def save_long_term_memory(job: dict, script: dict, image_prompts: list[str],
                          image_results: list[dict], audio_result: dict | None,
                          video_result: dict | None, result_summary: dict | None):
    """
    保存一次成功的视频生成为长期记忆。
    """
    memory_id = f"mem_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    profession = job.get('profession', '未知')
    visual_style = job.get('visualStyle', 'documentary')

    # 构造各模块快照
    memory_entry = {
        'id': memory_id,
        'profession': profession,
        'visualStyle': visual_style,
        'createdAt': datetime.now().isoformat(),
        'timestamp': time.time(),

        # 模块1: 职业数据
        'module_script': {
            'totalDuration': script.get('totalDuration', 0),
            'segmentCount': len(script.get('segments', [])),
            'segments': [
                {
                    'text': s['text'],
                    'emotion': s['emotion'],
                    'durationSec': s['durationSec'],
                    'rhythm': s.get('rhythm', '中'),
                    'charCount': s.get('charCount', len(s['text'])),
                }
                for s in script.get('segments', [])
            ],
        },

        # 模块2: 图片提示词
        'module_prompts': {
            'count': len(image_prompts),
            'prompts': image_prompts,
        },

        # 模块3: 图片生成结果
        'module_images': {
            'count': len(image_results),
            'files': [r.get('fileName', '') for r in image_results if r],
        },

        # 模块4: 配音
        'module_tts': {
            'hasAudio': audio_result is not None,
            'size': audio_result.get('size', 0) if audio_result else 0,
        } if audio_result else None,

        # 模块5: 视频合成
        'module_video': {
            'hasVideo': video_result is not None,
            'duration': video_result.get('duration', 0) if video_result else 0,
        } if video_result else None,

        # 风格特征提取
        'style_features': _extract_style_features(script, image_prompts, visual_style),
    }

    # 保存详情文件
    detail_path = LONG_TERM_DIR / f'{memory_id}.json'
    detail_path.write_text(json.dumps(memory_entry, ensure_ascii=False, indent=2), encoding='utf-8')

    # 更新索引
    index = _load_index()
    # 精简索引条目
    index['entries'].append({
        'id': memory_id,
        'profession': profession,
        'visualStyle': visual_style,
        'createdAt': memory_entry['createdAt'],
        'segmentCount': memory_entry['module_script']['segmentCount'],
        'duration': memory_entry['module_script']['totalDuration'],
        'imageCount': len(image_results),
    })
    # 最多保留 50 条
    if len(index['entries']) > 50:
        # 删除最旧的
        oldest = index['entries'][:-50]
        for entry in oldest:
            old_path = LONG_TERM_DIR / f"{entry['id']}.json"
            old_path.unlink(missing_ok=True)
        index['entries'] = index['entries'][-50:]

    _save_index(index)
    _log.success(f'[记忆] 长期记忆已保存 id={memory_id} 职业={profession}')


def _extract_style_features(script: dict, image_prompts: list[str], visual_style: str) -> dict:
    """从一次成功的生成中提取风格特征"""
    segments = script.get('segments', [])
    if not segments:
        return {}

    # 节奏特征
    rhythms = [s.get('rhythm', '中') for s in segments]
    rhythm_fast = rhythms.count('快')
    rhythm_slow = rhythms.count('慢')
    rhythm_mid = len(rhythms) - rhythm_fast - rhythm_slow

    # 情绪分布
    emotions = [s.get('emotion', '') for s in segments]
    from collections import Counter
    emotion_dist = dict(Counter(emotions))

    # 句子长度分布
    lengths = [s.get('charCount', len(s.get('text', ''))) for s in segments]
    avg_length = sum(lengths) / len(lengths) if lengths else 0

    # 提示词特征提取（关键词频率）
    prompt_keywords = []
    for p in image_prompts:
        for kw in ['纪实', '电影', '插画', '温暖', '冷峻', '光影', '柔光', '街拍',
                    '特写', '全景', '逆光', '蓝调', '暖调', '黑白', '高对比', '低饱和']:
            if kw in p:
                prompt_keywords.append(kw)

    return {
        'visualStyle': visual_style,
        'avgTextLength': round(avg_length, 1),
        'rhythmDistribution': {'快': rhythm_fast, '中': rhythm_mid, '慢': rhythm_slow},
        'emotionDistribution': emotion_dist,
        'totalSegments': len(segments),
        'totalDuration': script.get('totalDuration', 0),
        'promptKeywords': dict(Counter(prompt_keywords)),
    }


def get_style_reference(visual_style: str = None, limit: int = 5) -> dict:
    """
    获取指定风格（或所有风格）的长期记忆作为参考。
    返回：风格特征摘要 + 样例脚本结构 + 样例提示词
    """
    index = _load_index()
    entries = index.get('entries', [])

    if visual_style:
        entries = [e for e in entries if e.get('visualStyle') == visual_style]

    entries = sorted(entries, key=lambda x: x.get('createdAt', ''), reverse=True)[:limit]

    references = []
    for entry in entries:
        detail_path = LONG_TERM_DIR / f"{entry['id']}.json"
        if detail_path.exists():
            try:
                detail = json.loads(detail_path.read_text(encoding='utf-8'))
                references.append({
                    'profession': entry.get('profession'),
                    'visualStyle': entry.get('visualStyle'),
                    'createdAt': entry.get('createdAt'),
                    'segments': detail.get('module_script', {}).get('segments', [])[:3],
                    'samplePrompts': (detail.get('module_prompts', {}).get('prompts', []) or [])[:2],
                    'styleFeatures': detail.get('style_features', {}),
                })
            except Exception:
                pass

    # 汇总风格特征
    all_features = [r.get('styleFeatures', {}) for r in references if r.get('styleFeatures')]

    summary = {}
    if all_features:
        # 平均文案长度
        avg_lens = [f.get('avgTextLength', 0) for f in all_features if f.get('avgTextLength')]
        summary['avgTextLength'] = round(sum(avg_lens) / len(avg_lens), 1) if avg_lens else 0

        # 节奏偏好
        rhythm_counts = {'快': 0, '中': 0, '慢': 0}
        for f in all_features:
            rdist = f.get('rhythmDistribution', {})
            for k in rhythm_counts:
                rhythm_counts[k] += rdist.get(k, 0)
        total_rhythm = sum(rhythm_counts.values()) or 1
        summary['rhythmPreference'] = {k: round(v / total_rhythm, 2) for k, v in rhythm_counts.items()}

        # 情绪偏好
        from collections import Counter
        all_emotions = Counter()
        for f in all_features:
            for emo, cnt in f.get('emotionDistribution', {}).items():
                all_emotions[emo] += cnt
        summary['topEmotions'] = [{'emotion': k, 'count': v}
                                  for k, v in all_emotions.most_common(5)]

    return {
        'visualStyle': visual_style or 'all',
        'referenceCount': len(references),
        'styleSummary': summary,
        'references': references,
    }


def list_long_term_memories(visual_style: str = None) -> list[dict]:
    index = _load_index()
    entries = index.get('entries', [])
    if visual_style:
        entries = [e for e in entries if e.get('visualStyle') == visual_style]
    return sorted(entries, key=lambda x: x.get('createdAt', ''), reverse=True)


def delete_long_term_memory(memory_id: str) -> bool:
    detail_path = LONG_TERM_DIR / f'{memory_id}.json'
    deleted = False
    if detail_path.exists():
        detail_path.unlink()
        deleted = True

    index = _load_index()
    index['entries'] = [e for e in index.get('entries', []) if e['id'] != memory_id]
    _save_index(index)
    return deleted or (memory_id not in str(index))


def inject_style_context(style_features: dict) -> str:
    """
    将长期记忆中的风格特征转化为 LLM 提示词上下文。
    供 generate_script_with_llm / generate_image_prompt_with_llm 调用。
    """
    if not style_features:
        return ''

    parts = ['\n【风格一致性要求 - 请参考以下历史成功案例的风格特征】\n']

    avg_len = style_features.get('avgTextLength', 0)
    if avg_len:
        parts.append(f'- 文案句子平均长度: {avg_len}字')

    rhythm = style_features.get('rhythmPreference', {})
    if rhythm:
        dominant = max(rhythm, key=rhythm.get)
        parts.append(f'- 节奏偏好: 以「{dominant}」节奏为主（快{rhythm.get("快",0):.0%} / 中{rhythm.get("中",0):.0%} / 慢{rhythm.get("慢",0):.0%}）')

    top_emotions = style_features.get('topEmotions', [])
    if top_emotions:
        emotion_str = ' → '.join([f"{e['emotion']}" for e in top_emotions[:3]])
        parts.append(f'- 情绪曲线偏好: {emotion_str}')

    parts.append('\n请在当前创作中保持以上风格特征的一致性。\n')
    return '\n'.join(parts)


# ═══════════════════════════════════════════════════════════════
# 第三部分：风格方案管理
# ═══════════════════════════════════════════════════════════════

DEFAULT_STYLE_PROFILES = {
    'documentary': {
        'name': '纪实摄影',
        'description': '真实自然光线，画面有呼吸感，冷峻客观的纪录片风格',
        'visualStyle': 'documentary',
        'tts': {'voice': 'longanyang', 'speed': 1.0, 'volume': 50},
        'image': {'model': 'wan2.6-t2i', 'size': '960*1696',
                  'styleDesc': '纪实摄影风格，真实自然光线，画面有呼吸感'},
        'script': {'temperature': 0.8, 'sentenceMaxLen': 18, 'totalSegments': (8, 12),
                   'structure': '钩子→铺垫→细节冲击→高潮→结尾',
                   'mood': '冷峻中带温暖'},
        'prompt': {'temperature': 0.9, 'maxTokens': 300,
                   'keywords': ['纪实', '自然光', '真实', '街拍', '特写']},
        'music': {'genre': 'ambient_piano', 'bpm': 70, 'mood': 'contemplative'},
    },
    'cinematic': {
        'name': '电影感',
        'description': '戏剧性光影，高对比度，氛围感强，电影级画面',
        'visualStyle': 'cinematic',
        'tts': {'voice': 'longanyang', 'speed': 0.9, 'volume': 55},
        'image': {'model': 'wan2.6-t2i', 'size': '960*1696',
                  'styleDesc': '电影感画面，戏剧性光影，高对比度，氛围感强'},
        'script': {'temperature': 0.85, 'sentenceMaxLen': 16, 'totalSegments': (10, 14),
                   'structure': '悬念→铺垫→冲突→高潮→留白',
                   'mood': '戏剧张力'},
        'prompt': {'temperature': 1.0, 'maxTokens': 350,
                   'keywords': ['电影', '光影', '高对比', '氛围', '逆光', '景深']},
        'music': {'genre': 'cinematic_epic', 'bpm': 85, 'mood': 'dramatic'},
    },
    'illustration': {
        'name': '插画风格',
        'description': '温暖治愈插画风格，柔光，低饱和度，手绘质感',
        'visualStyle': 'illustration',
        'tts': {'voice': 'longanyang', 'speed': 1.1, 'volume': 45},
        'image': {'model': 'wan2.6-t2i', 'size': '960*1696',
                  'styleDesc': '温暖治愈插画风格，柔光，低饱和度，手绘质感'},
        'script': {'temperature': 0.75, 'sentenceMaxLen': 20, 'totalSegments': (8, 10),
                   'structure': '引入→日常→温暖瞬间→升华→结尾',
                   'mood': '温暖治愈'},
        'prompt': {'temperature': 0.8, 'maxTokens': 250,
                   'keywords': ['插画', '温暖', '柔光', '低饱和', '手绘', '治愈']},
        'music': {'genre': 'lofi_chill', 'bpm': 65, 'mood': 'warm'},
    },
}


def _ensure_default_styles():
    """确保默认风格文件存在"""
    for style_id, profile in DEFAULT_STYLE_PROFILES.items():
        path = STYLES_DIR / f'{style_id}.json'
        if not path.exists():
            path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
            _log.info(f'[风格] 创建默认风格: {style_id}')


_ensure_default_styles()


def get_style_profile(style_id: str) -> dict:
    """读取风格方案。文件版本优先于内存版本"""
    path = STYLES_DIR / f'{style_id}.json'
    if path.exists():
        try:
            file_profile = json.loads(path.read_text(encoding='utf-8'))
            # 融合内存默认值作为 fallback
            builtin = DEFAULT_STYLE_PROFILES.get(style_id, {})
            merged = {**builtin, **file_profile}
            return merged
        except Exception:
            pass
    return DEFAULT_STYLE_PROFILES.get(style_id, DEFAULT_STYLE_PROFILES.get('life_copy', {})).copy()


def list_style_profiles() -> list[dict]:
    """列出所有风格方案"""
    profiles = []
    for p in sorted(STYLES_DIR.glob('*.json')):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
            profiles.append({
                'id': p.stem,
                'name': d.get('name', p.stem),
                'description': d.get('description', ''),
                'isBuiltin': p.stem in DEFAULT_STYLE_PROFILES,
            })
        except Exception:
            pass
    return profiles


def save_style_profile(style_id: str, profile: dict) -> bool:
    """保存/更新风格方案（不能覆盖内置风格）"""
    if style_id in DEFAULT_STYLE_PROFILES:
        return False
    path = STYLES_DIR / f'{style_id}.json'
    path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
    _log.info(f'[风格] 保存自定义风格: {style_id}')
    return True


def delete_style_profile(style_id: str) -> bool:
    """删除风格方案（不能删除内置风格）"""
    if style_id in DEFAULT_STYLE_PROFILES:
        return False
    path = STYLES_DIR / f'{style_id}.json'
    if path.exists():
        path.unlink()
        return True
    return False


def clone_style_profile(source_id: str, new_id: str, new_name: str) -> dict | None:
    """基于现有风格创建新风格"""
    source = get_style_profile(source_id)
    if not source:
        return None
    source['name'] = new_name
    source['visualStyle'] = new_id
    path = STYLES_DIR / f'{new_id}.json'
    path.write_text(json.dumps(source, ensure_ascii=False, indent=2), encoding='utf-8')
    _log.info(f'[风格] 克隆风格 {source_id} → {new_id}')
    return source


# ═══════════════════════════════════════════════════════════════
# 第四部分：综合接口
# ═══════════════════════════════════════════════════════════════

def get_memory_stats() -> dict:
    """获取记忆系统统计信息"""
    cache_count = len(list(CACHE_DIR.glob('*.json')))
    cache_size = sum(p.stat().st_size for p in CACHE_DIR.glob('*.json'))

    index = _load_index()
    lt_count = len(index.get('entries', []))
    lt_size = sum(p.stat().st_size for p in LONG_TERM_DIR.glob('*.json'))

    style_count = len(list(STYLES_DIR.glob('*.json')))

    return {
        'cacheCount': cache_count,
        'cacheSizeBytes': cache_size,
        'longTermCount': lt_count,
        'longTermSizeBytes': lt_size,
        'styleCount': style_count,
    }


__all__ = [
    # Cache
    'load_cache', 'save_cache', 'list_cache', 'delete_cache', 'clear_all_cache',
    # Long-term
    'save_long_term_memory', 'get_style_reference', 'inject_style_context',
    'list_long_term_memories', 'delete_long_term_memory',
    # Style profiles
    'get_style_profile', 'list_style_profiles', 'save_style_profile',
    'delete_style_profile', 'clone_style_profile',
    # Stats
    'get_memory_stats',
]
