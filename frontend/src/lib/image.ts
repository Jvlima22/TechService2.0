// Reduz fotos no navegador antes do envio. Fotos de celular passam fácil de
// 4 MB, e a Vercel recusa requisições acima de 4,5 MB antes de chegar à API.
// Menor também economiza espaço no banco, onde as imagens ficam guardadas.
export const MAX_UPLOAD = 4 * 1024 * 1024;
const TYPES = ['image/jpeg', 'image/png', 'image/webp'];

export async function shrinkImage(file: File, maxSide: number): Promise<File> {
  if (!TYPES.includes(file.type)) return file;
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' } as any);
  } catch {
    return file;
  }
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  if (scale === 1 && file.size <= 700 * 1024) { bitmap.close?.(); return file; }
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext('2d');
  if (!ctx) { bitmap.close?.(); return file; }
  // PNG mantém transparência (logos); o resto vira JPEG, bem menor para fotos.
  const type = file.type === 'image/png' ? 'image/png' : 'image/jpeg';
  if (type === 'image/jpeg') { ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height); }
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close?.();
  const blob: Blob | null = await new Promise(res => canvas.toBlob(res, type, 0.85));
  if (!blob || blob.size >= file.size) return file;
  const name = file.name.replace(/\.[^.]+$/, '') + (type === 'image/png' ? '.png' : '.jpg');
  return new File([blob], name, { type });
}

// Logo enviado com fundo branco (ou quase branco) aparece como um quadrado claro na
// barra escura. Aqui o fundo é apagado só para exibir: parte das bordas da imagem e
// some com o branco ligado a elas, sem mexer no branco cercado pelo desenho. Depois
// corta as sobras transparentes para o logo ocupar o espaço todo. O arquivo salvo não muda.
const isBackground = (d: Uint8ClampedArray, i: number) => {
  if (d[i + 3] < 16) return true;
  const lo = Math.min(d[i], d[i + 1], d[i + 2]);
  const hi = Math.max(d[i], d[i + 1], d[i + 2]);
  return lo >= 225 && hi - lo <= 25;
};

export async function removeLightBackground(src: string, maxSide = 256): Promise<string> {
  const img = new Image();
  img.src = src;
  try { await img.decode(); } catch { return src; }
  const scale = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
  const w = Math.max(1, Math.round(img.naturalWidth * scale));
  const h = Math.max(1, Math.round(img.naturalHeight * scale));
  const canvas = document.createElement('canvas');
  canvas.width = w; canvas.height = h;
  const ctx = canvas.getContext('2d', { willReadFrequently: true } as any) as CanvasRenderingContext2D | null;
  if (!ctx) return src;
  ctx.drawImage(img, 0, 0, w, h);
  const data = ctx.getImageData(0, 0, w, h);
  const d = data.data;
  const removed = new Uint8Array(w * h);
  const stack: number[] = [];
  const push = (x: number, y: number) => {
    const p = y * w + x;
    if (!removed[p] && isBackground(d, p * 4)) { removed[p] = 1; stack.push(p); }
  };
  for (let x = 0; x < w; x++) { push(x, 0); push(x, h - 1); }
  for (let y = 0; y < h; y++) { push(0, y); push(w - 1, y); }
  let count = 0;
  while (stack.length) {
    const p = stack.pop() as number;
    count++;
    const x = p % w, y = (p - x) / w;
    if (x > 0) push(x - 1, y);
    if (x < w - 1) push(x + 1, y);
    if (y > 0) push(x, y - 1);
    if (y < h - 1) push(x, y + 1);
  }
  if (count === w * h) return src;
  for (let p = 0; p < w * h; p++) {
    if (removed[p]) { d[p * 4 + 3] = 0; continue; }
    // Borda do desenho em tom claro: transparência parcial para não ficar um contorno branco.
    const x = p % w, y = (p - x) / w;
    const nearRemoved = (x > 0 && removed[p - 1]) || (x < w - 1 && removed[p + 1]) || (y > 0 && removed[p - w]) || (y < h - 1 && removed[p + w]);
    if (!nearRemoved) continue;
    const lo = Math.min(d[p * 4], d[p * 4 + 1], d[p * 4 + 2]);
    if (lo > 160) d[p * 4 + 3] = Math.round(d[p * 4 + 3] * (255 - lo) / 95);
  }
  let minX = w, minY = h, maxX = -1, maxY = -1;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    if (d[(y * w + x) * 4 + 3] >= 16) {
      if (x < minX) minX = x; if (x > maxX) maxX = x;
      if (y < minY) minY = y; if (y > maxY) maxY = y;
    }
  }
  if (maxX < 0) return src;
  ctx.putImageData(data, 0, 0);
  const out = document.createElement('canvas');
  out.width = maxX - minX + 1; out.height = maxY - minY + 1;
  out.getContext('2d')?.drawImage(canvas, minX, minY, out.width, out.height, 0, 0, out.width, out.height);
  const blob: Blob | null = await new Promise(res => out.toBlob(res, 'image/png'));
  return blob ? URL.createObjectURL(blob) : src;
}
