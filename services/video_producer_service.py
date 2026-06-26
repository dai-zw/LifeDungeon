from datetime import datetime


def generate_all(script, template, profession, visual_style):
    image_prompts = _generate_image_prompts_internal(script, visual_style)
    jianying_guide = _generate_jianying_guide_internal(profession, len(image_prompts), script.get('totalDuration', 60))
    bgm_recommendations = _generate_bgm_internal(script, profession)
    full_script_result = generate_full_script(script, image_prompts)

    return {
        'script': full_script_result,
        'imagePrompts': image_prompts,
        'jianyingGuide': jianying_guide,
        'bgmRecommendations': bgm_recommendations,
        'metadata': {
            'profession': profession,
            'generatedAt': datetime.now().isoformat(),
            'visualStyle': visual_style,
            'totalImages': len(image_prompts),
            'totalDuration': script.get('totalDuration', 60)
        }
    }


def generate_full_script(script, image_prompts):
    segments = []
    for i, seg in enumerate(script['segments']):
        segments.append({
            'index': i + 1,
            'timeRange': f"{seg['startTime']}-{seg['endTime']}秒",
            'text': seg['text'],
            'emotion': seg['emotion'],
            'emotionMark': get_emotion_mark(seg['emotion']),
            'visualDescription': image_prompts[i]['visual'] if i < len(image_prompts) else ''
        })

    markdown = f"# {script['profession']} - 人生副本视频脚本\n\n"
    markdown += f"> 视觉风格：{script['visualStyle']}\n"
    markdown += f"> 总时长：{script['totalDuration']}秒\n"
    markdown += f"> 总段落：{len(segments)}段\n\n"
    markdown += '---\n\n'

    for seg in segments:
        markdown += f"## 画面{seg['index']}（{seg['timeRange']}）\n\n"
        markdown += f"**情绪**：{seg['emotion']} {seg['emotionMark']}\n\n"
        markdown += f"**文案**：{seg['text']}\n\n"
        markdown += f"**画面描述**：{seg['visualDescription']}\n\n"
        markdown += '---\n\n'

    return {'segments': segments, 'markdown': markdown}


def get_emotion_mark(emotion):
    emotion_map = {
        '好奇/震惊': '🔴 紧张',
        '代入': '🟡 平静',
        '心酸': '🔵 压抑',
        '压抑': '🔵 压抑',
        '共鸣': '🟡 共鸣',
        '揭秘': '🟣 悬念',
        '冲击': '🔴 震撼',
        '思考': '🟢 思考',
        '温暖': '🟠 温暖',
        '留白': '⚪ 留白',
        '温暖/感动': '🟠 温暖'
    }
    return emotion_map.get(emotion, '⚪ 中性')


def generate_image_prompts(script, visual_style):
    return _generate_image_prompts_internal(script, visual_style)


def _generate_image_prompts_internal(script, visual_style):
    style_map = {
        'documentary': {'name': '纪实摄影', 'suffix': '纪实摄影风格，真实自然光线', 'ar': '--ar 9:16'},
        'cinematic': {'name': '电影感', 'suffix': '电影感画面，戏剧性光影，高对比度', 'ar': '--ar 9:16'},
        'illustration': {'name': '温暖插画', 'suffix': '温暖治愈插画风格，柔光，低饱和度', 'ar': '--ar 9:16'}
    }
    style = style_map.get(visual_style, style_map['documentary'])

    scene_templates = [
        '城市清晨，人物背影，广角镜头，晨光',
        '工作场景特写，人物手部动作，浅景深',
        '环境全景，人物在画面中占据1/3，自然光',
        '细节特写，标志性物品，柔和光线',
        '人物正面中景，表情自然，环境虚化',
        '俯拍角度，工作场景全貌，冷色调',
        '侧光人物剪影，暗调背景，孤独氛围',
        '温暖瞬间，人物微笑，暖光从左侧打来',
        '夕阳逆光，人物背影走向远方，黄金时刻',
        '空镜，城市夜景/清晨街道，情绪氛围'
    ]

    results = []
    for i, seg in enumerate(script['segments']):
        prompt_base = seg.get('visual', '')

        if not prompt_base:
            prompt_base = scene_templates[i % len(scene_templates)]

        full_prompt = f"{script['profession']}，{prompt_base}，{style['suffix']}，{style['ar']}"

        results.append({
            'index': i + 1,
            'timeRange': f"{seg['startTime']}-{seg['endTime']}秒",
            'text': seg['text'],
            'prompt': full_prompt,
            'simplifiedPrompt': f"{prompt_base.split('，')[0]}，{style['suffix']}",
            'emotion': seg['emotion'],
            'visual': prompt_base,
            'style': style['name']
        })

    return results


