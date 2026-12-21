/*
 * Based on GrapheneOS Camera (https://github.com/GrapheneOS/Camera), tag 95.
 * Copyright © 2021-2025 GrapheneOS. Licensed under the MIT License.
 * Modified for PJX110.
 */
package app.grapheneos.camera.capturer

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.util.Log
import java.io.ByteArrayOutputStream
import java.util.Locale
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.roundToInt
import kotlin.math.sqrt

internal object Enhance {
    private const val TAG = "CorvetteCamera"

    private class Feat(
        val w: Int,
        val h: Int,
        val grad: FloatArray,
        val meanGrad: Double,
        val meanLum: Double,
    )

    private fun loadFeatures(jpeg: ByteArray, sample: Int): Feat {
        val opt = BitmapFactory.Options().apply {
            inSampleSize = sample
            inPreferredConfig = Bitmap.Config.ARGB_8888
        }
        val bm = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, opt)
            ?: throw IllegalStateException("JPEG decode failed")
        val w = bm.width
        val h = bm.height
        val px = IntArray(w * h)
        bm.getPixels(px, 0, w, 0, 0, w, h)
        bm.recycle()

        val lum = FloatArray(w * h)
        var lumSum = 0.0
        for (i in px.indices) {
            val p = px[i]
            val l = ((p shr 16) and 255) * 0.299f + ((p shr 8) and 255) * 0.587f + (p and 255) * 0.114f
            lum[i] = l
            lumSum += l
        }

