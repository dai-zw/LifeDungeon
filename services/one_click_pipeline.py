import asyncio
import time
import json
import math
import uuid
from pathlib import Path
from datetime import datetime
from PIL import Image
from .config import OUTPUT_DIR
from .deepseek_service import generate_script_with_llm, generate_image_prompt_with_llm, select_image_segments_with_llm
from .volcano_image_service import generate_all_images, generate_cover_image
from .volcano_tts_service import synthesize_image_groups
from .video_composer_service import compose_video, check_ffmpeg
from .subtitle_service import generate_srt_from_groups
from .config import BGM_PATH, VOLCANO_VOICE
from .data_filler_service import search_profession_data
from .memory_service import (
    load_cache, save_cache, save_long_term_memory,
    get_style_profile, get_style_reference, inject_style_context,
)
from .logger import get_logger

_log = get_logger(__name__)

_ACTIVE_JOBS = {}


def _cleanup_old_jobs():
    now = time.time() * 1000
    to_delete = []
    for job_id, job in _ACTIVE_JOBS.items():
        if job['status'] in ('completed', 'failed'):
            created_at = datetime.fromisoformat(job['createdAt'])
            age = now - created_at.timestamp() * 1000
            if age > 3600000:
                to_delete.append(job_id)
    for job_id in to_delete:
        del _ACTIVE_JOBS[job_id]


async def _cleanup_loop():
    while True:
        await asyncio.sleep(60)
        _cleanup_old_jobs()


_cleanup_task = None


def _ensure_cleanup():
    global _cleanup_task
    if _cleanup_task is None:
        try:
            loop = asyncio.get_running_loop()
            _cleanup_task = loop.create_task(_cleanup_loop())
        except RuntimeError:
            pass


def _emit_progress(job, stage, message, percent):
    job['progress'] = {'stage': stage, 'message': message, 'percent': percent}
    event = {
        'type': 'progress',
        'stage': stage,
        'message': message,
        'percent': percent,
        'timestamp': datetime.now().isoformat(),
    }
    job['events'].append(event)
    return event


def _emit_log(job, level, step, message, detail=None):
    elapsed = f"{math.floor((time.time() * 1000 - job['startTime']) / 1000)}s" if job.get('startTime') else '0s'
    entry = {
        'type': 'log',
        'level': level,
        'step': step,
        'message': message,
        'detail': detail,
        'elapsed': elapsed,
        'timestamp': datetime.now().isoformat(),
    }
    job['events'].append(entry)
    job['logEntries'].append(entry)
    return entry


def _emit_step_start(job, step):
    return _emit_log(job, 'info', step, f'[{step}] 开始...', None)


def _emit_step_end(job, step, detail=None):
    elapsed = f"{(time.time() * 1000 - job['startTime']) / 1000:.1f}s" if job.get('startTime') else '0s'
    return _emit_log(job, 'success', step, f'[{step}] 完成 ✓', {**(detail or {}), 'totalElapsed': elapsed})


def _emit_error(job, message):
    job['status'] = 'failed'
    job['error'] = message
    event = {
        'type': 'error',
        'message': message,
        'timestamp': datetime.now().isoformat(),
    }
    job['events'].append(event)
    _emit_log(job, 'error', 'system', message, None)
    return event


def create_job(profession, visual_style):
    _ensure_cleanup()

    job_id = f"job_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    output_dir = str(Path(OUTPUT_DIR) / job_id)
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    job = {
        'id': job_id,
        'profession': profession,
        'visualStyle': visual_style,
        'outputDir': output_dir,
        'status': 'pending',
        'progress': {'stage': '', 'message': '', 'percent': 0},
        'result': None,
        'error': None,
        'events': [],
        'logEntries': [],
        'startTime': None,
        'createdAt': datetime.now().isoformat(),
    }

    _ACTIVE_JOBS[job_id] = job
    return job


