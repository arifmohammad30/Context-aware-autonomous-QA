from __future__ import annotations

import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from qa_engine_v5.explorer import WorkflowExplorerV5
from qa_engine_v5.llm import parse_json_object
from qa_engine_v5.main import format_cli_summary
from qa_engine_v5.models import (
    ApplicationModelV5,
    ExplorationBudgets,
    ExplorationConfig,
    LLMInvocationRecord,
)
from qa_engine_v5.state import compute_substate_id, compute_template_id, normalize_route_pattern

_HOME_HTML = """<!doctype html>
<html>
<head><title>V5 Demo Store</title></head>
<body>
  <header>
    <div class="app_logo">BrandLogo</div>
    <nav>
      <a href="/">Home</a>
      <a href="/checkout">Checkout</a>
      <a href="https://example.org/external-partner">Partner Site</a>
    </nav>
  </header>
  <aside class="left-sidebar">
    <h2>CATEGORY</h2>
    <ul><li><a href="/products/1">Electronics</a></li></ul>
  </aside>
  <main>
    <h1>Featured Products</h1>
    <input type="search" aria-label="Search products" placeholder="Search..." />
    <select aria-label="Sort products">
      <option value="az">Name (A to Z)</option>
      <option value="lo">Price (low to high)</option>
    </select>
    <div role="tablist">
      <button role="tab" id="tab-all" aria-selected="true" onclick="selectTab('all')">All</button>
      <button role="tab" id="tab-sale" aria-selected="false" onclick="selectTab('sale')">On Sale</button>
    </div>
    <button id="open-modal-btn" onclick="document.getElementById('promo-dialog').showModal()">Promo Info</button>
    <button id="open-drawer-btn" onclick="openDrawer()">Open Drawer</button>
    <button id="disabled-btn" disabled>Disabled Action</button>
    <div style="position:relative; display:inline-block;">
      <button id="covered-btn">Covered Button</button>
      <div class="cover-shield" style="position:absolute; inset:0; background:rgba(0,0,0,0.2); z-index:5;"></div>
    </div>
    <dialog id="promo-dialog" aria-modal="true">
      <h3>Seasonal Promo</h3>
      <button id="close-modal-btn" onclick="document.getElementById('promo-dialog').close()">Close Promo</button>
    </dialog>
    <div id="drawer-backdrop" class="drawer-backdrop" style="display:none; position:fixed; inset:0; background:rgba(0,0,0,0.4); z-index:10;"></div>
    <aside id="nav-drawer" class="side-drawer" style="display:none; position:fixed; top:0; left:0; width:240px; height:100vh; background:#fff; z-index:11;">
      <h3>Drawer Menu</h3>
      <button id="close-drawer-btn" onclick="closeDrawer()">Close Drawer</button>
    </aside>
    <ul class="product-grid">
      <li class="product-card"><h4>Widget One</h4><p>Compact widget</p><span>$19.99</span><a href="/products/1">Product 1</a><button>Add to cart</button></li>
      <li class="product-card"><h4>Widget Two</h4><p>Standard widget</p><span>$29.99</span><a href="/products/2">Product 2</a><button>Add to cart</button></li>
      <li class="product-card"><h4>Widget Three</h4><p>Pro widget</p><span>$39.99</span><a href="/products/3">Product 3</a><button>Add to cart</button></li>
      <li class="product-card"><h4>Widget Four</h4><p>Ultra widget</p><span>$49.99</span><a href="/products/4">Product 4</a><button>Add to cart</button></li>
    </ul>
  </main>
  <footer>
    <h2>SUBSCRIPTION</h2>
    <form id="newsletter-form" onsubmit="event.preventDefault()">
      <label for="news-email">Your email address</label>
      <input id="news-email" type="email" required />
      <button type="submit">Subscribe</button>
    </form>
  </footer>
  <script>
    fetch('/api/products').then(r => r.json()).catch(() => {});
    function selectTab(which) {
      document.getElementById('tab-all').setAttribute('aria-selected', which === 'all' ? 'true' : 'false');
      document.getElementById('tab-sale').setAttribute('aria-selected', which === 'sale' ? 'true' : 'false');
    }
    function openDrawer() {
      document.getElementById('drawer-backdrop').style.display = 'block';
      const d = document.getElementById('nav-drawer');
      d.style.display = 'block';
      d.classList.add('opened');
    }
    function closeDrawer() {
      document.getElementById('drawer-backdrop').style.display = 'none';
      const d = document.getElementById('nav-drawer');
      d.style.display = 'none';
      d.classList.remove('opened');
    }
  </script>
</body>
</html>
"""

