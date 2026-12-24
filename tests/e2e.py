#!/usr/bin/env python3
"""InvoOrbit end-to-end test (local static server + headless Chromium).

Drives the real UI and verifies:
  * static files, metadata, JSON-LD (WebApplication + FAQPage), sitemap, robots, licenses
  * default sample invoice, live totals (qty, discount %, fixed discount, tax rate, paid, stamp)
  * add / remove line items
  * 4 document types (invoice, quote, receipt, PO) + quote -> invoice & invoice -> receipt conversion
  * country presets: Korea (공급가액 · 부가세 · 합계금액, 사업자등록번호), Japan (請求書 · 登録番号 · 消費税),
    EU (VAT + reverse charge), Global
  * PDF downloads for Korean / Japanese / English + PO + Receipt, re-parsed with PyMuPDF / pypdf:
    A4 size, vector text, Korean/Japanese extraction, exact amounts, embedded font, no watermark
  * logo upload (PNG + JPEG), accent color applied in the PDF, bad file rejected
  * JSON backup download / restore / invalid file error
  * multi-page PDF (27 items) with page numbers
  * 5-language UI, ?lang= parameter, language switcher
  * mobile 390px layout: tabs, no horizontal overflow, download
  * network audit: every request GET to 127.0.0.1, no body, no upload, no cookie/storage
  * zero page errors, console errors and failed requests

Run from anywhere:
    FONTCONFIG_FILE=/workspace/work/ocr-tool/tests_dev/fonts.conf \
    LD_LIBRARY_PATH=/workspace/.tmp/sysroot/usr/lib/x86_64-linux-gnu \
    python3 tests/e2e.py
"""
import asyncio
import functools
import http.server
import json
import pathlib
import re
import sys
import threading
import urllib.request
import warnings
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

warnings.filterwarnings("ignore")
import fitz  # PyMuPDF
import pypdf
from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent          # site/
FIX = ROOT / "tests" / "fixtures"
SHOTS = ROOT.parent / "screenshots"
OUT = ROOT.parent / "test-output"
SHOTS.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

BASE_TZ = ZoneInfo("Asia/Seoul")
NOW = datetime.now(BASE_TZ)
TODAY_ISO = NOW.strftime("%Y-%m-%d")
EN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
TODAY_EN = f"{EN_MONTHS[NOW.month - 1]} {NOW.day}, {NOW.year}"
CANONICAL = "https://invoorbit.runlocaltools.com/"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
GA_ID = "G-NH58LG9YX4"
GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"
GUMROAD_PRODUCT_URL = "https://2chil.gumroad.com/l/invoorbit-pro"
GUMROAD_PRODUCT_PAGE = "https://2chil.gumroad.com/**"
PRO_ID = "lBt8ys5NVUgj_ndYn4yacg=="
GA_HOSTS = {"www.googletagmanager.com", "www.google-analytics.com", "region1.google-analytics.com", "analytics.google.com"}
results = []

BUCKET = {"requests": [], "page_errors": [], "console_errors": [], "failed": [], "sensitive": []}


async def stub_ga(context):
    """Serve the GA tag and collect endpoints locally so the audit is deterministic and offline."""
    async def handler(route):
        if "googletagmanager.com" in route.request.url:
            await route.fulfill(status=200, content_type="application/javascript", body="/* GA stub for offline tests: dataLayer is inspected directly */")
        else:
            await route.fulfill(status=204, content_type="text/plain", body="")
    await context.route("https://www.googletagmanager.com/**", handler)
    await context.route("https://*.google-analytics.com/**", handler)
    await context.route("https://*.analytics.google.com/**", handler)


async def stub_gumroad_page(context):
    async def handler(route):
        await route.fulfill(status=200, content_type="text/html", body="<html><body>InvoOrbit Pro — $9 (stub)</body></html>")
    await context.route(GUMROAD_PRODUCT_PAGE, handler)


def is_ga_host(host):
    host = (host or "").lower()
    return host in GA_HOSTS or host.endswith(".google-analytics.com") or host == "googletagmanager.com"


def audit_hosts(bucket):
    return sorted(set(urlparse(r["url"]).hostname or "" for r in bucket["requests"]))


async def choose_consent(page, value):
    await page.wait_for_selector("#cookie-banner.is-open", timeout=8000)
    await page.click(f'#cookie-banner [data-consent-choice="{value}"]')
    await page.wait_for_timeout(300)


def ga_events_expr():
    return "window.dataLayer.filter(a => a[0] === 'event').map(a => ({name: a[1], params: a[2] || {}}))"


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)
    return ok


def compact(t):
    return re.sub(r"\s+", "", t or "")


def attach_audit(page, bucket):
    def on_request(req):
        bucket["requests"].append({"method": req.method, "url": req.url, "body": req.post_data, "type": req.resource_type})
        low = req.url.lower()
        for token in ("acmecorp", "backuptest", "brandidentity", "노스윈드", "株式会社アクメ"):
            if token in low:
                bucket["sensitive"].append(req.url)
    def on_console(m):
        if m.type != "error":
            return
        loc = ""
        try:
            loc = (m.location or {}).get("url", "") or ""
        except Exception:
            loc = ""
        if "api.gumroad.com" in loc:
            return  # the deliberately invalid license probe gets a 404 JSON answer
        bucket["console_errors"].append(m.text)
    page.on("request", on_request)
    page.on("pageerror", lambda e: bucket["page_errors"].append(str(e)))
    page.on("console", on_console)
    page.on("requestfailed", lambda r: bucket["failed"].append(f"{r.method} {r.url}"))


def audit_requests(bucket, label):
    reqs = bucket["requests"]
    methods = sorted(set(r["method"] for r in reqs))
    hosts = sorted(set(urlparse(r["url"]).hostname or "" for r in reqs))
    bodies = [r["url"] for r in reqs if r["body"]]
    check(f"{label}: every request is GET except the license check",
          all(r["method"] == "GET" for r in reqs if (urlparse(r["url"]).hostname or "") != "api.gumroad.com") and len(reqs) > 10,
          f"methods={sorted(set(r['method'] for r in reqs))} n={len(reqs)}")
    check(f"{label}: no request carried a body except the Gumroad license check",
          all((urlparse(r["url"]).hostname or "") == "api.gumroad.com" for r in reqs if r["body"]), str(bodies[:3]))
    allowed = set(ALLOWED_HOSTS) | GA_HOSTS | {"api.gumroad.com", "2chil.gumroad.com", "googletagmanager.com"}
    check(f"{label}: only localhost, GA (stubbed) and Gumroad (stubbed) contacted", set(hosts) <= allowed, str(hosts))
    check(f"{label}: no document data in any request URL", not bucket["sensitive"], str(bucket["sensitive"][:3]))
    urls = " ".join(r["url"] for r in reqs)
    check(f"{label}: bundled libraries served locally (pdf-lib + fontkit)", "vendor/pdf-lib.min.js" in urls and "vendor/fontkit.umd.min.js" in urls)
    check(f"{label}: OFL fonts fetched from local site only", "NanumGothic-Regular.ttf" in urls and "MPLUS1p-Regular.ttf" in urls)
    ga_reqs = [r for r in reqs if is_ga_host(urlparse(r["url"]).hostname or "")]
    check(f"{label}: GA4 tag requested from googletagmanager (stubbed)",
          any(r["url"] == f"https://www.googletagmanager.com/gtag/js?id={GA_ID}" for r in ga_reqs), str(sorted(set(r['url'] for r in ga_reqs))[:4]))
    check(f"{label}: no advertising hosts requested",
          not any(h in ("googleads", "doubleclick.net") or h.endswith("doubleclick.net") for h in hosts), str(hosts))


def audit_errors(bucket, label):
    check(f"{label}: zero page errors", not bucket["page_errors"], str(bucket["page_errors"][:2]))
    check(f"{label}: zero console errors", not bucket["console_errors"], str(bucket["console_errors"][:2]))
    check(f"{label}: zero failed requests", not bucket["failed"], str(bucket["failed"][:2]))


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_server():
    handler = functools.partial(QuietHandler, directory=str(ROOT))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


def http_get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read()
    except Exception:
        return 0, b""


