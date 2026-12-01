"""Local workspace identities, preferences and provider account information."""

import base64
import copy
import ctypes
import ipaddress
import json
import os
import re
import stat
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


VERSION = "0.3.0"
SKILLS = {
    "citations": ("引文追踪", "将论述与项目中的资料和参考文献关联。"),
    "outline": ("提纲规划", "按写作要求组织段落、论点和篇章结构。"),
    "proofread": ("文字审校", "交稿前检查结构、引文和未完成内容。"),
}
PLUGINS = {
    "latex": ("LaTeX 排版", "生成可编辑的 TeX 源文件，使用本地排版引擎。"),
    "readAloud": ("语音朗读", "使用系统可用音色试听和朗读文稿。"),
}
DEFAULT_PREFS = {
    "language": "zh-CN", "theme": "light", "fontSize": 16,
    "accent": "teal", "voice": "", "personalization": "",
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _account(name):
    return {
        "id": uuid.uuid4().hex, "name": name, "prefs": DEFAULT_PREFS.copy(),
        "model": {"baseUrl": "", "model": "", "balanceUrl": "", "secret": ""},
        "skills": dict.fromkeys(SKILLS, True), "plugins": dict.fromkeys(PLUGINS, True),
    }


def _save_json(path, value):
    temp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600), "w", encoding="utf-8") as out:
            json.dump(value, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def default_workspace(launch_dir=None):
    home = Path.home()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", home))
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        xdg = Path(os.environ.get("XDG_DATA_HOME", ""))
        base = xdg if xdg.is_absolute() else home / ".local" / "share"
    preferred = base / "FormaLex" / "workspace"
    source = Path(__file__).resolve().parents[1]
    candidates = [Path(launch_dir or source) / "workspace-data", source / "workspace-data",
                  preferred, home / "FormaLex" / "workspace"]
    for path in dict.fromkeys(candidates):
        try:
            (path / "profiles.json").stat()
        except FileNotFoundError:
            continue
        return path.resolve()
    return preferred.resolve()


def _ensure_data_directory(path):
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        # Windows 0700 installs an explicit ACL for the creating identity. Inherit
        # the user's workspace ACL so a desktop process can open a prepared profile.
        path.mkdir(parents=True, exist_ok=True, mode=0o777 if os.name == "nt" else 0o700)
    else:
        if not stat.S_ISDIR(mode):
            raise NotADirectoryError(f"工作区路径应为目录：{path}")


def _key_transform(raw, decrypt=False):
    """Windows DPAPI with current-user scope. POSIX uses a mode-0600 file."""
    if os.name != "nt":
        return raw

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.c_void_p))
    result = Blob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    transform = library.CryptUnprotectData if decrypt else library.CryptProtectData
    transform.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)]
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError("当前系统用户无法读取或保存密钥，请重新填写。")
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(result.data, 0, result.size)
        free(result.data)


def _secret_text(account):
    secret = account["model"].get("secret")
    if not secret:
        return ""
    try:
        return _key_transform(base64.b64decode(secret, validate=True), True).decode("utf-8")
    except (UnicodeError, ValueError, OSError):
        raise ValueError("无法打开当前账号的密钥，请重新填写。") from None


def _text(value, maximum, field, required=False):
    if not isinstance(value, str):
        raise ValueError(f"{field}必须是文字。")
    value = value.strip()
    if (required and not value) or len(value) > maximum:
        raise ValueError(f"请检查{field}，最多可填写 {maximum} 个字符。")
    return value


def _origin(url):
    if not url:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError("服务地址无效。") from None
    if not host or parts.username is not None or parts.password is not None or parts.query or parts.fragment or re.search(r"[\x00-\x20\\]", url):
        raise ValueError("请填写完整的服务地址，密钥请单独填写。")
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if not (parts.scheme == "https" or (parts.scheme == "http" and local)):
        raise ValueError("远程服务需要 HTTPS，本机服务支持 HTTP。")
    return parts.scheme, host, port or (443 if parts.scheme == "https" else 80)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request_json(url, key=""):
    headers = {"Accept": "application/json", "User-Agent": "FormaLex/" + VERSION}
    if key:
        headers["Authorization"] = "Bearer " + key
    with build_opener(_NoRedirect()).open(Request(url, headers=headers), timeout=8) as response:
        raw = response.read(131073)
    if len(raw) > 131072:
        raise ValueError("响应过大。")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("响应格式不受支持。")
    return value


