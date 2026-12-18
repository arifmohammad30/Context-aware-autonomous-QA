from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

from playwright.async_api import Page

from .browser import origin_of
from .models import ActionType, ControlNode, CoverageBoundary, FormContainer, LocatorSpec, MutationRisk
from .state import normalize_route_pattern

_DESTRUCTIVE_RE = re.compile(
    r"\b(delete account|remove account|wipe|drop database|logout|sign out|log out|deactivate|place order|confirm order|pay now|complete purchase|finish order|submit payment)\b",
    re.I,
)
_MUTATING_LABEL_RE = re.compile(
    r"\b(submit|create|register|save|update|add to cart|add to basket|checkout|proceed to checkout|continue|post|send|delete|remove|apply)\b",
    re.I,
)
_PRICE_ONLY_RE = re.compile(r"^[\$\€\£\₹]?\s*(rs\.?\s*)?\d+([.,]\d+)?\s*$", re.I)

_PERCEPTION_JS = r"""
() => {
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;

  const isVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };

  const isInViewport = (el) => {
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw;
  };

  const zOf = (el) => {
    let cur = el;
    let maxZ = 0;
    while (cur && cur.nodeType === 1) {
      const z = parseInt(window.getComputedStyle(cur).zIndex || '0', 10);
      if (!Number.isNaN(z) && z > maxZ) maxZ = z;
      cur = cur.parentElement;
    }
    return maxZ;
  };

  const isCookieBanner = (el) => {
    const sig = ((el.getAttribute('aria-label') || '') + ' ' + (el.className || '') + ' ' + (el.id || '')).toString().toLowerCase();
    return sig.includes('cookie') || sig.includes('consent') || sig.includes('gdpr') || sig.includes('cc-window');
  };

  // 1. Generalized Backdrop & Blocking Overlay Detection (DOM semantics + geometry + pointer-events)
  let activeBackdrop = null;
  const allEls = Array.from(document.querySelectorAll('div, section, aside, nav, dialog, [role="dialog"], [role="alertdialog"], [aria-modal="true"], [role="menu"], [aria-busy="true"], [role="progressbar"]'));
  for (const el of allEls) {
    if (!isVisible(el) || isCookieBanner(el)) continue;
    const cs = window.getComputedStyle(el);
    if (cs.pointerEvents === 'none') continue;
    const r = el.getBoundingClientRect();
    const coversViewport = r.width >= vw * 0.65 && r.height >= vh * 0.65;
    const cls = (el.className || '').toString().toLowerCase();
    const isBackdropLike = coversViewport && (cs.position === 'fixed' || cs.position === 'absolute') && (
      cls.includes('backdrop') || cls.includes('overlay') || cls.includes('scrim') || cls.includes('mask') ||
      (el.children.length === 0 && parseFloat(cs.opacity || '1') > 0.05 && cs.backgroundColor !== 'rgba(0, 0, 0, 0)')
    );
    if (isBackdropLike) {
      if (!activeBackdrop || zOf(el) >= zOf(activeBackdrop)) activeBackdrop = el;
    }
  }

  let blockingOverlay = null;
  let activeOverlayKind = null;
  let activeOverlayTitle = null;

  // 1a. Modal dialogs
  const modalCandidates = Array.from(document.querySelectorAll(
    'dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"], .modal.show, .modal[style*="display: block"], mat-dialog-container, .mat-mdc-dialog-container'
  )).filter(el => isVisible(el) && !isCookieBanner(el));

  if (modalCandidates.length > 0) {
    modalCandidates.sort((a, b) => zOf(b) - zOf(a) || (a.contains(b) ? 1 : -1));
    blockingOverlay = modalCandidates[0];
    activeOverlayKind = 'modal';
  }

  // 1b. Blocking side navigation drawers (generalized: fixed/absolute drawer container paired with backdrop or opened state)
  if (!blockingOverlay) {
    const drawerCandidates = Array.from(document.querySelectorAll(
      'mat-sidenav, mat-drawer, aside, nav, [role="navigation"], [class*="drawer"], [class*="sidenav"], [class*="sidebar-menu"], [class*="bm-menu"]'
    )).filter(el => {
      if (!isVisible(el) || isCookieBanner(el)) return false;
      const cs = window.getComputedStyle(el);
      const r = el.getBoundingClientRect();
      const cls = (el.className || '').toString().toLowerCase();
      const isOffCanvas = (cs.position === 'fixed' || cs.position === 'absolute') && r.height >= vh * 0.6 && r.width >= 160 && r.width <= vw * 0.85;
      const explicitlyOpened = cls.includes('opened') || cls.includes('open') || cls.includes('show') || el.getAttribute('aria-modal') === 'true';
      return isOffCanvas && (Boolean(activeBackdrop) || explicitlyOpened);
    });
    if (drawerCandidates.length > 0) {
      drawerCandidates.sort((a, b) => zOf(b) - zOf(a));
      blockingOverlay = drawerCandidates[0];
      activeOverlayKind = 'drawer';
    }
  }

  // 1c. Loading overlay blocking viewport
  if (!blockingOverlay) {
    const loaders = Array.from(document.querySelectorAll('[aria-busy="true"], [role="progressbar"], [class*="spinner"], [class*="loading"]')).filter(el => {
      if (!isVisible(el)) return false;
      const r = el.getBoundingClientRect();
      return r.width >= vw * 0.5 && r.height >= vh * 0.5;
    });
    if (loaders.length > 0) {
      activeOverlayKind = 'loading';
    }
  }

  if (blockingOverlay) {
    activeOverlayTitle = (
      blockingOverlay.querySelector('h1,h2,h3,h4,.modal-title,[role="heading"]')?.innerText ||
      blockingOverlay.getAttribute('aria-label') ||
      (activeOverlayKind === 'drawer' ? 'Navigation Drawer' : 'Modal Dialog')
    ).trim().replace(/\s+/g, ' ').slice(0, 80);
  }

  const isInsideTransientOverlay = (el) => {
    if (!el) return false;
    if (blockingOverlay && blockingOverlay.contains(el)) return true;
    return Boolean(el.closest('dialog, [role="dialog"], [role="alertdialog"], [aria-modal="true"], [role="menu"], .cdk-overlay-container, .modal, mat-sidenav, mat-drawer, .cc-window'));
  };

  // 2. Stable Macro Landmark Signature (invariant to temporary modals, drawers, menus, and dynamic item counts)
  const stableLandmarks = [];
  const hasVisibleOutsideOverlay = (sel) => Array.from(document.querySelectorAll(sel)).some(el => isVisible(el) && !isInsideTransientOverlay(el));
  if (hasVisibleOutsideOverlay('header, [role="banner"]')) stableLandmarks.push('header');
  if (hasVisibleOutsideOverlay('nav, [role="navigation"]')) stableLandmarks.push('nav');
  if (hasVisibleOutsideOverlay('main, [role="main"]')) stableLandmarks.push('main');
  if (hasVisibleOutsideOverlay('aside, [role="complementary"], .left-sidebar, .sidebar')) stableLandmarks.push('sidebar');
  if (hasVisibleOutsideOverlay('footer, [role="contentinfo"]')) stableLandmarks.push('footer');
  const mainRoot = document.querySelector('main, [role="main"], #main, .main-content, #inventory_container, #cart_contents_container') || document.body || document.documentElement;
  const mainHasForm = mainRoot ? Array.from(mainRoot.querySelectorAll('form')).some(f => isVisible(f) && !isInsideTransientOverlay(f) && !f.closest('footer, header, nav')) : false;
  const mainHasTable = mainRoot ? Array.from(mainRoot.querySelectorAll('table')).some(t => isVisible(t) && !isInsideTransientOverlay(t)) : false;
  if (mainHasForm) stableLandmarks.push('main_form');
  if (mainHasTable) stableLandmarks.push('main_table');

  // Detect auth state from visible non-overlay signals
  const hasPasswordForm = Array.from(document.querySelectorAll('input[type="password"]')).some(el => isVisible(el) && !isInsideTransientOverlay(el));
  const hasLogoutControl = Array.from(document.querySelectorAll('a, button, [role="menuitem"]')).some(el => {
    const txt = ((el.innerText || el.getAttribute('aria-label') || '').trim()).toLowerCase();
    return /\b(logout|log out|sign out)\b/.test(txt);
  });
  const authState = hasPasswordForm ? 'anonymous' : (hasLogoutControl ? 'authenticated' : 'unknown');

  // 3. Region-Aware Semantic Headings (distinguish main content vs navbar brand, sidebar, footer, dialog)
  const headingRegionOf = (el) => {
    if (el.closest('dialog, [role="dialog"], [role="alertdialog"], mat-dialog-container, .modal')) return 'dialog';
    if (el.closest('footer, [role="contentinfo"], .footer, .footer-widget')) return 'footer';
    if (el.closest('aside, [role="complementary"], .left-sidebar, .sidebar, [class*="sidebar"]')) return 'sidebar';
    if (el.closest('.header_secondary_container, .page-header, .sub-header, [class*="subheader"]')) return 'secondary_header';
    if (el.closest('header, [role="banner"], nav, [role="navigation"], .navbar, .app_logo')) return 'header_brand';
    if (el.closest('main, [role="main"], article, section')) return 'main';
    return 'main';
  };

  const rawHeadings = [];
  const seenH = new Set();
  const hNodes = document.querySelectorAll('h1, h2, h3, [role="heading"], .title, .page-title, .section-title, [class*="page_title"], [class*="header_secondary"] span');
  for (const h of Array.from(hNodes)) {
    if (!isVisible(h)) continue;
    const txt = (h.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    if (!txt || txt.length < 2 || seenH.has(txt.toLowerCase())) continue;
    // Skip price-only headings (e.g. "Rs. 500", "$29.99")
    if (/^[\$\€\£\₹]?\s*(rs\.?\s*)?\d+([.,]\d+)?\s*$/i.test(txt)) continue;
    const reg = headingRegionOf(h);
    seenH.add(txt.toLowerCase());
    rawHeadings.push({ text: txt, tag: h.tagName.toLowerCase(), region: reg });
    if (rawHeadings.length >= 16) break;
  }

  // Tabs, open menus, and alerts
  const selectedTabs = Array.from(document.querySelectorAll('[role="tab"][aria-selected="true"], .nav-link.active, .tab.active'))
    .filter(isVisible)
    .map(t => (t.innerText || t.getAttribute('aria-label') || '').trim().slice(0, 50))
    .filter(Boolean)
    .slice(0, 6);

  const openMenus = Array.from(document.querySelectorAll('[role="menu"], .mat-mdc-menu-panel, .dropdown-menu.show'))
    .filter(isVisible)
    .map(m => 'menu:' + ((m.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40) || 'open'))
    .slice(0, 3);
  for (const om of openMenus) selectedTabs.push(om);
  if (!blockingOverlay && activeBackdrop) {
    const menuEl = Array.from(document.querySelectorAll('[role="menu"], .mat-mdc-menu-panel, .cdk-overlay-pane')).find(el => isVisible(el) && !isCookieBanner(el));
    if (menuEl) {
      blockingOverlay = menuEl;
      activeOverlayKind = 'menu';
      activeOverlayTitle = 'Overlay Menu';
    }
  }
  if (!activeOverlayKind && openMenus.length > 0) activeOverlayKind = 'menu';

  const alerts = Array.from(document.querySelectorAll('[role="alert"], .alert, .error-message, .invalid-feedback, [aria-invalid="true"], [data-test="error"]'))
    .filter(isVisible)
    .map(a => (a.innerText || a.validationMessage || '').trim().replace(/\s+/g, ' ').slice(0, 140))
    .filter(Boolean)
    .slice(0, 8);

  // 4. Multi-source structure extraction: Repeated Cards & Tables
  const cardSchemas = [];
  const seenCardParents = new Set();
  for (const card of Array.from(document.querySelectorAll('mat-grid-tile, mat-card, .mat-mdc-card, .inventory_item, .product-image-wrapper, .productinfo, article, [class*="product-card"], [class*="item-card"]'))) {
    if (!isVisible(card) || isInsideTransientOverlay(card) || !card.parentElement) continue;
    let groupItem = card;
    let parent = card.parentElement;
    if (parent.tagName === 'LI' && parent.parentElement) {
      groupItem = parent;
      parent = parent.parentElement;
    }
    if (seenCardParents.has(parent)) continue;
    const sibs = Array.from(parent.children).filter(c => c.tagName === groupItem.tagName && c.className === groupItem.className && isVisible(c));
    if (sibs.length < 2) continue;
    seenCardParents.add(parent);
    const sample = sibs[0];
    const attrs = {};
    const titleEl = sample.querySelector('h1,h2,h3,h4,h5,.inventory_item_name,.item-name,[class*="name"],[class*="title"],a');
    if (titleEl && (titleEl.innerText || '').trim()) attrs.name = 'string';
    const txt = (sample.innerText || '').trim();
    if (/(\$|€|£|₹|rs\.?)\s*\d+/i.test(txt)) attrs.price = 'currency';
    if (sample.querySelector('img')) attrs.image = 'url';
    if (sample.querySelector('p, .inventory_item_desc, [class*="desc"]')) attrs.description = 'string';
    const btnLabels = Array.from(sample.querySelectorAll('button, a')).map(b => (b.innerText || b.getAttribute('aria-label') || '').trim()).filter(Boolean).slice(0, 4);
    if (Object.keys(attrs).length >= 2) {
      cardSchemas.push({
        container_class: (card.className || card.tagName).toString().slice(0, 60),
        item_count: sibs.length,
        attributes: attrs,
        sample_title: (titleEl?.innerText || '').trim().slice(0, 60),
        action_labels: btnLabels,
      });
    }
    if (cardSchemas.length >= 4) break;
  }

  const tableSchemas = [];
  for (const tbl of Array.from(document.querySelectorAll('table')).slice(0, 4)) {
    if (!isVisible(tbl) || isInsideTransientOverlay(tbl)) continue;
    const cols = Array.from(tbl.querySelectorAll('thead th, tr:first-child th')).map(th => (th.innerText || '').trim().slice(0, 40)).filter(Boolean);
    const rowCount = tbl.querySelectorAll('tbody tr, tr').length;
    if (cols.length >= 2) {
      tableSchemas.push({ columns: cols.slice(0, 12), row_count: rowCount });
    }
  }

  // 5. Collect interactive controls (including open Shadow DOM) + Generalized Hit-Testing Readiness
  const interactive = [];
  const seen = new Set();
  const walk = (root, inShadow) => {
    const q = root.querySelectorAll('a[href], button, input:not([type="hidden"]), select, textarea, [role="button"], [role="link"], [role="tab"], [role="checkbox"], [role="menuitem"], [role="combobox"]');
    for (const el of q) {
      if (seen.has(el)) continue;
      seen.add(el);
      interactive.push({ el, inShadow });
    }
    const all = root.querySelectorAll('*');
    for (const host of all) {
      if (host.shadowRoot) walk(host.shadowRoot, true);
    }
  };
  walk(document, false);

  const cssPath = (el) => {
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur.nodeType === 1 && depth < 6) {
      let part = cur.tagName.toLowerCase();
      if (cur.id && !/\d{5,}/.test(cur.id)) {
        parts.unshift(`#${CSS.escape(cur.id)}`);
        break;
      }
      const sibs = cur.parentElement ? Array.from(cur.parentElement.children).filter(c => c.tagName === cur.tagName) : [];
      if (sibs.length > 1) part += `:nth-of-type(${sibs.indexOf(cur) + 1})`;
      parts.unshift(part);
      cur = cur.parentElement;
      depth++;
    }
    return parts.join(' > ');
  };

  const regionOf = (el) => {
    if (blockingOverlay && blockingOverlay.contains(el)) return activeOverlayKind === 'drawer' ? 'drawer' : 'dialog';
    if (el.closest('dialog, [role="dialog"], [role="alertdialog"], mat-dialog-container, .mat-mdc-dialog-container, .modal')) return 'dialog';
    if (el.closest('[role="menu"], .mat-mdc-menu-panel, .dropdown-menu.show')) return 'menu';
    if (el.closest('aside, [role="complementary"], .left-sidebar, .sidebar')) return 'sidebar';
    if (el.closest('header, [role="banner"]')) return 'header';
    if (el.closest('nav, [role="navigation"]')) return 'nav';
    if (el.closest('footer, [role="contentinfo"]')) return 'footer';
    if (el.closest('form')) return 'form';
    return 'main';
  };

  const labelOf = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria && aria.trim()) return aria.trim().slice(0, 90);
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText) return lbl.innerText.trim().slice(0, 90);
    }
    const wrapLbl = el.closest('label');
    if (wrapLbl && wrapLbl.innerText) return wrapLbl.innerText.trim().slice(0, 90);
    const ph = el.getAttribute('placeholder');
    if (ph && ph.trim()) return ph.trim().slice(0, 90);
    const txt = (el.innerText || el.value || el.getAttribute('title') || el.getAttribute('name') || '').trim().replace(/\s+/g, ' ');
    return txt.slice(0, 90);
  };

  const repeatKeyOf = (el) => {
    const card = el.closest('mat-grid-tile, mat-card, .mat-mdc-card, .inventory_item, article, li, tr, [class*="card"], [class*="product"], [class*="item"]');
    if (!card || !card.parentElement) return null;
    const sameTagSibs = Array.from(card.parentElement.children).filter(c => c.tagName === card.tagName && c.className === card.className);
    if (sameTagSibs.length < 3) return null;
    const idx = sameTagSibs.indexOf(card);
    const parentSig = `${card.parentElement.tagName.toLowerCase()}.${String(card.parentElement.className || '').split(/\s+/).slice(0, 2).join('.')}`;
    return { key: `${parentSig}>${card.tagName.toLowerCase()}`, idx };
  };

  const formIndexMap = new Map();
  let formCounter = 0;
  const formsOut = [];
  const controlsOut = [];
  let hitTestCount = 0;
  const maxHitTests = activeBackdrop ? 120 : 50;

  for (const { el, inShadow } of interactive.slice(0, 220)) {
    const vis = isVisible(el);
    const disabled = Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true');
    // Skip invisible elements unless they are explicitly disabled/hidden interactive buttons inside main content (preserve up to 6 as Phase 2 opportunities)
    if (!vis) continue;

    const tag = el.tagName.toLowerCase();
    const inputType = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : null;
    const role = el.getAttribute('role') || (tag === 'a' ? 'link' : tag === 'button' || inputType === 'submit' ? 'button' : tag === 'select' ? 'combobox' : inputType === 'checkbox' ? 'checkbox' : 'textbox');
    const lbl = labelOf(el) || role;
    const region = regionOf(el);
    let formEl = el.closest('form');
    if (!formEl && !el.closest('header, nav, footer')) {
      const pw = document.querySelector('input[type="password"]');
      if (pw && !pw.closest('form')) {
        const host = pw.closest('main, section, [role="dialog"], mat-card, .card, div');
        if (host && host.contains(el)) formEl = host;
      }
    }
    let formKey = null;
    if (formEl) {
      if (!formIndexMap.has(formEl)) {
        formCounter++;
        const fk = `form_${formCounter}`;
        formIndexMap.set(formEl, fk);
        const fTitle = (formEl.querySelector('h1,h2,h3,h4,legend')?.innerText || formEl.getAttribute('aria-label') || formEl.id || `Form ${formCounter}`).trim().slice(0, 70);
        formsOut.push({
          form_key: fk,
          title: fTitle,
          region: regionOf(formEl),
          in_modal: Boolean(blockingOverlay && blockingOverlay.contains(formEl)),
        });
      }
      formKey = formIndexMap.get(formEl);
    }

    // Generalized pre-action readiness check: disabled -> overlay obstruction -> offscreen -> hit-test interception
    let readiness = 'actionable';
    let interceptionDetail = null;
    const obstructedByOverlay = Boolean(blockingOverlay && !blockingOverlay.contains(el));
    if (disabled) {
      readiness = 'disabled';
    } else if (activeOverlayKind === 'loading') {
      readiness = 'loading_blocked';
    } else if (obstructedByOverlay) {
      readiness = 'obstructed';
      interceptionDetail = `behind_${activeOverlayKind || 'overlay'}`;
    } else if (!isInViewport(el)) {
      // Offscreen vertically can still be scrolled into view by Playwright; mark only if horizontally clipped or 0-size
      const r = el.getBoundingClientRect();
      if (r.right <= 0 || r.left >= vw) {
        readiness = 'offscreen';
        interceptionDetail = 'outside_horizontal_viewport';
      }
    } else if (!inShadow && hitTestCount < maxHitTests) {
      hitTestCount++;
      const r = el.getBoundingClientRect();
      const cx = Math.min(Math.max(r.left + r.width / 2, 1), vw - 1);
      const cy = Math.min(Math.max(r.top + r.height / 2, 1), vh - 1);
      const topEl = document.elementFromPoint(cx, cy);
      if (topEl && topEl !== el && !el.contains(topEl) && !topEl.contains(el)) {
        const isLabelFor = topEl.tagName === 'LABEL' && el.id && topEl.getAttribute('for') === el.id;
        const fieldWrap = el.closest('mat-form-field, .mat-mdc-form-field, .MuiFormControl-root, .MuiInputBase-root, .form-floating, .input-group');
        const sameFieldChrome = Boolean(fieldWrap && fieldWrap.contains(topEl));
        if (!isLabelFor && !sameFieldChrome) {
          readiness = 'intercepted';
          interceptionDetail = `${topEl.tagName.toLowerCase()}.${(topEl.className || '').toString().split(/\s+/).slice(0, 2).join('.')}`.slice(0, 70);
        }
      }
    }

    const rep = repeatKeyOf(el);
    const constraints = {};
    if (el.hasAttribute('required')) constraints.required = true;
    for (const attr of ['min', 'max', 'minlength', 'maxlength', 'pattern', 'accept']) {
      if (el.hasAttribute(attr)) constraints[attr] = el.getAttribute(attr);
    }
    if (tag === 'select') {
      constraints.options = Array.from(el.options || []).map(o => (o.text || o.value || '').trim()).filter(Boolean).slice(0, 12);
    }

    controlsOut.push({
      tag,
      role,
      label: lbl,
      input_type: inputType,
      region,
      form_key: formKey,
      repeat_group_key: rep ? rep.key : null,
      repeat_index: rep ? rep.idx : 0,
      required: Boolean(el.hasAttribute('required')),
      constraints,
      href: el.getAttribute('href') || null,
      testid: el.getAttribute('data-testid') || el.getAttribute('data-test') || el.getAttribute('data-qa') || null,
      el_id: el.id || null,
      css: cssPath(el),
      in_shadow: inShadow,
      obstructed: obstructedByOverlay || readiness === 'intercepted',
      readiness,
      interception_detail: interceptionDetail,
      disabled,
    });
  }

  return {
    title: document.title || '',
    landmarks: stableLandmarks,
    auth_state: authState,
    heading_regions: rawHeadings,
    selected_tabs: selectedTabs,
    alerts,
    has_blocking_modal: Boolean(blockingOverlay),
    active_modal_title: activeOverlayTitle,
    active_overlay_kind: activeOverlayKind,
    card_schemas: cardSchemas,
    table_schemas: tableSchemas,
    forms: formsOut,
    controls: controlsOut,
  };
}
"""


