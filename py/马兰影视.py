# coding=utf-8
"""
马兰影视 https://rua.senheyangguang.cn/ | TVBox Python 爬虫
站点实测：
  - MacCMS + netflix 风格模板，HTML 直出；5 个一级分类：电影/电视剧/动漫/综艺/短剧。
  - 分类页：/catalog/... .htm；默认 /catalog/id/{tid}.htm，分页 /catalog/id/{tid}/page/{pg}.htm；
    筛选槽位原序：area/{area}/by/{by}/class/{class}/id/{tid}/lang/{lang}/page/{pg}/year/{year}.htm。
  - 36 卡/页；分类页页头 #nf-real-total data-total 为站点显示总数（与网页「共 N 部」一致），
    分页文本 cur/total 提供 pagecount；全部现场解析，零硬编码、零缓存（站内请求追加 _rua_cb 破 CDN 缓存）。
  - 搜索表单 GET /query.htm?wd=关键词；第 2 页起 /query/page/{pg}/wd/{kw}.htm；12 条/页；
    只解析 #searchList li.netflix-search-item 结果包裹，结果条数与页头数据均以站点为准。
  - 详情：/detail_{vid}.htm；h1 片名、og:image 封面、#rating data-score 评分、p.data 分类/地区/年份/主演/导演/更新、
    #desc p.netflix-desc-text 完整简介、JSON-LD inLanguage 语言；选集线路严格按页面 nav-tabs DOM 顺序，
    剧集按 watch_{vid}_{sid}_{nid}.htm 的 nid 数值正序并去重。
  - 播放：/watch_{vid}_{sid}_{nid}.htm 内 player_aaaa JSON（from/url/encrypt）；直链 m3u8/mp4 直接 parse=0；
    若站点 playerconfig 指定 ps=1 的解析线路，则按站点 parse 入口解析后返回直链。
  - 合规：电影子类含伦理片 1016056759（站点显示 7677 部/214 页，公开可达通道可枚举 7663 个）；
    内置 7663 个伦理片 vid 压缩快照（varint+base64），运行期每 180s 刷新伦理片第一页补新；
    首页/分类/搜索/详情精确过滤，详情命中伦理片面包屑同样拒绝；
    分类筛选不暴露伦理片子类；total/pagecount 仍透出站点原始值（与站点显示完全一致）。
  - 站点自身分页上限：分类/筛选 URL 第 100 页之后站点返回 404 或随机详情页（站点分页器仍显示更大页数）；
    本脚本对站点不提供真实列表的页码不伪造卡片，返回空 list 并保留站点页头的 total/pagecount。
  - 首屏：homeContent 纯本地 0 网络；homeVideoContent 冷调立即返回 list，后台 daemon 预热首页缓存。
"""
import base64
import copy
import html as _html
import json
import re
import threading
import time
import urllib.parse

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        import urllib3
        urllib3.disable_warnings()
    except Exception:
        pass

    class _BaseSpider:
        def __init__(self):
            self._session = None

        def log(self, *args, **kwargs):
            try:
                print("[senheyangguang]", *args)
            except Exception:
                pass


HOST = "https://rua.senheyangguang.cn"
NAME = "马兰影视"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
DEFAULT_PIC = HOST + "/template/netflix/statics/img/favicon.ico"
INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

_SHOW_LIMIT = 36
_SEARCH_LIMIT = 12
_ADULT_TID = "1016056759"

_CLASSES = [
    {"type_id": "122284623", "type_name": "电影"},
    {"type_id": "845719642", "type_name": "电视剧"},
    {"type_id": "537625364", "type_name": "动漫"},
    {"type_id": "196344205", "type_name": "综艺"},
    {"type_id": "106664015", "type_name": "短剧"},
]
_CLASS_NAMES = {c["type_id"]: c["type_name"] for c in _CLASSES}

