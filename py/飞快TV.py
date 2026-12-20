# coding=utf-8
"""
飞快TV feikuai.in | TVBox Python 爬虫 
关键:
  - MacCMS10 + mxtheme(飞快TV) 模板, 静态资源走 speed.bookmarks.best
  - 路由家族 (12段 vodshow 标准 MacCMS 筛选):
      首页 / ; 分类首屏 /vodtype/{tid}.html (40部)
      筛选/分页 /vodshow/{tid}-{area}-{by}-{class}-{lang}-{letter}-----{year}---{page}.html
                 (段位: 0=tid 1=area 2=by排序 3=class类型 4=lang 5=letter 8=year 11=年代; 尾段page在第8段)
      搜索 /vodsearch/-------------.html?wd={kw}&page={n} (服务端渲染 module-card-item)
      详情 /voddetail/{id}.html ; 播放 /vodplay/{id}-{sid}-{nid}.html
  - 线路/剧集金矿: 详情页内嵌 <script id="fk-online-download-data"> JSON,
      直接给 sources[] = [{sid,show,from,episodes:[{nid,name,url(明文m3u8)}]}],
      线路顺序/名称/剧集/播放直链一次到位, 无需破解 player_aaaa(encrypt=2 自定义编码)
  - 播放: m3u8 直链直出 (parse:0 秒开); 详情页无直链时回退 player_aaaa 双重URL解码
  - 数量实时同步: 筛选页"尾页"链接 /vodshow/{tid}-...-{pagecount}---.html 现读 pagecount,
      pagecount*40 = total; 网站一更新, 尾页数字变, 我们跟着变 (零写死)
  - 副标题 module-item-note / 评分 module-item-douban / 简介 js-vod-intro-content
  - 简介添加指定前缀
"""
import re
import sys
import json
import time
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
                print("[feikuai]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://feikuai.in"
SION_ID = "6ac4b6643b9fea31774d1157"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/mxtheme/images/loading.gif"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 站点导航四大类 (飞快TV 侧边栏: 电影/剧集/综艺/动漫)
CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "剧集"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
]

# 排序 (v6.3 风格: 显示名 -> by 值, 网站段2)
_SORTS = [{"n": "更新时间", "v": "time"},
          {"n": "人气排序", "v": "hits"},
          {"n": "豆瓣评分", "v": "score"}]
_SORT_ALIAS = {"time": "time", "hits": "hits", "score": "score",
               "最新": "time", "热门": "hits", "评分": "score",
               "更新时间": "time", "人气排序": "hits", "豆瓣评分": "score",
               "play_hot": "time", "group_douban": "score"}
_YEAR_ALL = [{"n": "全部", "v": ""}]
_YEARS = _YEAR_ALL + [{"n": str(y), "v": str(y)} for y in range(2026, 1999, -1)]

# 逐分类筛选面板: 逐字抄自真实源码 /vodshow/{tid}-----------.html (2026-12-20 抓包实证)
# key: class=类型(段3) area=地区(段1) lang=语言(段4) letter=字母(段5) year=年份(段11) by=排序(段2)
_FILTER_RAW = {
    "1": {
        "class": ["喜剧", "爱情", "恐怖", "动作", "科幻", "剧情", "战争", "警匪", "犯罪", "动画", "奇幻", "武侠", "冒险", "枪战", "悬疑", "惊悚", "经典", "青春", "文艺", "微电影", "古装", "历史", "运动", "农村", "儿童", "网络电影"],
        "area":  ["大陆", "香港", "台湾", "美国", "法国", "英国", "日本", "韩国", "德国", "泰国", "印度", "意大利", "西班牙", "加拿大", "其他"],
        "lang":  ["国语", "英语", "粤语", "闽南语", "韩语", "日语", "法语", "德语", "其它"],
        "letter": list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + ["0-9"],
        "year": [str(y) for y in range(2026, 2004, -1)],
        "subtype": [("喜剧片", "6"), ("动作片", "7"), ("科幻片", "8"), ("爱情片", "9"),
                    ("战争片", "10"), ("恐怖片", "11"), ("剧情片", "12"), ("其它", "30")],
    },
    "2": {
        "class": ["古装", "战争", "青春偶像", "喜剧", "家庭", "犯罪", "动作", "奇幻", "剧情", "历史", "经典", "乡村", "情景", "商战", "网剧", "其他"],
        "area":  ["内地", "韩国", "香港", "台湾", "日本", "美国", "泰国", "英国", "新加坡", "其他"],
        "lang":  ["国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"],
        "letter": list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + ["0-9"],
        "year": [str(y) for y in range(2026, 2004, -1)],
        "subtype": [],
    },
    "3": {
        "class": ["选秀", "情感", "访谈", "播报", "旅游", "音乐", "美食", "纪实", "曲艺", "生活", "游戏互动", "财经", "求职"],
        "area":  ["内地", "港台", "日韩", "欧美"],
        "lang":  ["国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"],
        "letter": list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + ["0-9"],
        "year": [str(y) for y in range(2026, 2004, -1)],
        "subtype": [("记录", "34")],
    },
    "4": {
        "class": ["情感", "科幻", "热血", "推理", "搞笑", "冒险", "萝莉", "校园", "动作", "机战", "运动", "战争", "少年", "少女", "社会", "原创", "亲子", "益智", "励志", "其他"],
        "area":  ["国产", "日本", "欧美", "其他"],
        "lang":  ["国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"],
        "letter": list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + ["0-9"],
        "year": [str(y) for y in range(2026, 2004, -1)],
        "subtype": [],
    },
}

