package org.surface.advancedcontrol;

import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/**
 * Self-contained ISO/IEC 18004 QR Code encoder and decoder (Versions 1..14,
 * error correction levels L/M/Q/H, Numeric/Alphanumeric/Byte/ECI modes) with
 * GF(256) Reed-Solomon error correction, adaptive local + Otsu binarization,
 * finder/alignment detection, and 8-DOF perspective homography sampling.
 *
 * Pure Java (zero Android framework dependencies) so host unit tests and the
 * Android app execute the exact same implementation.
 */
final class QrCodec {
    static final int EC_L = 0;
    static final int EC_M = 1;
    static final int EC_Q = 2;
    static final int EC_H = 3;

    // Format-info 2-bit EC indicators (ISO/IEC 18004 Table 25)
    private static final int[] EC_FORMAT_BITS = { 1, 0, 3, 2 }; // L=01, M=00, Q=11, H=10
    private static final int[] FORMAT_BITS_TO_EC = { EC_M, EC_L, EC_H, EC_Q };
    private static final int FORMAT_MASK = 0x5412;

    private static final String ALPHANUMERIC_TABLE = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:";

    // Alignment pattern center coordinates (ISO/IEC 18004 Table E.1, V1..14)
    private static final int[][] ALIGN_CENTERS = {
        {},
        {},
        { 6, 18 },
        { 6, 22 },
        { 6, 26 },
        { 6, 30 },
        { 6, 34 },
        { 6, 22, 38 },
        { 6, 24, 42 },
        { 6, 26, 46 },
        { 6, 28, 50 },
        { 6, 30, 54 },
        { 6, 32, 58 },
        { 6, 34, 62 },
        { 6, 26, 46, 66 },
    };

    // ISO/IEC 18004 Table 9 for V1..14:
    // RS_TABLE[version][ecLevel] = { ecPerBlock, g1Blocks, g1Data, g2Blocks, g2Data }
    private static final int[][][] RS_TABLE = {
        null,
        { { 7, 1, 19, 0, 0 },   { 10, 1, 16, 0, 0 },  { 13, 1, 13, 0, 0 },  { 17, 1, 9, 0, 0 } },   // V1
        { { 10, 1, 34, 0, 0 },  { 16, 1, 28, 0, 0 },  { 22, 1, 22, 0, 0 },  { 28, 1, 16, 0, 0 } },  // V2
        { { 15, 1, 55, 0, 0 },  { 26, 1, 44, 0, 0 },  { 18, 2, 17, 0, 0 },  { 22, 2, 13, 0, 0 } },  // V3
        { { 20, 1, 80, 0, 0 },  { 18, 2, 32, 0, 0 },  { 26, 2, 24, 0, 0 },  { 16, 4, 9, 0, 0 } },   // V4
        { { 26, 1, 108, 0, 0 }, { 24, 2, 43, 0, 0 },  { 18, 2, 15, 2, 16 }, { 22, 2, 11, 2, 12 } }, // V5
        { { 18, 2, 68, 0, 0 },  { 16, 4, 27, 0, 0 },  { 24, 4, 19, 0, 0 },  { 28, 4, 15, 0, 0 } },  // V6
        { { 20, 2, 78, 0, 0 },  { 18, 4, 31, 0, 0 },  { 18, 2, 14, 4, 15 }, { 26, 4, 13, 1, 14 } }, // V7
        { { 24, 2, 97, 0, 0 },  { 22, 2, 38, 2, 39 }, { 22, 4, 18, 2, 19 }, { 26, 4, 14, 2, 15 } }, // V8
        { { 30, 2, 116, 0, 0 }, { 22, 3, 36, 2, 37 }, { 20, 4, 16, 4, 17 }, { 24, 4, 12, 4, 13 } }, // V9
        { { 18, 2, 68, 2, 69 }, { 26, 4, 43, 1, 44 }, { 24, 6, 19, 2, 20 }, { 28, 6, 15, 2, 16 } }, // V10
        { { 20, 4, 81, 0, 0 },  { 30, 1, 50, 4, 51 }, { 28, 4, 22, 4, 23 }, { 24, 3, 12, 8, 13 } }, // V11
        { { 24, 2, 92, 2, 93 }, { 22, 6, 36, 2, 37 }, { 26, 4, 20, 6, 21 }, { 28, 7, 14, 4, 15 } }, // V12
        { { 26, 4, 107, 0, 0 }, { 22, 8, 37, 1, 38 }, { 24, 8, 20, 4, 21 }, { 22, 12, 11, 4, 12 } },// V13
        { { 30, 3, 115, 1, 116 },{ 24, 4, 40, 5, 41 },{ 20, 11, 16, 5, 17 },{ 24, 11, 12, 5, 13 } },// V14
    };

    private static final int MAX_VERSION = 14;

    // GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
    private static final int[] GF_EXP = new int[512];
    private static final int[] GF_LOG = new int[256];
    private static final int[] VALID_FORMATS = new int[32];
    private static final int[] VALID_VERSIONS = new int[MAX_VERSION + 1];

    static {
        int x = 1;
        for (int i = 0; i < 255; i++) {
            GF_EXP[i] = x;
            GF_EXP[i + 255] = x;
            GF_LOG[x] = i;
            x <<= 1;
            if ((x & 0x100) != 0) x ^= 0x11d;
        }
        GF_EXP[510] = GF_EXP[0];
        GF_EXP[511] = GF_EXP[1];

        for (int data = 0; data < 32; data++) {
            int rem = data << 10;
            for (int bit = 14; bit >= 10; bit--) {
                if (((rem >>> bit) & 1) != 0) rem ^= (0x537 << (bit - 10));
            }
            VALID_FORMATS[data] = ((data << 10) | rem) ^ FORMAT_MASK;
        }
        for (int v = 7; v <= MAX_VERSION; v++) {
            int rem = v << 12;
            for (int bit = 17; bit >= 12; bit--) {
                if (((rem >>> bit) & 1) != 0) rem ^= (0x1f25 << (bit - 12));
            }
            VALID_VERSIONS[v] = (v << 12) | rem;
        }
    }

    static final class Matrix {
        final int version;
        final int ecLevel;
        final int size;
        final boolean[] modules;

        Matrix(int version, int ecLevel, int size, boolean[] modules) {
            this.version = version;
            this.ecLevel = ecLevel;
            this.size = size;
            this.modules = modules;
        }

        boolean get(int x, int y) {
            return modules[y * size + x];
        }
    }

    private QrCodec() {}

    // ========================== ENCODER ==========================

    static Matrix encode(String text) {
        return encode(text, EC_M);
    }