# 页面筛选区原序（名称/取值/顺序逐分类抓取；电影伦理片子类已按合规剔除）
_STATIC_FILTERS_RAW = json.loads(r'''{
 "122284623": {
  "name": "电影",
  "filters": [
   {
    "key": "sub",
    "name": "分类",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "动作片",
      "v": "496400104"
     },
     {
      "n": "喜剧片",
      "v": "996939966"
     },
     {
      "n": "科幻片",
      "v": "231286999"
     },
     {
      "n": "恐怖片",
      "v": "467909325"
     },
     {
      "n": "爱情片",
      "v": "360761880"
     },
     {
      "n": "剧情片",
      "v": "801077731"
     },
     {
      "n": "战争片",
      "v": "723038583"
     },
     {
      "n": "记录片",
      "v": "1152236971"
     },
     {
      "n": "动画片",
      "v": "240278463"
     }
    ]
   },
   {
    "key": "class",
    "name": "剧情",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "喜剧",
      "v": "喜剧"
     },
     {
      "n": "爱情",
      "v": "爱情"
     },
     {
      "n": "恐怖",
      "v": "恐怖"
     },
     {
      "n": "动作",
      "v": "动作"
     },
     {
      "n": "科幻",
      "v": "科幻"
     },
     {
      "n": "剧情",
      "v": "剧情"
     },
     {
      "n": "战争",
      "v": "战争"
     },
     {
      "n": "警匪",
      "v": "警匪"
     },
     {
      "n": "犯罪",
      "v": "犯罪"
     },
     {
      "n": "动画",
      "v": "动画"
     },
     {
      "n": "奇幻",
      "v": "奇幻"
     },
     {
      "n": "武侠",
      "v": "武侠"
     },
     {
      "n": "冒险",
      "v": "冒险"
     },
     {
      "n": "枪战",
      "v": "枪战"
     },
     {
      "n": "恐怖",
      "v": "恐怖"
     },
     {
      "n": "悬疑",
      "v": "悬疑"
     },
     {
      "n": "惊悚",
      "v": "惊悚"
     },
     {
      "n": "经典",
      "v": "经典"
     },
     {
      "n": "青春",
      "v": "青春"
     },
     {
      "n": "文艺",
      "v": "文艺"
     },
     {
      "n": "微电影",
      "v": "微电影"
     },
     {
      "n": "古装",
      "v": "古装"
     },
     {
      "n": "历史",
      "v": "历史"
     },
     {
      "n": "运动",
      "v": "运动"
     },
     {
      "n": "农村",
      "v": "农村"
     },
     {
      "n": "儿童",
      "v": "儿童"
     },
     {
      "n": "网络电影",
      "v": "网络电影"
     }
    ]
   },
   {
    "key": "area",
    "name": "地区",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "大陆",
      "v": "大陆"
     },
     {
      "n": "香港",
      "v": "香港"
     },
     {
      "n": "台湾",
      "v": "台湾"
     },
     {
      "n": "美国",
      "v": "美国"
     },
     {
      "n": "法国",
      "v": "法国"
     },
     {
      "n": "英国",
      "v": "英国"
     },
     {
      "n": "日本",
      "v": "日本"
     },
     {
      "n": "韩国",
      "v": "韩国"
     },
     {
      "n": "德国",
      "v": "德国"
     },
     {
      "n": "泰国",
      "v": "泰国"
     },
     {
      "n": "印度",
      "v": "印度"
     },
     {
      "n": "意大利",
      "v": "意大利"
     },
     {
      "n": "西班牙",
      "v": "西班牙"
     },
     {
      "n": "加拿大",
      "v": "加拿大"
     },
     {
      "n": "其他",
      "v": "其他"
     }
    ]
   },
   {
    "key": "year",
    "name": "年份",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "2018",
      "v": "2018"
     },
     {
      "n": "2017",
      "v": "2017"
     },
     {
      "n": "2016",
      "v": "2016"
     },
     {
      "n": "2015",
      "v": "2015"
     },
     {
      "n": "2014",
      "v": "2014"
     },
     {
      "n": "2013",
      "v": "2013"
     },
     {
      "n": "2012",
      "v": "2012"
     },
     {
      "n": "2011",
      "v": "2011"
     },
     {
      "n": "2010",
      "v": "2010"
     }
    ]
   },
   {
    "key": "lang",
    "name": "语言",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国语",
      "v": "国语"
     },
     {
      "n": "英语",
      "v": "英语"
     },
     {
      "n": "粤语",
      "v": "粤语"
     },
     {
      "n": "闽南语",
      "v": "闽南语"
     },
     {
      "n": "韩语",
      "v": "韩语"
     },
     {
      "n": "日语",
      "v": "日语"
     },
     {
      "n": "法语",
      "v": "法语"
     },
     {
      "n": "德语",
      "v": "德语"
     },
     {
      "n": "其它",
      "v": "其它"
     }
    ]
   },
   {
    "key": "by",
    "name": "排序",
    "value": [
     {
      "n": "按时间",
      "v": "time"
     },
     {
      "n": "按人气",
      "v": "hits"
     },
     {
      "n": "按评分",
      "v": "score"
     }
    ]
   }
  ]
 },
 "845719642": {
  "name": "电视剧",
  "filters": [
   {
    "key": "sub",
    "name": "分类",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国产剧",
      "v": "1144097470"
     },
     {
      "n": "香港剧",
      "v": "990715906"
     },
     {
      "n": "欧美剧",
      "v": "475472623"
     },
     {
      "n": "韩国剧",
      "v": "289464739"
     },
     {
      "n": "台湾剧",
      "v": "602324053"
     },
     {
      "n": "日本剧",
      "v": "758031619"
     },
     {
      "n": "泰国剧",
      "v": "628804416"
     },
     {
      "n": "海外剧",
      "v": "989496006"
     }
    ]
   },
   {
    "key": "class",
    "name": "剧情",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "古装",
      "v": "古装"
     },
     {
      "n": "战争",
      "v": "战争"
     },
     {
      "n": "青春偶像",
      "v": "青春偶像"
     },
     {
      "n": "喜剧",
      "v": "喜剧"
     },
     {
      "n": "家庭",
      "v": "家庭"
     },
     {
      "n": "犯罪",
      "v": "犯罪"
     },
     {
      "n": "动作",
      "v": "动作"
     },
     {
      "n": "奇幻",
      "v": "奇幻"
     },
     {
      "n": "剧情",
      "v": "剧情"
     },
     {
      "n": "历史",
      "v": "历史"
     },
     {
      "n": "经典",
      "v": "经典"
     },
     {
      "n": "乡村",
      "v": "乡村"
     },
     {
      "n": "情景",
      "v": "情景"
     },
     {
      "n": "商战",
      "v": "商战"
     },
     {
      "n": "网剧",
      "v": "网剧"
     },
     {
      "n": "其他",
      "v": "其他"
     }
    ]
   },
   {
    "key": "area",
    "name": "地区",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "内地",
      "v": "内地"
     },
     {
      "n": "韩国",
      "v": "韩国"
     },
     {
      "n": "香港",
      "v": "香港"
     },
     {
      "n": "台湾",
      "v": "台湾"
     },
     {
      "n": "日本",
      "v": "日本"
     },
     {
      "n": "美国",
      "v": "美国"
     },
     {
      "n": "泰国",
      "v": "泰国"
     },
     {
      "n": "英国",
      "v": "英国"
     },
     {
      "n": "新加坡",
      "v": "新加坡"
     },
     {
      "n": "其他",
      "v": "其他"
     }
    ]
   },
   {
    "key": "year",
    "name": "年份",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "2018",
      "v": "2018"
     },
     {
      "n": "2017",
      "v": "2017"
     },
     {
      "n": "2016",
      "v": "2016"
     },
     {
      "n": "2015",
      "v": "2015"
     },
     {
      "n": "2014",
      "v": "2014"
     },
     {
      "n": "2013",
      "v": "2013"
     },
     {
      "n": "2012",
      "v": "2012"
     },
     {
      "n": "2011",
      "v": "2011"
     },
     {
      "n": "2010",
      "v": "2010"
     },
     {
      "n": "2009",
      "v": "2009"
     },
     {
      "n": "2008",
      "v": "2008"
     },
     {
      "n": "2006",
      "v": "2006"
     },
     {
      "n": "2005",
      "v": "2005"
     },
     {
      "n": "2004",
      "v": "2004"
     }
    ]
   },
   {
    "key": "lang",
    "name": "语言",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国语",
      "v": "国语"
     },
     {
      "n": "英语",
      "v": "英语"
     },
     {
      "n": "粤语",
      "v": "粤语"
     },
     {
      "n": "闽南语",
      "v": "闽南语"
     },
     {
      "n": "韩语",
      "v": "韩语"
     },
     {
      "n": "日语",
      "v": "日语"
     },
     {
      "n": "其它",
      "v": "其它"
     }
    ]
   },
   {
    "key": "by",
    "name": "排序",
    "value": [
     {
      "n": "按时间",
      "v": "time"
     },
     {
      "n": "按人气",
      "v": "hits"
     },
     {
      "n": "按评分",
      "v": "score"
     }
    ]
   }
  ]
 },
 "537625364": {
  "name": "动漫",
  "filters": [
   {
    "key": "sub",
    "name": "分类",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国产动漫",
      "v": "111072202"
     },
     {
      "n": "日韩动漫",
      "v": "470796171"
     },
     {
      "n": "欧美动漫",
      "v": "848113560"
     },
     {
      "n": "港台动漫",
      "v": "802849228"
     },
     {
      "n": "海外动漫",
      "v": "1136194525"
     }
    ]
   },
   {
    "key": "class",
    "name": "剧情",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "情感",
      "v": "情感"
     },
     {
      "n": "科幻",
      "v": "科幻"
     },
     {
      "n": "热血",
      "v": "热血"
     },
     {
      "n": "推理",
      "v": "推理"
     },
     {
      "n": "搞笑",
      "v": "搞笑"
     },
     {
      "n": "冒险",
      "v": "冒险"
     },
     {
      "n": "萝莉",
      "v": "萝莉"
     },
     {
      "n": "校园",
      "v": "校园"
     },
     {
      "n": "动作",
      "v": "动作"
     },
     {
      "n": "机战",
      "v": "机战"
     },
     {
      "n": "运动",
      "v": "运动"
     },
     {
      "n": "战争",
      "v": "战争"
     },
     {
      "n": "少年",
      "v": "少年"
     },
     {
      "n": "少女",
      "v": "少女"
     },
     {
      "n": "社会",
      "v": "社会"
     },
     {
      "n": "原创",
      "v": "原创"
     },
     {
      "n": "亲子",
      "v": "亲子"
     },
     {
      "n": "益智",
      "v": "益智"
     },
     {
      "n": "励志",
      "v": "励志"
     },
     {
      "n": "其他",
      "v": "其他"
     }
    ]
   },
   {
    "key": "area",
    "name": "地区",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国产",
      "v": "国产"
     },
     {
      "n": "日本",
      "v": "日本"
     },
     {
      "n": "欧美",
      "v": "欧美"
     },
     {
      "n": "其他",
      "v": "其他"
     }
    ]
   },
   {
    "key": "year",
    "name": "年份",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "2018",
      "v": "2018"
     },
     {
      "n": "2017",
      "v": "2017"
     },
     {
      "n": "2016",
      "v": "2016"
     },
     {
      "n": "2015",
      "v": "2015"
     },
     {
      "n": "2014",
      "v": "2014"
     },
     {
      "n": "2013",
      "v": "2013"
     },
     {
      "n": "2012",
      "v": "2012"
     },
     {
      "n": "2011",
      "v": "2011"
     },
     {
      "n": "2010",
      "v": "2010"
     },
     {
      "n": "2009",
      "v": "2009"
     },
     {
      "n": "2008",
      "v": "2008"
     },
     {
      "n": "2007",
      "v": "2007"
     },
     {
      "n": "2006",
      "v": "2006"
     },
     {
      "n": "2005",
      "v": "2005"
     },
     {
      "n": "2004",
      "v": "2004"
     }
    ]
   },
   {
    "key": "lang",
    "name": "语言",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国语",
      "v": "国语"
     },
     {
      "n": "英语",
      "v": "英语"
     },
     {
      "n": "粤语",
      "v": "粤语"
     },
     {
      "n": "闽南语",
      "v": "闽南语"
     },
     {
      "n": "韩语",
      "v": "韩语"
     },
     {
      "n": "日语",
      "v": "日语"
     },
     {
      "n": "其它",
      "v": "其它"
     }
    ]
   },
   {
    "key": "by",
    "name": "排序",
    "value": [
     {
      "n": "按时间",
      "v": "time"
     },
     {
      "n": "按人气",
      "v": "hits"
     },
     {
      "n": "按评分",
      "v": "score"
     }
    ]
   }
  ]
 },
 "196344205": {
  "name": "综艺",
  "filters": [
   {
    "key": "sub",
    "name": "分类",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "大陆综艺",
      "v": "919858518"
     },
     {
      "n": "港台综艺",
      "v": "103604850"
     },
     {
      "n": "日韩综艺",
      "v": "133202449"
     },
     {
      "n": "欧美综艺",
      "v": "509290869"
     }
    ]
   },
   {
    "key": "class",
    "name": "剧情",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "选秀",
      "v": "选秀"
     },
     {
      "n": "情感",
      "v": "情感"
     },
     {
      "n": "访谈",
      "v": "访谈"
     },
     {
      "n": "播报",
      "v": "播报"
     },
     {
      "n": "旅游",
      "v": "旅游"
     },
     {
      "n": "音乐",
      "v": "音乐"
     },
     {
      "n": "美食",
      "v": "美食"
     },
     {
      "n": "纪实",
      "v": "纪实"
     },
     {
      "n": "曲艺",
      "v": "曲艺"
     },
     {
      "n": "生活",
      "v": "生活"
     },
     {
      "n": "游戏互动",
      "v": "游戏互动"
     },
     {
      "n": "财经",
      "v": "财经"
     },
     {
      "n": "求职",
      "v": "求职"
     }
    ]
   },
   {
    "key": "area",
    "name": "地区",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "内地",
      "v": "内地"
     },
     {
      "n": "港台",
      "v": "港台"
     },
     {
      "n": "日韩",
      "v": "日韩"
     },
     {
      "n": "欧美",
      "v": "欧美"
     }
    ]
   },
   {
    "key": "year",
    "name": "年份",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "2018",
      "v": "2018"
     },
     {
      "n": "2017",
      "v": "2017"
     },
     {
      "n": "2016",
      "v": "2016"
     },
     {
      "n": "2015",
      "v": "2015"
     },
     {
      "n": "2014",
      "v": "2014"
     },
     {
      "n": "2013",
      "v": "2013"
     },
     {
      "n": "2012",
      "v": "2012"
     },
     {
      "n": "2011",
      "v": "2011"
     },
     {
      "n": "2010",
      "v": "2010"
     },
     {
      "n": "2009",
      "v": "2009"
     },
     {
      "n": "2008",
      "v": "2008"
     },
     {
      "n": "2007",
      "v": "2007"
     },
     {
      "n": "2006",
      "v": "2006"
     },
     {
      "n": "2005",
      "v": "2005"
     },
     {
      "n": "2004",
      "v": "2004"
     }
    ]
   },
   {
    "key": "lang",
    "name": "语言",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "国语",
      "v": "国语"
     },
     {
      "n": "英语",
      "v": "英语"
     },
     {
      "n": "粤语",
      "v": "粤语"
     },
     {
      "n": "闽南语",
      "v": "闽南语"
     },
     {
      "n": "韩语",
      "v": "韩语"
     },
     {
      "n": "日语",
      "v": "日语"
     },
     {
      "n": "其它",
      "v": "其它"
     }
    ]
   },
   {
    "key": "by",
    "name": "排序",
    "value": [
     {
      "n": "按时间",
      "v": "time"
     },
     {
      "n": "按人气",
      "v": "hits"
     },
     {
      "n": "按评分",
      "v": "score"
     }
    ]
   }
  ]
 },
 "106664015": {
  "name": "短剧",
  "filters": [
   {
    "key": "sub",
    "name": "分类",
    "value": [
     {
      "n": "全部",
      "v": ""
     },
     {
      "n": "短剧大全",
      "v": "201214996"
     },
     {
      "n": "AI漫剧",
      "v": "355575829"
     }
    ]
   },
   {
    "key": "by",
    "name": "排序",
    "value": [
     {
      "n": "按时间",
      "v": "time"
     },
     {
      "n": "按人气",
      "v": "hits"
     },
     {
      "n": "按评分",
      "v": "score"
     }
    ]
   }
  ]
 }
}''')
_STATIC_FILTERS = {_k: (_v.get("filters") if isinstance(_v, dict) else _v) for _k, _v in _STATIC_FILTERS_RAW.items()}