# 输出给 TVBox 的筛选面板必须是 dict {"key","name","value"}
FILTERS = {}
for _tid, _d in _FILTER_RAW.items():
    _rows = []
    if _d["subtype"]:
        _rows.append({"key": "type", "name": "分类",
                      "value": [{"n": "全部", "v": ""}] +
                               [{"n": n, "v": v} for n, v in _d["subtype"]]})
    _rows += [
        {"key": "class", "name": "类型", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["class"]]},
        {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["area"]]},
        {"key": "lang", "name": "语言", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["lang"]]},
        {"key": "letter", "name": "字母", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["letter"]]},
        {"key": "year", "name": "年份", "value": _YEARS},
        {"key": "by", "name": "排序", "value": _SORTS},
    ]
    FILTERS[_tid] = _rows

_DIM_KEYS = ("type", "class", "area", "year", "lang", "letter", "by")


# ===================== 正则 =====================
# 首页/分类卡片: <a href="/voddetail/N.html" title="名" class="module-poster-item module-item">
_RE_POSTER_CARD = re.compile(
    r'<a\s+href="(/voddetail/\d+\.html)"\s+title="([^"]*)"\s+class="module-poster-item module-item"'
    r'([\s\S]{0,2000}?)</a>', re.I)
# 搜索卡片: <div class="module-card-item module-item"> ... <a href="/voddetail/N.html" class="module-card-item-poster"> ... <img alt="名">
_RE_SEARCH_CARD = re.compile(
    r'<div class="module-card-item module-item">([\s\S]{0,3000}?)</div>\s*</div>\s*</div>', re.I)
_RE_SCARD_HREF = re.compile(r'href="(/voddetail/\d+\.html)"', re.I)
_RE_SCARD_NAME = re.compile(r'alt="([^"]*)"', re.I)
_RE_SCARD_NOTE = re.compile(r'class="module-item-note">([^<]*)</div>', re.I)
_RE_SCARD_PIC = re.compile(r'data-original="([^"]+)"', re.I)

# 卡片内字段(海报卡)
_RE_NOTE = re.compile(r'class="module-item-note">([^<]*)</div>', re.I)
_RE_DOU = re.compile(r'class="module-item-douban">([^<]*)</div>', re.I)
_RE_DATA_ORIGINAL = re.compile(r'data-original="([^"]+)"', re.I)

# 详情
_RE_INFO_ITEM = re.compile(
    r'<div class="module-info-item"><span class="module-info-item-title">([^<]*?)</span>'
    r'\s*<div class="module-info-item-content">([\s\S]*?)</div>', re.I)
_RE_TAG_LINK = re.compile(r'<div class="module-info-tag-link">([\s\S]*?)</div>', re.I)
_RE_INTRO = re.compile(r'class="module-info-introduction-content[^"]*"[^>]*>([\s\S]*?)</div>', re.I)
_RE_META_DESC = re.compile(
    r'<meta[^>]*name=["\']description["\'][^>]*content=["\']([^"\']*)["\']', re.I)