    static Matrix encode(String text, int preferredEc) {
        if (text == null || text.isEmpty()) {
            throw new IllegalArgumentException("QR text is empty");
        }
        byte[] utf8 = text.getBytes(StandardCharsets.UTF_8);
        int ecLevel = (preferredEc >= EC_L && preferredEc <= EC_H) ? preferredEc : EC_M;
        int version = pickVersion(utf8.length, ecLevel);
        if (version < 0 && ecLevel > EC_L) {
            ecLevel = EC_L;
            version = pickVersion(utf8.length, ecLevel);
        }
        if (version < 0) {
            throw new IllegalArgumentException("Payload too long for QR V1..V14 (" + utf8.length + " bytes)");
        }

        int[] spec = RS_TABLE[version][ecLevel];
        int ecPerBlock = spec[0];
        int g1Blocks = spec[1], g1Data = spec[2];
        int g2Blocks = spec[3], g2Data = spec[4];
        int totalDataBytes = g1Blocks * g1Data + g2Blocks * g2Data;

        // Build Byte-mode bitstream (0100 + count + payload + terminator + pad bytes)
        byte[] dataBytes = new byte[totalDataBytes];
        BitWriter bw = new BitWriter(dataBytes);
        bw.appendBits(0x04, 4); // Byte mode
        bw.appendBits(utf8.length, version >= 10 ? 16 : 8);
        for (byte b : utf8) bw.appendBits(b & 0xff, 8);
        int capacityBits = totalDataBytes * 8;
        int termBits = Math.min(4, capacityBits - bw.bitLen);
        if (termBits > 0) bw.appendBits(0, termBits);
        while ((bw.bitLen & 7) != 0) bw.appendBits(0, 1);
        int padToggle = 0;
        while (bw.bitLen < capacityBits) {
            bw.appendBits((padToggle & 1) == 0 ? 0xec : 0x11, 8);
            padToggle++;
        }

        // Split into RS blocks, compute EC codewords, and interleave
        int numBlocks = g1Blocks + g2Blocks;
        byte[][] dataBlocks = new byte[numBlocks][];
        byte[][] ecBlocks = new byte[numBlocks][];
        int[] gen = rsGeneratorPoly(ecPerBlock);
        int offset = 0;
        for (int b = 0; b < numBlocks; b++) {
            int len = (b < g1Blocks) ? g1Data : g2Data;
            byte[] block = new byte[len];
            System.arraycopy(dataBytes, offset, block, 0, len);
            offset += len;
            dataBlocks[b] = block;
            ecBlocks[b] = rsComputeRemainder(block, gen, ecPerBlock);
        }

        int totalCodewords = totalDataBytes + numBlocks * ecPerBlock;
        byte[] finalCodewords = new byte[totalCodewords];
        int idx = 0;
        int maxDataLen = Math.max(g1Data, g2Data);
        for (int i = 0; i < maxDataLen; i++) {
            for (int b = 0; b < numBlocks; b++) {
                if (i < dataBlocks[b].length) finalCodewords[idx++] = dataBlocks[b][i];
            }
        }
        for (int i = 0; i < ecPerBlock; i++) {
            for (int b = 0; b < numBlocks; b++) {
                finalCodewords[idx++] = ecBlocks[b][i];
            }
        }

        int dim = 17 + 4 * version;
        boolean[] isFunc = new boolean[dim * dim];
        boolean[] base = new boolean[dim * dim];
        drawFunctionPatterns(version, dim, base, isFunc);
        placeDataBits(dim, base, isFunc, finalCodewords);

        // Evaluate all 8 masks and select the minimum ISO penalty mask
        int bestMask = 0;
        int bestPenalty = Integer.MAX_VALUE;
        boolean[] bestModules = null;
        for (int mask = 0; mask < 8; mask++) {
            boolean[] cand = base.clone();
            applyMask(dim, cand, isFunc, mask);
            drawFormatInfo(dim, cand, ecLevel, mask);
            if (version >= 7) drawVersionInfo(version, dim, cand);
            int pen = computePenalty(dim, cand);
            if (pen < bestPenalty) {
                bestPenalty = pen;
                bestMask = mask;
                bestModules = cand;
            }
        }
        return new Matrix(version, ecLevel, dim, bestModules != null ? bestModules : base);
    }

    static int[] renderArgb(Matrix m, int scale, int quietModules, int darkColor, int lightColor) {
        int totalMod = m.size + 2 * quietModules;
        int pxSize = totalMod * scale;
        int[] pixels = new int[pxSize * pxSize];
        Arrays.fill(pixels, lightColor);
        for (int my = 0; my < m.size; my++) {
            for (int mx = 0; mx < m.size; mx++) {
                if (!m.get(mx, my)) continue;
                int x0 = (mx + quietModules) * scale;
                int y0 = (my + quietModules) * scale;
                for (int dy = 0; dy < scale; dy++) {
                    int row = (y0 + dy) * pxSize + x0;
                    for (int dx = 0; dx < scale; dx++) {
                        pixels[row + dx] = darkColor;
                    }
                }
            }
        }
        return pixels;
    }

    private static int pickVersion(int byteLen, int ecLevel) {
        for (int v = 1; v <= MAX_VERSION; v++) {
            int[] spec = RS_TABLE[v][ecLevel];
            int totalData = spec[1] * spec[2] + spec[3] * spec[4];
            int headerBits = 4 + (v >= 10 ? 16 : 8);
            if (headerBits + byteLen * 8 <= totalData * 8) return v;
        }
        return -1;
    }

    private static void drawFunctionPatterns(int version, int dim, boolean[] mod, boolean[] isFunc) {
        // Timing patterns
        for (int i = 0; i < dim; i++) {
            setFunc(dim, mod, isFunc, 6, i, (i & 1) == 0);
            setFunc(dim, mod, isFunc, i, 6, (i & 1) == 0);
        }
        // 3 Finder patterns + 1-module separators
        drawFinder(dim, mod, isFunc, 0, 0);
        drawFinder(dim, mod, isFunc, dim - 7, 0);
        drawFinder(dim, mod, isFunc, 0, dim - 7);
        // Alignment patterns (V2+)
        int[] centers = ALIGN_CENTERS[version];
        for (int cy : centers) {
            for (int cx : centers) {
                if ((cx == 6 && cy == 6) || (cx == dim - 7 && cy == 6) || (cx == 6 && cy == dim - 7)) continue;
                for (int dy = -2; dy <= 2; dy++) {
                    for (int dx = -2; dx <= 2; dx++) {
                        int d = Math.max(Math.abs(dx), Math.abs(dy));
                        setFunc(dim, mod, isFunc, cx + dx, cy + dy, d != 1);
                    }
                }
            }
        }
        // Reserve format info strips + dark module
        for (int i = 0; i < 9; i++) {
            if (i != 6) {
                isFunc[8 * dim + i] = true;
                isFunc[i * dim + 8] = true;
            }
        }
        for (int i = 0; i < 8; i++) {
            isFunc[8 * dim + (dim - 1 - i)] = true;
            isFunc[(dim - 1 - i) * dim + 8] = true;
        }
        setFunc(dim, mod, isFunc, 8, dim - 8, true); // Dark module
        // Reserve version info areas (V7+)
        if (version >= 7) {
            for (int i = 0; i < 6; i++) {
                for (int j = 0; j < 3; j++) {
                    isFunc[i * dim + (dim - 11 + j)] = true;
                    isFunc[(dim - 11 + j) * dim + i] = true;
                }
            }
        }
    }

    private static void drawFinder(int dim, boolean[] mod, boolean[] isFunc, int x0, int y0) {
        for (int dy = -1; dy <= 7; dy++) {
            int y = y0 + dy;
            if (y < 0 || y >= dim) continue;
            for (int dx = -1; dx <= 7; dx++) {
                int x = x0 + dx;
                if (x < 0 || x >= dim) continue;
                boolean dark = dx >= 0 && dx <= 6 && dy >= 0 && dy <= 6 &&
                        (dx == 0 || dx == 6 || dy == 0 || dy == 6 || (dx >= 2 && dx <= 4 && dy >= 2 && dy <= 4));
                setFunc(dim, mod, isFunc, x, y, dark);
            }
        }
    }

    private static void setFunc(int dim, boolean[] mod, boolean[] isFunc, int x, int y, boolean dark) {
        mod[y * dim + x] = dark;
        isFunc[y * dim + x] = true;
    }

    private static void placeDataBits(int dim, boolean[] mod, boolean[] isFunc, byte[] codewords) {
        int bitIdx = 0;
        int totalBits = codewords.length * 8;
        boolean upward = true;
        for (int right = dim - 1; right >= 1; right -= 2) {
            if (right == 6) right = 5;
            for (int step = 0; step < dim; step++) {
                int y = upward ? (dim - 1 - step) : step;
                for (int j = 0; j < 2; j++) {
                    int x = right - j;
                    if (!isFunc[y * dim + x]) {
                        boolean bit = false;
                        if (bitIdx < totalBits) {
                            bit = ((codewords[bitIdx >>> 3] >>> (7 - (bitIdx & 7))) & 1) != 0;
                            bitIdx++;
                        }
                        mod[y * dim + x] = bit;
                    }
                }
            }
            upward = !upward;
        }
    }

