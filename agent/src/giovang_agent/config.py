"""Đọc cấu hình từ `agent/.env` (nếu có) vào biến môi trường.

Không thêm thư viện: file `.env` chỉ gồm các dòng `TÊN=giá trị`, dòng bắt đầu bằng `#` là chú thích.
Biến đã có sẵn trong môi trường (ví dụ trên máy chủ triển khai) không bị ghi đè.
Giá trị rỗng bị bỏ qua, để một dòng `AWS_SESSION_TOKEN=` trống không làm hỏng credentials.
"""

import os
import re
from pathlib import Path

DEFAULT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # agent/.env

DEFAULT_MODEL = "gpt-6.1-terra"  # OpenAI, suy luận medium; DeepSeek vẫn dùng được qua GIOVANG_*_MODEL
ENV_READER_MODEL = "GIOVANG_READER_MODEL"
ENV_AGENT_MODEL = "GIOVANG_AGENT_MODEL"
ENV_CHECKER_MODEL = "GIOVANG_CHECKER_MODEL"

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return re.sub(r"\s+#.*$", "", value)  # chú thích cuối dòng khi không có ngoặc


def load_env(path: str | Path | None = None, *, override: bool = False) -> list[str]:
    """Nạp file `.env`. Trả về tên các biến đã đặt (không bao giờ trả giá trị)."""
    env_path = Path(path) if path else DEFAULT_ENV_FILE
    if not env_path.is_file():
        return []
    loaded = []
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = _LINE.match(line)
        if not match:
            continue
        name, value = match.group(1), _unquote(match.group(2))
        if not value or (name in os.environ and not override):
            continue
        os.environ[name] = value
        loaded.append(name)
    return loaded


def model_for(purpose: str) -> str:
    """Bí danh model cho từng việc: "reader", "agent", "checker"."""
    env = {"reader": ENV_READER_MODEL, "agent": ENV_AGENT_MODEL, "checker": ENV_CHECKER_MODEL}[purpose]
    return os.environ.get(env, "").strip() or DEFAULT_MODEL
