#!/usr/bin/env python3
"""Live E2E test for InvoOrbit on GitHub Pages / invoorbit.runlocaltools.com.

Runs the real UI against https://invoorbit.runlocaltools.com/ in headless Chromium:
  * legacy redirects (runlocaltools.com/InvoOrbit/ and 2chil.github.io/InvoOrbit/) → 301 https://invoorbit.runlocaltools.com/
  * static pages / robots / sitemap (9 URLs) / JSON-LD / 404 / long-tail pages
  * Consent Mode v2 dataLayer, cookie banner (Decline/Accept), footer Cookie settings
  * initial English invoice preview + live totals edit, quote → invoice conversion, EU reverse charge
  * Korean / Japanese / English PDF downloads re-parsed with PyMuPDF (text, Korean/Japanese,
    exact amounts, embedded font, A4, no watermark)
  * logo upload + JSON backup download
  * GA4 events in dataLayer (pdf_downloaded, invoice_generated, quote_converted, pro_cta_click, pro_activate)
  * Pro gates, Gumroad license activation (mocked verify) / persistence / deactivate, saved clients,
    templates, batch ZIP (3 PDFs + manifest.json)
  * network audit: only GET to the site + GA (stubbed) + Gumroad (stubbed) — no document upload
  * zero console / page / request errors
  * mobile 390px: tabs, no horizontal overflow, PDF download

Run:
    FONTCONFIG_FILE=/workspace/work/ocr-tool/tests_dev/fonts.conf \
    LD_LIBRARY_PATH=/workspace/.tmp/sysroot/usr/lib/x86_64-linux-gnu \
    python3 tests/test_live.py
"""
import asyncio
import json
import pathlib
import re
import sys
import urllib.request
import warnings
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import urlparse

warnings.filterwarnings("ignore")
import fitz
from playwright.async_api import async_playwright

BASE = "https://invoorbit.runlocaltools.com/"
SITE = pathlib.Path(__file__).resolve().parent.parent
FIX = SITE / "tests" / "fixtures"
SHOTS = SITE.parent / "screenshots"
OUT = SITE.parent / "test-output"
SHOTS.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

GA_ID = "G-NH58LG9YX4"
GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"
GUMROAD_PRODUCT_URL = "https://2chil.gumroad.com/l/invoorbit-pro"
GUMROAD_PRODUCT_PAGE = "https://2chil.gumroad.com/**"
PRO_ID = "lBt8ys5NVUgj_ndYn4yacg=="
SITE_HOST = "invoorbit.runlocaltools.com"
GA_HOSTS = {"www.googletagmanager.com", "www.google-analytics.com", "region1.google-analytics.com", "analytics.google.com"}
results = []
BUCKET = {"requests": [], "page_errors": [], "console_errors": [], "failed": [], "sensitive": []}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)
    return ok


def compact(t):
    return re.sub(r"\s+", "", t or "")


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 InvoOrbitLiveTest"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception:
        return 0, b""


def is_ga_host(host):
    host = (host or "").lower()
    return host in GA_HOSTS or host.endswith(".google-analytics.com") or host == "googletagmanager.com"


async def stub_ga(context):
    async def handler(route):
        if "googletagmanager.com" in route.request.url:
            await route.fulfill(status=200, content_type="application/javascript", body="/* GA stub for live test audit */")
        else:
            await route.fulfill(status=204, content_type="text/plain", body="")
    await context.route("https://www.googletagmanager.com/**", handler)
    await context.route("https://*.google-analytics.com/**", handler)
    await context.route("https://*.analytics.google.com/**", handler)


def attach_audit(page):
    def on_request(req):
        BUCKET["requests"].append({"method": req.method, "url": req.url, "body": req.post_data})
        low = req.url.lower()
        for token in ("acmecorp", "backuptest", "brandidentity", "노스윈드", "株式会社アクメ", "clientone"):
            if token in low:
                BUCKET["sensitive"].append(req.url)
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
        BUCKET["console_errors"].append(m.text)
    page.on("request", on_request)
    page.on("pageerror", lambda e: BUCKET["page_errors"].append(str(e)))
    page.on("console", on_console)
    page.on("requestfailed", lambda r: BUCKET["failed"].append(f"{r.method} {r.url}"))


async def choose_consent(page, value):
    await page.wait_for_selector("#cookie-banner.is-open", timeout=8000)
    await page.click(f'#cookie-banner [data-consent-choice="{value}"]')
    await page.wait_for_timeout(350)