    private static boolean maskBit(int mask, int x, int y) {
        switch (mask) {
            case 0: return ((y + x) & 1) == 0;
            case 1: return (y & 1) == 0;
            case 2: return (x % 3) == 0;
            case 3: return ((y + x) % 3) == 0;
            case 4: return (((y / 2) + (x / 3)) & 1) == 0;
            case 5: return ((y * x) % 2 + (y * x) % 3) == 0;
            case 6: return ((((y * x) % 2) + ((y * x) % 3)) & 1) == 0;
            case 7: return ((((y + x) % 2) + ((y * x) % 3)) & 1) == 0;
            default: return false;
        }
    }

    private static void applyMask(int dim, boolean[] mod, boolean[] isFunc, int mask) {
        for (int y = 0; y < dim; y++) {
            for (int x = 0; x < dim; x++) {
                int p = y * dim + x;
                if (!isFunc[p] && maskBit(mask, x, y)) mod[p] = !mod[p];
            }
        }
    }

    private static void drawFormatInfo(int dim, boolean[] mod, int ecLevel, int mask) {
        int bits = VALID_FORMATS[(EC_FORMAT_BITS[ecLevel] << 3) | mask];
        // Copy 1: around top-left finder
        for (int i = 0; i <= 5; i++) mod[8 * dim + i] = ((bits >>> (14 - i)) & 1) != 0;
        mod[8 * dim + 7] = ((bits >>> 8) & 1) != 0;
        mod[8 * dim + 8] = ((bits >>> 7) & 1) != 0;
        mod[7 * dim + 8] = ((bits >>> 6) & 1) != 0;
        for (int i = 0; i <= 5; i++) mod[(5 - i) * dim + 8] = ((bits >>> (5 - i)) & 1) != 0;
        // Copy 2: bottom-left vertical (bits 14..8) + top-right horizontal (bits 7..0)
        for (int i = 0; i < 7; i++) mod[(dim - 1 - i) * dim + 8] = ((bits >>> (14 - i)) & 1) != 0;
        for (int i = 0; i < 8; i++) mod[8 * dim + (dim - 8 + i)] = ((bits >>> (7 - i)) & 1) != 0;
    }

    private static void drawVersionInfo(int version, int dim, boolean[] mod) {
        int bits = VALID_VERSIONS[version];
        for (int i = 0; i < 18; i++) {
            boolean bit = ((bits >>> i) & 1) != 0;
            int a = dim - 11 + (i % 3);
            int b = i / 3;
            mod[b * dim + a] = bit;
            mod[a * dim + b] = bit;
        }
    }

    private static int computePenalty(int dim, boolean[] mod) {
        int penalty = 0;
        // N1: adjacent same-color runs >= 5
        for (int y = 0; y < dim; y++) {
            int run = 1;
            boolean prev = mod[y * dim];
            for (int x = 1; x < dim; x++) {
                boolean cur = mod[y * dim + x];
                if (cur == prev) {
                    run++;
                    if (run == 5) penalty += 3;
                    else if (run > 5) penalty++;
                } else {
                    prev = cur;
                    run = 1;
                }
            }
        }
        for (int x = 0; x < dim; x++) {
            int run = 1;
            boolean prev = mod[x];
            for (int y = 1; y < dim; y++) {
                boolean cur = mod[y * dim + x];
                if (cur == prev) {
                    run++;
                    if (run == 5) penalty += 3;
                    else if (run > 5) penalty++;
                } else {
                    prev = cur;
                    run = 1;
                }
            }
        }
        // N2: 2x2 same-color blocks
        for (int y = 0; y < dim - 1; y++) {
            for (int x = 0; x < dim - 1; x++) {
                boolean c = mod[y * dim + x];
                if (c == mod[y * dim + x + 1] && c == mod[(y + 1) * dim + x] && c == mod[(y + 1) * dim + x + 1]) {
                    penalty += 3;
                }
            }
        }
        // N3: finder-like 1:1:3:1:1 with 4 light modules on either side
        for (int y = 0; y < dim; y++) {
            for (int x = 0; x <= dim - 11; x++) {
                int p = y * dim + x;
                if (matchesFinderPenalty(mod, p, 1)) penalty += 40;
            }
        }
        for (int x = 0; x < dim; x++) {
            for (int y = 0; y <= dim - 11; y++) {
                int p = y * dim + x;
                if (matchesFinderPenalty(mod, p, dim)) penalty += 40;
            }
        }
        // N4: dark ratio balance
        int dark = 0;
        for (boolean b : mod) if (b) dark++;
        int k = Math.abs(dark * 20 - dim * dim * 10) / (dim * dim);
        penalty += k * 10;
        return penalty;
    }

    private static boolean matchesFinderPenalty(boolean[] mod, int p, int step) {
        boolean a = mod[p] && !mod[p + step] && mod[p + 2 * step] && mod[p + 3 * step] && mod[p + 4 * step]
                && !mod[p + 5 * step] && mod[p + 6 * step]
                && !mod[p + 7 * step] && !mod[p + 8 * step] && !mod[p + 9 * step] && !mod[p + 10 * step];
        boolean b = !mod[p] && !mod[p + step] && !mod[p + 2 * step] && !mod[p + 3 * step]
                && mod[p + 4 * step] && !mod[p + 5 * step] && mod[p + 6 * step] && mod[p + 7 * step]
                && mod[p + 8 * step] && !mod[p + 9 * step] && mod[p + 10 * step];
        return a || b;
    }

    // ========================== DECODER ==========================

    static String decodeArgb(int[] argb, int width, int height) {
        if (argb == null || width < 21 || height < 21 || argb.length < width * height) return null;
        int step = 1;
        int maxDim = Math.max(width, height);
        if (maxDim > 1200) step = Math.max(1, maxDim / 900);
        int w = width / step;
        int h = height / step;
        byte[] luma = new byte[w * h];
        for (int y = 0; y < h; y++) {
            int sy = y * step * width;
            int dy = y * w;
            for (int x = 0; x < w; x++) {
                int px = argb[sy + x * step];
                int r = (px >>> 16) & 0xff;
                int g = (px >>> 8) & 0xff;
                int b = px & 0xff;
                luma[dy + x] = (byte) ((77 * r + 150 * g + 29 * b) >>> 8);
            }
        }
        String res = decodeLuma(luma, w, h);
        if (res != null || step == 1) return res;
        // Fallback: try full resolution if downscaling lost very dense modules
        if ((long) width * height <= 6_000_000L) {
            byte[] full = new byte[width * height];
            for (int i = 0; i < width * height; i++) {
                int px = argb[i];
                full[i] = (byte) ((77 * ((px >>> 16) & 0xff) + 150 * ((px >>> 8) & 0xff) + 29 * (px & 0xff)) >>> 8);
            }
            return decodeLuma(full, width, height);
        }
        return null;
    }

    static String decodeLuma(byte[] luma, int width, int height) {
        if (luma == null || width < 21 || height < 21 || luma.length < width * height) return null;

        // Pass 1: Local adaptive threshold (best for camera frames & uneven lighting)
        boolean[] adaptive = binarizeAdaptive(luma, width, height);
        String out = decodeBinary(adaptive, width, height);
        if (out != null) return out;

        // Pass 2: Global Otsu threshold (best for crisp screenshots & high-contrast images)
        boolean[] otsu = binarizeOtsu(luma, width, height);
        out = decodeBinary(otsu, width, height);
        if (out != null) return out;

        // Pass 3: Inverted dark-mode QR (light modules on dark background)
        boolean[] inv = new boolean[otsu.length];
        for (int i = 0; i < otsu.length; i++) inv[i] = !otsu[i];
        return decodeBinary(inv, width, height);
    }

