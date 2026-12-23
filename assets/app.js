/* InvoOrbit — free local invoice, quote, receipt & purchase order generator.
 * Runs 100% in the browser: pdf-lib (MIT) + @pdf-lib/fontkit (MIT) + OFL fonts (NanumGothic, M PLUS 1p).
 * No network uploads, no cookies, no localStorage. */
(function () {
  'use strict';

  var PDFLib = window.PDFLib;
  var fontkit = window.fontkit;
  var PDFDocument = PDFLib.PDFDocument;
  var StandardFonts = PDFLib.StandardFonts;
  var rgb = PDFLib.rgb;
  var I18N = window.I18N;

  var LANGS = ['en', 'ko', 'ja', 'es', 'de'];
  var LOCALES = { en: 'en-US', ko: 'ko-KR', ja: 'ja-JP', es: 'es-ES', de: 'de-DE' };
  var DOC_TYPES = ['invoice', 'quote', 'receipt', 'po'];
  var PREFIX = { invoice: 'INV', quote: 'QT', receipt: 'RC', po: 'PO' };
  var DEFAULT_THEME = '#2563eb';
  var THEMES = ['#2563eb', '#0f766e', '#7c3aed', '#be123c', '#b45309', '#334155'];

  /* Pro (Gumroad lifetime license) + local storage keys + GA4 */
  var GA_ID = 'G-NH58LG9YX4';
  var GUMROAD_PRODUCT_URL = 'https://2chil.gumroad.com/l/invoorbit-pro';
  var GUMROAD_PRODUCT_ID = 'lBt8ys5NVUgj_ndYn4yacg==';
  var GUMROAD_VERIFY_URL = 'https://api.gumroad.com/v2/licenses/verify';
  var PRO_STORAGE_KEY = 'invoorbit_pro_license';
  var CLIENTS_STORAGE_KEY = 'invoorbit_clients';
  var TEMPLATES_STORAGE_KEY = 'invoorbit_templates';
  var FREE_CLIENT_LIMIT = 1;
  var FREE_TEMPLATE_LIMIT = 1;
  var BATCH_MAX = 50;
  var PRO_RECHECK_MS = 7 * 24 * 60 * 60 * 1000;
  var CURRENCIES = [
    { code: 'USD', symbol: '$' }, { code: 'EUR', symbol: '€' }, { code: 'GBP', symbol: '£' },
    { code: 'JPY', symbol: '¥' }, { code: 'KRW', symbol: '₩' }, { code: 'CAD', symbol: 'C$' },
    { code: 'AUD', symbol: 'A$' }, { code: 'INR', symbol: 'INR ' }, { code: 'CNY', symbol: 'CN¥' },
    { code: 'CHF', symbol: 'CHF ' }, { code: 'SGD', symbol: 'S$' }, { code: 'HKD', symbol: 'HK$' },
    { code: 'NZD', symbol: 'NZ$' }, { code: 'SEK', symbol: 'SEK ' }, { code: 'BRL', symbol: 'R$' },
    { code: 'MXN', symbol: 'MX$' }
  ];
  var ZERO_DEC = { JPY: true, KRW: true };
  var PRESETS = {
    global: { currency: 'USD', rate: 10 },
    kr: { currency: 'KRW', rate: 10 },
    jp: { currency: 'JPY', rate: 10 },
    eu: { currency: 'EUR', rate: 20 }
  };
  var PRESET_LABELS = {
    kr: {
      doc_invoice: '청구서', doc_quote: '견적서', doc_receipt: '영수증', doc_po: '발주서',
      to_invoice: '공급받는자', to_quote: '견적 대상', to_receipt: '수령인', to_po: '공급업체',
      meta_number_invoice: '청구번호', meta_number_quote: '견적번호', meta_number_receipt: '영수증 번호', meta_number_po: '발주번호',
      meta_date_invoice: '작성일자', meta_date_quote: '작성일자', meta_date_receipt: '날짜', meta_date_po: '발주일',
      meta_due_invoice: '납부기한', meta_due_quote: '유효기한', meta_due_receipt: '결제 수단', meta_due_po: '납기일',
      meta_ref_invoice: '참조 / PO', meta_ref_quote: '프로젝트', meta_ref_receipt: '원 청구번호', meta_ref_po: '견적번호',
      totals_subtotal: '소계', totals_discount: '할인', totals_taxable: '공급가액', totals_tax_kr: '부가세',
      totals_total: '합계금액', totals_paid: '받은 금액', totals_balance: '잔액',
      reg_kr: '사업자등록번호', rep: '대표자', paid_stamp: '결제완료'
    },
    jp: {
      doc_invoice: '請求書', doc_quote: '見積書', doc_receipt: '領収書', doc_po: '発注書',
      to_invoice: '請求先', to_quote: '見積先', to_receipt: '宛名', to_po: '発注先',
      meta_number_invoice: '請求番号', meta_number_quote: '見積番号', meta_number_receipt: '領収書番号', meta_number_po: '発注番号',
      meta_date_invoice: '請求日', meta_date_quote: '見積日', meta_date_receipt: '発行日', meta_date_po: '発注日',
      meta_due_invoice: '支払期限', meta_due_quote: '有効期限', meta_due_receipt: '支払方法', meta_due_po: '納期',
      meta_ref_invoice: '参照番号', meta_ref_quote: '件名', meta_ref_receipt: '元請求番号', meta_ref_po: '見積番号',
      totals_subtotal: '小計', totals_discount: '値引', totals_taxable: '小計', totals_tax_jp: '消費税',
      totals_total: '合計', totals_paid: 'お支払い済み', totals_balance: '残金',
      reg_jp: '登録番号', rep: '代表者', paid_stamp: '支払済'
    }
  };

  /* ------------------------------------------------------------------ */
  /*  State                                                             */
  /* ------------------------------------------------------------------ */

  var S = null;
  var els = {};
  var pdfBusy = false;
  var toastTimer = null;
  var fontBytesCache = {};
  var pro = { active: false, key: '', email: '', activatedAt: 0, checkedAt: 0 };
  var revalidatedThisLoad = false;
  var savedClients = [];
  var savedTemplates = [];
  var batchBusy = false;

  function num(v) {
    var n = parseFloat(v);
    return isFinite(n) ? n : 0;
  }
  function roundTo(v, dec) {
    var f = Math.pow(10, dec == null ? 2 : dec);
    return Math.round(((Number(v) || 0) + Number.EPSILON) * f) / f;
  }
  function currencyDecimals(code) { return ZERO_DEC[code] ? 0 : 2; }
  function trimNum(n) {
    var v = Number(n) || 0;
    return (Math.round(v * 100) / 100).toString();
  }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function todayISO() {
    var d = new Date();
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }
  function addDaysISO(iso, days) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
    var d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date();
    d.setDate(d.getDate() + days);
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }
  function parseISODate(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
    if (!m) return null;
    return new Date(+m[1], +m[2] - 1, +m[3]);
  }
  function fmtDate(iso) {
    var d = parseISODate(iso);
    if (!d) return '—';
    try {
      return new Intl.DateTimeFormat(LOCALES[S.lang] || 'en-US', { year: 'numeric', month: 'short', day: 'numeric' }).format(d);
    } catch (e) { return iso; }
  }
  function currencySymbol(code) {
    for (var i = 0; i < CURRENCIES.length; i++) if (CURRENCIES[i].code === code) return CURRENCIES[i].symbol;
    return code + ' ';
  }
  function fmtMoney(v, code, dec) {
    code = code || S.meta.currency;
    if (dec == null) dec = currencyDecimals(code);
    var n = Number(v) || 0;
    var neg = n < 0;
    var abs = Math.abs(n);
    var str;
    try { str = abs.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec }); }
    catch (e) { str = abs.toFixed(dec); }
    return (neg ? '-' : '') + currencySymbol(code) + str;
  }
  function fmtQty(q) {
    var n = Number(q) || 0;
    try { return n.toLocaleString('en-US', { maximumFractionDigits: 3 }); }
    catch (e) { return String(n); }
  }

  function L(key) {
    var d = I18N[S.lang] || I18N.en;
    var v = d[key];
    if (v == null) v = I18N.en[key];
    return v == null ? key : v;
  }
  function T(key, vars) {
    var s = L(key);
    if (vars) s = s.replace(/\{(\w+)\}/g, function (m, k) { return vars[k] != null ? String(vars[k]) : m; });
    return s;
  }

  /* GA4 event helper — Consent Mode v2 default is set in <head>; gtag drops
   * storage (cookieless) until the visitor accepts in the consent banner. */
  function track(name, params) {
    try {
      if (typeof window.gtag === 'function') window.gtag('event', name, params || {});
    } catch (e) { /* analytics must never break the tool */ }
  }
  function DL(key) {
    var ov = PRESET_LABELS[S.preset];
    if (ov && ov[key] != null) return ov[key];
    return L(key);
  }
  function getDocLabels() {
    var t = S.docType;
    var rc = S.preset === 'eu' && S.tax.reverseCharge;
    var rateStr = trimNum(S.tax.rate);
    var taxLabel;
    if (rc) taxLabel = DL('totals_vat_rc');
    else if (S.preset === 'kr') taxLabel = DL('totals_tax_kr') + ' (' + rateStr + '%)';
    else if (S.preset === 'jp') taxLabel = DL('totals_tax_jp') + ' (' + rateStr + '%)';
    else if (S.preset === 'eu') taxLabel = DL('totals_vat') + ' (' + rateStr + '%)';
    else taxLabel = DL('totals_tax') + ' (' + rateStr + '%)';
    return {
      title: DL('doc_' + t),
      toLabel: DL('to_' + t),
      numberLabel: DL('meta_number_' + t),
      dateLabel: DL('meta_date_' + t),
      dueLabel: DL('meta_due_' + t),
      refLabel: DL('meta_ref_' + t),
      subtotal: DL('totals_subtotal'),
      discount: DL('totals_discount'),
      taxable: DL('totals_taxable'),
      taxLabel: taxLabel,
      total: DL('totals_total'),
      paid: DL('totals_paid'),
      balance: DL('totals_balance'),
      reg: DL(S.preset === 'global' ? 'reg_general' : 'reg_' + S.preset),
      rep: DL('rep'),
      paidStamp: DL('paid_stamp'),
      rcNote: L('reverse_charge_note')
    };
  }

  /* ------------------------------------------------------------------ */
  /*  Sample data                                                       */
  /* ------------------------------------------------------------------ */

  function makeSample(preset, docType) {
    var year = new Date().getFullYear();
    var issue = todayISO();
    var due = addDaysISO(issue, docType === 'quote' ? 30 : 14);
    var number = PREFIX[docType] + '-' + year + '-0001';
    var meta = { number: number, issueDate: issue, dueDate: due, ref: '', paymentMethod: '', currency: PRESETS[preset].currency };
    var rate = PRESETS[preset].rate;

    if (preset === 'kr') {
      return {
        business: {
          name: '노스윈드 스튜디오', rep: '김민수', regNo: '123-45-67890', email: 'hello@northwind.example',
          phone: '02-555-0134', address: '서울특별시 강남구 테헤란로 123, 4층', website: 'northwind.example'
        },
        client: {
          name: '주식회사 에이크미', contact: '박지연', regNo: '987-65-43210', email: 'billing@acme.example',
          phone: '02-555-0199', address: '서울특별시 마포구 월드컵북로 45'
        },
        items: [
          { desc: '브랜드 아이덴티티 디자인', qty: 1, price: 1200000 },
          { desc: '랜딩 페이지 개발', qty: 12, price: 85000 }
        ],
        discount: { mode: 'percent', value: 10 },
        tax: { rate: rate, reverseCharge: false },
        meta: meta,
        paid: 0,
        payment: '하나은행 123-456789-01-234 (예금주: 노스윈드 스튜디오)',
        notes: '감사합니다. 입금 시 청구번호를 기재해 주세요.'
      };
    }
    if (preset === 'jp') {
      return {
        business: {
          name: 'ノースウィンドデザイン', rep: 'キム・ミンス', regNo: 'T1234567890123', email: 'hello@northwind.example',
          phone: '03-5555-0134', address: '東京都渋谷区神南1-2-3 4F', website: 'northwind.example'
        },
        client: {
          name: '株式会社アクメ', contact: '佐藤 健', regNo: 'T9876543210987', email: 'billing@acme.example',
          phone: '03-5555-0199', address: '東京都港区六本木4-5-6'
        },
        items: [
          { desc: 'ブランドアイデンティティデザイン', qty: 1, price: 150000 },
          { desc: 'ランディングページ開発', qty: 12, price: 12000 }
        ],
        discount: { mode: 'percent', value: 10 },
        tax: { rate: rate, reverseCharge: false },
        meta: meta,
        paid: 0,
        payment: 'みずほ銀行 渋谷支店 普通 1234567 (口座名義: ノースウィンドデザイン)',
        notes: 'お振込みの際は請求番号をご記入ください。'
      };
    }
    if (preset === 'eu') {
      return {
        business: {
          name: 'Northwind Design Studio', rep: 'Alex Kim', regNo: 'DE123456789', email: 'hello@northwind.example',
          phone: '+49 30 555 0134', address: 'Friedrichstraße 123, 10117 Berlin, Germany', website: 'northwind.example'
        },
        client: {
          name: 'Acme GmbH', contact: 'Jordan Lee', regNo: 'DE987654321', email: 'billing@acme.example',
          phone: '+49 30 555 0199', address: 'Friedrichstraße 200, 10117 Berlin, Germany'
        },
        items: [
          { desc: 'Brand identity design', qty: 1, price: 1200 },
          { desc: 'Landing page development', qty: 12, price: 85 }
        ],
        discount: { mode: 'percent', value: 10 },
        tax: { rate: rate, reverseCharge: false },
        meta: meta,
        paid: 0,
        payment: 'Bank transfer — Northwind Design Studio · IBAN DE89 3704 0044 0532 0130 00',
        notes: 'Thank you for your business. Please reference the invoice number with your payment.'
      };
    }
    return {
      business: {
        name: 'Northwind Design Studio', rep: 'Alex Kim', regNo: 'TAX-ID 12-3456789', email: 'hello@northwind.example',
        phone: '+1 415 555 0134', address: '500 Market Street, San Francisco, CA 94105', website: 'northwind.example'
      },
      client: {
        name: 'Acme Corp.', contact: 'Jordan Lee', regNo: 'TAX-ID 98-7654321', email: 'billing@acme.example',
        phone: '+1 415 555 0199', address: '1 Market Plaza, San Francisco, CA 94105'
      },
      items: [
        { desc: 'Brand identity design', qty: 1, price: 1200 },
        { desc: 'Landing page development', qty: 12, price: 85 }
      ],
      discount: { mode: 'percent', value: 10 },
      tax: { rate: rate, reverseCharge: false },
      meta: meta,
      paid: 0,
      payment: 'Bank transfer — Northwind Design Studio · Account 123-456789-01',
      notes: 'Thank you for your business. Please reference the invoice number with your payment.'
    };
  }

  function emptyBusiness() { return { name: '', rep: '', regNo: '', email: '', phone: '', address: '', website: '' }; }
  function emptyClient() { return { name: '', contact: '', regNo: '', email: '', phone: '', address: '' }; }
  function defaultMeta() {
    return { number: '', issueDate: todayISO(), dueDate: addDaysISO(todayISO(), 14), ref: '', paymentMethod: '', currency: 'USD' };
  }

  function detectLang() {
    try {
      var q = new URLSearchParams(location.search).get('lang');
      if (q && LANGS.indexOf(q.toLowerCase()) >= 0) return q.toLowerCase();
    } catch (e) { /* ignore */ }
    var n = (navigator.language || 'en').slice(0, 2).toLowerCase();
    return LANGS.indexOf(n) >= 0 ? n : 'en';
  }

  function initState() {
    var lang = detectLang();
    var preset = lang === 'ko' ? 'kr' : (lang === 'ja' ? 'jp' : 'global');
    var sample = makeSample(preset, 'invoice');
    S = {
      lang: lang,
      docType: 'invoice',
      preset: preset,
      theme: DEFAULT_THEME,
      logo: null,
      business: sample.business,
      client: sample.client,
      meta: sample.meta,
      items: sample.items,
      discount: sample.discount,
      tax: sample.tax,
      paid: 0,
      payment: sample.payment,
      notes: sample.notes
    };
  }

  /* ------------------------------------------------------------------ */
  /*  Calculations                                                      */
  /* ------------------------------------------------------------------ */

  function computeDoc() {
    var dec = currencyDecimals(S.meta.currency);
    var lines = S.items.map(function (it) {
      var qty = num(it.qty);
      var price = num(it.price);
      return { desc: it.desc || '', qty: qty, price: price, amount: roundTo(qty * price, dec) };
    });
    var subtotal = roundTo(lines.reduce(function (s, l) { return s + l.amount; }, 0), dec);
    var dv = num(S.discount.value);
    var discountAmount = 0;
    if (S.discount.mode === 'percent') discountAmount = roundTo(subtotal * Math.min(Math.max(dv, 0), 100) / 100, dec);
    else if (S.discount.mode === 'amount') discountAmount = roundTo(Math.min(Math.max(dv, 0), subtotal), dec);
    var base = roundTo(Math.max(subtotal - discountAmount, 0), dec);
    var rc = S.preset === 'eu' && !!S.tax.reverseCharge;
    var rate = rc ? 0 : Math.min(Math.max(num(S.tax.rate), 0), 100);
    var tax = roundTo(base * rate / 100, dec);
    var total = roundTo(base + tax, dec);
    var paid = 0;
    if (S.docType === 'invoice' || S.docType === 'quote') paid = roundTo(Math.min(Math.max(num(S.paid), 0), total), dec);
    var balance = roundTo(total - paid, dec);
    var labels = getDocLabels();
    var fullyPaid = S.docType === 'invoice' && total > 0 && balance <= 0;
    return {
      lines: lines, subtotal: subtotal, discountAmount: discountAmount, base: base, tax: tax,
      total: total, paid: paid, balance: balance, labels: labels, rate: rate, rc: rc,
      fullyPaid: fullyPaid, dec: dec
    };
  }

  function totalsRows(doc) {
    var rows = [];
    var p = S.preset;
    if (p === 'kr') {
      if (doc.discountAmount > 0) {
        rows.push({ label: doc.labels.subtotal, value: doc.subtotal, kind: 'normal' });
        rows.push({ label: doc.labels.discount, value: -doc.discountAmount, kind: 'normal' });
      }
      rows.push({ label: doc.labels.taxable, value: doc.base, kind: 'normal' });
      rows.push({ label: doc.labels.taxLabel, value: doc.tax, kind: 'normal' });
    } else if (p === 'jp') {
      rows.push({ label: doc.labels.subtotal, value: doc.subtotal, kind: 'normal' });
      if (doc.discountAmount > 0) rows.push({ label: doc.labels.discount, value: -doc.discountAmount, kind: 'normal' });
      rows.push({ label: doc.labels.taxLabel, value: doc.tax, kind: 'normal' });
    } else {
      rows.push({ label: doc.labels.subtotal, value: doc.subtotal, kind: 'normal' });
      if (doc.discountAmount > 0) rows.push({ label: doc.labels.discount, value: -doc.discountAmount, kind: 'normal' });
      rows.push({ label: doc.labels.taxLabel, value: doc.tax, kind: 'normal' });
    }
    rows.push({ label: doc.labels.total, value: doc.total, kind: 'major' });
    if (S.docType !== 'receipt' && doc.paid > 0) {
      rows.push({ label: doc.labels.paid, value: -doc.paid, kind: 'normal' });
      rows.push({ label: doc.labels.balance, value: doc.balance, kind: 'major' });
    }
    return rows;
  }

  function businessDetailLines(doc) {
    var b = S.business, lines = [];
    if (b.rep) lines.push(doc.labels.rep + ': ' + b.rep);
    if (b.regNo) lines.push(doc.labels.reg + ': ' + b.regNo);
    if (b.email || b.phone) lines.push([b.email, b.phone].filter(Boolean).join(' · '));
    if (b.address) lines.push(b.address);
    if (b.website) lines.push(b.website);
    return lines;
  }
  function clientDetailLines(doc) {
    var c = S.client, lines = [];
    if (c.contact) lines.push(c.contact);
    if (c.regNo) lines.push(doc.labels.reg + ': ' + c.regNo);
    if (c.email || c.phone) lines.push([c.email, c.phone].filter(Boolean).join(' · '));
    if (c.address) lines.push(c.address);
    return lines;
  }

  /* ------------------------------------------------------------------ */
  /*  Live preview (HTML)                                               */
  /* ------------------------------------------------------------------ */

  function div(cls, text) {
    var d = document.createElement('div');
    if (cls) d.className = cls;
    if (text != null) d.textContent = text;
    return d;
  }
  function spanEl(cls, text) {
    var s = document.createElement('span');
    if (cls) s.className = cls;
    if (text != null) s.textContent = text;
    return s;
  }

  function renderPreview() {
    var doc = computeDoc();
    var paper = els.docPreview;
    if (!paper) return;

    // update line amounts in the form
    var rowEls = els.itemsList.querySelectorAll('.item-row');
    for (var r = 0; r < rowEls.length; r++) {
      var amtEl = rowEls[r].querySelector('.item-amount');
      if (amtEl && doc.lines[r]) amtEl.textContent = fmtMoney(doc.lines[r].amount);
    }

    paper.textContent = '';
    paper.style.setProperty('--doc-accent', S.theme);
    var lab = doc.labels;

    paper.appendChild(div('paper-accent'));

    // Header
    var head = div('paper-head');
    var biz = div('paper-biz');
    if (S.logo && S.logo.dataUrl) {
      var img = document.createElement('img');
      img.className = 'paper-logo';
      img.src = S.logo.dataUrl;
      img.alt = 'logo';
      biz.appendChild(img);
    }
    var bizText = div('');
    bizText.style.minWidth = '0';
    bizText.appendChild(div('paper-bizname', S.business.name || ' '));
    businessDetailLines(doc).forEach(function (line) { bizText.appendChild(div('paper-bizline', line)); });
    biz.appendChild(bizText);
    head.appendChild(biz);

    var right = div('paper-titleright');
    right.appendChild(div('paper-title', lab.title));
    right.appendChild(div('paper-docnumber', S.meta.number || ''));
    head.appendChild(right);
    paper.appendChild(head);

    // Client + meta
    var grid = div('paper-meta-grid');
    var clientBlock = div('');
    clientBlock.appendChild(div('paper-label', lab.toLabel));
    clientBlock.appendChild(div('paper-client-name', S.client.name || '—'));
    clientDetailLines(doc).forEach(function (line) { clientBlock.appendChild(div('paper-line', line)); });
    grid.appendChild(clientBlock);

    var meta = div('paper-meta-rows');
    function metaRow(k, v) {
      var row = div('paper-meta-row');
      row.appendChild(spanEl('', k));
      row.appendChild(spanEl('', v));
      return row;
    }
    meta.appendChild(metaRow(lab.numberLabel, S.meta.number || '—'));
    meta.appendChild(metaRow(lab.dateLabel, fmtDate(S.meta.issueDate)));
    if (S.docType === 'receipt') meta.appendChild(metaRow(lab.dueLabel, S.meta.paymentMethod || '—'));
    else meta.appendChild(metaRow(lab.dueLabel, fmtDate(S.meta.dueDate)));
    if (S.meta.ref) meta.appendChild(metaRow(lab.refLabel, S.meta.ref));
    grid.appendChild(meta);
    paper.appendChild(grid);

    // Items table
    var table = document.createElement('table');
    table.className = 'paper-table';
    var colgroup = document.createElement('colgroup');
    ['c-desc', 'c-qty', 'c-unit', 'c-amt'].forEach(function (c) {
      var col = document.createElement('col'); col.className = c; colgroup.appendChild(col);
    });
    table.appendChild(colgroup);
    var thead = document.createElement('thead');
    var htr = document.createElement('tr');
    [['col_desc', ''], ['col_qty', 'num'], ['col_unit', 'num'], ['col_amount', 'num']].forEach(function (pair) {
      var th = document.createElement('th');
      if (pair[1]) th.className = pair[1];
      th.textContent = L(pair[0]);
      htr.appendChild(th);
    });
    thead.appendChild(htr);
    table.appendChild(thead);
    var tbody = document.createElement('tbody');
    doc.lines.forEach(function (ln) {
      var tr = document.createElement('tr');
      var td1 = document.createElement('td'); td1.textContent = ln.desc || ' ';
      var td2 = document.createElement('td'); td2.className = 'num'; td2.textContent = fmtQty(ln.qty);
      var td3 = document.createElement('td'); td3.className = 'num'; td3.textContent = fmtMoney(ln.price);
      var td4 = document.createElement('td'); td4.className = 'num'; td4.textContent = fmtMoney(ln.amount);
      tr.appendChild(td1); tr.appendChild(td2); tr.appendChild(td3); tr.appendChild(td4);
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    paper.appendChild(table);

    // Totals
    var totals = div('paper-totals');
    totalsRows(doc).forEach(function (row) {
      var rEl = div('paper-total-row' + (row.kind === 'major' ? ' major' : ''));
      rEl.appendChild(spanEl('', row.label));
      rEl.appendChild(spanEl('', fmtMoney(row.value)));
      totals.appendChild(rEl);
    });
    paper.appendChild(totals);

    // Payment & notes
    var notesText = [S.notes, doc.rc ? lab.rcNote : ''].filter(Boolean).join('\n');
    if (S.payment || notesText) {
      var ng = div('paper-notes-grid');
      if (S.payment) {
        var pb = div('paper-notes-block');
        pb.appendChild(document.createElement('h4')).textContent = L('payment_label');
        var pp = document.createElement('p'); pp.textContent = S.payment; pb.appendChild(pp);
        ng.appendChild(pb);
      }
      if (notesText) {
        var nb = div('paper-notes-block');
        nb.appendChild(document.createElement('h4')).textContent = L('notes_label');
        var np = document.createElement('p'); np.textContent = notesText; nb.appendChild(np);
        ng.appendChild(nb);
      }
      paper.appendChild(ng);
    }

    // Paid stamp
    if (doc.fullyPaid) paper.appendChild(div('paper-stamp', lab.paidStamp));
  }

  /* ------------------------------------------------------------------ */
  /*  PDF generation (pdf-lib, vector, A4)                              */
  /* ------------------------------------------------------------------ */

  var PAGE_W = 595.28, PAGE_H = 841.89, MARGIN = 48, CONTENT_W = PAGE_W - MARGIN * 2;
  var HANGUL_RE = /[\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF]/;
  var KANA_RE = /[\u3040-\u30FF\u31F0-\u31FF]/;
  var CJK_RE = /[\u2E80-\u9FFF\uF900-\uFAFF]/;
  var CP1252_EXTRA = '€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ';

  function isWinAnsiSafe(text) {
    for (var i = 0; i < text.length; i++) {
      var ch = text[i];
      var c = ch.charCodeAt(0);
      if (c === 10 || c === 13) continue;
      if (c >= 0x20 && c <= 0x7E) continue;
      if (c >= 0xA0 && c <= 0xFF) continue;
      if (CP1252_EXTRA.indexOf(ch) >= 0) continue;
      return false;
    }
    return true;
  }
  function isAsciiOnly(text) { return /^[\x20-\x7E]*$/.test(String(text || '')); }

  function collectAllText(doc) {
    var parts = [];
    var b = S.business, c = S.client;
    parts.push(b.name, b.rep, b.regNo, b.email, b.phone, b.address, b.website);
    parts.push(c.name, c.contact, c.regNo, c.email, c.phone, c.address);
    parts.push(S.meta.number, S.meta.ref, S.meta.paymentMethod, S.payment, S.notes);
    doc.lines.forEach(function (l) { parts.push(l.desc); });
    parts.push(doc.labels.title, doc.labels.toLabel, doc.labels.numberLabel, doc.labels.dateLabel, doc.labels.dueLabel,
      doc.labels.refLabel, doc.labels.subtotal, doc.labels.discount, doc.labels.taxable, doc.labels.taxLabel,
      doc.labels.total, doc.labels.paid, doc.labels.balance, doc.labels.reg, doc.labels.rep, doc.labels.paidStamp);
    parts.push(L('col_desc'), L('col_qty'), L('col_unit'), L('col_amount'), L('payment_label'), L('notes_label'));
    if (doc.rc) parts.push(doc.labels.rcNote);
    parts.push(fmtDate(S.meta.issueDate), fmtDate(S.meta.dueDate));
    parts.push(fmtMoney(doc.subtotal), fmtMoney(doc.tax), fmtMoney(doc.total), fmtMoney(doc.paid), fmtMoney(doc.balance));
    return parts.filter(function (x) { return x != null; }).join('\n');
  }

  function pickFontChoice(text) {
    if (HANGUL_RE.test(text)) return 'nanum';
    if (KANA_RE.test(text) || CJK_RE.test(text)) return 'mplus';
    if (!isWinAnsiSafe(text)) return 'mplus';
    return 'helvetica';
  }

  function fetchFontBytes(key) {
    if (fontBytesCache[key]) return Promise.resolve(fontBytesCache[key]);
    var url = key === 'nanum' ? 'assets/vendor/fonts/NanumGothic-Regular.ttf' : 'assets/vendor/fonts/MPLUS1p-Regular.ttf';
    return fetch(url).then(function (res) {
      if (!res.ok) throw new Error('font fetch failed: ' + res.status);
      return res.arrayBuffer();
    }).then(function (buf) {
      fontBytesCache[key] = new Uint8Array(buf);
      return fontBytesCache[key];
    });
  }

  function hexToRgb(hex) {
    var m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    var v = m ? parseInt(m[1], 16) : 0x2563eb;
    return rgb(((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255, (v & 255) / 255);
  }

  function dataUrlToBytes(dataUrl) {
    var idx = dataUrl.indexOf(',');
    var b64 = dataUrl.slice(idx + 1);
    var bin = atob(b64);
    var len = bin.length;
    var bytes = new Uint8Array(len);
    for (var i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  function safeFileName(name) {
    var s = String(name || '').replace(/[\\/:*?"<>|]+/g, '_').replace(/\s+/g, '_').replace(/^_+|_+$/g, '');
    return s || 'document';
  }

  async function buildPdf() {
    var doc = computeDoc();
    var lab = doc.labels;
    var pdfDoc = await PDFDocument.create();
    pdfDoc.registerFontkit(fontkit);

    var allText = collectAllText(doc);
    var choice = pickFontChoice(allText);
    var font, boldFont, cjk = false;
    if (choice === 'helvetica') {
      font = await pdfDoc.embedFont(StandardFonts.Helvetica);
      boldFont = await pdfDoc.embedFont(StandardFonts.HelveticaBold);
    } else {
      var bytes = await fetchFontBytes(choice);
      font = await pdfDoc.embedFont(bytes, { subset: false });
      boldFont = font;
      cjk = true;
    }

    var theme = hexToRgb(S.theme);
    var ink = rgb(0.07, 0.094, 0.153);
    var slate = rgb(0.392, 0.455, 0.545);
    var lineCol = rgb(0.886, 0.91, 0.941);
    var altRow = rgb(0.973, 0.98, 0.988);
    var white = rgb(1, 1, 1);

    function tw(f, str, size) { return f.widthOfTextAtSize(str, size); }
    function drawText(page, str, x, y, o) {
      if (str == null || str === '') return 0;
      page.drawText(String(str), { x: x, y: y, size: o.size, font: o.font, color: o.color });
      return tw(o.font, String(str), o.size);
    }
    function drawRight(page, str, rightX, y, o) {
      var s = String(str == null ? '' : str);
      if (!s) return 0;
      var w = tw(o.font, s, o.size);
      page.drawText(s, { x: rightX - w, y: y, size: o.size, font: o.font, color: o.color });
      return w;
    }
    function drawCenter(page, str, centerX, y, o) {
      var s = String(str);
      var w = tw(o.font, s, o.size);
      page.drawText(s, { x: centerX - w / 2, y: y, size: o.size, font: o.font, color: o.color });
      return w;
    }
    function wrapText(f, text, size, maxWidth) {
      var out = [];
      var paras = String(text == null ? '' : text).split(/\r?\n/);
      for (var p = 0; p < paras.length; p++) {
        var para = paras[p];
        if (para === '') { out.push(''); continue; }
        var line = '';
        for (var i = 0; i < para.length; i++) {
          var ch = para[i];
          var test = line + ch;
          if (line === '' || tw(f, test, size) <= maxWidth) { line = test; continue; }
          var lastSpace = line.lastIndexOf(' ');
          var latinWord = /[A-Za-z0-9]/.test(ch);
          if (lastSpace > 0 && latinWord) {
            out.push(line.slice(0, lastSpace));
            line = line.slice(lastSpace + 1) + ch;
          } else {
            out.push(line);
            line = ch === ' ' ? '' : ch;
          }
        }
        if (line !== '') out.push(line);
      }
      return out.length ? out : [''];
    }

    // Logo
    var logoImg = null;
    if (S.logo && S.logo.dataUrl) {
      try {
        var lb = dataUrlToBytes(S.logo.dataUrl);
        logoImg = S.logo.mime === 'image/png' ? await pdfDoc.embedPng(lb) : await pdfDoc.embedJpg(lb);
      } catch (e) { logoImg = null; }
    }

    var page, y;
    function newPage() {
      page = pdfDoc.addPage([PAGE_W, PAGE_H]);
      page.drawRectangle({ x: 0, y: PAGE_H - 8, width: PAGE_W, height: 8, color: theme });
      y = PAGE_H - 36;
      return page;
    }
    newPage();

    // ---------- Header ----------
    var rightEdge = PAGE_W - MARGIN;
    var headerTop = PAGE_H - 40;
    var bx = MARGIN;
    if (logoImg) {
      var maxW = 125, maxH = 46;
      var scale = Math.min(maxW / logoImg.width, maxH / logoImg.height);
      var lw = logoImg.width * scale, lh = logoImg.height * scale;
      page.drawImage(logoImg, { x: MARGIN, y: headerTop - lh, width: lw, height: lh });
      bx = MARGIN + lw + 12;
    }
    var titleStr = isAsciiOnly(lab.title) ? lab.title.toUpperCase() : lab.title;
    var titleSize = titleStr.length > 16 ? 18 : 24;
    drawRight(page, titleStr, rightEdge, headerTop - 18, { font: boldFont, size: titleSize, color: theme });
    drawRight(page, S.meta.number || '', rightEdge, headerTop - 34, { font: font, size: 9, color: slate });

    if (doc.fullyPaid) {
      var stStr = lab.paidStamp;
      var stW = tw(boldFont, stStr, 8.5) + 14;
      var stY = headerTop - 58;
      page.drawRectangle({ x: rightEdge - stW, y: stY, width: stW, height: 17, borderColor: theme, borderWidth: 1.1 });
      drawCenter(page, stStr, rightEdge - stW / 2, stY + 5.2, { font: boldFont, size: 8.5, color: theme });
    }

    var bizMaxW = Math.max(140, rightEdge - 165 - bx);
    var by = headerTop - 11;
    var bizNameSize = cjk ? 15.5 : 15;
    var bizNameLines = wrapText(boldFont, S.business.name || '', bizNameSize, bizMaxW);
    for (var bi = 0; bi < Math.min(bizNameLines.length, 3); bi++) {
      drawText(page, bizNameLines[bi], bx, by, { font: boldFont, size: bizNameSize, color: ink });
      by -= 17.5;
    }
    var detLines = businessDetailLines(doc);
    for (var di = 0; di < detLines.length; di++) {
      var wl = wrapText(font, detLines[di], 8.3, bizMaxW);
      for (var wi = 0; wi < wl.length; wi++) {
        drawText(page, wl[wi], bx, by, { font: font, size: 8.3, color: slate });
        by -= 11.2;
      }
    }
    y = Math.min(by, headerTop - 46) - 12;

    // ---------- Client + meta ----------
    var leftW = 250;
    var ly = y;
    var toStr = isAsciiOnly(lab.toLabel) ? lab.toLabel.toUpperCase() : lab.toLabel;
    drawText(page, toStr, MARGIN, ly, { font: boldFont, size: 7.6, color: slate });
    ly -= 15;
    var cNameLines = wrapText(boldFont, S.client.name || '—', 11, leftW);
    for (var ci = 0; ci < Math.min(cNameLines.length, 3); ci++) {
      drawText(page, cNameLines[ci], MARGIN, ly, { font: boldFont, size: 11, color: ink });
      ly -= 13.5;
    }
    var cDet = clientDetailLines(doc);
    for (var cj = 0; cj < cDet.length; cj++) {
      var cwl = wrapText(font, cDet[cj], 8.5, leftW);
      for (var ck = 0; ck < cwl.length; ck++) {
        drawText(page, cwl[ck], MARGIN, ly, { font: font, size: 8.5, color: slate });
        ly -= 11.2;
      }
    }

    var metaW = 196;
    var mx0 = rightEdge - metaW;
    var my = y;
    var metaRows = [
      [lab.numberLabel, S.meta.number || '—'],
      [lab.dateLabel, fmtDate(S.meta.issueDate)]
    ];
    if (S.docType === 'receipt') metaRows.push([lab.dueLabel, S.meta.paymentMethod || '—']);
    else metaRows.push([lab.dueLabel, fmtDate(S.meta.dueDate)]);
    if (S.meta.ref) metaRows.push([lab.refLabel, S.meta.ref]);
    for (var mi = 0; mi < metaRows.length; mi++) {
      drawText(page, metaRows[mi][0], mx0, my, { font: font, size: 8.3, color: slate });
      var valStr = String(metaRows[mi][1]);
      var labW = tw(font, metaRows[mi][0], 8.3);
      var avail = metaW - labW - 12;
      if (tw(font, valStr, 8.8) > avail && avail > 40) {
        var vlines = wrapText(font, valStr, 8.8, avail);
        for (var vi = 0; vi < vlines.length; vi++) {
          drawRight(page, vlines[vi], rightEdge, my, { font: font, size: 8.8, color: ink });
          my -= 12;
        }
      } else {
        drawRight(page, valStr, rightEdge, my, { font: font, size: 8.8, color: ink });
        my -= 14.5;
      }
    }
    y = Math.min(ly, my) - 6;
    page.drawLine({ start: { x: MARGIN, y: y }, end: { x: rightEdge, y: y }, thickness: 0.8, color: lineCol });
    y -= 14;

    // ---------- Items table ----------
    var xDesc = MARGIN + 8;
    var xQtyR = MARGIN + 300;
    var xUnitR = MARGIN + 412;
    var xAmtR = rightEdge - 8;
    var descMaxW = xQtyR - 14 - xDesc;

    function drawTableHeader() {
      page.drawRectangle({ x: MARGIN, y: y - 22, width: CONTENT_W, height: 22, color: theme });
      var baseY = y - 14.5;
      var hStyle = { font: boldFont, size: 8.1, color: white };
      drawText(page, isAsciiOnly(L('col_desc')) ? L('col_desc').toUpperCase() : L('col_desc'), xDesc, baseY, hStyle);
      drawRight(page, isAsciiOnly(L('col_qty')) ? L('col_qty').toUpperCase() : L('col_qty'), xQtyR, baseY, hStyle);
      drawRight(page, isAsciiOnly(L('col_unit')) ? L('col_unit').toUpperCase() : L('col_unit'), xUnitR, baseY, hStyle);
      drawRight(page, isAsciiOnly(L('col_amount')) ? L('col_amount').toUpperCase() : L('col_amount'), xAmtR, baseY, hStyle);
      y -= 22;
    }
    drawTableHeader();

    for (var ii = 0; ii < doc.lines.length; ii++) {
      var ln = doc.lines[ii];
      var descLines = wrapText(font, ln.desc || ' ', 9.1, descMaxW);
      var rowH = Math.max(21, descLines.length * 11.4 + 8);
      if (y - rowH < 96) {
        newPage();
        drawTableHeader();
      }
      if (ii % 2 === 1) page.drawRectangle({ x: MARGIN, y: y - rowH, width: CONTENT_W, height: rowH, color: altRow });
      var firstBase = y - 13.5;
      for (var dl = 0; dl < descLines.length; dl++) {
        drawText(page, descLines[dl], xDesc, firstBase - dl * 11.4, { font: font, size: 9.1, color: ink });
      }
      drawRight(page, fmtQty(ln.qty), xQtyR, firstBase, { font: font, size: 9.1, color: ink });
      drawRight(page, fmtMoney(ln.price), xUnitR, firstBase, { font: font, size: 9.1, color: ink });
      drawRight(page, fmtMoney(ln.amount), xAmtR, firstBase, { font: font, size: 9.1, color: ink });
      page.drawLine({ start: { x: MARGIN, y: y - rowH }, end: { x: rightEdge, y: y - rowH }, thickness: 0.5, color: lineCol });
      y -= rowH;
    }
    y -= 6;

    // ---------- Totals ----------
    var rows = totalsRows(doc);
    var blockW = 230;
    var tx0 = rightEdge - blockW;
    var blockH = rows.reduce(function (h, r) { return h + (r.kind === 'major' ? 27 : 17.5); }, 0) + 8;
    if (y - blockH < 96) { newPage(); y = PAGE_H - 70; }
    for (var ri = 0; ri < rows.length; ri++) {
      var rrow = rows[ri];
      if (rrow.kind === 'major') {
        page.drawRectangle({ x: tx0 - 6, y: y - 22, width: blockW + 6, height: 22, color: theme });
        drawText(page, rrow.label, tx0, y - 15, { font: boldFont, size: 9.4, color: white });
        drawRight(page, fmtMoney(rrow.value), rightEdge - 6, y - 15.4, { font: boldFont, size: 10.8, color: white });
        y -= 27;
      } else {
        drawText(page, rrow.label, tx0, y - 12.5, { font: font, size: 9.1, color: slate });
        drawRight(page, fmtMoney(rrow.value), rightEdge, y - 12.5, { font: font, size: 9.3, color: ink });
        y -= 17.5;
      }
    }

    // ---------- Payment & notes ----------
    var notesText = [S.notes, doc.rc ? lab.rcNote : ''].filter(Boolean).join('\n');
    var blocks = [];
    if (S.payment) blocks.push({ heading: L('payment_label'), text: S.payment });
    if (notesText) blocks.push({ heading: L('notes_label'), text: notesText });
    if (blocks.length) {
      var twoCol = blocks.length === 2;
      var colW = twoCol ? 232 : 420;
      var wrapped = [];
      var maxLines = 0;
      for (var bk = 0; bk < blocks.length; bk++) {
        var lines = wrapText(font, blocks[bk].text, 8.4, colW);
        wrapped.push(lines);
        if (lines.length > maxLines) maxLines = lines.length;
      }
      var need = 16 + maxLines * 11 + 10;
      if (y - need < 52) { newPage(); y = PAGE_H - 70; }
      y -= 16;
      for (var bj = 0; bj < blocks.length; bj++) {
        var colX = twoCol ? (bj === 0 ? MARGIN : MARGIN + 252) : MARGIN;
        var hd = blocks[bj].heading;
        drawText(page, isAsciiOnly(hd) ? hd.toUpperCase() : hd, colX, y, { font: boldFont, size: 7.5, color: slate });
        for (var li = 0; li < wrapped[bj].length; li++) {
          drawText(page, wrapped[bj][li], colX, y - 14 - li * 11, { font: font, size: 8.4, color: ink });
        }
      }
      y -= 14 + maxLines * 11;
    }

    // ---------- Page numbers (multi-page only) ----------
    var pages = pdfDoc.getPages();
    if (pages.length > 1) {
      for (var pi = 0; pi < pages.length; pi++) {
        var ps = (pi + 1) + ' / ' + pages.length;
        var pw = tw(font, ps, 8);
        pages[pi].drawText(ps, { x: (PAGE_W - pw) / 2, y: 24, size: 8, font: font, color: slate });
      }
    }

    pdfDoc.setTitle((lab.title + ' ' + (S.meta.number || '')).trim());
    if (S.business.name) pdfDoc.setAuthor(S.business.name);
    pdfDoc.setCreator('InvoOrbit');
    pdfDoc.setProducer('InvoOrbit (pdf-lib)');
    pdfDoc.setCreationDate(new Date());
    pdfDoc.setModificationDate(new Date());
    return await pdfDoc.save();
  }

  /* ------------------------------------------------------------------ */
  /*  Downloads                                                         */
  /* ------------------------------------------------------------------ */

  function triggerDownload(blob, filename) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
  }

  function toast(msg, isError) {
    if (!els.toast) return;
    els.toast.textContent = msg;
    els.toast.classList.toggle('error', !!isError);
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { els.toast.hidden = true; }, 3200);
  }

  async function downloadPdf() {
    if (pdfBusy) return;
    pdfBusy = true;
    var btns = [els.downloadBtn, els.downloadBtnBottom].filter(Boolean);
    btns.forEach(function (b) { b.disabled = true; });
    if (els.downloadBtn) els.downloadBtn.textContent = L('ws_downloading');
    try {
      var bytes = await buildPdf();
      var blob = new Blob([bytes], { type: 'application/pdf' });
      triggerDownload(blob, safeFileName(S.meta.number || PREFIX[S.docType]) + '.pdf');
      toast(L('toast_pdf_done'));
      track('pdf_downloaded', { doc_type: S.docType, preset: S.preset, pro: !!pro.active });
      if (S.docType === 'invoice') track('invoice_generated', { doc_type: 'invoice', preset: S.preset, pro: !!pro.active });
    } catch (err) {
      console.error('PDF generation failed', err);
      toast(L('toast_pdf_error'), true);
    } finally {
      pdfBusy = false;
      btns.forEach(function (b) { b.disabled = false; });
      if (els.downloadBtn) els.downloadBtn.textContent = L('ws_download');
    }
  }

  function serializeState() {
    return {
      lang: S.lang, docType: S.docType, preset: S.preset, theme: S.theme,
      logo: S.logo ? { dataUrl: S.logo.dataUrl, mime: S.logo.mime, name: S.logo.name || '' } : null,
      business: Object.assign({}, S.business),
      client: Object.assign({}, S.client),
      meta: Object.assign({}, S.meta),
      items: S.items.map(function (it) { return { desc: it.desc || '', qty: num(it.qty), price: num(it.price) }; }),
      discount: { mode: S.discount.mode, value: num(S.discount.value) },
      tax: { rate: num(S.tax.rate), reverseCharge: !!S.tax.reverseCharge },
      paid: num(S.paid),
      payment: S.payment || '',
      notes: S.notes || ''
    };
  }

  function exportJson() {
    var payload = { app: 'InvoOrbit', version: 1, exportedAt: new Date().toISOString(), state: serializeState() };
    var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    triggerDownload(blob, safeFileName(S.meta.number || 'inovorbit') + '.json');
    toast(L('toast_json_saved'));
  }

  function stateFromObject(st, fallbackLang) {
    if (!st || typeof st !== 'object' || DOC_TYPES.indexOf(st.docType) < 0 || !st.meta || !st.business || !st.client || !Array.isArray(st.items)) throw new Error('shape');
    var next = {
      lang: LANGS.indexOf(st.lang) >= 0 ? st.lang : (fallbackLang || S.lang),
      docType: st.docType,
      preset: ['global', 'kr', 'jp', 'eu'].indexOf(st.preset) >= 0 ? st.preset : 'global',
      theme: /^#[0-9a-fA-F]{6}$/.test(st.theme || '') ? st.theme : DEFAULT_THEME,
      logo: (st.logo && typeof st.logo.dataUrl === 'string' && /^data:image\/(png|jpeg);/.test(st.logo.dataUrl))
        ? { dataUrl: st.logo.dataUrl, mime: st.logo.mime === 'image/jpeg' ? 'image/jpeg' : 'image/png', name: String(st.logo.name || 'logo') }
        : null,
      business: Object.assign(emptyBusiness(), st.business),
      client: Object.assign(emptyClient(), st.client),
      meta: Object.assign(defaultMeta(), st.meta),
      items: st.items.filter(function (x) { return x && typeof x === 'object'; }).map(function (x) {
        return { desc: String(x.desc == null ? '' : x.desc), qty: num(x.qty), price: num(x.price) };
      }),
      discount: { mode: st.discount && ['none', 'percent', 'amount'].indexOf(st.discount.mode) >= 0 ? st.discount.mode : 'none', value: num(st.discount && st.discount.value) },
      tax: { rate: num(st.tax && st.tax.rate), reverseCharge: !!(st.tax && st.tax.reverseCharge) },
      paid: num(st.paid),
      payment: String(st.payment == null ? '' : st.payment),
      notes: String(st.notes == null ? '' : st.notes)
    };
    if (!next.items.length) next.items = [{ desc: '', qty: 1, price: 0 }];
    if (!CURRENCIES.some(function (c) { return c.code === next.meta.currency; })) next.meta.currency = PRESETS[next.preset].currency;
    return next;
  }

  function importJsonText(text) {
    var data;
    try { data = JSON.parse(text); } catch (e) { throw new Error('parse'); }
    if (!data || typeof data !== 'object') throw new Error('shape');
    var st = data.state && typeof data.state === 'object' ? data.state : data;
    var next = stateFromObject(st, S.lang);
    S = next;
    applyI18n();
    applyProState();
    syncForm();
    renderPreview();
  }

  /* ------------------------------------------------------------------ */
  /*  UI sync                                                           */
  /* ------------------------------------------------------------------ */

  function ensureCurrencyOptions() {
    if (!els.currencySelect || els.currencySelect.options.length) return;
    CURRENCIES.forEach(function (c) {
      var o = document.createElement('option');
      o.value = c.code;
      o.textContent = c.code + ' (' + c.symbol.trim() + ')';
      els.currencySelect.appendChild(o);
    });
  }

  function applyI18n() {
    var dict = I18N[S.lang] || I18N.en;
    function pick(k) { var v = dict[k]; return v == null ? I18N.en[k] : v; }
    document.querySelectorAll('[data-i18n]').forEach(function (n) { var s = pick(n.getAttribute('data-i18n')); if (s != null) n.textContent = s; });
    document.querySelectorAll('[data-i18n-html]').forEach(function (n) { var s = pick(n.getAttribute('data-i18n-html')); if (s != null) n.innerHTML = s; });
    document.querySelectorAll('[data-i18n-placeholder]').forEach(function (n) { var s = pick(n.getAttribute('data-i18n-placeholder')); if (s != null) n.setAttribute('placeholder', s); });
    document.querySelectorAll('[data-i18n-title]').forEach(function (n) { var s = pick(n.getAttribute('data-i18n-title')); if (s != null) n.setAttribute('title', s); });
    document.querySelectorAll('[data-i18n-aria]').forEach(function (n) { var s = pick(n.getAttribute('data-i18n-aria')); if (s != null) n.setAttribute('aria-label', s); });
    document.documentElement.lang = S.lang;
    if (els.langSelect) els.langSelect.value = S.lang;
  }

  function syncDynamicLabels() {
    var lab = getDocLabels();
    if (!els.numberLabel) return;
    els.numberLabel.textContent = lab.numberLabel;
    els.issueDateLabel.textContent = lab.dateLabel;
    els.dueDateLabel.textContent = lab.dueLabel;
    if (els.payMethodLabel) els.payMethodLabel.textContent = lab.dueLabel;
    els.refLabel.textContent = lab.refLabel;
    els.clientHeading.textContent = lab.toLabel;
    els.clientNameLabel.textContent = L('c_name');
    els.clientRegLabel.textContent = lab.reg;
    els.bizRegLabel.textContent = lab.reg;
    els.bizRepLabel.textContent = L('f_rep');
    els.taxRateLabel.textContent = L('tax_rate_label');
    els.reverseChargeRow.hidden = S.preset !== 'eu';
    els.paidWrap.hidden = S.docType === 'receipt';
    els.logoName.textContent = S.logo ? (S.logo.name || L('logo_label')) : L('logo_none');
    els.logoRemoveBtn.hidden = !S.logo;
    updateSwatches();
  }

  function updateSwatches() {
    if (!els.swatches) return;
    var found = false;
    els.swatches.querySelectorAll('.swatch').forEach(function (b) {
      var on = b.getAttribute('data-color').toLowerCase() === String(S.theme).toLowerCase();
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      if (on) found = true;
    });
    if (!found) els.swatches.querySelectorAll('.swatch').forEach(function (b) { b.setAttribute('aria-pressed', 'false'); });
    if (els.themeColorInput && /^#[0-9a-fA-F]{6}$/.test(S.theme)) els.themeColorInput.value = S.theme;
  }

  function updateDocTypeUI() {
    document.querySelectorAll('.doc-type-btn').forEach(function (btn) {
      btn.setAttribute('aria-pressed', btn.getAttribute('data-doctype') === S.docType ? 'true' : 'false');
    });
    els.convertQuoteBtn.hidden = S.docType !== 'quote';
    els.convertReceiptBtn.hidden = S.docType !== 'invoice';
    els.dueDateWrap.hidden = S.docType === 'receipt';
    els.payMethodWrap.hidden = S.docType !== 'receipt';
    els.paidWrap.hidden = S.docType === 'receipt';
  }

  function renderItems() {
    els.itemsList.textContent = '';
    S.items.forEach(function (it, i) {
      var row = document.createElement('div');
      row.className = 'item-row';
      row.dataset.idx = String(i);

      var desc = document.createElement('input');
      desc.type = 'text'; desc.className = 'item-desc'; desc.value = it.desc || '';
      desc.placeholder = L('item_desc_ph'); desc.setAttribute('aria-label', L('col_desc')); desc.autocomplete = 'off';
      desc.addEventListener('input', function () { it.desc = desc.value; renderPreview(); });

      var qty = document.createElement('input');
      qty.type = 'number'; qty.className = 'item-qty'; qty.step = 'any'; qty.min = '0'; qty.value = it.qty;
      qty.setAttribute('aria-label', L('col_qty'));
      qty.addEventListener('input', function () { it.qty = num(qty.value); renderPreview(); });

      var price = document.createElement('input');
      price.type = 'number'; price.className = 'item-price'; price.step = 'any'; price.min = '0'; price.value = it.price;
      price.setAttribute('aria-label', L('col_unit'));
      price.addEventListener('input', function () { it.price = num(price.value); renderPreview(); });

      var amount = document.createElement('span');
      amount.className = 'item-amount';

      var rm = document.createElement('button');
      rm.type = 'button'; rm.className = 'item-remove'; rm.textContent = '✕';
      rm.setAttribute('aria-label', 'Remove item'); rm.title = 'Remove item';
      rm.addEventListener('click', function () {
        S.items.splice(i, 1);
        if (!S.items.length) S.items.push({ desc: '', qty: 1, price: 0 });
        renderItems();
        renderPreview();
      });

      row.appendChild(desc); row.appendChild(qty); row.appendChild(price); row.appendChild(amount); row.appendChild(rm);
      els.itemsList.appendChild(row);
    });
  }

  function syncForm() {
    ensureCurrencyOptions();
    els.presetSelect.value = S.preset;
    if (els.currencySelect.querySelector('option[value="' + S.meta.currency + '"]')) els.currencySelect.value = S.meta.currency;
    els.numberInput.value = S.meta.number || '';
    els.issueDateInput.value = S.meta.issueDate || '';
    els.dueDateInput.value = S.meta.dueDate || '';
    els.paymentMethodInput.value = S.meta.paymentMethod || '';
    els.refInput.value = S.meta.ref || '';
    els.themeColorInput.value = /^#[0-9a-fA-F]{6}$/.test(S.theme) ? S.theme : DEFAULT_THEME;

    var b = S.business;
    els.bizName.value = b.name || ''; els.bizRep.value = b.rep || ''; els.bizReg.value = b.regNo || '';
    els.bizEmail.value = b.email || ''; els.bizPhone.value = b.phone || ''; els.bizAddress.value = b.address || '';
    els.bizWebsite.value = b.website || '';
    var c = S.client;
    els.clientName.value = c.name || ''; els.clientContact.value = c.contact || ''; els.clientReg.value = c.regNo || '';
    els.clientEmail.value = c.email || ''; els.clientPhone.value = c.phone || ''; els.clientAddress.value = c.address || '';

    els.discountMode.value = S.discount.mode;
    els.discountValue.value = S.discount.value;
    els.discountValue.disabled = S.discount.mode === 'none';
    els.taxRateInput.value = S.tax.rate;
    els.reverseChargeInput.checked = !!S.tax.reverseCharge;

    els.paidInput.value = S.paid;
    els.paymentInput.value = S.payment || '';
    els.notesInput.value = S.notes || '';

    els.logoRemoveBtn.hidden = !S.logo;
    els.logoName.textContent = S.logo ? (S.logo.name || L('logo_label')) : L('logo_none');

    updateDocTypeUI();
    syncDynamicLabels();
    renderItems();
  }

  /* ------------------------------------------------------------------ */
  /*  Actions                                                           */
  /* ------------------------------------------------------------------ */

  function replacePrefix(str, prefix) {
    var s = String(str || '').trim();
    if (!s) return prefix + '-' + new Date().getFullYear() + '-0001';
    if (/^(INV|QT|RC|PO)(?=[-_ ]|$)/i.test(s)) return s.replace(/^(INV|QT|RC|PO)/i, prefix);
    return s;
  }
  function incrementNumber(str) {
    var m = /^(.*?)(\d+)(\D*)$/.exec(str || '');
    if (!m) return replacePrefix(str, PREFIX[S.docType]);
    var digits = m[2];
    var next = String(parseInt(digits, 10) + 1).padStart(digits.length, '0');
    return m[1] + next + m[3];
  }

  function setDocType(type) {
    if (DOC_TYPES.indexOf(type) < 0 || type === S.docType) return;
    S.docType = type;
    S.meta.number = replacePrefix(S.meta.number, PREFIX[type]);
    syncForm();
    renderPreview();
  }

  function convertQuoteToInvoice() {
    if (S.docType !== 'quote') return;
    var quoteNo = S.meta.number;
    var invNo = incrementNumber(replacePrefix(quoteNo, 'INV'));
    S.docType = 'invoice';
    S.meta.number = invNo.includes(String(new Date().getFullYear())) ? invNo : ('INV-' + new Date().getFullYear() + '-' + (quoteNo.match(/(\d+)(?!.*\d)/) ? String(parseInt(quoteNo.match(/(\d+)(?!.*\d)/)[1], 10) + 1).padStart(4, '0') : '0001'));
    S.meta.ref = quoteNo;
    S.meta.issueDate = todayISO();
    S.meta.dueDate = addDaysISO(S.meta.issueDate, 14);
    S.paid = 0;
    syncForm();
    renderPreview();
    toast(L('toast_quote_converted'));
    track('quote_converted', { preset: S.preset, pro: !!pro.active, has_number: !!S.meta.number });
  }

  function convertInvoiceToReceipt() {
    if (S.docType !== 'invoice') return;
    var invNo = S.meta.number;
    S.docType = 'receipt';
    S.meta.number = replacePrefix(invNo, 'RC');
    S.meta.ref = invNo;
    S.meta.issueDate = todayISO();
    S.paid = 0;
    syncForm();
    renderPreview();
    toast(L('toast_receipt_created'));
    track('receipt_created', { preset: S.preset, pro: !!pro.active, has_number: !!S.meta.number });
  }

  function loadSample() {
    var sample = makeSample(S.preset, S.docType);
    S.business = sample.business;
    S.client = sample.client;
    S.meta = sample.meta;
    S.items = sample.items;
    S.discount = sample.discount;
    S.tax = sample.tax;
    S.paid = 0;
    S.payment = sample.payment;
    S.notes = sample.notes;
    syncForm();
    renderPreview();
    toast(L('toast_sample_loaded'));
  }

  function clearAll() {
    S.business = emptyBusiness();
    S.client = emptyClient();
    S.items = [{ desc: '', qty: 1, price: 0 }];
    S.discount = { mode: 'none', value: 0 };
    S.tax = { rate: PRESETS[S.preset].rate, reverseCharge: false };
    S.paid = 0;
    S.payment = '';
    S.notes = '';
    S.logo = null;
    S.theme = DEFAULT_THEME;
    S.meta = {
      number: PREFIX[S.docType] + '-' + new Date().getFullYear() + '-0001',
      issueDate: todayISO(),
      dueDate: addDaysISO(todayISO(), S.docType === 'quote' ? 30 : 14),
      ref: '', paymentMethod: '', currency: PRESETS[S.preset].currency
    };
    syncForm();
    renderPreview();
    toast(L('toast_cleared'));
  }

  function applyPreset(preset) {
    if (!PRESETS[preset]) return;
    S.preset = preset;
    S.meta.currency = PRESETS[preset].currency;
    S.tax.rate = PRESETS[preset].rate;
    S.tax.reverseCharge = false;
    syncForm();
    renderPreview();
  }

  function setLang(lang) {
    if (LANGS.indexOf(lang) < 0) lang = 'en';
    S.lang = lang;
    applyI18n();
    applyProState();
    syncForm();
    renderPreview();
  }

  function readFileAsDataURL(file) {
    return new Promise(function (resolve, reject) {
      var fr = new FileReader();
      fr.onload = function () { resolve(fr.result); };
      fr.onerror = function () { reject(fr.error); };
      fr.readAsDataURL(file);
    });
  }
  function convertWebpToPng(file) {
    return readFileAsDataURL(file).then(function (dataUrl) {
      return new Promise(function (resolve, reject) {
        var img = new Image();
        img.onload = function () {
          var canvas = document.createElement('canvas');
          canvas.width = img.naturalWidth || img.width;
          canvas.height = img.naturalHeight || img.height;
          canvas.getContext('2d').drawImage(img, 0, 0);
          resolve(canvas.toDataURL('image/png'));
        };
        img.onerror = function () { reject(new Error('image decode failed')); };
        img.src = dataUrl;
      });
    });
  }

  function handleLogoFile(file) {
    if (!file) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 5 * 1024 * 1024) {
      toast(L('toast_logo_error'), true);
      els.logoInput.value = '';
      return;
    }
    var p = (file.type === 'image/webp') ? convertWebpToPng(file).then(function (url) { return { dataUrl: url, mime: 'image/png' }; })
      : readFileAsDataURL(file).then(function (url) { return { dataUrl: url, mime: file.type }; });
    p.then(function (res) {
      S.logo = { dataUrl: res.dataUrl, mime: res.mime, name: file.name };
      els.logoName.textContent = file.name;
      els.logoRemoveBtn.hidden = false;
      renderPreview();
      toast(L('toast_logo_ok'));
    }).catch(function () { toast(L('toast_logo_error'), true); })
      .finally(function () { els.logoInput.value = ''; });
  }

  /* ------------------------------------------------------------------ */
  /*  Pro license (Gumroad) + local address book + templates + batch    */
  /* ------------------------------------------------------------------ */

  function newId() { return 'i' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }

  function readStore(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      if (!raw) return fallback;
      var v = JSON.parse(raw);
      return v == null ? fallback : v;
    } catch (e) { return fallback; }
  }
  function writeStore(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch (e) { return false; }
  }

  /* ---------- Gumroad license ---------- */

  function maskKey(key) {
    var k = String(key || '');
    if (k.length <= 8) return '••••';
    return k.slice(0, 4) + '…' + k.slice(-4);
  }

  function readStoredLicense() {
    try {
      var raw = localStorage.getItem(PRO_STORAGE_KEY);
      if (!raw) return null;
      var d = JSON.parse(raw);
      if (d && typeof d.key === 'string' && d.key && d.productId === GUMROAD_PRODUCT_ID) return d;
    } catch (e) { /* corrupt or blocked storage */ }
    return null;
  }

  function persistLicense() {
    try {
      localStorage.setItem(PRO_STORAGE_KEY, JSON.stringify({
        key: pro.key, productId: GUMROAD_PRODUCT_ID, email: pro.email || '',
        activatedAt: pro.activatedAt, checkedAt: pro.checkedAt
      }));
    } catch (e) { /* private mode — Pro stays active for this tab only */ }
  }

  async function verifyLicenseWithGumroad(key, productId) {
    var body = new URLSearchParams();
    body.set('product_id', productId || GUMROAD_PRODUCT_ID);
    body.set('license_key', key);
    body.set('increment_uses_count', 'false');
    var res = await fetch(GUMROAD_VERIFY_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body.toString()
    });
    var data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    return { status: res.status, data: data };
  }

  function licensePurchaseProblem(p) {
    if (!p) return null;
    if (p.refunded) return L('pro_err_refunded');
    if (p.chargebacked) return L('pro_err_chargeback');
    if (p.disputed) return L('pro_err_disputed');
    if (p.product_id && p.product_id !== GUMROAD_PRODUCT_ID) return L('pro_err_other_product');
    return null;
  }

  function setLicenseStatus(message, kind) {
    if (!els.licenseStatus) return;
    els.licenseStatus.textContent = message || '';
    els.licenseStatus.className = 'license-status' + (kind ? ' is-' + kind : '');
  }

  function applyProState() {
    var on = !!pro.active;
    document.body.classList.toggle('pro-active', on);
    if (els.proState) {
      els.proState.textContent = on ? T('pro_state_active', { key: maskKey(pro.key) }) : L('pro_state_free');
      els.proState.classList.toggle('is-active', on);
    }
    if (els.proActivateBtn) els.proActivateBtn.textContent = on ? L('pro_btn_manage') : L('pro_activate_btn');
    if (els.modalActivate) els.modalActivate.hidden = on;
    if (els.modalActive) els.modalActive.hidden = !on;
    if (els.modalActiveKey) {
      els.modalActiveKey.textContent = on
        ? ('License: ' + maskKey(pro.key) + (pro.email ? ' · ' + pro.email : '') + (pro.activatedAt ? ' · activated ' + new Date(pro.activatedAt).toLocaleDateString() : ''))
        : '';
    }
  }

  async function activateLicense(rawKey) {
    var key = String(rawKey || '').trim();
    if (!key) { setLicenseStatus(L('pro_err_empty'), 'error'); return; }
    if (key.length < 8) { setLicenseStatus(L('pro_err_short'), 'error'); return; }
    setLicenseStatus(L('pro_verifying'), 'pending');
    if (els.btnActivate) els.btnActivate.disabled = true;
    try {
      var res = await verifyLicenseWithGumroad(key);
      var data = res.data;
      if (data && data.success === true) {
        var p = data.purchase || {};
        var problem = licensePurchaseProblem(p);
        if (problem) {
          setLicenseStatus(problem, 'error');
          track('pro_activate', { result: 'inactive' });
          return;
        }
        var now = Date.now();
        pro = { active: true, key: key, email: p.email || '', activatedAt: now, checkedAt: now };
        persistLicense();
        applyProState();
        setLicenseStatus(L('pro_ok_activated'), 'success');
        toast(L('pro_toast_activated'));
        track('pro_activate', { result: 'success' });
        if (els.licenseKeyInput) els.licenseKeyInput.value = '';
      } else {
        setLicenseStatus(L('pro_err_invalid'), 'error');
        track('pro_activate', { result: 'invalid' });
      }
    } catch (e) {
      setLicenseStatus(L('pro_err_network'), 'error');
      track('pro_activate', { result: 'error' });
    } finally {
      if (els.btnActivate) els.btnActivate.disabled = false;
    }
  }

  function deactivatePro(silent) {
    pro = { active: false, key: '', email: '', activatedAt: 0, checkedAt: 0 };
    try { localStorage.removeItem(PRO_STORAGE_KEY); } catch (e) { /* ignore */ }
    applyProState();
    setLicenseStatus('', '');
    if (!silent) {
      toast(L('pro_toast_deactivated'));
      track('pro_deactivate', {});
    }
  }

  async function revalidateLicense() {
    if (!pro.active || revalidatedThisLoad) return;
    revalidatedThisLoad = true;
    try {
      var res = await verifyLicenseWithGumroad(pro.key);
      var data = res.data;
      if (data && data.success === true) {
        var problem = licensePurchaseProblem(data.purchase || {});
        if (problem) { deactivatePro(true); toast(problem); return; }
        pro.checkedAt = Date.now();
        persistLicense();
      } else if (data && data.success === false) {
        deactivatePro(true);
        toast(L('pro_revalidate_invalid'));
      }
    } catch (e) { /* offline — keep the locally verified license */ }
  }

  function initPro() {
    var stored = readStoredLicense();
    if (stored) {
      pro = { active: true, key: stored.key, email: stored.email || '', activatedAt: stored.activatedAt || 0, checkedAt: stored.checkedAt || 0 };
    }
    applyProState();
    if (pro.active && Date.now() - (pro.checkedAt || 0) > PRO_RECHECK_MS) revalidateLicense();
  }

  function openProModal(source, gateMsg) {
    if (!els.proModal) return;
    els.proModal.hidden = false;
    if (els.proGateNote) {
      if (gateMsg) { els.proGateNote.textContent = gateMsg; els.proGateNote.hidden = false; }
      else { els.proGateNote.textContent = ''; els.proGateNote.hidden = true; }
    }
    setLicenseStatus('', '');
    applyProState();
    if (!pro.active && els.licenseKeyInput) setTimeout(function () { try { els.licenseKeyInput.focus(); } catch (e) { /* noop */ } }, 60);
  }

  function closeProModal() {
    if (els.proModal) els.proModal.hidden = true;
  }

  /* ---------- Client address book (free: 1, Pro: unlimited) ---------- */

  function normalizeClient(c) {
    return {
      name: String(c && c.name || ''), contact: String(c && c.contact || ''),
      regNo: String(c && c.regNo || ''), email: String(c && c.email || ''),
      phone: String(c && c.phone || ''), address: String(c && c.address || '')
    };
  }

  function loadStoredClients() {
    var arr = readStore(CLIENTS_STORAGE_KEY, []);
    savedClients = Array.isArray(arr) ? arr.filter(function (x) { return x && typeof x === 'object' && x.name; }).map(function (x) {
      var c = normalizeClient(x);
      c.id = String(x.id || newId());
      return c;
    }) : [];
  }

  function renderClients() {
    if (!els.clientChips) return;
    els.clientChips.textContent = '';
    if (els.clientEmpty) els.clientEmpty.hidden = savedClients.length > 0;
    savedClients.forEach(function (c) {
      var chip = document.createElement('span');
      chip.className = 'saved-chip';
      chip.dataset.id = c.id;
      var load = document.createElement('button');
      load.type = 'button'; load.className = 'chip-load'; load.textContent = c.name;
      load.setAttribute('aria-label', T('clients_load_aria', { name: c.name }));
      load.addEventListener('click', function () { loadClient(c.id); });
      var del = document.createElement('button');
      del.type = 'button'; del.className = 'chip-del'; del.textContent = '✕';
      del.setAttribute('aria-label', T('clients_delete_aria', { name: c.name }));
      del.addEventListener('click', function () { deleteClient(c.id); });
      chip.appendChild(load); chip.appendChild(del);
      els.clientChips.appendChild(chip);
    });
  }

  function saveCurrentClient() {
    var c = normalizeClient(S.client);
    if (!c.name.trim()) { toast(L('client_name_required'), true); return; }
    var existing = null;
    for (var i = 0; i < savedClients.length; i++) {
      if (savedClients[i].name.toLowerCase() === c.name.trim().toLowerCase()) { existing = savedClients[i]; break; }
    }
    if (existing) {
      existing.name = c.name.trim(); existing.contact = c.contact; existing.regNo = c.regNo;
      existing.email = c.email; existing.phone = c.phone; existing.address = c.address;
      writeStore(CLIENTS_STORAGE_KEY, savedClients);
      renderClients();
      toast(L('client_saved_toast'));
      track('client_saved', { pro: !!pro.active, updated: true, count: savedClients.length });
      return;
    }
    if (!pro.active && savedClients.length >= FREE_CLIENT_LIMIT) {
      track('pro_gate_click', { feature: 'clients' });
      openProModal('clients', L('pro_gate_clients'));
      return;
    }
    c.name = c.name.trim(); c.id = newId();
    savedClients.push(c);
    writeStore(CLIENTS_STORAGE_KEY, savedClients);
    renderClients();
    toast(L('client_saved_toast'));
    track('client_saved', { pro: !!pro.active, count: savedClients.length });
  }

  function loadClient(id) {
    var c = null;
    for (var i = 0; i < savedClients.length; i++) if (savedClients[i].id === id) c = savedClients[i];
    if (!c) return;
    S.client = normalizeClient(c);
    syncForm();
    renderPreview();
    toast(L('client_loaded_toast'));
    track('client_loaded', { pro: !!pro.active });
  }

  function deleteClient(id) {
    savedClients = savedClients.filter(function (x) { return x.id !== id; });
    writeStore(CLIENTS_STORAGE_KEY, savedClients);
    renderClients();
    toast(L('client_deleted_toast'));
  }

  /* ---------- Recurring templates (free: 1, Pro: unlimited) ---------- */

  function templateFromState() {
    return {
      docType: S.docType, preset: S.preset, theme: S.theme,
      items: S.items.map(function (it) { return { desc: it.desc || '', qty: num(it.qty), price: num(it.price) }; }),
      discount: { mode: S.discount.mode, value: num(S.discount.value) },
      tax: { rate: num(S.tax.rate), reverseCharge: !!S.tax.reverseCharge },
      payment: S.payment || '', notes: S.notes || ''
    };
  }

  function normalizeTemplate(x) {
    return {
      id: String(x.id || newId()),
      name: String(x.name || ''),
      docType: DOC_TYPES.indexOf(x.docType) >= 0 ? x.docType : 'invoice',
      preset: ['global', 'kr', 'jp', 'eu'].indexOf(x.preset) >= 0 ? x.preset : 'global',
      theme: /^#[0-9a-fA-F]{6}$/.test(x.theme || '') ? x.theme : DEFAULT_THEME,
      items: (Array.isArray(x.items) ? x.items : []).filter(function (it) { return it && typeof it === 'object'; }).map(function (it) {
        return { desc: String(it.desc == null ? '' : it.desc), qty: num(it.qty), price: num(it.price) };
      }),
      discount: { mode: x.discount && ['none', 'percent', 'amount'].indexOf(x.discount.mode) >= 0 ? x.discount.mode : 'none', value: num(x.discount && x.discount.value) },
      tax: { rate: num(x.tax && x.tax.rate), reverseCharge: !!(x.tax && x.tax.reverseCharge) },
      payment: String(x.payment == null ? '' : x.payment),
      notes: String(x.notes == null ? '' : x.notes)
    };
  }

  function loadStoredTemplates() {
    var arr = readStore(TEMPLATES_STORAGE_KEY, []);
    savedTemplates = Array.isArray(arr) ? arr.filter(function (x) { return x && typeof x === 'object' && Array.isArray(x.items); }).map(normalizeTemplate) : [];
  }

  function renderTemplates() {
    if (!els.templateChips) return;
    els.templateChips.textContent = '';
    if (els.templateEmpty) els.templateEmpty.hidden = savedTemplates.length > 0;
    savedTemplates.forEach(function (t) {
      var chip = document.createElement('span');
      chip.className = 'saved-chip';
      chip.dataset.id = t.id;
      var load = document.createElement('button');
      load.type = 'button'; load.className = 'chip-load'; load.textContent = t.name;
      load.setAttribute('aria-label', T('templates_load_aria', { name: t.name }));
      load.addEventListener('click', function () { loadTemplate(t.id); });
      var del = document.createElement('button');
      del.type = 'button'; del.className = 'chip-del'; del.textContent = '✕';
      del.setAttribute('aria-label', T('templates_delete_aria', { name: t.name }));
      del.addEventListener('click', function () { deleteTemplate(t.id); });
      chip.appendChild(load); chip.appendChild(del);
      els.templateChips.appendChild(chip);
    });
  }

  function saveTemplate() {
    var name = els.templateNameInput ? String(els.templateNameInput.value || '').trim() : '';
    if (!name) {
      name = (S.items[0] && S.items[0].desc) ? String(S.items[0].desc) : (S.meta.number || L('templates_title'));
    }
    if (!pro.active && savedTemplates.length >= FREE_TEMPLATE_LIMIT) {
      track('pro_gate_click', { feature: 'templates' });
      openProModal('templates', L('pro_gate_templates'));
      return;
    }
    var tpl = templateFromState();
    tpl.id = newId();
    tpl.name = name;
    savedTemplates.unshift(tpl);
    writeStore(TEMPLATES_STORAGE_KEY, savedTemplates);
    renderTemplates();
    if (els.templateNameInput) els.templateNameInput.value = '';
    toast(L('template_saved_toast'));
    track('template_saved', { pro: !!pro.active, count: savedTemplates.length });
  }

  function loadTemplate(id) {
    var t = null;
    for (var i = 0; i < savedTemplates.length; i++) if (savedTemplates[i].id === id) t = savedTemplates[i];
    if (!t) return;
    S.docType = t.docType;
    S.preset = t.preset;
    S.theme = t.theme;
    S.items = t.items.map(function (it) { return { desc: it.desc, qty: it.qty, price: it.price }; });
    if (!S.items.length) S.items = [{ desc: '', qty: 1, price: 0 }];
    S.discount = { mode: t.discount.mode, value: t.discount.value };
    S.tax = { rate: t.tax.rate, reverseCharge: !!t.tax.reverseCharge };
    S.payment = t.payment;
    S.notes = t.notes;
    S.meta.number = replacePrefix(S.meta.number, PREFIX[S.docType]);
    S.meta.currency = PRESETS[t.preset].currency;
    syncForm();
    renderPreview();
    toast(L('template_loaded_toast'));
    track('template_loaded', { pro: !!pro.active });
  }

  function deleteTemplate(id) {
    savedTemplates = savedTemplates.filter(function (x) { return x.id !== id; });
    writeStore(TEMPLATES_STORAGE_KEY, savedTemplates);
    renderTemplates();
    toast(L('template_deleted_toast'));
  }

  /* ---------- Batch invoices → one ZIP (Pro) ---------- */

  var CRC_TABLE = null;
  function crc32(u8) {
    if (!CRC_TABLE) {
      CRC_TABLE = new Uint32Array(256);
      for (var n = 0; n < 256; n++) {
        var c = n;
        for (var k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
        CRC_TABLE[n] = c >>> 0;
      }
    }
    var crc = 0xFFFFFFFF;
    for (var i = 0; i < u8.length; i++) crc = (crc >>> 8) ^ CRC_TABLE[(crc ^ u8[i]) & 0xFF];
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }
  function strBytes(s) { return new TextEncoder().encode(s); }

  function buildZip(entries) {
    var chunks = [];
    var central = [];
    var offset = 0;
    var now = new Date();
    var dosTime = ((now.getHours() & 31) << 11) | ((now.getMinutes() & 63) << 5) | ((now.getSeconds() >> 1) & 31);
    var dosDate = (((now.getFullYear() - 1980) & 127) << 9) | (((now.getMonth() + 1) & 15) << 5) | (now.getDate() & 31);
    function u16(n) { return [n & 255, (n >>> 8) & 255]; }
    function u32(n) { return [n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255]; }
    entries.forEach(function (e) {
      var nameBytes = strBytes(e.name);
      var crc = crc32(e.data);
      var local = new Uint8Array([0x50, 0x4b, 0x03, 0x04].concat(
        u16(20), u16(0), u16(0), u16(dosTime), u16(dosDate), u32(crc),
        u32(e.data.length), u32(e.data.length), u16(nameBytes.length), u16(0)));
      chunks.push(local, nameBytes, e.data);
      central.push({ nameBytes: nameBytes, crc: crc, size: e.data.length, offset: offset });
      offset += local.length + nameBytes.length + e.data.length;
    });
    var cdStart = offset;
    var cdSize = 0;
    central.forEach(function (c) {
      var cd = new Uint8Array([0x50, 0x4b, 0x01, 0x02].concat(
        u16(20), u16(20), u16(0), u16(0), u16(dosTime), u16(dosDate), u32(c.crc),
        u32(c.size), u32(c.size), u16(c.nameBytes.length), u16(0), u16(0), u16(0), u16(0), u32(0), u32(c.offset)));
      chunks.push(cd, c.nameBytes);
      cdSize += cd.length + c.nameBytes.length;
    });
    var end = new Uint8Array([0x50, 0x4b, 0x05, 0x06].concat(
      u16(0), u16(0), u16(central.length), u16(central.length), u32(cdSize), u32(cdStart), u16(0)));
    chunks.push(end);
    return new Blob(chunks, { type: 'application/zip' });
  }

  function batchNamesList() {
    return String(els.batchNames ? els.batchNames.value : '')
      .split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean).slice(0, BATCH_MAX);
  }

  async function runBatchZip() {
    if (batchBusy) return;
    if (!pro.active) {
      track('pro_gate_click', { feature: 'batch' });
      openProModal('batch', L('pro_gate_batch'));
      return;
    }
    var names = batchNamesList();
    if (!names.length) { toast(L('batch_empty_toast'), true); return; }
    batchBusy = true;
    if (els.batchZipBtn) els.batchZipBtn.disabled = true;
    if (els.batchStatus) els.batchStatus.textContent = L('batch_downloading');
    var prevS = S;
    try {
      var base = serializeState();
      base.lang = prevS.lang;
      var entries = [];
      var manifestFiles = [];
      var runningNumber = prevS.meta.number;
      for (var i = 0; i < names.length; i++) {
        var st = JSON.parse(JSON.stringify(base));
        st.client = { name: names[i], contact: '', regNo: '', email: '', phone: '', address: '' };
        if (i > 0) runningNumber = incrementNumber(runningNumber);
        st.meta.number = runningNumber;
        S = stateFromObject(st, prevS.lang);
        var bytes = await buildPdf();
        var fname = safeFileName(S.meta.number) + '.pdf';
        entries.push({ name: fname, data: bytes });
        manifestFiles.push({ file: fname, client: names[i], number: S.meta.number });
      }
      var manifest = {
        app: 'InvoOrbit', type: 'batch', docType: prevS.docType, preset: prevS.preset,
        createdAt: new Date().toISOString(), count: entries.length, files: manifestFiles
      };
      entries.push({ name: 'manifest.json', data: strBytes(JSON.stringify(manifest, null, 2)) });
      var zip = buildZip(entries);
      triggerDownload(zip, 'invoorbit-batch.zip');
      var msg = T('batch_done_toast', { count: entries.length - 1 });
      if (els.batchStatus) els.batchStatus.textContent = msg;
      toast(msg);
      track('batch_zip_downloaded', { count: entries.length - 1, doc_type: prevS.docType, preset: prevS.preset });
      track('invoice_generated', { batch: true, count: entries.length - 1, doc_type: prevS.docType, preset: prevS.preset, pro: true });
    } catch (err) {
      console.error('Batch ZIP failed', err);
      toast(L('batch_error_toast'), true);
      if (els.batchStatus) els.batchStatus.textContent = '';
    } finally {
      S = prevS;
      batchBusy = false;
      if (els.batchZipBtn) els.batchZipBtn.disabled = false;
    }
  }

  /* ------------------------------------------------------------------ */
  /*  Wiring                                                            */
  /* ------------------------------------------------------------------ */

  function $(id) { return document.getElementById(id); }

  function cacheEls() {
    var ids = ['langSelect', 'navToggle', 'siteNav', 'workspace', 'tabEdit', 'tabPreview',
      'convertQuoteBtn', 'convertReceiptBtn', 'sampleBtn', 'clearBtn', 'downloadBtn', 'downloadBtnBottom',
      'presetSelect', 'currencySelect', 'numberLabel', 'numberInput', 'regenNumberBtn',
      'issueDateLabel', 'issueDateInput', 'dueDateWrap', 'dueDateLabel', 'dueDateInput',
      'payMethodWrap', 'payMethodLabel', 'paymentMethodInput', 'refLabel', 'refInput',
      'themeColorInput', 'swatches', 'logoInput', 'logoChooseBtn', 'logoRemoveBtn', 'logoName',
      'bizName', 'bizRep', 'bizRepLabel', 'bizReg', 'bizRegLabel', 'bizEmail', 'bizPhone', 'bizAddress', 'bizWebsite',
      'clientHeading', 'clientNameLabel', 'clientName', 'clientContact', 'clientReg', 'clientRegLabel',
      'clientEmail', 'clientPhone', 'clientAddress',
      'itemsList', 'addItemBtn', 'discountMode', 'discountValue', 'taxRateLabel', 'taxRateInput',
      'reverseChargeRow', 'reverseChargeInput', 'paidWrap', 'paidInput', 'paymentInput', 'notesInput',
      'jsonExportBtn', 'jsonImportBtn', 'jsonInput', 'docPreview', 'toast',
      'proBuyBtn', 'proActivateBtn', 'proState', 'proModal', 'proModalClose', 'modalBuyBtn', 'proGateNote',
      'modalActivate', 'modalActive', 'modalActiveKey', 'licenseKeyInput', 'btnActivate', 'btnDeactivate', 'licenseStatus',
      'saveClientBtn', 'clientChips', 'clientEmpty', 'saveTemplateBtn', 'templateNameInput', 'templateChips', 'templateEmpty',
      'batchNames', 'batchZipBtn', 'batchStatus'];
    ids.forEach(function (id) { els[id] = $(id); });
  }

  function bindSimple(el, apply) {
    if (!el) return;
    el.addEventListener('input', function () { apply(el.value); renderPreview(); });
  }

  function wire() {
    els.langSelect.addEventListener('change', function () { setLang(els.langSelect.value); });

    els.navToggle.addEventListener('click', function () {
      var nav = els.siteNav;
      var open = nav.classList.toggle('open');
      els.navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    els.siteNav.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', function () { els.siteNav.classList.remove('open'); els.navToggle.setAttribute('aria-expanded', 'false'); });
    });

    document.querySelectorAll('.doc-type-btn').forEach(function (btn) {
      btn.addEventListener('click', function () { setDocType(btn.getAttribute('data-doctype')); });
    });
    els.convertQuoteBtn.addEventListener('click', convertQuoteToInvoice);
    els.convertReceiptBtn.addEventListener('click', convertInvoiceToReceipt);
    els.sampleBtn.addEventListener('click', loadSample);
    els.clearBtn.addEventListener('click', clearAll);
    els.downloadBtn.addEventListener('click', downloadPdf);
    els.downloadBtnBottom.addEventListener('click', downloadPdf);

    els.tabEdit.addEventListener('click', function () {
      els.workspace.dataset.tab = 'edit';
      els.tabEdit.classList.add('active'); els.tabPreview.classList.remove('active');
      els.tabEdit.setAttribute('aria-pressed', 'true'); els.tabPreview.setAttribute('aria-pressed', 'false');
    });
    els.tabPreview.addEventListener('click', function () {
      els.workspace.dataset.tab = 'preview';
      els.tabPreview.classList.add('active'); els.tabEdit.classList.remove('active');
      els.tabPreview.setAttribute('aria-pressed', 'true'); els.tabEdit.setAttribute('aria-pressed', 'false');
      els.docPreview.scrollIntoView({ block: 'nearest' });
    });

    els.presetSelect.addEventListener('change', function () { applyPreset(els.presetSelect.value); });
    els.currencySelect.addEventListener('change', function () { S.meta.currency = els.currencySelect.value; renderPreview(); });
    bindSimple(els.numberInput, function (v) { S.meta.number = v; });
    els.regenNumberBtn.addEventListener('click', function () {
      S.meta.number = incrementNumber(S.meta.number);
      els.numberInput.value = S.meta.number;
      renderPreview();
      toast(L('toast_copy_number'));
    });
    els.issueDateInput.addEventListener('change', function () { S.meta.issueDate = els.issueDateInput.value; renderPreview(); });
    els.dueDateInput.addEventListener('change', function () { S.meta.dueDate = els.dueDateInput.value; renderPreview(); });
    bindSimple(els.paymentMethodInput, function (v) { S.meta.paymentMethod = v; });
    bindSimple(els.refInput, function (v) { S.meta.ref = v; });

    els.themeColorInput.addEventListener('input', function () { S.theme = els.themeColorInput.value; updateSwatches(); renderPreview(); });
    els.swatches.addEventListener('click', function (e) {
      var b = e.target.closest('.swatch'); if (!b) return;
      S.theme = b.getAttribute('data-color'); updateSwatches(); renderPreview();
    });
    els.logoChooseBtn.addEventListener('click', function () { els.logoInput.click(); });
    els.logoInput.addEventListener('change', function () { handleLogoFile(els.logoInput.files && els.logoInput.files[0]); });
    els.logoRemoveBtn.addEventListener('click', function () {
      S.logo = null; els.logoName.textContent = L('logo_none'); els.logoRemoveBtn.hidden = true; els.logoInput.value = ''; renderPreview();
    });

    bindSimple(els.bizName, function (v) { S.business.name = v; });
    bindSimple(els.bizRep, function (v) { S.business.rep = v; });
    bindSimple(els.bizReg, function (v) { S.business.regNo = v; });
    bindSimple(els.bizEmail, function (v) { S.business.email = v; });
    bindSimple(els.bizPhone, function (v) { S.business.phone = v; });
    bindSimple(els.bizAddress, function (v) { S.business.address = v; });
    bindSimple(els.bizWebsite, function (v) { S.business.website = v; });
    bindSimple(els.clientName, function (v) { S.client.name = v; });
    bindSimple(els.clientContact, function (v) { S.client.contact = v; });
    bindSimple(els.clientReg, function (v) { S.client.regNo = v; });
    bindSimple(els.clientEmail, function (v) { S.client.email = v; });
    bindSimple(els.clientPhone, function (v) { S.client.phone = v; });
    bindSimple(els.clientAddress, function (v) { S.client.address = v; });

    els.addItemBtn.addEventListener('click', function () {
      S.items.push({ desc: '', qty: 1, price: 0 });
      renderItems();
      renderPreview();
      var rows = els.itemsList.querySelectorAll('.item-row');
      var last = rows[rows.length - 1];
      if (last) { var inp = last.querySelector('.item-desc'); if (inp) inp.focus(); }
    });

    els.discountMode.addEventListener('change', function () {
      S.discount.mode = els.discountMode.value;
      els.discountValue.disabled = S.discount.mode === 'none';
      if (S.discount.mode === 'none') { S.discount.value = 0; els.discountValue.value = 0; }
      renderPreview();
    });
    bindSimple(els.discountValue, function (v) { if (S.discount.mode !== 'none') S.discount.value = num(v); });
    bindSimple(els.taxRateInput, function (v) { S.tax.rate = num(v); });
    els.reverseChargeInput.addEventListener('change', function () { S.tax.reverseCharge = els.reverseChargeInput.checked; renderPreview(); });
    bindSimple(els.paidInput, function (v) { S.paid = num(v); });
    bindSimple(els.paymentInput, function (v) { S.payment = v; });
    bindSimple(els.notesInput, function (v) { S.notes = v; });

    els.jsonExportBtn.addEventListener('click', exportJson);
    els.jsonImportBtn.addEventListener('click', function () { els.jsonInput.click(); });
    els.jsonInput.addEventListener('change', function () {
      var f = els.jsonInput.files && els.jsonInput.files[0];
      if (!f) return;
      f.text().then(function (text) {
        try { importJsonText(text); toast(L('toast_json_loaded')); }
        catch (e) { toast(L('toast_json_error'), true); }
      }).catch(function () { toast(L('toast_json_error'), true); })
        .finally(function () { els.jsonInput.value = ''; });
    });

    /* Pro license modal + Gumroad CTA tracking */
    if (els.proModal) {
      els.proModal.addEventListener('click', function (e) { if (e.target === els.proModal) closeProModal(); });
    }
    if (els.proModalClose) els.proModalClose.addEventListener('click', closeProModal);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && els.proModal && !els.proModal.hidden) closeProModal();
    });
    document.querySelectorAll('[data-open-pro]').forEach(function (b) {
      b.addEventListener('click', function () { openProModal('section'); });
    });
    document.querySelectorAll('[data-pro-buy]').forEach(function (a) {
      a.addEventListener('click', function () { track('pro_cta_click', { placement: a.getAttribute('data-pro-buy') || 'link' }); });
    });
    if (els.btnActivate) els.btnActivate.addEventListener('click', function () {
      activateLicense(els.licenseKeyInput ? els.licenseKeyInput.value : '');
    });
    if (els.licenseKeyInput) els.licenseKeyInput.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') { ev.preventDefault(); activateLicense(els.licenseKeyInput.value); }
    });
    if (els.btnDeactivate) els.btnDeactivate.addEventListener('click', function () { deactivatePro(false); });

    /* Client address book, templates, batch invoices */
    if (els.saveClientBtn) els.saveClientBtn.addEventListener('click', saveCurrentClient);
    if (els.saveTemplateBtn) els.saveTemplateBtn.addEventListener('click', saveTemplate);
    if (els.batchZipBtn) els.batchZipBtn.addEventListener('click', runBatchZip);
  }

  function init() {
    cacheEls();
    ensureCurrencyOptions();
    initState();
    wire();
    applyI18n();
    syncForm();
    renderPreview();
    loadStoredClients();
    loadStoredTemplates();
    renderClients();
    renderTemplates();
    initPro();

    // Debug / test hooks (no effect on normal use)
    window.__invoorbit = {
      getState: function () { return S; },
      computeDoc: computeDoc,
      totalsRows: totalsRows,
      buildPdf: buildPdf,
      setLang: setLang,
      applyPreset: applyPreset,
      setDocType: setDocType,
      convertQuoteToInvoice: convertQuoteToInvoice,
      convertInvoiceToReceipt: convertInvoiceToReceipt,
      loadSample: loadSample,
      clearAll: clearAll,
      exportJson: exportJson,
      importJsonText: importJsonText,
      getPro: function () { return pro; },
      openProModal: openProModal,
      closeProModal: closeProModal,
      activateLicense: activateLicense,
      deactivatePro: deactivatePro,
      saveCurrentClient: saveCurrentClient,
      loadClient: loadClient,
      deleteClient: deleteClient,
      getClients: function () { return savedClients; },
      saveTemplate: saveTemplate,
      loadTemplate: loadTemplate,
      deleteTemplate: deleteTemplate,
      getTemplates: function () { return savedTemplates; },
      runBatchZip: runBatchZip,
      buildZip: buildZip,
      maskKey: maskKey,
      renderPreview: renderPreview
    };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
