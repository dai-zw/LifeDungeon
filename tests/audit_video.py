"""审核最新生成的视频 — 通用脚本
用法: python tests/audit_video.py <job_id>
"""
import sys, os, json, glob

_basedir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _basedir)
sys.path.insert(0, os.path.join(_basedir, 'services'))
from video_audit_service import VideoAudit

# 自动找最新 output 目录，或命令行指定
if len(sys.argv) > 1:
    job_id = sys.argv[1]
    job_dir = os.path.join(_basedir, 'output', job_id)
else:
    job_dirs = sorted(glob.glob(os.path.join(_basedir, 'output', 'job_*')), reverse=True)
    if not job_dirs:
        print('No job directory found in output/')
        sys.exit(1)
    job_dir = job_dirs[0]

# 找视频文件
mp4_files = glob.glob(os.path.join(job_dir, '*.mp4'))
if not mp4_files:
    print(f'No mp4 found in {job_dir}')
    sys.exit(1)
video_path = mp4_files[0]

auditor = VideoAudit(
    video_path=video_path,
    job_dir=job_dir,
    profession='待检测',
    style='life_copy'
)
result = auditor.run_all()

print('=' * 60)
print('AUDIT RESULT')
print('=' * 60)
for issue in result.get('issues', []):
    print(f'  XX [{issue["category"]}] {issue["desc"]}')
for p in result.get('passed', []):
    print(f'  OK [{p["category"]}] {p["desc"]}')
print(f'\nOverall: {"PASS" if result.get("pass") else "FAIL"}')
print(f'Video: {video_path}')
