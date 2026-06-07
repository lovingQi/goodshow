"""见微舆情公司字段 AES-CBC 解密（每条 item 自带 key/iv）。"""
from __future__ import annotations

import base64
import json
import re

from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_CODE_RE = re.compile(r"(\d{6})")


def decrypt_companies(ciphertext: str, key_b64: str, iv_b64: str) -> list[dict]:
    """解密 majorCompaniesEncrypt / companiesEncrypt → 公司列表。失败返回 []。"""
    if not ciphertext or not key_b64 or not iv_b64:
        return []
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        key = base64.b64decode(key_b64)
        iv = base64.b64decode(iv_b64)
        ct = base64.b64decode(ciphertext)
        decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        pt = decryptor.update(ct) + decryptor.finalize()
        if pt and pt[-1] <= 16:  # 去 PKCS7 填充
            pt = pt[: -pt[-1]]
        data = json.loads(pt.decode("utf-8", "replace"))
        return data if isinstance(data, list) else []
    except Exception as exc:  # noqa: BLE001  解密失败不应阻断采集
        logger.debug("舆情公司字段解密失败：%s", exc)
        return []


def parse_stock_code(stock_code_field: str) -> str:
    """'中信博(688408.SH)' -> '688408'。"""
    if not stock_code_field:
        return ""
    m = _CODE_RE.search(stock_code_field)
    return m.group(1) if m else ""
