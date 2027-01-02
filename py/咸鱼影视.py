# coding=utf-8
"""
咸鱼影视 www.xianyu8.my | TVBox Python 爬虫 
关键:
  - 列表页 /list/{tid}-{page}.html 原生给出「共 N 部」与 pager 末页, 数量与网站完全一致
  - 分类/年份/地区筛选面板现抓覆盖, 子频道 + 年份/地区组合与网站同源
  - 播放页 const VOD 内嵌全线路 lines 与 m3u8 直链, 线路名按 player.js LINE_META 映射
  - 卡片副标题取海报角标 <b> (更新至X集/已完结/正片), 与网站一致
  - 简介添加指定前缀 INTRO_PREFIX, 零缓存实时同步
"""
import re
import sys
import json
import base64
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
                print("[xianyu8]", *a)
            except Exception:
                pass

    Spider = _BaseSpider


# 主域 + 永久发布页(备用域): 按当前网络环境自动择活, 任一域不通自动切另一个
HOST = "https://www.xianyu8.my"
BACKUP_HOST = "https://xianyu8yingshi.top"
SITES = [HOST, BACKUP_HOST]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/assets/nopic.svg"

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

CLASSES = [
    {"type_id": "1", "type_name": "电影片"},
    {"type_id": "2", "type_name": "连续剧"},
    {"type_id": "3", "type_name": "综艺片"},
    {"type_id": "4", "type_name": "动漫片"},
    {"type_id": "35", "type_name": "电影解说"},
    {"type_id": "36", "type_name": "体育"},
    {"type_id": "46", "type_name": "🎬 短剧剧场"},
]

# 播放页 player.js LINE_META 显示名映射(与网站线路按钮逐项一致)
LINE_META = {
    "youzi": "佛爷", "ffm3u8": "非凡", "dyttm3u8": "高清",
    "lzm3u8": "量子", "jsm3u8": "迅捷", "wsym3u8": "备用",
    "rym3u8": "如意短剧", "ruyi": "如意备用", "ikm3u8": "爱坤",
    "zuidam3u8": "最大", "modum3u8": "魔都", "z360m3u8": "快",
    "xiguam3u8": "西瓜", "snm3u8": "索尼", "tpm3u8": "淘片",
    "tpiframe": "淘片网页版", "360zy": "快备用",
    "zhuzhu": "咸鱼", "daqi": "玫瑰",
    "zhuzhu4k": "咸鱼", "daqi4k": "玫瑰",
}

_ADULT_WORDS = (
    "成人", "伦理", "乱伦", "色情", "性爱", "做爱", "艳照", "裸体",
    "AV大片", "午夜成人", "三级片", "风流寡妇", "肉体", "情欲",
)
_SAFE_WORDS = ("纪录片", "历史", "科学", "自然", "传记", "教育")

