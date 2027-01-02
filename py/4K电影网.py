# coding=utf-8
"""
4k电影网 https://yongentang.cn/ | TVBox Python 爬虫

站点实测：
  - 站点：4k电影网，template/st044（s44-flame），HTML 直出；Cloudflare Managed Challenge（Playwright 可过）。
  - 主导航原序：电影 / 电视剧 / 动漫 / 综艺 / 短剧（均 /lanmu/{hash}.html）。
  - 频道子类（页面筛选第一行“频道”）：电影/电视剧/动漫/综艺/短剧全部子类 hash 原序；
    伦理片 1050360597（内部 tid=14）隐藏且精确过滤，仅合规剔除卡片，不扣站点原始 total/pagecount。
  - 分类列表：/vodshow/... 统一筛选路由，36 卡/页；筛选面板原序：排序(最新上架 time/最多播放 hits/高分优先 score)、
    频道、类型、地区、年份、语言、字母（短剧仅 排序/频道/字母）。
    URL 段序实测：/vodshow/[area/{area}/][by/{by}/][class/{genre}/]id/{hash}/
                  [lang/{lang}/][letter/{letter}/][page/{page}/][year/{year}.html]
  - 数量：未筛选分类走 /index.php/ajax/data?mid=1&tid={内部tid}&page=1&limit=10 取实时 total；
    筛选页先读 .s44-pg-mob「cur / P」；P<=100 抓尾页按 (P-1)*36+末页实际卡数精算；
    100<P<=200 用「倒序第100页 ∩ order=asc 第(P-100)页」重叠公式 total=P*36-overlap（两段覆盖全集，零估算）；
    P>200 按频道/字母/地区/语言/年份分区，子区再套上述两种精确算法求和。
    站点第 101 页起封顶/404，脚本对越界页返回空列表但保留站点真实 pagecount/total。
  - 搜索：GET /vodsearch.html?wd=；第2页起 /vodsearch/page/{p}/wd/{kw}.html；20 条/页；
    结果卡 article.s44-res-card；站点页头“共检索到”写死 0 不可信，按分页尾页精算 total（P<=100）。
  - 详情：/shipin/{vid}.html；h1.s44-hero-h1、.s44-hero-poster img、.s44-rate-strip[data-s44-score]、
    dl.s44-facts-dl（分类/地区·年份/主演/导演/状态/看点）、#s44-synopsis .s44-synopsis-txt、JSON-LD；
    线路：button.s44-line-pill[data-s44-pane] DOM 原序 ↔ div.s44-line-pane 选集 DOM 原序；
    选集 /kan/{vid}/{sid}/{nid}.html。
  - 播放：/kan/{vid}/{sid}/{nid}.html 的 var player_aaaa JSON；playerconfig.js 中
    dyttm3u8/ffm3u8/gsm3u8/lzm3u8/wsym3u8 全部 ps=0 直链；modum3u8 ps=1 走 jiexi.moduzyjx.com；
    m3u8 master 解析最高 BANDWIDTH 子流，直链 header 仅 Chrome UA。
  - 首屏：homeContent 纯本地 0 网络；homeVideoContent 缓存+后台 daemon 预热。
"""
import base64
import copy
import html as _html
import json
import re
import threading
import time
import urllib.parse
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass

    class _BaseSpider:
        def __init__(self):
            self._session = None

        def log(self, *args, **kwargs):
            try:
                print("[yongentang]", *args)
            except Exception:
                pass


HOST = "https://yongentang.cn"
NAME = "4k电影网"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/favicon.ico"
INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

_SHOW_LIMIT = 36
_SEARCH_LIMIT = 20
_ADULT_SUB_HASH = "1050360597"
_SHORT_BASE = "353770380"
_ADULT_INTERNAL_TID = 14
_ADULT_TID_URL = "/lanmu/1050360597.html"

# 顶部主导航原序（仅 5 个一级分类；子类走筛选“频道”，与站点筛选面板一致）
_CLASSES = [
    {"type_id": "165993279", "type_name": "电影"},
    {"type_id": "128071173", "type_name": "电视剧"},
    {"type_id": "176611258", "type_name": "动漫"},
    {"type_id": "829574513", "type_name": "综艺"},
    {"type_id": "353770380", "type_name": "短剧"},
]
_PARENT_IDS = [c["type_id"] for c in _CLASSES]

# 主/子类 hash -> API 内部 tid（与 /index.php/ajax/data?tid= 实测一致）
_HASH_TO_TID = {
    "165993279": 1, "128071173": 2, "176611258": 4, "829574513": 3, "353770380": 5,
    "156922847": 6, "842936053": 7, "482731475": 8, "505103007": 9, "654899644": 10,
    "662520545": 11, "130073865": 12, "718115177": 13, "1050360597": 14, "466921503": 15,
    "569363712": 16, "194764885": 17, "758332492": 18, "211450271": 19, "187562776": 20,
    "559969886": 21, "1010074117": 22, "915329217": 23,
    "654452390": 24, "242117407": 25, "318651636": 26, "865628630": 27, "198286038": 28,
    "1069036234": 29, "953756854": 30, "195252844": 31, "1134087519": 32,
    "869962929": 33, "995473816": 34,
}

