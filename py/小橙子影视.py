# -*- coding: utf-8 -*-
"""
瓜子影视 App API 真机探针（TVBox py 壳专用）
================================================
作用：用瓜子影视 App 的私有签名协议，真机打一次 API，把结果以影片卡片形式显示。
      - 首页/搜索里出现「[探针] API 通了」+ 真实片名 -> 正门可用，可全量移植
      - 出现「[探针] 403 / 被拒」-> 真机也走不通，回头死磕网页端

完全零第三方依赖：纯标准库实现 AES-128-CBC + RSA(PKCS1v1.5) + MD5。
TVBox 契约：不覆盖构造、不调 super、getName + init 零网络、三级网络降级。
协议来源：conflux.guazi v2.5.0（maxbo718.github.io/conflux-subscribe）。
"""
import hashlib
import base64
import json
import os
import time
import re

# ---------------- 站点协议常量（来自瓜子 App 客户端 v2.5.0）----------------
GZ_KEY = "aaaabbbbccccdddd"
GZ_IV = "1111222233334444"
GZ_SALT = "&ffddffujhjhgvdvdvdz4Y!s!2br"
GZ_APPVER = "2026033001"
GZ_APIVER = "3.0.6.3"
GZ_PKGNAME = "com.jfm202203"
GZ_CODE = "GZ0520"
GZ_UA = "Phenomara/1 CFNetwork/3896.200.61 Darwin/27.2.0"

# RSA 密钥（大整数，硬编码避免真机做 DER 解析出错）
# 发送加密：公钥 (n, e)；响应解密：另一把私钥 (n, d) —— 两者 MODULUS 本就不同，属混合设计
PUB_N = 105436873248803965023530721385035229382880498514429006817781625587494285562394356452874138250028393651724032570750921044364711080039916729251413347608773869529325676943160438561348472980077332920142396905950069168884064357366713538598789176849726279381447939109431741330277065566770783032899752571391469791211
PUB_E = 65537
PRIV_N = 98997477028516819095093164368588084560944248791815064310855650135871236290437734529175999034938766970061925207683977944562334614038671607577327267224224652669760767882283177620494019114148353511283204942452740324691955034287623190484691624518498409526901448406297868883631347415287390921433047807156878983387
PRIV_D = 77802829727189027332832881028556355698246707634942501219081299356061215746452934291464958821635963372751415532401101179679076043008923506109187454806459159397741884339839336090150419574944562273729391591219911766320481284203942211389096752595554676330108302347287753260439620144752926883903701646454548475953

# 域名池（内置 + 远程动态，作者靠 GitHub 持续换被封域名）
GZ_HOSTS = [
    "https://api.sef5w7.com", "https://api.mxtxqe.com", "https://sdapi.u4gdp3.com",
    "https://sdapi.4zu76s.com", "https://sdapi.re3k7n.com", "https://api.8b42w67.com",
    "https://api.4pmyvfz.com", "https://sdapi.s3432pr.com", "https://sdapi.q5sn3gk.com",
    "https://apinew.qwepe.com",
]
GZ_THIRD = "https://raw.githubusercontent.com/tdopops/jiafeimao/main/0103/jfm-ios-prod.json"
THIRD_AES_KEY = "m4nQCskrndxTCULX"
THIRD_AES_IV = "92ilxgNlcweTTfvG"

# ---------------- 纯标准库 AES-128 ----------------
_SBOX = [
    0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
    0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
    0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
    0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
    0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
    0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
    0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
    0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
    0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
    0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
    0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
    0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
    0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
    0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
    0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
    0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16,
]
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i
_RCON = [0x00,0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36]


def _xtime(a):
    return ((a << 1) ^ 0x1b) & 0xff if a & 0x80 else (a << 1) & 0xff


