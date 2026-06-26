import re
import copy
import random
from datetime import datetime, timezone


PROFESSION_DATABASE = {
    '外卖骑手': {
        'work_hours': '早6点-凌晨2点，高峰期强制在线15小时+',
        'income': '二线城市5000-9000，一线城市8000-15000（含补贴）',
        'pain_points': [
            '恶劣天气必须出勤，摔倒了先看餐有没有洒',
            '高峰期电梯等不起，爬20层楼送一单',
            '小区不让进、顾客不接电话，超时罚单从工资扣',
        ],
        'warm_moment': '暴雨天顾客塞了20元红包，备注写着"不着急，注意安全"',
        'secrets': [
            '骑手的电动车后座藏着折叠小板凳，累了在路边坐5分钟',
            '很多骑手记住的不是差评顾客，是那个说"慢点也行"的人',
        ],
        'iconic_items': ['头盔（冬天加绒夏天闷汗）', '超大保温箱（能装20份餐）', '手机支架（防水+快充）'],
    },
    '夜班护士': {
        'work_hours': '晚8点-早8点，12小时轮班制',
        'income': '二线城市5000-8000，一线城市8000-12000',
        'pain_points': [
            '凌晨3点最难熬，但不能闭眼',
            '独自面对急诊，医生不在时需独立决策',
            '被醉酒患者打骂，仍需保持专业',
        ],
        'warm_moment': '患者家属凌晨送来一碗热粥，说"姑娘你也歇会儿"',
        'secrets': [
            '护士最怕的不是累，是家属的不理解',
            '她们会记住每位患者的生日，但记不住自己的',
        ],
        'iconic_items': ['护士鞋（一年走坏3双）', '胸表', '小本本（记满患者习惯）'],
    },
    '代驾司机': {
        'work_hours': '晚7点-凌晨3点，周末通宵',
        'income': '全职8000-15000（一线城市），兼职3000-6000',
        'pain_points': [
            '深夜骑折叠车到下一个接单点，冬天手脚冻僵',
            '遇到醉酒的吐在车上，自己默默清理',
            '有时候车坏了，推着折叠车走5公里找维修点',
        ],
        'warm_moment': '女乘客深夜递来一瓶水，说"师傅你开车稳，睡着了也不怕"',
        'secrets': [
            '代驾司机靠耳朵判断客户醉到什么程度，决定说什么话',
            '后备箱常备呕吐袋和湿巾，不是给自己用的',
        ],
        'iconic_items': ['折叠电动车（15公斤，一天折叠20次）', '反光背心', '头盔GoPro'],
    },
    '早餐店老板': {
        'work_hours': '凌晨3点起床，中午11点收摊',
        'income': '月利润8000-18000（看地段）',
        'pain_points': [
            '和面机凌晨3点启动，手被烫了不敢停',
            '煤气涨价、鸡蛋涨价，早餐不敢涨',
            '夏天厨房45度，冬天手指冻裂还要揉面',
        ],
        'warm_moment': '小学生每天来买豆浆，走的时候说"阿姨，你今天真好看"',
        'secrets': [
            '凌晨3点醒不是闹钟叫的，是生物钟怕亏钱',
            '最好的油条配最好的豆浆，但老板自己舍不得吃',
        ],
        'iconic_items': ['围裙（洗了又洗，颜色发白）', '大铁锅', '刮面板'],
    },
    '工地塔吊司机': {
        'work_hours': '早6点-晚6点，12小时高空作业',
        'income': '8000-12000（一二线城市）',
        'pain_points': [
            '在50米高空一坐就是10小时，腿都是肿的',
            '夏天驾驶舱温度可达50度，冬天风大摇晃',
            '想上厕所？用瓶子和塑料袋解决',
        ],
        'warm_moment': '楼下工人朝他竖大拇指，用对讲机说"吊得真准"',
        'secrets': [
            '塔吊司机能一眼看出哪个工人在偷懒',
            '他们看日出最多，比任何人都多',
        ],
        'iconic_items': ['对讲机', '望远镜', '大号水瓶'],
    },
    '地铁安检员': {
        'work_hours': '早5点半-晚11点半，两班倒',
        'income': '4000-6000（全国平均水平）',
        'pain_points': [
            '每天说"请把包过一下"超过2000次',
            '高峰期被推搡骂"耽误时间"，站着不敢回嘴',
            '站一天腿静脉曲张，但下班还要挤地铁回家',
        ],
        'warm_moment': '小妹妹过安检时说"姐姐辛苦了"，塞了一颗糖',
        'secrets': [
            '安检员看包过机器的速度，能判断里面有没有违禁品',
            '大多数安检员下班后第一件事：不说话，就坐着',
        ],
        'iconic_items': ['安检仪显示屏', '对讲机', '一次性手套'],
    },
    '敬老院护工': {
        'work_hours': '早6点-晚8点（有夜值）',
        'income': '3500-6000（含补贴）',
        'pain_points': [
            '老人半夜翻身掉下床，要冲过去扶，自己腰先断',
            '被阿兹海默老人抓伤咬伤，嘴里还喊你"坏人"',
            '老人离世后，还要假装不知道，笑着照顾下一位',
        ],
        'warm_moment': '失智老人突然清醒，拉着她的手说"你叫什么？我记下来，下辈子报答你"',
        'secrets': [
            '每位护工都有自己偷偷哭的角落',
            '她们给老人剪指甲的时候，会多握一会儿老人的手',
        ],
        'iconic_items': ['防滑鞋', '记事本（每人一份护理记录）', '护腰'],
    },
    '新媒体编辑': {
        'work_hours': '早10点-晚10点（永远在线）',
        'income': '二线6000-10000，一线10000-25000',
        'pain_points': [
            '假期全是追热点日，年夜饭吃到一半被叫去发稿',
            '写10篇爆款才1篇10万+，写1篇出事就上热搜',
            '盯着数据看一整天，涨粉慢过滴水',
        ],
        'warm_moment': '读者留言说"这篇文章让我做出了人生最重要的决定"',
        'secrets': [
            '编辑的手机相册里90%是截图，不是照片',
            '10万+的文章，标题至少改了20个版本',
        ],
        'iconic_items': ['手机（永远在充电）', '公众号后台截图', '表情包文件夹'],
    },
    '渔民': {
        'work_hours': '凌晨4点出海，下午2点返航',
        'income': '5000-15000（看季节和运气）',
        'pain_points': [
            '台风前抢收，浪打过来像3层楼高',
            '出海一趟亏本回来，油钱都不够',
            '常年泡海水，40岁的人60岁的手',
        ],
        'warm_moment': '收网时满网银光跳跃，那一刻觉得老天爷没亏待',
        'secrets': [
            '渔民最怕的不是风浪，是禁渔期',
            '每条船都有信物，祖传的，拴在船头',
        ],
        'iconic_items': ['渔网（补了又补）', '防水服', '罗盘/导航仪'],
    },
    '程序员': {
        'work_hours': '早10点-晚10点（995是常态，上线日通宵）',
        'income': '一线城市15k-50k（按级别），二线8k-25k',
        'pain_points': [
            '线上事故凌晨3点打电话，爬起来救火还不能挂电话',
            '35岁焦虑：简历上写"10年经验"不如写上"28岁"',
            '颈椎腰椎胃病三件套，程序员不是坐办公室，是在慢性服刑',
        ],
        'warm_moment': '开源项目收到第一个star，陌生人在issue里说"这个解决了我半年的问题"',
        'secrets': [
            '程序员显示器旁边的便签条永远写着"git pull前先commit"',
            '键盘上的Ctrl+Z按多了，现实中也想Command+Z人生',
        ],
        'iconic_items': ['机械键盘（咔哒声是最后的尊严）', '降噪耳机', '显示器支架上的止痛药'],
    },
    '网约车司机': {
        'work_hours': '早6点-晚11点，一天跑14小时是常态',
        'income': '一线12000-20000（流水），扣除租车约8000-14000',
        'pain_points': [
            '乘客取消订单，空跑5公里过去接了个寂寞',
            '憋尿是所有职业司机的共同宿命',
            '堵在晚高峰的十字路口，油耗跳动比心跳还快',
        ],
        'warm_moment': '深夜送完最后一位乘客，他在车里睡着，到站后轻轻说"到了"',
        'secrets': [
            '每个司机都知道哪条巷子的厕所免费',
            '司机对城市的理解比导航更深：知道每条路的脾气',
        ],
        'iconic_items': ['手机支架（核心谋生工具）', '车载充电线（缠成麻花）', '腰靠'],
    },
    '教师': {
        'work_hours': '早7点-晚9点（含备课批改家长沟通）',
        'income': '二线4000-7000，一线7000-12000（公立）',
        'pain_points': [
            '嗓子是消耗品：粉笔灰+每天说8小时=慢性咽炎标配',
            '被家长打电话骂"你们老师怎么教的"，学生第二天当你面玩手机',
            '职称评审：论文+公开课+班主任评分，每一样都是心理战',
        ],
        'warm_moment': '毕业20年的学生发来照片，说"老师，这句话你教我的，我现在教给我儿子"',
        'secrets': [
            '每个老师办公桌右抽屉最后一格都有一份辞职信草稿',
            '老师能一眼从50人的班级里看出哪个孩子在家庭有问题',
        ],
        'iconic_items': ['保温杯（比所有人都先知道枸杞的功效）', '扩音器', '红笔（用废的攒了一抽屉）'],
    },
    '快递员': {
        'work_hours': '早7点-晚8点，双十一连续30天无休',
        'income': '一线8000-15000，按件计费，旺季翻倍',
        'pain_points': [
            '一天爬楼梯相当于登3座摩天大楼',
            '客户投诉"快递没送到"，其实是他自己没接电话',
            '夏天快件抱在怀里像抱了个火炉，冬天手指冻僵还要签pad',
        ],
        'warm_moment': '老奶奶收了快递，非要塞两个橘子到他包里',
        'secrets': [
            '快递员能凭快递单号前4位判断这是什么渠道的件',
            '他们知道小区里每只狗的名字，但每只狗不一定认识他们',
        ],
        'iconic_items': ['电动三轮车', '扫码枪', '防雨布'],
    },
    '流水线工人': {
        'work_hours': '早8点-晚8点，两班倒，月休2天',
        'income': '4000-7000（含加班费）',
        'pain_points': [
            '同一个动作重复8000次/天，手指弯了再也没直回来',
            '流水线停了就是事故，不是设备停，是人得跑起来',
            '车间噪音120分贝，下班后耳朵里还嗡嗡响2小时',
        ],
        'warm_moment': '过年回家，儿子摸着他的手说"爸爸手上好多山"——那是老茧',
        'secrets': [
            '流水线工人能凭手感知道今天的零件公差比昨天大0.02毫米',
            '每个人都在脑子里给自己放歌，这是他们唯一的娱乐',
        ],
        'iconic_items': ['工牌', '劳保手套', '防噪耳塞'],
    },
    '房产中介': {
        'work_hours': '早9点-晚10点，全年无休（客户周末才有空）',
        'income': '底薪2000-3000 + 提成，好的月份2-5万，差的月份吃底薪',
        'pain_points': [
            '带看30组客户，成交0单，鞋底磨穿不算工作量',
            '客户说"中介都是骗子"，然后问"最低多少钱"',
            '别人觉得你靠嘴吃饭，其实是靠腿、靠脸皮、靠心理承受力',
        ],
        'warm_moment': '帮年轻人买到第一套房，签合同的时候客户和父母抱在一起哭',
        'secrets': [
            '房产中介看房的时候不是在介绍房子，是在读人',
            '每个中介的手机里都存着2000个"可能不会再联系"的号码',
        ],
        'iconic_items': ['电动车（跑了10万公里）', '房屋钥匙串', '笔（永远在丢）'],
    },
    '消防员': {
        'work_hours': '24小时备勤制，上二休一或上四休二',
        'income': '5000-8000（含补贴，因城市而异）',
        'pain_points': [
            '警铃响起的第1秒，心跳从60跳到120',
            '冲进火场不是不怕，是背后有人要救',
            '眼睁睁看着人从手里滑下去，那种感觉能记一辈子',
        ],
        'warm_moment': '救出小女孩后，她用烧焦的手给他敬了个不太标准的礼',
        'secrets': [
            '消防员的被子永远是豆腐块，因为那是他们唯一还能掌控的东西',
            '他们出警的时候从不回头看，因为一看就会想起自己也有家人',
        ],
        'iconic_items': ['消防头盔', '空呼面罩', '安全绳'],
    },
    '客服': {
        'work_hours': '早8点-晚10点，轮班，节假日最忙',
        'income': '4000-7000（一线偏高）',
        'pain_points': [
            '每天听200通电话的辱骂，话筒挂断后还得说"感谢来电"',
            '按脚本回复被投诉"机器人"，不按脚本被投诉"不专业"',
            '耳机戴8小时，耳朵发炎流水，摘下来还是"您好"的回音',
        ],
        'warm_moment': '解决了一个老人的问题，他在电话里说"姑娘，你真厉害"',
        'secrets': [
            '客服能凭客户第一句话的语气判断这通电话会持续几分钟',
            '她们的键盘膜换得最勤——因为眼泪掉的比汗多',
        ],
        'iconic_items': ['耳机+话筒', '话术脚本', '情绪宣泄本'],
    },
    '环卫工人': {
        'work_hours': '凌晨4点-中午12点（+晚班）',
        'income': '2200-4000（全国均值）',
        'pain_points': [
            '凌晨3点起床，全城都在睡，只有扫帚在沙沙响',
            '刚扫干净又被丢垃圾，一天同一个地方能扫7遍',
            '夏天垃圾车味道洗不掉，坐公交有人挪座位',
        ],
        'warm_moment': '小学生跑过来把空瓶子递到她手里，说"奶奶，给"',
        'secrets': [
            '环卫工人对自己清扫的路段的每一块凹陷都了如指掌',
            '他们从来不在自己扫的街上买早餐，怕别人嫌脏',
        ],
        'iconic_items': ['扫帚（磨掉了一半长度）', '反光背心', '超大号水杯'],
    },
    '销售': {
        'work_hours': '早8点-晚11点（客户应酬是常态）',
        'income': '底薪3000-5000 + 提成，好的月份5万+，差的月份吃底薪',
        'pain_points': [
            '被挂电话100次是热身，第101次才算开始工作',
            '为了签单喝到胃出血，第二天一早还要微笑着回公司开会',
            '朋友觉得你"只有利用价值"，家人觉得你"吃了太多外面的饭"',
        ],
        'warm_moment': '老客户说"我不信你们公司，但我信你这个人"',
        'secrets': [
            '好的销售脑子里有一本"客户情绪辞典"，比任何CRM都管用',
            '他们笑到脸僵，但一个人开车回家的时候从来不笑',
        ],
        'iconic_items': ['名片夹', '签单笔', '胃药'],
    },
    '服装厂女工': {
         'work_hours': '早8点-晚10点，赶货期通宵',
         'income': '4000-7000（计件，手速决定收入）',
         'pain_points': [
             '一天踩缝纫机10小时，脚麻了还在踩，因为儿子下学期的学费还在布料上',
             '裁缝的腰不是腰，是折过的尺子',
             '外贸单取消，全车间人坐在机器上发呆，老板说"先回去，等通知"',
         ],
         'warm_moment': '第一次在商场看到自己做的衣服挂在那儿，偷偷拍了个照发给女儿',
         'secrets': [
             '服装厂女工能摸一块布就知道它的成本，但从不给自己买',
             '她们缝过的每一件衣服都是给女儿做的——因为女儿是她们没穿上的那件',
         ],
         'iconic_items': ['剪刀（用了十年，磨到只剩一半）', '顶针', '绣了名字的围裙'],
     },
 }


