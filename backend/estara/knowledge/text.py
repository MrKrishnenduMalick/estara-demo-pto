"""Reading documents and splitting them into passages, and the word handling search needs in four languages."""
from __future__ import annotations

import csv
import io
import re
from typing import Any

STOP = {"a", "an", "the", "is", "are", "was", "were", "be", "been", "do", "does", "did", "can", "could", "will", "would", "should", "may", "might", "i", "you", "he", "she", "it", "we", "they", "my", "your", "our", "their", "me", "us", "of", "in", "on", "at", "to", "for", "from", "by", "with", "about", "as", "and", "or", "but", "if", "then", "than", "that", "this", "these", "those", "there", "here", "what", "which", "who", "whom", "when", "where", "why", "how", "much", "many", "any", "some", "no", "not", "please", "tell", "give", "want", "need", "know", "have", "has", "had", "get", "kya", "hai", "hain", "ka", "ki", "ke", "ko", "se", "mein", "main", "par", "aur", "ya", "kab", "kaise", "kitna", "kitni", "kitne", "kaun", "mujhe", "aap", "aapka", "aapke", "hum", "yeh", "ye", "woh", "wo", "tha", "thi", "ho", "hoga", "kar", "karna", "karo", "chahiye", "batao", "bataiye", "bhi", "nahi", "na", "haan", "ji", "toh", "abhi", "क्या", "है", "हैं", "का", "की", "के", "को", "से", "में", "पर", "और", "या", "कब", "कैसे", "कितना", "कितनी", "कितने", "कौन", "मुझे", "आप", "आपका", "आपके", "हम", "यह", "ये", "वह", "वो", "था", "थी", "थे", "हो", "होगा", "कर", "करना", "करो", "चाहिए", "बताओ", "बताइए", "भी", "नहीं", "हाँ", "जी", "तो", "अभी", "मैं", "কি", "কী", "আছে", "এর", "এবং", "বা", "কখন", "কিভাবে", "কীভাবে", "কত", "কে", "আমি", "আমার", "আপনি", "আপনার", "আমরা", "এই", "সেই", "ওই", "ছিল", "হবে", "কর", "করা", "করতে", "চাই", "বলুন", "ও", "না", "হ্যাঁ", "তো", "এখন", "জন্য", "থেকে", "কোন", "কোথায়", "হয়"}
WORD = re.compile(r"[a-z0-9\u0900-\u0963\u0966-\u097f\u0980-\u09ff]+")
DIGITS = str.maketrans("०१२३४५६७८९০১২৩৪৫৬৭৮৯", "01234567890123456789")


def words(s: str) -> list[str]:
    return WORD.findall(s.lower().translate(DIGITS))


def _stem(w: str) -> str:
    for end in ("ings", "ing", "ies", "ed", "es", "s"):
        if w.isascii() and w.endswith(end) and len(w) - len(end) >= 3:
            return w[: -len(end)] + ("y" if end == "ies" else "")
    return w


def terms(s: str) -> list[str]:
    """Content words, lightly stemmed, in order, without repeats."""
    return list(dict.fromkeys(_stem(w) for w in words(s) if w not in STOP and (len(w) > 1 or w.isdigit())))


def _ocr(page: Any) -> str:
    import pytesseract
    try:
        have = set(pytesseract.get_languages())
    except (pytesseract.TesseractError, pytesseract.TesseractNotFoundError):
        return ""
    lang = "+".join(x for x in ("eng", "hin", "ben") if x in have) or "eng"
    return pytesseract.image_to_string(page.render(scale=2.2).to_pil(), lang=lang, timeout=60)


