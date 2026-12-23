const dishTagNames = [
    ['Pasta','Pasta'], ['Pizza','Pizza'], ['Sallad','Salad'], ['Burgare','Burger'],
    ['Soppa','Soup'], ['Kött','Meat'], ['Fisk','Fish'], ['Kyckling','Chicken'],
    ['Vegetarisk','Vegetarian'], ['Vegansk','Vegan'], ['Skaldjur','Seafood'], ['Streetfood','Streetfood'], ['Dessert','Dessert'],
    ['Grill','Grill'], ['Gryta','Stew'], ['Risotto','Risotto'], ['Bowl','Bowl'], ['Buffé','Buffet'], ['Julbord','Christmas buffet'], ['Falafel','Falafel'], ['Nudlar','Noodles'], ['Smörgås','Sandwich'], ['Husman','Home-style']
];
function canonicalDishTag(value) {
    const key = String(value || '').normalize('NFC').trim().toLowerCase().replace(/^(?:veg|vego|veggie|vegetariskt|veckans vegetariska|veckans gröna)$/, 'vegetarisk').replace(/^street$/, 'streetfood');
    return dishTagNames.find(pair => pair.some(s => s.toLowerCase() === key))?.[0];
}
