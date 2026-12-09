// Dashboard
document.querySelectorAll('[data-shell]').forEach(function (s) {
    var m = s.querySelector('.mn'); function set(o) { s.classList.toggle('open', o); m.setAttribute('aria-expanded', o); if (o) s.querySelector('.sb a').focus() }
    m.addEventListener('click', function () { set(true) }); s.querySelectorAll('.cls,[data-close]').forEach(function (x) { x.addEventListener('click', function () { set(false); m.focus() }) });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && s.classList.contains('open')) { set(false); m.focus() } })
});

// Manage accounts
document.querySelectorAll('.db10').forEach(function (s) {
    s.querySelectorAll('.rm').forEach(function (b) { b.addEventListener('click', function () { var li = b.closest('li'); li.remove() }) });
    var q = s.querySelector('.ls input[type=search]'); q.addEventListener('input', function () { var t = q.value.toLowerCase(); s.querySelectorAll('.ls li').forEach(function (li) { li.hidden = t && li.textContent.toLowerCase().indexOf(t) < 0 }) });
    var c = s.querySelector('.cp'); c.addEventListener('click', function () { (navigator.clipboard ? navigator.clipboard.writeText('https://' + s.querySelector('code').textContent) : Promise.reject()).catch(function () { }).finally(function () { c.lastChild.textContent = ' Copied' }) })
});

// User table
document.querySelectorAll('.db2').forEach(function (s) {
    var tb = s.querySelector('tbody'), rows = [].slice.call(tb.rows), q = s.querySelector('input[type=search]'), f = 'All';
    function filter() { var t = q.value.toLowerCase(), n = 0; rows.forEach(function (r) { var ok = (f === 'All' || r.dataset.status === f) && (!t || r.textContent.toLowerCase().indexOf(t) > -1); r.hidden = !ok; if (ok) n++ }); s.querySelector('.empty').hidden = n > 0 }
    q.addEventListener('input', filter);
    s.querySelectorAll('.flt button').forEach(function (b) { b.addEventListener('click', function () { f = b.dataset.f; s.querySelectorAll('.flt button').forEach(function (x) { x.setAttribute('aria-pressed', x === b) }); filter() }) });
    s.querySelectorAll('.sort').forEach(function (b) {
    b.addEventListener('click', function () {
        var k = b.dataset.k, dir = b.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending';
        s.querySelectorAll('.sort').forEach(function (x) { x.setAttribute('aria-sort', 'none') }); b.setAttribute('aria-sort', dir);
        rows.sort(function (a, c) { var x = a.dataset[k], y = c.dataset[k]; if (k === 'ltv') { x = +x; y = +y } if (k === 'date') { x = Date.parse(x); y = Date.parse(y) } return (x > y ? 1 : x < y ? -1 : 0) * (dir === 'ascending' ? 1 : -1) }); rows.forEach(function (r) { tb.appendChild(r) })
    })
    });
    var all = s.querySelector('.all'), boxes = [].slice.call(tb.querySelectorAll('input'));
    function sel() { var n = boxes.filter(function (b) { return b.checked }).length; s.querySelectorAll('.sel-n').forEach(function (e) { e.textContent = n }); s.querySelector('.bulk').hidden = !n; all.checked = n === boxes.length; all.indeterminate = n > 0 && n < boxes.length; boxes.forEach(function (b) { b.closest('tr').classList.toggle('sel', b.checked) }) }
    boxes.forEach(function (b) { b.addEventListener('change', sel) }); all.addEventListener('change', function () { boxes.forEach(function (b) { if (!b.closest('tr').hidden) b.checked = all.checked }); sel() })
});

