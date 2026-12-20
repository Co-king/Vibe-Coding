import re
import unicodedata


def for_speech(text: str) -> str:
    """Render common booking notation as Mandarin before sending it to TTS."""
    text = re.sub(r"(?m)^\s*(?:[-*+•]|#{1,6}|\d+[.)、])\s+", "", text)
    text = re.sub(r"[¥￥]\s*(\d[\d,]*(?:\.\d+)?)\s*元?", lambda m: m[1].replace(",", "") + "元", text)
    text = re.sub(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)",
                  lambda m: f"{m[1]}年{int(m[2])}月{int(m[3])}日", text)
    text = re.sub(r"(?<=\d)\s*[-–—~～]\s*(?=\d)", "到", text)
    text = re.sub(r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)(?!\d)",
                  lambda m: f"{int(m[1])}点" + (f"{int(m[2])}分" if int(m[2]) else "整"), text)
    text = re.sub(r"[-−](?=\d)", "负", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*[%％]", r"百分之\1", text)
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text)
    text = re.sub(r"[*`#_~]|[\ufe0e\ufe0f\u200d]", "", text)
    text = re.sub(r"[-–—]+", "，", text)
    text = "".join(c for c in text if unicodedata.category(c) != "So")
    text = re.sub(r"[，,]\s*(?=[，,。！？])", "", text).strip()
    return text if any(c.isalnum() for c in text) else ""
