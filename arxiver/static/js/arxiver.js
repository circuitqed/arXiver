(function () {
  'use strict';
  var $ = function (s, root) { return (root || document).querySelector(s); };
  var all = function (s, root) { return Array.from((root || document).querySelectorAll(s)); };

  // --- Maths: only load the renderer on pages that contain some.
  var main = $('main');
  var katex = document.body.dataset.katex;
  function load(tag, attrs) {
    return new Promise(function (resolve, reject) {
      var el = document.createElement(tag);
      Object.assign(el, attrs, { onload: resolve, onerror: reject });
      document.head.append(el);
    });
  }
  var renderer;
  function loadRenderer() {
    return renderer = renderer || Promise.all([
      load('link', { rel: 'stylesheet', href: katex + 'katex-swap.min.css' }),
      load('script', { src: katex + 'katex.min.js' })
        .then(function () { return load('script', { src: katex + 'auto-render.min.js' }); })
    ]);
  }
  // Keep "MoTe" and its subscript, or a formula and its comma, on one line.
  function keepTogether(math) {
    var before = math.previousSibling, after = math.nextSibling;
    var head = before && before.nodeType === 3 && before.data.match(/[^\s\u2013\u2014-]+$/);
    var tail = after && after.nodeType === 3 && after.data.match(/^[^\s\u2013\u2014-]+/);
    // In "WSe$_2$/MoTe$_2$" the first formula has already taken "/MoTe".
    if (before && before.className === 'together' && before.lastChild.nodeType === 3 && before.textContent.length < 60) {
      before.append(math);
      if (tail && tail[0].length <= 14) { after.data = after.data.slice(tail[0].length); before.append(tail[0]); }
      return;
    }
    if (!head && !tail || (head ? head[0].length : 0) + (tail ? tail[0].length : 0) > 14) return;
    var span = document.createElement('span');
    span.className = 'together';
    math.replaceWith(span);
    if (head) { before.data = before.data.slice(0, -head[0].length); span.append(head[0]); }
    span.append(math);
    if (tail) { after.data = after.data.slice(tail[0].length); span.append(tail[0]); }
  }
  function renderMaths(root) {
    if (!root || !/\$|\\\(|\\\[/.test(root.textContent)) return;
    loadRenderer().then(function () {
      all('[data-tex]', root).forEach(function (el) {
        window.renderMathInElement(el, {
          delimiters: [
            { left: '$$', right: '$$', display: true }, { left: '\\[', right: '\\]', display: true },
            { left: '$', right: '$', display: false }, { left: '\\(', right: '\\)', display: false }
          ],
          throwOnError: false, errorColor: 'inherit'
        });
        all('.katex', el).forEach(function (math) {
          // Long formulas have to be able to wrap on a phone.
          if (math.textContent.length < 60 && !math.closest('.katex-display')) {
            keepTogether(math.parentNode.childNodes.length === 1 && math.parentNode !== el ? math.parentNode : math);
          }
        });
      });
      offerMore(root);
    }).catch(function () { /* The TeX source stays readable. */ });
  }

  // --- Abstracts and long author lists open in place.
  function toggle(button) {
    var open = !$('#' + button.getAttribute('aria-controls')).classList.toggle('short');
    button.setAttribute('aria-expanded', open);
    button.dataset.label = button.dataset.label || button.textContent;
    button.textContent = open ? 'Show less' : button.dataset.label;
  }
  document.addEventListener('click', function (e) {
    var button = e.target.closest('.more');
    if (button) return toggle(button);
    var abstract = e.target.closest('.abstract.short');
    if (abstract && !String(getSelection())) toggle($('[aria-controls="' + abstract.id + '"]'));
  });
  // Offer "more" only where something is cut off. Maths changes the height.
  function offerMore(root) {
    all('.more[aria-expanded=false]', root).forEach(function (button) {
      var text = $('#' + button.getAttribute('aria-controls'));
      button.hidden = text.scrollHeight <= text.clientHeight + 2;
    });
  }
  if (main) { offerMore(main); renderMaths(main); }
  // Folding or unfolding a phone changes the width without a reload, so what
  // is cut off changes too.
  var lastWidth = innerWidth, resizing;
  addEventListener('resize', function () {
    if (innerWidth === lastWidth) return;
    lastWidth = innerWidth;
    clearTimeout(resizing);
    resizing = setTimeout(function () { if (main) offerMore(main); }, 150);
  });

  // --- Account menu closes when you click elsewhere or press Escape.
  var account = $('details.account');
  if (account) {
    document.addEventListener('click', function (e) { if (!account.contains(e.target)) account.open = false; });
    account.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { account.open = false; $('summary', account).focus(); }
    });
  }
  var current = $('.tabs [aria-current]');
  if (current) current.parentNode.parentNode.scrollLeft = current.offsetLeft - 16;

  // --- Author page: collaborators load when opened.
  all('details[data-src]').forEach(function (details) {
    details.addEventListener('toggle', function () {
      if (!details.open || details.dataset.loaded) return;
      details.dataset.loaded = 1;
      var body = $('div', details);
      fetch(details.dataset.src).then(function (r) { if (!r.ok) throw r; return r.text(); })
        .then(function (html) { body.innerHTML = html; })
        .catch(function () {
          delete details.dataset.loaded;
          body.textContent = 'Could not load this. Close it and open it again to retry.';
        });
    });
  });

  // --- Follow an author
  var dialog = $('#follow');
  function openFollow(params) {
    dialog.innerHTML = '<p class="note">Loading</p>';
    dialog.showModal();
    fetch('/follow?' + new URLSearchParams(params)).then(function (r) { if (!r.ok) throw r; return r.text(); })
      .then(function (html) {
        dialog.innerHTML = html;
        var first = $('input:not([type=hidden])', dialog);
        if (first) first.focus({ preventScroll: true });
        renderMaths(dialog);
      })
      .catch(function () { dialog.innerHTML = '<p>Could not load this author. Press Escape and try again.</p>'; });
  }
  if (dialog) {
    dialog.addEventListener('click', function (e) {
      if (e.target === dialog || e.target.closest('[data-close]')) dialog.close();
    });
    dialog.addEventListener('submit', function (e) {
      e.preventDefault();
      var form = e.target, button = $('[type=submit]', form), error = $('.error', form);
      button.disabled = true;
      error.textContent = '';
      fetch(form.action, { method: 'POST', body: new URLSearchParams(new FormData(form)) })
        .then(function (r) {
          if (r.ok) return location.reload();
          return r.text().then(function (t) { throw new Error(r.status === 400 ? t : ''); });
        })
        .catch(function (err) {
          button.disabled = false;
          error.textContent = err.message && err.name === 'Error' && err.message || 'Could not save. Try again.';
        });
    });
  }
  all('[data-follow]').forEach(function (button) {
    button.addEventListener('click', function () { openFollow({ author_id: button.dataset.follow }); });
  });

  // --- Feed editor
  var editor = $('[data-feed]');
  if (!editor) return;
  var base = '/feed/' + editor.dataset.feed;

  function post(path, data) {
    return fetch(base + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
    }).then(function (r) {
      if (r.ok) return r;
      return r.text().then(function (t) { throw new Error(r.status === 400 ? t : 'Could not save. Try again.'); });
    });
  }

  editor.addEventListener('click', function (e) {
    var button = e.target.closest('[data-remove]');
    if (!button) return;
    var chip = button.parentNode, data = {};
    data[button.dataset.remove] = button.dataset.remove === 'author_id' ? Number(button.value) : button.value;
    chip.hidden = true;
    post(button.dataset.remove === 'author_id' ? '/remove_author' : '/remove_keyword', data)
      .then(function () { chip.remove(); })
      .catch(function () { chip.hidden = false; button.focus(); alert('Could not remove it. Try again.'); });
  });

  // Text box with suggestions. choose(text, item) runs on Enter, click or the button.
  function adder(form, choose) {
    var input = $('input', form), list = $('.suggest', form), items = [], at = -1, timer, asked = 0;
    function close() { list.hidden = true; at = -1; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); }
    function show() {
      list.replaceChildren.apply(list, items.map(function (item, i) {
        var li = document.createElement('li');
        li.id = list.id + i;
        li.setAttribute('role', 'option');
        li.setAttribute('aria-selected', i === at);
        li.textContent = item.label;
        li.addEventListener('mousedown', function (e) { e.preventDefault(); pick(item); });
        return li;
      }));
      list.hidden = !items.length;
      input.setAttribute('aria-expanded', !list.hidden);
      if (at >= 0) input.setAttribute('aria-activedescendant', list.id + at);
      if (!list.hidden) reveal();
    }
    // On a phone the list can open below the screen's edge or under the
    // keyboard: scroll it into view, but never the text box out of it.
    function reveal() {
      var view = window.visualViewport, top = view ? view.offsetTop : 0;
      var bottom = top + (view ? view.height : innerHeight);
      var by = Math.min(list.getBoundingClientRect().bottom + 8 - bottom,
                        input.getBoundingClientRect().top - 8 - top);
      if (by > 0) scrollBy(0, by);
    }
    function pick(item) {
      var text = item ? item.label : input.value.trim();
      clearTimeout(timer); asked++; close();
      if (text) choose(text, item);
    }
    input.addEventListener('input', function () {
      clearTimeout(timer);
      var q = input.value.trim(), mine = ++asked;
      if (q.length < 2) { items = []; return close(); }
      timer = setTimeout(function () {
        fetch(form.dataset.suggest + '?q=' + encodeURIComponent(q)).then(function (r) { return r.json(); })
          .then(function (found) { if (mine === asked) { items = found; at = -1; show(); } })
          .catch(close);
      }, 150);
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') close();
      if (list.hidden || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp')) return;
      e.preventDefault();
      at = (at + (e.key === 'ArrowDown' ? 1 : items.length) + (at < 0 && e.key === 'ArrowUp' ? 1 : 0)) % items.length;
      show();
    });
    input.addEventListener('blur', close);
    form.addEventListener('submit', function (e) { e.preventDefault(); pick(at >= 0 ? items[at] : null); });
  }

  adder($('#add-author'), function (text, item) {
    var params = item ? { author_id: item.id } : { name: text };
    params.feed_id = editor.dataset.feed;
    openFollow(params);
  });

  var keywordForm = $('#add-keyword');
  adder(keywordForm, function (text) {
    var button = $('button', keywordForm), error = $('.error', keywordForm);
    button.disabled = true;
    error.textContent = '';
    post('/add_keyword', { keyword: text }).then(function () { location.reload(); })
      .catch(function (err) { button.disabled = false; error.textContent = err.message; });
  });
}());
