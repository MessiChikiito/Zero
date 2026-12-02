import asyncio
import base64
import os
import re
import threading
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlencode, urlparse

from config import settings
from tools.registry import tools_registry


browser_session: ContextVar[str | None] = ContextVar("browser_session", default=None)


def _opera_executable() -> Path | None:
    from tools.apps import opera_executable

    return opera_executable()


class _BrowserRuntime:
    """Mantiene Playwright en un hilo propio con su propio event loop.

    FastAPI ya corre un loop asyncio, y la API sync de Playwright no puede
    convivir con él. Un loop persistente también conserva el navegador entre
    llamadas.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._playwright = None
        self._context = None
        self._pages = {}
        self._latest_page = None
        self.engine = None
        self.fallback_reason = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._run_loop,
                    args=(self._loop,),
                    name="zero-playwright",
                    daemon=True,
                )
                self._thread.start()
            return self._loop

    @staticmethod
    def _run_loop(loop: asyncio.AbstractEventLoop) -> None:
        asyncio.set_event_loop(loop)
        loop.run_forever()

    def call(self, coroutine_factory, timeout: float = 60.0):
        loop = self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coroutine_factory(), loop)
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError as exc:
            future.cancel()
            raise RuntimeError("El navegador agotó el tiempo de espera.") from exc

    async def _launch(self):
        from playwright.async_api import Error, async_playwright

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        opera = _opera_executable()
        launch = self._playwright.chromium.launch_persistent_context
        options = dict(headless=False, viewport=None, timeout=12000)
        if opera is not None:
            try:
                self._context = await launch(
                    str(Path("logs/.opera-gx-profile").resolve()),
                    executable_path=str(opera), **options,
                )
                self.engine = "Opera GX"
            except Error:
                self.fallback_reason = "Opera GX no pudo iniciar el perfil de Zero."
        else:
            self.fallback_reason = "No se encontró Opera GX."

        if self._context is None:
            self._context = await launch(str(Path("logs/.browser-profile").resolve()), **options)
            self.engine = "Chromium"
        self._context.on("close", self._context_closed)

    def _context_closed(self, _context):
        self._context = None

    async def page(self, *, new: bool = False):
        session = browser_session.get()
        if not new:
            page = self._pages.get(session) if session is not None else self._latest_page
            if page is None or page.is_closed():
                raise RuntimeError("La pestaña de esta tarea está cerrada o todavía no se abrió. Abre la URL en una pestaña nueva.")
            return page

        if self._context is None:
            self.fallback_reason = None
            await self._launch()
        page = await self._context.new_page()
        await page.bring_to_front()
        self._pages[session] = page
        self._latest_page = page
        return page

    def metadata(self):
        return {"browser": self.engine, "browser_fallback": self.fallback_reason}

    async def close(self) -> None:
        if self._context is not None:
            await self._context.close()
        self._context = None
        self._pages.clear()
        self._latest_page = None
        if self._playwright is not None:
            await self._playwright.stop()
        self._playwright = None


_runtime = _BrowserRuntime()

def close_browser_if_running() -> None:
    if _runtime._playwright is not None:
        _runtime.call(_runtime.close, timeout=15)


SEARCH_RESULT_SELECTORS = {
    "youtube": 'a#video-title, a#video-title-link, a[href*="/watch?"][title]',
    "wikipedia": ".mw-search-result-heading a",
    "amazon": '[data-component-type="s-search-result"] h2 a, '
              '[data-component-type="s-search-result"] a:has(h2)',
    "mercadolibre": "a.poly-component__title, h2.ui-search-item__title a",
}


def _verification_required(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(
        marker in path
        for marker in ("account-verification", "/validatecaptcha", "/signin", "/login", "/sorry")
    )


async def _search_evidence(page, site: str, limit: int = 3) -> Dict[str, Any]:
    from playwright.async_api import TimeoutError as PlaywrightTimeout

    path = urlparse(page.url).path.lower()
    if _verification_required(page.url):
        return {"search_blocked": True, "search_results": []}

    if site == "wikipedia" and path.startswith("/wiki/"):
        return {"search_results": [{"title": await page.title(), "url": page.url}]}

    candidates = page.locator(SEARCH_RESULT_SELECTORS[site])
    try:
        await candidates.first.wait_for(state="visible", timeout=7000)
    except PlaywrightTimeout:
        return {
            "search_results": [], "search_blocked": _verification_required(page.url),
            "search_observed": False,
        }

    results = await candidates.evaluate_all(
        r"""(elements, site) => elements
            .map(a => {
                const title = (a.innerText || a.title || a.getAttribute('aria-label') || '')
                    .replace(/\s+/g, ' ').trim();
                const item = {title, url: a.href};
                if (site === 'amazon') {
                    const card = a.closest('[data-component-type="s-search-result"]');
                    const prices = card?.querySelectorAll(
                        '.a-price:not(.a-text-price):not([data-a-strike="true"])'
                    ) || [];
                    for (const price of prices) {
                        if (!price.getClientRects().length) continue;
                        const amount = price.querySelector('.a-offscreen')?.textContent.trim();
                        if (amount && /\d/.test(amount)) {
                            item.price = amount;
                            break;
                        }
                    }
                    item.shipping_text = Array.from(
                        card?.querySelectorAll('[data-cy="delivery-recipe"], [data-cy="delivery-block"]') || []
                    ).filter(node => node.getClientRects().length).map(node => node.innerText).join(' ');
                } else if (site === 'mercadolibre') {
                    const card = a.closest('.poly-card, .ui-search-layout__item, .ui-search-result');
                    const price = card?.querySelector(
                        '.poly-price__current .andes-money-amount:not(del *), ' +
                        '.ui-search-price__second-line .andes-money-amount:not(del *)'
                    );
                    if (price?.getClientRects().length) {
                        const symbol = price.querySelector('.andes-money-amount__currency-symbol')?.innerText;
                        const whole = price.querySelector('.andes-money-amount__fraction')?.innerText;
                        const cents = price.querySelector('.andes-money-amount__cents')?.innerText;
                        if (symbol && whole) item.price = symbol + whole + (cents ? ',' + cents : '');
                    }
                    item.shipping_text = Array.from(
                        card?.querySelectorAll('.poly-component__shipping, .ui-search-item__shipping') || []
                    ).filter(node => node.getClientRects().length).map(node => node.innerText).join(' ');
                }
                return item;
            })
            .filter(item => item.title && /^https?:/.test(item.url))""",
        site,
    )
    for item in results:
        url = urlparse(item["url"])
        if site == "youtube" and url.hostname == "www.youtube.com" and url.path == "/watch":
            video_id = parse_qs(url.query).get("v", [])
            if video_id:
                item["url"] = url._replace(query=urlencode({"v": video_id[0]}), fragment="").geturl()
        elif site == "amazon" and url.hostname == "www.amazon.com":
            product = re.search(r"/dp/[A-Z0-9]{10}(?=/|$)", url.path)
            if product:
                item["url"] = url._replace(path=product.group(), query="", fragment="").geturl()
    by_url = {}
    for item in results:
        by_url.setdefault(item["url"], item)
    return {"search_results": list(by_url.values())[:limit], "search_observed": bool(by_url)}


def read_shop_search(url: str, site: str, tab_key: str, *, resume: bool = False) -> dict:
    """Keep a separate tab per comparison and shop, including during login."""
    target = _validate_url(url)
    if site not in {"amazon", "mercadolibre"}:
        raise ValueError("Tienda no admitida.")

    async def handler():
        page = None
        response = None
        if resume:
            try:
                page = await _runtime.page()
            except RuntimeError:
                pass
        if page is None:
            page = await _runtime.page(new=True)
            response = await page.goto(target, wait_until="domcontentloaded", timeout=28000)
        elif not _verification_required(page.url):
            response = await page.goto(target, wait_until="domcontentloaded", timeout=28000)
        if response and response.status in {401, 403}:
            return {"search_blocked": True, "search_results": [], **_runtime.metadata()}
        if response and not response.ok:
            raise RuntimeError(f"La tienda respondió con HTTP {response.status}.")
        evidence = await _search_evidence(page, site, limit=36)
        return {**evidence, **_runtime.metadata()}

    from playwright.async_api import Error

    token = browser_session.set(tab_key)
    try:
        return _with_runtime(handler)
    except Error as exc:
        raise RuntimeError("No pude leer la pestaña de la tienda.") from exc
    finally:
        browser_session.reset(token)


def _require_playwright() -> None:
    try:
        import playwright  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Instala el navegador controlado:\n"
            "  pip install playwright\n"
            "  python -m playwright install chromium"
        ) from exc


def _validate_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Solo se permiten URLs HTTP(S) válidas.")

    allowed = settings.control_allowed_domains
    if allowed:
        host = (parsed.hostname or "").lower()
        if not any(host == domain or host.endswith(f".{domain}") for domain in allowed):
            raise PermissionError(
                f"El dominio '{host}' no está en CONTROL_ALLOWED_DOMAINS."
            )
    return parsed.geturl()


def _with_runtime(handler, timeout: float = 60.0):
    _require_playwright()
    try:
        return _runtime.call(handler, timeout=timeout)
    except Exception as exc:
        message = str(exc)
        if "Executable doesn't exist" in message or "playwright install" in message:
            raise RuntimeError(
                "Falta el binario del navegador. Ejecuta: python -m playwright install chromium"
            ) from exc
        raise


@tools_registry.register(
    name="browser_navigate",
    description=(
        "SOLO para que el agente lea una pagina de forma automatizada (Playwright, sin "
        "sesion del usuario y con captchas). Para abrir una URL al usuario usa open_in_opera."
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "wait_until": {"type": "string"},
            "search_site": {"type": "string", "enum": list(SEARCH_RESULT_SELECTORS)},
        },
        "required": ["url"],
    },
)
def browser_navigate(
    url: str, wait_until: str = "domcontentloaded", search_site: str = "",
) -> Dict[str, Any]:
    target = _validate_url(url)
    if wait_until not in {"load", "domcontentloaded", "networkidle", "commit"}:
        wait_until = "domcontentloaded"

    async def handler():
        page = await _runtime.page(new=True)
        response = await page.goto(target, wait_until=wait_until, timeout=28000)
        result = {
            "url": page.url,
            "title": await page.title(),
            "status": response.status if response else None,
            **_runtime.metadata(),
        }
        if _verification_required(page.url):
            result["search_blocked"] = True
        if search_site in SEARCH_RESULT_SELECTORS and response and response.ok:
            result.update(await _search_evidence(page, search_site))
            result.update(url=page.url, title=await page.title())
        return result

    return _with_runtime(handler)


@tools_registry.register(
    name="browser_click",
    description="Hace clic en un elemento del navegador controlado por selector CSS o texto.",
    parameters={
        "type": "object",
        "properties": {
            "selector": {"type": "string"},
            "text": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["confirmed"],
    },
)
def browser_click(
    selector: str = "",
    text: str = "",
    confirmed: bool = False,
) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Hacer clic en el navegador requiere confirmación explícita.")
    if not selector and not text:
        raise ValueError("Indica 'selector' o 'text'.")

    async def handler():
        page = await _runtime.page()
        if text:
            exact = page.get_by_text(text, exact=True)
            locator = exact if await exact.count() else page.get_by_text(text, exact=False)
        else:
            locator = page.locator(selector)
        await locator.click(timeout=15000)
        return {"clicked": text or selector, "url": page.url}

    return _with_runtime(handler)


@tools_registry.register(
    name="browser_type",
    description="Escribe texto en un campo del navegador controlado; requiere confirmación.",
    parameters={
        "type": "object",
        "properties": {
            "selector": {"type": "string"},
            "text": {"type": "string"},
            "submit": {"type": "boolean"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["selector", "text", "confirmed"],
    },
)
def browser_type(
    selector: str,
    text: str,
    submit: bool = False,
    confirmed: bool = False,
) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Escribir en el navegador requiere confirmación explícita.")
    if not selector or not text:
        raise ValueError("Indica 'selector' y 'text'.")
    if len(text) > 5000:
        raise ValueError("El texto supera 5000 caracteres.")

    async def handler():
        page = await _runtime.page()
        field = page.locator(selector)
        await field.fill(text, timeout=15000)
        if submit:
            await field.press("Enter", timeout=15000)
        return {"filled": selector, "submitted": bool(submit), "url": page.url}

    return _with_runtime(handler)


@tools_registry.register(
    name="browser_read",
    description="Lee el título, la URL y el texto visible del navegador controlado.",
    parameters={
        "type": "object",
        "properties": {"max_chars": {"type": "integer"}},
        "required": [],
    },
)
def browser_read(max_chars: int = 4000) -> Dict[str, Any]:
    limit = max(200, min(20000, int(max_chars)))

    async def handler():
        page = await _runtime.page()
        body_text = await page.evaluate(
            "() => (document.body ? document.body.innerText : '')"
        )
        return {
            "url": page.url,
            "title": await page.title(),
            "text": (body_text or "")[:limit],
            "search_blocked": _verification_required(page.url),
            **_runtime.metadata(),
        }

    return _with_runtime(handler)


@tools_registry.register(
    name="browser_screenshot",
    description="Captura la página del navegador controlado en PNG base64.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def browser_screenshot() -> Dict[str, Any]:
    async def handler():
        page = await _runtime.page()
        data = await page.screenshot(full_page=False)
        return {
            "mime": "image/png",
            "data": base64.b64encode(data).decode("ascii"),
            "url": page.url,
        }

    return _with_runtime(handler)


@tools_registry.register(
    name="browser_links",
    description=(
        "Lista los enlaces de la página actual del navegador controlado como pares "
        "texto + URL. Sirve para obtener la URL exacta antes de abrirla."
    ),
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer"},
            "filter": {"type": "string"},
        },
        "required": [],
    },
)
def browser_links(limit: int = 40, filter: str = "") -> Dict[str, Any]:
    async def handler():
        page = await _runtime.page()
        links = await page.eval_on_selector_all(
            "a[href]",
            "els => els.map(e => [(e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120), e.href])",
        )
        needle = (filter or "").strip().lower()
        if needle:
            links = [
                pair
                for pair in links
                if needle in pair[0].lower() or needle in pair[1].lower()
            ]
        return {"count": len(links), "links": links[: max(1, int(limit))], **_runtime.metadata()}

    return _with_runtime(handler)


@tools_registry.register(
    name="browser_close",
    description="Cierra el navegador controlado y libera sus recursos.",
    parameters={"type": "object", "properties": {}, "required": []},
)
def browser_close() -> Dict[str, Any]:
    _require_playwright()
    try:
        _runtime.call(_runtime.close, timeout=30)
    except Exception:
        pass
    return {"status": "closed"}
