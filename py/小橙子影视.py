# coding=utf-8
"""
终极加载诊断（零网络 / 零第三方依赖 / Py2+Py3 语法全兼容）
=============================================================
用途：把真机环境探测结果直接编码进【分类名】，一眼定位"全空"根因。

导入后看真机首页的分类栏：
  A-文件已加载 / B-PythonX / C-base类:是或否 / D-类已实例化
  - 4 个分类全出现        -> 文件被加载、类被实例化。问题在 guazi_api.py 自身，我再逐段修
  - 只出现乱码或没有      -> 文件没被替换/缓存没清/编码问题
  - 完全空                -> 壳子没读到你新推送的文件，或配置 ext 没指向这个文件
"""
import sys

# ---- 环境探测（结果编码进分类名，真机一眼可读）----
_BASE = "否"
try:
    from base.spider import Spider as _Spider
    _BASE = "是"
except Exception:
    class _Spider(object):
        def log(self, *a, **k):
            pass

_PY = "?"
try:
    _PY = str(sys.version_info[0])
except Exception:
    pass


class Spider(_Spider):
    def getName(self):
        return "小橙子诊断"

    def init(self, extend=""):
        return {}

    def homeContent(self, filter=False):
        return {
            "class": [
                {"type_id": "a", "type_name": "A-文件已加载"},
                {"type_id": "b", "type_name": "B-Python" + _PY},
                {"type_id": "c", "type_name": "C-base类:" + _BASE},
                {"type_id": "d", "type_name": "D-类已实例化"},
            ],
            "filters": {},
        }

    def homeVideoContent(self):
        return {"list": [
            {"vod_id": "diagok", "vod_name": "DIAG-OK 看到这条=加载链路全通",
             "vod_pic": "", "vod_remarks": "无网络也能出现"},
        ]}

    def categoryContent(self, tid, pg, filter, extend):
        return {
            "list": [{"vod_id": "diagcat", "vod_name": "DIAG-OK 分类也正常",
                      "vod_pic": "", "vod_remarks": "tid=" + str(tid)}],
            "page": 1, "pagecount": 1, "limit": 1, "total": 1,
        }

    def detailContent(self, ids):
        return {"list": [{
            "vod_id": ids[0] if ids else "diag",
            "vod_name": "DIAG-OK 详情正常",
            "vod_pic": "",
            "vod_content": "诊断内容",
            "vod_play_from": "诊断线",
            "vod_play_url": "第1集$http://example.com/1.m3u8",
        }]}

    def searchContent(self, key, quick, pg="1"):
        return {"list": [{"vod_id": "diagsearch",
                          "vod_name": "DIAG-OK 搜索正常:" + str(key),
                          "vod_pic": "", "vod_remarks": ""}]}

    def playerContent(self, flag, id, vipFlags):
        return {"parse": 0, "playUrl": "", "url": id, "header": ""}

    def destroy(self):
        pass
