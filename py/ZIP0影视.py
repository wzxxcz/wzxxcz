# coding=utf-8
"""
ZIP0 在线影视搜索与播放 | TVBox Python 爬虫 
站点: https://zip0.com/  (TanStack Start SSR + 10 条公开片库线路聚合)

关键:
  - 分类页 /category/{tid}?area=&year=&sort=&page= SSR 直出完整聚合卡片, 与网站逐字同序
  - 搜索与同片替代线路复刻网站 serverFn (/_serverFn/<id>?payload=<devalue>),
    头带 x-tsr-serverfn / Origin / Sec-Fetch-Site: same-origin, 零额外鉴权
  - 播放页 /watch?source=&id=&episode= SSR 直出真实 m3u8, parse:0 原链直出秒播
  - 简介统一加 INTRO_PREFIX; 成人/伦理黑名单 + 白名单防误杀
  - 全链路零缓存零快照: 网站一更新, 影片数/筛选数/线路/播放即时跟随
"""
import re
import sys
import json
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
                    pool_connections=16, pool_maxsize=16, max_retries=0)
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
                print('[zip0]', *a)
            except Exception:
                pass

    Spider = _BaseSpider


HOST = 'https://zip0.com'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
INTRO_PREFIX = '🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！'
DEFAULT_PIC = HOST + '/favicon.svg'

# 网站导航「影视」下拉逐字顺序
CLASSES = [
    {'type_id': 'movie',       'type_name': '电影'},
    {'type_id': 'short',       'type_name': '短剧'},
    {'type_id': 'tv',          'type_name': '电视剧'},
    {'type_id': 'variety',     'type_name': '综艺'},
    {'type_id': 'documentary', 'type_name': '纪录片'},
    {'type_id': 'sports',      'type_name': '体育'},
]

# 网站 10 条片库线路 (sourceCatalog, 静态打底, 分类页现抓刷新)
SOURCE_CATALOG = [
    {'source': 'dyttzy', 'sourceName': '线路 1'},
    {'source': 'ruyi',   'sourceName': '线路 2'},
    {'source': 'bfzy',   'sourceName': '线路 3'},
    {'source': 'ffzy',   'sourceName': '线路 4'},
    {'source': 'zy360',  'sourceName': '线路 5'},
    {'source': 'jisu',   'sourceName': '线路 6'},
    {'source': 'mdzy',   'sourceName': '线路 7'},
    {'source': 'zuid',   'sourceName': '线路 8'},
    {'source': 'ikun',   'sourceName': '线路 9'},
    {'source': 'lzi',    'sourceName': '线路 10'},
]

# 筛选行逐字抄自 VideoResultsPage / category._category (分类页隐藏 type 行)
_AREA_OPTS = [
    {'n': '全部地区', 'v': 'all'},
    {'n': '大陆', 'v': 'mainland'},
    {'n': '香港', 'v': 'hong-kong'},
    {'n': '台湾', 'v': 'taiwan'},
    {'n': '日本', 'v': 'japan'},
    {'n': '韩国', 'v': 'korea'},
    {'n': '欧美', 'v': 'western'},
    {'n': '泰国', 'v': 'thailand'},
    {'n': '印度', 'v': 'india'},
    {'n': '其他', 'v': 'other'},
]
_YEAR_OPTS = [
    {'n': '全部年份', 'v': 'all'},
    {'n': '今年', 'v': 'current'},
    {'n': '去年', 'v': 'last'},
    {'n': '2020–2024', 'v': 'recent'},
    {'n': '2010 年代', 'v': '2010s'},
    {'n': '2000 年代', 'v': '2000s'},
    {'n': '90 年代', 'v': '1990s'},
    {'n': '更早', 'v': 'older'},
]
_SORT_OPTS = [
    {'n': '最近更新', 'v': 'updated'},
    {'n': '评分最高', 'v': 'score'},
]
_TYPE_OPTS = [
    {'n': '全部类型', 'v': 'all'},
    {'n': '电影', 'v': 'movie'},
    {'n': '电视剧', 'v': 'tv'},
    {'n': '综艺', 'v': 'variety'},
    {'n': '动漫', 'v': 'anime'},
    {'n': '短剧', 'v': 'short'},
    {'n': '纪录片', 'v': 'documentary'},
    {'n': '体育', 'v': 'sports'},
    {'n': '其他', 'v': 'other'},
]

