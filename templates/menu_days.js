    const WEEKDAYS = ['M\u00e5ndag','Tisdag','Onsdag','Torsdag','Fredag','L\u00f6rdag','S\u00f6ndag'];
    const WEEKDAYS_EN = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
    const isWeekday = menuWeekday() >= 1 && menuWeekday() <= 5;
    let displayView = isWeekday ? 'today' : 'week';

    const DAY_SV_TO_EN = {
        'MÅNDAG': 'Monday', 'TISDAG': 'Tuesday', 'ONSDAG': 'Wednesday', 'TORSDAG': 'Thursday', 'FREDAG': 'Friday', 'LÖRDAG': 'Saturday', 'SÖNDAG': 'Sunday',
        'Måndag': 'Monday', 'Tisdag': 'Tuesday', 'Onsdag': 'Wednesday', 'Torsdag': 'Thursday', 'Fredag': 'Friday', 'Lördag': 'Saturday', 'Söndag': 'Sunday'
    };
    const DAY_EN_TO_SV = {
        'MONDAY': 'Måndag', 'TUESDAY': 'Tisdag', 'WEDNESDAY': 'Onsdag', 'THURSDAY': 'Torsdag', 'FRIDAY': 'Fredag', 'SATURDAY': 'Lördag', 'SUNDAY': 'Söndag',
        'Monday': 'Måndag', 'Tuesday': 'Tisdag', 'Wednesday': 'Onsdag', 'Thursday': 'Torsdag', 'Friday': 'Fredag', 'Saturday': 'Lördag', 'Sunday': 'Söndag'
    };

    function isZataRestaurant(name, text, url) {
        if (name && /z[äa]ta/i.test(name)) return true;
        if (url && /z[äa]ta|mashie|matildaplatform/i.test(url)) return true;
        if (text && /vego\s+(?:sv|en)/i.test(text)) return true;
        return false;
    }

    function filterZataText(text, lang) {
        if (!text) return text;
        const lines = text.split('\n');
        const out = [];
        const enCats = ['vego en', 'fish', 'meat', 'streetfood en', 'vegetarian'];
        const svCats = ['vego sv', 'fisk', 'kött', 'streetfood sv', 'vegetariskt'];

        let i = 0;
        while (i < lines.length) {
            const line = lines[i].trim();
            if (!line) {
                out.push('');
                i++;
                continue;
            }

            // Check if day header
            const dayMatch = /^(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b/i.exec(line);
            if (dayMatch) {
                let dayName = line;
                const rawUpper = dayMatch[1].toUpperCase();
                if (lang === 'en') {
                    if (DAY_SV_TO_EN[rawUpper]) {
                        dayName = line.replace(new RegExp(`^${rawUpper}\\b`, 'i'), DAY_SV_TO_EN[rawUpper]);
                    }
                } else {
                    if (DAY_EN_TO_SV[rawUpper]) {
                        dayName = line.replace(new RegExp(`^${rawUpper}\\b`, 'i'), DAY_EN_TO_SV[rawUpper]);
                    }
                }
                out.push(dayName);
                i++;
                continue;
            }

            // Standalone category line: "Vego Sv", "Vego En", "Fisk", "Fish", etc.
            const mCat = /^(Vego\s+Sv|Vego\s+En|Fisk|Fish|Kött|Meat|Streetfood\s+Sv|Streetfood\s+En|[A-Za-zÅÄÖåäö\- ]+\s+(?:Sv|En))\s*[:.]?$/i.exec(line);
            if (mCat) {
                const cat = mCat[1].trim();
                let dish = '';
                if (i + 1 < lines.length) {
                    const nextLine = lines[i + 1].trim();
                    if (!/^(Vego\s+Sv|Vego\s+En|Fisk|Fish|Kött|Meat|Streetfood|Måndag|Tisdag|Onsdag|Torsdag|Fredag|Monday|Tuesday|Wednesday|Thursday|Friday)\b/i.test(nextLine)) {
                        dish = nextLine;
                        i++;
                    }
                }

                const cLow = cat.toLowerCase();
                const isEn = enCats.includes(cLow) || cLow.endsWith(' en');
                let cleanLabel = cat.replace(/\s+(sv|en)$/i, '').trim();
                if (cleanLabel.toLowerCase() === 'vego') cleanLabel = 'Vego';

                if (lang === 'en' && isEn) {
                    out.push(`${cleanLabel}: ${dish}`);
                } else if (lang === 'sv' && !isEn) {
                    out.push(`${cleanLabel}: ${dish}`);
                }
                i++;
                continue;
            }

            // Inline category line: "Vego Sv: ...", "Fish: ...", etc.
            const mInline = /^(Vego\s+Sv|Vego\s+En|Fisk|Fish|Kött|Meat|Streetfood\s+Sv|Streetfood\s+En|[A-Za-zÅÄÖåäö\- ]+\s+(?:Sv|En))\s*:\s*(.+)$/i.exec(line);
            if (mInline) {
                const cat = mInline[1].trim();
                const dish = mInline[2].trim();
                const cLow = cat.toLowerCase();
                const isEn = enCats.includes(cLow) || cLow.endsWith(' en');
                let cleanLabel = cat.replace(/\s+(sv|en)$/i, '').trim();
                if (cleanLabel.toLowerCase() === 'vego') cleanLabel = 'Vego';

                if (lang === 'en' && isEn) {
                    out.push(`${cleanLabel}: ${dish}`);
                } else if (lang === 'sv' && !isEn) {
                    out.push(`${cleanLabel}: ${dish}`);
                }
                i++;
                continue;
            }

            out.push(line);
            i++;
        }
        return out.filter(l => l.trim().length > 0).join('\n');
    }

    const GC_SWEDISH_DISH_WORDS = new Set([
        'och', 'med', 'samt', 'serveras', 'kokt', 'stekt', 'ugnsbakad', 'rostad', 'rostade',
        'potatis', 'sås', 'fläsk', 'kött', 'fisk', 'morötter', 'ärtor', 'bönor', 'kål',
        'alt', 'eller', 'nyslaget', 'nattbakad', 'svamp', 'gratäng', 'gryta', 'till', 'smör',
        'lingon', 'pannkakor', 'sylt', 'grädde', 'soppa', 'färsk', 'het', 'klyftpotatis',
        'biff', 'dragon', 'råstekt', 'persiljestekt', 'gräslök', 'kolja', 'jordärtskocka',
        'sesamtopping', 'ångat', 'soja-lime', 'syrlig', 'sötsyrlig', 'sötsalt', 'vetenudlar',
        'vitlök', 'kycklinggryta', 'kokosmjölk', 'vitvinssås', 'nygräddade', 'rårörda', 'saltgurka',
        'morotssallad', 'fläskkarré', 'potatisgratäng', 'fiskburgare', 'briochebröd', 'vitlöksdressing',
        'örter', 'dagens', 'veckans', 'smaksatt', 'persilja', 'kapriscreme', 'pepparrotscréme',
        'grönpepparbiff', 'viltskavsgryta', 'kikärtsgryta', 'stekost', 'fetaostbiffar',
        'ärtbakad', 'kryddbakad', 'tempurafriterad', 'persiljeslungade', 'getostkräm'
    ]);

    const GC_ENGLISH_DISH_WORDS = new Set([
        'with', 'and', 'served', 'is', 'sauce', 'fried', 'baked', 'roasted', 'steamed',
        'salad', 'cream', 'creme', 'soup', 'or', 'potato', 'potatoes', 'beans', 'peas',
        'pork', 'chicken', 'cod', 'salmon', 'cheese', 'stew', 'patties', 'mashed', 'slow',
        'cooked', 'bread', 'cabbage', 'herbs', 'herb', 'rice', 'peanuts', 'pickled', 'onion',
        'onions', 'garlic', 'french', 'fries', 'sweet', 'sour', 'stir-fried', 'vegetables',
        'noodles', 'blackened', 'chickpea', 'southern', 'smoked', 'game', 'salted', 'brined',
        'cucumber', 'whipped', 'lingonberries', 'savoy', 'wedge', 'peppercorn', 'haddock',
        'pan', 'cakes', 'spicy', 'jam', 'caramelized', 'green', 'white', 'wine', 'goat',
        'truffle', 'seeds', 'arugula', 'sun-dried', 'deep', 'parsley', 'haricot', 'verts',
        'horseradish', 'dijon-tarragon', 'tarragon', 'jasmin', 'panko', 'schnitzel',
        'tofu', 'curry', 'yogurt', 'dressing', 'gratin', 'burger', 'burgers',
        'greek', 'tzatziki', 'peppers', 'tartar', 'lemon'
    ]);

    function isGCRestaurant(name, text, url) {
        if (name && /(^|\b)(gc|grand\s*central|spirafood|spira)(\b|$)/i.test(name)) return true;
        if (url && /(^|\b|\/)(gc|grand-central|spirafood)(\b|\/|$)/i.test(url)) return true;
        if (text && /volvo-lunchmeny|spirafood/i.test(text)) return true;
        return false;
    }

    function detectGCLineLang(line) {
        if (/[åäöÅÄÖ]/.test(line)) return 'sv';
        const words = (line.toLowerCase().match(/[a-zA-ZåäöÅÄÖ\-]+/g) || []);
        let svScore = 0;
        let enScore = 0;
        for (const w of words) {
            if (GC_SWEDISH_DISH_WORDS.has(w)) svScore++;
            if (GC_ENGLISH_DISH_WORDS.has(w)) enScore++;
        }
        if (svScore > enScore) return 'sv';
        if (enScore > svScore) return 'en';
        if (words.some(w => ['with', 'and', 'served', 'is', 'the', 'of'].includes(w))) return 'en';
        if (words.some(w => ['och', 'med', 'samt', 'serveras', 'av', 'på'].includes(w))) return 'sv';
        return 'sv';
    }

    function filterGCText(text, lang) {
        if (!text) return text;
        const lines = text.split('\n');
        const out = [];

        for (let i = 0; i < lines.length; i++) {
            const line = lines[i].trim();
            if (!line) {
                out.push('');
                continue;
            }

            const dayMatch = /^(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b/i.exec(line);
            if (dayMatch) {
                let dayName = line;
                const rawUpper = dayMatch[1].toUpperCase();
                if (lang === 'en') {
                    if (DAY_SV_TO_EN[rawUpper]) dayName = line.replace(new RegExp('^' + rawUpper + '\\b', 'i'), DAY_SV_TO_EN[rawUpper]);
                } else {
                    if (DAY_EN_TO_SV[rawUpper]) dayName = line.replace(new RegExp('^' + rawUpper + '\\b', 'i'), DAY_EN_TO_SV[rawUpper]);
                }
                out.push(dayName);
                continue;
            }

            const lineLang = detectGCLineLang(line);
            if (lineLang === lang) {
                out.push(line);
            }
        }
        return out.filter(l => l.trim().length > 0).join('\n');
    }

    function extractWeeklySection(text, restaurantName) {
        if (!text) return { daysText: '', weeklyText: '', noteText: '' };
        const isTheGrill = restaurantName && /the\s*grill/i.test(restaurantName);

        // Extract disclaimer note text if present
        let noteText = '';
        const grillFootnoteMatch = /(UNDER LUNCHEN SERVERAS ÄVEN[\s\S]*)/i.exec(text);
        const standardNoteMatch = /(Lunch serveras vardagar[\s\S]*?(?:ändringar i lunchmenyn\.?|ändringar\.?|klockan\s*\d+–\d+[\s\S]*?(?:\.|$))|Vi reserverar oss för[\s\S]*?(?:ändringar i lunchmenyn\.?|\.|$))/i.exec(text);

        if (isTheGrill && grillFootnoteMatch) {
            noteText = grillFootnoteMatch[1].trim();
        } else if (standardNoteMatch) {
            noteText = standardNoteMatch[0].trim();
        } else if (grillFootnoteMatch) {
            noteText = grillFootnoteMatch[1].trim();
        }

        let cleaned = text;
        if (noteText) {
            cleaned = cleaned.replace(noteText, '').trim();
        }

        if (isTheGrill) {
            return { daysText: cleaned, weeklyText: '', noteText };
        }
        // Kooperativet har "VECKANS SPECIAL" inne i varje dag, inte som egen veckosektion
        if (/kooperativet/i.test(restaurantName || '')) {
            return { daysText: cleaned, weeklyText: '', noteText };
        }

        const dayRegex = /(?:^|\n|\b)\s*(MÅNDAG|TISDAG|ONSDAG|TORSDAG|FREDAG|LÖRDAG|SÖNDAG|MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\b(?![^\n]*\bdessert\b)/gi;
        const dayMatches = [];
        let m;
        while ((m = dayRegex.exec(cleaned)) !== null) {
            dayMatches.push({ day: m[1], index: m.index, end: m.index + m[0].length });
        }

        // Bara Tildas har en veckomeny som börjar direkt med kategorinamn (KÖTT ❖ ... FISK ❖ ...) utan "Veckans:"-rubrik.
        // För alla andra restauranger med kategoriserade rätter (Saras, Ferraris, Kock & Rock, Arya etc.)
        // får inte "Kött:" tolkas som början på en veckomeny!
        const isTildas = restaurantName && /tilda/i.test(restaurantName);
        if (isTildas) {
            const heading = /^\s*LUNCH\s+V\.?\s*\d+\s*$/im.exec(cleaned);
            if (heading) return {daysText: cleaned.slice(0, heading.index).trim(),
                weeklyText: cleaned.slice(heading.index + heading[0].length).trim(), noteText};
        }
        const weeklyHeaderRegex = isTildas
            ? /(?:^|\n)\s*(?:LUNCH\s*V\d+[^\n]*)?(?:(VECKANS[^\n:]*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY[^\n:]*|(?:KÖTT|FISK|PASTA|SALLAD|BURGARE)\s*[:/]|KÖTT\s+[/❖])|LUNCH\s*V\d+)/i
            : /(?:^|\n)\s*(?:LUNCH\s*V\d+[^\n]*)?(?:(VECKANS[^\n:]*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY[^\n:]*|ALLTID\s+HOS[^\n:]*)|LUNCH\s*V\d+)/i;

        if (dayMatches.length === 0) {
            const wMatch = weeklyHeaderRegex.exec(cleaned);
            if (wMatch) {
                let daysPart = cleaned.slice(0, wMatch.index).trim();
                let weeklyPart = cleaned.slice(wMatch.index).trim();
                weeklyPart = weeklyPart.replace(/^(?:LUNCH\s*V\d+[^\n]*|VECKANS[^\n:]*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY[^\n:]*|ALLTID\s+HOS[^\n:]*)\s*/i, '').trim();
                return { daysText: daysPart, weeklyText: weeklyPart, noteText };
            }
            return { daysText: cleaned, weeklyText: '', noteText };
        }

        const lastDayEnd = dayMatches[dayMatches.length - 1].end;
        const afterDays = cleaned.slice(lastDayEnd);
        const wMatch = weeklyHeaderRegex.exec(afterDays);

        if (wMatch) {
            const weeklyStart = lastDayEnd + wMatch.index;
            let daysText = cleaned.slice(0, weeklyStart).trim();
            let weeklyRaw = cleaned.slice(weeklyStart).trim();
            weeklyRaw = weeklyRaw.replace(/^(?:LUNCH\s*V\d+[^\n]*|VECKANS[^\n:]*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY[^\n:]*|ALLTID\s+HOS[^\n:]*)\s*/i, '').trim();
            return { daysText, weeklyRaw: weeklyRaw, weeklyText: weeklyRaw, noteText };
        }

        // Also check if weekly header appeared before the days
        const firstDayIndex = dayMatches[0].index;
        const beforeDays = cleaned.slice(0, firstDayIndex);
        const topMatch = weeklyHeaderRegex.exec(beforeDays);
        if (topMatch) {
            let weeklyRaw = beforeDays.slice(topMatch.index).trim();
            weeklyRaw = weeklyRaw.replace(/^(?:LUNCH\s*V\d+[^\n]*|VECKANS[^\n:]*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY[^\n:]*|ALLTID\s+HOS[^\n:]*)\s*/i, '').trim();
            let daysText = cleaned.slice(firstDayIndex).trim();
            return { daysText, weeklyText: weeklyRaw, noteText };
        }

        return { daysText: cleaned, weeklyText: '', noteText };
    }

    function parseNumberedList(text) {
        if (!text) return null;
        const itemRegex = /(?:^|\n|\s+)(\d{1,2})[\.\)]\s*(?=[A-ZÅÄÖa-z])/g;
        const matches = [];
        let m;
        while ((m = itemRegex.exec(text)) !== null) {
            const fullMatch = m[0];
            const num = m[1];
            const numOffset = fullMatch.indexOf(num);
            const numStart = m.index + numOffset;
            const dishStart = m.index + fullMatch.length;
            matches.push({ num, matchStart: m.index, dishStart, end: m.index + fullMatch.length });
        }
        if (matches.length > 1) {
            const items = [];
            for (let i = 0; i < matches.length; i++) {
                const cur = matches[i];
                const next = matches[i + 1];
                let itemText = text.slice(cur.dishStart, next ? next.matchStart : text.length).trim();
                itemText = itemText
                    .replace(/Kolgr\s+illad/gi, 'Kolgrillad')
                    .replace(/mari\s+nerad/gi, 'marinerad')
                    .replace(/\s+,\s*/g, ', ')
                    .replace(/\(\s*stark\s*\)/gi, '(stark)')
                    .replace(/\s+/g, ' ')
                    .trim();
                items.push({ num: cur.num, text: itemText });
            }
            return items;
        }
        return null;
    }

    function parseTildasWeekly(weeklyText, lang) {
        if (!weeklyText) return [];
        // A standalone section name belongs to the dish, even if its inline category is different.
        const sections = [];
        let section = '';
        for (const raw of weeklyText.split('\n')) {
            const line = raw.trim();
            if (!line) continue;
            if (canonicalDishTag(line)) section = canonicalDishTag(line);
            else if (section) sections.push({label: section, content: line});
        }
        if (sections.length && canonicalDishTag(weeklyText.trim().split('\n')[0])) return sections;
        let cleaned = weeklyText.replace(/^(?:LUNCH\s*V\d+|VECKANS(?:\s+[A-ZÅÄÖa-z]+)*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY(?:\s+[A-ZÅÄÖa-z]+)*)\s*/i, '').trim();
        cleaned = cleaned.replace(/Lunch serveras vardagar[\s\S]*?(?:ändringar i lunchmenyn\.?|ändringar\.?|\.|$)/gi, '')
                         .replace(/Vi reserverar oss för[\s\S]*?(?:ändringar i lunchmenyn\.?|\.|$)/gi, '').trim();

        const catRegex = /(?:^|\n|\s)(KÖTT|FISK|PASTA|SALLAD|BURGARE|VEGETARISKT|VEGAN)\b/gi;
        const matches = [];
        let m;
        while ((m = catRegex.exec(cleaned)) !== null) {
            matches.push({ cat: m[1].toUpperCase(), index: m.index, end: m.index + m[0].length });
        }

        const CAT_LABELS_SV = {
            'KÖTT': 'Kött', 'FISK': 'Fisk', 'PASTA': 'Pasta', 'SALLAD': 'Sallad', 'BURGARE': 'Burgare', 'VEGETARISKT': 'Vegetariskt', 'VEGAN': 'Vegan'
        };
        const CAT_LABELS_EN = {
            'KÖTT': 'Meat', 'FISK': 'Fish', 'PASTA': 'Pasta', 'SALLAD': 'Salad', 'BURGARE': 'Burger', 'VEGETARISKT': 'Vegetarian', 'VEGAN': 'Vegan'
        };

        const results = [];
        for (let i = 0; i < matches.length; i++) {
            const cur = matches[i];
            const next = matches[i + 1];
            let content = cleaned.slice(cur.end, next ? next.index : cleaned.length).trim();
            content = content.replace(/^[❖•\-\*:\s/]+/, '').replace(/[❖•]+/g, ' / ').replace(/\s+/g, ' ').replace(/\s*\/\s*\/\s*/g, ' / ').trim();
            content = content.replace(/^(?:\/\s*)+/, '').replace(/(?:\/\s*)+$/, '').trim();
            // Ta bort eventuell dubbel kategorigrund som "Kyckling: Kycklingsallad"
            content = content.replace(/^(?:[A-Z]\s*:\s*)?(Vegetariskt|Vegetarisk|Vego|Fisk|Kött|Streetfood|Pasta|Sallad|Burgare|Soppa|Kyckling)\s*:\s*/i, '');
            if (!content || content.length < 2) continue;

            if (lang === 'en') {
                content = translateCulinaryText(content);
            }

            const label = lang === 'en' ? (CAT_LABELS_EN[cur.cat] || cur.cat) : (CAT_LABELS_SV[cur.cat] || cur.cat);
            results.push({ label, content });
        }
        return results;
    }

    // Bistro: rad utan " – " är en rubrik, rader med " – " är tillbehör till rubriken ovanför
    function parseBistroWeekly(weeklyText) {
        if (!weeklyText) return [];
        const items = [];
        weeklyText.split('\n').forEach(raw => {
            const line = raw.replace(/^[❖•\-\*]\s*/, '').trim();
            if (!line) return;
            if (/\s[–-]\s/.test(line) && items.length) {
                items[items.length - 1].sides.push(line);
            } else {
                items.push({ title: line.replace(/:(?=\S)/, ': '), sides: [] });
            }
        });
        return items;
    }

    function formatWeeklyDishes(weeklyText, noteText) {
        if (!weeklyText) return '';
        let cleaned = weeklyText.replace(/^(?:LUNCH\s*V\d+|VECKANS(?:\s+[A-ZÅÄÖa-z]+)*|HELA\s+VECKAN|STÅENDE\s+MENY|WEEKLY(?:\s+[A-ZÅÄÖa-z]+)*)\s*/i, '').trim();

        const catNames = ['KÖTT', 'FISK', 'PASTA', 'SALLAD', 'BURGARE', 'VEGETARISKT', 'VEGAN', 'MEAT', 'FISH', 'SALAD', 'BURGER'];
        const catRegex = new RegExp('\\b(' + catNames.join('|') + ')\\b', 'gi');

        const matches = [];
        let m;
        while ((m = catRegex.exec(cleaned)) !== null) {
            matches.push({ cat: m[1].toUpperCase(), index: m.index, end: m.index + m[0].length });
        }

        const CAT_TRANSLATIONS = {
            'KÖTT': 'Kött', 'FISK': 'Fisk', 'PASTA': 'Pasta', 'SALLAD': 'Sallad', 'BURGARE': 'Burgare', 'VEGETARISKT': 'Vegetariskt', 'VEGAN': 'Vegan',
            'MEAT': 'Kött', 'FISH': 'Fisk', 'SALAD': 'Sallad', 'BURGER': 'Burgare'
        };
        const CAT_TRANSLATIONS_EN = {
            'KÖTT': 'Meat', 'FISK': 'Fish', 'PASTA': 'Pasta', 'SALLAD': 'Salad', 'BURGARE': 'Burger', 'VEGETARISKT': 'Vegetarian', 'VEGAN': 'Vegan',
            'MEAT': 'Meat', 'FISH': 'Fish', 'SALAD': 'Salad', 'BURGER': 'Burger'
        };

        if (matches.length === 0) {
            let plain = cleaned.split('\n').map(s => s.replace(/^[❖•\-\*]\s*/, '').trim()).filter(Boolean).join('\n');
            if (currentLang === 'en') plain = translateCulinaryText(plain);
            return plain;
        }

        const parts = [];
        for (let i = 0; i < matches.length; i++) {
            const cur = matches[i];
            const next = matches[i + 1];
            let content = cleaned.slice(cur.end, next ? next.index : cleaned.length).trim();
            content = content.replace(/^[❖•\-\*:\s/]+/, '').replace(/[❖•]+/g, ' ').replace(/\s+/g, ' ').trim();

            let catName = currentLang === 'en' ? (CAT_TRANSLATIONS_EN[cur.cat] || cur.cat) : (CAT_TRANSLATIONS[cur.cat] || cur.cat);
            if (currentLang === 'en') content = translateCulinaryText(content);

            parts.push(`${catName}: ${content}`);
        }
        return parts.join('\n');
    }

    function extractToday(text, restaurantName) {
        if (!text) return text;
        const isTildas = restaurantName && /tilda/i.test(restaurantName);
        const isTheGrill = restaurantName && /the\s*grill/i.test(restaurantName);
        const isZata = isZataRestaurant(restaurantName, text);
        const isGC = isGCRestaurant(restaurantName, text);
        const { daysText, weeklyText, noteText } = extractWeeklySection(text, restaurantName);
        let target = daysText || text;
        if (isZata) {
            target = filterZataText(target, currentLang);
        } else if (isGC) {
            target = filterGCText(target, currentLang);
        }

        const idx   = menuWeekday();
        const todaySv = WEEKDAYS[idx === 0 ? 6 : idx - 1];
        const todayEn = WEEKDAYS_EN[idx === 0 ? 6 : idx - 1];
        const allDays = [...WEEKDAYS, ...WEEKDAYS_EN];
        const targetDays = [todaySv, todayEn];

        const lines = target.split('\n');
        let start = -1, end = lines.length;
        for (let i = 0; i < lines.length; i++) {
            const l = lines[i].trim();
            if (start === -1 && targetDays.some(d => new RegExp('\\b' + d + '\\b', 'i').test(l))) {
                start = i;
            } else if (start !== -1) {
                if (allDays.filter(d => !targetDays.includes(d)).some(d => new RegExp('\\b' + d + '\\b', 'i').test(l))) {
                    end = i;
                    break;
                }
            }
        }
        const hasDayHeaders = lines.some(l => allDays.some(d => new RegExp('^\\s*' + d + '\\b', 'i').test(l)));
        let todayText = start === -1
            ? (idx >= 1 && idx <= 5 && hasDayHeaders ? I18N[currentLang].noTodayMenu : target)
            : lines.slice(start, end).join('\n').trim();

        if (isTheGrill || isZata) {
            const catRegex = /(?:^|\n)\s*(KÖTT|FISK|VEGETARISKT|VEGAN|SALLAD|PASTA|BURGARE|VEGO|MEAT|FISH|STREETFOOD)\s*:\s*/gi;
            const catMatches = [];
            let cm;
            while ((cm = catRegex.exec(todayText)) !== null) {
                catMatches.push({ cat: cm[1].toUpperCase(), index: cm.index, end: cm.index + cm[0].length });
            }
            if (catMatches.length > 0) {
                const CAT_LABELS_SV = { 'KÖTT': 'Kött', 'MEAT': 'Kött', 'FISK': 'Fisk', 'FISH': 'Fisk', 'VEGETARISKT': 'Vegetariskt', 'VEGAN': 'Vegan', 'VEGO': 'Vego', 'SALLAD': 'Sallad', 'PASTA': 'Pasta', 'BURGARE': 'Burgare', 'STREETFOOD': 'Streetfood' };
                const CAT_LABELS_EN = { 'KÖTT': 'Meat', 'MEAT': 'Meat', 'FISK': 'Fish', 'FISH': 'Fish', 'VEGETARISKT': 'Vegetarian', 'VEGAN': 'Vegan', 'VEGO': 'Vego', 'SALLAD': 'Salad', 'PASTA': 'Pasta', 'BURGARE': 'Burger', 'STREETFOOD': 'Streetfood' };
                const items = [];
                for (let j = 0; j < catMatches.length; j++) {
                    const cCur = catMatches[j];
                    const cNext = catMatches[j + 1];
                    let dish = todayText.slice(cCur.end, cNext ? cNext.index : todayText.length).trim();
                    dish = dish.replace(/\s+/g, ' ').trim();
                    const label = currentLang === 'en' ? (CAT_LABELS_EN[cCur.cat] || cCur.cat) : (CAT_LABELS_SV[cCur.cat] || cCur.cat);
                    items.push(`${label}: ${dish}`);
                }
                const dayHeader = todayText.slice(0, catMatches[0].index).trim();
                todayText = (dayHeader ? dayHeader + '\n' : '') + items.join('\n');
            }
            if (isTheGrill) {
                const grillFootnote = currentLang === 'en'
                    ? 'During lunch we also serve:\nKoobideh, Joojeh and Adana, vegan Koobideh as well as a veggie grill.'
                    : 'Under lunchen serveras även:\nKoobideh, Joojeh och Adana, vegansk Koobideh samt en veggiegrill.';
                todayText += `\n\n${grillFootnote}`;
            }
        }

        if (weeklyText) {
            if (isTildas) {
                const cats = parseTildasWeekly(weeklyText, currentLang);
                if (cats.length > 0) {
                    todayText += '\n\n' + cats.map(c => `${c.label}: ${c.content}`).join('\n');
                } else {
                    todayText += '\n\nVeckans:\n' + formatWeeklyDishes(weeklyText, noteText);
                }
            } else if (/kock/i.test(restaurantName || '')) {
                const weeklyLabel = currentLang === 'en' ? 'Specials:' : 'Stående favoriter:';
                const lines = weeklyText.split('\n')
                    .map(l => l.trim())
                    .filter(l => l && !/^(?:pasta\s*:\s*)?pasta\s*luckan:?$/i.test(l) && !/^alltid hos/i.test(l));
                todayText += `\n\n${weeklyLabel}\n` + lines.join('\n');
            } else {
                const weeklyLabel = currentLang === 'en' ? 'Weekly specials:' : 'Veckans:';
                const formatted = formatWeeklyDishes(weeklyText, noteText, false);
                todayText += `\n\n${weeklyLabel}\n${formatted}`;
            }
        }
        if (isTildas) {
            const tildasDisclaimer = currentLang === 'en'
                ? 'Lunch is served weekdays 11–15. Beverage, salad and coffee included.\nWe reserve the right to make changes to the lunch menu.'
                : 'Lunch serveras vardagar klockan 11–15. Dryck, sallad och kaffe ingår.\nVi reserverar oss för eventuella ändringar i lunchmenyn.';
            todayText += `\n\n${tildasDisclaimer}`;
        }
        return todayText;
    }
