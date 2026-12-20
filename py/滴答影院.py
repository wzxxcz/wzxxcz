# coding=utf-8
"""
脚本文件: spider_loldyw.py
滴答影院 www.loldyw.com | TVBox Python 爬虫

站点结构:
  - 首页:   /
  - 分类列表: /filter/id/<tid>.html              36 条/页，真分页
  - 筛选叠加: /filter/[by/{time|hits|score}/][area/{地区}/][class/{剧情}/]
                       [lang/{语言}/][letter/{A-Z|0-9}/]id/<tid>/
                       [year/{年份}/][page/{n}].html      段序任意
  - 频道页: /genre/<tid>.html （多板块，非分页，仅作首页兜底）
  - 详情:   /film/<en>.html     （en 形如 753103f，带尾缀 f）
  - 播放:   /watch/<en>/<sid>/<nid>.html
  - 搜索:   /index.php/ajax/suggest?mid=1&wd=<kw>   JSON {code,page,pagecount,total,list[{id,name,en,pic}]}

分类墙（站点侧栏原样）: 电影1 / 电视剧2 / 综艺片3 / 动漫4 / 短剧24
分页上限: 站点自身对 page>100 一律回落第 100 页（page/101、150、500、?page=500 实测标题均为「第100页」），
         故总页数取 min(站点页尾总页, 100)，与站点可见范围完全一致。
页尾总页: 文本「1/N」优先；缺失时读「尾页」锚 /genre/<tid>-<N>.html 的 N（N 属于当前筛选结果集）。

简介统一加锁定前缀（逐字不可改）。
"""
import re
import sys
import json
import time
import socket
import ssl
import urllib.parse
import urllib.request

sys.path.append('..')

# ---- 优先 IPv4：有 A 记录就只走 IPv4；纯 IPv6 环境自动回退系统原解析（不会因此不可用）----
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_first_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    try:
        v4 = [r for r in _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
              if r[0] == socket.AF_INET]
        if v4:
            return v4
    except Exception:
        pass
    return _orig_getaddrinfo(host, port, family, type, proto, flags)


socket.getaddrinfo = _ipv4_first_getaddrinfo

HOST = "https://www.loldyw.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PAGE_LIMIT = 36
PAGE_CAP = 100
DEFAULT_PIC = HOST + "/template/three/statics/img/load.gif"
INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 成人/伦理片黑名单：纯 ID 精确剔除（不用标题词，避免误杀正常片）。本站未发现该类频道，保持空集。
ADULT_IDS = set()

CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺片"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "24", "type_name": "短剧"},
]


def _row(name, key, items, with_all=True):
    val = [{"n": "全部", "v": ""}] if with_all else []
    val += [{"n": n, "v": v} for n, v in items]
    return {"name": name, "key": key, "value": val}


def _letters():
    return _row("字母", "letter", [(chr(c), chr(c)) for c in range(65, 91)] + [("0-9", "0-9")])


_SORTS = _row("排序", "by", [("时间", "time"), ("人气", "hits"), ("评分", "score")], with_all=False)