async def _run_pipeline(job, profession, visual_style, regenerate_options=None):
    try:
        job['startTime'] = int(time.time() * 1000)
        _log.info(f'[管线] 启动 job={job["id"]} 职业={profession} 风格={visual_style}')

        # ── 加载风格方案 ──
        style_profile = get_style_profile(visual_style)
        style_label = style_profile.get('name', visual_style)
        job['styleProfile'] = style_profile

        # ── 加载长期记忆风格参考 ──
        style_ref = get_style_reference(visual_style)
        style_context = inject_style_context(style_ref.get('styleSummary', {}))
        if style_context:
            _log.info(f'[记忆] 加载长期记忆: {style_ref["referenceCount"]} 条历史参考')

        _emit_progress(job, 'init', '正在初始化...', 0)
        _emit_log(job, 'info', 'init', f'任务启动: 职业={profession}  风格={style_label}',
                  {'profession': profession, 'visualStyle': visual_style})
        _emit_log(job, 'info', 'init', f'输出目录: {job["outputDir"]}', {'outputDir': job['outputDir']})

        if style_ref['referenceCount'] > 0:
            _emit_log(job, 'info', 'init',
                      f'长期记忆: 找到 {style_ref["referenceCount"]} 条{style_label}风格参考，将用于风格一致性',
                      {'referenceCount': style_ref['referenceCount']})
        _emit_log(job, 'info', 'init', f'时间: {datetime.now().strftime("%Y/%m/%d %H:%M:%S")}', None)

        _emit_progress(job, 'search', f'正在搜索「{profession}」真实数据...', 5)
        _emit_step_start(job, 'search')
        profession_result = search_profession_data(profession)
        _emit_log(job, 'info', 'search', f'数据来源: {profession_result.get("source")}', None)
        _emit_log(job, 'info', 'search', f'工作时间: {profession_result["data"].get("work_hours")}', None)
        _emit_log(job, 'info', 'search', f'收入范围: {profession_result["data"].get("income")}', None)
        pain_count = len(profession_result['data'].get('pain_points', []))
        _emit_log(job, 'info', 'search', f'痛点场景: {pain_count} 个',
                  {'pain_points': profession_result['data'].get('pain_points')})
        warm = profession_result['data'].get('warm_moment', '')
        if warm:
            _emit_log(job, 'info', 'search', f'温暖瞬间: {warm[:30]}...', None)
        _emit_step_end(job, 'search',
                       {'profession': profession, 'sourceHooks': len(profession_result.get('hotHooks', []))})

        _log.info(f'[管线] 步骤1完成 → 数据搜索')

        # ── 检查缓存记忆 ──
        cached = load_cache(profession, visual_style)
        regen = regenerate_options or {}
        use_cached_script = False
        if cached and cached.get('script') and cached.get('segments') and not regen.get('script'):
            use_cached_script = True
            _emit_log(job, 'info', 'cache',
                      f'命中缓存: 复用 {len(cached["segments"])} 段文案 + {len(cached.get("imagePrompts", []))} 个提示词',
                      {'cachedAt': cached.get('cachedAt')})
        elif regen.get('script'):
            _emit_log(job, 'info', 'cache', '用户选择重新生成文案和提示词，跳过缓存')

        script = None
        image_prompts = None

        if use_cached_script:
            # ── 从缓存恢复脚本 ──
            _emit_progress(job, 'llm', '从缓存恢复文案脚本...', 15)
            _emit_step_start(job, 'llm')
            cached_script = cached['script']
            cached_segments = cached['segments']

            # 重建 segments（含时间码）
            time_acc = 0.0
            segments = []
            for s in cached_segments:
                dur = s.get('durationSec', 3.5)
                seg = {
                    'index': len(segments) + 1,
                    'text': s['text'],
                    'emotion': s.get('emotion', '中性'),
                    'durationSec': dur,
                    'startTime': round(time_acc, 1),
                    'endTime': round(time_acc + dur, 1),
                    'rhythm': s.get('rhythm', '中'),
                    'charCount': s.get('charCount', len(s['text'])),
                    'emotionScore': s.get('emotionScore', 5),
                }
                segments.append(seg)
                time_acc += dur

            script = {
                'profession': profession,
                'totalDuration': cached_script.get('totalDuration', round(time_acc, 1)),
                'segments': segments,
                'usedLLM': False,
                'fromCache': True,
                'model': cached_script.get('model', 'cached'),
            }
            job['script'] = script

            _emit_log(job, 'success', 'llm',
                      f'[缓存] 脚本已恢复: {len(segments)} 段文案, 总时长 {script["totalDuration"]}秒',
                      {'fromCache': True})
            for seg in segments:
                _emit_log(job, 'info', 'llm',
                          f"#{seg['index']} [{seg['startTime']}-{seg['endTime']}s] {seg['emotion']} | {seg['text']}",
                          {'fromCache': True})
            _emit_step_end(job, 'llm', {'segments': len(segments), 'fromCache': True})
            _emit_progress(job, 'llm', f'[缓存] 文案脚本已恢复，共 {len(segments)} 段', 25)
            _log.info(f'[管线] 步骤2完成 → 脚本从缓存恢复: {len(segments)}段')

            # ── 从缓存恢复提示词 ──
            _emit_progress(job, 'prompts', '从缓存恢复图片提示词...', 30)
            _emit_step_start(job, 'prompts')
            image_prompts = cached.get('imagePrompts', [])
            image_groups = cached.get('imageGroups')

            # 如果缓存没有 image_groups，用规则重建
            if not image_groups:
                target_image_count = (style_profile or {}).get('duration', {}).get('imageCount', 0)
                image_groups = _build_image_groups_basic(segments, target_image_count, style_profile)
                _emit_log(job, 'info', 'prompts',
                          f'[缓存] 分镜数据重建: {len(image_groups)}组',
                          {'fromCache': False, 'rebuilt': True})

            for i, prompt in enumerate(image_prompts):
                _emit_log(job, 'success', 'prompts', f'[缓存] 提示词#{i + 1}: {prompt[:60]}...',
                          {'fromCache': True})
            _emit_step_end(job, 'prompts', {'total': len(image_prompts), 'fromCache': True})
            _log.success(f'[管线] 步骤3完成 → 提示词从缓存恢复: {len(image_prompts)}个')
            _emit_progress(job, 'prompts', f'[缓存] 提示词已恢复，共 {len(image_prompts)} 个', 35)

        else:
            # ── 正常 LLM 生成脚本 ──
            _emit_progress(job, 'llm', 'DeepSeek 正在创作文案脚本...', 15)
            _emit_step_start(job, 'llm')
            from .config import DEEPSEEK_MODEL
            _emit_log(job, 'info', 'llm', f'调用 DeepSeek ({DEEPSEEK_MODEL})', {'model': DEEPSEEK_MODEL})
            _emit_log(job, 'info', 'llm', '提示词: 短视频文案导演 + 职业数据填入', None)
            if style_context:
                _emit_log(job, 'info', 'llm', f'已注入长期记忆风格上下文', None)

            def on_llm_log(level, step, message, detail=None):
                _emit_log(job, level, step, message, detail)

            script = await generate_script_with_llm(profession_result, on_log=on_llm_log,
                                                    style_context=style_context,
                                                    style_profile=style_profile)
            job['script'] = script

            _emit_log(job, 'success', 'llm',
                      f'脚本生成完成: {len(script["segments"])} 段文案, 总时长 {script["totalDuration"]}秒',
                      {'segmentCount': len(script['segments']), 'totalDuration': script['totalDuration']})
            for seg in script['segments']:
                _emit_log(job, 'info', 'llm',
                          f"#{seg['index']} [{seg['startTime']}-{seg['endTime']}s] {seg['emotion']} | {seg['text']}",
                          {'index': seg['index'], 'text': seg['text'], 'emotion': seg['emotion'],
                           'duration': seg['endTime'] - seg['startTime']})
            _emit_step_end(job, 'llm', {'segments': len(script['segments']), 'duration': script['totalDuration']})
            _emit_progress(job, 'llm', f'文案脚本已生成，共 {len(script["segments"])} 段', 25)
            _log.success(f'[管线] 步骤2完成 → LLM脚本生成: {len(script["segments"])}段')

            # ── 保存中间缓存（脚本）──
            save_cache(profession, visual_style, {
                'script': script,
                'segments': script['segments'],
                'professionData': profession_result,
            })

            # ── 正常生成：LLM 分镜 + 分配文案到画面组 + 计算配音参数 ──
            _emit_progress(job, 'prompts', 'DeepSeek 正在分析文案，分配画面组和配音方案...', 30)
            _emit_step_start(job, 'prompts')

            target_image_count = (style_profile or {}).get('duration', {}).get('imageCount', 0)
            image_groups, selection_result = await select_image_segments_with_llm(
                script['segments'], profession, target_image_count,
                style_profile=style_profile,
                on_log=on_llm_log,
            )

            if image_groups is None:
                _emit_log(job, 'warn', 'prompts', 'LLM分镜失败，使用规则分镜', None)
                image_groups = _build_image_groups_basic(script['segments'], target_image_count, style_profile)

            _emit_log(job, 'info', 'prompts',
                      f'文案共 {len(script["segments"])} 段 → {len(image_groups)} 个画面组',
                      {'totalSegments': len(script['segments']), 'imageGroups': len(image_groups)})

            if selection_result and selection_result.get('reasoning'):
                _emit_log(job, 'info', 'prompts',
                          f'分镜逻辑: {selection_result["reasoning"]}', None)

            # 打印每组概况
            for gi, g in enumerate(image_groups):
                _emit_log(job, 'info', 'prompts',
                          f'画面组{gi+1}: {g["charCount"]}字 [{g["dominantEmotion"]}] '
                          f'语速={g["ttsSettings"]["speed"]} 语调={g["ttsSettings"]["tone"]} '
                          f'文案: {g["combinedText"][:30]}...', None)

            # ── 生成图片提示词（每组一个）──
            image_prompts = []
            for i, group in enumerate(image_groups):
                # 用该组第一个 segment 的情绪和 level
                first_idx = group['segmentIndices'][0] - 1
                ref_seg = script['segments'][first_idx] if 0 <= first_idx < len(script['segments']) else {}
                seg_for_prompt = {
                    'text': group['combinedText'][:50],
                    'emotion': group['dominantEmotion'],
                    'level': ref_seg.get('level', '1'),
                }
                _emit_log(job, 'info', 'prompts',
                          f'提示词{i+1}/{len(image_groups)}: '
                          f'{group["charCount"]}字 [{group["dominantEmotion"]}] '
                          f'画面: {group.get("sceneDesc","")}', None)
                prompt = await generate_image_prompt_with_llm(
                    seg_for_prompt, profession, visual_style,
                    on_log=on_llm_log, index=i + 1,
                    style_profile=style_profile,
                )
                image_prompts.append(prompt)
                _emit_progress(job, 'prompts',
                               f'提示词 {i+1}/{len(image_groups)}...', 32 + int((i+1)/len(image_groups)*10))
            _emit_step_end(job, 'prompts', {'total': len(image_prompts), 'groups': len(image_groups)})
            _log.success(f'[管线] 步骤3完成 → 分镜 {len(image_groups)}组 提示词 {len(image_prompts)}个')

            # ── 更新缓存 ──
            save_cache(profession, visual_style, {
                'script': script,
                'segments': script['segments'],
                'imageGroups': image_groups,
                'imagePrompts': image_prompts,
                'professionData': profession_result,
                'cachedOutputDir': job['outputDir'],
            })

        # ═══════════════════════════════════════════════════════
        # ♻️ 检查是否有 TTS/图片缓存可复用
        # ═══════════════════════════════════════════════════════
        use_cached_tts = False
        use_cached_images = False
        tts_result = None
        frame_durations = None
        valid_images = None

        if cached:
            # 用户选择重新生成 → 不恢复对应缓存
            skip_tts_restore = bool(regen.get('tts'))
            skip_image_restore = bool(regen.get('images'))
            restored = _restore_cached_files(cached, job['outputDir'], job,
                                             skip_tts=skip_tts_restore,
                                             skip_images=skip_image_restore)
            if restored['tts_result']:
                tts_result = restored['tts_result']
                frame_durations = restored['frame_durations']
                use_cached_tts = True
            if restored['valid_images']:
                valid_images = restored['valid_images']
                use_cached_images = True

        # ═══════════════════════════════════════════════════════
        # Step 4: TTS 配音
        # ═══════════════════════════════════════════════════════
        if not use_cached_tts:
            _emit_progress(job, 'tts', '火山引擎豆包TTS 正在逐组配音（情绪/语速/语调匹配）...', 45)
            _emit_step_start(job, 'tts')

            tts_cfg = (style_profile or {}).get('tts', {})
            tts_voice = tts_cfg.get('voice', VOLCANO_VOICE)

            _emit_log(job, 'info', 'tts',
                      f'逐组配音: {len(image_groups)}组  音色: {tts_voice}  引擎: 豆包TTS',
                      {'groups': len(image_groups), 'voice': tts_voice})

            def on_tts_progress(p):
                _emit_progress(job, 'tts', p['message'], 50)
                _emit_log(job, 'info', 'tts', p['message'], None)

            tts_result = await synthesize_image_groups(
                image_groups, job['outputDir'],
                on_progress=on_tts_progress,
                voice=tts_voice,
            )

            if not tts_result.get('filePath'):
                _emit_log(job, 'error', 'tts',
                          f'配音全部失败（音色与资源ID不匹配），无法合成视频。'
                          f'请检查VOLCANO_VOICE和VOLCANO_RESOURCE_ID是否兼容。',
                          None)
                job['hasAudio'] = False
                job['audioFile'] = None
                raise RuntimeError(
                    f'TTS配音全部失败（40组均报55000000错误），'
                    f'音色 {tts_voice} 与资源 {VOLCANO_RESOURCE_ID if "VOLCANO_RESOURCE_ID" in dir() else "seed-tts-2.0"} 不兼容，'
                    f'无法合成视频。请更换音色后重试。'
                )
            else:
                job['hasAudio'] = True
                job['audioFile'] = tts_result['filePath']

            frame_durations = [g['duration'] for g in tts_result['groupAudios']]

            # 打印逐组时长
            for gi, ga in enumerate(tts_result['groupAudios']):
                _emit_log(job, 'info', 'tts',
                          f'画面组{gi+1}: {ga["fileName"]} '
                          f'{ga["duration"]}s [{ga["dominantEmotion"]}] '
                          f'{ga["charCount"]}字 语速={ga["ttsSettings"].get("speed","-")}',
                          {'groupId': gi+1, 'duration': ga['duration'], 'charCount': ga['charCount']})

            _emit_log(job, 'success', 'tts',
                      f'配音完成: {len(tts_result["groupAudios"])}组 '
                      f'总时长={tts_result["totalDuration"]}s',
                      {'totalDuration': tts_result['totalDuration'], 'groups': len(tts_result['groupAudios'])})
            _emit_step_end(job, 'tts', {'totalDuration': tts_result['totalDuration']})
            _log.success(f'[管线] 步骤4完成 → 逐组配音: {len(tts_result["groupAudios"])}组 '
                         f'{tts_result["totalDuration"]}s')
        else:
            _emit_progress(job, 'tts', f'[缓存] TTS音频已复用（{len(tts_result["groupAudios"])}组）', 50)
            _emit_log(job, 'success', 'tts',
                      f'[缓存] TTS复用: {len(tts_result["groupAudios"])}组 '
                      f'总时长={tts_result["totalDuration"]}s',
                      {'totalDuration': tts_result['totalDuration'], 'fromCache': True})
            _emit_step_end(job, 'tts', {'totalDuration': tts_result['totalDuration'], 'fromCache': True})
            job['hasAudio'] = True
            job['audioFile'] = tts_result.get('filePath')
            _log.info(f'[管线] 步骤4跳过 → TTS从缓存复用: {len(tts_result["groupAudios"])}组')

        # ── 持久化 TTS 结果到缓存（保护已有有效数据不被空结果覆盖）──
        has_valid_tts = (
            tts_result.get('filePath')
            or any(g.get('filePath') for g in tts_result.get('groupAudios', []))
        )
        tts_cache_data = {
            'script': script,
            'segments': script['segments'],
            'imageGroups': image_groups,
            'imagePrompts': image_prompts,
            'professionData': profession_result,
            'cachedOutputDir': job['outputDir'],
        }
        if has_valid_tts:
            tts_cache_data['ttsResult'] = {
                'groupAudios': tts_result.get('groupAudios', []),
                'totalDuration': tts_result.get('totalDuration', 0),
                'filePath': tts_result.get('filePath'),
            }
        else:
            # TTS 全部失败，保留缓存中已有的有效 TTS 数据（如果有）
            existing = load_cache(profession, visual_style)
            if existing and existing.get('ttsResult') and existing['ttsResult'].get('filePath'):
                tts_cache_data['ttsResult'] = existing['ttsResult']
                _log.info(f'[缓存] TTS 保留旧有效数据（本次生成失败）')
        save_cache(profession, visual_style, tts_cache_data)

        # ── 生成图片 ──
        if not use_cached_images:
            _emit_progress(job, 'image', '火山引擎 seedream 正在绘制图片...', 60)
            _emit_step_start(job, 'image')
            from .config import IMAGE_MODEL, IMAGE_SIZE
            _emit_log(job, 'info', 'image',
                      f'文生图模型: {IMAGE_MODEL}  尺寸: {IMAGE_SIZE}',
                      {'model': IMAGE_MODEL, 'size': IMAGE_SIZE})

            # ── 封面图 ──
            _emit_log(job, 'info', 'image', '正在生成封面主图...', None)
            profession_ctx = ''
            if profession_result:
                data = profession_result.get('data', {})
                items = data.get('iconic_items', [])
                if items:
                    profession_ctx = '场景包含' + '、'.join(items[:3])
            cover_result = await generate_cover_image(
                profession, job['outputDir'],
                profession_context=profession_ctx,
                use_reference=True,
            )

            def on_image_progress(p):
                percent = 65 + int((p['current'] / p['total']) * 15)
                _emit_progress(job, 'image', p['message'], percent)
                if p.get('stage') == 'image':
                    _emit_log(job, 'info', 'image',
                              f"图片 {p['current']}/{p['total']}: {p['message']}", None)

            image_results = await generate_all_images(image_prompts, job['outputDir'], on_image_progress)
            valid_images = [r for r in image_results if r and r.get('filePath')]
            failed_images = [r for r in image_results if not r or not r.get('filePath')]

            if cover_result and cover_result.get('filePath'):
                valid_images.insert(0, cover_result)
                # 封面时长：按文案比例估算
                cover_dur = tts_result['totalDuration'] * 0.05  # 5% 总时长
                frame_durations.insert(0, round(cover_dur, 1))
                _emit_log(job, 'success', 'image', f'封面主图已生成', None)

            job['imageFiles'] = [r['filePath'] for r in valid_images]

            _emit_log(job, 'success', 'image',
                      f'图片生成: {len(valid_images)}张成功 {len(failed_images)}张失败',
                      {'success': len(valid_images), 'failed': len(failed_images)})
            for i, img in enumerate(valid_images):
                dur = frame_durations[i] if i < len(frame_durations) else 0
                _emit_log(job, 'info', 'image',
                          f'图片#{i+1} → {img.get("fileName","")} 显示{dur:.1f}s',
                          {'filePath': img['filePath'], 'duration': dur})
            _emit_step_end(job, 'image',
                           {'generated': len(valid_images), 'failed': len(failed_images)})
            _log.success(f'[管线] 步骤5完成 → 图片: {len(valid_images)}张')
        else:
            _emit_progress(job, 'image', f'[缓存] 图片已复用（{len(valid_images)}张）', 65)
            job['imageFiles'] = [r['filePath'] for r in valid_images]
            _emit_log(job, 'success', 'image',
                      f'[缓存] 图片复用: {len(valid_images)}张',
                      {'count': len(valid_images), 'fromCache': True})
            for i, img in enumerate(valid_images):
                dur = frame_durations[i] if i < len(frame_durations) else 0
                _emit_log(job, 'info', 'image',
                          f'[缓存] #{i+1} → {img.get("fileName","")} 显示{dur:.1f}s',
                          {'filePath': img['filePath'], 'duration': dur})
            _emit_step_end(job, 'image',
                           {'generated': len(valid_images), 'fromCache': True})
            _log.info(f'[管线] 步骤5跳过 → 图片从缓存复用: {len(valid_images)}张')

        # ── 持久化图片结果到缓存 ──
        img_cache_data = {
            'script': script,
            'segments': script['segments'],
            'imageGroups': image_groups,
            'imagePrompts': image_prompts,
            'professionData': profession_result,
            'cachedOutputDir': job['outputDir'],
            'imageResults': valid_images,
        }
        # 保留有效 TTS 数据（从内存或磁盘恢复）
        existing = load_cache(profession, visual_style)
        if has_valid_tts:
            img_cache_data['ttsResult'] = {
                'groupAudios': tts_result.get('groupAudios', []),
                'totalDuration': tts_result.get('totalDuration', 0),
                'filePath': tts_result.get('filePath'),
            }
        elif existing and existing.get('ttsResult') and existing['ttsResult'].get('filePath'):
            img_cache_data['ttsResult'] = existing['ttsResult']
        save_cache(profession, visual_style, img_cache_data)

        # ── 视频合成：使用精确逐帧时长 ──
        job['frameDurations'] = frame_durations

        # ── 参考图相似度过滤（统一处理新生成和缓存的图片）──
        from .config import REFERENCE_IMAGE_PATH as _REF_PATH
        _ref_path = Path(_REF_PATH)
        if _ref_path.exists():
            _ref_img = Image.open(_ref_path).resize((32, 32)).convert('L')
            _ref_pixels = list(_ref_img.getdata())
            _filtered = []
            for _img_info in valid_images:
                _fp = _img_info.get('filePath', '')
                if _fp and Path(_fp).exists():
                    try:
                        _gen_img = Image.open(_fp).resize((32, 32)).convert('L')
                        _gen_pixels = list(_gen_img.getdata())
                        _diff = sum(abs(r - g) for r, g in zip(_ref_pixels, _gen_pixels)) / (32*32*255)
                        _sim = 1.0 - _diff
                        if _sim > 0.90:
                            _log.warn(f'[图片] 过滤与参考图过于相似的图片: {_img_info.get("fileName")} (相似度={_sim:.1%})')
                            continue
                    except Exception:
                        pass
                _filtered.append(_img_info)
            if len(_filtered) < len(valid_images):
                _log.warn(f'[图片] 过滤掉{len(valid_images)-len(_filtered)}张与参考图过于相似的图片')
                valid_images = _filtered
                job['imageFiles'] = [r['filePath'] for r in valid_images]

        ffmpeg_available = check_ffmpeg()
        _emit_log(job, 'info', 'compose',
                  f'FFmpeg 检测: {"已安装 ✓" if ffmpeg_available else "未安装 ✗"}',
                  {'installed': ffmpeg_available})

        if not ffmpeg_available:
            _emit_log(job, 'warn', 'compose', '跳过视频合成 (FFmpeg 未安装)', None)
            _emit_progress(job, 'warning',
                           '未检测到FFmpeg，跳过视频合成。图片和音频已生成。', 95)
            job['status'] = 'completed'
            job['result'] = {
                'imageFiles': job['imageFiles'],
                'audioFile': job['audioFile'],
                'script': job['script'],
                'imagePrompts': image_prompts,
                'videoFile': None,
                'ffmpegMissing': True,
            }
            total_time = round((time.time() * 1000 - job['startTime']) / 1000, 1)
            _log.success(f'[管线] 全部完成 (无视频合成) 耗时={total_time}s')
            _emit_log(job, 'success', 'done',
                      f'全部完成! ({total_time}s) 产出: {len(valid_images)}张图 + 配音',
                      {'totalTime': total_time})
            _emit_progress(job, 'done', '素材生成完成！（FFmpeg未安装，无法合成视频）', 100)

            # ── 保存长期记忆 ──
            _save_long_term(job, script, image_prompts, valid_images, tts_result, None,
                            style_profile.get('visualStyle', visual_style))
            return

        _emit_progress(job, 'compose', 'FFmpeg 正在合成视频...', 90)
        _emit_step_start(job, 'compose')

        # ── 生成字幕 ──
        srt_path = str(Path(job['outputDir']) / 'subtitles.srt')
        try:
            generate_srt_from_groups(tts_result['groupAudios'], srt_path)
            _emit_log(job, 'info', 'compose', f'字幕已生成: subtitles.srt', None)
        except Exception as e:
            _log.warn(f'[字幕] 生成失败: {e}')
            srt_path = None

        # ── 检测 BGM ──
        bgm_file = BGM_PATH if Path(BGM_PATH).exists() else None
        if bgm_file:
            if regen.get('bgm'):
                _emit_log(job, 'info', 'compose', f'用户选择重新读取 BGM: {Path(BGM_PATH).name}', None)
            else:
                _emit_log(job, 'info', 'compose', f'BGM 已就绪: {Path(BGM_PATH).name}', None)
        else:
            _emit_log(job, 'info', 'compose', '无 BGM 文件（将仅使用旁白）', None)

        _emit_log(job, 'info', 'compose',
                  f'合成参数: {len(valid_images)} 张图片  '
                  f'字幕={"有" if srt_path else "无"}  BGM={"有" if bgm_file else "无"}',
                  {'imageCount': len(valid_images)})
        _emit_log(job, 'info', 'compose',
                  '步骤: 图片分段 → xfade过渡 → 字幕叠加 → 旁白+BGM混音 → MP4', None)

        output_path = str(Path(job['outputDir']) / f'{profession}_人生副本.mp4')
        video_result = await compose_video(
            [r['filePath'] for r in valid_images],
            job['audioFile'],
            output_path,
            total_duration=tts_result['totalDuration'],
            frame_durations=frame_durations,
            srt_path=srt_path,
            bgm_path=bgm_file,
        )

        _emit_log(job, 'success', 'compose',
                  f'视频合成完成: {Path(video_result["outputPath"]).name}',
                  {'outputPath': video_result['outputPath'], 'duration': video_result.get('duration')})
        _emit_step_end(job, 'compose',
                       {'duration': video_result.get('duration'), 'hasAudio': video_result.get('hasAudio')})

        # ═══════════════════════════════════════════════════════
        # Step 7: Feedback Loop — Agent 审核 + 自动修复
        # ═══════════════════════════════════════════════════════
        from .video_review_agent import run_video_review

        MAX_REVIEW_ROUNDS = 3
        for review_round in range(1, MAX_REVIEW_ROUNDS + 1):
            _emit_progress(job, 'review', f'Agent 正在审核视频质量 (第{review_round}轮)...', 92)
            _emit_step_start(job, 'review')
            _emit_log(job, 'info', 'review', f'Agent 审核第{review_round}轮...', None)

            review_result = await run_video_review(
                output_path, srt_path, job, profession,
            )

            _emit_step_end(job, 'review',
                           {'pass': review_result['pass'], 'round': review_round})

            if review_result['pass']:
                _emit_log(job, 'success', 'review',
                          f'Agent 审核通过 → 视频质量合格',
                          {'round': review_round})
                break

            # ── 解析修复方案 ──
            repair = review_result.get('repair_plan', {})
            regen_steps = set(repair.get('regenerate_steps', []))
            if not regen_steps:
                _emit_log(job, 'warn', 'review',
                          'Agent 发现问题但无明确修复步骤，终止审核循环',
                          {'review_summary': review_result.get('review', {}).get('summary', '')})
                break

            _emit_log(job, 'info', 'review',
                      f'Agent 修复方案: 重新生成 → {", ".join(sorted(regen_steps))}',
                      {'round': review_round, 'steps': list(regen_steps),
                       'reasoning': repair.get('reasoning', '')})
            _emit_progress(job, 'review',
                           f'Agent 正在修复: {", ".join(sorted(regen_steps))}...', 88)

            # ── 重新生成配音 ──
            if 'tts' in regen_steps or 'subtitle' in regen_steps:
                _emit_step_start(job, 'tts')
                _emit_log(job, 'info', 'tts', 'Agent 触发 TTS 重新生成...', None)
                regen_tts_cfg = (style_profile or {}).get('tts', {})
                regen_voice = regen_tts_cfg.get('voice', VOLCANO_VOICE)

                tts_result = await synthesize_image_groups(
                    image_groups, job['outputDir'],
                    voice=regen_voice,
                    on_progress=lambda p: _emit_log(job, 'info', 'tts', p['message'], None),
                )

                if tts_result.get('groupAudios'):
                    frame_durations = [g.get('duration', 3.0) for g in tts_result['groupAudios']]
                    job['audioFile'] = tts_result.get('filePath')
                    job['hasAudio'] = True
                    _emit_log(job, 'success', 'tts',
                              f'Agent 修复 TTS: {len(tts_result["groupAudios"])}组, {tts_result.get("totalDuration", 0)}s')
                    _emit_step_end(job, 'tts', {'groups': len(tts_result['groupAudios'])})
                else:
                    _emit_log(job, 'warn', 'tts', 'TTS 重新生成仍失败，保留旧数据')

            # ── 重新生成图片 ──
            if 'images' in regen_steps:
                _emit_step_start(job, 'image')
                _emit_log(job, 'info', 'image', 'Agent 触发图片重新生成...', None)
                from .config import IMAGE_MODEL, IMAGE_SIZE
                new_images = await generate_all_images(
                    image_prompts, job['outputDir'],
                    model=IMAGE_MODEL, size=IMAGE_SIZE,
                )
                if new_images and len(new_images) > 0:
                    valid_images = new_images
                    job['imageFiles'] = [img.get('filePath', '') for img in valid_images]
                    _emit_log(job, 'success', 'image',
                              f'Agent 修复图片: {len(valid_images)}张')
                    _emit_step_end(job, 'image', {'generated': len(valid_images)})
                else:
                    _emit_log(job, 'warn', 'image', '图片重新生成失败，保留旧数据')

            # ── 重新生成字幕 ──
            if tts_result and tts_result.get('groupAudios'):
                srt_path = str(Path(job['outputDir']) / 'subtitles.srt')
                try:
                    generate_srt_from_groups(tts_result['groupAudios'], srt_path)
                    _emit_log(job, 'info', 'review', '字幕已根据新 TTS 重新生成')
                except Exception as e:
                    _log.warn(f'[字幕] 重新生成失败: {e}')

            # ── 重新合成 ──
            _emit_step_start(job, 'compose')
            _emit_log(job, 'info', 'compose', 'Agent 触发视频重新合成...', None)
            output_path = str(Path(job['outputDir']) / f'{profession}_人生副本.mp4')
            video_result = await compose_video(
                [r['filePath'] for r in valid_images],
                job['audioFile'],
                output_path,
                total_duration=tts_result['totalDuration'],
                frame_durations=frame_durations,
                srt_path=srt_path,
                bgm_path=bgm_file,
            )
            _emit_log(job, 'success', 'compose',
                      f'重新合成完成: {Path(video_result["outputPath"]).name}',
                      {'outputPath': video_result['outputPath'],
                       'duration': video_result.get('duration')})
            _emit_step_end(job, 'compose',
                           {'duration': video_result.get('duration'),
                            'hasAudio': video_result.get('hasAudio')})

            if review_round >= MAX_REVIEW_ROUNDS:
                _emit_log(job, 'warn', 'review',
                          f'已达最大审核轮数({MAX_REVIEW_ROUNDS})，不继续修复',
                          {'round': review_round})

        job['status'] = 'completed'
        job['result'] = {
            'videoFile': video_result['outputPath'],
            'imageFiles': job['imageFiles'],
            'audioFile': job['audioFile'],
            'script': job['script'],
            'imagePrompts': image_prompts,
            'duration': video_result.get('duration'),
        }

        total_time = round((time.time() * 1000 - job['startTime']) / 1000, 1)
        _log.success(f'[管线] 全部完成! 耗时={total_time}s 视频={Path(video_result["outputPath"]).name}')
        _emit_log(job, 'success', 'done',
                  f'════ 全部完成! 总耗时: {total_time}s ════',
                  {'totalTime': total_time,
                   'videoFile': Path(video_result['outputPath']).name,
                   'images': len(valid_images),
                   'duration': video_result.get('duration')})
        _emit_progress(job, 'done', '视频生成完成！', 100)

        # ── 保存长期记忆 ──
        _save_long_term(job, script, image_prompts, valid_images, tts_result, video_result,
                        style_profile.get('visualStyle', visual_style))

    except Exception as err:
        _emit_error(job, str(err))
        _log.error(f'[管线] 异常中断 job={job["id"]}: {err}')

        if job.get('imageFiles') and len(job['imageFiles']) > 0:
            job['status'] = 'partial'
            job['result'] = {
                'imageFiles': job['imageFiles'],
                'script': job.get('script'),
                'error': str(err),
            }

        total_time = f"{round((time.time() * 1000 - job['startTime']) / 1000, 1)}s" if job.get('startTime') else '?'
        import traceback
        stack = traceback.format_exc()
        stack_lines = stack.split('\n')[:3] if stack else []
        _emit_log(job, 'error', 'system',
                  f'管线中断 ({total_time}): {str(err)}',
                  {'stack': '\n'.join(stack_lines)})
        print(f'[Pipeline Error] {profession}: {err}')