def extract(ext: str, data: bytes) -> list[dict[str, Any]]:
    """[{page, text, ocr}]. Raises ValueError with a reason a person can act on."""
    if ext == "pdf":
        import pypdf
        import pypdfium2
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise ValueError("The PDF is locked with a password")
            if len(reader.pages) > 500:
                raise ValueError("PDFs can have up to 500 pages")
            out, scan = [], None
            for i, p in enumerate(reader.pages):
                text, ocr = (p.extract_text() or "").strip(), False
                if len(text) < 40:
                    scan = scan or pypdfium2.PdfDocument(data)
                    found = _ocr(scan[i]).strip()
                    if len(found) > len(text):
                        text, ocr = found, True
                out.append({"page": i + 1, "text": text, "ocr": ocr})
        except pypdf.errors.PyPdfError as exc:
            raise ValueError("The PDF is damaged") from exc
    elif ext == "docx":
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        try:
            d = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise ValueError("The Word file is damaged") from exc
        lines = []
        for b in d.iter_inner_content():
            if isinstance(b, Paragraph) and b.text.strip():
                lines.append(("# " if (b.style and (b.style.name or "").startswith("Heading")) else "") + b.text.strip())
            elif isinstance(b, Table):
                lines += ["", *(" | ".join(c.text.strip().replace("\n", " ") for c in r.cells) for r in b.rows), ""]
        out = [{"page": None, "text": "\n".join(lines), "ocr": False}]
    elif ext == "json":
        import json

        def walk(v: Any, name: str = "") -> list[str]:
            if isinstance(v, dict):
                flat = "; ".join(f"{k}: {x}" for k, x in v.items() if not isinstance(x, dict | list) and x is not None)
                return ([flat] if flat else []) + [ln for k, x in v.items() if isinstance(x, dict | list) for ln in ["", f"# {f'{name} {k}'.strip()}", *walk(x, str(k))]]
            if isinstance(v, list):
                return [ln for x in v for ln in (walk(x, name) if isinstance(x, dict | list) else [str(x)])]
            return [str(v)]
        try:
            out = [{"page": None, "text": "\n".join(walk(json.loads(data))), "ocr": False}]
        except ValueError as exc:
            raise ValueError("This is not valid JSON") from exc
    elif ext == "csv":
        rows = [r for r in csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))) if any(r)]
        out = [{"page": None, "text": "\n".join(" | ".join(x.strip() for x in r) for r in rows), "ocr": False}]
    else:
        out = [{"page": None, "text": data.decode("utf-8-sig", "replace"), "ocr": False}]
    if sum(len(p["text"].strip()) for p in out) < 10:
        raise ValueError("No readable text was found")
    return [{**p, "text": p["text"].replace("\x00", "")} for p in out]


def from_html(html: str) -> tuple[str, str]:
    from bs4 import BeautifulSoup
    s = BeautifulSoup(html, "html.parser")
    title = s.title.get_text(strip=True) if s.title else ""
    for x in s(["script", "style", "nav", "footer", "header", "noscript", "form", "iframe", "svg"]):
        x.decompose()
    for h in s(re.compile("^h[1-6]$")):
        h.insert_before("\n# ")
    for tr in s("tr"):
        tr.replace_with(" | ".join(c.get_text(" ", strip=True) for c in tr(["td", "th"])) + "\n")
    text = re.sub(r"#\s*\n+\s*", "# ", s.get_text("\n"))
    return title, re.sub(r"\n\s*\n+", "\n\n", text).strip()


KINDS = {"Price list": "price rate cost lakh crore per sq ft", "Policy": "policy refund cancellation terms conditions", "Legal": "rera agreement title clause legal registration", "Finance": "loan emi bank interest finance", "FAQ": "faq question answer frequently", "Brochure": "amenities location lifestyle premium luxury"}


def classify(title: str, text: str) -> str:
    """A suggested category from the words used. People can change it."""
    w = words(title) * 5 + words(text[:6000])
    score = {k: sum(w.count(x) for x in v.split()) for k, v in KINDS.items()}
    best = max(score, key=lambda k: score[k])
    return best if score[best] >= 3 else "General"


_HEAD = re.compile(r"^(#{1,6}\s+.+|\d+(\.\d+)*[.)]?\s+[A-Z].{2,70}|[A-Z][A-Z0-9 &/,-]{4,70})$")
SIZE = 900


def split(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Passages of about 900 characters that never cross a heading; table rows keep their heading row."""
    out: list[dict[str, Any]] = []
    section = ""
    for p in pages:
        buf: list[str] = []
        page = p["page"]

        def flush(table: bool = False, page: Any = page, buf: list[str] = buf) -> None:
            text = "\n".join(buf).strip()
            if text:
                out.append({"section": section or None, "page": page, "text": text, "is_table": table})  # noqa: B023
            buf.clear()
        lines = p["text"].splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.count("|") >= 1 and i + 1 < len(lines) and lines[i + 1].count("|") >= 1:
                flush()
                rows = []
                while i < len(lines) and "|" in lines[i]:
                    if not re.fullmatch(r"[\s|:-]+", lines[i]):
                        rows.append(lines[i].strip().strip("|").strip())
                    i += 1
                head = rows[0]
                for r in rows[1:]:
                    if buf and sum(map(len, buf)) + len(r) > SIZE:
                        flush(True)
                    if not buf:
                        buf.append(head)
                    buf.append(r)
                flush(True)
                continue
            i += 1
            if _HEAD.match(line):
                flush()
                section = line.lstrip("# ").strip()[:200]
                continue
            if not line:
                if sum(map(len, buf)) > SIZE * .5:
                    flush()
                continue
            for part in ([line] if len(line) <= SIZE else re.findall(rf".{{1,{SIZE}}}(?:[.!?।]\s|\s|$)", line)):
                if buf and sum(map(len, buf)) + len(part) > SIZE:
                    tail = buf[-1][-160:].split(" ", 1)[-1]  # a little overlap, so an answer split in two is still found
                    flush()
                    buf.append(tail)
                buf.append(part.strip())
        flush()
    return out
