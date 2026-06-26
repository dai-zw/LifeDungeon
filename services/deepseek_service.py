import json
import time
import httpx
from .config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL
from .logger import get_logger

_log = get_logger(__name__)

IS_THINKING_MODEL = 'v4-pro' in DEEPSEEK_MODEL or 'r1' in DEEPSEEK_MODEL

EMOTION_SCORE_MAP = {
    '好奇/震惊': 8, '震惊': 8, '好奇': 7,
    '代入': 6, '心酸': 5, '压抑': 4,
    '共鸣': 6, '揭秘': 7, '冲击': 8,
    '思考': 6, '温暖': 8, '留白': 7,
}


def get_emotion_score(emotion):
    return EMOTION_SCORE_MAP.get(emotion, 5)


async def call_deepseek(messages, max_tokens=4096, temperature=0.7, on_log=None, call_label='DeepSeek', enable_thinking=False):
    body = {
        'model': DEEPSEEK_MODEL,
        'messages': messages,
        'stream': False,
        'max_tokens': max_tokens,
        'temperature': temperature,
    }

    if IS_THINKING_MODEL and enable_thinking:
        body['thinking'] = {'type': 'enabled'}
        body['reasoning_effort'] = 'high'

    _log.debug(f'[{call_label}] 发送请求 model={DEEPSEEK_MODEL} max_tokens={max_tokens} temp={temperature} thinking={enable_thinking}')

    if on_log:
        system_msg = next((m['content'] for m in messages if m['role'] == 'system'), '')
        user_msg = next((m['content'] for m in messages if m['role'] == 'user'), '')
        on_log('info', 'llm', f'>>> {call_label} 请求 ({DEEPSEEK_MODEL}, temp={temperature}, maxTokens={max_tokens}, thinking={enable_thinking})', {
            'systemPromptLen': len(system_msg),
            'userPromptLen': len(user_msg),
        })
        on_log('info', 'llm', f'System Prompt: {system_msg[:200]}...', None)
        on_log('info', 'llm', f'User Prompt: {user_msg[:300]}...', {'fullUserPrompt': user_msg})

    start_time = time.time()

    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f'{DEEPSEEK_BASE_URL}/chat/completions',
                headers={
                    'Content-Type': 'application/json',
                    'Authorization': f'Bearer {DEEPSEEK_API_KEY}',
                },
                json=body,
            )
    except Exception as err:
        elapsed = round((time.time() - start_time), 1)
        _log.error(f'[{call_label}] 网络异常 ({elapsed}s): {err}')
        if on_log:
            on_log('error', 'llm', f'<<< {call_label} 网络错误 ({elapsed}s): {err}', None)
        raise

    elapsed = round((time.time() - start_time), 1)

    if response.status_code != 200:
        err_text = response.text[:500]
        _log.error(f'[{call_label}] HTTP {response.status_code} ({elapsed}s): {err_text[:200]}')
        if on_log:
            on_log('error', 'llm', f'<<< {call_label} HTTP {response.status_code} ({elapsed}s)', {
                'status': response.status_code,
                'body': err_text,
            })
        raise Exception(f'DeepSeek API 错误 [{response.status_code}]: {err_text}')

    data = response.json()

    message = (data.get('choices') or [{}])[0].get('message', {})
    content = message.get('content', '') or ''
    reasoning_content = message.get('reasoning_content', '') or ''

    if not content and reasoning_content:
        content = reasoning_content
        if on_log:
            on_log('warn', 'llm', 'content 为空，使用 reasoning_content 作为回复', None)

    if enable_thinking and reasoning_content and content != reasoning_content:
        if on_log:
            reasoning_preview = reasoning_content[:200] + ('...' if len(reasoning_content) > 200 else '')
            on_log('info', 'llm', f'🧠 思考过程: {reasoning_preview}', {'reasoningLength': len(reasoning_content)})

    usage = data.get('usage', {})

    prompt_tokens = usage.get('prompt_tokens', '?')
    completion_tokens = usage.get('completion_tokens', '?')
    reasoning_len = len(reasoning_content)
    _log.success(f'[{call_label}] 响应完成 ({elapsed}s) tokens: 入{prompt_tokens}/出{completion_tokens} content={len(content)}字 reasoning={reasoning_len}字')

    if on_log:
        content_preview = content[:300] + ('...' if len(content) > 300 else '')
        on_log('success', 'llm', f'<<< {call_label} 响应 ({elapsed}s) | tokens: 入{usage.get("prompt_tokens", "?")}/出{usage.get("completion_tokens", "?")}', {
            'elapsed': elapsed,
            'promptTokens': usage.get('prompt_tokens'),
            'completionTokens': usage.get('completion_tokens'),
            'totalTokens': usage.get('total_tokens'),
            'contentLength': len(content),
            'reasoningLength': len(reasoning_content),
        })
        on_log('info', 'llm', f'📝 回复: {content_preview}', {'fullResponse': content})

    return content


# ═══════════════════════════════════════════════════════════════
# 职业分类系统 — 让 prompt 根据职业类型自动适配
# ═══════════════════════════════════════════════════════════════