def _restore_cached_files(cached: dict, output_dir: str, job: dict, skip_tts: bool = False, skip_images: bool = False) -> dict:
    """从缓存恢复 TTS 音频和图片文件到新输出目录。

    返回 {'tts_result': ..., 'frame_durations': [...], 'valid_images': [...]}
    如果某类数据不完整或用户选择跳过则对应字段为 None。
    """
    import shutil
    result = {'tts_result': None, 'frame_durations': None, 'valid_images': None}

    cached_output = cached.get('cachedOutputDir', '')
    cached_tts = cached.get('ttsResult')

    # ── 恢复 TTS ──
    if skip_tts:
        _emit_log(job, 'info', 'cache', '用户选择重新生成配音，跳过 TTS 缓存恢复', None)
    elif cached_tts and cached_output:
        group_audios = cached_tts.get('groupAudios', [])
        all_exist = True
        for ga in group_audios:
            src = ga.get('filePath', '')
            if not src or not Path(src).exists():
                all_exist = False
                break

        if all_exist and group_audios:
            new_audios = []
            for ga in group_audios:
                src = Path(ga['filePath'])
                dst = Path(output_dir) / src.name
                shutil.copy2(str(src), str(dst))
                new_ga = {**ga, 'filePath': str(dst)}
                new_audios.append(new_ga)

            narration_src = cached_tts.get('filePath', '')
            narration_dst = None
            if narration_src:
                ns = Path(narration_src)
                nd = Path(output_dir) / ns.name
                if ns.exists():
                    shutil.copy2(str(ns), str(nd))
                    narration_dst = str(nd)

            result['tts_result'] = {
                **cached_tts,
                'groupAudios': new_audios,
                'filePath': narration_dst,
            }
            result['frame_durations'] = [g['duration'] for g in new_audios]
            _log.info(f'[缓存] TTS 已恢复: {len(new_audios)}组音频')
            _emit_log(job, 'info', 'cache',
                      f'TTS缓存命中: {len(new_audios)}组音频已复制到输出目录',
                      {'groups': len(new_audios)})
        else:
            _log.info(f'[缓存] TTS 缓存文件不完整，将重新生成')
            _emit_log(job, 'info', 'cache', 'TTS缓存文件缺失，将重新生成', None)

    # ── 恢复图片 ──
    if skip_images:
        _emit_log(job, 'info', 'cache', '用户选择重新生成图片，跳过图片缓存恢复', None)
        return result
    cached_images = cached.get('imageResults', [])
    if cached_images and cached_output:
        new_images = []
        for img in cached_images:
            src = img.get('filePath', '')
            if not src or not Path(src).exists():
                continue
            p = Path(src)
            dst = Path(output_dir) / p.name
            shutil.copy2(str(p), str(dst))
            new_images.append({**img, 'filePath': str(dst)})

        if new_images:
            result['valid_images'] = new_images
            _log.info(f'[缓存] 图片已恢复: {len(new_images)}张')
            _emit_log(job, 'info', 'cache',
                      f'图片缓存命中: {len(new_images)}张已复制到输出目录',
                      {'count': len(new_images)})
        else:
            _log.info(f'[缓存] 图片缓存文件不完整，将重新生成')
            _emit_log(job, 'info', 'cache', '图片缓存文件缺失，将重新生成', None)

    return result


