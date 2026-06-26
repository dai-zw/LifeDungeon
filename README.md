# LifeDungeon

> One profession, one dungeon. AI unlocks them all.

**LifeDungeon** 是一个全自动 AI 短视频生成工厂。你只需输入一个职业名称，它就会端到端生成一部"人生副本"系列竖屏短片——从脚本、配音、文生图到视频合成，全程无人干预。

## 效果示例

输入 `代驾司机` → 输出 3 分钟竖屏短片，日系动画风格，女声旁白 + BGM + 自动字幕：

> *100种人生副本，今天要解锁的是——代驾司机，Level One。*
> *Level Two，你学会提速... Level Eight，凌晨三点半，最后一单送到。*

## 技术架构

```
用户输入: 职业名称
    │
    ├─ Step 1: 职业数据搜索
    ├─ Step 2: LLM 脚本生成 (DeepSeek)
    ├─ Step 3: TTS 逐组配音 (火山引擎 豆包)
    ├─ Step 4: AI 文生图 (火山引擎 seedream)
    ├─ Step 5: 智能字幕拆分
    ├─ Step 6: FFmpeg 视频合成
    └─ Step 7: AI 自动审核 + 修复循环
```

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env 填入你的 API Keys

# 3. 准备参考图片
mkdir -p 主角色形象
# 放入 主角色形象.jpg

# 4. 启动服务
python -m uvicorn main:app --port 3001

# 5. 触发生成
curl -X POST http://localhost:3001/api/pipeline/start \
  -H "Content-Type: application/json" \
  -d '{"profession":"外卖骑手","style":"life_copy"}'
```

## 目录结构

```
backend-python/
├── services/          # 18个核心服务模块
├── memory/styles/     # 风格模板 (JSON 驱动)
├── main.py            # FastAPI 入口
├── .env.example       # 环境变量模板
└── requirements.txt   # Python 依赖
```

## License

MIT
