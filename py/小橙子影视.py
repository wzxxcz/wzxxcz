# coding = utf-8
#!/usr/bin/python
"""
瓜子影视 apinew.uozvr.com | TVBox Python 爬虫 (加密API版)
关键:
  - AES-128-CBC 加解密请求/响应体 (固定 key/iv)
  - RSA PKCS1_v1_5 加解密会话密钥 (keys 字段)
  - MD5 签名 (token + request_key + time + keys + 固定盐)
  - 多域名自动轮换 + 设备注册/登录/刷新 token
"""
import re
import sys
import json
import time
import base64
import hashlib
import random
import string
import urllib.parse
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from Crypto.PublicKey import RSA
from Crypto.Cipher import PKCS1_v1_5
from base.spider import Spider

sys.path.append('..')

INTRO_PREFIX = "🍊小橙子为您介绍剧情👉请不要相信视频中的广告，以免上当受骗！"

class Spider(Spider):
    def __init__(self):
        self.name = "瓜子"
        self.hosts = [
            'https://apinew.uozvr.com',
            'https://api.w32z7vtd.com',
            'https://api.6a7nnf7.com',
            'https://api.umygrx3.com',
            'https://api.rmedphk.com'
        ]
        self.host_index = 0
        self.host = self.hosts[self.host_index]

        # AES 固定密钥（与Java版一致）
        self.AES_KEY = 'OITxa5OqAYjhswxx'
        self.AES_IV = 'rCMNwZASNBKZ8mXV'

        # RSA 公钥/私钥
        self.RSA_PUBLIC_KEY = "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDUM5+/y8sPsWkd1/RQS64X259EUwxFXFE5HlA65MqrxnPs0JqoSRojSDy5QhwvROlaD6TwRQHKMY2OAZ6SnQeUJsChTEFIR9qUkwrs3/MVUMxjsv6JS6Oe/juclyJGTgVmDhB55EafXsD0SQYVj/QXXsxR6ewR5E2kL52yAAD4yQIDAQAB"
        self.RSA_PRIVATE_KEY = """-----BEGIN RSA PRIVATE KEY-----
MIICdgIBADANBgkqhkiG9w0BAQEFAASCAmAwggJcAgEAAoGAe6hKrWLi1zQmjTT1
ozbE4QdFeJGNxubxld6GrFGximxfMsMB6BpJhpcTouAqywAFppiKetUBBbXwYsYU
1wNr648XVmPmCMCy4rY8vdliFnbMUj086DU6Z+/oXBdWU3/b1G0DN3E9wULRSwcK
ZT3wj/cCI1vsCm3gj2R5SqkA9Y0CAwEAAQKBgAJH+4CxV0/zBVcLiBCHvSANm0l7
HetybTh/j2p0Y1sTXro4ALwAaCTUeqdBjWiLSo9lNwDHFyq8zX90+gNxa7c5EqcW
V9FmlVXr8VhfBzcZo1nXeNdXFT7tQ2yah/odtdcx+vRMSGJd1t/5k5bDd9wAvYdI
DblMAg+wiKKZ5KcdAkEA1cCakEN4NexkF5tHPRrR6XOY/XHfkqXxEhMqmNbB9U34
saTJnLWIHC8IXys6Qmzz30TtzCjuOqKRRy+FMM4TdwJBAJQZFPjsGC+RqcG5UvVM
iMPhnwe/bXEehShK86yJK/g/UiKrO87h3aEu5gcJqBygTq3BBBoH2md3pr/W+hUM
WBsCQQChfhTIrdDinKi6lRxrdBnn0Ohjg2cwuqK5zzU9p/N+S9x7Ck8wUI53DKm8
jUJE8WAG7WLj/oCOWEh+ic6NIwTdAkEAj0X8nhx6AXsgCYRql1klbqtVmL8+95KZ
K7PnLWG/IfjQUy3pPGoSaZ7fdquG8bq8oyf5+dzjE/oTXcByS+6XRQJAP/5ciy1b
L3NhUhsaOVy55MHXnPjdcTX0FaLi+ybXZIfIQ2P4rb19mVq1feMbCXhz+L1rG8oa
t5lYKfpe8k83ZA==
-----END RSA PRIVATE KEY-----"""

        self.DEVICE_OLD_KEY = "aLFBMWpxBrIDAD1Si/KVvm41"

        # 设备信息（随机生成）
        self.deviceId = str(864150060000000 + random.randint(0, 9999))
        self.deviceKey = ''.join(random.choices('0123456789ABCDEF', k=40))  # 20字节hex大写
        self.token = ""
        self.token_id = ""
        self.registered = False

        self.header = {
            'User-Agent': 'Lavf/57.83.100',
            'code': 'GZ0369',
            'deviceId': self.deviceId,
            'lang': 'zh_cn',
            'Cache-Control': 'no-cache',
            'Content-Type': 'application/x-www-form-urlencoded',
            'Version': '2604028',
            'PackageName': 'com.ae06aebdbb.y286327f5a.ofe849883320260517',
            'Ver': '3.0.3.2',
            'api-ver': '3.0.3.2',
            'Referer': self.host
        }

        self.cache = {}
        self.cache_timeout = 300

        # 同步完成设备认证（真机验证过的路径）：init 阶段就拿到 token，
        # 业务请求直接用，避免首次请求串行「注册+刷新+列表」三连撞壳子超时→全空。
        self.init_token()

    def getName(self):
        return self.name

    def init(self, extend=''):
        pass

    # ---------- 设备注册与认证 ----------
    def init_token(self):
        """初始化token：注册设备 -> 刷新。失败清空 token 让业务请求能自愈重试。"""
        print("===== 初始化设备认证 =====")
        try:
            if not self.registered:
                self.sign_up()
            self.refresh_token()
        except Exception as e:
            print(f"初始化token失败: {e}")
            self.token = ""

    def sign_up(self):
        """注册设备"""
        print("注册新设备...")
        params = {
            "new_key": self.deviceKey,
            "old_key": self.DEVICE_OLD_KEY,
            "phone_type": 1,
            "code": ""
        }
        result = self._auth_request('/App/Authentication/Device/signUp', params)
        self._apply_auth(result)
        self.registered = True

    def sign_in(self):
        print("设备登录...")
        params = {
            "new_key": self.deviceKey,
            "old_key": self.DEVICE_OLD_KEY
        }
        result = self._auth_request('/App/Authentication/Device/signIn', params)
        self._apply_auth(result)

    def _apply_auth(self, result):
        new_token = result.get('token', '')
        if not new_token:
            raise Exception("认证失败，无token返回: {}".format(result))
        self.token = new_token
        new_token_id = result.get('app_user_id', '')
        if new_token_id:
            self.token_id = new_token_id
        print(f"获取token成功, token前缀: {self.token[:30]}...")

    def refresh_token(self):
        print("刷新token...")
        result = self._auth_request('/App/Authentication/Authenticator/refresh', {})
        self._apply_auth(result)

    def _auth_request(self, path, params):
        return self._send_encrypted_request(params, path, is_auth=True)

    def ensure_token(self):
        # 真机全空修复：签名串/请求体里的 token_id 恒为空('')，根本不参与鉴权。
        # 旧逻辑 `not self.token or not self.token_id` 因服务端可能不再返回
        # app_user_id，导致 token_id 永远空 → 每次请求都重新注册 → 被限流 → 全空。
        # 只判断真正参与鉴权的 token 即可。
        if not self.token:
            try:
                if self.registered:
                    self.sign_in()
                else:
                    self.sign_up()
                self.refresh_token()
            except Exception as e:
                print(f"ensure_token 认证失败: {e}")
                # 认证失败清空 token，让下次请求能重新走注册，避免卡在无效 token
                self.token = ""

    def _send_encrypted_request(self, data, path, is_auth=False):
       
        try:
            if not is_auth:
                self.ensure_token()

            # 1. 将参数转为JSON并AES加密
            json_params = json.dumps(data)
            encrypted = self.aes_encrypt(json_params, self.AES_KEY, self.AES_IV)
            request_key = encrypted.upper()  # Java中是bytesToHex(encrypted).toUpperCase()

            # 2. 生成keys (RSA加密 iv/key JSON)
            key_json = json.dumps({"iv": self.AES_IV, "key": self.AES_KEY})
            keys = self.rsa_encrypt(key_json, self.RSA_PUBLIC_KEY)

            # 3. 生成签名
            t = str(int(time.time()))
            sign_str = f"token_id=,token={self.token},phone_type=1,request_key={request_key},app_id=1,time={t},keys={keys}*&zvdvdvddbfikkkumtmdwqppp?|4Y!s!2br"
            signature = self.get_md5(sign_str) 
            body = {
                'token': self.token,
                'token_id': '',
                'phone_type': '1',
                'time': t,
                'phone_model': 'xiaomi-25031',
                'keys': keys,
                'request_key': request_key,
                'signature': signature,
                'app_id': '1',
                'ad_version': '1'
            }

            url = f"{self.host}{path}"
            response = self.post(url, headers=self.header, data=body, timeout=10)

            if response.status_code != 200:
                raise Exception(f"HTTP {response.status_code}")

            resp_json = response.json()
            code = resp_json.get('code')
            if code is not None and code != 200:
                msg = str(resp_json.get('msg') or resp_json.get('message') or '')
                # 服务端收紧校验后，token 失效会返回 301/401/403 + "token不能为空/请重新打开App/登录" 等。
                # 关键：必须清空 token 让 get_data 的重试能触发 ensure_token 重新注册，
                # 否则失效 token 非空 → ensure_token 不注册 → 拿无效 token 反复请求 → 全空。
                token_invalid = (code in (301, 401, 403)
                                 or 'token' in msg.lower()
                                 or '登录' in msg or '重新打开' in msg or '认证' in msg)
                if token_invalid:
                    print(f"token失效(code={code}, msg={msg})，清空以重新注册设备")
                    self.token = ''
                    self.registered = False
                    # 换新设备身份，避免旧设备被服务端风控后反复注册仍失败
                    self.deviceKey = ''.join(random.choices('0123456789ABCDEF', k=40))
                    self.deviceId = str(864150060000000 + random.randint(0, 9999))
                    self.header['deviceId'] = self.deviceId
                raise Exception(f"业务错误码: {code}")

            data_section = resp_json.get('data')
            if not data_section:
                raise Exception("响应缺少data字段")

            encrypted_response = data_section.get('response_key', '')
            encrypted_keys = data_section.get('keys', '')

            decrypted_keys_json = self.rsa_decrypt(encrypted_keys, self.RSA_PRIVATE_KEY)
            key_info = json.loads(decrypted_keys_json)
            resp_key = key_info['key']
            resp_iv = key_info['iv']
            decrypted_data = self.aes_decrypt(encrypted_response, resp_key, resp_iv)
            _result = json.loads(decrypted_data)
            # ===== 诊断日志：仅对播放接口打印服务端原始返回，方便真机定位 =====
            if 'showOne' in path:
                print("[GZ-DBG] showOne 解密返回: %s" % str(_result)[:1000])
            return _result

        except Exception as e:
            print(f"[GZ-DBG] 请求失败 [{path}]: {e}")
            return None

    def get_data(self, data, path, use_cache=True):
        try:
            cache_key = f"{path}_{hash(str(data))}" if use_cache else None
            if use_cache and cache_key in self.cache:
                cached_data, timestamp = self.cache[cache_key]
                if time.time() - timestamp < self.cache_timeout:
                    return cached_data

            for attempt in range(3):
                tried = 0
                while tried < len(self.hosts):
                    self.host = self.hosts[self.host_index]
                    self.header['Referer'] = self.host
                    result = self._send_encrypted_request(data, path)
                    if result is not None:
                        print(f"请求成功: {path}, 域名: {self.host}")
                        if use_cache and cache_key:
                            self.cache[cache_key] = (result, time.time())
                        return result

                    self.host_index = (self.host_index + 1) % len(self.hosts)
                    tried += 1
                if attempt < 2:
                    print("所有域名失败，尝试重新认证...")
                    try:
                        self.ensure_token()
                    except:
                        pass
                    self.host_index = 0
                else:
                    break
            return None
        except Exception as e:
            print(f"get_data异常: {e}")
            return None

    def aes_encrypt(self, text, key, iv):
        try:
            key_bytes = key.encode('utf-8')
            iv_bytes = iv.encode('utf-8')
            cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
            encrypted = cipher.encrypt(pad(text.encode('utf-8'), AES.block_size))
            return encrypted.hex().upper()
        except Exception as e:
            print(f"AES加密失败: {e}")
            return ""

    def aes_decrypt(self, text, key, iv):
        try:
            key_bytes = key.encode('utf-8')
            iv_bytes = iv.encode('utf-8')
            cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
            encrypted_bytes = bytes.fromhex(text)
            decrypted = unpad(cipher.decrypt(encrypted_bytes), AES.block_size)
            return decrypted.decode('utf-8')
        except Exception as e:
            print(f"AES解密失败: {e}")
            return ""

    def rsa_encrypt(self, text, public_key_str):
        try:
            key = RSA.import_key("-----BEGIN PUBLIC KEY-----\n" + public_key_str + "\n-----END PUBLIC KEY-----")
            cipher = PKCS1_v1_5.new(key)
            encrypted = cipher.encrypt(text.encode('utf-8'))
            return base64.b64encode(encrypted).decode('utf-8')
        except Exception as e:
            print(f"RSA加密失败: {e}")
            return ""

    def rsa_decrypt(self, encrypted_data, private_key_str):
        try:
            encrypted_bytes = base64.b64decode(encrypted_data)
            rsa_key = RSA.import_key(private_key_str)
            cipher = PKCS1_v1_5.new(rsa_key)
            decrypted = cipher.decrypt(encrypted_bytes, None)
            return decrypted.decode('utf-8') if decrypted else ""
        except Exception as e:
            print(f"RSA解密失败: {e}")
            return ""

    def get_md5(self, text):
        return hashlib.md5(text.encode()).hexdigest().upper()  
        
    def homeContent(self, filter):
        result = {}
        # 与网站/开源同源实现(qist/tvbox GZYS.py)完全一致的 5 个一级分类
        classes = [
            {"type_name": "电影", "type_id": "1"},
            {"type_name": "电视剧", "type_id": "2"},
            {"type_name": "动漫", "type_id": "4"},
            {"type_name": "综艺", "type_id": "3"},
            {"type_name": "短剧", "type_id": "64"}
        ]
        result['class'] = classes
        filters = {}
        for cate in classes:
            tid = cate['type_id']
            filters[tid] = [
                {"key": "area", "name": "地区", "value": [
                    {"n": "全部", "v": "0"}, {"n": "大陆", "v": "大陆"}, {"n": "香港", "v": "香港"},
                    {"n": "台湾", "v": "台湾"}, {"n": "美国", "v": "美国"}, {"n": "韩国", "v": "韩国"},
                    {"n": "日本", "v": "日本"}, {"n": "英国", "v": "英国"}, {"n": "法国", "v": "法国"},
                    {"n": "泰国", "v": "泰国"}, {"n": "印度", "v": "印度"}, {"n": "其他", "v": "其他"}
                ]},
                {"key": "year", "name": "年份", "value": [
                    {"n": "全部", "v": "0"}, {"n": "2025", "v": "2025"}, {"n": "2024", "v": "2024"},
                    {"n": "2023", "v": "2023"}, {"n": "2022", "v": "2022"}, {"n": "2021", "v": "2021"},
                    {"n": "2020", "v": "2020"}, {"n": "2019", "v": "2019"}, {"n": "2018", "v": "2018"},
                    {"n": "2017", "v": "2017"}, {"n": "2016", "v": "2016"}, {"n": "2015", "v": "2015"},
                    {"n": "2014", "v": "2014"}, {"n": "2013", "v": "2013"}, {"n": "2012", "v": "2012"},
                    {"n": "2011", "v": "2011"}, {"n": "2010", "v": "2010"}, {"n": "2009", "v": "2009"},
                    {"n": "2008", "v": "2008"}, {"n": "2007", "v": "2007"}, {"n": "2006", "v": "2006"},
                    {"n": "2005", "v": "2005"}, {"n": "更早", "v": "2004"}
                ]},
                {"key": "sort", "name": "排序", "value": [
                    {"n": "最新", "v": "d_id"}, {"n": "最热", "v": "d_hits"}, {"n": "推荐", "v": "d_score"}
                ]}
            ]
        result['filters'] = filters
        return result

    def homeVideoContent(self):
        return {'list': []}

    def categoryContent(self, tid, pg, filter, extend):
        videos = []
        try:
            body = {
                "area": extend.get('area', '0'),
                "year": extend.get('year', '0'),
                "pageSize": "30",
                "sort": extend.get('sort', 'd_id'),
                "page": str(pg),
                "tid": tid
            }
            cache_key = f"category_{tid}_{pg}_{hash(str(body))}"
            data = self.get_cached_data(cache_key, body, '/App/IndexList/indexList')
            if data and 'list' in data:
                for item in data['list']:
                    vod_continu = item.get('vod_continu', 0)
                    remarks = '电影' if vod_continu == 0 else f'更新至{vod_continu}集'
                    video = {
                        "vod_id": f"{item.get('vod_id', '')}/{vod_continu}",
                        "vod_name": item.get('vod_name', ''),
                        "vod_pic": item.get('vod_pic', ''),
                        "vod_remarks": remarks
                    }
                    videos.append(video)
        except Exception as e:
            print(f"获取分类内容失败: {e}")
        return {'list': videos, 'page': int(pg), 'pagecount': 9999, 'limit': 30, 'total': 999999}

    def detailContent(self, ids):
        try:
            vod_id = ids[0].split('/')[0]
            t = str(int(time.time()))
            body1 = {"token_id": self.token_id, "vod_id": vod_id, "mobile_time": t, "token": self.token}
            qdata = self.get_data(body1, '/App/IndexPlay/playInfo')
            body2 = {"vurl_cloud_id": "2", "vod_d_id": vod_id}
            jdata = self.get_data(body2, '/App/Resource/Vurl/show')
            if not qdata or 'vodInfo' not in qdata:
                return {'list': []}
            vod = qdata['vodInfo']
            video_detail = {
                "vod_id": vod_id,
                "vod_name": vod.get('vod_name', ''),
                "vod_pic": vod.get('vod_pic', ''),
                "vod_year": vod.get('vod_year', ''),
                "vod_area": vod.get('vod_area', ''),
                "vod_actor": vod.get('vod_actor', ''),
                "vod_director": vod.get('vod_director', ''),
                "vod_content": INTRO_PREFIX + "\n" + vod.get('vod_use_content', '').strip(),
                "vod_play_from": "瓜子影视"
            }
            # 线路组装：完全对齐开源同源实现 qist/tvbox GZYS.py 最新版（服务端变更后现行格式）。
            # 每个 item(线路) 的 play 里 key=分辨率档位、value.param=加密播放参数，
            # 用最后一个 param + 所有档位 key 拼成 "param||档1@档2@档3"，
            # 线路块之间用 # 连接；播放时取最大数字档位请求 showOne。
            play_list = []
            print("[GZ-DBG] Vurl/show 原始返回: %s" % str(jdata)[:800])
            if jdata and 'list' in jdata:
                for index, item in enumerate(jdata['list']):
                    if 'play' in item:
                        n, p = [], []
                        for key, value in item['play'].items():
                            # param 字段兼容：param / url / vurl / link，且 value 可能直接是字符串
                            if isinstance(value, str):
                                pv = value
                            elif isinstance(value, dict):
                                pv = (value.get('param') or value.get('url')
                                      or value.get('vurl') or value.get('link') or '')
                            else:
                                pv = ''
                            if pv:
                                n.append(key)
                                p.append(pv)
                        if p:
                            play_name = str(index + 1) if len(jdata['list']) != 1 else vod.get('vod_name', '')
                            play_url = f"{p[-1]}||{'@'.join(n)}"
                            play_list.append(f"{play_name}${play_url}")
            print("[GZ-DBG] 组装线路数: %d, play_url=%s" % (len(play_list), str(play_list)[:400]))
            video_detail["vod_play_url"] = "#".join(play_list)
            return {'list': [video_detail]}
        except Exception as e:
            print(f"获取详情失败: {e}")
            return {'list': []}

    def searchContent(self, key, quick, pg=1):
        videos = []
        try:
            body = {"keywords": key, "order_val": "1", "page": str(pg)}
            data = self.get_data(body, '/App/Index/findMoreVod', use_cache=False)
            if data and 'list' in data:
                for item in data['list']:
                    vod_continu = item.get('vod_continu', 0)
                    remarks = '电影' if vod_continu == 0 else f'更新至{vod_continu}集'
                    videos.append({
                        "vod_id": f"{item.get('vod_id', '')}/{vod_continu}",
                        "vod_name": item.get('vod_name', ''),
                        "vod_pic": item.get('vod_pic', ''),
                        "vod_remarks": remarks
                    })
        except Exception as e:
            print(f"搜索失败: {e}")
        return {'list': videos, 'page': int(pg), 'pagecount': 9999, 'limit': 30, 'total': 999999}

    def playerContent(self, flag, id, vipFlags):
        """解析播放真链（多分辨率自适应修复）。

        病根：老版把「线路名(flag，如'高清4k')」直接当 resolution 传给 showOne，
        服务端收紧校验后拿不到 url → 壳子自动跳源。开源同源实现(qist/tvbox
        GZYS.py)是从线路里取真实分辨率档位(数字)去请求。这里改为逐个尝试
        所有可能档位，取第一个返回 url 的；兼容 'param||res1@res2'(新) 和
        纯 'param'(旧) 两种线路 id 格式，并放宽 url 字段名。
        """
        try:
            param_str = str(id or "")
            res_cands = []

            # 新版线路格式: param||res1@res2@res3
            # 对齐同源最新版：档位按数字降序，最大档优先请求 showOne。
            if '||' in param_str:
                parts = param_str.split('||', 1)
                param_str = parts[0]
                inline_res = [x.strip() for x in parts[1].split('@') if x.strip()]
                inline_res.sort(key=lambda x: int(x) if str(x).isdigit() else 0, reverse=True)
                res_cands += inline_res

            # 解析 param 键值（形如 a=1&b=2）
            params = {}
            for pair in param_str.split('&'):
                if '=' in pair:
                    k, v = pair.split('=', 1)
                    params[k] = v
            if 'domain_type' not in params:
                params['domain_type'] = '8'
            if 'type' not in params:
                params['type'] = 'play'

            def _add(r):
                r = str(r or '').strip()
                if r and r not in res_cands:
                    res_cands.append(r)

            # 候选优先级对齐原始盖章版：
            #   param 自带 resolution（原始版 if 'resolution' not in params 才用 flag）
            #   > flag(线路名本身就是分辨率档位) > flag里的数字档 > 常见档(高→低)
            _add(params.get('resolution'))
            _add(flag)
            m = re.search(r'(\d+)\s*[kK]?', str(flag or ''))
            if m:
                _add(m.group(1) + 'k')
                _add(m.group(1))
            for r in ('2160', '4k', '1080', '2k', '720', '1080p', '720p', '480'):
                _add(r)

            header = json.dumps({"User-Agent": "Lavf/57.83.100", "Referer": "http://WJiZxLXA2.com/"})
            print("[GZ-DBG] playerContent flag=%s id=%s res_cands=%s" % (flag, param_str, res_cands[:12]))
            for res in res_cands[:12]:
                p = dict(params)
                p['resolution'] = res
                data = self.get_data(p, '/App/Resource/VurlDetail/showOne', use_cache=False)
                print("[GZ-DBG]   res=%s -> data=%s" % (res, str(data)[:200]))
                if not data:
                    continue
                # url 字段名兼容（老接口 url / 新接口可能改名）
                real = ''
                for key in ('url', 'play_url', 'durl', 'link', 'video_url'):
                    if data.get(key):
                        real = data[key]
                        break
                if real:
                    return {
                        "parse": 0,
                        "playUrl": "",
                        "url": real,
                        "header": header,
                        'danmaku': 'http://127.0.0.1:9978/proxy?do=diydanmu'
                    }
            return {"parse": 0, "playUrl": "", "url": ""}
        except Exception as e:
            print(f"播放解析失败: {e}")
            return {"parse": 0, "playUrl": "", "url": ""}

    def isVideoFormat(self, url):
        video_formats = ['.m3u8', '.mp4', '.avi', '.mkv', '.flv', '.ts']
        return any(url.lower().endswith(fmt) for fmt in video_formats)

    def manualVideoCheck(self):
        pass

    def localProxy(self, params):
        return None

    def get_cached_data(self, cache_key, data, path):
        current_time = time.time()
        if cache_key in self.cache:
            cached_data, timestamp = self.cache[cache_key]
            if current_time - timestamp < self.cache_timeout:
                return cached_data
        result = self.get_data(data, path)
        if result:
            self.cache[cache_key] = (result, current_time)
        return result

if __name__ == '__main__':
    pass
