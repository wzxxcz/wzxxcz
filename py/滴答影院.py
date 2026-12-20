# coding=utf-8
"""
脚本文件: spider_loldyw.py
滴答影院 www.loldyw.com | TVBox Python 爬虫

站点结构:
  - 首页:   /
  - 分类:   /filter/id/<tid>.html                              36 条/页
  - 筛选:   /filter/[by/{time|hits|score}/][area/..][class/..][lang/..][letter/..]
                    id/<tid>/[year/..][page/N].html
  - 详情:   /film/<id>f.html                                   （详情 en 恒为 <数字id>f）
  - 选集:   /watch/<id>f/<sid>/<nid>.html                      （sid=线路号, nid=集号）
  - 播放:   /watch/... 页内 var player_aaaa={...}（JSON）
  - 搜索:   /index.php/ajax/suggest?mid=1&wd=<kw>              JSON {total,pagecount,list[{id,name,en,pic}]}

分类墙: 电影1 / 电视剧2 / 综艺片3 / 动漫4 / 短剧24
分页: 每页 36 条。页尾「1/N」与「尾页」锚 /genre/<tid>-<N>.html 的 N 均为当前筛选结果集的总页数；
      站点自身对 page>100 一律回落第 100 页（/page/101 标题即「第100页」），脚本封顶 100。
列表区: 「最新XX」标题之后、分页「尾页」之前；顶部「XX推荐」、底部「XX榜」不计入。
搜索:   suggest 接口的 page 参数服务端忽略，恒返第 1 页 20 条，故 pagecount=1。

壳子时序契约（照 fish2018webhtv 源码 SiteApi/SiteViewModel/SiteLoader）:
  - homeContent(true) 与 homeVideoContent() 在同一个 30s 同步等待里（Constant.TIMEOUT_VOD），
    超时即 Result.empty() ⇒ 首页「更新推荐」空白。故每次取页都自带硬预算（7~15s），绝不让壳子等满。
  - 壳子把 homeContent 返回的 list 与 homeVideoContent 的 list 二选一取非空：
    homeContent 也带首页 list；homeVideoContent 复用同一次抓取结果（整次刷新只打 1 个请求）。
  - 清空缓存会删掉 cacheDir（含 py 脚本缓存），冷启动更慢，预算刚性尤为重要。

简介统一加锁定前缀（逐字不可改）。
"""
import re
import sys
import json
import time
import socket
import urllib.parse

sys.path.append('..')

# ---- 优先 IPv4：有 A 记录只走 IPv4；无 A 记录时回退系统原解析（不因纯 IPv6 环境失效）----
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
    try:
        v4 = _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
        if v4:
            return v4
    except Exception:
        pass
    return _orig_getaddrinfo(host, port, family, type, proto, flags)


socket.getaddrinfo = _ipv4_first

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        """本地 / 无壳环境兜底基类；壳子内走 base.spider.Spider。"""

        def fetch(self, url, headers=None, timeout=None, **kw):
            h = dict(headers or {})
            try:
                import requests
                r = requests.get(url, headers=h, timeout=timeout or 15, verify=False)
                r.encoding = "utf-8"
                return r
            except Exception:
                import urllib.request
                import ssl
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                req = urllib.request.Request(url, headers=h)
                body = urllib.request.urlopen(req, timeout=timeout or 15, context=ctx).read()
                return type("R", (), {"text": body.decode("utf-8", "ignore"),
                                      "content": body, "headers": {}})()

        def log(self, msg):
            pass


HOST = "https://www.loldyw.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PAGE_LIMIT = 36
PAGE_CAP = 100
# 壳子 SiteApi.homeContent() 里 homeContent(true)+homeVideoContent() 共用一次 30s 同步等待
# （SiteViewModel.execute → Constant.TIMEOUT_VOD=30s，超时直接丢 Result.empty() ⇒ 首页空白）。
# 所以脚本内部每次取页都自带硬预算，绝不让壳子等满 30s。
HOME_BUDGET = 7.0       # 首页一次取页总预算
CAT_BUDGET = 15.0       # 分类页总预算（含二次等价地址）
DETAIL_BUDGET = 12.0    # 详情页总预算
PLAY_BUDGET = 10.0      # 播放页总预算
DEFAULT_PIC = HOST + "/template/three/statics/img/load.gif"
INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

# 成人/伦理类黑名单：纯 ID 精确剔除（不用标题词，避免误杀）。本站未见该类频道，保持空集。
ADULT_IDS = set()

CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺片"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "24", "type_name": "短剧"},
]


def _row(name, key, pairs, with_all=True):
    """筛选行：pairs 为 [(显示名, 路由值), ...]，值必须是 {"n":..,"v":..} 对象列表。"""
    val = [{"n": "全部", "v": ""}] if with_all else []
    val += [{"n": str(n), "v": str(v)} for n, v in pairs]
    return {"name": name, "key": key, "value": val}


def _same(names, with_all=True):
    return [(x, x) for x in names]


_LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M",
            "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z", "0-9"]