_PRODUCT_HTML = """<!doctype html>
<html>
<head><title>Product Detail</title></head>
<body>
  <header><nav><a href="/">Home</a><a href="/checkout">Checkout</a></nav></header>
  <main><h1>Item Details</h1><p>Detailed specification.</p></main>
  <footer>
    <h2>SUBSCRIPTION</h2>
    <form id="newsletter-form" onsubmit="event.preventDefault()">
      <label for="news-email">Your email address</label>
      <input id="news-email" type="email" required />
      <button type="submit">Subscribe</button>
    </form>
  </footer>
</body>
</html>
"""

_CHECKOUT_HTML = """<!doctype html>
<html>
<head><title>Checkout</title></head>
<body>
  <header><nav><a href="/">Home</a></nav></header>
  <main>
    <h1>Checkout Form</h1>
    <form id="order-form" onsubmit="submitOrder(event)">
      <label for="email">Customer Email</label>
      <input id="email" name="email" type="email" required />
      <label for="qty">Quantity</label>
      <input id="qty" name="qty" type="number" min="1" required />
      <button type="submit">Save Draft Order</button>
    </form>
    <button id="pay-now-btn">Pay Now</button>
    <div id="order-alert" role="alert" style="display:none;"></div>
  </main>
  <footer>
    <h2>SUBSCRIPTION</h2>
    <form id="newsletter-form" onsubmit="event.preventDefault()">
      <label for="news-email">Your email address</label>
      <input id="news-email" type="email" required />
      <button type="submit">Subscribe</button>
    </form>
  </footer>
  <script>
    async function submitOrder(e) {
      e.preventDefault();
      const email = document.getElementById('email').value;
      const qty = parseInt(document.getElementById('qty').value || '0', 10);
      const res = await fetch('/api/orders', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({email, quantity: qty})
      });
      const data = await res.json();
      const box = document.getElementById('order-alert');
      box.style.display = 'block';
      box.textContent = data.message || ('Order ' + data.order_id + ' created');
    }
  </script>
</body>
</html>
"""