def search_profession_data(profession: str) -> dict:
    key = profession
    data = PROFESSION_DATABASE.get(key)

    if not data:
        matching_key = None
        for k in PROFESSION_DATABASE:
            if profession in k or k in profession:
                matching_key = k
                break
        if matching_key:
            data = PROFESSION_DATABASE[matching_key]

    if not data:
        data = generate_generic_profession_data(profession)

    return {
        'profession': key,
        'data': data,
        'source': data.get('_source', '人生副本视频工厂数据库'),
        'hotHooks': identify_hot_hooks(data),
        'climaxMoments': identify_climax_moments(data),
    }


def generate_generic_profession_data(profession: str) -> dict:
    return {
        'work_hours': f'根据行业规律，{profession}通常工作时间为8-12小时',
        'income': f'全国{profession}平均收入约5000-10000元，一线城市偏高',
        'pain_points': [
            f'行业竞争压力大，{profession}面临持续学习挑战',
            f'客户/服务对象的不理解是最大心理负担',
            f'长期从事{profession}带来的职业健康问题',
        ],
        'warm_moment': f'被认可时的一句"辛苦了"，让{profession}从业者觉得一切都值得',
        'secrets': [
            f'{profession}背后有外行看不到的专业壁垒',
            f'真正懂行的人，看一眼就知道对方是不是同行',
        ],
        'iconic_items': ['工作服', '常用工具', '随身笔记'],
        '_source': '通用数据模板（请提供更具体的职业信息）',
    }