def generate_jianying_guide(profession, image_count, duration):
    return _generate_jianying_guide_internal(profession, image_count, duration)


def _generate_jianying_guide_internal(profession, image_count, duration):
    per_image_duration = round(duration / image_count, 1)
    padded_count = str(image_count).zfill(2)

    guide = f'''
# 剪映工程操作手册：{profession}的人生副本

---

## 📦 素材准备

| 类型 | 数量 | 说明 |
|------|------|------|
| 图片 | {image_count}张 | 按提示词生成后，编号为 01-{padded_count} |
| BGM | 1个文件 | 抒情钢琴或轻电子曲目，时长≥{duration}秒 |
| 配音 | 剪映内置 | 使用文本朗读功能 |

---

## 🎬 详细操作步骤

### 第一步：创建项目

1. 打开剪映专业版
2. 点击左上角 **「开始创作」**
3. 在右侧面板设置：
   - **比例**：9:16（竖屏）
   - **分辨率**：1080 × 1920
   - **帧率**：30fps

### 第二步：导入素材

1. 点击左侧 **「媒体」** → **「导入」**
2. 找到图片文件夹，按编号顺序全选 → 打开
3. 将图片按顺序拖入时间轴主轨道
4. 每张图片默认时长 5 秒 → **全部选中**，右键 → **「时长」** → 输入 **{per_image_duration}秒**

### 第三步：设置图片动画（关键！）

1. 选中第1张图片
2. 点击右上角 **「动画」** → **「入场」** → 选择 **「轻微放大」**
3. 调整动画时长：**{per_image_duration}秒**（覆盖整张图片时长）
4. 对每张图片重复此操作
   - 💡 快捷方式：选中第1张，右键 → **「复制属性」** → 选中其他图片 → **「粘贴属性」**

### 第四步：添加转场效果

1. 点击两张图片之间的 **「转场」** 图标
2. 选择 **「基础」** → **「淡入淡出」**
3. 设置转场时长：**0.5秒**
4. 应用到全部：点击 **「应用到全部」**

### 第五步：添加字幕

1. 点击顶部菜单 **「文本」** → **「新建文本」** → **「默认文本」**
2. 在播放器下方输入对应文案
3. 字体设置：
   - **字体**：抖音体 / 新青年体 / 手写体
   - **颜色**：白色
   - **描边**：黑色，2px
   - **大小**：字号 12-14
   - **位置**：画面下方 1/3 处
4. 动画设置（重要！）：
   - 选中文本 → **「动画」** → **「入场」** → **「打字机」**
   - 速度：**0.3秒/字**

### 第六步：添加配音（AI语音）

1. 点击顶部 **「文本」** → **「新建文本」**
2. 将完整文案粘贴为一个文本块
3. 选中文本 → 点击 **「朗读」**（工具栏右侧）
4. 选择音色：
   - 推荐：**「温暖女声」** 或 **「新闻男声」**
   - 备选：**「情感女声」**
5. 语速设置：**1.1倍速**
6. 音量：**100%**
7. 点击 **「开始朗读」**
8. 朗读完成后，删除原始文本（保留音频轨道）
9. 将音频轨道对齐时间轴开头

### 第七步：添加BGM

1. 点击左侧 **「音频」** → **「导入」** → 选择BGM文件
2. 将BGM拖入音频轨道
3. BGM设置：
   - **音量**：**20%**（不掩盖配音）
   - **淡入**：前3秒从 0→20%
   - **淡出**：最后5秒从 20%→0%
   - 💡 操作：选中BGM → 拖动音量线上的控制点

### 第八步：添加音效（可选）

1. 顶部菜单 **「音频」** → **「音效」**
2. 搜索以下音效并拖入：

| 位置 | 音效 | 音量 |
|------|------|------|
| 开头 | "冲击波" | 30% |
| 数字出现时 | "叮" | 25% |
| 转场处 | "嗖" / "whoosh" | 20% |
| 高潮转折 | "心跳" | 15% |
| 结尾 | "余韵" / "回声" | 30% |

### 第九步：检查与微调

1. **口型对齐**：检查字幕出现时间是否与配音同步
2. **节奏卡点**：在数字或关键信息处微调停顿（拖动音频分割点）
3. **音量平衡**：整体播放一遍，调整配音/BGM/音效比例
4. **色彩统一**：
   - 选中所有图片 → **「调节」** → 统一调色
   - 推荐滤镜：**「轻胶片」** 或 **「日系」** ，强度 30-50%

### 第十步：导出

1. 点击右上角 **「导出」**
2. 设置：
   - **格式**：MP4
   - **分辨率**：1080p
   - **码率**：推荐（8Mbps）
   - **帧率**：30fps
   - **编码**：H.264
3. **文件名**：{profession}_人生副本_001.mp4
4. 选择保存路径 → 点击 **「导出」**

---

## ✅ 操作清单

- [ ] 图片全部导入并按序排列
- [ ] 每张图片设置轻微缩放动画
- [ ] 转场设置为淡入淡出0.5秒
- [ ] 字幕打字机效果同步配音
- [ ] BGM音量20%，淡入淡出
- [ ] 音效在关键点触发
- [ ] 全片检查无黑屏
- [ ] 导出MP4 1080p

---

## 🎯 预计完成时间

按照以上步骤，从开始到导出，预计需要 **15-25 分钟**。
'''

    return guide


