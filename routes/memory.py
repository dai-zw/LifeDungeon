"""
记忆与风格管理 API
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter()

from services.memory_service import (
    list_cache, delete_cache, clear_all_cache,
    list_long_term_memories, delete_long_term_memory, get_style_reference,
    list_style_profiles, get_style_profile, save_style_profile,
    delete_style_profile, clone_style_profile, get_memory_stats,
)


# ═══════════════════════════════════════════════════════════════
# 缓存管理
# ═══════════════════════════════════════════════════════════════

@router.get('/cache')
async def cache_list():
    """列出所有缓存条目"""
    return {'success': True, 'data': list_cache()}


@router.delete('/cache')
async def cache_delete(profession: str, visualStyle: str = 'documentary'):
    """删除指定缓存"""
    ok = delete_cache(profession, visualStyle)
    if not ok:
        raise HTTPException(404, '缓存不存在')
    return {'success': True, 'message': f'已删除 {profession}/{visualStyle} 缓存'}


@router.delete('/cache/all')
async def cache_clear():
    """清空所有缓存"""
    clear_all_cache()
    return {'success': True, 'message': '所有缓存已清空'}


# ═══════════════════════════════════════════════════════════════
# 长期记忆管理
# ═══════════════════════════════════════════════════════════════

@router.get('/long-term')
async def long_term_list(visualStyle: Optional[str] = None):
    """列出长期记忆"""
    return {'success': True, 'data': list_long_term_memories(visualStyle)}


@router.get('/long-term/reference')
async def long_term_reference(visualStyle: Optional[str] = None, limit: int = 5):
    """获取风格参考（含样例文案和提示词）"""
    ref = get_style_reference(visualStyle, limit)
    return {'success': True, 'data': ref}


@router.delete('/long-term/{memory_id}')
async def long_term_delete(memory_id: str):
    """删除一条长期记忆"""
    ok = delete_long_term_memory(memory_id)
    if not ok:
        raise HTTPException(404, '记忆不存在')
    return {'success': True, 'message': f'已删除记忆 {memory_id}'}


# ═══════════════════════════════════════════════════════════════
# 风格方案管理
# ═══════════════════════════════════════════════════════════════

@router.get('/styles')
async def styles_list():
    """列出所有风格方案"""
    return {'success': True, 'data': list_style_profiles()}


@router.get('/styles/{style_id}')
async def styles_get(style_id: str):
    """获取风格方案详情"""
    profile = get_style_profile(style_id)
    if not profile:
        raise HTTPException(404, f'风格方案 {style_id} 不存在')
    return {'success': True, 'data': profile}


class SaveStyleRequest(BaseModel):
    name: str
    description: Optional[str] = ''
    visualStyle: str
    tts: Optional[dict] = None
    image: Optional[dict] = None
    script: Optional[dict] = None
    prompt: Optional[dict] = None
    music: Optional[dict] = None


@router.post('/styles/{style_id}')
async def styles_save(style_id: str, req: SaveStyleRequest):
    """保存/更新自定义风格方案"""
    profile = req.model_dump()
    ok = save_style_profile(style_id, profile)
    if not ok:
        raise HTTPException(400, f'不能覆盖内置风格方案: {style_id}')
    return {'success': True, 'message': f'风格方案 {style_id} 已保存'}


@router.delete('/styles/{style_id}')
async def styles_delete(style_id: str):
    """删除自定义风格方案"""
    ok = delete_style_profile(style_id)
    if not ok:
        raise HTTPException(400, f'不能删除内置风格方案: {style_id}')
    return {'success': True, 'message': f'风格方案 {style_id} 已删除'}


class CloneStyleRequest(BaseModel):
    newId: str
    newName: str


@router.post('/styles/{source_id}/clone')
async def styles_clone(source_id: str, req: CloneStyleRequest):
    """基于现有风格创建新风格"""
    result = clone_style_profile(source_id, req.newId, req.newName)
    if not result:
        raise HTTPException(404, f'源风格方案 {source_id} 不存在')
    return {'success': True, 'data': result}


# ═══════════════════════════════════════════════════════════════
# 统计
# ═══════════════════════════════════════════════════════════════

@router.get('/stats')
async def memory_stats():
    """获取记忆系统统计"""
    return {'success': True, 'data': get_memory_stats()}
