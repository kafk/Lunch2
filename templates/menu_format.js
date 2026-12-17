    function getPreview(text) {
        const lines = text.split('\n').filter(l => l.trim());
        return lines.slice(0, 3).join(' • ');
    }

    // Tsukihana: block = rubrikrad ("Dagens Kött Onsdag 120 kr") + beskrivning, blocken är tomradsseparerade
    function formatTsukihana(text, mode) {
        const tr = s => currentLang === 'en' ? translateCulinaryText(s) : s;
        const dayNames = [...WEEKDAYS, ...WEEKDAYS_EN];
        const dayRe = new RegExp('^(.*?)\\s+(' + dayNames.join('|') + ')\\s*(\\d+\\s*kr)\\s*$', 'i');
        const blocks = text.trim().split(/\n\s*\n/)
            .map(b => b.split('\n').map(l => l.replace(/^[❖•\-\*]\s*/, '').trim()).filter(Boolean))
            .filter(b => b.length > 0);

        const days = {};
        const weekly = [];
        blocks.forEach(b => {
            const m = dayRe.exec(b[0]);
            const desc = b.slice(1).join(' ');
            if (m) {
                const idx = dayNames.findIndex(d => d.toLowerCase() === m[2].toLowerCase()) % 7;
                (days[idx] = days[idx] || []).push({ title: `${m[1]} ${m[3]}`, desc });
            } else {
                weekly.push({ title: b[0], desc });
            }
        });

        let order = Object.keys(days).map(Number).sort((a, b) => a - b);
        if (order.length === 0 && weekly.length === 0) return '';
        if (mode === 'today' && order.length) {
            const t = menuWeekday();
            const todayIdx = t === 0 ? 6 : t - 1;
            order = days[todayIdx] ? [todayIdx] : [];
        }

        const rows = items => `
            <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 5px;">
                ${items.map(it => {
                    const category = it.title.replace(/\s*\d+\s*kr.*$/i,'');
                    const price = it.title.match(/\d+\s*kr/i)?.[0] || '';
                    if (!it.desc || /^(?:vänder|turns?)\.?$/i.test(it.desc.trim())) {
                        return renderLunchDish(category, currentLang==='en'?'Description unavailable':'Beskrivning saknas', /fisk|fish/i.test(category)?'Fisk':'', price);
                    }
                    const tags = /vegetari/i.test(category) ? ['Vegetarisk'] :
                        /kött|\bmeat\b/i.test(category) ? ['Kött'] : /fisk|\bfish\b/i.test(category) ? ['Fisk'] : [];
                    const [d] = lunchDishParts({parts:[it.desc],tags},'Tsukihana',currentLang==='en');
                    return renderLunchDish(d.title,d.description,d.tags,price);
                }).join('')}
            </div>`;

        const showDayLabel = mode !== 'today';
        let html = order.map(i => `
            <div class="week-day-row">
                ${showDayLabel ? `<strong class="week-day-name">${currentLang === 'en' ? WEEKDAYS_EN[i] : WEEKDAYS[i]}:</strong>` : ''}
                ${rows(days[i])}
            </div>
        `).join('');
        if (weekly.length) {
            html += `
            <div class="week-day-row">
                ${rows(weekly)}
            </div>`;
        }
        return html;
    }

    // Albatross: dagsrubrik + en rätt per rad med pris ("145:-"); priset kan stå på egen rad, notiser ligger sist
    function parseAlbatross(text) {
        const dayNames = [...WEEKDAYS, ...WEEKDAYS_EN];
        const dayRe = new RegExp('^(' + dayNames.join('|') + ')$', 'i');
        const days = {};
        const notes = [];
        let cur = null, lastDish = null, priceNote = -1;
        (text || '').split('\n').map(l => l.replace(/\u00a0/g, ' ').trim()).filter(Boolean).forEach(line => {
            const dm = dayRe.exec(line);
            if (dm) {
                cur = dayNames.findIndex(d => d.toLowerCase() === dm[1].toLowerCase()) % 7;
                days[cur] = days[cur] || [];
                lastDish = null;
                return;
            }
            if (/^\d{2,3}:?-?$/.test(line)) {
                if (lastDish && !lastDish.price) lastDish.price = line.replace(/\D/g, '') + ':-';
                return;
            }
            if (/^(fler rätter kommer|i priset ingår|lunchen serveras|sallad, smör)/i.test(line)) {
                if (/^i priset ingår/i.test(line)) { notes.push(line); priceNote = notes.length - 1; }
                else if (/^sallad, smör/i.test(line) && priceNote >= 0) { notes[priceNote] += ' ' + line; }
                else notes.push(line);
                lastDish = null;
                return;
            }
            if (cur === null) return;
            if (/^(?:Julbord|Christmas buffet):/i.test(line)) {
                notes.push(line); lastDish = null; return;
            }
            const pm = /^(.*?)\s+(\d{2,3}):-?\s*$/.exec(line);
            lastDish = pm ? { text: pm[1], price: pm[2] + ':-' } : { text: line, price: '' };
            days[cur].push(lastDish);
        });
        return { days, notes };
    }

    function formatAlbatross(text, mode) {
        const tr = s => currentLang === 'en' ? translateCulinaryText(s) : s;
        const { days, notes } = parseAlbatross(text);
        let order = Object.keys(days).map(Number).filter(i => days[i].length).sort((a, b) => a - b);
        if (order.length === 0) return '';
        if (mode === 'today') {
            const t = menuWeekday();
            const todayIdx = t === 0 ? 6 : t - 1;
            order = days[todayIdx]?.length ? [todayIdx] : [];
        }
        const showDayLabel = mode !== 'today';
        let html = order.map(i => `
            <div class="week-day-row">
                ${showDayLabel ? `<strong class="week-day-name">${currentLang === 'en' ? WEEKDAYS_EN[i] : WEEKDAYS[i]}:</strong>` : ''}
                <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 4px;">
                    ${days[i].map(d => {
                        const [dish] = lunchDishParts({parts:[d.text], tags:[]}, 'Albatross', currentLang==='en');
                        return renderLunchDish(dish.title, dish.description, dish.tags, d.price);
                    }).join('')}
                </div>
            </div>
        `).join('');
        if (notes.length) {
            html += `
                <div class="week-day-row" style="border-bottom: none; margin-top: 6px; padding-top: 4px;">
                    <span class="week-dishes-text" style="font-style: italic; color: #8c8273; font-size: 11.5px; line-height: 1.45;">${notes.map(n => escapeHtml(tr(n))).join('<br>')}</span>
                </div>`;
        }
        return html;
    }

    // Rensa bort sådant som inte är meny (kontaktuppgifter, reklam) innan texten tolkas
    function precleanMenu(text, restaurantName) {
        if (!text) return text;
        if (/^mat & potatis$/i.test(restaurantName || '')) text = text.split(/^ta med dig lunchen/im)[0];
        const name = restaurantName || '';
        if (/sankt\s*j/i.test(name)) {
            const cut = text.search(/Inez\s*&\s*Ernst/i);
            if (cut > 0) text = text.slice(0, cut);
        }
        if (/lunchlabbet/i.test(name)) {
            text = text.split('\n').filter(l => !/tel:|mail:|flygplatsväg|^\s*@/i.test(l)).join('\n');
        }
        if (/tilda/i.test(name)) {
            const promoStart = text.search(/(?:^|\n)\s*(?:Ta med dig lunchen|Hämta take-away lunch)\b/i);
            if (promoStart > 0) text = text.slice(0, promoStart);
        }
        if (/kock/i.test(name)) {
            text = text.split('\n').filter(l => !/^(?:pasta\s*:\s*)?pasta\s*luckan:?$/i.test(l.trim())).join('\n');
        }
        return text;
    }

    const ROW_CATEGORY_RE = /^(Vegetariskt|Vegetarisk|Vego|Fisk|Kött|Streetfood|Pasta|Sallad|Burgare|Soppa|Veckans\s+\S+):?$/i;
    const ROW_NOTE_RE = /^(pris:|i priset ingår|fler rätter|lunchen serveras|salladsbuffé|kuponghäfte|en låglaktos)/i;

    const pastaPattern = /\b(?:pasta|spaghetti|penne|tagliatelle|rigatoni|lasagne|lasagnette|fettuccine|linguine|tortellini|ravioli|gnocchi|fusilli|makaroner|bolognese|carbonara)\b/i;
    function detectDishCategory(text) {
        if (!text) return '';
        // Rensa bort vanliga prefix som "A:", "B:", "1.", "- "
        const clean = text.replace(/^(?:[A-Z]\s*:\s*|\d+[\.)]\s*|[•\-*❖]\s*)/, '').trim();
        const t = clean.toLowerCase();

        // 1. Kyckling / Fågel (egen kategori)
        if (/\b(kyckling|kycklingfilé|kycklingbiff|kycklingspett|kycklinggryta|höna|kalkon|anka|fågel|chicken|coq au vin|kai)\b/i.test(t) || /kyckling/i.test(t)) {
            return currentLang === 'en' ? 'Chicken' : 'Kyckling';
        }

        // 2. Pasta (egen kategori)
        if (pastaPattern.test(t) || /pasta/i.test(t)) {
            return 'Pasta';
        }

        // 3. Vego & Vegan (kontrolleras före kött så att vegobiffar inte blir kött)
        if (/^(?:veg|vego|vegetarisk)\b/i.test(t) || /\b(vegetarisk|vegetariskt|vego|vegan|vegansk|halloumi|halloumibiff|falafel|tofu|quorn|soyafärs|linser|kikärtor|kikärtsbiff|bönbiff|paneer|grönsaksbiff|brie|vegetarian)\b/i.test(t) || /halloumi/i.test(t)) {
            if (/vegan|vegansk/i.test(t)) return 'Vegan';
            return currentLang === 'en' ? 'Vegetarian' : 'Vegetariskt';
        }

        // 4. Burgare (före sallad så att burgare med sallad/dressing blir Burgare)
        if (/(?:burgare|burger|hamburgare)\b/i.test(t)) {
            if (/halloumi|veg|bön/i.test(t)) return currentLang === 'en' ? 'Vegetarian' : 'Vegetariskt';
            return currentLang === 'en' ? 'Burger' : 'Burgare';
        }

        // 5. Sallad
        const isNamedSalad = /\b(caesarsallad|räksallad|kycklingsallad|grekisk sallad|kebabsallad|tonfisksallad|pastasallad|biffsallad)\b/i.test(t);
        const isStandaloneSalad = /^(?:veckans\s+)?sallad\b|\bsallad\s*(?:med|tallrik|buffé)?\b/i.test(t);
        const hasPrimaryMeatOrFish = /(?:köttbullar|fläskfilé|ryggbiff|fångst|spätta|kummel|torsk|lax|pannbiff|schnitzel)/i.test(t);
        if (isNamedSalad || (isStandaloneSalad && !hasPrimaryMeatOrFish)) {
            return currentLang === 'en' ? 'Salad' : 'Sallad';
        }

        // 6. Soppa
        if (/\b(soppa|ärtsoppa|ärtsoppabuffé|gulaschsoppa|linssoppa|tomatsoppa|soup)\b/i.test(t) || /ärtsoppa/i.test(t)) {
            return currentLang === 'en' ? 'Soup' : 'Soppa';
        }

        // 7. Fisk & Skaldjur
        if (/\b(fisk|lax|torsk|sej|spätta|rödspätta|kolja|kummel|abborre|gös|sill|strömming|tonfisk|hälleflundra|makrill|räkor|räka|kräftor|musslor|skaldjur|fiskgratäng|fisksoppa|fiskfilé|fiskbiff|fiskburgare|panerad fisk|havets|havskatt|fiskcurry|queneller|sandfjordsås|fångst|regnbåge|regnbågsfilé|röding|fish)\b/i.test(t) || /(lax|torsk|räk|makrill|kummel|sej|strömming|quenell|fångst|regnbåg)/i.test(t)) {
            return currentLang === 'en' ? 'Fish' : 'Fisk';
        }

        // 8. Kött (Nöt, Fläsk, Lamm, Färs, Korv, Stek m.m.)
        if (/\b(kött|biff|biffar|flankstek|pepparstek|pepparbiff|oxfärs|oxfärsbiff|kalvfärs|oxfilé|ryggbiff|entrecôte|entrecote|högrev|kalv|fläsk|fläskfilé|fläskkarré|fläskytterfilé|kotlett|sidfläsk|karré|bacon|lamm|färs|nötfärs|köttfärs|köttbullar|kalvköttbullar|pannbiff|wallenbergare|schnitzel|fläskschnitzel|korv|korvstroganoff|stroganoff|falukorv|isterband|chorizo|bratwurst|skinka|raggmunk|pyttipanna|pytt i panna|kebab|gyros|kalops|rostbiff|revben|revbensspjäll|slottstek|oxstek|stek|kassler|kåldolmar|kålpudding|oxbringa|bringa|gulasch|gulaschgryta|enchiladas|enchilada|fläsklägg|pulled pork|köttfärslimpa|viltgryta|vilt|meat|beef|pork)\b/i.test(t) || /(flankstek|pepparstek|pepparbiff|kalvfärs|fläskfilé|fläskytterfilé|biffar|kebab|stroganoff|slottstek|oxfärs|kåldolmar|kålpudding|oxbringa|pyttipanna|fläskschnitzel|pulled pork|köttbull|kalvköttbull|gulasch|enchilada|nötfärs)/i.test(t)) {
            return currentLang === 'en' ? 'Meat' : 'Kött';
        }
        return '';
    }

    // En rätt per rad: kategorirad ("Fisk:") blir etikett, fortsättningsrader slås ihop
    function buildDishRows(lines, grouped = false) {
        const rows = [];
        const notes = [];
        let label = '';
        let inNotes = false;
        lines.forEach(l => {
            if (inNotes || ROW_NOTE_RE.test(l)) { inNotes = true; notes.push(l); return; }
            if (/^\d{1,2}\/\d{1,2}$/.test(l)) return;
            if (grouped && /^(?:v\.?|vecka|week)\s*\d+$/i.test(l)) return;
            if (/^(?:pasta\s*:\s*)?pasta\s*luckan:?$/i.test(l)) return;
            if (/^alltid hos/i.test(l)) return;
            if (ROW_CATEGORY_RE.test(l)) { label = l.replace(/:$/, ''); return; }

            // Kolla om raden börjar med kategori direkt: t.ex. "Fisk: Stekt lax..." eller "A: Kött: Oxfärsbiff..."
            const inlineCatMatch = /^(?:[A-Z]\s*:\s*)?(Vegetariskt|Vegetarisk|Vego|Fisk|Kött|Streetfood|Pasta|Sallad|Burgare|Soppa|Kyckling|Meat|Fish|Vegetarian|Vegan|Salad|Burger|Soup)\s*:\s*(.+)$/i.exec(l);
            const body = inlineCatMatch ? inlineCatMatch[2] : l;
            const previous = rows[rows.length - 1];
            if (grouped && previous && !label && /^(?:serveras\b|served with\b|med\b|with\b|toppad[e]?\b|och\b|samt\b|[|&])/i.test(body)) {
                previous.description = [previous.description, body].filter(Boolean).join(' ');
                return;
            }
            if (inlineCatMatch) {
                rows.push({ label: inlineCatMatch[1], text: inlineCatMatch[2] });
                label = '';
                return;
            }

            const prev = rows[rows.length - 1];
            const cont = prev && !label && (/^[a-zåäö]/.test(l) || /,$/.test(prev.text) || /\bmed$/i.test(prev.text));
            if (cont && grouped && prev.description) prev.description += ' ' + l;
            else if (cont) prev.text += ' ' + l;
            else {
                const detectedCat = label || (grouped ? '' : detectDishCategory(l));
                const cleanedText = l.replace(/^[A-Z]\s*:\s*/, '');
                rows.push({ label: detectedCat, text: cleanedText });
                label = '';
            }
        });
        const catPrefixStripRe = /^(?:[A-Z]\s*:\s*)?(Vegetariskt|Vegetarisk|Vego|Fisk|Kött|Streetfood|Pasta|Sallad|Burgare|Soppa|Kyckling|Meat|Fish|Vegetarian|Vegan|Salad|Burger|Soup)\s*:\s*/i;
        rows.forEach(r => {
            const pm = /^(.*\S)\s+(\d{2,3}[.:]-?)$/.exec(r.text);
            if (pm) { r.text = pm[1]; r.price = pm[2]; }
            if (!r.label && !grouped) {
                r.label = detectDishCategory(r.text);
            }
            if (r.label && catPrefixStripRe.test(r.text)) {
                r.text = r.text.replace(catPrefixStripRe, '');
            }
        });
        return { rows, notes };
    }

    // Menyer med rubriker i versaler: Kooperativet (KÖTT/FISK/THAI…) och Nordic Taste Lab (FLAVOUR AS …)
    function buildSectionRows(lines, nordic) {
        const headRe = nordic ? /^FLAVOUR AS\b/i : /^(KÖTT|FISK|THAI|INDISK|VÄRLDEN|VEGETARISK|VEGETARISKT|VEGAN|VECKANS SPECIAL)$/i;
        const secs = [{ heading: '', dishes: [] }];
        let last = null;
        lines.forEach(l => {
            if (/^[–-]$/.test(l) || /^lunch$/i.test(l) || /^v\.?\s*\d+$/i.test(l)) return;
            if (headRe.test(l)) { secs.push({ heading: l, dishes: [] }); last = null; return; }
            const sec = secs[secs.length - 1];
            const caps = nordic && l === l.toUpperCase() && /[A-ZÅÄÖ]/.test(l);
            if (caps) {
                if (last && !last.text) last.title += ' – ' + l;
                else { last = { title: l, text: '' }; sec.dishes.push(last); }
            } else if (nordic && last) {
                last.text += (last.text ? ' ' : '') + l;
            } else {
                last = { title: '', text: l };
                sec.dishes.push(last);
            }
        });
        return secs.filter(s => s.dishes.length);
    }

    function headingCase(s) {
        return s.toLowerCase().replace(/(^|\s)(\S)/g, (m, sp, ch) => sp + ch.toUpperCase()).replace(/\bAs\b/, 'as');
    }

    function renderDayRows(dayRaw, restaurantName) {
        const tr = s => currentLang === 'en' ? translateCulinaryText(s) : s;
        const lines = dayRaw.split('\n').map(l => l.replace(/\u00a0/g, ' ').replace(/[\u200b-\u200d\ufeff]/g, '').trim().replace(/^[❖•\-\*]\s*/, '').trim()).filter(Boolean);
        if (lines.length === 0) return `<span class="week-dishes-text">${currentLang === 'en' ? "See restaurant's website" : 'Se restaurangens webbplats'}</span>`;

        const isKoop = /kooperativet/i.test(restaurantName || '');
        const isNordic = /nordic/i.test(restaurantName || '');
        if (isKoop || isNordic) {
            const secs = buildSectionRows(lines, isNordic);
            if (secs.length) {
                return `<div style="margin-top: 3px; display: flex; flex-direction: column; gap: 6px;">` + secs.map(s => `
                    <div style="display: flex; flex-direction: column; gap: 3px;">
                        ${s.heading ? `<strong style="color: var(--ink-black);">${escapeHtml(headingCase(s.heading))}</strong>` : ''}
                        ${s.dishes.map(d => {
                            const dTitle = isNordic ? d.title : tr(d.title);
                            const heading = s.heading.toLowerCase();
                            const cleanText = isKoop && /^(kött|fisk|vegetarisk|vegetariskt)\s*:/i.test(d.text)
                                && d.text.split(':', 1)[0].toLowerCase() === heading
                                ? d.text.replace(/^[^:]+:\s*/, '') : d.text;
                            const dText = isNordic ? cleanText : tr(cleanText);
                            const cat = (isNordic ? (detectDishCategory(d.title) || detectDishCategory(d.text)) : '');
                            return `
                            <div>
                                ${cat ? `<strong class="category-label">${escapeHtml(cat)}:</strong> ` : ''}
                                ${d.title ? `<strong style="font-weight: 600;">${linkify(escapeHtml(dTitle))}</strong>` : ''}
                                ${d.text ? `<div class="week-dishes-text">${linkify(escapeHtml(dText))}</div>` : ''}
                            </div>`;
                        }).join('')}
                    </div>
                `).join('') + `</div>`;
            }
        }

        const grouped = /^mat & potatis$/i.test(restaurantName || '');
        const { rows, notes } = buildDishRows(lines, grouped);
        if (rows.length === 0) return `<span class="week-dishes-text">${linkify(escapeHtml(tr(lines.join(' '))))}</span>`;
        let html = `<div style="margin-top: 3px; display: flex; flex-direction: column; gap: 4px;">` + rows.map(r => grouped ? renderLunchDish(r.text, r.description, r.label, r.price) : `
            <div style="display: flex; justify-content: space-between; align-items: baseline; gap: 10px;">
                <span class="week-dishes-text">${r.label ? `<strong class="category-label">${escapeHtml(r.label)}:</strong> ` : ''}${linkify(escapeHtml(tr(r.text)))}</span>
                ${r.price ? `<strong style="white-space: nowrap; font-family: 'Plus Jakarta Sans', sans-serif; font-weight: 700; font-size: 13.5px; color: var(--ink-black);">${r.price}</strong>` : ''}
            </div>
        `).join('');
        if (notes.length) {
            html += `<div class="week-dishes-text" style="font-style: italic; color: #8c8273; font-size: 12px; line-height: 1.55; margin-top: 4px;">${notes.map(n => escapeHtml(tr(n))).join('<br>')}</div>`;
        }
        return html + `</div>`;
    }

    const dishTagNames = [
        ['Pasta','Pasta'], ['Pizza','Pizza'], ['Sallad','Salad'], ['Burgare','Burger'],
        ['Soppa','Soup'], ['Kött','Meat'], ['Fisk','Fish'], ['Kyckling','Chicken'],
        ['Vegetarisk','Vegetarian'], ['Vegansk','Vegan'], ['Skaldjur','Seafood'], ['Streetfood','Streetfood'], ['Dessert','Dessert'],
        ['Grill','Grill'], ['Gryta','Stew'], ['Risotto','Risotto'], ['Bowl','Bowl'], ['Buffé','Buffet'], ['Julbord','Christmas buffet'], ['Falafel','Falafel'], ['Nudlar','Noodles'], ['Smörgås','Sandwich'], ['Husman','Home-style']
    ];
    function canonicalDishTag(value) {
        const key = String(value || '').trim().toLowerCase().replace(/^(?:veg|vego|veggie|vegetariskt|veckans vegetariska|veckans gröna)$/, 'vegetarisk').replace(/^street$/, 'streetfood');
        return dishTagNames.find(pair => pair.some(s => s.toLowerCase() === key))?.[0];
    }

    function groupedDishTags(title, description = '', source = []) {
        const en = currentLang === 'en';
        const tags = new Set(source.map(canonicalDishTag).filter(Boolean));
        const main = title.split(/\s+(?:med|with|serveras|served|toppad|topped)\s+|[,|–]/i)[0];
        if (/pizza/i.test(main)) tags.add('Pizza');
        if (/sallad|salad/i.test(main)) tags.add('Sallad');
        if (pastaPattern.test(main) || /pasta/i.test(main)) tags.add('Pasta');
        if (/burgare|burger/i.test(main)) tags.add('Burgare');
        if (/soppa|soup/i.test(main)) tags.add('Soppa');
        const text = `${title} ${description}`;
        const named = /^(?:dagens|veckans|today.s|weekly)\s+(kött|fisk|vegetarisk|vegan|kyckling|meat|fish|vegetarian|chicken)\b/i.exec(title);
        if (named) tags.add(canonicalDishTag(named[1]));
        if (/^(?:dessert|fredagsmys):/i.test(title) || /vaniljglass|äppelpaj/i.test(main)) tags.add('Dessert');
        if (!/\b(?:eller|or|valfri|kan fås|kan göras|utan|without|inte|ej)\b/i.test(text)) {
            const meat = /(?:oxfilé|oxjärp|köttfärs|nötfärs|fläsk|ryggbiff|högrev|hjortstek|pannbiff|gårdsgris|rapsgris|bacon|pancetta|salsiccia|skinka|salami|entrec[oô]te|schnitzel|bolognese|falukorv|kalvfärs|lammfärs|biff à la|biff a la|\bbeef\b|\bpork\b)/i.test(text);
            const chicken = /kyckling|chi(?:ck|k)en|drumsticks/i.test(text);
            const fish = /(?:fisk|\bfish|\blax|salmon|torsk|\bcod|kolja|\bsej|kummel|haddock|havsöring|havsabborre|sea bass|regnbågslax|strömming)/i.test(text);
            const shellfish = /skaldjur|räkor|räksallad|scampi|muss(el|lor)|prawns|shrimp|mussels/i.test(text);
            const plantMain = /\btofu\s+bun\b|grönkålsomelett|\bkale omelette?\b/i.test(main);
            const vegetarian = /^(?:veg(?:o)?|vegetarian|vegetarisk[at]?)\b/i.test(title) || /\((?:vegetarisk[t]?|vegetarian)\)/i.test(text);
            if (plantMain && !meat && !chicken && !fish && !shellfish &&
                !['Kött','Kyckling','Fisk','Skaldjur','Vegansk'].some(tag => tags.has(tag))) tags.add('Vegetarisk');
            if (meat || chicken || fish || shellfish) {
                tags.delete('Vegetarisk');
                tags.delete('Vegansk');
            }
            if (!tags.has('Vegetarisk') && !tags.has('Vegansk') && !vegetarian) {
                if (meat) tags.add('Kött');
                if (chicken) tags.add('Kyckling');
                if (fish) tags.add('Fisk');
                if (shellfish) tags.add('Skaldjur');
            } else if (vegetarian && !meat && !chicken && !fish && !shellfish) tags.add('Vegetarisk');
        }
        return dishTagNames.filter(([sv]) => tags.has(sv)).map(pair => pair[en ? 1 : 0]);
    }

    const dishPrefix = /^(?:[A-D]\d?\s*:\s*)?(vegetariskt?|vegetarisk|vego?|vegansk|vegan|fisk|kött|kyckling|sallad|soppa|burgare|streetfood|pizza|pasta|dessert|meat|fish|chicken|vegetarian|salad|soup|burger)\s*:\s*/i;
    function dishLabel(value, isTitle = false) {
        let text = currentLang === 'en' ? translateCulinaryText(value) : value;
        if (isTitle && /\p{Lu}/u.test(text) && !/\p{Ll}/u.test(text)) {
            text = text.replace(/\p{Lu}{4,}/gu, word => word.toLocaleLowerCase(currentLang));
        }
        text = text.replace(/^([\s"'“”‘’«(]*)(\p{Ll})/u, (_, prefix, first) => prefix + first.toLocaleUpperCase(currentLang));
        return escapeHtml(text);
    }

    function renderLunchDish(title, description = '', category = '', price = '') {
        const source = [].concat(category);
        const strip = s => s.replace(dishPrefix, (_, cat) => { source.push(cat); return ''; }).trim();
        title = strip(title);
        description = (description || '').split('\n').map(s => s.replace(dishPrefix, '')).join(' ').trim();
        if (!title) return '';
        const tags = groupedDishTags(title, description, source);
        const label = (s, isTitle) => linkify(dishLabel(s, isTitle));
        const badges = tags.map(tag => `<span>${escapeHtml(tag)}</span>`).join('');
        return `<div class="lunch-dish"><h3>${label(title,true)}</h3>${badges ? ` <span class="lunch-tags">${badges}</span>` : ''}${price ? ` <strong>${escapeHtml(price)}</strong>` : ''}${description ? `<p>${label(description)}</p>` : ''}</div>`;
    }

    function structuredDishTags(title, description = '') {
        const en = currentLang === 'en';
        const tags = [];
        if (/pizza/i.test(title)) tags.push('Pizza');
        else if (/sallad/i.test(title)) tags.push(en ? 'Salad' : 'Sallad');
        else if (pastaPattern.test(title)) tags.push('Pasta');

        const text = `${title} ${description}`;
        // A choice or optional substitution does not describe the whole dish.
        if (/\b(?:eller|valfri|alternativ|kan fås|kan göras|utan|inte|ej)\b/i.test(text)) return tags;
        const meat = /\b(?:oxfilé|köttfärs|nötfärs|fläskfilé|bacon|pancetta|salsiccia|skinka|salami|entrecôte|kyckling)/i.test(text);
        const veg = /\b(?:vegetarisk[at]?|vegetarian|vego)\b/i.test(text);
        if (meat && !veg) tags.push(en ? 'Meat' : 'Kött');
        else if (veg && !meat) tags.push(en ? 'Vegetarian' : 'Vegetarisk');
        return tags;
    }

    function renderTildasDish(line, section = '') {
        const tags = [section];
        let text = line.replace(/^[❖•\s]+/, '').replace(dishPrefix, (_, cat) => {
            tags.push(cat); return '';
        }).replace(/\s+/g, ' ').trim();
        const price = text.match(/\s+(\d+\s*kr(?:\s*\/\s*\d+\s*kr)?)\s*$/i);
        if (price) text = text.slice(0, price.index).trim();
        const split = /\s+(?=(?:med|with|serveras|served|toppad|topped)\b)/i.exec(text);
        const title = split ? text.slice(0, split.index) : text;
        const desc = split ? text.slice(split.index).trim() : '';
        const show = (name, categories) => {
            const labels = [...new Set(categories.filter(Boolean))].map(cat => {
                if (cat === 'Gryta') return currentLang === 'en' ? 'Stew' : cat;
                return dishTagNames.find(pair => pair[0] === cat)?.[currentLang === 'en' ? 1 : 0];
            }).filter(Boolean);
            return `<div class="lunch-dish"><h3>${dishLabel(name,true)}</h3>${labels.length ? ` <span class="lunch-tags">${labels.map(l => `<span>${escapeHtml(l)}</span>`).join('')}</span>` : ''}${desc ? `<p>${dishLabel(desc)}</p>` : ''}${price ? `<p>${escapeHtml(price[1])}</p>` : ''}</div>`;
        };
        const burgers = title.split(/\s*\/\s*/);
        if (burgers.length === 2 && burgers.every(s => /burg(?:are|er)/i.test(s))) {
            return burgers.map(name => /^halloumi\s*burg(?:are|er)$/i.test(name)
                ? show(name, ['Burgare','Vegetarisk']) : show(name, ['Burgare', ...(/bacon/i.test(name) ? ['Kött'] : [])])).join('');
        }
        const categories = tags.map(canonicalDishTag).filter(Boolean);
        if (/^(?:svart (?:och|and) vitt|black and white)$/i.test(title)) categories.push('Kött');
        if (/räkor|räksallad|shrimps?|prawns?/i.test(title)) {
            return show(title, [...categories.filter(c => c !== 'Fisk'), 'Skaldjur']);
        }
        if (/^halloumi\s*burg(?:are|er)$/i.test(title)) return show(title, ['Burgare','Vegetarisk']);
        if (/gryta\b/i.test(title)) categories.push('Gryta');
        return show(title, categories);
    }

    {% include 'menu_sections.js' %}

    function formatMenuContent(text, viewMode, restaurantName, dishes) {
        if (!text) {
            const emptyMsg = I18N[currentLang]?.noMenu || 'Ingen meny tillgänglig';
            return `<span style="color:var(--ink-light);font-style:italic;">${emptyMsg}</span>`;
        }

        if (Array.isArray(dishes) && dishes.length) {
            return dishes.flatMap(d => /^(?:c[ae]+sarsallad|caesar salad)\s+(?:eller|or)\s+(?:räksallad|shrimp salad)$/i.test(d.title) ?
                d.title.split(/\s+(?:eller|or)\s+/i).map(title=>({title,description:''})) : [d]).map(({title, description, section, section_note, price}, i, rows) => {
                if (section || price) {
                    const heading = section && section !== rows[i - 1]?.section ? `<strong class="week-day-name">${escapeHtml(section)}</strong>${section_note ? `<p>${escapeHtml(section_note)}</p>` : ''}` : '';
                    return heading + renderLunchDish(title, description, [], price);
                }
                const tags = groupedDishTags(title, description);
                const badges = tags.map(tag => `<span>${escapeHtml(tag)}</span>`).join('');
                return `<div class="lunch-dish"><h3>${dishLabel(title,true)}</h3>${badges ? ` <span class="lunch-tags">${badges}</span>` : ''}${description ? `<p>${dishLabel(description)}</p>` : ''}</div>`;
            }).join('');
        }
        const catPrefixStripRe = /^(?:[A-Z]\s*:\s*)?(Vegetariskt|Vegetarisk|Vego|Veg|Fisk|Kött|Streetfood|Pasta|Sallad|Burgare|Soppa|Kyckling|Meat|Fish|Vegetarian|Vegan|Salad|Burger|Soup)\s*:\s*/i;

        const mode = viewMode || displayView || 'week';
        if (restaurantName && /tsukihana/i.test(restaurantName)) {
            const tsukiHtml = formatTsukihana(text, mode);
            if (tsukiHtml) return tsukiHtml;
        }
        if (restaurantName && /albatross/i.test(restaurantName)) {
            const albHtml = formatAlbatross(text, mode);
            if (albHtml) return albHtml;
        }
        const isTildas = restaurantName && /tilda/i.test(restaurantName);
        if (!isTildas) {
            const {sections,notes} = lunchSections(text, restaurantName, mode, (menuWeekday()+6)%7, currentLang==='en');
            const content = sections.map(s => `<div class="week-day-row">${s.label ? `<strong class="week-day-name">${escapeHtml(s.label)}</strong>`:''}${s.dishes.map(d=>renderLunchDish(d.title, [d.windowLabel,d.description].filter(Boolean).join(': '),d.tags,d.price)).join('')}</div>`).join('');
            return (content || escapeHtml(I18N[currentLang].noTodayMenu)) + (notes.length ? `<p class="week-dishes-text">${escapeHtml(notes.join(' '))}</p>` : '');
        }
        text = precleanMenu(text, restaurantName);
        const isTheGrill = restaurantName && /the\s*grill/i.test(restaurantName);
        const isBistro = restaurantName && /bistro/i.test(restaurantName);
        const isZata = isZataRestaurant(restaurantName, text);
        const isGC = isGCRestaurant(restaurantName, text);
        const { daysText, weeklyText, noteText } = extractWeeklySection(text.trim(), restaurantName);
        let cleaned = daysText || text.trim();
        if (isZata) {
            cleaned = filterZataText(cleaned, currentLang);
        } else if (isGC) {
            cleaned = filterGCText(cleaned, currentLang);
        }

        let html = '';
        const dayPattern = /\b(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b/i;

        if (dayPattern.test(cleaned)) {
            const daysRegex = /(?:^|\n)\s*(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b(?![^\n]*\bdessert\b)\s*[:.]?/gi;
            const matches = [];
            let match;
            while ((match = daysRegex.exec(cleaned)) !== null) {
                matches.push({ day: match[1], index: match.index, length: match[0].length });
            }

            if (matches.length > 0) {
                let targetMatches = matches;
                if (mode === 'today') {
                    const idx = menuWeekday();
                    const todaySv = WEEKDAYS[idx === 0 ? 6 : idx - 1].toUpperCase();
                    const todayEn = WEEKDAYS_EN[idx === 0 ? 6 : idx - 1].toUpperCase();
                    const todayMatch = matches.find(m => {
                        const d = m.day.toUpperCase();
                        return d === todaySv || d === todayEn;
                    });
                    if (!todayMatch && idx >= 1 && idx <= 5) {
                        return `<span style="color:var(--ink-light);font-style:italic;">${escapeHtml(I18N[currentLang].noTodayMenu)}</span>`;
                    }
                    targetMatches = todayMatch ? [todayMatch] : [matches[0]];
                }

                for (let i = 0; i < targetMatches.length; i++) {
                    const current = targetMatches[i];
                    const fullIdx = matches.indexOf(current);
                    const next = matches[fullIdx + 1];
                    const contentStart = current.index + current.length;
                    const contentEnd = next ? next.index : cleaned.length;
                    let dayRaw = cleaned.slice(contentStart, contentEnd).trim();

                    const rawDayUpper = current.day.toUpperCase();
                    let dayDisplay;
                    if (currentLang === 'en') {
                        dayDisplay = DAY_SV_TO_EN[rawDayUpper] || (rawDayUpper.charAt(0) + rawDayUpper.slice(1).toLowerCase());
                    } else {
                        dayDisplay = DAY_EN_TO_SV[rawDayUpper] || (rawDayUpper.charAt(0) + rawDayUpper.slice(1).toLowerCase());
                    }

                    const catRegex = /(?:^|\n)\s*(KÖTT|FISK|VEGETARISKT|VEGAN|SALLAD|PASTA|BURGARE|VEGO|MEAT|FISH|STREETFOOD)\s*:\s*/gi;
                    const catMatches = [];
                    let cm;
                    while ((cm = catRegex.exec(dayRaw)) !== null) {
                        catMatches.push({ cat: cm[1].toUpperCase(), index: cm.index, end: cm.index + cm[0].length });
                    }

                    // Bistro: varje tomradsseparerat block är en rätt (rubrik + tillbehör)
                    const bistroBlocks = !isBistro ? [] : dayRaw
                        .split(/\n\s*\n/)
                        .map(b => b.split('\n').map(l => l.replace(/^[❖•\-\*]\s*/, '').trim()).filter(Boolean))
                        .filter(b => b.length > 0);

                    // GC: en rätt per rad; sista är vegetarisk, näst sista fisk, övriga kött
                    const gcLines = !isGC ? [] : dayRaw
                        .split('\n')
                        .map(l => l.replace(/^[❖•\-\*]\s*/, '').trim())
                        .filter(Boolean);

                    if ((isTheGrill || isZata) && catMatches.length > 0) {
                        const catItems = [];
                        const CAT_LABELS_SV = { 'KÖTT': 'Kött', 'MEAT': 'Kött', 'FISK': 'Fisk', 'FISH': 'Fisk', 'VEGETARISKT': 'Vegetariskt', 'VEGAN': 'Vegan', 'VEGO': 'Vego', 'SALLAD': 'Sallad', 'PASTA': 'Pasta', 'BURGARE': 'Burgare', 'STREETFOOD': 'Streetfood' };
                        const CAT_LABELS_EN = { 'KÖTT': 'Meat', 'MEAT': 'Meat', 'FISK': 'Fish', 'FISH': 'Fish', 'VEGETARISKT': 'Vegetarian', 'VEGAN': 'Vegan', 'VEGO': 'Vego', 'SALLAD': 'Salad', 'PASTA': 'Pasta', 'BURGARE': 'Burger', 'STREETFOOD': 'Streetfood' };

                        for (let j = 0; j < catMatches.length; j++) {
                            const cCur = catMatches[j];
                            const cNext = catMatches[j + 1];
                            let dish = dayRaw.slice(cCur.end, cNext ? cNext.index : dayRaw.length).trim();
                            dish = dish.replace(/^[❖•\-\*:\s/]+/, '').replace(/\s+/g, ' ').trim();
                            if (currentLang === 'en' && !isZata) dish = translateCulinaryText(dish);
                            const label = currentLang === 'en' ? (CAT_LABELS_EN[cCur.cat] || cCur.cat) : (CAT_LABELS_SV[cCur.cat] || cCur.cat);
                            catItems.push({ label, dish });
                        }

                        const showDayLabel = mode !== 'today';
                        html += `
                            <div class="week-day-row">
                                ${showDayLabel ? `<strong class="week-day-name">${dayDisplay}:</strong>` : ''}
                                <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 4px;">
                                    ${catItems.map(c => `
                                        <div>
                                            <strong class="category-label">${c.label}:</strong>
                                            <span class="week-dishes-text">${linkify(escapeHtml(c.dish))}</span>
                                        </div>
                                    `).join('')}
                                </div>
                            </div>
                        `;
                    } else if (isGC && gcLines.length >= 2) {
                        const labelled = gcLines.length >= 3;
                        const gcLabel = i2 => {
                            const fromEnd = gcLines.length - 1 - i2;
                            const sv = fromEnd === 0 ? 'Vegetariskt' : fromEnd === 1 ? 'Fisk' : 'Kött';
                            const en = fromEnd === 0 ? 'Vegetarian' : fromEnd === 1 ? 'Fish' : 'Meat';
                            return currentLang === 'en' ? en : sv;
                        };
                        const showDayLabel = mode !== 'today';
                        html += `
                            <div class="week-day-row">
                                ${showDayLabel ? `<strong class="week-day-name">${dayDisplay}:</strong>` : ''}
                                <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 4px;">
                                    ${gcLines.map((line, i2) => `
                                        <div>
                                            ${labelled ? `<strong class="category-label">${gcLabel(i2)}:</strong> ` : ''}<span class="week-dishes-text">${linkify(escapeHtml(line))}</span>
                                        </div>
                                    `).join('')}
                                </div>
                            </div>
                        `;
                    } else if (isBistro && bistroBlocks.some(b => b.length > 1)) {
                        const tr = s => currentLang === 'en' ? translateCulinaryText(s) : s;
                        const showDayLabel = mode !== 'today';
                        html += `
                            <div class="week-day-row">
                                ${showDayLabel ? `<strong class="week-day-name">${dayDisplay}:</strong>` : ''}
                                <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 5px;">
                                    ${bistroBlocks.map(b => {
                                        const title = tr(b[0]);
                                        const desc = b.length > 1 ? tr(b.slice(1).join(' ')) : '';
                                        const cat = detectDishCategory(title + ' ' + desc);
                                        return `
                                            <div>
                                                ${cat ? `<strong class="category-label">${cat}:</strong> ` : ''}<strong style="color: var(--ink-black);">${linkify(escapeHtml(title))}</strong>
                                                ${desc ? `<div class="week-dishes-text">${linkify(escapeHtml(desc))}</div>` : ''}
                                            </div>
                                        `;
                                    }).join('')}
                                </div>
                            </div>
                        `;
                    } else {
                        const showDayLabel = mode !== 'today';
                        html += `
                            <div class="week-day-row">
                                ${showDayLabel ? `<strong class="week-day-name">${dayDisplay}:</strong>` : ''}
                                ${isTildas ? dayRaw.split('\n').filter(l => l.trim()).map(l => renderTildasDish(l)).join('') : renderDayRows(dayRaw, restaurantName)}
                            </div>
                        `;
                    }
                }
            }
        } else {
            const numberedItems = parseNumberedList(cleaned);
            if (numberedItems && numberedItems.length > 0) {
                html = numberedItems.map(item => {
                    let cleanText = item.text.replace(catPrefixStripRe, '');
                    if (currentLang === 'en') cleanText = translateCulinaryText(cleanText);
                    const cat = detectDishCategory(item.text);
                    return `
                        <div class="week-day-row">
                            <span class="week-dishes-text">${cat ? `<strong class="category-label">${cat}:</strong> ` : `<strong class="category-label">${item.num}.</strong> `}${linkify(escapeHtml(cleanText))}</span>
                        </div>
                    `;
                }).join('');
            } else {
                const lines = cleaned.split('\n').map(l => l.trim()).filter(l => l.length > 0);
                html = lines.map(line => {
                    let cleanLine = line.replace(/^[❖•\-\*]\s*/, '');
                    const cat = detectDishCategory(cleanLine);
                    cleanLine = cleanLine.replace(catPrefixStripRe, '');
                    if (currentLang === 'en') cleanLine = translateCulinaryText(cleanLine);
                    return `
                        <div class="week-day-row">
                            <span class="week-dishes-text">${cat ? `<strong class="category-label">${cat}:</strong> ` : ''}${linkify(escapeHtml(cleanLine))}</span>
                        </div>
                    `;
                }).join('');
            }
        }

        // Standing weekly dishes handling
        if (weeklyText) {
            if (isTildas) {
                // Tildas and only Tildas: separate row for each section (Kött, Fisk, Pasta, Sallad, Burgare)
                const tildasCats = parseTildasWeekly(weeklyText, currentLang);
                if (tildasCats.length > 0) {
                    html += `<strong class="week-day-name">${currentLang === 'en' ? 'All week' : 'Hela veckan'}</strong>`;
                    tildasCats.forEach(cat => {
                        html += `
                            <div class="week-day-row">
                                <div>${renderTildasDish(cat.content, cat.label)}</div>
                            </div>
                        `;
                    });
                } else {
                    const formattedWeekly = formatWeeklyDishes(weeklyText, noteText);
                    html += `
                        <div class="week-day-row">
                            <strong class="week-day-name">Veckans:</strong>
                            <span class="week-dishes-text">${linkify(escapeHtml(formattedWeekly))}</span>
                        </div>
                    `;
                }
            } else if (isBistro && parseBistroWeekly(weeklyText).length > 0) {
                const tr = s => currentLang === 'en' ? translateCulinaryText(s) : s;
                const items = parseBistroWeekly(weeklyText);
                const needsLabel = !/^veckans/i.test(items[0].title);
                html += `
                    <div class="week-day-row">
                        ${needsLabel ? '<strong class="week-day-name">Veckans:</strong>' : ''}
                        <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 5px;">
                            ${items.map(it => `
                                <div>
                                    <strong style="color: var(--ink-black);">${linkify(escapeHtml(tr(it.title)))}</strong>
                                    ${it.sides.length ? `<div class="week-dishes-text">${linkify(escapeHtml(tr(it.sides.join(' '))))}</div>` : ''}
                                </div>
                            `).join('')}
                        </div>
                    </div>
                `;
            } else if (/kock/i.test(restaurantName || '') && buildDishRows(weeklyText.split('\n').map(l => l.trim()).filter(Boolean)).rows.length) {
                const wk = buildDishRows(weeklyText.split('\n').map(l => l.replace(/\u00a0/g, ' ').trim()).filter(Boolean));
                const tr = s => currentLang === 'en' ? translateCulinaryText(s) : s;
                html += `
                    <div class="week-day-row">
                        <strong class="week-day-name">${currentLang === 'en' ? 'Specials' : 'Stående favoriter'}:</strong>
                        <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 4px;">
                            ${wk.rows.map(r => `
                                <div style="display: flex; justify-content: space-between; align-items: baseline; gap: 10px;">
                                    <span class="week-dishes-text">${r.label ? `<strong class="category-label">${escapeHtml(r.label)}:</strong> ` : ''}${linkify(escapeHtml(tr(r.text)))}</span>
                                    ${r.price ? `<strong style="white-space: nowrap; color: var(--ink-black);">${r.price}</strong>` : ''}
                                </div>
                            `).join('')}
                        </div>
                    </div>
                `;
            } else {
                // All other restaurants: render each weekly dish cleanly on its own row
                const lines = weeklyText.split('\n')
                    .map(l => l.trim())
                    .filter(l => l.length > 0 && !/^(?:veckans|veckans\s+sallader|veckans\s+extrarätter|stående|alltid hos|alltid på):?$/i.test(l));

                const isSaladsOnly = /sallad/i.test(weeklyText) && !/köttbullar|burgare|wallenbergare|schnitzel/i.test(weeklyText);
                const weeklyTitle = isSaladsOnly
                    ? (currentLang === 'en' ? 'Veckans sallader' : 'Veckans sallader')
                    : (currentLang === 'en' ? 'Veckans' : 'Veckans');

                if (lines.length > 0) {
                    html += `
                        <div class="week-day-row" style="flex-direction: column; align-items: flex-start; gap: 4px;">
                            <strong class="week-day-name">${weeklyTitle}:</strong>
                            <div style="margin-top: 3px; display: flex; flex-direction: column; gap: 5px; width: 100%;">
                                ${lines.map(line => {
                                    let cleanLine = line.replace(/^[❖•\-\*]\s*/, '');
                                    const cat = detectDishCategory(cleanLine);
                                    cleanLine = cleanLine.replace(catPrefixStripRe, '');
                                    if (currentLang === 'en') cleanLine = translateCulinaryText(cleanLine);
                                    return `
                                        <div style="display: flex; gap: 6px; align-items: baseline;">
                                            <span class="week-dishes-text">${cat ? `<strong class="category-label">${cat}:</strong> ` : ''}${linkify(escapeHtml(cleanLine))}</span>
                                        </div>
                                    `;
                                }).join('')}
                            </div>
                        </div>
                    `;
                }
                if (noteText) {
                    let displayNote = currentLang === 'en' ? translateCulinaryText(noteText) : noteText;
                    html += `
                        <div class="week-day-row" style="border-bottom: none; padding-top: 2px;">
                            <span class="week-dishes-text" style="font-style: italic; color: #8c8273;">${escapeHtml(displayNote)}</span>
                        </div>
                    `;
                }
            }
        }

        // Tildas and only Tildas: disclaimer bit at the very bottom
        if (isTildas) {
            const tildasDisclaimer = currentLang === 'en'
                ? 'Lunch is served weekdays 11–15. Beverage, salad and coffee included.<br>We reserve the right to make changes to the lunch menu.'
                : 'Lunch serveras vardagar klockan 11–15. Dryck, sallad och kaffe ingår.<br>Vi reserverar oss för eventuella ändringar i lunchmenyn.';
            html += `
                <div class="week-day-row" style="border-bottom: none; margin-top: 6px; padding-top: 4px;">
                    <span class="week-dishes-text" style="font-style: italic; color: #8c8273; font-size: 12px; line-height: 1.55;">${tildasDisclaimer}</span>
                </div>
            `;
        }

        // The Grill: footnote at the very bottom
        if (isTheGrill) {
            const footnoteText = currentLang === 'en'
                ? 'During lunch we also serve:<br>Koobideh, Joojeh and Adana, vegan Koobideh as well as a veggie grill.'
                : 'Under lunchen serveras även:<br>Koobideh, Joojeh och Adana, vegansk Koobideh samt en veggiegrill.';
            html += `
                <div class="week-day-row" style="border-bottom: none; margin-top: 6px; padding-top: 4px;">
                    <span class="week-dishes-text" style="font-style: italic; color: #8c8273; font-size: 12px; line-height: 1.55;">${footnoteText}</span>
                </div>
            `;
        }

        return html;
    }

    function linkify(html) {
        if (!html) return '';
        return html.replace(/(https?:\/\/[^\s<"']+)/g, (url) => {
            let cleanUrl = url;
            let suffix = '';
            if (/[.,;)]$/.test(cleanUrl) && !/\.(png|jpg|jpeg|gif|webp|pdf)$/i.test(cleanUrl)) {
                suffix = cleanUrl.slice(-1);
                cleanUrl = cleanUrl.slice(0, -1);
            }
            return `<a href="${cleanUrl}" target="_blank" rel="noopener noreferrer" style="color: var(--bistro-green); text-decoration: underline; word-break: break-all; font-weight: 600;" onclick="event.stopPropagation();">${cleanUrl}</a>${suffix}`;
        });
    }

    function highlightWeekdays(html) {
        let res = html.replace(/\b(Måndag|Tisdag|Onsdag|Torsdag|Fredag|Lördag|Söndag|MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY|Veckans|Weekly specials)\b:?/gi,
            '<span class="weekday-badge">$1</span>');
        res = res.replace(/(KÖTT|FISK|PASTA|SALLAD|BURGARE|VEGETARISKT|VEGAN|MEAT|FISH|VEGO|STREETFOOD|SALAD|BURGER|Dagens Kött|Dagens Fisk|Dagens Vegetariska|Dagens Asiatisk):/gi,
            '<strong class="dish-cat-title">$1:</strong>');
        return res;
    }

    function escapeHtml(text) {
        return String(text ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }
