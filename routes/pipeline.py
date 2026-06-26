import asyncio
import json
import time
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional

router = APIRouter()

from services.one_click_pipeline import run_pipeline, get_job, get_job_snapshot
from services.memory_service import list_cache, delete_cache, clear_all_cache
from services.logger import get_logger

_log = get_logger(__name__)

class RegenerateOptions(BaseModel):
    """分步控制哪些步骤需要重新生成（不读取缓存）"""
    script: bool = False   # 文案 + 提示词
    tts: bool = False      # 配音
    images: bool = False   # 图片
    bgm: bool = False      # 背景音乐

class StartPipelineRequest(BaseModel):
    profession: str
    visualStyle: Optional[str] = 'life_copy'
    force: Optional[bool] = False  # True = 清除所有缓存后完全重新生成（优先级最高）
    regenerateOptions: Optional[RegenerateOptions] = None  # 分步重新生成选项


@router.post('/start')
async def start_pipeline(req: StartPipelineRequest):
    if not req.profession:
        raise HTTPException(400, '请提供职业名称')
    if req.force:
        from services.memory_service import delete_cache
        delete_cache(req.profession, req.visualStyle or 'life_copy')
        _log.info(f'[缓存] 强制模式: 已清除 {req.profession}/{req.visualStyle or "life_copy"} 缓存')
    regen = req.regenerateOptions.dict() if req.regenerateOptions else {}
    job = await run_pipeline(req.profession, req.visualStyle, force=req.force, regenerate_options=regen)
    return {
        'success': True,
        'jobId': job['id'],
        'message': f'开始为「{req.profession}」生成视频，请通过 /api/pipeline/progress/{job["id"]} 获取进度',
    }


@router.get('/progress/{job_id}')
async def progress(job_id: str, request: Request):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, '任务不存在或已过期')

    async def event_generator():
        sent_count = 0
        total_events = len(job['events'])
        last_yield_time = time.time()

        for i in range(total_events):
            yield f"data: {json.dumps(job['events'][i], ensure_ascii=False)}\n\n"
            sent_count = i + 1
            last_yield_time = time.time()

        if job['status'] in ('completed', 'failed', 'partial'):
            yield f"data: {json.dumps({'type': 'done', 'status': job['status'], 'result': job['result']}, ensure_ascii=False)}\n\n"
            return

        _log.info(f'[SSE] 客户端已连接 job={job_id}')

        while True:
            if await request.is_disconnected():
                _log.info(f'[SSE] 客户端断开 job={job_id}')
                break

            current_job = get_job(job_id)
            if not current_job:
                _log.warning(f'[SSE] job 已过期 job={job_id}')
                break

            while sent_count < len(current_job['events']):
                event = current_job['events'][sent_count]
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                sent_count += 1
                last_yield_time = time.time()

            if current_job['status'] in ('completed', 'failed', 'partial'):
                yield f"data: {json.dumps({'type': 'done', 'status': current_job['status'], 'result': current_job['result']}, ensure_ascii=False)}\n\n"
                _log.info(f'[SSE] 任务完成 job={job_id} status={current_job["status"]}')
                break

            if time.time() - last_yield_time > 10:
                yield ': heartbeat\n\n'
                last_yield_time = time.time()

            await asyncio.sleep(1)

    return StreamingResponse(
        event_generator(),
        media_type='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no',
        }
    )


@router.get('/status/{job_id}')
async def status(job_id: str):
    snapshot = get_job_snapshot(job_id)
    if not snapshot:
        raise HTTPException(404, '任务不存在或已过期')
    return {'success': True, 'data': snapshot}


@router.get('/video/{job_id}')
async def video(job_id: str):
    import os
    from fastapi.responses import FileResponse

    job = get_job(job_id)
    if not job:
        raise HTTPException(404, '任务不存在或已过期')
    if not job['result'] or not job['result'].get('videoFile'):
        raise HTTPException(404, '视频文件不存在')

    video_path = job['result']['videoFile']
    if not os.path.exists(video_path):
        raise HTTPException(404, '视频文件已被清理')

    return FileResponse(video_path, media_type='video/mp4')


# ═══════════════════════════════════════════
# 缓存管理
# ═══════════════════════════════════════════

class ClearCacheRequest(BaseModel):
    profession: str
    visualStyle: Optional[str] = 'life_copy'


@router.get('/cache')
async def get_cache_list():
    """列出所有缓存条目"""
    items = list_cache()
    return {'success': True, 'data': {'items': items, 'count': len(items)}}


@router.delete('/cache')
async def clear_cache(req: ClearCacheRequest):
    """清除指定职业+风格的缓存"""
    deleted = delete_cache(req.profession, req.visualStyle or 'life_copy')
    return {'success': True, 'deleted': deleted, 'message': f'已清除 {req.profession} 的缓存' if deleted else '无缓存可清除'}


@router.delete('/cache/all')
async def clear_all_cache_endpoint():
    """清除所有缓存"""
    count_before = len(list_cache())
    clear_all_cache()
    return {'success': True, 'message': f'已清除 {count_before} 条缓存记录'}