def _key_expand(key):
    w = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
    for i in range(4, 44):
        temp = w[i - 1][:]
        if i % 4 == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= _RCON[i // 4]
        w.append([w[i - 4][j] ^ temp[j] for j in range(4)])
    flat = []
    for rnd in range(11):
        flat.append(w[rnd * 4] + w[rnd * 4 + 1] + w[rnd * 4 + 2] + w[rnd * 4 + 3])
    return flat


def _encrypt_block(block, ks):
    s = list(block)
    for i in range(16):
        s[i] ^= ks[0][i]
    for rnd in range(1, 11):
        s = [_SBOX[b] for b in s]
        t = s[1]; s[1]=s[5]; s[5]=s[9]; s[9]=s[13]; s[13]=t
        t = s[2]; s[2]=s[10]; s[10]=t; t = s[6]; s[6]=s[14]; s[14]=t
        t = s[15]; s[15]=s[11]; s[11]=s[7]; s[7]=s[3]; s[3]=t
        if rnd < 10:
            for c in range(0, 16, 4):
                a0,a1,a2,a3 = s[c],s[c+1],s[c+2],s[c+3]
                x = a0 ^ a1 ^ a2 ^ a3
                s[c]   ^= x ^ _xtime(a0 ^ a1)
                s[c+1] ^= x ^ _xtime(a1 ^ a2)
                s[c+2] ^= x ^ _xtime(a2 ^ a3)
                s[c+3] ^= x ^ _xtime(a3 ^ a0)
        for i in range(16):
            s[i] ^= ks[rnd][i]
    return bytes(s)


def _gmul(x, y):
    # GF(2^8) 乘法：按 y 的二进制位累加（对齐源包 gmul）
    r = 0
    while y:
        if y & 1:
            r ^= x
        x = _xtime(x)
        y >>= 1
    return r & 0xff


def _decrypt_block(block, ks):
    # 1:1 对齐源包 decryptBlock：逆ShiftRows -> InvSubBytes -> AddRoundKey -> 逆MixColumns
    s = list(block)
    for i in range(16):
        s[i] ^= ks[10][i]
    for rnd in range(9, -1, -1):
        t = s[13]; s[13]=s[9]; s[9]=s[5]; s[5]=s[1]; s[1]=t
        t = s[2]; s[2]=s[10]; s[10]=t; t = s[6]; s[6]=s[14]; s[14]=t
        t = s[3]; s[3]=s[7]; s[7]=s[11]; s[11]=s[15]; s[15]=t
        s = [_INV_SBOX[b] for b in s]
        for i in range(16):
            s[i] ^= ks[rnd][i]
        if rnd > 0:
            for c in range(0, 16, 4):
                a0,a1,a2,a3 = s[c],s[c+1],s[c+2],s[c+3]
                s[c]   = _gmul(a0,14) ^ _gmul(a1,11) ^ _gmul(a2,13) ^ _gmul(a3,9)
                s[c+1] = _gmul(a0,9)  ^ _gmul(a1,14) ^ _gmul(a2,11) ^ _gmul(a3,13)
                s[c+2] = _gmul(a0,13) ^ _gmul(a1,9)  ^ _gmul(a2,14) ^ _gmul(a3,11)
                s[c+3] = _gmul(a0,11) ^ _gmul(a1,13) ^ _gmul(a2,9)  ^ _gmul(a3,14)
    return bytes(s)


def aes_encrypt_hex(text, key=GZ_KEY, iv=GZ_IV):
    kb = key.encode('utf-8'); ib = iv.encode('utf-8')
    ks = _key_expand(kb)
    data = text.encode('utf-8')
    padn = 16 - len(data) % 16
    data += bytes([padn]) * padn
    prev = ib
    out = b''
    for i in range(0, len(data), 16):
        chunk = data[i:i+16]
        blk = bytes(chunk[j] ^ prev[j] for j in range(16))
        prev = _encrypt_block(blk, ks)
        out += prev
    return out.hex()


def aes_decrypt_hex(hexstr, key=GZ_KEY, iv=GZ_IV):
    kb = key.encode('utf-8'); ib = iv.encode('utf-8')
    ks = _key_expand(kb)
    data = bytes.fromhex(hexstr)
    if not data or len(data) % 16:
        return ''
    prev = ib
    out = b''
    for i in range(0, len(data), 16):
        blk = data[i:i+16]
        plain = bytes(_decrypt_block(blk, ks)[j] ^ prev[j] for j in range(16))
        prev = blk
        out += plain
    padn = out[-1]
    if 1 <= padn <= 16:
        out = out[:-padn]
    return out.decode('utf-8', 'ignore')


# ---------------- 纯标准库 RSA (PKCS1 v1.5) ----------------
def _rsa_encrypt(text, n, e):
    k = (n.bit_length() + 7) // 8
    msg = text.encode('utf-8')
    if len(msg) > k - 11:
        raise ValueError('RSA plain too long')
    ps = bytearray()
    while len(ps) < k - 3 - len(msg):
        b = os.urandom(1)[0]
        if b != 0:
            ps.append(b)
    em = b'\x00\x02' + bytes(ps) + b'\x00' + msg
    c = pow(int.from_bytes(em, 'big'), e, n)
    return base64.b64encode(c.to_bytes(k, 'big')).decode('ascii')


def _rsa_decrypt(b64, n, d):
    try:
        k = (n.bit_length() + 7) // 8
        raw = base64.b64decode(b64)
        out = b''
        for off in range(0, len(raw), k):
            c = int.from_bytes(raw[off:off+k], 'big')
            em = pow(c, d, n).to_bytes(k, 'big')
            if em[0] != 0 or em[1] != 2:
                return ''
            sep = em.find(b'\x00', 2)
            if sep < 10:
                return ''
            out += em[sep+1:]
        return out.decode('utf-8', 'ignore')
    except Exception:
        return ''


def md5(text):
    return hashlib.md5(text.encode('utf-8')).hexdigest()


# ---------------- HTTP 客户端（三级降级，真机契约）----------------
try:
    import requests as _requests
except ImportError:
    _requests = None
try:
    import urllib.request as _ur
    import urllib.parse as _up
    import http.cookiejar as _cj
    import ssl as _ssl
except ImportError:
    _ur = None


class Spider(object):
    """瓜子影视 App API 探针 —— TVBox py 壳加载。"""
    def getName(self):
        return "瓜子API探针"

    def init(self, extend=""):
        self._log_lines = []
        self._token = ""
        self._tid = ""
        self._dev = ""
        self._host = ""
        self._sess = None
        self._remote_hosts = None
        return {}

    def _log(self, s):
        try:
            self._log_lines.append(str(s))
        except Exception:
            pass

    def _new_dev(self):
        h = md5("%d|%f|%f|%f|%f" % (
            int(time.time() * 1000), __import__('random').random(),
            __import__('random').random(), __import__('random').random(),
            __import__('random').random()))
        return h[0:8] + "-" + h[8:12] + "-4" + h[13:16] + "-8" + h[17:20] + "-" + h[20:32]

    def _device(self):
        if not self._dev:
            self._dev = self._new_dev()
        return self._dev

    def _headers(self):
        return {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Version": GZ_APPVER, "api-ver": GZ_APIVER,
            "packagename": GZ_PKGNAME, "code": GZ_CODE, "ver": GZ_APIVER,
            "deviceid": self._device(), "ip": "", "lang": "zh_cn",
            "User-Agent": GZ_UA, "x-customer-client-ip": "", "parent-code": "",
        }

    def _payload(self, params):
        ts = int(time.time())
        rk = aes_encrypt_hex(json.dumps(params or {}, separators=(',', ':'), ensure_ascii=False))
        keys = _rsa_encrypt(json.dumps({"key": GZ_KEY, "iv": GZ_IV}, separators=(',', ':')), PUB_N, PUB_E)
        sb = ("token_id=%s,token=%s,phone_type=2,request_key=%s,app_id=1,time=%s,keys=%s"
              % (self._tid, self._token, rk, ts, keys))
        sig = md5(sb + "*" + GZ_SALT).upper()
        return json.dumps({
            "token": self._token, "token_id": self._tid, "time": ts, "app_id": "1",
            "phone_type": 2, "keys": keys, "request_key": rk, "signature": sig, "ad_version": 1,
        }, separators=(',', ':'))

    def _http_post(self, url, body_str, timeout=15):
        hdrs = self._headers()
        # 1) requests
        if _requests is not None:
            try:
                s = self._get_session()
                r = s.post(url, data=body_str.encode('utf-8'), headers=hdrs, timeout=timeout)
                return r.status_code, r.text
            except Exception as e:
                self._log("requests失败:%s" % str(e)[:50])
        # 2) 基类 fetch（真机）
        try:
            if hasattr(self, 'fetch'):
                try:
                    r = self.fetch(url, headers=hdrs, timeout=timeout)
                except TypeError:
                    r = self.fetch(url, headers=hdrs)
                if isinstance(r, bytes):
                    r = r.decode('utf-8', 'ignore')
                if isinstance(r, str) and r:
                    return 200, r
        except Exception as e:
            self._log("fetch失败:%s" % str(e)[:50])
        # 3) urllib + SSL 豁免
        if _ur is not None:
            try:
                ctx = _ssl._create_unverified_context()
                req = _ur.Request(url, data=body_str.encode('utf-8'), headers=hdrs, method='POST')
                resp = _ur.urlopen(req, timeout=timeout, context=ctx)
                return resp.getcode(), resp.read().decode('utf-8', 'ignore')
            except Exception as e:
                code = getattr(e, 'code', None)
                return (code or 0), str(e)[:200]
        return 0, ''

    def _http_get(self, url, timeout=10):
        hdrs = {"User-Agent": GZ_UA}
        if _requests is not None:
            try:
                r = self._get_session().get(url, headers=hdrs, timeout=timeout)
                return r.status_code, r.text
            except Exception:
                pass
        if hasattr(self, 'fetch'):
            try:
                r = self.fetch(url, headers=hdrs, timeout=timeout)
                if isinstance(r, bytes):
                    r = r.decode('utf-8', 'ignore')
                if isinstance(r, str) and r:
                    return 200, r
            except Exception:
                pass
        if _ur is not None:
            try:
                ctx = _ssl._create_unverified_context()
                resp = _ur.urlopen(_ur.Request(url, headers=hdrs), timeout=timeout, context=ctx)
                return resp.getcode(), resp.read().decode('utf-8', 'ignore')
            except Exception as e:
                return (getattr(e, 'code', None) or 0), str(e)[:200]
        return 0, ''

    def _get_session(self):
        if self._sess is None:
            if _requests is not None:
                self._sess = _requests.Session()
            else:
                self._sess = None
        return self._sess

    def _decode(self, obj):
        if not isinstance(obj, dict):
            return obj
        d = obj.get('data')
        if isinstance(d, dict) and d.get('response_key') and d.get('keys'):
            try:
                ai = json.loads(_rsa_decrypt(d['keys'], PRIV_N, PRIV_D))
                txt = aes_decrypt_hex(d['response_key'], ai['key'], ai['iv'])
                try:
                    obj['data'] = json.loads(txt)
                except Exception:
                    obj['data'] = txt
            except Exception as e:
                self._log("解密失败:%s" % str(e)[:50])
        return obj

    def _call(self, host, path, params, need_auth=True):
        if need_auth and not self._token:
            if not self._login(host):
                return None
        status, text = self._http_post(host + path, self._payload(params))
        try:
            obj = json.loads(text)
        except Exception:
            self._log("%s 非JSON(status=%s):%s" % (path, status, text[:80]))
            return {'__status': status, '__raw': text[:120], 'code': -1}
        obj = self._decode(obj)
        code = obj.get('code') if isinstance(obj, dict) else None
        if code in (301, 401, 403) and need_auth:
            self._token = ''; self._tid = ''
            if self._login(host):
                status, text = self._http_post(host + path, self._payload(params))
                try:
                    obj = self._decode(json.loads(text))
                except Exception:
                    pass
        return obj

    def _login(self, host):
        dev = self._device()
        for path in ("/App/Authentication/Device/signIn", "/App/Authentication/Device/signUp"):
            status, text = self._http_post(host + path, self._payload({"new_key": dev, "old_key": dev}))
            try:
                obj = json.loads(text)
            except Exception:
                continue
            if obj.get('code') == 200 and isinstance(obj.get('data'), dict) and obj['data'].get('token'):
                self._token = obj['data']['token']
                self._tid = str(obj['data'].get('token_id', ''))
                return True
        return False

    def _remote_hosts(self):
        if self._remote_hosts is not None:
            return self._remote_hosts
        out = []
        try:
            status, text = self._http_get(GZ_THIRD)
            obj = json.loads(text)
            enc = obj.get('data', {}).get('response_key')
            if enc:
                txt = aes_decrypt_hex(enc, THIRD_AES_KEY, THIRD_AES_IV)
                lst = json.loads(txt).get('list', [])
                for u in lst:
                    if re.match(r'^https://[a-z0-9.-]+$', u):
                        out.append(u.rstrip('/'))
        except Exception as e:
            self._log("远程域名失败:%s" % str(e)[:40])
        self._remote_hosts = out
        return out

    def _probe(self):
        """打一次 API，返回 (ok, 说明, 片名列表)。"""
        hosts = ([self._host] if self._host else []) + GZ_HOSTS + self._remote_hosts()
        seen = set()
        status_seen = []
        for host in hosts:
            if host in seen:
                continue
            seen.add(host)
            # 先测登录（榜单不需 token，但登录能证明鉴权链路）
            st, text = self._http_post(host + "/App/Authentication/Device/signUp",
                                       self._payload({"new_key": self._device(), "old_key": self._device()}))
            status_seen.append("%s:%s" % (host.replace('https://', ''), st))
            try:
                obj = json.loads(text)
            except Exception:
                self._log("%s signUp非JSON %s" % (host, text[:60]))
                continue
            if obj.get('code') == 200 and isinstance(obj.get('data'), dict) and obj['data'].get('token'):
                self._token = obj['data']['token']
                self._tid = str(obj['data'].get('token_id', ''))
                self._host = host
                self._log("登录成功 host=%s" % host)
            elif obj.get('code') in (200, 0):
                self._host = host  # 无 token 也记下（榜单免鉴权）
            # 试搜索（真实数据证明 API 可用）
            d = self._call(host, "/App/Index/findMoreVod", {"keywords": "影视", "order_val": ""}, need_auth=True)
            names = self._rows_names(d)
            if names:
                return True, "API通了 host=%s" % host, names
            # 试免鉴权榜单
            d2 = self._call(host, "/App/NewDiscover/getList", {"cateId": "1", "page": 1, "pageSize": 10}, need_auth=False)
            names2 = self._rows_names(d2)
            if names2:
                return True, "榜单通了 host=%s" % host, names2
        return False, "全部被拒 " + " ".join(status_seen[:8]), []

    def _rows_names(self, d):
        if not isinstance(d, dict):
            return []
        rows = d.get('list') if isinstance(d.get('list'), list) else (d if isinstance(d, list) else [])
        names = []
        for r in rows[:10]:
            if isinstance(r, dict):
                n = r.get('vod_name') or r.get('title') or r.get('name')
                if n:
                    names.append(str(n))
        return names

    # ---------------- TVBox 接口：结果以影片卡片展示 ----------------
    def _card(self, idx, title, desc):
        return {
            "vod_id": "probe_%d" % idx,
            "vod_name": title,
            "vod_pic": "",
            "vod_remarks": desc[:60],
        }

    def homeVideoContent(self):
        ok, msg, names = self._probe()
        result = []
        if ok:
            result.append(self._card(1, "[探针] App API 通了!", "正门可用 -> 可全量移植告别验证码"))
            for i, n in enumerate(names):
                result.append(self._card(i + 2, n, "APP API 实测片名"))
        else:
            result.append(self._card(1, "[探针] API 被拒", msg))
        result.append(self._card(99, "[探针] 详细日志", " | ".join(self._log_lines[-4:])))
        return {"list": result}

    def searchContent(self, key, quick, pg="1"):
        ok, msg, names = self._probe()
        result = []
        if ok:
            result.append(self._card(1, "[探针] 通了: " + msg, "真实片名见下"))
            for i, n in enumerate(names):
                result.append(self._card(i + 2, n, "APP API 实测"))
        else:
            result.append(self._card(1, "[探针] 被拒", msg))
        result.append(self._card(99, "[探针] 日志", " | ".join(self._log_lines[-4:])))
        return {"list": result}

    def homeContent(self, filter):
        return {
            "class": [{"type_id": "1", "type_name": "API探针"}, {"type_id": "2", "type_name": "日志"}],
            "filters": {},
        }

    def categoryContent(self, tid, pg, filter, extend):
        return self.homeVideoContent()

    def detailContent(self, ids):
        return {"list": [{
            "vod_id": ids[0] if ids else "probe",
            "vod_name": "[探针] " + ("API可用" if self._token else "API不可用"),
            "vod_pic": "",
            "vod_play_from": "探针$$$",
            "vod_play_url": "日志$$" + ((" | ".join(self._log_lines)) or "无"),
        }]}

    def playerContent(self, flag, id, vipFlags):
        return {"parse": 0, "playUrl": "", "url": id, "header": ""}

    def destroy(self):
        self._sess = None
