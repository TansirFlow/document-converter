from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        if _is_disallowed_ip(ip.ipv4_mapped):
            return True
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def validate_outbound_url(url: str, *, allow_private: bool = False, max_length: int = 4096) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("地址不能为空")
    if len(cleaned) > max_length:
        raise ValueError(f"地址长度不能超过 {max_length} 个字符")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError("地址不能包含空白或控制字符")

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("地址必须使用 http 或 https 协议")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("地址不允许包含内嵌账号或密码")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("地址端口号无效") from exc

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("地址缺少有效的主机名")

    if not allow_private:
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise ValueError("不允许访问本机或内网域名")
        ip_literal: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
        try:
            ip_literal = ipaddress.ip_address(host.split("%", 1)[0])
        except ValueError:
            ip_literal = None
        if ip_literal is not None:
            if _is_disallowed_ip(ip_literal):
                raise ValueError("不允许访问内网、回环或保留 IP 地址")
        else:
            try:
                addr_infos = socket.getaddrinfo(host, None)
            except OSError:
                addr_infos = []
            for info in addr_infos:
                sockaddr = info[4]
                if not sockaddr:
                    continue
                resolved_raw = str(sockaddr[0]).split("%", 1)[0]
                try:
                    resolved_ip = ipaddress.ip_address(resolved_raw)
                except ValueError:
                    continue
                if _is_disallowed_ip(resolved_ip):
                    raise ValueError("目标域名解析到内网或受限 IP 地址，已拒绝访问")

    return cleaned


def sanitize_filename(value: str | None, fallback: str = "document") -> str:
    if not value:
        return fallback
    cleaned = str(value).replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned).strip(" .")
    if not cleaned:
        return fallback
    if len(cleaned) > 240:
        path = Path(cleaned)
        stem = path.stem
        suffix = path.suffix
        if stem and suffix and len(suffix) <= 16:
            max_stem = max(1, 240 - len(suffix))
            truncated_stem = stem[:max_stem].rstrip(" .")
            cleaned = f"{truncated_stem}{suffix}" if truncated_stem else cleaned[:240].rstrip(" .")
        else:
            cleaned = cleaned[:240].rstrip(" .")
    return cleaned or fallback


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def local_timezone():
    tz_name = get_settings().app_timezone or "Asia/Shanghai"
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name in {"Asia/Shanghai", "Asia/Chongqing", "PRC", "CST"}:
            return timezone(timedelta(hours=8))
        return timezone.utc


def local_day_start_utc(days_ago: int = 0) -> datetime:
    tz = local_timezone()
    now_local = datetime.now(tz)
    target = (now_local - timedelta(days=days_ago)).replace(hour=0, minute=0, second=0, microsecond=0)
    return target.astimezone(timezone.utc).replace(tzinfo=None)


def local_date_str(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(local_timezone()).date().isoformat()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str) -> str:
    normalized = normalize_email(email)
    if len(normalized) > 255 or not EMAIL_RE.match(normalized):
        raise ValueError("请输入有效的邮箱地址")
    return normalized


def validate_password(password: str) -> None:
    if len(password) < 8:
        raise ValueError("密码至少需要 8 位")
    if len(password) > 128:
        raise ValueError("密码不能超过 128 位")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValueError("密码需要同时包含字母和数字")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value.encode("ascii"))


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    n, r, p, dklen = 2**14, 8, 1, 64
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, digest_b64 = encoded.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = _unb64(salt_b64)
        expected = _unb64(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def new_csrf_token() -> str:
    return secrets.token_urlsafe(28)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _fernet() -> Fernet:
    raw = hashlib.sha256(get_settings().app_secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str | None) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("无法解密供应商密钥，请检查 APP_SECRET_KEY 是否发生变化") from exc


def mask_secret(value: str) -> str:
    if not value:
        return ""
    tail = value[-4:] if len(value) >= 4 else value
    return f"••••••••{tail}"


def mask_api_key_encrypted(encrypted: str | None) -> str:
    if not encrypted:
        return ""
    try:
        return mask_secret(decrypt_secret(encrypted))
    except RuntimeError:
        return "已配置（无法解密）"