# 7个频道筛选面板实测快照, homeContent(filter=True)/init 每次现抓覆盖
STATIC_FILTERS = json.loads('{"1": [{"key": "type", "name": "分类", "value": [{"n": "全部", "v": "1"}, {"n": "动作片", "v": "6"}, {"n": "喜剧片", "v": "7"}, {"n": "爱情片", "v": "8"}, {"n": "科幻片", "v": "9"}, {"n": "恐怖片", "v": "10"}, {"n": "剧情片", "v": "11"}, {"n": "战争片", "v": "12"}, {"n": "记录片", "v": "20"}, {"n": "预告片", "v": "45"}, {"n": "动画电影", "v": "47"}]}, {"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2028", "v": "2028"}, {"n": "2027", "v": "2027"}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}, {"n": "中国香港", "v": "中国香港"}, {"n": "中国台湾", "v": "中国台湾"}, {"n": "美国", "v": "美国"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"}, {"n": "英国", "v": "英国"}, {"n": "法国", "v": "法国"}, {"n": "德国", "v": "德国"}, {"n": "俄罗斯", "v": "俄罗斯"}, {"n": "印度", "v": "印度"}, {"n": "泰国", "v": "泰国"}, {"n": "加拿大", "v": "加拿大"}, {"n": "澳大利亚", "v": "澳大利亚"}, {"n": "意大利", "v": "意大利"}, {"n": "西班牙", "v": "西班牙"}, {"n": "巴西", "v": "巴西"}, {"n": "新加坡", "v": "新加坡"}]}], "2": [{"key": "type", "name": "分类", "value": [{"n": "全部", "v": "2"}, {"n": "国产剧", "v": "13"}, {"n": "香港剧", "v": "14"}, {"n": "韩国剧", "v": "15"}, {"n": "日本剧", "v": "16"}, {"n": "欧美剧", "v": "17"}, {"n": "台湾剧", "v": "18"}, {"n": "海外剧", "v": "23"}, {"n": "泰国剧", "v": "24"}]}, {"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2028", "v": "2028"}, {"n": "2027", "v": "2027"}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}, {"n": "中国香港", "v": "中国香港"}, {"n": "中国台湾", "v": "中国台湾"}, {"n": "美国", "v": "美国"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"}, {"n": "英国", "v": "英国"}, {"n": "法国", "v": "法国"}, {"n": "德国", "v": "德国"}, {"n": "俄罗斯", "v": "俄罗斯"}, {"n": "印度", "v": "印度"}, {"n": "泰国", "v": "泰国"}, {"n": "加拿大", "v": "加拿大"}, {"n": "澳大利亚", "v": "澳大利亚"}, {"n": "意大利", "v": "意大利"}, {"n": "西班牙", "v": "西班牙"}, {"n": "巴西", "v": "巴西"}, {"n": "新加坡", "v": "新加坡"}]}], "3": [{"key": "type", "name": "分类", "value": [{"n": "全部", "v": "3"}, {"n": "大陆综艺", "v": "25"}, {"n": "港台综艺", "v": "26"}, {"n": "日韩综艺", "v": "27"}, {"n": "欧美综艺", "v": "28"}]}, {"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2027", "v": "2027"}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}, {"n": "2008", "v": "2008"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}, {"n": "中国香港", "v": "中国香港"}, {"n": "中国台湾", "v": "中国台湾"}, {"n": "美国", "v": "美国"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"}, {"n": "英国", "v": "英国"}, {"n": "法国", "v": "法国"}, {"n": "德国", "v": "德国"}, {"n": "俄罗斯", "v": "俄罗斯"}, {"n": "印度", "v": "印度"}, {"n": "泰国", "v": "泰国"}, {"n": "加拿大", "v": "加拿大"}]}], "4": [{"key": "type", "name": "分类", "value": [{"n": "全部", "v": "4"}, {"n": "国产动漫", "v": "29"}, {"n": "日韩动漫", "v": "30"}, {"n": "欧美动漫", "v": "31"}, {"n": "港台动漫", "v": "32"}, {"n": "海外动漫", "v": "33"}]}, {"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2028", "v": "2028"}, {"n": "2027", "v": "2027"}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}, {"n": "中国香港", "v": "中国香港"}, {"n": "中国台湾", "v": "中国台湾"}, {"n": "美国", "v": "美国"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"}, {"n": "英国", "v": "英国"}, {"n": "法国", "v": "法国"}, {"n": "德国", "v": "德国"}, {"n": "俄罗斯", "v": "俄罗斯"}, {"n": "印度", "v": "印度"}, {"n": "泰国", "v": "泰国"}, {"n": "加拿大", "v": "加拿大"}, {"n": "澳大利亚", "v": "澳大利亚"}, {"n": "意大利", "v": "意大利"}, {"n": "西班牙", "v": "西班牙"}]}], "35": [{"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2027", "v": "2027"}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}, {"n": "2008", "v": "2008"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}, {"n": "中国香港", "v": "中国香港"}, {"n": "中国台湾", "v": "中国台湾"}, {"n": "美国", "v": "美国"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"}, {"n": "英国", "v": "英国"}, {"n": "法国", "v": "法国"}, {"n": "德国", "v": "德国"}, {"n": "俄罗斯", "v": "俄罗斯"}, {"n": "印度", "v": "印度"}, {"n": "泰国", "v": "泰国"}, {"n": "加拿大", "v": "加拿大"}, {"n": "澳大利亚", "v": "澳大利亚"}, {"n": "意大利", "v": "意大利"}, {"n": "西班牙", "v": "西班牙"}, {"n": "新加坡", "v": "新加坡"}]}], "36": [{"key": "type", "name": "分类", "value": [{"n": "全部", "v": "36"}, {"n": "足球", "v": "37"}, {"n": "篮球", "v": "38"}, {"n": "网球", "v": "39"}, {"n": "斯诺克", "v": "40"}]}, {"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}, {"n": "2000", "v": "2000"}, {"n": "1996", "v": "1996"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}]}], "46": [{"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}, {"n": "2028", "v": "2028"}, {"n": "2027", "v": "2027"}, {"n": "2026", "v": "2026"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"}, {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"}, {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"}, {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"}, {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"}, {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"}]}, {"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}, {"n": "中国大陆", "v": "中国大陆"}, {"n": "中国香港", "v": "中国香港"}, {"n": "韩国", "v": "韩国"}, {"n": "英国", "v": "英国"}]}]}')

