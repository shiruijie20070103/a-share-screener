# -*- coding: utf-8 -*-
"""
A股主板选股器 · 全市场数据抓取与多因子选股引擎
涵盖：
1. 严格锁定 00 / 60 开头主板股票，自动剔除 ST/*ST/退市/停牌/上市不满60天次新股
2. 东方财富数据中心：最新龙虎榜标识（有龙虎榜）、最新财报 ROE / 净利同比 / 所属行业分类
3. 腾讯前复权日K线（250交易日）与实时收盘快照：均线、RPS强弱、量比、换手率、市值、PE、股息率
4. 四大白话横盘形态量化识别：下跌后横盘企稳、上涨后横盘蓄势、低位长期横盘、横盘突然放量 / 缩量洗盘
5. 热门行业板块（资金流向 + 1日/5日涨幅 + 00/60主板领涨股）与精选高流动性 ETF
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "docs" / "data"
CACHE_DIR = ROOT_DIR / ".cache"

# 越南时区 (UTC+7)
VN_TZ = dt.timezone(dt.timedelta(hours=7))

# 常见行业一句话白话解读，方便一眼看懂公司主营方向
INDUSTRY_DESC_MAP: Dict[str, str] = {
    "电网设备": "特高压输变电、智能电表与电网自动化设备",
    "电力": "水电、火电、核电与绿电运营发电",
    "光伏设备": "太阳能电池组件、硅片、逆变器及光伏制造",
    "风电设备": "风力发电机组、叶片、塔筒与海风装备",
    "电池": "动力锂电池、储能电池及正负极隔膜材料",
    "能源金属": "锂、钴、镍等新能源上游核心矿产",
    "半导体": "芯片设计、晶圆制造、先进封装测试与设备材料",
    "消费电子": "智能手机、AI穿戴硬件、精密组件与代工",
    "光学光电子": "显示面板、LED芯片、光学镜头与光电子器件",
    "元件": "PCB印制电路板、被动元器件与连接器",
    "通信设备": "光模块、算力交换机、5G基站与光通信设备",
    "通信服务": "电信运营商与算力数据中心网络服务",
    "计算机设备": "AI算力服务器、商用电脑与智能硬件终端",
    "软件开发": "基础办公软件、工业软件与行业信息化系统",
    "IT服务": "云计算集成、算力运维与数字化技术服务",
    "互联网服务": "互联网平台、电商数据与在线信息服务",
    "游戏": "网络游戏研发、手游发行与互动娱乐",
    "文化传媒": "影视院线、出版发行、广告营销与数字内容",
    "白色家电": "空调、冰箱、洗衣机等大家电龙头制造与出海",
    "小家电": "厨房小家电、清洁电器与家居生活电器",
    "黑色家电": "智能电视、激光显示与家庭影音终端",
    "厨卫电器": "油烟机、燃气灶与集成厨电设备",
    "照明设备": "LED照明灯具、智能家居照明与车用照明",
    "汽车整车": "乘用车、新能源车及商用货车客车整车制造",
    "乘用车": "新能源及传统家用轿车、SUV整车制造",
    "商用车": "重卡货车、大中型客车与专用运输车辆",
    "汽车零部件": "汽车底盘、智能座舱、车灯与动力系统配件",
    "汽车服务": "汽车经销连锁、后市场维修与出行服务",
    "白酒": "高端及区域品牌白酒酿造与消费",
    "啤酒": "连锁品牌啤酒酿造与大众餐饮消费",
    "非白酒": "黄酒、葡萄酒与预调酒饮品",
    "饮料乳品": "牛奶乳制品、软饮料与功能饮品",
    "食品加工": "速冻食品、肉制品、烘焙及大众餐桌食品",
    "调味发酵品": "酱油醋、复合调味料与食品发酵制品",
    "休闲食品": "零食坚果、卤味连锁与烘焙休闲小吃",
    "农产品加工": "粮油加工、饲料生产与大宗农产品深加工",
    "养殖业": "生猪养殖、肉鸡家禽与水产养殖",
    "种植业与林业": "农作物种子育种、粮食种植与林业资源",
    "煤炭开采": "动力煤、焦煤开采与高分红煤电一体化",
    "石油行业": "油气勘探开采、炼油化工与加油站运营",
    "油气开采": "原油天然气勘探开发与海上油气服务",
    "炼化及贸易": "石油炼化、乙烯芳烃与能源大宗贸易",
    "燃气": "城市管道天然气供应与LNG储运分销",
    "工业金属": "铜、铝、铅、锌等基础有色金属矿产与冶炼",
    "贵金属": "黄金、白银矿山开采与贵金属精炼",
    "小金属": "稀土磁材、钨钼锡锑钛等战略稀有金属",
    "钢铁": "普钢板材、特钢合金与工业用钢材制造",
    "化学制品": "MDI精细化工、氟化工、涂料助剂与新材料",
    "化学原料": "纯碱、氯碱、钛白粉等基础化工原料",
    "农化制品": "化肥、磷肥钾肥、农药原药与农用化学品",
    "化学纤维": "涤纶长丝、氨纶碳纤维与合成纤维材料",
    "塑料": "改性工程塑料、膜材料与高分子制品",
    "橡胶": "汽车轮胎制造与工业橡胶制品",
    "化学制药": "创新药、化学原料药与处方药制剂",
    "中药": "品牌中成药、老字号中药饮片与滋补保健",
    "生物制品": "疫苗、血液制品、单抗与生物创新药",
    "医疗器械": "医用影像设备、体外诊断试剂与高值耗材",
    "医疗服务": "专科连锁医院、体检中心与CXO研发外包",
    "医药商业": "连锁零售药房与医药批发流通配送",
    "银行": "全国性国有大行、股份制及城商行金融服务",
    "国有大型银行": "六大国有商业银行，高股息低估值金融底座",
    "股份制银行": "全国性股份制商业银行与零售财富管理",
    "城商行": "区域核心城市商业银行与本地信贷服务",
    "农商行": "县域及农村商业银行金融服务",
    "证券": "券商经纪、投行承销、资管与两融业务",
    "保险": "寿险、财险与长期险资投资运营",
    "多元金融": "信托、期货、融资租赁与金融控股服务",
    "房地产开发": "住宅商业地产开发与城市更新运营",
    "房地产服务": "物业管理、房产经纪与商业园区运营",
    "基础建设": "高铁桥梁、水利市政与大型建筑央企国企",
    "专业工程": "化工冶金工程、洁净室工程与海外工程承包",
    "房屋建设": "住宅及公共商业建筑施工总承包",
    "水泥": "水泥熟料、商品混凝土与骨料建材",
    "玻璃玻纤": "浮法建筑玻璃、光伏玻璃与玻璃纤维材料",
    "装修建材": "防水涂料、管材板材、瓷砖卫浴等家装建材",
    "工程机械": "挖掘机、起重机、叉车与矿山施工机械出海",
    "通用设备": "工业母机机床、阀门泵业、轴承与制冷设备",
    "专用设备": "矿山冶金设备、纺织印刷设备与环保专用机械",
    "自动化设备": "工业机器人、工控伺服系统与智能制造产线",
    "轨交设备": "高铁动车组、城轨地铁车辆及信号配件",
    "航空装备": "军民用飞机整机、航空发动机与机载系统",
    "航海装备": "大型船舶制造、海工平台与远洋造船龙头",
    "军工电子": "国防雷达通信、红外导引与特种军工芯片",
    "地面兵装": "特种防护车辆与国防地面装备",
    "航天装备": "卫星互联网、火箭推进与航天器制造",
    "航运港口": "集装箱远洋海运、油轮运输与沿海枢纽港口",
    "物流": "快递快运、大宗商品供应链与仓储冷链",
    "铁路公路": "高速公路收费运营与干线货运客运铁路",
    "航空机场": "民航客货运航空公司与国际枢纽机场",
    "商贸零售": "百货超市、跨境电商与专业连锁零售",
    "一般零售": "连锁商超、购物中心与百货零售运营",
    "旅游及酒店": "景区索道运营、连锁酒店与免税文旅出行",
    "造纸": "文化包装用纸、生活用纸与纸浆制造",
    "包装印刷": "金属易拉罐、纸箱彩盒与消费品包装",
    "家居用品": "定制衣柜橱柜、软体沙发床垫与轻工出口",
    "服装家纺": "品牌男装女装、运动服饰代工与家纺用品",
    "纺织制造": "棉纺纱线、印染面料与全球服装供应链制造",
    "环保行业": "固废垃圾发电、污水处理与大气环境治理",
    "环境治理": "水务处理、危废资源化与生态环保运营",
    "环保设备": "大气脱硫除尘、水质监测与节能环保专用设备",
    "专业服务": "检验检测认证、人力资源与企业专业商务服务",
    "专业连锁": "3C数码、母婴眼镜、家居建材等垂直连锁零售",
    "个护用品": "卫生护理用品、日化洗护与个人清洁消费品",
    "互联网电商": "线上品牌电商、跨境电商出口与直播供应链",
    "体育": "体育器材制造、赛事场馆运营与户外运动消费",
    "其他家电": "商用电器、特种制冷与家用电器配套终端",
    "其他电子": "电子分销、特种电子模组与精密电子制造",
    "其他电源设备": "UPS不间断电源、算力服务器电源与充电桩电源",
    "家电零部件": "空调压缩机、电机阀件与智能家电控制器",
    "电机": "工业高效电机、微特电机与机器人伺服驱动电机",
    "电子化学品": "光刻胶、湿电子化学品、电子特气等芯片材料",
    "金属新材料": "高性能磁性材料、钛合金粉末与特种金属材料",
    "非金属材料": "碳纤维复合材料、特种陶瓷、石英与超硬材料",
    "普钢": "热轧冷轧板材、螺纹钢与大型钢铁冶炼制造",
    "特钢": "高温合金、轴承齿轮特钢与能源用特种不锈钢",
    "冶钢原料": "铁矿石采选、耐火材料与钢铁冶金辅料",
    "焦炭": "冶金焦炭炼制与煤化工副产品加工",
    "油服工程": "油气田钻井勘探技术服务与海洋油气工程装备",
    "装修装饰": "公共建筑幕墙装饰、室内精装与园林景观工程",
    "工程咨询服务": "建筑规划设计院、工程监理与基建勘察咨询",
    "摩托车及其他": "中大排量摩托车、全地形车、两轮电动车与自行车",
    "化妆品": "国货护肤美妆品牌研发与日化彩妆制造",
    "医疗美容": "玻尿酸胶原蛋白医美针剂、光电医美器械与机构",
    "饰品": "黄金珠宝首饰设计连锁与钻石镶嵌零售",
    "文娱用品": "办公文具、潮玩文创与休闲乐器工艺品",
    "教育": "职业技能培训、教辅图书信息化与教育服务",
    "出版": "教材教辅图书出版发行与国有文化传媒集团",
    "影视院线": "电影制作发行、全国连锁电影院线与剧集出品",
    "广告营销": "梯媒户外广告、数字整合营销与品牌出海投放",
    "数字媒体": "在线音视频平台、数字阅读与互联网内容分发",
    "电视广播": "广电有线网络运营、融媒体与影视广播电视",
    "旅游及景区": "自然名山大川景区、主题公园演艺与索道旅游",
    "旅游零售": "机场口岸免税店、离岛免税与跨境旅游购物",
    "酒店餐饮": "全国连锁商务酒店集团与知名餐饮品牌连锁",
    "贸易": "进出口外贸综合服务与大宗商品国际贸易",
    "种植业": "粮食作物良种育种、农场种植与农业产业化",
    "林业": "森林林木培育、人造板材与生态林业资源",
    "渔业": "远洋捕捞、海洋水产养殖与海产品加工",
    "饲料": "猪禽水产饲料研发生产与农牧一体化配套",
    "动物保健": "兽用生物疫苗、动物药品与养殖防疫服务",
    "农业综合": "现代农业园区配套与农林牧渔综合经营",
    "综合": "跨行业多元化实业投资与综合控股经营",
}


def build_session() -> requests.Session:
    session = requests.Session()
    retries = Retry(total=2, backoff_factor=0.3, status_forcelist=[500, 502, 503, 504])
    adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32, max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
    })
    return session


def safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "" or val == "-":
        return default
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except (ValueError, TypeError):
        return default


def is_main_board_code(code: str) -> bool:
    """严格保留 00 开头（深证主板）和 60 开头（上证主板）"""
    if not code or len(code) != 6 or not code.isdigit():
        return False
    return code.startswith("00") or code.startswith("60")


def is_excluded_name(name: str) -> bool:
    """排雷：剔除 ST、*ST、SST、退市整理期股票"""
    if not name:
        return True
    upper = name.upper().replace(" ", "")
    return ("ST" in upper) or ("退" in upper)


def clean_industry_name(industry: str) -> str:
    ind = (industry or "").strip().rstrip("ⅠⅡⅢⅣⅤ ")
    return ind or "综合"


def format_sector_label(industry: str) -> str:
    ind = clean_industry_name(industry)
    desc = INDUSTRY_DESC_MAP.get(ind)
    if desc:
        return f"{ind} · {desc}"
    return f"{ind} · 主板实体产业"


# ==================== 1. 东方财富：龙虎榜 + 财报与行业分类 ====================

def fetch_latest_lhb_codes(session: requests.Session) -> Tuple[str, Set[str]]:
    """获取最新一个交易日登上龙虎榜的所有股票代码"""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    lhb_codes: Set[str] = set()
    latest_date = ""
    try:
        # 先查最新上榜日期
        r = session.get(url, params={
            "reportName": "RPT_DAILYBILLBOARD_DETAILSNEW",
            "columns": "SECURITY_CODE,TRADE_DATE",
            "pageSize": 50,
            "pageNumber": 1,
            "sortColumns": "TRADE_DATE",
            "sortTypes": -1,
        }, timeout=12)
        data = r.json().get("result", {}).get("data", [])
        if not data:
            return "", lhb_codes
        latest_date = str(data[0].get("TRADE_DATE", ""))[:10]
        if not latest_date:
            return "", lhb_codes

        # 拉取该交易日全部上榜股票
        for page in range(1, 5):
            rp = session.get(url, params={
                "reportName": "RPT_DAILYBILLBOARD_DETAILSNEW",
                "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE",
                "filter": f"(TRADE_DATE='{latest_date}')",
                "pageSize": 500,
                "pageNumber": page,
            }, timeout=12)
            rows = rp.json().get("result", {}).get("data", []) or []
            for row in rows:
                code = str(row.get("SECURITY_CODE", "")).strip()
                if is_main_board_code(code):
                    lhb_codes.add(code)
            if len(rows) < 500:
                break
    except Exception as exc:
        print(f"[提示] 龙虎榜接口读取异常，已跳过: {exc}")
    return latest_date, lhb_codes


def fetch_financials_and_universe(session: requests.Session) -> Dict[str, Dict[str, Any]]:
    """
    从东方财富财报中心获取全市场股票：
    - 股票代码 & 简称
    - PUBLISHNAME（精确所属行业）
    - WEIGHTAVG_ROE（净资产收益率 %）
    - SJLTZ（归母净利润同比增长 %）
    抓取最近约 22 页（每页500条，覆盖最新两个财报季，确保100%主板股票不遗漏）
    """
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    fin_map: Dict[str, Dict[str, Any]] = {}

    def fetch_page(page_num: int) -> List[Dict[str, Any]]:
        try:
            resp = session.get(url, params={
                "reportName": "RPT_LICO_FN_CPD",
                "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,PUBLISHNAME,WEIGHTAVG_ROE,SJLTZ,YSTZ,REPORTDATE",
                "pageSize": 500,
                "pageNumber": page_num,
                "sortColumns": "REPORTDATE,SECURITY_CODE",
                "sortTypes": "-1,1",
            }, timeout=15)
            return resp.json().get("result", {}).get("data", []) or []
        except Exception:
            return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        pages = list(pool.map(fetch_page, range(1, 23)))

    # 按顺序写入，最新报告期优先保留
    for rows in pages:
        for row in rows:
            code = str(row.get("SECURITY_CODE", "")).strip()
            if not is_main_board_code(code):
                continue
            if code in fin_map:
                continue
            fin_map[code] = {
                "code": code,
                "name": str(row.get("SECURITY_NAME_ABBR", "")).strip(),
                "industry": clean_industry_name(str(row.get("PUBLISHNAME", "") or "综合")),
                "roe": round(safe_float(row.get("WEIGHTAVG_ROE"), 0.0), 2),
                "profitGrowth": round(safe_float(row.get("SJLTZ"), 0.0), 2),
                "revGrowth": round(safe_float(row.get("YSTZ"), 0.0), 2),
            }
    return fin_map


# ==================== 2. 腾讯批量实时/收盘快照 ====================

def build_candidate_main_board_codes(fin_map: Dict[str, Dict[str, Any]]) -> List[str]:
    """合并财报股票池与标准主板号段，确保新老 00/60 主板股票无遗漏"""
    codes = set(fin_map.keys())
    # 补充常见号段防止个别股票尚未出季报被漏掉
    ranges = [
        ("000", 1, 1000), ("001", 200, 400), ("001", 600, 999),
        ("002", 1, 999), ("003", 0, 100),
        ("600", 0, 999), ("601", 0, 999), ("603", 0, 999), ("605", 0, 600),
    ]
    for prefix, start, end in ranges:
        for n in range(start, end + 1):
            codes.add(f"{prefix}{n:03d}")
    return sorted(c for c in codes if is_main_board_code(c))


def fetch_tencent_spot_quotes(session: requests.Session, codes: List[str]) -> Dict[str, Dict[str, Any]]:
    """
    通过 qt.gtimg.cn 批量拉取收盘行情（每批 75 只，几秒内完成全市场扫描）
    """
    symbols = [f"{'sh' if c.startswith('60') else 'sz'}{c}" for c in codes]
    batches = [symbols[i:i + 75] for i in range(0, len(symbols), 75)]
    quotes: Dict[str, Dict[str, Any]] = {}

    def fetch_batch(batch: List[str]) -> List[str]:
        q_str = ",".join(batch)
        try:
            r = session.get(f"https://qt.gtimg.cn/q={q_str}", timeout=12)
            r.encoding = "gbk"
            return r.text.strip().splitlines()
        except Exception:
            return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(fetch_batch, batches))

    for lines in results:
        for line in lines:
            if "~" not in line:
                continue
            parts = line.split("~")
            if len(parts) < 55:
                continue
            name = parts[1].strip()
            code = parts[2].strip()
            if not is_main_board_code(code) or is_excluded_name(name):
                continue
            price = safe_float(parts[3], 0.0)
            prev_close = safe_float(parts[4], 0.0)
            vol_lots = safe_float(parts[36], 0.0)
            amount_wan = safe_float(parts[37], 0.0)
            # 过滤未上市空号、停牌股（无成交量或无现价）
            if price <= 0 or prev_close <= 0 or vol_lots <= 0 or amount_wan <= 0:
                continue

            outer_vol = safe_float(parts[7], 0.0)
            inner_vol = safe_float(parts[8], 0.0)
            # 主动净买额近似估算（万元），若后续新浪主力资金接口有精确值则覆盖
            est_net_wan = round((outer_vol - inner_vol) * 100.0 * price / 10000.0, 1)

            ts_raw = parts[30].strip()
            trade_date = f"{ts_raw[:4]}-{ts_raw[4:6]}-{ts_raw[6:8]}" if len(ts_raw) >= 8 else ""

            quotes[code] = {
                "code": code,
                "market": "sh" if code.startswith("60") else "sz",
                "name": name,
                "price": round(price, 2),
                "change": round(safe_float(parts[32], 0.0), 2),
                "turnover": round(safe_float(parts[38], 0.0), 2),
                "pe": round(safe_float(parts[39], 0.0), 2),
                "pb": round(safe_float(parts[46], 0.0), 2),
                "circCap": round(safe_float(parts[44], 0.0), 2),
                "mktCap": round(safe_float(parts[45], 0.0), 2),
                "volRatio": round(safe_float(parts[49], 1.0), 2),
                "amountYi": round(amount_wan / 10000.0, 3),
                "dividend": round(safe_float(parts[64] if len(parts) > 64 else 0, 0.0), 2),
                "high52w": safe_float(parts[67] if len(parts) > 67 else 0, 0.0),
                "low52w": safe_float(parts[68] if len(parts) > 68 else 0, 0.0),
                "netInflowWan": est_net_wan,
                "tradeDate": trade_date,
            }
    return quotes


# ==================== 3. 新浪主力资金流（增强精确主力净流入） ====================

def fetch_sina_main_inflow(session: requests.Session) -> Dict[str, float]:
    """拉取新浪个股主力净流入前排与活跃数据（单位：万元），若遇限流平滑降级"""
    inflow_map: Dict[str, float] = {}
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_bkzj_ssggzj"
    # 拉取主力净流入最高的 15 页 (1500只) + 主力净流出最高的 5 页 (500只)
    tasks = [("0", p) for p in range(1, 16)] + [("1", p) for p in range(1, 6)]
    for asc_flag, page in tasks:
        try:
            r = session.get(url, params={
                "page": page,
                "num": 100,
                "sort": "r0_net",
                "asc": asc_flag,
                "bankuai": "",
                "shichang": "",
            }, timeout=8)
            if r.status_code != 200 or not r.text.strip().startswith("["):
                break
            rows = r.json()
            if not rows:
                break
            for row in rows:
                sym = str(row.get("symbol", ""))
                code = sym[-6:] if len(sym) >= 6 else ""
                if is_main_board_code(code):
                    # r0_net + netamount 综合主力净额（元 -> 万元）
                    net_yuan = safe_float(row.get("r0_net"), safe_float(row.get("netamount"), 0.0))
                    inflow_map[code] = round(net_yuan / 10000.0, 1)
            time.sleep(0.08)
        except Exception:
            break
    return inflow_map


# ==================== 4. 前复权日 K 线抓取与横盘/均线因子计算 ====================

def fetch_qfq_klines(
    session: requests.Session,
    symbols: List[str],
    days: int = 250,
    trade_date: str = "",
) -> Dict[str, List[List[float]]]:
    """
    并发拉取腾讯前复权日K线 [open, close, high, low, volume]
    支持当日缓存：同一天二次运行时秒级读取缓存
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    now_vn_dt = dt.datetime.now(VN_TZ)
    after_market_close = (now_vn_dt.hour > 14) or (now_vn_dt.hour == 14 and now_vn_dt.minute >= 10)
    cache_file = CACHE_DIR / f"klines_{trade_date or 'latest'}_{days}.json"
    cached: Dict[str, List[List[float]]] = {}
    if trade_date and after_market_close and cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cached = {}

    missing = [s for s in symbols if s not in cached]
    if missing:
        print(f"正在拉取 {len(missing)} 只标的的 {days} 日前复权K线...")

        def fetch_one(sym: str) -> Tuple[str, List[List[float]]]:
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{days},qfq"
            for _ in range(2):
                try:
                    r = session.get(url, timeout=10)
                    d = r.json().get("data", {}).get(sym, {})
                    raw = d.get("qfqday") or d.get("day") or []
                    bars: List[List[float]] = []
                    for b in raw:
                        if len(b) >= 6:
                            bars.append([
                                safe_float(b[1]),  # open
                                safe_float(b[2]),  # close
                                safe_float(b[3]),  # high
                                safe_float(b[4]),  # low
                                safe_float(b[5]),  # vol
                            ])
                    if bars:
                        return sym, bars
                except Exception:
                    time.sleep(0.1)
            return sym, []

        with concurrent.futures.ThreadPoolExecutor(max_workers=28) as pool:
            for sym, bars in pool.map(fetch_one, missing):
                if bars:
                    cached[sym] = bars

        if trade_date and after_market_close:
            # 仅清理同周期旧日期缓存文件，避免占用磁盘且保留当日股票/ETF各自缓存
            for old in CACHE_DIR.glob(f"klines_*_{days}.json"):
                if old != cache_file:
                    try:
                        old.unlink()
                    except Exception:
                        pass
            try:
                cache_file.write_text(json.dumps(cached), encoding="utf-8")
            except Exception:
                pass

    return cached