def identify_hot_hooks(data: dict) -> list:
    hooks = []
    if data.get('pain_points') and len(data['pain_points']) > 0:
        hooks.append({'type': '反常识', 'content': data['pain_points'][0], 'hookStrength': 9})
    if data.get('income'):
        hooks.append({'type': '数字冲击', 'content': f'真实收入：{data["income"]}', 'hookStrength': 8})
    if data.get('secrets') and len(data['secrets']) > 0:
        hooks.append({'type': '揭秘', 'content': data['secrets'][0], 'hookStrength': 7})
    return hooks


def identify_climax_moments(data: dict) -> list:
    climaxes = []
    if data.get('warm_moment'):
        climaxes.append({'type': '温暖转折', 'content': data['warm_moment'], 'emotionScore': 9})
    if data.get('pain_points') and len(data['pain_points']) >= 2:
        climaxes.append({'type': '情绪堆积', 'content': data['pain_points'][1], 'emotionScore': 7})
    return climaxes


def fill_template(template: dict, profession_data: dict) -> dict:
    filled = copy.deepcopy(template)

    profession = profession_data.get('profession', '未知职业')
    data = profession_data.get('data', profession_data)

    filled['template_name'] = f'{profession}-人生副本模板'
    filled['profession'] = profession

    if filled.get('structure') and data:
        hook_pattern = filled['structure'].get('hook', {}).get('pattern', '')
        filled['structure']['hook']['pattern'] = hook_pattern.replace(
            'XX', profession
        ).replace(
            '凌晨', '凌晨' if '凌晨' in data.get('work_hours', '') else '早上'
        )

    filled['profession_data'] = data
    filled['filled_at'] = datetime.now(timezone.utc).isoformat()

    return filled