@dataclass
class PerceptionResult:
    url: str
    route_pattern: str
    title: str
    primary_heading: str
    landmark_signature: str
    auth_state: str
    headings: list[str]
    heading_regions: list[dict[str, str]]
    selected_tabs: list[str]
    alerts: list[str]
    has_blocking_modal: bool
    active_modal_title: str | None
    active_overlay_kind: str | None
    card_schemas: list[dict[str, Any]] = field(default_factory=list)
    table_schemas: list[dict[str, Any]] = field(default_factory=list)
    controls: list[ControlNode] = field(default_factory=list)
    forms: list[FormContainer] = field(default_factory=list)
    discovered_internal_urls: list[str] = field(default_factory=list)
    repeat_groups_capped: dict[str, int] = field(default_factory=dict)
    boundaries: list[CoverageBoundary] = field(default_factory=list)


def _select_primary_heading(heading_regions: list[dict[str, str]], title: str, route_pattern: str) -> str:
    """Generalized semantic heading selection: prioritize main/secondary_header over sidebar, footer, and navbar brand."""
    priority_order = ("main", "secondary_header", "dialog", "header_brand", "sidebar", "footer")
    for reg in priority_order:
        for h in heading_regions:
            txt = (h.get("text") or "").strip()
            if h.get("region") == reg and txt and not _PRICE_ONLY_RE.match(txt):
                # Avoid using generic brand-only header when route gives clear semantic name
                if reg in ("header_brand", "sidebar", "footer") and route_pattern not in ("/", "/#/"):
                    break
                return txt[:70]
    # Fallback: semantic route segment if non-root, else document.title
    if route_pattern not in ("/", "/#/"):
        seg = route_pattern.split("?")[0].replace("/#/", "/").strip("/").split("/")[-1]
        seg = re.sub(r"\.(html|php|aspx)$", "", seg, flags=re.I)
        if seg and seg != "{id}":
            return re.sub(r"[-_]+", " ", seg).title()[:70]
    return (title or route_pattern)[:70]