FILTERS = {}
for _k, _v in STATIC_FILTERS.items():
    FILTERS[_k] = _v

# ===================== 正则 =====================
_RE_NAV_A = re.compile(r'<a[^>]*href="/list/(\d+)(?:-1)?\.html"[^>]*>([\s\S]*?)</a>', re.I)
_RE_CHIPS = re.compile(r'<div class="chips"[^>]*>([\s\S]*?)</div>', re.I)
_RE_CHIPS_ID = re.compile(r'<div class="chips one" id="(chipsYear|chipsArea)"[^>]*>([\s\S]*?)</div>', re.I)
_RE_CHIP_A = re.compile(r'<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>', re.I)
_RE_SUB_A = re.compile(r'<a[^>]*href="/list/(\d+)\.html"[^>]*>([\s\S]*?)</a>', re.I)
_RE_TAG = re.compile(r'<[^>]+>')

_RE_CARD = re.compile(r'<a class="card" href="/detail/(\d+)\.html">([\s\S]*?)</a>', re.I)
_RE_CARD_PW = re.compile(r'<div class="pw">([\s\S]*?)</div>', re.I)
_RE_CARD_IMG = re.compile(r'<img[^>]*src="([^"]+)"[^>]*alt="([^"]*)"', re.I)
_RE_CARD_B = re.compile(r'<b>([\s\S]*?)</b>', re.I)
_RE_CARD_NM = re.compile(r'<div class="nm">([\s\S]*?)</div>', re.I)
_RE_PGTITLE = re.compile(r'<h1 class="pgttl">([\s\S]*?)</h1>', re.I)
_RE_TOTAL = re.compile(r'共\s*([\d,]+)\s*部')
_RE_PAGER = re.compile(r'<div class="pager">([\s\S]*?)</div>', re.I)
_RE_PAGER_NUM = re.compile(r'/list/[^"\'<>\s]*?-(\d+)\.html')
_RE_SEARCH_COUNT = re.compile(r'的搜索结果[（(]\s*([\d,]+)\s*条[）)]')

_RE_VOD_JSON = re.compile(r'const VOD\s*=\s*(\{.*?\});', re.S)
_RE_SCORE = re.compile(r'<div class="score">([\s\S]*?)</div>', re.I)
_RE_DETAIL_TITLE = re.compile(r'<h1>([\s\S]*?)</h1>', re.I)
_RE_DETAIL_PEOPLE = re.compile(r'<div class="people"><b>(导演|主演)：</b>([\s\S]*?)</div>', re.I)
_RE_DETAIL_CONTENT = re.compile(r'<div class="content" id="content">([\s\S]*?)</div>', re.I)
_RE_DETAIL_META = re.compile(r'<div class="meta">([\s\S]*?)</div>', re.I)
_RE_DETAIL_SPAN = re.compile(r'<span[^>]*>([\s\S]*?)</span>', re.I)
_RE_EPS_BOX = re.compile(r'<div class="eps" id="epsdt">([\s\S]*?)</div>', re.I)
_RE_EPS_A = re.compile(r'<a href="/detail/(\d+)-(\d+)-(\d+)\.html"><b>([\s\S]*?)</b></a>', re.I)
_RE_VOD_ID = re.compile(r'/detail/(\d+)')


