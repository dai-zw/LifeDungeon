"""触发管线并等待完成"""
import requests, json, time

resp = requests.post('http://localhost:3001/api/pipeline/start', json={
    'profession': '代驾司机', 'style': 'life_copy', 'force': False
}, timeout=300)
data = resp.json()
print(json.dumps(data, ensure_ascii=False))
job_id = data.get('jobId')
if not job_id:
    print("ERROR: no jobId")
    exit(1)

for i in range(360):
    time.sleep(5)
    try:
        pr = requests.get(f'http://localhost:3001/api/pipeline/progress/{job_id}', timeout=30)
        pdata = pr.json()
        status = pdata.get('status', '')
        step = pdata.get('step', '')
        msg = pdata.get('message', '')
        print(f'[{step}] {status}: {msg}')
        if status in ('completed', 'failed', 'error'):
            print(json.dumps(pdata, ensure_ascii=False, indent=2))
            break
    except Exception as e:
        print(f'  poll error: {e}')
