import os
import shutil
import time
from pathlib import Path
from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from typing import Optional

router = APIRouter()

from services.config import OUTPUT_DIR, EXAMPLE_DIR
from services.video_processing_service import process_video
from services.video_parser_service import full_analysis


def list_example_videos():
    example_path = Path(EXAMPLE_DIR)
    if not example_path.exists():
        return []
    videos = []
    for f in example_path.iterdir():
        if f.suffix.lower() in ('.mp4', '.mov', '.avi', '.mkv', '.webm', '.flv'):
            videos.append({
                'name': f.name,
                'path': str(f),
                'size': f.stat().st_size,
            })
    return videos


@router.get('/example-list')
async def example_list():
    videos = list_example_videos()
    return {'success': True, 'data': {'videos': videos, 'dir': EXAMPLE_DIR}}


@router.post('/analyze-example')
async def analyze_example(
    fileName: str = Form(...),
    bgmStyle: Optional[str] = Form('抒情钢琴/轻电子'),
    voiceStyle: Optional[str] = Form('温暖男声'),
):
    video_path = os.path.join(EXAMPLE_DIR, fileName)
    if not os.path.exists(video_path):
        raise HTTPException(404, f'文件不存在: {fileName}')

    progress_events = []

    def emit(evt):
        evt['timestamp'] = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime())
        progress_events.append(evt)

    emit({'stage': 'init', 'message': f'正在处理: {fileName}...'})

    processing_result = await process_video(video_path, on_progress=emit)

    transcript = ''
    if processing_result.get('transcriptLines') and len(processing_result['transcriptLines']) > 0:
        transcript = '\n'.join(processing_result['transcriptLines'])
    elif processing_result.get('transcript'):
        transcript = processing_result['transcript']

    if transcript:
        emit({'stage': 'transcript', 'message': f'语音识别完成，共识别 {len(processing_result.get("transcriptLines", []))} 句文案'})
    else:
        emit({'stage': 'transcript_warning', 'message': '语音识别未能获取文案，请在分析结果中手动补充'})

    frame_descriptions = [
        f'[{f["timeSec"]}秒] {f["description"]}'
        for f in processing_result.get('frames', [])
    ]

    emit({'stage': 'analyze', 'message': '正在深度分析文案结构、视觉节奏...'})

    analysis = await full_analysis(
        transcript or '未识别到文案，请手动补充',
        frame_descriptions if len(frame_descriptions) > 0 else None,
        bgmStyle,
        voiceStyle,
        processing_result.get('duration', 60),
        on_log=lambda level, step, message, detail: emit({
            'stage': f'llm:{step}',
            'level': level,
            'message': message,
            'detail': detail,
        })
    )

    emit({'stage': 'done', 'message': '分析完成'})

    frame_urls = []
    for f in processing_result.get('frames', []):
        rel = os.path.relpath(f['file'], OUTPUT_DIR).replace('\\', '/')
        frame_urls.append(f'/output/{rel}')

    audio_url = None
    if processing_result.get('audioPath') and os.path.exists(processing_result['audioPath']):
        rel = os.path.relpath(processing_result['audioPath'], OUTPUT_DIR).replace('\\', '/')
        audio_url = f'/output/{rel}'

    return {
        'success': True,
        'data': {
            'analysis': analysis,
            'processing': {
                'videoFileName': fileName,
                'duration': processing_result.get('duration', 0),
                'transcript': transcript,
                'transcriptLines': processing_result.get('transcriptLines', []),
                'frameCount': len(processing_result.get('frames', [])),
                'frameUrls': frame_urls,
                'audioPath': audio_url,
                'hasFfmpeg': processing_result.get('hasFfmpeg', False),
                'ffmpegError': processing_result.get('ffmpegError'),
            },
            'progress': progress_events,
        },
    }


@router.post('/analyze')
async def analyze(
    video: UploadFile = File(...),
    bgmStyle: Optional[str] = Form('抒情钢琴/轻电子'),
    voiceStyle: Optional[str] = Form('温暖男声'),
    visualStyle: Optional[str] = Form(None),
):
    if not video or not video.filename:
        raise HTTPException(400, '请上传视频文件')

    timestamp = int(time.time() * 1000)
    safe_name = ''.join(c for c in video.filename if c.isalnum() or c in '._- ')
    file_name = f'refvideo_{timestamp}_{safe_name}'
    file_path = os.path.join(OUTPUT_DIR, file_name)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(file_path, 'wb') as f:
        content = await video.read()
        f.write(content)

    progress_events = []

    def emit(evt):
        evt['timestamp'] = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime())
        progress_events.append(evt)

    emit({'stage': 'upload', 'message': '视频上传成功，开始处理...'})

    processing_result = await process_video(file_path, on_progress=emit)

    transcript = ''
    if processing_result.get('transcriptLines') and len(processing_result['transcriptLines']) > 0:
        transcript = '\n'.join(processing_result['transcriptLines'])
    elif processing_result.get('transcript'):
        transcript = processing_result['transcript']

    if transcript:
        emit({'stage': 'transcript', 'message': f'语音识别完成，共识别 {len(processing_result.get("transcriptLines", []))} 句文案'})
    else:
        emit({'stage': 'transcript_warning', 'message': '语音识别未能获取文案，请在分析结果中手动补充'})

    frame_descriptions = [
        f'[{f["timeSec"]}秒] {f["description"].replace(f, "")}'
        for f in processing_result.get('frames', [])
    ]

    emit({'stage': 'analyze', 'message': '正在深度分析文案结构、视觉节奏...'})

    analysis = await full_analysis(
        transcript or '未识别到文案，请手动补充',
        frame_descriptions if len(frame_descriptions) > 0 else None,
        bgmStyle,
        voiceStyle,
        processing_result.get('duration', 60),
        on_log=lambda level, step, message, detail: emit({
            'stage': f'llm:{step}',
            'level': level,
            'message': message,
            'detail': detail,
        })
    )

    emit({'stage': 'done', 'message': '分析完成'})

    frame_urls = []
    for f in processing_result.get('frames', []):
        rel = os.path.relpath(f['file'], OUTPUT_DIR).replace('\\', '/')
        frame_urls.append(f'/output/{rel}')

    audio_url = None
    if processing_result.get('audioPath') and os.path.exists(processing_result['audioPath']):
        rel = os.path.relpath(processing_result['audioPath'], OUTPUT_DIR).replace('\\', '/')
        audio_url = f'/output/{rel}'

    return {
        'success': True,
        'data': {
            'analysis': analysis,
            'processing': {
                'videoFileName': video.filename,
                'duration': processing_result.get('duration', 0),
                'transcript': transcript,
                'transcriptLines': processing_result.get('transcriptLines', []),
                'frameCount': len(processing_result.get('frames', [])),
                'frameUrls': frame_urls,
                'audioPath': audio_url,
                'hasFfmpeg': processing_result.get('hasFfmpeg', False),
                'ffmpegError': processing_result.get('ffmpegError'),
            },
            'progress': progress_events,
        },
    }


@router.get('/frame/{job_id}/{frame_file}')
async def get_frame(job_id: str, frame_file: str):
    file_path = os.path.join(OUTPUT_DIR, job_id, 'frames', frame_file)
    if os.path.exists(file_path):
        return FileResponse(file_path, media_type='image/jpeg')
    raise HTTPException(404, '图片不存在')