# 职业类型 → 标签
PROFESSION_TYPES = {
    '外卖骑手': ('physical', '体力劳动型'),
    '外卖员': ('physical', '体力劳动型'),
    '快递员': ('physical', '体力劳动型'),
    '网约车司机': ('physical', '体力劳动型'),
    '代驾司机': ('physical', '体力劳动型'),
    '渔民': ('physical', '体力劳动型'),
    '环卫工人': ('physical', '体力劳动型'),
    '工地塔吊司机': ('physical_danger', '高危体力型'),
    '消防员': ('physical_danger', '高危救援型'),
    '流水线工人': ('craftsman', '手艺/制造型'),
    '服装厂女工': ('craftsman', '手艺/制造型'),
    '早餐店老板': ('craftsman', '手艺/制造型'),
    '程序员': ('tech', '脑力/技术型'),
    '新媒体编辑': ('tech', '脑力/技术型'),
    '教师': ('service_emotion', '服务/人际型'),
    '夜班护士': ('service_emotion', '服务/人际型'),
    '敬老院护工': ('service_emotion', '服务/人际型'),
    '地铁安检员': ('service_emotion', '服务/人际型'),
    '心理咨询师': ('service_emotion', '服务/人际型'),
    '客服': ('service_emotion', '服务/人际型'),
    '销售': ('sales', '销售/压力型'),
    '房产中介': ('sales', '销售/压力型'),
}


def _classify_profession(profession: str) -> tuple:
    """返回 (type_key, type_label)"""
    for key, (t, label) in PROFESSION_TYPES.items():
        if key in profession or profession in key:
            return (t, label)
    return ('service_emotion', '服务/人际型')  # 默认


def _get_profession_essence(prof_type: str) -> str:
    """每个职业类型的本质描述"""
    essences = {
        'physical': '身体的磨损就是时间的刻度。每一单、每一公里、每一份餐，都是用膝盖、用腰、用睡眠换的。关注具体数字——里程数、订单数、爬楼层数、工作时长折算到每小时多少钱。',
        'physical_danger': '生命在刀尖上平衡。每一天都在和概率对赌——今天会不会是那个"万一"。关注具体的险境、身体极限、以及普通人看不到的职业本能。',
        'craftsman': '手艺就是命。重复同一个动作上万次，手指比脑子更先知道质量。关注材料、手感、身体记忆——这些东西不会写在任何书上。',
        'tech': '屏幕和键盘是新的车间。身体不动，但脑子在高速损耗。关注眼睛度数、腰椎间盘、Git提交记录、凌晨三点的线上事故——这些是程序员的真实工时表。',
        'service_emotion': '情绪是最重的劳动。每天接收他人的痛苦、愤怒、无助，然后还给对方平静。关注情感消耗、心理防线、以及那些"不能哭"的瞬间。',
        'sales': '信任是唯一的货币。每一次微笑背后都是一次人格透支。关注被拒绝的次数、电话时长、应酬的胃——这些才是真正的KPI。',
    }
    return essences.get(prof_type, essences['service_emotion'])


def _get_level_descriptions(prof_type: str) -> str:
    """不同职业类型的 Level 叙事不同"""
    descriptions = {
        'physical': """- Level 1：入行（第一天穿上制服，以为只是跑腿）
- Level 2：提速（开始理解倒计时比红灯更可怕）
- Level 3：体力极限（膝盖、腰椎、手腕的第一道裂缝）
- Level 4：天气/意外（暴雨、暴晒、车祸——不是"如果"而是"什么时候"）
- Level 5：被系统压榨（平台算法不会同情你）
- Level 6：尊严代价（被骂、被看不起、被当成工具）
- Level 7：认命（不是不想走，是不知道能走去哪）
- Level 8（结尾）：新人接棒，循环轮回""",
        'physical_danger': """- Level 1：入行（以为穿上制服就安全了）
- Level 2：第一次直面危险（心跳从60跳到120的那一秒）
- Level 3：身体极限与本能（训练到肌肉有了记忆）
- Level 4：生死之间（眼睁睁看着——不是每次都能救回来）
- Level 5：心理创伤（闭上眼睛，画面还在）
- Level 6：被遗忘的英雄（没有警铃的时候，你是谁）
- Level 7：认命（继续做，因为没人替你）
- Level 8（结尾）：新的警铃响起""",
        'craftsman': """- Level 1：学徒（第一次摸到工具，手在发抖）
- Level 2：熟练（闭着眼睛也能做，手比脑子快）
- Level 3：身体代价（手指变形、腰肌劳损、噪音耳鸣）
- Level 4：被替代的恐惧（机器来了，你的手艺还值钱吗）
- Level 5：订单/生计（外贸单取消，全车间人坐着发呆）
- Level 6：手艺人的骄傲（摸一块布就知道成本，但从不给自己买）
- Level 7：麻木（重复，重复，重复——时间融化了）
- Level 8（结尾）：新人坐在你的位置上""",
        'tech': """- Level 1：入行（第一个Hello World，以为一切都很简单）
- Level 2：加班文化（凌晨三点，屏幕是唯一还亮着的灯）
- Level 3：身体代价（颈椎、腰椎、胃——三件套齐了）
- Level 4：线上事故（一个bug让整个系统崩了，你在救火）
- Level 5：年龄焦虑（35岁不是数字，是简历上写不上去的东西）
- Level 6：被异化（你不是在写代码，你是在给系统交税）
- Level 7：认命（Ctrl+Z不了人生）
- Level 8（结尾）：新一届毕业生入职，比你便宜""",
        'service_emotion': """- Level 1：入行（以为自己在帮助别人，充满意义感）
- Level 2：第一次情感透支（听了8小时哭声，下班后自己坐在车里哭）
- Level 3：情绪劳动（微笑是工作服，脱下后才能面无表情）
- Level 4：边界崩塌（分不清哪些痛苦是你的，哪些是他们的）
- Level 5：身体代价（嗓子、耳朵、睡眠——都在替别人买单）
- Level 6：被误解（别人觉得你"只是聊聊天"，只有你知道有多重）
- Level 7：麻木/异化（你学会了不共情，因为共情会杀死你）
- Level 8（结尾）：下一个人推开你的门""",
        'sales': """- Level 1：入行（以为靠嘴巴吃饭很简单）
- Level 2：第一次被拒绝（100通电话是热身）
- Level 3：身体代价（胃、肝、脸——笑到僵，喝到吐）
- Level 4：信任透支（朋友觉得你"只有利用价值"）
- Level 5：业绩压力（月底的账，比谁的命都重）
- Level 6：孤独（车里是一个人唯一能哭的地方）
- Level 7：认命（继续笑着拨下一个号码）
- Level 8（结尾）：新人入职，比你更年轻""",
    }
    return descriptions.get(prof_type, descriptions['service_emotion'])


