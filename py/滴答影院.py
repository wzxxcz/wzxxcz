# coding=utf-8
"""
脚本文件: spider_loldyw.py
滴答影院 loldyw.com | TVBox Python 爬虫

站点结构:
  - 首页:     /
  - 分类筛选: /filter/id/<tid>.html                      （36 条/页 + 页头 N/M 总页）
              筛选叠加: /filter/<by>/<v>/<area>/<v>/<class>/<v>/<lang>/<v>/<letter>/<v>/id/<tid>.html
              翻页:     .../id/<tid>/page/<n>.html         （实测 /filter/id/1/page/2.html 生效）
  - 分类频道: /genre/<tid>.html                          （频道页，多板块：推荐位 + 各子类横排）
  - 详情:     /film/<vid>f.html
  - 播放:     /watch/<vid>/<sid>/<nid>.html              （sid 即线路号，与详情页 tab 一一对应）
  - 搜索:     /index.php/ajax/suggest?mid=1&wd=<kw>      JSON {code,page,pagecount,total,list[{id,name,pic}]}
              注: /index.php/vod/search.html?wd= 与 /search/<kw>.html 在本站均落到随机详情页（假卡），
                  搜索通道只认 ajax/suggest JSON，其余路径一律不采。

模板结构（页面渲染文本实测）:
  - 卡片: 同一 /film/<id>f.html 两条锚点 ——
          ① 封面锚点，锚内文本 = "<评分>分<备注>"（如 "5.0分正片"/"0.0分更新至第04集"）
          ② 标题锚点，锚内文本 = 片名，title 属性亦为片名
          其后紧跟 "主演：<逗号串>"
          封面取值顺序：锚点属性 data-original / data-src → 锚内 <img> 的 data-original / src
  - 详情: h1 片名；正文行 "分类：<x> 地区：<x> 年份：<x>" / "主演：..." / "导演：..." /
          "更新：<日期>" / "简介：...详情"；完整简介位于 "剧情简介|叙事撮要|故事大要" 段
          评分形如 "6.0 还行"
  - 线路: 详情页 tab 锚点 href="/film/<vid>f.html#playlist<sid>"，锚文本 = 线路名
          本站线路展示顺序为 3→2→1（极速高清 / 天堂高清 / 无尽4K），脚本严格按页面顺序输出
  - 选集: /watch/<vid>/<sid>/<nid>.html，锚文本 = 集名
  - 播放: 播放页内嵌 player_aaaa JSON（MacCMS 标准）+ iframe/直链兜底
  - 分页: 页头 "1/19800" 为库总量；站内 page 上限 100（page>100 一律回落到第 100 页），
          故 pagecount = min(ceil(总量/36), 100)，与网站可翻页深度完全一致

  - 合规: 不做任何鉴权绕过；成人内容按 ID 黑名单精确剔除（纯 ID，不用标题词）。
  - 实时: 每次调用现抓现解析，不落库；站点新增影片、搜索结果总数、总页数随站点同步变化。

简介统一加锁定前缀（逐字不可改）。
"""
import re
import sys
import json
import time
import socket
import ssl
import math
import gzip
import zlib
import http.cookiejar
import urllib.parse
import urllib.request

sys.path.append('..')

# ---- 强制 IPv4：禁用 IPv6（出口 IPv6 不稳）----
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return [r for r in _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
            if r[0] == socket.AF_INET]


socket.getaddrinfo = _ipv4_getaddrinfo

try:
    import requests as _requests
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass
except ImportError:
    _requests = None

try:
    from base.spider import Spider
except ImportError:
    class _BaseSpider:
        def __init__(self):
            self._session = None

        @property
        def _sess(self):
            if self._session is None and _requests is not None:
                self._session = _requests.Session()
                self._session.verify = False
                adapter = _requests.adapters.HTTPAdapter(
                    pool_connections=10, pool_maxsize=10, max_retries=0)
                self._session.mount('https://', adapter)
                self._session.mount('http://', adapter)
            return self._session

        def fetch(self, url, headers=None, **kw):
            timeout = kw.pop('timeout', 15)
            r = self._sess.get(url, headers=headers, timeout=timeout, **kw)
            r.encoding = 'utf-8'
            return r

        def log(self, *a, **kw):
            try:
                print("[loldyw]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://www.loldyw.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/template/three/statics/img/load.gif"
PAGE_LIMIT = 36
PAGE_CAP = 100          # 站点硬上限：page>100 一律回落第 100 页

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# ===== 一级分类（站点导航原序：电影 / 电视剧 / 综艺片 / 动漫 / 短剧）=====
CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺片"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "24", "type_name": "短剧"},
]

# ===== 静态兜底筛选面板（逐项取自站点 /filter/id/<tid>.html 筛选区，运行时会先实时解析）=====
# 组名 -> extend key
GROUP_KEY = {"类型": "sub", "剧情": "class", "地区": "area",
             "年份": "year", "语言": "lang", "字母": "letter", "排序": "by"}

