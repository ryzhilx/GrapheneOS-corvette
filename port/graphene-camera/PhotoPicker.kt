/*
 * Based on GrapheneOS Camera (https://github.com/GrapheneOS/Camera), tag 95.
 * Copyright © 2021-2025 GrapheneOS. Licensed under the MIT License.
 * Modified for PJX110.
 */
package app.grapheneos.camera.ui.activities

import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams
import android.widget.LinearLayout
import android.widget.PopupWindow
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.graphics.PathParser
import app.grapheneos.camera.CameraMode
import kotlin.math.roundToInt

private const val CHECK = "M4 12l5 5L20 6"

private fun icon(mode: CameraMode) = when (mode) {
    CameraMode.HDR -> "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5M12 6a6 6 0 1 0 0 12a6 6 0 1 0 0-12M12 6v12"
    CameraMode.NIGHT -> "M20.5 14.5A9 9 0 0 1 9.5 3.5A9 9 0 1 0 20.5 14.5ZM17 3v6m-3-3h6"
    CameraMode.MACRO -> "M12 10C3 1 21 1 12 10ZM14 12C23 3 23 21 14 12ZM12 14C21 23 3 23 12 14ZM10 12C1 21 1 3 10 12ZM12 10a2 2 0 1 0 0 4a2 2 0 1 0 0-4"
    else -> "M4 7h3l2-3h6l2 3h3q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2ZM12 9a4 4 0 1 0 0 8a4 4 0 1 0 0-8"
}

private class Symbol(data: String, tint: Int, size: Int) : Drawable() {
    private val path = requireNotNull(PathParser.createPathFromPathData(data))
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = tint
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        strokeWidth = 1.8f
    }

    init { setBounds(0, 0, size, size) }

    override fun draw(canvas: Canvas) {
        canvas.save()
        canvas.translate(bounds.left.toFloat(), bounds.top.toFloat())
        canvas.scale(bounds.width() / 24f, bounds.height() / 24f)
        canvas.drawPath(path, pen)
        canvas.restore()
    }

    override fun setAlpha(alpha: Int) { pen.alpha = alpha }
    override fun setColorFilter(filter: ColorFilter?) { pen.colorFilter = filter }
    @Deprecated("Deprecated in Android")
    override fun getOpacity() = PixelFormat.TRANSLUCENT
}

internal fun showPhotoPicker(
    anchor: View, modes: List<CameraMode>, current: CameraMode,
    label: (CameraMode) -> Int, select: (CameraMode) -> Unit
) {
    val context = anchor.context
    fun dp(value: Int) = (value * context.resources.displayMetrics.density).roundToInt()
    fun rounded(color: Int, radius: Int) = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(radius).toFloat()
    }

    val list = LinearLayout(context).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(7), dp(7), dp(7), dp(7))
    }
    val scroll = ScrollView(context).apply { addView(list) }
    val width = minOf(dp(224), anchor.rootView.width - dp(32))
    val popup = PopupWindow(scroll, width, LayoutParams.WRAP_CONTENT, true).apply {
        setBackgroundDrawable(rounded(0xFA191B20.toInt(), 24).apply {
            setStroke(dp(1), 0x22FFFFFF)
        })
        elevation = dp(10).toFloat()
        isOutsideTouchable = true
        animationStyle = android.R.style.Animation_Dialog
    }
    for (mode in modes) {
        val active = mode == current
        val ink = if (active) 0xFF172127.toInt() else 0xFFF0F2F5.toInt()
        val fill = if (active) 0xFFBDE7FF.toInt() else 0x00000000
        val row = TextView(context).apply {
            setText(label(mode))
            textSize = 16f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setTextColor(ink)
            gravity = Gravity.CENTER_VERTICAL or Gravity.START
            minHeight = dp(52)
            setPaddingRelative(dp(15), dp(8), dp(15), dp(8))
            compoundDrawablePadding = dp(14)
            setCompoundDrawablesRelative(
                Symbol(icon(mode), ink, dp(22)), null,
                if (active) Symbol(CHECK, ink, dp(19)) else null, null
            )
            background = RippleDrawable(
                ColorStateList.valueOf(0x35BDE7FF), rounded(fill, 17), rounded(-1, 17)
            )
            isSelected = active
            isFocusable = true
            setOnClickListener {
                popup.dismiss()
                select(mode)
            }
        }
        list.addView(row, LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT)
    }
    val detach = object : View.OnAttachStateChangeListener {
        override fun onViewAttachedToWindow(v: View) {}
        override fun onViewDetachedFromWindow(v: View) = popup.dismiss()
    }
    anchor.addOnAttachStateChangeListener(detach)
    popup.setOnDismissListener { anchor.removeOnAttachStateChangeListener(detach) }
    popup.showAsDropDown(anchor, (anchor.width - width) / 2, dp(4), Gravity.LEFT)
}
