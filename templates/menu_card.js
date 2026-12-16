    function profileHeading(name) {
        const path = profileLinks.get(name);
        return `<h2 class="lab-card-name">${path ? `<a href="${escapeHtml(path)}">${escapeHtml(name)}</a>` : escapeHtml(name)}</h2>`;
    }

    function cardHtml(u, menu, initial = null) {
        const domain = escapeHtml(initial?.domain ?? (() => { try { return new URL(u.url).hostname.replace('www.',''); } catch { return u.url; } })());
        const isFav = isFavorite(u.name);
        const favTitle = isFav ? (currentLang === 'en' ? 'Remove favorite' : 'Ta bort favorit') : (currentLang === 'en' ? 'Add favorite' : 'Lägg till som favorit');
        const heartBtn = `
            <button class="fav-heart-btn ${isFav ? 'is-fav' : ''}"
                    data-name="${escapeHtml(u.name)}"
                    onclick="event.stopPropagation(); event.preventDefault(); toggleFavorite(this.getAttribute('data-name'), event)"
                    title="${favTitle}"
                    aria-label="${favTitle}">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="${isFav ? '#c23829' : 'none'}" stroke="currentColor" stroke-width="2" style="pointer-events:none;">
                    <path d="M20.84 4.61a5.5 5.5 0 00-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 00-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 000-7.78z"/>
                </svg>
            </button>
        `;
        const dayIdx = (() => {
            const idx = menuWeekday();
            return idx === 0 ? 6 : idx - 1;
        })();
        const todayDayName = currentLang === 'en' ? WEEKDAYS_EN[dayIdx] : WEEKDAYS[dayIdx];
        const dayBadge = displayView === 'today' ? `<span class="lab-card-day-badge">${escapeHtml(todayDayName)}</span>` : '';
        const area = restaurantAreas.get(u.name);
        const actions = `<div class="lab-card-actions">
            <div class="lab-card-actions-row">${dayBadge}${heartBtn}</div>
            ${area ? `<span class="lab-card-area">${escapeHtml(area)}</span>` : ''}
        </div>`;

        if (!menu) return `
            <div class="lab-card lab-testing" id="disp-card-${escapeHtml(u.name).replace(/\s/g,'_')}">
                <div class="lab-card-header">
                    <div class="lab-card-title-group">
                        ${profileHeading(u.name)}
                        <div class="lab-card-domain"><a href="${escapeHtml(u.url)}" target="_blank" onclick="event.stopPropagation()">${domain}</a></div>
                    </div>
                    ${actions}
                </div>
                <div style="display:flex;justify-content:center;padding:24px 0;">
                    <span class="spin" style="width:24px;height:24px;border-width:3px;"></span>
                </div>
            </div>`;
        const activeText = menuRawText(menu);
        return `
            <article class="lab-card ${menu.success ? 'lab-success' : 'lab-failed'}" id="disp-card-${escapeHtml(u.name).replace(/\s/g,'_')}">
                <div class="lab-card-header">
                    <div class="lab-card-title-group" data-name="${escapeHtml(menu.name)}" onclick="openRestaurantModalByName(this.getAttribute('data-name'), event)">
                        ${profileHeading(menu.name)}
                        <div class="lab-card-domain"><a href="${escapeHtml(menu.url)}" target="_blank" onclick="event.stopPropagation()">${domain}</a></div>
                    </div>
                    ${actions}
                </div>
                ${initial ? `<time hidden datetime="${initial.date}">${initial.weekly ? 'Veckomeny' : 'Dagens lunch'} · ${initial.date}</time>` : ''}
                <div class="lab-card-content">${initial && !menu.success ? 'Ingen aktuell lunchmeny bekräftad.' : formatMenuContent(activeText, displayView, u.name || menu.name, menu.success && menu.lunch_dishes)}</div>
            </article>`;
    }