def _balance(value, unit):
    if value is None or isinstance(value, bool) or not isinstance(unit, str):
        raise ValueError("余额格式无效。")
    if not re.fullmatch(r"[A-Za-z0-9\u4e00-\u9fff\- _]{1,20}", unit):
        raise ValueError("计量单位无效。")
    raw = str(value).strip()
    if len(raw) > 40:
        raise ValueError("余额格式无效。")
    number = Decimal(raw)
    if not number.is_finite() or abs(number.as_tuple().exponent) > 20:
        raise ValueError("余额格式无效。")
    return {"amount": format(number, "f"), "unit": unit.strip()}


def _quota_result(status, message, amounts=()):
    first = amounts[0] if amounts else {"amount": None, "unit": ""}
    return {
        "available": status == "ok", "status": status, "amount": first["amount"],
        "balance": first["amount"], "unit": first["unit"], "currency": first["unit"],
        "balances": list(amounts), "message": message, "updated_at": _now(),
    }


def _provider_quota(config):
    url, key = config["baseUrl"], config["key"]
    if not url:
        return _quota_result("unconfigured", "尚未接入模型服务。")
    origin = _origin(url)
    endpoint = config["balanceUrl"]
    if not endpoint:
        if origin == ("https", "api.deepseek.com", 443):
            endpoint = "https://api.deepseek.com/user/balance"
        elif origin == ("https", "openrouter.ai", 443):
            endpoint = "https://openrouter.ai/api/v1/key"
        else:
            return _quota_result("unavailable", "供应商未配置余额接口，可在模型设置中填写。")
    if _origin(endpoint) != origin:
        return _quota_result("unavailable", "余额接口须与模型接口同源。")
    payload = _request_json(endpoint, key)
    if "balance_infos" in payload:
        amounts = [_balance(row["total_balance"], row["currency"]) for row in payload["balance_infos"]]
        if not amounts:
            return _quota_result("unavailable", "供应商未返回余额。")
        return _quota_result("ok", " · ".join(f"{a['amount']} {a['unit']}" for a in amounts), amounts)
    data = payload.get("data", payload)
    if "limit_remaining" in data:
        if data["limit_remaining"] is None:
            return _quota_result("unavailable", "当前密钥未设置预算上限，供应商未返回账户余额。")
        amount = _balance(data["limit_remaining"], "USD")
        return _quota_result("ok", "当前 API 密钥的剩余预算。", [amount])
    if "total_credits" in data and "total_usage" in data:
        amount = Decimal(_balance(data["total_credits"], "USD")["amount"]) - Decimal(_balance(data["total_usage"], "USD")["amount"])
        return _quota_result("ok", "账户剩余额度。", [_balance(amount, "USD")])
    for field in ("balance", "amount", "remaining"):
        if field in data:
            unit = data.get("currency") or data.get("unit")
            if not unit:
                return _quota_result("unavailable", "余额接口未提供计量单位。")
            return _quota_result("ok", "已从供应商更新额度。", [_balance(data[field], unit)])
    return _quota_result("unavailable", "余额接口未返回支持的余额字段。")


def _change_flags(saved, changes, catalog):
    if isinstance(changes, list):
        if not all(isinstance(item, dict) and "id" in item and "enabled" in item for item in changes):
            raise ValueError("开关设置格式无效。")
        changes = {item["id"]: item["enabled"] for item in changes}
    if not isinstance(changes, dict):
        raise ValueError("开关设置格式无效。")
    for flag, enabled in changes.items():
        if flag not in catalog or type(enabled) is not bool:
            raise ValueError("未知的技能或插件开关。")
        saved[flag] = enabled


