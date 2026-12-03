// Builds the "Contents" list on the legal pages from the page's own h2 headings, so the
// list can never drift from the document. The legal text itself is not touched: this only
// adds ids to the headings and a list of links above the first section.
(function () {
    var doc = document.querySelector('.legal-document');
    if (!doc) return;
    var heads = Array.prototype.slice.call(doc.querySelectorAll('h2'));
    if (heads.length < 4) return;

    var used = {};
    function slug(text) {
        var s = text.toLowerCase().replace(/&/g, 'and').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
        var base = s || 'section', id = base, n = 2;
        while (used[id] || document.getElementById(id)) id = base + '-' + n++;
        used[id] = true;
        return id;
    }

    var toc = document.createElement('details');
    toc.className = 'legal-toc';
    // Open on a wide screen, folded on a phone, where the list would fill the first screen.
    toc.open = window.matchMedia('(min-width: 641px)').matches;
    var summary = document.createElement('summary');
    summary.textContent = 'Contents';
    var list = document.createElement('ol');
    heads.forEach(function (h) {
        if (!h.id) h.id = slug(h.textContent);
        var li = document.createElement('li');
        var a = document.createElement('a');
        a.href = '#' + h.id;
        a.textContent = h.textContent.trim();
        li.appendChild(a);
        list.appendChild(li);
    });
    toc.appendChild(summary);
    toc.appendChild(list);

    var nav = document.createElement('nav');
    nav.setAttribute('aria-label', 'Contents');
    nav.appendChild(toc);
    heads[0].parentNode.insertBefore(nav, heads[0]);

    // The ids did not exist when the browser first looked for the address's #section.
    if (location.hash.length > 1) {
        var target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
        if (target) target.scrollIntoView();
    }
})();
