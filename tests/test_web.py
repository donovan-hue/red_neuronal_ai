import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "nexus" / "web"
sys.path.insert(0, str(ROOT / "nexus" / "src"))
import server


class WebContractTests(unittest.TestCase):
    def test_pages_have_no_inline_script_or_style(self):
        for name in ("index.html", "avatar-demo.html"):
            with self.subTest(page=name):
                html = (WEB / name).read_text(encoding="utf-8")
                self.assertNotIn("<script>", html)
                self.assertNotIn("<style>", html)
                self.assertNotIn(" style=", html)
                self.assertIn('rel="stylesheet"', html)
                self.assertIn("<script src=", html)

    def test_index_references_assets_and_accessibility(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="/app.js"', html)
        self.assertIn('href="/style.css"', html)
        self.assertIn('href="/favicon.svg"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('role="log"', html)
        self.assertIn('class="sr-only"', html)
        self.assertIn('id="stop"', html)
        self.assertIn('id="b-export"', html)

    def test_client_uses_abort_and_local_storage(self):
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("AbortController", app)
        self.assertIn("localStorage", app)
        self.assertIn("'/api/chat'", app)
        self.assertIn("X-Nexus-Api-Token", app)
        self.assertNotIn("innerHTML", app)
        self.assertIn("sessionStorage.removeItem", app)

    def test_interface_assets_revalidate_immediately(self):
        source = (ROOT / "nexus" / "src" / "server.py").read_text(encoding="utf-8")
        self.assertIn('".html", ".css", ".js", ".svg", ".webmanifest"', source)

    def test_csp_is_strict(self):
        headers = server._security_headers(server.Handler)
        csp = headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertEqual(headers["X-Frame-Options"], "DENY")

    def test_javascript_parses_when_node_available(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node no disponible")
        for name in ("app.js", "avatar-demo.js", "neural.js"):
            with self.subTest(script=name):
                result = subprocess.run([node, "--check", str(WEB / name)],
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_id_used_by_app_js_exists_in_index(self):
        app = (WEB / "app.js").read_text(encoding="utf-8")
        html = (WEB / "index.html").read_text(encoding="utf-8")
        used = set(re.findall(r"""\$\('#([\w-]+)'\)""", app))
        used |= set(re.findall(r"""getElementById\(['"]([\w-]+)['"]\)""", app))
        used |= set(re.findall(r"""querySelector\(['"]#([\w-]+)['"]\)""", app))
        self.assertTrue(used)
        declared = set(re.findall(r'id="([\w-]+)"', html))
        self.assertEqual(sorted(used - declared), [])

    def test_app_never_injects_html_from_server(self):
        app = (WEB / "app.js").read_text(encoding="utf-8")
        for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(risky, app)
        self.assertIn("textContent", app)
        self.assertIn("event.type === 'error'", app)

    def test_layout_is_responsive_and_has_two_themes(self):
        css = (WEB / "style.css").read_text(encoding="utf-8")
        for marker in ("@media (max-width: 900px)", "@media (min-width: 901px)",
                       "100dvh", "env(safe-area-inset-bottom)", "position: sticky",
                       "prefers-reduced-motion", 'html[data-theme="light"]'):
            with self.subTest(marker=marker):
                self.assertIn(marker, css)

    def test_admin_controls_are_hidden_by_default(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for control in ("b-eval", "b-train", "b-cfg"):
            with self.subTest(control=control):
                self.assertRegex(html, r'id="%s"[^>]*data-admin[^>]*hidden' % control)
        self.assertRegex(html, r'id="b-logout"[^>]*data-auth[^>]*hidden')
        self.assertRegex(html, r'data-admin-panel[^>]*hidden')
        app = (WEB / "app.js").read_text(encoding="utf-8")
        for marker in ("[data-admin]", "applyRole", "admin_enabled", "[data-auth]"):
            with self.subTest(marker=marker):
                self.assertIn(marker, app)

    def test_hidden_attribute_wins_over_button_styles(self):
        css = (WEB / "style.css").read_text(encoding="utf-8")
        self.assertIn("[hidden] { display: none !important; }", css)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for control in ("b-eval", "b-train", "b-cfg", "b-logout"):
            with self.subTest(control=control):
                self.assertRegex(html, r'id="%s"[^>]*hidden' % control)

    def test_mobile_topbar_keeps_only_essentials(self):
        css = (WEB / "style.css").read_text(encoding="utf-8")
        for marker in ("flex-wrap: nowrap", ".topbar .pills .pill:not(#p-eng)",
                       ".topbar > .topbar-actions > .btn { display: none; }"):
            with self.subTest(marker=marker):
                self.assertIn(marker, css)

    def test_theme_toggle_and_mobile_drawer(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for control in ("b-theme", "b-panel", "scrim"):
            with self.subTest(control=control):
                self.assertIn('id="%s"' % control, html)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        for marker in ("nexus.theme.v1", "panel-open", "aria-expanded", "autosize"):
            with self.subTest(marker=marker):
                self.assertIn(marker, app)

    def test_visible_name_is_sabado_and_tech_names_stay(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn("<title>Sábado · sistema de IA</title>", html)
        self.assertIn("<h1>SÁBADO</h1>", html)
        self.assertIn('aria-label="Conversación con Sábado"', html)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("Soy Sábado.", app)
        avatar = (WEB / "avatar-demo.html").read_text(encoding="utf-8")
        self.assertIn("<h2>SÁBADO</h2>", avatar)
        self.assertIn('aria-label="Conversación con Sábado"', avatar)
        self.assertNotIn(">NEXUS<", avatar)
        self.assertIn("Sábado, avatar sintético", (WEB / "nexus-avatar.svg").read_text(encoding="utf-8"))
        # Los identificadores técnicos no cambian: despliegue y Termux intactos.
        self.assertIn("X-Nexus-Api-Token", app)
        self.assertIn("NEXUS_API_TOKEN", app)

    def test_example_buttons_are_gone(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="ex"', html)
        self.assertNotIn('class="ex"', html)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("EXAMPLES", app)
        self.assertNotIn("#ex", app)

    def test_installable_app_assets(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('rel="manifest" href="/manifest.webmanifest"', html)
        self.assertIn("apple-touch-icon", html)
        manifest = json.loads((WEB / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifest["short_name"], "Sábado")
        self.assertEqual(manifest["display"], "standalone")
        sources = {icon["src"] for icon in manifest["icons"]}
        self.assertIn("/icon-192.png", sources)
        self.assertIn("/icon-512.png", sources)
        self.assertTrue((WEB / "icon-192.png").is_file())
        self.assertTrue((WEB / "icon-512.png").is_file())
        worker = (WEB / "sw.js").read_text(encoding="utf-8")
        self.assertIn("caches.open", worker)
        self.assertIn("'/api/'", worker)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("serviceWorker.register('/sw.js')", app)

    def test_neural_background_is_local_and_light(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="neural"', html)
        self.assertIn('src="/neural.js"', html)
        app = (WEB / "neural.js").read_text(encoding="utf-8")
        for marker in ("requestAnimationFrame", "prefers-reduced-motion",
                       "devicePixelRatio", "Math.min(window.devicePixelRatio || 1, 2)",
                       "document.hidden"):
            with self.subTest(marker=marker):
                self.assertIn(marker, app)
        self.assertNotIn("http://", app)
        self.assertNotIn("https://", app)
        css = (WEB / "style.css").read_text(encoding="utf-8")
        self.assertIn(".neural-bg", css)
        self.assertIn("position: fixed", css)

    def test_favicon_and_styles_exist(self):
        self.assertTrue((WEB / "favicon.svg").is_file())
        css = (WEB / "style.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn(":focus-visible", css)



    def test_openapi_covers_every_route(self):
        spec = (ROOT / "nexus" / "docs" / "openapi.yaml").read_text(encoding="utf-8")
        source = (ROOT / "nexus" / "src" / "server.py").read_text(encoding="utf-8")
        paths = set(re.findall(r'path == "(/(?:api|v1)/[^"]*)"', source))
        paths |= set(re.findall(r'path in \(([^)]*)\)', source) and [])
        for group in re.findall(r'path in \(([^)]*)\)', source):
            paths |= set(re.findall(r'"(/(?:api|v1)/[^"]*)"', group))
        dynamic = {"/api/download/": "/api/download/{name}", "/api/run/": "/api/run/{name}",
                   "/api/conversations/": "/api/conversations/{id}"}
        normalized = {dynamic.get(p, p) for p in paths}
        normalized.add("/api/conversations/{id}")
        missing = sorted(p for p in normalized if f"  {p}:" not in spec)
        self.assertEqual(missing, [])
        self.assertIn("openapi: 3.1.0", spec)
        self.assertIn("bearerAuth", spec)
        self.assertIn("example: sabado", spec)
        self.assertIn("aliases:", spec)


if __name__ == "__main__":
    unittest.main()