def _get_type_examples(prof_type: str, profession: str) -> str:
    """职业类型专属的反常识示例"""
    examples = {
        'physical': f'- 数字示例：不是"工资低"，而是"跑一单4块5，超时倒扣3块，平台抽成28%——数学好的骑手会在心里算完今天的账再决定吃不吃午饭"',
        'physical_danger': f'- 数字示例：不是"工作危险"，而是"去年全国35名消防员牺牲，平均年龄27岁。每次出警前他们不回头看——因为回头会想起自己也有家人"',
        'craftsman': f'- 数字示例：不是"工资低"，而是"踩1000次缝纫机挣23块钱。外贸单取消那天，全车间人坐在机器上发呆，老板说先回去等通知"',
        'tech': f'- 数字示例：不是"薪资高"，而是"25岁P6总包40万不是终点，35岁P8被优化后开滴滴才是。简历上写10年经验不如写28岁"',
        'service_emotion': f'- 数字示例：不是"压力大"，而是"一天接收8小时负面情绪，下班后需要2小时才能从别人的故事里走出来。耳朵里还是哭声的回音"',
        'sales': f'- 数字示例：不是"赚得多"，而是"底薪2500，不开单第二个月房租就交不起。上个月签了3单提成4万，这个月0单——收入曲线比心电图还刺激"',
    }
    return examples.get(prof_type, examples['service_emotion'])


def _get_profession_data_hint(prof_type: str, profession: str) -> str:
    """告诉 LLM 这个职业该关注哪些具体数据"""
    hints = {
        'physical': f'{profession}的真实时薪（不是月薪）、日均里程/订单数、身体损耗数据',
        'physical_danger': f'{profession}的事故率、牺牲人数、训练量、出警次数等真实安全数据',
        'craftsman': f'{profession}的计件单价、日均产量、材料成本、身体损耗数据',
        'tech': f'{profession}的分级薪资体系、年龄分布、加班/on-call数据、行业淘汰率',
        'service_emotion': f'{profession}的日均接待量、情感消耗数据、行业流失率、薪资与社会地位落差',
        'sales': f'{profession}的底薪与提成结构、成交率、日均电访量、行业淘汰周期',
    }
    return hints.get(prof_type, hints['service_emotion'])


def _get_profession_narrative_hint(prof_type: str) -> str:
    """告诉 LLM 这个职业类型的故事该怎么讲"""
    hints = {
        'physical': '用身体做叙事主线——膝盖、腰部、手腕、脚底的磨损就是故事的时间轴',
        'physical_danger': '用"差一点"做叙事主线——每一次都差一点出事，但你知道总有一天不会差那一点',
        'craftsman': '用手做叙事主线——手指的变形速度、老茧的厚度、工具的磨损程度',
        'tech': '用屏幕做叙事主线——屏幕亮着的时间、键盘的磨损、Git的提交记录',
        'service_emotion': '用情绪做叙事主线——每天接收多少痛苦、还回去多少平静、自己还剩多少',
        'sales': '用拒绝做叙事主线——被拒绝的次数、喝酒的杯数、签单的笔数',
    }
    return hints.get(prof_type, hints['service_emotion'])