class Spider(Spider):

    def getName(self):
        return "咸鱼影视"

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
        except Exception:
            self.extend = {}
        if isinstance(self.extend, str):
            self.extend = {}
        sites = []
        cfg_sites = self.extend.get("sites")
        if isinstance(cfg_sites, list) and cfg_sites:
            for s in cfg_sites:
                if isinstance(s, str) and s.startswith("http"):
                    sites.append(s.rstrip("/"))
        cfg_site = self.extend.get("site")
        if isinstance(cfg_site, str) and cfg_site.startswith("http"):
            site = cfg_site.rstrip("/")
            if site in sites:
                sites.remove(site)
            sites.insert(0, site)
        for s in SITES:
            if s not in sites:
                sites.append(s)
        self.sites = sites or [HOST]
        self.site_url = self.sites[0]
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Referer": self.site_url + "/",
        }
        self.default_pic = self.site_url + "/assets/nopic.svg"
        self._try_idx = 0
        self.log("init: site=%s sites=%s" % (self.site_url, len(self.sites)))

    # ---------- 基础工具: 多域自动择活 + 多通道, 零缓存 ----------
    def _ensure(self):
        if not hasattr(self, "headers") or not hasattr(self, "sites"):
            self.init()

    def _rsp_text(self, rsp):
        """兼容 TVBox base.fetch 的 Response/字符串/bytes 多种返回形态."""
        if rsp is None:
            return ""
        try:
            txt = getattr(rsp, "text", None)
            if isinstance(txt, str) and txt:
                return txt
            if isinstance(txt, bytes) and txt:
                return txt.decode("utf-8", "ignore")
        except Exception:
            pass
        try:
            c = getattr(rsp, "content", None)
            if isinstance(c, bytes) and c:
                return c.decode("utf-8", "ignore")
            if isinstance(c, str) and c:
                return c
        except Exception:
            pass
        try:
            if isinstance(rsp, str):
                return rsp
            if isinstance(rsp, bytes):
                return rsp.decode("utf-8", "ignore")
            return str(rsp)
        except Exception:
            return ""

    def _looks_ok(self, txt):
        if not txt:
            return False
        low = txt[:6000].lower()
        return ("<html" in low or "</body" in low or "<div" in low
                or "<li" in low or "<ul" in low)

    def _raw_get(self, url, headers, timeout):
        h = dict(headers)
        try:
            rsp = self.fetch(url, headers=h, timeout=timeout)
            txt = self._rsp_text(rsp)
            if txt:
                return txt
        except Exception as e:
            self.log("base.fetch fail: %s" % e)
        try:
            import requests as _rq
            try:
                import urllib3
                urllib3.disable_warnings()
            except Exception:
                pass
            sess = getattr(self, "_session", None)
            if sess is None:
                sess = _rq.Session()
                sess.verify = False
                self._session = sess
            r = sess.get(url, headers=h, timeout=timeout)
            r.encoding = "utf-8"
            if r.status_code == 200 and r.text:
                return r.text
        except Exception as e:
            self.log("requests fail: %s" % e)
        return ""

    def _fetch(self, url, timeout=20, headers=None):
        """主域不通自动切永久发布页; 每个域的 Referer 同步切换, 零缓存.

        任何域只要返回非空内容即直接采用(绝不以页面特征误判丢弃有效响应),
        仅在完全无响应时才切下一个域; 全失败兜底首个非空结果.
        """
        self._ensure()
        h = dict(self.headers)
        if headers:
            h.update(headers)
        path = str(url or "")
        for s in self.sites:
            if path.startswith(s):
                path = path[len(s):]
                break
        if not path.startswith("/") and not path.startswith("http"):
            path = "/" + path
        n = len(self.sites)
        start = self._try_idx % n
        fallback = ""
        for k in range(n):
            idx = (start + k) % n
            host = self.sites[idx]
            u = path if path.startswith("http") else (host + path)
            hh = dict(h)
            hh["Referer"] = host + "/"
            txt = self._raw_get(u, hh, timeout)
            if txt:
                self._try_idx = idx
                self.site_url = host
                self.default_pic = host + "/assets/nopic.svg"
                return txt
            self.log("fetch fail host=%s path=%s" % (host, path[:80]))
        return fallback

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
        s = _RE_TAG.sub("", str(s))
        s = (s.replace("&nbsp;", " ").replace("\xa0", " ")
              .replace("&amp;", "&").replace("&quot;", '"')
              .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
        s = re.sub(r"[ \t\r\f\v]+", " ", s)
        return s.strip()

    def _is_adult(self, name):
        if not name:
            return False
        low = str(name).lower()
        if any(w in low for w in _SAFE_WORDS):
            return False
        return any(w in low for w in _ADULT_WORDS)

    def _line_name(self, raw, idx):
        if raw in LINE_META:
            return LINE_META[raw]
        if raw and not re.match(r"^\d+$", str(raw)):
            return str(raw)
        return "线路%d" % (idx + 1)

    # ---------- 列表解析 ----------
    def _parse_cards(self, html):
        videos = []
        seen = set()
        for cm in _RE_CARD.finditer(html or ""):
            vid = cm.group(1)
            body = cm.group(2)
            if vid in seen:
                continue
            seen.add(vid)
            nm = _RE_CARD_NM.search(body)
            name = self._clean(nm.group(1)) if nm else ""
            if not name or self._is_adult(name):
                continue
            pw = _RE_CARD_PW.search(body)
            pic = ""
            remark = ""
            if pw:
                im = _RE_CARD_IMG.search(pw.group(1))
                if im:
                    pic = self._fix_url(im.group(1))
                bm = _RE_CARD_B.search(pw.group(1))
                if bm:
                    remark = self._clean(bm.group(1))
            videos.append({
                "vod_id": "/detail/%s.html" % vid,
                "vod_name": name,
                "vod_pic": pic or self.default_pic,
                "vod_remarks": remark,
            })
        return videos

    def _parse_page_info(self, html, fallback_n):
        total = 0
        tm = _RE_TOTAL.search(html or "")
        if tm:
            try:
                total = int(tm.group(1).replace(",", ""))
            except Exception:
                total = 0
        pagecount = 1
        pm = _RE_PAGER.search(html or "")
        if pm:
            nums = [int(x) for x in _RE_PAGER_NUM.findall(pm.group(1))]
            if nums:
                pagecount = max(nums)
        if not total:
            total = len(fallback_n) if pagecount <= 1 else pagecount * 21
        return pagecount, total

    # ---------- 分类与筛选面板 ----------
    def _parse_classes(self, html):
        i = html.find('class="chips homechips"')
        zone = html[i:html.find("</div>", i)] if i >= 0 else html
        classes = []
        seen = set()
        for m in _RE_NAV_A.finditer(zone):
            tid = m.group(1)
            nm = self._clean(m.group(2))
            if not nm or tid in seen:
                continue
            seen.add(tid)
            classes.append({"type_id": tid, "type_name": nm})
        return classes

    def _parse_filters(self, html, tid):
        rows = []
        for m in _RE_CHIPS.finditer(html):
            opts = []
            for a in _RE_SUB_A.finditer(m.group(1)):
                opts.append({"n": self._clean(a.group(2)), "v": a.group(1)})
            if opts and opts[0]["n"] == "全部" and opts[0]["v"] == tid:
                rows.append({"key": "type", "name": "分类", "value": opts})
        for m in _RE_CHIPS_ID.finditer(html):
            rid, body = m.group(1), m.group(2)
            key, name = ("year", "年份") if rid == "chipsYear" else ("area", "地区")
            opts = []
            for a in _RE_CHIP_A.finditer(body):
                q = urllib.parse.parse_qs(
                    urllib.parse.urlparse(a.group(1).replace("&amp;", "&")).query)
                val = (q.get("y", [""])[0] if key == "year"
                       else urllib.parse.unquote(q.get("area", [""])[0]))
                opts.append({"n": self._clean(a.group(2)), "v": val})
            if opts:
                rows.append({"key": key, "name": name, "value": opts})
        return rows if rows else STATIC_FILTERS.get(tid, [])

    def _warm_filters(self):
        """后台现抓筛选面板, 自愈首屏快照, 绝不阻塞首屏."""
        if getattr(self, "_warm_busy", False):
            return
        self._warm_busy = True

        def _job():
            try:
                for c in CLASSES:
                    tid = c["type_id"]
                    path = "/list/46-1.html" if tid == "46" else "/list/%s.html" % tid
                    h = self._fetch(self.site_url + path, timeout=12)
                    rows = self._parse_filters(h, tid)
                    if rows:
                        FILTERS[tid] = rows
            except Exception as e:
                self.log("warm filters: %s" % e)
            finally:
                self._warm_busy = False

        try:
            import threading as _th
            t = _th.Thread(target=_job)
            t.daemon = True
            t.start()
        except Exception:
            self._warm_busy = False

    def homeContent(self, filter=False):
        # 首屏用实测快照秒开, 后台现抓7频道自愈; 绝不因现抓超时导致首页空白
        h = self._fetch(self.site_url + "/", timeout=12)
        classes = self._parse_classes(h) if h else []
        if not classes:
            classes = list(CLASSES)
        if filter:
            self._warm_filters()
        return {"class": classes, "filters": FILTERS}

    def homeVideoContent(self):
        h = self._fetch(self.site_url + "/", timeout=15)
        i = h.find('<div class="grid">')
        zone = h[i:] if i >= 0 else h
        videos = self._parse_cards(zone[:60000])
        if not videos and i >= 0:
            videos = self._parse_cards(h[:120000])
        return {"list": videos[:21]}

    def categoryContent(self, tid, pg, filter, extend):
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not extend:
            extend = {}
        page = int(pg) if pg else 1
        if page < 1:
            page = 1
        cur = str(extend.get("type") or tid or "46").strip()
        if not re.match(r"^\d+$", cur):
            cur = str(tid)
        path = "/list/%s-%d.html" % (cur, page)
        q = {}
        year = str(extend.get("year") or "").strip()
        area = str(extend.get("area") or "").strip()
        if year and year != "全部":
            q["y"] = year
        if area and area != "全部":
            q["area"] = area
        if q:
            path += "?" + urllib.parse.urlencode(q)
        self.log("category: %s" % path)
        html = self._fetch(self.site_url + path, timeout=20)
        videos = self._parse_cards(html)
        pagecount, total = self._parse_page_info(html, videos)
        return {
            "list": videos, "page": page, "pagecount": pagecount,
            "limit": 21, "total": total,
        }

    # ---------- 搜索 ----------
    def searchContent(self, key, quick, pg="1"):
        path = "/?wd=" + urllib.parse.quote(str(key or ""))
        html = self._fetch(self.site_url + path, timeout=20)
        videos = self._parse_cards(html)
        cm = _RE_SEARCH_COUNT.search(html or "")
        total = len(videos)
        if cm:
            try:
                total = int(cm.group(1).replace(",", ""))
            except Exception:
                total = len(videos)
        return {
            "list": videos, "page": 1, "pagecount": 1,
            "limit": max(len(videos), 1), "total": total,
        }

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # ---------- 详情 ----------
    def _detail_from_html(self, html, vod_id):
        """播放页无 VOD JSON 时的 DOM 兜底解析."""
        name = ""
        tm = _RE_DETAIL_TITLE.search(html)
        if tm:
            name = self._clean(tm.group(1))
        pic = self.default_pic
        pm = _RE_CARD_IMG.search(html)
        if pm:
            pic = self._fix_url(pm.group(1))
        director, actor = "未知", "未知"
        for m in _RE_DETAIL_PEOPLE.finditer(html):
            if m.group(1) == "导演":
                director = self._clean(m.group(2)) or "未知"
            else:
                actor = self._clean(m.group(2)) or "未知"
        content = ""
        cm = _RE_DETAIL_CONTENT.search(html)
        if cm:
            content = self._clean(cm.group(1))
        year, area, lang, remarks = "", "", "", ""
        mm = _RE_DETAIL_META.search(html)
        if mm:
            spans = [self._clean(x) for x in _RE_DETAIL_SPAN.findall(mm.group(1))]
            if len(spans) >= 1:
                year = spans[0]
            if len(spans) >= 2:
                area = spans[1]
            if len(spans) >= 3:
                lang = spans[2]
            if len(spans) >= 4:
                remarks = spans[3]
        score = ""
        sm = _RE_SCORE.search(html)
        if sm:
            score = re.sub(r"[^\d.]", "", sm.group(1))
        eps = []
        em = _RE_EPS_BOX.search(html)
        if em:
            for a in _RE_EPS_A.finditer(em.group(1)):
                eps.append({"t": self._clean(a.group(4)),
                            "u": self.site_url + "/detail/%s-%s-%s.html" % (
                                a.group(1), a.group(2), a.group(3))})
        return {
            "id": vod_id, "name": name, "pic": pic,
            "remarks": remarks, "year": year, "area": area,
            "lang": lang, "actor": actor, "director": director,
            "score": score, "content": content,
            "lines": [{"name": "", "eps": eps}] if eps else [],
        }

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        first = str(ids[0])
        im = _RE_VOD_ID.search(first)
        if not im:
            return {"list": []}
        vid = im.group(1)
        detail_url = self.site_url + "/detail/%s.html" % vid
        play_url = self.site_url + "/detail/%s-1-0.html" % vid
        ph = self._fetch(play_url, timeout=20)
        dh = self._fetch(detail_url, timeout=20)
        vod = None
        jm = _RE_VOD_JSON.search(ph or "")
        if jm:
            try:
                vod = json.loads(jm.group(1))
            except Exception:
                vod = None
        if not vod:
            vod = self._detail_from_html(dh or ph, vid)
        # 评分以详情页 HTML 为准(VOD.score 常为 0.0)
        sm = _RE_SCORE.search(dh or "")
        score = ""
        if sm:
            score = re.sub(r"[^\d.]", "", sm.group(1))
        if not score:
            vscore = str(vod.get("score") or "")
            if vscore and vscore != "0.0":
                score = vscore
        name = self._clean(vod.get("name") or "")
        content = self._clean(vod.get("content") or "")
        intro = INTRO_PREFIX + ("\n" + content if content else "")
        actor = self._clean(vod.get("actor") or "") or "未知"
        director = self._clean(vod.get("director") or "") or "未知"
        year = self._clean(vod.get("year") or "") or "未知"
        area = self._clean(vod.get("area") or "") or "未知"
        lang = self._clean(vod.get("lang") or "") or "未知"
        remarks = self._clean(vod.get("remarks") or "")
        play_from = []
        play_url_list = []
        for idx, line in enumerate(vod.get("lines") or []):
            eps = line.get("eps") or []
            if not eps:
                continue
            first_u = str(eps[0].get("u") or "")
            if "/player.html" in first_u:
                continue
            ln = self._line_name(line.get("name"), idx)
            ep_strs = []
            for ep in eps:
                t = self._clean(ep.get("t") or "") or ("第%d集" % (len(ep_strs) + 1))
                u = str(ep.get("u") or "").replace("\\u0026", "&")
                if u:
                    ep_strs.append("%s$%s" % (t, u))
            if ep_strs:
                play_from.append(ln)
                play_url_list.append("#".join(ep_strs))
        return {"list": [{
            "vod_id": "/detail/%s.html" % vid,
            "vod_name": name,
            "vod_pic": self._fix_url(vod.get("pic") or "") or self.default_pic,
            "vod_content": intro,
            "vod_actor": actor,
            "vod_director": director,
            "vod_year": year,
            "vod_area": area,
            "vod_lang": lang,
            "vod_score": score,
            "vod_remarks": remarks or ("%d条线路" % len(play_from)),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url_list),
        }]}

    # ---------- 播放 ----------
    def _b64url(self, text):
        raw = base64.b64encode(text.encode("utf-8")).decode("ascii")
        return raw.replace("+", "-").replace("/", "_").rstrip("=")

    def _m3u8_first(self, txt, base):
        """取清单首个媒体/子清单 URI, 兼容绝对/协议相对/根相对/路径相对."""
        for row in txt.splitlines():
            ln = row.strip().replace("&amp;", "&")
            if not ln or ln.startswith("#"):
                continue
            if ln.startswith("//"):
                return "https:" + ln
            if ln.startswith("/"):
                return self.site_url.rstrip("/") + ln
            return urllib.parse.urljoin(base, ln)
        return ""

    def _probe_playable(self, url):
        """现抓清单并实拉首分片, 确认真能出媒体数据; 零缓存."""
        hdr = {"User-Agent": UA, "Referer": self.site_url.rstrip("/") + "/"}
        try:
            rsp = self.fetch(url, headers=hdr, timeout=8)
            txt = self._rsp_text(rsp)
            if "#EXTM3U" not in txt[:300]:
                return False
            seg = self._m3u8_first(txt, url)
            if not seg:
                return False
            sr = self.fetch(seg, headers=hdr, timeout=8)
            body = getattr(sr, "content", None)
            if not isinstance(body, bytes):
                body = self._rsp_text(sr).encode("utf-8", "ignore")
            if len(body) < 8192:
                return False
            low = body[:200].lower()
            if (b"<html" in low or b"not a media segment" in low
                    or b"#extm3u" in low or b"<?xml" in low):
                return False
            return True
        except Exception:
            return False

    def _resolve_m3u8(self, raw, vod_id=0):
        """构造与网站播放器同链路的候选, 并实时挑出真能播的同源代理清单.

        网站 player.js 的 proxySrc 对备用(wsym3u8)/爱坤/快等走 clean.php 净化代理,
        对索尼(snm3u8 -> rstu6.com / tscjzy.com)走 m3u8proxy.php 反代;
        裸链在电视盒子上会因跨域签名/国内 CDN 超时而播不了, 必须走同源代理.
        索尼源主清单域与分片域不同(rstu6 -> snv16.tscjzy.com), 需按分片域
        生成反代清单, 让全部分片走本站 m3u8proxy 反代.
        """
        host = self.site_url.rstrip("/")
        raw = str(raw or "").replace("&amp;", "&")
        if ".m3u8" not in raw.lower():
            return raw
        hdr = {"User-Agent": UA, "Referer": host + "/"}
        sub = ""
        real = ""
        txt = ""
        try:
            rsp = self.fetch(raw, headers=hdr, timeout=8)
            txt = self._rsp_text(rsp)
            if "#EXTM3U" in txt[:300]:
                if "#EXT-X-STREAM-INF" in txt:
                    first = self._m3u8_first(txt, raw)
                    if first:
                        sub = first
                        r2 = self.fetch(sub, headers=hdr, timeout=8)
                        t2 = self._rsp_text(r2)
                        if "#EXTM3U" in t2[:300]:
                            txt = t2
                        else:
                            sub = ""
                else:
                    sub = raw
                if sub:
                    seg = self._m3u8_first(txt, sub)
                    if seg:
                        sh = urllib.parse.urlparse(seg).hostname or ""
                        bh = urllib.parse.urlparse(sub).hostname or ""
                        if sh and bh and sh != bh:
                            real = sub.replace("://" + bh + "/", "://" + sh + "/", 1)
        except Exception as e:
            self.log("resolve m3u8 fail: %s" % e)
        if not sub:
            sub = raw
        p_sub = host + "/m3u8proxy.php?u=" + self._b64url(sub)
        p_real = (host + "/m3u8proxy.php?u=" + self._b64url(real)) if real else ""
        clean = host + "/clean.php?h=" + raw.encode("utf-8").hex() + "&v=" + str(vod_id or 0)
        cands = []
        if re.search(r"(rstu6|tscjzy)", raw, re.I) and p_real:
            order = [p_real, p_real + "&seg=direct", real, p_sub, p_sub + "&seg=direct", clean, sub]
        elif "wsyzym3u8" in raw.lower():
            order = [clean, p_sub, p_sub + "&seg=direct", sub, p_real, p_real + "&seg=direct"]
        else:
            order = [clean, p_sub, p_real, p_sub + "&seg=direct", p_real + "&seg=direct", real, sub]
        for u in order:
            if u and u not in cands:
                cands.append(u)
        for c in cands[:5]:
            if self._probe_playable(c):
                return c
        return cands[0] if cands else raw

    def playerContent(self, flag, id, vipFlags):
        url = str(id or "").replace("&amp;", "&")
        vod_id = 0
        if "/detail/" in url and not re.search(r"\.(m3u8|mp4)(\?|$)", url, re.I):
            im = _RE_VOD_ID.search(url)
            if im:
                ph = self._fetch(self.site_url + "/detail/%s-1-0.html" % im.group(1),
                                 timeout=20)
                jm = _RE_VOD_JSON.search(ph or "")
                if jm:
                    try:
                        vod = json.loads(jm.group(1))
                        vod_id = vod.get("id") or 0
                        lines = vod.get("lines") or []
                        li = 0
                        ei = 0
                        pm = re.search(r"/detail/\d+-(\d+)-(\d+)\.html", url)
                        if pm:
                            ei, li = max(int(pm.group(1)) - 1, 0), int(pm.group(2))
                        line = lines[li] if li < len(lines) else (lines[0] if lines else None)
                        if line:
                            eps = line.get("eps") or []
                            if ei < len(eps):
                                url = str(eps[ei].get("u") or "")
                    except Exception:
                        pass
        if url and not url.startswith("http"):
            url = self._fix_url(url)
        url = self._resolve_m3u8(url, vod_id)
        return {
            "parse": 0,
            "playUrl": "",
            "url": url,
            "header": {"User-Agent": UA},
        }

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