def compute_kline_metrics(bars: List[List[float]]) -> Optional[Dict[str, Any]]:
    """
    基于前复权K线序列计算：
    - 均线 MA5/10/20/60/120 与 MA20偏离度
    - 5/20/60/120日涨幅（用于全市场 RPS 计算）
    - 四大白话横盘形态（下跌后横盘企稳、上涨后横盘蓄势、低位长期横盘、横盘突然放量/缩量洗盘）
    """
    n = len(bars)
    if n < 60:
        # 剔除上市不满 60 个交易日的次新股
        return None

    arr = np.asarray(bars, dtype=float)
    closes = arr[:, 1]
    highs = arr[:, 2]
    lows = arr[:, 3]
    vols = arr[:, 4]

    c_now = float(closes[-1])
    v_now = float(vols[-1])
    if c_now <= 0:
        return None

    ma5 = float(np.mean(closes[-5:]))
    ma10 = float(np.mean(closes[-10:]))
    ma20 = float(np.mean(closes[-20:]))
    ma60 = float(np.mean(closes[-60:]))
    ma120 = float(np.mean(closes[-120:])) if n >= 120 else ma60
    ma20_prev5 = float(np.mean(closes[-25:-5])) if n >= 25 else ma20
    ma60_prev10 = float(np.mean(closes[-70:-10])) if n >= 70 else ma60

    bias20 = (c_now - ma20) / ma20 * 100.0 if ma20 > 0 else 0.0

    def pct_gain(lookback: int) -> float:
        idx = max(0, n - 1 - lookback)
        base = float(closes[idx])
        return ((c_now - base) / base * 100.0) if base > 0 else 0.0

    gain5 = pct_gain(5)
    gain20 = pct_gain(20)
    gain60 = pct_gain(60)
    gain120 = pct_gain(120)

    prev5_vol = float(np.mean(vols[-6:-1])) if n >= 6 else float(np.mean(vols[-5:]))
    vol_vs_ma5 = (v_now / prev5_vol) if prev5_vol > 0 else 1.0

    # 均线形态标签（支持多标签共存）
    ma_flags: List[str] = []
    if c_now > ma5 >= ma10 * 0.998:
        ma_flags.append("above5")
    if c_now > ma20 > ma60 and ma20 >= ma20_prev5 * 0.998:
        ma_flags.append("bull")
    if c_now >= ma60 * 0.99 and ma20 >= ma60 * 0.99 and (-2.8 <= bias20 <= 4.5):
        ma_flags.append("pullback20")
    prev20_high_close = float(np.max(closes[-21:-1])) if n >= 21 else float(np.max(closes[:-1]))
    if c_now >= prev20_high_close * 0.998 and c_now > float(closes[-2]):
        ma_flags.append("break20")

    # ==================== 横盘形态识别（白话四因子） ====================
    patterns: List[str] = []
    # 考察今天之前的 15 个交易日（约3周）作为近期横盘箱体
    box15_c = closes[-16:-1]
    box15_h = highs[-16:-1]
    box15_l = lows[-16:-1]
    box15_v = vols[-16:-1]

    box15_max = float(np.max(box15_h))
    box15_min = float(np.min(box15_l))
    box15_close_amp = ((float(np.max(box15_c)) - float(np.min(box15_c))) / float(np.min(box15_c)) * 100.0) if float(np.min(box15_c)) > 0 else 999.0
    box15_amp = ((box15_max - box15_min) / box15_min * 100.0) if box15_min > 0 else 999.0
    box15_avg_vol = float(np.mean(box15_v)) if len(box15_v) > 0 else prev5_vol

    is_tight_15 = (box15_close_amp <= 10.5) and (box15_amp <= 15.0)

    # 1) 下跌后横盘企稳：前期60~100日高点跌下来 >= 18%，最近15日止跌窄幅横盘且未破箱体底
    look_drop_start = max(0, n - 95)
    prior_high = float(np.max(highs[look_drop_start:-15])) if (n - 15) > look_drop_start else box15_max
    drop_from_peak = ((prior_high - box15_min) / prior_high * 100.0) if prior_high > 0 else 0.0
    if is_tight_15 and drop_from_peak >= 18.0 and c_now >= box15_min * 0.99:
        patterns.append("drop_flat")

    # 2) 上涨后横盘蓄势：前期35~75日低点涨上来 >= 18%，站在60日线上方，最近15日高位窄幅洗盘
    look_rise_start = max(0, n - 75)
    prior_low = float(np.min(lows[look_rise_start:-15])) if (n - 15) > look_rise_start else box15_min
    rise_from_bottom = ((box15_max - prior_low) / prior_low * 100.0) if prior_low > 0 else 0.0
    if is_tight_15 and rise_from_bottom >= 18.0 and c_now >= ma60 * 0.98 and ma60 >= ma60_prev10 * 0.99:
        patterns.append("rise_flat")

    # 3) 低位长期横盘：处于近1年（或最长可用周期>=120日）价格底部 32% 分位内，且近 25 日箱体极窄
    year_high = float(np.max(highs))
    year_low = float(np.min(lows))
    year_span_pct = ((year_high - year_low) / year_low * 100.0) if year_low > 0 else 0.0
    pos_in_year = ((c_now - year_low) / (year_high - year_low)) if (year_high > year_low) else 0.5
    box25_c = closes[-26:-1] if n >= 26 else box15_c
    box25_close_amp = ((float(np.max(box25_c)) - float(np.min(box25_c))) / float(np.min(box25_c)) * 100.0) if float(np.min(box25_c)) > 0 else 999.0
    if year_span_pct >= 22.0 and pos_in_year <= 0.32 and box25_close_amp <= 12.5 and c_now >= float(np.min(box25_c)) * 0.985:
        patterns.append("low_flat")

    # 4) 横盘异动：横盘突然放量 vs 横盘缩量洗盘中
    any_box = is_tight_15 or ("low_flat" in patterns)
    today_ret = ((c_now - float(closes[-2])) / float(closes[-2]) * 100.0) if float(closes[-2]) > 0 else 0.0
    if any_box:
        vol_surge = (v_now / box15_avg_vol) if box15_avg_vol > 0 else 1.0
        box_mid = 0.5 * (float(np.max(box15_c)) + float(np.min(box15_c)))
        if vol_surge >= 1.70 and today_ret >= 2.2 and c_now >= box_mid:
            patterns.append("flat_vol")
        elif vol_surge <= 1.15 and (-2.5 <= today_ret <= 2.8) and (box15_min * 0.99 <= c_now <= box15_max * 1.01):
            patterns.append("flat_calm")

    return {
        "ma5": round(ma5, 2),
        "ma10": round(ma10, 2),
        "ma20": round(ma20, 2),
        "ma60": round(ma60, 2),
        "ma120": round(ma120, 2),
        "bias20": round(bias20, 2),
        "gain5": round(gain5, 2),
        "gain20": round(gain20, 2),
        "gain60": round(gain60, 2),
        "gain120": round(gain120, 2),
        "volVsMa5": round(vol_vs_ma5, 2),
        "maFlags": ma_flags,
        "patterns": patterns,
    }