    private static boolean[] binarizeAdaptive(byte[] luma, int w, int h) {
        long[] integral = new long[(w + 1) * (h + 1)];
        int stride = w + 1;
        for (int y = 0; y < h; y++) {
            long rowSum = 0;
            int srcRow = y * w;
            int dstRow = (y + 1) * stride;
            int prevRow = y * stride;
            for (int x = 0; x < w; x++) {
                rowSum += (luma[srcRow + x] & 0xff);
                integral[dstRow + x + 1] = integral[prevRow + x + 1] + rowSum;
            }
        }
        int radius = Math.max(8, Math.min(w, h) / 14);
        boolean[] bin = new boolean[w * h];
        for (int y = 0; y < h; y++) {
            int y0 = Math.max(0, y - radius);
            int y1 = Math.min(h - 1, y + radius);
            int r0 = y0 * stride;
            int r1 = (y1 + 1) * stride;
            int outRow = y * w;
            for (int x = 0; x < w; x++) {
                int x0 = Math.max(0, x - radius);
                int x1 = Math.min(w - 1, x + radius);
                long sum = integral[r1 + x1 + 1] - integral[r0 + x1 + 1]
                         - integral[r1 + x0] + integral[r0 + x0];
                int area = (x1 - x0 + 1) * (y1 - y0 + 1);
                int v = luma[outRow + x] & 0xff;
                // Dark if pixel is meaningfully darker than local neighborhood mean
                bin[outRow + x] = (long) v * area * 100L < sum * 90L;
            }
        }
        return bin;
    }

    private static boolean[] binarizeOtsu(byte[] luma, int w, int h) {
        int[] hist = new int[256];
        int n = w * h;
        for (int i = 0; i < n; i++) hist[luma[i] & 0xff]++;
        long sum = 0;
        for (int t = 0; t < 256; t++) sum += (long) t * hist[t];
        long sumB = 0;
        int wB = 0;
        double maxVar = -1.0;
        int thresh = 128;
        for (int t = 0; t < 256; t++) {
            wB += hist[t];
            if (wB == 0) continue;
            int wF = n - wB;
            if (wF == 0) break;
            sumB += (long) t * hist[t];
            double mB = (double) sumB / wB;
            double mF = (double) (sum - sumB) / wF;
            double diff = mB - mF;
            double var = (double) wB * wF * diff * diff;
            if (var > maxVar) {
                maxVar = var;
                thresh = t;
            }
        }
        boolean[] bin = new boolean[n];
        for (int i = 0; i < n; i++) bin[i] = (luma[i] & 0xff) <= thresh;
        return bin;
    }

    private static final class Finder {
        double x, y, modSize;
        int count;

        Finder(double x, double y, double modSize) {
            this.x = x;
            this.y = y;
            this.modSize = modSize;
            this.count = 1;
        }

        boolean matches(double cx, double cy, double ms) {
            if (Math.abs(cy - y) <= ms && Math.abs(cx - x) <= ms) {
                double diff = Math.abs(ms - modSize);
                return diff <= 1.0 || diff <= modSize;
            }
            return false;
        }

        void combine(double cx, double cy, double ms) {
            int n = count + 1;
            x = (count * x + cx) / n;
            y = (count * y + cy) / n;
            modSize = (count * modSize + ms) / n;
            count = n;
        }
    }

    private static String decodeBinary(boolean[] bin, int w, int h) {
        List<Finder> finders = detectFinders(bin, w, h);
        if (finders.size() < 3) return null;

        // Sort strongest / most-confirmed finder candidates first
        Collections.sort(finders, (a, b) -> Integer.compare(b.count, a.count));
        int limit = Math.min(finders.size(), 10);

        // Score candidate triples by similar module size and near-right-triangle shape
        List<int[]> triples = new ArrayList<>();
        List<Double> scores = new ArrayList<>();
        for (int i = 0; i < limit; i++) {
            for (int j = i + 1; j < limit; j++) {
                for (int k = j + 1; k < limit; k++) {
                    Finder a = finders.get(i), b = finders.get(j), c = finders.get(k);
                    double avgMs = (a.modSize + b.modSize + c.modSize) / 3.0;
                    double msSpread = (Math.abs(a.modSize - avgMs) + Math.abs(b.modSize - avgMs)
                            + Math.abs(c.modSize - avgMs)) / avgMs;
                    if (msSpread > 1.2) continue;

                    double dab = dist(a, b), dbc = dist(b, c), dca = dist(c, a);
                    double[] d = { dab, dbc, dca };
                    Arrays.sort(d);
                    if (d[0] < avgMs * 10.0) continue;
                    // For a square QR under moderate perspective, two legs are roughly equal
                    // and hypotenuse ~ sqrt(2) * leg.
                    double legRatio = d[1] / d[0];
                    double hypRatio = d[2] / (Math.sqrt(2.0) * 0.5 * (d[0] + d[1]));
                    if (legRatio > 1.55 || hypRatio < 0.72 || hypRatio > 1.35) continue;
                    double score = msSpread * 2.0 + Math.abs(legRatio - 1.0) * 2.0 + Math.abs(hypRatio - 1.0) * 3.0
                            - Math.min(a.count + b.count + c.count, 30) * 0.02;
                    triples.add(new int[] { i, j, k });
                    scores.add(score);
                }
            }
        }
        if (triples.isEmpty()) return null;

        Integer[] order = new Integer[triples.size()];
        for (int i = 0; i < order.length; i++) order[i] = i;
        Arrays.sort(order, (u, v) -> Double.compare(scores.get(u), scores.get(v)));

        int tries = Math.min(order.length, 8);
        for (int t = 0; t < tries; t++) {
            int[] idx = triples.get(order[t]);
            Finder[] ordered = orderFinders(finders.get(idx[0]), finders.get(idx[1]), finders.get(idx[2]));
            String decoded = tryDecodeTriple(bin, w, h, ordered[0], ordered[1], ordered[2]);
            if (decoded != null) return decoded;
        }
        return null;
    }

    private static List<Finder> detectFinders(boolean[] bin, int w, int h) {
        List<Finder> found = new ArrayList<>();
        int rowStep = Math.max(1, Math.min(3, h / 120));
        int[] state = new int[5];
        for (int y = 0; y < h; y += rowStep) {
            Arrays.fill(state, 0);
            int cur = 0;
            int rowOff = y * w;
            for (int x = 0; x < w; x++) {
                boolean dark = bin[rowOff + x];
                if (dark) {
                    if ((cur & 1) == 1) cur++;
                    state[cur]++;
                } else {
                    if ((cur & 1) == 0) {
                        if (cur == 4) {
                            if (foundPatternCross(state)) {
                                handlePossibleFinder(bin, w, h, state, y, x, found);
                                cur = 0;
                                Arrays.fill(state, 0);
                            } else {
                                state[0] = state[2];
                                state[1] = state[3];
                                state[2] = state[4];
                                state[3] = 1;
                                state[4] = 0;
                                cur = 3;
                            }
                        } else {
                            cur++;
                            state[cur]++;
                        }
                    } else {
                        state[cur]++;
                    }
                }
            }
            if (cur == 4 && foundPatternCross(state)) {
                handlePossibleFinder(bin, w, h, state, y, w, found);
            }
        }
        return found;
    }

    private static boolean foundPatternCross(int[] state) {
        int total = 0;
        for (int i = 0; i < 5; i++) {
            if (state[i] == 0) return false;
            total += state[i];
        }
        if (total < 7) return false;
        double mod = total / 7.0;
        double tol = mod * 0.55;
        return Math.abs(mod - state[0]) < tol
            && Math.abs(mod - state[1]) < tol
            && Math.abs(3.0 * mod - state[2]) < 3.0 * tol
            && Math.abs(mod - state[3]) < tol
            && Math.abs(mod - state[4]) < tol;
    }