async def generate_script_with_llm(profession_data, on_log=None, style_context='', style_profile=None):
    profession = profession_data.get('profession') or (profession_data.get('data') or {}).get('profession') or '未知职业'
    data = profession_data.get('data', profession_data)
    data_source = data.get('_source', '人生副本视频工厂数据库')
    _log.info(f'[脚本生成] 职业={profession} 开始 (数据来源: {data_source})')

    # ── 只提取非通用的数据作为提示，通用数据丢弃 ──
    is_generic = '通用数据模板' in data_source or '请提供更具体' in data_source
    hints_text = ''
    if not is_generic:
        pains = '；'.join(data.get('pain_points', []))
        secrets = '；'.join(data.get('secrets', []))
        warm_moment = data.get('warm_moment', '')
        items = '、'.join(data.get('iconic_items', []))
        work_hours = data.get('work_hours', '')
        income = data.get('income', '')
        hints_text = f"""
参考数据（仅供参考，请用你的训练知识补充更多细节）：
- 工作时长：{work_hours}
- 收入范围：{income}
- 痛点：{pains}
- 温暖瞬间：{warm_moment}
- 行业秘密：{secrets}
- 标志物品：{items}"""
    else:
        _log.info(f'[脚本生成] 职业={profession} 无真实数据，LLM 自主补充')

    # ── 应用风格方案参数 ──
    script_cfg = (style_profile or {}).get('script', {})
    max_len = script_cfg.get('sentenceMaxLen', 22)
    seg_range = script_cfg.get('totalSegments', (150, 300))
    structure = script_cfg.get('structure', '')
    mood = script_cfg.get('mood', '')
    techniques = script_cfg.get('techniques', [])
    emotion_curve = script_cfg.get('emotionCurve', [])
    narrative_system = script_cfg.get('narrativeSystem', 'Level递进')
    person = script_cfg.get('person', '第二人称「你」')
    target_duration = (style_profile or {}).get('duration', {}).get('defaultSec', 540)

    # 构建情绪曲线描述
    emotion_curve_desc = ''
    if emotion_curve:
        steps = [f"{e['phase']}({e['emotion']})" for e in emotion_curve]
        emotion_curve_desc = ' → '.join(steps)

    # 构建技巧列表
    techniques_desc = ''
    if techniques:
        techniques_desc = '\n'.join([f'  - {t}' for t in techniques])

    # ── 职业类型分类 → 定制叙事框架 ──
    prof_type, prof_context = _classify_profession(profession)

    # ── 职业类型专属 Level 描述 ──
    level_descriptions = _get_level_descriptions(prof_type)

    # ── 职业类型专属示例（提示 LLM 正确方向）──
    type_examples = _get_type_examples(prof_type, profession)

    system_prompt = f"""你是"体验100种人生副本"系列视频的首席文案导演，也是各行各业的深度研究者。
你必须严格遵循以下黄金模板创作文案。

【系列标识】
格式：以"100种人生副本"开头，第二句"今天要解锁的是[职业名]Level One"

【职业类型：{prof_context}】
你正在写的职业属于「{prof_context}」。理解这个职业的本质：
{_get_profession_essence(prof_type)}

【叙事系统：{narrative_system}】
用游戏化 Level 1 到 Level N 递进展开{profession}的职业人生。至少覆盖8个Level，每个 Level 必须贴合{profession}的真实经历：
{level_descriptions}
**硬性要求：生成的 segments 必须覆盖 Level 1 到 Level 8 全部8个等级。不可跳过任何Level。**

【人称视角：{person}】
全程使用"你"，保持冷峻克制的旁观视角。不煽情、不说教。让事实和细节自己说话。

【文案技巧（必须使用）】
{techniques_desc}

【情绪曲线】
{emotion_curve_desc}

【句法规则】
1. 每句不超过{max_len}字，平均{script_cfg.get('sentenceAvgTarget', 12)}字，口语化短句为主
2. 每个 Level 必须有具体数字（金额、时长、里程、人数等）——必须是{profession}行业真实可考的数据
3. 必须有至少5个只有{profession}从业者才知道的反常识细节
4. 结尾：循环轮回式留白，可以是问句或半句话
5. 结构：{structure}
6. 控制在{seg_range[0]}-{seg_range[1]}句话（含所有短句）
7. 目标视频时长约{target_duration}秒（按每句约2秒估算）

【情绪基调】
{mood or '冷峻克制的旁观视角，逐步递进到麻木绝望'}

【最重要规则】
这个{profession}的生存图景绝不千篇一律。你必须：
- 深入挖掘{profession}特有的工作环境、人物关系、身体代价、情感代价
- 用{profession}的标志性场景/工具/话语体系来写——不是泛泛的"累"或"辛苦"
- 数字必须真实可考，写出{profession}行业的真实数据
{type_examples}
- 反常识细节不是"工作很累"，而是{profession}从业者自己才知道的那些瞬间"""

    if style_context:
        system_prompt += '\n' + style_context

    system_prompt += """

输出格式（严格JSON）：
{{
  "segments": [
    {{ "text": "文案内容", "emotion": "情绪标签", "durationSec": 秒数, "level": "对应Level编号(1-8)" }}
  ]
}}

情绪标签可选：好奇/震惊、代入、心酸、压抑、共鸣、揭秘、冲击、思考、温暖、留白"""

    user_prompt = f"""请为「{profession}」创作人生副本视频文案脚本。

这是{prof_context}职业。请从{profession}的真实世界出发：
1. 用你的训练知识，写出{profession}这个职业的真实生存状态——不是泛泛的"压力大""工资低"
2. 每个数字都要真实可考：{_get_profession_data_hint(prof_type, profession)}
3. 至少5个只有{profession}从业者才懂的行业细节和术语
4. 场景、工具、人物关系必须贴合{profession}的实际工作环境
5. {_get_profession_narrative_hint(prof_type)}
""" + (hints_text if hints_text else f'\n（此职业无参考数据，请完全依靠你的训练知识创作」{profession}」的真实细节）') + f"""

请用{narrative_system}级递进，{person}视角，输出完整JSON。"""

    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_prompt},
    ]

    result = None
    for attempt in range(3):
        try:
            if on_log and attempt > 0:
                on_log('warn', 'llm', f'脚本生成重试 {attempt + 1}/3', None)
            raw = await call_deepseek(
                messages,
                temperature=script_cfg.get('temperature', 0.8),
                max_tokens=8192,
                on_log=on_log,
                call_label=f'脚本-{profession}',
                enable_thinking=True,
            )
            json_match = None
            brace_start = raw.find('{')
            brace_end = raw.rfind('}')
            if brace_start != -1 and brace_end != -1:
                json_str = raw[brace_start:brace_end + 1]
                try:
                    result = json.loads(json_str)
                except json.JSONDecodeError:
                    pass
            if result and result.get('segments') and len(result['segments']) > 0:
                break
            if on_log and attempt < 2:
                on_log('warn', 'llm', 'JSON解析失败，重试...', {'rawSnippet': raw[:200]})
        except Exception as e:
            if on_log:
                on_log('error', 'llm', f'脚本生成失败(尝试{attempt + 1}/3): {e}', None)
            if attempt == 2:
                raise

    if not result or not result.get('segments'):
        raise Exception('DeepSeek 未能生成有效脚本')

    time_acc = 0.0
    for i, seg in enumerate(result['segments']):
        start = round(time_acc, 1)
        dur = seg.get('durationSec', 3.5)
        time_acc += dur
        seg['index'] = i + 1
        seg['startTime'] = start
        seg['endTime'] = round(time_acc, 1)
        seg['emotion'] = seg.get('emotion', '中性')
        seg['emotionScore'] = get_emotion_score(seg['emotion'])
        seg['rhythm'] = '快' if len(seg['text']) <= 10 else ('中' if len(seg['text']) <= 18 else '慢')
        seg['charCount'] = len(seg['text'])

    _log.success(f'[脚本生成] 职业={profession} 完成: {len(result["segments"])}段 总{round(time_acc, 1)}s')

    # ── 校验至少8个Level ──
    levels_found = sorted(set(
        s.get('level', '') for s in result['segments']
        if s.get('level')
    ))
    expected = list(range(1, 9))
    def _parse_level(v):
        if isinstance(v, int):
            return v
        s = str(v)
        try:
            return int(s.replace('Level ', '').replace('level ', ''))
        except ValueError:
            return -1
    missing = [lv for lv in expected if lv not in [_parse_level(l) for l in levels_found]]
    if missing:
        _log.warn(f'[脚本生成] Level不完整: 找到{levels_found}，缺失Level {missing}')

    return {
        'profession': profession,
        'totalDuration': round(time_acc, 1),
        'segments': result['segments'],
        'usedLLM': True,
        'model': DEEPSEEK_MODEL,
    }