def generate_bgm_recommendations(emotion, profession):
    return _generate_bgm_internal({'segments': [{'emotion': emotion or '温暖'}]}, profession or '未知职业')


def _generate_bgm_internal(script, profession):
    dominant_emotion = _get_dominant_emotion_from_script(script)

    bgm_map = {
        '压抑': [
            {'name': 'Silent Night', 'artist': 'Pianoboy', 'style': '抒情钢琴', 'source': '网易云音乐'},
            {'name': 'Lonely', 'artist': 'July', 'style': '轻电子', 'source': '网易云音乐'},
            {'name': 'The Truth That You Leave', 'artist': 'Pianoboy', 'style': '抒情钢琴', 'source': '网易云音乐'}
        ],
        '温暖': [
            {'name': 'River Flows In You', 'artist': 'Yiruma', 'style': '抒情钢琴', 'source': '网易云音乐'},
            {'name': 'Summer', 'artist': '久石让', 'style': '轻音乐', 'source': '网易云音乐'},
            {'name': 'Bloom of Youth', 'artist': 'Key Sounds Label', 'style': '轻音乐', 'source': '网易云音乐'}
        ],
        '冲击': [
            {'name': 'Time', 'artist': 'Hans Zimmer', 'style': '史诗管弦', 'source': '网易云音乐'},
            {'name': 'Experience', 'artist': 'Ludovico Einaudi', 'style': '现代古典', 'source': '网易云音乐'}
        ],
        '思考': [
            {'name': "Comptine d'un autre été", 'artist': 'Yann Tiersen', 'style': '钢琴独奏', 'source': '网易云音乐'},
            {'name': 'Merry Christmas Mr.Lawrence', 'artist': '坂本龙一', 'style': '钢琴独奏', 'source': '网易云音乐'}
        ],
        'default': [
            {'name': '夜的钢琴曲', 'artist': '石进', 'style': '抒情钢琴', 'source': '网易云音乐'},
            {'name': '天空之城', 'artist': '久石让', 'style': '轻音乐', 'source': '网易云音乐'}
        ]
    }

    recommendations = bgm_map.get(dominant_emotion, bgm_map['default'])

    return {
        'profession': profession,
        'dominantEmotion': dominant_emotion,
        'recommendations': recommendations,
        'usage': {
            'volume': '20%',
            'fadeIn': '前3秒从0到20%',
            'fadeOut': '最后5秒从20%到0%'
        },
        'tips': '推荐使用剪映「音频」→「音乐」→「搜索」直接查找以上曲目，或从网易云下载后导入'
    }


def get_dominant_emotion_from_script(script):
    if not script.get('segments') or len(script['segments']) == 0:
        return 'default'

    emotions = {}
    for s in script['segments']:
        emotion = s.get('emotion', '中性')
        emotions[emotion] = emotions.get(emotion, 0) + 1

    sorted_emotions = sorted(emotions.items(), key=lambda x: x[1], reverse=True)
    top = sorted_emotions[0][0] if sorted_emotions else 'default'

    if '压抑' in top or '心酸' in top:
        return '压抑'
    if '温暖' in top or '感动' in top:
        return '温暖'
    if '冲击' in top or '震惊' in top:
        return '冲击'
    if '思考' in top or '留白' in top:
        return '思考'
    return 'default'


def _get_dominant_emotion_from_script(script):
    return get_dominant_emotion_from_script(script)