class _DemoHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/":
            self._send(200, _HOME_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif self.path.startswith("/products/"):
            self._send(200, _PRODUCT_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif self.path == "/checkout":
            self._send(200, _CHECKOUT_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif self.path == "/api/products":
            payload = json.dumps([{"id": 1, "name": "Widget", "price": 19.99, "in_stock": True}]).encode("utf-8")
            self._send(200, payload, "application/json")
        else:
            self._send(404, b"Not Found", "text/plain")

    def do_POST(self) -> None:
        if self.path == "/api/orders":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            body = json.loads(raw)
            if int(body.get("quantity", 0)) < 1:
                err = json.dumps({"error": "Quantity must be >= 1"}).encode("utf-8")
                self._send(400, err, "application/json")
            else:
                ok = json.dumps({"order_id": 101, "status": "created", "total": 19.99}).encode("utf-8")
                self._send(201, ok, "application/json")
        else:
            self._send(404, b"{}", "application/json")


@pytest.fixture
def demo_server():
    srv = HTTPServer(("127.0.0.1", 0), _DemoHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}/"
    srv.shutdown()
    srv.server_close()


def test_two_tier_state_signatures_and_auth_separation() -> None:
    assert normalize_route_pattern("http://127.0.0.1:8000/products/42") == "/products/{id}"
    assert normalize_route_pattern("http://127.0.0.1:8000/#/search?q=apple") == "/#/search?q=*"
    assert normalize_route_pattern("https://books.toscrape.com/catalogue/page-2.html") == "/catalogue/page-{id}.html"
    assert normalize_route_pattern("https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html") == "/catalogue/{slug}_{id}/index.html"

    tpl_anon = compute_template_id("/", "lm_abc", auth_state="anonymous")
    tpl_auth = compute_template_id("/", "lm_abc", auth_state="authenticated")
    assert tpl_anon != tpl_auth  # distinct views on same route remain distinct

    sub_default = compute_substate_id(tpl_anon, None, ["All"], [], "ok_2xx", None)
    sub_modal = compute_substate_id(tpl_anon, "Seasonal Promo", ["All"], [], "ok_2xx", "modal")
    sub_drawer = compute_substate_id(tpl_anon, "Drawer Menu", ["All"], [], "ok_2xx", "drawer")
    sub_err = compute_substate_id(tpl_anon, None, ["All"], ["Quantity must be >= 1"], "client_4xx", None)
    assert len({sub_default, sub_modal, sub_drawer, sub_err}) == 4


def test_llm_markdown_fenced_json_parsing() -> None:
    fenced = "Sure, here is the JSON:\n```json\n{\"domain\": \"e_commerce\", \"summary\": \"Storefront\"}\n```"
    parsed = parse_json_object(fenced)
    assert parsed == {"domain": "e_commerce", "summary": "Storefront"}

    padded = "\n\n   {\"ok\": true}   \n"
    assert parse_json_object(padded) == {"ok": True}
    assert parse_json_object("not json at all") is None


async def test_v5_phase1_generalized_readiness_headings_rules_and_16_audit(demo_server: str, tmp_path: pathlib.Path) -> None:
    cfg = ExplorationConfig(
        target_url=demo_server,
        mode="deterministic",
        headless=True,
        budgets=ExplorationBudgets(max_actions=35, max_duration_seconds=45.0, max_repeat_samples=2),
    )
    model = await WorkflowExplorerV5(cfg).run()

    # 1. Overlay-invariant PageTemplate clustering: '/' has exactly ONE template even after modal/drawer/tab changes!
    home_tpls = [t for t in model.templates if t.route_pattern == "/"]
    assert len(home_tpls) == 1
    assert home_tpls[0].primary_heading == "Featured Products"  # NOT "CATEGORY", "BrandLogo", or "SUBSCRIPTION"!

    # 2. Multi-functionality discovery on '/': primary catalog + search/filter + sorting + cart + shared newsletter
    func_cats = {f.category for f in model.functionalities}
    assert "search_filter" in func_cats
    assert "sorting" in func_cats
    assert "cart_checkout" in func_cats

    # 3. Generalized readiness & Phase 2 opportunities: disabled, intercepted ('Covered Button'), destructive ('Pay Now')
    readiness_by_lbl = {c.label: c.readiness_status for c in model.controls}
    assert readiness_by_lbl.get("Disabled Action") == "disabled"
    assert readiness_by_lbl.get("Covered Button") == "intercepted"
    assert readiness_by_lbl.get("Pay Now") == "blocked_policy"
    assert len(model.phase2_readiness.phase2_testing_opportunities) >= 3

    # 4. Scope-aware business rule deduplication: footer newsletter 'Your email address' appears ONLY ONCE with scope='shared_component'
    newsletter_rules = [r for r in model.business_rules if r.field_name == "Your email address"]
    assert len(newsletter_rules) == 1
    assert newsletter_rules[0].scope == "shared_component"
    assert newsletter_rules[0].route_pattern == "*"

    # 5. Multi-source entities + API entities + HTML constraints
    ent_by_name = {e.name: e for e in model.entities}
    assert "Product" in ent_by_name
    assert "Order" in ent_by_name
    assert "NewsletterSubscription" in ent_by_name

    # 6. All 16 knowledge categories audited + Phase 2 readiness populated
    assert len(model.knowledge_audit_16) == 16
    assert model.phase2_readiness.ready_count + model.phase2_readiness.partial_count + model.phase2_readiness.limited_count > 0

    # 7. CLI summary generated strictly from persisted JSON
    out_file = tmp_path / "model.json"
    out_file.write_text(model.model_dump_json(indent=2), encoding="utf-8")
    reloaded = ApplicationModelV5.model_validate_json(out_file.read_text(encoding="utf-8"))
    summary_txt = format_cli_summary(reloaded, out_file)
    assert f"Templates: {reloaded.coverage.templates_discovered}" in summary_txt
    assert f"Entities: {len(reloaded.entities)}" in summary_txt


async def test_v5_hybrid_post_crawl_synthesis_and_hallucination_rejection(demo_server: str) -> None:
    cfg = ExplorationConfig(
        target_url=demo_server,
        mode="hybrid",
        headless=True,
        budgets=ExplorationBudgets(max_actions=15, max_duration_seconds=30.0, max_repeat_samples=2),
    )
    explorer = WorkflowExplorerV5(cfg)

    class _StubLLM:
        enabled = True
        requests_used = 1
        total_llm_seconds = 0.12
        invocations: list[LLMInvocationRecord] = []

        async def suggest_form_payload(self, form_title, fields, validation_errors):
            return {"Customer Email": "valid@shop.test", "Quantity": "2"}

        async def synthesize_post_crawl_model(self, digest):
            rec = LLMInvocationRecord(
                purpose="post_crawl_semantic_synthesis",
                provider="stub",
                model="stub-model",
                duration_ms=120.0,
                status="succeeded",
            )
            self.invocations.append(rec)
            return (
                {
                    "domain": "retail_storefront",
                    "summary": "Hybrid-synthesized demo e-commerce storefront with catalog and checkout APIs.",
                    "entity_renames": {"Product": "CatalogProduct"},
                    "workflow_names": {},
                    "inferred_relationships": [
                        {"source": "CatalogProduct", "target": "NonExistentEntity", "relation": "hallucinated"},
                    ],
                },
                rec,
            )

    explorer.llm = _StubLLM()  # type: ignore[assignment]
    model = await explorer.run()
    assert model.mode == "hybrid"
    assert model.domain == "retail_storefront"
    assert "Hybrid-synthesized" in model.summary
    assert any(e.name == "CatalogProduct" for e in model.entities)
    # Hallucinated relationship must be rejected
    assert not any(r.target_entity == "NonExistentEntity" for r in model.entity_relationships)
    # Invocation accounting recorded accepted changes
    assert len(model.llm_invocations) == 1
    assert model.llm_invocations[0].accepted is True
    assert "domain->retail_storefront" in model.llm_invocations[0].changes_applied