async def download_file(page, selector, dest_path, timeout=120000):
    async with page.expect_download(timeout=timeout) as info:
        await page.click(selector)
    dl = await info.value
    await dl.save_as(str(dest_path))
    return dl.suggested_filename, dest_path.stat().st_size


async def tcontent(page, selector):
    return (await page.text_content(selector)) or ""


def ga_events_expr():
    return "window.dataLayer.filter(a => a[0] === 'event').map(a => ({name: a[1], params: a[2] || {}}))"


def open_pdf(path):
    doc = fitz.open(str(path))
    pages = []
    for pg in doc:
        t = pg.get_text()
        pages.append({"text": t, "compact": compact(t), "fonts": [f[3] for f in pg.get_fonts(full=True)],
                      "images": pg.get_images(full=True), "drawings": len(pg.get_drawings()),
                      "rect": (round(pg.rect.width, 2), round(pg.rect.height, 2))})
    meta = doc.metadata
    count = doc.page_count
    doc.close()
    return {"pages": pages, "meta": meta, "count": count}


def full_compact(info):
    return "".join(p["compact"] for p in info["pages"])


def full_text(info):
    return "\n".join(p["text"] for p in info["pages"])


def no_watermark(label, info):
    t = full_text(info).lower()
    bad = [w for w in ("invoorbit", "watermark", "generated by", "generated with", "free version") if w in t]
    check(f"{label}: PDF has no watermark or branding text", not bad, str(bad))