FILTERS = {}
for _c in CLASSES:
    FILTERS[_c['type_id']] = [
        {'key': 'area', 'name': '地区', 'value': list(_AREA_OPTS)},
        {'key': 'year', 'name': '年份', 'value': list(_YEAR_OPTS)},
        {'key': 'sort', 'name': '排序', 'value': list(_SORT_OPTS)},
    ]

# 网站 serverFn 标识 (与前端 video.functions 产物逐字节一致)
_SFN_SEARCH = '924908a6328d92c97055b1d048defe7b4f8102dee6907ac36be30470204c7535'
_SFN_ALT = 'a406c5547c83f4497d0bfc2c25bba7383721c724b5b695d7fe56f3f6e22e7710'

# 成人/伦理强黑名单 + 白名单防误杀 (成长记/成人礼/伦理学等正常片)
_ADULT_WORDS = [
    '成人片', '色情', '三级片', '情色', '艳情', '裸体', '性爱', '性交', '乱伦',
    '成人电影', '成人动画', '成人Video', '成人视频', '情欲', '春药', '嫖', '妓',
    '成人向', '限制级', '18禁', '十八禁', 'AV女优', '作爱', '做爱', '射精',
    '伦理片', '伦理电影', '伦理剧', '不伦', '人妻', '熟女', '巨乳', '美腿',
]
_ADULT_WHITE = ['成长记', '成人礼', '伦理学', '伦理课', '青少年', '教育', '纪录片', '医学']

# ===================== 正则 =====================
_RE_CARD_BLOCK = re.compile(r'<article class="video-card">([\s\S]*?)</article>', re.I)
_RE_CARD_HREF = re.compile(r'<a[^>]*href="([^"]+)"[^>]*class="video-card__poster-link"', re.I)
_RE_CARD_TITLE = re.compile(r'<a[^>]*class="video-card__title"[^>]*>([\s\S]*?)</a>', re.I)
_RE_CARD_IMG = re.compile(r'<img[^>]*?src="([^"]+)"', re.I)
_RE_CARD_REMARKS = re.compile(r'<span class="video-card__remarks">([\s\S]*?)</span>', re.I)
_RE_CARD_META = re.compile(r'<div class="video-card__meta">([\s\S]*?)</div>', re.I)
_RE_FOUND = re.compile(r'找到\s*(?:<!-- -->)?\s*(\d+)\s*(?:<!-- -->)?\s*个结果')
_RE_PAGE_NO = re.compile(r'第\s*(?:<!-- -->)?\s*(\d+)\s*(?:<!-- -->)?\s*页')
_RE_NEXT_BTN = re.compile(r'<button([^>]*)>下一页', re.I)
_RE_SOURCE = re.compile(r'\{source:"([^"]+)",sourceName:"([^"]+)"\}')
_RE_EPISODE = re.compile(r'\{name:"((?:[^"\\]|\\.)*)",url:"((?:[^"\\]|\\.)*)"\}')
_RE_EPISODES_SEG = re.compile(r'episodes:\$R\[\d+\]=\[([\s\S]*?)\],(?:ssr:!0|sourceHealth|completedSources)')
_RE_NOW_H1 = re.compile(r'<div class="now-playing__summary">[\s\S]*?<h1>([\s\S]*?)</h1>\s*<p>([\s\S]*?)</p>', re.I)
_RE_DETAIL_POSTER = re.compile(r'<div class="detail-poster">[\s\S]*?<img[^>]*src="([^"]+)"', re.I)
_RE_DETAIL_FACTS = re.compile(r'<div class="detail-facts">([\s\S]*?)</div>', re.I)
_RE_DETAIL_DESC = re.compile(r'<div class="detail-copy">[\s\S]*?<p>([\s\S]*?)</p>', re.I)
_RE_DT_DD = re.compile(r'<dt>([^<]+)</dt>\s*<dd>([\s\S]*?)</dd>', re.I)
_RE_WATCH_Q = re.compile(r'[?&]source=([^&]+)&id=([^&]+)', re.I)
_RE_EP_NO = re.compile(r'[?&]episode=(\d+)')


