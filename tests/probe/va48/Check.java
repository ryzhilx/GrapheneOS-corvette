package dev.corvette.va48check;

import android.app.Activity;
import android.os.Bundle;
import android.system.Os;
import android.system.OsConstants;
import android.util.Log;
import java.nio.file.Files;
import java.nio.file.Paths;

public class Check extends Activity {
    static native int allocator();
    static native int traceSelf();

    private static int checkMapping(java.io.FileDescriptor fd) throws Exception {
        long address;
        try {
            address = Os.mmap(0, 4096, OsConstants.PROT_READ | OsConstants.PROT_EXEC,
                    OsConstants.MAP_PRIVATE | (fd == null ? OsConstants.MAP_ANONYMOUS : 0), fd, 0);
        } catch (android.system.ErrnoException e) {
            return e.errno;
        }
        Os.munmap(address, 4096);
        return 0;
    }

    private void checkPolicy() throws Exception {
        java.io.File file = new java.io.File(getFilesDir(), "empty-page");
        try {
            try (java.io.RandomAccessFile out = new java.io.RandomAccessFile(file, "rw")) {
                out.setLength(4096);
            }
            try (java.io.FileInputStream in = new java.io.FileInputStream(file)) {
                Log.i("CorvetteVA48", "errno memory=" + checkMapping(null) +
                        " storage=" + checkMapping(in.getFD()) + " traceSelf=" + traceSelf());
            }
        } finally {
            file.delete();
        }
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        try {
            System.loadLibrary("check");
            int kind = allocator();
            Log.i("CorvetteVA48", "malloc_info=" + (kind == 1 ? "jemalloc-1" : kind == 2 ? "scudo" : "unknown:" + kind));
            try (java.io.BufferedReader reader = new java.io.BufferedReader(new java.io.FileReader("/proc/self/maps"))) {
                boolean gap = false, slabs = false;
                String line;
                while ((line = reader.readLine()) != null) {
                    gap |= line.contains("malloc slab region gap");
                    slabs |= line.matches(".*\\[anon:malloc [0-9]+\\]$");
                }
                Log.i("CorvetteVA48", "hardened_malloc slab gap=" + gap + " size classes=" + slabs);
            }
            String flags = Files.readString(Paths.get("/proc/self/attr/grapheneos_flags")).trim();
            Log.i("CorvetteVA48", "flags=0x" + flags);
            long size = 1L << 40;
            long address = Os.mmap(0, size, OsConstants.PROT_NONE,
                    OsConstants.MAP_PRIVATE | OsConstants.MAP_ANONYMOUS, null, 0);
            Os.munmap(address, size);
            Log.i("CorvetteVA48", "1TiB reserve and unmap OK");
            if (getIntent().getBooleanExtra("policy", false)) checkPolicy();
            Log.i("CorvetteVA48", "complete");
        } catch (Exception | LinkageError e) {
            Log.e("CorvetteVA48", "check failed", e);
        } finally {
            finish();
        }
    }
}
