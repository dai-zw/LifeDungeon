from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter()

from services.data_filler_service import search_profession_data, fill_template, generate_script

class SearchProfessionRequest(BaseModel):
    profession: str

class FillTemplateRequest(BaseModel):
    template: dict
    professionData: dict

class GenerateScriptRequest(BaseModel):
    professionData: dict
    visualStyle: Optional[str] = 'documentary'


@router.post('/search-profession')
async def search_profession(req: SearchProfessionRequest):
    if not req.profession:
        raise HTTPException(400, '请提供职业名称')
    data = search_profession_data(req.profession)
    return {'success': True, 'data': data}


@router.post('/fill-template')
async def fill_template_route(req: FillTemplateRequest):
    if not req.template or not req.professionData:
        raise HTTPException(400, '请提供模板和职业数据')
    filled = fill_template(req.template, req.professionData)
    return {'success': True, 'data': filled}


@router.post('/generate-script')
async def generate_script_route(req: GenerateScriptRequest):
    if not req.professionData:
        raise HTTPException(400, '请提供职业数据')
    script = generate_script(req.professionData, req.visualStyle)
    return {'success': True, 'data': script}