_RE_H1_ALT = re.compile(r'class="module-info-logo-title"><img[^>]*alt="([^"]*)"', re.I)
_RE_VODNAME_ATTR = re.compile(r'data-vod-name="([^"]*)"', re.I)
_RE_PLAY_LINK = re.compile(r'href="(/vodplay/\d+-\d+-\d+\.html)"', re.I)
# 线路金矿 JSON
_RE_LINE_JSON = re.compile(
    r'<script type="application/json" id="fk-online-download-data">([\s\S]*?)</script>', re.I)

# 分页尾页: /vodshow/...-{pagecount}---.html (title="尾页")
_RE_TAIL = re.compile(r'href="/vodshow/[^"]*?-(\d+)---\.html"[^>]*title="尾页"', re.I)
# 搜索总数: #ajax-total 或 paging-meta data-total
_RE_SEARCH_TOTAL = re.compile(r'id="paging-meta"[^>]*data-total="(\d+)"', re.I)

# 播放页 player_aaaa (encrypt=2 时 url 是双重URL编码)
_RE_PLAYER = re.compile(r'var\s+player_aaaa\s*=\s*(\{.*?\})\s*</script>', re.S | re.I)


class Spider(Spider):

    def getName(self):
        return "飞快TV"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        self.sion_id = self.extend.get("sion_id") or SION_ID
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Referer": self.site_url + "/",
            "Upgrade-Insecure-Requests": "1",
        }
        self.default_pic = DEFAULT_PIC
        self._play_cache = {}
        self._stats_cache = {}
        self.log("init: site=%s sid=%s | VER=20251220a (真实HTML实证: 线路JSON/12段筛选/尾页同步)" % (self.site_url, self.sion_id))

    # -------- fetch 签名兼容 --------
    def _call_fetch(self, url, headers=None, timeout=None):
        tries = []
        if headers is not None and timeout is not None:
            tries.append(lambda: self.fetch(url, headers=headers, timeout=timeout))
        if headers is not None:
            tries.append(lambda: self.fetch(url, headers=headers))
        tries.append(lambda: self.fetch(url))
        last = ""
        for fn in tries:
            try:
                rsp = fn()
                if rsp is None:
                    continue
                if hasattr(rsp, "text"):
                    return rsp.text or ""
                if hasattr(rsp, "content"):
                    return rsp.content.decode("utf-8", "ignore")
                return str(rsp) if not isinstance(rsp, bytes) else rsp.decode("utf-8", "ignore")
            except TypeError:
                continue
            except Exception as e:
                last = str(e)
        if last:
            self.log("fetch fail %s -> %s" % (url[:90], last))
        return ""

    def _fetch(self, url, timeout=25, headers=None, retries=3):
        h = dict(self.headers)
        if headers:
            h.update(headers)
        last = ""
        for i in range(retries):
            text = self._call_fetch(url, headers=h, timeout=timeout)
            low = text[:2000].lower()
            is_err = (len(text) < 300 or "error code: 520" in low or
                      "error code: 522" in low or "web server is returning an unknown error" in low)
            if not is_err:
                return text
            last = text
            if i < retries - 1:
                try:
                    time.sleep(0.4)
                except Exception:
                    pass
        return last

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

    # -------- 出口规范化去重(防同名异写重复, 沿用第37座盖章战术) --------
    def _norm_key(self, s):
        s = (s or "").strip()
        out = []
        for ch in s:
            o = ord(ch)
            if 0xFF01 <= o <= 0xFF5E:      # 全角ASCII->半角
                ch = chr(o - 0xFEE0)
            elif ch in ("\u3000", "\xa0"):  # 全角/NBSP空格
                ch = " "
            if 0x200B <= o <= 0x200F or o in (0x2028, 0x2029, 0xFEFF):
                continue                     # 去零宽不可见字符
            if ch.isspace() or ch in "·,，/\\|:：-_()（）[]【】":
                continue                     # 去空白与标点
            out.append(ch.lower())
        return "".join(out)

    def _vid_key(self, v):
        m = re.search(r"(\d+)", str(v.get("vod_id", "")))
        return m.group(1) if m else ""

    def _dedupe(self, videos):
        out, seen = [], set()
        for v in videos:
            if not isinstance(v, dict):
                continue
            name = self._norm_key(v.get("vod_name", ""))
            vid = self._vid_key(v)
            key = name or vid
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(v)
        return out

    # -------- 卡片提取 --------
    def _poster_videos(self, html):
        """首页/分类/筛选 海报卡: module-poster-item"""
        videos = []
        for m in _RE_POSTER_CARD.finditer(html or ""):
            href, title, seg = m.group(1), m.group(2), m.group(3)
            name = self._clean(title)
            pic = self._fix_url((_RE_DATA_ORIGINAL.search(seg).group(1)
                                 if _RE_DATA_ORIGINAL.search(seg) else "")) or self.default_pic
            mo = _RE_NOTE.search(seg)
            remark = self._clean(mo.group(1)) if mo else ""
            videos.append({"vod_id": href, "vod_name": name[:100],
                           "vod_pic": pic, "vod_remarks": remark[:40]})
        return self._dedupe(videos)

    def _search_videos(self, html):
        """搜索结果卡: module-card-item (片名在 img alt)"""
        videos = []
        for m in _RE_SEARCH_CARD.finditer(html or ""):
            seg = m.group(1)
            mh = _RE_SCARD_HREF.search(seg)
            if not mh:
                continue
            href = mh.group(1)
            mn = _RE_SCARD_NAME.search(seg)
            name = self._clean(mn.group(1)) if mn else ""
            mp = _RE_SCARD_PIC.search(seg)
            pic = self._fix_url(mp.group(1)) if mp else self.default_pic
            mk = _RE_SCARD_NOTE.search(seg)
            remark = self._clean(mk.group(1)) if mk else ""
            videos.append({"vod_id": href, "vod_name": name[:100] or href,
                           "vod_pic": pic, "vod_remarks": remark[:40]})
        return self._dedupe(videos)

    # -------- 数量实时同步 --------
    def _pagecount(self, html, tid):
        """筛选页'尾页'链接现读 pagecount; 无尾页则回退 page=N 最大值"""
        m = _RE_TAIL.search(html or "")
        if m:
            try:
                return max(1, int(m.group(1)))
            except Exception:
                pass
        pages = [int(x) for x in re.findall(r'/vodshow/%s-{8}(\d+)---\.html' % re.escape(str(tid)), html or "")]
        if pages:
            return max(1, max(pages))
        return None

    # -------- 筛选值清洗(白名单校验, 防脏值) --------
    def _norm_filter(self, kind, val, tid):
        if val in (None, "", "全部", -1, "-1"):
            return ""
        val = str(val).strip()
        if kind == "by":
            return _SORT_ALIAS.get(val, val if val in ("time", "hits", "score") else "")
        d = _FILTER_RAW.get(str(tid), {})
        if kind == "type":
            for _n, _v in d.get("subtype", []):
                if val == _n or val == _v:
                    return _v
            return ""
        opts = d.get(kind, [])
        if val in opts:
            return val
        return ""

    def _read_extend(self, tid, extend):
        out = {}
        for k in _DIM_KEYS:
            out[k] = self._norm_filter(k, extend.get(k, ""), tid)
        return out

    def _build_vodshow(self, tid, f, page=1):
        """12段: 0tid 1area 2by 3class 4lang 5letter 6-7空 8year 9-10空 11空; page段在索引8? 
        实测分页URL /vodshow/1--------2---.html -> split('-')=['1','','','','','','','','2','','',''] page在索引8.
        年份 /vodshow/1-----------2026.html -> 索引11. 二者共用索引8会冲突, 但网站年份在11、page在8, 分别占位。"""
        seg = [""] * 12
        seg[0] = str(tid)
        if f.get("area"):
            seg[1] = urllib.parse.quote(f["area"])
        if f.get("by"):
            seg[2] = f["by"]
        if f.get("class"):
            seg[3] = urllib.parse.quote(f["class"])
        if f.get("lang"):
            seg[4] = urllib.parse.quote(f["lang"])
        if f.get("letter"):
            seg[5] = urllib.parse.quote(f["letter"])
        # 段8: 分页(优先) ; 年份在段11
        if page and page > 1:
            seg[8] = str(page)
        if f.get("year"):
            seg[11] = urllib.parse.quote(f["year"])
        return "%s/vodshow/%s.html" % (self.site_url, "-".join(seg))

    # ===================== 对外接口 =====================
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        html = self._fetch(self.site_url + "/")
        return {"list": self._poster_videos(html)[:40]}

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if pg else 1
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        extend = extend or {}
        f = self._read_extend(tid, extend)
        # 子分类(type) -> 切 tid (网站把子分类也做成 /vodshow/{子tid})
        url_tid = f["type"] or str(tid)
        f["type"] = ""
        url = self._build_vodshow(url_tid, f, page)
        self.log("category tid=%s pg=%s f=%s -> %s" % (tid, page, f, url))
        html = self._fetch(url)
        videos = self._poster_videos(html)
        pagecount = self._pagecount(html, url_tid)
        total = None
        if pagecount:
            total = pagecount * 40
        else:
            cached = self._stats_cache.get(str(url_tid))
            pagecount = cached[0] if cached else page
            total = cached[1] if cached else page * 40
        self._stats_cache[str(url_tid)] = (pagecount, total)
        self.log("  卡片 %d, 页 %d/%d, 总数 %s" % (len(videos), page, pagecount, total))
        return {"list": videos, "page": page, "pagecount": pagecount,
                "limit": 40, "total": total}

    def searchContent(self, key, quick, pg="1"):
        page = int(pg) if pg else 1
        q = urllib.parse.quote(str(key))
        url = "%s/vodsearch/-------------.html?wd=%s&page=%d" % (self.site_url, q, page)
        self.log("search: %s" % url)
        html = self._fetch(url)
        videos = self._search_videos(html)
        pagecount = 1
        m = _RE_SEARCH_TOTAL.search(html or "")
        if m:
            try:
                pagecount = max(1, int(m.group(1)))
            except Exception:
                pass
        self.log("  搜索 %d 条, 页 %d/%d" % (len(videos), page, pagecount))
        return {"list": videos, "page": page, "pagecount": pagecount,
                "limit": 40, "total": pagecount * 40}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0])
        url = vod_id if vod_id.startswith("http") else self._fix_url(vod_id)
        self.log("detail: %s" % url)
        html = self._fetch(url)
        if not html:
            return {"list": []}

        # 片名
        name = ""
        m = _RE_H1_ALT.search(html) or _RE_VODNAME_ATTR.search(html)
        if m:
            name = self._clean(m.group(1))
        if not name:
            m = re.search(r"<title>(.*?)</title>", html, re.S)
            if m:
                name = self._clean(m.group(1).split("_")[0].split("-")[0])
        name = re.sub(r"\s*\d{4}\s*$", "", name).strip() or vod_id

        # 封面
        pic = self.default_pic
        m = _RE_DATA_ORIGINAL.search(html)
        if m:
            pic = self._fix_url(m.group(1))

        # 简介
        content = ""
        m = _RE_INTRO.search(html)
        if m:
            content = self._clean(m.group(1))
        if not content:
            m = _RE_META_DESC.search(html)
            if m:
                content = self._clean(m.group(1)).split("剧情简介：")[-1].split("在飞快TV")[0]
        content = (INTRO_PREFIX + "\n" + content) if content else INTRO_PREFIX

        # 元信息: 导演/主演/状态/评分 用 label 解析; 年份/地区/类型 用 tag-link
        info = {}
        for m in _RE_INFO_ITEM.finditer(html):
            label = self._clean(m.group(1)).rstrip("：:")
            val = self._clean(m.group(2))
            info[label] = val
        director = info.get("导演", "")
        actor = info.get("主演", "")
        status = info.get("状态", "")
        score_raw = info.get("评分", "")
        msc = re.search(r"豆瓣\s*([\d.]+)", score_raw)
        score = msc.group(1) if msc else ""

        # tag-link: 第1个=片名, 之后 年份/地区/类型(斜杠分隔)
        year, area, vtype = "", "", ""
        tags = []
        for m in _RE_TAG_LINK.finditer(html):
            t = self._clean(m.group(1))
            if t:
                tags.append(t)
        # tags 实测顺序: [片名, 年份, 地区, 类型(斜杠分隔)]
        if tags:
            if re.fullmatch(r"19\d\d|20\d\d", tags[0]):
                year = tags[0]
                rest = tags[1:]
            else:
                # tags[0]=片名字符串
                year = tags[1] if len(tags) > 1 and re.fullmatch(r"19\d\d|20\d\d", tags[1]) else ""
                rest = [t for t in tags[1:] if not re.fullmatch(r"19\d\d|20\d\d", t)]
            # rest 末项=类型(斜杠分隔多值), 倒数第二项=地区
            def flat_type(t):
                return re.sub(r"[\s,，]+", ",", t.replace("/", ",")).strip(",")
            if len(rest) >= 2:
                area = re.sub(r"\s+", "", rest[-2])
                vtype = flat_type(rest[-1])
            elif len(rest) == 1:
                vtype = flat_type(rest[0])

        # ===== 线路/剧集: 详情 JSON 金矿 =====
        mj = _RE_LINE_JSON.search(html)
        play_from, play_url = [], []
        if mj:
            try:
                data = json.loads(mj.group(1))
                for s in data.get("sources", []):
                    show = s.get("show") or ("线路" + str(s.get("sid", "")))
                    eps = []
                    for e in s.get("episodes", []):
                        nm = e.get("name") or ("第" + str(e.get("nid", "")) + "集")
                        u = e.get("url") or ""
                        if u:
                            eps.append("%s$%s" % (nm, u))
                    if eps:
                        play_from.append(show)
                        play_url.append("#".join(eps))
            except Exception as e:
                self.log("  线路JSON解析失败: %s" % e)
        if not play_from:
            # 兜底: 播放链接 (交给 playerContent 解析)
            hrefs = list(dict.fromkeys(_RE_PLAY_LINK.findall(html)))
            if hrefs:
                play_from.append("线路1")
                play_url.append("#".join("第%d集$%s" % (i + 1, self._fix_url(h))
                                         for i, h in enumerate(hrefs)))

        if not play_url:
            self.log("  无剧集")
            return {"list": []}

        self.log("  %s | %s/%s/%s | 线路 %d: %s" %
                 (name, year, area, vtype, len(play_from), play_from))
        remark = status or ("%d条线路" % len(play_from))
        return {"list": [{
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": pic,
            "vod_content": content,
            "vod_actor": actor,
            "vod_director": director,
            "vod_year": year,
            "vod_area": area,
            "vod_type": vtype,
            "vod_score": score,
            "vod_remarks": remark,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }]}

    # -------- 播放 --------
    def playerContent(self, flag, id, vipFlags):
        play_page = id if id.startswith("http") else self._fix_url(id)
        self.log("player: %s" % play_page)
        now = int(time.time())
        if play_page in self._play_cache:
            ts, res = self._play_cache[play_page]
            if now - ts < 600:
                return res

        # 线路JSON直链: detailContent 已把 m3u8 放进 id, 直接秒开
        if ".m3u8" in play_page.lower() or ".mp4" in play_page.lower():
            res = {"parse": 0, "playUrl": "", "url": play_page,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
            self._play_cache[play_page] = (now, res)
            return res

        html = self._fetch(play_page)
        real = ""
        m = _RE_PLAYER.search(html or "")
        if m:
            try:
                pj = json.loads(m.group(1))
                u = pj.get("url", "")
                enc = pj.get("encrypt", 0)
                if u:
                    # encrypt=2: 双重URL编码; 否则尝试逐层解码
                    d = u
                    for _ in range(4):
                        nd = urllib.parse.unquote(d)
                        if nd == d:
                            break
                        d = nd
                    if d.startswith("http") and (".m3u8" in d.lower() or ".mp4" in d.lower()):
                        real = d
            except Exception:
                pass
        if not real and html:
            mu = re.search(r'https?:\\?/\\?/[^\s"\'<>]+?\.m3u8[^\s"\'<>]*', html)
            if mu:
                real = mu.group(0).replace("\\/", "/")

        if real and real.startswith("http"):
            res = {"parse": 0, "playUrl": "", "url": real,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
            self._play_cache[play_page] = (now, res)
            return res
        # 兜底嗅探
        res = {"parse": 1, "playUrl": "", "url": play_page,
               "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        self._play_cache[play_page] = (now, res)
        return res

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
            rsp = self.fetch(url, headers={"User-Agent": UA, "Referer": self.site_url + "/"}, timeout=15)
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
