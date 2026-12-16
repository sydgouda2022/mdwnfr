// Check encoded dimensions before asking the browser to allocate a pixel buffer.
function jpegSize(view){
 let offset=2;
 while(offset+4<=view.byteLength&&view.getUint8(offset)===255){
  while(offset<view.byteLength&&view.getUint8(offset)===255)offset++;
  if(offset+3>view.byteLength)break;
  const marker=view.getUint8(offset++),size=view.getUint16(offset);
  if(size<2||offset+size>view.byteLength||marker===0xda||marker===0xd9)break;
  if(marker>=0xc0&&marker<=0xcf&&![0xc4,0xc8,0xcc].includes(marker)){
   if(size<8)break;
   return [view.getUint16(offset+5),view.getUint16(offset+3)];
  }
  offset+=size;
 }
 return null;
}

export function checkRaster(buffer,type){
 const view=new DataView(buffer);
 const u32=offset=>view.getUint32(offset);
 const le24=offset=>view.getUint16(offset,true)+view.getUint8(offset+2)*65536;
 let size;
 if(type==='image/png'&&buffer.byteLength>=33&&u32(0)===0x89504e47&&u32(4)===0x0d0a1a0a&&
    u32(8)===13&&u32(12)===0x49484452){
  size=[u32(16),u32(20)];
 }else if(type==='image/jpeg'&&buffer.byteLength>=4&&view.getUint16(0)===0xffd8){
  size=jpegSize(view);
 }else if(type==='image/webp'&&buffer.byteLength>=25&&u32(0)===0x52494646&&u32(8)===0x57454250){
  switch(u32(12)){
   case 0x56503858: // VP8X
    if(buffer.byteLength>=30)size=[le24(24)+1,le24(27)+1];
    break;
   case 0x5650384c: // VP8L
    if(view.getUint8(20)===0x2f){
     const bits=view.getUint32(21,true);
     size=[(bits&16383)+1,((bits>>>14)&16383)+1];
    }
    break;
   case 0x56503820: // VP8
    if(buffer.byteLength>=30&&le24(23)===0x2a019d)
     size=[view.getUint16(26,true)&16383,view.getUint16(28,true)&16383];
  }
 }
 if(!size)throw Error('Invalid image header. Choose a PNG, JPEG or WebP file matching its type.');
 const [width,height]=size;
 if(!width||!height||width>16000||height>16000||width*height>50000000)
  throw Error('Image exceeds the 16,000 pixel side or 50 megapixel limit, or has an empty side.');
}

// Reject excessive container depth before structured clone or worker JSON encoding.
// 64 containers leave room for the 12 supported levels and their nested content.
export function checkBackupDepth(text){
 let depth=0,quoted=false;
 for(let i=0;i<text.length;i++){
  const ch=text[i];
  if(quoted&&ch==='\\'){i++;continue;}
  if(ch==='"')quoted=!quoted;
  if(quoted)continue;
  if(ch==='['||ch==='{'){
   if(++depth>64)throw Error('Backup nesting exceeds 64 JSON containers.');
  }else if(ch===']'||ch==='}')depth--;
 }
}