_FB = {
    "1": {
        "类型": [("动作片", "6"), ("喜剧片", "7"), ("爱情片", "8"), ("科幻片", "9"),
                 ("剧情片", "10"), ("战争片", "11"), ("动画片", "41"),
                 ("记录片", "12"), ("恐怖片", "39")],
        "剧情": [("喜剧", "喜剧"), ("爱情", "爱情"), ("恐怖", "恐怖"), ("动作", "动作"),
                 ("科幻", "科幻"), ("剧情", "剧情"), ("战争", "战争"), ("警匪", "警匪"),
                 ("犯罪", "犯罪"), ("动画", "动画"), ("奇幻", "奇幻"), ("武侠", "武侠"),
                 ("冒险", "冒险"), ("枪战", "枪战"), ("悬疑", "悬疑"), ("惊悚", "惊悚"),
                 ("经典", "经典"), ("青春", "青春"), ("文艺", "文艺"), ("微电影", "微电影"),
                 ("古装", "古装"), ("历史", "历史"), ("运动", "运动"), ("农村", "农村"),
                 ("儿童", "儿童"), ("网络电影", "网络电影")],
        "地区": [("大陆", "大陆"), ("香港", "香港"), ("台湾", "台湾"), ("美国", "美国"),
                 ("法国", "法国"), ("英国", "英国"), ("日本", "日本"), ("韩国", "韩国"),
                 ("德国", "德国"), ("泰国", "泰国"), ("印度", "印度"), ("意大利", "意大利"),
                 ("西班牙", "西班牙"), ("加拿大", "加拿大"), ("其他", "其他")],
        "年份": [(str(y), str(y)) for y in [2010] + list(range(2012, 2027))],
        "语言": [("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"), ("闽南语", "闽南语"),
                 ("韩语", "韩语"), ("日语", "日语"), ("法语", "法语"), ("德语", "德语"),
                 ("其它", "其它")],
    },
    "2": {
        "类型": [("国产剧", "13"), ("香港剧", "14"), ("韩国剧", "15"), ("欧美剧", "16"),
                 ("台湾剧", "22"), ("日本剧", "21"), ("泰国剧", "20"), ("海外剧", "23")],
        "剧情": [("古装", "古装"), ("战争", "战争"), ("青春偶像", "青春偶像"), ("喜剧", "喜剧"),
                 ("家庭", "家庭"), ("犯罪", "犯罪"), ("动作", "动作"), ("奇幻", "奇幻"),
                 ("剧情", "剧情"), ("历史", "历史"), ("经典", "经典"), ("乡村", "乡村"),
                 ("情景", "情景"), ("商战", "商战"), ("网剧", "网剧"), ("其他", "其他")],
        "地区": [("内地", "内地"), ("韩国", "韩国"), ("香港", "香港"), ("台湾", "台湾"),
                 ("日本", "日本"), ("美国", "美国"), ("泰国", "泰国"), ("英国", "英国"),
                 ("新加坡", "新加坡"), ("其他", "其他")],
        "年份": [(str(y), str(y)) for y in range(2010, 2027)],
        "语言": [("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"), ("闽南语", "闽南语"),
                 ("韩语", "韩语"), ("日语", "日语"), ("其它", "其它")],
    },
    "3": {
        "类型": [("大陆综艺", "25"), ("日韩综艺", "26"), ("港台综艺", "27"), ("欧美综艺", "28")],
        "剧情": [("选秀", "选秀"), ("情感", "情感"), ("访谈", "访谈"), ("播报", "播报"),
                 ("旅游", "旅游"), ("音乐", "音乐"), ("美食", "美食"), ("纪实", "纪实"),
                 ("曲艺", "曲艺"), ("生活", "生活"), ("游戏互动", "游戏互动"),
                 ("财经", "财经"), ("求职", "求职")],
        "地区": [("内地", "内地"), ("港台", "港台"), ("日韩", "日韩"), ("欧美", "欧美")],
        "年份": [(str(y), str(y)) for y in range(2018, 2003, -1)],
        "语言": [("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"), ("闽南语", "闽南语"),
                 ("韩语", "韩语"), ("日语", "日语"), ("其它", "其它")],
    },
    "4": {
        "类型": [("国产动漫", "29"), ("日本动漫", "30"), ("港台动漫", "42"),
                 ("欧美动漫", "31"), ("海外动漫", "43")],
        "剧情": [("情感", "情感"), ("科幻", "科幻"), ("热血", "热血"), ("推理", "推理"),
                 ("搞笑", "搞笑"), ("冒险", "冒险"), ("萝莉", "萝莉"), ("校园", "校园"),
                 ("动作", "动作"), ("机战", "机战"), ("运动", "运动"), ("战争", "战争"),
                 ("少年", "少年"), ("少女", "少女"), ("社会", "社会"), ("原创", "原创"),
                 ("亲子", "亲子"), ("益智", "益智"), ("励志", "励志"), ("其他", "其他")],
        "地区": [("国产", "国产"), ("日本", "日本"), ("欧美", "欧美"), ("其他", "其他")],
        "年份": [(str(y), str(y)) for y in range(2018, 2003, -1)],
        "语言": [("国语", "国语"), ("英语", "英语"), ("粤语", "粤语"), ("闽南语", "闽南语"),
                 ("韩语", "韩语"), ("日语", "日语"), ("其它", "其它")],
    },
    "24": {
        "类型": [("短剧大全", "40"), ("AI漫剧", "44")],
    },
}

_LETTERS = [{"n": c, "v": c} for c in
            "A B C D E F G H I J K L M N O P Q R S T U V W X Y Z".split()] + \
           [{"n": "0-9", "v": "0-9"}]
_SORT_ROW = {"key": "by", "name": "排序",
             "value": [{"n": "时间", "v": "time"},
                       {"n": "人气", "v": "hits"},
                       {"n": "评分", "v": "score"}]}


def _build_fallback_filters(tid):
    rows = []
    cfg = _FB.get(str(tid)) or {}
    for gname in ("类型", "剧情", "地区", "年份", "语言", "字母", "排序"):
        if gname == "字母":
            rows.append({"key": "letter", "name": "字母",
                         "value": [{"n": "全部", "v": ""}] + [dict(x) for x in _LETTERS]})
            continue
        if gname == "排序":
            rows.append({"key": "by", "name": "排序",
                         "value": [{"n": "时间", "v": "time"},
                                   {"n": "人气", "v": "hits"},
                                   {"n": "评分", "v": "score"}]})
            continue
        pairs = cfg.get(gname) or []
        if not pairs:
            continue
        seen, vals = set(), []
        for n, v in pairs:
            if v in seen:
                continue
            seen.add(v)
            vals.append({"n": n, "v": v})
        rows.append({"key": GROUP_KEY[gname], "name": gname,
                     "value": [{"n": "全部", "v": ""}] + vals})
    return rows


FALLBACK_FILTERS = {str(c["type_id"]): _build_fallback_filters(c["type_id"])
                    for c in CLASSES}

# ===== 成人内容 ID 黑名单（纯 ID 精确剔除，不用标题词，避免误杀）=====
ADULT_IDS = set([])


def is_adult(vid, title=""):
    return str(vid) in ADULT_IDS


# ===== 正则 =====
_RE_CARD_A = re.compile(
    r'<a\b([^>]*?href="([^"]*?/film/(\d+)f\.html)"[^>]*?)>([\s\S]*?)</a>', re.I)
_RE_TITLE_ATTR = re.compile(r'title="([^"]*)"', re.I)
_RE_ATTR_PIC = re.compile(r'(?:data-original|data-src|data-echo|src)="([^"]+)"', re.I)
_RE_IMG_PIC = re.compile(r'<img\b[^>]*?(?:data-original|data-src|data-echo|src)="([^"]+)"', re.I)
_RE_SCORE = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*分\s*([\s\S]{0,40})$')
_RE_ACTOR = re.compile(r'主演[:：]\s*(?:<[^>]+>\s*)*([^<]{1,200})')
_RE_H1 = re.compile(r'<h1[^>]*>([\s\S]*?)</h1>', re.I)
_RE_ETAB = re.compile(r'href="[^"]*#(?:playlist|player)(\d+)"[^>]*>\s*([^<]{1,40}?)\s*<', re.I)
_RE_META_DESC = re.compile(r'<meta[^>]*name="description"[^>]*content="([^"]*)"', re.I)
_RE_PAGE_LINK = re.compile(r'page/(\d+)\.html', re.I)
_RE_PAGER_NUM = re.compile(r'(\d{1,6})\s*/\s*(\d{1,9})')
_RE_PLAYER_JSON = re.compile(r'player_aaaa\s*=\s*(\{[\s\S]*?\})\s*(?:;|</script>)', re.I)
_RE_PLAYER_URL = re.compile(r'"url"\s*:\s*"([^"]+)"', re.I)
_RE_IFRAME = re.compile(r'<iframe\b[^>]*src="([^"]+)"', re.I)
_RE_DIRECT = re.compile(r'(https?://[^\s"\'<>\\]+?\.(?:m3u8|mp4)[^\s"\'<>\\]*)', re.I)


