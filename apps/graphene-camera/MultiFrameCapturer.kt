/*
 * Based on GrapheneOS Camera (https://github.com/GrapheneOS/Camera), tag 95.
 * Copyright © 2021-2025 GrapheneOS. Licensed under the MIT License.
 * Modified for PJX110.
 */
package app.grapheneos.camera.capturer

import android.annotation.SuppressLint
import android.graphics.ImageFormat
import android.graphics.Rect
import android.location.Location
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.internal.utils.ImageUtil
import androidx.core.content.ContextCompat
import app.grapheneos.camera.CameraMode
import app.grapheneos.camera.R
import java.util.Date
import java.util.concurrent.TimeUnit
import kotlin.math.roundToInt

internal class MultiFrameCapturer(
    private val imageCapturer: ImageCapturer,
    private val mode: CameraMode,
    private val mirrorOutput: Boolean,
    sourceLocation: Location?,
) {
    private val activity = imageCapturer.mActivity
    private val camConfig = imageCapturer.camConfig
    private val mainHandler = Handler(Looper.getMainLooper())
    private val deliveryMetadata = ImageCapture.Metadata().apply {
        location = sourceLocation
    }

    private enum class Phase { IDLE, CAPTURING, PROCESSING }

    private var phase = Phase.IDLE
    private var generation = 0
    private var frameIndex = 0
    private var targetIndices = IntArray(0)
    private var baseIndex = 0
    private var restoreNeeded = false
    private var rotationDegrees = 0
    private var captureStartedAt = Date()
    private val frames = ArrayList<ByteArray>()

    val isRunning: Boolean
        get() = phase != Phase.IDLE

    fun start() {
        if (phase != Phase.IDLE) return

        val camera = camConfig.camera
        val imageCapture = camConfig.imageCapture
        if (camera == null || imageCapture == null || !camConfig.canTakePicture) {
            fail(activity.getString(R.string.multi_frame_failed))
            return
        }

        val state = camera.cameraInfo.exposureState
        if (!state.isExposureCompensationSupported) {
            fail(activity.getString(R.string.multi_frame_unsupported))
            return
        }
        val compensationStep = state.exposureCompensationStep
        val step = compensationStep.numerator.toFloat() / compensationStep.denominator
        if (step <= 0f) {
            fail(activity.getString(R.string.multi_frame_unsupported))
            return
        }
        val range = state.exposureCompensationRange
        baseIndex = state.exposureCompensationIndex
        val frameCount = mode.multiFrameFrames
        val offsets = if (mode == CameraMode.NIGHT) {
            FloatArray(frameCount) { 0.7f }
        } else {
            FloatArray(frameCount) { (it - frameCount / 2) * 2.0f }
        }
        targetIndices = IntArray(frameCount) { i ->
            (baseIndex + (offsets[i] / step).roundToInt()).coerceIn(range.lower, range.upper)
        }

        frames.clear()
        frameIndex = 0
        restoreNeeded = true
        captureStartedAt = Date()
        phase = Phase.CAPTURING
        generation++
        Log.i(TAG, "${mode.name} start: baseEV=$baseIndex step=$step range=${range.lower}..${range.upper} targets=${targetIndices.joinToString()}")
        captureNext()
    }

    fun cancelCapture(): Boolean {
        if (phase == Phase.IDLE) return true
        if (phase == Phase.PROCESSING) return false

        generation++
        phase = Phase.IDLE
        mainHandler.removeCallbacksAndMessages(null)
        restoreBaseExposure()
        frames.clear()
        return true
    }

    private fun captureNext() {
        if (phase != Phase.CAPTURING) return
        val camera = camConfig.camera
        val imageCapture = camConfig.imageCapture
        if (camera == null || imageCapture == null) {
            fail(activity.getString(R.string.multi_frame_failed))
            return
        }

        val gen = generation
        val target = targetIndices[frameIndex]
        var started = false

        val proceed = Runnable {
            if (started || gen != generation || phase != Phase.CAPTURING) return@Runnable
            started = true
            if (camConfig.camera == null || camConfig.imageCapture == null) {
                fail(activity.getString(R.string.multi_frame_failed))
                return@Runnable
            }
            imageCapturer.onMultiFrameProgress(
                activity.getString(R.string.multi_frame_progress, mode.name, frameIndex + 1, targetIndices.size)
            )
            imageCapture.takePicture(ImageSaver.imageCaptureCallbackExecutor, object : ImageCapture.OnImageCapturedCallback() {
                override fun onCaptureSuccess(image: ImageProxy) {
                    var bytes: ByteArray? = null
                    var rotation = 0
                    var error: String? = null
                    try {
                        rotation = image.imageInfo.rotationDegrees
                        bytes = extractJpegFrame(image, camConfig.photoQuality)
                    } catch (t: Throwable) {
                        Log.e(TAG, "JPEG extraction failed", t)
                        error = t.message ?: "JPEG extraction failed"
                        try {
                            image.close()
                        } catch (_: Throwable) {
                        }
                    }
                    val captured = bytes
                    val capturedRotation = rotation
                    val capturedError = error
                    mainHandler.post {
                        if (gen == generation && phase == Phase.CAPTURING) {
                            if (captured == null) {
                                fail(capturedError ?: activity.getString(R.string.multi_frame_failed))
                            } else {
                                onFrameCaptured(captured, capturedRotation)
                            }
                        }
                    }
                }

                override fun onError(exception: ImageCaptureException) {
                    Log.e(TAG, "Frame capture error", exception)
                    mainHandler.post {
                        if (gen == generation && phase == Phase.CAPTURING) {
                            fail(exception.message ?: activity.getString(R.string.multi_frame_failed))
                        }
                    }
                }
            })
        }

        val future = try {
            camera.cameraControl.setExposureCompensationIndex(target)
        } catch (t: Throwable) {
            Log.e(TAG, "setExposureCompensationIndex failed", t)
            fail(t.message ?: activity.getString(R.string.multi_frame_failed))
            return
        }
        future.addListener({
            try {
                future.get()
            } catch (t: Throwable) {
                Log.w(TAG, "EV settle failed: ${t.message}")
            }
            mainHandler.post(proceed)
        }, ContextCompat.getMainExecutor(activity))
        mainHandler.postDelayed(proceed, EV_TIMEOUT_MS)
    }

    private fun onFrameCaptured(bytes: ByteArray, rotation: Int) {
        frames.add(bytes)
        rotationDegrees = rotation
        val index = frameIndex
        Log.i(
            TAG,
            "${mode.name} captured ${index + 1}/${targetIndices.size}: EV index=${targetIndices[index]} bytes=${bytes.size} rotation=$rotation"
        )
        frameIndex++
        if (frameIndex < targetIndices.size) {
            captureNext()
            return
        }

        restoreBaseExposure()
        imageCapturer.onMultiFrameShutter()
        imageCapturer.onMultiFrameProgress(
            activity.getString(R.string.multi_frame_processing, mode.name, targetIndices.size)
        )

        val snapshot = ArrayList(frames)
        frames.clear()
        phase = Phase.PROCESSING
        val gen = generation
        val night = mode == CameraMode.NIGHT
        val rotationForOutput = rotationDegrees
        val mirrorForOutput = mirrorOutput
        val startNanos = System.nanoTime()
        Thread({
            try {
                val processed = Enhance.process(snapshot, night, rotationForOutput, mirrorForOutput)
                val ms = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startNanos)
                Log.i(TAG, "${mode.name} processed ${snapshot.size} frames in ${ms}ms bytes=${processed.size}")
                mainHandler.post {
                    if (gen == generation && phase == Phase.PROCESSING) {
                        phase = Phase.IDLE
                        mainHandler.removeCallbacksAndMessages(null)
                        imageCapturer.onMultiFrameProcessed(processed, deliveryMetadata, captureStartedAt)
                    }
                }
            } catch (t: Throwable) {
                Log.e(TAG, "${mode.name} processing failed", t)
                mainHandler.post {
                    if (gen == generation && phase == Phase.PROCESSING) {
                        fail(activity.getString(R.string.multi_frame_failed))
                    }
                }
            }
        }, "CorvetteEnhance").start()
    }

    private fun restoreBaseExposure() {
        if (!restoreNeeded) return
        restoreNeeded = false
        val camera = camConfig.camera ?: return
        try {
            camera.cameraControl.setExposureCompensationIndex(baseIndex).addListener({}, ContextCompat.getMainExecutor(activity))
        } catch (t: Throwable) {
            Log.w(TAG, "Restoring exposure compensation failed", t)
        }
    }

    private fun fail(message: String) {
        generation++
        phase = Phase.IDLE
        mainHandler.removeCallbacksAndMessages(null)
        restoreBaseExposure()
        frames.clear()
        Log.e(TAG, "${mode.name} failed: $message")
        imageCapturer.onMultiFrameError(message)
    }

    @SuppressLint("RestrictedApi")
    private fun extractJpegFrame(image: ImageProxy, jpegQuality: Int): ByteArray {
        try {
            check(image.format == ImageFormat.JPEG) { "Unexpected image format ${image.format}" }
            var bytes = withoutTrailingPadding(ImageUtil.jpegImageToJpegByteArray(image))
            if (ImageUtil.shouldCropImage(image)) {
                val cropJpegByteArray = ImageUtil::class.java.getDeclaredMethod(
                    "cropJpegByteArray",
                    ByteArray::class.java, Rect::class.java, Int::class.javaPrimitiveType
                )
                cropJpegByteArray.isAccessible = true
                bytes = cropJpegByteArray.invoke(null, bytes, image.cropRect, jpegQuality) as ByteArray
            }
            return bytes
        } finally {
            image.close()
        }
    }

    private fun withoutTrailingPadding(jpeg: ByteArray): ByteArray {
        val length = jpeg.indexOfLast { it != 0.toByte() } + 1
        if (length == jpeg.size) return jpeg
        if (length < 2 || jpeg[length - 2] != 0xff.toByte() || jpeg[length - 1] != 0xd9.toByte()) {
            return jpeg
        }
        return jpeg.copyOf(length)
    }

    companion object {
        private const val TAG = "CorvetteCamera"
        private const val EV_TIMEOUT_MS = 3000L
    }
}
