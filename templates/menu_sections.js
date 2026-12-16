// Parse source structure before selecting a day: standing dishes can be before Monday or after Friday.
function lunchSections(raw, name, mode, today, en) {
    const days = ['måndag','tisdag','onsdag','torsdag','fredag','lördag','söndag'];
    const english = ['monday','tuesday','wednesday','thursday','friday','saturday','sunday'];
    const heading = new RegExp(`^(${days.concat(english).join('|')})(?:\\s*[:–-]?\\s*(?:(?:v\\.?|vecka|week)\\s*\\d+|\\d{1,2}(?:[/. -].*)?))?\\s*[:–-]?$`, 'i');
    let text = raw.replace(/[\u200b-\u200d\ufeff]/g,'').replace(/^M\s*\nÅNDAG/gim,'MÅNDAG');
    const labels = en ? english : days;
    const weeklyLabel = en ? 'All week' : 'Hela veckan';
    const groups = new Map(), notes = [];
    let key = 'intro';
    for (let line of text.split(/\r?\n/)) {
        line = line.trim();
        const d = heading.exec(line);
        if (d) { key = days.concat(english).indexOf(d[1].toLowerCase()) % 7; continue; }
        if (/kooperativet/i.test(name) && /^\(event (?:på|on|at) kooperativet\)/i.test(line)) key='navigation';
        if (key==='navigation') continue;
        if (/^(?:alltid (?:på|hos|on)|always (?:at|on)|veckans extrarätter|weekly extras|veckans sallader|weekly salads|veckans$|under lunchen serveras även|during lunch.*(?:serve|offer)|(?:soppa:\s*|soup:\s*)?(?:veckans soppa|soup of the week)|veckans\s*steak:)/i.test(line)) {
            key = 'weekly';
            if (/^(?:under lunchen|during lunch)/i.test(line)) continue;
            if (/^veckans\s*steak:/i.test(line)) line = line.replace(/^.*?:\s*/, '');
            else if (!/(?:veckans soppa|soup of the week)/i.test(line)) continue;
        }
        if (/^(?:Inez & Ernst|Ta (?:med|with) dig lunchen|Take your lunch|Telefon:|Phone:|Kuponghäfte|Mail:|Vill du få vår lunchmeny)/i.test(line)) break;
        if (/^(?:Ingår i dagens rätt|Included in today|Lunchmeny v|Lunch menu (?:v|week)|Pris:\s*\d|Price:\s*\d)/i.test(line)) key = 'note';
        if (key === 'note') { if (line) notes.push(line); continue; }
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(line);
    }
    const dated = [...groups.keys()].some(k => typeof k === 'number');
    const sections = [];
    for (const [k, lines] of groups) {
        if (k === 'intro' && dated || typeof k === 'number' && mode === 'today' && k !== today) continue;
        const dishes = lunchSectionDishes(lines, name, k === 'weekly', mode, today, en);
        if (dishes.length) sections.push({label:k === 'weekly' ? weeklyLabel : typeof k === 'number' && mode !== 'today' ? labels[k][0].toUpperCase()+labels[k].slice(1) : '', dishes, weekly:k === 'weekly'});
    }
    sections.sort((a,b) => Number(a.weekly)-Number(b.weekly));
    return {sections, notes, dated};
}

