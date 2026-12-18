# coding=utf-8
"""
TVB云播 viptvb08.com | TVBox Python 爬虫 
关键:
  - 破自定义「滑动验证」盾: 首页拿 session -> 动态JS取 key/value -> md5(charCode+1拼接) 验证放行
  - MacCMS pathinfo 路由 /vod/{type|show|detail|play}/...
  - 逐 tid 定制筛选面板 (类型/地区/年份/排序), 逐字抄站点
  - 数量实时主源: 尾页算法 (尾页-1)*每页48 + 尾页实际条数, 每次抓站实时同步
  - 详情: 线路 h3.title <-> sort-list 剧集按 DOM 配对; 副标题取"更新至.."; 完整简介取隐藏 span.data > span.sketch
  - 播放: player_data.url -> 对应 jx.hktvyb.top parse 接口 -> 解析页 var playUrl 真实 m3u8
  - 简介加指定前缀
"""
import re
import sys
import json
import time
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
            r = self._sess.get(url, headers=headers, timeout=timeout, **kw)
            r.encoding = 'utf-8'
            return r

        def log(self, *a, **kw):
            try:
                print("[viptvb08]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "http://www.viptvb08.com"
# 地址发布页给三个镜像: www.viptvb08.com(电信) / www.viptvb09.com(全网) / www.hktv02.cc(移动)
MIRRORS = ["http://www.viptvb08.com", "http://www.viptvb09.com", "http://www.hktv02.cc"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/template/mytheme/statics/img/load.png"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 一级分类 (MacCMS type id)
CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "剧集"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "5", "type_name": "短剧"},
]

# 逐 tid 真实筛选面板 (2026-12 实测抄站)
_CLASSES_BY_TID = {
    "1": ["喜剧","爱情","恐怖","动作","科幻","剧情","战争","警匪","犯罪","动画","奇幻","武侠",
          "冒险","枪战","悬疑","惊悚","经典","青春","文艺","微电影","古装","历史","运动","农村","儿童","网络电影"],
    "2": ["古装","战争","青春偶像","喜剧","家庭","犯罪","动作","奇幻","剧情","历史","经典","乡村","情景","商战","网剧","其他"],
    "3": ["选秀","情感","访谈","播报","旅游","音乐","美食","纪实","曲艺","生活","游戏互动","财经","求职"],
    "4": ["情感","科幻","热血","推理","搞笑","冒险","萝莉","校园","动作","机战","运动","战争","少年","少女","社会","原创","亲子","益智","励志","其他"],
    "5": ["喜剧","爱情","恐怖","动作","科幻","剧情","战争","警匪","犯罪","动画","奇幻","武侠",
          "冒险","枪战","悬疑","惊悚","经典","青春","文艺","微电影","古装","历史","运动","农村","儿童","网络电影"],
}
_AREAS_BY_TID = {
    "1": ["大陆","香港","台湾","美国","法国","英国","日本","韩国","德国","泰国","印度","意大利","西班牙","加拿大","其他"],
    "2": ["大陆","香港","韩国","台湾","日本","美国","泰国","英国","新加坡","其他"],
    "3": ["大陆","香港","韩国","台湾","日本","美国","泰国","英国","新加坡","其他"],
    "4": ["国产","日本","欧美","其他"],
    "5": ["大陆","香港","台湾","美国","法国","英国","日本","韩国","德国","泰国","印度","意大利","西班牙","加拿大","其他"],
}
_YEARS = [str(y) for y in range(2026, 1999, -1)]
_SORTS = [{"n": "时间", "v": "time"}, {"n": "人气", "v": "hits"}, {"n": "评分", "v": "score"}]

