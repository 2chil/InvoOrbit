# InvoOrbit — Local Invoice, Quote, Receipt & Purchase Order Generator

**Live:** https://runlocaltools.com/InvoOrbit/ (GitHub Pages, `main` branch root)

InvoOrbit is a free, static web tool that creates invoices, quotes, receipts and purchase orders entirely in the browser. Everything — calculations, preview, PDF generation — runs on the user's device. No upload, no account, no watermark, no analytics.

## Features

- **Four document types** — Invoice, Quote, Receipt, Purchase Order — with one-click **Quote → Invoice** conversion (keeps client, items and totals, references the quote, increments the number) and Invoice → Receipt.
- **Automatic calculations** — line total = qty × unit price, subtotal, percentage or fixed discount, tax rate, total, amount paid and balance due. Zero-decimal currencies (JPY, KRW) are rounded correctly.
- **Country tax presets**
  - **Global** — Subtotal / Discount / Tax / Total with any of 16 currencies.
  - **South Korea** — 공급가액 · 부가세 10% · 합계금액, 사업자등록번호 and 대표자 fields, KRW default.
  - **Japan** — 適格請求書 style 請求書 with 登録番号 (T + 13 digits), 小計, 消費税 10% and 合計, JPY default.
  - **European Union** — VAT number field, VAT rate and a reverse-charge option (VAT 0 + EU Directive wording), EUR default.
- **Branding** — local logo upload (PNG/JPG/WebP, converted locally) with aspect-fit placement, six accent colors plus a custom color picker, unique document number (prefix follows document type, ↻ increments), issue/due dates, payment instructions and notes.
- **Live A4 preview** that mirrors the PDF layout exactly (same formatting functions).
- **Clean vector PDF** generated with pdf-lib: A4 (595.28 × 841.89 pt), multi-page with automatic page breaks and page numbers, no watermark and no InvoOrbit branding on the document. Korean text embeds NanumGothic and Japanese text embeds M PLUS 1p (full embed, no subsetting); Latin-only documents use the built-in Helvetica and stay ~10–30 KB.
- **JSON local backup** — save the whole document (including logo and theme) as a JSON file; restore it later on any device.
- **Five-language UI** — English, 한국어, 日本語, Español, Deutsch (`navigator.language` detection + `?lang=` parameter).
- **100% local** — no cookies, no localStorage, no third-party scripts. All assets (pdf-lib, fontkit, fonts) are served from this repository.
- **Pro (planned)** — $9 one-time: batch invoices with ZIP download, recurring templates, client/item address book. Not on sale yet.

## Files

```
index.html                  Main app + landing page (5 languages)
faq.html / about.html / privacy.html / 404.html
robots.txt / sitemap.xml / .nojekyll
THIRD_PARTY_LICENSES.md
assets/app.js               App logic: state, calculations, preview, PDF, JSON backup
assets/i18n.js              UI + document strings (en, ko, ja, es, de)
assets/style.css            Dark theme + white A4 paper preview
assets/favicon.svg, assets/og-image.png
assets/vendor/pdf-lib.min.js        pdf-lib 1.17.1 (MIT)
assets/vendor/fontkit.umd.min.js    @pdf-lib/fontkit 1.1.1 (MIT)
assets/vendor/fonts/NanumGothic-Regular.ttf    (SIL OFL 1.1) + OFL text
assets/vendor/fonts/MPLUS1p-Regular.ttf        (SIL OFL 1.1) + OFL text
tests/e2e.py                Local end-to-end test (Playwright + PyMuPDF)
tests/test_live.py          Live end-to-end test against the deployed site
```

## Run locally

```bash
cd site
python3 -m http.server 8000
# open http://127.0.0.1:8000/?lang=ko
```

## Tests

```bash
cd site
FONTCONFIG_FILE=/workspace/work/ocr-tool/tests_dev/fonts.conf \
LD_LIBRARY_PATH=/workspace/.tmp/sysroot/usr/lib/x86_64-linux-gnu \
python3 tests/e2e.py          # local E2E (static server + headless Chromium + PyMuPDF checks)

FONTCONFIG_FILE=/workspace/work/ocr-tool/tests_dev/fonts.conf \
LD_LIBRARY_PATH=/workspace/.tmp/sysroot/usr/lib/x86_64-linux-gnu \
python3 tests/test_live.py    # live E2E against runlocaltools.com/InvoOrbit/
```

The tests verify: all four document types, quote → invoice conversion, Korean/Japanese/English PDF text and amount extraction with PyMuPDF, EU reverse charge, discount/tax/paid math, logo embedding, JSON backup round-trip, watermark absence, zero network uploads (all GET to the site host), zero console/page errors, 5-language UI, mobile layout (390 px) without horizontal overflow, and static page metadata/JSON-LD/sitemap.

## Privacy

Your data is never uploaded. The site loads only its own static files; there is no backend, no cookie, no localStorage and no external request. See `privacy.html`.

## License

Site code is provided for the RunLocalTools project. Third-party components: pdf-lib (MIT), @pdf-lib/fontkit (MIT), NanumGothic (OFL 1.1), M PLUS 1p (OFL 1.1). See `THIRD_PARTY_LICENSES.md`.