function lunchSectionDishes(lines, name, weekly, mode, today, en) {
    const categories = 'kött|meat|fisk|fish|kyckling|chicken|vegetariskt?|vegetarian|vego?|vegansk|vegan|sallad|salad|pasta|pizza|soppa|soup|street\\s?food|burgare|burger|dessert|fredagsmys';
    const prefix = new RegExp(`^(${categories})\\s*:\\s*`, 'i');
    const header = new RegExp(`^(?:${categories})\\s*:?$`, 'i');
    let items = [], row, nextTag = '', blank = true, skip = false, windowLabel = '';
    const bistro = /bistro lindholmen/i.test(name), west = /west end/i.test(name);
    const station = /^(?:siam wok|kött & sånt|meat & sånt|fish market 1936|salladsbaren|salad bar|världen|thai|indiskt|world|indian|veckans special|weekly special|vegetariskt alternativ:|quinoa)$/i;
    for (let source of lines) {
        let line = source.replace(/^(?:[A-D]\d?:\s*)?(?:\d{1,2}[.)](?!-)\s*)?[❖•]?\s*/i,'').trim();
        if (!line) { blank = true; continue; }
        if (/^(?:\+|\d{1,2}(?:\/\d{1,2})?|(?:lunch(?:meny)?\s+)?(?:vecka|week|v\.?)\s*\d+.*|lunchmeny|restaurang tegels sallader:|dagens)$/i.test(line)) continue;
        const match = prefix.exec(line);
        let cat = match ? match[1] : '';
        if (match) line = line.slice(match[0].length).replace(/^[A-D]\d?:\s*/i,'');
        if (/^flavour as /i.test(line)) { nextTag = /veggie/i.test(line) ? 'Vegetarisk' : ''; row=null; continue; }
        if (/lunchlabbet/i.test(name) && row && /^(sallad|salad)$/.test(line)) { row.parts.push(line); continue; }
        if (header.test(source.trim()) || /^(?:veckans gröna|green of the week|veckans vegetariska|vegetarian of the week|veckans soppa|soup of the week|veckans fångst|catch of the week|dagens kött|meat of the day)$/i.test(line)) {
            nextTag = /gröna|veggie|vegetarian|vegetaris/i.test(line) ? 'Vegetarisk' : cat || line.replace(/:$/,'');
            row=null; continue;
        }
        if (station.test(line)) { row=null; nextTag = /^quinoa$/i.test(line) ? 'Quinoa' : ''; continue; }
        if (bistro && weekly) {
            const range = /^(?:(?:vegetarisk[t]?|vegetarian)\s+)?(mån[-–]tis|mon[-–]tue|ons[-–]tor|wed[-–]thu|fre|fri)\s*:\s*/i.exec(line);
            if (range) {
                const start = /^(mån|mon)/i.test(range[1]) ? 0 : /^(ons|wed)/i.test(range[1]) ? 2 : 4;
                skip = mode==='today' && !(today >= start && today <= Math.min(start+1,4));
                windowLabel = mode==='week' ? range[1] : '';
                line=line.slice(range[0].length); row=null;
            }
            if (/^(?:c[ae]+sarsallad|caesar salad)/i.test(line)) { skip=false; windowLabel=''; row=null; }
            if (skip) continue;
            line=line.replace(/^veckans:\s*/i,'');
        }
        if (!line) continue;
        const continuation = row && (
            /^(?:och |and |samt |med |with |serveras |served |chili \d\/|pris\s+\d|price\s+\d|fullbokat|fully booked|\d+\s*(?:kr|[.:,]-))/i.test(line) ||
            /[,&–-]$/.test(row.parts.at(-1)) && !cat ||
            /lunchlabbet|restaurang gourm/i.test(name) && !cat && !/^[A-D]\d?:/i.test(source) && (!blank || /^[a-zåäö]/.test(line)) ||
            /nordic taste|^roots$/i.test(name) ||
            bistro && !blank && row.parts.length === 1 && !/^(?:c[ae]+sarsallad|caesar salad)/i.test(line) ||
            west && (!cat || /^(?:roman|romaine)\b/i.test(line)) ||
            /divan/i.test(name) && !/^\d+[.)]/.test(source) && !weekly
        );
        if (continuation) {row.parts.push(line); if (bistro && /^pytt bellman/i.test(row.parts[0]) && cat) row.tags.push(cat);}
        else {
            if (nextTag==='Quinoa') { line = line.replace(/^(?:sallad|salad)\b/i,en?'Quinoa salad':'Quinoasallad'); nextTag=''; }
            row = {parts:[line], tags:[cat,nextTag].filter(Boolean), windowLabel};
            items.push(row); nextTag='';
        }
        blank=false;
    }
    return items.flatMap(item => lunchDishParts(item, name, en));
}