# ==================== 5. ETF 抓取与精选分类 ====================

EXCLUDED_ETF_KEYWORDS = (
    "货币", "日利", "添益", "快线", "保证金", "现金", "理财",
    "短融", "国债", "政金债", "公司债", "信用债", "可转债", "地方债", "国开债", "城投债",
)


def describe_etf(name: str) -> str:
    """根据 ETF 简称生成直观赛道说明"""
    rules = [
        (["半导体", "芯片", "集成电路"], "一篮子A股半导体芯片设计、设备与封测龙头"),
        (["人工智能", "AI", "算力", "大数据", "云计算"], "聚焦AI算力基础设施、大模型与数据软件龙头"),
        (["通信", "5G", "光模块"], "光模块、算力网络与通信设备核心龙头组合"),
        (["红利", "高股息"], "高现金分红、低估值蓝筹压舱石组合"),
        (["沪深300", "A500", "A50", "上证50"], "A股各行业最具代表性的核心大盘蓝筹宽基"),
        (["中证500", "中证1000", "中证2000"], "A股中小盘成长型企业宽基指数"),
        (["创业板", "科创"], "科技成长高弹性宽基指数（通过ETF间接布局科技）"),
        (["证券", "券商", "金融"], "券商与金融板块龙头，市场行情风向标"),
        (["银行"], "高分红大型商业银行组合"),
        (["医药", "医疗", "创新药", "中药", "生物"], "医药医疗行业龙头组合，分散单只药企风险"),
        (["电网", "电力", "绿电"], "电力运营与特高压电网设备核心标的"),
        (["光伏", "新能源", "电池", "储能", "碳中和"], "新能源光伏、锂电与储能产业链龙头"),
        (["军工", "国防", "航天", "航空"], "国防军工主机厂与军工电子核心企业"),
        (["消费", "酒", "食品", "家电"], "白酒、家电与大众日常消费龙头组合"),
        (["有色", "黄金", "铜", "稀土", "资源", "煤炭"], "黄金有色金属与上游大宗资源品赛道"),
        (["港股", "恒生", "恒科"], "场内T+0直投港股互联网科技或高股息龙头"),
        (["纳指", "纳斯达克", "标普", "日经", "德国"], "场内跨境配置海外成熟市场核心指数"),
    ]
    for kws, desc in rules:
        if any(k in name for k in kws):
            return desc
    return "场内高流动性主题/宽基指数基金，一键配置赛道"


