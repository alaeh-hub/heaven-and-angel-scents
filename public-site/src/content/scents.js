// The scent list: one entry per render in static/img/scents/ (bottle and box layers).
// Kept in SKU order (A1.., then H1..): every list shows them as written here.
// `name` is the perfume on the label's "Inspired by"; `angel` is the Heaven & Angel name.

export const SCENT_ASPECT = 0.6761; // layer width / height
export const SCENT_BOTTLE_CENTRE = 0.7732; // bottle centre line, 0-1 across the layer

// The label on the hero's 3D bottle: bottom and top as fractions of the
// body's height, and the arc it wraps, in radians (see PerfumeScene.jsx).
export const SCENE_LABEL = { l0: 0.0609, l1: 0.9702, arc: 2.8623 };

export const SCENTS = [
  { code: 'A1', name: 'Lacoste Red', angel: 'Zadkiel', variant: 'Male', bottle: '/static/img/scents/male/a1-zadkiel-bottle.webp', box: '/static/img/scents/male/a1-zadkiel-box.webp' },
  { code: 'A2', name: "Bvlgari Extreme", angel: 'Bvlgari Xtreme', variant: 'Male', bottle: '/static/img/scents/male/a2-bvlgari-xtreme-bottle.webp', box: '/static/img/scents/male/a2-bvlgari-xtreme-box.webp' },
  { code: 'A3', name: 'Ralph Lauren Polo Sport', angel: 'Raphael', variant: 'Male', bottle: '/static/img/scents/male/a3-raphael-bottle.webp', box: '/static/img/scents/male/a3-raphael-box.webp' },
  { code: 'A4', name: "Abercrombie & Fitch", angel: 'Nathaniel', variant: 'Male', bottle: '/static/img/scents/male/a4-nathaniel-bottle.webp', box: '/static/img/scents/male/a4-nathaniel-box.webp' },
  { code: 'A5', name: "Giorgio Armani Aqua De Gio", angel: 'Gabriel', variant: 'Male', bottle: '/static/img/scents/male/a5-gabriel-bottle.webp', box: '/static/img/scents/male/a5-gabriel-box.webp' },
  { code: 'A6', name: 'Paco Rabbane Invictus', angel: 'Tabbris', variant: 'Male', bottle: '/static/img/scents/male/a6-tabbris-bottle.webp', box: '/static/img/scents/male/a6-tabbris-box.webp' },
  { code: 'A7', name: "Hugo Boss", angel: 'Ramiel', variant: 'Male', bottle: '/static/img/scents/male/a7-ramiel-bottle.webp', box: '/static/img/scents/male/a7-ramiel-box.webp' },
  { code: 'A8', name: 'Clinique Happy', angel: 'Hadraniel', variant: 'Male', bottle: '/static/img/scents/male/a8-hadraniel-bottle.webp', box: '/static/img/scents/male/a8-hadraniel-box.webp' },
  { code: 'A9', name: 'Drakkar Noir', angel: 'Zuriel', variant: 'Male', bottle: '/static/img/scents/male/a9-zuriel-bottle.webp', box: '/static/img/scents/male/a9-zuriel-box.webp' },
  { code: 'A10', name: 'Lacoste Black', angel: 'Afriel', variant: 'Male', bottle: '/static/img/scents/male/a10-afriel-bottle.webp', box: '/static/img/scents/male/a10-afriel-box.webp' },
  { code: 'A11', name: 'Christian Dior Fahrenheit', angel: 'Kerubiel', variant: 'Male', bottle: '/static/img/scents/male/a11-kerubiel-bottle.webp', box: '/static/img/scents/male/a11-kerubiel-box.webp' },
  { code: 'A12', name: 'Ferrari Black', angel: 'Michael', variant: 'Male', bottle: '/static/img/scents/male/a12-michael-bottle.webp', box: '/static/img/scents/male/a12-michael-box.webp' },
  { code: 'A13', name: 'Versace Eros', angel: 'Chamuel', variant: 'Male', bottle: '/static/img/scents/male/a13-chamuel-bottle.webp', box: '/static/img/scents/male/a13-chamuel-box.webp' },
  { code: 'A14', name: 'Lacoste Essential', angel: 'Barachiel', variant: 'Male', bottle: '/static/img/scents/male/a14-barachiel-bottle.webp', box: '/static/img/scents/male/a14-barachiel-box.webp' },
  { code: 'H1', name: 'Salvatore Ferragamo Incanto Shine', angel: 'Uriel', variant: 'Female', bottle: '/static/img/scents/female/h1-uriel-bottle.webp', box: '/static/img/scents/female/h1-uriel-box.webp' },
  { code: 'H2', name: 'Katy Perry Meow', angel: 'Micah', variant: 'Female', bottle: '/static/img/scents/female/h2-micah-bottle.webp', box: '/static/img/scents/female/h2-micah-box.webp' },
  { code: 'H3', name: "Victoria's Secret Bombshell", angel: 'Raquel', variant: 'Female', bottle: '/static/img/scents/female/h3-raquel-bottle.webp', box: '/static/img/scents/female/h3-raquel-box.webp' },
  { code: 'H4', name: "D'Arpage by Lanvin Eclat", angel: 'Dina', variant: 'Female', bottle: '/static/img/scents/female/h4-dina-bottle.webp', box: '/static/img/scents/female/h4-dina-box.webp' },
  { code: 'H5', name: 'Escada Moonsparkle', angel: 'Lailah', variant: 'Female', bottle: '/static/img/scents/female/h5-lailah-bottle.webp', box: '/static/img/scents/female/h5-lailah-box.webp' },
  { code: 'H6', name: "D&G Light Blue", angel: 'Cassiel', variant: 'Female', bottle: '/static/img/scents/female/h6-cassiel-bottle.webp', box: '/static/img/scents/female/h6-cassiel-box.webp' },
  { code: 'H7', name: 'Paris Hilton Heiress', angel: 'Azrael', variant: 'Female', bottle: '/static/img/scents/female/h7-azrael-bottle.webp', box: '/static/img/scents/female/h7-azrael-box.webp' },
  { code: 'H8', name: 'B&B Works Gingham', angel: 'Sachael', variant: 'Female', bottle: '/static/img/scents/female/h8-sachael-bottle.webp', box: '/static/img/scents/female/h8-sachael-box.webp' },
  { code: 'H9', name: 'Chanel N5', angel: 'Jophiel', variant: 'Female', bottle: '/static/img/scents/female/h9-jophiel-bottle.webp', box: '/static/img/scents/female/h9-jophiel-box.webp' },
  { code: 'H10', name: 'Ariana Grande Cloud', angel: 'Raziel', variant: 'Female', bottle: '/static/img/scents/female/h10-raziel-bottle.webp', box: '/static/img/scents/female/h10-raziel-box.webp' },
  { code: 'H11', name: 'Lacoste Touch of Pink', angel: 'Sariel', variant: 'Female', bottle: '/static/img/scents/female/h11-sariel-bottle.webp', box: '/static/img/scents/female/h11-sariel-box.webp' },
  { code: 'H12', name: 'Valaya', angel: 'Manakel', variant: 'Female', bottle: '/static/img/scents/female/h12-manakel-bottle.webp', box: '/static/img/scents/female/h12-manakel-box.webp' },
  { code: 'H13', name: "Victoria's Secret Vanilla Lace", angel: 'Haniel', variant: 'Female', bottle: '/static/img/scents/female/h13-haniel-bottle.webp', box: '/static/img/scents/female/h13-haniel-box.webp' },
  { code: 'H14', name: 'Jo Malone English Pear', angel: 'Jeremiel', variant: 'Female', bottle: '/static/img/scents/female/h14-jeremiel-bottle.webp', box: '/static/img/scents/female/h14-jeremiel-box.webp' },
  { code: 'H15', name: "Jo Malone Nectarine", angel: 'Metatron', variant: 'Female', bottle: '/static/img/scents/female/h15-metatron-bottle.webp', box: '/static/img/scents/female/h15-metatron-box.webp' },
  { code: 'H16', name: "B&B Works Cucumber Melon", angel: 'Gavreel', variant: 'Female', bottle: '/static/img/scents/female/h16-gavreel-bottle.webp', box: '/static/img/scents/female/h16-gavreel-box.webp' },
  { code: 'H17', name: "Victoria's Secret Pure Seduction", angel: 'Ariel', variant: 'Female', bottle: '/static/img/scents/female/h17-ariel-bottle.webp', box: '/static/img/scents/female/h17-ariel-box.webp' },
];
