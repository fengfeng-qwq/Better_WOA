"""公开单快照仓库里的历史 A/B fixture；不依赖 Git 历史。"""
from pathlib import Path

_DIR = Path(__file__).resolve().parent / "fixtures" / "history"


def read_text(name: str) -> str:
    path = _DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"缺少历史 fixture：{path}")
    return path.read_text(encoding="utf-8")