        val g = FloatArray(w * h)
        var sum = 0.0
        var count = 0
        for (y in 1 until h - 1) {
            val row = y * w
            for (x in 1 until w - 1) {
                val i = row + x
                val dx = lum[i + 1] - lum[i - 1]
                val dy = lum[i + w] - lum[i - w]
                val v = sqrt(dx * dx + dy * dy)
                g[i] = v
                sum += v
                count++
            }
        }
        val meanLum = if (px.isEmpty()) 0.0 else lumSum / px.size
        val meanGrad = if (count == 0) 0.0 else sum / count
        return Feat(w, h, g, meanGrad, meanLum)
    }

    private fun score(ref: Feat, mov: Feat, dx: Int, dy: Int, ratio: Double, step: Int): Double {
        val w = ref.w
        val h = ref.h
        val mx = max(2, abs(dx) + 1)
        val my = max(2, abs(dy) + 1)
        val x0 = mx
        val x1 = w - mx
        val y0 = my
        val y1 = h - my
        if (x1 <= x0 || y1 <= y0) return Double.MAX_VALUE

        var sum = 0.0
        var n = 0
        val a = ref.grad
        val b = mov.grad
        var y = y0
        while (y < y1) {
            val ia = y * w
            val ib = (y + dy) * w + dx
            var x = x0
            while (x < x1) {
                val d = a[ia + x] - b[ib + x] * ratio
                sum += abs(d)
                n++
                x += step
            }
            y += step
        }
        return if (n == 0) Double.MAX_VALUE else sum / n
    }

    private fun findShift(
        coarseRef: Feat,
        coarseMov: Feat,
        fineRef: Feat,
        fineMov: Feat,
        coarseSample: Int,
        fineSample: Int,
    ): IntArray {
        val ratioC = if (coarseMov.meanGrad > 1e-6) coarseRef.meanGrad / coarseMov.meanGrad else 1.0
        var bx = 0
        var by = 0
        var best = score(coarseRef, coarseMov, 0, 0, ratioC, 1)
        for (dy in -6..6) {
            for (dx in -6..6) {
                if (dx == 0 && dy == 0) continue
                val s = score(coarseRef, coarseMov, dx, dy, ratioC, 1)
                if (s < best) {
                    best = s
                    bx = dx
                    by = dy
                }
            }
        }

        val ratio = max(1, coarseSample / fineSample)
        val cx = bx * ratio
        val cy = by * ratio
        val ratioF = if (fineMov.meanGrad > 1e-6) fineRef.meanGrad / fineMov.meanGrad else 1.0
        var fx = cx
        var fy = cy
        var bestF = score(fineRef, fineMov, cx, cy, ratioF, 2)
        for (dy in -2..2) {
            for (dx in -2..2) {
                if (dx == 0 && dy == 0) continue
                val s = score(fineRef, fineMov, cx + dx, cy + dy, ratioF, 2)
                if (s < bestF) {
                    bestF = s
                    fx = cx + dx
                    fy = cy + dy
                }
            }
        }
        return intArrayOf(fx * fineSample, fy * fineSample)
    }

    private fun clamp(v: Int, lo: Int, hi: Int): Int = if (v < lo) lo else if (v > hi) hi else v

    fun process(
        frames: List<ByteArray>,
        night: Boolean,
        rotationDegrees: Int,
        mirror: Boolean,
    ): ByteArray {
        require(frames.size >= 2) { "Too few frames" }
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(frames[0], 0, frames[0].size, bounds)
        val w = bounds.outWidth
        val h = bounds.outHeight
        check(w > 0 && h > 0) { "Bad JPEG size" }
        val count = frames.size

        var coarseSample = 1
        while (max(w, h) / (coarseSample * 2) >= 256) coarseSample *= 2
        val fineSample = max(1, coarseSample / 4)

        val coarse = Array(count) { loadFeatures(frames[it], coarseSample) }
        val fine = Array(count) { loadFeatures(frames[it], fineSample) }
        val ref = count / 2
        val shifts = Array(count) { intArrayOf(0, 0) }
        for (i in 0 until count) {
            if (i != ref) {
                shifts[i] = findShift(coarse[ref], coarse[i], fine[ref], fine[i], coarseSample, fineSample)
            }
        }
        val label = if (night) "Night" else "HDR"
        for (i in 0 until count) {
            Log.i(
                TAG,
                String.format(
                    Locale.US,
                    "%s frame[%d/%d] %dx%d meanY=%.1f shift=(%d,%d)",
                    label, i + 1, count, w, h, fine[i].meanLum, shifts[i][0], shifts[i][1]
                )
            )
        }

        val weight = FloatArray(256) { i ->
            val l = i / 255f
            val d = (l - 0.5f) / 0.24f
            0.015f + 0.985f * exp(-0.5f * d * d).toFloat()
        }

        var out = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        try {
            val outRow = IntArray(w)
            val srcRow = IntArray(w)
            for (i in 0 until count) {
                val opt = BitmapFactory.Options().apply { inPreferredConfig = Bitmap.Config.ARGB_8888 }
                val src = BitmapFactory.decodeByteArray(frames[i], 0, frames[i].size, opt)
                if (src == null || src.width != w || src.height != h) {
                    src?.recycle()
                    throw IllegalStateException("Frame geometry mismatch")
                }
                val dx = shifts[i][0]
                val dy = shifts[i][1]
                val last = i == count - 1
                for (y in 0 until h) {
                    out.getPixels(outRow, 0, w, 0, y, w, 1)
                    val sy = clamp(y + dy, 0, h - 1)
                    src.getPixels(srcRow, 0, w, 0, sy, w, 1)
                    for (x in 0 until w) {
                        val p = srcRow[clamp(x + dx, 0, w - 1)]
                        val r = (p shr 16) and 255
                        val g = (p shr 8) and 255
                        val b = p and 255
                        val dw = if (night) {
                            max(1, (255f / count).roundToInt())
                        } else {
                            val l = (77 * r + 150 * g + 29 * b) shr 8
                            max(1, (weight[clamp(l, 0, 255)] * 255f / count).roundToInt())
                        }
                        val old = outRow[x]
                        val ow = old ushr 24
                        val nw = minOf(255, ow + dw)
                        val nr: Int
                        val ng: Int
                        val nb: Int
                        if (ow == 0) {
                            nr = r
                            ng = g
                            nb = b
                        } else {
                            nr = (((old shr 16) and 255) * ow + r * dw) / nw
                            ng = (((old shr 8) and 255) * ow + g * dw) / nw
                            nb = ((old and 255) * ow + b * dw) / nw
                        }
                        val alpha = if (last) 0xff000000.toInt() else nw shl 24
                        outRow[x] = alpha or (nr shl 16) or (ng shl 8) or nb
                    }
                    out.setPixels(outRow, 0, w, 0, y, w, 1)
                }
                src.recycle()
            }

            if (rotationDegrees != 0 || mirror) {
                val matrix = Matrix()
                matrix.postRotate(rotationDegrees.toFloat())
                if (mirror) matrix.postScale(-1f, 1f)
                val rotated = Bitmap.createBitmap(out, 0, 0, w, h, matrix, true)
                if (rotated !== out) out.recycle()
                out = rotated
            }

            val result = ByteArrayOutputStream(6 * 1024 * 1024)
            check(out.compress(Bitmap.CompressFormat.JPEG, 96, result)) { "JPEG encode failed" }
            return result.toByteArray()
        } finally {
            out.recycle()
        }
    }
}
