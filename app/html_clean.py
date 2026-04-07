"""
HTML → 供 LLM 阅读的文本：物理删除图片/动图等媒体，超链接转为 Markdown [文字](URL)。
"""
import re

from bs4 import BeautifulSoup, NavigableString

MAX_BODY_CHARS = 200_000

# 与图片、动图、嵌入物相关的标签，整段移除（不保留占位）
_MEDIA_TAGS = frozenset(
    {
        "img",
        "picture",
        "source",  # 常与 picture/video 搭配
        "video",
        "audio",
        "embed",
        "object",
        "canvas",
        "map",
        "area",
        "track",
    }
)


def normalize_plain_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def _decompose_media_and_noise(soup: BeautifulSoup) -> None:
    for tag in soup(["script", "style", "noscript", "template", "iframe", "svg"]):
        tag.decompose()
    for name in _MEDIA_TAGS:
        for t in soup.find_all(name):
            t.decompose()
    for inp in soup.find_all("input"):
        t = (inp.get("type") or "").lower()
        if t in ("image",):
            inp.decompose()


def _links_to_markdown(soup: BeautifulSoup) -> None:
    """把 <a href> 换成 [文字](URL)，便于模型读。"""
    while True:
        a = soup.find("a", href=True)
        if not a:
            break
        href = (a.get("href") or "").strip()
        if not href:
            a.unwrap()
            continue
        text = a.get_text(separator=" ", strip=True)
        if not text:
            text = href
        text = text.replace("]", "\\]")
        a.replace_with(NavigableString(f"[{text}]({href})"))


def _buttons_to_text(soup: BeautifulSoup) -> None:
    """保留按钮可读文案（无 URL 时仅文字）。"""
    for btn in soup.find_all("button"):
        label = btn.get_text(separator=" ", strip=True)
        btn.replace_with(NavigableString(label if label else "[按钮]"))


def clean_html_to_text(html: str) -> str:
    """
    强拆 HTML：
    - 删除图片/动图等媒体标签（无占位）；
    - 超链接转为 Markdown [文字](URL)；
    - button 保留为纯文字；
    - 其余抽成纯文本。
    """
    if not html or not html.strip():
        return ""

    soup = BeautifulSoup(html, "html.parser")

    _decompose_media_and_noise(soup)
    # 先拆媒体，避免 <a><img/></a> 里只剩空链
    _links_to_markdown(soup)
    _buttons_to_text(soup)

    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))

    text = soup.get_text(separator="\n")
    return normalize_plain_text(text)


def extract_body(*, text: str | None, html: str | None) -> str:
    plain = (text or "").strip()
    if plain:
        out = normalize_plain_text(plain)
    elif html:
        out = clean_html_to_text(html)
    else:
        out = ""
    if len(out) > MAX_BODY_CHARS:
        out = out[:MAX_BODY_CHARS] + "\n\n[正文已截断]"
    return out