def generate_script(profession_data: dict, visual_style: str = 'documentary') -> dict:
    data = profession_data.get('data', profession_data)
    profession = profession_data.get('profession', '未知职业')
    pains = data.get('pain_points', [])
    secrets = data.get('secrets', [])
    warm_moment = data.get('warm_moment', '')
    items = data.get('iconic_items', [])
    work_hours = data.get('work_hours', '')
    income = data.get('income', '')

    style_map = {
        'documentary': {'suffix': '纪实摄影风格', 'ar': '9:16'},
        'cinematic': {'suffix': '电影感画面', 'ar': '9:16'},
        'illustration': {'suffix': '温暖插画风格', 'ar': '9:16'},
    }
    style = style_map.get(visual_style, style_map['documentary'])

    hook_text = f'你看到的{profession}，其实正在{pains[0][:10] if pains else "和时间赛跑"}。'

    body1_hour_match = re.search(r'\d+点', work_hours)
    body1_hour = body1_hour_match.group(0) if body1_hour_match else '5点'
    body1_prefix = '凌晨' if '凌晨' in work_hours else '早上'
    body1_text = f'{body1_prefix}{body1_hour}，{secrets[0][:12] if secrets else "他们的故事开始了"}。'

    body2_text = f'{items[0] if items else "工作服"}{"，" + secrets[1][:10] if len(secrets) > 1 and secrets[1] else ""}。'

    climax_text = warm_moment[:25] if warm_moment else '那一刻，他转过身，眼泪掉了下来。'

    ending_person = '爸爸' if random.random() > 0.5 else '妈妈'
    ending_text = f'他不是{profession}，他只是某个人的{ending_person}。你上次对{profession}说过谢谢吗？'

    income_match = re.search(r'\d+-\d+', income)
    income_range = income_match.group(0) if income_match else '不为人知'

    segments = [
        {
            'startTime': 0, 'endTime': 3,
            'text': hook_text,
            'emotion': '好奇/震惊', 'emotionScore': 8,
            'rhythm': '快节奏', 'charCount': len(hook_text),
            'visual': f'{profession}工作场景，{items[0] if items else "人物"}特写，动态模糊，{style["suffix"]}，高对比度',
        },
        {
            'startTime': 3, 'endTime': 7,
            'text': body1_text,
            'emotion': '代入', 'emotionScore': 6,
            'rhythm': '中速', 'charCount': len(body1_text),
            'visual': f'清晨城市空镜，{profession}背影入画，全景，冷色调，{style["suffix"]}',
        },
        {
            'startTime': 7, 'endTime': 11,
            'text': body2_text,
            'emotion': '心酸', 'emotionScore': 5,
            'rhythm': '中速', 'charCount': len(body2_text),
            'visual': f'{items[0] if items else "动作"}特写，{style["suffix"]}，浅景深，{pains[0][:8] if pains else ""}',
        },
        {
            'startTime': 11, 'endTime': 15,
            'text': pains[1][:18] if len(pains) > 1 else '日复一日，他们从不抱怨。',
            'emotion': '压抑', 'emotionScore': 4,
            'rhythm': '慢速', 'charCount': len(pains[1][:18]) if len(pains) > 1 else 12,
            'visual': f'{profession}工作中景，{style["suffix"]}，{"暗调" if "凌晨" in work_hours else "暖调"}',
        },
        {
            'startTime': 15, 'endTime': 19,
            'text': pains[2][:18] if len(pains) > 2 else '每一次坚持，都是为了更好的明天。',
            'emotion': '共鸣', 'emotionScore': 5,
            'rhythm': '中速', 'charCount': len(pains[2][:18]) if len(pains) > 2 else 14,
            'visual': f'细节特写，{style["suffix"]}，{profession}标志性场景',
        },
        {
            'startTime': 19, 'endTime': 23,
            'text': secrets[0][:18] if secrets else '外人永远不知道的秘密。',
            'emotion': '揭秘', 'emotionScore': 7,
            'rhythm': '快节奏', 'charCount': len(secrets[0][:18]) if secrets else 10,
            'visual': f'{profession}环境全景，{style["suffix"]}，广角',
        },
        {
            'startTime': 23, 'endTime': 27,
            'text': f'月薪{income_range}{"，含补贴" if "补贴" in income else ""}。',
            'emotion': '冲击', 'emotionScore': 8,
            'rhythm': '快节奏', 'charCount': 18,
            'visual': f'{items[1] if len(items) > 1 else "收入"}局部特写，{style["suffix"]}，数据可视化风格',
        },
        {
            'startTime': 27, 'endTime': 30,
            'text': secrets[1][:18] if len(secrets) > 1 and secrets[1] else '他们眼里的世界，和你不一样。',
            'emotion': '思考', 'emotionScore': 6,
            'rhythm': '中速', 'charCount': len(secrets[1][:18]) if len(secrets) > 1 and secrets[1] else 14,
            'visual': f'{profession}背影，{style["suffix"]}，逆光，留白构图',
        },
        {
            'startTime': 30, 'endTime': 34,
            'text': climax_text,
            'emotion': '温暖', 'emotionScore': 9,
            'rhythm': '慢速', 'charCount': len(climax_text),
            'visual': f'{profession}温暖瞬间，{style["suffix"]}，暖光，浅景深，微表情特写',
        },
        {
            'startTime': 34, 'endTime': 38,
            'text': ending_text[:18],
            'emotion': '留白', 'emotionScore': 8,
            'rhythm': '慢速', 'charCount': min(len(ending_text), 18),
            'visual': f'{profession}走向远方/空镜，{style["suffix"]}，黄金时刻光线',
        },
        {
            'startTime': 38, 'endTime': 40,
            'text': ending_text[18:],
            'emotion': '思考', 'emotionScore': 8,
            'rhythm': '慢速', 'charCount': max(len(ending_text) - 18, 0),
            'visual': f'黑底白字，{profession}，人生副本系列，{style["suffix"]}',
        },
    ]

    return {
        'profession': profession,
        'totalDuration': 40,
        'visualStyle': visual_style or 'documentary',
        'segments': segments,
        'summary': {
            'totalSegments': len(segments),
            'hookStrength': 8,
            'climaxPosition': '30-34秒',
            'endingType': '问句留白',
        },
    }
