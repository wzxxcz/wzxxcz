# coding=utf-8
"""
大马猴影视 skykb.com | TVBox Python 爬虫 
关键 (2026-12-20 真实API实证):
  - Vue SPA + ewave 家族 web API (/api.php/web/...), 签名体系:
      每请求现生成 x-aid/x-ave/x-time/x-nonc/x-sign (+x-platform: web + X-Client)
      sign = SHA256("finger={finger}&id={appId}&nonce={16字节hex随机}&sk={secretKey}&time={毫秒}&v=1").upper()
      常量 appId=cde75dbd61ce274e07e8ce29 finger=505a0e62069a061e07698eb4b6327d88
           secretKey=9b1fccddb6f8e1b385de7e6e736e050144a7f3a208130fff  (挖自 index-DCEjsse9.js)
  - 路由: 分类列表 GET /api.php/web/filter/vod (type_id,class,area,year,sort,page,limit=24)
          搜索   GET /api.php/web/search/index (wd,page,limit=15)
          详情   GET /api.php/web/vod/get_detail (vod_id) -> data[0] + vodplayer[]
          解码   POST /api.php/web/decode/url (protobuf: 1=url 2=vodFrom 3=ts 4=nonce 5=sign 6=appId 7=v=1)
                 响应 protobuf: field1=code field2=msg field3=真实直链(m3u8/mp4)
  - 剧集 url 是 dmh1. 开头加密串, 全部线路统一走 decode/url 解码后 parse:0 直链播放
      (lzm3u8=云播m3u8 / Ace=mp4 / RR / jsm3u8极速 / bfzym3u8暴风 / ikm3u8爱坤, 顺序=网站原序)
  - 数量实时同步: filter/vod 响应外层 total/pageCount 直接透传 (服务端 total 封顶1000,
      剧集p42=16条/p43=0条实证, 网站一变我们跟着变, 零写死)
  - 排序: hits人气 / time最新 / score评分 / year年份 (4项, 挖自 TypePage)
  - 筛选: class/area/year 逐分类快照逐字抄自 index/home categories.filter_options
  - 首屏铁律: homeContent 零网络毫秒级; homeVideoContent 走 index/home
  - 简介 INTRO_PREFIX 一字不改
"""
import re
import sys
import json
import time
import secrets
import hashlib
import urllib.parse
import urllib.request
import ssl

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

        def fetch(self, url, headers=None, data=None, **kw):
            timeout = kw.pop('timeout', 15)
            r = self._sess.post(url, data=data, headers=headers,
                                timeout=timeout) if data else \
                self._sess.get(url, headers=headers, timeout=timeout)
            r.encoding = 'utf-8'
            return r

        def log(self, *a, **kw):
            try:
                print("[skykb]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://skykb.com"
API = HOST + "/api.php/web"
SION_ID = "6ac4b6643b9fea31774d1157"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 签名常量 (挖自 /assets/index-DCEjsse9.js, 长期稳定)
_APP_ID = "cde75dbd61ce274e07e8ce29"
_FINGER = "505a0e62069a061e07698eb4b6327d88"
_SECRET = "9b1fccddb6f8e1b385de7e6e736e050144a7f3a208130fff"
_X_CLIENT = "YOUR_PUBLIC_CLIENT_ID"   # 网站源码字面量, 原样回传

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 一级分类 (index/home categories 实测: 剧集22/电影23/动漫24/综艺25)
CLASSES = [
    {"type_id": "22", "type_name": "剧集"},
    {"type_id": "23", "type_name": "电影"},
    {"type_id": "24", "type_name": "动漫"},
    {"type_id": "25", "type_name": "综艺"},
]

# 排序 (TypePage JS 实证 4项)
_SORTS = [{"n": "人气", "v": "hits"},
          {"n": "最新", "v": "time"},
          {"n": "评分", "v": "score"},
          {"n": "年份", "v": "year"}]
_SORT_ALIAS = {"hits": "hits", "time": "time", "score": "score", "year": "year",
               "人气": "hits", "最新": "time", "评分": "score", "年份": "year",
               "play_hot": "hits", "group_douban": "score"}

# 逐分类筛选快照: 逐字抄自 GET /api.php/web/index/home -> categories.filter_options
# (2026-12-20 实证; class/area/year 三维, 显示名即传参值)
_FILTER_RAW = {
    "22": {
        "class": ["爱情", "古装", "武侠", "历史", "家庭", "喜剧", "悬疑", "犯罪", "战争", "奇幻", "科幻", "恐怖"],
        "area":  ["大陆", "香港", "台湾", "美国", "日本", "韩国", "泰国", "英国"],
        "year":  ["2026", "2025", "2024", "2023", "2022", "2021",
                  "2020-2016", "2015-2011", "2010-2000"],
    },
    "23": {
        "class": ["动作", "喜剧", "爱情", "科幻", "恐怖", "悬疑", "犯罪", "战争", "动画",
                  "冒险", "历史", "灾难", "纪录", "剧情"],
        "area":  ["大陆", "香港", "台湾", "美国", "日本", "韩国", "泰国", "印度", "英国",
                  "法国", "德国", "加拿大", "西班牙", "意大利", "澳大利亚"],
        "year":  ["2026", "2025", "2024", "2023", "2022", "2021", "2020", "2019", "2018",
                  "2017", "2016", "2015-2011", "2010-2000", "90年代", "80年代"],
    },
    "24": {
        "class": ["冒险", "奇幻", "科幻", "武侠", "悬疑"],
        "area":  ["大陆", "日本", "欧美"],
        "year":  ["2026", "2025", "2024", "2023", "2022", "2021", "2020", "2019", "2018",
                  "2017", "2016", "2015", "2014", "2013", "2012", "2011"],
    },
    "25": {
        "class": ["真人秀", "音乐", "脱口秀", "歌舞", "爱情"],
        "area":  ["大陆", "香港", "台湾", "美国", "日本", "韩国"],
        "year":  ["2026", "2025", "2024", "2023", "2022", "2021", "2020", "2019", "2018",
                  "2017", "2016", "2015", "2014", "2013", "2012", "2011"],
    },
}

FILTERS = {}
for _tid, _d in _FILTER_RAW.items():
    FILTERS[_tid] = [
        {"key": "class", "name": "剧情", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["class"]]},
        {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["area"]]},
        {"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}] + [{"n": x, "v": x} for x in _d["year"]]},
        {"key": "sort", "name": "排序", "value": _SORTS},
    ]

