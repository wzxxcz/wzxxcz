# coding=utf-8
"""
瓜子影视 guaziys.net | TVBox Python 爬虫 
关键:
  - 代码骨架：try/except 降级、常量集中、正则集中、
    self.fetch/self.log、homeContent 静态秒回、完整生命周期方法。
  - 站点 MacCMS V10 + mizhiady 模板，服务端渲染；HOST = https://guaziys.net
  - 首页/详情/播放页直达无验证码；分类页/搜索页有图形验证码，精简识别 + 首页/RSS 兜底。
  - 播放页 var player_aaaa -> m3u8；master 清单自动选最高码率子清单，保证真机可播。
  - 简介统一加 INTRO_PREFIX（逐字不可改）。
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

# 验证码位图模板库（从本站正确样本提取，14x18 二值位图；真机无需 PIL/tesseract）
_TPL_B64 = {"0":["D/j/AfgDwA4AMADBAgwYMGDBBgwYMEHABwA8Afgf8f8=","D8H8A8AHABgAYAGDBB4AeAHBBwQcEABAAYAOAHwD+D8=","D+B/APgDwA4AODDhwwYMOGHDhg44cAHAD4A/AfwP/f8=","D+H/g/AHwA4AMBCAwgcAeAHgDgQAEADABwA+APwf+H8=","D/H/AfgHwA8AOADhxwYcOGHDhg4YMMHABwA+AfgP8D8=","CABgAIACABgwYMGDBgwQMEDBAwQMEHBDwQAEABAAYAE=","D8H/A/AHgAwAMDCBwg8AeAHgDgQAMAHABwA+Af4f+H8=","D8H8A+AHAAgAIEADgB4AfAHgB4AMCAAgAYAHAD4D/j8=","D/B/AfwHiAggAIACAAgAAAAAgQIGCBggQ4B+B/gf8/8=","D4D+AfAHwA4AMGDBwg8IOAHBDwQ4MODABwA+APgP8D8=","D+H/B/APwBwAcAHAxg8IPAPBDwQ4MEDAAwA+APwH8D8=","D/H/gfwD4A8GOBjAwwcIOGHBhgQwMcHHB4A+AfwP/f8="],"2":["D/B+APgDwA4AOGHDB3g/wf4P8H+CPADwA4AOAHAfx/8=","D/B/AfwD4A8AfGH/h/w/8f8H+D/B/g/4B8AeAHgDwA8=","D+B8AOACAAgQQMECBHh/w/8O8MOADgAgAYA8B/D/x/8=","D+fgDwAcCHBx48OfD/A8APAHw/8P/D74AeAHgA4D+f8=","D4fgDwAcGHBhw4OfD+A8APAfw/8Hzhg4AOADwB+H/v8=","D4H4A8AGABgAQcEHDBwwwf4P8EOADAAwAIAGAPg/5/8=","DgA4AMCD/g/4P+D/A4AIAGABgHwP8H/B/wP8ADAHwB8=","D/n/AfgDwA4IYOGHhjx/w/4P+GfCHgB4AYA+A/B/x/8="],"6":["D/H/AfAHgH4D8EOAAgAAAAAAAcAGADAAAIAOAHgD+D8=","D/3/gfwH4I8HODng4wGIAmGPBjwwecHGD5A/AfwP+P8=","D8H4A9wPDgA4AOABjAJwAMDAAwAMADAAwAADAD4B/h8=","D/3/AfgDwB4A8AeADgAYAEABAwQcEHBAAwAcAPAH4D8=","D8H8AeADAAwAMHCAPgA4AOABBwQcEADgA4AOAH4D/j8="],"4":["D/3/h/wf8H/B/gfwH4B+AbgAwgIICAAAAQAMAHDjx/8=","D/j/g/wP4D+A/APgD4A8MPHAiAAAAAAAAAAEABHwf8M=","D/H+B/gf4H8B/AfgH4A8APEAhAIAAAAAAAAEABh4b+M=","D/P/j/w/4P+D/A/wP4D+A/EPjD4wAAAAA/wf8D8APAE="],"3":["D+B/APgDwg8IPmD+B/h/wf8H/B44cAHADwB+AfgP/f8=","D8B+APADgA44eOP4H+B/gPwD/g/8P+DABwA8A/Af4f8=","D8/4B8IOGBjgQMGDB/z/wP8B/AP/b924cOHDhg4wfAE=","D/h/APgDwA4AMGHjB/AfwH4B+Af8HsDABwA8AfgP8f8=","DwH4A8AOADAAwMMOHCATgH4A/4M8AABAAQAGADgD+B8="],"8":["D+H/AfgHwA8IfCHgB4A+AfAHhh4YcAHADwA+AfgP+P8=","D8f4A8ADBgw4MGDAg4A+AfgDxAAIADgB4AeDAA4A/z8=","D4P8AeADgg4MOCDwA8AeAfAPgDwQcMHDBwwcMHgD+B8="],"9":["D4/4B8AMDAAwAMADAAwAMDEA5AOYAHBBwwcPA/wB/z8=","D4P4B8AOADAAQYEEBAAAAAAAAAICHBB/AfgPgH4D/D8=","D+H/AfADgAwAIMCDAAwAAAAAAAIADBA/gfgPwH4D+D8=","D/B/APgDwA4AMDDBgwQMADABwAeAPwD4BwA8AfAP4P8=","AAAAAAAAHgB4AeAAAAAAAAAA/4P+D/gB4AAAAAAAMAM=","D8/8H8B+APADwY+OHhg8APgB4MfPD+w+APgD4D/B/58=","D4P4A8AHABwAYMCDAgAYAGABwAeAEEDAAwAMAHgD8D8="],"7":["Dh/8D+IDGAxwMcH+B/A/gf4P8H+D/A/gfwP8H/B/8f8=","Dj/4AMADAA/g/4f+H/D/w/4f8P+H/h/w/wf8P/D/x/8=","D/gAAAAAABAA34P+D/g/4P+D+B/gf4H+B/gf4P4H+B8=","D/+/8P4D4A4AIAEADhh/wf8P/D/w/4P8D/A/wP8P/P8=","D/+8APAA/APgPwH8B/A/gf4H8B/A/wP8D/B/gf4P+D8=","D5/+H/IfyH8w+eD/B/A/gf4H8D+B/A/gfwf8H/D/9/8="],"5":["AADAAwAMADABx/8AHAAwYAPA/wOcDDAw5MOTBkwA+Ac=","D/n/B/AfADAB4B+DDgAYACAAgIIOCHgnAPAHADwB8B8=","D/g+APAHwB8AeH/gHwA8IPCDhg/4fMHADwB8AfAP4f8=","D/w/gOADABgD4AOAAgAAAAAABwA8A/B/g4AcAPAP4H8=","CA/gAIAGABh8w/8P/ADwAMABAAf8EPHDhwAcAHAB+Ac=","D5/+D/gDwA4AOADhB4CcAfAH5g/8MEDAAwAcAHgD+B8=","D8BgAYAGABgA4A+CDgAAAAAAA4B8D+A4AMAEABAD4D8=","D/w/APADwD4B+B/gB4AOACDgh4I+H/B4A8AcAPAH4P8="],"1":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHwD8=","D85/CP4H/B/gfwf8H+D/g/4P8H/B8A/AP4D/A/8H/z8="]}
_TPL = None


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

    def _verify_post(self, url, params, referer=None, timeout=12):
        """POST 提交验证码：requests session -> 基类 fetch -> urllib+SSL 豁免（真机无 requests 可跑）。"""
        h = dict(self.headers)
        h["X-Requested-With"] = "XMLHttpRequest"
        if referer:
            h["Referer"] = referer
        # 1) requests session
        try:
            import requests as _rq
            s = getattr(self, "_session", None)
            if s is None:
                s = _rq.Session()
                s.verify = False
                self._session = s
            r = s.post(url, params=params, headers=h, timeout=timeout)
            return r.text if hasattr(r, "text") else r.read().decode("utf-8", "ignore")
        except Exception:
            pass
        # 2) urllib + SSL 豁免（真机兜底）
        try:
            import urllib.request as _ur
            import urllib.parse as _up
            import ssl as _ssl
            data = _up.urlencode(params or {}).encode("utf-8")
            req = _ur.Request(url, data=data, headers=h)
            resp = _ur.urlopen(req, timeout=timeout,
                               context=_ssl._create_unverified_context()).read()
            return resp.decode("utf-8", "ignore")
        except Exception:
            return ""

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

    def _load_tpl(self):
        """懒加载模板库：base64 -> int -> 252位01串，按数字分组。"""
        global _TPL
        if _TPL is not None:
            return _TPL
        import base64 as _b64
        t = {}
        for d, arr in _TPL_B64.items():
            t[d] = []
            for s in arr:
                val = int.from_bytes(_b64.b64decode(s), 'big')
                t[d].append(format(val, '0252b')[-252:])
        _TPL = t
        return t

    @staticmethod
    def _png_decode_rgb(img_bytes):
        """纯标准库解码 PNG 为 RGB 像素矩阵 [[(r,g,b),...],...]，支持调色板/真彩/灰度。真机无 PIL 时用。"""
        import zlib as _zl
        import struct as _st
        if not img_bytes or img_bytes[:8] != b'\x89PNG\r\n\x1a\n':
            return None
        pos = 8
        W = H = bd = ct = inter = None
        plte = []
        idat = b""
        while pos + 12 <= len(img_bytes):
            ln = _st.unpack(">I", img_bytes[pos:pos + 4])[0]
            typ = img_bytes[pos + 4:pos + 8]
            data = img_bytes[pos + 8:pos + 8 + ln]
            if typ == b"IHDR":
                W, H, bd, ct, comp, filt, inter = _st.unpack(">IIBBBBB", data)
            elif typ == b"PLTE":
                plte = [(data[i], data[i + 1], data[i + 2]) for i in range(0, len(data) - 2, 3)]
            elif typ == b"IDAT":
                idat += data
            elif typ == b"IEND":
                break
            pos += 12 + ln
        if not W or not H or inter != 0 or not idat:
            return None
        try:
            raw = _zl.decompress(idat)
        except Exception:
            return None
        # 通道数与每像素字节
        if ct == 3:
            channels = 1
            bits = bd
        elif ct == 2:
            channels = 3
            bits = bd
        elif ct == 6:
            channels = 4
            bits = bd
        elif ct == 0:
            channels = 1
            bits = bd
        else:
            return None
        bpp = max(1, (bits * channels) // 8)
        stride = (W * bits * channels + 7) // 8
        # 反滤波
        rows = []
        prev = bytearray(stride)
        off = 0
        for y in range(H):
            if off >= len(raw):
                return None
            ft = raw[off]
            off += 1
            line = bytearray(raw[off:off + stride])
            off += stride
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                if ft == 1:
                    line[i] = (line[i] + a) & 0xff
                elif ft == 2:
                    line[i] = (line[i] + b) & 0xff
                elif ft == 3:
                    line[i] = (line[i] + ((a + b) >> 1)) & 0xff
                elif ft == 4:
                    pa = abs(b - c); pb = abs(a - c); pc = abs(a + b - 2 * c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[i] = (line[i] + pr) & 0xff
            rows.append(bytes(line))
            prev = line
        # 解包为 RGB
        img = []
        if ct == 3 and bits == 4:
            for y in range(H):
                row = []
                line = rows[y]
                for x in range(W):
                    idx = (line[x >> 1] >> (4 if (x & 1) == 0 else 0)) & 0x0f
                    row.append(plte[idx] if idx < len(plte) else (255, 255, 255))
                img.append(row)
        elif ct == 3 and bits == 8:
            for y in range(H):
                img.append([plte[rows[y][x]] if rows[y][x] < len(plte) else (255, 255, 255) for x in range(W)])
        elif ct in (2, 6) and bits == 8:
            ch = channels
            for y in range(H):
                row = []
                line = rows[y]
                for x in range(W):
                    o = x * ch
                    row.append((line[o], line[o + 1], line[o + 2]))
                img.append(row)
        elif ct == 0 and bits == 8:
            for y in range(H):
                img.append([(rows[y][x],) * 3 for x in range(W)])
        else:
            return None
        return img

    @staticmethod
    def _resize_bilinear(mask, ow, oh):
        """纯 Python 双线性缩放：mask 是 0/1 矩阵，返回 ow*oh 的 0/1 串（与 PIL BILINEAR+阈值128 等价）。"""
        h = len(mask)
        w = len(mask[0]) if h else 0
        if h == 0 or w == 0:
            return ""
        out = []
        for oy in range(oh):
            fy = (oy + 0.5) * h / oh - 0.5
            y0 = int(fy // 1)
            y1 = y0 + 1
            wy = fy - y0
            if y0 < 0: y0 = 0
            if y1 >= h: y1 = h - 1
            row = []
            for ox in range(ow):
                fx = (ox + 0.5) * w / ow - 0.5
                x0 = int(fx // 1)
                x1 = x0 + 1
                wx = fx - x0
                if x0 < 0: x0 = 0
                if x1 >= w: x1 = w - 1
                v = ((mask[y0][x0] * (1 - wx) + mask[y0][x1] * wx) * (1 - wy) +
                     (mask[y1][x0] * (1 - wx) + mask[y1][x1] * wx) * wy)
                # PIL: putdata(255 if c else 0) 后 resize，判据 '1' if v<128 else '0'
                # 即前景(mask=1->255)判'0'、背景(mask=0->0)判'1'；此处 mask 前景=1，故取反
                row.append("1" if v * 255 < 128 else "0")
            out.append(row)
        return "".join("".join(r) for r in out)

    @staticmethod
    def _binarize_seg(img_bytes):
        """验证码预处理：通用亮度二值化 + 列投影切分，返回字符位图列表。"""
        w0, h0 = 128, 40
        px = [[0] * w0 for _ in range(h0)]
        # 解码：PIL 优先，无 PIL 用纯标准库 PNG 解码器（真机兜底）
        rgb = None
        if _Image is not None:
            try:
                im = _Image.open(_io.BytesIO(img_bytes)).convert('RGB')
                W, H = im.size
                p = im.load()
                rgb = [[p[x, y] for x in range(min(W, w0))] for y in range(min(H, h0))]
            except Exception:
                rgb = None
        if rgb is None:
            rgb = Spider._png_decode_rgb(img_bytes) or []
        for y, row in enumerate(rgb[:h0]):
            for x, (r, g, b) in enumerate(row[:w0]):
                lum = (r * 299 + g * 587 + b * 114) // 1000
                if lum < 205:
                    px[y][x] = 1
        col = [sum(px[y][x] for y in range(h0)) for x in range(w0)]
        # 智能切字：先按 gap>=2 切成有色段，若段数>4则合并最窄间隙直到4段（治字符粘连）
        runs = []
        start = None
        for x in range(w0):
            if col[x] > 0:
                if start is None:
                    start = x
            else:
                if start is not None:
                    runs.append([start, x - 1])
                    start = None
        if start is not None:
            runs.append([start, w0 - 1])
        runs = [r for r in runs if r[1] - r[0] >= 1]
        # 段数过多：合并最窄间隙（噪点/笔画断裂）
        while len(runs) > 4:
            gaps = [(runs[i + 1][0] - runs[i][1] - 1, i) for i in range(len(runs) - 1)]
            _, i = min(gaps)
            runs[i:i + 2] = [[runs[i][0], runs[i + 1][1]]]
        # 段数不足：字符粘连，用正常段宽度作参考把宽段均分（治粘连成3段等）
        while 0 < len(runs) < 4:
            widths = [r[1] - r[0] + 1 for r in runs]
            # 参考宽度 = 较窄段的中位数（未粘连字符的真实宽度）
            s = sorted(widths)
            ref = s[len(s) // 2]
            widest = max(range(len(runs)), key=lambda i: runs[i][1] - runs[i][0])
            a, b = runs[widest]
            width = b - a + 1
            # 估算这个宽段里挤了几个字符（向上取整，至少2）
            parts = max(2, int(round(width / float(ref))))
            if parts > 4 or width < ref * 1.5:
                break
            # 均分成 parts 段
            step = width / float(parts)
            pieces = []
            for k in range(parts):
                pa = int(round(a + k * step))
                pb = int(round(a + (k + 1) * step)) - 1
                if pb >= pa:
                    pieces.append([pa, pb])
            if not pieces:
                break
            runs[widest:widest + 1] = pieces
        segs = [(r[0], r[1]) for r in runs]
        if len(segs) != 4:
            return []
        bms = []
        for a, b in segs:
            sub = [row[a:b + 1] for row in px]
            ys = [y for y in range(len(sub)) if any(sub[y])]
            xs = [x for x in range(len(sub[0])) if any(sub[y][x] for y in range(len(sub)))]
            if not ys or not xs:
                continue
            crop = [row[min(xs):max(xs) + 1] for row in sub[min(ys):max(ys) + 1]]
            if _Image is not None:
                try:
                    tim = _Image.new('L', (len(crop[0]), len(crop)))
                    tim.putdata([255 if c else 0 for row in crop for c in row])
                    tim = tim.resize((14, 18), _Image.BILINEAR)
                    bm = ''.join('1' if v < 128 else '0' for v in list(tim.getdata()))
                except Exception:
                    bm = Spider._resize_bilinear(crop, 14, 18)
            else:
                bm = Spider._resize_bilinear(crop, 14, 18)
            bms.append(bm)
        return bms

    def _match_digit(self, bm, tpl):
        """汉明距离模板匹配，返回最可能的数字。"""
        best = None
        bestd = 1e9
        for d, arr in tpl.items():
            for t in arr:
                dist = 0
                for a, b in zip(bm, t):
                    if a != b:
                        dist += 1
                        if dist >= bestd:
                            break
                if dist < bestd:
                    bestd = dist
                    best = d
        return best

    def _ocr_pil(self, img_bytes):
        """模板匹配识别 4 位数字验证码。PIL 优先，无 PIL 走纯标准库 PNG 解码+双线性缩放（真机无需任何第三方库）。"""
        try:
            bms = self._binarize_seg(img_bytes)
            if len(bms) != 4:
                return ''
            tpl = self._load_tpl()
            return ''.join(self._match_digit(bm, tpl) for bm in bms)
        except Exception as e:
            self.log('OCR异常', str(e)[:60])
            return ''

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

    # ---------- 验证码：纯标准库位图识别（真机无需 PIL/tesseract）+ 兜底 ----------
    def _solve_verify(self, vtarget, page_url, try_count=60):
        if self._verify_ok.get(vtarget):
            return True
        self._fetch(page_url)  # 触发分类页，建立 session
        for _ in range(try_count):
            img = self._fetch_bytes(
                self.site_url + "/index.php/verify/index.html?r=" + str(time.time()),
                headers={"Referer": page_url})
            code = self._ocr(img)
            if len(code) != 4 or not code.isdigit():
                continue
            # 用带 XHR 头的 POST 提交（真机走 urllib 兜底也能成功）
            resp = self._verify_post(
                self.site_url + "/index.php/ajax/verify_check",
                params={"type": vtarget, "verify": code}, referer=page_url)
            try:
                if json.loads(resp).get("code") == 1:
                    self._verify_ok[vtarget] = True
                    return True
            except Exception:
                pass
        return False

    def _ocr(self, img_bytes):
        """优先纯标准库位图模板识别（真机可用）；失败再用 tesseract 兜底。"""
        if not img_bytes:
            return ""
        code = self._ocr_pil(img_bytes)
        if len(code) == 4 and code.isdigit():
            return code
        code = re.sub(r'[^0-9]', '', self._ocr_tesseract(img_bytes))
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
    def _build_category_url(self, tid, page, extend, use_type=False):
        # 站点有两套路由：
        #   /vod/type/id/{tid}.html —— SEO 静态页，无验证码，但只有固定 24 条（伪分页）
        #   /vod/show/id/{tid}/page/{N}.html —— 真分页，但必过图形验证码
        # 无筛选首页走 type（真机零验证码必出数据），筛选/翻页走 show。
        if use_type:
            return self.site_url + "/index.php/vod/type/id/%s.html" % tid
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
        has_filter = any(v for v in extend.values())
        # 无筛选第1页走 type 静态页：真机零验证码、稳定出片（破解"这里什么都没有"）
        use_type = (not has_filter and page == 1)
        url = self._build_category_url(tid, page, extend, use_type=use_type)
        html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        if not use_type and self._is_verify(html):
            # 仅 show 路由（筛选/翻页）遇验证码才攻；type 页永不触发，避免真机卡首屏
            if self._solve_verify("show", self.site_url + "/index.php/vod/show/id/%s.html" % tid):
                html = self._fetch(url, headers={"Referer": self.site_url + "/"})
        videos = self._extract_videos(html) if html and not self._is_verify(html) else []
        if not videos:
            videos = self._fallback_category(tid, page)
        # 无筛选用网站实测精确统计（总数含末页零头）；带筛选才按页面页数估算。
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