class ProfileStore:
    def __init__(self, data_dir):
        self.root = Path(data_dir)
        _ensure_data_directory(self.root)
        self.path = self.root / "profiles.json"
        self.lock = threading.RLock()
        self.cache = {}
        self.session_keys = {}
        self.created = False
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            legacy_accounts = self.root / "workspaces"
            try:
                existing = next(legacy_accounts.iterdir(), None)
            except FileNotFoundError:
                existing = None
            if existing is not None:
                raise RuntimeError("此工作区已有账号目录，但缺少 profiles.json。请恢复原账号配置后再打开。")
            account = _account("本地作者")
            self.state = {"activeId": account["id"], "accounts": {account["id"]: account}}
            _save_json(self.path, self.state)
            self.created = True

    def _active(self):
        account = self.state["accounts"].get(self.state["activeId"])
        if not account:
            raise PermissionError("请先选择本机账号。")
        return account

    def _commit(self, state):
        _save_json(self.path, state)
        self.state = state

    def list_accounts(self):
        with self.lock:
            return {"accounts": [{"id": a["id"], "name": a["name"]} for a in self.state["accounts"].values()],
                    "activeId": self.state["activeId"]}

    def create_account(self, name):
        name = _text(name, 64, "账号名称", True)
        with self.lock:
            if any(a["name"].casefold() == name.casefold() for a in self.state["accounts"].values()):
                raise ValueError("该账号名称已存在。")
            account = _account(name)
            state = copy.deepcopy(self.state)
            state["accounts"][account["id"]] = account
            state["activeId"] = account["id"]
            self._commit(state)
            return self.get_settings()

    def switch_account(self, account_id):
        with self.lock:
            if not isinstance(account_id, str) or account_id not in self.state["accounts"]:
                raise ValueError("未找到指定账号。")
            self._commit({**self.state, "activeId": account_id})
            return self.get_settings()

    def logout(self):
        with self.lock:
            self._commit({**self.state, "activeId": None})
            return self.get_settings()

    def account_data_dir(self):
        with self.lock:
            path = self.root / "workspaces" / self._active()["id"]
            _ensure_data_directory(path)
            return path

    def get_settings(self):
        with self.lock:
            active = self.state["accounts"].get(self.state["activeId"])
            account = active or _account("")
            model = account["model"]
            result = {
                **self.list_accounts(), "version": VERSION,
                "account": {"id": active["id"], "name": active["name"]} if active else None,
                "prefs": {**DEFAULT_PREFS, **account["prefs"]},
                "model": {k: model[k] for k in ("baseUrl", "model", "balanceUrl")},
            }
            session_only = account["id"] in self.session_keys
            result["model"]["hasKey"] = bool(model["secret"]) or session_only
            persistent_storage = "system" if os.name == "nt" else "file"
            result["model"]["keyStorage"] = "session" if session_only else (persistent_storage if model["secret"] else "none")
            for group, catalog in (("skills", SKILLS), ("plugins", PLUGINS)):
                result[group] = [{"id": k, "name": title, "description": desc, "enabled": account[group].get(k, True)}
                                 for k, (title, desc) in catalog.items()]
            return result

    def update_settings(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("设置格式无效。")
        with self.lock:
            active = self._active()
            state = copy.deepcopy(self.state)
            account = state["accounts"][active["id"]]
            identity = payload.get("account", {})
            if not isinstance(identity, dict):
                raise ValueError("账号设置格式无效。")
            if "name" in identity:
                name = _text(identity["name"], 64, "账号名称", True)
                if any(a["id"] != account["id"] and a["name"].casefold() == name.casefold() for a in state["accounts"].values()):
                    raise ValueError("该账号名称已存在。")
                account["name"] = name
            prefs = payload.get("prefs", {})
            model = payload.get("model", {})
            if not isinstance(prefs, dict) or not isinstance(model, dict):
                raise ValueError("设置格式无效。")
            for field, choices in (("language", ("zh-CN", "en")), ("theme", ("light", "dark", "system")), ("accent", ("teal", "blue", "plum"))):
                if field in prefs:
                    if prefs[field] not in choices:
                        raise ValueError("无效的语言或外观选项。")
                    account["prefs"][field] = prefs[field]
            if "fontSize" in prefs:
                size = prefs["fontSize"]
                if type(size) is not int or not 10 <= size <= 32:
                    raise ValueError("字号范围为 10–32。")
                account["prefs"]["fontSize"] = size
            for field, maximum in (("personalization", 2000), ("voice", 400)):
                if field in prefs:
                    account["prefs"][field] = _text(prefs[field], maximum, "偏好设置")
            saved = account["model"]
            for field in ("baseUrl", "model", "balanceUrl"):
                if field in model:
                    saved[field] = _text(model[field], 2048 if field != "model" else 160, "模型配置")
            saved["baseUrl"] = saved["baseUrl"].rstrip("/")
            origin = _origin(saved["baseUrl"])
            session_key = self.session_keys.get(active["id"])
            if origin != _origin(active["model"]["baseUrl"]):
                saved["secret"] = ""
                session_key = None
                if "balanceUrl" not in model:
                    saved["balanceUrl"] = ""
            if saved["balanceUrl"] and _origin(saved["balanceUrl"]) != origin:
                raise ValueError("余额接口须与模型接口同源。")
            for key_field in ("apiKey", "key"):
                if key_field in model:
                    key = _text(model[key_field], 4096, "密钥")
                    if key and (not key.isascii() or re.search(r"[\x00-\x20\x7f]", key)):
                        raise ValueError("密钥包含空白或无效字符。")
                    if key and not origin:
                        raise ValueError("请先填写模型服务地址。")
                    session_key = None
                    saved["secret"] = ""
                    if key:
                        try:
                            saved["secret"] = base64.b64encode(_key_transform(key.encode())).decode()
                        except (ValueError, OSError):
                            # Restricted Windows sessions sometimes lack a DPAPI user profile.
                            session_key = key
            for group, catalog in (("skills", SKILLS), ("plugins", PLUGINS)):
                if group in payload:
                    _change_flags(account[group], payload[group], catalog)
            self._commit(state)
            if session_key:
                self.session_keys[active["id"]] = session_key
            else:
                self.session_keys.pop(active["id"], None)
            if model:
                self.cache.pop(active["id"], None)
            return self.get_settings()

    def model_config(self):
        with self.lock:
            account = self._active()
            model = account["model"]
            return {"base_url": model["baseUrl"], "model": model["model"], "api_key": self.session_keys.get(account["id"]) or _secret_text(account),
                    "skills": account["skills"].copy(), "plugins": account["plugins"].copy(),
                    "personalization": account["prefs"].get("personalization", ""), "language": account["prefs"]["language"]}

    def quota(self, refresh=False, account_id=None):
        with self.lock:
            if account_id is not None and account_id != self.state["activeId"]:
                raise RuntimeError("当前账号已切换，请刷新页面后重试。")
            if not self.state["activeId"]:
                return _quota_result("unconfigured", "请先选择本机账号。")
            account = self._active()
            cached = self.cache.get(account["id"])
            if not refresh and cached and time.monotonic() - cached[0] < 30:
                return copy.deepcopy(cached[1])
            session_key = self.session_keys.get(account["id"])
            config = {**account["model"], "key": session_key or _secret_text(account)}
        try:
            result = _provider_quota(config)
        except HTTPError as exc:
            result = _quota_result("error", f"供应商返回 HTTP {exc.code}，请检查接口与密钥权限。")
        except (OSError, URLError):
            result = _quota_result("error", "无法连接余额接口，请检查网络或稍后刷新。")
        except (ValueError, KeyError, TypeError, InvalidOperation):
            result = _quota_result("error", "供应商响应格式不受支持。")
        with self.lock:
            current = self.state["accounts"].get(account["id"])
            if self.state["activeId"] != account["id"] or not current or current["model"] != account["model"] or self.session_keys.get(account["id"]) != session_key:
                return _quota_result("unavailable", "当前设置已更改，请刷新额度。")
            self.cache[account["id"]] = time.monotonic(), result
        return copy.deepcopy(result)

    def feedback(self, text):
        message = _text(text, 8000, "反馈", True)
        with self.lock:
            account_id = self._active()["id"]
            folder = self.root / "feedback" / account_id
            _ensure_data_directory(folder)
            record = {"id": uuid.uuid4().hex, "text": message, "created_at": _now()}
            _save_json(folder / (record["id"] + ".json"), record)
            return {"id": record["id"], "message": "反馈已保存到本机。"}

    def check_updates(self):
        url = os.environ.get("FORMALEX_UPDATE_URL", "").strip()
        result = {"version": VERSION, "available": False, "status": "unconfigured"}
        if not url:
            return {**result, "message": "当前安装未配置发布渠道。"}
        try:
            _origin(url)
            manifest = _request_json(url)
            latest = manifest["version"]
            if not isinstance(latest, str) or not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", latest):
                raise ValueError("未知版本。")
            found = tuple(map(int, latest.split("."))) > tuple(map(int, VERSION.split(".")))
            result.update(status="update" if found else "current", available=found, latest=latest,
                          message=f"发现新版本 {latest}。" if found else "已是最新版本。")
            release = manifest.get("url")
            if found and release and _origin(release)[0] == "https":
                result["url"] = release
            return result
        except (OSError, URLError, ValueError, KeyError, TypeError):
            return {"version": VERSION, "available": False, "status": "error", "message": "无法读取发布渠道，请稍后再试。"}
