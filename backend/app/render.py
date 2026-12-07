"""Headless Chromium: checks and renders Mermaid, prints PDFs. All network access is blocked."""

from pathlib import Path

from .config import ROOT_DIR, get_settings


class RendererUnavailable(Exception):
    pass


def mermaid_js_path() -> Path:
    configured = get_settings().mermaid_js
    default = ROOT_DIR / "frontend/node_modules/mermaid/dist/mermaid.min.js"
    path = Path(configured) if configured else default
    if not path.is_file():
        raise RendererUnavailable(f"mermaid.min.js not found at {path}. Run npm install in frontend/.")
    return path


class DiagramRenderer:
    """Context manager around one browser. Use from a single thread."""

    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright

            self._playwright = sync_playwright().start()
        except Exception as exc:
            raise RendererUnavailable(str(exc)) from exc
        try:
            self._browser = self._playwright.chromium.launch()
        except Exception as exc:
            self._playwright.stop()
            raise RendererUnavailable(
                "Chromium is not installed. Run: python -m playwright install chromium"
            ) from exc
        self._page = None
        self._count = 0
        return self

    def __exit__(self, *exc):
        self._browser.close()
        self._playwright.stop()

    def _new_page(self):
        page = self._browser.new_page(device_scale_factor=2)
        page.route("**/*", lambda route: route.abort())
        return page

    def _mermaid_page(self):
        if self._page is None:
            script = mermaid_js_path()
            page = self._new_page()
            page.set_content("<!doctype html><body style='margin:0'><div id='out'></div></body>")
            page.add_script_tag(path=str(script))
            page.evaluate(
                "mermaid.initialize({startOnLoad:false, securityLevel:'strict', theme:'neutral',"
                " htmlLabels:false, flowchart:{htmlLabels:false}})"
            )
            self._page = page
        return self._page

    def svg(self, code: str) -> str:
        page = self._mermaid_page()
        self._count += 1
        return page.evaluate(
            "async ([id, code]) => (await mermaid.render(id, code)).svg",
            [f"diagram{self._count}", code],
        )

    def error_for(self, code: str) -> str | None:
        page = self._mermaid_page()  # setup failures must not look like bad diagrams
        try:
            self.svg(code)
            return None
        except Exception as exc:
            page.evaluate("document.querySelectorAll('body > div:not(#out)').forEach(e => e.remove())")
            return str(exc)

    def png(self, code: str) -> bytes:
        svg = self.svg(code)
        page = self._mermaid_page()
        page.evaluate(
            """svg => {
                const out = document.getElementById('out');
                out.style.display = 'inline-block';
                out.innerHTML = svg;
                const el = out.querySelector('svg');
                const box = el.viewBox.baseVal;
                el.style.maxWidth = 'none';
                el.setAttribute('width', box.width);
                el.setAttribute('height', box.height);
            }""",
            svg,
        )
        image = page.locator("#out > svg").screenshot()
        page.evaluate("document.getElementById('out').innerHTML = ''")
        return image

    def pdf(self, html: str) -> bytes:
        page = self._new_page()
        try:
            page.set_content(html)
            return page.pdf(
                format="A4",
                print_background=True,
                margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
            )
        finally:
            page.close()