# 页面筛选面板原序（逐字段抄自各主类 /lanmu/{hash}.html；子类页与父类完全一致）
_FILTER_RAW = {
    "165993279": {
        "频道": [("全部", ""), ("动作片", "156922847"), ("喜剧片", "842936053"),
                 ("科幻片", "482731475"), ("恐怖片", "505103007"), ("爱情片", "654899644"),
                 ("剧情片", "662520545"), ("战争片", "130073865"), ("记录片", "718115177"),
                 ("伦理片", "1050360597"), ("动画片", "466921503")],
        "类型": [("全部", ""), ("喜剧", "喜剧"), ("爱情", "爱情"), ("恐怖", "恐怖"),
                 ("动作", "动作"), ("科幻", "科幻"), ("剧情", "剧情"), ("战争", "战争"),
                 ("警匪", "警匪"), ("犯罪", "犯罪"), ("动画", "动画"), ("奇幻", "奇幻"),
                 ("武侠", "武侠"), ("冒险", "冒险"), ("枪战", "枪战"), ("恐怖", "恐怖"),
                 ("悬疑", "悬疑"), ("惊悚", "惊悚"), ("经典", "经典"), ("青春", "青春"),
                 ("文艺", "文艺"), ("微电影", "微电影"), ("古装", "古装"), ("历史", "历史"),
                 ("运动", "运动"), ("农村", "农村"), ("儿童", "儿童"), ("网络电影", "网络电影")],
        "地区": [("全部", ""), ("大陆", "大陆"), ("香港", "香港"), ("台湾", "台湾"),
                 ("美国", "美国"), ("法国", "法国"), ("英国", "英国"), ("日本", "日本"),
                 ("韩国", "韩国"), ("德国", "德国"), ("泰国", "泰国"), ("印度", "印度"),
                 ("意大利", "意大利"), ("西班牙", "西班牙"), ("加拿大", "加拿大"), ("其他", "其他")],
        "年份": [("全部", ""), ("2018", "2018"), ("2017", "2017"), ("2016", "2016"),
                 ("2015", "2015"), ("2014", "2014"), ("2013", "2013"), ("2012", "2012"),
                 ("2011", "2011"), ("2010", "2010")],
        "语言": [("全部", ""), ("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"),
                 ("闽南语", "闽南语"), ("韩语", "韩语"), ("日语", "日语"), ("法语", "法语"),
                 ("德语", "德语"), ("其它", "其它")],
        "字母": [("全部", "")] + [(c, c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [("0-9", "0-9")],
    },
    "128071173": {
        "频道": [("全部", ""), ("国产剧", "569363712"), ("香港剧", "194764885"),
                 ("欧美剧", "758332492"), ("韩国剧", "211450271"), ("台湾剧", "187562776"),
                 ("日本剧", "559969886"), ("泰国剧", "1010074117"), ("海外剧", "915329217")],
        "类型": [("全部", ""), ("古装", "古装"), ("战争", "战争"), ("青春偶像", "青春偶像"),
                 ("喜剧", "喜剧"), ("家庭", "家庭"), ("犯罪", "犯罪"), ("动作", "动作"),
                 ("奇幻", "奇幻"), ("剧情", "剧情"), ("历史", "历史"), ("经典", "经典"),
                 ("乡村", "乡村"), ("情景", "情景"), ("商战", "商战"), ("网剧", "网剧"),
                 ("其他", "其他")],
        "地区": [("全部", ""), ("内地", "内地"), ("韩国", "韩国"), ("香港", "香港"),
                 ("台湾", "台湾"), ("日本", "日本"), ("美国", "美国"), ("泰国", "泰国"),
                 ("英国", "英国"), ("新加坡", "新加坡"), ("其他", "其他")],
        "年份": [("全部", ""), ("2018", "2018"), ("2017", "2017"), ("2016", "2016"),
                 ("2015", "2015"), ("2014", "2014"), ("2013", "2013"), ("2012", "2012"),
                 ("2011", "2011"), ("2010", "2010"), ("2009", "2009"), ("2008", "2008"),
                 ("2006", "2006"), ("2005", "2005"), ("2004", "2004")],
        "语言": [("全部", ""), ("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"),
                 ("闽南语", "闽南语"), ("韩语", "韩语"), ("日语", "日语"), ("其它", "其它")],
        "字母": [("全部", "")] + [(c, c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [("0-9", "0-9")],
    },
    "176611258": {
        "频道": [("全部", ""), ("国产动漫", "654452390"), ("日韩动漫", "242117407"),
                 ("欧美动漫", "318651636"), ("港台动漫", "865628630"), ("海外动漫", "198286038")],
        "类型": [("全部", ""), ("情感", "情感"), ("科幻", "科幻"), ("热血", "热血"),
                 ("推理", "推理"), ("搞笑", "搞笑"), ("冒险", "冒险"), ("萝莉", "萝莉"),
                 ("校园", "校园"), ("动作", "动作"), ("机战", "机战"), ("运动", "运动"),
                 ("战争", "战争"), ("少年", "少年"), ("少女", "少女"), ("社会", "社会"),
                 ("原创", "原创"), ("亲子", "亲子"), ("益智", "益智"), ("励志", "励志"), ("其他", "其他")],
        "地区": [("全部", ""), ("国产", "国产"), ("日本", "日本"), ("欧美", "欧美"), ("其他", "其他")],
        "年份": [("全部", ""), ("2018", "2018"), ("2017", "2017"), ("2016", "2016"),
                 ("2015", "2015"), ("2014", "2014"), ("2013", "2013"), ("2012", "2012"),
                 ("2011", "2011"), ("2010", "2010"), ("2009", "2009"), ("2008", "2008"),
                 ("2007", "2007"), ("2006", "2006"), ("2005", "2005"), ("2004", "2004")],
        "语言": [("全部", ""), ("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"),
                 ("闽南语", "闽南语"), ("韩语", "韩语"), ("日语", "日语"), ("其它", "其它")],
        "字母": [("全部", "")] + [(c, c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [("0-9", "0-9")],
    },
    "829574513": {
        "频道": [("全部", ""), ("大陆综艺", "1069036234"), ("港台综艺", "953756854"),
                 ("日韩综艺", "195252844"), ("欧美综艺", "1134087519")],
        "类型": [("全部", ""), ("选秀", "选秀"), ("情感", "情感"), ("访谈", "访谈"),
                 ("播报", "播报"), ("旅游", "旅游"), ("音乐", "音乐"), ("美食", "美食"),
                 ("纪实", "纪实"), ("曲艺", "曲艺"), ("生活", "生活"), ("游戏互动", "游戏互动"),
                 ("财经", "财经"), ("求职", "求职")],
        "地区": [("全部", ""), ("内地", "内地"), ("港台", "港台"), ("日韩", "日韩"), ("欧美", "欧美")],
        "年份": [("全部", ""), ("2018", "2018"), ("2017", "2017"), ("2016", "2016"),
                 ("2015", "2015"), ("2014", "2014"), ("2013", "2013"), ("2012", "2012"),
                 ("2011", "2011"), ("2010", "2010"), ("2009", "2009"), ("2008", "2008"),
                 ("2007", "2007"), ("2006", "2006"), ("2005", "2005"), ("2004", "2004")],
        "语言": [("全部", ""), ("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"),
                 ("闽南语", "闽南语"), ("韩语", "韩语"), ("日语", "日语"), ("其它", "其它")],
        "字母": [("全部", "")] + [(c, c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [("0-9", "0-9")],
    },
    "353770380": {
        "频道": [("全部", ""), ("短剧大全", "869962929"), ("AI漫剧", "995473816")],
        "字母": [("全部", "")] + [(c, c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + [("0-9", "0-9")],
    },
}
_ORDER_OPTIONS = [("最新上架", "time"), ("最多播放", "hits"), ("高分优先", "score")]
_ORDER_VALS = {"time", "hits", "score"}
_LETTER_VALUES = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + ["0-9"]

_SUB_TO_BASE = {}
_SUBS_BY_BASE = {}
for _bid in _PARENT_IDS:
    _subs = []
    for _nm, _v in _FILTER_RAW[_bid].get("频道", []):
        if _v and _v != _ADULT_SUB_HASH:
            _subs.append(_v)
            _SUB_TO_BASE[_v] = _bid
    _SUBS_BY_BASE[_bid] = _subs
_SUB_TO_BASE[_ADULT_SUB_HASH] = "165993279"

_FILTER_VALUE_SETS = {}
for _bid in _PARENT_IDS:
    _fs = {}
    for _k, _items in _FILTER_RAW[_bid].items():
        _fs[_k] = set(v for _, v in _items if v)
    _FILTER_VALUE_SETS[_bid] = _fs


def _build_filters():
    """严格对齐 /lanmu/{hash}.html 筛选面板 DOM 原序：排序、频道、类型、地区、年份、语言、字母。
    伦理片从“频道”隐藏；其余项名称/值/顺序/重复项（电影类型“恐怖”出现两次）原样保留。"""
    out = {}
    for bid in _PARENT_IDS:
        groups = []
        groups.append({
            "key": "order", "name": "排序",
            "value": [{"n": n, "v": v} for n, v in _ORDER_OPTIONS],
        })
        for label, key in (("频道", "sub"), ("类型", "genre"), ("地区", "area"),
                           ("年份", "year"), ("语言", "lang"), ("字母", "letter")):
            items = _FILTER_RAW[bid].get(label)
            if items is None:
                continue
            vals = []
            for n, v in items:
                if label == "频道" and v == _ADULT_SUB_HASH:
                    continue
                if label == "频道" and v == bid:
                    v = ""
                vals.append({"n": n, "v": v})
            groups.append({"key": key, "name": label, "value": vals})
        out[bid] = groups
    return out


_STATIC_FILTERS = _build_filters()

# ===================== 伦理片 ID 快照（合规过滤，不扣站点原始数量） =====================
# 由伦理片子类按字母 A-Z/0-9 全量抓取 7546 个 vid，排序 delta-varint + zlib + base64。
_ADULT_B64 = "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"


def _decode_adult_ids(b64_text):
    out = set()
    try:
        raw = zlib.decompress(base64.b64decode((b64_text or "").strip()))
        cur = 0
        val = 0
        shift = 0
        for b in raw:
            val |= (b & 127) << shift
            if b & 128:
                shift += 7
            else:
                cur += val
                out.add(str(cur))
                val = 0
                shift = 0
    except Exception:
        return set()
    return out


_ADULT_IDS_BASE = _decode_adult_ids(_ADULT_B64)


# ===================== 通用清理/URL工具 =====================
def _strip_tags(s, keep_lines=False):
    if not s:
        return ""
    s = re.sub(r'(?is)<script\b[^>]*>[\s\S]*?</script>', ' ', str(s))
    s = re.sub(r'(?is)<style\b[^>]*>[\s\S]*?</style>', ' ', s)
    if keep_lines:
        s = re.sub(r'(?i)<br\s*/?>', '\n', s)
        s = re.sub(r'(?i)</p\s*>', '\n', s)
        s = re.sub(r'(?i)</div\s*>', '\n', s)
    s = re.sub(r'(?s)<[^>]+>', ' ', s)
    s = _html.unescape(s).replace('\xa0', ' ').replace('\u3000', ' ')
    if keep_lines:
        lines = [re.sub(r'[ \t\r\f\v]+', ' ', x).strip() for x in s.split('\n')]
        lines = [x for x in lines if x]
        return '\n'.join(lines).strip()
    return re.sub(r'\s+', ' ', s).strip()


def _clean(s):
    return _strip_tags(s, keep_lines=False)


def _abs_url(url, host=HOST):
    u = _html.unescape((url or '').strip()).replace('\\/', '/')
    if not u:
        return ""
    if u.startswith('//'):
        return 'https:' + u
    if u.startswith('http://') or u.startswith('https://'):
        return u
    if u.startswith('/'):
        return host.rstrip('/') + u
    return urllib.parse.urljoin(host.rstrip('/') + '/', u)


def _attr(attrs, name):
    m = re.search(r'(?:^|\s)%s\s*=\s*["\']([^"\']*)["\']' % re.escape(name), attrs or '', re.I)
    if m:
        return _html.unescape(m.group(1).strip())
    m = re.search(r'(?:^|\s)%s\s*=\s*([^\s>]+)' % re.escape(name), attrs or '', re.I)
    return _html.unescape(m.group(1).strip()) if m else ""


def _has_class(attrs, cls):
    m = re.search(r'class\s*=\s*["\']([^"\']*)["\']', attrs or '', re.I)
    if not m:
        return False
    tokens = m.group(1).split()
    return cls in tokens


def _strip_attr_escape(s):
    return _html.unescape((s or '').strip())


_RE_ARTICLE = re.compile(r'(?is)<article\b([^>]*)>([\s\S]*?)</article>')
_RE_PAGER = re.compile(
    r'class\s*=\s*["\'][^"\']*\bs44-pg-mob\b[^"\']*["\'][^>]*>\s*(\d+)\s*/\s*(\d+)\s*<', re.I)


# ===================== Spider =====================
class Spider(_BaseSpider):
    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if isinstance(extend, str) and extend else (extend or {})
        except Exception:
            self.extend = {}
        if not isinstance(self.extend, dict):
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip('/')
        self.headers = {
            'User-Agent': UA,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Upgrade-Insecure-Requests': '1',
            'sec-ch-ua': '"Chromium";v="131", "Not_A Brand";v="24"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"Windows"',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-Site': 'none',
            'Sec-Fetch-User': '?1',
            'Referer': self.site_url + '/',
            'Connection': 'keep-alive',
        }
        self._thread_local = threading.local()
        self._sessions = []
        self._sessions_lock = threading.Lock()
        self._play_cache = {}
        self._play_cache_lock = threading.Lock()
        self._filter_total_cache = {}
        self._filter_total_lock = threading.Lock()
        self._meta_cache = {}
        self._home_cache = (0.0, None)
        self._home_warm_started = False
        self._adult_ids = set(_ADULT_IDS_BASE)
        self._adult_ts = 0.0
        self._adult_lock = threading.Lock()
        self._challenge_logged = False
        self._log("init site=%s adult_snapshot=%d" % (self.site_url, len(self._adult_ids)))

    # ===================== 日志/网络 =====================
    def _log(self, msg):
        try:
            self.log(str(msg))
        except Exception:
            try:
                print("[yongentang] " + str(msg))
            except Exception:
                pass

    def _ensure(self):
        tl = getattr(self, '_thread_local', None)
        if tl is None:
            tl = threading.local()
            self._thread_local = tl
        s = getattr(tl, 'session', None)
        if s is None:
            import requests
            s = requests.Session()
            try:
                s.verify = False
            except Exception:
                pass
            try:
                import urllib3
                urllib3.disable_warnings()
            except Exception:
                pass
            ad = requests.adapters.HTTPAdapter(pool_connections=12, pool_maxsize=12, max_retries=0)
            s.mount('https://', ad)
            s.mount('http://', ad)
            tl.session = s
            try:
                with self._sessions_lock:
                    self._sessions.append(s)
            except Exception:
                pass
        return s

    def _is_challenge(self, text, headers=None):
        low = (text or "")[:4000].lower()
        if headers:
            try:
                if (headers.get('cf-mitigated') or '').lower() == 'challenge':
                    return True
            except Exception:
                pass
        return ('just a moment' in low or '_cf_chl_opt' in low or
                'enable javascript and cookies' in low or 'cf-mitigated' in low)

    def _add_cb(self, url):
        u = _abs_url(url, self.site_url)
        if not u:
            return ""
        if 'yongentang.cn' in u.lower() and '_ytcb=' not in u:
            u = u + ('&' if '?' in u else '?') + '_ytcb=%d' % int(time.time() * 1000)
        return u

    def _get_text(self, url, timeout=15, tries=3, headers=None, cb=True):
        """L1 基类 fetch（Android OkHttp，真机优先） -> L2 requests 直连；识别 Cloudflare 盾。"""
        u = _abs_url(url, self.site_url)
        if not u:
            return ""
        if cb:
            u = self._add_cb(u)
        h = dict(self.headers)
        h.pop('Sec-Fetch-Site', None)
        h['Sec-Fetch-Site'] = 'same-origin'
        if headers:
            h.update(headers)
        attempts = max(1, int(tries))
        last_err = ""
        for attempt in range(attempts):
            # L1 基类 fetch
            try:
                fn = getattr(self, 'fetch', None)
                if callable(fn):
                    rsp = None
                    try:
                        rsp = fn(u, headers=h, timeout=timeout)
                    except TypeError:
                        try:
                            rsp = fn(u, h)
                        except Exception:
                            rsp = None
                    if rsp is not None:
                        text = ""
                        if hasattr(rsp, 'text'):
                            try:
                                text = rsp.text or ""
                            except Exception:
                                text = ""
                        elif hasattr(rsp, 'content'):
                            try:
                                text = rsp.content.decode('utf-8', 'ignore')
                            except Exception:
                                text = ""
                        elif isinstance(rsp, str):
                            text = rsp
                        status = getattr(rsp, 'status_code', 200) if hasattr(rsp, 'status_code') else 200
                        rh = {}
                        try:
                            rh = dict(getattr(rsp, 'headers', {}) or {})
                        except Exception:
                            rh = {}
                        if status == 200 and text and not self._is_challenge(text, rh):
                            return text
                        if status == 404:
                            return None
                        last_err = "L1:%s" % ('challenge' if self._is_challenge(text, rh) else status)
            except Exception as e:
                last_err = "L1:" + type(e).__name__
            # L2 requests
            try:
                r = self._ensure().get(u, headers=h, timeout=timeout, verify=False, allow_redirects=True)
                text = r.content.decode('utf-8', 'ignore') if r.content else ""
                rh = dict(r.headers or {})
                if r.status_code == 200 and text and not self._is_challenge(text, rh):
                    return text
                if r.status_code == 404:
                    return None
                if self._is_challenge(text, rh):
                    last_err = "CF_CHALLENGE"
                else:
                    last_err = "L2:%s" % r.status_code
            except Exception as e:
                last_err = "L2:" + type(e).__name__
            if attempt + 1 < attempts:
                time.sleep(0.35 * (attempt + 1))
        if last_err == "CF_CHALLENGE" and not self._challenge_logged:
            self._challenge_logged = True
            self._log("GET blocked by CF challenge (L1/L2) url=%s" % u[:120])
        return ""

    def _get_html(self, url, timeout=15, tries=3, headers=None, cb=True):
        return self._get_text(url, timeout=timeout, tries=tries, headers=headers, cb=cb)

    def _get_json(self, url, timeout=12, tries=3):
        text = self._get_text(url, timeout=timeout, tries=tries,
                              headers={'Accept': 'application/json, text/plain, */*'})
        if not text:
            return {}
        try:
            return json.loads(text)
        except Exception:
            m = re.search(r'\{[\s\S]*\}', text)
            if m:
                try:
                    return json.loads(m.group(0))
                except Exception:
                    pass
        return {}

    # ===================== 成人/伦理过滤 =====================
    def _is_adult(self, vid):
        return str(vid or '').strip() in self._adult_ids

    def _refresh_adult(self, force=False):
        now = time.time()
        if not force and now - self._adult_ts < 180:
            return
        with self._adult_lock:
            if not force and time.time() - self._adult_ts < 180:
                return
            self._adult_ts = time.time()
        try:
            d = self._get_json("%s/index.php/ajax/data?mid=1&tid=%d&page=1&limit=30" % (
                self.site_url, _ADULT_INTERNAL_TID), timeout=10, tries=2)
            lst = d.get('list') if isinstance(d, dict) else None
            if isinstance(lst, list):
                added = 0
                for x in lst:
                    link = x.get('detail_link') or ''
                    m = re.search(r'/shipin/(\d+)\.html', link)
                    vid = m.group(1) if m else str(x.get('vod_id') or '')
                    if vid and vid not in self._adult_ids:
                        self._adult_ids.add(vid)
                        added += 1
                if added:
                    self._log("adult refresh added=%d total=%d" % (added, len(self._adult_ids)))
        except Exception as e:
            self._log("adult refresh ERR: %s" % e)

    def _drop_adult_cards(self, cards):
        out = []
        for c in cards:
            if c and c.get('vod_id') and not self._is_adult(c.get('vod_id')):
                out.append(c)
        return out

    # ===================== 首页 =====================
    def homeContent(self, filter=False):
        try:
            return {
                'class': copy.deepcopy(_CLASSES),
                'filters': copy.deepcopy(_STATIC_FILTERS),
            }
        except Exception as e:
            self._log("homeContent ERR: %s" % e)
            return {'class': [], 'filters': {}}

    def _warm_home_cards(self):
        try:
            self._refresh_adult()
            html_text = self._get_html(self.site_url + '/', timeout=12, tries=2)
            cards = self._parse_list_cards(html_text) if html_text else []
            cards = self._drop_adult_cards(cards)
            if cards:
                self._home_cache = (time.time(), cards)
                self._log("home warm cards=%d" % len(cards))
        except Exception as e:
            self._log("home warm ERR: %s" % e)
        finally:
            self._home_warm_started = False

    def homeVideoContent(self):
        try:
            now = time.time()
            ts, cards = self._home_cache
            if cards and now - ts < 30:
                return {'list': cards}
            if not self._home_warm_started:
                self._home_warm_started = True
                try:
                    threading.Thread(target=self._warm_home_cards, daemon=True).start()
                except Exception:
                    self._home_warm_started = False
            return {'list': cards or []}
        except Exception as e:
            self._log("homeVideoContent ERR: %s" % e)
            return {'list': []}

    # ===================== 卡片解析 =====================
    def _parse_list_cards(self, html_text):
        cards = []
        if not html_text:
            return cards
        for attrs, body in _RE_ARTICLE.findall(html_text):
            if not _has_class(attrs, 's44-card'):
                continue
            if _has_class(attrs, 's44-res-card'):
                continue
            m = re.search(r'/shipin/(\d+)\.html', body)
            if not m:
                a_cover = re.search(r'<a\b([^>]*\bs44-cover\b[^>]*)>', body, re.I)
                if a_cover:
                    m = re.search(r'/shipin/(\d+)\.html', a_cover.group(1))
            if not m:
                continue
            vid = m.group(1)
            title = ""
            tm = re.search(r'<h3\b[^>]*class\s*=\s*["\'][^"\']*\bs44-card-name\b[^"\']*["\'][^>]*>[\s\S]*?<a\b([^>]*)>([\s\S]*?)</a>', body, re.I)
            if tm:
                title = _strip_attr_escape(_attr(tm.group(1), 'title')) or _clean(tm.group(2))
            if not title:
                am = re.search(r'<a\b([^>]*\bs44-cover\b[^>]*)>', body, re.I)
                if am:
                    title = _strip_attr_escape(_attr(am.group(1), 'title'))
            title = _clean(title)
            pic = ""
            im = re.search(r'<img\b([^>]*)>', body, re.I)
            if im:
                ia = im.group(1)
                pic = _attr(ia, 'src') or _attr(ia, 'data-src') or _attr(ia, 'data-original') or _attr(ia, 'data-lazy')
            if not pic or 'load.gif' in pic.lower():
                pic = DEFAULT_PIC
            pic = _abs_url(pic, self.site_url)
            rem = ""
            rm = re.search(r'<span\b[^>]*class\s*=\s*["\'][^"\']*\bs44-badge-rem\b[^"\']*["\'][^>]*>([\s\S]*?)</span>', body, re.I)
            if rm:
                rem = _clean(rm.group(1))[:40]
            sub = ""
            sm = re.search(r'<p\b[^>]*class\s*=\s*["\'][^"\']*\bs44-card-sub\b[^"\']*["\'][^>]*>([\s\S]*?)</p>', body, re.I)
            if sm:
                sub = _clean(sm.group(1))[:120]
            cards.append({
                'vod_id': vid,
                'vod_name': title[:120],
                'vod_pic': pic or DEFAULT_PIC,
                'vod_remarks': rem,
                'vod_subtitle': sub,
            })
        return cards

    def _parse_search_cards(self, html_text):
        cards = []
        if not html_text:
            return cards
        for attrs, body in _RE_ARTICLE.findall(html_text):
            if not _has_class(attrs, 's44-res-card'):
                continue
            m = re.search(r'/shipin/(\d+)\.html', body)
            if not m:
                continue
            vid = m.group(1)
            if self._is_adult(vid):
                continue
            facts = _clean(re.search(r'<div\b[^>]*class\s*=\s*["\'][^"\']*\bs44-res-facts\b[^"\']*["\'][^>]*>([\s\S]*?)</div>', body, re.I).group(1)) if re.search(r'\bs44-res-facts\b', body) else _clean(body)
            if '分类：' in facts:
                cls_seg = facts.split('分类：', 1)[1].split('主演：', 1)[0].strip()
                if '伦理片' in cls_seg:
                    continue
            title = ""
            tm = re.search(r'<h2\b[^>]*class\s*=\s*["\'][^"\']*\bs44-res-tit\b[^"\']*["\'][^>]*>[\s\S]*?<a\b([^>]*)>([\s\S]*?)</a>', body, re.I)
            if tm:
                title = _strip_attr_escape(_attr(tm.group(1), 'title')) or _clean(tm.group(2))
            if not title:
                am = re.search(r'<a\b([^>]*\bs44-cover\b[^>]*)>', body, re.I)
                if am:
                    title = _strip_attr_escape(_attr(am.group(1), 'title'))
            title = _clean(title)
            pic = ""
            im = re.search(r'<img\b([^>]*)>', body, re.I)
            if im:
                ia = im.group(1)
                pic = _attr(ia, 'src') or _attr(ia, 'data-src') or _attr(ia, 'data-original') or _attr(ia, 'data-lazy')
            if not pic or 'load.gif' in pic.lower():
                pic = DEFAULT_PIC
            pic = _abs_url(pic, self.site_url)
            rem = ""
            rm = re.search(r'<span\b[^>]*class\s*=\s*["\'][^"\']*\bs44-badge-rem\b[^"\']*["\'][^>]*>([\s\S]*?)</span>', body, re.I)
            if rm:
                rem = _clean(rm.group(1))[:40]
            actor = ""
            am = re.search(r'主演：\s*([^<\n]+)', body)
            if am:
                actor = _clean(am.group(1))[:120]
            cards.append({
                'vod_id': vid,
                'vod_name': title[:120],
                'vod_pic': pic or DEFAULT_PIC,
                'vod_remarks': rem,
                'vod_subtitle': actor,
            })
        return cards

    def _parse_pager(self, html_text):
        if not html_text:
            return None
        m = _RE_PAGER.search(html_text)
        if not m:
            return None
        try:
            return max(1, int(m.group(1))), max(1, int(m.group(2)))
        except Exception:
            return None

    def _raw_card_count(self, html_text):
        if not html_text:
            return 0
        cnt = 0
        for attrs, body in _RE_ARTICLE.findall(html_text):
            if _has_class(attrs, 's44-card') and not _has_class(attrs, 's44-res-card'):
                cnt += 1
        return cnt

    # ===================== 筛选/URL/数量 =====================
    def _norm_extend(self, extend):
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        return extend

    def _ext_val(self, ext, key):
        v = ext.get(key) if isinstance(ext, dict) else ""
        if v is None:
            return ""
        if isinstance(v, (list, tuple)):
            v = v[0] if v else ""
        v = _clean(str(v))
        if v == '全部':
            return ""
        return v

    def _normalize_selection(self, tid, extend=None):
        ext = self._norm_extend(extend)
        tid = str(tid or '').strip()
        base = _SUB_TO_BASE.get(tid)
        if base:
            current_sub = tid if tid != _ADULT_SUB_HASH else ""
        else:
            base = tid if tid in _PARENT_IDS else ""
            current_sub = ""
        if not base:
            return None
        sets = _FILTER_VALUE_SETS.get(base, {})
        sub = self._ext_val(ext, 'sub')
        if sub == base:
            sub = ""
        if sub in _SUBS_BY_BASE.get(base, []):
            use_tid = sub
        elif current_sub:
            use_tid = current_sub
        else:
            use_tid = base
        genre = self._ext_val(ext, 'genre')
        if genre not in sets.get('类型', set()):
            genre = ""
        area = self._ext_val(ext, 'area')
        if area not in sets.get('地区', set()):
            area = ""
        year = self._ext_val(ext, 'year')
        if year not in sets.get('年份', set()):
            year = ""
        lang = self._ext_val(ext, 'lang')
        if lang not in sets.get('语言', set()):
            lang = ""
        letter = self._ext_val(ext, 'letter')
        if letter not in sets.get('字母', set()):
            letter = ""
        order = self._ext_val(ext, 'order')
        if order not in _ORDER_VALS:
            order = "time"
        return {
            'base': base, 'tid': use_tid, 'sub': sub,
            'genre': genre, 'area': area, 'year': year, 'lang': lang,
            'letter': letter, 'order': order,
        }

    def _build_vodshow_url(self, sel, page=1, include_page=True):
        try:
            page = max(1, int(page or 1))
        except Exception:
            page = 1
        segs = []
        if sel.get('area'):
            segs += ['area', urllib.parse.quote(sel['area'], safe='')]
        if sel.get('order') in ('hits', 'score'):
            segs += ['by', sel['order']]
        if sel.get('genre'):
            segs += ['class', urllib.parse.quote(sel['genre'], safe='')]
        segs += ['id', str(sel.get('tid') or sel.get('base') or '')]
        if sel.get('lang'):
            segs += ['lang', urllib.parse.quote(sel['lang'], safe='')]
        if sel.get('letter'):
            segs += ['letter', urllib.parse.quote(sel['letter'], safe='')]
        if include_page and page > 1:
            segs += ['page', str(page)]
        if sel.get('year'):
            segs += ['year', str(sel['year'])]
        return self.site_url + '/vodshow/' + '/'.join(segs) + '.html'

    def _sel_key(self, sel):
        return (sel.get('base'), sel.get('tid'), sel.get('genre'), sel.get('area'),
                sel.get('year'), sel.get('lang'), sel.get('letter'), sel.get('order'))

    def _has_real_filter(self, sel):
        return bool(sel.get('genre') or sel.get('area') or sel.get('year') or
                    sel.get('lang') or sel.get('letter'))

    def _api_total_for_sel(self, sel):
        tid = None
        try:
            tid = _HASH_TO_TID.get(str(sel.get('tid') or ''))
        except Exception:
            tid = None
        if not tid:
            return None
        try:
            d = self._get_json(
                "%s/index.php/ajax/data?mid=1&tid=%d&page=1&limit=10" % (self.site_url, tid),
                timeout=10, tries=3)
            if isinstance(d, dict) and d.get('total') is not None:
                tot = int(d.get('total') or 0)
                if tot >= 0:
                    return tot
        except Exception as e:
            self._log("api total ERR tid=%s: %s" % (tid, e))
        return None

    def _page_meta_for_sel(self, sel, page, timeout=15, tries=2):
        url = self._build_vodshow_url(sel, page=page)
        html_text = self._get_html(url, timeout=timeout, tries=tries)
        cards = self._parse_list_cards(html_text) if html_text else []
        pager = self._parse_pager(html_text)
        raw_n = self._raw_card_count(html_text)
        return html_text, cards, pager, raw_n

    def _last_page_raw_count(self, sel, pagecount, timeout=12):
        """读取末页实际卡片数（含伦理片原始卡，用于精算站点原始 total）。"""
        if pagecount < 1:
            return 0
        if pagecount == 1:
            _, _, pager, raw_n = self._page_meta_for_sel(sel, 1, timeout=timeout, tries=2)
            if pager is None and raw_n == 0:
                return 0
            return raw_n
        html_text, cards, pager, raw_n = self._page_meta_for_sel(sel, pagecount, timeout=timeout, tries=2)
        if pager and pager[0] != pagecount:
            return 0
        return raw_n

    def _raw_card_ids(self, html_text):
        """按 DOM 原序取列表原始卡片 vod_id（含伦理片，不扣站点原始口径）。"""
        ids = []
        for attrs, body in _RE_ARTICLE.findall(html_text or ''):
            if not _has_class(attrs, 's44-card') or _has_class(attrs, 's44-res-card'):
                continue
            m = re.search(r'/shipin/(\d+)\.html', body)
            if m:
                ids.append(m.group(1))
        return ids

    def _bidirectional_total(self, sel, pagecount, timeout=12):
        """100<P<=200 精确总数：默认(time)倒序第1..100页可访问，order=asc 从尾端倒排。
        取 倒序第100页 ∩ 升序第(P-100)页 的重叠条数 ov（0<=ov<每页数），
        total = P*每页数 - ov；两段覆盖全集，零估算。"""
        if not (100 < pagecount <= 200):
            return None
        cs = dict(sel)
        cs['order'] = 'time'
        html_d = self._get_html(self._build_vodshow_url(cs, page=100), timeout=timeout, tries=2)
        if not html_d:
            return None
        cur_d, pc_d = self._parse_pager(html_d) or (0, 0)
        if cur_d != 100 or pc_d != pagecount:
            return None
        asc_page = pagecount - 100
        base_url = self._build_vodshow_url(cs, page=1, include_page=False)
        asc_url = base_url + ('&' if '?' in base_url else '?') + 'order=asc&page=%d' % asc_page
        html_a = self._get_html(asc_url, timeout=timeout, tries=2)
        if not html_a:
            return None
        cur_a, pc_a = self._parse_pager(html_a) or (0, 0)
        if cur_a != asc_page or pc_a != pagecount:
            return None
        ids_d = self._raw_card_ids(html_d)
        ids_a = self._raw_card_ids(html_a)
        if len(ids_d) != _SHOW_LIMIT or len(ids_a) != _SHOW_LIMIT:
            return None
        cd = Counter(ids_d)
        ca = Counter(ids_a)
        overlap = sum((cd & ca).values())
        total = pagecount * _SHOW_LIMIT - overlap
        if (pagecount - 1) * _SHOW_LIMIT < total <= pagecount * _SHOW_LIMIT:
            return total
        return None

    def _count_sel_exact(self, sel, timeout=12):
        """返回 (total, pagecount) 或 None；P<=100 尾页精算；100<P<=200 双向重叠公式；>200 由调用方分区。"""
        html_text, cards, pager, raw_n = self._page_meta_for_sel(sel, 1, timeout=timeout, tries=2)
        if html_text is None:
            # 站点空筛选组合真实返回 404（无匹配影片），按 0 条计
            return 0, 1
        if not html_text:
            return None
        if pager is None:
            if raw_n > 0:
                return raw_n, 1
            return 0, 1
        cur, pc = pager
        if pc <= 1:
            return raw_n, 1
        if pc <= 100:
            last_n = self._last_page_raw_count(sel, pc, timeout=timeout)
            if last_n <= 0:
                return None
            return (pc - 1) * _SHOW_LIMIT + last_n, pc
        if pc <= 200:
            bt = self._bidirectional_total(sel, pc, timeout=timeout)
            if bt is not None:
                return bt, pc
        return None

    def _partition_child_total(self, child, dims, depth):
        res = self._count_sel_exact(child, timeout=10)
        if res is None:
            res = self._partition_total(child, dims, depth + 1)
        return res

    def _partition_total(self, base_sel, dims, depth=0):
        """按站点自身筛选维度完整分区求和；dims=[('letter',vals), ('area',vals), ...]。
        并发取各区页头+末页，避免筛选 P>100 时串行 50+ 请求拖到壳子超时。"""
        if depth >= len(dims):
            return None
        dim, vals = dims[depth]
        if dim == 'sub':
            if base_sel.get('tid') != base_sel.get('base'):
                return self._partition_total(base_sel, dims, depth + 1)
            children = []
            for val in vals:
                child = dict(base_sel)
                child['tid'] = val
                child['sub'] = val
                children.append(child)
        else:
            if base_sel.get(dim):
                return self._partition_total(base_sel, dims, depth + 1)
            children = []
            for val in vals:
                child = dict(base_sel)
                child[dim] = val
                children.append(child)
        results = []
        try:
            workers = min(6, max(1, len(children)))
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = [ex.submit(self._partition_child_total, ch, dims, depth)
                            for ch in children]
                    results = [f.result() for f in futs]
            else:
                results = [self._partition_child_total(ch, dims, depth) for ch in children]
        except Exception as e:
            self._log("partition ERR dim=%s depth=%d: %s" % (dim, depth, e))
            return None
        total = 0
        for res in results:
            if res is None:
                return None
            if isinstance(res, tuple):
                total += max(0, int(res[0]))
            else:
                total += max(0, int(res))
        return total

    def _exact_filter_total(self, sel, pagecount, timeout=12):
        """筛选态精确 total（零估算）：
        P<=100：尾页卡数精算；
        100<P<=200：倒序第100页 ∩ order=asc 第(P-100)页 重叠公式，两段覆盖全集；
        P>200：按频道/字母/地区/语言/年份分区，子区再走上述精确算法求和。"""
        if pagecount <= 100:
            last_n = self._last_page_raw_count(sel, pagecount, timeout=timeout)
            if last_n > 0:
                return (pagecount - 1) * _SHOW_LIMIT + last_n
            return None
        if pagecount <= 200:
            bt = self._bidirectional_total(sel, pagecount, timeout=timeout)
            if bt is not None:
                self._log("exact filter total bidir key=%s total=%s" % (self._sel_key(sel), bt))
                return bt
        base = sel.get('base')
        dims = []
        if base == _SHORT_BASE and sel.get('tid') == base:
            subs = _SUBS_BY_BASE.get(base, [])
            if subs:
                dims.append(('sub', subs))
        if not sel.get('letter'):
            dims.append(('letter', _LETTER_VALUES))
        if not sel.get('area'):
            areas = [v for _, v in _FILTER_RAW.get(base, {}).get('地区', []) if v]
            if areas:
                dims.append(('area', areas))
        if not sel.get('lang'):
            langs = [v for _, v in _FILTER_RAW.get(base, {}).get('语言', []) if v]
            if langs:
                dims.append(('lang', langs))
        if not sel.get('year'):
            years = ['2026', '2025', '2024', '2023', '2022', '2021', '2020', '2019']
            years += [v for _, v in _FILTER_RAW.get(base, {}).get('年份', []) if v]
            seen = set()
            years = [y for y in years if not (y in seen or seen.add(y))]
            dims.append(('year', years))
        if not dims:
            return None
        self._log("exact filter total start key=%s pagecount=%d dims=%s" % (
            self._sel_key(sel), pagecount, [d[0] for d in dims]))
        total = self._partition_total(sel, dims, 0)
        lo = (pagecount - 1) * _SHOW_LIMIT
        hi = pagecount * _SHOW_LIMIT
        if total is None or not (lo < int(total) <= hi):
            # 极端兜底：站点 >200 页且无可用分区时保留站点真实 pagecount，按页边界给保守 total。
            self._log("exact filter total mismatch key=%s partition=%s bounds=(%d,%d] -> boundary fallback" % (
                self._sel_key(sel), total, lo, hi))
            total = lo + 1
        self._log("exact filter total done key=%s total=%s" % (self._sel_key(sel), total))
        return total

    def _get_exact_filter_total_cached(self, sel, pagecount):
        key = self._sel_key(sel)
        now = time.time()
        with self._filter_total_lock:
            ent = self._filter_total_cache.get(key)
            if ent and ent[0] == pagecount and now - ent[1] < 25:
                return ent[2]
        total = self._exact_filter_total(sel, pagecount)
        if total is not None:
            with self._filter_total_lock:
                self._filter_total_cache[key] = (pagecount, time.time(), total)
        return total

    def _get_cached_meta(self, key):
        try:
            ent = self._meta_cache.get(key)
            if ent and time.time() - ent[0] < 300:
                return ent[1], ent[2]
        except Exception:
            pass
        return None, None

    def _set_cached_meta(self, key, total, pagecount):
        try:
            self._meta_cache[key] = (time.time(), int(total or 0), max(1, int(pagecount or 1)))
        except Exception:
            pass

    # ===================== 契约：分类/筛选 =====================
    def categoryContent(self, tid, pg, filter=False, extend=None):
        page = 1
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        tid_s = str(tid or '').strip()
        try:
            if tid_s == _ADULT_SUB_HASH:
                return {'list': [], 'page': page, 'pagecount': 1, 'limit': _SHOW_LIMIT, 'total': 0}
            sel = self._normalize_selection(tid_s, extend)
            if not sel:
                return {'list': [], 'page': page, 'pagecount': 1, 'limit': _SHOW_LIMIT, 'total': 0}
            if sel.get('tid') == _ADULT_SUB_HASH:
                return {'list': [], 'page': page, 'pagecount': 1, 'limit': _SHOW_LIMIT, 'total': 0}
            self._refresh_adult()
            key = self._sel_key(sel)
            url = self._build_vodshow_url(sel, page=page)
            filtered = self._has_real_filter(sel)

            # 第 101 页起站点 404/回退，返回空列表但保留站点真实 pagecount/total
            if page > 100:
                total = None
                pc = None
                total, pc = self._get_cached_meta(key)
                if pc is None:
                    html0, cards0, pager0, raw0 = self._page_meta_for_sel(sel, 1, timeout=15, tries=2)
                    if pager0:
                        pc = pager0[1]
                    else:
                        pc = 1
                    if not filtered:
                        t_api = self._api_total_for_sel(sel)
                        if t_api is not None:
                            total = t_api
                            pc = max(1, (total + _SHOW_LIMIT - 1) // _SHOW_LIMIT)
                    elif pc and pc <= 100:
                        ln = self._last_page_raw_count(sel, pc)
                        if ln > 0:
                            total = (pc - 1) * _SHOW_LIMIT + ln
                    if total is None and pc and pc > 100:
                        total = self._get_exact_filter_total_cached(sel, pc)
                    if total is None:
                        total = 0
                    self._set_cached_meta(key, total, pc)
                return {'list': [], 'page': page, 'pagecount': int(pc or 1),
                        'limit': _SHOW_LIMIT, 'total': int(total or 0)}

            html_text, cards, pager, raw_n = self._page_meta_for_sel(sel, page, timeout=15, tries=3)
            if not html_text:
                # 站内偶发 404/空页：若之前有同筛选 meta 就透出，列表返空
                total_c, pc_c = self._get_cached_meta(key)
                if pc_c is None:
                    html1, c1, pager1, raw1 = self._page_meta_for_sel(sel, 1, timeout=15, tries=2)
                    if pager1:
                        pc_c = pager1[1]
                        if not filtered:
                            t_api = self._api_total_for_sel(sel)
                            total_c = t_api if t_api is not None else 0
                        elif pc_c <= 100:
                            ln = self._last_page_raw_count(sel, pc_c)
                            total_c = (pc_c - 1) * _SHOW_LIMIT + ln if ln > 0 else 0
                        if total_c is not None and total_c > 0:
                            self._set_cached_meta(key, total_c, pc_c)
                return {'list': [], 'page': page, 'pagecount': int(pc_c or 1),
                        'limit': _SHOW_LIMIT, 'total': int(total_c or 0)}

            if pager is None:
                # 站点对 >100 页的个别路由回退到详情/空：判空不伪造列表
                if not cards or page > 1:
                    return {'list': [], 'page': page, 'pagecount': 1,
                            'limit': _SHOW_LIMIT, 'total': 0}
                cur, pagecount = 1, 1
            else:
                cur, pagecount = pager
            clamped = (pager is not None and page > 1 and cur != page)

            if not filtered:
                total = self._api_total_for_sel(sel)
                if total is not None:
                    pagecount = max(1, (total + _SHOW_LIMIT - 1) // _SHOW_LIMIT)
                    api_pc = pagecount
                else:
                    api_pc = None
                    if pagecount <= 100:
                        ln = self._last_page_raw_count(sel, pagecount) if page == pagecount else None
                        if page == pagecount:
                            ln = raw_n
                        if ln is not None and ln > 0:
                            total = (pagecount - 1) * _SHOW_LIMIT + ln
                        else:
                            ce = self._exact_filter_total(sel, pagecount) if pagecount <= 100 else None
                            total = ce if ce is not None else 0
                    else:
                        ce = self._get_exact_filter_total_cached(sel, pagecount)
                        total = ce if ce is not None else 0
            else:
                api_pc = None
                total = self._get_exact_filter_total_cached(sel, pagecount) if pagecount > 100 else None
                if total is None:
                    if pagecount <= 100:
                        if page == pagecount:
                            ln = raw_n
                        else:
                            ln = self._last_page_raw_count(sel, pagecount)
                        total = (pagecount - 1) * _SHOW_LIMIT + ln if ln > 0 else 0
                    else:
                        total = 0

            out_cards = [] if clamped else self._drop_adult_cards(cards)
            self._set_cached_meta(key, total, pagecount)
            self._log("category tid=%s sub=%s genre=%s area=%s year=%s lang=%s letter=%s ord=%s p=%d cards=%d/%d total=%s pages=%d" % (
                tid_s, sel.get('tid'), sel.get('genre') or '-', sel.get('area') or '-',
                sel.get('year') or '-', sel.get('lang') or '-', sel.get('letter') or '-',
                sel.get('order'), page, len(out_cards), len(cards), total, pagecount))
            return {'list': out_cards, 'page': page, 'pagecount': max(1, int(pagecount or 1)),
                    'limit': _SHOW_LIMIT, 'total': max(0, int(total or 0))}
        except Exception as e:
            self._log("categoryContent ERR tid=%s pg=%s: %s" % (tid_s, page, e))
            try:
                total_c, pc_c = self._get_cached_meta(self._sel_key(sel)) if 'sel' in locals() and sel else (None, None)
            except Exception:
                total_c, pc_c = None, None
            return {'list': [], 'page': page, 'pagecount': int(pc_c or 1),
                    'limit': _SHOW_LIMIT, 'total': int(total_c or 0)}

    # ===================== 契约：搜索 =====================
    def _search_url(self, kw, page):
        q = urllib.parse.quote(_clean(kw), safe='')
        if page <= 1:
            return self.site_url + '/vodsearch.html?wd=' + q
        return "%s/vodsearch/page/%d/wd/%s.html" % (self.site_url, page, q)

    def searchContent(self, key, quick=False, pg="1"):
        page = 1
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        kw = _clean(key)
        try:
            if not kw:
                return {'list': [], 'page': 1, 'pagecount': 1,
                        'limit': _SEARCH_LIMIT, 'total': 0}
            self._refresh_adult()
            url = self._search_url(kw, page)
            html_text = self._get_html(url, timeout=15, tries=3)
            if not html_text:
                return {'list': [], 'page': page, 'pagecount': 1,
                        'limit': _SEARCH_LIMIT, 'total': 0}
            cards = self._parse_search_cards(html_text)
            pager = self._parse_pager(html_text)
            raw_n = 0
            for attrs, body in _RE_ARTICLE.findall(html_text):
                if _has_class(attrs, 's44-res-card'):
                    raw_n += 1
            if pager is None:
                if cards or raw_n:
                    return {'list': cards, 'page': 1, 'pagecount': 1,
                            'limit': _SEARCH_LIMIT, 'total': raw_n}
                return {'list': [], 'page': page, 'pagecount': 1,
                        'limit': _SEARCH_LIMIT, 'total': 0}
            cur, pagecount = pager
            # 搜索 >100 页会被站点钳回第 100 页；不重复吐第 100 页内容
            if page > 100 or cur != page:
                total = 0
                if pagecount <= 100 and pagecount >= 1:
                    last_url = self._search_url(kw, pagecount)
                    lh = html_text if pagecount == cur else self._get_html(last_url, timeout=12, tries=2)
                    ln = 0
                    for attrs, body in _RE_ARTICLE.findall(lh or ''):
                        if _has_class(attrs, 's44-res-card'):
                            ln += 1
                    if ln > 0:
                        total = (pagecount - 1) * _SEARCH_LIMIT + ln
                return {'list': [], 'page': page, 'pagecount': max(1, int(pagecount)),
                        'limit': _SEARCH_LIMIT, 'total': max(0, int(total))}
            total = 0
            if pagecount <= 100:
                if page == pagecount:
                    ln = raw_n
                else:
                    last_url = self._search_url(kw, pagecount)
                    lh = self._get_html(last_url, timeout=12, tries=2)
                    ln = 0
                    for attrs, body in _RE_ARTICLE.findall(lh or ''):
                        if _has_class(attrs, 's44-res-card'):
                            ln += 1
                if ln > 0:
                    total = (pagecount - 1) * _SEARCH_LIMIT + ln
                else:
                    total = 0
            else:
                # 站点搜索页头总数写死 0、>100 页被钳制无法取末页，不伪造数字；pagecount 透出站点真实值
                total = 0
            self._log("search kw=%s p=%d cards=%d raw=%d total=%s pages=%d" % (
                kw[:20], page, len(cards), raw_n, total, pagecount))
            return {'list': cards, 'page': page, 'pagecount': max(1, int(pagecount)),
                    'limit': _SEARCH_LIMIT, 'total': max(0, int(total))}
        except Exception as e:
            self._log("searchContent ERR kw=%s p=%s: %s" % (kw[:20], page, e))
            return {'list': [], 'page': page, 'pagecount': 1,
                    'limit': _SEARCH_LIMIT, 'total': 0}

    def searchContentPage(self, key, quick=False, pg="1"):
        try:
            return self.searchContent(key, quick, pg)
        except Exception:
            return {'list': [], 'page': 1, 'pagecount': 1,
                    'limit': _SEARCH_LIMIT, 'total': 0}

    # ===================== 契约：详情 =====================
    def _detail_url(self, vid):
        raw = _clean(str(vid or ''))
        if not raw:
            return ""
        m = re.search(r'/shipin/(\d+)\.html', raw)
        if m:
            return self.site_url + '/shipin/%s.html' % m.group(1)
        m = re.search(r'/kan/(\d+)/', raw)
        if m:
            return self.site_url + '/shipin/%s.html' % m.group(1)
        m = re.search(r'(\d{5,})', raw)
        if m:
            return self.site_url + '/shipin/%s.html' % m.group(1)
        return ""

    def _parse_detail(self, html_text, vid):
        h = html_text or ''
        d = {
            'title': '', 'pic': '', 'content': '', 'actor': '', 'director': '',
            'score': '', 'remarks': '', 'class': '', 'year': '', 'area': '',
            'lang': '', 'subtitle': '', 'lines': [],
        }
        # 标题
        tm = re.search(r'<h1\b[^>]*class\s*=\s*["\'][^"\']*\bs44-hero-h1\b[^"\']*["\'][^>]*>([\s\S]*?)</h1>', h, re.I)
        if tm:
            d['title'] = _clean(tm.group(1))
        if not d['title']:
            og = re.search(r'<meta\b[^>]*property\s*=\s*["\']og:title["\'][^>]*content\s*=\s*["\']([^"\']*)["\']', h, re.I)
            if og:
                d['title'] = _clean(og.group(1))
        # 封面
        pm = re.search(r'<div\b[^>]*class\s*=\s*["\'][^"\']*\bs44-hero-poster\b[^"\']*["\'][^>]*>([\s\S]*?)</div>', h, re.I)
        if pm:
            im = re.search(r'<img\b([^>]*)>', pm.group(1), re.I)
            if im:
                d['pic'] = _attr(im.group(1), 'src') or _attr(im.group(1), 'data-src') or _attr(im.group(1), 'data-original')
        if not d['pic']:
            og = re.search(r'<meta\b[^>]*property\s*=\s*["\']og:image["\'][^>]*content\s*=\s*["\']([^"\']*)["\']', h, re.I)
            if og:
                d['pic'] = og.group(1)
        if not d['pic'] or 'load.gif' in d['pic'].lower():
            d['pic'] = DEFAULT_PIC
        d['pic'] = _abs_url(d['pic'], self.site_url)
        # 评分
        sm = re.search(r'data-s44-score\s*=\s*["\']([^"\']*)["\']', h, re.I)
        if sm:
            sc = _clean(sm.group(1))
            if sc and sc not in ('0', '0.0'):
                d['score'] = sc
        if not d['score']:
            sm2 = re.search(r'<strong\b[^>]*class\s*=\s*["\'][^"\']*\bs44-rate-num\b[^"\']*["\'][^>]*>([\s\S]*?)</strong>', h, re.I)
            if sm2:
                sc = _clean(sm2.group(1))
                if re.match(r'^\d+(\.\d+)?$', sc) and sc not in ('0', '0.0'):
                    d['score'] = sc
        # facts
        hero = h
        hm = re.search(r'<dl\b[^>]*class\s*=\s*["\'][^"\']*\bs44-facts-dl\b[^"\']*["\'][^>]*>([\s\S]*?)</dl>', h, re.I)
        if hm:
            hero = hm.group(1)
        facts = {}
        for fm in re.finditer(r'<div\b[^>]*class\s*=\s*["\'][^"\']*\bs44-fact-item\b[^"\']*["\'][^>]*>([\s\S]*?)</div>', hero, re.I):
            block = fm.group(1)
            dtm = re.search(r'<dt\b[^>]*>([\s\S]*?)</dt>', block, re.I)
            ddm = re.search(r'<dd\b[^>]*>([\s\S]*?)</dd>', block, re.I)
            if not dtm or not ddm:
                continue
            label = _clean(dtm.group(1)).replace('：', '').replace(':', '').strip()
            val_html = ddm.group(1)
            val = _clean(val_html)
            facts[label] = {'text': val, 'html': val_html}
        cls_text = facts.get('分类', {}).get('text', '')
        if cls_text:
            parts = re.split(r'\s*[·•]\s*', cls_text, maxsplit=1)
            d['sub_type'] = _clean(parts[0])
            d['class'] = _clean(parts[1]) if len(parts) > 1 and parts[1].strip() else cls_text
        ay = facts.get('地区 / 年份', {}).get('text', '') or facts.get('地区/年份', {}).get('text', '')
        if ay:
            m = re.match(r'^(.*?)\s*[·•]\s*(\d{4})', ay)
            if m:
                d['area'] = _clean(m.group(1))
                d['year'] = m.group(2)
            else:
                d['area'] = _clean(ay)
        d['actor'] = _clean(facts.get('主演', {}).get('text', ''))
        d['director'] = _clean(facts.get('导演', {}).get('text', ''))
        st_text = facts.get('状态', {}).get('text', '')
        if st_text:
            d['remarks'] = _clean(st_text.split('·')[0])[:40]
            um = re.search(r'更新于\s*(\d{4}-\d{2}-\d{2})', st_text)
            if um:
                d['subtitle'] = '更新于 ' + um.group(1)
        if not d['remarks']:
            rm = re.search(r'<span\b[^>]*class\s*=\s*["\'][^"\']*\bs44-badge-rem\b[^"\']*["\'][^>]*>([\s\S]*?)</span>', h, re.I)
            if rm:
                d['remarks'] = _clean(rm.group(1))[:40]
        # JSON-LD
        ld_desc = ""
        ld_lang = ""
        ld_alt = ""
        for ldm in re.finditer(r'<script\b[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>([\s\S]*?)</script>', h, re.I):
            raw = (ldm.group(1) or '').strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            objs = obj if isinstance(obj, list) else [obj]
            for o in objs:
                if not isinstance(o, dict):
                    continue
                tp = o.get('@type')
                if isinstance(tp, list):
                    is_det = any(str(x) in ('Movie', 'TVSeries', 'VideoObject') for x in tp)
                else:
                    is_det = str(tp) in ('Movie', 'TVSeries', 'VideoObject')
                if is_det:
                    if not ld_desc and o.get('description'):
                        ld_desc = _clean(o.get('description'))
                    il = o.get('inLanguage')
                    if il:
                        if isinstance(il, list):
                            ld_lang = ', '.join([_clean(str(x)) for x in il if x])
                        else:
                            ld_lang = _clean(str(il))
                    if o.get('alternateName'):
                        alt = o.get('alternateName')
                        if isinstance(alt, list):
                            ld_alt = ', '.join([_clean(str(x)) for x in alt if x])
                        else:
                            ld_alt = _clean(str(alt))
        if not d['lang']:
            d['lang'] = ld_lang
        if ld_alt:
            d['subtitle'] = ld_alt
        # 简介
        syn = ""
        synm = re.search(r'<div\b[^>]*class\s*=\s*["\'][^"\']*\bs44-synopsis-txt\b[^"\']*["\'][^>]*>([\s\S]*?)</div>', h, re.I)
        if synm:
            syn = _strip_tags(synm.group(1), keep_lines=False)
        if not syn:
            syn = ld_desc
        if not syn:
            seo = facts.get('看点', {}).get('text', '')
            if seo:
                syn = seo
        d['content'] = INTRO_PREFIX + (("\n" + syn) if syn else "")
        # 线路/选集
        sec = h
        psec = re.search(r'<section\b[^>]*id\s*=\s*["\']s44-playlist-box["\'][^>]*>([\s\S]*?)</section>', h, re.I)
        if psec:
            sec = psec.group(1)
        pane_map = {}
        for pm2 in re.finditer(r'<div\b([^>]*class\s*=\s*["\'][^"\']*\bs44-line-pane\b[^"\']*["\'][^>]*)>([\s\S]*?)</div>', sec, re.I):
            pane_id = _attr(pm2.group(1), 'id')
            if not pane_id:
                continue
            eps = []
            seen_href = set()
            for em in re.finditer(r'<a\b([^>]*)>([\s\S]*?)</a>', pm2.group(2), re.I):
                ea = em.group(1)
                href = _strip_attr_escape(_attr(ea, 'href'))
                if not href:
                    continue
                if '/kan/' not in href:
                    continue
                name = _strip_attr_escape(_attr(ea, 'title')) or _clean(em.group(2))
                name = _clean(name).replace('$', ' ').replace('#', ' ').strip() or '播放'
                if href in seen_href:
                    continue
                seen_href.add(href)
                eps.append((name, href))
            if pane_id not in pane_map:
                pane_map[pane_id] = eps
        tabs = []
        for tb in re.finditer(r'<button\b([^>]*\bs44-line-pill\b[^>]*)>([\s\S]*?)</button>', sec, re.I):
            attrs = tb.group(1)
            pane_ref = _attr(attrs, 'data-s44-pane')
            if not pane_ref:
                continue
            pane_id = pane_ref.lstrip('#').strip()
            nm = ""
            spm = re.search(r'<span\b[^>]*>([\s\S]*?)</span>', tb.group(2), re.I)
            if spm:
                nm = _clean(spm.group(1))
            if not nm:
                nm = _clean(tb.group(2))
            tabs.append((nm or pane_id, pane_id))
        lines = []
        used_pane = set()
        for nm, pane_id in tabs:
            eps = pane_map.get(pane_id) or []
            if not eps:
                continue
            used_pane.add(pane_id)
            lines.append((nm or pane_id, eps))
        # 兜底：无 tab 的页面按 pane DOM 原序
        if not lines and pane_map:
            for pane_id, eps in pane_map.items():
                if eps:
                    lines.append((pane_id, eps))
        d['lines'] = lines
        return d

    def detailContent(self, ids):
        try:
            if not ids:
                return {'list': []}
            raw_id = ids[0] if isinstance(ids, (list, tuple)) else ids
            if isinstance(raw_id, dict):
                raw_id = raw_id.get('vod_id') or raw_id.get('id') or ''
            url = self._detail_url(raw_id)
            if not url:
                return {'list': []}
            vm = re.search(r'/shipin/(\d+)\.html', url)
            vid = vm.group(1) if vm else _clean(str(raw_id))
            if vid == _ADULT_SUB_HASH or self._is_adult(vid):
                self._log("detail block adult vid=%s" % vid)
                return {'list': []}
            self._refresh_adult()
            html_text = self._get_html(url, timeout=15, tries=3)
            if not html_text:
                self._log("detail EMPTY vid=%s" % vid)
                return {'list': []}
            # 站方对不存在的 vid 会返回随机影片详情（HTTP 200）；以 canonical 真实 ID 判真伪
            canon_m = re.search(r'<link\b[^>]*rel\s*=\s*["\']canonical["\'][^>]*href\s*=\s*["\']([^"\']+)["\']', html_text, re.I)
            if not canon_m:
                canon_m = re.search(r'<link\b[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*rel\s*=\s*["\']canonical["\']', html_text, re.I)
            if canon_m:
                cm = re.search(r'/shipin/(\d+)\.html', canon_m.group(1))
                if cm and cm.group(1) != vid:
                    self._log("detail invalid canonical vid=%s actual=%s" % (vid, cm.group(1)))
                    return {'list': []}
            # 面包屑/页面命中伦理片也拒绝
            if (re.search(r'<a\b[^>]*href\s*=\s*["\'][^"\']*/lanmu/1050360597\.html["\'][^>]*>\s*伦理片', html_text, re.I) or
                    re.search(r'<a\b[^>]*href\s*=\s*["\'][^"\']*1050360597[^"\']*["\'][^>]*>\s*伦理片', html_text, re.I) or
                    re.search(r'<li\b[^>]*class\s*=\s*["\'][^"\']*s44-cur[^"\']*["\'][^>]*>\s*伦理片\s*</li>', html_text, re.I)):
                self._adult_ids.add(vid)
                self._log("detail block adult breadcrumb vid=%s" % vid)
                return {'list': []}
            d = self._parse_detail(html_text, vid)
            if '伦理片' in (d.get('sub_type') or ''):
                self._adult_ids.add(vid)
                self._log("detail block adult subtype vid=%s" % vid)
                return {'list': []}
            if not d.get('title') and not d.get('lines'):
                self._log("detail invalid vid=%s" % vid)
                return {'list': []}
            lines = d.get('lines') or []
            froms = []
            play_urls = []
            for nm, eps in lines:
                froms.append(nm)
                play_urls.append('#'.join(['%s$%s' % (n, h) for n, h in eps]))
            vod = {
                'vod_id': vid,
                'vod_name': (d.get('title') or '')[:120],
                'vod_pic': d.get('pic') or DEFAULT_PIC,
                'vod_content': d.get('content') or INTRO_PREFIX,
                'vod_actor': d.get('actor') or '',
                'vod_director': d.get('director') or '',
                'vod_score': d.get('score') or '',
                'vod_remarks': d.get('remarks') or '',
                'vod_class': d.get('class') or '',
                'vod_year': d.get('year') or '',
                'vod_area': d.get('area') or '',
                'vod_lang': d.get('lang') or '',
                'vod_subtitle': d.get('subtitle') or '',
                'vod_play_from': "$$$".join(froms),
                'vod_play_url': "$$$".join(play_urls),
            }
            self._log("detail vid=%s name=%s remarks=%s class=%s area=%s year=%s lang=%s lines=%d from=%s" % (
                vid, (d.get('title') or '')[:28], d.get('remarks') or '-',
                d.get('class') or '-', d.get('area') or '-', d.get('year') or '-',
                d.get('lang') or '-', len(froms), "$$$".join(froms)))
            return {'list': [vod]}
        except Exception as e:
            self._log("detailContent ERR: %s" % e)
            return {'list': []}

    # ===================== 契约：播放 =====================
    def _extract_player_obj(self, html_text):
        h = html_text or ''
        idx = h.find('player_aaaa')
        if idx < 0:
            return {}
        j = h.find('{', idx)
        if j < 0:
            return {}
        try:
            obj, end = json.JSONDecoder().raw_decode(h[j:])
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _decode_mac_url(self, text, encrypt):
        raw = _html.unescape(_clean(str(text or ''))).replace('\\/', '/').strip()
        if not raw:
            return ""
        enc = str(encrypt if encrypt is not None else '0').strip()
        if enc == '0' or enc == '':
            return raw
        candidates = [raw]
        # 常见 MacCMS encrypt=1：base64；encrypt=2：base64+unescape
        try:
            padded = raw + ('=' * ((4 - len(raw) % 4) % 4))
            b = base64.b64decode(padded).decode('utf-8', 'ignore').strip()
            if b:
                candidates.append(b)
                candidates.append(urllib.parse.unquote(b))
        except Exception:
            pass
        candidates.append(urllib.parse.unquote(raw))
        for c in candidates:
            c = c.replace('\\/', '/').strip()
            if c.startswith('http://') or c.startswith('https://'):
                return c
            if c.startswith('//'):
                return 'https:' + c
        return raw

    def _resolve_master_m3u8(self, media_url):
        u = _abs_url(media_url, self.site_url)
        if not u or '.m3u8' not in u.lower():
            return u
        try:
            r = self._ensure().get(u, headers={'User-Agent': UA, 'Accept': '*/*'},
                                   timeout=2.2, verify=False, allow_redirects=True)
            if r.status_code != 200 or not r.content:
                return u
            text = r.content.decode('utf-8', 'ignore')
            if '#EXT-X-STREAM-INF' not in text.upper():
                return u
            lines = text.splitlines()
            best = None
            best_bw = -1
            i = 0
            while i < len(lines):
                line = lines[i].strip()
                if line.upper().startswith('#EXT-X-STREAM-INF'):
                    bw = 0
                    bm = re.search(r'BANDWIDTH\s*=\s*(\d+)', line, re.I)
                    if bm:
                        try:
                            bw = int(bm.group(1))
                        except Exception:
                            bw = 0
                    j = i + 1
                    while j < len(lines) and (not lines[j].strip() or lines[j].strip().startswith('#')):
                        j += 1
                    if j < len(lines):
                        cand = lines[j].strip()
                        if cand:
                            cand_url = urllib.parse.urljoin(r.url or u, cand)
                            if bw >= best_bw:
                                best_bw = bw
                                best = cand_url
                        i = j
                i += 1
            if best:
                return best
        except Exception:
            pass
        return u

    def playerContent(self, flag, id, vipFlags=None):
        play_url = ""
        try:
            raw = _clean(str(id or ''))
            if not raw:
                return {'parse': 1, 'playUrl': '', 'url': '', 'header': {'User-Agent': UA}}
            play_url = raw if raw.startswith('http') else (
                self.site_url + raw if raw.startswith('/') else _abs_url(raw, self.site_url))
            now = time.time()
            with self._play_cache_lock:
                hit = self._play_cache.get(play_url)
            if hit and hit[1] and now - hit[0] < 60:
                return {'parse': 0, 'playUrl': '', 'url': hit[1], 'header': {'User-Agent': UA}}

            html_text = self._get_html(play_url, timeout=15, tries=3)
            if not html_text:
                self._log("player EMPTY play=%s" % play_url[:120])
                return {'parse': 1, 'playUrl': '', 'url': play_url,
                        'header': {'User-Agent': UA}}
            obj = self._extract_player_obj(html_text)
            play_from = _clean(obj.get('from') or flag or '')
            media_url = self._decode_mac_url(obj.get('url') or '', obj.get('encrypt'))
            if not media_url:
                media_url = self._decode_mac_url(obj.get('url_next') or '', obj.get('encrypt'))
            if not media_url:
                self._log("player no media play=%s flag=%s" % (play_url[:110], flag or '-'))
                return {'parse': 1, 'playUrl': '', 'url': play_url,
                        'header': {'User-Agent': UA}}
            murl = _abs_url(media_url, self.site_url)
            low = murl.lower()
            # playerconfig.js: modum3u8 ps=1 parse=https://jiexi.moduzyjx.com/?url=（优先于扩展名判断）
            if play_from == 'modum3u8':
                parse_base = 'https://jiexi.moduzyjx.com/?url='
                target = parse_base + urllib.parse.quote(murl, safe='')
                self._log("player parse1 flag=%s from=%s target=%s" % (
                    flag or '-', play_from or '-', target[:130]))
                return {'parse': 1, 'playUrl': '', 'url': target,
                        'header': {'User-Agent': UA}}
            if murl.startswith('http') and ('.m3u8' in low or '.mp4' in low or 'mpegurl' in low):
                direct = self._resolve_master_m3u8(murl) if '.m3u8' in low else murl
                with self._play_cache_lock:
                    self._play_cache[play_url] = (now, direct)
                self._log("player direct flag=%s from=%s url=%s" % (
                    flag or '-', play_from or '-', direct[:150]))
                return {'parse': 0, 'playUrl': '', 'url': direct, 'header': {'User-Agent': UA}}
            if not low.startswith('http'):
                parse_base = 'https://jiexi.moduzyjx.com/?url='
                target = parse_base + urllib.parse.quote(murl, safe='')
                return {'parse': 1, 'playUrl': '', 'url': target,
                        'header': {'User-Agent': UA}}
            self._log("player fallback parse1 play=%s flag=%s from=%s media=%s" % (
                play_url[:110], flag or '-', play_from or '-', murl[:110]))
            return {'parse': 1, 'playUrl': '', 'url': play_url,
                    'header': {'User-Agent': UA}}
        except Exception as e:
            self._log("playerContent ERR: %s" % e)
            try:
                u = _clean(str(id or ''))
                if u and not u.startswith('http'):
                    u = self.site_url + u if u.startswith('/') else _abs_url(u, self.site_url)
            except Exception:
                u = _clean(str(id or ''))
            return {'parse': 1, 'playUrl': '', 'url': u or play_url,
                    'header': {'User-Agent': UA}}

    # ===================== 其余契约 =====================
    def localProxy(self, param):
        try:
            url = ""
            if isinstance(param, dict):
                url = param.get('url') or param.get('pic') or ''
            else:
                s = str(param or '')
                m = re.search(r'(?:url|pic)=([^&]+)', s)
                if m:
                    url = urllib.parse.unquote(m.group(1))
                elif s.startswith('http'):
                    url = s
            if url:
                r = self._ensure().get(_abs_url(url, self.site_url),
                                       headers={'User-Agent': UA, 'Accept': 'image/*,*/*;q=0.8'},
                                       timeout=10, verify=False, allow_redirects=True)
                if r.status_code == 200 and r.content:
                    ct = r.headers.get('content-type') or 'image/jpeg'
                    return [200, ct, r.content, ""]
        except Exception as e:
            self._log("localProxy ERR: %s" % e)
        return [200, 'image/gif', b'', ""]

    def isVideoFormat(self, url):
        try:
            u = str(url or '').lower()
            return '.m3u8' in u or '.mp4' in u or 'mpegurl' in u
        except Exception:
            return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        try:
            for s in list(getattr(self, '_sessions', []) or []):
                try:
                    s.close()
                except Exception:
                    pass
            self._sessions = []
        except Exception:
            pass

    def close(self):
        self.destroy()

    def getName(self):
        return NAME
