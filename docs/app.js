/* Fictional Bands — Suno Listening Showcase.
 * Dynamic DOM is built with createElement + textContent only (no HTML string injection).
 * Suno URLs are validated before they reach iframe.src / a.href. */
(function () {
  'use strict';

  var CATALOG = window.FICTIONAL_BANDS_CATALOG;
  var RAW_PLAYABLE = window.FICTIONAL_BANDS_PLAYABLE;
  var PAGE_SIZE = 48;

  var EMBED_PREFIX = 'https://suno.com/embed/';
  var SONG_PREFIX = 'https://suno.com/song/';
  var UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function safeSunoUrl(url, prefix) {
    if (typeof url !== 'string' || url.indexOf(prefix) !== 0) return null;
    return UUID_RE.test(url.slice(prefix.length)) ? url : null;
  }

  function isPlainObject(v) {
    return v !== null && typeof v === 'object' && !Array.isArray(v);
  }

  var PLAYABLE = isPlainObject(RAW_PLAYABLE) ? RAW_PLAYABLE : {};

  function playableFor(id) {
    return Object.prototype.hasOwnProperty.call(PLAYABLE, id) ? PLAYABLE[id] : null;
  }

  /* Clips that can actually be played or opened on Suno; drops null / malformed entries. */
  function validClips(band) {
    var clips = band && Array.isArray(band.clips) ? band.clips : [];
    return clips.filter(function (clip) {
      return isPlainObject(clip) &&
        !!(safeSunoUrl(clip.embedUrl, EMBED_PREFIX) || safeSunoUrl(clip.songUrl, SONG_PREFIX));
    });
  }

  function listOf(value) { return Array.isArray(value) ? value : []; }

  function isNum(n) { return typeof n === 'number' && isFinite(n); }

  function fmtBpm(n) { return isNum(n) ? (Math.round(n) === n ? String(n) : n.toFixed(1)) : null; }

  function fmtDuration(s) {
    if (!isNum(s) || s < 0) return null;
    var t = Math.round(s);
    var sec = t % 60;
    return Math.floor(t / 60) + ':' + (sec < 10 ? '0' : '') + sec;
  }

  function fold(s) {
    return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  }

  function prefersReducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function scrollToId(id) {
    var target = $(id);
    if (target) target.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' });
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  function setList(node, items, className) {
    clear(node);
    listOf(items).forEach(function (item) {
      var text = String(item || '').trim();
      if (text) { var li = el('li', className, text); node.appendChild(li); }
    });
  }

  /* ---------------------------------------------------------------- data */

  var bands = (CATALOG && Array.isArray(CATALOG.bands) ? CATALOG.bands : []).filter(function (b) {
    return isPlainObject(b) && typeof b.id === 'string' && typeof b.bandName === 'string';
  });
  var stats = (CATALOG && isPlainObject(CATALOG.stats)) ? CATALOG.stats : {};

  function isPlayable(b) {
    return !!(b && b.hasSuno && validClips(playableFor(b.id)).length > 0);
  }

  /* Not yet generated on Suno: never lists a band that has takes, even if playable.js fails to load. */
  function isUnrecorded(b) {
    return !!(b && !b.hasSuno && !isPlayable(b));
  }

  function fmtCount(n) { return isNum(n) ? n.toLocaleString() : '–'; }

  function renderStats() {
    var playableCount = bands.filter(isPlayable).length;
    var unrecordedCount = bands.filter(isUnrecorded).length;
    $('stat-total').textContent = fmtCount(stats.totalBands);
    $('stat-playable').textContent = fmtCount(stats.playableBands);
    $('stat-takes').textContent = fmtCount(stats.totalClips);
    $('stat-unrecorded').textContent = fmtCount(unrecordedCount);
    $('tab-playable').textContent = 'Playable on Suno (' + fmtCount(playableCount) + ')';
    $('tab-unrecorded').textContent = 'To Generate (' + fmtCount(unrecordedCount) + ')';
    $('tab-all').textContent = 'All Bands (' + fmtCount(bands.length) + ')';
  }

  /* -------------------------------------------------------------- player */

  var player = { band: null, clips: [], take: 0 };

  function loadBand(id) {
    var band = playableFor(id);
    var clips = validClips(band);
    if (!isPlainObject(band) || !clips.length) return false;
    player.band = band;
    player.clips = clips;
    player.take = 0;
    renderPlayer();
    return true;
  }

  function renderPlayer() {
    var band = player.band;
    $('player-empty').hidden = !!band;
    $('player-body').hidden = !band;
    if (!band) return;

    $('player-heading').textContent = band.bandName || '';
    var sub = [];
    if (band.title) sub.push('“' + band.title + '”');
    if (band.genreName) sub.push(band.genreName);
    $('player-sub').textContent = sub.join(' · ');

    setList($('player-instruments'), band.instruments, 'chip');
    $('player-vibe').textContent = band.vibe || '';
    $('player-style').textContent = band.stylePrompt || '';
    $('copy-style').hidden = !band.stylePrompt;
    $('copy-status').textContent = '';

    var switcher = $('take-switcher');
    clear(switcher);
    player.clips.forEach(function (clip, i) {
      var btn = el('button', 'take-btn', 'Take ' + (clip.take || i + 1));
      btn.type = 'button';
      btn.setAttribute('aria-pressed', 'false');
      btn.addEventListener('click', function () { selectTake(i); });
      switcher.appendChild(btn);
    });
    switcher.hidden = player.clips.length < 2;

    selectTake(0);
  }

  function externalLink(href, label, className) {
    var a = el('a', className, label);
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    return a;
  }

  function selectTake(index) {
    var band = player.band;
    if (!band) return;
    var clip = player.clips[index];
    if (!clip) return;
    player.take = index;

    Array.prototype.forEach.call($('take-switcher').children, function (btn, i) {
      btn.setAttribute('aria-pressed', i === index ? 'true' : 'false');
    });

    var iframe = $('main-player-iframe');
    var embed = safeSunoUrl(clip.embedUrl, EMBED_PREFIX);
    if (embed) {
      if (iframe.getAttribute('src') !== embed) iframe.src = embed;
    } else {
      iframe.removeAttribute('src');
    }

    renderOpenLinks();
    renderBadges(band, clip);
  }

  function renderOpenLinks() {
    var clips = player.clips;
    var box = $('open-links');
    clear(box);
    var active = clips[player.take];
    var activeUrl = active && safeSunoUrl(active.songUrl, SONG_PREFIX);
    if (activeUrl) box.appendChild(externalLink(activeUrl, 'Open on Suno ↗', 'btn btn-solid'));

    var others = el('span', 'open-all');
    clips.forEach(function (clip, i) {
      var url = safeSunoUrl(clip.songUrl, SONG_PREFIX);
      if (url) others.appendChild(externalLink(url, 'Take ' + (clip.take || i + 1) + ' ↗'));
    });
    if (clips.length > 1 && others.firstChild) {
      var label = el('span', null, 'All takes:');
      box.appendChild(label);
      box.appendChild(others);
    }
  }

  function renderBadges(band, clip) {
    var row = $('player-badges');
    clear(row);
    function add(text) { if (text) row.appendChild(el('li', 'badge', text)); }
    add(band.genreName);
    var bpm = fmtBpm(isNum(clip.bpm) ? clip.bpm : band.bpm);
    if (bpm) add(bpm + ' BPM');
    add(typeof clip.key === 'string' && clip.key ? clip.key : (typeof band.key === 'string' ? band.key : ''));
    add(fmtDuration(isNum(clip.duration_s) ? clip.duration_s : band.duration_s));
  }

  function copyText(text) {
    function fallback() {
      var ta = document.createElement('textarea');
      ta.className = 'sr-copy';
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.setAttribute('aria-hidden', 'true');
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, text.length);
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      document.body.removeChild(ta);
      return ok;
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return fallback(); });
    }
    return Promise.resolve(fallback());
  }

  function wireCopy() {
    $('copy-style').addEventListener('click', function () {
      var text = player.band && player.band.stylePrompt;
      if (!text) return;
      copyText(text).then(function (ok) {
        $('copy-status').textContent = ok ? 'Copied!' : 'Copy failed — select the text and copy it manually.';
        window.setTimeout(function () { $('copy-status').textContent = ''; }, 2500);
      });
    });
  }

  function showInPlayer(id) {
    if (!loadBand(id)) return;
    scrollToId('listen');
    var heading = $('player-heading');
    if (heading && heading.focus) heading.focus({ preventScroll: true });
  }

  /* ---------------------------------------------------------------- hero */

  var featured = null;

  function renderHero() {
    featured = bands.filter(isPlayable)[0] || null;
    var cta = $('hero-cta');
    if (!featured) {
      cta.textContent = 'Browse the catalog';
      cta.setAttribute('href', '#explore');
      return;
    }
    $('featured').hidden = false;
    $('featured-name').textContent = featured.bandName;
    var meta = [];
    if (featured.title) meta.push('“' + featured.title + '”');
    if (featured.genreName) meta.push(featured.genreName);
    $('featured-meta').textContent = meta.join(' · ');
    $('featured-vibe').textContent = featured.vibe || '';
    cta.textContent = '▶ Listen — ' + featured.bandName + (featured.title ? ' / ' + featured.title : '');
    cta.addEventListener('click', function () { loadBand(featured.id); });
    loadBand(featured.id);
  }

  /* ------------------------------------------------------------ explorer */

  var collator = typeof Intl !== 'undefined' && Intl.Collator ? new Intl.Collator(undefined, { sensitivity: 'base' }) : null;

  var decorated = bands.map(function (b, i) {
    return {
      b: b,
      i: i,
      hay: fold([b.bandName, b.genreName, b.title, b.vibe, listOf(b.ingredients).join(' ')].join(' '))
    };
  });

  var alpha = decorated.slice().sort(function (x, y) {
    var c = collator ? collator.compare(x.b.bandName, y.b.bandName) : (x.b.bandName < y.b.bandName ? -1 : x.b.bandName > y.b.bandName ? 1 : 0);
    return c || x.i - y.i;
  });

  var state = { query: '', tab: 'playable', sort: 'newest', results: [], shown: 0 };

  function computeResults() {
    var base = state.sort === 'az' ? alpha : decorated;
    var terms = fold(state.query).split(/\s+/).filter(Boolean);
    return base.filter(function (d) {
      if (state.tab === 'playable' && !isPlayable(d.b)) return false;
      if (state.tab === 'unrecorded' && !isUnrecorded(d.b)) return false;
      for (var t = 0; t < terms.length; t++) if (d.hay.indexOf(terms[t]) === -1) return false;
      return true;
    });
  }

  function createCard(b) {
    var playable = isPlayable(b);
    var card = el('button', 'band-card' + (playable ? ' is-playable' : ''));
    card.type = 'button';
    var status = playable
      ? '▶ Playable · ' + validClips(playableFor(b.id)).length + (validClips(playableFor(b.id)).length === 1 ? ' take' : ' takes')
      : 'Not recorded yet';
    card.appendChild(el('span', 'card-status', status));
    card.appendChild(el('span', 'card-name', b.bandName));
    if (b.genreName) card.appendChild(el('span', 'card-genre', b.genreName));
    if (b.title) card.appendChild(el('span', 'card-title', '♪ ' + b.title));
    if (b.vibe) card.appendChild(el('span', 'card-vibe', b.vibe));
    var tags = listOf(b.ingredients).slice(0, 3);
    if (tags.length) {
      var tagRow = el('span', 'card-tags');
      tags.forEach(function (t) { tagRow.appendChild(el('span', 'card-tag', t)); });
      card.appendChild(tagRow);
    }
    card.addEventListener('click', function () {
      if (playable) showInPlayer(b.id);
      else openDetail(b, card);
    });
    return card;
  }

  function renderPage() {
    var grid = $('band-grid');
    var slice = state.results.slice(state.shown, state.shown + PAGE_SIZE);
    var frag = document.createDocumentFragment();
    slice.forEach(function (d) { frag.appendChild(createCard(d.b)); });
    grid.appendChild(frag);
    state.shown += slice.length;

    var total = state.results.length;
    $('result-count').textContent = total
      ? 'Showing ' + state.shown.toLocaleString() + ' of ' + total.toLocaleString() + (total === 1 ? ' band' : ' bands')
      : '';
    var remaining = total - state.shown;
    var more = $('load-more');
    more.hidden = remaining <= 0;
    if (remaining > 0) more.textContent = 'Load More (' + remaining.toLocaleString() + ' left)';
  }

  function refresh() {
    clear($('band-grid'));
    state.shown = 0;
    state.results = computeResults();
    $('empty-results').hidden = state.results.length > 0;
    $('pick-random').disabled = state.results.length === 0;
    renderPage();
  }

  function debounce(fn, ms) {
    var timer = null;
    return function () {
      var args = arguments;
      window.clearTimeout(timer);
      timer = window.setTimeout(function () { fn.apply(null, args); }, ms);
    };
  }

  function setTab(tab) {
    state.tab = tab;
    Array.prototype.forEach.call(document.querySelectorAll('.tab'), function (btn) {
      btn.setAttribute('aria-pressed', btn.getAttribute('data-tab') === tab ? 'true' : 'false');
    });
    refresh();
  }

  function wireExplorer() {
    $('search').addEventListener('input', debounce(function (e) {
      state.query = e.target.value;
      refresh();
    }, 120));
    Array.prototype.forEach.call(document.querySelectorAll('.tab'), function (btn) {
      btn.addEventListener('click', function () { setTab(btn.getAttribute('data-tab')); });
    });
    $('sort').addEventListener('change', function (e) {
      state.sort = e.target.value === 'az' ? 'az' : 'newest';
      refresh();
    });
    $('load-more').addEventListener('click', renderPage);
    $('pick-random').addEventListener('click', function () {
      if (!state.results.length) return;
      var d = state.results[Math.floor(Math.random() * state.results.length)];
      if (isPlayable(d.b)) showInPlayer(d.b.id);
      else openDetail(d.b, $('pick-random'));
    });
    if (bands.filter(isPlayable).length === 0) setTab('all');
  }

  /* Playback data missing or inconsistent with the catalog: say so, and never leave the grid empty. */
  function checkPlaybackData() {
    var expected = isNum(stats.playableBands) ? stats.playableBands : 0;
    var usable = bands.filter(isPlayable).length;
    var message = '';
    if (!isPlainObject(RAW_PLAYABLE)) {
      message = 'Playback data failed to load, so the Suno player is unavailable. The catalog below is still browsable.';
    } else if (expected > 0 && usable === 0) {
      message = 'Playback data loaded but contains no playable takes, so the Suno player is unavailable. The catalog below is still browsable.';
    }
    if (message) {
      $('catalog-error').textContent = message;
      $('catalog-error').hidden = false;
      $('player-empty').textContent = 'Playback data is unavailable right now. Browse the catalog below instead.';
    }
  }

  /* -------------------------------------------------------------- detail */

  var detailTrigger = null;
  var activeDetailBand = null;

  function openDetail(b, trigger) {
    detailTrigger = trigger || null;
    activeDetailBand = b;
    $('detail-copy-status').textContent = '';
    $('detail-name').textContent = b.bandName || '';
    $('detail-genre').textContent = b.genreName || '';
    $('detail-title').textContent = b.title ? '♪ ' + b.title : '';
    $('detail-vibe').textContent = b.vibe || '';
    setList($('detail-ingredients'), listOf(b.ingredients), 'chip');
    $('detail-backdrop').hidden = false;
    $('detail').hidden = false;
    $('detail-close').focus();
  }

  function closeDetail() {
    if ($('detail').hidden) return;
    $('detail').hidden = true;
    $('detail-backdrop').hidden = true;
    $('detail-copy-status').textContent = '';
    activeDetailBand = null;
    if (detailTrigger && detailTrigger.focus && document.contains(detailTrigger)) detailTrigger.focus();
    detailTrigger = null;
  }

  function wireDetail() {
    $('detail-copy-seed').addEventListener('click', function () {
      var b = activeDetailBand;
      if (!b) return;
      var lines = [];
      if (b.bandName) lines.push('Band: ' + b.bandName);
      if (b.genreName) lines.push('Genre: ' + b.genreName);
      if (b.title) lines.push('Title: ' + b.title);
      if (b.vibe) lines.push('Vibe: ' + b.vibe);
      var ingredients = listOf(b.ingredients).map(function (s) { return String(s || '').trim(); }).filter(Boolean);
      if (ingredients.length) lines.push('Ingredients: ' + ingredients.join(', '));
      copyText(lines.join('\n')).then(function (ok) {
        $('detail-copy-status').textContent = ok ? 'Copied!' : 'Copy failed — copy the details manually.';
        window.setTimeout(function () { $('detail-copy-status').textContent = ''; }, 2500);
      });
    });
    $('detail-close').addEventListener('click', closeDetail);
    $('detail-backdrop').addEventListener('click', closeDetail);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeDetail();
    });
  }

  /* ---------------------------------------------------------------- init */

  function init() {
    wireCopy();
    wireDetail();
    if (!CATALOG || !Array.isArray(CATALOG.bands)) {
      $('catalog-error').hidden = false;
      $('hero-cta').setAttribute('href', '#explore');
      return;
    }
    renderStats();
    checkPlaybackData();
    renderHero();
    wireExplorer();
    refresh();
  }

  init();
}());
