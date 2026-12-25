import android.graphics.*;
import android.media.Image;
import android.media.ImageReader;
import android.os.Process;

public class RenderProbe {
    public static void main(String[] args) {
        System.out.println("pid=" + Process.myPid());
        try (ImageReader reader = ImageReader.newInstance(512, 512, PixelFormat.RGBA_8888, 3)) {
            HardwareRenderer renderer = new HardwareRenderer();
            try {
                renderer.setSurface(reader.getSurface());
                RenderNode node = new RenderNode("PerfProbe");
                node.setPosition(0, 0, 512, 512);
                renderer.setContentRoot(node);
                Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
                int dropped = 0;
                for (int i = 0; i < 32; i++) {
                    android.os.SystemClock.sleep(24);
                    int color = i % 2 == 0 ? Color.RED : Color.BLUE;
                    RecordingCanvas canvas = node.beginRecording();
                    canvas.drawColor(Color.BLACK);
                    paint.setShader(new LinearGradient(0, 0, 512, 512, color, Color.WHITE, Shader.TileMode.CLAMP));
                    canvas.drawRect(0, 0, 512, 512, paint);
                    paint.setShader(null);
                    paint.setColor(color);
                    canvas.drawCircle(256, 256, 64+i, paint);
                    node.endRecording();
                    int status = renderer.createRenderRequest().setWaitForPresent(true).syncAndDraw();
                    try (Image image = reader.acquireNextImage()) {
                        if (image == null && status == HardwareRenderer.SYNC_FRAME_DROPPED && ++dropped <= 4) {
                            i--;
                            continue;
                        }
                        if (image == null) {
                            System.out.println("no image: " + status + " at " + i);
                            return;
                        }
                        Image.Plane plane = image.getPlanes()[0];
                        int pos = 256 * (plane.getRowStride() + plane.getPixelStride());
                        java.nio.ByteBuffer b = plane.getBuffer();
                        if ((b.get(pos)&255) != Color.red(color) || (b.get(pos+2)&255) != Color.blue(color))
                            throw new IllegalStateException("frame " + i + " mismatch");
                    }
                }
                System.out.println("HWUI 32/32 OK, retries=" + dropped);
            } finally {
                renderer.destroy();
            }
        }
    }
}