async def generate_image_prompt_with_llm(segment, profession, visual_style, on_log=None, index=None,
                                        style_profile=None):
    prompt_cfg = (style_profile or {}).get('prompt', {})
    keywords = prompt_cfg.get('keywords', ['日系动画', '电影级光影', '卡通渲染', '特写'])
    style_desc = prompt_cfg.get('styleDesc',
        '日系动画电影风格，吉卜力/新海诚质感，细腻手绘笔触，电影级光影，高饱和度色彩，画面有呼吸感')
    composition_rules = prompt_cfg.get('compositionRules', [])
    color_palette = prompt_cfg.get('colorPalette', '高饱和度日系动画色调，电影级光影渲染')

    level = segment.get('level', '')
    emotion = segment.get('emotion', '')

    # 根据 Level 匹配构图规则
    level_composition_hint = ''
    if composition_rules and level:
        if isinstance(level, int):
            lv = level
        else:
            level_num = str(level).replace('Level ', '').replace('level ', '')
            try:
                lv = int(level_num)
            except ValueError:
                lv = index or 1
        # 约每8条规则对应一个level
        rule_idx = min(lv - 1, len(composition_rules) - 1)
        level_composition_hint = f"\n构图建议：{composition_rules[rule_idx]}"

    system_prompt = f"""你是AI绘画提示词专家。根据文案生成Midjourney/即梦可用的中文提示词。

【硬性规则】
1. 提示词必须紧密贴合文案中的具体场景、人物动作和关键物品，不能偏离文案内容
2. 从文案中提取具体的视觉元素：什么人、在做什么、在哪里、什么物品
3. 竖屏9:16构图
4. 不要出现文字内容
5. 60-120字
6. 必须包含以下风格关键词之一：{', '.join(keywords[:5])}
7. 色调：{color_palette}

【最重要：人物形象参考】
所有包含人物的画面，必须以参考图角色形象为原型：
- 代驾司机形象（穿反光背心、戴工牌），以参考图中的卡通角色风格绘制
- 保持参考图的画风一致：日系动画风格，细腻笔触，电影级光影
- 人物面部特征严格按参考图角色设计，不改变五官和发型
- 注意：画面只描述场景和动作，不包含文字/字幕

【输出格式】
输出纯提示词文本，不要任何解释、不要"首先"、"理解任务"开头、不要推理过程。"""

    user_prompt = f"""职业：{profession}
风格：{style_desc}
文案：{segment['text']}
情绪：{emotion}
叙事阶段：{level}{level_composition_hint}

请生成一个文生图提示词（60-120字，只输出提示词本身）。"""

    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_prompt},
    ]

    prompt = await call_deepseek(
        messages,
        temperature=prompt_cfg.get('temperature', 0.9),
        max_tokens=prompt_cfg.get('maxTokens', 300),
        on_log=on_log,
        call_label=f'提示词#{index or "?"}',
        enable_thinking=False,
    )
    return _clean_image_prompt(prompt)


