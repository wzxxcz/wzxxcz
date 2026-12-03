# -*- coding: utf-8 -*-
"""
纯诊断爬虫：完全不联网，首页塞死几条带标记的卡片。
用途：二分定位"真机全空"到底是【加载问题】还是【数据问题】。
导入后：
  - 首页出现 "DIAG-OK-..." 卡片  -> 加载正常，问题在网络/解析，继续二分
  - 首页仍然空                    -> 加载机制问题（文件/格式/基类），与爬虫逻辑无关
"""
import json

try:
    from base.spider import Spider as _Base
except Exception:
    class _Base(object):
        pass


class Spider(_Base):
    def getName(self):
        return "DIAG小橙子"

    def init(self, extend=""):
        return {}

    def homeContent(self, filter=False):
        return {
            "class": [{"type_id": "1", "type_name": "诊断"}],
            "filters": {},
        }

    def homeVideoContent(self):
        return {"list": [
            {
                "vod_id": "diag1",
                "vod_name": "DIAG-OK-加载正常-无网络",
                "vod_pic": "",
                "vod_remarks": "若看到此条=爬虫已加载",
            },
            {
                "vod_id": "diag2",
                "vod_name": "DIAG-OK-第二步看分类",
                "vod_pic": "",
                "vod_remarks": "点分类进第1类",
            },
        ]}

    def categoryContent(self, tid, pg, filter, extend):
        return {
            "list": [{
                "vod_id": "diagcat",
                "vod_name": "DIAG-OK-分类也正常",
                "vod_pic": "",
                "vod_remarks": "加载与分类链路全通",
            }],
            "page": 1, "pagecount": 1, "limit": 1, "total": 1,
        }

    def detailContent(self, ids):
        return {"list": [{
            "vod_id": ids[0] if ids else "diag",
            "vod_name": "DIAG-OK-详情正常",
            "vod_pic": "",
            "vod_play_from": "诊断$$$",
            "vod_play_url": "第1集$$http://example.com/1.m3u8",
        }]}

    def searchContent(self, key, quick, pg="1"):
        return {"list": [{
            "vod_id": "diagsearch",
            "vod_name": "DIAG-OK-搜索正常-" + str(key),
            "vod_pic": "",
            "vod_remarks": "搜索链路正常",
        }]}

    def playerContent(self, flag, id, vipFlags):
        return {"parse": 0, "playUrl": "", "url": id, "header": ""}

    def destroy(self):
        pass
