"""安全工具模块：
1. 模型 API 密钥加密/解密（Windows 优先 DPAPI，非 Windows 使用 Fernet/AES 兜底，严禁明文落库）。
2. 简易学生/访客令牌与管理员鉴权依赖（get_current_user / require_admin）。
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import Settings, get_settings

# ---------------------------------------------------------------------------
# 1. 密钥加密与解密（Windows DPAPI + 跨平台 Fernet fallback）
# ---------------------------------------------------------------------------

_DPAPI_PREFIX = "dpapi:v1:"
_FERNET_PREFIX = "fernet:v1:"


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi_available() -> bool:
    return sys.platform == "win32" and hasattr(ctypes, "windll")


def _dpapi_protect(raw: bytes) -> bytes:
    """使用 Windows CryptProtectData (CurrentUser 作用域) 加密字节。"""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    if not raw:
        return b""

    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out_blob = _DataBlob()

    # CRYPTPROTECT_UI_FORBIDDEN = 0x01
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "StarPlusSecret",
        None,
        None,
        None,
        0x01,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise RuntimeError("Windows DPAPI CryptProtectData 加密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(cipher_bytes: bytes) -> bytes:
    """使用 Windows CryptUnprotectData 解密字节。"""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    if not cipher_bytes:
        return b""

    buf = ctypes.create_string_buffer(cipher_bytes, len(cipher_bytes))
    in_blob = _DataBlob(
        len(cipher_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    )
    out_blob = _DataBlob()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x01,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise RuntimeError("Windows DPAPI CryptUnprotectData 解密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _safe_compare(a: str, b: str) -> bool:
    """UTF-8 安全的常量时间字符串比较，避免传入非 ASCII 字符时 hmac.compare_digest 抛出 TypeError。"""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def validate_startup_security(settings: Settings | None = None) -> None:
    """应用启动安全门禁：生产环境强制校验高熵密钥与管理凭据，非 Windows 非开发环境禁止空密钥。"""
    cfg = settings or get_settings()
    if cfg.env == "production":
        if not cfg.secret_key or len(cfg.secret_key.strip()) < 32:
            raise RuntimeError(
                "生产环境启动被拒绝：必须配置至少 32 位的高熵 STARPLUS_SECRET_KEY"
            )
        if not cfg.admin_token or len(cfg.admin_token.strip()) < 16:
            raise RuntimeError(
                "生产环境启动被拒绝：必须配置至少 16 位的高熵 STARPLUS_ADMIN_TOKEN"
            )
    elif cfg.env == "staging" and sys.platform != "win32" and not cfg.secret_key.strip():
        raise RuntimeError(
            "预发非 Windows 环境启动被拒绝：必须显式配置 STARPLUS_SECRET_KEY（禁止进程级临时密钥）"
        )


def _is_link_local_or_metadata_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip_obj.is_link_local or str(ip_obj) == "169.254.169.254"


def _is_non_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_model_base_url(
    url: str,
    *,
    allow_private: bool | None = None,
    settings: Settings | None = None,
) -> str:
    """校验模型 base_url 防 SSRF。

    - 仅允许 http/https（生产且未显式允许私网时强制 https）。
    - 始终拦截云元数据 / 链路本地地址（169.254.169.254 等）与 userinfo 凭据注入。
    - 当 allow_private=False（生产默认）时，拦截回环、私网、保留与未指定 IP。
    - 当 allow_private=True（本机开发默认）时，允许本机 Ollama/vLLM 等局域网服务。
    """
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) > 512:
        raise ValueError("模型 base_url 长度不得超过 512 字符")

    cfg = settings or get_settings()
    private_ok = cfg.can_use_private_model_base_url if allow_private is None else allow_private

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("模型 base_url 仅支持 http/https 协议")
    if not private_ok and scheme != "https":
        raise ValueError("生产环境模型 base_url 必须使用 https:// 协议")
    if parsed.username or parsed.password:
        raise ValueError("模型 base_url 不允许包含内嵌用户名或密码")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("模型 base_url 缺少有效主机名")

    if host in ("metadata.google.internal", "169.254.169.254"):
        raise ValueError("禁止访问云元数据地址")

    if not private_ok and (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise ValueError(f"生产环境禁止模型 base_url 指向本地或内网域名: {host}")

    # 1. 若主机本身为 IP 字面量，直接校验
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_link_local_or_metadata_ip(literal_ip):
            raise ValueError(f"禁止模型 base_url 访问链路本地/元数据地址: {host}")
        if not private_ok and _is_non_public_ip(literal_ip):
            raise ValueError(f"生产环境禁止模型 base_url 指向私网或回环地址: {host}")
        return cleaned

    # 2. 对域名尝试解析 IP，防范 DNS 指向私网/元数据地址
    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError:
        addr_infos = []

    for info in addr_infos:
        ip_str = info[4][0]
        try:
            resolved_ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if _is_link_local_or_metadata_ip(resolved_ip):
            raise ValueError(f"域名 {host} 解析到受限元数据/链路本地地址，已拒绝")
        if not private_ok and _is_non_public_ip(resolved_ip):
            raise ValueError(f"生产环境禁止域名 {host} 解析到私网/回环地址 ({ip_str})")

    return cleaned


def _derive_fernet_key(secret_key: str, *, env: str | None = None) -> bytes:
    """从配置密钥生成 32 字节 URL-safe base64 Fernet Key（严禁按 PID 派生）。"""
    if secret_key and secret_key.strip():
        seed = secret_key.strip().encode("utf-8")
    else:
        current_env = env or get_settings().env
        if current_env not in ("development", "test"):
            raise RuntimeError(
                "非开发/测试环境必须显式配置 STARPLUS_SECRET_KEY，禁止使用临时派生 Fernet 密钥"
            )
        # 仅开发/测试环境使用跨 Worker 稳定的本机开发种子，不再使用 os.getpid()
        seed = f"starplus-local-dev-fernet-{sys.platform}".encode("utf-8")
    digest = hashlib.sha256(seed).digest()
    return base64.urlsafe_b64encode(digest)


class SecretCipher:
    """统一敏感信息加解密器。

    - Windows 环境：优先使用 DPAPI（无需在环境变量中保存主密钥）。
    - 非 Windows 环境（或显式强制 Fernet 时）：使用 Fernet (AES-128-CBC + HMAC-SHA256)。
    - 严禁返回或存储明文。
    """

    def __init__(self, secret_key: str | None = None, prefer_dpapi: bool = True) -> None:
        self._secret_key = secret_key if secret_key is not None else get_settings().secret_key
        self._prefer_dpapi = prefer_dpapi and _dpapi_available()
        self._fernet = Fernet(_derive_fernet_key(self._secret_key))

    def encrypt(self, plaintext: str) -> str:
        """加密明文字符串，返回带算法前缀的密文。"""
        if not plaintext:
            return ""
        raw = plaintext.encode("utf-8")
        if self._prefer_dpapi:
            protected = _dpapi_protect(raw)
            return _DPAPI_PREFIX + base64.b64encode(protected).decode("ascii")
        token = self._fernet.encrypt(raw).decode("ascii")
        return _FERNET_PREFIX + token

    def decrypt(self, ciphertext: str) -> str:
        """解密带前缀的密文字符串。拒绝无前缀明文输入以防误用。"""
        if not ciphertext:
            return ""
        if ciphertext.startswith(_DPAPI_PREFIX):
            if not _dpapi_available():
                raise RuntimeError("当前平台不支持解密 Windows DPAPI 密文")
            payload = base64.b64decode(ciphertext[len(_DPAPI_PREFIX) :])
            return _dpapi_unprotect(payload).decode("utf-8")
        if ciphertext.startswith(_FERNET_PREFIX):
            token = ciphertext[len(_FERNET_PREFIX) :].encode("ascii")
            try:
                return self._fernet.decrypt(token).decode("utf-8")
            except InvalidToken as exc:
                raise RuntimeError("Fernet 密文解密失败，请核对 STARPLUS_SECRET_KEY") from exc
        raise ValueError("无效的密文格式：缺少加密版本前缀，拒绝读取未加密凭据")

    @staticmethod
    def mask_secret(plaintext: str) -> str:
        """生成仅用于后台回显的脱敏掩码。"""
        if not plaintext:
            return ""
        if len(plaintext) <= 8:
            return "*" * len(plaintext)
        return f"{plaintext[:4]}{'*' * min(8, len(plaintext) - 8)}{plaintext[-4:]}"


def encrypt_secret(plaintext: str, *, secret_key: str | None = None) -> str:
    return SecretCipher(secret_key=secret_key).encrypt(plaintext)


def decrypt_secret(ciphertext: str, *, secret_key: str | None = None) -> str:
    return SecretCipher(secret_key=secret_key).decrypt(ciphertext)


# ---------------------------------------------------------------------------
# 2. 身份鉴权与归属模型（仅用于服务端鉴权与归属，严禁拼入 LLM 输入）
# ---------------------------------------------------------------------------

_GUEST_NAMESPACE = uuid.UUID("7f3b9a42-5c11-4a7d-9b30-1e4f8c2a6d01")


@dataclass(frozen=True, slots=True)
class AuthPrincipal:
    """已鉴权访问主体（学生 / 访客 / 管理员）。"""

    user_id: uuid.UUID
    tenant_id: str = "default"
    role: str = "student"  # student | guest | admin
    display_name: str = ""

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _signing_key(settings: Settings) -> bytes:
    if settings.secret_key and settings.secret_key.strip():
        return settings.secret_key.strip().encode("utf-8")
    if settings.env in ("development", "test"):
        return b"starplus-dev-only-token-signing-key"
    raise RuntimeError("非开发/测试环境必须配置 STARPLUS_SECRET_KEY 以签发和校验访问令牌")


def issue_user_token(
    user_id: uuid.UUID,
    *,
    tenant_id: str = "default",
    role: str = "student",
    expires_in_sec: int | None = None,
    settings: Settings | None = None,
) -> str:
    """签发带过期时间的轻量化 HMAC-SHA256 访问令牌（无外部状态，支持多 worker）。"""
    cfg = settings or get_settings()
    now_ts = int(time.time())
    ttl = int(expires_in_sec if expires_in_sec is not None else cfg.user_token_ttl_sec)
    payload = json.dumps(
        {
            "uid": str(user_id),
            "tid": tenant_id,
            "role": role,
            "iat": now_ts,
            "exp": now_ts + max(60, ttl),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    body = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(_signing_key(cfg), body.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"sp1.{body}.{sig}"


def parse_user_token(token: str, *, settings: Settings | None = None) -> AuthPrincipal | None:
    """解析并验签 sp1 令牌（含非 ASCII 防护与 exp 过期校验），失败返回 None。"""
    cfg = settings or get_settings()
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != "sp1":
        return None
    _, body, sig = parts
    try:
        body_bytes = body.encode("ascii")
    except UnicodeEncodeError:
        return None
    try:
        key_bytes = _signing_key(cfg)
    except RuntimeError:
        return None
    expected = hmac.new(key_bytes, body_bytes, hashlib.sha256).hexdigest()[:32]
    if not _safe_compare(sig, expected):
        return None
    padding = "=" * (-len(body) % 4)
    try:
        data: dict[str, Any] = json.loads(base64.urlsafe_b64decode(body + padding).decode("utf-8"))
        exp_val = data.get("exp")
        if exp_val is not None:
            if time.time() > float(exp_val):
                return None
        elif cfg.env not in ("development", "test"):
            # 生产/预发环境强制要求令牌携带 exp
            return None
        return AuthPrincipal(
            user_id=uuid.UUID(str(data["uid"])),
            tenant_id=str(data.get("tid") or "default"),
            role=str(data.get("role") or "student"),
        )
    except Exception:
        return None


def _principal_from_guest_key(guest_key: str, tenant_id: str = "default") -> AuthPrincipal:
    """将客户端访客标识映射为稳定 UUID，保证归属隔离与幂等性。"""
    cleaned = guest_key.strip()
    try:
        uid = uuid.UUID(cleaned)
    except ValueError:
        uid = uuid.uuid5(_GUEST_NAMESPACE, f"{tenant_id}:{cleaned}")
    return AuthPrincipal(user_id=uid, tenant_id=tenant_id, role="guest")


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


async def get_optional_user(
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_guest_id: str | None = Header(default=None, alias="X-Guest-Id"),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
    settings: Settings = Depends(get_settings),
) -> AuthPrincipal | None:
    """解析当前请求身份（未携带凭据时返回 None）。

    安全边界：
    - 生产/预发环境严禁信任未签名客户端请求头（X-User-Id / X-Guest-Id / X-Tenant-Id）或明文 Cookie。
    - 仅 development / test 环境允许未签名访客头以方便本机联调与隔离测试。
    """
    is_dev_or_test = settings.env in ("development", "test")
    tenant_id = ((x_tenant_id or "default").strip() or "default") if is_dev_or_test else "default"

    # 1. 管理员令牌优先识别
    bearer = _extract_bearer(authorization)
    if settings.admin_token:
        candidate = x_admin_token or bearer
        if candidate and _safe_compare(candidate, settings.admin_token):
            admin_uid = uuid.uuid5(_GUEST_NAMESPACE, f"{tenant_id}:admin")
            return AuthPrincipal(user_id=admin_uid, tenant_id=tenant_id, role="admin")

    if os.environ.get("STARPLUS_DESKTOP_SINGLE_STUDENT") == "1":
        return _principal_from_guest_key("student_a", tenant_id="default")

    # 2. 签名用户令牌
    if bearer:
        parsed = parse_user_token(bearer, settings=settings)
        if parsed is not None:
            return parsed

    # 3. 签名访客 Cookie（生产与开发均可使用服务端签发的 sp1.* 访客令牌）
    cookie_guest = request.cookies.get("sp_guest_id")
    if cookie_guest:
        parsed_cookie = parse_user_token(cookie_guest, settings=settings)
        if parsed_cookie is not None:
            return parsed_cookie
        if is_dev_or_test:
            return _principal_from_guest_key(cookie_guest, tenant_id=tenant_id)

    # 4. 仅开发/测试环境允许未签名访客头
    if is_dev_or_test:
        if x_user_id and x_user_id.strip():
            return _principal_from_guest_key(x_user_id, tenant_id=tenant_id)
        if x_guest_id and x_guest_id.strip():
            return _principal_from_guest_key(x_guest_id, tenant_id=tenant_id)

    return None


async def get_current_user(
    principal: AuthPrincipal | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
) -> AuthPrincipal:
    """获取当前用户身份；开发/测试环境缺省降级为匿名访客，生产环境强制鉴权。"""
    if principal is not None:
        return principal
    if settings.env in ("development", "test"):
        # 开发/测试环境允许无头请求使用固定匿名访客，但仍具备独立 owner_id
        return _principal_from_guest_key("local-dev-guest", tenant_id="default")
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="未提供有效的访问令牌或访客会话标识",
    )


async def require_admin(
    authorization: str | None = Header(default=None),
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    settings: Settings = Depends(get_settings),
) -> AuthPrincipal:
    """强制管理员鉴权依赖（隔离普通用户令牌与管理后台通道）。"""
    is_dev_or_test = settings.env in ("development", "test")
    tenant_id = ((x_tenant_id or "default").strip() or "default") if is_dev_or_test else "default"
    bearer = _extract_bearer(authorization)

    # 1. 若配置了服务端 admin_token，一律优先并强制通过 admin_token 核验（不可被普通 sp1 令牌绕过）
    if settings.admin_token:
        candidate = x_admin_token or bearer
        if candidate and (_safe_compare(candidate, settings.admin_token) or _parent_sessions.get(candidate, 0) > time.monotonic()):
            admin_uid = uuid.uuid5(_GUEST_NAMESPACE, f"{tenant_id}:admin")
            return AuthPrincipal(user_id=admin_uid, tenant_id=tenant_id, role="admin")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员鉴权失败",
        )

    # 2. 仅本机开发/测试环境未配置 admin_token 时允许签名 admin 令牌或受控本地访问；生产环境一律拒绝
    if is_dev_or_test and os.environ.get("STARPLUS_DESKTOP_SINGLE_STUDENT") != "1":
        if bearer:
            parsed = parse_user_token(bearer, settings=settings)
            if parsed is not None and parsed.is_admin:
                return parsed
        admin_uid = uuid.uuid5(_GUEST_NAMESPACE, f"{tenant_id}:dev-admin")
        return AuthPrincipal(user_id=admin_uid, tenant_id=tenant_id, role="admin")

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="服务端尚未配置管理员访问凭据",
    )


def generate_secure_token(nbytes: int = 24) -> str:
    """生成高熵随机令牌（用于管理码或会话签发）。"""
    return secrets.token_urlsafe(nbytes)

# Desktop tickets are local, short-lived and consumed exactly once.
from fastapi import APIRouter, Response
parent_router = APIRouter()
_parent_tickets: dict[str, float] = {}
_parent_sessions: dict[str, float] = {}

def _issue(store, lifetime):
    now = time.monotonic()
    for k in list(store):
        if store[k] <= now:
            store.pop(k, None)
    if len(store) >= 128:
        raise HTTPException(429, '当前会话较多，请稍后再试')
    token = secrets.token_urlsafe(32)
    store[token] = now + lifetime
    return token

def _local_parent(request, response):
    response.headers['Cache-Control'] = 'no-store'
    if not request.client or request.client.host != '127.0.0.1':
        raise HTTPException(403, '仅限本机托盘使用')

@parent_router.post('/api/admin/desktop-ticket')
async def desktop_ticket(request: Request, response: Response, settings: Settings = Depends(get_settings)):
    _local_parent(request,response)
    if not settings.admin_token or not _safe_compare(request.headers.get('X-Admin-Token',''),settings.admin_token):
        raise HTTPException(403, '管理码不正确')
    return {'ticket':_issue(_parent_tickets,30)}

@parent_router.post('/api/admin/parent-session')
async def parent_session(request: Request, response: Response, settings: Settings = Depends(get_settings)):
    response.headers['Cache-Control']='no-store'
    ticket = request.headers.get('X-Desktop-Ticket','')
    if ticket:
        _local_parent(request,response)
        if _parent_tickets.pop(ticket,0) <= time.monotonic():
            raise HTTPException(403,'请重新输入管理码')
    elif not settings.admin_token or not _safe_compare(request.headers.get('X-Admin-Token',''),settings.admin_token):
        raise HTTPException(403,'管理码不正确')
    return {'session': _issue(_parent_sessions,3600)}

@parent_router.delete('/api/admin/parent-session')
async def end_parent_session(request: Request):
    _parent_sessions.pop(request.headers.get('X-Admin-Token',''),None)
    return {'ok':True}