# 与站点实读面板逐项一致（2026-12-20 复核，行序与子项 0 差异）
FILTERS = {
    "1": [
        _row("类型", "sub", [("动作片", "6"), ("喜剧片", "7"), ("爱情片", "8"), ("科幻片", "9"),
                            ("剧情片", "10"), ("战争片", "11"), ("动画片", "41"),
                            ("记录片", "12"), ("恐怖片", "39")]),
        _row("剧情", "class", [(x, x) for x in [
            "喜剧", "爱情", "恐怖", "动作", "科幻", "剧情", "战争", "警匪", "犯罪", "动画",
            "奇幻", "武侠", "冒险", "枪战", "悬疑", "惊悚", "经典", "青春", "文艺", "微电影",
            "古装", "历史", "运动", "农村", "儿童", "网络电影"]]),
        _row("地区", "area", [(x, x) for x in [
            "大陆", "香港", "台湾", "美国", "法国", "英国", "日本", "韩国", "德国",
            "泰国", "印度", "意大利", "西班牙", "加拿大", "其他"]]),
        _row("年份", "year", [(str(y), str(y)) for y in [2010] + list(range(2012, 2027))]),
        _row("语言", "lang", [(x, x) for x in [
            "国语", "英语", "粤语", "闽南语", "韩语", "日语", "法语", "德语", "其它"]]),
        _letters(), _SORTS,
    ],
    "2": [
        _row("类型", "sub", [("国产剧", "13"), ("香港剧", "14"), ("韩国剧", "15"), ("欧美剧", "16"),
                            ("台湾剧", "22"), ("日本剧", "21"), ("泰国剧", "20"), ("海外剧", "23")]),
        _row("剧情", "class", [(x, x) for x in [
            "古装", "战争", "青春偶像", "喜剧", "家庭", "犯罪", "动作", "奇幻", "剧情",
            "历史", "经典", "乡村", "情景", "商战", "网剧", "其他"]]),
        _row("地区", "area", [(x, x) for x in [
            "内地", "韩国", "香港", "台湾", "日本", "美国", "泰国", "英国", "新加坡", "其他"]]),
        _row("年份", "year", [(str(y), str(y)) for y in range(2010, 2027)]),
        _row("语言", "lang", [(x, x) for x in [
            "国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"]]),
        _letters(), _SORTS,
    ],
    "3": [
        _row("类型", "sub", [("大陆综艺", "25"), ("日韩综艺", "26"),
                            ("港台综艺", "27"), ("欧美综艺", "28")]),
        _row("剧情", "class", [(x, x) for x in [
            "选秀", "情感", "访谈", "播报", "旅游", "音乐", "美食", "纪实", "曲艺",
            "生活", "游戏互动", "财经", "求职"]]),
        _row("地区", "area", [(x, x) for x in ["内地", "港台", "日韩", "欧美"]]),
        _row("年份", "year", [(str(y), str(y)) for y in range(2018, 2003, -1)]),
        _row("语言", "lang", [(x, x) for x in [
            "国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"]]),
        _letters(), _SORTS,
    ],
    "4": [
        _row("类型", "sub", [("国产动漫", "29"), ("日本动漫", "30"), ("港台动漫", "42"),
                            ("欧美动漫", "31"), ("海外动漫", "43")]),
        _row("剧情", "class", [(x, x) for x in [
            "情感", "科幻", "热血", "推理", "搞笑", "冒险", "萝莉", "校园", "动作", "机战",
            "运动", "战争", "少年", "少女", "社会", "原创", "亲子", "益智", "励志", "其他"]]),
        _row("地区", "area", [(x, x) for x in ["国产", "日本", "欧美", "其他"]]),
        _row("年份", "year", [(str(y), str(y)) for y in range(2018, 2003, -1)]),
        _row("语言", "lang", [(x, x) for x in [
            "国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"]]),
        _letters(), _SORTS,
    ],
    "24": [
        _row("类型", "sub", [("短剧大全", "40"), ("AI漫剧", "44")]),
        _letters(), _SORTS,
    ],
}


def is_adult(vid):
    try:
        return str(vid) in ADULT_IDS
    except Exception:
        return False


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
_RE_IFRAME = re.compile(r'<iframe\b[^>]*src="([^"]+)"', re.I)
_RE_DIRECT = re.compile(r'(https?://[^\s"\'<>\\]+?\.(?:m3u8|mp4)[^\s"\'<>\\]*)', re.I)


try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        """本地/无壳环境下的最小基类（真机走壳子提供的 base.spider.Spider）。"""

        def fetch(self, url, headers=None, timeout=None):
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(url, headers=headers or {})
            rsp = urllib.request.urlopen(req, timeout=timeout or 15, context=ctx)
            body = rsp.read().decode("utf-8", "ignore")
            return type("R", (), {"text": body, "content": body.encode("utf-8"),
                                  "headers": dict(rsp.headers)})()

        def log(self, *a):
            try:
                print("[loldyw]", " ".join(str(x) for x in a))
            except Exception:
                pass


