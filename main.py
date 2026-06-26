import sys
import os
import time
from pathlib import Path
from contextlib import asynccontextmanager

_syspath_add = os.path.dirname(os.path.abspath(__file__))
if _syspath_add not in sys.path:
    sys.path.insert(0, _syspath_add)

from fastapi import FastAPI, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Scope, Receive, Send, Message

from routes.video_parser import router as video_parser_router
from routes.data_filler import router as data_filler_router
from routes.video_producer import router as video_producer_router
from routes.pipeline import router as pipeline_router
from routes.video_upload import router as video_upload_router
from routes.memory import router as memory_router

from services.logger import get_logger

_http_log = get_logger('http')


class LoggingMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app
        self.ignored_paths = {'/api/health', '/docs', '/openapi.json', '/favicon.ico'}

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return

        path = scope.get('path', '')
        method = scope.get('method', '')

        if path in self.ignored_paths or path.startswith('/output') or path.startswith('/example') or '/progress/' in path:
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 0
        response_body_size = 0

        async def wrapped_send(message: Message):
            nonlocal status_code, response_body_size
            if message['type'] == 'http.response.start':
                status_code = message['status']
            elif message['type'] == 'http.response.body':
                response_body_size += len(message.get('body', b''))
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as e:
            elapsed_ms = (time.perf_counter() - start) * 1000
            _http_log.error(f'{method} {path} \u2192 500 ({elapsed_ms:.0f}ms) ERROR: {e}')
            raise

        elapsed_ms = (time.perf_counter() - start) * 1000
        size_kb = response_body_size / 1024
        if 500 > status_code >= 400:
            _http_log.warning(f'{method} {path} \u2192 {status_code} ({elapsed_ms:.0f}ms) [{size_kb:.1f}KB]')
        elif status_code >= 500:
            _http_log.error(f'{method} {path} \u2192 {status_code} ({elapsed_ms:.0f}ms) [{size_kb:.1f}KB]')
        else:
            _http_log.info(f'{method} {path} \u2192 {status_code} ({elapsed_ms:.0f}ms) [{size_kb:.1f}KB]')


@asynccontextmanager
async def lifespan(app: FastAPI):
    from services.config import DEEPSEEK_MODEL, IMAGE_MODEL, VOLCANO_RESOURCE_ID, VOLCANO_VOICE
    _http_log.success('服务启动  端口: 3001')
    _http_log.info(f'DeepSeek 模型: {DEEPSEEK_MODEL}')
    _http_log.info(f'文生图模型:   {IMAGE_MODEL}')
    _http_log.info(f'语音合成:     豆包TTS {VOLCANO_RESOURCE_ID} ({VOLCANO_VOICE})')
    _http_log.info(f'访问地址:     http://localhost:5173/')

    from services.video_composer_service import check_ffmpeg
    if check_ffmpeg():
        _http_log.success('FFmpeg 已就绪')
    else:
        _http_log.warning('FFmpeg 未安装 — 视频合成将不可用')

    _http_log.info('API 文档: http://localhost:3001/docs')
    yield
    _http_log.info('服务关闭')


app = FastAPI(title='人生副本视频工厂', lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)
app.add_middleware(LoggingMiddleware)

app.include_router(video_parser_router, prefix='/api/video-parser')
app.include_router(data_filler_router, prefix='/api/data-filler')
app.include_router(video_producer_router, prefix='/api/video-producer')
app.include_router(pipeline_router, prefix='/api/pipeline')
app.include_router(video_upload_router, prefix='/api/video')
app.include_router(memory_router, prefix='/api/memory')

output_dir = Path(__file__).parent.parent / 'output'
example_dir = Path(__file__).parent.parent / 'example'

if output_dir.exists():
    app.mount('/output', StaticFiles(directory=str(output_dir)), name='output')
if example_dir.exists():
    app.mount('/example', StaticFiles(directory=str(example_dir)), name='example')


@app.post('/api/upload')
async def upload_file(video: UploadFile = File(...)):
    if not video or not video.filename:
        return {'error': '没有上传文件'}
    import time as _time
    file_path = output_dir / f'upload_{int(_time.time() * 1000)}{Path(video.filename).suffix}'
    output_dir.mkdir(parents=True, exist_ok=True)
    content = await video.read()
    file_path.write_bytes(content)
    return {
        'success': True,
        'filePath': str(file_path),
        'fileName': video.filename,
        'fileSize': len(content),
    }


@app.get('/api/health')
async def health():
    from datetime import datetime
    return {
        'status': 'ok',
        'timestamp': datetime.utcnow().isoformat() + 'Z',
    }


if __name__ == '__main__':
    import uvicorn
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('0.0.0.0', 3001))

    config = uvicorn.Config(
        'main:app',
        host='0.0.0.0',
        port=3001,
        reload=False,
        timeout_keep_alive=300,
        timeout_graceful_shutdown=10,
        log_level='info',
    )
    server = uvicorn.Server(config=config)
    server.run(sockets=[sock])