def fetch_and_screen_etfs(session: requests.Session, trade_date: str) -> List[Dict[str, Any]]:
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
    raw_etfs: List[Dict[str, Any]] = []
    for page in range(1, 5):
        try:
            r = session.get(url, params={
                "page": page,
                "num": 100,
                "sort": "amount",
                "asc": 0,
                "node": "etf_hq_fund",
            }, timeout=10)
            if r.status_code != 200 or not r.text.strip().startswith("["):
                break
            rows = r.json()
            if not rows:
                break
            raw_etfs.extend(rows)
            time.sleep(0.08)
        except Exception:
            break

    candidates: List[Dict[str, Any]] = []
    seen = set()
    for row in raw_etfs:
        code = str(row.get("code", "")).strip()
        name = str(row.get("name", "")).strip()
        sym = str(row.get("symbol", "")).strip()
        if not code or code in seen:
            continue
        seen.add(code)
        if any(kw in name for kw in EXCLUDED_ETF_KEYWORDS):
            continue
        amount_yi = safe_float(row.get("amount"), 0.0) / 1e8
        price = safe_float(row.get("trade"), 0.0)
        # 剔除日成交额 < 5000 万的冷门 ETF
        if amount_yi < 0.50 or price <= 0:
            continue
        candidates.append({
            "code": code,
            "symbol": sym or f"{'sh' if code.startswith('5') else 'sz'}{code}",
            "market": "sh" if code.startswith("5") else "sz",
            "name": name,
            "price": round(price, 3),
            "change": round(safe_float(row.get("changepercent"), 0.0), 2),
            "amountYi": round(amount_yi, 2),
        })
        if len(candidates) >= 120:
            break

    etf_klines = fetch_qfq_klines(
        session,
        [c["symbol"] for c in candidates],
        days=90,
        trade_date=f"etf_{trade_date}" if trade_date else "",
    )

    etf_results: List[Dict[str, Any]] = []
    for item in candidates:
        bars = etf_klines.get(item["symbol"], [])
        modes: List[str] = ["all"]
        note = "场内高流动性活跃 ETF"
        bias20 = 0.0
        vol_vs5 = 1.0
        gain5 = 0.0
        gain20 = 0.0

        if len(bars) >= 25:
            arr = np.asarray(bars, dtype=float)
            closes = arr[:, 1]
            vols = arr[:, 4]
            c_now = float(closes[-1])
            ma5 = float(np.mean(closes[-5:]))
            ma20 = float(np.mean(closes[-20:]))
            ma60 = float(np.mean(closes[-60:])) if len(closes) >= 60 else ma20
            prev5_v = float(np.mean(vols[-6:-1])) if len(vols) >= 6 else float(np.mean(vols[-5:]))
            vol_vs5 = (float(vols[-1]) / prev5_v) if prev5_v > 0 else 1.0
            bias20 = ((c_now - ma20) / ma20 * 100.0) if ma20 > 0 else 0.0
            gain5 = ((c_now - float(closes[-6])) / float(closes[-6]) * 100.0) if float(closes[-6]) > 0 else 0.0
            gain20 = ((c_now - float(closes[-21])) / float(closes[-21]) * 100.0) if float(closes[-21]) > 0 else 0.0
            max20 = float(np.max(closes[-21:-1]))

            if c_now > ma5 >= ma20 * 0.998 and item["change"] >= 0.6 and (vol_vs5 >= 1.25 or c_now >= max20 * 0.998):
                modes.append("momentum")
                note = f"放量 {vol_vs5:.1f}倍 · 突破走强" if vol_vs5 >= 1.25 else "创近期收盘新高 · 趋势向上"
            elif ma20 >= ma60 * 0.985 and (-3.8 <= bias20 <= 1.5) and item["change"] <= 1.2:
                modes.append("dip")
                note = f"中期趋势向上 · 回踩20日线({bias20:+.1f}%)"
            else:
                note = f"近20日 {gain20:+.1f}% · 量比 {vol_vs5:.1f}"

        etf_results.append({
            "code": item["code"],
            "market": item["market"],
            "name": item["name"],
            "desc": describe_etf(item["name"]),
            "price": item["price"],
            "change": item["change"],
            "gain5": round(gain5, 2),
            "gain20": round(gain20, 2),
            "amountYi": item["amountYi"],
            "volRatio": round(vol_vs5, 2),
            "bias20": round(bias20, 2),
            "modes": modes,
            "note": note,
        })

    return etf_results