# 伦理片公开可达 vid 快照 7663 条（已排序 delta varint + base64）
_ADULT_B64 = r"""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"""

_SUB_TO_BASE = {}
_FILTER_SETS = {}
_SUB_VALS = {}
for _btid, _groups in _STATIC_FILTERS.items():
    _sets = {}
    _subs = set()
    for _g in _groups:
        _k = _g.get("key", "")
        _vals = set()
        for _it in _g.get("value", []):
            _v = str(_it.get("v", "") or "")
            if _v:
                _vals.add(_v)
                if _k == "sub":
                    _subs.add(_v)
        _sets[_k] = _vals
    _FILTER_SETS[_btid] = _sets
    _SUB_VALS[_btid] = _subs
    for _stid in _subs:
        _SUB_TO_BASE[_stid] = _btid


def _decode_adult_snapshot():
    out = set()
    try:
        raw = base64.b64decode("".join(_ADULT_B64.split()))
        prev = 0
        num = 0
        shift = 0
        for b in raw:
            num |= (b & 0x7f) << shift
            if b & 0x80:
                shift += 7
            else:
                prev += num
                out.add(str(prev))
                num = 0
                shift = 0
    except Exception:
        return set()
    return out


_ADULT_IDS_BASE = _decode_adult_snapshot()


def _attr(tag, name):
    try:
        m = re.search(
            r'(?is)(?<![-\w])' + re.escape(name) +
            r'\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', tag or "")
        if not m:
            return ""
        return m.group(1) if m.group(1) is not None else (
            m.group(2) if m.group(2) is not None else (m.group(3) or ""))
    except Exception:
        return ""


def _strip_tags(s):
    try:
        return _html.unescape(re.sub(r'<[^>]+>', '', s or ''))
    except Exception:
        return s or ''


def _clean(s):
    try:
        s = _html.unescape(str(s if s is not None else ''))
        s = s.replace('\xa0', ' ').replace('\u3000', ' ')
        s = re.sub(r'\s+', ' ', s)
        return s.strip()
    except Exception:
        return ''


def _block_text(s):
    try:
        s = re.sub(r'(?is)<br\s*/?>', '\n', s or '')
        s = re.sub(r'(?is)</p\s*>', '\n', s)
        s = re.sub(r'(?is)<[^>]+>', '', s)
        s = _html.unescape(s)
        s = s.replace('\xa0', ' ').replace('\u3000', ' ')
        lines = []
        for line in s.splitlines():
            line = re.sub(r'[ \t\r\f\v]+', ' ', line).strip()
            if line:
                lines.append(line)
        return '\n'.join(lines)
    except Exception:
        return _clean(s)


def _abs_url(u, base):
    try:
        u = _clean(u).replace('\\/', '/')
        if not u:
            return ''
        if u.startswith('//'):
            return 'https:' + u
        if re.match(r'^https?://', u, re.I):
            return u
        return urllib.parse.urljoin(base or HOST, u)
    except Exception:
        return u or ''