def _infer_action_type(tag: str, role: str, input_type: str | None) -> ActionType:
    if tag == "select" or role == "combobox":
        return ActionType.SELECT
    if input_type == "file":
        return ActionType.UPLOAD
    if input_type in ("checkbox", "radio") or role == "checkbox":
        return ActionType.CHECK
    if tag in ("input", "textarea") and input_type not in ("submit", "button", "reset"):
        return ActionType.FILL
    if input_type == "submit":
        return ActionType.SUBMIT
    return ActionType.CLICK


def _classify_mutation_risk(label: str, action_type: ActionType, href: str | None) -> MutationRisk:
    if _DESTRUCTIVE_RE.search(label):
        return MutationRisk.DESTRUCTIVE
    if action_type in (ActionType.SUBMIT, ActionType.UPLOAD) or _MUTATING_LABEL_RE.search(label):
        return MutationRisk.STATE_MUTATING
    if href and not href.startswith("#"):
        return MutationRisk.READ_ONLY
    return MutationRisk.READ_ONLY


async def perceive_page(
    page: Page,
    allowed_origin: str,
    max_repeat_samples: int = 2,
) -> PerceptionResult:
    raw: dict[str, Any] = {}
    for attempt in range(4):
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            pass
        try:
            raw = await page.evaluate(_PERCEPTION_JS)
            break
        except Exception as exc:
            if attempt == 3:
                raise
            if "Execution context was destroyed" in str(exc) or "navigation" in str(exc).lower():
                await asyncio.sleep(0.45)
                continue
            raise

    url = page.url
    route_pattern = normalize_route_pattern(url)

    boundaries: list[CoverageBoundary] = []
    discovered_urls: set[str] = set()
    repeat_seen: dict[str, int] = {}
    repeat_capped: dict[str, int] = {}

    form_map: dict[str, FormContainer] = {}
    for fm in raw.get("forms", []):
        fid = f"{route_pattern}:{fm['form_key']}"
        form_map[fm["form_key"]] = FormContainer(
            form_id=fid,
            route_pattern=route_pattern,
            title=fm["title"],
            region=fm["region"],
            in_modal=fm["in_modal"],
        )

    # Pre-scan repeat groups: NEVER cap a navigation list whose links point to distinct route patterns (e.g., <ul><li><a href="/login">...)
    raw_controls = raw.get("controls", [])
    rep_route_sets: dict[str, set[str]] = {}
    for item in raw_controls:
        rk = item.get("repeat_group_key")
        href = item.get("href")
        if rk and href and not href.startswith(("javascript:", "mailto:", "tel:")):
            abs_h = urljoin(url, href)
            if origin_of(abs_h) == allowed_origin:
                rep_route_sets.setdefault(rk, set()).add(normalize_route_pattern(abs_h))
    distinct_nav_groups = {rk for rk, rset in rep_route_sets.items() if len(rset) > max_repeat_samples}

    controls: list[ControlNode] = []
    for item in raw_controls:
        rep_key = item.get("repeat_group_key")
        rep_idx = int(item.get("repeat_index") or 0)
        if rep_key and rep_key not in distinct_nav_groups:
            repeat_seen[rep_key] = max(repeat_seen.get(rep_key, 0), rep_idx + 1)
            if rep_idx >= max_repeat_samples:
                repeat_capped[rep_key] = repeat_seen[rep_key]
                continue

        tag = item["tag"]
        role = item["role"]
        label = item["label"]
        input_type = item.get("input_type")
        action_type = _infer_action_type(tag, role, input_type)
        href = item.get("href")
        abs_href = urljoin(url, href) if href and not href.startswith(("javascript:", "mailto:", "tel:")) else None
        authorized = True
        block_reason: str | None = None
        readiness = item.get("readiness") or "actionable"
        interception_detail = item.get("interception_detail")
        phase2_opp = False

        if readiness in ("disabled", "intercepted", "offscreen", "hidden", "loading_blocked"):
            phase2_opp = True
            if readiness == "intercepted":
                boundaries.append(
                    CoverageBoundary(
                        kind="overlay_interception",
                        route_pattern=route_pattern,
                        detail=f"Control '{label}' intercepted by {interception_detail}",
                    )
                )
            elif readiness in ("disabled", "offscreen"):
                boundaries.append(
                    CoverageBoundary(
                        kind="unactionable_control",
                        route_pattern=route_pattern,
                        detail=f"Control '{label}' is {readiness}",
                    )
                )

        if abs_href:
            h_origin = origin_of(abs_href)
            if h_origin and h_origin != allowed_origin:
                authorized = False
                readiness = "blocked_policy"
                block_reason = "external_origin"
                boundaries.append(
                    CoverageBoundary(kind="external_link", route_pattern=route_pattern, detail=f"Blocked external link: {abs_href[:120]}")
                )
            else:
                discovered_urls.add(abs_href)

        mut_risk = _classify_mutation_risk(label, action_type, href)
        if mut_risk == MutationRisk.DESTRUCTIVE:
            authorized = False
            readiness = "blocked_policy"
            block_reason = "destructive_guard"
            phase2_opp = True
            boundaries.append(
                CoverageBoundary(kind="destructive_guard", route_pattern=route_pattern, detail=f"Guarded destructive control '{label}'")
            )

        locs: list[LocatorSpec] = []
        if item.get("testid"):
            locs.append(LocatorSpec(strategy="testid", value=item["testid"], in_shadow_dom=item["in_shadow"]))
        if item.get("el_id") and not re.search(r"\d{5,}", item["el_id"]):
            locs.append(LocatorSpec(strategy="id", value=item["el_id"], in_shadow_dom=item["in_shadow"]))
        if role and label and not item["in_shadow"]:
            locs.append(LocatorSpec(strategy="aria", value=f"{role}:{label}", role=role, name=label))
        if href and tag == "a":
            locs.append(LocatorSpec(strategy="href", value=href, in_shadow_dom=item["in_shadow"]))
        if item.get("css"):
            locs.append(LocatorSpec(strategy="css", value=item["css"], in_shadow_dom=item["in_shadow"]))

        fk = item.get("form_key")
        form_id = form_map[fk].form_id if fk and fk in form_map else None
        canonical_key = f"{route_pattern}|{item['region']}|{action_type.value}|{role}|{label.lower()[:50]}"

        node = ControlNode(
            canonical_key=canonical_key,
            label=label,
            role=role,
            tag=tag,
            action_type=action_type,
            region=item["region"],
            form_id=form_id,
            repeat_group_key=rep_key,
            repeat_index=rep_idx,
            input_type=input_type,
            required=bool(item.get("required")),
            constraints=item.get("constraints") or {},
            href=abs_href,
            mutation_risk=mut_risk,
            obstructed_by_modal=bool(item.get("obstructed")),
            readiness_status=readiness,
            overlay_kind=raw.get("active_overlay_kind") if item.get("obstructed") else None,
            interception_detail=interception_detail,
            phase2_opportunity=phase2_opp,
            authorized=authorized,
            block_reason=block_reason,
            locators=locs,
        )
        controls.append(node)

        if fk and fk in form_map:
            if action_type in (ActionType.FILL, ActionType.SELECT, ActionType.CHECK, ActionType.UPLOAD):
                form_map[fk].input_control_ids.append(node.control_id)
            elif action_type in (ActionType.SUBMIT, ActionType.CLICK):
                form_map[fk].submit_control_ids.append(node.control_id)

    # Compute stable component signatures for forms (for shared-component rule deduplication)
    ctrls_by_id = {c.control_id: c for c in controls}
    for fm in form_map.values():
        field_sigs = sorted(ctrls_by_id[cid].label.lower()[:40] for cid in fm.input_control_ids if cid in ctrls_by_id)
        fm.component_signature = f"{fm.region}|{'+'.join(field_sigs)}"

    for rk, total_count in repeat_capped.items():
        boundaries.append(
            CoverageBoundary(
                kind="repeat_list_cap",
                route_pattern=route_pattern,
                detail=f"Capped repeating group '{rk}' ({total_count} items) to {max_repeat_samples} samples",
            )
        )

    for fr in page.frames[1:]:
        f_origin = origin_of(fr.url)
        if f_origin and f_origin != allowed_origin:
            boundaries.append(
                CoverageBoundary(kind="cross_origin_iframe", route_pattern=route_pattern, detail=f"Cross-origin iframe: {fr.url[:120]}")
            )

    heading_regions = raw.get("heading_regions") or []
    primary_heading = _select_primary_heading(heading_regions, raw.get("title") or "", route_pattern)
    ordered_headings = [primary_heading] + [
        h["text"] for h in heading_regions if h.get("text") and h["text"] != primary_heading and h.get("region") in ("main", "secondary_header", "dialog")
    ][:7]

    lm_sig = hashlib.sha1("|".join(sorted(set(raw.get("landmarks") or ["empty"]))).encode("utf-8")).hexdigest()[:12]
    return PerceptionResult(
        url=url,
        route_pattern=route_pattern,
        title=raw.get("title") or "",
        primary_heading=primary_heading,
        landmark_signature=lm_sig,
        auth_state=raw.get("auth_state") or "unknown",
        headings=ordered_headings,
        heading_regions=heading_regions,
        selected_tabs=raw.get("selected_tabs") or [],
        alerts=raw.get("alerts") or [],
        has_blocking_modal=bool(raw.get("has_blocking_modal")),
        active_modal_title=raw.get("active_modal_title"),
        active_overlay_kind=raw.get("active_overlay_kind"),
        card_schemas=raw.get("card_schemas") or [],
        table_schemas=raw.get("table_schemas") or [],
        controls=controls,
        forms=list(form_map.values()),
        discovered_internal_urls=sorted(discovered_urls),
        repeat_groups_capped=repeat_capped,
        boundaries=boundaries,
    )