    private static void handlePossibleFinder(boolean[] bin, int w, int h, int[] state, int y, int endX,
                                             List<Finder> found) {
        int totalH = state[0] + state[1] + state[2] + state[3] + state[4];
        double cx = endX - state[4] - state[3] - state[2] / 2.0;
        double cy = crossCheckVertical(bin, w, h, y, (int) cx, state[2], totalH);
        if (Double.isNaN(cy)) return;
        cx = crossCheckHorizontal(bin, w, h, (int) cx, (int) cy, state[2], totalH);
        if (Double.isNaN(cx)) return;
        if (!crossCheckDiagonal(bin, w, h, (int) cy, (int) cx, state[2], totalH)) return;
        double ms = totalH / 7.0;
        for (Finder f : found) {
            if (f.matches(cx, cy, ms)) {
                f.combine(cx, cy, ms);
                return;
            }
        }
        found.add(new Finder(cx, cy, ms));
    }

    private static double crossCheckVertical(boolean[] bin, int w, int h, int startY, int cx, int maxCount, int origTotal) {
        if (cx < 0 || cx >= w) return Double.NaN;
        int[] c = new int[5];
        int y = startY;
        while (y >= 0 && bin[y * w + cx]) { c[2]++; y--; }
        if (y < 0) return Double.NaN;
        while (y >= 0 && !bin[y * w + cx] && c[1] <= maxCount) { c[1]++; y--; }
        if (y < 0 || c[1] > maxCount) return Double.NaN;
        while (y >= 0 && bin[y * w + cx] && c[0] <= maxCount) { c[0]++; y--; }
        if (c[0] > maxCount) return Double.NaN;

        y = startY + 1;
        while (y < h && bin[y * w + cx]) { c[2]++; y++; }
        if (y == h) return Double.NaN;
        while (y < h && !bin[y * w + cx] && c[3] < maxCount) { c[3]++; y++; }
        if (y == h || c[3] >= maxCount) return Double.NaN;
        while (y < h && bin[y * w + cx] && c[4] < maxCount) { c[4]++; y++; }
        if (c[4] >= maxCount) return Double.NaN;

        int total = c[0] + c[1] + c[2] + c[3] + c[4];
        if (5 * Math.abs(total - origTotal) >= 2 * origTotal) return Double.NaN;
        return foundPatternCross(c) ? (y - c[4] - c[3] - c[2] / 2.0) : Double.NaN;
    }

    private static double crossCheckHorizontal(boolean[] bin, int w, int h, int startX, int cy, int maxCount, int origTotal) {
        if (cy < 0 || cy >= h) return Double.NaN;
        int[] c = new int[5];
        int row = cy * w;
        int x = startX;
        while (x >= 0 && bin[row + x]) { c[2]++; x--; }
        if (x < 0) return Double.NaN;
        while (x >= 0 && !bin[row + x] && c[1] <= maxCount) { c[1]++; x--; }
        if (x < 0 || c[1] > maxCount) return Double.NaN;
        while (x >= 0 && bin[row + x] && c[0] <= maxCount) { c[0]++; x--; }
        if (c[0] > maxCount) return Double.NaN;

        x = startX + 1;
        while (x < w && bin[row + x]) { c[2]++; x++; }
        if (x == w) return Double.NaN;
        while (x < w && !bin[row + x] && c[3] < maxCount) { c[3]++; x++; }
        if (x == w || c[3] >= maxCount) return Double.NaN;
        while (x < w && bin[row + x] && c[4] < maxCount) { c[4]++; x++; }
        if (c[4] >= maxCount) return Double.NaN;

        int total = c[0] + c[1] + c[2] + c[3] + c[4];
        if (5 * Math.abs(total - origTotal) >= 2 * origTotal) return Double.NaN;
        return foundPatternCross(c) ? (x - c[4] - c[3] - c[2] / 2.0) : Double.NaN;
    }

    private static boolean crossCheckDiagonal(boolean[] bin, int w, int h, int cy, int cx, int maxCount, int origTotal) {
        int[] c = new int[5];
        int i = 0;
        while (cy >= i && cx >= i && bin[(cy - i) * w + (cx - i)]) { c[2]++; i++; }
        if (cy < i || cx < i) return false;
        while (cy >= i && cx >= i && !bin[(cy - i) * w + (cx - i)] && c[1] <= maxCount) { c[1]++; i++; }
        if (cy < i || cx < i || c[1] > maxCount) return false;
        while (cy >= i && cx >= i && bin[(cy - i) * w + (cx - i)] && c[0] <= maxCount) { c[0]++; i++; }
        if (c[0] > maxCount) return false;

        i = 1;
        while (cy + i < h && cx + i < w && bin[(cy + i) * w + (cx + i)]) { c[2]++; i++; }
        if (cy + i >= h || cx + i >= w) return false;
        while (cy + i < h && cx + i < w && !bin[(cy + i) * w + (cx + i)] && c[3] < maxCount) { c[3]++; i++; }
        if (cy + i >= h || cx + i >= w || c[3] >= maxCount) return false;
        while (cy + i < h && cx + i < w && bin[(cy + i) * w + (cx + i)] && c[4] < maxCount) { c[4]++; i++; }
        if (c[4] >= maxCount) return false;

        int total = c[0] + c[1] + c[2] + c[3] + c[4];
        if (Math.abs(total - origTotal) > origTotal) return false;
        return foundPatternCross(c);
    }

    private static double dist(Finder a, Finder b) {
        return Math.hypot(a.x - b.x, a.y - b.y);
    }

    // Returns { topLeft, topRight, bottomLeft }
    private static Finder[] orderFinders(Finder p0, Finder p1, Finder p2) {
        double d01 = dist(p0, p1), d12 = dist(p1, p2), d02 = dist(p0, p2);
        Finder tl, a, b;
        if (d12 >= d01 && d12 >= d02) { tl = p0; a = p1; b = p2; }
        else if (d02 >= d01 && d02 >= d12) { tl = p1; a = p0; b = p2; }
        else { tl = p2; a = p0; b = p1; }
        // Cross product (a - tl) x (b - tl) in screen coords (y down):
        // if a = TR (+x,0) and b = BL (0,+y), cross = (+x)(+y) > 0.
        double cross = (a.x - tl.x) * (b.y - tl.y) - (a.y - tl.y) * (b.x - tl.x);
        if (cross < 0) return new Finder[] { tl, b, a };
        return new Finder[] { tl, a, b };
    }

    private static String tryDecodeTriple(boolean[] bin, int w, int h, Finder tl, Finder tr, Finder bl) {
        double modSize = (tl.modSize + tr.modSize + bl.modSize) / 3.0;
        if (modSize < 1.0) return null;

        double distTop = dist(tl, tr);
        double distLeft = dist(tl, bl);
        int estDim = (int) Math.round(((distTop + distLeft) / (2.0 * modSize)) + 7.0);
        int baseDim = ((estDim - 17 + 2) / 4) * 4 + 17;

        // Try baseDim and +/- 4 neighbor versions in case of strong perspective foreshortening
        int[] dims = { baseDim, baseDim - 4, baseDim + 4 };
        for (int dim : dims) {
            int version = (dim - 17) / 4;
            if (version < 1 || version > MAX_VERSION) continue;

            double brX = tr.x - tl.x + bl.x;
            double brY = tr.y - tl.y + bl.y;
            double src4X = dim - 3.5;
            double src4Y = dim - 3.5;

            if (version >= 2) {
                double estAlignX = tl.x + (tr.x - tl.x + bl.x - tl.x) * ((dim - 10.0) / (dim - 7.0));
                double estAlignY = tl.y + (tr.y - tl.y + bl.y - tl.y) * ((dim - 10.0) / (dim - 7.0));
                double[] align = findAlignmentPattern(bin, w, h, estAlignX, estAlignY, modSize);
                if (align != null) {
                    String s = sampleAndDecode(bin, w, h, dim, tl, tr, bl, align[0], align[1], dim - 6.5, dim - 6.5);
                    if (s != null) return s;
                }
            }
            // Fallback (and V1): affine 4th corner
            String s = sampleAndDecode(bin, w, h, dim, tl, tr, bl, brX, brY, src4X, src4Y);
            if (s != null) return s;
        }
        return null;
    }

