package org.surface.advancedcontrol;

import java.util.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

/** Definite-length TLVs with explicit nesting, bounded lengths and unique required tags. */
final class Ber {
    final int tag;
    final byte[] value;

    private Ber(int tag, byte[] value) {
        this.tag = tag;
        this.value = value;
    }

    private static void require(boolean ok) throws IOException {
        if (!ok) throw new IOException("Invalid eUICC TLV");
    }

    List<Ber> children() throws IOException {
        List<Ber> out = new ArrayList<>();
        int i = 0;
        while (i < value.length) {
            require(out.size() < 512);
            int id = value[i++] & 255;
            if ((id & 31) == 31) {
                require(i < value.length && (value[i] & 128) == 0);
                id = (id << 8) | (value[i++] & 255);
            }
            require(i < value.length);
            int n = value[i++] & 255;
            if (n >= 128) {
                int count = n & 127;
                require(count >= 1 && count <= 3 && count <= value.length - i);
                n = 0;
                while (count-- > 0) n = (n << 8) | (value[i++] & 255);
            }
            require(n <= value.length - i);
            out.add(new Ber(id, Arrays.copyOfRange(value, i, i+n)));
            i += n;
        }
        return out;
    }

    static Ber parse(byte[] bytes, int tag) throws IOException {
        require(bytes != null && bytes.length <= 1024*1024);
        List<Ber> roots = new Ber(0, bytes).children();
        require(roots.size() == 1 && roots.get(0).tag == tag);
        return roots.get(0);
    }

    Ber one(int id, boolean required) throws IOException {
        Ber found = null;
        for (Ber x : children()) if (x.tag == id) {
            require(found == null);
            found = x;
        }
        require(!required || found != null);
        return found;
    }

    String text() { return new String(value, StandardCharsets.UTF_8); }

    long number() throws IOException {
        require(value.length > 0 && value.length <= 8);
        long n = 0;
        for (byte b : value) n = (n << 8) | (b & 255);
        return n;
    }

    String iccid() throws IOException {
        byte[] b = one(0x5a, true).value;
        require(b.length == 10);
        StringBuilder out = new StringBuilder();
        for (int i=0; i<b.length; i++) {
            int lo = b[i] & 15, hi = (b[i] & 255) >> 4;
            require(lo < 10);
            out.append(lo);
            if (i == 9 && hi == 15) break;
            require(hi < 10);
            out.append(hi);
        }
        return out.toString();
    }

    String version() throws IOException {
        require(value.length == 3);
        return (value[0] & 255) + "." + (value[1] & 255) + "." + (value[2] & 255);
    }
}
