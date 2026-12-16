    function menuRawText(m) {
        const raw = (currentLang === 'en' && m.menu_en) ? m.menu_en : (m.menu || '');
        if (isZataRestaurant(m.name, raw, m.url)) return filterZataText(raw, currentLang);
        if (isGCRestaurant(m.name, raw, m.url)) return filterGCText(raw, currentLang);
        return raw;
    }