    private static double[] findAlignmentPattern(boolean[] bin, int w, int h, double estX, double estY, double modSize) {
        int rad = (int) Math.ceil(modSize * 6.5);
        int x0 = Math.max(0, (int) Math.floor(estX - rad));
        int x1 = Math.min(w - 1, (int) Math.ceil(estX + rad));
        int y0 = Math.max(0, (int) Math.floor(estY - rad));
        int y1 = Math.min(h - 1, (int) Math.ceil(estY + rad));

        double bestDist = Double.MAX_VALUE;
        double[] best = null;
        // Center row of 5x5 alignment pattern is B W B W B; match inner W:B:W (state[0]=W, state[1]=B center, state[2]=W)
        int[] state = new int[3];
        for (int y = y0; y <= y1; y++) {
            Arrays.fill(state, 0);
            int cur = 0;
            int row = y * w;
            for (int x = x0; x <= x1; x++) {
                if (!bin[row + x]) { // white
                    if (cur == 1) cur = 2;
                    state[cur]++;
                } else { // black
                    if (cur == 0) {
                        if (state[0] > 0) { cur = 1; state[1] = 1; }
                    } else if (cur == 1) {
                        state[1]++;
                    } else {
                        if (foundAlignCross(state, modSize)) {
                            double cx = x - state[2] - state[1] / 2.0;
                            double cy = alignCrossVertical(bin, w, h, y, (int) Math.round(cx), modSize);
                            if (!Double.isNaN(cy)) {
                                double d = Math.hypot(cx - estX, cy - estY);
                                if (d < bestDist) {
                                    bestDist = d;
                                    best = new double[] { cx, cy };
                                }
                            }
                        }
                        state[0] = state[2];
                        state[1] = 1;
                        state[2] = 0;
                        cur = 1;
                    }
                }
            }
        }
        return best;
    }

    private static boolean foundAlignCross(int[] s, double modSize) {
        double maxDiff = modSize * 0.7;
        return s[0] > 0 && s[1] > 0 && s[2] > 0
            && Math.abs(s[0] - modSize) < maxDiff
            && Math.abs(s[1] - modSize) < maxDiff
            && Math.abs(s[2] - modSize) < maxDiff;
    }

    private static double alignCrossVertical(boolean[] bin, int w, int h, int sy, int cx, double modSize) {
        if (cx < 0 || cx >= w || !bin[sy * w + cx]) return Double.NaN;
        int maxC = (int) Math.ceil(modSize * 2.5);
        int[] s = new int[3]; // s[0]=W above, s[1]=B center, s[2]=W below
        int y = sy;
        while (y >= 0 && bin[y * w + cx] && s[1] <= maxC) { s[1]++; y--; }
        if (y < 0 || s[1] > maxC) return Double.NaN;
        while (y >= 0 && !bin[y * w + cx] && s[0] <= maxC) { s[0]++; y--; }
        if (s[0] > maxC) return Double.NaN;

        y = sy + 1;
        while (y < h && bin[y * w + cx] && s[1] <= maxC) { s[1]++; y++; }
        if (y == h || s[1] > maxC) return Double.NaN;
        while (y < h && !bin[y * w + cx] && s[2] <= maxC) { s[2]++; y++; }
        if (s[2] > maxC) return Double.NaN;
        return foundAlignCross(s, modSize) ? (y - s[2] - s[1] / 2.0) : Double.NaN;
    }

    private static String sampleAndDecode(boolean[] bin, int w, int h, int dim,
                                          Finder tl, Finder tr, Finder bl,
                                          double p4x, double p4y, double s4x, double s4y) {
        double[] H = quadToQuad(
                3.5, 3.5, dim - 3.5, 3.5, s4x, s4y, 3.5, dim - 3.5,
                tl.x, tl.y, tr.x, tr.y, p4x, p4y, bl.x, bl.y);
        if (H == null) return null;

        boolean[] grid = new boolean[dim * dim];
        for (int my = 0; my < dim; my++) {
            double y = my + 0.5;
            for (int mx = 0; mx < dim; mx++) {
                double x = mx + 0.5;
                double denom = H[6] * x + H[7] * y + H[8];
                if (Math.abs(denom) < 1e-9) return null;
                int px = (int) Math.round((H[0] * x + H[1] * y + H[2]) / denom);
                int py = (int) Math.round((H[3] * x + H[4] * y + H[5]) / denom);
                if (px >= 0 && px < w && py >= 0 && py < h) {
                    grid[my * dim + mx] = bin[py * w + px];
                }
            }
        }
        String res = decodeGrid(grid, dim);
        if (res != null) return res;

        // Also try mirror reflection in case front camera preview was mirrored
        boolean[] mirrored = new boolean[dim * dim];
        for (int my = 0; my < dim; my++) {
            for (int mx = 0; mx < dim; mx++) {
                mirrored[my * dim + mx] = grid[mx * dim + my];
            }
        }
        return decodeGrid(mirrored, dim);
    }

    static String decodeGrid(boolean[] grid, int dim) {
        if (dim < 21 || ((dim - 17) & 3) != 0) return null;
        int version = (dim - 17) / 4;
        if (version < 1 || version > MAX_VERSION) return null;

        // Verify version info for V7+
        if (version >= 7) {
            int v1 = 0, v2 = 0;
            for (int i = 17; i >= 0; i--) {
                int a = dim - 11 + (i % 3);
                int b = i / 3;
                v1 = (v1 << 1) | (grid[b * dim + a] ? 1 : 0);
                v2 = (v2 << 1) | (grid[a * dim + b] ? 1 : 0);
            }
            int dv = decodeVersionBits(v1, v2);
            if (dv > 0 && dv != version) return null;
        }

        // Read both 15-bit format info copies
        int f1 = 0;
        for (int i = 0; i <= 5; i++) f1 = (f1 << 1) | (grid[8 * dim + i] ? 1 : 0);
        f1 = (f1 << 1) | (grid[8 * dim + 7] ? 1 : 0);
        f1 = (f1 << 1) | (grid[8 * dim + 8] ? 1 : 0);
        f1 = (f1 << 1) | (grid[7 * dim + 8] ? 1 : 0);
        for (int i = 5; i >= 0; i--) f1 = (f1 << 1) | (grid[i * dim + 8] ? 1 : 0);

        int f2 = 0;
        for (int i = 0; i < 7; i++) f2 = (f2 << 1) | (grid[(dim - 1 - i) * dim + 8] ? 1 : 0);
        for (int i = 0; i < 8; i++) f2 = (f2 << 1) | (grid[8 * dim + (dim - 8 + i)] ? 1 : 0);

        int fmtData = decodeFormatBits(f1, f2);
        if (fmtData < 0) return null;
        int ecLevel = FORMAT_BITS_TO_EC[(fmtData >>> 3) & 3];
        int mask = fmtData & 7;

        boolean[] isFunc = new boolean[dim * dim];
        boolean[] dummy = new boolean[dim * dim];
        drawFunctionPatterns(version, dim, dummy, isFunc);

        int[] spec = RS_TABLE[version][ecLevel];
        int ecPerBlock = spec[0];
        int g1Blocks = spec[1], g1Data = spec[2];
        int g2Blocks = spec[3], g2Data = spec[4];
        int numBlocks = g1Blocks + g2Blocks;
        int totalCodewords = g1Blocks * (g1Data + ecPerBlock) + g2Blocks * (g2Data + ecPerBlock);

        // Extract raw codewords in ISO zigzag scan order with unmasking
        byte[] raw = new byte[totalCodewords];
        int cwIdx = 0;
        int curByte = 0;
        int bitsInByte = 0;
        boolean upward = true;
        for (int right = dim - 1; right >= 1; right -= 2) {
            if (right == 6) right = 5;
            for (int step = 0; step < dim; step++) {
                int y = upward ? (dim - 1 - step) : step;
                for (int j = 0; j < 2; j++) {
                    int x = right - j;
                    if (!isFunc[y * dim + x]) {
                        boolean bit = grid[y * dim + x] ^ maskBit(mask, x, y);
                        curByte = (curByte << 1) | (bit ? 1 : 0);
                        bitsInByte++;
                        if (bitsInByte == 8) {
                            if (cwIdx < totalCodewords) raw[cwIdx++] = (byte) curByte;
                            curByte = 0;
                            bitsInByte = 0;
                        }
                    }
                }
            }
            upward = !upward;
        }
        if (cwIdx < totalCodewords) return null;

        // De-interleave blocks and run GF(256) Reed-Solomon error correction
        int[][] blocks = new int[numBlocks][];
        int[] dataLens = new int[numBlocks];
        for (int b = 0; b < numBlocks; b++) {
            dataLens[b] = (b < g1Blocks) ? g1Data : g2Data;
            blocks[b] = new int[dataLens[b] + ecPerBlock];
        }
        int pos = 0;
        int maxDataLen = Math.max(g1Data, g2Data);
        for (int i = 0; i < maxDataLen; i++) {
            for (int b = 0; b < numBlocks; b++) {
                if (i < dataLens[b]) blocks[b][i] = raw[pos++] & 0xff;
            }
        }
        for (int i = 0; i < ecPerBlock; i++) {
            for (int b = 0; b < numBlocks; b++) {
                blocks[b][dataLens[b] + i] = raw[pos++] & 0xff;
            }
        }

        int totalData = g1Blocks * g1Data + g2Blocks * g2Data;
        byte[] corrected = new byte[totalData];
        int outPos = 0;
        for (int b = 0; b < numBlocks; b++) {
            if (!rsCorrect(blocks[b], ecPerBlock)) return null;
            for (int i = 0; i < dataLens[b]; i++) {
                corrected[outPos++] = (byte) blocks[b][i];
            }
        }
        return parseDataBitstream(corrected, version);
    }