FILTERS = {}
for c in CLASSES:
    tid = c["type_id"]
    FILTERS[tid] = [
        {"key": "class", "name": "类型",
         "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _CLASSES_BY_TID.get(tid, [])]},
        {"key": "area", "name": "地区",
         "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _AREAS_BY_TID.get(tid, [])]},
        {"key": "year", "name": "年份",
         "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _YEARS]},
        {"key": "by", "name": "排序", "value": _SORTS},
    ]

# ===================== 正则 =====================
_RE_SHIELD_JS = re.compile(r'src="([^"]+\.js[^"]*)"', re.I)
_RE_KV = re.compile(r'key="([a-f0-9]+)",value="([a-f0-9]+)"', re.I)
_RE_TYPE = re.compile(r'yanzheng_huadong\.php\?type=([a-f0-9]+)', re.I)
_RE_VERIFY_PATH = re.compile(r'get\("(/[^"]*yanzheng_huadong\.php)')

_RE_VODLIST = re.compile(r'<ul class="myui-vodlist[^>]*>([\s\S]*?)</ul>', re.I)
_RE_THUMB_A = re.compile(
    r'<a[^>]*class="[^"]*myui-vodlist__thumb[^"]*"([^>]*)>', re.I)
_RE_ATTR_HREF = re.compile(r'href="([^"]+)"', re.I)
_RE_ATTR_TITLE = re.compile(r'title="([^"]*)"', re.I)
_RE_ATTR_ORIG = re.compile(r'data-original="([^"]*)"', re.I)
_RE_REMARK = re.compile(r'<span[^>]*class="tag"[^>]*>([^<]*)</span>', re.I)
_RE_TAIL = re.compile(r'/vod/type/id/(\d+)/page/(\d+)\.html', re.I)

_RE_H1 = re.compile(r'<h1[^>]*class="title"[^>]*>([\s\S]*?)</h1>', re.I)
_RE_FULL_DESC = re.compile(
    r'<span class="data"[^>]*style="display:\s*none;"[^>]*>\s*<p>([\s\S]*?)</p>', re.I)
_RE_SKETCH = re.compile(r'<span class="sketch content">([\s\S]*?)</span>', re.I)
_RE_SUBTITLE = re.compile(r'<span class="text-red">([\s\S]*?)</span>', re.I)
_RE_ACTOR = re.compile(r'<span class="text-muted">主演：</span>([\s\S]*?)</p>', re.I)
_RE_DIRECTOR = re.compile(r'<span class="text-muted">导演：</span>\s*<a[^>]*>([^<]*)</a>', re.I)
_RE_PIC = re.compile(r'data-original="(https?://[^"]+\.(?:jpg|png|webp))"', re.I)

# 线路面板: 每个 myui-panel 里 h3.title + sort-list 剧集
_RE_PANEL = re.compile(r'<div class="myui-panel myui-panel-bg clearfix"[^>]*>([\s\S]*?)(?=<div class="myui-panel myui-panel-bg|<div class="container"|</body>)', re.I)
_RE_PANEL_TITLE = re.compile(r'<h3 class="title">\s*([\s\S]*?)\s*</h3>', re.I)
_RE_EP = re.compile(r'<a class="btn btn-default" href="([^"]+)"[^>]*>([\s\S]*?)</a>', re.I)

_RE_PLAYER_DATA = re.compile(r'var\s+player_data\s*=\s*(\{.*?\})\s*</script>', re.S | re.I)
_RE_PLAYURL = re.compile(r'var\s+playUrl\s*=\s*"([^"]+)"', re.S)

# jx.hktvyb.top 线路 parse 映射 (来自 playerconfig.js player_list)
_PARSE_MAP = {
    "mp4":     "https://jx.hktvyb.top/xuns/indexm.php?url=",
    "link2":   "https://jx.hktvyb.top/link2.php?url=",
    "xun4k":   "https://jx.hktvyb.top/xuns/indexm.php?url=",
    "co":      "https://jx.hktvyb.top/index3.php?url=",
    "mytvb":   "https://jx.hktvyb.top/xuns/indexm.php?url=",
    "qsvip":   "https://jx.hktvyb.top/index3.php?url=",
    "tv189":   "https://jx.hktvyb.top/index3.php?url=",
    "vwnet":   "https://jx.hktvyb.top/index3.php?url=",
    "yunjie":  "https://jx.hktvyb.top/index3.php?url=",
    "13yun":   "http://jx.hktvyb.top/index.php?url=",
    "189d":    "http://jx.hktvyb.top/index.php?url=",
    "hkm3u8":  "http://jx.hktvyb.top/index.php?url=",
    "mytv":    "http://jx.hktvyb.top/hktvua.php?url=",
    "dbm3u8":  "https://jx.hktvyb.top/xuns/indexzy.php?url=",
    "bfzym3u8":"https://jx.hktvyb.top/xuns/indexzy.php?url=",
    "1080zyk": "https://jx.hktvyb.top/xuns/indexzy.php?url=",
    "ffm3u8":  "https://jx.hktvyb.top/xuns/indexzy.php?url=",
    "lzm3u8":  "https://jx.hktvyb.top/xuns/indexzy.php?url=",
    "CO4K":    "http://jx.hktvyb.top/index3.php?url=",
    "zijianm3u8": "http://jx.hktvyb.top/index2.php?url=",
    "NBY":     "https://jx.hktvyb.top/nyb.php?url=",
}
_SITE_PARSE = {  # 爱奇艺/优酷等直连解析
    "iqiyi":"https://jx.973973.xyz/?url=", "mgtv":"https://jx.973973.xyz/?url=",
    "qiyi":"https://jx.973973.xyz/?url=", "qq":"https://jx.973973.xyz/?url=",
    "sohu":"https://jx.973973.xyz/?url=", "youku":"https://jx.973973.xyz/?url=",
}
LINE_LABEL = {
    "mp4":"极速主力","co":"国内新线路","qsvip":"国内高速","hkm3u8":"国内主力",
    "mytvb":"TVB专线","bfzym3u8":"海外线路①","1080zyk":"海外线路②",
    "ffm3u8":"海外线路③","lzm3u8":"海外线路④","dbm3u8":"国内线路",
    "tv189":"国内电信","13yun":"移动专线","189d":"电信专线","yunjie":"国内主力新",
    "vwnet":"国内高速新","mytv":"极速专线","xun4k":"4K播放器","CO4K":"国内4K",
    "zijianm3u8":"4K线路","NBY":"国内线路",
}


class Spider(Spider):

    def getName(self):
        return "TVB云播"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        site = self.extend.get("site") or HOST
        self.site_url = site.rstrip("/")
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": self.site_url + "/",
        }
        self._play_cache = {}
        self._shield_ok = False
        self.log("init: site=%s" % self.site_url)

    # -------- 破滑动验证盾 --------
    def _break_shield(self):
        """访问首页 -> 遇盾则解析动态JS -> md5(charCode+1) -> 验证接口放行"""
        try:
            r = self.fetch(self.site_url + "/", headers=self.headers, timeout=20)
            txt = r.text if hasattr(r, "text") else ""
            if r.status_code == 200 and len(txt) > 5000:
                self._shield_ok = True
                return txt
            m = _RE_SHIELD_JS.search(txt or "")
            if not m:
                return txt
            jsurl = m.group(1)
            if jsurl.startswith("//"):
                jsurl = "https:" + jsurl
            elif jsurl.startswith("/"):
                jsurl = self.site_url + jsurl
            rj = self.fetch(jsurl, headers=dict(self.headers, Referer=self.site_url + "/"), timeout=20)
            js = rj.text if hasattr(rj, "text") else ""
            kv = _RE_KV.search(js)
            ty = _RE_TYPE.search(js)
            pa = _RE_VERIFY_PATH.search(js)
            if not (kv and ty and pa):
                return txt
            # stringtoHex: 每个字符 charCode+1 拼接, 再 md5
            joined = "".join(str(ord(ch) + 1) for ch in kv.group(2))
            value = hashlib.md5(joined.encode("utf-8")).hexdigest()
            verify = (pa.group(1) + "?type=" + ty.group(1) +
                      "&key=" + kv.group(1) + "&value=" + value)
            if verify.startswith("/"):
                verify = self.site_url + verify
            self.fetch(verify, headers=dict(self.headers, Referer=self.site_url + "/"), timeout=20)
            r2 = self.fetch(self.site_url + "/", headers=self.headers, timeout=20)
            self._shield_ok = True
            self.log("滑动验证已通过")
            return r2.text if hasattr(r2, "text") else ""
        except Exception as e:
            self.log("破盾失败: %s" % e)
            return ""

    def _fetch(self, url, timeout=20, headers=None):
        """带破盾的抓取: 首次先过盾, 若返回盾页则重新破盾重试"""
        h = dict(self.headers)
        if headers:
            h.update(headers)
        if not self._shield_ok:
            self._break_shield()
        try:
            r = self.fetch(url, headers=h, timeout=timeout)
            text = r.text if hasattr(r, "text") else ""
            if "滑动验证" in text and len(text) < 2000:
                self._shield_ok = False
                self._break_shield()
                r = self.fetch(url, headers=h, timeout=timeout)
                text = r.text if hasattr(r, "text") else ""
            return text
        except Exception as e:
            self.log("fetch FAIL %s -> %s" % (url, e))
            return ""

    def _fix_url(self, url):
        if not url:
            return ""
        url = url.strip().replace("\\/", "/")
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
        s = re.sub(r"<[^>]+>", " ", s)
        s = (s.replace("&nbsp;", " ").replace("\xa0", " ")
              .replace("&amp;", "&").replace("&quot;", '"')
              .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
        s = re.sub(r"[ \t\r\f\v]+", " ", s)
        s = re.sub(r"\n{2,}", "\n", s)
        return s.strip()

    # -------- 卡片提取 --------
    def _extract_videos(self, html):
        videos = []
        seen = set()
        # 只取真正的列表 ul (myui-vodlist), 排除轮播
        for ul in _RE_VODLIST.finditer(html or ""):
            block = ul.group(1)
            for ma in _RE_THUMB_A.finditer(block):
                attrs = ma.group(1)
                hm = _RE_ATTR_HREF.search(attrs)
                tm = _RE_ATTR_TITLE.search(attrs)
                pm = _RE_ATTR_ORIG.search(attrs)
                if not hm:
                    continue
                href = hm.group(1).replace("&amp;", "&")
                pic = pm.group(1) if pm else ""
                title = self._clean(tm.group(1)) if tm else ""
                # remark: 卡片里的 tag (更新至XX)
                seg = block[ma.end():ma.end() + 400]
                rm = re.search(r'<span[^>]*class="tag"[^>]*>([^<]*)</span>', seg, re.I)
                remark = self._clean(rm.group(1)) if rm else ""
                if "/vod/detail/" not in href or href in seen:
                    continue
                seen.add(href)
                videos.append({
                    "vod_id": href,
                    "vod_name": title[:100] or href.split("/")[-1],
                    "vod_pic": self._fix_url(pic) or DEFAULT_PIC,
                    "vod_remarks": remark,
                })
        return videos

    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        html = self._fetch(self.site_url + "/")
        return {"list": self._extract_videos(html)}

    # -------- 数量: 尾页算法, 实时抓站 --------
    def _tail_info(self, tid, extend=None):
        """返回 (尾页码, 列表URL模板). 每次抓站, 网站更新即同步"""
        url = "%s/vod/type/id/%s.html" % (self.site_url, tid)
        html = self._fetch(url)
        tails = [int(x) for x in re.findall(r'/vod/type/id/%s/page/(\d+)\.html' % tid, html)]
        last = max(tails) if tails else 1
        return last, url

    def _build_show_url(self, tid, page, extend):
        """按 MacCMS pathinfo 拼筛选路由 (参数后置避盾)"""
        base = self.site_url
        parts = ["/vod/show"]
        ext = {}
        for k in ("class", "area"):
            if extend.get(k):
                ext[k] = extend[k]
        year = extend.get("year") or ""
        by = extend.get("by") or ""
        # 顺序: class/xx area/xx -> id/tid -> year/xx by/xx 或 /page/N
        for k in ("class", "area"):
            if k in ext:
                parts.append("/%s/%s" % (k, urllib.parse.quote(ext[k])))
        parts.append("/id/%s" % tid)
        if year:
            parts.append("/year/%s" % year)
        if by:
            parts.insert(1, "/by/%s" % by)  # by 前置: /vod/show/by/xxx/id/tid.html
        if page and page > 1:
            parts.append("/page/%d" % page)
        return base + "".join(parts) + ".html"

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if pg else 1
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        extend = extend or {}
        for k in list(extend.keys()):
            if extend[k] in ("", None, "全部"):
                del extend[k]

        url = self._build_show_url(tid, page, extend)
        self.log("category: %s" % url)
        html = self._fetch(url)
        videos = self._extract_videos(html)

        # 实时尾页: 从当前页 HTML 找尾页; 找不到再抓无筛选分类页
        tails = [int(x) for x in re.findall(r'/vod/(?:type|show)/[^\s"<>]*?/page/(\d+)\.html', html)]
        if not tails:
            for t in re.findall(r'/page/(\d+)\.html', html):
                tails.append(int(t))
        is_filtered = any(extend.get(k) for k in ("class", "area", "year", "by"))
        if tails:
            pagecount = max(tails)
        elif not is_filtered:
            pagecount, _ = self._tail_info(tid)
        else:
            # 筛选页尾页路由不同: 若有列表则至少1页, total 用条数兜底
            pagecount = page
        if page > pagecount:
            pagecount = page

        # 实时总数: (尾页-1)*48 + 尾页实际条数; 仅在第1页且无筛选时精算
        total = pagecount * 48
        if is_filtered:
            total = pagecount * len(videos) if videos else 0
        if page == 1 and not any(extend.get(k) for k in ("class", "area", "year", "by")):
            try:
                tail_url = "%s/vod/type/id/%s/page/%d.html" % (self.site_url, tid, pagecount)
                tail_html = self._fetch(tail_url)
                cnt = 0
                for ul in _RE_VODLIST.finditer(tail_html or ""):
                    c = len(list(_RE_THUMB_A.finditer(ul.group(1))))
                    cnt = max(cnt, c)
                if cnt > 0:
                    total = (pagecount - 1) * 48 + cnt
            except Exception:
                pass

        self.log("  tid=%s page=%d videos=%d pagecount=%d total=%d" %
                 (tid, page, len(videos), pagecount, total))
        return {
            "list": videos, "page": page, "pagecount": pagecount,
            "limit": 48, "total": total,
        }

    def searchContent(self, key, quick, pg="1"):
        page = int(pg) if pg else 1
        kw = urllib.parse.quote(key)
        url = "%s/vod/search/name/%s/page/%d.html" % (self.site_url, kw, page)
        html = self._fetch(url)
        return {"list": self._extract_videos(html), "page": page,
                "pagecount": 1, "limit": 48, "total": 0}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # -------- 详情 --------
    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0])
        url = vod_id if vod_id.startswith("http") else self._fix_url(vod_id)
        html = self._fetch(url)
        if not html:
            return {"list": []}

        m = _RE_H1.search(html)
        name = self._clean(m.group(1)) if m else (vod_id.split("/")[-1].split(".")[0])
        name = re.sub(r"\(\d{4}\)\s*$", "", name).strip()

        pic = DEFAULT_PIC
        pm = _RE_PIC.search(html)
        if pm:
            pic = pm.group(1)

        # 副标题: "更新至..." (text-red)
        subtitle = ""
        sm = _RE_SUBTITLE.search(html)
        if sm:
            subtitle = self._clean(sm.group(1))

        # 完整简介: 隐藏 span.data > 兜底 span.sketch
        content = ""
        dm = _RE_FULL_DESC.search(html)
        if dm:
            content = self._clean(dm.group(1))
        if not content:
            km = _RE_SKETCH.search(html)
            if km:
                content = self._clean(km.group(1))
        content = (INTRO_PREFIX + "\n" + content) if content else INTRO_PREFIX

        actor = ""
        am = _RE_ACTOR.search(html)
        if am:
            actor = re.sub(r"\s*,\s*", ", ", self._clean(am.group(1)))
        director = ""
        dm2 = _RE_DIRECTOR.search(html)
        if dm2:
            director = self._clean(dm2.group(1))

        # 线路: 按 DOM 顺序 h3.title <-> 剧集块配对
        play_from, play_url = [], []
        for panel in _RE_PANEL.finditer(html):
            block = panel.group(1)
            tm = _RE_PANEL_TITLE.search(block)
            if not tm:
                continue
            title = self._clean(tm.group(1))
            if title in ("剧情简介", "猜你喜欢", "国产剧热播", "热门资讯", "相关推荐"):
                continue
            eps = []
            for em in _RE_EP.finditer(block):
                href = em.group(1).replace("&amp;", "&")
                ep_name = self._clean(em.group(2)) or ("第%d集" % (len(eps) + 1))
                if "/vod/play/" in href:
                    eps.append((ep_name, href))
            if not eps:
                continue
            play_from.append(title)
            play_url.append("#".join("%s$%s" % (n, h) for n, h in eps))

        if not play_from:
            return {"list": []}

        remarks = subtitle or ("%d条线路" % len(play_from))
        return {"list": [{
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": remarks,
            "vod_content": content,
            "vod_actor": actor,
            "vod_director": director,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }]}

    # -------- 播放 --------
    def playerContent(self, flag, id, vipFlags):
        pid = str(id)
        if isinstance(id, str):
            pid = id.split("#")[0].split("$")[-1].strip()
        play_page = pid if pid.startswith("http") else self._fix_url(pid)
        self.log("player: %s" % play_page)
        now = int(time.time())
        if play_page in self._play_cache:
            ts, res = self._play_cache[play_page]
            if now - ts < 600:
                return res

        html = self._fetch(play_page)
        pm = _RE_PLAYER_DATA.search(html or "")
        api_url = ""
        from_key = ""
        if pm:
            try:
                aa = json.loads(pm.group(1).replace("\\/", "/"))
                api_url = aa.get("url", "")
                from_key = aa.get("from", "")
            except Exception:
                m2 = re.search(r'"url"\s*:\s*"([^"]+)"', pm.group(1))
                if m2:
                    api_url = m2.group(1)
                m3 = re.search(r'"from"\s*:\s*"([^"]+)"', pm.group(1))
                if m3:
                    from_key = m3.group(1)
        api_url = (api_url or "").replace("\\/", "/").replace("\\u0026", "&")

        # 情况A: url 已是 http 直链 (mp4 / 直接 m3u8)
        if api_url.startswith("http"):
            real = api_url
            return self._play_res(play_page, real, self.site_url + "/", now)

        # 情况B: from + url -> jx 解析接口 -> 解析页 var playUrl
        parse_tpl = _PARSE_MAP.get(from_key) or _SITE_PARSE.get(from_key)
        if parse_tpl and api_url:
            jx_url = parse_tpl + urllib.parse.quote(api_url, safe="")
            self.log("  jx: %s" % jx_url[:150])
            jhtml = self._fetch(jx_url, timeout=20)
            vm = _RE_PLAYURL.search(jhtml or "")
            if vm:
                real = vm.group(1).replace("\\u0026", "&").replace("\\/", "/")
                # 只接受解析出的真实 http 地址; 若是 qsvip- 等加密令牌(浏览器JS专解),
                # 交给壳子嗅探, 不返回非法 url
                if real.startswith("http"):
                    return self._play_res(play_page, real, "https://jx.hktvyb.top/", now)
                self.log("  加密令牌(需浏览器JS解码), 交壳子嗅探: %s" % real[:40])
        # 兜底: 交给壳子嗅探
        res = {"parse": 1, "playUrl": "", "url": play_page,
               "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        self._play_cache[play_page] = (now, res)
        return res

    def _play_res(self, play_page, real, referer, now):
        res = {"parse": 0, "playUrl": "", "url": real,
               "header": {"User-Agent": UA, "Referer": referer}}
        self._play_cache[play_page] = (now, res)
        self.log("  => %s" % real[:160])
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