def _clean_image_prompt(raw: str) -> str:
    """清洗 LLM 输出的提示词 —— 移除系统指令泄露和推理文本"""
    raw = raw.strip()
    
    # 检测并裁剪"首先"、"理解任务"等系统指令泄露
    leak_prefixes = [
        '首先，理解任务',
        '首先，理解用户需求',
        '我们被要求',
        '我们被要求生成',
    ]
    for prefix in leak_prefixes:
        if raw.startswith(prefix):
            # 找到第一个"提示词："或"："后的内容
            for delim in ['提示词：', '提示词:', 'prompt:', 'Prompt:', '：']:
                idx = raw.find(delim)
                if idx > 0:
                    raw = raw[idx + len(delim):].strip()
                    break
            break
    
    # 移除开头剩余的引号标记
    raw = raw.lstrip('"\'').rstrip('"\'').strip()
    
    return raw


async def select_image_segments_with_llm(segments, profession, target_count, style_profile=None, on_log=None):
    """让 LLM 自主分析文案，将所有文案段分配到画面组，并计算每组 TTS 参数。

    每个画面组 = 一组连续的文案段 → 一张图片 → 一段语音（有独立情绪/语速/语调）

    返回:
      image_groups: [
        {
          'segmentIndices': [0, 1, 2, ...],   # 该画面覆盖的 segment 序号
          'combinedText': '拼接后的文本',
          'charCount': 123,
          'dominantEmotion': '压抑',
          'ttsSettings': { 'speed': 1.05, 'volume': 55, 'tone': '低沉压抑' },
          'sceneDesc': '特写手部方向盘',
        },
        ...
      ]
      selection_result: LLM 原始返回的 JSON
    """
    segment_list = []
    for i, seg in enumerate(segments):
        level = seg.get('level', '')
        emotion = seg.get('emotion', '')
        text = seg.get('text', '')
        segment_list.append(f"[#{i+1} Lv.{level} 情绪:{emotion}] {text}")

    full_text = '\n'.join(segment_list)
    total_seg = len(segments)

    if target_count <= 0:
        total_duration = sum(seg.get('durationSec', 2) for seg in segments)
        # 对标线：example.mp4 269帧/538秒 ≈ 每2秒一张
        target_count = max(30, int(total_duration / 2.0))

    # 从 style profile 读取基准速度（对标 example.mp4 约5.9字/秒）
    tts_cfg = (style_profile or {}).get('tts', {})
    base_speed = tts_cfg.get('speed', 0.75)
    base_volume = tts_cfg.get('volume', 50)
    base_voice = tts_cfg.get('voice', 'zh_female_vv_uranus_bigtts')

    # 情绪→TTS参数映射表（speed相对于base_speed偏移，而非绝对值）
    emotion_tts_map = {
        '好奇':   {'speed': round(base_speed + 0.25, 2), 'tone': '明亮好奇', 'volume': base_volume + 2},
        '震惊':   {'speed': round(base_speed + 0.20, 2), 'tone': '冲击感强', 'volume': base_volume + 8},
        '冲击':   {'speed': round(base_speed + 0.20, 2), 'tone': '冲击感强', 'volume': base_volume + 8},
        '兴奋':   {'speed': round(base_speed + 0.20, 2), 'tone': '充满希望', 'volume': base_volume + 5},
        '期待':   {'speed': round(base_speed + 0.15, 2), 'tone': '充满希望', 'volume': base_volume + 5},
        '紧张':   {'speed': round(base_speed + 0.25, 2), 'tone': '压迫紧张', 'volume': base_volume},
        '压抑':   {'speed': round(base_speed + 0.05, 2), 'tone': '低沉压抑', 'volume': base_volume - 2},
        '心酸':   {'speed': round(base_speed, 2), 'tone': '苦涩心酸', 'volume': base_volume - 5},
        '苦涩':   {'speed': round(base_speed, 2), 'tone': '苦涩心酸', 'volume': base_volume - 5},
        '愤怒':   {'speed': round(base_speed + 0.25, 2), 'tone': '愤怒激动', 'volume': base_volume + 10},
        '无助':   {'speed': round(base_speed + 0.05, 2), 'tone': '无助绝望', 'volume': base_volume - 5},
        '恐惧':   {'speed': round(base_speed + 0.15, 2), 'tone': '恐惧战栗', 'volume': base_volume},
        '绝望':   {'speed': round(base_speed - 0.05, 2), 'tone': '彻底绝望', 'volume': base_volume - 8},
        '认命':   {'speed': round(base_speed, 2), 'tone': '麻木认命', 'volume': base_volume - 5},
        '麻木':   {'speed': round(base_speed + 0.02, 2), 'tone': '冷漠麻木', 'volume': base_volume - 6},
        '超然':   {'speed': round(base_speed + 0.05, 2), 'tone': '冷静旁观', 'volume': base_volume - 2},
        '思考':   {'speed': round(base_speed + 0.05, 2), 'tone': '深沉思考', 'volume': base_volume - 2},
        '温暖':   {'speed': round(base_speed + 0.10, 2), 'tone': '温暖柔和', 'volume': base_volume},
        '唏嘘':   {'speed': round(base_speed, 2), 'tone': '唏嘘感慨', 'volume': base_volume - 5},
        '留白':   {'speed': round(base_speed - 0.05, 2), 'tone': '留白停顿', 'volume': base_volume - 8},
        '中性':   {'speed': round(base_speed + 0.10, 2), 'tone': '平稳叙述', 'volume': base_volume},
        '代入':   {'speed': round(base_speed + 0.15, 2), 'tone': '平稳叙述', 'volume': base_volume + 2},
        '共鸣':   {'speed': round(base_speed + 0.10, 2), 'tone': '深沉共鸣', 'volume': base_volume},
        '揭秘':   {'speed': round(base_speed + 0.20, 2), 'tone': '揭秘揭晓', 'volume': base_volume + 5},
    }

    system_prompt = f"""你是短视频制片的配音导演 + 视觉分镜。你的任务是把完整文案精确分配到每组"画面+配音"单元。

你需要同时计算：
1. **画面分配**：哪些文案段属于同一个画面（场景/情绪相同的归为一组）
2. **配音参数**：每组的语速、语调、音量，保证配音情绪和文案一致
3. **时长估算**：按语速估算每组的配音时长

情绪→TTS参数映射（参考）：
{json.dumps(emotion_tts_map, ensure_ascii=False, indent=2)}

输出格式（严格JSON）：
{{
  "reasoning": "你的分镜+配音逻辑（60字内）",
  "imageGroups": [
    {{
      "segmentIndices": [1, 2, 3],          // 该画面包含的段落序号（从1开始，连续范围）
      "dominantEmotion": "该组主导情绪",
      "ttsSettings": {{
        "speed": 1.05,                       // 语速 (0.5-2.0)
        "volume": 50,                        // 音量 (0-100)
        "tone": "冷峻压迫",                  // 语调描述（15字以内）
        "instruction": "用急促压迫的语气朗读，数字处加重停顿"  // CosyVoice指令（可选，100字内）
      }},
      "sceneDesc": "该画面的视觉描述（20字以内）"
    }}
  ]
}}

关键规则：
1. 文案共{total_seg}段，每个 segment 必须出现在恰好一个 imageGroup 中
2. 每组 segmentIndices 是连续范围（如 [1,2,3] 或 [4,4]），不能有跳跃
3. segmentIndices 按顺序排列，所有组的范围加起来覆盖 1..{total_seg}
4. 每组画面约2-3秒配音时长（按语速 5-8字/秒估算，每组合10-15字），据此决定每组包含的段数
5. 场景切换、情绪突变时必须新建一组
6. 目标约 {target_count} 个画面组（对标 example.mp4 每2秒一张的节奏）"""

    user_prompt = f"""职业：{profession}
总段数：{total_seg} 段（编号 1..{total_seg}）
目标画面组数：约 {target_count} 组

完整文案：
{full_text}

请将所有文案段分配到画面组，并为每组指定配音参数。确保：
- segmentIndices 连续覆盖所有段
- 各组按段落顺序排列
- 情绪选择与文案内容匹配"""

    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_prompt},
    ]

    try:
        raw = await call_deepseek(
            messages,
            temperature=0.4,
            max_tokens=8192,
            on_log=on_log,
            call_label='分镜+配音',
            enable_thinking=True,
        )

        brace_start = raw.find('{')
        brace_end = raw.rfind('}')
        if brace_start == -1 or brace_end == -1:
            raise ValueError('LLM 未返回有效 JSON')

        json_str = raw[brace_start:brace_end + 1]
        try:
            result = json.loads(json_str)
        except json.JSONDecodeError:
            # 尝试修复常见 JSON 问题：未闭合的数组/对象、尾部逗号
            _log.warn(f'[分镜] JSON 初次解析失败，尝试修复...')
            json_str = json_str.strip()
            # 找到最后一个完整的 imageGroup
            last_complete = json_str.rfind('}')
            if last_complete > 0:
                # 截断到最后一个完整的 group
                truncated = json_str[:last_complete + 1]
                # 补全 JSON 结构
                if not truncated.endswith('}]}'):
                    # 如果最后一个完整的是 }, 需要补 ]}
                    truncated = truncated.rstrip()
                    if truncated.endswith('}'):
                        truncated += ']}'
                try:
                    result = json.loads(truncated)
                    _log.warn(f'[分镜] JSON 修复成功（截断模式）')
                except json.JSONDecodeError as e2:
                    # 最后尝试去掉尾部逗号
                    fixed = re.sub(r',\s*}', '}', json_str)
                    fixed = re.sub(r',\s*]', ']', fixed)
                    try:
                        result = json.loads(fixed)
                        _log.warn(f'[分镜] JSON 修复成功（去逗号模式）')
                    except json.JSONDecodeError:
                        raise e2
            else:
                raise

        # ── 构建 image_groups ──
        image_groups = []
        coverage = set()
        for group in result.get('imageGroups', []):
            indices = group.get('segmentIndices', [])
            if not indices:
                continue

            # 收集该组的所有 segment 文本
            group_text = ''
            valid_indices = []
            for idx in indices:
                seg_idx = idx - 1  # 1-based → 0-based
                if 0 <= seg_idx < len(segments):
                    coverage.add(idx)
                    group_text += segments[seg_idx].get('text', '')
                    valid_indices.append(idx)

            if not group_text:
                continue

            # 主导情绪
            emotions = [segments[i-1].get('emotion', '中性') for i in valid_indices if 0 <= i-1 < len(segments)]
            dominant = max(set(emotions), key=emotions.count) if emotions else '中性'

            # TTS 参数：优先用 LLM 指定的，否则从映射表取
            tts_cfg = group.get('ttsSettings', {})
            defaults = emotion_tts_map.get(dominant, emotion_tts_map['中性'])
            speed = tts_cfg.get('speed', defaults['speed'])
            volume = tts_cfg.get('volume', defaults['volume'])
            tone = tts_cfg.get('tone', defaults['tone'])
            instruction = tts_cfg.get('instruction', '')

            image_groups.append({
                'segmentIndices': valid_indices,
                'combinedText': group_text,
                'charCount': len(group_text),
                'dominantEmotion': dominant,
                'ttsSettings': {
                    'voice': base_voice,
                    'speed': speed,
                    'volume': volume,
                    'tone': tone,
                    'instruction': instruction,
                },
                'sceneDesc': group.get('sceneDesc', ''),
            })

        # ── 覆盖率校验 ──
        all_indices = set(range(1, total_seg + 1))
        missing = all_indices - coverage
        if missing:
            _log.warn(f'[分镜] LLM 遗漏 {len(missing)} 个段落，自动补充: {sorted(missing)[:10]}...')
            # 如果遗漏太多（>50%），说明LLM分镜严重截断，直接用规则分镜重建所有组
            if len(missing) > total_seg * 0.5:
                _log.warn(f'[分镜] LLM分镜覆盖率过低 ({len(coverage)}/{total_seg})，回退到规则分镜')
                from .one_click_pipeline import _build_image_groups_basic
                # 需要target_count: 约每2秒一张 = total_duration / 2
                total_dur = sum(seg.get('durationSec', 2) for seg in segments)
                target = max(8, int(total_dur / 6.0))
                return _build_image_groups_basic(segments, target, style_profile), {'fallback': 'rule'}
            
            # 把遗漏的段均匀分配到新组
            missing_sorted = sorted(missing)
            # 每10-15段一组，约20-30秒配音
            per_group = max(3, len(missing_sorted) // max(2, len(missing_sorted) // 5) + 1)
            if per_group < 3: per_group = 3
            for idx in range(0, len(missing_sorted), per_group):
                chunk = missing_sorted[idx:idx + per_group]
                chunk_text = ''
                emotions = []
                for mi in chunk:
                    seg = segments[mi - 1]
                    chunk_text += seg.get('text', '')
                    emotions.append(seg.get('emotion', '中性'))
                dominant_emo = max(set(emotions), key=emotions.count)
                default_tts = dict(emotion_tts_map.get(dominant_emo, emotion_tts_map['中性']))
                default_tts['voice'] = base_voice
                image_groups.append({
                    'segmentIndices': chunk,
                    'combinedText': chunk_text,
                    'charCount': len(chunk_text),
                    'dominantEmotion': dominant_emo,
                    'ttsSettings': dict(default_tts),
                    'sceneDesc': '',
                })

        return image_groups, result

    except Exception as e:
        _log.warn(f'[分镜] LLM 分镜失败 ({e})，回退到规则分镜')
        return None, None


__all__ = [
    'call_deepseek',
    'generate_script_with_llm',
    'generate_image_prompt_with_llm',
    'select_image_segments_with_llm',
    'get_emotion_score',
]
