# coding=utf-8
"""
全能影视 jspottery.com | TVBox Python 爬虫
站点形态: MacCMS/MyUI 老式 index.php 模板, HTML 直出, 列表/详情/播放明文无盾;
          仅 search.php(筛选/搜索) 带 idc_search_browser JS Cookie 验证墙, 需取 hash
          种 cookie + 带 _idc_pass 参数二次请求放行。
路由:
  列表(无墙)   /list/<tid>-<page>.html            子类 tid 直接换 list id
  筛选/搜索(墙) /search.php?searchtype=5&tid=<tid>&area=&year=&yuyan=&order=&page=<n>&searchword=
  详情         /quanneng/<vid>.html
  播放         /play/<vid>-<sid>-<nid>.html
卡片: div.myui-vodlist__box > a.myui-vodlist__thumb[href][title][style=background:url(封面)]
      h4.title>a 片名兜底; p.text 主演副标题; span.pic-tag-top 评分; span.pic-text 备注
详情: 封面 img.lazyload data-original; p.data 标签↔值配对(分类/地区/年份/主演/导演/更新);
      简介 #jq 折叠全文 → span.sketch 截断摘要 → meta description 兜底; 线路 #playlistN ↔ 选集盒
播放: 播放页 var now="明文m3u8"; parse:0 直链; 提取不到 parse:1 交壳子嗅探
合规: 片名/类型命中伦理情色黑名单的影片一律剔除(不进列表/详情)。
简介固定前缀: 🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！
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
                print("[jspottery]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://www.jspottery.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/templets/default/images/img/logo.png"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# ===================== 分类 =====================
CLASSES = [
    {"type_id": "1",  "type_name": "电影"},
    {"type_id": "2",  "type_name": "电视剧"},
    {"type_id": "3",  "type_name": "综艺"},
    {"type_id": "4",  "type_name": "动漫"},
    {"type_id": "29", "type_name": "短剧"},
]

# 子类 tid(列表通道直接换 id)
_SUBS = {
    "1": [("5", "动作片"), ("6", "喜剧片"), ("7", "爱情片"), ("8", "科幻片"),
          ("9", "恐怖片"), ("10", "剧情片"), ("11", "战争片"), ("12", "纪录片")],
    "2": [("13", "国产剧"), ("14", "香港剧"), ("15", "台湾剧"), ("16", "欧美剧"),
          ("25", "韩国剧"), ("26", "日本剧"), ("27", "泰国剧"), ("28", "海外剧"),
          ("29", "短剧")],
    "3": [("30", "大陆综艺"), ("31", "港台综艺"), ("32", "日韩综艺"), ("33", "欧美综艺")],
    "4": [("34", "大陆动漫"), ("35", "日本动漫"), ("36", "欧美动漫"),
          ("37", "海外动漫"), ("38", "动画片")],
}

# 筛选项(对齐站点 list 页面板链接原值)
_AREAS = [
    {"n": "全部", "v": ""}, {"n": "大陆", "v": "大陆"}, {"n": "香港", "v": "香港"},
    {"n": "台湾", "v": "台湾"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"},
    {"n": "欧美", "v": "欧美"}, {"n": "泰国", "v": "泰国"}, {"n": "其他", "v": "其他"},
]
_YEARS = [{"n": "全部", "v": ""}] + \
         [{"n": str(y), "v": str(y)} for y in range(2026, 2011, -1)]
_LANGS = [
    {"n": "全部", "v": ""}, {"n": "国语", "v": "国语"}, {"n": "粤语", "v": "粤语"},
    {"n": "英语", "v": "英语"}, {"n": "日语", "v": "日语"}, {"n": "韩语", "v": "韩语"},
    {"n": "泰语", "v": "泰语"}, {"n": "法语", "v": "法语"},
]
_SORTS = [
    {"n": "时间", "v": "time"}, {"n": "人气", "v": "hit"}, {"n": "评分", "v": "commend"},
]

FILTERS = {}
for c in CLASSES:
    tid = c["type_id"]
    rows = []
    if tid in _SUBS:
        rows.append({"key": "cat", "name": "类型",
                     "value": [{"n": "全部", "v": ""}] +
                              [{"n": n, "v": i} for i, n in _SUBS[tid]]})
    rows.append({"key": "area", "name": "地区", "value": _AREAS})
    rows.append({"key": "year", "name": "年份", "value": _YEARS})
    rows.append({"key": "yuyan", "name": "语言", "value": _LANGS})
    rows.append({"key": "order", "name": "排序", "value": _SORTS})
    FILTERS[tid] = rows

# ===================== 伦理/情色黑名单(片名或类型命中即剔除) =====================
_EROTIC_KEYWORDS = [
    "淫", "人妻", "人母", "未亡人", "少妇", "熟女", "人夫", "援交", "风俗",
    "乱伦", "NTR", "寝取", "情色", "三级片", "成人片", "禁断", "不伦", "背德",
    "欧尼酱", "欧奈酱", "肉穴", "蜜穴", "肉棒", "做爱", "性爱", "性交", "奸情",
    "通奸", "偷情", "出轨", "外遇", "劈腿", "继母", "继妹", "表嫂", "弟媳",
    "寡妇", "遗孀", "欲女", "荡妇", "淫妇", "狐狸精", "AV", "女优", "男优",
    "裸聊", "脱衣", "妓院", "青楼", "勾栏", "床戏", "激情戏", "色情", "猥亵",
    "性侵", "强奸", "迷奸", "轮奸", "萝莉", "学生妹", "妓女", "娼妓", "嫖客",
    "苟合", "野合", "裸照", "艳照", "丝袜", "内衣秀", "泳装秀", "比基尼",
    "全裸", "露点", "爆乳", "美腿", "翘臀", "卖肉", "里番", "肉番", "魅魔",
    "触手", "催眠", "调教", "凌辱", "奴隶", "玩偶", "人嫁", "兄嫁", "姊嫁",
    "童养媳", "纳妾", "通房", "婢女", "侍女", "人妻的嘴唇", "淫狱",
    "后宫露营", "鼠标光标", "点击女孩子", "疯狂点击",
]

# ===================== 正则 =====================
# 列表卡片盒
_RE_BOX = re.compile(
    r'<div class="myui-vodlist__box">([\s\S]*?)(?=<div class="myui-vodlist__box">|</ul>)',
    re.I)
_RE_THUMB = re.compile(
    r'<a[^>]*class="myui-vodlist__thumb"[^>]*href="([^"]+)"[^>]*title="([^"]*)"[^>]*'
    r'style="background:\s*url\(([^)]+)\)', re.I)
_RE_THUMB_HREF = re.compile(r'href="(/quanneng/\d+\.html)"', re.I)
_RE_THUMB_TITLE = re.compile(r'title="([^"]+)"', re.I)
_RE_BOX_PIC = re.compile(r'background:\s*url\(([^)]+)\)', re.I)
# 锚点自身懒加载属性(搜索页 a.thumb.lazyload 封面挂 data-original)
_RE_BOX_ANCHOR_PIC = re.compile(
    r'(?:data-original|data-src)="([^"]+\.(?:jpg|jpeg|png|webp|gif)[^"]*)"', re.I)
_RE_BOX_IMG = re.compile(
    r'<img[^>]*?(?:data-original|data-src|src)="([^"]+\.(?:jpg|jpeg|png|webp|gif)[^"]*)"',
    re.I)
_RE_BOX_TITLE = re.compile(
    r'<h4 class="title[^"]*">\s*<a[^>]*title="([^"]*)"', re.I)
_RE_BOX_SUB = re.compile(
    r'<p class="text[^"]*">([\s\S]*?)</p>', re.I)
_RE_BOX_SCORE = re.compile(
    r'<span class="pic-tag pic-tag-top"[^>]*>\s*([^<]+?)\s*</span>', re.I)
_RE_BOX_NOTE = re.compile(
    r'<span class="pic-text[^"]*">\s*([^<]+?)\s*</span>', re.I)

# 详情
_RE_H1 = re.compile(r'<h1[^>]*>([\s\S]*?)</h1>', re.I)
_RE_DETAIL_PIC = re.compile(
    r'<img[^>]*class="lazyload"[^>]*data-original="([^"]+)"', re.I)
_RE_META = re.compile(
    r'(分类|类型|地区|年份|主演|导演|更新|语言)[：:]\s*([\s\S]*?)(?='
    r'(?:分类|类型|地区|年份|主演|导演|更新|语言)[：:]|$)', re.I)
_RE_DESC = re.compile(r'name="description" content="([^"]+)"', re.I)
_RE_JQ_SECTION = re.compile(
    r'id="jq"([\s\S]*?)(?=猜你喜欢|同类型|热播|<!--\s*广告位|</body>)', re.I)
_RE_JQ_P = re.compile(r'<p[^>]*>([\s\S]*?)</p>', re.I)
_RE_SKETCH = re.compile(
    r'<span class="sketch[^"]*">([\s\S]*?)</span>', re.I)

# 线路与选集
_RE_TAB = re.compile(
    r'<a href="#playlist(\d+)"[^>]*>([^<]+)</a>', re.I)
_RE_PLAYLIST = re.compile(
    r'<div id="playlist(\d+)"[^>]*>([\s\S]*?)(?=<div id="playlist\d+"|</div>\s*</div>)',
    re.I)
_RE_EP = re.compile(
    r'<li[^>]*>\s*<a[^>]*title="([^"]*)"[^>]*href="([^"]+)"', re.I)

# 播放变量
_RE_NOW = re.compile(r'var\s+now\s*=\s*"([^"]+)"', re.I)
_RE_PN = re.compile(r'var\s+pn\s*=\s*"([^"]*)"', re.I)

# 分页徽标: <li class="visible-xs"><a class="btn btn-warm">1/1299</a></li>
_RE_PAGE_BADGE = re.compile(r'btn btn-warm">(\d+)\s*/\s*(\d+)', re.I)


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
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": self.site_url + "/",
        }
        self._play_cache = {}
        self.log("init: site=%s" % self.site_url)

    # -------- 网络 --------
    def _raw_fetch(self, url, headers=None, timeout=20):
        try:
            h = dict(self.headers)
            if headers:
                h.update(headers)
            rsp = self.fetch(url, headers=h, timeout=timeout)
            if hasattr(rsp, "text"):
                return rsp.text or ""
            if hasattr(rsp, "content"):
                return rsp.content.decode("utf-8", "ignore")
            return str(rsp)
        except Exception as e:
            self.log("fetch FAIL %s -> %s" % (url, e))
            return ""

    def _fetch(self, url, timeout=20):
        """普通列表通道(无墙), 重试取最长 HTML。"""
        best, best_len = "", 0
        for _ in range(3):
            txt = self._raw_fetch(url, timeout=timeout)
            if len(txt) > best_len:
                best, best_len = txt, len(txt)
            if best_len >= 3000:
                return best
            time.sleep(1)
        return best

    def _fetch_wall(self, url, timeout=20):
        """search.php 验证墙: 取 hash 种 cookie + _idc_pass 二次请求放行。"""
        first = self._raw_fetch(url, timeout=timeout)
        if len(first) >= 3000:
            return first
        m = re.search(r'idc_search_browser=([a-f0-9]+)', first)
        if not m:
            return first
        hh = m.group(1)
        pas = format(int(time.time() * 1000), "x") + \
            "".join(random.choice("0123456789abcdefghijklmnopqrstuvwxyz")
                    for _ in range(6))
        sep = "&" if "?" in url else "?"
        url2 = url + sep + "_idc_pass=" + pas
        second = self._raw_fetch(
            url2, headers={"Cookie": "idc_search_browser=" + hh}, timeout=timeout)
        return second if len(second) >= 3000 else first

    def _fix_url(self, url):
        if not url:
            return ""
        url = url.strip().strip("\"'").rstrip(";").strip()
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

    def _is_erotic(self, name, clazz=""):
        text = (name or "") + " " + (clazz or "")
        for kw in _EROTIC_KEYWORDS:
            if kw and kw in text:
                return True
        return False

    # -------- 卡片提取 --------
    def _main_segment(self, html):
        """主体板块 = 筛选条 myui-panel active 之前的卡片墙;
        active 之后为热门/推荐区, 不参与分页, 剔除。"""
        ia = html.find('myui-panel active')
        if ia > 0:
            return html[:ia]
        return html

    def _extract_videos(self, html, main_only=True):
        videos, seen = [], set()
        if not html:
            return videos
        seg = self._main_segment(html) if main_only else html
        # 主体段为空或无卡片时兜底全量, 避免搜索/筛选页空箱
        if main_only and seg.count('myui-vodlist__box') == 0:
            seg = html
        opens = [m.start() for m in re.finditer(
            r'<div class="myui-vodlist__box">', seg)]
        for i, op in enumerate(opens):
            end = opens[i + 1] if i + 1 < len(opens) else len(seg)
            box = seg[op:end]
            mh = _RE_THUMB.search(box)
            if mh:
                href, title, pic = mh.group(1), mh.group(2), mh.group(3)
            else:
                mh = _RE_THUMB_HREF.search(box)
                if not mh:
                    continue
                href = mh.group(1)
                mt = _RE_THUMB_TITLE.search(box)
                title = mt.group(1) if mt else ""
                mp = _RE_BOX_PIC.search(box)
                pic = mp.group(1) if mp else ""
            # 封面兜底: 锚背景图 → 锚点 data-original/data-src → 卡片 body 内 img
            if not pic:
                ma = _RE_BOX_ANCHOR_PIC.search(box)
                pic = ma.group(1) if ma else ""
            if not pic:
                mi = _RE_BOX_IMG.search(box)
                pic = mi.group(1) if mi else ""
            href = href.replace("&amp;", "&")
            if href in seen:
                continue
            mt = _RE_BOX_TITLE.search(box)
            if mt and mt.group(1):
                title = mt.group(1)
            ms = _RE_BOX_SUB.search(box)
            subtitle = self._clean(ms.group(1)) if ms else ""
            # 副标题去掉 "主演：" 前缀, 空格分隔统一为逗号
            subtitle = re.sub(r"^(主演|导演|地区|年份|类型)[：:]\s*", "", subtitle)
            subtitle = re.sub(r"\s+", ", ", subtitle)
            msc = _RE_BOX_SCORE.search(box)
            score = self._clean(msc.group(1)) if msc else ""
            mn = _RE_BOX_NOTE.search(box)
            note = self._clean(mn.group(1)) if mn else ""
            remarks = note or score
            title = self._clean(title)[:100] or href
            if self._is_erotic(title):
                continue
            seen.add(href)
            videos.append({
                "vod_id": href,
                "vod_name": title,
                "vod_pic": self._fix_url(pic) if pic else DEFAULT_PIC,
                "vod_remarks": remarks,
                "vod_subtitle": subtitle,
            })
        return videos

    def _page_count(self, html):
        if not html:
            return 1
        m = _RE_PAGE_BADGE.search(html)
        if m:
            return max(1, int(m.group(2)))
        pages = [int(p) for p in re.findall(r'/list/\d+-(\d+)\.html', html)]
        return max(pages) if pages else 1

    # ================= TVBox 接口 =================
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        try:
            html = self._fetch(self.site_url + "/")
            return {"list": self._extract_videos(html, main_only=False)}
        except Exception as e:
            self.log("homeVideo FAIL %s" % e)
            return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        try:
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

            route_tid = extend.get("cat") or tid
            has_filter = any(extend.get(k) for k in ("area", "year", "yuyan", "order"))

            if has_filter:
                # 筛选走 search.php 墙通道
                params = {"searchtype": "5", "tid": route_tid, "page": page}
                if extend.get("area"):
                    params["area"] = extend["area"]
                if extend.get("year"):
                    params["year"] = extend["year"]
                if extend.get("yuyan"):
                    params["yuyan"] = extend["yuyan"]
                if extend.get("order"):
                    params["order"] = extend["order"]
                url = self.site_url + "/search.php?" + urllib.parse.urlencode(params)
                html = self._fetch_wall(url)
            else:
                # 普通列表通道(无墙)
                url = self.site_url + "/list/%s-%d.html" % (route_tid, page)
                html = self._fetch(url)

            self.log("category: %s -> %d 卡" % (url, len(re.findall(r'/quanneng/', html))))
            videos = self._extract_videos(html)
            pagecount = self._page_count(html)
            return {
                "list": videos, "page": page, "pagecount": pagecount,
                "limit": 15, "total": pagecount * 15,
            }
        except Exception as e:
            self.log("category FAIL %s" % e)
            return {"list": [], "page": 1, "pagecount": 1, "limit": 15, "total": 0}

    def searchContent(self, key, quick, pg="1"):
        try:
            page = int(pg) if pg else 1
            params = {"searchtype": "5", "searchword": str(key), "page": page}
            url = self.site_url + "/search.php?" + urllib.parse.urlencode(params)
            self.log("search: %s" % url)
            html = self._fetch_wall(url)
            videos = self._extract_videos(html)
            return {
                "list": videos, "page": page,
                "pagecount": self._page_count(html),
                "limit": 15, "total": 999,
            }
        except Exception as e:
            self.log("search FAIL %s" % e)
            return {"list": [], "page": 1, "pagecount": 1, "limit": 15, "total": 0}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    def detailContent(self, ids):
        try:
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
            m = _RE_H1.search(html)
            if m:
                h1 = re.sub(r"<font[^>]*>[\s\S]*?</font>", "", m.group(1))
                name = self._clean(h1)
            if not name:
                m = re.search(r"<title>(.*?)</title>", html, re.S)
                if m:
                    name = self._clean(m.group(1).split("高清")[0].split("在线")[0])
            name = re.sub(r"\s*\(\d{4}\)\s*$", "", name).strip() or vod_id

            # 封面
            pic = DEFAULT_PIC
            m = _RE_DETAIL_PIC.search(html)
            if m:
                pic = self._fix_url(m.group(1))
            else:
                mi = _RE_BOX_IMG.search(html)
                if mi:
                    pic = self._fix_url(mi.group(1))

            # 元信息标签配对
            meta = {}
            for label, val in _RE_META.findall(html):
                label = label.strip()
                val = self._clean(val)
                if label not in meta and val:
                    meta[label] = val
            clazz = meta.get("分类") or meta.get("类型") or ""
            actor = re.sub(r"\s*\.\.+$", "", meta.get("主演", ""))
            actor = re.sub(r"\s+", ", ", actor) if actor else ""
            director = re.sub(r"\s*\.\.+$", "", meta.get("导演", ""))
            area = meta.get("地区", "")
            year = meta.get("年份", "")
            lang = meta.get("语言", "")
            update_t = meta.get("更新", "")

            # 伦理片详情同样拦截
            if self._is_erotic(name, clazz):
                self.log("  伦理片拦截: %s" % name)
                return {"list": []}

            # 简介: #jq 全文(段内 <p> 或裸 div 文本) → sketch 摘要 → meta description
            content = ""
            msec = _RE_JQ_SECTION.search(html)
            if msec:
                sec = msec.group(1)
                pm = _RE_JQ_P.search(sec)
                if pm:
                    content = self._clean(pm.group(1))
                else:
                    bm = re.search(r'myui-panel_bd">([\s\S]*?)$', sec)
                    if bm:
                        content = self._clean(bm.group(1))
            if not content:
                m = _RE_SKETCH.search(html)
                if m:
                    content = self._clean(m.group(1))
            if not content:
                m = _RE_DESC.search(html)
                if m:
                    content = self._clean(m.group(1))
            content = re.sub(r"@[^@]+@", "", content)  # 剥正文推广链
            content = re.sub(r"^剧情介绍\s*", "", content).strip()
            content = re.sub(r"\s*详情$", "", content).strip()
            content = (INTRO_PREFIX + "\n" + content) if content else INTRO_PREFIX

            # ===== 线路与选集 =====
            # 线路定义: #playlistN ↔ tab 文本
            tabs = {}
            for pid, alias in _RE_TAB.findall(html):
                tabs[pid] = self._clean(alias)
            playlists = {}
            for pid, seg in _RE_PLAYLIST.findall(html):
                playlists[pid] = seg

            play_from, play_url = [], []
            # 顺序: 有 tab 定义的按 tab 顺序, 其余按 pid 升序兜底
            ordered = [p for p in tabs if p in playlists]
            for pid in sorted(k for k in playlists if k not in tabs):
                ordered.append(pid)

            for pid in ordered:
                seg = playlists[pid]
                eps, seen_nid = [], set()
                for title, href in _RE_EP.findall(seg):
                    mn = re.search(r"-(\d+)\.html", href)
                    nid = int(mn.group(1)) if mn else len(eps) + 1
                    if nid in seen_nid:
                        continue
                    seen_nid.add(nid)
                    ep_name = self._clean(title) or ("第%02d集" % nid)
                    href = href.replace("&amp;", "&")
                    eps.append((nid, ep_name, href))
                if not eps:
                    continue
                eps.sort(key=lambda x: x[0])  # 集号正序
                alias = tabs.get(pid) or ("线路%s" % pid)
                play_from.append(alias)
                play_url.append("#".join(
                    "%s$%s" % (n, self._fix_url(h)) for _, n, h in eps))

            if not play_from:
                return {"list": []}

            subtitle = ("更新：%s" % update_t) if update_t else ""
            return {"list": [{
                "vod_id": vod_id,
                "vod_name": name,
                "vod_pic": pic,
                "vod_content": content,
                "vod_actor": actor,
                "vod_director": director,
                "vod_score": "",
                "vod_year": year,
                "vod_area": area,
                "vod_lang": lang,
                "vod_remarks": "%d条线路" % len(play_from),
                "vod_class": clazz,
                "vod_subtitle": subtitle,
                "vod_play_from": "$$$".join(play_from),
                "vod_play_url": "$$$".join(play_url),
            }]}
        except Exception as e:
            self.log("detail FAIL %s" % e)
            return {"list": []}

    # -------- 播放 --------
    def playerContent(self, flag, id, vipFlags):
        try:
            raw = str(id)
            play_page = raw if raw.startswith("http") else self._fix_url(raw)
            self.log("player: %s" % play_page)

            now = int(time.time())
            if raw in self._play_cache:
                ts, res = self._play_cache[raw]
                if now - ts < 600:
                    return res

            html = self._fetch(play_page)
            real_url = ""
            if html:
                m = _RE_NOW.search(html)
                if m:
                    real_url = m.group(1).replace("\\/", "/").replace("&amp;", "&")
            self.log("  url: %s" % (real_url[:120] if real_url else "EMPTY"))

            if real_url.startswith("http") and (
                    ".m3u8" in real_url.lower() or ".mp4" in real_url.lower()):
                res = {"parse": 0, "playUrl": "", "url": real_url,
                       "header": {"User-Agent": UA}}
                self._play_cache[raw] = (now, res)
                return res

            # 兜底: 交壳子嗅探
            res = {"parse": 1, "playUrl": "", "url": play_page,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
            self._play_cache[raw] = (now, res)
            return res
        except Exception as e:
            self.log("player FAIL %s" % e)
            return {"parse": 1, "playUrl": "", "url": "",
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
