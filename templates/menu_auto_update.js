// The build in this document, not the last version seen by another tab.
const displayedBuild = {{ build_id|default(version|default(''))|tojson }};
if (displayedBuild) {
    let checking = false;
    let lastInput = Date.now();
    for (const event of ['pointerdown', 'keydown', 'input', 'scroll']) {
        document.addEventListener(event, () => { lastInput = Date.now(); }, {capture: true, passive: true});
    }
    const busy = () => document.hidden || document.querySelector('dialog[open], #menuModal.active') ||
        document.activeElement?.matches('input, textarea, [contenteditable=true]');

    async function checkMenuBuild(onReturn) {
        if (checking || busy() || (!onReturn && Date.now() - lastInput < 60000)) return;
        const inputAtStart = lastInput;
        checking = true;
        try {
            const response = await fetch('/api/version', {cache: 'no-store'});
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const {build, version} = await response.json();
            const target = build || version;
            if (!target || target === displayedBuild || busy() || lastInput !== inputAtStart) return;
            const transition = `${displayedBuild}:${target}`;
            if (history.state?.lunchReload === transition) return;
            const state = {...history.state, lunchReload: transition};
            {% if request.endpoint == 'display' %}
            state.lunchMenuRestore = {
                search: restaurantSearch.value,
                selections: Object.fromEntries(Array.from(document.querySelectorAll('.view-bar-card select[id]'),
                    select => [select.id, select.value])),
                favorites: onlyFavorites, view: displayView, y: window.scrollY
            };
            {% endif %}
            history.replaceState(state, '');
            location.reload();
        } catch (error) {
            console.warn('Menu update check failed:', error);
        } finally {
            checking = false;
        }
    }
    document.addEventListener('visibilitychange', () => { if (!document.hidden) checkMenuBuild(true); });
    window.addEventListener('pageshow', event => { if (event.persisted) checkMenuBuild(true); });
    setInterval(() => checkMenuBuild(false), 5 * 60000);
    checkMenuBuild(true);
}