# ==================== 6. 主流程：组装个股四池、共振、板块与数据文件 ====================

def build_all_market_data() -> Dict[str, Any]:
    t0 = time.time()
    session = build_session()

    print("[1/5] 获取东方财富最新龙虎榜与主板财报/行业分类...")
    lhb_date, lhb_codes = fetch_latest_lhb_codes(session)
    fin_map = fetch_financials_and_universe(session)
    candidate_codes = build_candidate_main_board_codes(fin_map)

    print(f"[2/5] 批量扫描 {len(candidate_codes)} 只 00/60 主板股票最新收盘行情...")
    quotes = fetch_tencent_spot_quotes(session, candidate_codes)
    if not quotes:
        raise RuntimeError("未能获取到主板实时/收盘行情，请检查网络连接。")

    # 取出现频率最高的交易日期作为当前交易日
    date_counts: Dict[str, int] = {}
    for q in quotes.values():
        d = q.get("tradeDate", "")
        if d:
            date_counts[d] = date_counts.get(d, 0) + 1
    trade_date = max(date_counts.items(), key=lambda kv: kv[1])[0] if date_counts else dt.datetime.now(VN_TZ).strftime("%Y-%m-%d")

    print(f"[3/5] 拉取主力资金流向（当前交易日 {trade_date}）...")
    sina_inflow = fetch_sina_main_inflow(session)

    # 拉取全部活跃 00/60 主板股票的 250 日前复权K线
    symbols_map = {f"{q['market']}{code}": code for code, q in quotes.items()}
    klines_map = fetch_qfq_klines(session, list(symbols_map.keys()), days=250, trade_date=trade_date)

    print("[4/5] 计算均线、全市场 RPS 强弱指标、横盘形态与短/中/长线股票池...")
    raw_items: List[Dict[str, Any]] = []
    for sym, code in symbols_map.items():
        bars = klines_map.get(sym)
        if not bars:
            continue
        km = compute_kline_metrics(bars)
        if km is None:
            continue

        q = quotes[code]
        fin = fin_map.get(code, {})
        industry = fin.get("industry") or "综合主板"
        net_wan = sina_inflow.get(code, q["netInflowWan"])
        is_lhb = code in lhb_codes

        raw_items.append({
            "code": code,
            "market": q["market"],
            "name": q["name"],
            "industry": industry,
            "sector": format_sector_label(industry),
            "price": q["price"],
            "change": q["change"],
            "turnover": q["turnover"],
            "volRatio": max(q["volRatio"], km["volVsMa5"]),
            "amountYi": q["amountYi"],
            "mktCap": q["mktCap"],
            "pe": q["pe"],
            "pb": q["pb"],
            "roe": fin.get("roe", 0.0),
            "profitGrowth": fin.get("profitGrowth", 0.0),
            "dividend": q["dividend"],
            "netInflowWan": net_wan,
            "netInflow": net_wan > 0,
            "lhb": is_lhb,
            **km,
        })

    if not raw_items:
        raise RuntimeError("K线指标计算结果为空，请稍后重试。")

    # 计算全市场 0~100 百分位 RPS (RPS20, RPS60, RPS120)
    n_total = len(raw_items)
    for field, rps_key in [("gain20", "rps20"), ("gain60", "rps60"), ("gain120", "rps120")]:
        order = np.argsort([it[field] for it in raw_items])
        for rank_idx, item_idx in enumerate(order):
            raw_items[item_idx][rps_key] = round((rank_idx + 1) / n_total * 100.0, 1)

    # 评定短线 / 中线 / 长线 / 高换手 / 共振池
    up_count = down_count = flat_count = limit_up_count = limit_down_count = 0

    for s in raw_items:
        chg = s["change"]
        if chg > 0:
            up_count += 1
        elif chg < 0:
            down_count += 1
        else:
            flat_count += 1
        if chg >= 9.75:
            limit_up_count += 1
        elif chg <= -9.75:
            limit_down_count += 1

        pools: List[str] = []
        tags: Dict[str, str] = {}

        # 基础流动性要求：当日成交额 >= 5000万 (0.5亿)
        liquid = s["amountYi"] >= 0.50

        # 1) ⚡ 短线强势池：短期均线向上 + 明显放量 + 短期强度前20% + 当日收阳(1.8%~9.6%，未一字封死或刚启动)
        is_short = (
            liquid
            and ("above5" in s["maFlags"])
            and (1.8 <= chg <= 9.85)
            and (s["turnover"] >= 2.5)
            and (s["volVsMa5"] >= 1.35 or s["volRatio"] >= 1.45)
            and (s["rps20"] >= 78 or "break20" in s["maFlags"] or "flat_vol" in s["patterns"])
        )
        short_score = (
            s["rps20"] * 0.45
            + min(s["volRatio"], 5.0) * 8.0
            + (12.0 if "flat_vol" in s["patterns"] else 0.0)
            + (8.0 if s["netInflow"] else 0.0)
            + (6.0 if s["lhb"] else 0.0)
        )
        if is_short:
            pools.append("short")
            if "flat_vol" in s["patterns"]:
                tags["short"] = f"横盘突然放量 {s['volVsMa5']:.1f}倍"
            elif "break20" in s["maFlags"]:
                tags["short"] = f"放量突破20日新高 · RPS {int(s['rps20'])}"
            else:
                tags["short"] = f"均线向上放量 · 20日强弱前{max(1, 100 - int(s['rps20']))}%"

        # 2) 📈 中线趋势池：多头排列 + 中期强弱前22% + 距离20日线不远（不追高）+ 业绩不亏损
        is_mid = (
            liquid
            and ("bull" in s["maFlags"])
            and (s["ma60"] >= s["ma120"] * 0.98)
            and (s["rps60"] >= 76 or s["rps120"] >= 78)
            and (-3.0 <= s["bias20"] <= 7.0)
            and (0 < s["pe"] <= 85)
            and (s["profitGrowth"] > -5.0 or s["roe"] >= 8.0)
        )
        mid_score = (
            s["rps60"] * 0.5
            + min(max(s["roe"], 0), 30) * 0.9
            + max(0.0, 7.0 - abs(s["bias20"])) * 3.0
            + (6.0 if s["profitGrowth"] >= 15 else 0.0)
        )
        if is_mid:
            pools.append("mid")
            pos_txt = "回踩20日线" if s["bias20"] <= 2.5 else "沿20日线上行"
            fin_txt = f"净利+{s['profitGrowth']:.0f}%" if s["profitGrowth"] >= 10 else f"ROE {s['roe']:.1f}%"
            tags["mid"] = f"{pos_txt} · {fin_txt}"

        # 3) ⭐ 短中线共振：既是中线多头好股票，今天又出现短线放量上攻信号
        if is_short and ("bull" in s["maFlags"]) and (s["rps60"] >= 75) and (0 < s["pe"] <= 90) and (-2.0 <= s["bias20"] <= 9.5):
            pools.append("resonance")
            tags["resonance"] = "短中线共振启动"

        # 4) 🏛️ 长线价值池：市值>=120亿行业中坚 + 高股息或高ROE低估值 + 趋势未破位
        is_long = (
            s["mktCap"] >= 120.0
            and (0 < s["pe"] <= 22.0)
            and (s["roe"] >= 10.0)
            and (s["dividend"] >= 3.0 or (s["roe"] >= 15.0 and s["pe"] <= 16.0))
            and (s["profitGrowth"] >= -10.0)
            and (s["price"] >= s["ma120"] * 0.93)
        )
        long_score = s["dividend"] * 10.0 + min(s["roe"], 30.0) * 1.6 - s["pe"] * 0.6
        if is_long:
            pools.append("long")
            if s["dividend"] >= 3.0:
                tags["long"] = f"股息率 {s['dividend']:.1f}% · PE {s['pe']:.1f}倍"
            else:
                tags["long"] = f"ROE {s['roe']:.1f}% · PE {s['pe']:.1f}倍白马"

        # 5) 🔥 高换手专区：换手率 >= 8%（前端滑块支持 8%~25% 自由拖）+ 当日收红 + 站稳5日线（过滤高位放巨量暴跌出货票）
        if liquid and s["turnover"] >= 8.0 and chg > 0.0 and s["price"] >= s["ma5"] * 0.985:
            pools.append("turnover")
            tags["turnover"] = f"换手 {s['turnover']:.1f}% · {'主力净买' if s['netInflow'] else '资金活跃博弈'}"

        # 自订选股默认提示标签
        if "flat_vol" in s["patterns"]:
            custom_tag = "横盘突然放量"
        elif "low_flat" in s["patterns"]:
            custom_tag = "低位长期横盘"
        elif "rise_flat" in s["patterns"]:
            custom_tag = "上涨后横盘蓄势"
        elif "drop_flat" in s["patterns"]:
            custom_tag = "下跌后横盘企稳"
        elif "break20" in s["maFlags"]:
            custom_tag = "突破20日新高"
        elif "pullback20" in s["maFlags"]:
            custom_tag = "回踩20日线"
        elif "bull" in s["maFlags"]:
            custom_tag = "均线多头排列"
        elif s["dividend"] >= 3.5:
            custom_tag = f"高股息 {s['dividend']:.1f}%"
        else:
            custom_tag = f"20日RPS {int(s['rps20'])}"
        tags["custom"] = custom_tag

        s["pools"] = pools
        s["tags"] = tags
        s["scores"] = {
            "short": round(short_score, 2),
            "mid": round(mid_score, 2),
            "long": round(long_score, 2),
        }

    # 为避免短线/中线/长线精选列表过多挑花眼，每个精选池只保留评分最高的前 60 只（自订选股仍可搜全部3000+主板股）
    for pool_key in ("short", "mid", "long"):
        matched = [it for it in raw_items if pool_key in it["pools"]]
        matched.sort(key=lambda x: x["scores"][pool_key], reverse=True)
        keep_codes = {it["code"] for it in matched[:60]}
        for it in matched[60:]:
            it["pools"] = [p for p in it["pools"] if p != pool_key]

    # ==================== 汇总热门行业板块（直接联动 00/60 主板领涨股） ====================
    sector_buckets: Dict[str, List[Dict[str, Any]]] = {}
    for s in raw_items:
        ind = s["industry"]
        if ind and ind != "综合主板":
            sector_buckets.setdefault(ind, []).append(s)

    sectors_list: List[Dict[str, Any]] = []
    for ind, members in sector_buckets.items():
        if len(members) < 5:
            continue
        avg_1d = float(np.mean([m["change"] for m in members]))
        avg_5d = float(np.mean([m["gain5"] for m in members]))
        net_yi = sum(m["netInflowWan"] for m in members) / 10000.0
        up_cnt = sum(1 for m in members if m["change"] > 0)
        lu_cnt = sum(1 for m in members if m["change"] >= 9.75)
        up_ratio = round(up_cnt / len(members) * 100.0)

        leaders_sorted = sorted(
            members,
            key=lambda x: (x["change"], x["turnover"]),
            reverse=True,
        )[:4]
        leaders = [
            {
                "name": m["name"],
                "code": m["code"],
                "market": m["market"],
                "change": m["change"],
                "turnover": m["turnover"],
                "lhb": m["lhb"],
            }
            for m in leaders_sorted
            if m["change"] > 0
        ]

        sectors_list.append({
            "name": ind,
            "desc": INDUSTRY_DESC_MAP.get(ind, "A股主板核心实体行业板块"),
            "change1d": round(avg_1d, 2),
            "change5d": round(avg_5d, 2),
            "netFlowYi": round(net_yi, 2),
            "upRatio": up_ratio,
            "totalCount": len(members),
            "limitUpCount": lu_cnt,
            "leaders": leaders,
        })

    sectors_list.sort(key=lambda x: (x["netFlowYi"], x["change1d"]), reverse=True)

    print("[5/5] 筛选高流动性场内 ETF...")
    etfs_list = fetch_and_screen_etfs(session, trade_date)

    # 精简输出到前端的数据字段，保证网页秒开零卡顿
    compact_stocks = []
    for s in sorted(raw_items, key=lambda x: x["change"], reverse=True):
        compact_stocks.append({
            "code": s["code"],
            "market": s["market"],
            "name": s["name"],
            "industry": s["industry"],
            "sector": s["sector"],
            "price": s["price"],
            "change": s["change"],
            "gain5": s["gain5"],
            "turnover": s["turnover"],
            "volRatio": s["volRatio"],
            "amountYi": round(s["amountYi"], 2),
            "mktCap": round(s["mktCap"], 1),
            "pe": s["pe"],
            "pb": s["pb"],
            "roe": s["roe"],
            "profitGrowth": s["profitGrowth"],
            "dividend": s["dividend"],
            "netInflowWan": s["netInflowWan"],
            "netInflow": s["netInflow"],
            "lhb": s["lhb"],
            "rps20": s["rps20"],
            "rps60": s["rps60"],
            "bias20": s["bias20"],
            "maFlags": s["maFlags"],
            "patterns": s["patterns"],
            "pools": s["pools"],
            "scores": s["scores"],
            "tags": s["tags"],
        })

    now_vn = dt.datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S")
    counts = {
        "short": sum(1 for s in compact_stocks if "short" in s["pools"]),
        "mid": sum(1 for s in compact_stocks if "mid" in s["pools"]),
        "long": sum(1 for s in compact_stocks if "long" in s["pools"]),
        "turnover": sum(1 for s in compact_stocks if "turnover" in s["pools"] and s["turnover"] >= 10.0),
        "resonance": sum(1 for s in compact_stocks if "resonance" in s["pools"]),
    }

    payload = {
        "meta": {
            "tradeDate": trade_date,
            "lhbDate": lhb_date or trade_date,
            "updatedAt": f"{now_vn} (越南时间)",
            "totalMainBoard": len(compact_stocks),
            "upCount": up_count,
            "downCount": down_count,
            "flatCount": flat_count,
            "limitUpCount": limit_up_count,
            "limitDownCount": limit_down_count,
            "lhbMainBoardCount": sum(1 for s in compact_stocks if s["lhb"]),
            "elapsedSec": round(time.time() - t0, 1),
            "counts": counts,
        },
        "stocks": compact_stocks,
        "sectors": sectors_list,
        "etfs": etfs_list,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    json_path = DATA_DIR / "market_data.json"
    js_path = DATA_DIR / "market_data.js"

    # 保留今日已发送邮件标记，防止多重定时触发时重复发信
    prev_emailed_date = ""
    if json_path.exists():
        try:
            old_meta = json.loads(json_path.read_text(encoding="utf-8")).get("meta", {})
            prev_emailed_date = str(old_meta.get("lastEmailedDate", ""))
        except Exception:
            prev_emailed_date = ""
    payload["meta"]["lastEmailedDate"] = prev_emailed_date

    json_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    json_path.write_text(json_str, encoding="utf-8")
    js_path.write_text(f"window.MARKET_DATA = {json_str};\n", encoding="utf-8")

    print(
        f"数据构建完成！耗时 {payload['meta']['elapsedSec']}s | "
        f"有效主板股 {len(compact_stocks)} 只 | "
        f"短线 {counts['short']} | 中线 {counts['mid']} | 长线 {counts['long']} | "
        f"高换手(>=10%) {counts['turnover']} | 共振 {counts['resonance']}"
    )
    return payload


if __name__ == "__main__":
    build_all_market_data()
