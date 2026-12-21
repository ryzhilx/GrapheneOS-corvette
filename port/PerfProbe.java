import android.opengl.*;
import static android.opengl.EGL14.*;
import static android.opengl.GLES30.*;
import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;

public class PerfProbe {
    static volatile long stop;
    static volatile int sink;
    static void cpu(int n, int ms) throws Exception {
        CountDownLatch ready = new CountDownLatch(n), start = new CountDownLatch(1);
        Thread[] threads = new Thread[n];
        long[] counts = new long[n];
        for (int i=0; i<n; i++) {
            final int k=i;
            threads[i]=new Thread(() -> {
                ready.countDown();
                try { start.await(); } catch (InterruptedException e) { return; }
                int x=k+1;
                long count=0;
                while (System.nanoTime()<stop) {
                    for (int j=0; j<16384; j++) {
                        x ^= x << 13;
                        x ^= x >>> 17;
                        x ^= x << 5;
                    }
                    count+=16384;
                }
                counts[k]=count;
                sink=x;
            });
            threads[i].start();
        }
        ready.await();
        long t=System.nanoTime();
        stop=t+ms*1000000L;
        start.countDown();
        long sum=0;
        for (int i=0;i<n;i++) { threads[i].join(); sum+=counts[i]; }
        System.out.println("CPU threads="+n+" ms="+ms+" Miter/s="+sum*1000/(System.nanoTime()-t));
    }
    static int shader(int type,String src) {
        int s=glCreateShader(type);
        glShaderSource(s,src);
        glCompileShader(s);
        int[] ok=new int[1];
        glGetShaderiv(s,GL_COMPILE_STATUS,ok,0);
        if(ok[0]!=1) throw new IllegalStateException(glGetShaderInfoLog(s));
        return s;
    }
    static void gpu() {
        EGLDisplay d=eglGetDisplay(EGL_DEFAULT_DISPLAY);
        int[] a=new int[2];
        EGLConfig[] cfg=new EGLConfig[1];
        if(!eglInitialize(d,a,0,a,1) || !eglChooseConfig(d,new int[]{
            EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,64,
            EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_NONE
        },0,cfg,0,1,a,0) || a[0]==0) throw new IllegalStateException("EGL config");
        EGLContext ctx=eglCreateContext(d,cfg[0],EGL_NO_CONTEXT,new int[]{EGL_CONTEXT_CLIENT_VERSION,3,EGL_NONE},0);
        EGLSurface surf=eglCreatePbufferSurface(d,cfg[0],new int[]{EGL_WIDTH,1920,EGL_HEIGHT,1080,EGL_NONE},0);
        if(!eglMakeCurrent(d,surf,surf,ctx)) throw new IllegalStateException("EGL "+eglGetError());
        System.out.println("GPU "+glGetString(GL_RENDERER)+" "+glGetString(GL_VERSION));
        int p=glCreateProgram();
        glAttachShader(p,shader(GL_VERTEX_SHADER,"#version 300 es\nvoid main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);}"));
        glAttachShader(p,shader(GL_FRAGMENT_SHADER,"#version 300 es\nprecision highp float;uniform float u;out vec4 c;void main(){vec2 v=gl_FragCoord.xy*.001;for(int i=0;i<32;i++)v=fract(v.yx*1.53+v*v+u);c=vec4(v,u,1.);}"));
        glLinkProgram(p);
        glGetProgramiv(p,GL_LINK_STATUS,a,0);
        if(a[0]!=1) throw new IllegalStateException(glGetProgramInfoLog(p));
        glUseProgram(p);
        glViewport(0,0,1920,1080);
        int loc=glGetUniformLocation(p,"u");
        ByteBuffer buf=ByteBuffer.allocateDirect(4);
        for(int r=0;r<4;r++) {
            int frames=0;
            long t=System.nanoTime();
            do {
                glUniform1f(loc,(frames%16)/16f);
                glDrawArrays(GL_TRIANGLES,0,3);
                glFinish();
                frames++;
            } while(System.nanoTime()-t<850000000L);
            long elapsed=System.nanoTime()-t;
            glReadPixels(32,32,1,1,GL_RGBA,GL_UNSIGNED_BYTE,buf);
            if(glGetError()!=0 || Math.abs((buf.get(2)&255)-(frames-1)%16*255/16f)>2)
                throw new IllegalStateException("GPU readback");
            System.out.println("GLES 1080p pass="+r+" frames/s="+frames*1000000000L/elapsed+" readback=OK");
        }
        eglMakeCurrent(d,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT);
        eglDestroySurface(d,surf);
        eglDestroyContext(d,ctx);
        eglTerminate(d);
    }
    public static void main(String[] args) throws Exception {
        cpu(1,350);
        cpu(1,1300);
        cpu(8,1500);
        cpu(8,1500);
        gpu();
    }
}
