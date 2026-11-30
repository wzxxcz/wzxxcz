# coding=utf-8
"""
全能影视 www.jspottery.com | TVBox Python 爬虫 
关键:
  - 破解 idc_search_browser JS Cookie 盾 (搜索/筛选接口专用, 列表/详情不设防)
  - 搜索限频 10 秒一次, 自动等待重试
  - 分类列表 /list/{tid}-{pg}.html, 筛选走 /search.php?searchtype=5
  - 详情页按 tab 顺序提取线路 (云播资源/快播资源), 剧集正序
  - 播放页 var now= 明文 m3u8 直链 (yzzy 资源), parse=0 直接播
  - 短剧独立一级分类 (tid=29), 不放进电视剧
  - 过滤所有伦理片
"""
import re
import sys
import json
import time
import random
import urllib.parse

sys.path.append('..')

try:
    from base.spider import Spider
except ImportError:
    import requests as _rq
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass

    class _BaseSpider:
        def __init__(self):
            self._session = None

        @property
        def _sess(self):
            if self._session is None:
                self._session = _rq.Session()
                self._session.verify = False
                adapter = _rq.adapters.HTTPAdapter(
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
                print("[quanneng]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://www.jspottery.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 一级分类 (短剧独立一级, 不放电视剧)
CLASSES = [
    {"type_id": "1",  "type_name": "电影"},
    {"type_id": "2",  "type_name": "电视剧"},
    {"type_id": "3",  "type_name": "综艺"},
    {"type_id": "4",  "type_name": "动漫"},
    {"type_id": "29", "type_name": "短剧"},
]

# 各分类的类型子分类 (class 筛选, 与网站"类型"行一致; 电视剧不含短剧)
_CLASS_MAP = {
    "1": [("动作片", "5"), ("喜剧片", "6"), ("爱情片", "7"), ("科幻片", "8"),
          ("恐怖片", "9"), ("剧情片", "10"), ("战争片", "11"), ("纪录片", "12")],
    "2": [("国产剧", "13"), ("香港剧", "14"), ("台湾剧", "15"), ("欧美剧", "16"),
          ("韩国剧", "25"), ("日本剧", "26"), ("泰国剧", "27"), ("海外剧", "28"),
          ("短剧", "29")],
    "3": [("大陆综艺", "30"), ("港台综艺", "31"), ("日韩综艺", "32"), ("欧美综艺", "33")],
    "4": [("大陆动漫", "34"), ("日本动漫", "35"), ("欧美动漫", "36"),
          ("海外动漫", "37"), ("动画片", "38")],
    "29": [],
}

_AREAS = [{"n": "全部", "v": ""}] + \
         [{"n": x, "v": x} for x in
          ["大陆", "香港", "台湾", "日本", "韩国", "欧美", "泰国", "其他"]]

# 年份与网站筛选行一致: 2026-2012 + 2010 (跳过2011, 站点more折叠静态不下拉)
_YEARS = [{"n": "全部", "v": ""}] + \
         [{"n": str(y), "v": str(y)} for y in
          [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018, 2017,
           2016, 2015, 2014, 2013, 2012, 2010]]
_LANGS = [{"n": "全部", "v": ""}] + \
         [{"n": x, "v": x} for x in
          ["国语", "粤语", "英语", "日语", "韩语", "泰语", "法语"]]

_ORDERS = [{"n": "全部", "v": ""},
           {"n": "时间", "v": "time"},
           {"n": "人气", "v": "hit"},
           {"n": "评分", "v": "commend"}]

# 状态 (网站筛选页: 全部/完结/连载中 → state w/l)
_STATES = [{"n": "全部", "v": ""},
           {"n": "完结", "v": "w"},
           {"n": "连载中", "v": "l"}]

FILTERS = {}
for c in CLASSES:
    tid = c["type_id"]
    cls_vals = [{"n": "全部", "v": ""}] + \
               [{"n": n, "v": v} for n, v in _CLASS_MAP.get(tid, [])]
    FILTERS[tid] = [
        {"key": "class", "name": "类型", "value": cls_vals},
        {"key": "area", "name": "地区", "value": _AREAS},
        {"key": "year", "name": "年份", "value": _YEARS},
        {"key": "yuyan", "name": "语言", "value": _LANGS},
        {"key": "state", "name": "状态", "value": _STATES},
        {"key": "order", "name": "排序", "value": _ORDERS},
    ]


# ===================== 正则 =====================
# 分类列表卡片(box 开标签切片, 锚 href/class 顺序不定, 封面三级兜底)
_RE_BOX = re.compile(r'<div class="myui-vodlist__box">', re.I)
_RE_HREF = re.compile(r'href="(/quanneng/\d+\.html)"', re.I)
_RE_TITLE = re.compile(r'title="([^"]*)"', re.I)
_RE_BG = re.compile(r'background:\s*url\(([^)]+)\)', re.I)
_RE_ANCHOR_PIC = re.compile(
    r'(?:data-original|data-src)="([^"]+\.(?:jpg|jpeg|png|webp|gif)[^"]*)"', re.I)
_RE_IMG_PIC = re.compile(
    r'<img[^>]*?(?:data-original|data-src|src)="([^"]+\.(?:jpg|jpeg|png|webp|gif)[^"]*)"', re.I)
_RE_SUB = re.compile(r'<p class="text[^"]*">([\s\S]*?)</p>', re.I)
_RE_CARD_SCORE = re.compile(r'<span class="pic-tag pic-tag-top"[^>]*>\s*([^<]+?)\s*</span>', re.I)
_RE_NOTE = re.compile(r'<span class="pic-text[^"]*">\s*([^<]+?)\s*</span>', re.I)

# 页码 "当前/总页"
_RE_PAGE_INFO = re.compile(r'<a class="btn btn-warm">(\d+)/(\d+)</a>')
_RE_SEARCH_LIST = re.compile(
    r'id="searchList"([\s\S]*?)(?=<div class="myui-page|</div>\s*</div>\s*</div>|</body>)', re.I)
_RE_SEARCH_EMPTY = re.compile(r"无记录|暂无|没有找到|未找到", re.I)

# 详情页
_RE_H1_SUB = re.compile(
    r'<h1 class="title text-fff">\s*([^<]+?)\s*<font[^>]*>([^<]*)</font>', re.I)
_RE_H1 = re.compile(r'<h1 class="title text-fff">\s*([^<]+?)\s*</h1>', re.I)
_RE_TITLE_TAG = re.compile(r'<title>\s*([^<-]+?)\s*[-_]', re.I)

_RE_DETAIL_PIC = re.compile(r'<img[^>]*class="lazyload"[^>]*data-original="([^"]+)"', re.I)
_RE_DATA_P = re.compile(r'<p class="data[^"]*">([\s\S]*?)</p>', re.I)
_RE_DATA_LABEL = re.compile(r'(分类|类型|地区|年份|主演|导演|更新|语言)[：:]\s*')
_RE_DATA_A = re.compile(r'<a[^>]*>([\s\S]*?)</a>', re.I)
_RE_SCORE = re.compile(r'<span class="branch">([\d.]+)</span>', re.I)
_RE_UPDATE = re.compile(r'更新：</span>([\d\- :]+)</p>', re.I)

# 简介 (多层兜底: #jq 完整剧情介绍 → .desc .sketch → meta description)
_RE_INTRO_JQ = re.compile(
    r'id="jq"[\s\S]{0,600}?<div class="tab-content myui-panel_bd">([\s\S]*?)</div>',
    re.S | re.I)
_RE_INTRO_SKETCH = re.compile(
    r'<span class="sketch[^"]*">\s*([\s\S]*?)\s*<a href="#jq">', re.S | re.I)
_RE_INTRO_SEARCH = re.compile(
    r'<span class="text-muted">简介：</span>([\s\S]*?)<a href="/quanneng/', re.S | re.I)
_RE_META_DESC = re.compile(
    r'<meta[^>]*name="description"[^>]*content="([^"]*)"', re.I)

# 线路 tab + 剧集
_RE_TABS = re.compile(
    r'<a href="#(playlist\d+)" data-toggle="tab">([^<]+)</a>', re.I)
_RE_PLAYLIST_BLOCK = re.compile(
    r'<div id="(playlist\d+)" class="tab-pane[^"]*">([\s\S]*?)</div>\s*'
    r'(?=\s*(?:</div>|<div|<!--))',
    re.S | re.I)
_RE_EP = re.compile(
    r'<a title="[^"]*" href="(/play/\d+-\d+-\d+\.html)"[^>]*>([^<]+)</a>', re.I)

# 播放页明文直链
_RE_NOW = re.compile(r'var now="([^"]+)"', re.I)

# 盾特征
_RE_GUARD_TOKEN = re.compile(r'idc_search_browser=([0-9a-f]+)')


# 伦理片/成人向标题关键词黑名单 (基于站点真实伦理片标题校准的高精度词)
# 注意: 不封杀"诱惑/欲望"等宽泛词, 避免误伤《百万诱惑》《猫妖的诱惑》等正常影片
_ETHICS_KEYWORDS = (
    "伦理", "人妻", "少妇", "熟女", "未亡人", "援交", "情色", "色情",
    "欲乱", "情欲", "肉欲", "欲海", "淫", "偷情", "性爱", "做爱",
    "床戏", "一夜情", "换妻", "巨乳", "强奸", "轮奸", "乱伦", "群交",
    "奸情", "插翅难逃入洞房", "饥渴", "艳母", "艳妇", "欲妇", "骚货",
    "骚母", "密穴", "高潮床", "糜烂", "ntr", "NTR", "欧尼酱", "后宫露营",
    "鼠标光标",
)

# 正常作品白名单: 命中黑名单但属于知名正常影片, 放行 (避免误伤)
# 例: 《情色漫画老师》是知名日本动漫 エロマンガ先生; "偷情报"非"偷情"
_ETHICS_WHITELIST = (
    "情色漫画老师",   # 日本动漫 エロマンガ先生
    "情色小说家",     # 正经日本剧情剧
    "偷情报",         # "偷情报"不是"偷情"
)

# 简介中的伦理特征词 (搜索结果卡片带简介, 二次过滤)
_ETHICS_INTRO_KEYWORDS = (
    "伦理", "情色", "肉欲", "欲望纠葛", "肌肤之亲", "床笫", "肉体关系",
    "情欲纠葛", "欲火", "肉体的", "身体交换",
)


def _b36(n):
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n:
        out = chars[n % 36] + out
        n //= 36
    return out or "0"


def _is_blocked(text):
    if not text:
        return True
    return ("请稍候" in text) or ("搜索限制" in text) or ("正在验证" in text)


class Spider(Spider):

    def getName(self):
        return "全能影视"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}

        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": self.site_url + "/",
        }
        self._last_search_time = 0
        self._warmed = False
        self._play_cache = {}
        self.log("init: site=%s" % self.site_url)

    def _warm_up(self):
        if self._warmed:
            return
        try:
            self._fetch(self.site_url + "/", timeout=15)
            self._warmed = True
            self.log("预热完成")
        except Exception as e:
            self.log("预热失败: %s" % e)

    def _fetch(self, url, timeout=20, headers=None):
        """两层取数: L1 基类 fetch; L2 requests 域名直连 verify=False(壳子缺 CA 时)。"""
        self._fetch_errs = []
        h = dict(self.headers)
        if headers:
            h.update(headers)
        # L1) 标准 fetch
        try:
            rsp = self.fetch(url, headers=h, timeout=timeout)
            if hasattr(rsp, "text"):
                text = rsp.text or ""
            elif hasattr(rsp, "content"):
                text = rsp.content.decode("utf-8", "ignore")
            else:
                text = str(rsp)
            if text:
                return text
            self._fetch_errs.append("L1:空")
        except Exception as e:
            self._fetch_errs.append("L1:%s" % type(e).__name__)
            self.log("fetch FAIL %s -> %s" % (url, type(e).__name__))
        # L2) requests 域名直连
        try:
            import requests as _rq
            try:
                import urllib3 as _u3
                _u3.disable_warnings()
            except Exception:
                pass
            rsp = _rq.get(url, headers=h, timeout=timeout, verify=False)
            if hasattr(rsp, "text"):
                text = rsp.text or ""
            else:
                text = rsp.content.decode("utf-8", "ignore")
            if text:
                return text
            self._fetch_errs.append("L2:空")
        except Exception as e:
            self._fetch_errs.append("L2:%s" % type(e).__name__)
        self.log("取数全部失败 %s -> %s" % (url, "|".join(self._fetch_errs)))
        return ""


    def _fetch_guarded(self, url, timeout=20):
        """搜索/筛选盾: 显式 Cookie 请求头 + _idc_pass 重放.
        不依赖 session jar —— 本壳子基类是 requests.get 直连, 无 session."""
        token = ""
        for attempt in range(6):
            # 已取得 token 后, 后续每轮首次请求也带上, 避免翻页反复撞盾
            ex = {"Cookie": "idc_search_browser=" + token} if token else None
            text = self._fetch(url, timeout=timeout, headers=ex)
            if not _is_blocked(text):
                return text

            m = _RE_GUARD_TOKEN.search(text)
            if m:
                token = m.group(1)
                self.log("盾: 取得 token=%s..." % token[:8])

            # 模拟 JS 跳转: 带 Cookie + _idc_pass 重放
            pass_val = _b36(int(time.time() * 1000)) + \
                "".join(random.choices("0123456789abcdefghijklmnopqrstuvwxyz", k=6))
            sep = "&" if "?" in url else "?"
            replay_url = url + sep + "_idc_pass=" + pass_val
            ex2 = {"Cookie": "idc_search_browser=" + token} if token else None
            text = self._fetch(replay_url, timeout=timeout, headers=ex2)
            if not _is_blocked(text):
                return text

            if "搜索限制" in text:
                self.log("搜索限频 10 秒, 等待重试 (%d)" % attempt)
                time.sleep(10.5)
            else:
                time.sleep(2)
        self.log("盾破解失败: %s" % url)
        return ""

    def _fix_url(self, url):
        if not url:
            return ""
        url = url.strip()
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
        s = re.sub(r"\n{2,}", "\n", s)
        return s.strip()

    def _parse_detail_meta(self, html):
        """p.data 段内标签↔值二次拆分; 多 a 逗号 join; 同一标签首次非空保留(主演桌面全量份在前)。"""
        meta = {}
        if not html:
            return meta
        blob = "\n".join(_RE_DATA_P.findall(html))
        marks = [(m.start(), m.end(), m.group(1))
                 for m in _RE_DATA_LABEL.finditer(blob)]
        for i, (st, en, label) in enumerate(marks):
            end = marks[i + 1][0] if i + 1 < len(marks) else len(blob)
            rest = blob[en:end]
            links = [self._clean(a) for a in _RE_DATA_A.findall(rest)]
            links = [a for a in links if a]
            val = ", ".join(links) if links else \
                self._clean(re.sub(r"<[^>]+>", "", rest))
            val = re.sub(r"\s*\.\.+$", "", val).strip()
            if val and label not in meta:
                meta[label] = val
        return meta


    def _is_ethics(self, name):
        """过滤所有伦理片/成人向标题 (白名单例外: 知名正常作品放行)"""
        if not name:
            return False
        for w in _ETHICS_WHITELIST:
            if w in name:
                return False
        for kw in _ETHICS_KEYWORDS:
            if kw in name:
                return True
        return False

    def _is_ethics_intro(self, intro):
        """简介中的伦理特征二次过滤 (搜索结果用)"""
        if not intro:
            return False
        for kw in _ETHICS_INTRO_KEYWORDS:
            if kw in intro:
                return True
        return False

    def _main_segment(self, html):
        """主体板块: list 页锚 #type-hot 横滑墙(active 前); 筛选页主体在
        myui-panel myui-panel-bg 面板(active 筛选面板排除); 其余兜底全量。"""
        ih = html.find('id="type-hot"')
        if ih < 0:
            ih = html.find('id="index-hot"')
        ia = html.find('myui-panel active')
        if ih > 0:
            end = ia if ia > ih else len(html)
            return html[ih:end]
        bg = [m.start() for m in re.finditer(r'myui-panel myui-panel-bg', html)]
        if bg:
            best, best_n = html, 0
            for k, st in enumerate(bg):
                nxt = bg[k + 1] if k + 1 < len(bg) else len(html)
                seg = html[st:nxt]
                n = seg.count('myui-vodlist__box')
                if n > best_n:
                    best, best_n = seg, n
            if best_n > 0:
                return best
        return html


    def _extract_videos(self, html, filter_intro=False, cut_segment=True):
        """box 开标签切片; 封面三级兜底; 备注/主演/评分提取; 伦理双侧拦截。"""
        videos, seen = [], set()
        if not html:
            return videos
        seg = self._main_segment(html) if cut_segment else html
        opens = [m.start() for m in _RE_BOX.finditer(seg)]
        for i, op in enumerate(opens):
            end = opens[i + 1] if i + 1 < len(opens) else len(seg)
            box = seg[op:end]
            mh = _RE_HREF.search(box)
            if not mh:
                continue
            href = mh.group(1).replace("&amp;", "&")
            if href in seen:
                continue
            mt = _RE_TITLE.search(box)
            title = mt.group(1) if mt else ""
            pic = ""
            mb = _RE_BG.search(box)
            if mb:
                pic = mb.group(1)
            if not pic:
                ma = _RE_ANCHOR_PIC.search(box)
                pic = ma.group(1) if ma else ""
            if not pic:
                mi = _RE_IMG_PIC.search(box)
                pic = mi.group(1) if mi else ""
            ms = _RE_SUB.search(box)
            subtitle = self._clean(ms.group(1)) if ms else ""
            subtitle = re.sub(r"^(主演|导演|地区|年份|类型)[：:]\s*", "", subtitle)
            subtitle = re.sub(r"\s+", ", ", subtitle).strip(", ")
            msc = _RE_CARD_SCORE.search(box)
            score = self._clean(msc.group(1)) if msc else ""
            mn = _RE_NOTE.search(box)
            note = self._clean(mn.group(1)) if mn else ""
            remarks = note or score
            name = self._clean(title)[:100] or href
            if self._is_ethics(name):
                continue
            if filter_intro and self._is_ethics_intro(subtitle):
                continue
            seen.add(href)
            videos.append({
                "vod_id": href,
                "vod_name": name,
                "vod_pic": self._fix_url(pic) if pic else "",
                "vod_remarks": remarks,
                "vod_subtitle": subtitle,
            })
        return videos

    def _page_count(self, html):
        m = _RE_PAGE_INFO.search(html)
        if m:
            try:
                return max(int(m.group(2)), 1)
            except Exception:
                pass
        if not html:
            return 1
        return 1

    # ================= TVBox 接口 =================
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        try:
            return self._home_video_impl()
        except Exception as e:
            self.log("home FAIL %s" % e)
            return {"list": []}

    def _home_video_impl(self):
        self._warm_up()
        html = self._fetch(self.site_url + "/")
        videos = self._extract_videos(html, cut_segment=False)
        self.log("home: %d 条" % len(videos))
        return {"list": videos}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            return self._category_impl(tid, pg, filter, extend)
        except Exception as e:
            self.log("category FAIL %s" % e)
            return {"list": [], "page": 1, "pagecount": 1, "limit": 15, "total": 0}
    def _category_impl(self, tid, pg, filter, extend):
        self._warm_up()
        page = int(pg) if pg else 1
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not extend:
            extend = {}
        for k in list(extend.keys()):
            if extend[k] in ("", None, "全部"):
                del extend[k]

        real_tid = str(tid)
        if extend.get("class"):
            real_tid = str(extend["class"])
            del extend["class"]

        _VALID = set("1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 "
                      "25 26 27 28 29 30 31 32 33 34 35 36 37 38".split())
        if real_tid not in _VALID:
            real_tid = str(tid)
        if real_tid not in _VALID:
            real_tid = "2"

        area = extend.get("area", "")
        year = extend.get("year", "")
        yuyan = extend.get("yuyan", "")
        state = extend.get("state", "")
        order = extend.get("order", "")

        if not (area or year or yuyan or state or order):
            if page <= 1:
                url = "%s/list/%s.html" % (self.site_url, real_tid)
            else:
                url = "%s/list/%s-%d.html" % (self.site_url, real_tid, page)
            self.log("category: %s" % url)
            html = self._fetch(url)
            limit = 15
        else:
            params = {"page": page, "searchtype": "5", "tid": real_tid}
            if area:
                params["area"] = area
            if year:
                params["year"] = year
            if yuyan:
                params["yuyan"] = yuyan
            if state:
                params["state"] = state
            if order:
                params["order"] = order
            url = "%s/search.php?%s" % (self.site_url, urllib.parse.urlencode(params))
            self.log("filter: %s" % url)
            html = self._fetch_guarded(url)
            limit = 48

        videos = self._extract_videos(html)
        pagecount = self._page_count(html)
        self.log("  %d 条, 总页数: %s" % (len(videos), pagecount))
        return {
            "list": videos, "page": page, "pagecount": pagecount,
            "limit": limit, "total": limit * pagecount,
        }
    def searchContent(self, key, quick, pg="1"):
        try:
            page = int(pg) if pg else 1
            params = {"searchword": str(key), "page": page}
            url = self.site_url + "/so.php?" + urllib.parse.urlencode(params)
            self.log("search: %s" % url)
            html = self._fetch(url)
            seg_m = _RE_SEARCH_LIST.search(html)
            seg = seg_m.group(1) if seg_m else ""
            if _RE_SEARCH_EMPTY.search(seg) or seg.count("myui-vodlist__box") == 0:
                videos = []
            else:
                videos = self._extract_videos(seg, filter_intro=True, cut_segment=False)
            return {
                "list": videos, "page": page,
                "pagecount": self._page_count(seg or html),
                "limit": 48, "total": len(videos),
            }
        except Exception as e:
            self.log("search FAIL %s" % e)
            return {"list": [], "page": 1, "pagecount": 1, "limit": 48, "total": 0}


    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    def detailContent(self, ids):
        try:
            return self._detail_impl(ids)
        except Exception as e:
            self.log("detail FAIL %s" % e)
            return {"list": []}

    def _detail_impl(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0])
        url = vod_id if vod_id.startswith("http") else self._fix_url(vod_id)
        self.log("detail: %s" % url)

        html = self._fetch(url)
        if not html:
            return {"list": []}

        # ===== 标题 + 副标题 =====
        name, sub = "", ""
        m = _RE_H1_SUB.search(html)
        if m:
            name = self._clean(m.group(1))
            sub = self._clean(m.group(2))
        if not name:
            m = _RE_H1.search(html)
            if m:
                name = self._clean(m.group(1))
        if not name:
            m = _RE_TITLE_TAG.search(html)
            if m:
                name = self._clean(m.group(1))
        name = name or vod_id

        # ===== 伦理片拦截: 详情页也必须拦 (防止历史/收藏/直链点进去看到) =====
        if self._is_ethics(name):
            self.log("伦理片详情已拦截: %s" % name[:40])
            return {"list": []}

        # ===== 元信息 =====
        meta = self._parse_detail_meta(html)
        cat_name = meta.get("分类") or meta.get("类型") or ""
        area = meta.get("地区", "")
        year = meta.get("年份", "")
        actor = re.sub(r"\s*\.\.+$", "", meta.get("主演", "")).strip(", ")
        director = re.sub(r"\s*\.\.+$", "", meta.get("导演", "")).strip(", ")
        update_t = meta.get("更新", "")
        score = ""
        m = _RE_SCORE.search(html)
        if m:
            score = m.group(1)


        # ===== 简介 =====
        content = ""
        m = _RE_INTRO_JQ.search(html)
        if m:
            content = self._clean(m.group(1))
        if not content:
            m = _RE_INTRO_SKETCH.search(html)
            if m:
                content = self._clean(m.group(1))
        if not content:
            m = _RE_INTRO_SEARCH.search(html)
            if m:
                content = self._clean(m.group(1))
        if not content:
            m = _RE_META_DESC.search(html)
            if m:
                content = self._clean(m.group(1))

        # 简介 = 前缀 + 网站剧情介绍 (不附加任何自制元信息)
        if content:
            content = INTRO_PREFIX + "\n" + content
        else:
            content = INTRO_PREFIX

        # ===== 线路 + 剧集 (按 tab 顺序, 剧集正序) =====
        blocks = {}
        for pid, body in _RE_PLAYLIST_BLOCK.findall(html):
            blocks[pid] = body

        play_from, play_url = [], []
        for pid, line_name in _RE_TABS.findall(html):
            if pid in play_from:
                continue
            body = blocks.get(pid)
            if not body:
                continue
            eps = _RE_EP.findall(body)
            if not eps:
                continue
            line_name = self._clean(line_name)
            ep_map, seen_nid = {}, set()
            for h, n in eps:
                mn = re.search(r"-(\d+)\.html", h)
                nid = int(mn.group(1)) if mn else len(ep_map) + 1
                if nid in seen_nid:
                    continue
                seen_nid.add(nid)
                ep_map[nid] = (self._clean(n) or ("第%02d集" % (nid + 1)),
                               self._fix_url(h))
            items = ["%s$%s" % (t, u) for _, (t, u) in sorted(ep_map.items())]
            play_from.append(line_name)
            play_url.append("#".join(items))

        self.log("  线路: %s" % play_from)
        if not play_from:
            return {"list": []}

        pic = ""
        mp = _RE_DETAIL_PIC.search(html)
        if mp:
            pic = mp.group(1)
        if not pic:
            mi = _RE_IMG_PIC.search(html)
            pic = mi.group(1) if mi else ""

        return {"list": [{
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": self._fix_url(pic) if pic else "",
            "vod_content": content,
            "vod_actor": actor,
            "vod_director": director,
            "vod_area": area,
            "vod_year": year,
            "vod_score": score,
            "vod_class": cat_name,
            "vod_subtitle": ("更新：%s" % update_t) if update_t else "",
            "vod_remarks": sub or ("%d条线路" % len(play_from)),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }]}
    def playerContent(self, flag, id, vipFlags):
        try:
            return self._player_impl(flag, id, vipFlags)
        except Exception as e:
            self.log("player FAIL %s" % e)
            return {"parse": 1, "playUrl": "", "url": "", "header": {}}

    def _player_impl(self, flag, id, vipFlags):
        raw = str(id)
        play_page = raw if raw.startswith("http") else self._fix_url(raw)
        self.log("player: %s" % play_page)
        now = int(time.time())
        if raw in self._play_cache:
            ts, res = self._play_cache[raw]
            if now - ts < 600:
                return res

        html = self._fetch(play_page, headers={"Referer": self.site_url + "/"})
        mt = _RE_TITLE_TAG.search(html)
        if mt and self._is_ethics(self._clean(mt.group(1))):
            self.log("伦理片播放已拦截")
            return {"parse": 1, "playUrl": "", "url": "", "header": {}}

        m3u8 = ""
        m = _RE_NOW.search(html)
        if m:
            m3u8 = m.group(1).replace("\\/", "/").replace("&amp;", "&")

        if m3u8 and ("m3u8" in m3u8.lower() or ".mp4" in m3u8.lower()):
            m3u8 = self._resolve_master(m3u8)
            self.log("  => 明文直链: %s" % m3u8[:160])
            res = {"parse": 0, "playUrl": "", "url": m3u8,
                   "header": {"User-Agent": UA}}
            self._play_cache[raw] = (now, res)
            return res

        res = {"parse": 1, "playUrl": "", "url": play_page,
               "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        self._play_cache[raw] = (now, res)
        return res
    def _resolve_master(self, url):
        """master m3u8 解析到首条子流; 裸子流/mp4/异常原样返回。"""
        try:
            if ".m3u8" not in url.lower():
                return url
            rsp = self.fetch(url, headers={"User-Agent": UA}, timeout=15)
            text = rsp.text if hasattr(rsp, "text") else \
                rsp.content.decode("utf-8", "ignore")
            if "#EXT-X-STREAM-INF" not in text:
                return url
            sub = [ln.strip().replace("\\/", "/")
                   for ln in text.splitlines()
                   if ln.strip() and not ln.strip().startswith("#")]
            if not sub:
                return url
            return urllib.parse.urljoin(url, sub[0])
        except Exception as e:
            self.log("master resolve FAIL %s" % e)
            return url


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
            rsp = self.fetch(url, headers={
                "User-Agent": UA, "Referer": self.site_url + "/"}, timeout=15)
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