def _extract_json_var(html_text, pattern):
    try:
        m = re.search(pattern + r'\s*(\{[\s\S]*?\})\s*(?:;|</script>)',
                      html_text or '', re.I)
        if not m:
            return None
        return json.loads(m.group(1))
    except Exception:
        return None


def _extract_js_object(html_text, marker):
    """从 JS 赋值语句中按花括号配对提取对象并 json.loads（忽略字符串内花括号）。"""
    try:
        text = html_text or ''
        pos = text.find(marker)
        if pos < 0:
            return None
        i = text.find('{', pos + len(marker))
        if i < 0:
            return None
        depth = 0
        in_str = False
        quote = ''
        esc = False
        for j in range(i, len(text)):
            c = text[j]
            if in_str:
                if esc:
                    esc = False
                elif c == '\\':
                    esc = True
                elif c == quote:
                    in_str = False
            else:
                if c in ('"', "'"):
                    in_str = True
                    quote = c
                elif c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        return json.loads(text[i:j + 1])
    except Exception:
        return None
    return None


def _find_media_url(text):
    try:
        t = (text or '').replace('\\/', '/')
        for pat in (
            r'["\'](https?://[^"\'\s<>]+?\.(?:m3u8|mp4)(?:\?[^"\'\s<>]*)?)["\']',
            r'(https?://[^"\'\s<>]+?\.(?:m3u8|mp4)(?:\?[^"\'\s<>]*)?)',
        ):
            m = re.search(pat, t, re.I)
            if m:
                return _clean(m.group(1))
    except Exception:
        pass
    return ""


