const dishKey = 'lunch_dish_watches_v1';
const categoryKey = 'lunch_category_watches_v1';
const dishNorm = value => value.normalize('NFC').trim().replace(/\s+/g,' ').toLocaleLowerCase('sv').replace(/ô/g,'o').replace(/é/g,'e');
function dishWatchPattern(terms) {
    const patterns = terms.map(dishNorm).sort((a,b) => b.length-a.length)
        .map(s => s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&').replace(/o/g,'[oô]').replace(/e/g,'[eé]').replace(/ /g,'\\s+'));
    return patterns.length ? new RegExp(patterns.join('|'),'giu') : null;
}
function readWatches(key) {
    try {
        const saved = JSON.parse(localStorage.getItem(key) || '[]');
        if (!Array.isArray(saved)) throw new TypeError('Expected a watch list');
        return saved.filter(v => typeof v === 'string' && v.trim() && v.length <= 80);
    } catch (error) { console.warn('Could not read lunch watches', error); return []; }
}
