# coding=utf-8
"""
风月影院 nbspwww.zhongjie-solar.com | TVBox Python 爬虫 
关键:
  - MacCMS10 + mytheme(qqtv) 自定义路由家族:
      列表页 /stack/id/{tid}.html (36部/页, 徽标 1/N, 筛选=排序+字母, 组合 /stack/by/{by}/id/{tid}/letter/{L}.html)
      排序页 /stack/by/{time|hits|score}/id/{tid}.html ; 字母页 /stack/id/{tid}/letter/{A-Z|0-9}.html
      聚合页 /lane/{tid}.html 与 /lane/{tid}-{page}.html (推荐6部 + 各子类面板12部, 网站翻页第2页起即此形态)
      详情页 /yingshi/z{id}.html ; 播放页 /vodview/z{id}/{sid}/{nid}.html
      搜索页 /scan3/wd/{kw}.html (10部/页) ; 翻页 /scan3/page/{N}/wd/{kw}.html ; 属性筛选 /scan3/{area|year}/{val}(/page/{N}).html
  - 影片数量实时同步: 每页头部导航 <span class="count">N</span> 现读总数, pagecount=ceil(总数/36);
    stack 页另有 <a class="btn btn-warm">1/3073</a> 徽标现读双源校验
  - 播放: var player_aaaa.url 即真 m3u8 直链 (encrypt=0)
  - **CF 520 抗连片加固**: 本站源站动态页大面积间歇 520 (CF 缓存页正常),
    _fetch 必须多次重试(实测成功率约20~30%/次), 这是本站可用性的生命线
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
                print("[fengyue]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://nbspwww.zhongjie-solar.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/template/qqtv/statics/img/load.gif"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 站点导航五大类 (与网站导航一字不差, 综艺片=网站原名)
CLASSES = [
    {"type_id": "1",  "type_name": "电影"},
    {"type_id": "2",  "type_name": "电视剧"},
    {"type_id": "3",  "type_name": "综艺片"},
    {"type_id": "4",  "type_name": "动漫"},
    {"type_id": "24", "type_name": "短剧"},
]

# 网站列表页筛选原文镜像: 排序(时间/人气/评分) + 首字母(全部/A-Z/0-9)
_SORTS = [{"n": "时间", "v": "time"},
          {"n": "人气", "v": "hits"},
          {"n": "评分", "v": "score"}]
_LETTERS = [{"n": "全部", "v": ""}] + \
           [{"n": chr(c), "v": chr(c)} for c in range(65, 91)] + \
           [{"n": "0-9", "v": "0-9"}]

FILTERS = {}
for c in CLASSES:
    FILTERS[c["type_id"]] = [
        {"key": "sort_field", "name": "排序", "value": _SORTS},
        {"key": "letter", "name": "字母", "value": _LETTERS},
    ]

_SORT_CN = {"时间": "time", "最新": "time", "按更新": "time", "time": "time",
            "人气": "hits", "热门": "hits", "hits": "hits",
            "评分": "score", "score": "score"}


# ===================== 正则 =====================
# 列表卡片: thumb 链接 + 标题 + 海报 + 评分 + 副标题
_RE_CARD = re.compile(
    r'<a class="iqy-vodlist__thumb[^"]*" href="(/yingshi/z\d+)\.html" '
    r'title="([^"]*)"[\s\S]{0,300}?data-original="([^"]+)"'
    r'[\s\S]{0,300}?pic-tag pic-tag-top[^>]*>([\d.]+)分'
    r'[\s\S]{0,300}?pic-text text-right">([^<]+)</span>',
    re.I)

# 卡片轻量版 (无评分时兜底)
_RE_CARD_LITE = re.compile(
    r'<a class="iqy-vodlist__thumb[^"]*" href="(/yingshi/z\d+)\.html" '
    r'title="([^"]*)"[\s\S]{0,300}?data-original="([^"]+)"'
    r'[\s\S]{0,600}?pic-text text-right">([^<]+)</span>',
    re.I)

# 面板块 (标题 + 列表)
_RE_PANEL = re.compile(
    r'<h3 class="title">([^<]+)</h3>[\s\S]{0,500}?<ul class="iqy-vodlist'
    r'[\s\S]{0,100000}?</ul>', re.I)

# 导航实时计数: <a href="/lane/{tid}.html"> ... <span class="count">N</span>
# (在 _live_total 中按 tid 现拼正则)

# stack 徽标: <a class="btn btn-warm">1/3073</a>
_RE_BADGE = re.compile(
    r'<a class="btn btn-warm"[^>]*>\s*\d+/(\d+)\s*</a>', re.I)

# 详情页
_RE_TITLE = re.compile(r'<h1 class="title">([\s\S]*?)</h1>', re.I)
_RE_DETAIL_PIC = re.compile(
    r'class="iqy-content__thumb"[\s\S]{0,600}?data-original="([^"]+)"', re.I)
_RE_DETAIL_REMARK = re.compile(
    r'class="iqy-content__thumb"[\s\S]{0,600}?pic-text text-right">([^<]+)</span>',
    re.I)
_RE_VTYPE = re.compile(
    r'分类：</span><a href="/lane/\d+\.html">([^<]+)</a>', re.I)
_RE_AREA = re.compile(r'地区：</span><a[^>]*>([^<]+)</a>', re.I)
_RE_YEAR = re.compile(r'年份：</span><a[^>]*>([^<]+)</a>', re.I)
_RE_ACTOR = re.compile(r'主演：</span>([^<]*)</p>', re.I)
_RE_DIRECTOR = re.compile(r'导演：</span>([^<]*)</p>', re.I)
_RE_SCORE = re.compile(r'class="branch">([\d.]+)</span>', re.I)
_RE_UPDATE = re.compile(r'class="text-red">([^<]+)</span>', re.I)
# 简介: sketch 优先, 隐藏 data 段兜底
_RE_INTRO = re.compile(
    r'<span class="sketch content">([\s\S]*?)</span>', re.I)
_RE_INTRO_DATA = re.compile(
    r'<span class="data" style="display: none;"><p>([\s\S]*?)</p></span>',
    re.I)
_RE_META_DESC = re.compile(
    r'<meta[^>]*name=["\']description["\'][^>]*content=["\']([^"\']*)["\']',
    re.I)

# 详情页线路 tabs (换线路 dropdown DOM 原序): <a href="#playlist2" data-toggle="tab">线路3</a>
_RE_TABS = re.compile(
    r'<a href="#playlist(\d+)"[^>]*data-toggle="tab">([^<]+)</a>', re.I)
# 剧集: <a class="btn btn-default" href="/vodview/z{id}/{sid}/{nid}.html">第01集</a> (a 标签可带 class 等属性)
_RE_EP = re.compile(r'<a[^>]*href="(/vodview/[^"]+)"[^>]*>([^<]+)</a>', re.I)

# 播放页 player_aaaa
_RE_PLAYER = re.compile(
    r'var\s+player_aaaa\s*=\s*(\{.*?\})\s*</script>', re.S | re.I)

# 搜索/scan 分页徽标 (btn-warm 带 1/N)
_RE_SCAN_BADGE = re.compile(r'(\d+/(\d+))</a>', re.I)


class Spider(Spider):

    def getName(self):
        return "风月影院"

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
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Referer": self.site_url + "/",
            "Upgrade-Insecure-Requests": "1",
        }
        self.default_pic = DEFAULT_PIC
        self._play_cache = {}
        self._stats_cache = {}   # tid -> (pagecount, total) 页1徽标现读缓存
        self.log("init: site=%s" % self.site_url)

    # -------- CF 520 抗连片: 重试是本站生命线 --------
    # 本站规律: 源站动态页大面积间歇 520 (单次成功率约 10~30%),
    # 但一旦某 URL 成功一次 200, CF 即缓存(cf-cache-status: HIT)后续秒开。
    # 重试循环 = 自然加热 CF 缓存, 首次成功后同类请求稳定。
    def _fetch(self, url, timeout=18, headers=None, retries=10):
        h = dict(self.headers)
        if headers:
            h.update(headers)
        last = ""
        for i in range(retries):
            try:
                rsp = self.fetch(url, headers=h, timeout=timeout)
                if hasattr(rsp, "text"):
                    text = rsp.text or ""
                else:
                    text = rsp.content.decode("utf-8", "ignore")
                # CF 520/522/524 错误页极短, 直接重试
                if len(text) > 1000:
                    return text
                last = text
                self.log("  第%d次响应异常(len=%d), 重试: %s" %
                         (i + 1, len(text), url[:80]))
            except Exception as e:
                last = ""
                self.log("  第%d次请求FAIL: %s" % (i + 1, e))
            if i < retries - 1:
                try:
                    time.sleep(0.5)
                except Exception:
                    pass
        self.log("  重试耗尽, 放弃: %s" % url[:80])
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

    # -------- 卡片/面板提取 --------
    def _card_list(self, html):
        videos = []
        seen = set()
        for rex in (_RE_CARD, _RE_CARD_LITE):
            for href, alt, pic, _score, remark in rex.findall(html):
                if href in seen:
                    continue
                seen.add(href)
                videos.append({
                    "vod_id":      href,
                    "vod_name":    self._clean(alt)[:100],
                    "vod_pic":     self._fix_url(pic) or self.default_pic,
                    "vod_remarks": self._clean(remark)[:40],
                })
            if videos:
                return videos
        return videos

    def _panels(self, html):
        """按 h3 标题切面板: 返回 [(标题, 面板html)]"""
        out = []
        for m in _RE_PANEL.finditer(html):
            out.append((m.group(1).strip(), m.group(0)))
        return out

    def _extract_stack(self, html):
        """stack 列表页: 跳过'推荐'面板, 取其余面板中卡片数最多的列表区 (36部)"""
        best = ""
        for title, seg in self._panels(html):
            if "推荐" in title:
                continue
            n = len(re.findall(r'class="iqy-vodlist__thumb', seg))
            if n > len(re.findall(r'class="iqy-vodlist__thumb', best)):
                best = seg
        if best:
            return self._card_list(best)
        return self._card_list(html)

    def _extract_lane(self, html):
        """lane 聚合页 (网站第2页起形态): 跳过'推荐'面板, 其余子类面板全部保留"""
        videos = []
        seen = set()
        for title, seg in self._panels(html):
            if "推荐" in title:
                continue
            for v in self._card_list(seg):
                if v["vod_id"] in seen:
                    continue
                seen.add(v["vod_id"])
                videos.append(v)
        return videos

    def _extract_home(self, html):
        """首页: 全部卡片去重"""
        videos = []
        seen = set()
        for v in self._card_list(html):
            if v["vod_id"] in seen:
                continue
            seen.add(v["vod_id"])
            videos.append(v)
        return videos

    # -------- 数量实时同步 --------
    def _live_total(self, html, tid):
        """每页头部导航的 <span class="count">N</span> 即该分类实时总数"""
        m = re.search(
            r'href="/lane/%s\.html"[\s\S]{0,300}?class="count">(\d+)</span>'
            % re.escape(str(tid)), html)
        if m:
            try:
                return int(m.group(1))
            except Exception:
                pass
        return None

    def _page_info(self, html, tid):
        """双源: 优先 stack 徽标 1/N, 否则 ceil(实时总数/36)"""
        pagecount = None
        m = _RE_BADGE.search(html)
        if m:
            try:
                pagecount = max(1, int(m.group(1)))
            except Exception:
                pagecount = None
        total = self._live_total(html, tid)
        if pagecount is None and total:
            pagecount = (total + 35) // 36
        if pagecount is None:
            pagecount = 1
        if total is None:
            total = pagecount * 36
        # 页1时缓存 (lane 第2页起无徽标, 用缓存/实时导航数兜底)
        self._stats_cache[str(tid)] = (pagecount, total)
        return pagecount, total

    def _norm_filter(self, kind, val):
        """筛选值清洗: 防 '全部'/显示名污染 URL"""
        if val in (None, "", "全部", -1, "-1"):
            return ""
        val = str(val).strip()
        if kind == "sort":
            return _SORT_CN.get(val, "")
        if kind == "letter":
            if re.match(r'^[A-Z]$', val) or val == "0-9":
                return val
            return ""
        return ""

    def _build_stack_url2(self, tid, by="", letter=""):
        u = self.site_url + "/stack"
        if by:
            u += "/by/" + by
        u += "/id/" + str(tid)
        if letter:
            u += "/letter/" + urllib.parse.quote(letter)
        return u + ".html"

    def _build_lane_url(self, tid, page):
        return "%s/lane/%s-%d.html" % (self.site_url, tid, page)

    def _build_search_url(self, wd, page=1):
        q = urllib.parse.quote(str(wd))
        if page <= 1:
            return "%s/scan3/wd/%s.html" % (self.site_url, q)
        return "%s/scan3/page/%d/wd/%s.html" % (self.site_url, page, q)

    # ===================== 对外接口 =====================
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        html = self._fetch(self.site_url + "/")
        videos = self._extract_home(html)
        return {"list": videos[:40]}

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if pg else 1
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not extend:
            extend = {}

        by = self._norm_filter("sort", extend.get("sort_field"))
        letter = self._norm_filter("letter", extend.get("letter"))

        # 第1页(含筛选)走 stack 列表页(徽标+筛选, 与网站一致); 第2页起走 lane 聚合页(网站翻页原文)
        # 兜底链: stack 520 耗尽 → lane/{tid}-{page} → lane/{tid} (CF 缓存命中率高, 绝不空)
        videos = []
        if page <= 1:
            url = self._build_stack_url2(tid, by, letter)
            self.log("category p1: %s" % url)
            html = self._fetch(url)
            videos = self._extract_stack(html)
            if not videos:
                self.log("  stack 空, 兜底 lane 聚合页")
                url2 = self._build_lane_url(tid, page)
                html2 = self._fetch(url2, retries=3)
                videos = self._extract_lane(html2)
                if videos:
                    html = html2
                if not videos:
                    html2 = self._fetch(self.site_url + "/lane/" + str(tid) + ".html", retries=3)
                    videos = self._extract_lane(html2)
                    if videos:
                        html = html2
        else:
            url = self._build_lane_url(tid, page)
            self.log("category p%d: %s" % (page, url))
            html = self._fetch(url)
            videos = self._extract_lane(html)

        self.log("  HTML 长度: %d, 卡片: %d" % (len(html), len(videos)))

        pagecount, total = self._page_info(html, tid)
        if page > 1 and len(videos) == 0:
            # lane 页失败兜底: 回退用缓存数量保持结构完整
            pagecount, total = self._stats_cache.get(
                str(tid), (page, page * 36))

        self.log("  最终: %d 条, 页 %d/%d, 总数 %s" %
                 (len(videos), page, pagecount, total))

        return {
            "list": videos, "page": page, "pagecount": pagecount,
            "limit": 36, "total": total,
        }

    def searchContent(self, key, quick, pg="1"):
        page = int(pg) if pg else 1
        url = self._build_search_url(key, page)
        self.log("search: %s" % url)
        html = self._fetch(url)
        self.log("  HTML 长度: %d" % len(html))
        videos = self._card_list(html)
        pagecount = 1
        m = _RE_SCAN_BADGE.search(html)
        if m:
            try:
                pagecount = max(1, int(m.group(2)))
            except Exception:
                pagecount = 1
        self.log("  搜索: %d 条, 页 %d/%d" % (len(videos), page, pagecount))
        return {
            "list": videos, "page": page, "pagecount": pagecount,
            "limit": 10, "total": 999,
        }

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0])
        url = vod_id if vod_id.startswith("http") else self._fix_url(vod_id)
        self.log("detail: %s" % url)

        html = self._fetch(url)
        self.log("  HTML 长度: %d" % len(html))
        if not html:
            return {"list": []}

        # 标题
        name = ""
        m = _RE_TITLE.search(html)
        if m:
            name = self._clean(m.group(1))
        if not name:
            m = re.search(r"<title>(.*?)</title>", html, re.S)
            if m:
                name = self._clean(m.group(1).split("-")[0])
        if not name:
            name = vod_id

        # 封面 + 副标题 (thumb 区 pic-text, 如 全15集/HD/已完结)
        pic = self.default_pic
        remark = ""
        m = _RE_DETAIL_PIC.search(html)
        if m:
            pic = self._fix_url(m.group(1))
        m = _RE_DETAIL_REMARK.search(html)
        if m:
            remark = self._clean(m.group(1))
        if not remark:
            m = _RE_UPDATE.search(html)
            if m:
                remark = self._clean(m.group(1)).split("/")[0]

        # 元信息 (与网站详情行一字不差)
        vtype = self._re_meta(html, _RE_VTYPE)
        area = self._re_meta(html, _RE_AREA)
        year = self._re_meta(html, _RE_YEAR)
        actor = self._re_meta(html, _RE_ACTOR)
        director = self._re_meta(html, _RE_DIRECTOR)
        score = self._re_meta(html, _RE_SCORE)

        # 简介多层兜底 + 前缀 (网站无简介时原文"暂无简介，敬请期待")
        content = ""
        m = _RE_INTRO.search(html)
        if m:
            content = self._clean(m.group(1))
        if not content:
            m = _RE_INTRO_DATA.search(html)
            if m:
                content = self._clean(m.group(1))
        if not content:
            m = _RE_META_DESC.search(html)
            if m:
                content = self._clean(m.group(1))
        if not content:
            content = "暂无简介，敬请期待"
        content = INTRO_PREFIX + "\n" + content

        # ===== 线路 + 剧集 (换线路 dropdown DOM 原序) =====
        tabs = _RE_TABS.findall(html)
        self.log("  线路: %s" % tabs)
        play_from = []
        play_url = []
        for pid, tab_name in tabs:
            mzone = re.search(
                r'id="playlist-%s"[^>]*>([\s\S]{0,200000}?)</div>\s*</div>'
                % re.escape(pid), html)
            eps = []
            if mzone:
                for ep_url, ep_name in _RE_EP.findall(mzone.group(1)):
                    eps.append("%s$%s" % (self._clean(ep_name), ep_url))
            if not eps:
                mzone2 = re.search(
                    r'id="playlist%s"[^>]*>([\s\S]{0,200000}?)</ul>'
                    % re.escape(pid), html)
                if mzone2:
                    for ep_url, ep_name in _RE_EP.findall(mzone2.group(1)):
                        eps.append("%s$%s" % (self._clean(ep_name), ep_url))
            if not eps:
                continue
            play_from.append(self._clean(tab_name) or ("线路%s" % pid))
            play_url.append("#".join(eps))

        if not play_from:
            self.log("  无剧集")
            return {"list": []}

        self.log("  线路数: %d, 各线路集数: %s" %
                 (len(play_from), [len(u.split("#")) for u in play_url]))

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
            "vod_remarks": remark or ("%d条线路" % len(play_from)),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }]}

    def _re_meta(self, html, rex):
        try:
            m = rex.search(html)
            if m:
                return self._clean(m.group(1))
        except Exception:
            pass
        return ""

    # -------- 播放 --------
    def playerContent(self, flag, id, vipFlags):
        play_page = id if id.startswith("http") else self._fix_url(id)
        self.log("player: %s" % play_page)

        now = 0
        try:
            now = int(time.time())
        except Exception:
            pass
        if play_page in self._play_cache:
            ts, res = self._play_cache[play_page]
            if now - ts < 600:
                return res

        # 播放是最后一步, 重试加码 (加热后秒开)
        html = self._fetch(play_page, retries=15)
        real_m3u8 = ""
        m = _RE_PLAYER.search(html) if html else None
        if m:
            raw = (m.group(1).replace("\\/", "/").replace('\\"', '"'))
            try:
                pj = json.loads(raw)
                real_m3u8 = (pj.get("url") or "").strip()
                self.log("  from=%s encrypt=%s url=%s" %
                         (pj.get("from"), pj.get("encrypt"), real_m3u8[:160]))
            except Exception:
                mu = re.search(r'"url"\s*:\s*"([^"]+)"', raw)
                if mu:
                    real_m3u8 = mu.group(1)

        if real_m3u8.startswith("//"):
            real_m3u8 = "https:" + real_m3u8

        if real_m3u8.startswith("http") and \
                (".m3u8" in real_m3u8.lower() or ".mp4" in real_m3u8.lower()):
            res = {
                "parse": 0,
                "playUrl": "",
                "url": real_m3u8,
                "header": {"User-Agent": UA, "Referer": self.site_url + "/"},
            }
            self._play_cache[play_page] = (now, res)
            self.log("  => 直链")
            return res

        # 兜底: 交给 TVBox 嗅探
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
