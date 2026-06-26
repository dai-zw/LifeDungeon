"""自动审核审核循环 — 通用脚本
用法: python tests/run_loop.py
"""
import requests, time, json, sys, os

BASE = os.getenv('LIFEDUNGEON_API', 'http://localhost:3001')

profession = sys.argv[1] if len(sys.argv) > 1 else '代驾司机'
max_retries = int(sys.argv[2]) if len(sys.argv) > 2 else 3

def start():
    r = requests.post(f'{BASE}/api/pipeline/start',
                      json={'profession': profession, 'style': 'life_copy', 'force': True})
    if r.status_code == 200:
        data = r.json()
        print(f'Job started: {data.get("jobId")}')
        return data['jobId']
    print(f'Start failed: {r.status_code} {r.text}')
    return None

def wait_complete(job_id, timeout=3600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = requests.get(f'{BASE}/api/pipeline/progress/{job_id}')
        if r.status_code == 200:
            data = r.json()
            status = data.get('status', '')
            pct = data.get('progress', 0)
            print(f'  [{status}] {pct}%')
            if status == 'completed':
                return data
            elif status in ('failed', 'error'):
                print(f'FAILED: {data}')
                return None
        time.sleep(30)
    print('TIMEOUT')
    return None

for attempt in range(1, max_retries + 1):
    print(f'\n=== Round {attempt}/{max_retries} ===')
    job_id = start()
    if not job_id:
        continue
    result = wait_complete(job_id)
    if not result:
        continue
    print(f'Result: {result.get("result", {}).get("videoFile", "???")}')
    break
