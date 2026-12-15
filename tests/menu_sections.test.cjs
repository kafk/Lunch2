const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const parse = vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..','templates','menu_sections.js'),'utf8')+'\nlunchSections');
const rows = (raw,name,day=1,mode='today') => JSON.parse(JSON.stringify(parse(raw,name,mode,day,false))).sections.flatMap(s=>s.dishes);

test('new dishes follow their weekday, not a saved daily menu', () => {
    const text='Måndag\nFisk: Torsk med dillsås\nTisdag\nKyckling: Ny kycklingrätt med ris\nAlltid på Restaurang Tegel:\nPasta: Dagens pasta';
    assert.deepEqual(rows(text,'Tegel').map(d=>d.title),['Ny kycklingrätt','Dagens pasta']);
    assert.equal(rows(text,'Tegel')[0].description,'ris');
    assert.equal(rows(text,'Tegel',0,'week').length,3);
});
test('days attached to standing choices and alternatives remain distinct',()=>{
    const text='Tisdag\nKött: Stekt fläsk\nVECKANS\nVegetariskt: Vegetarisk Mån-tis:Röd curry\nVegetariskt: Tofu – Ris\nVegetariskt: Vegetarisk Ons-Tor: Bönchili\nGuacamole – Nachos\nVegetarisk: Fre: Burgare\nSallad: Caesarsallad\nKyckling: Kyckling & Bacon / Räkor – Krutonger';
    const dishes=rows(text,'Bistro Lindholmen');
    assert.deepEqual(dishes.map(d=>d.title),['Stekt fläsk','Röd curry','Caesarsallad med kyckling och bacon','Caesarsallad med räkor']);
    assert.deepEqual(dishes.at(-1).tags,['Sallad','Skaldjur']);
    assert.match(dishes[1].description,/Tofu/);
});
test('prices, continuations and dated availability stay on the right dish',()=>{
    const sample='Tisdag\nFisk: Dagens fångst med smör\n170.-\nOnsdag\nJulbord\nPris 350 kr\nFULLBOKAT';
    assert.equal(rows(sample,'Sankt Jörgen')[0].price,'170 kr');
    assert.equal(rows(sample,'Malins Skafferi',2)[0].description,'FULLBOKAT');
    assert.equal(rows(sample,'Sankt Jörgen').length,1);
});
test('notes and headings are not food, weekly soup before Monday is food',()=>{
    const raw='Soppa: VECKANS SOPPA\nBroccolisoppa, örter, 135 kr\nKött: DAGENS KÖTT\nMåndag\nStek\nTisdag\nLasagne med grönsaker';
    assert.deepEqual(rows(raw,'Stora Holm Säteri').map(d=>d.title),['Lasagne','Broccolisoppa']);
    assert.equal(rows(raw,'Stora Holm Säteri')[1].price,'135 kr');
});
test('fish classification and multiline descriptions survive incorrect automatic prefixes',()=>{
    const d=rows('Tisdag\nKött: Ugnsbakad havsabborre med ris','Nya Lunchexperten')[0];
    assert.deepEqual(d.tags,['Fisk']);
    const meals=rows('Tisdag\nFisk: Fiskgratäng serveras med potatis\noch en krispig\n\nsallad','Lunchlabbet');
    assert.equal(meals.length,1); assert.match(meals[0].description,/krispig sallad/);
});