    private static int decodeFormatBits(int f1, int f2) {
        int bestData = -1;
        int bestDist = 4; // Max tolerable Hamming distance = 3
        for (int d = 0; d < 32; d++) {
            int target = VALID_FORMATS[d];
            if (target == f1 || target == f2) return d;
            int d1 = Integer.bitCount(f1 ^ target);
            if (d1 < bestDist) { bestDist = d1; bestData = d; }
            int d2 = Integer.bitCount(f2 ^ target);
            if (d2 < bestDist) { bestDist = d2; bestData = d; }
        }
        return bestData;
    }

    private static int decodeVersionBits(int v1, int v2) {
        int bestV = -1;
        int bestDist = 4;
        for (int v = 7; v <= MAX_VERSION; v++) {
            int target = VALID_VERSIONS[v];
            if (target == v1 || target == v2) return v;
            int d1 = Integer.bitCount(v1 ^ target);
            if (d1 < bestDist) { bestDist = d1; bestV = v; }
            int d2 = Integer.bitCount(v2 ^ target);
            if (d2 < bestDist) { bestDist = d2; bestV = v; }
        }
        return bestV;
    }

    private static String parseDataBitstream(byte[] data, int version) {
        BitReader br = new BitReader(data);
        StringBuilder sb = new StringBuilder();
        Charset charset = StandardCharsets.UTF_8;
        while (br.available() >= 4) {
            int mode = br.readBits(4);
            if (mode == 0) break; // Terminator
            if (mode == 0x05 || mode == 0x09) continue; // FNC1
            if (mode == 0x07) { // ECI
                if (br.available() < 8) return null;
                int b1 = br.readBits(8);
                int eci;
                if ((b1 & 0x80) == 0) {
                    eci = b1 & 0x7f;
                } else if ((b1 & 0xc0) == 0x80) {
                    if (br.available() < 8) return null;
                    eci = ((b1 & 0x3f) << 8) | br.readBits(8);
                } else {
                    if (br.available() < 16) return null;
                    eci = ((b1 & 0x1f) << 16) | br.readBits(16);
                }
                if (eci == 26) charset = StandardCharsets.UTF_8;
                else if (eci == 3) charset = StandardCharsets.ISO_8859_1;
                continue;
            }
            if (mode == 0x01) { // Numeric
                int countBits = version < 10 ? 10 : 12;
                if (br.available() < countBits) return null;
                int count = br.readBits(countBits);
                while (count >= 3) {
                    if (br.available() < 10) return null;
                    int val = br.readBits(10);
                    if (val >= 1000) return null;
                    sb.append((char) ('0' + val / 100));
                    sb.append((char) ('0' + (val / 10) % 10));
                    sb.append((char) ('0' + val % 10));
                    count -= 3;
                }
                if (count == 2) {
                    if (br.available() < 7) return null;
                    int val = br.readBits(7);
                    if (val >= 100) return null;
                    sb.append((char) ('0' + val / 10));
                    sb.append((char) ('0' + val % 10));
                } else if (count == 1) {
                    if (br.available() < 4) return null;
                    int val = br.readBits(4);
                    if (val >= 10) return null;
                    sb.append((char) ('0' + val));
                }
            } else if (mode == 0x02) { // Alphanumeric
                int countBits = version < 10 ? 9 : 11;
                if (br.available() < countBits) return null;
                int count = br.readBits(countBits);
                while (count >= 2) {
                    if (br.available() < 11) return null;
                    int val = br.readBits(11);
                    if (val >= 45 * 45) return null;
                    sb.append(ALPHANUMERIC_TABLE.charAt(val / 45));
                    sb.append(ALPHANUMERIC_TABLE.charAt(val % 45));
                    count -= 2;
                }
                if (count == 1) {
                    if (br.available() < 6) return null;
                    int val = br.readBits(6);
                    if (val >= 45) return null;
                    sb.append(ALPHANUMERIC_TABLE.charAt(val));
                }
            } else if (mode == 0x04) { // Byte
                int countBits = version < 10 ? 8 : 16;
                if (br.available() < countBits) return null;
                int count = br.readBits(countBits);
                if (br.available() < count * 8) return null;
                byte[] buf = new byte[count];
                for (int i = 0; i < count; i++) buf[i] = (byte) br.readBits(8);
                sb.append(new String(buf, charset));
            } else {
                return null; // Unsupported mode (e.g., Kanji / Structured Append)
            }
        }
        return sb.length() > 0 ? sb.toString() : null;
    }

    // ========================== GF(256) REED-SOLOMON ==========================

    private static int gfMul(int a, int b) {
        if (a == 0 || b == 0) return 0;
        return GF_EXP[GF_LOG[a] + GF_LOG[b]];
    }

    private static int gfInv(int a) {
        if (a == 0) throw new ArithmeticException("GF(256) zero inverse");
        return GF_EXP[255 - GF_LOG[a]];
    }

    private static int[] rsGeneratorPoly(int degree) {
        int[] poly = new int[] { 1 };
        for (int i = 0; i < degree; i++) {
            int[] next = new int[poly.length + 1];
            int factor = GF_EXP[i];
            for (int j = 0; j < poly.length; j++) {
                next[j] ^= poly[j];
                next[j + 1] ^= gfMul(poly[j], factor);
            }
            poly = next;
        }
        return poly;
    }

    private static byte[] rsComputeRemainder(byte[] data, int[] gen, int ecLen) {
        int[] rem = new int[ecLen];
        for (byte b : data) {
            int factor = (b & 0xff) ^ rem[0];
            System.arraycopy(rem, 1, rem, 0, ecLen - 1);
            rem[ecLen - 1] = 0;
            for (int j = 0; j < ecLen; j++) {
                rem[j] ^= gfMul(gen[j + 1], factor);
            }
        }
        byte[] out = new byte[ecLen];
        for (int i = 0; i < ecLen; i++) out[i] = (byte) rem[i];
        return out;
    }