class Spider(_BaseSpider):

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
        self.log("init: site=%s" % self.site_url)

    # ---------- 请求 ----------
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
                time.sleep(0.2)
        self.log("fetch FAIL %s -> %s" % (url, str(last)[:80]))
        return ""

    def _fetch_urllib(self, url, timeout=15):
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(url, headers=self.headers)
            return urllib.request.urlopen(req, timeout=timeout, context=ctx).read().decode(
                "utf-8", "ignore")
        except Exception as e:
            self.log("urllib FAIL %s -> %s" % (url, str(e)[:80]))
            return ""

    def _get(self, url, timeout=15):
        """一次 SDK 请求；结果不像页面（无 /film/ 且非 JSON）时用 urllib 再取一次。"""
        txt = self._fetch(url, timeout=timeout)
        if txt and ("/film/" in txt or self._looks_like_json(txt)):
            return txt
        alt = self._fetch_urllib(url, timeout=timeout)
        return alt or txt

    def _looks_like_json(self, txt):
        try:
            t = (txt or "").strip()
            return t.startswith("{") or t.startswith("[")
        except Exception:
            return False

    # ---------- 工具 ----------
    def _fix_url(self, url):
        if not url:
            return ""
        url = url.strip().replace("\\/", "/").replace("&amp;", "&")
        if url.startswith("//"):
            url = "https:" + url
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

    def _strip_rank(self, name, pool):
        """榜单名次前缀（如 '1金牌调解'）只在去前缀后确为同页另一条片名时才剥离。"""
        m = re.match(r'^\s*\d{1,3}[.、]?\s*(.+)$', name or "")
        if not m:
            return name
        rest = m.group(1).strip()
        return rest if rest and rest in pool else name

    # ---------- 列表解析 ----------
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
            elif c["vod_name"].isdigit() and itext and not itext.isdigit() and not ms:
                c["vod_name"] = (tattr or self._strip_rank(itext, pool))[:100]
            if not c["vod_pic"] and pic:
                c["vod_pic"] = self._fix_url(pic)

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

    def _pagecount(self, html, page):
        """总页数：文本「1/N」优先 → 「尾页」锚 N → ±页链接 → 1；站点自身 100 页封顶。"""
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
        for mm in re.finditer(r'href="[^"]*?/genre/\d+-(\d{1,9})\.html"[^>]*>\s*尾页', html or ""):
            try:
                return max(page, min(int(mm.group(1)), PAGE_CAP))
            except Exception:
                continue
        pages = [int(x) for x in _RE_PAGE_LINK.findall(html or "")]
        if pages:
            return max(page, min(max(pages), PAGE_CAP))
        return max(page, 1)

    def homeContent(self, filter=False):
        try:
            return {"class": CLASSES,
                    "filters": {str(c["type_id"]): FILTERS.get(str(c["type_id"]), [])
                                for c in CLASSES}}
        except Exception:
            return {"class": CLASSES, "filters": {}}

    def homeVideoContent(self):
        try:
            html = self._get(self.site_url + "/")
            videos = self._parse_cards(html, limit=24)
            if not videos:
                videos = self._parse_cards(
                    self._get("%s/genre/1.html" % self.site_url), limit=24)
            self.log("home 推荐: %d 条" % len(videos))
            return {"list": videos}
        except Exception as e:
            self.log("homeVideoContent FAIL:", repr(e)[:120])
            return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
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
            tid = str(tid or "1").strip() or "1"

            sub = str(ext.get("sub", "") or "").strip()
            if sub and re.match(r'^\d+$', sub):
                tid = sub

            url = self._build_url(tid, page, ext)
            html = self._get(url)
            cards = self._parse_cards(html)
            if not cards:
                time.sleep(0.3)
                html = self._get(url)
                cards = self._parse_cards(html)
            pc = self._pagecount(html, page)
            self.log("分类 tid=%s p=%d ext=%s -> %d 条 总页 %d"
                     % (tid, page, ext, len(cards), pc))
            return {"list": cards, "page": page, "pagecount": pc,
                    "limit": len(cards) or PAGE_LIMIT, "total": pc * PAGE_LIMIT}
        except Exception as e:
            self.log("categoryContent FAIL:", repr(e)[:120])
            return {"list": [], "page": 1, "pagecount": 1,
                    "limit": PAGE_LIMIT, "total": 0}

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
            txt = self._fetch(url, timeout=12)
            data = None
            try:
                data = json.loads(txt)
            except Exception:
                data = None
            cards, pc, total = [], 1, 0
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
            self.log("search: %s p%d -> %d 条 (total=%s)" % (kw, page, len(cards), total))
            return {"list": cards, "page": page, "pagecount": pc,
                    "limit": len(cards) or 20, "total": total or len(cards)}
        except Exception as e:
            self.log("searchContent FAIL:", repr(e)[:120])
            return {"list": [], "page": 1, "pagecount": 1, "limit": 1, "total": 0}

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
            html = self._get("%s/film/%s.html" % (self.site_url, en))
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

            # 站点有两次「更新：」——先上传日期，后「状态/日期」；状态与日期必须取同一行
            date, remarks = "", ""
            mst = re.search(r'更新[:：]\s*([^\s/<：:]{1,30}?)\s*/\s*(\d{4}-\d{2}-\d{2})', text)
            if mst:
                st = self._clean(mst.group(1))
                if st and not re.match(r'^\d{4}-\d{2}-\d{2}$', st):
                    remarks, date = st, mst.group(2)
            if not date:
                mdate = (re.search(r'更新[:：]\s*(\d{4}-\d{2}-\d{2})', text)
                         or re.search(r'(\d{4}-\d{2}-\d{2})', text))
                date = mdate.group(1) if mdate else ""
            if not remarks:
                if date:
                    remarks = date
                else:
                    mr = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                    remarks = mr.group(1) if mr else ""

            score = ""
            ms = re.search(r'(\d+(?:\.\d+)?)\s*(?:分)?\s*(?:还行|力荐|推荐|较差|很差|不错|一般)', text)
            if ms:
                score = ms.group(1)
                if score in ("0", "0.0"):
                    score = ""

            # 简介：标题随主题变体（剧情简介/故事提要/故事摘要/故事脉络…），按 #desc 锚点定位正文
            _INTRO_LAB = (r'(?:剧情简介|故事提要|故事摘要|故事脉络|故事大要|叙事撮要|内容提要|剧情梗概|'
                          r'剧情介绍|内容简介|故事简介|影片简介)')
            _INTRO_STOP = (r'(?:播放地址|观众心声|相关推荐|剧集列表|猜你喜欢|网友评论|'
                           r'立即播放|</body)')
            content, seg = "", ""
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

            # 线路 + 选集：只在「播放地址」区取；选集链接原文照用（en 带尾缀 f）
            play_seg = html
            mp0 = re.search(r'播放地址', html)
            if mp0:
                play_seg = html[mp0.start():]
            groups, tabs = {}, []
            for sid, nm in _RE_ETAB.findall(play_seg):
                nm = self._clean(nm)
                if nm and nm not in [t[1] for t in tabs]:
                    tabs.append((str(int(sid)), nm))
            for href, _en, sid, nid, ep in re.findall(
                    r'href="(/watch/([^/"#?]+)/(\d+)/(\d+)\.html)"[^>]*>\s*([^<]{0,40}?)\s*<',
                    play_seg):
                nm = self._clean(ep)
                if nm in ("立即播放", "播放", "详情", "更多", "下载", "APP下载"):
                    nm = ""
                groups.setdefault(str(int(sid)), []).append(
                    (int(nid), nm, self._fix_url(href)))
            if not groups:
                m1 = re.search(r'href="(/watch/%s/1/1\.html)"' % re.escape(en), html) or \
                     re.search(r'href="(/watch/[^/"#?]+/1/1\.html)"', html)
                if m1:
                    groups["1"] = [(1, "正片", self._fix_url(m1.group(1)))]

            def _eps_line(eps):
                best, order = {}, []
                for n, t, h in sorted(eps, key=lambda x: x[0]):
                    if h not in best:
                        best[h] = (n, t)
                        order.append(h)
                    elif t and not best[h][1]:
                        best[h] = (n, t)
                single = (len(order) == 1)
                return "#".join("%s$%s" % (best[h][1] or ("正片" if single else "第%d集" % best[h][0]), h)
                                for h in order)

            play_from, play_url, used = [], [], set()
            for sid, nm in tabs:
                line = _eps_line(groups.get(sid) or [])
                if not line:
                    continue
                used.add(sid)
                play_from.append(nm or ("线路%s" % sid))
                play_url.append(line)
            for sid in sorted(set(groups) - used, key=lambda x: int(x)):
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
        if not u:
            return ""
        u = str(u).strip().strip('"\'')
        u = u.replace("\\/", "/").replace("&amp;", "&")
        if "\\u" in u:
            try:
                u = re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), u)
            except Exception:
                pass
        if u.startswith("//"):
            u = "https:" + u
        return u.strip()

    def _is_media(self, u):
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
            if "m3u8" in q:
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

    def _play_candidates(self, html):
        out = []
        # ① MacCMS 标准 player_aaaa（可能多次出现）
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
        # ② MacPlayer 配置
        for mj in re.finditer(r'MacPlayer(?:Config)?\s*=\s*(\{[\s\S]{0,6000}?\})\s*;', html or "", re.I):
            mu = re.search(r'["\']?url["\']?\s*:\s*["\']([^"\']+)["\']', mj.group(1), re.I)
            if mu:
                u = self._decode_player_url(mu.group(1), 0)
                if u:
                    out.append(u)
        # ③ iframe ④ data-* / video|source ⑤ 明文直链
        for mi in _RE_IFRAME.finditer(html or ""):
            u = self._norm_url(mi.group(1))
            if u and not u.startswith("about"):
                out.append(u)
        for ma in re.finditer(r'(?:data-video|data-url|data-play|data-src)\s*=\s*["\']([^"\']{8,500})["\']',
                              html or "", re.I):
            u = self._norm_url(ma.group(1))
            if u and (self._is_media(u) or u.startswith("http")):
                out.append(u)
        for mv in re.finditer(r'<(?:video|source)\b[^>]*?src\s*=\s*["\']([^"\']+)["\']', html or "", re.I):
            u = self._norm_url(mv.group(1))
            if u:
                out.append(u)
        for md in _RE_DIRECT.finditer(html or ""):
            out.append(self._norm_url(md.group(1)))
        seen, res = set(), []
        for u in out:
            if not u or u in seen:
                continue
            seen.add(u)
            res.append(u)
        return res

    def _resolve_play(self, play_page, depth=0):
        html = self._get(play_page, timeout=12)
        if not html:
            return "", ""
        embed = ""
        for cand in self._play_candidates(html):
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
                if depth == 0:
                    sub, _ = self._resolve_play(cand, depth + 1)
                    if sub:
                        return sub, embed
        return "", embed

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
