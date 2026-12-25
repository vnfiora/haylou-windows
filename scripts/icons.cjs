// Run from repo root with @resvg/resvg-js 2.6.2 installed.
const {Resvg} = require('@resvg/resvg-js');
const fs = require('node:fs');
const svg = fs.readFileSync('app/assets/haylou.svg','utf8');
const sizes = [16,20,24,28,32,40,48,56,64,72,80,96,128,192,256];
const header = Buffer.alloc(6 + 16*sizes.length);
header.writeUInt16LE(1,2);
header.writeUInt16LE(sizes.length,4);
let offset = header.length;
const icons = sizes.map((width,i) => {
  const png = new Resvg(svg,{fitTo:{mode:'width',value:width}}).render().asPng();
  const at = 6 + i*16;
  header[at] = header[at+1] = width % 256;
  header.writeUInt16LE(1,at+4);
  header.writeUInt16LE(32,at+6);
  header.writeUInt32LE(png.length,at+8);
  header.writeUInt32LE(offset,at+12);
  offset += png.length;
  return png;
});
fs.writeFileSync('app/assets/haylou.png',icons.at(-1));
fs.writeFileSync('app/assets/s40.ico',Buffer.concat([header,...icons]));