    /**
     * In-place Reed-Solomon error correction (Berlekamp-Massey + Chien search + Forney).
     * Codeword is ordered highest-degree first: cw[0]*x^(n-1) + ... + cw[n-1].
     */
    private static boolean rsCorrect(int[] cw, int ecLen) {
        int n = cw.length;
        int[] synd = new int[ecLen];
        boolean hasError = false;
        for (int i = 0; i < ecLen; i++) {
            int eval = 0;
            int alpha = GF_EXP[i];
            for (int c : cw) eval = gfMul(eval, alpha) ^ c;
            synd[i] = eval;
            if (eval != 0) hasError = true;
        }
        if (!hasError) return true;

        // Berlekamp-Massey algorithm to find error locator polynomial C(x)
        int[] C = new int[ecLen + 1];
        int[] B = new int[ecLen + 1];
        C[0] = 1;
        B[0] = 1;
        int L = 0, m = 1, b = 1;
        for (int r = 0; r < ecLen; r++) {
            int d = synd[r];
            for (int i = 1; i <= L; i++) d ^= gfMul(C[i], synd[r - i]);
            if (d == 0) {
                m++;
            } else {
                int[] T = C.clone();
                int coef = gfMul(d, gfInv(b));
                for (int i = 0; i + m <= ecLen; i++) {
                    if (B[i] != 0) C[i + m] ^= gfMul(coef, B[i]);
                }
                if (2 * L <= r) {
                    L = r + 1 - L;
                    B = T;
                    b = d;
                    m = 1;
                } else {
                    m++;
                }
            }
        }
        if (L == 0 || L * 2 > ecLen) return false;

        // Chien search: find roots X_k^-1 of C(x) = 1 + C[1]x + ... + C[L]x^L
        int[] errPos = new int[L];
        int[] errXInv = new int[L];
        int found = 0;
        for (int p = 0; p < n; p++) {
            // Position p corresponds to degree (n - 1 - p), X = alpha^(n - 1 - p), X^-1 = alpha^(255 - (n - 1 - p))
            int deg = n - 1 - p;
            int xInv = GF_EXP[(255 - (deg % 255)) % 255];
            int eval = C[0];
            int pow = xInv;
            for (int i = 1; i <= L; i++) {
                eval ^= gfMul(C[i], pow);
                pow = gfMul(pow, xInv);
            }
            if (eval == 0) {
                if (found >= L) return false;
                errPos[found] = p;
                errXInv[found] = xInv;
                found++;
            }
        }
        if (found != L) return false;

        // Error evaluator polynomial Omega(x) = (S(x) * C(x)) mod x^ecLen
        int[] omega = new int[L];
        for (int i = 0; i < L; i++) {
            int sum = 0;
            for (int j = 0; j <= i; j++) {
                sum ^= gfMul(synd[i - j], C[j]);
            }
            omega[i] = sum;
        }

        // Forney algorithm: e_k = X_k * Omega(X_k^-1) / C'(X_k^-1) (since first root is alpha^0 = 1)
        for (int k = 0; k < L; k++) {
            int xInv = errXInv[k];
            int x = gfInv(xInv);
            int num = 0;
            int pow = 1;
            for (int i = 0; i < L; i++) {
                num ^= gfMul(omega[i], pow);
                pow = gfMul(pow, xInv);
            }
            // Formal derivative of C(x) in GF(2^8): odd-indexed terms only (C[1] + C[3]x^2 + ...)
            int den = 0;
            int xInv2 = gfMul(xInv, xInv);
            int pow2 = 1;
            for (int i = 1; i <= L; i += 2) {
                den ^= gfMul(C[i], pow2);
                pow2 = gfMul(pow2, xInv2);
            }
            if (den == 0) return false;
            int mag = gfMul(x, gfMul(num, gfInv(den)));
            cw[errPos[k]] ^= mag;
        }

        // Verify all syndromes are now zero
        for (int i = 0; i < ecLen; i++) {
            int eval = 0;
            int alpha = GF_EXP[i];
            for (int c : cw) eval = gfMul(eval, alpha) ^ c;
            if (eval != 0) return false;
        }
        return true;
    }

    // ========================== PERSPECTIVE HOMOGRAPHY ==========================

    private static double[] squareToQuad(double x0, double y0, double x1, double y1,
                                         double x2, double y2, double x3, double y3) {
        double dx3 = x0 - x1 + x2 - x3;
        double dy3 = y0 - y1 + y2 - y3;
        if (Math.abs(dx3) < 1e-9 && Math.abs(dy3) < 1e-9) {
            return new double[] {
                x1 - x0, x2 - x1, x0,
                y1 - y0, y2 - y1, y0,
                0.0,     0.0,     1.0
            };
        }
        double dx1 = x1 - x2;
        double dx2 = x3 - x2;
        double dy1 = y1 - y2;
        double dy2 = y3 - y2;
        double denom = dx1 * dy2 - dx2 * dy1;
        if (Math.abs(denom) < 1e-9) return null;
        double a13 = (dx3 * dy2 - dx2 * dy3) / denom;
        double a23 = (dx1 * dy3 - dx3 * dy1) / denom;
        return new double[] {
            x1 - x0 + a13 * x1, x3 - x0 + a23 * x3, x0,
            y1 - y0 + a13 * y1, y3 - y0 + a23 * y3, y0,
            a13,                a23,                1.0
        };
    }

    private static double[] adjoint3(double[] m) {
        return new double[] {
            m[4] * m[8] - m[5] * m[7], m[2] * m[7] - m[1] * m[8], m[1] * m[5] - m[2] * m[4],
            m[5] * m[6] - m[3] * m[8], m[0] * m[8] - m[2] * m[6], m[2] * m[3] - m[0] * m[5],
            m[3] * m[7] - m[4] * m[6], m[1] * m[6] - m[0] * m[7], m[0] * m[4] - m[1] * m[3]
        };
    }

    private static double[] mul3(double[] a, double[] b) {
        double[] c = new double[9];
        for (int r = 0; r < 3; r++) {
            for (int col = 0; col < 3; col++) {
                c[r * 3 + col] = a[r * 3] * b[col]
                        + a[r * 3 + 1] * b[3 + col]
                        + a[r * 3 + 2] * b[6 + col];
            }
        }
        return c;
    }

    private static double[] quadToQuad(double x0, double y0, double x1, double y1,
                                       double x2, double y2, double x3, double y3,
                                       double u0, double v0, double u1, double v1,
                                       double u2, double v2, double u3, double v3) {
        double[] q2s = squareToQuad(x0, y0, x1, y1, x2, y2, x3, y3);
        double[] s2d = squareToQuad(u0, v0, u1, v1, u2, v2, u3, v3);
        if (q2s == null || s2d == null) return null;
        return mul3(s2d, adjoint3(q2s));
    }

    // ========================== BIT HELPERS ==========================

    private static final class BitWriter {
        final byte[] out;
        int bitLen = 0;

        BitWriter(byte[] out) { this.out = out; }

        void appendBits(int value, int count) {
            for (int i = count - 1; i >= 0; i--) {
                if (((value >>> i) & 1) != 0) {
                    out[bitLen >>> 3] |= (byte) (1 << (7 - (bitLen & 7)));
                }
                bitLen++;
            }
        }
    }

    private static final class BitReader {
        final byte[] data;
        int bitPos = 0;

        BitReader(byte[] data) { this.data = data; }

        int available() { return data.length * 8 - bitPos; }

        int readBits(int count) {
            int val = 0;
            for (int i = 0; i < count; i++) {
                int b = (data[bitPos >>> 3] >>> (7 - (bitPos & 7))) & 1;
                val = (val << 1) | b;
                bitPos++;
            }
            return val;
        }
    }
}
