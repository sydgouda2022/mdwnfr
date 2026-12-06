// Display-only presets. Python continues to own every document/style transaction.
export const EGYPTIAN_COLOURS = [
  {name:'Egyptian blue', shades:['#b5d2ee','#1f4ba8','#153f8e','#102e64']},
  {name:'Nile green', shades:['#b9cdb0','#6f9d70','#2e7d56','#154e3c']},
  {name:'Turquoise', shades:['#afe3e6','#2ab6c8','#148e9f','#116576']},
  {name:'Ochre and gold', shades:['#e3c790','#ddb441','#cc971d','#996017']},
  {name:'Red ochre', shades:['#d6957e','#c24c32','#ad282b','#77342d']},
  {name:'Limestone and ink', shades:['#eae4d3','#b9b0a0','#595752','#171817']},
];

export function normalizeColour(value) {
  const raw=String(value).trim().replace(/^#/,'');
  if(/^[0-9a-f]{3}$/i.test(raw))return '#'+[...raw].map(c=>c+c).join('').toLowerCase();
  return /^[0-9a-f]{6}$/i.test(raw)?'#'+raw.toLowerCase():null;
}

export function buildEgyptianPalette(container,onChoose) {
  const fragment=document.createDocumentFragment();
  for(let shade=0;shade<4;shade++)for(const family of EGYPTIAN_COLOURS) {
    const value=family.shades[shade];
    const button=document.createElement('button');
    button.type='button';button.className='egyptian-swatch';
    button.dataset.color=value;button.style.setProperty('--chip',value);
    const name=family.name+' — '+['light','medium','rich','deep'][shade];
    button.title=name;button.setAttribute('aria-label',name);
    button.setAttribute('aria-pressed','false');
    button.onclick=()=>onChoose(value);
    fragment.append(button);
  }
  container.replaceChildren(fragment);
}

// Conventional uniliteral readings for display and catalogue lookup.
// Gardiner's alphabet chart is reproduced in Unicode L2/06-355, page 9.
// These labels do not participate in prediction or alter logical sign data.
export const UNILITERAL_READINGS = Object.freeze({
  G1:'ꜣ',M17:'i',M17A:'y',Z4:'y',D36:'ꜥ',G43:'w',Z7:'w',
  D58:'b',Q3:'p',I9:'f',G17:'m',N35:'n',D21:'r',O4:'h',V28:'ḥ',
  Aa1:'ḫ',F32:'ẖ',S29:'s',O34:'z',N37:'š',N29:'q',V31:'k',W11:'g',
  X1:'t',V13:'ṯ',D46:'d',I10:'ḏ'
});

export function keyboardSignLabel(sign) {
  const reading=UNILITERAL_READINGS[sign.code];
  const identity=sign.unicode_name?.replace('EGYPTIAN HIEROGLYPH ','').replace(/([A-Z]+)0+(\d+)/g,'$1$2')||sign.code;
  return [identity,reading,sign.name,identity!==sign.code?sign.code:null].filter(Boolean).join(' · ');
}

export function findKeyboardSigns(groups,group,query='') {
  const term=query.trim().toLocaleLowerCase();
  if(!term)return groups[group];
  const seen=new Set();
  const signs=Object.values(groups).flat().filter(sign=>!seen.has(sign.glyph)&&seen.add(sign.glyph));
  return signs.filter(sign=>keyboardSignLabel(sign).toLocaleLowerCase().includes(term));
}
