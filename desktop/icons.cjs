// Compile the project's existing vector mark for Finder and Explorer.
const {readFileSync, writeFileSync, mkdirSync} = require('node:fs');
const {join, resolve} = require('node:path');
const sharp = require('sharp');
const root = resolve(__dirname, '..');
const out = join(root, 'build', 'native');
const set = join(out, 'Shiying.iconset');
mkdirSync(set, {recursive: true});
const mark = readFileSync(join(root, 'web', 'assets', 'mark.svg'), 'utf8')
  .replace(/^.*?<svg[^>]*>/s, '').replace('</svg>', '');
const svg = Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="surface" x2="0" y2="1">
      <stop stop-color="#ffffff"/><stop offset="1" stop-color="#f6f6f7"/>
    </linearGradient>
  </defs>
  <rect x="100" y="114" width="824" height="824" rx="184" fill="#24262a" opacity=".13"/>
  <rect x="100" y="100" width="824" height="824" rx="184" fill="url(#surface)" stroke="#dfdfdf" stroke-width="3"/>
  <g transform="translate(132 134) scale(19)">${mark}</g>
</svg>`);
async function writeIcons() {
  const data = new Map();
  for (const n of [16, 24, 32, 48, 64, 128, 256, 512, 1024]) {
    data.set(n, await sharp(svg).resize(n, n).png().toBuffer());
  }
  for (const size of [16, 32, 128, 256, 512]) {
    writeFileSync(join(set, `icon_${size}x${size}.png`), data.get(size));
    writeFileSync(join(set, `icon_${size}x${size}@2x.png`), data.get(size * 2));
  }
  const sizes = [16, 24, 32, 48, 64, 128, 256];
  const header = Buffer.alloc(6 + sizes.length * 16);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(sizes.length, 4);
  let start = header.length;
  sizes.forEach((n, i) => {
    const pos = 6 + 16 * i;
    header[pos] = header[pos+1] = n % 256;
    header.writeUInt16LE(1, pos+4);
    header.writeUInt16LE(32, pos+6);
    header.writeUInt32LE(data.get(n).length, pos+8);
    header.writeUInt32LE(start, pos+12);
    start += data.get(n).length;
  });
  writeFileSync(join(out, 'Shiying.ico'), Buffer.concat([header, ...sizes.map(n => data.get(n))]));
}
writeIcons().catch(err => {console.error(err); process.exitCode = 1;});