def static_live_checks():
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    for legacy, label in [("https://2chil.github.io/InvoOrbit/", "2chil.github.io/InvoOrbit/"),
                          ("https://runlocaltools.com/InvoOrbit/", "runlocaltools.com/InvoOrbit/")]:
        req = urllib.request.Request(legacy, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
        try:
            opener.open(req, timeout=20)
            code, loc = 200, ""
        except urllib.error.HTTPError as e:
            code, loc = e.code, e.headers.get("Location", "")
        except Exception as e:  # noqa
            code, loc = 0, str(e)
        ok = code == 301 and (loc or "").rstrip("/") in (BASE.rstrip("/"), "http://invoorbit.runlocaltools.com")
        if label.startswith("runlocaltools.com"):
            ok = ok and (loc or "").startswith("https://")
        check(f"legacy {label} redirects 301 → {BASE}", ok, f"{code} {loc}")

    for f in ["", "faq.html", "about.html", "privacy.html",
              "free-invoice-generator.html", "estimate-to-invoice.html",
              "korean-invoice-generator.html", "japanese-invoice-generator.html", "invoice-simple-alternative.html",
              "robots.txt", "sitemap.xml", "CNAME",
              "THIRD_PARTY_LICENSES.md", "README.md", "assets/app.js", "assets/i18n.js", "assets/consent.js",
              "assets/style.css", "assets/favicon.svg", "assets/og-image.png",
              "assets/vendor/pdf-lib.min.js", "assets/vendor/fontkit.umd.min.js",
              "assets/vendor/fonts/NanumGothic-Regular.ttf", "assets/vendor/fonts/MPLUS1p-Regular.ttf"]:
        code, body = http_get(BASE + f)
        check(f"live static {f or 'index'} → 200", code == 200 and len(body) > 0, str(code))

    code, body = http_get(BASE + "this-page-does-not-exist-xyz")
    txt = body.decode("utf-8", "ignore")
    check("live unknown path → 404 with custom 404 page + GA snippet", code == 404 and "Page not found" in txt and GA_ID in txt, str(code))

    code, cbody = http_get(BASE + "CNAME")
    check("live CNAME served → invoorbit.runlocaltools.com", code == 200 and cbody.decode("utf-8", "ignore").strip() == SITE_HOST, cbody.decode("utf-8", "ignore").strip()[:60])

    _, idx_b = http_get(BASE)
    idx = idx_b.decode("utf-8")
    check("live canonical is measured URL", f'<link rel="canonical" href="{BASE}"' in idx)
    check("live og:url / og:image use measured URL", f'<meta property="og:url" content="{BASE}"' in idx and f'{BASE}assets/og-image.png' in idx)
    check("live home carries GA4 + Consent Mode default denied + consent.js", GA_ID in idx and "gtag('consent', 'default'" in idx and "analytics_storage: 'denied'" in idx and 'src="assets/consent.js"' in idx)
    check("live home has Pro CTA + modal + clients/templates/batch UI", all(k in idx for k in ['id="proBuyBtn"', GUMROAD_PRODUCT_URL, 'id="proModal"', 'id="saveClientBtn"', 'id="saveTemplateBtn"', 'id="batchZipBtn"']))
    check("live home links RunLocalTools hub + 7 sibling tools",
          'href="https://runlocaltools.com/"' in idx and all(s in idx for s in ["snipbg.runlocaltools.com", "textorbit.runlocaltools.com", "signlane.runlocaltools.com", "saveimageas.runlocaltools.com", "gridtosheet.runlocaltools.com", "waveorbit.runlocaltools.com", "upscalenest.runlocaltools.com"]))
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', idx, re.S)
    graph = json.loads(blocks[0])["@graph"]
    types = [x.get("@type") for x in graph]
    check("live JSON-LD WebSite/WebApplication/FAQPage", {"WebSite", "WebApplication", "FAQPage"} <= set(types), str(types))
    check("live WebApplication url matches canonical", [x for x in graph if x.get("@type") == "WebApplication"][0]["url"] == BASE)
    _, sm_b = http_get(BASE + "sitemap.xml")
    sm = ET.fromstring(sm_b)
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [e.text for e in sm.findall(".//s:loc", ns)]
    expected = [BASE, BASE + "free-invoice-generator.html", BASE + "estimate-to-invoice.html",
                BASE + "korean-invoice-generator.html", BASE + "japanese-invoice-generator.html",
                BASE + "invoice-simple-alternative.html",
                BASE + "faq.html", BASE + "about.html", BASE + "privacy.html"]
    check("live sitemap lists the 9 custom-domain URLs", locs == expected, str(locs))
    _, rb = http_get(BASE + "robots.txt")
    check("live robots.txt sitemap URL", f"Sitemap: {BASE}sitemap.xml" in rb.decode("utf-8"))
    _, faq_b = http_get(BASE + "faq.html")
    fjson = json.loads(re.findall(r'<script type="application/ld\+json">(.*?)</script>', faq_b.decode("utf-8"), re.S)[0])
    check("live faq.html FAQPage JSON-LD ≥8 Q&A", fjson.get("@type") == "FAQPage" and len(fjson["mainEntity"]) >= 8)
    _, priv_b = http_get(BASE + "privacy.html")
    priv = priv_b.decode("utf-8")
    check("live privacy #cookies GA4/Consent + Gumroad license statements", 'id="cookies"' in priv and GA_ID in priv and "invoorbit_consent" in priv and "api.gumroad.com" in priv)
    for page_name in ["free-invoice-generator.html", "estimate-to-invoice.html", "korean-invoice-generator.html", "japanese-invoice-generator.html"]:
        code, b = http_get(BASE + page_name)
        h = b.decode("utf-8", "ignore")
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S)
        lt = [x.get("@type") for x in json.loads(blocks[0])["@graph"]] if blocks else []
        check(f"live {page_name}: 200 + canonical + JSON-LD + GA",
              code == 200 and f'<link rel="canonical" href="{BASE}{page_name}"' in h and {"WebPage", "BreadcrumbList", "FAQPage"} <= set(lt) and GA_ID in h, str(lt))


