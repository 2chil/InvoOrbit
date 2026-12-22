# InvoOrbit — Local Invoice, Quote, Receipt & Purchase Order Generator

**Live:** https://invoorbit.runlocaltools.com/ (GitHub Pages, `main` branch root, custom domain via `CNAME`)

InvoOrbit is a free, static web tool that creates invoices, quotes, receipts and purchase orders entirely in the browser. Everything — calculations, preview, PDF generation — runs on the user's device. No upload, no account, no watermark. Page-visit analytics (Google Analytics 4 + Consent Mode v2) run only after the visitor accepts cookies.

## Features (free)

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
- **Long-tail guides** — `free-invoice-generator.html`, `estimate-to-invoice.html`, `korean-invoice-generator.html`, `japanese-invoice-generator.html`.
- **Footer cross-links** to the RunLocalTools hub and the 7 sibling tools on every page.

## InvoOrbit Pro — $9 one-time (Gumroad lifetime license)

- Product: https://2chil.gumroad.com/l/invoorbit-pro (`InvoOrbit Pro — Lifetime License`)
- **Batch invoices** — one client name per line → one PDF per client (number increments) → single `invoorbit-batch.zip` with `manifest.json` (up to 50 clients per run).
- **Client address book** — saved in `localStorage` (`invoorbit_clients`); free plan keeps 1 client, Pro unlimited.
- **Recurring templates** — items, discount, tax, payment details, notes and accent color (`invoorbit_templates`); free 1, Pro unlimited.
- **License modal** — key verified against `https://api.gumroad.com/v2/licenses/verify` with the product ID, stored in `localStorage` (`invoorbit_pro_license`), re-validated every 7 days, refunded / chargebacked / disputed / other-product keys rejected, Deactivate removes it.
- Free core stays free and unlimited: unlimited PDFs, no watermark, all four document types and country presets.

## Analytics & privacy

- Google Analytics 4 measurement ID `G-NH58LG9YX4`, Consent Mode v2 (analytics/ad storage denied by default), cookie banner `assets/consent.js` (`invoorbit_consent`), footer "Cookie settings".
- Events: `invoice_generated`, `pdf_downloaded`, `quote_converted`, `pro_cta_click` (registered as GA4 key events), plus `pro_activate`, `pro_gate_click`, `batch_zip_downloaded`, `client_saved`, `template_saved`, `receipt_created`.
- No invoice content, client name, amount or license key is ever sent in an event. See `privacy.html#cookies`.

## Files

```
index.html                  Main app + landing page (5 languages)
faq.html / about.html / privacy.html / 404.html
free-invoice-generator.html / estimate-to-invoice.html
korean-invoice-generator.html / japanese-invoice-generator.html
robots.txt / sitemap.xml (8 URLs) / .nojekyll / CNAME
THIRD_PARTY_LICENSES.md
assets/app.js               App logic: state, calculations, preview, PDF, JSON backup, Pro/Gumroad, clients, templates, batch ZIP, GA events
assets/consent.js           Cookie consent banner (Consent Mode v2)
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
python3 tests/test_live.py    # live E2E against invoorbit.runlocaltools.com
```

The tests verify: all four document types, quote → invoice conversion, Korean/Japanese/English PDF text and amount extraction with PyMuPDF, EU reverse charge, discount/tax/paid math, logo embedding, JSON backup round-trip, watermark absence, consent banner + Consent Mode v2 dataLayer, GA4 events, Pro license activation/deactivation (mocked Gumroad), saved clients/templates gates, batch ZIP contents, zero document uploads, zero console/page errors, 5-language UI, mobile layout (390 px) without horizontal overflow, and static page metadata/JSON-LD/sitemap.

## Privacy

Invoice data is never uploaded. The site loads its own static files; Google Analytics 4 runs only with consent (Consent Mode v2 default denied) and Gumroad is contacted only when a Pro license is activated. `localStorage` holds only the consent choice, Pro license, saved clients and templates. See `privacy.html`.

## License

Site code is provided for the RunLocalTools project. Third-party components: pdf-lib (MIT), @pdf-lib/fontkit (MIT), NanumGothic (OFL 1.1), M PLUS 1p (OFL 1.1). See `THIRD_PARTY_LICENSES.md`.