# 与站点实读面板逐项一致（2026-12-20 复核：电影 id6 / 电视剧 id2 / 短剧 id24 重新比对，0 差异）
FILTERS = {
    "1": [
        _row("类型", "sub", [("动作片", "6"), ("喜剧片", "7"), ("爱情片", "8"), ("科幻片", "9"),
                            ("剧情片", "10"), ("战争片", "11"), ("动画片", "41"),
                            ("记录片", "12"), ("恐怖片", "39")]),
        _row("剧情", "class", _same([
            "喜剧", "爱情", "恐怖", "动作", "科幻", "剧情", "战争", "警匪", "犯罪", "动画",
            "奇幻", "武侠", "冒险", "枪战", "悬疑", "惊悚", "经典", "青春", "文艺", "微电影",
            "古装", "历史", "运动", "农村", "儿童", "网络电影"])),
        _row("地区", "area", _same([
            "大陆", "香港", "台湾", "美国", "法国", "英国", "日本", "韩国", "德国",
            "泰国", "印度", "意大利", "西班牙", "加拿大", "其他"])),
        _row("年份", "year", _same([str(y) for y in [2010] + list(range(2012, 2027))])),
        _row("语言", "lang", _same(["国语", "英语", "粤语", "闽南语", "韩语", "日语", "法语", "德语", "其它"])),
        _row("字母", "letter", _same(_LETTERS)),
        _row("排序", "by", [("时间", "time"), ("人气", "hits"), ("评分", "score")], with_all=False),
    ],
    "2": [
        _row("类型", "sub", [("国产剧", "13"), ("香港剧", "14"), ("韩国剧", "15"), ("欧美剧", "16"),
                            ("台湾剧", "22"), ("日本剧", "21"), ("泰国剧", "20"), ("海外剧", "23")]),
        _row("剧情", "class", _same([
            "古装", "战争", "青春偶像", "喜剧", "家庭", "犯罪", "动作", "奇幻", "剧情",
            "历史", "经典", "乡村", "情景", "商战", "网剧", "其他"])),
        _row("地区", "area", _same(["内地", "韩国", "香港", "台湾", "日本", "美国", "泰国", "英国", "新加坡", "其他"])),
        _row("年份", "year", _same([str(y) for y in range(2010, 2027)])),
        _row("语言", "lang", _same(["国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"])),
        _row("字母", "letter", _same(_LETTERS)),
        _row("排序", "by", [("时间", "time"), ("人气", "hits"), ("评分", "score")], with_all=False),
    ],
    "3": [
        _row("类型", "sub", [("大陆综艺", "25"), ("日韩综艺", "26"), ("港台综艺", "27"), ("欧美综艺", "28")]),
        _row("剧情", "class", _same([
            "选秀", "情感", "访谈", "播报", "旅游", "音乐", "美食", "纪实", "曲艺",
            "生活", "游戏互动", "财经", "求职"])),
        _row("地区", "area", _same(["内地", "港台", "日韩", "欧美"])),
        _row("年份", "year", _same([str(y) for y in range(2018, 2003, -1)])),
        _row("语言", "lang", _same(["国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"])),
        _row("字母", "letter", _same(_LETTERS)),
        _row("排序", "by", [("时间", "time"), ("人气", "hits"), ("评分", "score")], with_all=False),
    ],
    "4": [
        _row("类型", "sub", [("国产动漫", "29"), ("日本动漫", "30"), ("港台动漫", "42"),
                            ("欧美动漫", "31"), ("海外动漫", "43")]),
        _row("剧情", "class", _same([
            "情感", "科幻", "热血", "推理", "搞笑", "冒险", "萝莉", "校园", "动作", "机战",
            "运动", "战争", "少年", "少女", "社会", "原创", "亲子", "益智", "励志", "其他"])),
        _row("地区", "area", _same(["国产", "日本", "欧美", "其他"])),
        _row("年份", "year", _same([str(y) for y in range(2018, 2003, -1)])),
        _row("语言", "lang", _same(["国语", "英语", "粤语", "闽南语", "韩语", "日语", "其它"])),
        _row("字母", "letter", _same(_LETTERS)),
        _row("排序", "by", [("时间", "time"), ("人气", "hits"), ("评分", "score")], with_all=False),
    ],
    "24": [
        _row("类型", "sub", [("短剧大全", "40"), ("AI漫剧", "44")]),
        _row("字母", "letter", _same(_LETTERS)),
        _row("排序", "by", [("时间", "time"), ("人气", "hits"), ("评分", "score")], with_all=False),
    ],
}

# ===== 正则 =====
_RE_ANCHOR = re.compile(r'<a\b([^>]*)>([\s\S]*?)</a>', re.I)
_RE_FILM_HREF = re.compile(r'/film/([A-Za-z0-9]+)\.html', re.I)
_RE_IMG_ATTR = re.compile(r'(?:data-original|data-src|data-echo|src)\s*=\s*["\']([^"\']+)["\']', re.I)
_RE_TITLE_ATTR = re.compile(r'\btitle\s*=\s*["\']([^"\']*)["\']', re.I)
_RE_HREF_ATTR = re.compile(r'\bhref\s*=\s*["\']([^"\']+)["\']', re.I)
_RE_SCORE_TXT = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*分\s*(.*)$')
_RE_PAGER_NUM = re.compile(r'(\d{1,7})\s*/\s*(\d{1,7})')
_RE_TAIL_A = re.compile(r'href\s*=\s*["\'][^"\']*?-\d+-(\d+)\.html["\'][^>]*>\s*尾页')
_RE_TAIL_B = re.compile(r'href\s*=\s*["\'][^"\']*?page[/=](\d+)[^"\']*["\'][^>]*>\s*尾页')

_NAME_NOISE = ("详情", "更多", "立即播放", "播放", "下载", "APP下载", "展开", "收起", "正片")

_INTRO_LABELS = ("剧情简介", "故事提要", "故事摘要", "故事脉络", "故事大要", "叙事撮要",
                 "内容提要", "剧情梗概", "剧情介绍", "内容简介", "故事简介", "影片简介", "剧情")
_INTRO_STOPS = ("播放地址", "观众心声", "相关推荐", "猜你喜欢", "网友评论", "剧集列表", "立即播放")


def _atoi(v, default=0):
    try:
        s = str(v).strip()
        return int(s) if s.isdigit() else default
    except Exception:
        return default


