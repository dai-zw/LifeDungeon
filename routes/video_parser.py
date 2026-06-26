from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, List

router = APIRouter()

from services.video_parser_service import analyze_from_text, full_analysis, extract_template

class AnalyzeTextRequest(BaseModel):
    transcript: str
    keyframeDescriptions: Optional[List[str]] = None
    videoDuration: Optional[int] = None

class AnalyzeFullRequest(BaseModel):
    transcript: str
    keyframeDescriptions: Optional[List[str]] = None
    bgmStyle: Optional[str] = '抒情钢琴/轻电子'
    voiceStyle: Optional[str] = '温暖男声'
    videoDuration: Optional[int] = 60

class ExtractTemplateRequest(BaseModel):
    transcript: str


@router.post('/analyze-text')
async def analyze_text(req: AnalyzeTextRequest):
    if not req.transcript and not req.keyframeDescriptions:
        raise HTTPException(400, '请提供视频转录文本或关键帧描述')
    result = await analyze_from_text(req.transcript, req.keyframeDescriptions, req.videoDuration)
    return {'success': True, 'data': result}


@router.post('/analyze-full')
async def analyze_full(req: AnalyzeFullRequest):
    if not req.transcript and not req.keyframeDescriptions:
        raise HTTPException(400, '请提供视频转录文本或关键帧描述')
    result = await full_analysis(
        req.transcript, req.keyframeDescriptions,
        req.bgmStyle, req.voiceStyle, req.videoDuration
    )
    return {'success': True, 'data': result}


@router.post('/extract-template')
async def extract_template_route(req: ExtractTemplateRequest):
    if not req.transcript:
        raise HTTPException(400, '请提供视频转录文本')
    template = await extract_template(req.transcript)
    return {'success': True, 'data': template}
