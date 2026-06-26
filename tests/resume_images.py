"""补全缺失图片 — 通用续传脚本
用法: 修改 JOB_DIR 和 CACHE_FILE 指向你的 job 目录和缓存文件
"""
import asyncio, sys, os, json

_basedir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _basedir not in sys.path:
    sys.path.insert(0, _basedir)

from services.volcano_image_service import generate_image

# ── 配置：修改为你的实际路径 ──
JOB_DIR = os.path.join(_basedir, 'output', 'your_job_id_here')
CACHE_FILE = os.path.join(_basedir, 'memory', 'cache', '代驾司机_life_copy.json')

with open(CACHE_FILE, 'r', encoding='utf-8') as f:
    cache = json.load(f)

prompts = cache.get('imagePrompts', [])
total = len(prompts)
print(f'Total prompts: {total}')

existing = set()
for f in os.listdir(JOB_DIR):
    if f.startswith('frame_') and f.endswith('.png') and '_raw' not in f:
        try:
            num = int(f.replace('frame_', '').replace('.png', ''))
            existing.add(num)
        except ValueError:
            pass

missing = sorted(set(range(0, total + 1)) - existing)
print(f'Existing: {len(existing)}, Missing: {len(missing)}')
if missing:
    print(f'  Range: {missing[0]}~{missing[-1]}')

async def main():
    success = 0
    for idx in missing:
        prompt = prompts[idx - 1] if idx > 0 else None
        frame_name = f'frame_{idx:03d}'
        file_path = os.path.join(JOB_DIR, frame_name + '.png')
        if os.path.exists(file_path):
            print(f'  #{idx} exists, skip')
            continue
        print(f'  Generating #{idx}/{total}: {str(prompt)[:80]}...')
        try:
            await generate_image(prompt, idx, JOB_DIR, use_reference=True)
            success += 1
            print(f'  #{idx} OK ({success}/{len(missing)})')
        except Exception as e:
            print(f'  #{idx} FAIL: {e}')

    print(f'\nDone: {success} ok')
    image_results = []
    for i in range(0, total + 1):
        fpath = os.path.join(JOB_DIR, f'frame_{i:03d}.png')
        if os.path.exists(fpath):
            image_results.append({'fileName': f'frame_{i:03d}.png', 'filePath': fpath})
    cache['imageResults'] = image_results
    cache['cachedOutputDir'] = JOB_DIR
    with open(CACHE_FILE, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    print(f'Cache updated: {len(image_results)} images')

asyncio.run(main())
