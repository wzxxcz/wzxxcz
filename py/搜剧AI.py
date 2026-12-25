# coding=utf-8
"""
搜剧AI souju.ai | TVBox Python 爬虫 
关键:
  - SPA + 签名 JSON API: 前端公开 HMAC-SHA256 签名密钥, 每发一发现算 timestamp/nonce/signature
  - 匿名即可读分类/筛选/分页/搜索/详情/剧集与 20 条真实 m3u8 线路, 零缓存零快照, 网站一更新即同步
  - 自动建立站点官方免验证码游客会话 POST /v1/users/anonymous(每日词元配额),
    不伪造账号/不绕付费; 线路严格按网站 line_options 原序全量输出,
    源站测试线路 404 时自动顺延到同片下一条可用线路, master m3u8 跟最高带宽子清单, parse=0
  - 简介添加指定前缀
  - 成人/伦理精准过滤: 仅按片名词表剔除, 不误杀正常影片
"""
import re
import sys
import json
import time
import hmac
import hashlib
import secrets
import uuid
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
            method = kw.pop('method', 'GET')
            data = kw.pop('data', None)
            r = self._sess.request(method, url, headers=headers, data=data,
                                   timeout=timeout, **kw)
            r.encoding = 'utf-8'
            return r

        def log(self, *a, **kw):
            try:
                print("[souju]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = "https://souju.ai"
SITE_HOST = "souju.ai"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
# 前端公开包内签名密钥 (movie-card-runtime), 仅用于复现公开匿名客户端协议
SIGN_SECRET = "f39d73aa7a6426203cdee1ef17b31d3b7ea8c23f4c59c62a3a8aa0f39ee5e79d"
CLIENT_NAME = "movie-search-frontend"
CLIENT_VERSION = "1.0.0"
BUILD_VERSION = "aimovie-v2026.12.23.2-stability-tv-0dbfbae63cd0-web"
PROTOCOL_VERSION = "2026-07-05.library-v2.playback-v1"
INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"
DEFAULT_PIC = "https://static.souju29.com/assets/app-icon-512.png"
LIMIT = 20

# 成人/伦理精准过滤词表(仅作用于片名, 与前46座同一口径)
_ADULT_WORDS = (
    "成人", "伦理片", "伦理电影", "伦理剧", "情色", "色情", "三级片", "艳情", "情欲",
    "性爱", "性欲", "裸体", "全裸", "乱伦", "人妻", "巨乳", "艳照",
    "裸聊", "限制级", "18禁", "十八禁", "成人向", "未删减", "淫", "奸", "嫖", "猥",
)

# 网站可浏览片库分类(严格取 bootstrap.catalogs 的 kind; recommend/updates 为 AI/首页频道)
CHANNEL_NAMES = {
    "series": "电视剧",
    "movie": "电影",
    "anime": "动漫",
    "variety": "综艺",
    "short_drama": "短剧",
    "documentary": "纪录片",
    "sports": "体育",
}
CATALOG_KINDS = ("movie", "series", "anime", "variety", "short_drama")


def _adult(title):
    t = str(title or "")
    return any(w in t for w in _ADULT_WORDS)


def _q(params):
    # 保留网站参数顺序, 中文百分号编码(与签名串严格一致)
    return urllib.parse.urlencode(
        [(k, v) for k, v in params.items() if v is not None and str(v) != ""],
        quote_via=urllib.parse.quote, safe="")


class Spider(_BaseSpider):
    def __init__(self):
        super(Spider, self).__init__()
        self.headers = {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Origin": HOST,
            "Referer": HOST + "/",
            "X-AI-Movie-Site-Host": SITE_HOST,
            "x-ai-movie-client-name": CLIENT_NAME,
            "x-ai-movie-client-version": CLIENT_VERSION,
            "x-ai-movie-build-version": BUILD_VERSION,
            "x-ai-movie-protocol-version": PROTOCOL_VERSION,
        }
        self.classes = [{"type_id": k, "type_name": CHANNEL_NAMES[k]}
                        for k in CATALOG_KINDS]
        self.filters = {}
        self._guest_ready = False

    # ---------- 签名与请求 ----------
    def _signed_headers(self, method, path):
        ts = str(int(time.time() * 1000))
        nonce = secrets.token_hex(16)
        msg = "%s\n%s\n%s\n%s" % (method.upper(), path, ts, nonce)
        sig = hmac.new(SIGN_SECRET.encode("utf-8"), msg.encode("utf-8"),
                       hashlib.sha256).hexdigest()
        h = dict(self.headers)
        h["x-ai-movie-timestamp"] = ts
        h["x-ai-movie-nonce"] = nonce
        h["x-ai-movie-signature"] = sig
        return h

    def _ensure_session(self):
        # 站点官方公开通道: 免验证码建立游客会话(每日词元配额), 非伪造登录态
        if self._guest_ready:
            return
        self._guest_ready = True
        try:
            self._request("/v1/users/anonymous", "POST",
                          {"anonymous_id": "web_" + str(uuid.uuid4())}, 10)
        except Exception:
            pass

    def _request(self, path, method="GET", body=None, timeout=15):
        # path 必须已百分号编码, 签名串与真实请求 URL 完全一致
        # 只用壳子统一网络口 self.fetch(), 绝不直接摸 _sess(真机 Spider 无此属性)
        def _send():
            h = self._signed_headers(method, path)
            kw = {"headers": h, "timeout": timeout}
            if body is not None:
                h["Content-Type"] = "application/json"
                kw["method"] = "POST"
                kw["data"] = json.dumps(body, ensure_ascii=False).encode("utf-8")
            r = self.fetch(HOST + path, **kw)
            code = int(getattr(r, "status_code", 200) or 200)
            txt = getattr(r, "text", "") or ""
            if code == 200 and txt:
                try:
                    return json.loads(txt)
                except Exception:
                    return None
            return ("HTTP", code)

        for attempt in (0, 1):
            try:
                out = _send()
                if not isinstance(out, tuple):
                    return out
                code = out[1]
                if code == 401 and not self._guest_ready and \
                        "/v1/users/anonymous" not in path:
                    # 遇登录门槛则建官方游客会话并即刻重签补发
                    self._ensure_session()
                    out = _send()
                    if not isinstance(out, tuple):
                        return out
                if code in (401, 403, 404, 400):
                    return None
            except Exception as e:
                if attempt:
                    self.log("api %s %s: %s" % (method, path[:90], e))
            if attempt == 0:
                # 瞬时抖动/限流轻退避, 一发补枪, 不影响实时性
                time.sleep(0.15)
        return None

    def _bootstrap(self):
        return self._request("/v1/runtime/bootstrap")

    def _browse(self, params):
        return self._request("/v1/browse/catalog?" + _q(params))

    def _detail(self, vid):
        return self._request("/v1/catalog/" + urllib.parse.quote(vid, safe=""))

    def _episodes(self, vid, offset, limit=48):
        p = _q({"offset": offset, "limit": limit})
        return self._request("/v1/catalog/%s/episodes?%s" % (
            urllib.parse.quote(vid, safe=""), p))

    def _resolve(self, token):
        return self._request("/v1/playback/resolve/" + urllib.parse.quote(token, safe=""))

    def _resolve_line(self, ticket):
        r = self._request("/v1/playback/resolve-line?view=compact", "POST",
                          {"ticket": ticket})
        if r is None and not self._guest_ready:
            # 未建会话时先走站点官方游客通道再解析一次; 会话已建则 404 零重试
            self._ensure_session()
            r = self._request("/v1/playback/resolve-line?view=compact", "POST",
                              {"ticket": ticket})
        return r

    def _resolve_selected(self, token, line):
        # 复现前端 Ri(): 带选中线路的完整 selection 参数请求服务端解析,
        # 官方 parse 线路由服务端在会话+词元下解析出明文 m3u8
        p = {"line": line.get("playback_source_id") or line.get("id") or "",
             "provider_id": line.get("provider_id") or "",
             "play_from": line.get("play_from") or "",
             "source_vod_id": line.get("source_vod_id") or "",
             "view": "compact"}
        return self._request("/v1/playback/resolve/%s?%s" % (
            urllib.parse.quote(token, safe=""), _q(p)))

    # ---------- 筛选面板: 逐字取自网站 bootstrap, 实时现抓 ----------
    def _build_filters(self, boot):
        out = {}
        if not boot:
            return out
        cu = boot.get("catalog_ui") or {}
        for cat in cu.get("catalogs") or []:
            kind = cat.get("kind")
            rows = []
            for row in cat.get("rows") or []:
                vals = [{"n": row.get("all_label") or "全部", "v": ""}]
                for op in row.get("options") or []:
                    if op.get("enabled") is False:
                        continue
                    vals.append({"n": op.get("label") or op.get("key") or "",
                                 "v": _q(op.get("params") or {})})
                if len(vals) > 1:
                    rows.append({"key": row.get("key"),
                                 "name": row.get("label") or row.get("key"),
                                 "value": vals})
            out[kind] = rows
        return out

    def _classify(self, boot):
        cu = (boot or {}).get("catalog_ui") or {}
        ch = cu.get("channels") or []
        kinds = set(c.get("kind") for c in (cu.get("catalogs") or []))
        if ch and kinds:
            self.classes = [{"type_id": c["key"],
                             "type_name": c.get("label") or CHANNEL_NAMES.get(c["key"], c["key"])}
                            for c in ch if c.get("key") in kinds]

    def init(self, extend=""):
        try:
            ext = json.loads(extend) if isinstance(extend, str) and extend else {}
        except Exception:
            ext = {}
        if isinstance(extend, dict):
            ext = extend
        self.extend = ext if isinstance(ext, dict) else {}
        try:
            boot = self._bootstrap()
        except Exception as e:
            self.log("init bootstrap: %s" % e)
            boot = None
        if boot:
            self._classify(boot)
            self.filters = self._build_filters(boot)
        return {"key": "souju", "name": "搜剧AI", "type": 3, "api": "py",
                "searchable": 1, "quickSearch": 1, "filterable": 1,
                "ext": "py/souju.py"}

    # ---------- 卡片 ----------
    def _card(self, c):
        title = c.get("title") or c.get("normalized_title") or ""
        if _adult(title):
            return None
        note = c.get("remarks") or ""
        if not note and c.get("episode_progress_text"):
            note = c["episode_progress_text"]
        if not note and c.get("year"):
            note = str(c["year"])
        return {
            "vod_id": c.get("id") or c.get("variant_id") or "",
            "vod_name": title,
            "vod_pic": c.get("poster_url") or DEFAULT_PIC,
            "vod_remarks": note,
        }

    def _cards(self, data):
        out = []
        for c in (data or {}).get("cards") or []:
            v = self._card(c)
            if v and v["vod_id"]:
                out.append(v)
        return out

    def homeContent(self, filter=False):
        # 与已盖章 PY 完全一致的壳子约定: filter 为真返回 class+filters, 否则返回 class
        if filter:
            boot = self._bootstrap()
            if boot:
                self.filters = self._build_filters(boot)
                self._classify(boot)
            return {"class": self.classes, "filters": self.filters}
        return {"class": self.classes}

    def homeVideoContent(self):
        try:
            feed = self._request("/v1/feed/home")
        except Exception:
            feed = None
        vlist = []
        for sec in (feed or {}).get("sections") or []:
            for c in sec.get("cards") or []:
                v = self._card(c)
                if v and v["vod_id"]:
                    vlist.append(v)
            if len(vlist) >= 20:
                break
        return {"list": vlist[:20]}

    def categoryContent(self, tid, pg, filter, extend):
        page = max(1, int(pg or 1))
        params = {"kind": tid, "page": page, "limit": LIMIT}
        if isinstance(extend, str):
            try:
                extend = json.loads(extend) if extend else {}
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        for k, v in extend.items():
            v = str(v or "").strip()
            if not v:
                continue
            # 筛选选项 v 为该行 params 的 query 串, 直接展开; 也兼容单值传入
            if "=" in v or "%3D" in v.upper():
                for pk, pv in urllib.parse.parse_qsl(v, keep_blank_values=False):
                    if pv:
                        params[pk] = pv
            else:
                params[k] = v
        try:
            data = self._browse(params)
        except Exception as e:
            self.log("category %s p%s: %s" % (tid, page, e))
            data = None
        vlist = self._cards(data)
        pag = (data or {}).get("pagination") or {}
        total = int(pag.get("total") or len(vlist))
        limit = int(pag.get("limit") or LIMIT)
        pagecount = (total + limit - 1) // limit if total > 0 else 1
        return {"list": vlist, "page": int(pag.get("page") or page),
                "pagecount": max(1, pagecount), "limit": limit, "total": total}

    def searchContent(self, key, quick, pg="1"):
        # 壳子标准顺序 (key, quick, pg), 与已盖章 PY 一致
        page = max(1, int(pg or 1))
        try:
            data = self._browse({"q": str(key or "").strip(),
                                 "page": page, "limit": LIMIT})
        except Exception as e:
            self.log("search: %s" % e)
            data = None
        vlist = self._cards(data)
        pag = (data or {}).get("pagination") or {}
        total = int(pag.get("total") or len(vlist))
        limit = int(pag.get("limit") or LIMIT)
        return {"list": vlist, "page": int(pag.get("page") or page),
                "pagecount": max(1, (total + limit - 1) // limit),
                "limit": limit, "total": total}

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ---------- 详情 ----------
    def _all_episodes(self, det):
        eps = list(det.get("episodes") or [])
        pag = det.get("episode_pagination") or {}
        limit = int(pag.get("limit") or 48)
        total = int(pag.get("total_count") or len(eps))
        offset = len(eps)
        while pag.get("has_more") and offset < total and offset < 2000:
            d = self._episodes(det.get("id") or det.get("variant_id"), offset, limit)
            if not d:
                break
            more = d.get("episodes") or []
            if not more:
                break
            eps.extend(more)
            pag = d.get("episode_pagination") or {}
            offset = int(pag.get("offset") or (offset + len(more)))
            total = int(pag.get("total_count") or total)
        return [e for e in eps if e.get("token")]

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vid = str(ids[0])
        det = self._detail(vid)
        if not det:
            return {"list": []}

        eps = self._all_episodes(det)
        lines = []
        if eps:
            res = self._resolve(eps[0]["token"])
            if res:
                lines = [l for l in (res.get("line_options") or [])
                         if (l.get("url") or "").startswith("http")
                         or (l.get("url") or "").startswith("resolve://")]
        play_from = []
        play_url = []
        for l in lines:
            lid = l.get("playback_source_id") or l.get("id") or ""
            name = l.get("display_label") or l.get("label") or l.get("provider_name") or lid
            items = []
            for idx, ep in enumerate(eps, 1):
                etitle = ep.get("display_name") or ep.get("title") or ("第%d集" % idx)
                etitle = re.sub(r"[$#]", " ", str(etitle))
                items.append("%s$%s|%s|%s" % (etitle, ep["token"], lid, name))
            if items:
                play_from.append(name)
                play_url.append("#".join(items))

        desc = str(det.get("description") or "").strip()
        content = INTRO_PREFIX + ("\n" + desc if desc else "")
        genres = det.get("genres") or []
        typ = ",".join(str(g) for g in genres)
        note = det.get("remarks") or det.get("episode_progress_text") or ""
        sub = note or (" ".join(str(x) for x in (
            det.get("year"), det.get("area"), typ) if x)).strip()
        update = str(det.get("recent_update") or det.get("updated_at") or "")
        return {"list": [{
            "vod_id": det.get("id") or vid,
            "vod_name": det.get("title") or "",
            "vod_pic": det.get("poster_url") or DEFAULT_PIC,
            "vod_content": content,
            "vod_sub": sub,
            "vod_actor": ",".join(det.get("actors") or []),
            "vod_director": ",".join(det.get("directors") or []),
            "vod_year": str(det.get("year") or ""),
            "vod_area": str(det.get("area") or ""),
            "vod_type": typ,
            "vod_class": typ,
            "vod_lang": str(det.get("language") or ""),
            "vod_score": "",
            "vod_update": update,
            "vod_remarks": note or sub,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }]}

    # ---------- 播放 ----------
    def _resolve_master(self, url):
        try:
            h = {"User-Agent": UA}
            r = self.fetch(url, headers=h, timeout=12)
            txt = getattr(r, "text", "") or ""
            if "#EXT-X-STREAM-INF" not in txt:
                return url
            best = -1
            best_url = ""
            lines = [x.strip() for x in txt.splitlines() if x.strip()]
            for i, ln in enumerate(lines):
                if not ln.startswith("#EXT-X-STREAM-INF"):
                    continue
                m = re.search(r"BANDWIDTH\s*=\s*(\d+)", ln)
                bw = int(m.group(1)) if m else 0
                for nxt in lines[i + 1:]:
                    if nxt.startswith("#"):
                        break
                    if bw > best:
                        best = bw
                        best_url = urllib.parse.urljoin(url, nxt)
                    break
            return best_url or url
        except Exception:
            return url

    def playerContent(self, flag, id, vipFlags):
        parts = str(id or "").split("|")
        if len(parts) < 2:
            return {"parse": 0, "url": "", "playUrl": ""}
        token, lid = parts[0], parts[1]
        res = self._resolve(token)
        if not res:
            return {"parse": 0, "url": "", "playUrl": ""}
        opts = res.get("line_options") or []
        idx = 0
        for i, l in enumerate(opts):
            if (l.get("playback_source_id") or l.get("id")) == lid:
                idx = i
                break
        url = ""
        # 从用户所选线路起按网站原序顺延; 解析类线路先按网站 selection 协议请求服务端解析,
        # 会话+词元下拿到真实 m3u8; 源站测试线路失效时自动落到同片下一条可用线路
        for l in opts[idx:] + opts[:idx]:
            u = str(l.get("url") or "")
            lid_i = l.get("playback_source_id") or l.get("id") or ""
            if not u.startswith("http"):
                sel = self._resolve_selected(token, l)
                if sel:
                    for ll in (sel.get("line_options") or []):
                        if (ll.get("playback_source_id") or ll.get("id")) == lid_i:
                            cand = str(ll.get("url") or "")
                            if cand.startswith("http"):
                                u = cand
                            break
                if not u.startswith("http") and (
                        u.startswith("resolve://") or l.get("url_kind") == "resolve_ticket"):
                    ticket = u[len("resolve://"):] if u.startswith("resolve://") else u
                    rr = self._resolve_line(ticket)
                    if rr:
                        line = rr.get("line") or {}
                        url = str(line.get("url") or rr.get("url") or "")
                else:
                    url = u if u.startswith("http") else ""
            else:
                url = u
            if url:
                break
        if url and ".m3u8" in url.lower():
            url = self._resolve_master(url)
        return {"parse": 0, "playUrl": "", "url": url,
                "header": {"User-Agent": UA}}

    def localProxy(self, param):
        return [200, "application/octet-stream", ""]

    def destroy(self):
        try:
            if hasattr(self, "_session") and self._session is not None:
                self._session.close()
        except Exception:
            pass
