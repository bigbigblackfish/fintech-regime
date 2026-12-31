/* ==========================================================================
   04 · 术语词典 —— 交互
   搜索 / 抽屉目录 / 词条折叠 / 字号 / 主题 / 代码复制 / 回到顶部
   无外部依赖，纯原生 JS。
   ========================================================================== */
(function () {
  'use strict';

  var $  = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var LS = {
    get: function (k) { try { return localStorage.getItem('gloss.' + k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem('gloss.' + k, v); } catch (e) {} }
  };

  var INDEX = [];
  try { INDEX = JSON.parse($('#glossary-index').textContent) || []; } catch (e) { INDEX = []; }

  /* ---------------------------------------------------- 表格横向滚动 */
  function wrapTables() {
    $$('table').forEach(function (t) {
      // 代码示例（<pre>）里的 markdown 表格是「文本内容」，不该被当成真表格包裹
      if (t.closest('pre')) return;
      if (t.parentNode && t.parentNode.classList.contains('table-scroll')) return;
      var box = document.createElement('div');
      box.className = 'table-scroll';
      t.parentNode.insertBefore(box, t);
      box.appendChild(t);
      var hint = document.createElement('p');
      hint.className = 'scroll-hint';
      hint.textContent = '表格可左右滑动查看';
      box.parentNode.insertBefore(hint, box);
    });
  }

  /* ---------------------------------------------------- 抽屉 */
  var drawer = $('#drawer'), scrim = $('#scrim'), menuBtn = $('#menuBtn');
  function setNav(open) {
    document.body.classList.toggle('nav-open', open);
    scrim.hidden = !open;
    menuBtn.setAttribute('aria-expanded', String(open));
  }
  menuBtn.addEventListener('click', function () { setNav(!document.body.classList.contains('nav-open')); });
  $('#closeBtn').addEventListener('click', function () { setNav(false); });
  scrim.addEventListener('click', function () { setNav(false); });
  drawer.addEventListener('click', function (e) { if (e.target.closest('a')) setNav(false); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { setNav(false); hideResults(); }
  });

  /* ---------------------------------------------------- 主题 / 字号 */
  var THEMES = ['auto', 'light', 'dark'], SIZES = [15, 16, 17.5, 19];
  function applyTheme(t) {
    if (t === 'auto') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', t);
    var m = document.querySelector('meta[name="theme-color"]');
    if (m) m.content = (t === 'light' || (t === 'auto' && matchMedia('(prefers-color-scheme: light)').matches))
      ? '#f4f6fa' : '#0a1120';
    LS.set('theme', t);
  }
  $('#themeBtn').addEventListener('click', function () {
    var cur = LS.get('theme') || 'auto';
    applyTheme(THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length]);
  });

  function applySize(px) {
    document.documentElement.style.setProperty('--fs', px + 'px');
    LS.set('size', String(px));
  }
  $('#fontBtn').addEventListener('click', function () {
    var cur = parseFloat(LS.get('size') || 16);
    applySize(SIZES[(SIZES.indexOf(cur) + 1) % SIZES.length]);
  });

  /* ---------------------------------------------------- 代码复制 */
  document.addEventListener('click', function (e) {
    var btn = e.target.closest('.code-copy');
    if (!btn) return;
    var code = btn.closest('.code').querySelector('code');
    var done = function () {
      var old = btn.textContent; btn.textContent = '已复制';
      setTimeout(function () { btn.textContent = old; }, 1400);
    };
    if (navigator.clipboard) {
      navigator.clipboard.writeText(code.innerText).then(done, done);
    } else {
      var ta = document.createElement('textarea');
      ta.value = code.innerText; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); } catch (err) {}
      document.body.removeChild(ta); done();
    }
  });

  /* ---------------------------------------------------- 搜索 */
  var q = $('#q'), results = $('#results'), clearBtn = $('#clearBtn');
  var terms = $$('.term'), secs = $$('.sec');
  var timer = null;

  function esc(s) { return s.replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  function shortTitle(t) {
    return t.replace(/^[A-G]\d+[.．]\s*/, '')
            .replace(/^辨析\s*\d+[：:]\s*/, '')
            .replace(/[`*]/g, '');
  }

  function runSearch(raw) {
    var key = raw.trim().toLowerCase();
    if (!key) {
      document.body.classList.remove('searching');
      terms.forEach(function (t) { t.classList.remove('hit'); });
      $$('.sub-h').forEach(function (h) { h.classList.remove('hit'); });
      secs.forEach(function (s) { s.classList.remove('has-hit'); });
      $('.noresult').classList.remove('show');
      hideResults(); clearBtn.hidden = true; return;
    }
    clearBtn.hidden = false;
    document.body.classList.add('searching');

    var hits = {}, matched = [];
    INDEX.forEach(function (it) {
      if (it.title.toLowerCase().indexOf(key) >= 0 || it.text.toLowerCase().indexOf(key) >= 0) {
        hits[it.id] = it;
        matched.push(it);
      }
    });

    // 词条 / 小节 打标
    terms.forEach(function (t) { t.classList.toggle('hit', !!hits[t.id]); });
    $$('.sub-h').forEach(function (h) { h.classList.toggle('hit', !!hits[h.id]); });
    // 所属大节只要有一个命中就整节保留
    secs.forEach(function (s) {
      var any = !!hits[s.id] ||
        (s.querySelector('.term.hit') !== null) ||
        (s.querySelector('.sub-h.hit') !== null);
      s.classList.toggle('has-hit', any);
    });

    var total = Object.keys(hits).length;
    $('.noresult').classList.toggle('show', total === 0);
    if (total === 0) { $('.noresult').innerHTML = '没有匹配 <b>' + esc(raw.trim()) + '</b> 的词条'; }

    renderResults(matched, raw.trim());
  }

  function renderResults(list, key) {
    if (!list.length) { hideResults(); return; }
    // 词条优先，其次辨析，最后章节；同类按原文顺序
    var rank = { term: 0, diff: 1, sub: 2, section: 3 };
    list = list.slice().sort(function (a, b) {
      if (rank[a.kind] !== rank[b.kind]) return rank[a.kind] - rank[b.kind];
      return a.id < b.id ? -1 : 1;
    }).slice(0, 40);

    var lk = key.toLowerCase();
    results.innerHTML = list.map(function (it) {
      var label = it.kind === 'term' ? it.title.split('. ')[0]
                : it.kind === 'diff' ? '辨析'
                : it.kind === 'sub' ? '§' : '§';
      var name = shortTitle(it.title);
      var at = name.toLowerCase().indexOf(lk);
      var nameHtml = at < 0 ? esc(name)
        : esc(name.slice(0, at)) + '<mark>' + esc(name.slice(at, at + key.length)) +
          '</mark>' + esc(name.slice(at + key.length));
      return '<a href="#' + it.id + '" data-id="' + it.id + '">' +
             '<span class="r-id">' + esc(label) + '</span>' +
             '<span class="r-tx">' + nameHtml + '</span>' +
             '<span class="r-n">' + (it.kind === 'term' || it.kind === 'diff' ? '词条' : '章节') + '</span></a>';
    }).join('');
    results.hidden = false;
  }

  function hideResults() { results.hidden = true; }

  q.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () { runSearch(q.value); }, 110);
  });
  q.addEventListener('focus', function () { if (q.value.trim()) runSearch(q.value); });
  clearBtn.addEventListener('click', function () {
    q.value = ''; runSearch(''); q.focus();
  });
  q.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    var first = results.querySelector('a');
    if (first) { e.preventDefault(); first.click(); }
  });

  // 点击结果 / 目录 / 页内锚点：若是折叠词条则先展开
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (!a) return;
    var id = a.getAttribute('href').slice(1);
    var el = id && document.getElementById(id);
    if (!el) return;
    if (el.tagName === 'DETAILS') el.open = true;
    hideResults();
  });

  // 点遮罩 / 页面空白处收起结果
  document.addEventListener('click', function (e) {
    if (!e.target.closest('.searchwrap')) hideResults();
  });

  /* ---------------------------------------------------- 回到顶部 */
  var topBtn = $('#topBtn');
  topBtn.addEventListener('click', function () {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
  var ticking = false;
  window.addEventListener('scroll', function () {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(function () {
      topBtn.hidden = window.scrollY < 400;
      ticking = false;
    });
  }, { passive: true });

  /* ---------------------------------------------------- 启动 */
  wrapTables();
  applyTheme(LS.get('theme') || 'light');   /* 默认浅色（浅色专业主题为统一风格），◐ 可切换 dark / auto */
  applySize(parseFloat(LS.get('size') || 16));

  // 带 hash 打开时展开目标（hash 里的中文可能是 percent-encoded，需先解码）
  if (location.hash) {
    var raw = location.hash.slice(1);
    var t = null;
    try { t = document.getElementById(decodeURIComponent(raw)) || document.getElementById(raw); }
    catch (e) { t = document.getElementById(raw); }
    if (t && t.tagName === 'DETAILS') {
      t.open = true;
      setTimeout(function () { t.scrollIntoView({ block: 'start' }); }, 60);
    }
  }
})();
