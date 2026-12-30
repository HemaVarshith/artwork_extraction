from pathlib import Path
import uuid

def safe_id() -> str:
    return uuid.uuid4().hex

def safe_filename(name: str) -> str:
    cleaned = Path(name).name
    return "".join(c for c in cleaned if c.isalnum() or c in "._- ")[:160] or "catalogue.pdf"
