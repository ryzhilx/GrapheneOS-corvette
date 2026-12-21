package dev.corvette.camtest;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import java.io.ByteArrayOutputStream;
import java.util.List;

final class Enhance {
    private static final class Feat {
        final int w, h;
        final float[] grad;
        final double mean;

        Feat(int w, int h, float[] grad, double mean) {
            this.w = w;
            this.h = h;
            this.grad = grad;
            this.mean = mean;
        }
    }

    private static Feat load(byte[] jpeg, int sample) throws Exception {
        BitmapFactory.Options opt = new BitmapFactory.Options();
        opt.inSampleSize = sample;
        opt.inPreferredConfig = Bitmap.Config.ARGB_8888;
        Bitmap bm = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, opt);
        if (bm == null) throw new IllegalStateException("JPEG decode failed");
        int w = bm.getWidth(), h = bm.getHeight();
        int[] px = new int[w * h];
        bm.getPixels(px, 0, w, 0, 0, w, h);
        bm.recycle();
        float[] lum = new float[w * h];
        for (int i = 0; i < px.length; i++) {
            int p = px[i];
            lum[i] = ((p >> 16 & 255) * 0.299f + (p >> 8 & 255) * 0.587f + (p & 255) * 0.114f);
        }
        px = null;
        float[] g = new float[w * h];
        double sum = 0;
        int count = 0;
        for (int y = 1; y < h - 1; y++) {
            int row = y * w;
            for (int x = 1; x < w - 1; x++) {
                int i = row + x;
                float dx = lum[i + 1] - lum[i - 1];
                float dy = lum[i + w] - lum[i - w];
                float v = (float) Math.sqrt(dx * dx + dy * dy);
                g[i] = v;
                sum += v;
                count++;
            }
        }
        return new Feat(w, h, g, count == 0 ? 0.0 : sum / count);
    }

    private static double score(Feat ref, Feat mov, int dx, int dy, double ratio, int step) {
        int w = ref.w, h = ref.h;
        int mx = Math.max(2, Math.abs(dx) + 1), my = Math.max(2, Math.abs(dy) + 1);
        int x0 = mx, x1 = w - mx, y0 = my, y1 = h - my;
        if (x1 <= x0 || y1 <= y0) return Double.MAX_VALUE;
        double sum = 0;
        int n = 0;
        float[] a = ref.grad, b = mov.grad;
        for (int y = y0; y < y1; y += step) {
            int ia = y * w;
            int ib = (y + dy) * w + dx;
            for (int x = x0; x < x1; x += step) {
                double d = a[ia + x] - b[ib + x] * ratio;
                sum += d < 0 ? -d : d;
                n++;
            }
        }
        return n == 0 ? Double.MAX_VALUE : sum / n;
    }

    private static int[] shift(Feat coarseRef, Feat coarseMov, Feat fineRef, Feat fineMov,
            int coarseSample, int fineSample) {
        double ratioC = coarseMov.mean > 1e-6 ? coarseRef.mean / coarseMov.mean : 1.0;
        int bx = 0, by = 0;
        double best = score(coarseRef, coarseMov, 0, 0, ratioC, 1);
        for (int dy = -6; dy <= 6; dy++) {
            for (int dx = -6; dx <= 6; dx++) {
                if (dx == 0 && dy == 0) continue;
                double s = score(coarseRef, coarseMov, dx, dy, ratioC, 1);
                if (s < best) {
                    best = s;
                    bx = dx;
                    by = dy;
                }
            }
        }
        int ratio = Math.max(1, coarseSample / fineSample);
        int cx = bx * ratio, cy = by * ratio;
        double ratioF = fineMov.mean > 1e-6 ? fineRef.mean / fineMov.mean : 1.0;
        int fx = cx, fy = cy;
        double bestF = score(fineRef, fineMov, cx, cy, ratioF, 2);
        for (int dy = -2; dy <= 2; dy++) {
            for (int dx = -2; dx <= 2; dx++) {
                if (dx == 0 && dy == 0) continue;
                double s = score(fineRef, fineMov, cx + dx, cy + dy, ratioF, 2);
                if (s < bestF) {
                    bestF = s;
                    fx = cx + dx;
                    fy = cy + dy;
                }
            }
        }
        return new int[] { fx * fineSample, fy * fineSample };
    }

    private static int clamp(int v, int lo, int hi) {
        return v < lo ? lo : (v > hi ? hi : v);
    }

    static byte[] process(List<byte[]> frames, boolean night, int orientation) throws Exception {
        if (frames == null || frames.size() < 2) throw new IllegalArgumentException("Too few frames");
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(frames.get(0), 0, frames.get(0).length, bounds);
        int W = bounds.outWidth, H = bounds.outHeight;
        if (W <= 0 || H <= 0) throw new IllegalStateException("Bad JPEG size");
        int count = frames.size();

        int coarseSample = 1;
        while (Math.max(W, H) / (coarseSample * 2) >= 256) coarseSample *= 2;
        int fineSample = Math.max(1, coarseSample / 4);

        Feat[] coarse = new Feat[count];
        Feat[] fine = new Feat[count];
        for (int i = 0; i < count; i++) {
            coarse[i] = load(frames.get(i), coarseSample);
            fine[i] = load(frames.get(i), fineSample);
        }
        int ref = count / 2;
        int[][] shifts = new int[count][];
        shifts[ref] = new int[] { 0, 0 };
        for (int i = 0; i < count; i++) {
            if (i != ref) shifts[i] = shift(coarse[ref], coarse[i], fine[ref], fine[i],
                    coarseSample, fineSample);
        }
        coarse = null;
        fine = null;

        float[] weight = new float[256];
            for (int i = 0; i < 256; i++) {
                float l = i / 255f;
                float d = (l - 0.5f) / 0.24f;
                weight[i] = 0.015f + 0.985f * (float) Math.exp(-0.5f * d * d);
            }
            Bitmap out = Bitmap.createBitmap(W, H, Bitmap.Config.ARGB_8888);
            int[] outRow = new int[W];
            int[] srcRow = new int[W];
            for (int i = 0; i < count; i++) {
                BitmapFactory.Options opt = new BitmapFactory.Options();
                opt.inPreferredConfig = Bitmap.Config.ARGB_8888;
                Bitmap src = BitmapFactory.decodeByteArray(frames.get(i), 0, frames.get(i).length, opt);
                if (src == null || src.getWidth() != W || src.getHeight() != H) {
                    if (src != null) src.recycle();
                    out.recycle();
                    throw new IllegalStateException("Frame geometry mismatch");
                }
                int dx = shifts[i][0], dy = shifts[i][1];
                boolean last = i == count - 1;
                for (int y = 0; y < H; y++) {
                    out.getPixels(outRow, 0, W, 0, y, W, 1);
                    int sy = clamp(y + dy, 0, H - 1);
                    src.getPixels(srcRow, 0, W, 0, sy, W, 1);
                    for (int x = 0; x < W; x++) {
                        int p = srcRow[clamp(x + dx, 0, W - 1)];
                        int r = (p >> 16) & 255, g = (p >> 8) & 255, b = p & 255;
                        int dw;
                        if (night) {
                            dw = Math.max(1, Math.round(255f / count));
                        } else {
                            int l = (77 * r + 150 * g + 29 * b) >> 8;
                            dw = Math.max(1, Math.round(weight[clamp(l, 0, 255)] * 255f / count));
                        }
                        int old = outRow[x];
                        int ow = old >>> 24;
                        int nw = ow + dw;
                        if (nw > 255) nw = 255;
                        int nr, ng, nb;
                        if (ow == 0) {
                            nr = r; ng = g; nb = b;
                        } else {
                            nr = (((old >> 16) & 255) * ow + r * dw) / nw;
                            ng = (((old >> 8) & 255) * ow + g * dw) / nw;
                            nb = ((old & 255) * ow + b * dw) / nw;
                        }
                        outRow[x] = (last ? 0xff000000 : (nw << 24)) | (nr << 16) | (ng << 8) | nb;
                    }
                    out.setPixels(outRow, 0, W, 0, y, W, 1);
                }
                src.recycle();
            }
            if (orientation != 0) {
                Matrix m = new Matrix();
                m.postRotate(orientation);
                Bitmap rotated = Bitmap.createBitmap(out, 0, 0, W, H, m, true);
                out.recycle();
                out = rotated;
            }
            ByteArrayOutputStream result = new ByteArrayOutputStream(6 * 1024 * 1024);
            if (!out.compress(Bitmap.CompressFormat.JPEG, 96, result)) {
                out.recycle();
                throw new IllegalStateException("JPEG encode failed");
            }
            out.recycle();
            return result.toByteArray();
    }
}
