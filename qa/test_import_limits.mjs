import assert from 'node:assert/strict';
import {checkRaster,checkBackupDepth} from '../web/import_limits.mjs';

const png=new Uint8Array(33);
png.set([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82]);
const view=new DataView(png.buffer);
view.setUint32(16,10000);view.setUint32(20,5000);
checkRaster(png.buffer,'image/png');
view.setUint32(20,5001);
assert.throws(()=>checkRaster(png.buffer,'image/png'),/megapixel/);
assert.throws(()=>checkRaster(png.buffer,'image/jpeg'),/header/);
const jpeg=Uint8Array.from([255,216,255,224,0,4,0,0,255,194,0,8,8,0,20,0,16,1]);
checkRaster(jpeg.buffer,'image/jpeg');
jpeg[13]=80;
assert.throws(()=>checkRaster(jpeg.buffer,'image/jpeg'),/16,000/);
const webp=new Uint8Array(30);
webp.set([82,73,70,70,22,0,0,0,87,69,66,80,86,80,56,88,10]);
checkRaster(webp.buffer,'image/webp');
webp[26]=1;
assert.throws(()=>checkRaster(webp.buffer,'image/webp'),/16,000/);
for(const type of ['image/png','image/jpeg','image/webp'])
 assert.throws(()=>checkRaster(new ArrayBuffer(3),type),/header/);
checkBackupDepth(JSON.stringify({name:'"\\'+ '[{'.repeat(100)}));
checkBackupDepth('['.repeat(64)+']'.repeat(64));
assert.throws(()=>checkBackupDepth('['.repeat(65)+']'.repeat(65)),/nesting/);
console.log('PASS: raster headers, decode limits and JSON container depth');