class Spider(Spider):

    def getName(self):
        return 'ZIP0'

    def init(self, extend=''):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        self.site_url = (self.extend.get('site') or HOST).rstrip('/')
        self.headers = {
            'User-Agent': UA,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Cache-Control': 'no-cache',
            'Pragma': 'no-cache',
            'Referer': self.site_url + '/',
        }
        self._source_catalog = list(SOURCE_CATALOG)
        self.log('init: site=%s' % self.site_url)

    # -------- 底层请求: 三通道反 TLS RST --------
    def _raw_get(self, url, headers=None, timeout=15):
        h = headers or self.headers
        # 通道1: TVBox 壳子 fetch
        try:
            rsp = self.fetch(url, headers=h, timeout=timeout)
            body = getattr(rsp, 'content', None)
            if body is None:
                body = getattr(rsp, 'text', '') or ''
            if isinstance(body, str):
                body = body.encode('utf-8', 'ignore')
            if body:
                return 200, body
        except Exception as e:
            self.log('fetch#1 fail %s' % e)
        # 通道2: requests Session
        try:
            import requests
            rsp = self._sess.get(url, headers=h, timeout=timeout, verify=False)
            if rsp.content:
                return rsp.status_code, rsp.content
        except Exception as e:
            self.log('fetch#2 fail %s' % e)
        # 通道3: urllib
        try:
            import ssl
            import urllib.request
            ctx = ssl._create_unverified_context()
            req = urllib.request.Request(url, headers=h)
            rsp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
            return rsp.getcode(), rsp.read()
        except Exception as e:
            self.log('fetch#3 fail %s' % e)
        return 0, b''

    def _fetch(self, url, timeout=15, headers=None):
        h = dict(self.headers)
        if headers:
            h.update(headers)
        code, data = self._raw_get(url, h, timeout)
        if not data:
            return ''
        if isinstance(data, bytes):
            return data.decode('utf-8', 'ignore')
        return str(data)

    def _fix_url(self, url):
        if not url:
            return ''
        url = url.strip().replace('&amp;', '&')
        if url.startswith('//'):
            return 'https:' + url
        if url.startswith('http'):
            return url
        if url.startswith('/'):
            return self.site_url + url
        return urllib.parse.urljoin(self.site_url + '/', url)

    def _clean(self, s):
        if not s:
            return ''
        s = re.sub(r'<!--[\s\S]*?-->', '', str(s))
        s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
        s = re.sub(r'<[^>]+>', '', s)
        s = (s.replace('&nbsp;', ' ').replace('\xa0', ' ')
              .replace('&amp;', '&').replace('&quot;', '"')
              .replace('&#39;', "'").replace('&lt;', '<').replace('&gt;', '>')
              .replace('&mdash;', '—').replace('&hellip;', '…'))
        s = re.sub(r'[ \t\r\f\v]+', ' ', s)
        s = re.sub(r'\n{2,}', '\n', s)
        return s.strip()

    # -------- devalue 序列化 (与 TanStack Start serverFn 同构) --------
    def _dval_str(self, s):
        return {'t': 1, 's': s}

    def _dval_int(self, n):
        return {'t': 0, 's': int(n)}

    def _dval_obj(self, d):
        ks = []
        vs = []
        for k in d:
            v = d[k]
            ks.append(k)
            if isinstance(v, bool):
                vs.append({'t': 3 if v else 2, 's': 1})
            elif isinstance(v, (int, float)):
                vs.append(self._dval_int(v))
            elif v is None:
                vs.append({'t': 2, 's': 1})
            else:
                vs.append(self._dval_str(str(v)))
        return {'t': 10, 'i': 0, 'p': {'k': ks, 'v': vs}, 'o': 0}

    def _call_server_fn(self, fn_id, data):
        payload = {
            't': {'t': 10, 'i': 0,
                  'p': {'k': ['data'], 'v': [self._dval_obj(data)]}, 'o': 0},
            'f': 127,
            'm': [],
        }
        q = json.dumps(payload, separators=(',', ':'), ensure_ascii=False)
        url = '%s/_serverFn/%s?payload=%s' % (
            self.site_url, fn_id, urllib.parse.quote(q, safe=''))
        headers = {
            'User-Agent': UA,
            'Accept': 'application/x-tss-framed, application/x-ndjson, application/json',
            'x-tsr-serverfn': 'true',
            'Origin': self.site_url,
            'Sec-Fetch-Site': 'same-origin',
            'Referer': self.site_url + '/',
        }
        text = self._fetch(url, timeout=20, headers=headers)
        if not text:
            return None
        try:
            return self._dval_decode(json.loads(text), {})
        except Exception as e:
            self.log('serverFn decode fail: %s' % e)
            return None

    def _dval_decode(self, node, refs):
        if isinstance(node, dict):
            t = node.get('t')
            if t in (1, 2, 3, 4, 5, 6, 7):
                return node.get('s')
            if t == 0:
                return float(node.get('s', 0))
            if t == 8:
                return None
            if t == 9:
                arr = []
                refs[node.get('i')] = arr
                for x in node.get('a', []):
                    arr.append(self._dval_decode(x, refs))
                return arr
            if t == 10:
                obj = {}
                refs[node.get('i')] = obj
                p = node.get('p', {})
                for k, v in zip(p.get('k', []), p.get('v', [])):
                    obj[k] = self._dval_decode(v, refs)
                return obj
            if t == 11 or t == 12:
                return {}
            if t == 13:
                return refs.get(node.get('i'))
        return None

    # -------- 列表页解析 (SSR 与网站同源同序) --------
    def _parse_cards(self, html):
        videos = []
        for blk in _RE_CARD_BLOCK.findall(html or ''):
            mh = _RE_CARD_HREF.search(blk)
            if not mh:
                continue
            href = mh.group(1).replace('&amp;', '&')
            mt = _RE_CARD_TITLE.search(blk)
            name = self._clean(mt.group(1)) if mt else ''
            mi = _RE_CARD_IMG.search(blk)
            pic = self._fix_url(mi.group(1)) if mi else ''
            mr = _RE_CARD_REMARKS.search(blk)
            remarks = self._clean(mr.group(1)) if mr else ''
            mm = _RE_CARD_META.search(blk)
            year = ''
            category = ''
            score = ''
            if mm:
                spans = re.findall(r'<span[^>]*>([\s\S]*?)</span>', mm.group(1))
                ms = re.search(r'<strong[^>]*>([\s\S]*?)</strong>', mm.group(1))
                if ms:
                    score = self._clean(ms.group(1))
                if len(spans) >= 1:
                    year = self._clean(spans[0])
                if len(spans) >= 2:
                    category = self._clean(spans[1])
            if not name:
                continue
            videos.append({
                'vod_id': href,
                'vod_name': name,
                'vod_pic': pic or DEFAULT_PIC,
                'vod_remarks': remarks,
                'vod_year': year,
                'vod_type': category,
                'vod_score': score,
            })
        return videos

    def _parse_found(self, html):
        m = _RE_FOUND.search(html or '')
        return int(m.group(1)) if m else len(self._parse_cards(html))

    def _parse_page_info(self, html):
        mp = _RE_PAGE_NO.search(html or '')
        pg = int(mp.group(1)) if mp else 1
        mn = _RE_NEXT_BTN.search(html or '')
        has_next = bool(mn) and ('disabled' not in mn.group(1))
        return pg, (pg + 1 if has_next else pg)

    def _refresh_source_catalog(self, html):
        seg = html or ''
        j = seg.find('sourceCatalog:')
        if j < 0:
            return
        found = []
        for src, name in _RE_SOURCE.findall(seg[j:j + 4000]):
            found.append({'source': src, 'sourceName': name})
        if found:
            self._source_catalog = found

    def _source_rank(self):
        return dict((x['source'], i) for i, x in enumerate(self._source_catalog))

    def _source_name(self, src):
        for x in self._source_catalog:
            if x['source'] == src:
                return x['sourceName']
        return src

    # -------- 成人/伦理三层剔除 (仅输出层, 不改网站总数口径) --------
    def _is_adult(self, name):
        if not name:
            return False
        for w in _ADULT_WHITE:
            if w in name:
                return False
        low = name.lower()
        for w in _ADULT_WORDS:
            if w.lower() in low:
                return True
        return False

    def _filter_videos(self, videos):
        return [v for v in videos if not self._is_adult(v.get('vod_name', ''))]

    # -------- 生命周期 --------
    def homeContent(self, filter=False):
        return {'class': CLASSES, 'filters': FILTERS}

    def homeVideoContent(self):
        html = self._fetch('%s/category/movie' % self.site_url)
        self._refresh_source_catalog(html)
        return {'list': self._filter_videos(self._parse_cards(html))}

    def categoryContent(self, tid, pg, filter, extend):
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        page = int(pg) if pg else 1
        if page < 1:
            page = 1

        valid = {}
        for row in FILTERS.get(tid, []):
            valid[row['key']] = set(x['v'] for x in row['value'] if x['v'])
        params = []
        for key in ('area', 'year', 'sort'):
            val = str(extend.get(key) or '').strip()
            if val and val in valid.get(key, set()):
                params.append((key, val))
        if page > 1:
            params.append(('page', page))
        url = '%s/category/%s' % (self.site_url, tid)
        if params:
            url += '?' + urllib.parse.urlencode(params)

        html = self._fetch(url, timeout=25)
        self._refresh_source_catalog(html)
        cards = self._parse_cards(html)
        total = self._parse_found(html)
        cur, pagecount = self._parse_page_info(html)
        return {
            'list': self._filter_videos(cards),
            'page': cur,
            'pagecount': pagecount,
            'limit': len(cards),
            'total': total,
        }

    # -------- 搜索: 复刻网站 10 路并发 + 去重合并 + 排序 --------
    def _merge_items(self, by_source, rank, query=''):
        # 与站点 VideoResultsPage O()/A() 完全同构: 同 title(去空白小写)+year 去重
        merged = {}
        order = []
        for src in sorted(by_source.keys(), key=lambda x: rank.get(x, 999)):
            for it in by_source[src]:
                k = re.sub(r'\s+', '', str(it.get('title', ''))).lower() + ':' + str(it.get('year', ''))
                if k not in merged:
                    row = dict(it)
                    order.append(k)
                    merged[k] = row
                else:
                    old = merged[k]
                    old['poster'] = old.get('poster') or it.get('poster')
                    if old.get('year') == '未知':
                        old['year'] = it.get('year')
                    old['remarks'] = old.get('remarks') or it.get('remarks')
                    old['category'] = old.get('category') or it.get('category')
                    old['area'] = old.get('area') or it.get('area')
                    old['language'] = old.get('language') or it.get('language')
                    old['score'] = old.get('score') or it.get('score')
                    try:
                        old['episodeCount'] = max(int(old.get('episodeCount') or 0),
                                                  int(it.get('episodeCount') or 0))
                    except Exception:
                        pass
                    # 与站点 A()/j() 一致: updatedAt 取两者较新
                    t_old = self._time_of(old.get('updatedAt'))
                    t_new = self._time_of(it.get('updatedAt'))
                    if t_new > t_old:
                        old['updatedAt'] = it.get('updatedAt')
        return [merged[k] for k in order[:120]]

    def _score_of(self, s):
        try:
            return float(s)
        except Exception:
            return -1.0

    def _year_of(self, s):
        try:
            return int(s)
        except Exception:
            return -1

    def _time_of(self, s):
        try:
            import time
            return time.mktime(time.strptime(str(s).replace(' ', 'T'), '%Y-%m-%dT%H:%M:%S'))
        except Exception:
            return 0

    def _sort_items(self, items, sort, query=''):
        qn = re.sub(r'\s+', '', str(query or '')).lower()

        def rel(title):
            t = re.sub(r'\s+', '', str(title or '')).lower()
            if not qn:
                return 0
            if t == qn:
                return 2
            return 1 if qn in t else 0

        def key(it):
            r = rel(it.get('title'))
            sc = self._score_of(it.get('score'))
            tm = self._time_of(it.get('updatedAt'))
            yr = self._year_of(it.get('year'))
            if sort == 'score':
                return (-r, -sc, -tm, -yr, str(it.get('title')))
            return (-r, -tm, -yr, str(it.get('title')))

        return sorted(items, key=key)

    def _do_search(self, key, sort='updated', area='all', year='all', vtype='all'):
        rank = self._source_rank()
        by_source = {}

        def one(src):
            data = {'area': area, 'type': vtype, 'year': year,
                    'query': key, 'source': src}
            out = self._call_server_fn(_SFN_SEARCH, data)
            if not out or not isinstance(out, dict):
                return src, []
            res = out.get('result') or {}
            items = res.get('items') or []
            return src, items if isinstance(items, list) else []

        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=10) as ex:
                for src, items in ex.map(one, [x['source'] for x in self._source_catalog]):
                    by_source[src] = items
        except Exception:
            for x in self._source_catalog:
                src, items = one(x['source'])
                by_source[src] = items

        merged = self._merge_items(by_source, rank, key)
        merged = self._sort_items(merged, sort, key)
        videos = []
        for it in merged:
            href = it.get('url') or ('/watch?source=%s&id=%s&episode=1' %
                                     (it.get('source', ''), it.get('id', '')))
            videos.append({
                'vod_id': href.replace('&amp;', '&'),
                'vod_name': str(it.get('title') or ''),
                'vod_pic': self._fix_url(it.get('poster') or '') or DEFAULT_PIC,
                'vod_remarks': str(it.get('remarks') or ''),
                'vod_year': str(it.get('year') or ''),
                'vod_type': str(it.get('category') or ''),
                'vod_score': str(it.get('score') or ''),
            })
        return self._filter_videos(videos)

    def searchContent(self, key, quick, pg='1'):
        videos = self._do_search(key)
        return {'list': videos, 'page': 1, 'pagecount': 1,
                'limit': len(videos), 'total': len(videos)}

    def searchContentPage(self, key, quick, pg='1'):
        return self.searchContent(key, quick, pg)

    # -------- 详情与线路 --------
    def _parse_watch(self, html):
        if not html:
            return {}
        info = {}
        mh = _RE_NOW_H1.search(html)
        if mh:
            info['title'] = self._clean(mh.group(1))
            info['remarks'] = self._clean(mh.group(2))
        else:
            m = re.search(r'<h1[^>]*>([\s\S]*?)</h1>', html, re.I)
            if m:
                info['title'] = self._clean(m.group(1))
        mp = _RE_DETAIL_POSTER.search(html)
        if mp:
            info['poster'] = self._fix_url(mp.group(1))
        mf = _RE_DETAIL_FACTS.search(html)
        if mf:
            facts = [self._clean(x) for x in re.findall(r'<(?:span|strong)[^>]*>([\s\S]*?)</(?:span|strong)>', mf.group(1))]
            info['facts'] = [x for x in facts if x]
        md = _RE_DETAIL_DESC.search(html)
        if md:
            info['description'] = self._clean(md.group(1))
        for dt, dd in _RE_DT_DD.findall(html):
            lab = self._clean(dt)
            val = self._clean(dd)
            if lab == '导演':
                info['director'] = val
            elif lab == '主演':
                info['actors'] = val
        seg = ''
        ms = _RE_EPISODES_SEG.search(html)
        if ms:
            seg = ms.group(1)
        else:
            j = html.find('episodes:')
            if j >= 0:
                seg = html[j:j + 400000]
        eps = []
        for n, u in _RE_EPISODE.findall(seg):
            try:
                n = json.loads('"' + n + '"')
                u = json.loads('"' + u + '"')
            except Exception:
                pass
            if u and u.startswith('http'):
                eps.append({'name': n, 'url': u})
        info['episodes'] = eps
        return info

    def _watch_url(self, source, vid, ep=1):
        return '%s/watch?source=%s&id=%s&episode=%d' % (
            self.site_url, urllib.parse.quote(str(source), safe=''),
            urllib.parse.quote(str(vid), safe=''), ep)

    def _fetch_alternatives(self, source, vid):
        out = self._call_server_fn(_SFN_ALT, {'source': source, 'id': str(vid)})
        if not out or not isinstance(out, dict):
            return []
        res = out.get('result') or {}
        alts = res.get('alternatives') or []
        return alts if isinstance(alts, list) else []

    def detailContent(self, ids):
        if not ids:
            return {'list': []}
        vod_id = str(ids[0]).replace('&amp;', '&')
        url = self._fix_url(vod_id)
        html = self._fetch(url, timeout=25)
        self._refresh_source_catalog(html)
        info = self._parse_watch(html)
        if not info.get('title'):
            return {'list': []}

        mq = _RE_WATCH_Q.search(url)
        cur_src = urllib.parse.unquote(mq.group(1)) if mq else ''
        cur_id = urllib.parse.unquote(mq.group(2)) if mq else ''
        rank = self._source_rank()

        # 同片其他线路 (与网站 source-panel 顺序一致)
        alts = self._fetch_alternatives(cur_src, cur_id)
        lines = []
        seen = set()
        for a in alts:
            src = str(a.get('source') or '')
            aid = str(a.get('id') or '')
            if not src or not aid or src in seen or src == cur_src:
                continue
            seen.add(src)
            lines.append((src, aid, str(a.get('sourceName') or self._source_name(src))))
        if cur_src and cur_id and cur_src not in seen:
            lines.append((cur_src, cur_id, self._source_name(cur_src)))
        # 按网站 sourceCatalog 线路序排列 (当前线路若已在 alternatives 中则保持其位置)
        lines.sort(key=lambda x: rank.get(x[0], 999))

        # 并发抓各线路 watch 页取真实分集 (零缓存, 网站更新即时跟随)
        def load_line(item):
            src, aid, sname = item
            wurl = self._watch_url(src, aid, 1)
            whtml = wurl if wurl == url else self._fetch(wurl, timeout=20)
            winfo = info if wurl == url else self._parse_watch(whtml)
            eps = winfo.get('episodes') or []
            pairs = []
            for idx, ep in enumerate(eps):
                ep_url = '%s/watch?source=%s&id=%s&episode=%d' % (
                    self.site_url, urllib.parse.quote(src, safe=''),
                    urllib.parse.quote(aid, safe=''), idx + 1)
                pairs.append((ep.get('name') or ('第%d集' % (idx + 1)), ep_url))
            return (sname, pairs)

        play_from = []
        play_url = []
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=8) as ex:
                for sname, pairs in ex.map(load_line, lines):
                    if pairs:
                        play_from.append(sname)
                        play_url.append('#'.join('%s$%s' % (n, u) for n, u in pairs))
        except Exception:
            for item in lines:
                sname, pairs = load_line(item)
                if pairs:
                    play_from.append(sname)
                    play_url.append('#'.join('%s$%s' % (n, u) for n, u in pairs))

        if not play_from and info.get('episodes'):
            pairs = []
            for idx, ep in enumerate(info['episodes']):
                pairs.append((ep.get('name') or ('第%d集' % (idx + 1)),
                              self._watch_url(cur_src, cur_id, idx + 1)))
            play_from.append(self._source_name(cur_src))
            play_url.append('#'.join('%s$%s' % (n, u) for n, u in pairs))

        facts = info.get('facts') or []
        year = ''
        category = ''
        area = ''
        language = ''
        score = ''
        for x in facts:
            if x.startswith('评分'):
                score = x.replace('评分', '').strip()
            elif re.match(r'^\d{4}$', x):
                year = x
            elif not area and any(k in x for k in ('大陆', '香港', '台湾', '美国', '日本', '韩国', '英国', '法国', '加拿大', '印度', '德国', '意大利', '泰国', '西班牙', '澳大利亚')):
                area = x
            elif not category and x.endswith('片'):
                category = x
            elif not language:
                language = x
        desc = info.get('description') or ''
        content = INTRO_PREFIX + ('\n' + desc if desc else '')
        return {'list': [{
            'vod_id': vod_id,
            'vod_name': info.get('title', ''),
            'vod_pic': info.get('poster') or DEFAULT_PIC,
            'vod_content': content,
            'vod_actor': info.get('actors', ''),
            'vod_director': info.get('director', ''),
            'vod_remarks': info.get('remarks', ''),
            'vod_year': year,
            'vod_type': category,
            'vod_area': area,
            'vod_language': language,
            'vod_score': score,
            'vod_play_from': '$$$'.join(play_from),
            'vod_play_url': '$$$'.join(play_url),
        }]}

    # -------- 播放: SSR 直出真实 m3u8 原链, 零探测秒播 --------
    def playerContent(self, flag, id, vipFlags):
        url = self._fix_url(str(id))
        html = self._fetch(url, timeout=20)
        info = self._parse_watch(html)
        eps = info.get('episodes') or []
        mq = _RE_EP_NO.search(url)
        ep_no = int(mq.group(1)) if mq else 1
        if ep_no < 1:
            ep_no = 1
        target = ''
        if ep_no <= len(eps):
            target = eps[ep_no - 1].get('url', '')
        elif eps:
            target = eps[0].get('url', '')
        if target and target.startswith('http') and '.m3u8' in target.lower():
            return {
                'parse': 0,
                'playUrl': '',
                'url': target,
                'header': {'User-Agent': UA},
            }
        return {'parse': 1, 'playUrl': '', 'url': url,
                'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}

    def localProxy(self, param):
        try:
            url = ''
            if isinstance(param, dict):
                url = param.get('url', '')
            else:
                for pair in str(param).split('&'):
                    if '=' in pair:
                        k, v = pair.split('=', 1)
                        if k == 'url':
                            url = v
            if not url:
                return [200, 'image/jpeg', b'', '']
            url = urllib.parse.unquote(url) if '%' in url else url
            url = self._fix_url(url)
            _, content = self._raw_get(url, {
                'User-Agent': UA, 'Referer': self.site_url + '/'}, 15)
            return [200, 'image/jpeg', content if isinstance(content, bytes) else b'', '']
        except Exception:
            return [200, 'image/jpeg', b'', '']

    def isVideoFormat(self, url):
        return '.m3u8' in url or '.mp4' in url or url.startswith('http')

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def close(self):
        self.destroy()