def is_adult(x):
    try:
        s = re.sub(r'\D', '', str(x or ''))
        return bool(s) and s in ADULT_IDS
    except Exception:
        return False


class Spider(_BaseSpider):

    def getName(self):
        return "滴答影院"

    def getDependence(self):
        return []

    def log(self, *a, **kw):
        """覆写基类单参 log，多参也拼成一行，绝不抛异常。"""
        try:
            msg = " ".join(str(x) for x in a)
            print("[loldyw] " + msg[:300])
        except Exception:
            pass

    def init(self, extend=""):
        try:
            ext = extend
            if isinstance(ext, str):
                try:
                    ext = json.loads(ext) if ext.strip() else {}
                except Exception:
                    ext = {}
            if not isinstance(ext, dict):
                ext = {}
            self.extend = ext
            self.site_url = str(ext.get("site") or HOST).rstrip("/")
            self.headers = {
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Referer": self.site_url + "/",
            }
            self.default_pic = DEFAULT_PIC
            self._play_cache = {}
            if not isinstance(getattr(self, "_home_cards", None), list):
                self._home_cards = []
            self._home_ts = 0.0
            self._home_ok = False
            self.log("init site=" + self.site_url)
        except Exception as e:
            self.log("init FAIL", repr(e)[:120])

    def _ensure(self):
        """任何回调先于 init 到达时自愈，不依赖 init 一定被调用过。"""
        try:
            if not getattr(self, "site_url", ""):
                self.init("")
            if not getattr(self, "headers", None):
                self.headers = {"User-Agent": UA, "Referer": self.site_url + "/"}
            if not isinstance(getattr(self, "_play_cache", None), dict):
                self._play_cache = {}
            if not isinstance(getattr(self, "_home_cards", None), list):
                self._home_cards = []
            if not getattr(self, "_home_ts", 0):
                self._home_ts = 0.0
        except Exception:
            self.site_url = HOST
            self.headers = {"User-Agent": UA, "Referer": HOST + "/"}
            self._play_cache = {}
            self._home_cards = []
            self._home_ts = 0.0
            self._home_ok = False

    # ================= 请求 =================
    def _resp_text(self, rsp):
        try:
            if rsp is None:
                return ""
            t = getattr(rsp, "text", None)
            if callable(t):
                try:
                    t = t()
                except Exception:
                    t = None
            if isinstance(t, str) and t.strip():
                return t
            c = getattr(rsp, "content", None)
            if isinstance(c, (bytes, bytearray)):
                return c.decode("utf-8", "ignore")
            if isinstance(c, str) and c.strip():
                return c
            if isinstance(t, str):
                return t
        except Exception:
            pass
        return ""

    def _urllib_get(self, url, timeout=8, headers=None):
        try:
            import urllib.request as _rq
            import ssl as _ssl
            ctx = _ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
            req = _rq.Request(url, headers=dict(headers or self.headers))
            resp = _rq.urlopen(req, timeout=max(1.0, float(timeout)), context=ctx)
            return resp.read().decode("utf-8", "ignore")
        except Exception as e:
            self.log("urllib FAIL", url, repr(e)[:100])
            return ""

    def _http(self, url, timeout=None, budget=None, headers=None):
        """GET 文本，总耗时不超过 budget 秒（壳子 30s 同步等待内必须返回）：
        ① 壳子 fetch（requests）单次，连接/读超时按预算现切 ② 剩余预算够才走 urllib 兜底。
        不做 sleep 轮询重试。"""
        t0 = time.time()
        try:
            total = float(budget or timeout or 12.0)
            if total > 20.0:
                total = 20.0
            h = dict(self.headers)
            if headers:
                h.update(headers)

            left = total - (time.time() - t0)
            if left > 1.5:
                ct = max(1.0, min(3.5, left * 0.35))
                rt = max(1.5, min(6.5, left - ct - 0.4))
                try:
                    try:
                        rsp = self.fetch(url, headers=h, timeout=(ct, rt))
                    except TypeError:
                        rsp = self.fetch(url, headers=h, timeout=max(1.0, ct + rt))
                    txt = self._resp_text(rsp)
                    if txt:
                        return txt
                except Exception as e:
                    self.log("fetch FAIL", url, repr(e)[:90])

            left = total - (time.time() - t0)
            if left > 1.2:
                return self._urllib_get(url, timeout=left - 0.15, headers=h)
            return ""
        except Exception as e:
            self.log("http FAIL", url, repr(e)[:90])
            return ""

    # ================= 清洗 / 工具 =================
    def _fix_url(self, url):
        try:
            if not url:
                return ""
            u = str(url).strip().replace("\\/", "/").replace("&amp;", "&")
            if u.startswith("//"):
                return "https:" + u
            if u.startswith("http"):
                return u
            if u.startswith("/"):
                return self.site_url + u
            return urllib.parse.urljoin(self.site_url + "/", u)
        except Exception:
            return ""

    def _clean(self, s):
        try:
            if not s:
                return ""
            s = re.sub(r"<br\s*/?>", "\n", str(s), flags=re.I)
            s = re.sub(r"<[^>]+>", "", s)
            s = (s.replace("&nbsp;", " ").replace("\xa0", " ")
                 .replace("&amp;", "&").replace("&quot;", '"')
                 .replace("&#39;", "'").replace("&#x27;", "'")
                 .replace("&#34;", '"').replace("&lt;", "<").replace("&gt;", ">"))
            s = re.sub(r"[ \t\r\f\v]+", " ", s)
            s = re.sub(r"\n\s*\n+", "\n", s)
            return s.strip()
        except Exception:
            return ""

    def _text(self, html):
        """HTML → 带换行的纯文本（块级标签断行），用于详情页取字段/简介。"""
        try:
            s = html or ""
            s = re.sub(r'<script\b[\s\S]*?</script>', ' ', s, flags=re.I)
            s = re.sub(r'<style\b[\s\S]*?</style>', ' ', s, flags=re.I)
            s = re.sub(r'<(?:br\s*/?|/p|/div|/li|/h[1-6]|/tr|/dd|/dt|/td)\s*>', '\n', s, flags=re.I)
            return self._clean(s)
        except Exception:
            return ""

    # ================= 列表解析 =================
    def _list_region(self, html, home=False):
        """列表区：
        分类页 = 「最新XX」标题 → 分页「尾页」之前（避开顶部「XX推荐」位）；
        首页   = 页首 → 第一个「XX榜」标题之前（保留「大片推荐」，避开底部榜单）。"""
        if not html:
            return ""
        start = 0
        if not home:
            m = re.search(r'>\s*最新[^<>]{0,10}<', html)
            if m:
                start = m.start()
            else:
                starts = [x.start() for x in re.finditer(
                    r'(?:>|\s)最新[\u4e00-\u9fa5A-Za-z]{1,8}', html)]
                if starts:
                    start = starts[-1]
        seg = html[start:]
        pat = r'>\s*[^<>\s]{1,8}榜\s*<' if home else r'>\s*尾页\s*<'
        mm = re.search(pat, seg)
        if mm:
            seg = seg[:mm.start()]
        return seg

    def _is_name(self, s):
        try:
            if not s:
                return False
            s = s.strip()
            if not s or len(s) > 80:
                return False
            if s.isdigit():
                return False
            if s in _NAME_NOISE:
                return False
            if _RE_SCORE_TXT.match(s):
                return False
            return True
        except Exception:
            return False

    def _strip_rank(self, name, pool):
        """「1片名」式序号前缀：仅当去前缀后确为同页另一条片名时才剥离。"""
        try:
            m = re.match(r'^\s*\d{1,3}[.、]?\s*(.+)$', name or "")
            if not m:
                return name
            rest = m.group(1).strip()
            return rest if rest and rest in pool else name
        except Exception:
            return name

    def _parse_cards(self, html, home=False):
        seg = self._list_region(html, home=home)
        if not seg:
            return []
        anchors = _RE_ANCHOR.findall(seg)
        pool = set()
        for attrs, inner in anchors:
            if "/film/" not in (attrs or ""):
                continue
            t = self._clean(inner)
            if t and not _RE_SCORE_TXT.match(t):
                pool.add(t)

        found, order = {}, []
        for attrs, inner in anchors:
            mh = _RE_FILM_HREF.search(attrs or "")
            if not mh:
                continue
            en = mh.group(1)
            if is_adult(en):
                continue
            txt = self._clean(inner)
            mt = _RE_TITLE_ATTR.search(attrs or "")
            tattr = self._clean(mt.group(1)) if mt else ""
            pic = ""
            mp = _RE_IMG_ATTR.search(attrs or "")
            if mp:
                pic = mp.group(1)
            if not pic:
                mp = _RE_IMG_ATTR.search(inner or "")
                if mp:
                    pic = mp.group(1)

            c = found.get(en)
            if c is None:
                c = {"name": "", "pic": "", "remarks": ""}
                found[en] = c
                order.append(en)

            if pic and not c["pic"] and "load.gif" not in pic and not pic.startswith("data:"):
                c["pic"] = self._fix_url(pic)

            ms = _RE_SCORE_TXT.match(txt)
            if ms:
                if not c["remarks"]:
                    c["remarks"] = self._clean(ms.group(2))
            elif not c["name"]:
                for cand in (tattr, txt):
                    cand = self._strip_rank(cand, pool)
                    if self._is_name(cand):
                        c["name"] = cand[:100]
                        break

        out = []
        for en in order:
            c = found[en]
            if not c["name"]:
                continue
            out.append({
                "vod_id": "/film/%s.html" % en,
                "vod_name": c["name"],
                "vod_pic": c["pic"] or self.default_pic,
                "vod_remarks": c["remarks"],
                "vod_subtitle": "",
            })
        return out

    def _page_total(self, html):
        """总页数：尾页锚 /genre/<tid>-<N>.html → 文本「N/M」 → 1。"""
        try:
            html = html or ""
            m = _RE_TAIL_A.search(html) or _RE_TAIL_B.search(html)
            if m:
                return max(1, _atoi(m.group(1), 1))
            txt = self._clean(html[-6000:])
            for a, b in reversed(_RE_PAGER_NUM.findall(txt)):
                ia, ib = _atoi(a, 0), _atoi(b, 0)
                if ia >= 1 and ib >= ia:
                    return ib
        except Exception:
            pass
        return 1

    # ================= 契约方法 =================
    def _home_fetch(self, budget=None):
        """抓首页并解析卡片；成功才刷新 _home_cards（失败保留上次成功结果）。"""
        t0 = time.time()
        b = float(budget or HOME_BUDGET)
        html = self._http(self.site_url + "/", budget=b)
        cards = []
        if html:
            cards = self._parse_cards(html, home=True)
            if not cards:
                cards = self._parse_cards(html)
        left = b - (time.time() - t0)
        if not cards and html and left > 2.5:
            # 首页结构异常时用电影第一页兜底（站内「最新」同序），只能用剩余预算
            html2 = self._http("%s/filter/id/1.html" % self.site_url, budget=left)
            if html2:
                cards = self._parse_cards(html2)
        if cards:
            self._home_cards = cards
        self._home_ok = bool(cards)
        self._home_ts = time.time()
        return cards

    def homeContent(self, filter=False):
        try:
            self._ensure()
            cards = []
            try:
                cards = self._home_fetch()
            except Exception as e:
                self.log("home fetch FAIL", repr(e)[:90])
            fs = {}
            for c in CLASSES:
                fs[c["type_id"]] = FILTERS.get(c["type_id"], [])
            res = {"class": CLASSES, "filters": fs}
            if cards:
                # 壳子 SiteApi.homeContent：homeContent 的 list 与 homeVideoContent 的 list 二选一取非空；
                # 这里也带上首页卡片，任一返回为空首页都有片。
                res["list"] = cards[:60]
            return res
        except Exception as e:
            self.log("homeContent FAIL", repr(e)[:120])
            return {"class": CLASSES, "filters": {}}

    def homeVideoContent(self):
        try:
            self._ensure()
            fresh = (time.time() - float(getattr(self, "_home_ts", 0) or 0)) < 12.0
            if fresh and getattr(self, "_home_ok", False) and self._home_cards:
                cards = self._home_cards          # homeContent 刚取过，直接复用（零请求）
            else:
                cards = self._home_fetch(budget=(6.0 if fresh else HOME_BUDGET))
                if not cards:
                    cards = self._home_cards or []
            self.log("home -> %d" % len(cards))
            return {"list": (cards or [])[:60]}
        except Exception as e:
            self.log("homeVideoContent FAIL", repr(e)[:120])
            return {"list": []}

    def _ext_dict(self, extend):
        ext = extend
        if isinstance(ext, str):
            try:
                ext = json.loads(ext) if ext.strip() else {}
            except Exception:
                ext = {}
        if not isinstance(ext, dict):
            ext = {}
        out = {}
        for k, v in ext.items():
            if v is None:
                continue
            s = str(v).strip()
            if not s or s in ("全部", "全部筛选", "全部剧集"):
                continue
            out[str(k)] = s
        return out

    def _filter_url(self, tid, page, ext):
        q = lambda v: urllib.parse.quote(str(v))
        parts = []
        by = str(ext.get("by", "") or "")
        if by in ("time", "hits", "score"):
            parts.append("by/%s" % by)
        for k in ("area", "class", "lang", "letter"):
            v = str(ext.get(k, "") or "").strip()
            if v:
                parts.append("%s/%s" % (k, q(v)))
        url = "%s/filter/%sid/%s" % (self.site_url, ("/".join(parts) + "/") if parts else "", tid)
        year = str(ext.get("year", "") or "").strip()
        if re.match(r'^\d{4}$', year):
            url += "/year/%s" % year
        if page > 1:
            url += "/page/%d" % page
        return url + ".html"

    def categoryContent(self, tid, pg, filter, extend):
        try:
            self._ensure()
            ext = self._ext_dict(extend)
            page = max(1, min(_atoi(pg, 1) or 1, PAGE_CAP))
            tid = str(tid or "").strip() or "1"

            sub = str(ext.pop("sub", "") or "").strip()
            if sub.isdigit():
                tid = sub

            t0 = time.time()
            url = self._filter_url(tid, page, ext)
            html = self._http(url, budget=9.0)
            cards = self._parse_cards(html)
            if not cards and (time.time() - t0) < (CAT_BUDGET - 6.0):
                # 二次机会：无筛选时换站点认的等价地址 /filter/id/<tid>.html?page=N，
                # 有筛选时原地址再取一次；不 sleep 轮询
                if not ext:
                    alt = "%s/filter/id/%s.html%s" % (
                        self.site_url, tid, ("?page=%d" % page) if page > 1 else "")
                else:
                    alt = url
                html2 = self._http(alt, budget=max(3.0, CAT_BUDGET - (time.time() - t0)))
                cards2 = self._parse_cards(html2)
                if cards2:
                    cards, html = cards2, html2
            if len(cards) > PAGE_LIMIT:
                cards = cards[-PAGE_LIMIT:]

            total = self._page_total(html)
            pc = max(page, min(total, PAGE_CAP)) if cards else max(page, 1)
            self.log("cat tid=%s p=%d ext=%s -> %d/%d" % (tid, page, ext, len(cards), pc))
            return {"list": cards, "page": page, "pagecount": pc,
                    "limit": len(cards) or PAGE_LIMIT, "total": pc * PAGE_LIMIT}
        except Exception as e:
            self.log("categoryContent FAIL", repr(e)[:120])
            return {"list": [], "page": 1, "pagecount": 1, "limit": PAGE_LIMIT, "total": 0}

    def searchContent(self, key, quick, pg="1"):
        try:
            self._ensure()
            kw = str(key or "").strip()
            if not kw:
                return {"list": [], "page": 1, "pagecount": 1, "limit": 1, "total": 0}
            url = "%s/index.php/ajax/suggest?mid=1&wd=%s" % (
                self.site_url, urllib.parse.quote(kw))
            txt = self._http(url, budget=8.0)
            data = None
            try:
                data = json.loads(txt)
            except Exception:
                m0 = re.search(r'\{[\s\S]*\}', txt or "")
                if m0:
                    try:
                        data = json.loads(m0.group(0))
                    except Exception:
                        data = None
            cards, total = [], 0
            if isinstance(data, dict):
                total = _atoi(data.get("total"), 0)
                for it in (data.get("list") or []):
                    try:
                        vid = re.sub(r'\D', '', str(it.get("id") or ""))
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
                    except Exception:
                        continue
            self.log("search %s -> %d" % (kw, len(cards)))
            return {"list": cards, "page": 1, "pagecount": 1,
                    "limit": len(cards) or 20, "total": total or len(cards)}
        except Exception as e:
            self.log("searchContent FAIL", repr(e)[:120])
            return {"list": [], "page": 1, "pagecount": 1, "limit": 1, "total": 0}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ================= 详情 =================
    def detailContent(self, ids):
        try:
            self._ensure()
            return self._detail(ids)
        except Exception as e:
            self.log("detailContent FAIL", repr(e)[:150])
            return {"list": []}

    def _field(self, text, label, stops, maxlen=120):
        """取「标签：值」行的值，遇到 stops 任一关键词截断（同行多标签不串值）。"""
        try:
            m = re.search(label + r'\s*[:：]\s*([^\n]{0,160})', text)
            if not m:
                return ""
            v = m.group(1)
            cut = len(v)
            for st in stops:
                p = v.find(st)
                if p >= 0 and p < cut:
                    cut = p
            return self._clean(v[:cut])[:maxlen].strip(" /,，|")
        except Exception:
            return ""

    def _intro(self, html, text, lines):
        """简介正文：标题（剧情简介/故事脉络/…）后面到下一小节之前的所有段落，去重（截断版是全文前缀则弃短留长）。"""
        body_lines = []
        started = False
        for l in lines:
            if not started:
                hit = ""
                for lb in _INTRO_LABELS:
                    if l == lb or l.startswith(lb):
                        hit = lb
                        break
                if hit:
                    started = True
                    rest = l[len(hit):].strip(" :：")
                    if rest and rest not in _NAME_NOISE:
                        body_lines.append(rest)
                continue
            if any(l.startswith(s) for s in _INTRO_STOPS):
                break
            if l.startswith(("导演：", "导演:", "主演：", "主演:", "分类：", "分类:")):
                continue
            body_lines.append(l)

        def _key(x):
            return x.rstrip("。，、…．.!?！？;； ")
        paras = []  # [(原文, 去尾标点key)]
        for p in body_lines:
            p = p.strip()
            if len(p) < 2 or p in _NAME_NOISE:
                continue
            pk = _key(p)
            if len(pk) < 2:
                continue
            drop_old = []
            skip = False
            for q, qk in paras:
                if qk.startswith(pk):
                    skip = True
                    break
                if pk.startswith(qk):
                    drop_old.append((q, qk))
            if skip:
                continue
            if drop_old:
                paras = [x for x in paras if x not in drop_old]
            paras.append((p, pk))

        body = "\n".join(x[0] for x in paras).strip()
        if not body:
            # 兜底 1：顶部「简介：xxx」摘要行
            for l in lines:
                if l.startswith("简介：") or l.startswith("简介:"):
                    v = self._clean(l[3:].strip())
                    v = re.sub(r'\s*详情\s*$', '', v).strip()
                    if v:
                        body = v
                        break
        if not body:
            # 兜底 2：meta description
            mm = re.search(r'<meta[^>]*name\s*=\s*["\']description["\'][^>]*content\s*=\s*["\']([^"\']+)["\']', html or "", re.I)
            if mm:
                body = self._clean(mm.group(1))
        body = re.sub(r'如果您喜欢.*$', '', body).strip()
        return INTRO_PREFIX + ("\n" + body if body else "")

    def _detail(self, ids):
        if not ids:
            return {"list": []}
        first = ids[0] if isinstance(ids, (list, tuple)) else ids
        raw = str(first or "").strip()
        m = re.search(r'/film/([A-Za-z0-9]+)\.html', raw)
        en = m.group(1) if m else re.sub(r'[^A-Za-z0-9]', '', raw)
        if not en:
            return {"list": []}
        if is_adult(en):
            return {"list": []}
        if en.isdigit():
            en = en + "f"
        url = "%s/film/%s.html" % (self.site_url, en)
        html = self._http(url, budget=DETAIL_BUDGET)
        if not html:
            return {"list": []}
        text = self._text(html)
        lines = [l.strip() for l in text.split("\n") if l.strip()]

        # 片名
        name = ""
        mh = re.search(r'<h1\b[^>]*>([\s\S]{1,200}?)</h1>', html, re.I)
        if mh:
            name = self._clean(mh.group(1))
        if not name:
            mt = re.search(r'<title>([^<]*)</title>', html, re.I)
            if mt:
                t = self._clean(mt.group(1))
                mq = re.search(r'《([^》]+)》', t)
                name = mq.group(1) if mq else re.sub(r'\s*[-_|].*$', '', t)
        name = (name or en)[:100]

        # 元信息
        stops_all = ("分类", "地区", "年份", "主演", "导演", "编剧", "更新", "语言", "简介", "类型", "片长", "别名")
        vod_class = self._field(text, "分类", stops_all)
        area = self._field(text, "地区", stops_all)
        ym = re.search(r'年份\s*[:：]\s*(\d{4})', text)
        year = ym.group(1) if ym else ""
        lang = self._field(text, "语言", stops_all)
        actor = self._field(text, "主演", stops_all)
        director = self._field(text, "导演", stops_all)
        if actor:
            actor = re.sub(r'\s*[,，、]\s*', ', ', actor)
        if director:
            director = re.sub(r'\s*[,，、]\s*', ', ', director)

        # 更新/状态/日期（页面有两次「更新：」：先上传日期，后 状态/日期；状态与日期取同一行）
        state, date = "", ""
        m = re.search(r'更新\s*[:：]\s*([^\n/]{1,30}?)\s*/\s*(\d{4}-\d{2}-\d{2})', text)
        if m:
            st = self._clean(m.group(1))
            if st and not re.match(r'^\d{4}-\d{2}-\d{2}$', st):
                state, date = st, m.group(2)
        if not date:
            m2 = re.search(r'更新\s*[:：]\s*(\d{4}-\d{2}-\d{2})', text)
            if m2:
                date = m2.group(1)
        if not date:
            m3 = re.search(r'(\d{4}-\d{2}-\d{2})', text)
            if m3:
                date = m3.group(1)
        remarks = state or date
        subtitle = ("%s/%s" % (state, date)) if (state and date and state != date) else (state or date)

        # 评分（只在页头前段找，避免正文里的数字+推荐误命中）
        score = ""
        head = text[:1500]
        ms = re.search(r'(\d+(?:\.\d+)?)\s*(?:分)?\s*(?:还行|力荐|推荐|较差|很差|不错|一般)', head)
        if ms:
            score = ms.group(1)
            if score in ("0", "0.0", "0.00"):
                score = ""

        content = self._intro(html, text, lines)

        # 封面：og:image 优先，其次页面首图；占位 load.gif 不算
        pic = ""
        mo = re.search(r'<meta[^>]*property\s*=\s*["\']og:image["\'][^>]*content\s*=\s*["\']([^"\']+)["\']', html, re.I)
        if mo:
            pic = self._fix_url(mo.group(1))
        if (not pic) or ("load.gif" in pic):
            mp = re.search(r'<img\b[^>]*?(?:data-original|data-src|data-echo|src)\s*=\s*["\']([^"\']+)["\']', html, re.I)
            if mp:
                pic = self._fix_url(mp.group(1))
        if (not pic) or ("load.gif" in pic):
            pic = self.default_pic

        # 线路 + 选集：只取「播放地址」之后；tab 顺序即页面顺序
        play_seg = html
        mp0 = re.search(r'播放地址', html)
        if mp0:
            play_seg = html[mp0.start():]

        tabs, eps = [], {}
        for attrs, inner in _RE_ANCHOR.findall(play_seg):
            mhref = _RE_HREF_ATTR.search(attrs or "")
            if not mhref:
                continue
            href = mhref.group(1).replace("&amp;", "&")
            mtab = re.search(r'#(?:playlist|player)(\d+)', href)
            if mtab:
                sid = str(int(mtab.group(1)))
                nm = self._clean(inner)
                if nm and sid not in [x[0] for x in tabs]:
                    tabs.append((sid, nm))
                continue
            mep = re.search(r'/watch/([^/"#?]+)/(\d+)/(\d+)\.html', href)
            if mep:
                sid = str(int(mep.group(2)))
                nid = _atoi(mep.group(3), 0)
                nm = self._clean(inner)
                if nm in _NAME_NOISE:
                    nm = ""
                eps.setdefault(sid, []).append((nid, nm, self._fix_url(href.split("#")[0])))

        if not tabs:
            # 兜底：tab 头不是 <a href="#playlistN"> 时（如 data-target 写法）按文本再扫一遍
            for mt2 in re.finditer(r'#(?:playlist|player)(\d+)["\'][^>]*>\s*([^<>]{1,30}?)\s*<', play_seg):
                sid2 = str(int(mt2.group(1)))
                nm2 = self._clean(mt2.group(2))
                if nm2 and sid2 not in [x[0] for x in tabs]:
                    tabs.append((sid2, nm2))

        order = [sid for sid, _nm in tabs]
        for sid in eps:
            if sid not in order:
                order.append(sid)

        def _line(sid):
            items = eps.get(sid) or []
            if not items:
                return ""
            items = sorted(items, key=lambda x: x[0])
            best, seq = {}, []
            for nid, nm, u in items:
                if not u:
                    continue
                if u not in best:
                    best[u] = [nid, nm]
                    seq.append(u)
                elif nm and not best[u][1]:
                    best[u][1] = nm
            single = (len(seq) == 1)
            parts = []
            for u in seq:
                nid, nm = best[u]
                if not nm:
                    nm = "正片" if single else ("第%d集" % nid)
                nm = nm.replace("#", " ").replace("$", " ").strip()
                parts.append("%s$%s" % (nm, u))
            return "#".join(parts)

        play_from, play_url = [], []
        tab_name = dict(tabs)
        for sid in order:
            line = _line(sid)
            if not line:
                continue
            play_from.append(tab_name.get(sid) or ("线路%s" % sid))
            play_url.append(line)
        if not play_url:
            m1 = re.search(r'href\s*=\s*["\'](/watch/[^"\'#?]+/1/1\.html)["\']', html)
            if m1:
                play_from = ["线路1"]
                play_url = ["正片$" + self._fix_url(m1.group(1))]

        return {"list": [{
            "vod_id": "/film/%s.html" % en,
            "vod_name": name,
            "vod_pic": pic,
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

    # ================= 播放 =================
    def _norm(self, u):
        try:
            u = str(u or "").strip().strip('"\'')
            u = u.replace("\\/", "/").replace("&amp;", "&")
            if "\\u" in u:
                u = re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), u)
            if u.startswith("//"):
                u = "https:" + u
            return u
        except Exception:
            return ""

    def _is_media(self, u):
        try:
            p = urllib.parse.urlparse(u or "")
            path = (p.path or "").lower()
            if path.endswith((".m3u8", ".mp4", ".flv", ".mkv")):
                return True
            if "m3u8" in (p.query or "").lower():
                return True
        except Exception:
            pass
        return False

    def _decode(self, raw, enc):
        u = self._norm(raw)
        try:
            e = str(enc)
        except Exception:
            e = "0"
        if e in ("1", "2") and u:
            cands = []
            try:
                s = urllib.parse.unquote(u)
                if e == "2":
                    import base64
                    pad = "=" * (-len(s) % 4)
                    cands.append(base64.b64decode(s + pad).decode("utf-8", "ignore"))
                cands.append(s)
            except Exception:
                pass
            for c in cands:
                c = self._norm(c)
                if c.startswith("http") or ".m3u8" in c or ".mp4" in c:
                    return c
        return u

    def _unwrap(self, u):
        """中转页参数里带真实地址：xxx?url=https://.../index.m3u8"""
        try:
            q = urllib.parse.urlparse(u or "").query
            if "url=" in (q or ""):
                inner = urllib.parse.parse_qs(q).get("url", [""])[0]
                inner = self._decode(inner, 0)
                if inner.startswith("http"):
                    return self._norm(inner)
        except Exception:
            pass
        return ""

    def _json_objs(self, html, name):
        """取 name={...} 的平衡大括号 JSON 串（可含嵌套 vod_data，非贪婪正则会截断）。"""
        res = []
        try:
            idx, n = 0, len(html)
            while True:
                i = html.find(name, idx)
                if i < 0:
                    break
                idx = i + len(name)
                j = html.find("{", idx)
                if j < 0 or j - idx > 40:
                    continue
                depth, k, in_str, esc = 0, j, False, False
                while k < n:
                    ch = html[k]
                    if in_str:
                        if esc:
                            esc = False
                        elif ch == "\\":
                            esc = True
                        elif ch == '"':
                            in_str = False
                    else:
                        if ch == '"':
                            in_str = True
                        elif ch == "{":
                            depth += 1
                        elif ch == "}":
                            depth -= 1
                            if depth == 0:
                                break
                    k += 1
                if depth == 0 and k < n:
                    res.append(html[j:k + 1])
                    idx = k + 1
        except Exception:
            pass
        return res

    def _candidates(self, html):
        out = []
        if not html:
            return out
        # ① MacCMS 标准 player_aaaa
        for blob in self._json_objs(html, "player_aaaa"):
            data = None
            try:
                data = json.loads(blob)
            except Exception:
                data = None
            if isinstance(data, dict):
                enc = data.get("encrypt", 0)
                for key in ("url", "url2"):
                    u = data.get(key) or ""
                    if u:
                        out.append(self._decode(u, enc))
            else:
                mu = re.search(r'["\']url["\']\s*:\s*["\']([^"\']+)["\']', blob)
                if mu:
                    out.append(self._decode(mu.group(1), 0))
        # ② 页面里其它内联 JSON 的 url 字段（含 m3u8/mp4 的）
        for mj in re.finditer(r'["\']url["\']\s*:\s*["\']([^"\']{6,600})["\']', html):
            v = mj.group(1)
            if "m3u8" in v or "mp4" in v:
                out.append(self._decode(v, 0))
        # ③ iframe ④ video/source ⑤ data-*
        for mi in re.finditer(r'<iframe\b[^>]*?src\s*=\s*["\']([^"\']+)["\']', html, re.I):
            out.append(mi.group(1))
        for mv in re.finditer(r'<(?:video|source)\b[^>]*?src\s*=\s*["\']([^"\']+)["\']', html, re.I):
            out.append(mv.group(1))
        for ma in re.finditer(r'data-(?:video|url|play|src)\s*=\s*["\']([^"\']{8,600})["\']', html, re.I):
            out.append(ma.group(1))
        # ⑥ 明文字面直链
        for md in re.finditer(r'https?://[^\s"\'<>\\]+?\.(?:m3u8|mp4)[^\s"\'<>\\]*', html, re.I):
            out.append(md.group(0))
        seen, res = set(), []
        for u in out:
            u = self._norm(u)
            if u and u not in seen:
                seen.add(u)
                res.append(u)
        return res

    def _resolve(self, html, base_url, depth):
        embed = ""
        for cand in self._candidates(html):
            u = self._fix_url(cand)
            inner = self._unwrap(u)
            if inner:
                u = inner
            if self._is_media(u):
                return u, embed
            if (not embed) and u.startswith("http") and u != base_url:
                embed = u
                if depth < 1:
                    sub_html = self._http(u, budget=6.0)
                    sub, _e = self._resolve(sub_html, u, depth + 1)
                    if sub:
                        return sub, embed
        return "", embed

    def playerContent(self, flag, id, vipFlags):
        try:
            self._ensure()
            raw = str(id or "").strip()
            if not raw:
                return {"parse": 1, "playUrl": "", "url": "",
                        "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
            play_page = raw if raw.startswith("http") else self._fix_url(raw)
            now = int(time.time())
            hit = self._play_cache.get(play_page)
            if hit and now - hit[0] < 600:
                return hit[1]
            html = self._http(play_page, budget=PLAY_BUDGET)
            url, embed = self._resolve(html, play_page, 0)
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
            self.log("playerContent FAIL", repr(e)[:150])
            try:
                return {"parse": 1, "playUrl": "", "url": id or "",
                        "header": {"User-Agent": UA, "Referer": self.site_url + "/"}}
            except Exception:
                return {"parse": 1, "playUrl": "", "url": "",
                        "header": {"User-Agent": UA, "Referer": HOST + "/"}}

    # ================= 其余契约 =================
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
            if "%" in url:
                url = urllib.parse.unquote(url)
            url = self._fix_url(url)
            rsp = self.fetch(url, headers={"User-Agent": UA,
                                           "Referer": self.site_url + "/"}, timeout=15)
            content = getattr(rsp, "content", b"") or b""
            ctype = "image/jpeg"
            try:
                ctype = dict(getattr(rsp, "headers", {}) or {}).get("Content-Type", "image/jpeg")
            except Exception:
                ctype = "image/jpeg"
            if not str(ctype).startswith("image/"):
                ctype = "image/jpeg"
            return [200, ctype, content, ""]
        except Exception:
            return [200, "image/jpeg", b"", ""]

    def isVideoFormat(self, url):
        return ".m3u8" in str(url or "") or ".mp4" in str(url or "") or str(url or "").startswith("http")

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def close(self):
        self.destroy()
