# coding=utf-8
"""
暮色影院 www.msyy.tv (备用 www.msyy.top) | TVBox Python 爬虫 
关键:
  - 列表/分类/筛选走站点同源 POST /index.php/api/vod (key=MD5('DS'+time+Uid))
  - 搜索走官方 /api.php/provide/vod/?ac=detail&wd= (免搜索页验证码)
  - 详情页资源列表 tab 与分集按 DOM 顺序对齐
  - 播放页 var player_aaaa 解出真实 m3u8 (encrypt 0/1/2), 直出 parse:0
  - 多域名自动切换 (永久域/备用域), 零缓存实时同步
  - 简介添加固定前缀 INTRO_PREFIX
"""
import re
import sys
import json
import time
import base64
import hashlib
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
            method = kw.pop('method', 'GET')
            data = kw.pop('data', None)
            if method == 'POST':
                r = self._sess.post(url, headers=headers, data=data,
                                    timeout=timeout, **kw)
            else:
                r = self._sess.get(url, headers=headers, timeout=timeout, **kw)
            r.encoding = 'utf-8'
            return r

        def log(self, *a, **kw):
            try:
                print("[msyy]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://www.msyy.tv"
SITES = ["https://www.msyy.tv", "https://www.msyy.top"]
SIGN_SALT = "DS"
SIGN_UID = "DCC147D11943AF75"
API_VOD = "/index.php/api/vod"
API_PROVIDE = "/api.php/provide/vod/"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/static/ds3/img/null.png"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 网站首页导航一级频道实测快照(仅7个, 与网站导航完全一致; 每次 homeContent 现抓覆盖)
CLASSES = [
    {"type_id": "63", "type_name": "电影"},
    {"type_id": "64", "type_name": "电视剧"},
    {"type_id": "66", "type_name": "综艺"},
    {"type_id": "65", "type_name": "动漫"},
    {"type_id": "67", "type_name": "短剧"},
    {"type_id": "68", "type_name": "纪录片"},
    {"type_id": "127", "type_name": "体育赛事"},
]

# 筛选面板"分类"行: 父级频道 -> 子频道tid与名称(网络不可达时兜底, 每次现抓覆盖)
_SUBS = {
    "63": [("70", "剧情片"), ("71", "动作片"), ("73", "喜剧片"),
           ("81", "科幻片"), ("75", "恐怖片"), ("77", "惊悚片"),
           ("79", "爱情片"), ("83", "动画电影"), ("94", "战争片")],
    "64": [("84", "国产剧"), ("85", "港剧"), ("86", "韩剧"), ("87", "日剧"),
           ("88", "泰剧"), ("89", "台剧"), ("90", "欧美剧"), ("92", "其他剧")],
    "66": [("97", "大陆综艺"), ("98", "港台综艺"), ("100", "日韩综艺"),
           ("102", "欧美综艺")],
    "65": [("117", "欧美动漫"), ("118", "日韩动漫"), ("120", "国产动漫"),
           ("123", "其他动漫")],
    "67": [("110", "重生民国"), ("105", "穿越现代"), ("106", "反转爽剧"),
           ("107", "言情总裁"), ("108", "现代都市"), ("109", "古装仙侠"),
           ("111", "悬疑烧脑")],
    "127": [("128", "篮球"), ("129", "足球"), ("130", "网球"), ("131", "斯诺克")],
}
_PARENT = {}
for _par, _items in _SUBS.items():
    for _tid, _nm in _items:
        _PARENT[_tid] = _par

# 一级频道筛选实测快照(网络不可达时兜底), homeContent(filter=True) 每次现抓覆盖
_AREAS = ["全部", "中国大陆", "中国香港", "中国台湾", "美国", "英国", "法国",
          "意大利", "德国", "日本", "韩国", "泰国"]
_LANGS = ["全部", "国语", "英语", "粤语", "闽南语", "韩语", "日语", "法语",
          "德语", "其它"]
_TYPES = ["全部", "动作", "奇幻", "古装", "历史", "喜剧", "科幻", "恐怖",
          "悬疑", "犯罪", "爱情", "都市", "剧情", "战争"]
_YEARS = ["全部"] + [str(y) for y in range(2026, 2004, -1)]
_SORTS = [{"n": "按最新", "v": "time"}, {"n": "按最热", "v": "hits"},
          {"n": "按评分", "v": "score"}]


def _sort_row():
    return {"key": "by", "name": "排序", "value": _SORTS}


def _opt_row(key, name, vals):
    return {"key": key, "name": name,
            "value": [{"n": x, "v": "" if x == "全部" else x} for x in vals]}


def _cat_row(tid):
    items = [{"n": "全部", "v": str(tid)}]
    for sub, nm in _SUBS.get(str(tid), []):
        items.append({"n": nm, "v": sub})
    return {"key": "type", "name": "分类", "value": items}


FILTERS = {
    "63": [_cat_row("63"), _opt_row("area", "地区", _AREAS),
           _opt_row("year", "年份", _YEARS), _sort_row()],
    "64": [_cat_row("64"), _opt_row("class", "类型", _TYPES),
           _opt_row("year", "年份", _YEARS), _sort_row()],
    "66": [_cat_row("66"), _opt_row("year", "年份", _YEARS), _sort_row()],
    "65": [_cat_row("65"), _opt_row("class", "类型", _TYPES),
           _opt_row("year", "年份", _YEARS), _sort_row()],
    "67": [_cat_row("67"), _sort_row()],
    "68": [_opt_row("area", "地区", _AREAS), _opt_row("lang", "语言", _LANGS),
           _sort_row()],
    "127": [_cat_row("127"), _sort_row()],
}
for _sub, _par in _PARENT.items():
    FILTERS[_sub] = FILTERS[_par]

_DIM_NAMES = {"area": "地区", "year": "年份", "class": "类型",
              "lang": "语言", "version": "版本", "state": "状态",
              "letter": "字母"}
_FILTER_KEYS = ("class", "area", "year", "lang", "version", "state", "letter")

# 成人/伦理精确剔除词(不误杀正常片名)
_ADULT_WORDS = (
    "成人", "伦理", "乱伦", "色情", "性爱", "做爱", "艳照", "裸体",
    "AV大片", "午夜成人", "三级片", "风流寡妇", "肉体", "情欲",
)
_SAFE_WORDS = ("纪录片", "历史", "科学", "自然", "传记", "教育")

# ===================== 正则 =====================
_RE_NAV_A = re.compile(
    r'<a[^>]*href="/vodshow/id/(\d+)\.html"[^>]*>([\s\S]{0,120}?)</a>', re.I)
_RE_EM = re.compile(r'<em[^>]*></em>')
_RE_TAG = re.compile(r'<[^>]+>')

_RE_CARD = re.compile(
    r'<div class="public-list-box public-pic-b[^"]*"[^>]*>([\s\S]*?)(?=<div class="public-list-box public-pic-b|</div>\s*<div class="top-back|<script|$)',
    re.S)
_RE_CARD_HREF = re.compile(r'href="(/vod/(\d+)\.html)"', re.I)
_RE_CARD_TITLE = re.compile(r'\btitle="([^"]*)"', re.I)
_RE_CARD_DATA_SRC = re.compile(r'\bdata-src="([^"]*)"', re.I)
_RE_CARD_SRC = re.compile(r'\bsrc="([^"]*)"', re.I)
_RE_CARD_SUB = re.compile(
    r'class="public-list-subtitle[^"]*"[^>]*>([\s\S]*?)</div>', re.I)
_RE_CARD_PRT = re.compile(
    r'class="public-prt[^"]*"[^>]*>([\s\S]*?)</span>', re.I)
_RE_CARD_SCORE = re.compile(
    r'class="public-list-prb[^"]*"[^>]*>[\s\S]*?>([\d.]+)<', re.I)

_RE_FILTER_ROW = re.compile(
    r'<div class="filter-text[^"]*"><span>([^<]+)</span></div>\s*'
    r'<ul class="swiper-wrapper">([\s\S]*?)</ul>', re.S)
_RE_FILTER_OPT = re.compile(
    r'<li[^>]*data-type="([^"]+)"[^>]*data-val="([^"]*)"[^>]*>\s*'
    r'<a[^>]*>([\s\S]*?)</a>', re.S)

_RE_PLAYER_AA = re.compile(r'var\s+player_aaaa\s*=\s*(\{[\s\S]*?\})\s*;', re.S)
_RE_URL_QUOTED = re.compile(r'"url"\s*:\s*"([^"]+)"')
_RE_ENCRYPT = re.compile(r'"encrypt"\s*:\s*"?(\d+)"?')
_RE_EMBED_URL = re.compile(r'addons/dplayer/\?url=([^"\'&\s<]+)', re.I)
_RE_M3U8_URL = re.compile(r'https?://[^\s"\'<>\\]+?\.m3u8(?:\?[^\s"\'<>\\]*)?', re.I)
_RE_STREAM_INF = re.compile(r'#EXT-X-STREAM-INF:([^\n]*)\n([^\n]+)', re.I)
_RE_BANDWIDTH = re.compile(r'BANDWIDTH=(\d+)', re.I)

_RE_H1 = re.compile(r'<h1[^>]*class="slide-info-title"[^>]*>([\s\S]*?)</h1>', re.I)
_RE_DETAIL_PIC = re.compile(
    r'<div class="detail-pic">[\s\S]*?data-src="([^"]+)"', re.I)
_RE_INFO_BLOCK = re.compile(r'<div class="slide-info hide">([\s\S]*?)</div>', re.I)
_RE_FIELD = re.compile(
    r'<strong[^>]*>\s*(备注|导演|演员|更新|类型|地区|年份|语言|评分)\s*[:：]\s*</strong>([\s\S]*)', re.I)
_RE_SLASH_TEXT = re.compile(r'<span class="slash">[^<]*</span>')
_RE_REMARKS_LINKS = re.compile(
    r'<span class="slide-info-remarks">[\s\S]*?</span>', re.I)
_RE_TEXT = re.compile(r'<[^>]+>')
_RE_INTRO = re.compile(
    r'<div id="height_limit"[^>]*>([\s\S]*?)</div>', re.I)
_RE_ANTOLOGY = re.compile(
    r'<div class="anthology-tab[^"]*">([\s\S]*?)</div>\s*'
    r'<div class="anthology-list[^"]*">([\s\S]*?)</div></div>', re.S)
_RE_BADGE = re.compile(r'<span class="badge"[^>]*>[\s\S]*?</span>', re.I)
_RE_TAB_A = re.compile(r'<a[^>]*>([\s\S]*?)</a>', re.I)
_RE_LIST_BOX = re.compile(
    r'<div class="anthology-list-box[^"]*">\s*<div>([\s\S]*?)</div>\s*</div>', re.S)
_RE_EP_A = re.compile(
    r'<a[^>]*href="([^"]*/play/[^\"]+)"[^>]*>([\s\S]*?)</a>', re.I)


class Spider(Spider):

    def getName(self):
        return "暮色影院"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        if isinstance(self.extend, str):
            self.extend = {}

        sites = []
        cfg_site = self.extend.get("site")
        cfg_sites = self.extend.get("sites")
        if isinstance(cfg_sites, list) and cfg_sites:
            for s in cfg_sites:
                if isinstance(s, str) and s.startswith("http"):
                    sites.append(s.rstrip("/"))
        if isinstance(cfg_site, str) and cfg_site.startswith("http"):
            site = cfg_site.rstrip("/")
            if site in sites:
                sites.remove(site)
            sites.insert(0, site)
        for s in SITES:
            if s not in sites:
                sites.append(s)
        self.sites = sites or [HOST]
        self.site_url = self.sites[0]

        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Referer": self.site_url + "/",
        }
        self.default_pic = DEFAULT_PIC
        self._ua_flip = 0
        self._try_idx = 0
        self.log("init: site=%s sites=%s" % (self.site_url, len(self.sites)))

    # ---------- 网络层: 多域自动选择 + 多通道, 零缓存 ----------
    def _ua(self):
        return UA if (self._ua_flip % 2 == 0) else (
            "Mozilla/5.0 (Linux; Android 12; Pixel 6) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

    def _raw_get(self, url, headers, timeout, method="GET", data=None):
        h = dict(headers)
        h["User-Agent"] = self._ua()
        try:
            kw = {"headers": h, "timeout": timeout}
            if method == "POST":
                rsp = self.fetch(url, method="POST", data=data, **kw)
            else:
                rsp = self.fetch(url, **kw)
            code, txt = self._rsp_text(rsp)
            if code == 200 and txt:
                return code, txt
        except Exception as e:
            self.log("base.fetch fail: %s" % e)

        try:
            import requests as _rq
            try:
                import urllib3
                urllib3.disable_warnings()
            except Exception:
                pass
            sess = getattr(self, "_session", None)
            if sess is None:
                sess = _rq.Session()
                sess.verify = False
                self._session = sess
            if method == "POST":
                r = sess.post(url, headers=h, data=data, timeout=timeout)
            else:
                r = sess.get(url, headers=h, timeout=timeout)
            r.encoding = "utf-8"
            return r.status_code, r.text or ""
        except Exception as e:
            self.log("requests fail: %s" % e)

        try:
            import urllib.request as _ur
            import ssl as _ssl
            ctx = _ssl._create_unverified_context()
            if method == "POST":
                body = urllib.parse.urlencode(data or {}).encode("utf-8")
                req = _ur.Request(url, data=body, headers=h, method="POST")
            else:
                req = _ur.Request(url, headers=h)
            with _ur.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.getcode(), r.read().decode("utf-8", "ignore")
        except Exception as e:
            self.log("urllib fail: %s" % e)
        return 0, ""

    def _rsp_text(self, rsp):
        code = 200
        if hasattr(rsp, "status_code"):
            code = rsp.status_code
        elif hasattr(rsp, "code"):
            try:
                code = int(rsp.code)
            except Exception:
                code = 200
        txt = ""
        if hasattr(rsp, "text"):
            txt = rsp.text or ""
        elif hasattr(rsp, "content"):
            if isinstance(rsp.content, bytes):
                txt = rsp.content.decode("utf-8", "ignore")
            else:
                txt = str(rsp.content)
        else:
            txt = str(rsp)
        return code, txt

    def _looks_ok(self, txt, mode="html"):
        if not txt:
            return False
        if mode == "json":
            s = txt.lstrip()
            return (s.startswith("{") or s.startswith("[")) and len(s) > 10
        low = txt[:6000].lower()
        return ("<html" in low or "</body" in low or "<div" in low
                or "<li" in low or "<ul" in low)

    def _ensure(self):
        if not hasattr(self, "headers") or not hasattr(self, "sites"):
            self.init()

    def _fetch(self, path, timeout=15, headers=None, mode="html",
               method="GET", data=None):
        """按站点列表逐个尝试: 主域不通自动切备用域, 且同路径重试一次."""
        self._ensure()
        h = dict(self.headers)
        if headers:
            h.update(headers)
        n = len(self.sites)
        start = self._try_idx % n
        for k in range(n):
            idx = (start + k) % n
            host = self.sites[idx]
            url = path if path.startswith("http") else (host + path)
            hh = dict(h)
            hh["Referer"] = host + "/"
            code, txt = self._raw_get(url, hh, timeout, method, data)
            if code == 200 and self._looks_ok(txt, mode):
                self._try_idx = idx
                self.site_url = host
                self._ua_flip ^= 1
                return txt
            self.log("fetch fail host=%s code=%s len=%d" % (host, code, len(txt)))
        return ""

    def _sign_data(self, base):
        ts = str(int(time.time()))
        d = {"type": "", "class": "", "area": "", "lang": "",
             "version": "", "state": "", "letter": "", "page": "1"}
        for k, v in base.items():
            if v is not None:
                d[k] = str(v)
        d["time"] = ts
        d["key"] = hashlib.md5((SIGN_SALT + ts + SIGN_UID).encode("utf-8")).hexdigest()
        return d

    def _api_post(self, params):
        data = self._sign_data(params)
        h = {"X-Requested-With": "XMLHttpRequest",
             "Origin": self.site_url,
             "Accept": "application/json, text/javascript, */*; q=0.01"}
        txt = self._fetch(API_VOD, timeout=15, headers=h, mode="json",
                          method="POST", data=data)
        if not txt:
            return {}
        try:
            j = json.loads(txt)
            if isinstance(j, dict) and int(j.get("code") or 0) == 1:
                return j
        except Exception:
            pass
        return {}

    def _api_get(self, query):
        txt = self._fetch(API_PROVIDE + "?" + query, timeout=15,
                          headers={"Accept": "application/json, */*"},
                          mode="json")
        if not txt:
            return {}
        try:
            j = json.loads(txt)
            if isinstance(j, dict) and int(j.get("code") or 0) == 1:
                return j
        except Exception:
            pass
        return {}

    def _fix_url(self, url):
        self._ensure()
        if not url:
            return ""
        url = str(url).strip().replace("\\/", "/").replace("&amp;", "&")
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("http"):
            return url
        if url.startswith("/"):
            return self.site_url + url
        return self.site_url + "/" + url.lstrip("/")

    def _clean(self, s):
        if not s:
            return ""
        s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
        s = _RE_TAG.sub("", s)
        s = (s.replace("&nbsp;", " ").replace("\xa0", " ")
              .replace("&amp;", "&").replace("&quot;", '"')
              .replace("&#39;", "'").replace("&lt;", "<")
              .replace("&gt;", ">"))
        try:
            import html as _html
            s = _html.unescape(s)
        except Exception:
            pass
        s = re.sub(r"[ \t\r\f\v]+", " ", s)
        s = re.sub(r"\n{2,}", "\n", s)
        return s.strip()

    def _is_adult(self, name):
        if not name:
            return False
        low = str(name).lower()
        if any(w in low for w in _SAFE_WORDS):
            return False
        return any(w in low for w in _ADULT_WORDS)

    # ---------- 首页 ----------
    def _parse_classes(self, html):
        """只取头部导航一级影片频道(与网站导航数量/顺序/名称完全一致)."""
        i = html.find('class="head-nav')
        zone = html[i:html.find("</ul>", i)] if i >= 0 else html
        classes = []
        seen = set()
        for m in _RE_NAV_A.finditer(zone):
            tid = m.group(1)
            nm = self._clean(_RE_EM.sub("", m.group(2)))
            if not nm or nm in ("首页", "更多") or tid in seen:
                continue
            if nm in ("IPTV", "音乐"):
                continue
            seen.add(tid)
            classes.append({"type_id": tid, "type_name": nm})
        return classes

    def _parse_filter_html(self, html, tid):
        """从 /vodshow/id/{tid}.html 现抓筛选面板, 逐行逐项与网站一致."""
        i = html.find('ec-casc-list')
        j = html.find('id="dataList"')
        if i < 0:
            return FILTERS.get(tid, [_sort_row()])
        zone = html[i:j if j > i else len(html)]
        rows = []
        seen = set()
        subs = []
        for rm in _RE_FILTER_ROW.finditer(zone):
            rname = self._clean(rm.group(1))
            body = rm.group(2)
            if rname == "频道":
                continue
            if rname == "分类":
                # 子频道筛选行: 选项 href 为 /vodshow/id/{subtid}.html
                for sm in re.finditer(
                        r'<a[^>]*href="/vodshow/id/(\d+)\.html"[^>]*>([\s\S]*?)</a>',
                        body, re.I):
                    sid = sm.group(1)
                    sname = self._clean(sm.group(2))
                    if sid and sid not in [x[0] for x in subs]:
                        subs.append((sid, sname))
                continue
            opts = []
            opt_seen = set()
            dim = ""
            for om in _RE_FILTER_OPT.finditer(body):
                dtype = om.group(1).strip()
                val = om.group(2).strip().replace("&amp;", "&")
                label = self._clean(om.group(3))
                if dtype not in _FILTER_KEYS or dtype in seen:
                    continue
                dim = dtype
                key = val if val else "__ALL__"
                if key in opt_seen:
                    continue
                opt_seen.add(key)
                opts.append({"n": label or (val if val else "全部"),
                             "v": val})
            if dim and opts:
                seen.add(dim)
                if not any(o["v"] == "" for o in opts):
                    opts.insert(0, {"n": "全部", "v": ""})
                rows.append({"key": dim, "name": rname or _DIM_NAMES.get(dim, dim),
                             "value": opts})
        if subs:
            _SUBS[str(tid)] = subs
            for sid, _nm in subs:
                _PARENT[sid] = str(tid)
            rows.insert(0, _cat_row(tid))
        sorts = []
        for sm in re.finditer(
                r'<a[^>]*data-type="(time|hits|score)"[^>]*>([\s\S]*?)</a>',
                zone, re.I):
            v = sm.group(1)
            n = self._clean(sm.group(2))
            if v not in [x["v"] for x in sorts]:
                sorts.append({"n": n, "v": v})
        if sorts:
            rows.append({"key": "by", "name": "排序", "value": sorts})
        return rows if rows else FILTERS.get(tid, [_sort_row()])

    def _warm_filters(self):
        """后台线程现抓一级频道筛选面板, 自愈首屏快照; 绝不阻塞首屏."""
        def _job():
            try:
                for c in CLASSES:
                    tid = c["type_id"]
                    h = self._fetch("/vodshow/id/%s.html" % tid, timeout=12)
                    if h and 'id="dataList"' in h:
                        rows = self._parse_filter_html(h, tid)
                        if rows:
                            FILTERS[tid] = rows
                            for sub, par in _PARENT.items():
                                if par == tid:
                                    FILTERS[sub] = rows
            except Exception as e:
                self.log("warm filters: %s" % e)
        try:
            import threading as _th
            t = _th.Thread(target=_job)
            t.daemon = True
            t.start()
        except Exception:
            pass

    def homeContent(self, filter=False):
        home = self._fetch("/", timeout=15)
        classes = self._parse_classes(home) or list(CLASSES)
        if filter:
            # 按一级频道现抓筛选面板(与网站逐项一致), 并发提速
            tops = [c["type_id"] for c in classes]
            got = {}
            try:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=6) as pool:
                    futs = {}
                    for tid in tops:
                        futs[pool.submit(self._fetch,
                                         "/vodshow/id/%s.html" % tid, 12)] = tid
                    for fut, tid in futs.items():
                        try:
                            h = fut.result()
                        except Exception:
                            h = ""
                        if h and 'id="dataList"' in h:
                            rows = self._parse_filter_html(h, tid)
                            if rows:
                                got[tid] = rows
            except Exception:
                got = {}
            if len(got) < len(tops):
                for tid in tops:
                    if tid not in got:
                        h = self._fetch("/vodshow/id/%s.html" % tid, timeout=12)
                        if h and 'id="dataList"' in h:
                            got[tid] = self._parse_filter_html(h, tid)
            for tid, rows in got.items():
                FILTERS[tid] = rows
                for sub, par in _PARENT.items():
                    if par == tid:
                        FILTERS[sub] = rows
        return {"class": classes, "filters": FILTERS}

    def _parse_cards(self, html):
        videos = []
        seen = set()
        for cm in _RE_CARD.finditer(html):
            card = cm.group(1)
            mh = _RE_CARD_HREF.search(card)
            if not mh:
                continue
            href, vid = mh.group(1), mh.group(2)
            if href in seen:
                continue
            seen.add(href)
            mt = _RE_CARD_TITLE.search(card)
            name = self._clean(mt.group(1)) if mt else ""
            mp = _RE_CARD_DATA_SRC.search(card)
            if not mp:
                mp = _RE_CARD_SRC.search(card)
            pic = self._fix_url(mp.group(1)) if mp else self.default_pic
            if not mp or "data:image" in pic:
                pic = self.default_pic
            sub = ""
            ms = _RE_CARD_SUB.search(card)
            if ms:
                sub = self._clean(ms.group(1))
            if not sub:
                mp2 = _RE_CARD_PRT.search(card)
                if mp2:
                    sub = self._clean(mp2.group(1))
            if not sub:
                msc = _RE_CARD_SCORE.search(card)
                if msc:
                    sub = msc.group(1)
            videos.append({
                "vod_id": href,
                "vod_name": name or vid,
                "vod_pic": pic,
                "vod_remarks": sub,
            })
        if not videos:
            # 兜底: 顺序扫描 /vod/{id}.html 与 data-src
            hrefs = [(m.group(1), m.group(2)) for m in _RE_CARD_HREF.finditer(html)]
            pics = [self._fix_url(m.group(1)) for m in _RE_CARD_DATA_SRC.finditer(html)
                    if m.group(1) and "data:image" not in m.group(1)]
            for i, (href, vid) in enumerate(hrefs):
                if href in seen:
                    continue
                seen.add(href)
                videos.append({
                    "vod_id": href,
                    "vod_name": vid,
                    "vod_pic": pics[i] if i < len(pics) else self.default_pic,
                    "vod_remarks": "",
                })
        return videos

    def homeVideoContent(self):
        html = self._fetch("/", timeout=15)
        videos = self._parse_cards(html)
        return {"list": videos}

    # ---------- 分类/筛选 ----------
    def categoryContent(self, tid, pg, filter, extend):
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        page = int(pg) if pg else 1
        params = {"type": str(tid), "page": str(page)}
        # "分类"筛选行选中的是子频道tid, 与网站 /vodshow/id/{subtid}.html 一致
        sub_tid = str(extend.get("type") or "").strip()
        if sub_tid.isdigit():
            params["type"] = sub_tid
        for k in _FILTER_KEYS + ("by",):
            v = extend.get(k)
            if v is None:
                continue
            v = str(v).strip()
            if v and v != "全部":
                params[k] = v

        j = self._api_post(params)
        raw = j.get("list") if isinstance(j.get("list"), list) else []
        ajax = j.get("ajax") if isinstance(j.get("ajax"), dict) else {}
        # 卡片副标题模式与网站 HTML.Title(ajax.vod_bottom, data) 完全一致
        bottom = str(ajax.get("vod_bottom") or "3")
        videos = []
        for it in raw:
            name = str(it.get("vod_name") or "")
            if self._is_adult(name):
                continue
            vid = it.get("vod_id")
            if vid is None:
                continue
            pic = self._fix_url(it.get("vod_pic") or "")
            if not it.get("vod_pic"):
                pic = self.default_pic
            if bottom == "2":
                sub = str(it.get("vod_sub") or "") or str(it.get("vod_actor") or "")
            elif bottom == "4":
                sub = str(it.get("vod_remarks") or "") or str(it.get("vod_serial") or "")
            else:
                sub = str(it.get("vod_blurb") or "") or str(it.get("vod_actor") or "")
            sub = self._clean(sub)
            score = str(it.get("vod_score") or "")
            videos.append({
                "vod_id": "/vod/%s.html" % vid,
                "vod_name": name,
                "vod_pic": pic,
                "vod_remarks": sub,
                "vod_score": score,
            })
        limit = int(j.get("limit") or 40)
        pagecount = (int(j["pagecount"]) if j.get("pagecount") not in (None, "")
                     else 1)
        total = int(j.get("total") or len(raw))
        self.log("category tid=%s pg=%d list=%d pagecount=%d total=%d"
                 % (tid, page, len(videos), pagecount, total))
        return {"list": videos, "page": page, "pagecount": pagecount,
                "limit": limit, "total": total}

    # ---------- 搜索 ----------
    def _fmt_search_item(self, it):
        vid = it.get("vod_id")
        name = str(it.get("vod_name") or "")
        pic = self._fix_url(it.get("vod_pic") or "")
        if not it.get("vod_pic"):
            pic = self.default_pic
        sub = str(it.get("vod_remarks") or "")
        if not sub and it.get("vod_sub"):
            sub = str(it.get("vod_sub"))[:60]
        return {
            "vod_id": "/vod/%s.html" % vid,
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": sub,
            "vod_score": str(it.get("vod_score") or ""),
        }

    def searchContent(self, key, quick, pg="1"):
        page = int(pg) if pg else 1
        q = urllib.parse.quote(str(key or ""))
        j = self._api_get("ac=detail&wd=" + q + "&page=" + str(page))
        raw = j.get("list") if isinstance(j.get("list"), list) else []
        videos = []
        for it in raw:
            if self._is_adult(str(it.get("vod_name") or "")):
                continue
            if it.get("vod_id") is not None:
                videos.append(self._fmt_search_item(it))
        pagecount = int(j.get("pagecount") or 1)
        total = int(j.get("total") or len(videos))
        return {"list": videos, "page": page, "pagecount": pagecount,
                "limit": int(j.get("limit") or 40), "total": total}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ---------- 详情 ----------
    def _detail_fields(self, html):
        """只在本片信息区逐块解析字段, 防侧栏/相邻行串入."""
        h1 = _RE_H1.search(html)
        info_start = h1.start() if h1 else 0
        info_end = html.find('id="height_limit"', info_start)
        if info_end < 0:
            info_end = html.find('class="anthology', info_start)
        zone = html[info_start:info_end if info_end > info_start else len(html)]
        fields = {}
        for bm in _RE_INFO_BLOCK.finditer(zone):
            blk = bm.group(1)
            fm = re.search(
                r'<strong[^>]*>\s*(备注|导演|演员|更新|类型|地区|年份|语言|评分)\s*[:：]\s*'
                r'</strong>([\s\S]*)', blk, re.I)
            if not fm:
                continue
            key = fm.group(1)
            val_html = fm.group(2)
            if key in ("导演", "演员"):
                parts = re.split(r'<span class="slash">[^<]*</span>', val_html)
                names = [self._clean(p).strip(" /,") for p in parts]
                fields[key] = ", ".join([n for n in names if n])
            elif key == "更新":
                mt = re.search(r'\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}',
                               self._clean(val_html))
                fields[key] = mt.group(0) if mt else ""
            else:
                fields[key] = self._clean(val_html).strip()
        # 第一行 slide-info-remarks: 年份/地区/类型链接
        rm = _RE_REMARKS_LINKS.search(zone)
        if rm:
            for am in re.finditer(
                    r'href="(/vodsearch/[^"]+)"[^>]*>([\s\S]*?)</a>',
                    rm.group(0), re.I):
                href, txt = am.group(1), self._clean(am.group(2))
                if not txt:
                    continue
                if "/year/" in href and "年份" not in fields:
                    fields["年份"] = txt
                elif "/未知/" in href or "%E6%9C%AA%E7%9F%A5" in href:
                    if "地区" not in fields:
                        fields["地区"] = txt
                elif "年份" not in fields and re.fullmatch(r"\d{4}", txt):
                    fields["年份"] = txt
                elif "地区" not in fields:
                    fields["地区"] = txt
        return fields, zone

    def _detail_intro(self, html, api_content):
        content = ""
        mi = _RE_INTRO.search(html)
        if mi:
            content = self._clean(mi.group(1))
        if not content and api_content:
            content = self._clean(str(api_content))
        half = len(content) // 2
        if half > 12 and content[:half] == content[half:]:
            content = content[:half]
        if content:
            return INTRO_PREFIX + "\n" + content
        return INTRO_PREFIX

    def _detail_lines(self, html):
        i = html.find('class="anthology-tab')
        if i < 0:
            return [], []
        j = html.find('class="anthology-list', i)
        k = html.find('<script', j if j > 0 else i)
        if j < 0:
            return [], []
        tabs_html = html[i:j if k < 0 else min(j, k)]
        list_html = html[j:k if k > j else len(html)]
        tabs = []
        for tm in _RE_TAB_A.finditer(tabs_html):
            t = self._clean(_RE_BADGE.sub("", tm.group(1)))
            tabs.append(t or ("线路%d" % (len(tabs) + 1)))
        boxes = []
        for bm in _RE_LIST_BOX.finditer(list_html):
            eps = []
            for em in _RE_EP_A.finditer(bm.group(1)):
                href = em.group(1).replace("&amp;", "&")
                if href.startswith("/"):
                    href = self.site_url + href
                nm = self._clean(em.group(2)) or ("第%d集" % (len(eps) + 1))
                eps.append((nm, href))
            boxes.append(eps)
        play_from = []
        play_url = []
        for i2, eps in enumerate(boxes):
            if not eps:
                continue
            head = tabs[i2] if i2 < len(tabs) else ("线路%d" % (len(play_from) + 1))
            play_from.append(head)
            play_url.append("#".join("%s$%s" % (n, h) for n, h in eps))
        return play_from, play_url

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0])
        if vod_id.startswith("http"):
            url = vod_id
            mid = re.search(r"/vod/(\d+)\.html", vod_id)
            vid = mid.group(1) if mid else vod_id
        else:
            vid = re.sub(r"\D", "", vod_id) or vod_id
            url = "/vod/%s.html" % vid
        html = self._fetch(url, timeout=15)
        if not html or "/vod/" not in html and "slide-info-title" not in html:
            return {"list": []}

        api_item = {}
        aj = self._api_get("ac=detail&ids=" + urllib.parse.quote(vid))
        lst = aj.get("list") if isinstance(aj.get("list"), list) else []
        if lst:
            api_item = lst[0]

        mh = _RE_H1.search(html)
        name = self._clean(mh.group(1)) if mh else str(api_item.get("vod_name") or "")
        name = re.sub(r"\s*\(\d{4}\)\s*$", "", name).strip() or vid

        mp = _RE_DETAIL_PIC.search(html)
        pic = self._fix_url(mp.group(1)) if mp else ""
        if not pic:
            pic = self._fix_url(api_item.get("vod_pic") or "") or self.default_pic

        fields, zone = self._detail_fields(html)
        remarks = fields.get("备注") or str(api_item.get("vod_remarks") or "")
        director = fields.get("导演") or str(api_item.get("vod_director") or "")
        actor = fields.get("演员") or str(api_item.get("vod_actor") or "")
        director = director if director else "未知"
        actor = actor if actor else "未知"
        director = re.sub(r"\s*,\s*", ", ", director).strip(" ,/")
        actor = re.sub(r"\s*,\s*", ", ", actor).strip(" ,/")

        year = fields.get("年份") or str(api_item.get("vod_year") or "")
        area = fields.get("地区") or str(api_item.get("vod_area") or "")
        lang = fields.get("语言") or str(api_item.get("vod_lang") or "")
        vtype = fields.get("类型") or str(api_item.get("vod_class") or "")
        uptime = fields.get("更新") or str(api_item.get("vod_time") or "")
        score = fields.get("评分") or str(api_item.get("vod_score") or "")
        if not (year or area):
            mrl = _RE_REMARKS_LINKS.search(zone)
            if mrl:
                pass
            years = re.findall(r'"(/vodsearch/year/(\d{4})\.html)"', html[:12000])
            if years and not year:
                year = years[0][1]

        content = self._detail_intro(html, api_item.get("vod_content") or "")
        play_from, play_url = self._detail_lines(html)
        if not play_from and api_item.get("vod_play_url"):
            froms = str(api_item.get("vod_play_from") or "").split("$$$")
            urls = str(api_item.get("vod_play_url") or "").split("$$$")
            for i, u in enumerate(urls):
                if not u:
                    continue
                play_from.append(froms[i] if i < len(froms) else ("线路%d" % (len(play_from) + 1)))
                play_url.append(u)

        item = {
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": pic,
            "vod_content": content,
            "vod_actor": actor,
            "vod_director": director,
            "vod_remarks": remarks,
            "vod_score": score,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        if year:
            item["vod_year"] = year
        if area:
            item["vod_area"] = area
        if lang:
            item["vod_lang"] = lang
        if vtype:
            item["vod_type"] = vtype
        if uptime:
            item["vod_time"] = uptime
        return {"list": [item]}

    # ---------- 播放 ----------
    def _b64decode(self, s):
        try:
            s = s + "=" * (-len(s) % 4)
            return base64.b64decode(s).decode("utf-8", "ignore")
        except Exception:
            return s

    def _pick_master_sub(self, url):
        if "#EXTM3U" not in url and "#EXT-X-STREAM-INF" not in url:
            return url
        best = ""
        bw = -1
        lines = [ln.strip() for ln in url.splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            if ln.startswith("#EXT-X-STREAM-INF"):
                mb = _RE_BANDWIDTH.search(ln)
                cur = int(mb.group(1)) if mb else 0
                if i + 1 < len(lines) and cur >= bw:
                    bw = cur
                    best = lines[i + 1]
        if best:
            if best.startswith("http"):
                return best
            if best.startswith("/"):
                return self.site_url + best
            return urllib.parse.urljoin(url, best)
        return url

    def _extract_media(self, html, base_url):
        cands = []
        m = _RE_PLAYER_AA.search(html)
        if m:
            raw = m.group(1)
            me = _RE_ENCRYPT.search(raw)
            enc = me.group(1) if me else "0"
            mu = _RE_URL_QUOTED.search(raw)
            if mu:
                u = mu.group(1).replace("\\/", "/")
                if enc == "1":
                    try:
                        u = urllib.parse.unquote(u)
                    except Exception:
                        pass
                elif enc == "2":
                    u = urllib.parse.unquote(self._b64decode(u))
                cands.append(u)
        for mm in _RE_EMBED_URL.finditer(html):
            u = urllib.parse.unquote(mm.group(1)).replace("\\/", "/")
            cands.append(u)
        for mm in _RE_M3U8_URL.finditer(html):
            cands.append(mm.group(0))

        for raw in cands:
            for part in re.split(r"[|]", str(raw)):
                u = part.strip().replace("&amp;", "&").replace("\\/", "/")
                if not u or u.startswith("javascript:") or u.startswith("data:"):
                    continue
                if u.startswith("//"):
                    u = "https:" + u
                elif u.startswith("/"):
                    u = self.site_url + u
                elif not u.startswith("http"):
                    u = urllib.parse.urljoin(base_url, u)
                low = u.lower()
                if ".m3u8" in low or ".mp4" in low:
                    return self._pick_master_sub(u)
                if self.site_url in u and u != base_url and (
                        "/play/" in u or "api" in u):
                    sub = self._fetch(u, timeout=12)
                    if sub:
                        ms = _RE_M3U8_URL.search(sub)
                        if ms:
                            return ms.group(0)
        return ""

    def playerContent(self, flag, id, vipFlags):
        play_page = id if str(id).startswith("http") else self._fix_url(id)
        self.log("player: %s" % play_page)
        html = self._fetch(play_page, timeout=15)
        url = self._extract_media(html, play_page) if html else ""
        if url:
            # 源站 v.fengbao*.com 等带站点 Referer 会反盗链 404, 仅 UA 稳定
            return {
                "parse": 0,
                "playUrl": "",
                "url": url,
                "header": {"User-Agent": UA},
            }
        return {"parse": 1, "playUrl": "", "url": play_page,
                "header": {"User-Agent": UA}}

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
            h = {"User-Agent": UA, "Referer": self.site_url + "/"}
            try:
                rsp = self.fetch(url, headers=h, timeout=15)
                content = rsp.content
                ctype = rsp.headers.get("Content-Type", "image/jpeg")
            except Exception:
                import requests as _rq
                rsp = _rq.get(url, headers=h, timeout=15, verify=False)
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