class Spider(_BaseSpider):
    def log(self, *args, **kwargs):
        try:
            print("[senheyangguang]", *args)
        except Exception:
            pass

    def getName(self):
        return NAME

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if isinstance(extend, str) and extend else (extend or {})
        except Exception:
            self.extend = {}
        if not isinstance(self.extend, dict):
            self.extend = {}
        self.site_url = (self.extend.get("site") or HOST).rstrip("/")
        # 实测：站内 HTML 携带 Referer 会触发 Cloudflare challenge，必须不带 Referer
        self.headers = {
            'User-Agent': UA,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Connection': 'keep-alive',
        }
        self._session = None
        self._play_cache = {}
        self._play_cache_lock = threading.Lock()
        self._player_cfg = (0.0, {})
        self._home_cache = (0.0, None)
        self._home_warm_started = False
        self._adult_ids = set(_ADULT_IDS_BASE)
        self._adult_ts = 0.0
        self._adult_lock = threading.Lock()
        self._meta_cache = {}
        self.log("init site=%s adult_snapshot=%d" % (self.site_url, len(self._adult_ids)))

    # ===================== 基础网络 =====================
    def _ensure(self):
        if self._session is None:
            import requests
            s = requests.Session()
            try:
                s.verify = False
            except Exception:
                pass
            try:
                import urllib3
                urllib3.disable_warnings()
            except Exception:
                pass
            ad = requests.adapters.HTTPAdapter(pool_connections=12, pool_maxsize=12, max_retries=0)
            s.mount('https://', ad)
            s.mount('http://', ad)
            self._session = s
        return self._session

    def _busted(self, url):
        try:
            u = _abs_url(url, self.site_url)
            if u and u.lower().startswith(self.site_url.lower()):
                return u + ('&' if '?' in u else '?') + '_rua_cb=%d' % int(time.time() * 1000000)
            return u
        except Exception:
            return url or ''

    def _get(self, url, timeout=15, tries=4, headers=None):
        url = _abs_url(url, self.site_url)
        if not url:
            return None
        for attempt in range(max(1, int(tries))):
            try:
                h = dict(self.headers)
                if headers:
                    h.update(headers)
                r = self._ensure().get(url, headers=h, timeout=timeout,
                                       verify=False, allow_redirects=True)
                if r.status_code == 200 and r.content:
                    try:
                        r.encoding = 'utf-8'
                    except Exception:
                        pass
                    return r
                if r.status_code == 404:
                    return None
                if r.status_code in (403, 429, 500, 502, 503, 504):
                    time.sleep(0.25 * (attempt + 1))
            except Exception as e:
                if attempt >= 1:
                    self.log("GET ERR(%d) %s: %s" % (attempt + 1, url[:120], e))
                time.sleep(0.25 * (attempt + 1))
        return None

    def _get_html(self, url, timeout=15, tries=4, headers=None):
        u = self._busted(url)
        r = self._get(u, timeout=timeout, tries=tries, headers=headers)
        if r is not None and getattr(r, 'status_code', 0) == 200:
            return r.text or ''
        return ''

    def _get_external(self, url, timeout=10, tries=2):
        u = _clean(url).replace('\\/', '/')
        if not u:
            return ''
        if u.startswith('//'):
            u = 'https:' + u
        for attempt in range(max(1, int(tries))):
            try:
                r = self._ensure().get(
                    u, timeout=timeout, verify=False, allow_redirects=True,
                    headers={'User-Agent': UA,
                             'Accept': 'text/html,application/xhtml+xml,application/json,*/*;q=0.8',
                             'Accept-Language': 'zh-CN,zh;q=0.9'})
                if r.status_code == 200 and r.content:
                    try:
                        r.encoding = 'utf-8'
                    except Exception:
                        pass
                    return r.text or ''
                if r.status_code in (403, 404):
                    return ''
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(0.3 * (attempt + 1))
            except Exception:
                time.sleep(0.3 * (attempt + 1))
        return ''

    # ===================== 伦理过滤 =====================
    def _is_adult(self, vid):
        try:
            return str(vid) in getattr(self, '_adult_ids', _ADULT_IDS_BASE)
        except Exception:
            return False

    def _refresh_adult(self, force=False):
        try:
            now = time.time()
            if not force and (now - getattr(self, '_adult_ts', 0.0)) < 180.0:
                return
            with self._adult_lock:
                now = time.time()
                if not force and (now - getattr(self, '_adult_ts', 0.0)) < 180.0:
                    return
                h = self._get_html(self.site_url + "/catalog/id/%s.htm" % _ADULT_TID,
                                   timeout=8, tries=1)
                if h:
                    ids = re.findall(r'/detail_(\d+)\.htm', h)
                    if ids:
                        self._adult_ids.update(ids)
                self._adult_ts = now
        except Exception as e:
            self.log("refresh_adult ERR:", e)

    # ===================== 卡片/页头解析 =====================
    def _parse_cards(self, html_text, drop_adult=False):
        out = []
        seen = set()
        for m in re.finditer(r'(?is)<li\b[^>]*>([\s\S]*?)</li>', html_text or ''):
            block = m.group(1)
            if 'netflix-vodlist__box' not in block:
                continue
            hm = re.search(r'href\s*=\s*["\']([^"\']*?/detail_(\d+)\.htm)["\']',
                           block, re.I)
            if not hm:
                continue
            vid = hm.group(2)
            if drop_adult and self._is_adult(vid):
                continue
            if vid in seen:
                continue
            seen.add(vid)

            title = ""
            tm = re.search(
                r'(?is)<h4\b[^>]*class\s*=\s*["\'][^"\']*\btitle\b[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</h4>', block, re.I)
            if tm:
                title = _clean(_strip_tags(tm.group(1)))
            thumb_tag = ""
            am = re.search(
                r'(?is)<a\b[^>]*class\s*=\s*["\'][^"\']*\bnetflix-vodlist__thumb\b[^"\']*["\'][^>]*>',
                block, re.I)
            if am:
                thumb_tag = am.group(0)
                if not title:
                    title = _clean(_attr(thumb_tag, 'title'))
            if not title:
                am2 = re.search(
                    r'(?is)<a\b[^>]*href\s*=\s*["\'][^"\']*detail_\d+\.htm["\'][^>]*>',
                    block, re.I)
                if am2:
                    title = _clean(_attr(am2.group(0), 'title'))
            if not title:
                title = "视频"

            pic = ""
            if thumb_tag:
                pic = (_attr(thumb_tag, "data-original") or
                       _attr(thumb_tag, "data-src"))
            imgm = re.search(r'(?is)<img\b[^>]*>', block, re.I)
            if not pic and imgm:
                tag = imgm.group(0)
                pic = (_attr(tag, "data-original") or _attr(tag, "data-src") or
                       _attr(tag, "src"))
            pic = _abs_url(pic, self.site_url)
            if not pic or "load.gif" in pic.lower():
                pic = DEFAULT_PIC

            remark = ""
            rm = re.search(
                r'(?is)<span\b[^>]*class\s*=\s*["\'][^"\']*\bpic-text\b[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</span>', block, re.I)
            if rm:
                remark = _clean(_strip_tags(rm.group(1)))
            out.append({
                "vod_id": vid,
                "vod_name": title[:100],
                "vod_pic": pic,
                "vod_remarks": remark,
                "vod_subtitle": "",
            })
        return out

    def _parse_search_cards(self, html_text, drop_adult=False):
        out = []
        seen = set()
        for m in re.finditer(
                r'(?is)<li\b[^>]*class\s*=\s*["\'][^"\']*\bnetflix-search-item\b[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</li>', html_text or ''):
            block = m.group(1)
            hm = re.search(r'href\s*=\s*["\']([^"\']*?/detail_(\d+)\.htm)["\']',
                           block, re.I)
            if not hm:
                continue
            vid = hm.group(2)
            if drop_adult and self._is_adult(vid):
                continue
            if vid in seen:
                continue
            seen.add(vid)
            title = ""
            tm = re.search(r'(?is)<h4\b[^>]*>([\s\S]*?)</h4>', block, re.I)
            if tm:
                title = _clean(_strip_tags(tm.group(1)))
            am = re.search(r'(?is)<a\b[^>]*class\s*=\s*["\'][^"\']*netflix-vodlist__thumb\b[^"\']*["\'][^>]*>',
                           block, re.I)
            if not title and am:
                title = _clean(_attr(am.group(0), 'title'))
            if not title:
                title = "视频"
            pic = ""
            if am:
                pic = (_attr(am.group(0), "data-original") or _attr(am.group(0), "data-src"))
            imgm = re.search(r'(?is)<img\b[^>]*>', block, re.I)
            if not pic and imgm:
                tag = imgm.group(0)
                pic = (_attr(tag, "data-original") or _attr(tag, "data-src") or _attr(tag, "src"))
            pic = _abs_url(pic, self.site_url)
            if not pic or "load.gif" in pic.lower():
                pic = DEFAULT_PIC
            remark = ""
            rm = re.search(
                r'(?is)<span\b[^>]*class\s*=\s*["\'][^"\']*\bpic-text\b[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</span>', block, re.I)
            if rm:
                remark = _clean(_strip_tags(rm.group(1)))
            out.append({
                "vod_id": vid,
                "vod_name": title[:100],
                "vod_pic": pic,
                "vod_remarks": remark,
                "vod_subtitle": "",
            })
        return out

    def _is_category_html(self, html_text):
        h = html_text or ''
        return ('netflix-filter-panel' in h or 'netflix-screen__list' in h) and \
               ('netflix-vodlist' in h or 'netflix-vodlist__box' in h)

    def _parse_page_info(self, html_text):
        h = html_text or ''
        total = 0
        tag = re.search(r'<[^>]*\bid\s*=\s*["\']nf-real-total["\'][^>]*>', h, re.I)
        if tag:
            ds = _attr(tag.group(0), 'data-total')
            if ds and re.match(r'^\d+$', ds.strip()):
                total = int(ds.strip())
        pc = 1
        pg = re.search(
            r'(?is)<ul\b[^>]*class\s*=\s*["\'][^"\']*\bnetflix-page\b[^"\']*["\'][^>]*>'
            r'([\s\S]*?)</ul>', h, re.I)
        if pg:
            txt = _strip_tags(pg.group(1))
            mm = re.search(r'(\d+)\s*/\s*(\d+)', txt)
            if mm:
                try:
                    pc = max(1, int(mm.group(2)))
                except Exception:
                    pc = 1
            else:
                nums = re.findall(r'/page/(\d+)', pg.group(1), re.I)
                if nums:
                    try:
                        pc = max(1, max(int(x) for x in nums))
                    except Exception:
                        pc = 1
        return {'total': max(0, total), 'pagecount': max(1, pc)}

    # ===================== 契约: 首页 =====================
    def homeContent(self, filter=False):
        try:
            return {
                'class': copy.deepcopy(_CLASSES),
                'filters': copy.deepcopy(_STATIC_FILTERS),
            }
        except Exception as e:
            self.log("homeContent ERR:", e)
            return {'class': [], 'filters': {}}

    def _warm_home_cards(self):
        try:
            self._refresh_adult()
            h = self._get_html(self.site_url + '/', timeout=10, tries=2)
            cards = self._parse_cards(h, drop_adult=True) if h else []
            if cards:
                self._home_cache = (time.time(), cards)
                self.log("home warm cards=%d" % len(cards))
        except Exception as e:
            self.log("home warm ERR:", e)
        finally:
            self._home_warm_started = False

    def homeVideoContent(self):
        try:
            now = time.time()
            ts, cards = self._home_cache
            if cards and now - ts < 30:
                return {'list': cards}
            if not self._home_warm_started:
                self._home_warm_started = True
                threading.Thread(target=self._warm_home_cards, daemon=True).start()
            return {'list': cards or []}
        except Exception as e:
            self.log("homeVideoContent ERR:", e)
            return {'list': []}

    # ===================== 契约: 分类/筛选 =====================
    def _norm_extend(self, extend):
        if isinstance(extend, str):
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        if not isinstance(extend, dict):
            extend = {}
        return extend

    def _val(self, ext, key):
        v = ext.get(key) if isinstance(ext, dict) else ""
        if v is None:
            return ""
        if isinstance(v, (list, tuple)):
            v = v[0] if v else ""
        return _clean(str(v))

    def _category_url(self, tid, page, extend=None):
        ext = self._norm_extend(extend)
        tid = _clean(str(tid or ""))
        base_tid = _SUB_TO_BASE.get(tid, tid)
        if base_tid not in _STATIC_FILTERS:
            return ""
        if tid == _ADULT_TID or base_tid == _ADULT_TID:
            return ""
        sub = self._val(ext, 'sub')
        if sub and sub in _SUB_VALS.get(base_tid, set()):
            use_tid = sub
        elif tid in _SUB_TO_BASE and _SUB_TO_BASE.get(tid) == base_tid:
            use_tid = tid
        else:
            use_tid = base_tid
        if use_tid == _ADULT_TID:
            return ""
        sets = _FILTER_SETS.get(base_tid, {})
        vals = {}
        for key in ('class', 'area', 'year', 'lang', 'by'):
            v = self._val(ext, key)
            vals[key] = v if (v and v in sets.get(key, set())) else ""
        try:
            pg = max(1, int(page or 1))
        except Exception:
            pg = 1
        parts = ['catalog']
        if vals['area']:
            parts += ['area', urllib.parse.quote(vals['area'], safe='')]
        if vals['by']:
            parts += ['by', vals['by']]
        if vals['class']:
            parts += ['class', urllib.parse.quote(vals['class'], safe='')]
        parts += ['id', use_tid]
        if vals['lang']:
            parts += ['lang', urllib.parse.quote(vals['lang'], safe='')]
        if pg > 1:
            parts += ['page', str(pg)]
        if vals['year']:
            parts += ['year', urllib.parse.quote(str(vals['year']), safe='')]
        return self.site_url + '/' + '/'.join(parts) + '.htm'

    def _get_category_meta(self, url):
        try:
            h = self._get_html(url, timeout=15, tries=4)
            if not h or not self._is_category_html(h):
                return None
            info = self._parse_page_info(h)
            return {'total': info['total'], 'pagecount': info['pagecount']}
        except Exception:
            return None

    def categoryContent(self, tid, pg, filter, extend):
        page = 1
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        try:
            base_tid = _SUB_TO_BASE.get(_clean(str(tid or '')), _clean(str(tid or '')))
            if not base_tid or base_tid not in _STATIC_FILTERS or base_tid == _ADULT_TID:
                return {'list': [], 'page': page, 'pagecount': 1,
                        'limit': _SHOW_LIMIT, 'total': 0}
            self._refresh_adult()
            url = self._category_url(tid, page, extend)
            if not url:
                return {'list': [], 'page': page, 'pagecount': 1,
                        'limit': _SHOW_LIMIT, 'total': 0}
            h = self._get_html(url, timeout=15, tries=4)
            if h and self._is_category_html(h):
                cards = self._parse_cards(h, drop_adult=True)
                info = self._parse_page_info(h)
                total = info['total']
                pagecount = info['pagecount']
                self.log("category tid=%s page=%s cards=%d total=%d pages=%d" % (
                    tid, page, len(cards), total, pagecount))
                return {'list': cards, 'page': page, 'pagecount': pagecount,
                        'limit': _SHOW_LIMIT, 'total': total}
            # 站点第 100 页之后不提供真实分类列表（404 或随机详情兜底页）：
            # 保留站点第 1 页页头的 total/pagecount，不伪造卡片。
            if page > 1:
                first_url = self._category_url(tid, 1, extend)
                meta = None
                if first_url:
                    ck = first_url
                    now = time.time()
                    hit = self._meta_cache.get(ck)
                    if hit and now - hit[0] < 20:
                        meta = hit[1]
                    else:
                        meta = self._get_category_meta(first_url)
                        if meta:
                            self._meta_cache[ck] = (now, meta)
                if meta:
                    self.log("category invalid page=%s fallback meta total=%d pages=%d url=%s" % (
                        page, meta['total'], meta['pagecount'], url[:150]))
                    return {'list': [], 'page': page, 'pagecount': meta['pagecount'],
                            'limit': _SHOW_LIMIT, 'total': meta['total']}
            self.log("category empty/invalid page=%s url=%s" % (page, url[:150]))
            return {'list': [], 'page': page, 'pagecount': 1,
                    'limit': _SHOW_LIMIT, 'total': 0}
        except Exception as e:
            self.log("categoryContent ERR:", e)
            return {'list': [], 'page': page, 'pagecount': 1,
                    'limit': _SHOW_LIMIT, 'total': 0}

    # ===================== 契约: 搜索 =====================
    def _search_url(self, kw, page):
        q = urllib.parse.quote(_clean(kw), safe='')
        if page <= 1:
            return self.site_url + "/query.htm?wd=" + q
        return "%s/query/page/%d/wd/%s.htm" % (self.site_url, page, q)

    def searchContent(self, key, quick=False, pg="1"):
        page = 1
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        kw = _clean(key)
        try:
            if not kw:
                return {'list': [], 'page': 1, 'pagecount': 1,
                        'limit': _SEARCH_LIMIT, 'total': 0}
            self._refresh_adult()
            url = self._search_url(kw, page)
            h = self._get_html(url, timeout=15, tries=4)
            if not h:
                return {'list': [], 'page': page, 'pagecount': 1,
                        'limit': _SEARCH_LIMIT, 'total': 0}
            cards = self._parse_search_cards(h, drop_adult=True)
            info = self._parse_page_info(h)
            total = info['total']
            pagecount = info['pagecount']
            if '#searchList' not in h and not cards:
                total = 0
                pagecount = 1
            self.log("search kw=%s page=%s cards=%d total=%d pages=%d" % (
                kw, page, len(cards), total, pagecount))
            return {'list': cards, 'page': page, 'pagecount': pagecount,
                    'limit': _SEARCH_LIMIT, 'total': total}
        except Exception as e:
            self.log("searchContent ERR:", e)
            return {'list': [], 'page': page, 'pagecount': 1,
                    'limit': _SEARCH_LIMIT, 'total': 0}

    def searchContentPage(self, key, quick=False, pg="1"):
        try:
            return self.searchContent(key, quick, pg)
        except Exception:
            return {'list': [], 'page': 1, 'pagecount': 1,
                    'limit': _SEARCH_LIMIT, 'total': 0}

    # ===================== 契约: 详情 =====================
    def _detail_url(self, vid):
        raw = _clean(str(vid if vid is not None else ''))
        if not raw:
            return '', ''
        m = re.search(r'/detail_(\d+)\.htm', raw)
        if m:
            return self.site_url + '/detail_%s.htm' % m.group(1), m.group(1)
        m = re.search(r'/watch_(\d+)_\d+_\d+\.htm', raw)
        if m:
            return self.site_url + '/detail_%s.htm' % m.group(1), m.group(1)
        m = re.match(r'^(\d+)$', raw)
        if m:
            return self.site_url + '/detail_%s.htm' % m.group(1), m.group(1)
        m = re.search(r'(\d+)(?:\.htm)?$', raw)
        if m:
            return self.site_url + '/detail_%s.htm' % m.group(1), m.group(1)
        return '', ''

    def _parse_detail_lines(self, html_text):
        lines = []
        try:
            tabs = []
            seen_tabs = set()
            for m in re.finditer(
                    r'(?is)<a\b[^>]*href\s*=\s*["\']#playlist-(\d+)["\'][^>]*>'
                    r'([\s\S]*?)</a>', html_text or '', re.I):
                pid = m.group(1)
                if pid in seen_tabs:
                    continue
                seen_tabs.add(pid)
                nm = _clean(_strip_tags(m.group(2))) or ("线路%d" % (len(tabs) + 1))
                tabs.append((pid, nm))
            panels = {}
            for m in re.finditer(
                    r'(?is)<div\b[^>]*id\s*=\s*["\']playlist-(\d+)["\'][^>]*>'
                    r'([\s\S]*?)</div>', html_text or '', re.I):
                panels.setdefault(m.group(1), m.group(2))
            for pid, name in tabs:
                body = panels.get(pid, '')
                eps = []
                seen_eps = set()
                for am in re.finditer(
                        r'(?is)<a\b[^>]*href\s*=\s*["\']([^"\']*/watch_\d+_\d+_\d+\.htm[^"\']*)["\'][^>]*>'
                        r'([\s\S]*?)</a>', body, re.I):
                    href = am.group(1).split('#')[0]
                    full = _abs_url(href, self.site_url)
                    if not full or full in seen_eps:
                        continue
                    seen_eps.add(full)
                    label = _clean(_strip_tags(am.group(2)))
                    if not label:
                        label = _clean(_attr(am.group(0), 'title'))
                    label = label.replace('$', ' ').replace('#', ' ').strip() or '播放'
                    nm = re.search(r'/watch_\d+_\d+_(\d+)\.htm', full)
                    nid = 0
                    try:
                        nid = int(nm.group(1)) if nm else 0
                    except Exception:
                        nid = 0
                    eps.append((nid, label, full))
                if not eps:
                    continue
                eps.sort(key=lambda x: (x[0] if x[0] > 0 else 10 ** 9))
                lines.append((name, ["%s$%s" % (x[1], x[2]) for x in eps]))
        except Exception as e:
            self.log("detail lines ERR:", e)
        return lines

    def _parse_detail(self, html_text, vid):
        h = html_text or ''
        title = ''
        tm = re.search(
            r'(?is)<div\b[^>]*class\s*=\s*["\'][^"\']*netflix-content__detail[^"\']*["\'][^>]*>'
            r'[\s\S]*?<h1\b[^>]*>([\s\S]*?)</h1>', h, re.I)
        if tm:
            title = _clean(_strip_tags(tm.group(1)))
        if not title:
            tm = re.search(r'(?is)<h1\b[^>]*>([\s\S]*?)</h1>', h, re.I)
            if tm:
                title = _clean(_strip_tags(tm.group(1)))

        pic = ''
        om = re.search(r'(?is)<meta\b[^>]*property\s*=\s*["\']og:image["\'][^>]*>', h)
        if om:
            pic = _attr(om.group(0), 'content')
        if not pic:
            im = re.search(r'(?is)<img\b[^>]*>', h)
            if im:
                pic = _attr(im.group(0), 'data-original') or _attr(im.group(0), 'src')
        pic = _abs_url(pic, self.site_url)
        if not pic or 'load.gif' in pic.lower():
            pic = DEFAULT_PIC

        score = ''
        rm = re.search(r'(?is)<[^>]*\bid\s*=\s*["\']rating["\'][^>]*>', h)
        if rm:
            score = _clean(_attr(rm.group(0), 'data-score'))
        if not score:
            sm = re.search(r'(?is)<[^>]*\bdata-score\s*=\s*["\']([^"\']+)["\'][^>]*>', h)
            if sm:
                score = _clean(sm.group(1))
        if score in ('0', '0.0', '0.00', '暂无', '-'):
            score = ''

        main_type = ''
        genres = ''
        area = ''
        year = ''
        actor_raw = ''
        director = ''
        update_raw = ''
        for pm in re.finditer(
                r'(?is)<p\b[^>]*class\s*=\s*["\'][^"\']*\bdata\b[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</p>', h, re.I):
            txt = _clean(_strip_tags(pm.group(1)))
            if not txt:
                continue
            if ('分类' in txt and '地区' in txt and '年份' in txt):
                mm = re.match(
                    r'^.*?分类\s*[：:]\s*(.*?)\s*地区\s*[：:]\s*(.*?)\s*年份\s*[：:]\s*(.*)$',
                    txt)
                if mm:
                    cpart = _clean(mm.group(1))
                    area = _clean(mm.group(2))
                    year = _clean(mm.group(3))
                    sp = re.split(r'\s*/\s*', cpart, 1)
                    main_type = _clean(sp[0]) if sp else ''
                    genres = _clean(sp[1]) if len(sp) > 1 else ''
            elif re.match(r'^主演\s*[：:]', txt):
                actor_raw = _clean(re.sub(r'^主演\s*[：:]\s*', '', txt))
            elif re.match(r'^导演\s*[：:]', txt):
                director = _clean(re.sub(r'^导演\s*[：:]\s*', '', txt))
            elif re.match(r'^更新\s*[：:]', txt):
                update_raw = _clean(re.sub(r'^更新\s*[：:]\s*', '', txt))

        # JSON-LD：语言、题材、别名、简介兜底
        ld_lang = []
        ld_genre = []
        ld_desc = ''
        ld_alt = []
        for lm in re.finditer(
                r'(?is)<script\b[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>'
                r'([\s\S]*?)</script>', h):
            try:
                obj = json.loads(lm.group(1))
            except Exception:
                continue
            objs = obj if isinstance(obj, list) else [obj]
            for o in objs:
                if not isinstance(o, dict):
                    continue
                if isinstance(o.get('@graph'), list):
                    objs.extend([x for x in o.get('@graph') if isinstance(x, dict)])
                lv = o.get('inLanguage')
                if isinstance(lv, list):
                    for x in lv:
                        x = _clean(x)
                        if x and x not in ld_lang:
                            ld_lang.append(x)
                elif isinstance(lv, str):
                    x = _clean(lv)
                    if x and x not in ld_lang:
                        ld_lang.append(x)
                gv = o.get('genre')
                if isinstance(gv, list):
                    for x in gv:
                        x = _clean(x)
                        if x and x not in ld_genre:
                            ld_genre.append(x)
                elif isinstance(gv, str):
                    x = _clean(gv)
                    if x and x not in ld_genre:
                        ld_genre.append(x)
                if not ld_desc and o.get('description'):
                    ld_desc = _clean(o.get('description'))
                av = o.get('alternateName')
                if isinstance(av, list):
                    for x in av:
                        x = _clean(x)
                        if x and x not in ld_alt:
                            ld_alt.append(x)
                elif isinstance(av, str):
                    x = _clean(av)
                    if x and x not in ld_alt:
                        ld_alt.append(x)

        descs = []
        for dm in re.finditer(
                r'(?is)<p\b[^>]*class\s*=\s*["\'][^"\']*netflix-desc-text[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</p>', h, re.I):
            txt = _block_text(dm.group(1))
            if txt and txt not in descs:
                descs.append(txt)
        desc = "\n".join(descs).strip()
        if not desc:
            desc = ld_desc

        actor_parts = []
        for x in re.split(r'[,，、]', actor_raw):
            x = _clean(x)
            if x and x not in actor_parts:
                actor_parts.append(x)
        actor = ",".join(actor_parts)

        status = ''
        date = ''
        if update_raw:
            dm = re.search(r'(\d{4}-\d{2}-\d{2})', update_raw)
            if dm:
                date = dm.group(1)
                status = _clean(update_raw.replace(date, '').strip(' /·-'))
            else:
                status = update_raw
        if not status:
            pm = re.search(
                r'(?is)<span\b[^>]*class\s*=\s*["\'][^"\']*\bpic-text\b[^"\']*["\'][^>]*>'
                r'([\s\S]*?)</span>', h, re.I)
            if pm:
                status = _clean(_strip_tags(pm.group(1)))

        sub_parts = []
        if ld_alt:
            sub_parts.append("又名：" + " / ".join(ld_alt))
        if date:
            sub_parts.append("更新：" + date)
        elif update_raw:
            sub_parts.append("更新：" + update_raw)
        subtitle = " · ".join(sub_parts)

        vod_class = genres or ", ".join(ld_genre) or main_type
        vod_lang = " / ".join(ld_lang)
        content = INTRO_PREFIX + ("\n" + desc if desc else "")
        lines = self._parse_detail_lines(h)
        return {
            'title': title,
            'pic': pic,
            'score': score,
            'remarks': status,
            'actor': actor,
            'director': director,
            'content': content,
            'subtitle': subtitle,
            'class': vod_class,
            'year': year,
            'area': area,
            'lang': vod_lang,
            'lines': lines,
        }

    def detailContent(self, ids):
        try:
            if not ids:
                return {'list': []}
            raw_id = ids[0] if isinstance(ids, (list, tuple)) else ids
            if isinstance(raw_id, dict):
                raw_id = raw_id.get('vod_id') or raw_id.get('id') or ''
            url, vid = self._detail_url(raw_id)
            if not url or not vid:
                return {'list': []}
            if self._is_adult(vid):
                self.log("detail block adult vid=%s" % vid)
                return {'list': []}
            self._refresh_adult()
            if self._is_adult(vid):
                self.log("detail block adult(new) vid=%s" % vid)
                return {'list': []}
            h = self._get_html(url, timeout=15, tries=4)
            if not h:
                self.log("detail EMPTY vid=%s" % vid)
                return {'list': []}
            # 命中伦理片面包屑/分类即拒绝
            if ('/type_%s.htm' % _ADULT_TID) in h or \
                    ('/catalog/id/%s.htm' % _ADULT_TID) in h or \
                    re.search(r'<a\b[^>]*>\s*伦理片\s*</a>', h, re.I):
                self._adult_ids.add(vid)
                self.log("detail block adult(breadcrumb) vid=%s" % vid)
                return {'list': []}
            # 防止站点未知路径回退随机详情页
            om = re.search(r'(?is)<meta\b[^>]*property\s*=\s*["\']og:url["\'][^>]*>', h)
            if om:
                ogurl = _attr(om.group(0), 'content')
                if ogurl and ('/detail_%s.htm' % vid) not in ogurl:
                    self.log("detail canonical mismatch vid=%s og=%s" % (vid, ogurl[:120]))
                    return {'list': []}
            d = self._parse_detail(h, vid)
            if not d.get('title') and not d.get('lines'):
                self.log("detail invalid vid=%s" % vid)
                return {'list': []}
            lines = d.get('lines') or []
            froms = [x[0] for x in lines]
            play_urls = ['#'.join(x[1]) for x in lines]
            vod = {
                'vod_id': vid,
                'vod_name': (d.get('title') or '')[:120],
                'vod_pic': d.get('pic') or DEFAULT_PIC,
                'vod_content': d.get('content') or INTRO_PREFIX,
                'vod_actor': d.get('actor') or '',
                'vod_director': d.get('director') or '',
                'vod_score': d.get('score') or '',
                'vod_remarks': d.get('remarks') or '',
                'vod_class': d.get('class') or '',
                'vod_year': d.get('year') or '',
                'vod_area': d.get('area') or '',
                'vod_lang': d.get('lang') or '',
                'vod_subtitle': d.get('subtitle') or '',
                'vod_play_from': "$$$".join(froms),
                'vod_play_url': "$$$".join(play_urls),
            }
            self.log("detail vid=%s name=%s remarks=%s class=%s area=%s year=%s lang=%s lines=%d from=%s" % (
                vid, (d.get('title') or '')[:28], d.get('remarks') or '-',
                d.get('class') or '-', d.get('area') or '-', d.get('year') or '-',
                d.get('lang') or '-', len(lines), "$$$".join(froms)))
            return {'list': [vod]}
        except Exception as e:
            self.log("detailContent ERR:", e)
            return {'list': []}

    # ===================== 契约: 播放解析 =====================
    def _load_player_config(self):
        try:
            now = time.time()
            ts, cfg = self._player_cfg
            if cfg and now - ts < 300:
                return cfg
            h = self._get_html(self.site_url + '/static/js/playerconfig.js',
                               timeout=10, tries=2)
            if not h:
                return cfg or {}
            obj = _extract_js_object(h, 'MacPlayerConfig.player_list')
            if isinstance(obj, dict):
                self._player_cfg = (now, obj)
                return obj
        except Exception as e:
            self.log("playerconfig ERR:", e)
        return {}

    def _decode_mac_url(self, u, encrypt):
        val = _clean(u).replace('\\/', '/')
        try:
            enc = int(encrypt or 0)
        except Exception:
            enc = 0
        if enc == 1:
            try:
                val = urllib.parse.unquote(val)
            except Exception:
                pass
        elif enc == 2:
            try:
                v1 = base64.b64decode(val).decode('utf-8', 'ignore')
                val = base64.b64decode(v1).decode('utf-8', 'ignore')
            except Exception:
                pass
        return val

    def playerContent(self, flag, id, vipFlags=None):
        play_url = ""
        try:
            raw = _clean(id)
            if not raw:
                return {'parse': 1, 'playUrl': '', 'url': '',
                        'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}
            if raw.startswith('http'):
                play_url = raw
            elif raw.startswith('/'):
                play_url = self.site_url + raw
            else:
                play_url = _abs_url(raw, self.site_url)
            # 伦理片/成人片播放直链兜底拦截（即使拿到旧播放页链接也不解析）
            vm = re.search(r'/(?:watch|detail)_(\d+)(?:_|\.)', play_url)
            if vm:
                self._refresh_adult()
                if self._is_adult(vm.group(1)):
                    self.log("player block adult vid=%s" % vm.group(1))
                    return {'parse': 1, 'playUrl': '', 'url': '',
                            'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}
            now = time.time()
            with self._play_cache_lock:
                hit = self._play_cache.get(play_url)
            if hit and hit[1] and now - hit[0] < 600:
                return {'parse': 0, 'playUrl': '', 'url': hit[1],
                        'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}

            h = self._get_html(play_url, timeout=15, tries=4)
            if not h:
                return {'parse': 1, 'playUrl': '', 'url': play_url,
                        'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}
            # 播放页若命中伦理片面包屑/分类，同样拦截（覆盖伦理片快照缺口的兜底）
            if ('/type_%s.htm' % _ADULT_TID) in h or \
                    ('/catalog/id/%s.htm' % _ADULT_TID) in h or \
                    re.search(r'<a\b[^>]*>\s*伦理片\s*</a>', h, re.I):
                self.log("player block adult(breadcrumb) play=%s" % play_url[:120])
                return {'parse': 1, 'playUrl': '', 'url': '',
                        'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}
            obj = _extract_json_var(h, r'(?:var\s+)?player_aaaa\s*=\s*')
            if not isinstance(obj, dict):
                self.log("player no player_aaaa flag=%s play=%s" % (
                    flag or '-', play_url[:120]))
                return {'parse': 1, 'playUrl': '', 'url': play_url,
                        'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}
            media_url = self._decode_mac_url(obj.get('url') or '', obj.get('encrypt'))
            play_from = _clean(obj.get('from')) or _clean(flag)
            if not media_url:
                return {'parse': 1, 'playUrl': '', 'url': play_url,
                        'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}
            media_url = _abs_url(media_url, play_url)
            hdr = {'User-Agent': UA, 'Referer': self.site_url + '/'}

            cfg = self._load_player_config()
            pcfg = cfg.get(play_from) if isinstance(cfg, dict) else None
            if not isinstance(pcfg, dict):
                pcfg = cfg.get(_clean(flag)) if isinstance(cfg, dict) else None
            if isinstance(pcfg, dict) and str(pcfg.get('ps', '0')) == '1' and pcfg.get('parse'):
                parse_base = _clean(pcfg.get('parse'))
                parse_url = parse_base + urllib.parse.quote(media_url, safe='')
                ph = self._get_external(parse_url, timeout=10, tries=2)
                got = _find_media_url(ph) if ph else ''
                if got:
                    with self._play_cache_lock:
                        self._play_cache[play_url] = (now, got)
                    self.log("player parse->direct from=%s url=%s" % (play_from or '-', got[:160]))
                    return {'parse': 0, 'playUrl': '', 'url': got, 'header': hdr}
                self.log("player parse fallback from=%s parse=%s" % (play_from or '-', parse_url[:140]))
                return {'parse': 1, 'playUrl': '', 'url': parse_url, 'header': hdr}

            low = media_url.lower()
            if '.m3u8' in low or '.mp4' in low or low.startswith('rtmp'):
                with self._play_cache_lock:
                    self._play_cache[play_url] = (now, media_url)
                self.log("player direct from=%s url=%s" % (play_from or '-', media_url[:160]))
                return {'parse': 0, 'playUrl': '', 'url': media_url, 'header': hdr}

            # 非 m3u8/mp4：若媒体链接本身是分享/播放页，按页面真实直链兜底
            ph = self._get_external(media_url, timeout=10, tries=2)
            got = _find_media_url(ph) if ph else ''
            if got:
                with self._play_cache_lock:
                    self._play_cache[play_url] = (now, got)
                self.log("player page->direct from=%s url=%s" % (play_from or '-', got[:160]))
                return {'parse': 0, 'playUrl': '', 'url': got, 'header': hdr}
            self.log("player fallback parse1 from=%s media=%s" % (play_from or '-', media_url[:140]))
            return {'parse': 1, 'playUrl': '', 'url': play_url, 'header': hdr}
        except Exception as e:
            self.log("playerContent ERR:", e)
            try:
                u = _clean(id)
                if u and not u.startswith('http'):
                    u = self.site_url + u if u.startswith('/') else _abs_url(u, self.site_url)
            except Exception:
                u = _clean(id)
            return {'parse': 1, 'playUrl': '', 'url': u or play_url,
                    'header': {'User-Agent': UA, 'Referer': self.site_url + '/'}}

    # ===================== 其余契约 =====================
    def localProxy(self, param):
        try:
            return [200, 'image/gif', b'', '']
        except Exception:
            return [200, 'image/gif', b'', '']

    def isVideoFormat(self, url):
        try:
            u = str(url or '').lower()
            return '.m3u8' in u or '.mp4' in u or u.startswith('http')
        except Exception:
            return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        try:
            if self._session is not None:
                self._session.close()
        except Exception:
            pass
        self._session = None
        self._play_cache = {}

    def close(self):
        self.destroy()