// Settings
document.querySelectorAll('[role="tablist"]').forEach(function (tl) {
    var tabs = [].slice.call(tl.querySelectorAll('[role="tab"]'));
    function sel(t) { tabs.forEach(function (x) { var on = x === t; x.setAttribute('aria-selected', on); x.tabIndex = on ? 0 : -1; var p = document.getElementById(x.getAttribute('aria-controls')); if (p) p.hidden = !on }); }
    tabs.forEach(function (t, i) { t.addEventListener('click', function () { sel(t) }); t.addEventListener('keydown', function (e) { var k = e.key, n = null; if (k === 'ArrowRight' || k === 'ArrowDown') n = tabs[(i + 1) % tabs.length]; if (k === 'ArrowLeft' || k === 'ArrowUp') n = tabs[(i - 1 + tabs.length) % tabs.length]; if (k === 'Home') n = tabs[0]; if (k === 'End') n = tabs[tabs.length - 1]; if (n) { e.preventDefault(); sel(n); n.focus() } }) });
});
document.querySelectorAll('.db4 form').forEach(function (f) {
    var bar = f.querySelector('.save'); f.addEventListener('input', function () { bar.hidden = false }); f.addEventListener('reset', function () { bar.hidden = true }); f.addEventListener('submit', function () { bar.hidden = true });
    var ta = f.querySelector('textarea'), c = f.querySelector('.cnt'); ta.addEventListener('input', function () { c.textContent = ta.value.length + ' / 160' })
});


// Bookings
document.querySelectorAll('.db12 .ci').forEach(function (b) { b.addEventListener('click', function () { b.classList.add('done'); b.textContent = 'Checked in'; var bd = b.parentElement.querySelector('.bd'); bd.className = 'bd g'; bd.textContent = 'Checked in' }) });
document.querySelectorAll('.db12 .flt').forEach(function (g) { g.querySelectorAll('button').forEach(function (b) { b.addEventListener('click', function () { g.querySelectorAll('button').forEach(function (x) { x.setAttribute('aria-pressed', x === b) }) }) }) });

// Analytics-Expand
document.querySelectorAll('.db3 .plot').forEach(function (p) {
    var pts = p.dataset.pts.split(';').map(function (s) { return s.split(',').map(Number) }), svg = p.querySelector('svg'), pt = p.querySelector('.pt'), tip = p.querySelector('.tip'), vl = p.querySelector('.vl');
    var days = ['Oct 9', 'Oct 10', 'Oct 11', 'Oct 12', 'Oct 13', 'Oct 14', 'Oct 15', 'Oct 16', 'Oct 17', 'Oct 18', 'Oct 19', 'Oct 20', 'Oct 21', 'Oct 22'];
    function show(i) { var r = svg.getBoundingClientRect(), x = pts[i][0] / 700 * r.width, y = pts[i][1] / 240 * r.height; pt.style.display = 'block'; pt.style.left = x + 'px'; pt.style.top = y + 'px'; tip.hidden = false; tip.style.left = x + 'px'; tip.style.top = y + 'px'; tip.innerHTML = '<b>' + pts[i][2].toLocaleString('en-US') + ' visitors</b>' + days[i]; vl.setAttribute('x1', pts[i][0]); vl.setAttribute('x2', pts[i][0]); vl.setAttribute('opacity', 1) }
    p.addEventListener('pointermove', function (e) { var r = svg.getBoundingClientRect(), i = Math.round((e.clientX - r.left) / r.width * (pts.length - 1)); show(Math.max(0, Math.min(pts.length - 1, i))) });
    p.addEventListener('pointerleave', function () { pt.style.display = 'none'; tip.hidden = true; vl.setAttribute('opacity', 0) });
    p.tabIndex = 0; var k = pts.length - 1; p.addEventListener('keydown', function (e) { if (e.key === 'ArrowLeft') k = Math.max(0, k - 1); else if (e.key === 'ArrowRight') k = Math.min(pts.length - 1, k + 1); else return; e.preventDefault(); show(k) }); p.addEventListener('focus', function () { show(k) }); p.addEventListener('blur', function () { p.dispatchEvent(new Event('pointerleave')) })
});