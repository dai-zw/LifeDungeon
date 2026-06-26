from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter()

from services.video_producer_service import generate_all, generate_jianying_guide, generate_bgm_recommendations, generate_image_prompts

class GenerateAllRequest(BaseModel):
    script: dict
    template: Optional[dict] = None
    profession: Optional[str] = '未知职业'
    visualStyle: Optional[str] = 'documentary'

class GeneratePromptsRequest(BaseModel):
    script: dict
    visualStyle: Optional[str] = 'documentary'

class GenerateJianyingGuideRequest(BaseModel):
    profession: str
    imageCount: int = 18
    duration: int = 60

class GenerateBgmRequest(BaseModel):
    emotion: str = '温暖'
    profession: str = '未知职业'


@router.post('/generate-all')
async def generate_all_route(req: GenerateAllRequest):
    if not req.script:
        raise HTTPException(400, '请提供文案脚本')
    result = generate_all(req.script, req.template, req.profession, req.visualStyle)
    return {'success': True, 'data': result}


@router.post('/generate-prompts')
async def generate_prompts(req: GeneratePromptsRequest):
    if not req.script:
        raise HTTPException(400, '请提供文案脚本')
    prompts = generate_image_prompts(req.script, req.visualStyle)
    return {'success': True, 'data': prompts}


@router.post('/generate-jianying-guide')
async def generate_guide(req: GenerateJianyingGuideRequest):
    if not req.profession:
        raise HTTPException(400, '请提供职业名称')
    guide = generate_jianying_guide(req.profession, req.imageCount, req.duration)
    return {'success': True, 'data': guide}


@router.post('/generate-bgm')
async def generate_bgm(req: GenerateBgmRequest):
    bgm = generate_bgm_recommendations(req.emotion, req.profession)
    return {'success': True, 'data': bgm}
