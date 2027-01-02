// Remembers which stores a visitor has hidden, in a cookie the server reads.
(function () {
    const COOKIE = 'hidden_stores';

    function read() {
        const match = document.cookie.match(/(?:^|; )hidden_stores=([\d.]*)/);
        return new Set(match ? match[1].split('.').filter(Boolean) : []);
    }

    function saveAndReload(hidden) {
        const age = hidden.size ? 60 * 60 * 24 * 365 : 0;
        const secure = location.protocol === 'https:' ? '; secure' : '';
        document.cookie = COOKIE + '=' + [...hidden].join('.') +
            '; path=/; max-age=' + age + '; samesite=lax' + secure;
        // A different set of stores means different pages, so go back to the first.
        const url = new URL(location.href);
        url.searchParams.delete('page');
        url.searchParams.delete('hidden');
        url.hash = '';
        if (url.href === location.href) location.reload();
        else location.assign(url);
    }

    // Delegated, because DataTables adds and removes rows.
    document.addEventListener('click', function (event) {
        const button = event.target.closest('.hide-store, .show-store, #showAllStores, [data-check]');
        if (!button) return;
        if (button.dataset.check) {
            document.querySelectorAll('#storePanel input').forEach(function (box) {
                box.checked = button.dataset.check === 'all';
            });
            return;
        }
        const hidden = read();
        if (button.id === 'showAllStores') hidden.clear();
        else if (button.classList.contains('hide-store')) hidden.add(button.dataset.store);
        else hidden.delete(button.dataset.store);
        saveAndReload(hidden);
    });

    const panel = document.getElementById('storePanel');
    if (panel) panel.addEventListener('submit', function (event) {
        event.preventDefault();
        const hidden = read();
        panel.querySelectorAll('input').forEach(function (box) {
            if (box.checked) hidden.delete(box.value);
            else hidden.add(box.value);
        });
        saveAndReload(hidden);
    });
})();
