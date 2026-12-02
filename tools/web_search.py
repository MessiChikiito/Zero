"""Búsqueda web y lectura de páginas sin dependencias externas."""

import html
import re
from typing import Any, Dict, List
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from tools.registry import tools_registry

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _clean(raw: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", raw or "")).strip()


def _real_url(href: str) -> str:
    if href.startswith("//"):
        href = f"https:{href}"
    if "duckduckgo.com/l/" in href:
        params = parse_qs(urlparse(href).query)
        if "uddg" in params:
            return unquote(params["uddg"][0])
    return href


@tools_registry.register(
    name="search_web_data",
    description="Busca datos reales en Internet y devuelve títulos, URLs y fragmentos.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "max_results": {"type": "integer"},
        },
        "required": ["query"],
    },
)
def search_web_data(query: str, max_results: int = 5) -> Dict[str, Any]:
    query = (query or "").strip()
    if not query:
        raise ValueError("La búsqueda necesita un texto.")

    limit = max(1, min(10, int(max_results)))
    results: List[Dict[str, str]] = []

    try:
        response = httpx.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": _USER_AGENT},
            timeout=25,
            follow_redirects=True,
        )
        body = response.text
        links = re.findall(
            r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S
        )
        snippets = re.findall(
            r'class="result__snippet"[^>]*>(.*?)</a>', body, re.S
        )
        for index, (href, title) in enumerate(links[:limit]):
            results.append(
                {
                    "title": _clean(title),
                    "url": _real_url(html.unescape(href)),
                    "snippet": _clean(snippets[index]) if index < len(snippets) else "",
                }
            )
    except Exception:
        results = []

    if not results:
        try:
            response = httpx.get(
                "https://es.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "format": "json",
                    "srlimit": limit,
                },
                headers={"User-Agent": _USER_AGENT},
                timeout=25,
            )
            for item in response.json().get("query", {}).get("search", []):
                title = item.get("title", "")
                results.append(
                    {
                        "title": title,
                        "url": f"https://es.wikipedia.org/wiki/{title.replace(' ', '_')}",
                        "snippet": _clean(item.get("snippet", "")),
                    }
                )
        except Exception:
            results = []

    if not results:
        raise RuntimeError("La búsqueda no devolvió resultados.")

    return {"query": query, "count": len(results), "results": results}


@tools_registry.register(
    name="fetch_web_page",
    description="Descarga una página y devuelve su texto plano para leer los datos.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "max_chars": {"type": "integer"},
        },
        "required": ["url"],
    },
)
def fetch_web_page(url: str, max_chars: int = 6000) -> Dict[str, Any]:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Solo se permiten URLs HTTP(S).")

    response = httpx.get(
        parsed.geturl(),
        headers={"User-Agent": _USER_AGENT},
        timeout=30,
        follow_redirects=True,
    )
    response.raise_for_status()
    text = response.text
    title_match = re.search(r"(?is)<title\b[^>]*>(.*?)</title>", text)
    title = " ".join(_clean(title_match.group(1)).split()) if title_match else ""
    text = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", text)
    main = re.search(r"(?is)<(main|article)\b[^>]*>(.*?)</\1>", text)
    if main:
        text = main.group(2)
    text = re.sub(r"(?is)<br\s*/?>|</(?:p|div|li|h[1-6]|tr)>", "\n", text)
    text = _clean(text)
    text = "\n".join(line for raw in text.splitlines() if (line := " ".join(raw.split())))
    if not text:
        raise RuntimeError("La página no devolvió texto legible.")
    limit = max(500, min(20000, int(max_chars)))

    return {
        "url": str(response.url),
        "status": response.status_code,
        "title": title,
        "chars": len(text),
        "text": text[:limit],
    }
