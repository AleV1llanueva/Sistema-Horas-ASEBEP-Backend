"""Utilidades de acceso a actividades privadas.

La llave se guarda como HMAC-SHA256 para poder buscarla sin guardar el
texto original. El token identifica la actividad en un enlace o QR.
"""

import hashlib
import hmac
import os
import secrets

SECRET_KEY = os.getenv("SECRET_KEY") or ""


def hash_llave(llave: str) -> str:
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        llave.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verificar_llave(llave: str, hash_guardado: str | None) -> bool:
    if not llave or not hash_guardado:
        return False
    return hmac.compare_digest(hash_llave(llave), hash_guardado)


def generar_token_acceso() -> str:
    return secrets.token_urlsafe(32)


def obtener_url_acceso(token: str) -> str:
    base = (
        os.getenv("FRONTEND_BASE_URL")
        or os.getenv("BASE_URL")
        or ""
    ).rstrip("/")
    return f"{base}/actividades/unirse?token={token}"