def static_checks(base):
    files = ["index.html", "faq.html", "about.html", "privacy.html", "404.html",
             "free-invoice-generator.html", "estimate-to-invoice.html",
             "korean-invoice-generator.html", "japanese-invoice-generator.html", "invoice-simple-alternative.html",
             "robots.txt", "sitemap.xml", "CNAME",
             "THIRD_PARTY_LICENSES.md", "README.md", ".nojekyll",
             "assets/app.js", "assets/i18n.js", "assets/style.css", "assets/consent.js",
             "assets/favicon.svg", "assets/og-image.png",
             "assets/vendor/pdf-lib.min.js", "assets/vendor/fontkit.umd.min.js",
             "assets/vendor/fonts/NanumGothic-Regular.ttf", "assets/vendor/fonts/MPLUS1p-Regular.ttf",
             "assets/vendor/fonts/NanumGothic-OFL.txt", "assets/vendor/fonts/MPLUS1p-OFL.txt"]
    texts = {}
    for f in files:
        code, body = http_get(base + f)
        check(f"static {f} → 200", code == 200 and (len(body) > 0 or f == ".nojekyll"), str(code))
        texts[f] = body
    idx = texts["index.html"].decode("utf-8")
    check("index has canonical base URL", f'<link rel="canonical" href="{CANONICAL}"' in idx)
    check("index has hreflang en + x-default", 'hreflang="en"' in idx and 'hreflang="x-default"' in idx)
    check("index has og/twitter metadata + image", all(k in idx for k in ["og:title", "og:image", "twitter:card", "assets/og-image.png"]))
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', idx, re.S)
    check("index has one JSON-LD graph", len(blocks) == 1, str(len(blocks)))
    graph = json.loads(blocks[0])["@graph"]
    types = [x.get("@type") for x in graph]
    check("index JSON-LD includes WebSite/WebApplication/FAQPage", {"WebSite", "WebApplication", "FAQPage"} <= set(types), str(types))
    faqld = [x for x in graph if x.get("@type") == "FAQPage"][0]
    check("index FAQ JSON-LD has ≥5 Q&A", len(faqld["mainEntity"]) >= 5, str(len(faqld["mainEntity"])))
    webapp = [x for x in graph if x.get("@type") == "WebApplication"][0]
    check("WebApplication offer is free ($0)", webapp["offers"][0]["price"] == "0" and webapp["offers"][0]["priceCurrency"] == "USD")
    check("WebApplication lists country tax presets", any("South Korea" in f for f in webapp["featureList"]) and any("Japan" in f for f in webapp["featureList"]))

    # --- Pro / clients / templates / batch UI hooks on index ---
    for token in ['id="proBuyBtn"', 'href="https://2chil.gumroad.com/l/invoorbit-pro"', 'id="proModal"', 'id="licenseKeyInput"',
                  'id="btnActivate"', 'id="btnDeactivate"', 'id="saveClientBtn"', 'id="clientChips"',
                  'id="saveTemplateBtn"', 'id="templateChips"', 'id="batchNames"', 'id="batchZipBtn"', 'id="proState"']:
        check(f"index has {token}", token in idx)
    check("index links the 5 long-tail guides", all(f'href="{g}"' in idx for g in ["free-invoice-generator.html", "estimate-to-invoice.html", "korean-invoice-generator.html", "japanese-invoice-generator.html", "invoice-simple-alternative.html"]))

    # --- GA4 + Consent Mode v2 + consent banner on every HTML page ---
    pages = {"index.html": idx}
    for name in ["faq.html", "about.html", "privacy.html", "free-invoice-generator.html", "estimate-to-invoice.html",
                 "korean-invoice-generator.html", "japanese-invoice-generator.html", "invoice-simple-alternative.html", "404.html"]:
        pages[name] = texts[name].decode("utf-8")
    siblings = ["https://snipbg.runlocaltools.com/", "https://textorbit.runlocaltools.com/", "https://signlane.runlocaltools.com/",
                "https://saveimageas.runlocaltools.com/", "https://gridtosheet.runlocaltools.com/",
                "https://waveorbit.runlocaltools.com/", "https://upscalenest.runlocaltools.com/"]
    for name, h in pages.items():
        ok = (GA_ID in h and "gtag('consent', 'default'" in h and "analytics_storage: 'denied'" in h
              and "invoorbit_consent" in h and f'src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"' in h
              and 'src="assets/consent.js"' in h and 'href="https://runlocaltools.com/"' in h
              and all(s in h for s in siblings))
        check(f"{name}: GA4 + Consent Mode v2 default denied + consent.js + RunLocalTools hub + 7 sibling links", ok)
    for name in ["faq.html", "about.html", "privacy.html", "free-invoice-generator.html", "estimate-to-invoice.html",
                 "korean-invoice-generator.html", "japanese-invoice-generator.html", "invoice-simple-alternative.html"]:
        check(f"{name}: canonical under new subdomain", f'<link rel="canonical" href="{CANONICAL}{name}"' in pages[name])

    faq_html = texts["faq.html"].decode("utf-8")
    fblocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', faq_html, re.S)
    fjson = json.loads(fblocks[0])
    check("faq.html has FAQPage JSON-LD with ≥8 Q&A", fjson.get("@type") == "FAQPage" and len(fjson["mainEntity"]) >= 8, str(len(fjson["mainEntity"])))
    check("faq.html canonical correct", f'<link rel="canonical" href="{CANONICAL}faq.html"' in faq_html)
    check("about.html canonical correct", f'<link rel="canonical" href="{CANONICAL}about.html"' in texts["about.html"].decode("utf-8"))
    check("privacy.html canonical correct", f'<link rel="canonical" href="{CANONICAL}privacy.html"' in texts["privacy.html"].decode("utf-8"))
    priv = texts["privacy.html"].decode("utf-8")
    check("privacy page states data never sent", "never sent" in priv)
    check("privacy #cookies explains GA4 + Consent Mode v2 + consent storage", 'id="cookies"' in priv and "Consent Mode v2" in priv and GA_ID in priv and "invoorbit_consent" in priv)
    check("privacy explains Gumroad license verification + stored license", "invoorbit_pro_license" in priv and "api.gumroad.com" in priv and "Gumroad" in priv)
    check("privacy documents saved clients and templates storage", "invoorbit_clients" in priv and "invoorbit_templates" in priv)

    consent_js = texts["assets/consent.js"].decode("utf-8")
    check("consent.js: invoorbit_consent, data-consent-choice, Cookie settings, data-cookie-settings",
          all(k in consent_js for k in ["invoorbit_consent", "data-consent-choice", "Cookie settings", "data-cookie-settings"]))

    # --- long-tail pages ---
    for name, crumb in [("free-invoice-generator.html", "Free invoice generator"), ("estimate-to-invoice.html", "Estimate to invoice"),
                        ("korean-invoice-generator.html", "Korean invoice generator"), ("japanese-invoice-generator.html", "Japanese invoice generator"),
                        ("invoice-simple-alternative.html", "Invoice Simple alternative")]:
        h = pages[name]
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S)
        ld = json.loads(blocks[0])["@graph"] if blocks else []
        lt = [x.get("@type") for x in ld]
        faqx = [x for x in ld if x.get("@type") == "FAQPage"]
        ok = ("WebPage" in lt and "BreadcrumbList" in lt and "FAQPage" in lt and "SoftwareApplication" in lt
              and faqx and len(faqx[0]["mainEntity"]) >= 5 and f"<title>" in h and "index.html#tool" in h)
        check(f"{name}: WebPage/BreadcrumbList/FAQPage(≥5)/SoftwareApplication + CTA", ok, str(lt))
        check(f"{name}: breadcrumb + crumb text {crumb!r}", crumb in h)

    cname = texts["CNAME"].decode("utf-8").strip()
    check("CNAME is invoorbit.runlocaltools.com", cname == "invoorbit.runlocaltools.com", cname)

    sm = ET.fromstring(texts["sitemap.xml"])
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [e.text for e in sm.findall(".//s:loc", ns)]
    check("sitemap has 9 URLs under canonical base", len(locs) == 9 and all(u.startswith(CANONICAL) for u in locs), str(locs))
    check("sitemap includes the 5 long-tail pages", all(CANONICAL + p in locs for p in ["free-invoice-generator.html", "estimate-to-invoice.html", "korean-invoice-generator.html", "japanese-invoice-generator.html", "invoice-simple-alternative.html"]))
    lastmods = [e.text for e in sm.findall(".//s:lastmod", ns)]
    check("sitemap lastmod is 2026-12-23 (new page 2026-12-24)", set(lastmods) == {"2026-12-23", "2026-12-24"}, str(set(lastmods)))
    check("robots.txt points to sitemap", f"Sitemap: {CANONICAL}sitemap.xml" in texts["robots.txt"].decode("utf-8"))

    lic = texts["THIRD_PARTY_LICENSES.md"].decode("utf-8")
    check("licenses cover pdf-lib MIT + fontkit MIT + OFL fonts",
          all(k in lic for k in ["pdf-lib", "1.17.1", "MIT", "fontkit", "1.1.1", "NanumGothic", "MPLUS1p", "SIL Open Font License 1.1"]))
    readme = texts["README.md"].decode("utf-8")
    check("README documents features and tests", "Four document types" in readme and "tests/e2e.py" in readme)
    og = texts["assets/og-image.png"]
    check("og-image is a 1200x630 PNG", og[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(og[16:20], "big") == 1200 and int.from_bytes(og[20:24], "big") == 630)


async def download_file(page, selector, dest_path, timeout=120000):
    async with page.expect_download(timeout=timeout) as info:
        await page.click(selector)
    dl = await info.value
    await dl.save_as(str(dest_path))
    return dl.suggested_filename, dest_path.stat().st_size


async def tcontent(page, selector):
    return (await page.text_content(selector)) or ""


def open_pdf(path):
    doc = fitz.open(str(path))
    pages = []
    for pg in doc:
        t = pg.get_text()
        pages.append({
            "text": t,
            "compact": compact(t),
            "fonts": [f[3] for f in pg.get_fonts(full=True)],
            "images": pg.get_images(full=True),
            "drawings": len(pg.get_drawings()),
            "rect": (round(pg.rect.width, 2), round(pg.rect.height, 2)),
        })
    meta = doc.metadata
    count = doc.page_count
    doc.close()
    return {"pages": pages, "meta": meta, "count": count}


def full_text(info):
    return "\n".join(p["text"] for p in info["pages"])


def full_compact(info):
    return "".join(p["compact"] for p in info["pages"])


def no_watermark(label, info):
    t = full_text(info).lower()
    bad = [w for w in ("invoorbit", "watermark", "generated by", "generated with", "invoiceorbit", "free version") if w in t]
    check(f"{label}: PDF has no watermark or branding text", not bad, str(bad))


def pixel(page_index, path, x, y, clip):
    doc = fitz.open(str(path))
    pg = doc[page_index]
    pix = pg.get_pixmap(matrix=fitz.Matrix(1, 1), clip=fitz.Rect(*clip))
    color = pix.pixel(x, y)
    doc.close()
    return color


async def main():
    httpd, port = start_server()
    base = f"http://127.0.0.1:{port}/"
    print(f"== static checks ({base}) ==", flush=True)
    static_checks(base)

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True, locale="en-US")
        await stub_ga(ctx)
        await stub_gumroad_page(ctx)
        page = await ctx.new_page()
        attach_audit(page, BUCKET)

        # ------------------------------------------------------------------
        # 1. Initial load (en / global / invoice)
        # ------------------------------------------------------------------
        print("== initial load ==", flush=True)
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(250)
        dl0 = await page.evaluate("window.dataLayer.map(a => [a[0], a[1], a[2] || {}])")
        check("dataLayer[0] is consent default", bool(dl0) and dl0[0][0] == "consent" and dl0[0][1] == "default", str(dl0[:1])[:120])
        check("consent default denies ad + analytics signals (Consent Mode v2)",
              dl0 and all(dl0[0][2].get(k) == "denied" for k in ("ad_storage", "ad_user_data", "ad_personalization", "analytics_storage")), str(dl0[0][2]) if dl0 else "")
        check("gtag config uses G-NH58LG9YX4", any(r[0] == "config" and r[1] == GA_ID for r in dl0), str([r for r in dl0 if r[0] == "config"])[:120])
        check("cookie consent banner shown on first visit", await page.is_visible("#cookie-banner") is True)
        await page.screenshot(path=str(SHOTS / "e2e-consent-banner.png"))
        await choose_consent(page, "denied")
        check("cookie banner Decline stores invoorbit_consent=denied", await page.evaluate("localStorage.getItem('invoorbit_consent')") == "denied")
        check("cookie banner hidden after Decline", await page.evaluate("document.getElementById('cookie-banner').hidden") is True)
        check("footer Cookie settings button injected", await page.evaluate("!!document.querySelector('.site-footer [data-cookie-settings]')") is True)
        check("title mentions InvoOrbit", "InvoOrbit" in (await page.title()))
        check("html lang is en by default", (await page.get_attribute("html", "lang")) == "en")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("initial state: invoice / global / USD / rate 10",
              st["docType"] == "invoice" and st["preset"] == "global" and st["meta"]["currency"] == "USD" and st["tax"]["rate"] == 10)
        check("initial number is INV-2026-0001", st["meta"]["number"] == "INV-2026-0001", st["meta"]["number"])
        prev = await tcontent(page, "#docPreview")
        for token in ["Acme Corp.", "Northwind Design Studio", "Brand identity design", "Landing page development",
                      "Subtotal", "Discount", "Tax (10%)", "Total", "$2,220.00", "-$222.00", "$199.80", "$2,197.80",
                      "Invoice No.", "INV-2026-0001", "Bill to", TODAY_EN, "Bank transfer"]:
            check(f"initial preview shows {token!r}", token in prev)
        check("preview contains no InvoOrbit branding", "InvoOrbit" not in prev)
        await page.screenshot(path=str(SHOTS / "e2e-initial.png"))

        # ------------------------------------------------------------------
        # 2. Live calculations & paid stamp
        # ------------------------------------------------------------------
        print("== calculations ==", flush=True)
        rows = page.locator(".item-row")
        await rows.nth(0).locator(".item-qty").fill("2")
        prev = await tcontent(page, "#docPreview")
        check("qty change recalculates (subtotal 3,420 / discount 342 / tax 307.80 / total 3,385.80)",
              all(x in prev for x in ["$3,420.00", "-$342.00", "$307.80", "$3,385.80"]))
        check("row amount updates to $2,400.00", (await rows.nth(0).locator(".item-amount").text_content()).strip() == "$2,400.00")

        await page.select_option("#discountMode", "amount")
        await page.fill("#discountValue", "500")
        prev = await tcontent(page, "#docPreview")
        check("fixed discount recalculates (discount 500 / tax 292 / total 3,212)",
              all(x in prev for x in ["-$500.00", "$292.00", "$3,212.00"]))

        await page.select_option("#discountMode", "none")
        check("discount value disabled when mode none", await page.is_disabled("#discountValue"))
        prev = await tcontent(page, "#docPreview")
        check("no discount: tax 342 / total 3,762", all(x in prev for x in ["$342.00", "$3,762.00"]) and "-$" not in prev)

        await page.fill("#taxRateInput", "0")
        prev = await tcontent(page, "#docPreview")
        check("tax 0% shows Tax (0%) and total 3,420", "Tax (0%)" in prev and "$3,420.00" in prev)

        await page.click("#sampleBtn")
        prev = await tcontent(page, "#docPreview")
        check("sample restores English totals", all(x in prev for x in ["$2,220.00", "-$222.00", "$199.80", "$2,197.80"]))
        st = await page.evaluate("window.__invoorbit.getState()")
        check("sample restores discount percent 10 / rate 10", st["discount"]["mode"] == "percent" and st["discount"]["value"] == 10 and st["tax"]["rate"] == 10)

        await page.fill("#paidInput", "1000")
        prev = await tcontent(page, "#docPreview")
        check("partial payment shows Amount paid -$1,000.00 and Balance due $1,197.80",
              "Amount paid" in prev and "-$1,000.00" in prev and "Balance due" in prev and "$1,197.80" in prev)
        check("no PAID stamp for partial payment", await page.locator(".paper-stamp").count() == 0)
        await page.fill("#paidInput", "2197.8")
        prev = await tcontent(page, "#docPreview")
        check("fully paid shows PAID stamp and zero balance",
              await page.locator(".paper-stamp").count() == 1 and (await page.locator(".paper-stamp").text_content()) == "PAID" and "$0.00" in prev)
        await page.fill("#paidInput", "0")
        check("clearing paid removes the stamp", await page.locator(".paper-stamp").count() == 0)

        # ------------------------------------------------------------------
        # 3. Add / remove line items
        # ------------------------------------------------------------------
        print("== line items ==", flush=True)
        await page.click("#addItemBtn")
        rows = page.locator(".item-row")
        check("add item adds a third row", await rows.count() == 3)
        await rows.nth(2).locator(".item-desc").fill("Consulting")
        await rows.nth(2).locator(".item-qty").fill("2")
        await rows.nth(2).locator(".item-price").fill("50")
        prev = await tcontent(page, "#docPreview")
        check("new item amount $100.00 and total $2,296.80",
              (await rows.nth(2).locator(".item-amount").text_content()).strip() == "$100.00" and "$2,296.80" in prev and "Consulting" in prev)
        await rows.nth(2).locator(".item-remove").click()
        check("remove item returns to two rows", await page.locator(".item-row").count() == 2)
        check("total back to $2,197.80 after removing item", "$2,197.80" in await tcontent(page, "#docPreview"))

        # ------------------------------------------------------------------
        # 4. Document types + quote -> invoice + invoice -> receipt
        # ------------------------------------------------------------------
        print("== document types & conversions ==", flush=True)
        await page.click('.doc-type-btn[data-doctype="quote"]')
        prev = await tcontent(page, "#docPreview")
        check("quote: title Quote / number QT-2026-0001 / label Quote No.",
              "Quote No." in prev and "QT-2026-0001" in prev and "Valid until" in prev and "Prepared for" in prev)
        check("quote: number field switches to QT-2026-0001", (await page.input_value("#numberInput")) == "QT-2026-0001")
        check("quote: number label shows Quote No.", (await tcontent(page, "#numberLabel")) == "Quote No.")
        check("quote: Convert quote → invoice button visible", await page.is_visible("#convertQuoteBtn"))
        check("quote: Create receipt button hidden", not await page.is_visible("#convertReceiptBtn"))
        await page.screenshot(path=str(SHOTS / "e2e-quote.png"))

        await page.click("#convertQuoteBtn")
        st = await page.evaluate("window.__invoorbit.getState()")
        prev = await tcontent(page, "#docPreview")
        check("convert quote → invoice: docType invoice", st["docType"] == "invoice")
        check("convert quote → invoice: number incremented to INV-2026-0002", st["meta"]["number"] == "INV-2026-0002", st["meta"]["number"])
        check("convert quote → invoice: reference keeps quote number", st["meta"]["ref"] == "QT-2026-0001")
        check("convert quote → invoice: issue date is today, due +14 days",
              st["meta"]["issueDate"] == TODAY_ISO and st["meta"]["dueDate"] > TODAY_ISO)
        check("convert quote → invoice: preview shows Invoice + quote reference",
              "Invoice No." in prev and "INV-2026-0002" in prev and "Reference / PO" in prev and "QT-2026-0001" in prev)
        check("convert quote → invoice: toast shown", "converted" in (await tcontent(page, "#toast")).lower())
        await page.screenshot(path=str(SHOTS / "e2e-quote-converted.png"))
        evs_conv = await page.evaluate(ga_events_expr())
        names_conv = [e["name"] for e in evs_conv]
        check("quote_converted event fired by quote → invoice", "quote_converted" in names_conv, str(names_conv))
        qc_ev = [e for e in evs_conv if e["name"] == "quote_converted"][0]["params"]
        check("quote_converted carries preset + has_number, never the document number itself",
              "preset" in qc_ev and qc_ev.get("has_number") is True and "number" not in qc_ev, str(qc_ev))

        await page.click('.doc-type-btn[data-doctype="receipt"]')
        prev = await tcontent(page, "#docPreview")
        check("receipt: title Receipt / number RC-2026-0002", "Receipt No." in prev and "RC-2026-0002" in prev and "Received from" in prev)
        check("receipt: payment method input replaces due date", await page.is_visible("#payMethodWrap") and not await page.is_visible("#dueDateWrap"))
        check("receipt: paid field hidden", not await page.is_visible("#paidWrap"))
        await page.fill("#paymentMethodInput", "Bank transfer")
        prev = await tcontent(page, "#docPreview")
        check("receipt: payment method appears in meta", "Payment method" in prev and "Bank transfer" in prev)

        await page.click('.doc-type-btn[data-doctype="po"]')
        prev = await tcontent(page, "#docPreview")
        check("PO: title Purchase Order / number PO-2026-0002 / labels",
              "PO No." in prev and "PO-2026-0002" in prev and "Expected delivery" in prev and "Vendor / Supplier" in prev)

        await page.click('.doc-type-btn[data-doctype="invoice"]')
        check("invoice: number returns to INV-2026-0002 + receipt button visible",
              (await page.input_value("#numberInput")) == "INV-2026-0002" and await page.is_visible("#convertReceiptBtn"))
        await page.click("#convertReceiptBtn")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("convert invoice → receipt: number RC-2026-0002 and ref INV-2026-0002",
              st["docType"] == "receipt" and st["meta"]["number"] == "RC-2026-0002" and st["meta"]["ref"] == "INV-2026-0002")
        evs_rcpt = await page.evaluate(ga_events_expr())
        rc_ev = [e for e in evs_rcpt if e["name"] == "receipt_created"][0]["params"]
        check("receipt_created carries preset + has_number, never the document number itself",
              "preset" in rc_ev and rc_ev.get("has_number") is True and "number" not in rc_ev, str(rc_ev))

        # ------------------------------------------------------------------
        # 5. Country presets & 5 languages
        # ------------------------------------------------------------------
        print("== presets & languages ==", flush=True)
        await page.goto(base + "?lang=ko", wait_until="networkidle")
        await page.wait_for_timeout(200)
        st = await page.evaluate("window.__invoorbit.getState()")
        prev = await tcontent(page, "#docPreview")
        check("ko: html lang ko and preset kr / KRW / 10%",
              (await page.get_attribute("html", "lang")) == "ko" and st["preset"] == "kr" and st["meta"]["currency"] == "KRW" and st["tax"]["rate"] == 10)
        for token in ["청구서", "청구번호", "작성일자", "공급받는자", "공급가액", "부가세 (10%)", "합계금액",
                      "사업자등록번호: 123-45-67890", "대표자: 김민수", "노스윈드 스튜디오", "주식회사 에이크미",
                      "브랜드 아이덴티티 디자인", "₩2,220,000", "-₩222,000", "₩1,998,000", "₩199,800", "₩2,197,800"]:
            check(f"ko preview shows {token!r}", token in prev)
        check("ko form labels: 사업자등록번호 / 견적서 버튼", (await tcontent(page, "#bizRegLabel")) == "사업자등록번호" and "견적서" in await tcontent(page, '.doc-type-btn[data-doctype="quote"]'))
        check("ko nav translated", "사용법" in await tcontent(page, '#siteNav a[href="#how"]'))
        await page.screenshot(path=str(SHOTS / "e2e-ko.png"))

        await page.goto(base + "?lang=ja", wait_until="networkidle")
        await page.wait_for_timeout(200)
        st = await page.evaluate("window.__invoorbit.getState()")
        prev = await tcontent(page, "#docPreview")
        check("ja: html lang ja and preset jp / JPY / 10%",
              (await page.get_attribute("html", "lang")) == "ja" and st["preset"] == "jp" and st["meta"]["currency"] == "JPY" and st["tax"]["rate"] == 10)
        for token in ["請求書", "請求番号", "請求日", "請求先", "登録番号: T1234567890123", "代表者: キム・ミンス",
                      "ノースウィンドデザイン", "株式会社アクメ", "ブランドアイデンティティデザイン", "ランディングページ開発",
                      "小計", "消費税 (10%)", "合計", "¥294,000", "-¥29,400", "¥26,460", "¥291,060"]:
            check(f"ja preview shows {token!r}", token in prev)
        check("ja form label 登録番号", (await tcontent(page, "#bizRegLabel")) == "登録番号")
        await page.screenshot(path=str(SHOTS / "e2e-ja.png"))

        await page.goto(base + "?lang=es", wait_until="networkidle")
        await page.wait_for_timeout(200)
        prev = await tcontent(page, "#docPreview")
        check("es: html lang es, Factura / Facturar a / Impuesto",
              (await page.get_attribute("html", "lang")) == "es" and "Factura" in prev and "Facturar a" in prev and "Impuesto (10%)" in prev and "$2,197.80" in prev)

        await page.goto(base + "?lang=de", wait_until="networkidle")
        await page.wait_for_timeout(200)
        prev = await tcontent(page, "#docPreview")
        check("de: html lang de, Rechnung / Rechnung an / Steuer",
              (await page.get_attribute("html", "lang")) == "de" and "Rechnung" in prev and "Rechnung an" in prev and "Steuer (10%)" in prev and "Zwischensumme" in prev)

        await page.goto(base + "?lang=xx", wait_until="networkidle")
        await page.wait_for_timeout(200)
        check("invalid ?lang falls back to English", (await page.get_attribute("html", "lang")) == "en" and "Invoice No." in await tcontent(page, "#docPreview"))

        # Language switcher via UI (en page)
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(200)
        await page.select_option("#langSelect", "ko")
        await page.wait_for_timeout(150)
        check("langSelect ko: html lang, heading, preview labels switch",
              (await page.get_attribute("html", "lang")) == "ko" and "인보이스" in (await tcontent(page, "h1")) and "인보이스 번호" in await tcontent(page, "#docPreview"))
        check("langSelect ko: placeholder translated", "은행명" in (await page.get_attribute("#paymentInput", "placeholder")))
        await page.select_option("#langSelect", "en")
        check("langSelect back to en restores English", (await page.get_attribute("html", "lang")) == "en" and "Invoice No." in await tcontent(page, "#docPreview"))

        # Preset switching through the select
        await page.select_option("#presetSelect", "kr")
        st = await page.evaluate("window.__invoorbit.getState()")
        prev = await tcontent(page, "#docPreview")
        check("UI preset kr: KRW, 10%, 공급가액/부가세/합계금액, 사업자등록번호",
              st["preset"] == "kr" and st["meta"]["currency"] == "KRW" and st["tax"]["rate"] == 10
              and all(x in prev for x in ["공급가액", "부가세 (10%)", "합계금액"]) and (await tcontent(page, "#bizRegLabel")) == "사업자등록번호")
        check("UI preset kr: reverse charge hidden", not await page.is_visible("#reverseChargeRow"))
        await page.click("#sampleBtn")
        prev = await tcontent(page, "#docPreview")
        check("UI preset kr sample totals (1,998,000 / 199,800 / 2,197,800)",
              all(x in prev for x in ["₩1,998,000", "₩199,800", "₩2,197,800"]))

        await page.select_option("#presetSelect", "jp")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("UI preset jp: JPY, 10%, 登録番号", st["preset"] == "jp" and st["meta"]["currency"] == "JPY" and st["tax"]["rate"] == 10 and (await tcontent(page, "#bizRegLabel")) == "登録番号")
        await page.click("#sampleBtn")
        prev = await tcontent(page, "#docPreview")
        check("UI preset jp sample totals (294,000 / 29,400 / 26,460 / 291,060)",
              all(x in prev for x in ["¥294,000", "-¥29,400", "¥26,460", "¥291,060"]) and "¥264,600" not in prev)

        await page.select_option("#presetSelect", "eu")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("UI preset eu: EUR, 20%, VAT No. label, reverse charge visible",
              st["preset"] == "eu" and st["meta"]["currency"] == "EUR" and st["tax"]["rate"] == 20
              and (await tcontent(page, "#bizRegLabel")) == "VAT No." and await page.is_visible("#reverseChargeRow"))
        await page.click("#sampleBtn")
        prev = await tcontent(page, "#docPreview")
        check("EU sample totals (2,220 / -222 / 399.60 / 2,397.60) and VAT (20%)",
              all(x in prev for x in ["€2,220.00", "-€222.00", "€399.60", "€2,397.60", "VAT (20%)"]))
        await page.check("#reverseChargeInput")
        prev = await tcontent(page, "#docPreview")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("EU reverse charge: tax 0, VAT (reverse charge), note shown",
              st["tax"]["reverseCharge"] is True and "VAT (reverse charge)" in prev and "€0.00" in prev
              and "Reverse charge: VAT to be accounted for by the recipient" in prev and "€399.60" not in prev)
        await page.screenshot(path=str(SHOTS / "e2e-eu-reverse-charge.png"))
        await page.uncheck("#reverseChargeInput")
        check("EU reverse charge off restores VAT 399.60", "€399.60" in await tcontent(page, "#docPreview"))
        await page.select_option("#presetSelect", "global")

        # ------------------------------------------------------------------
        # 6. PDF downloads & PyMuPDF verification (ko / ja / en / po / receipt)
        # ------------------------------------------------------------------
        print("== PDF verification ==", flush=True)
        # --- Korean ---
        await page.goto(base + "?lang=ko", wait_until="networkidle")
        await page.wait_for_timeout(200)
        ko_path = OUT / "local-invoice-ko.pdf"
        fname, size = await download_file(page, "#downloadBtn", ko_path)
        check("ko PDF download: filename INV-2026-0001.pdf", fname == "INV-2026-0001.pdf", fname)
        info = open_pdf(ko_path)
        kc = full_compact(info)
        check("ko PDF: single A4 page", info["count"] == 1 and abs(info["pages"][0]["rect"][0] - 595.28) <= 1 and abs(info["pages"][0]["rect"][1] - 841.89) <= 1, str(info["pages"][0]["rect"]))
        for token in ["청구서", "청구번호", "INV-2026-0001", "작성일자", "공급받는자", "주식회사에이크미", "노스윈드스튜디오",
                      "대표자:김민수", "사업자등록번호:123-45-67890", "브랜드아이덴티티디자인", "랜딩페이지개발",
                      "소계", "할인", "공급가액", "부가세(10%)", "합계금액", "₩2,220,000", "-₩222,000", "₩1,998,000", "₩199,800", "₩2,197,800",
                      "하나은행123-456789-01-234", "감사합니다"]:
            check(f"ko PDF text contains {token!r}", token in kc)
        check("ko PDF: NanumGothic embedded font present", any("Nanum" in f for f in info["pages"][0]["fonts"]), str(info["pages"][0]["fonts"]))
        check("ko PDF: vector drawings present, no raster images", info["pages"][0]["drawings"] >= 6 and len(info["pages"][0]["images"]) == 0, f"drawings={info['pages'][0]['drawings']} images={len(info['pages'][0]['images'])}")
        no_watermark("ko", info)
        check("ko PDF: metadata creator InvoOrbit, title set", info["meta"].get("creator") == "InvoOrbit" and "청구서" in (info["meta"].get("title") or ""), str(info["meta"].get("title")))
        r = pypdf.PdfReader(str(ko_path))
        check("ko PDF: pypdf parses 1 page", len(r.pages) == 1)

        # --- Japanese ---
        await page.goto(base + "?lang=ja", wait_until="networkidle")
        await page.wait_for_timeout(200)
        ja_path = OUT / "local-invoice-ja.pdf"
        fname, size = await download_file(page, "#downloadBtn", ja_path)
        info = open_pdf(ja_path)
        jc = full_compact(info)
        check("ja PDF download: filename INV-2026-0001.pdf", fname == "INV-2026-0001.pdf", fname)
        check("ja PDF: single A4 page", info["count"] == 1 and abs(info["pages"][0]["rect"][0] - 595.28) <= 1)
        for token in ["請求書", "請求番号", "INV-2026-0001", "請求日", "請求先", "株式会社アクメ", "ノースウィンドデザイン",
                      "代表者:キム・ミンス", "登録番号:T1234567890123", "ブランドアイデンティティデザイン", "ランディングページ開発",
                      "小計", "値引", "消費税(10%)", "合計", "¥294,000", "-¥29,400", "¥26,460", "¥291,060", "みずほ銀行"]:
            check(f"ja PDF text contains {token!r}", token in jc)
        check("ja PDF: M PLUS 1p embedded font present", any("MPLUS" in f or "M PLUS" in f for f in info["pages"][0]["fonts"]), str(info["pages"][0]["fonts"]))
        check("ja PDF: no raster images", len(info["pages"][0]["images"]) == 0)
        no_watermark("ja", info)

        # --- English ---
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(200)
        en_path = OUT / "local-invoice-en.pdf"
        fname, size = await download_file(page, "#downloadBtn", en_path)
        info = open_pdf(en_path)
        ec = full_compact(info)
        check("en PDF download: filename INV-2026-0001.pdf", fname == "INV-2026-0001.pdf", fname)
        check("en PDF: small Helvetica PDF (< 100 KB)", size < 100000, str(size))
        for token in ["INVOICE", "InvoiceNo.", "INV-2026-0001", "BILLTO", "AcmeCorp.", "NorthwindDesignStudio", "Subtotal", "Discount",
                      "Tax(10%)", "Total", "$2,220.00", "-$222.00", "$199.80", "$2,197.80", "Thankyouforyourbusiness", "Banktransfer"]:
            check(f"en PDF text contains {token!r}", token in ec)
        check("en PDF: uses standard Helvetica fonts", any("Helvetica" in f for f in info["pages"][0]["fonts"]), str(info["pages"][0]["fonts"]))
        no_watermark("en", info)

        # --- Purchase Order PDF ---
        await page.click('.doc-type-btn[data-doctype="po"]')
        await page.wait_for_timeout(100)
        po_path = OUT / "local-po-en.pdf"
        fname, size = await download_file(page, "#downloadBtn", po_path)
        info = open_pdf(po_path)
        pc = full_compact(info)
        check("PO PDF download: filename PO-2026-0001.pdf", fname == "PO-2026-0001.pdf", fname)
        for token in ["PURCHASEORDER", "PONo.", "PO-2026-0001", "Orderdate", "Expecteddelivery", "VENDOR/SUPPLIER", "$2,197.80"]:
            check(f"PO PDF text contains {token!r}", token in pc)
        no_watermark("PO", info)

        # --- Receipt PDF ---
        await page.click('.doc-type-btn[data-doctype="receipt"]')
        await page.wait_for_timeout(100)
        await page.fill("#paymentMethodInput", "Bank transfer")
        rc_path = OUT / "local-receipt-en.pdf"
        fname, size = await download_file(page, "#downloadBtn", rc_path)
        info = open_pdf(rc_path)
        rcc = full_compact(info)
        check("Receipt PDF download: filename RC-2026-0001.pdf", fname == "RC-2026-0001.pdf", fname)
        for token in ["RECEIPT", "ReceiptNo.", "RC-2026-0001", "RECEIVEDFROM", "Paymentmethod", "Banktransfer", "$2,197.80"]:
            check(f"Receipt PDF text contains {token!r}", token in rcc)
        no_watermark("Receipt", info)

        # --- EU reverse-charge PDF ---
        await page.click('.doc-type-btn[data-doctype="invoice"]')
        await page.select_option("#presetSelect", "eu")
        await page.click("#sampleBtn")
        await page.check("#reverseChargeInput")
        await page.wait_for_timeout(100)
        eu_path = OUT / "local-invoice-eu-reverse.pdf"
        fname, size = await download_file(page, "#downloadBtn", eu_path)
        info = open_pdf(eu_path)
        uc = full_compact(info)
        for token in ["INVOICE", "VAT(reversecharge)", "€1,998.00", "€0.00",
                      "Reversecharge:VATtobeaccountedforbytherecipient(Art.196,CouncilDirective2006/112/EC).",
                      "DE123456789", "DE987654321"]:
            check(f"EU reverse-charge PDF contains {token!r}", token in uc)
        no_watermark("EU", info)

        # ------------------------------------------------------------------
        # 7. Logo, accent color theme, bad file
        # ------------------------------------------------------------------
        print("== logo, theme, JSON backup ==", flush=True)
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(200)

        # bad file rejected
        await page.set_input_files("#logoInput", {"name": "note.txt", "mimeType": "text/plain", "buffer": b"not an image"})
        await page.wait_for_timeout(250)
        st = await page.evaluate("window.__invoorbit.getState()")
        check("bad logo file rejected with error toast", st["logo"] is None and "PNG, JPG or WebP" in (await tcontent(page, "#toast")))

        await page.set_input_files("#logoInput", str(FIX / "logo-sample.png"))
        await page.wait_for_timeout(400)
        st = await page.evaluate("window.__invoorbit.getState()")
        check("PNG logo stored locally in state", st["logo"] is not None and st["logo"]["dataUrl"].startswith("data:image/png;base64,"))
        check("logo appears in the live preview", await page.locator("#docPreview .paper-logo").count() == 1 and await page.evaluate("document.querySelector('#docPreview .paper-logo').naturalWidth > 0"))
        check("logo filename shown next to Upload", (await tcontent(page, "#logoName")) == "logo-sample.png" and await page.is_visible("#logoRemoveBtn"))

        await page.click('.swatch[data-color="#be123c"]')
        accent = await page.evaluate("getComputedStyle(document.getElementById('docPreview')).getPropertyValue('--doc-accent').trim()")
        check("accent swatch sets preview --doc-accent to #be123c", accent == "#be123c", accent)

        logo_pdf = OUT / "local-logo-theme-en.pdf"
        fname, size = await download_file(page, "#downloadBtn", logo_pdf)
        info = open_pdf(logo_pdf)
        check("logo+theme PDF: embeds exactly one image (logo)", len(info["pages"][0]["images"]) == 1, str(len(info["pages"][0]["images"])))
        check("logo+theme PDF: text still extractable + amounts intact", "$2,197.80" in full_compact(info) and "AcmeCorp." in full_compact(info))
        px = pixel(0, logo_pdf, 250, 3, (0, 0, 500, 8))
        check("logo+theme PDF: top accent bar uses theme color #be123c", abs(px[0] - 190) <= 8 and abs(px[1] - 18) <= 8 and abs(px[2] - 60) <= 8, str(px))
        no_watermark("logo+theme", info)
        await page.screenshot(path=str(SHOTS / "e2e-logo-theme.png"))

        # JPEG logo
        await page.set_input_files("#logoInput", str(FIX / "logo-sample.jpg"))
        await page.wait_for_timeout(400)
        st = await page.evaluate("window.__invoorbit.getState()")
        check("JPEG logo accepted (mime image/jpeg)", st["logo"] is not None and st["logo"]["mime"] == "image/jpeg")
        jpg_bytes = await page.evaluate("async () => (await window.__invoorbit.buildPdf()).length")
        check("JPEG logo PDF builds", jpg_bytes > 3000, str(jpg_bytes))

        # JSON backup with logo + custom fields
        await page.fill("#clientName", "Backup Test Co.")
        await page.fill("#notesInput", "Backup note line")
        backup_path = OUT / "local-backup.json"
        fname, size = await download_file(page, "#jsonExportBtn", backup_path)
        check("JSON backup filename uses document number", fname == "INV-2026-0001.json", fname)
        data = json.loads(backup_path.read_text("utf-8"))
        check("JSON backup has app/version/state", data.get("app") == "InvoOrbit" and data.get("version") == 1 and "state" in data)
        check("JSON backup stores client, items, discount, logo",
              data["state"]["client"]["name"] == "Backup Test Co." and len(data["state"]["items"]) == 2
              and data["state"]["discount"]["mode"] == "percent" and data["state"]["logo"]["dataUrl"].startswith("data:image/jpeg;base64,"))

        await page.click("#clearBtn")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("clear resets business/client/logo/items", st["business"]["name"] == "" and st["client"]["name"] == "" and st["logo"] is None and len(st["items"]) == 1)
        check("clear removes logo from preview and shows empty document", await page.locator("#docPreview .paper-logo").count() == 0 and "Backup Test Co." not in await tcontent(page, "#docPreview"))

        await page.set_input_files("#jsonInput", str(backup_path))
        await page.wait_for_timeout(350)
        prev = await tcontent(page, "#docPreview")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("JSON restore brings back client, notes, items, logo, theme",
              "Backup Test Co." in prev and "Backup note line" in prev and st["logo"] is not None
              and len(st["items"]) == 2 and st["theme"] == "#be123c" and await page.locator("#docPreview .paper-logo").count() == 1)
        check("JSON restore toast shown", "restored" in (await tcontent(page, "#toast")).lower())
        await page.screenshot(path=str(SHOTS / "e2e-json-restored.png"))

        bad_json = OUT / "bad-backup.json"
        bad_json.write_text('{"hello": "world"}', "utf-8")
        await page.set_input_files("#jsonInput", str(bad_json))
        await page.wait_for_timeout(300)
        check("invalid JSON backup rejected with error toast",
              "not a valid InvoOrbit JSON backup" in (await tcontent(page, "#toast")) and "Backup Test Co." in await tcontent(page, "#docPreview"))

        # logo removal
        await page.click("#logoRemoveBtn")
        check("remove logo clears preview image and restores No logo label",
              await page.locator("#docPreview .paper-logo").count() == 0 and (await tcontent(page, "#logoName")) == "No logo")

        # ------------------------------------------------------------------
        # 8. Multi-page PDF
        # ------------------------------------------------------------------
        print("== multi-page PDF ==", flush=True)
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(200)
        for _ in range(25):
            await page.click("#addItemBtn")
        rows = page.locator(".item-row")
        check("27 item rows after adding 25", await rows.count() == 27, str(await rows.count()))
        for i in range(25):
            r = rows.nth(2 + i)
            await r.locator(".item-desc").fill(f"Extra line item number {i + 1}")
            await r.locator(".item-price").fill("10")
        multi_path = OUT / "local-multipage-en.pdf"
        fname, size = await download_file(page, "#downloadBtn", multi_path)
        info = open_pdf(multi_path)
        check("multi-page PDF has ≥ 2 pages", info["count"] >= 2, str(info["count"]))
        last = info["pages"][-1]
        check("multi-page PDF: last item appears on a later page", "Extralineitemnumber25" in last["compact"])
        check("multi-page PDF: page footer 'N / total' present", bool(re.search(r"\d+\s*/\s*\d+", last["text"])), last["text"][-60:].replace("\n", " "))
        check("multi-page PDF: table header repeats on page 2", "DESCRIPTION" in info["pages"][1]["text"].upper())
        check("multi-page PDF: all pages keep theme accent bar (drawings)", all(p["drawings"] >= 3 for p in info["pages"]))
        no_watermark("multi-page", info)
        await page.screenshot(path=str(SHOTS / "e2e-multipage.png"))

        # ------------------------------------------------------------------
        # 9. Storage after the main flow (only the consent choice so far)
        # ------------------------------------------------------------------
        storage = await page.evaluate("({ls: Object.keys(localStorage), ss: Object.keys(sessionStorage).length, cookie: document.cookie})")
        check("localStorage holds only the consent choice after the main flow", storage["ls"] == ["invoorbit_consent"], str(storage))
        check("no sessionStorage and no document cookies", storage["ss"] == 0 and storage["cookie"] == "", str(storage))
        check("browser context has no cookies", (await ctx.cookies()) == [])

        # ------------------------------------------------------------------
        # 9b. GA4 events recorded in dataLayer during the flow above
        # ------------------------------------------------------------------
        print("== GA4 events ==", flush=True)
        evs = await page.evaluate(ga_events_expr())
        names = [e["name"] for e in evs]
        check("pdf_downloaded event fired for the multi-page PDF download", names.count("pdf_downloaded") >= 1, str(names))
        check("invoice_generated event fired for the invoice PDF", names.count("invoice_generated") >= 1, str(names))
        pdf_ev = [e for e in evs if e["name"] == "pdf_downloaded"][-1]["params"]
        check("pdf_downloaded carries doc_type + preset + pro=false", pdf_ev.get("doc_type") == "invoice" and "preset" in pdf_ev and pdf_ev.get("pro") is False, str(pdf_ev))
        check("no GA event carries document content",
              all(token not in json.dumps(evs) for token in ("Acme Corp.", "Northwind", "노스윈드", "Backup Test", "Extra line item")), "")

        # ------------------------------------------------------------------
        # 9c. Pro gates, Gumroad license activation, clients, templates, batch ZIP
        # ------------------------------------------------------------------
        print("== Pro license + gates + batch ZIP ==", flush=True)
        await stub_gumroad_page(ctx)

        async def handle_verify(route):
            body = route.request.post_data or ""
            if "VALID-KEY-1234" in body:
                await route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "success": True,
                    "purchase": {"email": "buyer@example.com", "product_id": PRO_ID, "refunded": False, "chargebacked": False, "disputed": False},
                }))
            elif "REFUNDED-KEY-11" in body:
                await route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "success": True,
                    "purchase": {"email": "buyer@example.com", "product_id": PRO_ID, "refunded": True, "chargebacked": False, "disputed": False},
                }))
            else:
                await route.fulfill(status=404, content_type="application/json", body=json.dumps({"success": False, "message": "That license does not exist for the provided product."}))

        await ctx.route(GUMROAD_VERIFY_URL, handle_verify)

        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(300)
        check("banner stays hidden on reload (consent stored)", await page.evaluate("document.getElementById('cookie-banner').hidden") is True)
        check("proState shows free plan", "Free plan" in await tcontent(page, "#proState"))

        # --- free gates: batch ---
        await page.fill("#batchNames", "Client One\nClient Two")
        await page.click("#batchZipBtn")
        await page.wait_for_timeout(250)
        check("free: batch click opens Pro modal", await page.is_visible("#proModal") is True)
        check("gate note explains batch is Pro", "Batch invoices" in await page.inner_text("#proGateNote"), await page.inner_text("#proGateNote"))
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        # --- free gates: clients (1 free, 2nd gates) ---
        await page.fill("#clientName", "Acme Corp.")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(200)
        check("free: first saved client is stored", await page.evaluate("window.__invoorbit.getClients().length") == 1)
        check("saved client chip rendered", await page.locator("#clientChips .saved-chip").count() == 1 and (await page.inner_text("#clientChips .chip-load")) == "Acme Corp.")
        await page.fill("#clientName", "Beta LLC")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(200)
        check("free: second saved client opens Pro modal (limit 1)", await page.is_visible("#proModal") is True and await page.evaluate("window.__invoorbit.getClients().length") == 1)
        check("gate note explains client limit", "1 saved client" in await page.inner_text("#proGateNote"), await page.inner_text("#proGateNote"))
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        # --- free gates: templates (1 free, 2nd gates) ---
        await page.click("#sampleBtn")
        await page.fill("#templateNameInput", "Monthly retainer")
        await page.click("#saveTemplateBtn")
        await page.wait_for_timeout(200)
        check("free: first template saved", await page.evaluate("window.__invoorbit.getTemplates().length") == 1 and await page.locator("#templateChips .saved-chip").count() == 1)
        await page.fill("#templateNameInput", "Second template")
        await page.click("#saveTemplateBtn")
        await page.wait_for_timeout(200)
        check("free: second template opens Pro modal (limit 1)", await page.is_visible("#proModal") is True and await page.evaluate("window.__invoorbit.getTemplates().length") == 1)
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        gate_evs = await page.evaluate("window.dataLayer.filter(a => a[0]==='event' && a[1]==='pro_gate_click').map(a => a[2] || {})")
        feats = [e.get("feature") for e in gate_evs]
        check("pro_gate_click fired for batch / clients / templates", "batch" in feats and "clients" in feats and "templates" in feats, str(feats))

        # --- buy link CTA (popup) ---
        async with ctx.expect_page() as popup_info:
            await page.click("#proBuyBtn")
        popup = await popup_info.value
        await popup.wait_for_load_state("domcontentloaded")
        check("buy button opens the Gumroad product URL https://2chil.gumroad.com/l/invoorbit-pro", popup.url == GUMROAD_PRODUCT_URL, popup.url)
        check("product page (stub) shows InvoOrbit Pro", "InvoOrbit Pro" in await popup.content())
        await popup.close()
        cta_evs = await page.evaluate("window.dataLayer.filter(a => a[0]==='event' && a[1]==='pro_cta_click').map(a => a[2] || {})")
        check("pro_cta_click fired with placement=section", any(e.get("placement") == "section" for e in cta_evs), str(cta_evs))

        # --- open modal via section button, invalid then valid key ---
        await page.click("#proActivateBtn")
        await page.wait_for_timeout(200)
        check("Activate license button opens the Pro modal", await page.is_visible("#proModal") is True and await page.is_visible("#modalActivate") is True)
        await page.fill("#licenseKeyInput", "INVALID-KEY-0000")
        await page.click("#btnActivate")
        await page.wait_for_function("document.getElementById('licenseStatus').className.includes('is-error')", timeout=10000)
        check("invalid key shows not-recognized message", "recognized" in (await page.inner_text("#licenseStatus")).lower(), (await page.inner_text("#licenseStatus"))[:80])
        check("invalid key stores no license", await page.evaluate("localStorage.getItem('invoorbit_pro_license')") is None)

        await page.fill("#licenseKeyInput", "REFUNDED-KEY-11")
        await page.click("#btnActivate")
        await page.wait_for_function("document.getElementById('licenseStatus').textContent.includes('refunded')", timeout=10000)
        check("refunded key rejected with refund message", "refunded" in (await page.inner_text("#licenseStatus")).lower())
        check("refunded key stores no license", await page.evaluate("localStorage.getItem('invoorbit_pro_license')") is None)

        await page.fill("#licenseKeyInput", "VALID-KEY-1234")
        await page.click("#btnActivate")
        await page.wait_for_function("document.body.classList.contains('pro-active')", timeout=10000)
        check("valid key unlocks Pro (body.pro-active)", True)
        ls = await page.evaluate("JSON.parse(localStorage.getItem('invoorbit_pro_license') || 'null')")
        check("license stored in localStorage invoorbit_pro_license (key, productId, email)",
              bool(ls) and ls.get("key") == "VALID-KEY-1234" and ls.get("productId") == PRO_ID and ls.get("email") == "buyer@example.com", str(ls)[:120])
        st_state = await page.inner_text("#proState")
        check("proState shows active with masked key", "Pro is active" in st_state and "VALID-KEY-1234" not in st_state and "VALI…1234" in st_state, st_state)
        check("modal switches to active state", await page.is_visible("#modalActive") is True and await page.is_hidden("#modalActivate") is True)
        act_evs = await page.evaluate("window.dataLayer.filter(a => a[0]==='event' && a[1]==='pro_activate').map(a => a[2] || {})")
        check("pro_activate {result: success} fired", any(e.get("result") == "success" for e in act_evs), str(act_evs))
        await page.screenshot(path=str(SHOTS / "e2e-pro-active.png"))
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        # --- persistence after reload ---
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(300)
        check("Pro stays active after reload (from localStorage)", await page.evaluate("document.body.classList.contains('pro-active')") is True)
        check("proState shows active after reload", "Pro is active" in await tcontent(page, "#proState"))

        # --- Pro: unlimited clients & templates ---
        await page.click("#saveClientBtn")  # current client "Beta LLC" from before reload? state resets to sample on reload
        await page.wait_for_timeout(150)
        await page.fill("#clientName", "Beta LLC")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(150)
        await page.fill("#clientName", "Gamma Inc.")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(200)
        check("Pro: unlimited saved clients (3 stored)", await page.evaluate("window.__invoorbit.getClients().length") == 3, str(await page.evaluate("window.__invoorbit.getClients().map(c => c.name)")))
        await page.locator("#clientChips .saved-chip").nth(1).locator(".chip-load").click()
        check("loading a saved client fills the client field", (await page.input_value("#clientName")) == "Beta LLC" and await page.locator("#docPreview").inner_text() and "Beta LLC" in await tcontent(page, "#docPreview"))
        await page.locator("#clientChips .saved-chip").nth(1).locator(".chip-del").click()
        await page.wait_for_timeout(100)
        check("deleting a saved client removes the chip", await page.evaluate("window.__invoorbit.getClients().length") == 2)

        await page.fill("#templateNameInput", "Second template")
        await page.click("#saveTemplateBtn")
        await page.wait_for_timeout(150)
        check("Pro: unlimited templates (2 stored)", await page.evaluate("window.__invoorbit.getTemplates().length") == 2)
        await page.locator("#templateChips .saved-chip").nth(0).locator(".chip-load").click()
        await page.wait_for_timeout(200)
        check("loading a template applies its items", await page.locator(".item-row").count() == 2)

        # --- Pro: batch ZIP ---
        await page.goto(base, wait_until="networkidle")
        await page.wait_for_timeout(300)
        check("Pro active after reload", await page.evaluate("document.body.classList.contains('pro-active')") is True)
        await page.fill("#batchNames", "Client One\nClient Two\nClient Three")
        batch_path = OUT / "local-batch.zip"
        fname, size = await download_file(page, "#batchZipBtn", batch_path, timeout=180000)
        check("batch download filename invoorbit-batch.zip", fname == "invoorbit-batch.zip", fname)
        zf = zipfile.ZipFile(batch_path)
        names_z = sorted(zf.namelist())
        check("batch ZIP holds 3 PDFs + manifest.json", names_z == ["INV-2026-0001.pdf", "INV-2026-0002.pdf", "INV-2026-0003.pdf", "manifest.json"] or (len(names_z) == 4 and names_z[-1] == "manifest.json" and sum(1 for n in names_z if n.endswith(".pdf")) == 3), str(names_z))
        check("batch ZIP CRC check passes", zf.testzip() is None)
        man = json.loads(zf.read("manifest.json"))
        check("manifest.json lists 3 clients with incrementing numbers", len(man.get("files", [])) == 3 and [f.get("client") for f in man["files"]] == ["Client One", "Client Two", "Client Three"] and len({f.get("number") for f in man["files"]}) == 3, str(man.get("files"))[:160])
        batch_pdf = OUT / "local-batch-client-two.pdf"
        batch_pdf.write_bytes(zf.read(names_z[1]))
        binfo = open_pdf(batch_pdf)
        bc = full_compact(binfo)
        check("batch PDF #2 shows Client Two + invoice totals", "ClientTwo" in bc and "$2,197.80" in bc and "INVOICE" in bc, bc[:60])
        no_watermark("batch", binfo)
        await page.wait_for_timeout(200)
        evs = await page.evaluate(ga_events_expr())
        bz = [e for e in evs if e["name"] == "batch_zip_downloaded"]
        check("batch_zip_downloaded {count: 3} fired", bz and bz[-1]["params"].get("count") == 3, str(bz[-1] if bz else None))
        ig = [e for e in evs if e["name"] == "invoice_generated" and e["params"].get("batch") is True]
        check("invoice_generated {batch: true, count: 3} fired", ig and ig[-1]["params"].get("count") == 3, str(ig[-1] if ig else None))
        await page.screenshot(path=str(SHOTS / "e2e-batch-done.png"))

        # --- deactivate ---
        await page.click("#proActivateBtn")
        await page.wait_for_timeout(200)
        check("Manage license shows the active panel with masked key", await page.is_visible("#modalActive") is True and "VALI…1234" in await page.inner_text("#modalActiveKey"))
        await page.click("#btnDeactivate")
        await page.wait_for_timeout(250)
        check("Deactivate removes Pro state + stored license", await page.evaluate("document.body.classList.contains('pro-active')") is False and await page.evaluate("localStorage.getItem('invoorbit_pro_license')") is None)
        check("proState returns to free plan", "Free plan" in await tcontent(page, "#proState"))
        check("pro_deactivate event fired", await page.evaluate("window.dataLayer.filter(a => a[0]==='event' && a[1]==='pro_deactivate').length") >= 1)
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)
        await page.click("#batchZipBtn")
        await page.wait_for_timeout(200)
        check("after deactivation batch is gated again", await page.is_visible("#proModal") is True)
        await page.click("#proModalClose")
        await ctx.unroute(GUMROAD_VERIFY_URL)

        # ------------------------------------------------------------------
        # 9d. Fresh context: consent banner Accept stores granted + updates consent
        # ------------------------------------------------------------------
        print("== consent banner accept ==", flush=True)
        cctx = await browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-US")
        await stub_ga(cctx)
        cpage = await cctx.new_page()
        attach_audit(cpage, {"requests": [], "page_errors": [], "console_errors": [], "failed": [], "sensitive": []})
        await cpage.goto(base, wait_until="networkidle")
        await cpage.wait_for_timeout(250)
        check("fresh context: no GA events before any consent choice", await cpage.evaluate("window.dataLayer.filter(a => a[0] === 'event').length") == 0)
        await choose_consent(cpage, "granted")
        cst = await cpage.evaluate("({choice: localStorage.getItem('invoorbit_consent'), hidden: document.getElementById('cookie-banner').hidden, updates: window.dataLayer.filter(a => a[0] === 'consent' && a[1] === 'update').map(a => a[2])})")
        check("Accept stores invoorbit_consent=granted", cst["choice"] == "granted")
        check("Accept sends consent update analytics_storage=granted", cst["updates"] and cst["updates"][-1].get("analytics_storage") == "granted", str(cst["updates"])[:100])
        await cpage.evaluate("document.getElementById('saveClientBtn').click()")
        await cpage.wait_for_timeout(150)
        cev = await cpage.evaluate(ga_events_expr())
        check("GA event fires after consent granted (client_saved)", any(e["name"] == "client_saved" for e in cev), str([e["name"] for e in cev]))
        await cpage.reload(wait_until="networkidle")
        await cpage.wait_for_timeout(250)
        order = await cpage.evaluate("window.dataLayer.filter(a => a[0] === 'consent').map(a => [a[1], a[2] && a[2].analytics_storage])")
        check("reload with granted choice: default denied → update granted", order[:2] == [["default", "denied"], ["update", "granted"]], str(order[:3]))
        check("banner stays hidden after reload (choice stored)", await cpage.evaluate("document.getElementById('cookie-banner').hidden") is True)
        await cpage.click(".site-footer [data-cookie-settings]")
        await cpage.wait_for_timeout(300)
        check("Cookie settings reopens the banner", await cpage.evaluate("!document.getElementById('cookie-banner').hidden") is True)
        await cctx.close()

        # ------------------------------------------------------------------
        # 10. Mobile layout (390 × 844)
        # ------------------------------------------------------------------
        print("== mobile layout ==", flush=True)
        mctx = await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                         device_scale_factor=2, accept_downloads=True, locale="en-US")
        await stub_ga(mctx)
        mpage = await mctx.new_page()
        attach_audit(mpage, BUCKET)
        await mpage.goto(base + "?lang=ko", wait_until="networkidle")
        await mpage.wait_for_timeout(250)
        check("mobile: cookie banner visible on first visit", await mpage.is_visible("#cookie-banner") is True)
        await choose_consent(mpage, "denied")
        ov1 = await mpage.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("mobile: no horizontal overflow (edit tab)", ov1 <= 1, str(ov1))
        check("mobile: Edit/Preview tabs are visible", await mpage.is_visible("#tabEdit") and await mpage.is_visible("#tabPreview"))
        check("mobile: preview hidden on edit tab", not await mpage.is_visible("#previewPanel"))
        await mpage.screenshot(path=str(SHOTS / "e2e-mobile-edit.png"))
        await mpage.click("#tabPreview")
        await mpage.wait_for_timeout(200)
        check("mobile: preview tab shows preview and hides form", await mpage.is_visible("#previewPanel") and not await mpage.is_visible("#formPanel"))
        check("mobile: download button visible in preview tab", await mpage.is_visible("#downloadBtnBottom"))
        ov2 = await mpage.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("mobile: no horizontal overflow (preview tab)", ov2 <= 1, str(ov2))
        box = await mpage.locator("#docPreview").bounding_box()
        check("mobile: paper fits inside 390px viewport", bool(box) and box["x"] >= -0.5 and box["x"] + box["width"] <= 390.5, str(box))
        mname, msize = await download_file(mpage, "#downloadBtnBottom", OUT / "local-mobile-ko.pdf")
        minfo = open_pdf(OUT / "local-mobile-ko.pdf")
        check("mobile: PDF download works and keeps Korean text", mname == "INV-2026-0001.pdf" and "청구서" in full_compact(minfo) and msize > 100000, f"{mname} {msize}")
        await mpage.screenshot(path=str(SHOTS / "e2e-mobile-preview.png"))
        await mpage.click("#tabEdit")
        check("mobile: returning to edit tab shows form again", await mpage.is_visible("#formPanel") and not await mpage.is_visible("#previewPanel"))
        await mctx.close()

        # ------------------------------------------------------------------
        # 11. Network / error audit across everything
        # ------------------------------------------------------------------
        print("== audit ==", flush=True)
        audit_requests(BUCKET, "local")
        audit_errors(BUCKET, "local")

        await browser.close()
    httpd.shutdown()

    passed = sum(1 for _, ok, _ in results if ok)
    failed = [(n, d) for n, ok, d in results if not ok]
    print(f"\n=== {passed}/{len(results)} passed ===", flush=True)
    if failed:
        print("FAILED:", flush=True)
        for n, d in failed:
            print(" -", n, d, flush=True)
        sys.exit(1)


asyncio.run(main())