_DIM_KEYS = ("class", "area", "year", "sort")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


def _varint(n):
    out = b''
    while True:
        b7 = n & 0x7f
        n >>= 7
        out += bytes([b7 | (0x80 if n else 0)])
        if not n:
            break
    return out


def _pb_str(tag, s):
    b = s.encode('utf-8')
    return bytes([tag << 3 | 2]) + _varint(len(b)) + b


class Spider(Spider):

    def getName(self):
        return "大马猴影视"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        self.api = (self.extend.get("api") or API).rstrip("/")
        self.headers = {
            "User-Agent": UA,
            "Accept": "application/json",
            "x-platform": "web",
            "X-Client": _X_CLIENT,
            "Referer": self.site_url + "/",
        }
        self.default_pic = self.site_url + "/nofound.svg?v=3"
        self._play_cache = {}
        self.log("init: site=%s api=%s | VER=20251220a (SHA256签名+protobuf解码+数量透传)" % (self.site_url, self.api))

    # ===================== 签名体系 =====================
    def _signed_headers(self):
        t = str(int(time.time() * 1000))
        nonce = secrets.token_hex(16)
        raw = ("finger=%s&id=%s&nonce=%s&sk=%s&time=%s&v=1"
               % (_FINGER, _APP_ID, nonce, _SECRET, t))
        sign = hashlib.sha256(raw.encode('utf-8')).hexdigest().upper()
        h = dict(self.headers)
        h.update({
            "x-aid": _APP_ID,
            "x-ave": "1",
            "x-time": t,
            "x-nonc": nonce,
            "x-sign": sign,
        })
        return h

    # ===================== 网络层 =====================
    def _api_get(self, path, params=None, retries=3):
        q = urllib.parse.urlencode(params or {})
        url = "%s/%s%s" % (self.api, path, ("?" + q) if q else "")
        last = ""
        for i in range(retries):
            try:
                rsp = self.fetch(url, headers=self._signed_headers(), timeout=15)
                text = rsp.text if hasattr(rsp, "text") else \
                    rsp.content.decode('utf-8', 'ignore')
                return json.loads(text)
            except TypeError:
                try:
                    rsp = self.fetch(url, headers=self._signed_headers())
                    return json.loads(rsp.text)
                except Exception as e:
                    last = str(e)
            except Exception as e:
                last = str(e)
                try:
                    time.sleep(0.4)
                except Exception:
                    pass
        self.log("api GET fail %s -> %s" % (path, last[:120]))
        return {"code": -1, "msg": last[:200], "data": []}

    def _api_post_pb(self, url, body, retries=2):
        h = self._signed_headers()
        h["Content-Type"] = "application/x-protobuf"
        h["Accept"] = "application/x-protobuf"
        last = ""
        for i in range(retries):
            try:
                rsp = self.fetch(url, headers=h, data=body, timeout=15)
                if hasattr(rsp, "content"):
                    return rsp.content
                if hasattr(rsp, "text"):
                    return rsp.text.encode('utf-8', 'ignore')
                return bytes(rsp)
            except TypeError:
                try:
                    rsp = self.fetch(url, headers=h)
                    return rsp.content if hasattr(rsp, "content") else rsp.text.encode('utf-8', 'ignore')
                except Exception as e:
                    last = str(e)
            except Exception as e:
                last = str(e)
                try:
                    time.sleep(0.4)
                except Exception:
                    pass
        self.log("decode POST fail -> %s" % last[:120])
        return b""

    # ===================== 工具 =====================
    def _clean(self, s):
        if not s:
            return ""
        s = re.sub(r"<[^>]+>", "", str(s))
        s = (s.replace("&nbsp;", " ").replace("\xa0", " ")
              .replace("&amp;", "&").replace("&quot;", '"')
              .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
        s = re.sub(r"\s+", " ", s)
        return s.strip()

    def _norm_key(self, s):
        s = (s or "").strip()
        out = []
        for ch in s:
            o = ord(ch)
            if 0xFF01 <= o <= 0xFF5E:
                ch = chr(o - 0xFEE0)
            elif ch in ("\u3000", "\xa0"):
                ch = " "
            if 0x200B <= o <= 0x200F or o in (0x2028, 0x2029, 0xFEFF):
                continue
            if ch.isspace() or ch in "·,，/\\|:：-_()（）[]【】":
                continue
            out.append(ch.lower())
        return "".join(out)

    def _dedupe(self, videos):
        out, seen = [], set()
        for v in videos:
            if not isinstance(v, dict):
                continue
            key = self._norm_key(v.get("vod_name", ""))
            vid = str(v.get("vod_id", ""))
            k = key or vid
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(v)
        return out

    def _card(self, it):
        pic = str(it.get("vod_pic") or "").strip()
        return {
            "vod_id": str(it.get("vod_id", "")),
            "vod_name": self._clean(it.get("vod_name"))[:100],
            "vod_pic": pic or self.default_pic,
            "vod_remarks": self._clean(it.get("vod_remarks"))[:40],
        }

    def _norm_filter(self, kind, val, tid):
        if val in (None, "", "全部", -1, "-1"):
            return ""
        val = str(val).strip()
        if kind == "sort":
            return _SORT_ALIAS.get(val, val if val in ("hits", "time", "score", "year") else "")
        opts = _FILTER_RAW.get(str(tid), {}).get(kind, [])
        return val if val in opts else ""

    # ===================== 对外接口 =====================
    def homeContent(self, filter=False):
        return {"class": CLASSES, "filters": FILTERS}

    def homeVideoContent(self):
        d = self._api_get("index/home")
        videos = []
        data = d.get("data") or {}
        rec = data.get("recommend") or []
        for it in rec:
            videos.append(self._card(it))
        for c in (data.get("categories") or []):
            for it in (c.get("videos") or []):
                videos.append(self._card(it))
        return {"list": self._dedupe(videos)[:40]}

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if pg else 1
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        extend = extend or {}
        params = {
            "type_id": int(tid) if str(tid).isdigit() else tid,
            "page": page,
            "limit": 24,
        }
        for k in _DIM_KEYS:
            v = self._norm_filter(k, extend.get(k, ""), tid)
            if v:
                params[k] = v
        d = self._api_get("filter/vod", params)
        lst = d.get("data") or []
        if not isinstance(lst, list):
            lst = []
        videos = [self._card(it) for it in lst]
        total = int(d.get("total") or 0)
        pagecount = int(d.get("pageCount") or 0)
        if not pagecount and total:
            pagecount = max(1, (total + 23) // 24)
        if not pagecount:
            pagecount = page if videos else 1
        if not total:
            total = pagecount * 24
        self.log("category tid=%s pg=%s f=%s -> %d条 total=%s pc=%s"
                 % (tid, page, params, len(videos), total, pagecount))
        return {"list": videos, "page": page, "pagecount": pagecount,
                "limit": 24, "total": total}

    def searchContent(self, key, quick, pg="1"):
        page = int(pg) if pg else 1
        d = self._api_get("search/index", {"wd": str(key), "page": page, "limit": 15})
        lst = d.get("data") or []
        if not isinstance(lst, list):
            lst = []
        videos = [self._card(it) for it in lst]
        total = int(d.get("total") or 0)
        pagecount = int(d.get("pageCount") or 0)
        if not pagecount:
            pagecount = max(1, (total + 14) // 15) if total else 1
        self.log("search wd=%s pg=%d -> %d条 total=%s" % (key, page, len(videos), total))
        return {"list": videos, "page": page, "pagecount": pagecount,
                "limit": 15, "total": total}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0]).replace("/voddetail/", "").replace(".html", "")
        if vod_id.startswith("http"):
            m = re.search(r"(\d+)", vod_id)
            vod_id = m.group(1) if m else ""
        d = self._api_get("vod/get_detail", {"vod_id": int(vod_id) if vod_id.isdigit() else vod_id})
        arr = d.get("data")
        if not isinstance(arr, list) or not arr:
            self.log("detail empty: %s" % d.get("msg", ""))
            return {"list": []}
        it = arr[0]

        name = self._clean(it.get("vod_name")) or vod_id
        pic = str(it.get("vod_pic") or "").strip() or self.default_pic
        remark = self._clean(it.get("vod_remarks"))

        # 简介 + 指定前缀(一字不改)
        content = self._clean(it.get("vod_content")) or self._clean(it.get("vod_blurb"))
        content = (INTRO_PREFIX + "\n" + content) if content else INTRO_PREFIX

        area = it.get("vod_area")
        if isinstance(area, list):
            area = ",".join(str(x) for x in area)
        vclass = it.get("vod_class")
        if isinstance(vclass, list):
            vclass = ",".join(str(x) for x in vclass)
        year = str(it.get("vod_year") or "")
        director = self._clean(it.get("vod_director"))
        actor = self._clean(it.get("vod_actor"))
        score = str(it.get("vod_douban_score") or it.get("vod_score") or "").strip()
        if score in ("0", "0.0", "None"):
            score = ""

        # ===== 线路/剧集: vod_play_from $$$ 顺序=网站原序; vodplayer 给显示名 =====
        play_from_raw = str(it.get("vod_play_from") or "").split("$$$")
        play_url_raw = str(it.get("vod_play_url") or "").split("$$$")
        vp = {}
        for v in (d.get("vodplayer") or []):
            if isinstance(v, dict) and v.get("from"):
                vp[str(v["from"]).strip().lower()] = v

        play_from, play_url = [], []
        for i, frm in enumerate(play_from_raw):
            frm = frm.strip()
            seg = play_url_raw[i] if i < len(play_url_raw) else ""
            if not frm or not seg:
                continue
            cfg = vp.get(frm.lower()) or {}
            show = self._clean(cfg.get("show")) or frm
            eps = []
            for e in seg.split("#"):
                if "$" not in e:
                    continue
                nm, u = e.split("$", 1)
                if u:
                    # url 打包 "from||加密串", playerContent 拆开还原 (decode 必须用 from 原值)
                    eps.append("%s$%s||%s" % (self._clean(nm), frm, u))
            if eps:
                play_from.append(show)
                play_url.append("#".join(eps))

        if not play_url:
            self.log("detail 无剧集: %s" % name)
            return {"list": []}

        self.log("detail %s | 线路 %s" % (name, play_from))
        return {"list": [{
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": pic,
            "vod_content": content,
            "vod_actor": actor,
            "vod_director": director,
            "vod_year": year,
            "vod_area": str(area or ""),
            "vod_type": str(vclass or ""),
            "vod_score": score,
            "vod_remarks": remark or ("%d条线路" % len(play_from)),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }]}

    # ===================== 播放: decode/url protobuf 解码 =====================
    def _decode_play_url(self, enc, vod_from):
        """POST /api.php/web/decode/url, protobuf 响应 field1=code field2=msg field3=直链"""
        t = int(time.time() * 1000)
        nonce = secrets.token_hex(16)
        raw = ("finger=%s&id=%s&nonce=%s&sk=%s&time=%s&v=1"
               % (_FINGER, _APP_ID, nonce, _SECRET, t))
        sign = hashlib.sha256(raw.encode('utf-8')).hexdigest().upper()
        body = (b"".join([
            _pb_str(1, enc),
            _pb_str(2, vod_from or ""),
        ]) + bytes([3 << 3]) + _varint(t)
            + _pb_str(4, nonce) + _pb_str(5, sign)
            + _pb_str(6, _APP_ID) + bytes([7 << 3]) + _varint(1))
        data = self._api_post_pb(self.api.rsplit("/web", 1)[0] + "/web/decode/url", body)
        if not data:
            return ""
        # 解析 protobuf: field1 varint, field2/3 str
        code, real = None, ""
        try:
            i = 0
            while i < len(data):
                tag = data[i]
                i += 1
                f, wt = tag >> 3, tag & 7
                if wt == 0:
                    v = 0
                    sh = 0
                    while True:
                        b = data[i]
                        i += 1
                        v |= (b & 0x7f) << sh
                        sh += 7
                        if not b & 0x80:
                            break
                    if f == 1:
                        code = v
                elif wt == 2:
                    ln = 0
                    sh = 0
                    while True:
                        b = data[i]
                        i += 1
                        ln |= (b & 0x7f) << sh
                        sh += 7
                        if not b & 0x80:
                            break
                    val = data[i:i + ln].decode('utf-8', 'ignore')
                    i += ln
                    if f == 3:
                        real = val
                else:
                    break
        except Exception as e:
            self.log("protobuf 解析失败: %s" % e)
        self.log("decode %s/%s -> code=%s url=%s" % (vod_from, enc[:24], code, real[:90]))
        return real if real.startswith("http") else ""

    def playerContent(self, flag, id, vipFlags):
        raw = str(id)
        now = int(time.time())
        if raw in self._play_cache:
            ts, res = self._play_cache[raw]
            if now - ts < 600:
                return res

        url = ""
        if raw.startswith("http"):
            url = raw
        else:
            # detailContent 打包 "from||加密串" (decode 必须用线路 from 原值, flag 只是显示名)
            if "||" in raw:
                vod_from, enc = raw.split("||", 1)
            else:
                enc, vod_from = raw, ""
            if enc.startswith("http"):
                url = enc
            else:
                url = self._decode_play_url(enc, vod_from)

        if url and (".m3u8" in url.lower() or ".mp4" in url.lower()
                    or "/api.php/proxy/media" in url):
            res = {"parse": 0, "playUrl": "", "url": url,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        elif url:
            # mediaProxy 代理形态或裸直链
            res = {"parse": 0, "playUrl": "", "url": url,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        else:
            # 兜底: 嗅探播放页
            res = {"parse": 1, "playUrl": "", "url": self.site_url,
                   "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
        self._play_cache[raw] = (now, res)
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
            if not url.startswith("http"):
                url = self.site_url + (url if url.startswith("/") else "/" + url)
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