def _build_image_groups_basic(segments, target_count, style_profile=None):
    """规则分镜回退：按 Level/情绪分组，每组约2-3秒配音时长"""
    total = len(segments)
    if total <= 0:
        return []
    if target_count <= 0:
        # 对标 example.mp4：每张图显示约5-8秒
        total_duration = sum(seg.get('durationSec', 2) for seg in segments)
        target_count = max(30, int(total_duration / 6.0))  # 每6秒一张图

    # 从 style profile 读取基准速度
    tts_cfg = (style_profile or {}).get('tts', {})
    base_speed = tts_cfg.get('speed', 0.75)
    base_volume = tts_cfg.get('volume', 50)
    base_voice = tts_cfg.get('voice', 'zh_female_vv_uranus_bigtts')

    # 情绪→TTS参数映射（基于base_speed保持相对变化，但整体偏移到用户设定）
    emotion_map = {
        '震惊': {'speed': base_speed + 0.10, 'volume': base_volume + 8, 'tone': '冲击感强'},
        '兴奋': {'speed': base_speed + 0.10, 'volume': base_volume + 5, 'tone': '充满希望'},
        '压抑': {'speed': base_speed - 0.05, 'volume': base_volume - 2, 'tone': '低沉压抑'},
        '心酸': {'speed': base_speed - 0.10, 'volume': base_volume - 5, 'tone': '苦涩心酸'},
        '绝望': {'speed': base_speed - 0.15, 'volume': base_volume - 8, 'tone': '彻底绝望'},
        '温暖': {'speed': base_speed, 'volume': base_volume, 'tone': '温暖柔和'},
        '麻木': {'speed': base_speed - 0.08, 'volume': base_volume - 6, 'tone': '冷漠麻木'},
        '中性': {'speed': base_speed, 'volume': base_volume, 'tone': '平稳叙述'},
    }

    # 计算每组合适的segment数（约2秒10-15字）
    # 每段约15字，target 2秒/组，即约10-15字/组 → 1段/组
    per_group = max(1, total // target_count + (1 if total % target_count else 0))
    # 把 last group 也正确处理
    groups = []
    i = 0
    while i < total:
        end = min(i + per_group, total)
        chunk = segments[i:end]
        combined = ''.join(s['text'] for s in chunk)
        emotions = [s.get('emotion', '中性') for s in chunk]
        dominant = max(set(emotions), key=emotions.count)
        tts = dict(emotion_map.get(dominant, emotion_map['中性']))
        tts['voice'] = base_voice  # 确保voice字段始终存在
        groups.append({
            'segmentIndices': list(range(i + 1, end + 1)),
            'combinedText': combined,
            'charCount': len(combined),
            'dominantEmotion': dominant,
            'ttsSettings': tts,
            'sceneDesc': '',
        })
        i = end
    return groups


def _save_long_term(job, script, image_prompts, valid_images, audio_result, video_result, visual_style):
    """保存长期记忆，包装异常不影响主流程"""
    try:
        save_long_term_memory(job, script, image_prompts, valid_images, audio_result, video_result, None)
        _emit_log(job, 'success', 'memory',
                  f'长期记忆已保存（{visual_style}风格）', None)
    except Exception as e:
        _log.warning(f'[记忆] 长期记忆保存失败: {e}')


async def run_pipeline(profession, visual_style='life_copy', force=False, regenerate_options=None):
    job = create_job(profession, visual_style)
    if force:
        job['force'] = True
        _log.info(f'[管线] 强制模式: {profession}')
    if regenerate_options:
        job['regenerate_options'] = regenerate_options
        _log.info(f'[管线] 分步重新生成: {regenerate_options}')

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.get_event_loop()

    loop.create_task(_run_pipeline(job, profession, visual_style, regenerate_options))

    return job


def get_job(job_id):
    return _ACTIVE_JOBS.get(job_id)


def get_job_snapshot(job_id):
    job = _ACTIVE_JOBS.get(job_id)
    if not job:
        return None
    return {
        'id': job['id'],
        'profession': job['profession'],
        'visualStyle': job['visualStyle'],
        'status': job['status'],
        'progress': job['progress'],
        'result': job['result'],
        'error': job['error'],
        'logEntries': job['logEntries'],
        'startTime': job['startTime'],
        'createdAt': job['createdAt'],
    }