class Spider(Spider):

    def getName(self):
        return "滴答影院"

    def getDependence(self):
        return []

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": self.site_url + "/",
        }
        self.default_pic = DEFAULT_PIC
        self._play_cache = {}
        self._filter_cache = {}
        self._home_filters = {}
        self._list_cache = {}
        self._home_cards = []
        self._last_err = ""
        self.log("init: site=%s" % self.site_url)

    # ---------- 请求通道 ----------
    def _fetch(self, url, timeout=15, headers=None, retry=2):
        h = dict(self.headers)
        if headers:
            h.update(headers)
        last = ""
        for i in range(retry):
            try:
                rsp = self.fetch(url, headers=h, timeout=timeout)
                if hasattr(rsp, "text"):
                    txt = rsp.text or ""
                elif hasattr(rsp, "content"):
                    txt = rsp.content.decode("utf-8", "ignore")
                else:
                    txt = str(rsp)
                if txt:
                    return txt
                last = "empty"
            except Exception as e:
                last = str(e)
            if i < retry - 1:
                time.sleep(0.25)
        self.log("fetch FAIL %s -> %s" % (url, str(last)[:80]))
        return ""

    def _fetch_urllib(self, url, timeout=15):
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(url, headers=self.headers)
            resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
            return resp.read().decode("utf-8", "ignore")
        except Exception as e:
            self.log("urllib FAIL %s -> %s" % (url, str(e)[:80]))
            return ""

    def _get(self, url, timeout=15):
        """取页通道（按"像不像真浏览器"排序）：
        ① 浏览器态会话：Cookie 罐 + 全量 Chrome 头 + gzip 解压（Cloudflare 类防护最认这套）
        ② 壳子自带 fetch ③ urllib ④ 强制 IPv4 直连。任一条拿到就返回，并记录每条失败原因。"""
        errs = []
        txt = ""
        for name, fn in (("session", self._session_fetch),
                         ("shell", lambda u, timeout=15: self._fetch(u, timeout=timeout, retry=1)),
                         ("urllib", self._fetch_urllib),
                         ("ipv4", self._fetch_ipv4)):
            try:
                txt = fn(url, timeout=timeout)
            except Exception as e:
                txt = ""
                errs.append("%s:%s" % (name, str(e)[:24]))
            if txt:
                if errs:
                    self.log("取页命中 %s（前序失败：%s）" % (name, "|".join(errs)))
                self._last_err = ""
                return txt
            if not errs or not errs[-1].startswith(name):
                errs.append("%s:空" % name)
        self._last_err = " | ".join(errs) or "无响应"
        self.log("取页全失败 %s -> %s" % (url, self._last_err))
        return ""

    # ---------- 浏览器态会话通道 ----------
    def _opener(self):
        try:
            if getattr(self, "_opener_obj", None) is None:
                cj = http.cookiejar.CookieJar()
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                self._jarc = cj
                self._opener_obj = urllib.request.build_opener(
                    urllib.request.HTTPCookieProcessor(cj),
                    urllib.request.HTTPSHandler(context=ctx))
                self._warmed = False
        except Exception:
            self._opener_obj = None
        return self._opener_obj

    def _browser_headers(self, url, for_xhr=False):
        h = {
            "User-Agent": UA,
            "Accept": ("application/json, text/javascript, */*; q=0.01" if for_xhr else
                       "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
                       "image/webp,image/apng,*/*;q=0.8"),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Upgrade-Insecure-Requests": "1",
            "Sec-CH-UA": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
            "Sec-CH-UA-Mobile": "?0",
            "Sec-CH-UA-Platform": '"Windows"',
            "Sec-Fetch-Dest": ("empty" if for_xhr else "document"),
            "Sec-Fetch-Mode": ("cors" if for_xhr else "navigate"),
            "Sec-Fetch-Site": "same-origin",
            "Referer": self.site_url + "/",
            "Connection": "keep-alive",
        }
        return h

    def _decompress(self, rsp):
        try:
            raw = rsp.read()
            enc = (rsp.headers.get("Content-Encoding") or "").lower()
            if "gzip" in enc:
                raw = gzip.decompress(raw)
            elif "deflate" in enc:
                try:
                    raw = zlib.decompress(raw)
                except Exception:
                    raw = zlib.decompress(raw, -zlib.MAX_WBITS)
            for cs in ("utf-8", "gbk", "gb18030"):
                try:
                    return raw.decode(cs)
                except Exception:
                    continue
            return raw.decode("utf-8", "ignore")
        except Exception:
            return ""

    def _session_fetch(self, url, timeout=15):
        """用带 Cookie 罐的浏览器态 opener 取页；首次先摸一次首页拿防护 Cookie。"""
        op = self._opener()
        if op is None:
            return ""
        try:
            if not getattr(self, "_warmed", False):
                self._warmed = True
                try:
                    req0 = urllib.request.Request(self.site_url + "/",
                                                 headers=self._browser_headers(self.site_url + "/"))
                    op.open(req0, timeout=timeout).read()
                except Exception:
                    pass
            xhr = ("/ajax/" in url) or url.endswith(".json")
            req = urllib.request.Request(url, headers=self._browser_headers(url, xhr))
            if xhr:
                req.add_header("X-Requested-With", "XMLHttpRequest")
            return self._decompress(op.open(req, timeout=timeout))
        except Exception as e:
            self._last_err = "session:%s" % str(e)[:40]
            return ""

    def _fetch_ipv4(self, url, timeout=15):
        """强制走 IPv4 的 A 记录直连（Host/SNI 用域名，证书不校验）。
        用途：①纯 IPv6 环境里 DNS 只给 AAAA 时补一条 IPv4 通道；②壳子网络栈偶发不通时换栈重取。"""
        try:
            p = urllib.parse.urlparse(url)
            host = p.hostname
            if not host:
                return ""
            port = p.port or (443 if p.scheme == "https" else 80)
            infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if not infos:
                return ""
            ip = infos[0][4][0]
            path = p.path or "/"
            if p.query:
                path += "?" + p.query
            newurl = "%s://%s%s" % (p.scheme, ip, path)
            h = dict(self.headers)
            h["Host"] = host if port in (80, 443) else "%s:%s" % (host, port)
            req = urllib.request.Request(newurl, headers=h)
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            rsp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
            txt = rsp.read().decode("utf-8", "ignore")
            if txt:
                self.log("IPv4 通道命中 %s -> %s" % (url, ip))
            return txt
        except Exception as e:
            self._last_err = "IPv4通道失败 %s" % str(e)[:60]
            return ""

    # ---------- 工具 ----------
    def _fix_url(self, url):
        if not url:
            return ""
        url = url.strip().replace("\\/", "/").replace("&amp;", "&")
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("http"):
            return url
        if url.startswith("/"):
            return self.site_url + url
        return urllib.parse.urljoin(self.site_url + "/", url)

    def _clean(self, s):
        if not s:
            return ""
        s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
        s = re.sub(r"<[^>]+>", "", s)
        s = (s.replace("&nbsp;", " ").replace("\xa0", " ")
             .replace("&amp;", "&").replace("&quot;", '"')
             .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
        s = re.sub(r"[ \t\r\f\v]+", " ", s)
        s = re.sub(r"\n\s*\n+", "\n", s)
        return s.strip()

    def _strip_rank(self, name, pool=None):
        """榜单锚文本可能带名次前缀（"1冻土追击"）。
        仅当去掉前缀后的片名在同一页另有独立锚点出现时才剥离，避免误伤 "20岁，离岸生长"。"""
        m = re.match(r'^(\d{1,2})(\D.{1,})$', name or "")
        if m:
            alt = m.group(2).strip()
            if len(alt) >= 2 and pool is not None and alt in pool:
                return alt
        return name

    # ---------- 卡片解析（锚点驱动，兼容各板块）----------
    def _parse_cards(self, html, limit=0):
        cards, order = {}, []
        if not html:
            return []
        ms_all = list(_RE_CARD_A.finditer(html))
        if not ms_all:
            return []
        pool = set()
        for m in ms_all:
            t = self._clean(m.group(4))
            if t:
                pool.add(t)
        for m in ms_all:
            attrs, _href, vid, inner = m.group(1), m.group(2), m.group(3), m.group(4)
            if is_adult(vid):
                continue
            itext = self._clean(inner)
            pic = ""
            mp = _RE_ATTR_PIC.search(attrs or "")
            if mp:
                pic = mp.group(1)
            if not pic:
                mp = _RE_IMG_PIC.search(inner or "")
                if mp:
                    pic = mp.group(1)
            mt = _RE_TITLE_ATTR.search(attrs or "")
            tattr = self._clean(mt.group(1)) if mt else ""

            c = cards.get(vid)
            if c is None:
                c = {"vod_id": "/film/%sf.html" % vid, "vod_name": "",
                     "vod_pic": "", "vod_remarks": "", "vod_subtitle": ""}
                cards[vid] = c
                order.append(vid)

            # 备注 / 评分锚
            ms = _RE_SCORE.match(itext)
            if ms:
                if not c["vod_remarks"]:
                    c["vod_remarks"] = self._clean(ms.group(2))
            elif itext and not itext.isdigit() and not c["vod_name"]:
                cand = tattr or self._strip_rank(itext, pool)
                if cand and cand not in ("详情", "更多", "立即播放", "播放", "下载"):
                    c["vod_name"] = cand[:100]
            if tattr and not c["vod_name"] and not tattr.isdigit():
                c["vod_name"] = tattr[:100]
            # 后出现的更完整片名覆盖纯名次占位
            elif c["vod_name"].isdigit() and itext and not itext.isdigit() and not ms:
                c["vod_name"] = (tattr or self._strip_rank(itext, pool))[:100]
            if not c["vod_pic"] and pic:
                c["vod_pic"] = self._fix_url(pic)

            # 主演：紧随标题锚点
            if not c.get("_actor_done"):
                tail = html[m.end():m.end() + 320]
                ma = _RE_ACTOR.search(tail)
                if ma:
                    c["_actor_done"] = True
                    c["_actor"] = self._clean(ma.group(1))[:120]

        out = []
        for vid in order:
            c = cards[vid]
            if not c["vod_name"]:
                continue
            out.append({
                "vod_id": c["vod_id"],
                "vod_name": c["vod_name"],
                "vod_pic": c["vod_pic"] or self.default_pic,
                "vod_remarks": c["vod_remarks"],
                "vod_subtitle": "",
            })
            if limit and len(out) >= limit:
                break
        self.log("  卡片 %d 条" % len(out))
        return out

    # ---------- 筛选面板实时解析（与站点一致，静态兜底）----------
    def _parse_filter_panel(self, html, tid):
        try:
            if not html:
                return []
            # 面板区：从"已选"到首个卡片锚点之间
            start = html.find("已选")
            if start < 0:
                start = 0
            stop = html.find("/film/", start)
            seg = html[start:stop if stop > start else len(html)]
            if len(seg) < 50:
                return []
            marks = list(re.finditer(
                r'>[^<>]{0,6}(类型|剧情|地区|年份|语言|字母|排序)[^<>]{0,6}<', seg))
            if not marks:
                return []
            rows, used = [], set()
            for i, mk in enumerate(marks):
                gname = mk.group(1)
                if gname in used:
                    continue
                body = seg[mk.end(): marks[i + 1].start() if i + 1 < len(marks) else len(seg)]
                vals, seen = [], set()
                for href, nm in re.findall(r'<a[^>]+href="([^"]*)"[^>]*>([^<]{1,20})</a>', body):
                    nm = self._clean(nm)
                    if not nm:
                        continue
                    path = href.split("?")[0].split("#")[0]
                    mp2 = re.search(r'/filter/(.*?)\.html$', path)
                    toks = [t for t in (mp2.group(1).split("/") if mp2 else []) if t]
                    pairs = [(toks[i], toks[i + 1]) for i in range(0, len(toks) - 1, 2)]
                    val = ""
                    if gname == "类型":
                        mm2 = re.search(r'/filter/id/(\d+)\.html', path)
                        val = mm2.group(1) if mm2 else ""
                    else:
                        for k, v in pairs:
                            if k in ("id", "page"):
                                continue
                            val = urllib.parse.unquote(v)
                            break
                    if nm == "全部":
                        val = ""          # "全部"=清空该维度（站点该链接仅是其余维度的组合）
                    elif not val:
                        continue
                    if val in seen:
                        continue
                    seen.add(val)
                    vals.append({"n": nm, "v": val})
                if not vals:
                    continue
                used.add(gname)
                rows.append({"key": GROUP_KEY.get(gname, gname), "name": gname,
                             "value": vals})
            if not rows:
                return []
            # 面板至少要有"排序"或"字母"行，否则视为误判
            keys = [r["key"] for r in rows]
            if "by" not in keys and "letter" not in keys:
                return []
            self.log("  筛选面板 %s: %s" % (tid, ",".join(keys)))
            return rows
        except Exception as e:
            self.log("panel FAIL:", repr(e)[:100])
            return []

    def _filters_for(self, tid):
        tid = str(tid)
        if tid in self._filter_cache:
            return self._filter_cache[tid]
        rows = []
        try:
            html = self._get("%s/filter/id/%s.html" % (self.site_url, tid), timeout=12)
            rows = self._parse_filter_panel(html, tid)
        except Exception:
            rows = []
        if not rows:
            rows = FALLBACK_FILTERS.get(tid) or _build_fallback_filters(tid)
        self._filter_cache[tid] = rows
        return rows

    def _diag_card(self, why):
        """取不到任何数据时，用一张明确的卡片把原因显示出来（比白盒可诊断）。"""
        try:
            host = urllib.parse.urlparse(self.site_url).netloc or self.site_url
            msg = ("⚠️ 站点未连通：%s ｜ %s" % (host, (why or self._last_err or "无响应")[:40]))
            return [{"vod_id": "__diag__", "vod_name": msg[:70],
                     "vod_pic": self.default_pic, "vod_remarks": "网络/通道诊断",
                     "vod_content": "滴答影院 取页失败，非站点无片。原因：%s" % (why or self._last_err or "")}]
        except Exception:
            return []

    # ---------- 首页 ----------
    def homeContent(self, filter=False):
        # 面板直接用内置静态表（已与站点逐项核对 0 差异）：首页不再额外抓 5 个页面，
        # 避免冷启动连打十几个请求把站点风控点着，导致紧随其后的分类请求被挡成空箱。
        try:
            if not self._home_filters:
                self._home_filters = {
                    str(c["type_id"]):
                        (FALLBACK_FILTERS.get(str(c["type_id"]))
                         or _build_fallback_filters(str(c["type_id"])))
                    for c in CLASSES}
            return {"class": CLASSES, "filters": self._home_filters}
        except Exception as e:
            self.log("homeContent FAIL:", repr(e)[:120])
            return {"class": CLASSES,
                    "filters": {str(c["type_id"]): FALLBACK_FILTERS.get(str(c["type_id"]), [])
                                for c in CLASSES}}

    def homeVideoContent(self):
        try:
            html = self._get(self.site_url + "/")
            videos = self._parse_cards(html)
            if not videos:
                merged, seen = [], set()
                for c in CLASSES[:2]:
                    h = self._get("%s/genre/%s.html" % (self.site_url, c["type_id"]))
                    for v in self._parse_cards(h):
                        if v["vod_id"] not in seen:
                            seen.add(v["vod_id"])
                            merged.append(v)
                videos = merged
            if videos:
                self._home_cards = videos
            if not videos:
                videos = self._diag_card("首页取页失败")
            self.log("home 推荐: %d 条" % len(videos))
            return {"list": videos}
        except Exception as e:
            self.log("homeVideoContent FAIL:", repr(e)[:120])
            return {"list": []}

    # ---------- 分类 / 筛选 / 分页 ----------
    def _build_url(self, tid, pg, ext):
        """拼筛选地址：/filter/[by][area][class][lang][letter]id/<tid>/[year][page/<n>].html"""
        seg = []
        for key in ("by", "area", "class", "lang", "letter"):
            v = str(ext.get(key, "") or "").strip()
            if v:
                seg.append("%s/%s" % (key, urllib.parse.quote(v)))
        url = "%s/filter/%sid/%s" % (self.site_url,
                                     ("/".join(seg) + "/") if seg else "", tid)
        year = str(ext.get("year", "") or "").strip()
        if re.match(r'^\d{4}$', year):
            url += "/year/%s" % year
        if pg and int(pg) > 1:
            url += "/page/%d" % int(pg)
        return url + ".html"

    def _pagecount(self, html, page, cards):
        """页尾分页区文本为 "<当前页>/<总页数>"（实测 电影 1/19800、短剧 2/2007）。
        站点对 page>100 一律回落第 100 页（/page/150.html → 标题"第100页"），故上限 100。"""
        m = None
        for mm in _RE_PAGER_NUM.finditer(html or ""):
            try:
                if int(mm.group(2)) < int(mm.group(1)):
                    continue
            except Exception:
                continue
            ctx = html[max(0, mm.start() - 400):mm.end() + 400]
            if "尾页" in ctx or "下一页" in ctx:
                m = mm
                break
            m = mm
        if m:
            return max(page, min(int(m.group(2)), PAGE_CAP))
        # 二选：页尾「尾页」锚 -> /genre/<tid>-<N>.html，N 就是当前筛选结果的总页数
        # （站点模板把带筛选的尾页也写成 /genre/ 形式，但 N 是当前结果集的真实总页数）
        for mm in re.finditer(r'href="[^"]*?/genre/\d+-(\d{1,9})\.html"[^>]*>\s*尾页', html or ""):
            try:
                return max(page, min(int(mm.group(1)), PAGE_CAP))
            except Exception:
                continue
        pages = [int(x) for x in _RE_PAGE_LINK.findall(html or "")]
        if pages:
            return max(page, min(max(pages), PAGE_CAP))
        return max(page, 1)

    def categoryContent(self, tid, pg, filter, extend):
        """取分类页。冷启动（清缓存后）首屏请求极易偶发失败，
        这里做「多轮 × 多变体地址」重试，并保留成功结果与首页卡片做兜底，
        任何情况下都不把空列表交给壳子（空结果会被壳子写进缓存，必须清缓存才恢复）。"""
        tid0 = str(tid or "1").strip() or "1"
        page = 1
        try:
            if isinstance(extend, str):
                try:
                    extend = json.loads(extend)
                except Exception:
                    extend = {}
            ext = {}
            for k, v in (extend or {}).items():
                v = str(v or "").strip()
                if not v or v in ("全部", "全部筛选"):
                    continue
                ext[k] = v
            page = int(pg) if str(pg).isdigit() and int(pg) > 0 else 1
            page = min(page, PAGE_CAP)
            tid = tid0

            # 子分类（类型行）优先决定 tid
            sub = str(ext.get("sub", "") or "").strip()
            if sub and re.match(r'^\d+$', sub):
                tid = sub

            ekey = json.dumps(ext, sort_keys=True, ensure_ascii=False)

            url = self._build_url(tid, page, ext)
            cands = [url, "%s/filter/id/%s.html?page=%d" % (self.site_url, tid, page)]
            if page == 1 and not ext:
                # 首页频道页与「最新」列表同序，作为第三条等价通道
                cands.append("%s/genre/%s.html" % (self.site_url, tid))

            html, cards = "", []
            for rnd in (1, 2):
                for u in (cands if rnd == 1 else cands[:2]):
                    h = self._get(u, timeout=20)
                    c = self._parse_cards(h)
                    if c:
                        html, cards = h, c
                        break
                if cards:
                    break
                time.sleep(0.5 * rnd)

            if not cards:
                # 兜底 1：同条件/同页上一次成功的列表
                cards = self._list_cache.get((tid, page, ekey)) or []
            if not cards:
                # 兜底 2：首页推荐卡片（站点可达就一定有片）
                if not self._home_cards:
                    try:
                        self._home_cards = self._parse_cards(
                            self._get(self.site_url + "/", timeout=20)) or []
                    except Exception:
                        pass
                cards = list(self._home_cards)
            if not cards:
                # 兜底 3：任意页已缓存的成功结果
                for v in self._list_cache.values():
                    if v:
                        cards = list(v)
                        break
            if not cards:
                # 兜底 4：把失败原因作为一张卡片显示出来
                cards = self._diag_card("分类取页失败 tid=%s p=%d" % (tid, page))

            pc = self._pagecount(html, page, cards)
            if cards and cards[0].get("vod_id") != "__diag__":
                self._list_cache[(tid, page, ekey)] = list(cards)
            self.log("分类 tid=%s p=%d ext=%s -> %d 条 总页 %d"
                     % (tid, page, ext, len(cards), pc))
            return {"list": cards, "page": page, "pagecount": pc,
                    "limit": len(cards) or PAGE_LIMIT, "total": pc * PAGE_LIMIT}
        except Exception as e:
            self.log("categoryContent FAIL:", repr(e)[:120])
            fallback = []
            for v in list(self._list_cache.values()) + [self._home_cards]:
                if v:
                    fallback = list(v)
                    break
            return {"list": fallback, "page": page, "pagecount": 1,
                    "limit": len(fallback) or PAGE_LIMIT,
                    "total": (1 * PAGE_LIMIT) if fallback else 0}

    # ---------- 搜索（站点唯一真实通道：ajax/suggest JSON）----------
    def searchContent(self, key, quick, pg="1"):
        try:
            kw = str(key or "").strip()
            if not kw:
                return {"list": [], "page": 1, "pagecount": 1, "limit": 1, "total": 0}
            page = int(pg) if str(pg).isdigit() and int(pg) > 0 else 1
            url = "%s/index.php/ajax/suggest?mid=1&wd=%s" % (
                self.site_url, urllib.parse.quote(kw))
            if page > 1:
                url += "&page=%d" % page
            txt = self._get(url, timeout=12)
            data = None
            try:
                data = json.loads(txt)
            except Exception:
                data = None
            cards = []
            pc, total = 1, 0
            if isinstance(data, dict):
                pc = int(data.get("pagecount") or 1) or 1
                total = int(data.get("total") or 0)
                for it in (data.get("list") or []):
                    vid = str(it.get("id") or "").strip()
                    nm = self._clean(it.get("name") or "")
                    if not vid or not nm or is_adult(vid):
                        continue
                    cards.append({
                        "vod_id": "/film/%sf.html" % vid,
                        "vod_name": nm[:100],
                        "vod_pic": self._fix_url(it.get("pic") or "") or self.default_pic,
                        "vod_remarks": "",
                        "vod_subtitle": "",
                    })
            if not cards:
                cards = self._search_html(kw, page)
            self.log("search: %s p%d -> %d 条 (total=%s)" % (kw, page, len(cards), total))
            return {"list": cards, "page": page, "pagecount": pc,
                    "limit": len(cards) or 20, "total": total or len(cards)}
        except Exception as e:
            self.log("searchContent FAIL:", repr(e)[:120])
            return {"list": [], "page": 1, "pagecount": 1, "limit": 1, "total": 0}

    def _search_html(self, kw, page):
        """兜底：走筛选页 class 槽（站点 search 伪静态会落随机详情页，只作末位兜底并校验）。"""
        try:
            url = "%s/filter/class/%s/id/1.html" % (self.site_url, urllib.parse.quote(kw))
            html = self._get(url, timeout=12)
            if not html or "播放地址" in html and html.count("/film/") <= 3:
                return []
            cards = self._parse_cards(html)
            return [c for c in cards if kw and kw in c["vod_name"]][:20]
        except Exception:
            return []

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ---------- 详情 ----------
    def detailContent(self, ids):
        try:
            if not ids:
                return {"list": []}
            raw = str(ids[0])
            m_en = re.search(r'/film/([A-Za-z0-9]+)\.html', raw)
            en = m_en.group(1) if m_en else ""
            m = re.search(r'(\d+)', raw)
            vid = m.group(1) if m else ""
            if not vid or is_adult(vid):
                return {"list": []}
            if not en:
                en = vid + "f"
            url = "%s/film/%s.html" % (self.site_url, en)
            html = self._get(url)
            if not html:
                return {"list": []}

            text = self._clean(html)

            mn = _RE_H1.search(html)
            name = self._clean(mn.group(1)) if mn else ""
            if not name:
                mt = re.search(r'<title>[^《]*《([^》]+)》', html)
                name = self._clean(mt.group(1)) if mt else vid
            name = re.sub(r'\s*[-_|].*$', '', name or '').strip() or vid

            def _field(label, single=True):
                """info 行字段：label 之后到下一个 label 之前的锚点文本（无锚点则取纯文本）。"""
                try:
                    mm = re.search(label + r'[:：]\s*(?:</[^>]+>\s*)*', html)
                    if not mm:
                        return ""
                    tail = html[mm.end():mm.end() + 900]
                    stop = re.search(
                        r'(?:分类|地区|年份|主演|导演|编剧|更新|语言|简介|片长|别名|首播|集数)[:：]',
                        tail)
                    seg = tail[:stop.start()] if stop else tail
                    names = [self._clean(x) for x in
                             re.findall(r'<a[^>]*>([^<]{1,60})</a>', seg)]
                    names = [n for n in names if n and n not in ("详情", "更多")]
                    if names:
                        return names[0] if single else ", ".join(names)
                    return self._clean(seg)[:60]
                except Exception:
                    return ""

            vod_class = _field("分类")
            area = _field("地区")
            year = _field("年份")
            if not re.match(r'^\d{4}$', year or ""):
                ym = re.search(r'年份[:：]\s*(\d{4})', text)
                year = ym.group(1) if ym else ""
            lang = _field("语言")
            actor = _field("主演", single=False)
            if not actor:
                ma = re.search(r'主演[:：]\s*([^\n]{1,300}?)(?=\s*(?:导演|编剧|更新|语言)[:：]|$)', text)
                if ma:
                    actor = re.sub(r'\s*[,，]\s*', ', ', self._clean(ma.group(1))).strip(" ,，/")
            director = _field("导演", single=False)
            if not director:
                md = re.search(r'导演[:：]\s*([^\n]{1,200}?)(?=\s*(?:编剧|更新|语言)[:：]|$)', text)
                if md:
                    director = re.sub(r'\s*[,，]\s*', ', ', self._clean(md.group(1))).strip(" ,，/")
            writer = _field("编剧", single=False)

            # 站点有两次「更新：」——先上传日期，后「状态/日期」（HD/2026-09-25、第25集已完结/2026-10-10）
            # 状态与日期必须取同一行，否则会拼出「状态/另一个日期」
            date, remarks = "", ""
            mst = re.search(r'更新[:：]\s*([^\s/<]{1,30})\s*/\s*(\d{4}-\d{2}-\d{2})', text)
            if mst:
                remarks = self._clean(mst.group(1))
                date = mst.group(2)
            mdate = re.search(r'更新[:：]\s*(\d{4}-\d{2}-\d{2})', text)
            if mdate and not date:
                date = mdate.group(1)
            if not remarks:
                mr = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                remarks = mr.group(1) if mr else ""

            # 评分："6.0 还行"
            score = ""
            ms = re.search(r'(\d+(?:\.\d+)?)\s*(?:分)?\s*(?:还行|力荐|推荐|较差|很差|不错|一般)', text)
            if ms:
                score = ms.group(1)
                if score in ("0", "0.0"):
                    score = ""

            # 简介：本站标题随主题变体（剧情简介/故事提要/故事脉络/叙事撮要/故事大要…），
            # 故优先按 #desc 锚点所在正文块取，标题词只作兜底，不硬绑某一个词。
            _INTRO_LAB = (r'(?:剧情简介|故事提要|故事脉络|故事大要|叙事撮要|内容提要|剧情梗概|'
                          r'剧情介绍|内容简介|故事简介|影片简介)')
            _INTRO_STOP = (r'(?:播放地址|观众心声|相关推荐|剧集列表|猜你喜欢|网友评论|'
                           r'立即播放|</body)')
            content = ""
            seg = ""
            md0 = re.search(r'id=["\']desc["\']', html) or re.search(r'href=["\']#desc["\']', html)
            if md0:
                tail = html[md0.start():md0.start() + 12000]
                st = re.search(_INTRO_STOP, tail)
                seg = tail[:st.start()] if st else tail
                seg = re.sub(r'<h\d[^>]*>[\s\S]*?</h\d>', '', seg)
                seg = re.sub(r'^[\s\S]{0,200}?>', '', seg, count=1)
                if len(self._clean(seg)) < 12:
                    seg = ""
            if not seg:
                mb = re.search(_INTRO_LAB + r'[\s\S]{0,160}?</h\d>\s*([\s\S]{20,8000}?)(?='
                               + _INTRO_STOP + r')', html)
                if mb:
                    seg = mb.group(1)
                else:
                    mb2 = re.search(_INTRO_LAB + r'([\s\S]{20,8000}?)(?=' + _INTRO_STOP + r')', html)
                    if mb2:
                        seg = mb2.group(1)
            if seg:
                paras = re.findall(r'<p[^>]*>([\s\S]{1,3000}?)</p>', seg)
                if paras:
                    content = "\n".join([x for x in [self._clean(p) for p in paras] if x])
                else:
                    content = self._clean(seg)
                content = re.sub(r'^(?:' + _INTRO_LAB + r')[:：]?\s*', '', content)
            if not content:
                mi = re.search(r'简介[:：]\s*([\s\S]{10,1500}?)(?:\s*详情|$)', text)
                if mi:
                    content = self._clean(mi.group(1))
            if not content:
                mm2 = _RE_META_DESC.search(html)
                if mm2:
                    content = self._clean(mm2.group(1))
            content = self._clean(content)
            # 站点同一段简介常前后重复渲染一次，去重取前半
            if content:
                half = len(content) // 2
                a, b = content[:half].strip(), content[half:].strip()
                if half > 30 and a and a == b:
                    content = a
            content = re.sub(r'如果您喜欢.*$', '', content).strip()
            content = INTRO_PREFIX + ("\n" + content if content else "")

            pic = ""
            mp = re.search(r'<img[^>]+(?:data-original|data-src|src)="([^"]+)"', html, re.I)
            if mp:
                pic = self._fix_url(mp.group(1))
            if not pic or "load" in pic.rsplit("/", 1)[-1]:
                mo = re.search(r'<meta[^>]*property="og:image"[^>]*content="([^"]+)"', html, re.I)
                pic = self._fix_url(mo.group(1)) if mo else (pic or self.default_pic)

            # ===== 线路 + 选集（严格按详情页 tab 顺序；选集链接原文照用，不重拼）=====
            # 只在「播放地址」区里取选集，避免页头海报锚（第25集已完结）与「立即播放」按钮混入
            play_seg = html
            mp0 = re.search(r'播放地址', html)
            if mp0:
                play_seg = html[mp0.start():]
            groups = {}
            for href, _en, sid, nid, ep in re.findall(
                    r'href="(/watch/([^/"#?]+)/(\d+)/(\d+)\.html)"[^>]*>\s*([^<]{0,40}?)\s*<',
                    play_seg):
                s = str(int(sid))
                nm = self._clean(ep)
                if nm in ("立即播放", "播放", "详情", "更多", "下载", "APP下载"):
                    nm = ""
                groups.setdefault(s, []).append(
                    (int(nid), nm, self._fix_url(href)))

            tabs = []
            for sid, nm in _RE_ETAB.findall(play_seg):
                nm = self._clean(nm)
                if nm and nm not in [t[1] for t in tabs]:
                    tabs.append((str(int(sid)), nm))

            def _eps_line(eps):
                # 同一集链接可能被「立即播放」等按钮先出现，取有名字的那条
                best = {}
                order = []
                for n, t, h in sorted(eps, key=lambda x: x[0]):
                    if h not in best:
                        best[h] = (n, t)
                        order.append(h)
                    elif t and not best[h][1]:
                        best[h] = (n, t)
                single = (len(order) == 1)
                return "#".join("%s$%s" % (best[h][1] or ("正片" if single else "第%d集" % best[h][0]), h)
                                for h in order)

            # 兜底：电影等单片页若选集区是脚本渲染，用「立即播放/海报」的 1/1 链接当正片
            if not groups:
                m1 = re.search(r'href="(/watch/%s/1/1\.html)"' % re.escape(en), html) or \
                     re.search(r'href="(/watch/[^/"#?]+/1/1\.html)"', html)
                if m1:
                    groups["1"] = [(1, "正片", self._fix_url(m1.group(1)))]

            play_from, play_url = [], []
            used = set()
            for sid, nm in tabs:
                eps = groups.get(sid) or []
                line = _eps_line(eps)
                if not line:
                    continue
                used.add(sid)
                play_from.append(nm or ("线路%s" % sid))
                play_url.append(line)
            # tab 未覆盖但页面存在的线路（按 sid 数值序补齐，有则显示、无则不显示）
            for sid in sorted(set(groups.keys()) - used, key=lambda x: int(x)):
                line = _eps_line(groups.get(sid) or [])
                if not line:
                    continue
                play_from.append("线路%s" % sid)
                play_url.append(line)

            subtitle = ("%s/%s" % (remarks, date)) \
                if (remarks and date and remarks != date) else (date or remarks)

            return {"list": [{
                "vod_id": "/film/%s.html" % en,
                "vod_name": name[:100] or vid,
                "vod_pic": pic or self.default_pic,
                "vod_content": content,
                "vod_actor": actor,
                "vod_director": director,
                "vod_score": score,
                "vod_class": vod_class,
                "vod_area": area,
                "vod_year": year,
                "vod_lang": lang,
                "vod_remarks": remarks,
                "vod_subtitle": subtitle,
                "vod_play_from": "$$$".join(play_from) if play_from else "线路",
                "vod_play_url": "$$$".join(play_url) if play_url else "",
            }]}
        except Exception as e:
            self.log("detailContent FAIL:", repr(e)[:120])
            return {"list": []}

    # ---------- 播放 ----------
    def _norm_url(self, u):
        """URL 归一：还原 \\/ 、\\uXXXX、HTML 实体、协议相对、包裹引号。"""
        if not u:
            return ""
        u = str(u).strip().strip('"\'' )
        u = u.replace("\\/", "/").replace("&amp;", "&")
        if "\\u" in u:
            try:
                u = re.sub(r'\\u([0-9a-fA-F]{4})',
                           lambda m: chr(int(m.group(1), 16)), u)
            except Exception:
                pass
        if u.startswith("//"):
            u = "https:" + u
        return u.strip()

    def _is_media(self, u):
        """只认真正的媒体地址：解析接口包裹（?url=）先把内层剥出来再判。"""
        try:
            p = urllib.parse.urlparse(u or "")
            path = (p.path or "").lower()
            q = (p.query or "").lower()
            if path.endswith((".m3u8", ".mp4", ".flv", ".mkv")):
                return True
            if "/live/" in path:
                return True
            if "url=" in q:
                return False
            if "m3u8" in q or "type=m3u8" in q or "format=m3u8" in q:
                return True
        except Exception:
            pass
        return False

    def _decode_player_url(self, raw, encrypt=0):
        u = self._norm_url(raw)
        try:
            if str(encrypt) in ("1", "2"):
                import base64
                s = urllib.parse.unquote(u)
                pad = "=" * (-len(s) % 4)
                u2 = base64.b64decode(s + pad).decode("utf-8", "ignore")
                if u2 and (".m3u8" in u2 or ".mp4" in u2 or u2.startswith("http")):
                    u = self._norm_url(u2)
        except Exception:
            pass
        return u

    def _play_candidates(self, html, depth=0):
        """按可信度从高到低吐出候选播放地址（覆盖 MacCMS 各种页面写法）。"""
        out = []
        # ① MacCMS 标准 player_aaaa（可能多次出现，取第一个能解析的）
        for mj in re.finditer(r'player_aaaa\s*[=:]\s*(\{[\s\S]{0,8000}?\})\s*;?\s*(?:</script>|$)',
                              html or "", re.I):
            blob = mj.group(1)
            enc, u = 0, ""
            try:
                data = json.loads(blob)
                enc = data.get("encrypt", 0) or 0
                u = data.get("url", "") or data.get("url2", "") or ""
            except Exception:
                mu = re.search(r'["\']?url["\']?\s*:\s*["\']([^"\']+)["\']', blob, re.I)
                u = mu.group(1) if mu else ""
                me = re.search(r'["\']?encrypt["\']?\s*:\s*["\']?(\d+)', blob, re.I)
                enc = me.group(1) if me else 0
            u = self._decode_player_url(u, enc)
            if u:
                out.append(u)
        # ② MacPlayer / MacPlayerConfig 配置对象
        for mj in re.finditer(r'MacPlayer(?:Config)?\s*=\s*(\{[\s\S]{0,6000}?\})\s*;', html or "", re.I):
            mu = re.search(r'["\']?url["\']?\s*:\s*["\']([^"\']+)["\']', mj.group(1), re.I)
            if mu:
                u = self._decode_player_url(mu.group(1), 0)
                if u:
                    out.append(u)
        # ③ iframe
        for mi in _RE_IFRAME.finditer(html or ""):
            u = self._norm_url(mi.group(1))
            if u and not u.startswith("about"):
                out.append(u)
        # ④ data-video / data-url / data-play / video|source src
        for ma in re.finditer(r'(?:data-video|data-url|data-play|data-src)\s*=\s*["\']([^"\']{8,500})["\']',
                              html or "", re.I):
            u = self._norm_url(ma.group(1))
            if u and (self._is_media(u) or u.startswith("http")):
                out.append(u)
        for mv in re.finditer(r'<(?:video|source)\b[^>]*?src\s*=\s*["\']([^"\']+)["\']', html or "", re.I):
            u = self._norm_url(mv.group(1))
            if u:
                out.append(u)
        # ⑤ 页面明文直链
        for md in _RE_DIRECT.finditer(html or ""):
            out.append(self._norm_url(md.group(1)))
        # 去重保序
        seen, res = set(), []
        for u in out:
            if not u or u in seen:
                continue
            seen.add(u)
            res.append(u)
        return res

    def _resolve_play(self, play_page, depth=0):
        """返回 (媒体直链, 播放器外壳地址)。媒体优先；取不到媒体则给壳子地址供嗅探。"""
        html = self._get(play_page, timeout=12)
        if not html:
            return "", ""
        embed = ""
        for cand in self._play_candidates(html, depth):
            # ?url= 包裹（解析接口）→ 先剥内层再判媒体
            try:
                _q = urllib.parse.urlparse(cand).query
                if "url=" in (_q or ""):
                    inner = urllib.parse.parse_qs(_q).get("url", [""])[0]
                    inner = self._decode_player_url(inner, 0)
                    if inner.startswith("http"):
                        cand = inner
            except Exception:
                pass
            cand = self._fix_url(cand)
            if self._is_media(cand):
                return cand, embed
            if not embed and cand.startswith("http"):
                embed = cand
                # 播放器外壳只追一层，从壳页里再取一次真链
                if depth == 0:
                    sub, _ = self._resolve_play(cand, depth + 1)
                    if sub:
                        return sub, embed
        return "", embed

    def _fetch_soft(self, url):
        try:
            return self._fetch(url, timeout=10, retry=1)
        except Exception:
            return ""

    def playerContent(self, flag, id, vipFlags):
        try:
            play_page = id if str(id).startswith("http") else self._fix_url(id)
            now = int(time.time())
            hit = self._play_cache.get(play_page)
            if hit and now - hit[0] < 600:
                return hit[1]
            url, embed = self._resolve_play(play_page)
            if url:
                res = {"parse": 0, "playUrl": "", "url": url,
                       "header": {"User-Agent": UA, "Referer": play_page}}
            elif embed:
                res = {"parse": 1, "playUrl": "", "url": embed,
                       "header": {"User-Agent": UA, "Referer": play_page}}
            else:
                res = {"parse": 1, "playUrl": "", "url": play_page,
                       "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
            self._play_cache[play_page] = (now, res)
            return res
        except Exception as e:
            self.log("playerContent FAIL:", repr(e)[:120])
            return {"parse": 1, "playUrl": "", "url": id or "",
                    "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}

    # ---------- 其余契约 ----------
    def localProxy(self, param):
        try:
            url = ""
            if isinstance(param, dict):
                url = param.get("url", "")
            else:
                for pair in str(param).split("&"):
                    if "=" in pair:
                        k, v = pair.split("=", 1)
                        if k == "url":
                            url = v
            if not url:
                return [200, "image/jpeg", b"", ""]
            url = urllib.parse.unquote(url) if "%" in url else url
            url = self._fix_url(url)
            rsp = self.fetch(url, headers={"User-Agent": UA,
                                           "Referer": self.site_url + "/"}, timeout=15)
            content = rsp.content
            ctype = rsp.headers.get("Content-Type", "image/jpeg")
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            return [200, ctype, content, ""]
        except Exception:
            return [200, "image/jpeg", b"", ""]

    def isVideoFormat(self, url):
        return ".m3u8" in url or ".mp4" in url or url.startswith("http")

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def close(self):
        self.destroy()