async def main():
    print("== live static checks ==", flush=True)
    static_live_checks()

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--disable-dev-shm-usage"])
        ctx = await browser.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True, locale="en-US")
        await stub_ga(ctx)

        async def handle_verify(route):
            body = route.request.post_data or ""
            if "VALID-KEY-1234" in body:
                await route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "success": True,
                    "purchase": {"email": "buyer@example.com", "product_id": PRO_ID, "refunded": False, "chargebacked": False, "disputed": False},
                }))
            else:
                await route.fulfill(status=404, content_type="application/json", body=json.dumps({"success": False, "message": "That license does not exist for the provided product."}))

        async def handle_shop(route):
            await route.fulfill(status=200, content_type="text/html", body="<html><body>InvoOrbit Pro — $9 (stub)</body></html>")

        await ctx.route(GUMROAD_VERIFY_URL, handle_verify)
        await ctx.route(GUMROAD_PRODUCT_PAGE, handle_shop)

        page = await ctx.new_page()
        attach_audit(page)

        # ---------------- consent + English initial + edit + conversion ----------------
        print("== live en flow + consent == ", flush=True)
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(400)
        dl0 = await page.evaluate("window.dataLayer.map(a => [a[0], a[1], a[2] || {}])")
        check("live dataLayer[0] is consent default denied (Consent Mode v2)",
              bool(dl0) and dl0[0][0] == "consent" and dl0[0][1] == "default" and all(dl0[0][2].get(k) == "denied" for k in ("ad_storage", "ad_user_data", "ad_personalization", "analytics_storage")),
              str(dl0[:1])[:120])
        check("live gtag config G-NH58LG9YX4", any(r[0] == "config" and r[1] == GA_ID for r in dl0))
        check("live cookie banner visible on first visit", await page.is_visible("#cookie-banner") is True)
        await choose_consent(page, "denied")
        check("live Decline stores invoorbit_consent=denied", await page.evaluate("localStorage.getItem('invoorbit_consent')") == "denied")
        check("live footer Cookie settings button injected", await page.evaluate("!!document.querySelector('.site-footer [data-cookie-settings]')") is True)
        check("live en: html lang en, title has InvoOrbit", (await page.get_attribute("html", "lang")) == "en" and "InvoOrbit" in await page.title())
        st = await page.evaluate("window.__invoorbit.getState()")
        check("live en: initial invoice/global/USD", st["docType"] == "invoice" and st["preset"] == "global" and st["meta"]["currency"] == "USD")
        prev = await tcontent(page, "#docPreview")
        for token in ["Acme Corp.", "Invoice No.", "INV-2026-0001", "Subtotal", "Tax (10%)", "$2,220.00", "-$222.00", "$199.80", "$2,197.80"]:
            check(f"live en preview shows {token!r}", token in prev)
        check("live en: no branding in preview", "InvoOrbit" not in prev)
        await page.screenshot(path=str(SHOTS / "live-landing.png"))

        # edit qty -> recalc
        await page.locator(".item-row").nth(0).locator(".item-qty").fill("2")
        prev = await tcontent(page, "#docPreview")
        check("live: qty edit recalculates total $3,385.80", "$3,385.80" in prev and "$3,420.00" in prev)
        await page.click("#sampleBtn")
        check("live: sample restores $2,197.80", "$2,197.80" in await tcontent(page, "#docPreview"))

        # quote -> invoice
        await page.click('.doc-type-btn[data-doctype="quote"]')
        check("live quote: QT-2026-0001 and Convert button visible",
              (await page.input_value("#numberInput")) == "QT-2026-0001" and await page.is_visible("#convertQuoteBtn"))
        await page.click("#convertQuoteBtn")
        st = await page.evaluate("window.__invoorbit.getState()")
        check("live quote → invoice: INV-2026-0002 with quote reference",
              st["docType"] == "invoice" and st["meta"]["number"] == "INV-2026-0002" and st["meta"]["ref"] == "QT-2026-0001")
        await page.screenshot(path=str(SHOTS / "live-quote-converted.png"))

        # English PDF
        en_path = OUT / "live-invoice-en.pdf"
        fname, size = await download_file(page, "#downloadBtn", en_path)
        info = open_pdf(en_path)
        ec = full_compact(info)
        check("live en PDF: filename INV-2026-0002.pdf", fname == "INV-2026-0002.pdf", fname)
        for token in ["INVOICE", "InvoiceNo.", "INV-2026-0002", "BILLTO", "AcmeCorp.", "$2,220.00", "-$222.00", "$199.80", "$2,197.80", "QT-2026-0001"]:
            check(f"live en PDF contains {token!r}", token in ec)
        check("live en PDF: small Helvetica PDF", size < 100000 and any("Helvetica" in f for f in info["pages"][0]["fonts"]), f"{size} {info['pages'][0]['fonts']}")
        no_watermark("live en", info)

        # GA4 events after download + conversion
        evs = await page.evaluate(ga_events_expr())
        names = [e["name"] for e in evs]
        check("live GA: pdf_downloaded + invoice_generated + quote_converted fired",
              "pdf_downloaded" in names and "invoice_generated" in names and "quote_converted" in names, str(names))
        qc_params = [e for e in evs if e["name"] == "quote_converted"][0]["params"]
        check("live GA: quote_converted sends has_number only, never the document number",
              "number" not in qc_params and qc_params.get("has_number") is True, str(qc_params))

        # EU reverse charge PDF
        await page.select_option("#presetSelect", "eu")
        await page.click("#sampleBtn")
        await page.check("#reverseChargeInput")
        eu_path = OUT / "live-invoice-eu.pdf"
        fname, size = await download_file(page, "#downloadBtn", eu_path)
        info = open_pdf(eu_path)
        uc = full_compact(info)
        for token in ["VAT(reversecharge)", "€0.00", "€1,998.00",
                      "Reversecharge:VATtobeaccountedforbytherecipient(Art.196,CouncilDirective2006/112/EC)."]:
            check(f"live EU reverse-charge PDF contains {token!r}", token in uc)
        no_watermark("live EU", info)

        # Logo + JSON backup (live)
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(300)
        await page.set_input_files("#logoInput", str(FIX / "logo-sample.png"))
        await page.wait_for_timeout(400)
        check("live: logo upload shows preview image", await page.locator("#docPreview .paper-logo").count() == 1)
        await page.fill("#clientName", "Backup Test Co.")
        backup_path = OUT / "live-backup.json"
        fname, size = await download_file(page, "#jsonExportBtn", backup_path)
        data = json.loads(backup_path.read_text("utf-8"))
        check("live: JSON backup contains client + logo", data.get("app") == "InvoOrbit" and data["state"]["client"]["name"] == "Backup Test Co." and data["state"]["logo"]["dataUrl"].startswith("data:image/png;base64,"))
        await page.click("#clearBtn")
        await page.set_input_files("#jsonInput", str(backup_path))
        await page.wait_for_timeout(350)
        check("live: JSON restore returns client + logo", "Backup Test Co." in await tcontent(page, "#docPreview") and await page.locator("#docPreview .paper-logo").count() == 1)
        await page.screenshot(path=str(SHOTS / "live-json-restored.png"))

        # ---------------- Korean ----------------
        print("== live ko flow ==", flush=True)
        await page.goto(BASE + "?lang=ko", wait_until="networkidle")
        await page.wait_for_timeout(400)
        st = await page.evaluate("window.__invoorbit.getState()")
        prev = await tcontent(page, "#docPreview")
        check("live ko: preset kr / KRW / 10%", (await page.get_attribute("html", "lang")) == "ko" and st["preset"] == "kr" and st["meta"]["currency"] == "KRW")
        for token in ["청구서", "공급가액", "부가세 (10%)", "합계금액", "사업자등록번호: 123-45-67890", "₩2,220,000", "-₩222,000", "₩1,998,000", "₩199,800", "₩2,197,800"]:
            check(f"live ko preview shows {token!r}", token in prev)
        await page.screenshot(path=str(SHOTS / "live-ko.png"))
        ko_path = OUT / "live-invoice-ko.pdf"
        fname, size = await download_file(page, "#downloadBtn", ko_path)
        info = open_pdf(ko_path)
        kc = full_compact(info)
        check("live ko PDF: filename + A4 single page", fname == "INV-2026-0001.pdf" and info["count"] == 1 and abs(info["pages"][0]["rect"][0] - 595.28) <= 1, f"{fname} {info['count']} {info['pages'][0]['rect']}")
        for token in ["청구서", "청구번호", "작성일자", "공급받는자", "주식회사에이크미", "노스윈드스튜디오", "대표자:김민수",
                      "사업자등록번호:123-45-67890", "브랜드아이덴티티디자인", "랜딩페이지개발", "소계", "할인", "공급가액",
                      "부가세(10%)", "합계금액", "₩2,220,000", "-₩222,000", "₩1,998,000", "₩199,800", "₩2,197,800"]:
            check(f"live ko PDF contains {token!r}", token in kc)
        check("live ko PDF: NanumGothic embedded, no raster images", any("Nanum" in f for f in info["pages"][0]["fonts"]) and len(info["pages"][0]["images"]) == 0, str(info["pages"][0]["fonts"]))
        no_watermark("live ko", info)

        # ---------------- Japanese ----------------
        print("== live ja flow ==", flush=True)
        await page.goto(BASE + "?lang=ja", wait_until="networkidle")
        await page.wait_for_timeout(400)
        st = await page.evaluate("window.__invoorbit.getState()")
        prev = await tcontent(page, "#docPreview")
        check("live ja: preset jp / JPY / 10%", (await page.get_attribute("html", "lang")) == "ja" and st["preset"] == "jp" and st["meta"]["currency"] == "JPY")
        for token in ["請求書", "登録番号: T1234567890123", "小計", "消費税 (10%)", "合計", "¥294,000", "-¥29,400", "¥26,460", "¥291,060"]:
            check(f"live ja preview shows {token!r}", token in prev)
        await page.screenshot(path=str(SHOTS / "live-ja.png"))
        ja_path = OUT / "live-invoice-ja.pdf"
        fname, size = await download_file(page, "#downloadBtn", ja_path)
        info = open_pdf(ja_path)
        jc = full_compact(info)
        for token in ["請求書", "請求番号", "請求先", "株式会社アクメ", "ノースウィンドデザイン", "代表者:キム・ミンス",
                      "登録番号:T1234567890123", "ブランドアイデンティティデザイン", "ランディングページ開発",
                      "小計", "値引", "消費税(10%)", "合計", "¥294,000", "-¥29,400", "¥26,460", "¥291,060"]:
            check(f"live ja PDF contains {token!r}", token in jc)
        check("live ja PDF: M PLUS 1p embedded", any("MPLUS" in f or "M PLUS" in f for f in info["pages"][0]["fonts"]), str(info["pages"][0]["fonts"]))
        no_watermark("live ja", info)

        # ---------------- Pro license + gates + batch (live) ----------------
        print("== live Pro flow ==", flush=True)
        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(350)
        check("live: Pro free state shown", "Free plan" in await tcontent(page, "#proState"))
        await page.fill("#batchNames", "Client One\nClient Two")
        await page.click("#batchZipBtn")
        await page.wait_for_timeout(250)
        check("live free: batch click opens Pro modal with gate note", await page.is_visible("#proModal") is True and "Batch invoices" in await page.inner_text("#proGateNote"))
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(200)
        check("live free: first saved client stored", await page.evaluate("window.__invoorbit.getClients().length") == 1)
        await page.fill("#clientName", "Beta LLC")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(200)
        check("live free: second saved client gated", await page.is_visible("#proModal") is True and await page.evaluate("window.__invoorbit.getClients().length") == 1)
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        async with ctx.expect_page() as popup_info:
            await page.click("#proBuyBtn")
        popup = await popup_info.value
        await popup.wait_for_load_state("domcontentloaded")
        check("live buy button opens Gumroad product URL (stubbed)", popup.url == GUMROAD_PRODUCT_URL and "InvoOrbit Pro" in await popup.content(), popup.url)
        await popup.close()
        cta = await page.evaluate("window.dataLayer.filter(a => a[0]==='event' && a[1]==='pro_cta_click').map(a => a[2] || {})")
        check("live pro_cta_click {placement: section} fired", any(e.get("placement") == "section" for e in cta), str(cta))

        await page.click("#proActivateBtn")
        await page.wait_for_timeout(200)
        await page.fill("#licenseKeyInput", "INVALID-KEY-0000")
        await page.click("#btnActivate")
        await page.wait_for_function("document.getElementById('licenseStatus').className.includes('is-error')", timeout=10000)
        check("live invalid key → not recognized, nothing stored", "recognized" in (await page.inner_text("#licenseStatus")).lower() and await page.evaluate("localStorage.getItem('invoorbit_pro_license')") is None)
        await page.fill("#licenseKeyInput", "VALID-KEY-1234")
        await page.click("#btnActivate")
        await page.wait_for_function("document.body.classList.contains('pro-active')", timeout=10000)
        check("live valid key unlocks Pro (body.pro-active)", True)
        ls = await page.evaluate("JSON.parse(localStorage.getItem('invoorbit_pro_license') || 'null')")
        check("live license stored (key, productId, email)", bool(ls) and ls.get("key") == "VALID-KEY-1234" and ls.get("productId") == PRO_ID and ls.get("email") == "buyer@example.com", str(ls)[:100])
        check("live proState shows active with masked key", "Pro is active" in await tcontent(page, "#proState") and "VALI…1234" in await tcontent(page, "#proState"))
        act_evs = await page.evaluate("window.dataLayer.filter(a => a[0]==='event' && a[1]==='pro_activate').map(a => a[2] || {})")
        check("live pro_activate fired for invalid + success", [e.get("result") for e in act_evs][-2:] == ["invalid", "success"], str(act_evs))
        await page.screenshot(path=str(SHOTS / "live-pro-active.png"))
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(350)
        check("live Pro persists after reload", await page.evaluate("document.body.classList.contains('pro-active')") is True)
        await page.fill("#clientName", "Beta LLC")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(150)
        await page.fill("#clientName", "Gamma Inc.")
        await page.click("#saveClientBtn")
        await page.wait_for_timeout(200)
        check("live Pro: unlimited saved clients (3 stored)", await page.evaluate("window.__invoorbit.getClients().length") == 3, str(await page.evaluate("window.__invoorbit.getClients().map(c => c.name)")))
        await page.fill("#templateNameInput", "Monthly retainer")
        await page.click("#saveTemplateBtn")
        await page.wait_for_timeout(150)
        await page.fill("#templateNameInput", "Second template")
        await page.click("#saveTemplateBtn")
        await page.wait_for_timeout(150)
        check("live Pro: unlimited templates (2 stored)", await page.evaluate("window.__invoorbit.getTemplates().length") == 2)

        await page.goto(BASE, wait_until="networkidle")
        await page.wait_for_timeout(350)
        await page.fill("#batchNames", "Client One\nClient Two\nClient Three")
        batch_path = OUT / "live-batch.zip"
        fname, size = await download_file(page, "#batchZipBtn", batch_path, timeout=180000)
        check("live batch download filename invoorbit-batch.zip", fname == "invoorbit-batch.zip", fname)
        zf = zipfile.ZipFile(batch_path)
        names_z = sorted(zf.namelist())
        check("live batch ZIP holds 3 PDFs + manifest.json", len(names_z) == 4 and names_z[-1] == "manifest.json" and sum(1 for n in names_z if n.endswith(".pdf")) == 3, str(names_z))
        check("live batch ZIP CRC passes", zf.testzip() is None)
        man = json.loads(zf.read("manifest.json"))
        check("live manifest lists 3 clients", [f.get("client") for f in man.get("files", [])] == ["Client One", "Client Two", "Client Three"])
        batch_pdf = OUT / "live-batch-client-three.pdf"
        batch_pdf.write_bytes(zf.read(names_z[2]))
        binfo = open_pdf(batch_pdf)
        bc = full_compact(binfo)
        check("live batch PDF #3 shows Client Three + invoice content", "ClientThree" in bc and "INVOICE" in bc and "$2,197.80" in bc, bc[:60])
        no_watermark("live batch", binfo)
        await page.wait_for_timeout(200)
        evs = await page.evaluate(ga_events_expr())
        check("live batch_zip_downloaded {count: 3} + invoice_generated {batch} fired",
              any(e["name"] == "batch_zip_downloaded" and e["params"].get("count") == 3 for e in evs) and any(e["name"] == "invoice_generated" and e["params"].get("batch") is True for e in evs),
              str([e["name"] for e in evs][-8:]))

        await page.click("#proActivateBtn")
        await page.wait_for_timeout(200)
        await page.click("#btnDeactivate")
        await page.wait_for_timeout(250)
        check("live Deactivate removes Pro + stored license", await page.evaluate("document.body.classList.contains('pro-active')") is False and await page.evaluate("localStorage.getItem('invoorbit_pro_license')") is None)
        await page.click("#proModalClose")
        await page.wait_for_timeout(100)

        # ---------------- storage / cookies ----------------
        storage = await page.evaluate("({ls: Object.keys(localStorage), ss: Object.keys(sessionStorage).length, cookie: document.cookie})")
        check("live: localStorage holds only invoorbit_* keys", all(k in ("invoorbit_consent", "invoorbit_pro_license", "invoorbit_clients", "invoorbit_templates") for k in storage["ls"]) and "invoorbit_consent" in storage["ls"], str(storage))
        check("live: no sessionStorage/cookies", storage["ss"] == 0 and storage["cookie"] == "" and (await ctx.cookies()) == [], str(storage))

        # ---------------- Consent Accept in a fresh context ----------------
        print("== live consent accept ==", flush=True)
        cctx = await browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-US")
        await stub_ga(cctx)
        cpage = await cctx.new_page()
        await cpage.goto(BASE, wait_until="networkidle")
        await cpage.wait_for_timeout(300)
        check("live fresh: no GA events before consent choice", await cpage.evaluate("window.dataLayer.filter(a => a[0] === 'event').length") == 0)
        await choose_consent(cpage, "granted")
        cst = await cpage.evaluate("({choice: localStorage.getItem('invoorbit_consent'), updates: window.dataLayer.filter(a => a[0] === 'consent' && a[1] === 'update').map(a => a[2])})")
        check("live Accept stores invoorbit_consent=granted + consent update", cst["choice"] == "granted" and cst["updates"] and cst["updates"][-1].get("analytics_storage") == "granted", str(cst)[:120])
        await cpage.reload(wait_until="networkidle")
        await cpage.wait_for_timeout(300)
        order = await cpage.evaluate("window.dataLayer.filter(a => a[0] === 'consent').map(a => [a[1], a[2] && a[2].analytics_storage])")
        check("live reload with granted: default denied → update granted", order[:2] == [["default", "denied"], ["update", "granted"]], str(order[:3]))
        check("live banner stays hidden after reload", await cpage.evaluate("document.getElementById('cookie-banner').hidden") is True)
        await cctx.close()

        # ---------------- Mobile ----------------
        print("== live mobile ==", flush=True)
        mctx = await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                         device_scale_factor=2, accept_downloads=True, locale="en-US")
        await stub_ga(mctx)
        mpage = await mctx.new_page()
        attach_audit(mpage)
        await mpage.goto(BASE + "?lang=ko", wait_until="networkidle")
        await mpage.wait_for_timeout(400)
        check("live mobile: cookie banner visible", await mpage.is_visible("#cookie-banner") is True)
        await choose_consent(mpage, "denied")
        ov = await mpage.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("live mobile: no horizontal overflow", ov <= 1, str(ov))
        check("live mobile: tabs visible, preview hidden on edit", await mpage.is_visible("#tabPreview") and not await mpage.is_visible("#previewPanel"))
        await mpage.click("#tabPreview")
        await mpage.wait_for_timeout(200)
        ov2 = await mpage.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        box = await mpage.locator("#docPreview").bounding_box()
        check("live mobile: preview fits 390px viewport", ov2 <= 1 and bool(box) and box["x"] >= -0.5 and box["x"] + box["width"] <= 390.5, f"{ov2} {box}")
        mname, msize = await download_file(mpage, "#downloadBtnBottom", OUT / "live-mobile-ko.pdf")
        minfo = open_pdf(OUT / "live-mobile-ko.pdf")
        check("live mobile: PDF download keeps Korean", mname == "INV-2026-0001.pdf" and "청구서" in full_compact(minfo) and msize > 100000, f"{mname} {msize}")
        await mpage.screenshot(path=str(SHOTS / "live-mobile-preview.png"))
        await mctx.close()

        # ---------------- Audit ----------------
        print("== audit ==", flush=True)
        reqs = BUCKET["requests"]
        hosts = sorted(set(urlparse(r["url"]).hostname or "" for r in reqs))
        allowed = {SITE_HOST, "api.gumroad.com", "2chil.gumroad.com", "googletagmanager.com"} | GA_HOSTS
        bad_hosts = [h for h in hosts if not (h in allowed or h.endswith(".google-analytics.com"))]
        check("live: only the site, GA (stubbed) and Gumroad (stubbed) contacted", not bad_hosts, str(hosts))
        non_gumroad_methods = sorted(set(r["method"] for r in reqs if (urlparse(r["url"]).hostname or "") != "api.gumroad.com"))
        check("live: every non-Gumroad request is GET (0 document uploads)", non_gumroad_methods == ["GET"], str(non_gumroad_methods))
        bodies = [r["url"] for r in reqs if r["body"]]
        check("live: only the Gumroad license check carried a request body", all((urlparse(u).hostname or "") == "api.gumroad.com" for u in bodies), str(bodies[:3]))
        check("live: no document data in any request URL", not BUCKET["sensitive"], str(BUCKET["sensitive"][:3]))
        urls = " ".join(r["url"] for r in reqs)
        check("live: pdf-lib, fontkit, consent.js and OFL fonts loaded from the site itself",
              "vendor/pdf-lib.min.js" in urls and "vendor/fontkit.umd.min.js" in urls and "assets/consent.js" in urls and "NanumGothic-Regular.ttf" in urls and "MPLUS1p-Regular.ttf" in urls)
        ga_reqs = [r for r in reqs if is_ga_host(urlparse(r["url"]).hostname or "")]
        check("live: GA4 gtag tag requested (stubbed)", any(r["url"] == f"https://www.googletagmanager.com/gtag/js?id={GA_ID}" for r in ga_reqs), str(sorted(set(r["url"] for r in ga_reqs))[:3]))
        check("live: zero page errors", not BUCKET["page_errors"], str(BUCKET["page_errors"][:2]))
        check("live: zero console errors", not BUCKET["console_errors"], str(BUCKET["console_errors"][:2]))
        check("live: zero failed requests", not BUCKET["failed"], str(BUCKET["failed"][:2]))

        await browser.close()

    passed = sum(1 for _, ok, _ in results if ok)
    failed = [(n, d) for n, ok, d in results if not ok]
    print(f"\n=== {passed}/{len(results)} passed ===", flush=True)
    if failed:
        print("FAILED:", flush=True)
        for n, d in failed:
            print(" -", n, d, flush=True)
        sys.exit(1)


asyncio.run(main())
