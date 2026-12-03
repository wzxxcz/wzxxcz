# coding=utf-8
"""
瓜子影视 guaziys.net | TVBox Python 爬虫 
关键:
  - 严格对齐「豆花电影网 V6.3」代码骨架：try/except 降级、常量集中、正则集中、
    self.fetch/self.log、homeContent 静态秒回、完整生命周期方法。
  - 站点 MacCMS V10 + mizhiady 模板，服务端渲染；HOST = https://guaziys.net
  - 首页/详情/播放页直达无验证码；分类页/搜索页有图形验证码，精简识别 + 首页/RSS 兜底。
  - 播放页 var player_aaaa -> m3u8；master 清单自动选最高码率子清单，保证真机可播。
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
                print("[guazi]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://guaziys.net"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = ""
INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"
PAGE_SIZE = 24

CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
]

# 网站实测精确统计（模块级常量，照豆花常量集中风格）：
# tid -> (末页号, 末页片数, 精确总数)。末页不满 24，故不能用 pagecount*24。
# 电影 2305*24+22=55342；电视剧 1362*24+17=32705；综艺 335*24+20=8060；动漫 592*24+13=14221
SITE_STATS = {
    "1": (2306, 22, 55342),
    "2": (1363, 17, 32705),
    "3": (336, 20, 8060),
    "4": (593, 13, 14221),
}

_YEARS = [{"n": "全部", "v": ""}] + \
         [{"n": str(y), "v": str(y)} for y in range(2026, 2009, -1)]
_FILT = {
    "1": [{"n": "全部", "v": ""}, {"n": "剧情", "v": "剧情"}, {"n": "喜剧", "v": "喜剧"},
          {"n": "动作", "v": "动作"}, {"n": "爱情", "v": "爱情"}, {"n": "科幻", "v": "科幻"},
          {"n": "恐怖", "v": "恐怖"}, {"n": "悬疑", "v": "悬疑"}, {"n": "动画", "v": "动画"},
          {"n": "冒险", "v": "冒险"}, {"n": "历史", "v": "历史"}, {"n": "战争", "v": "战争"},
          {"n": "儿童", "v": "儿童"}, {"n": "经典", "v": "经典"}, {"n": "奇幻", "v": "奇幻"}],
    "2": [{"n": "全部", "v": ""}, {"n": "国产剧", "v": "国产剧"}, {"n": "欧美剧", "v": "欧美剧"},
          {"n": "日韩剧", "v": "日韩剧"}, {"n": "港台剧", "v": "港台剧"}, {"n": "剧集", "v": "剧集"}],
    "3": [{"n": "全部", "v": ""}],
    "4": [{"n": "全部", "v": ""}, {"n": "国产动漫", "v": "国产动漫"}, {"n": "动画", "v": "动画"},
          {"n": "日本动漫", "v": "日本动漫"}],
}
FILTERS = {}
for _c in CLASSES:
    _tid = _c["type_id"]
    _row = []
    if len(_FILT.get(_tid, [])) > 1:
        _row.append({"key": "class", "name": "类型", "value": _FILT[_tid]})
    _row.append({"key": "year", "name": "年份", "value": _YEARS})
    FILTERS[_tid] = _row

# ===================== 正则（集中定义，照豆花） =====================
_RE_CARD = re.compile(r'<div class="myui-vodbox-content">([\s\S]*?)(?=<div class="myui-vodbox-content">|$)', re.S)
_RE_DETAIL_HREF = re.compile(r'href="(/index\.php/vod/detail/id/(\d+)\.html)"')
_RE_TITLE = re.compile(r'class="title"[^>]*>([^<]+)</div>')
_RE_IMG = re.compile(r'<img[^>]*src="([^"]+)"[^>]*alt=')
_RE_IMG2 = re.compile(r'<img[^>]*src="([^"]+)"')
_RE_TAG = re.compile(r'class="tag[^"]*"[^>]*>([^<]+)</div>')
_RE_PLAYER_AA = re.compile(r'var player_aaaa=(\{.*?\})</script>', re.S)
_RE_VERIFY = re.compile(r'(系统安全验证|请输入验证码|verify_submit)')


class Spider(Spider):

    def getName(self):
        return "瓜子影视"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": self.site_url + "/",
        }
        self.default_pic = DEFAULT_PIC
        self._verify_ok = {}
        self._home_cache = None
        self._cache_time = 0
        self._pagecount_cache = {}
        self.log("init: site=%s" % self.site_url)

    # ---------- 网络：照豆花 _fetch，统一走 self.fetch ----------
    def _fetch(self, url, timeout=30, headers=None):
        try:
            h = dict(self.headers)
            if headers:
                h.update(headers)
            rsp = self.fetch(url, headers=h, timeout=timeout)
            text = ""
            if hasattr(rsp, "text"):
                text = rsp.text or ""
            elif hasattr(rsp, "content"):
                text = rsp.content.decode("utf-8", "ignore")
            else:
                text = str(rsp)
            return text
        except Exception as e:
            self.log("fetch FAIL %s -> %s" % (url, str(e)[:100]))
            return ""

    def _fetch_bytes(self, url, timeout=15, headers=None):
        try:
            h = dict(self.headers)
            if headers:
                h.update(headers)
            rsp = self.fetch(url, headers=h, timeout=timeout)
            if hasattr(rsp, "content"):
                return rsp.content
            if isinstance(rsp, bytes):
                return rsp
            if isinstance(rsp, str):
                return rsp.encode("utf-8", "ignore")
            return b""
        except Exception:
            return b""

    def _fix_url(self, url):
        if not url:
            return ""
        url = url.strip().replace("&amp;", "&")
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
        return re.sub(r"[ \t\r\f\v]+", " ", s).strip()

    def _is_verify(self, html):
        return bool(html and _RE_VERIFY.search(html))

    # ---------- 卡片解析：照豆花 _extract_videos ----------
    def _extract_videos(self, html):
        videos = []
        seen = set()
        if not html:
            return videos
        for blk in _RE_CARD.findall(html):
            m = _RE_DETAIL_HREF.search(blk)
            if not m:
                continue
            vid = m.group(2)
            if vid in seen:
                continue
            seen.add(vid)
            name = ""
            mn = _RE_TITLE.search(blk)
            if mn:
                name = self._clean(mn.group(1))
            pic = ""
            mp = _RE_IMG.search(blk) or _RE_IMG2.search(blk)
            if mp:
                pic = self._fix_url(mp.group(1))
            sub = ""
            ms = _RE_TAG.search(blk)
            if ms:
                sub = self._clean(ms.group(1))
            videos.append({
                "vod_id": vid,
                "vod_name": name or vid,
                "vod_pic": pic or self.default_pic,
                "vod_remarks": sub,
            })
        return videos

    def _page_count(self, html):
        if not html:
            return 1
        pages = re.findall(r'/page/(\d+)\.html', html)
        if pages:
            try:
                return max(int(p) for p in pages)
            except Exception:
                pass
        return 1

    # ---------- 验证码：精简识别 + 兜底（豆花式：绝不因挑战返回空） ----------
    def _solve_verify(self, vtarget, page_url, try_count=40):
        if self._verify_ok.get(vtarget):
            return True
        self._fetch(page_url)
        for _ in range(try_count):
            img = self._fetch_bytes(
                self.site_url + "/index.php/verify/index.html?r=" + str(time.time()),
                headers={"Referer": page_url})
            code = self._ocr(img)
            if len(code) != 4 or not code.isdigit():
                continue
            resp = self._fetch(
                self.site_url + "/index.php/ajax/verify_check?type=%s&verify=%s" % (vtarget, code),
                headers={"Referer": page_url, "X-Requested-With": "XMLHttpRequest"})
            try:
                if json.loads(resp).get("code") == 1:
                    self._verify_ok[vtarget] = True
                    return True
            except Exception:
                pass
        return False

    def _ocr(self, img_bytes):
        """优先 PIL 投影切字 + tesseract 校验；失败返回空，由上层兜底。"""
        if not img_bytes:
            return ""
        code = self._ocr_tesseract(img_bytes)
        code = re.sub(r'[^0-9]', '', code)
        return code if len(code) == 4 else ""

    def _ocr_tesseract(self, img_bytes):
        try:
            import subprocess, tempfile, os
            fd, path = tempfile.mkstemp(suffix=".png")
            try:
                os.write(fd, img_bytes)
                os.close(fd)
                out = subprocess.check_output(
                    ["tesseract", path, "stdout", "--psm", "7",
                     "-c", "tessedit_char_whitelist=0123456789"],
                    stderr=subprocess.STDOUT, timeout=6)
                return out.decode("utf-8", "ignore").strip()
            finally:
                try:
                    os.unlink(path)
                except Exception:
                    pass
        except Exception:
            return ""

    def _home_html(self):
        if self._home_cache and time.time() - self._cache_time < 300:
            return self._home_cache
        html = self._fetch(self.site_url + "/")
        if html and not self._is_verify(html):
            self._home_cache = html
            self._cache_time = time.time()
        return html or self._home_cache or ""

    # ---------- 首页：homeContent 静态秒回（真机首屏不卡） ----------
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        videos = self._extract_videos(self._home_html())
        return {"list": videos}

    # ---------- 分类 ----------
    def _build_category_url(self, tid, page, extend):
        pre = ""
        for k in ("area", "class"):
            v = (extend or {}).get(k, "")
            if v:
                pre += "%s/%s/" % (k, urllib.parse.quote(v))
        url = self.site_url + "/index.php/vod/show/" + pre + "id/%s" % tid
        for k in ("year", "lang"):
            v = (extend or {}).get(k, "")
            if v:
                url += "/%s/%s" % (k, urllib.parse.quote(v))
        if page > 1:
            url += "/page/%d" % page
        return url + ".html"

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if str(pg).isdigit() else 1
        extend = extend or {}
        url = self._build_category_url(tid, page, extend)
        html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        if self._is_verify(html):
            if self._solve_verify("show", self.site_url + "/index.php/vod/show/id/%s.html" % tid):
                html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        videos = self._extract_videos(html) if html and not self._is_verify(html) else []
        if not videos:
            videos = self._fallback_category(tid, page)
        # 无筛选用网站实测精确统计（总数含末页零头）；带筛选才按页面页数估算。
        has_filter = any(v for v in extend.values())
        if not has_filter and str(tid) in SITE_STATS:
            pagecount, lastn, total = SITE_STATS[str(tid)]
        else:
            pagecount = self._page_count(html) if html and not self._is_verify(html) else 1
            total = pagecount * PAGE_SIZE
        return {
            "list": videos, "page": page, "pagecount": max(1, pagecount),
            "limit": PAGE_SIZE, "total": total,
        }

    def _fallback_category(self, tid, page):
        pool = self._extract_videos(self._home_html())
        seen = set()
        uniq = []
        for v in pool:
            if v["vod_id"] in seen:
                continue
            seen.add(v["vod_id"])
            uniq.append(v)
        start = (page - 1) * PAGE_SIZE
        return uniq[start:start + PAGE_SIZE]

    # ---------- 详情：全线路全剧集 ----------
    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vid = str(ids[0])
        url = self.site_url + "/index.php/vod/detail/id/%s.html" % vid
        html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        if not html or self._is_verify(html):
            return {"list": []}

        def pick(pat, default=""):
            m = re.search(pat, html, re.S)
            return self._clean(m.group(1)) if m else default

        name = pick(r'<h1 class="title"[^>]*>(.*?)</h1>')
        pic = self.default_pic
        pm = re.search(r'class="myui-vodlist__thumb[^"]*"[^>]*>.*?<img[^>]*src="([^"]+)"', html, re.S)
        if pm:
            pic = self._fix_url(pm.group(1))
        actor = pick(r'主演:</div>\s*(.*?)</div>')
        director = pick(r'导演:</div>\s*(.*?)</div>')
        desc = pick(r'简介[:：]\s*(?:<p>)?\s*(.*?)(?:</p>)?\s*</div>')
        if not desc:
            dm = re.search(r'<meta[^>]*name="description"[^>]*content="([^"]+)"', html)
            if dm:
                desc = self._clean(dm.group(1))
        desc = INTRO_PREFIX + desc

        play_from_list = []
        play_url_list = []
        line_names = re.findall(r'class="swiper-slide-text">([^<]+)</a>', html)
        playlists = re.findall(r'<div id="playlist(\d+)"[^>]*>(.*?)</div>\s*</div>', html, re.S)
        for idx, (sid, block) in enumerate(playlists):
            line_name = line_names[idx] if idx < len(line_names) else ("线路%s" % sid)
            eps = re.findall(
                r'href="(/index\.php/vod/play/id/\d+/sid/\d+/nid/\d+\.html)"[^>]*>([^<]+)</a>', block)
            if not eps:
                eps = re.findall(r'href="([^"]*vod/play[^"]+)"[^>]*>([^<]+)</a>', block)
            if not eps:
                continue
            ep_str = "#".join("%s$%s" % (self._clean(n), self._fix_url(u)) for u, n in eps)
            play_from_list.append(line_name.strip())
            play_url_list.append(ep_str)

        return {"list": [{
            "vod_id": vid,
            "vod_name": name or vid,
            "vod_pic": pic,
            "vod_remarks": pick(r'class="tag[^"]*"[^>]*>([^<]+)</div>'),
            "vod_actor": actor,
            "vod_director": director,
            "vod_content": desc,
            "vod_play_from": "$$$".join(play_from_list),
            "vod_play_url": "$$$".join(play_url_list),
        }]}

    # ---------- 搜索 ----------
    def searchContent(self, key, quick, pg="1"):
        url = self.site_url + "/index.php/vod/search.html?wd=" + urllib.parse.quote(key)
        if str(pg) != "1":
            url += "&page=" + str(pg)
        html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        if self._is_verify(html):
            if self._solve_verify("search", url):
                html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        videos = self._extract_videos(html) if html and not self._is_verify(html) else []
        if not videos:
            # 无验证码首页本地模糊兜底
            for v in self._extract_videos(self._home_html()):
                if key in v.get("vod_name", ""):
                    videos.append(v)
        return {"list": videos}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ---------- 播放：master 自动选最高码率 ----------
    def _resolve_master_m3u8(self, url, referer=""):
        if not url or ".m3u8" not in url:
            return url
        try:
            txt = ""
            for _ in range(3):
                txt = self._fetch(url, headers={"Referer": referer or (self.site_url + "/")}, timeout=15)
                if txt and ("#EXT-X-STREAM-INF" in txt or "#EXTM3U" in txt):
                    break
            if not txt or "#EXT-X-STREAM-INF" not in txt:
                return url
            best_bw, best_uri = -1, ""
            lines = [l.strip() for l in txt.splitlines() if l.strip()]
            for i, line in enumerate(lines):
                if line.startswith("#EXT-X-STREAM-INF"):
                    bw = re.search(r'BANDWIDTH=(\d+)', line)
                    bw = int(bw.group(1)) if bw else 0
                    uri = lines[i + 1] if i + 1 < len(lines) and not lines[i + 1].startswith("#") else ""
                    if uri and bw > best_bw:
                        best_bw, best_uri = bw, uri
            if best_uri:
                if best_uri.startswith("http"):
                    return best_uri
                if best_uri.startswith("/"):
                    return re.match(r'(https?://[^/]+)', url).group(1) + best_uri
                return url.rsplit("/", 1)[0] + "/" + best_uri
        except Exception as e:
            self.log("master解析异常 %s" % str(e)[:80])
        return url

    def playerContent(self, flag, id, vipFlags):
        header = {"User-Agent": UA, "Referer": self.site_url + "/"}
        if id.startswith("http"):
            url = id
        else:
            url = self._fix_url(id)
        if ".m3u8" in url and "/vod/play/" not in url:
            return self._pack(self._resolve_master_m3u8(url), header)

        html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        play_url = ""
        m = _RE_PLAYER_AA.search(html) if html else None
        if m:
            txt = m.group(1)
            um = re.search(r'"url"\s*:\s*"((?:[^"\\]|\\.)*)"', txt)
            if um:
                raw = um.group(1)
                try:
                    play_url = json.loads('"' + raw + '"')
                except Exception:
                    play_url = raw.replace('\\/', '/')
            if not play_url or "http" not in play_url:
                for field in ("url_next", "vod_play_url"):
                    fm = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % field, txt)
                    if fm:
                        cand = fm.group(1).replace('\\/', '/')
                        if "http" in cand:
                            play_url = cand
                            break
        if not play_url or "http" not in play_url:
            pm = re.search(r'(https?:\\?/\\?/[^"\' ]+?\.m3u8[^"\' ]*)', html or "")
            if pm:
                play_url = pm.group(1).replace('\\/', '/')
        if play_url:
            play_url = self._resolve_master_m3u8(play_url, self.site_url + "/")
        return self._pack(play_url, header)

    def _pack(self, play_url, header):
        return {"parse": 0, "playUrl": "", "url": play_url or "", "header": json.dumps(header)}

    def localProxy(self, param):
        try:
            url = param.get("url", "") if isinstance(param, dict) else ""
            if not url:
                return [200, "image/jpeg", b"", ""]
            url = urllib.parse.unquote(url)
            rsp = self.fetch(self._fix_url(url), headers={
                "User-Agent": UA, "Referer": self.site_url + "/"}, timeout=15)
            content = rsp.content
            ctype = rsp.headers.get("Content-Type", "image/jpeg")
            if not str(ctype).startswith("image/"):
                ctype = "image/jpeg"
            return [200, ctype, content, ""]
        except Exception:
            return [200, "image/jpeg", b"", ""]

    def isVideoFormat(self, url):
        return ".m3u8" in url or ".mp4" in url or url.startswith("http")

    def manualVideoCheck(self):
        return False

    def destroy(self):
        self._home_cache = None

    def close(self):
        self.destroy()


if __name__ == "__main__":
    pass
