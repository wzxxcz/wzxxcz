# coding=utf-8
"""
小小影视 biaorui168.com | TVBox Python 爬虫 
站点: MacCMS stui 系, 但路由为自定义 /xxyc/{拼音}/ 分类, /xxyd/{id}/ 详情, /play/{id}-{sid}-{n}/ 播放
关键:
  - 单页全量列表(无分页/无筛选面板), 分类即子类型导航
  - 伦理片ID集合 + 精准成人词 双重过滤, 无条件剔除伦理片/成人片
  - 线路 tab 按 switchPlayLine(n) 顺序, 剧集首线路直接在HTML, 其余走 /play-eps/{vod}-{sid}/ JSON接口
  - 播放页 var videoSrc 明文 m3u8 (转义 \\/)
  - 简介加指定前缀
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
                print("[biaorui]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://www.biaorui168.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/static/zmb/img/load.jpg"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 一级分类 (伦理片不列入)
CLASSES = [
    {"type_id": "dianying",  "type_name": "电影"},
    {"type_id": "dianshiju", "type_name": "电视剧"},
    {"type_id": "dongman",   "type_name": "动漫"},
    {"type_id": "zongyi",    "type_name": "综艺"},
    {"type_id": "jilupian",  "type_name": "纪录片"},
]

# 子分类导航 (逐字取自网站; 伦理片 lunlipian 已剔除)
_SUBTYPE_MAP = {
    "dianying": [("动作片", "dongzuopian"), ("喜剧片", "xijupian"),
                 ("爱情片", "aiqingpian"), ("科幻片", "kehuanpian"),
                 ("恐怖片", "kongbupian"), ("剧情片", "juqingpian"),
                 ("战争片", "zhanzhengpian"), ("犯罪片", "fanzuipian"),
                 ("古装片", "guzhuangpian")],
    "dianshiju": [("国产剧", "guochanju"), ("韩剧", "hanguoju"),
                  ("欧美剧", "oumeiju"), ("日剧", "ribenju"),
                  ("港剧", "xianggangju"), ("泰剧", "taiguoju"),
                  ("台剧", "taiwanju"), ("短剧", "duanju")],
    "dongman": [], "zongyi": [], "jilupian": [],
}

# 无地区/年份/语言筛选面板(站点本身没有), 仅子分类导航
FILTERS = {}
for _c in CLASSES:
    _tid = _c["type_id"]
    _rows = []
    if _SUBTYPE_MAP.get(_tid):
        _rows.append({"key": "subtype", "name": "类型",
                      "value": [{"n": "全部", "v": ""}] +
                               [{"n": n, "v": v} for n, v in _SUBTYPE_MAP[_tid]]})
    FILTERS[_tid] = _rows

# ===== 伦理片 ID 集合 (网站 /xxyc/lunlipian/ 分类全部影片, 无条件剔除) =====
LUNLI_IDS = set("""77565232 89897412 67634540 95169577 35463940 64839680 73896881 34032810
19313105 49099748 98452227 43443585 4077959 21797870 53916947 852427 47932412 82863507
42119977 37497307 30199235 98104994 74288339 83755486 82565559 24444875 76651408 69147244
58451702 62863058 56264139 2680448 78897581 17360939 98934633 79021353 5613627 5018850
10173584 27970431 22965417 5120242 17270040 47083377 98881618 42551606 74124445 11423078
95821099 88182346 5032116 25185269 71294685 18963261 96603318""".split())

# 精准成人关键词 (均为2字以上明确成人词, 不用单字避免误杀)
_ADULT_WORDS = [
    "色情", "肉欲", "性爱", "性侵", "性感", "性启", "性迷宫", "做爱", "乱伦",
    "强奸", "艳妃", "艳谭", "情欲", "偷香", "窃欲", "交合", "色欲",
    "诱惑", "私密", "下流", "公公", "儿媳", "岳母", "女婿", "小姨子",
    "姐夫", "人妻", "熟女", "少妇", "美妇", "大胸", "内衣", "裸照",
    "嫖娼", "春药", "成人", "伦理", "番号", "偷拍", "偷窥", "快感",
    "放纵", "手指搅乱", "不穿", "征服的绝伦", "丈夫不在", "迫我",
]
# 精确短语(命中即成人)
_ADULT_PHRASES = [
    "欲望办公室", "色情会所", "肉欲横流", "美国禁忌", "媳妇的诱惑",
    "邻家姐姐", "交替伴侣", "俏丽亚洲风情", "华丽的外出", "无法抗拒的诱惑",
    "偷香窃欲", "女教师日记", "隔壁情事", "三人同行", "大胸女前辈",
    "授课到天亮", "伦理教养", "唐朝艳妃", "湿濡的情欲", "夫妻性爱",
    "打烊后只剩两个人", "岳母的诱惑", "白衣天使的故事", "转瞬之痒",
    "艾曼纽在太空", "聊斋艳谭", "与僧侣交合", "欲望的游戏", "丈夫不在公公",
    "被不穿内衣的儿媳", "性启蒙", "花花公子:性感泼妇", "一天天",
]

def is_adult(vid, title):
    """伦理片ID集合 + 精准成人词 双重过滤"""
    if str(vid) in LUNLI_IDS:
        return True
    t = title or ""
    for p in _ADULT_PHRASES:
        if p in t:
            return True
    for w in _ADULT_WORDS:
        if w in t:
            return True
    return False


# ===================== 正则 =====================
## 列表卡片: <a ... href="/xxyd/{id}/" ...> 站内 href 不一定在首位, 放宽匹配再从属性取
_RE_CARD = re.compile(r'<a[^>]*href="/xxyd/(\d+)/"([^>]*)>', re.I)
_RE_TITLE = re.compile(r'title="([^"]*)"', re.I)
_RE_PICATTR = re.compile(r'(?:data-original|src)="([^"]*)"', re.I)
# 详情信息区
_RE_H1 = re.compile(r'<h1 class="title">([^<]+)</h1>', re.I)
_RE_PIC = re.compile(r'data-original="(/xxyd/\d+\.jpg)"', re.I)
_RE_DATA_ROW = re.compile(r'<p class="data[^"]*">([\s\S]*?)</p>', re.I)
_RE_DESC_FULL = re.compile(r'id="desc"[\s\S]*?<p class="col-pd">([\s\S]*?)</p>', re.I)
_RE_DESC_SHORT = re.compile(r'<p class="desc[^"]*">([\s\S]*?)</p>', re.I)
# 线路 tab: switchPlayLine(n) ... 线路名
_RE_LINE_TAB = re.compile(r'switchPlayLine\(\s*(\d+)\s*\)[^>]*>([^<]+)</a>', re.I)
# 线路面板: id="playlineN" data-sid="X" ... (首线路剧集在HTML)
_RE_PANE = re.compile(
    r'id="playline(\d+)"[^>]*data-sid="(\d+)"[^>]*data-total="(\d+)"[^>]*data-loaded="(\d+)"', re.I)
_RE_PANE_UL = re.compile(r'id="playline\d+"[^>]*>([\s\S]*?)</div>', re.I)
_RE_EP = re.compile(r'<li><a href="([^"]+)">([^<]+)</a></li>', re.I)
# 播放页明文 m3u8: var videoSrc = "https:\/\/...\/index.m3u8"
_RE_VIDEOSRC = re.compile(r'var\s+videoSrc\s*=\s*"([^"]+)"', re.I)


class Spider(Spider):

    def getName(self):
        return "小小影视"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        self._scheme = "https" if self.site_url.startswith("https") else "http"
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": self.site_url + "/",
        }
        self.default_pic = DEFAULT_PIC
        self._play_cache = {}
        self.log("init: site=%s" % self.site_url)

    def _switch_scheme(self, url):
        if url.startswith("https://"):
            return "http://" + url[8:]
        if url.startswith("http://"):
            return "https://" + url[7:]
        return url

    def _fetch(self, url, timeout=15, headers=None, retry=3):
        h = dict(self.headers)
        if headers:
            h.update(headers)
        primary = url if url.startswith(self._scheme + "://") else self._switch_scheme(url)
        alt = self._switch_scheme(primary)
        last = ""
        for u in (primary, alt):
            for i in range(retry):
                try:
                    rsp = self.fetch(u, headers=h, timeout=timeout)
                    if hasattr(rsp, "text"):
                        txt = rsp.text or ""
                    elif hasattr(rsp, "content"):
                        txt = rsp.content.decode("utf-8", "ignore")
                    else:
                        txt = str(rsp)
                    if txt:
                        self._scheme = "https" if u.startswith("https://") else "http"
                        return txt
                    last = "empty"
                except Exception as e:
                    last = str(e)
                if i < retry - 1:
                    time.sleep(0.2)
            self.log("fetch 切换 %s -> %s" % (u.split("/")[0], str(last)[:80]))
        self.log("fetch FAIL %s" % url)
        return ""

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
        s = re.sub(r"\n{2,}", "\n", s)
        return s.strip()

    def _extract_videos(self, html):
        videos = []
        seen = set()
        if not html:
            return videos
        for vid, attrs in _RE_CARD.findall(html):
            if vid in seen:
                continue
            mt = _RE_TITLE.search(attrs)
            title = mt.group(1) if mt else ""
            mp = _RE_PICATTR.search(attrs)
            pic = mp.group(1) if mp else ""
            # 无条件剔除伦理片/成人片
            if is_adult(vid, title):
                continue
            seen.add(vid)
            videos.append({
                "vod_id": "/xxyd/%s/" % vid,
                "vod_name": self._clean(title)[:100] or vid,
                "vod_pic": self._fix_url(pic) or ("%s/xxyd/%s.jpg" % (self.site_url, vid)),
                "vod_remarks": "",
            })
        self.log("  提取(已过滤成人) %d 条" % len(videos))
        return videos

    # ---------- 首页 ----------
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        html = self._fetch(self.site_url + "/")
        return {"list": self._extract_videos(html)}

    # ---------- 分类/子分类(单页全量, 无分页) ----------
    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if str(pg).isdigit() else 1
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        extend = {k: v for k, v in (extend or {}).items()
                  if v and v not in ("全部", "全部剧集")}
        slug = extend.get("subtype") or tid  # 子分类替换路径
        url = "%s/xxyc/%s/" % (self.site_url, slug)
        html = self._fetch(url)
        videos = self._extract_videos(html)
        total = len(videos)
        self.log("category: %s -> %d 条" % (slug, total))
        return {
            "list": videos, "page": 1, "pagecount": 1,
            "limit": total or 1, "total": total,
        }

    # ---------- 搜索 ----------
    def searchContent(self, key, quick, pg="1"):
        kw = urllib.parse.quote(str(key))
        url = "%s/opo/?wd=%s" % (self.site_url, kw)
        # 站点搜索是 POST, 先尝试 GET ?wd=, 失败用 POST
        html = self._fetch(url)
        if not html or "xxyd/" not in html:
            try:
                h = dict(self.headers)
                rsp = self.fetch("%s/opo/" % self.site_url, headers=h,
                                 timeout=15, data=("wd=" + str(key)).encode("utf-8"))
                html = rsp.text if hasattr(rsp, "text") else str(rsp)
            except Exception:
                pass
        videos = self._extract_videos(html)
        return {"list": videos, "page": 1, "pagecount": 1, "limit": len(videos) or 1,
                "total": len(videos)}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ---------- 详情 ----------
    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vid = str(ids[0])
        m = re.search(r'/xxyd/(\d+)', vid)
        vid_num = m.group(1) if m else vid
        # 成人片详情直接拒绝
        if is_adult(vid_num, ""):
            return {"list": []}
        url = vid if vid.startswith("http") else self._fix_url(vid)
        html = self._fetch(url)
        if not html:
            return {"list": []}

        # 片名
        mn = _RE_H1.search(html)
        name = self._clean(mn.group(1)) if mn else ""
        # 封面
        pic = self.default_pic
        mp = _RE_PIC.search(html)
        if mp:
            pic = self._fix_url(mp.group(1))

        # 信息区: 类型/地区/年份, 主演, 导演, 更新
        type_line = ""
        director = ""
        actor = ""
        update = ""
        for row in _RE_DATA_ROW.findall(html):
            if "简介" in row or "desc" in row:
                continue
            spans = re.findall(r'<span[^>]*>([^<]+)</span>', row)
            labels = [self._clean(s).rstrip("：:") for s in spans]
            # 取该行去掉 span 标签后的值
            val = self._clean(re.sub(r'<span[^>]*>[^<]*</span>', '', row))
            val = re.sub(r'\s+', ' ', val).strip()  # 压成一行
            val = re.sub(r'^[\s\|/,]+', '', val).strip()
            if not labels:
                continue
            key = labels[0]
            if key == "类型":
                type_line = val
            elif key == "导演":
                director = val
            elif key == "主演":
                actor = val
            elif key == "更新":
                update = val

        # 副标题
        parts = [x for x in [type_line] if x]
        if update:
            parts.append("更新:" + update)
        remarks = " | ".join(parts)

        # 简介: 优先完整版 #desc, 否则截断版 desc
        content = ""
        md = _RE_DESC_FULL.search(html)
        if md:
            content = self._clean(md.group(1))
        if not content:
            md = _RE_DESC_SHORT.search(html)
            if md:
                content = self._clean(md.group(1))
        # 清理站点推广尾巴
        content = re.sub(r'如果您喜欢.*$', '', content).strip()
        content = re.sub(r'别忘了推荐给你的好友.*$', '', content).strip()
        content = INTRO_PREFIX + ("\n" + content if content else "")

        # ===== 线路 + 剧集 =====
        tab_order = _RE_LINE_TAB.findall(html)  # [(n, 线路名), ...]
        panes = {}
        for pnum, sid, total, loaded in _RE_PANE.findall(html):
            panes[int(pnum)] = {"sid": sid, "total": total, "loaded": loaded}
        # 首屏已加载线路面板的剧集
        eps_by_pane = {}
        ul_blocks = re.findall(r'id="playline(\d+)"[^>]*>([\s\S]*?)</div>', html)
        for pnum, block in ul_blocks:
            eps = [(self._clean(t), self._fix_url(href)) for href, t in _RE_EP.findall(block)]
            if eps:
                eps_by_pane[int(pnum)] = eps

        play_from, play_url = [], []
        for n_str, lname in tab_order:
            n = int(n_str)
            info = panes.get(n, {})
            sid = info.get("sid", "")
            eps = eps_by_pane.get(n)
            if not eps and sid:
                # 调线路接口取剧集
                eps = self._fetch_eps(vid_num, sid)
            if not eps:
                continue
            play_from.append(lname or ("线路%d" % (n + 1)))
            play_url.append("#".join("%s$%s" % (nm, href) for nm, href in eps))

        # 兜底: tab 未覆盖但 HTML 里有剧集
        for n, eps in eps_by_pane.items():
            if n < len(tab_order):
                continue
            play_from.append("线路%d" % (n + 1))
            play_url.append("#".join("%s$%s" % (nm, href) for nm, href in eps))

        return {"list": [{
            "vod_id": vid, "vod_name": name or vid_num, "vod_pic": pic,
            "vod_content": content, "vod_actor": actor, "vod_director": director,
            "vod_remarks": remarks,
            "vod_play_from": "$$$".join(play_from) if play_from else "线路",
            "vod_play_url": "$$$".join(play_url) if play_url else "",
        }]}

    def _fetch_eps(self, vid, sid):
        """从 /play-eps/{vod}-{sid}/ 取剧集 JSON: [{u,t},...]"""
        url = "%s/play-eps/%s-%s/" % (self.site_url, vid, sid)
        txt = self._fetch(url, timeout=12)
        if not txt:
            return []
        try:
            data = json.loads(txt)
            eps = []
            for it in data:
                u = it.get("u", "")
                t = it.get("t", "")
                if u:
                    eps.append((self._clean(t), self._fix_url(u)))
            return eps
        except Exception:
            return []

    # ---------- 播放 ----------
    def playerContent(self, flag, id, vipFlags):
        play_page = id if id.startswith("http") else self._fix_url(id)
        now = int(time.time())
        if play_page in self._play_cache:
            ts, res = self._play_cache[play_page]
            if now - ts < 600:
                return res
        html = self._fetch(play_page)
        url = ""
        mv = _RE_VIDEOSRC.search(html or "")
        if mv:
            url = self._fix_url(mv.group(1))
        if url and (".m3u8" in url.lower() or ".mp4" in url.lower()):
            res = {"parse": 0, "playUrl": "", "url": url,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        else:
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