function lunchDishParts({parts, tags, windowLabel}, name, en) {
    let first=parts[0], tail=parts.slice(1).join(' '), price='';
    const priceRe = /\(?\b(\d{2,4})\s*(?:kr\b|[.:,]\s*[-–]+)\)?/i;
    const takePrice = s => s.replace(priceRe, (_,n) => {price=n+' kr'; return '';}).trim().replace(/,\s*$/,'');
    first=takePrice(first); tail=takePrice(tail).replace(/^(?:pris|price)\s*(?=$|fullbokat|fully booked)/i,'').trim();
    const make = (title,description='',cats=tags) => ({title:title.trim(),description:description.trim(),tags:cats,price,windowLabel});
    if (/the grill/i.test(name) && /koobideh.*joojeh.*adana/i.test(first)) {
        return (first.replace(/\s+(?:för|for)\s*$/i,'').split(/\s*,\s*|\s+(?:och|and|samt)\s+/i)).map(v=>make(v.replace(/^(?:en|a)\s+/i,''),'',['Grill', /vegansk|vegan/i.test(v)?'Vegansk':/veggie/i.test(v)?'Vegetarisk':'']));
    }
    const all = [first,tail].join(' ');
    if (/c[ae]+sar/i.test(first) && /(?:kyckling|chicken)\s*(?:&|och|and)\s*bacon\s*(?:\/|eller|or)\s*(?:räkor|shrimp)/i.test(all)) {
        const sides=all.replace(/^.*?\(\s*/,'').replace(/(?:kyckling|chicken)\s*(?:&|och|and)\s*bacon\s*(?:\/|eller|or)\s*(?:räkor|shrimps?)/i,'').replace(/^(?:c[ae]+sarsallad|caesar salad)\s*/i,'').replace(/^[\s–(-]+|[\s–)]+$/g,'');
        return [make(en?'Chicken and bacon Caesar salad':'Caesarsallad med kyckling och bacon',sides,['Sallad','Kyckling','Kött']),make(en?'Prawn Caesar salad':'Caesarsallad med räkor',sides,['Sallad','Skaldjur'])];
    }
    if (/kebab\s*\/.*falafel/i.test(first)) {
        const sides=first.split(/(?:serveras med|served with)/i)[1] || '';
        return (en ? ['Kebab plate','Chicken plate','Falafel plate'] : ['Kebabtallrik','Kycklingtallrik','Falafeltallrik']).map((v,i)=>make(v,sides,[['Kött','Kyckling','Falafel'][i]]));
    }
    first=first.replace(/^kolgrillad e\s+/i,'Kolgrillade ').replace(/kolgr illad/i,'Kolgrillad').replace(/ky ckling/ig,'kyckling').replace(/koldrillad/i,'Kolgrillad');
    const parenthetical=/^(.*?)\s+\(([^()]+)\)$/.exec(first);
    if (price && parenthetical) {first=parenthetical[1]; tail=[parenthetical[2],tail].filter(Boolean).join(' ');}
    // Prefer a strong title delimiter to “med”: e.g. tortellini med spenat – basilikakräm.
    const split = /\s+[–|]\s+|\s*[|]\s*/.exec(first)
        || /,\s+|\s+(?:som serveras med|serveras? med|is served with|served with|med|with|toppad med|toppad|toppas med|[-])\s+|:\s+/i.exec(first);
    let title=split ? first.slice(0,split.index) : first;
    let desc=[split ? first.slice(split.index+split[0].length) : '',tail].filter(Boolean).join(' ').replace(/\s*\|\s*/g,', ');
    if (/^pasta$|spag[he]*tti$|^nudelwok$|^raggmunk(ar)?$|^bruna bönor$|^pasta pesto$|^quinoa(?:sallad| salad)$/i.test(title) && split && (/med|with/i.test(split[0]) || /^quinoa/i.test(title))) {
        const m=/^([^,–]+?)(?:\s+(?:och|and)\s+(?:lingon|rårörda|löksås)|\s*[,–]|$)/i.exec(desc);
        if (m) { title+=` ${en?'with':'med'} ${m[1].trim()}`; desc=desc.slice(m[1].length).replace(/^[,\s–]+/,''); }
    }
    if (/^pasta\b/i.test(tags[0]||'') && /star bowling/i.test(name) && !/pasta/i.test(title)) title=`Pasta ${en?'with':'med'} ${title}`;
    if (/^(?:havets wallenberg|poisson au vin)|havsabborre|sea bass/i.test(title)) tags=tags.filter(v=>!/^kött$|^meat$/i.test(v)).concat('Fisk');
    if (/^scampi/i.test(title)) tags=['Skaldjur'];
    if (/räksallad|shrimp salad|prawn salad/i.test(title)) tags.push('Skaldjur');
    if (/^t-bone|kebabsallad \(nöt\)|kebab salad \(beef\)/i.test(title)) tags.push('Kött');
    if (/nudelwok|noodle wok/i.test(title)) tags.push('Nudlar');
    if (/cheese sub/i.test(title)) tags.push('Smörgås');
    if (/chorizo/i.test(title) && /lunchexperten/i.test(name)) tags.push('Husman');
    if (/^mexican bowl|^”mexican bowl/i.test(title) && /falafel/i.test(all)) title=en?'Mexican bowl with falafel':'Mexican bowl med falafel';
    if (/^pad kra pao/i.test(title) && / holy|”holy/i.test(title)) { desc=title.replace(/^pad kra pao\s*/i,'')+' '+desc; title='Pad kra pao'; }
    if (/^pasta \(kolla|^pasta \(check/i.test(first)) return [make(en?'Pasta of the day':'Dagens pasta',first.replace(/^.*?\(/,'').replace(/\)$/,''),['Pasta'])];
    if (/^tomatsås|^tomato sauce/i.test(title) && /kock & rock/i.test(name) && /pr[ou]s[ci]/i.test(all)) {
        return [make(en?'Pasta with tomato sauce':'Pasta med tomatsås',desc.replace(/pruscuttio/i,'prosciutto').replace(/mozarella/i,'mozzarella'),['Pasta','Kött'])];
    }
    if (/^sojafärslarb/i.test(title)) tags.push('Vegetarisk');
    if (/^(kryddbakad|spiced) hall?oumi$/i.test(title) && /\btzatziki\b/i.test(desc)) tags.push('Vegetarisk');
    if (/gryta|curry|stew|butter (chicken|halloumi)|palak/i.test(title)) tags.push('Gryta');
    if (/risotto/i.test(title)) tags.push('Risotto');
    if (/bowl/i.test(title)) tags.push('Bowl');
    if (/julbord|christmas buffet/i.test(title)) tags.push('Julbord','Buffé');
    if (/buffé|buffet/i.test(title)) tags.push('Buffé');
    if (/grill|adana/i.test(title)) tags.push('Grill');
    if (/glass med|^glass$|ice cream/i.test(title)) tags.push('Dessert');
    return [make(title,desc,tags)];
}
