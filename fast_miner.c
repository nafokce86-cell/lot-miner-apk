#include <arm_neon.h>

typedef unsigned char uint8_t;
typedef unsigned int uint32_t;
typedef unsigned long uint64_t;

static void my_memcpy(void *dst, const void *src, uint32_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (uint32_t i = 0; i < n; i++) d[i] = s[i];
}
#define memcpy my_memcpy

static const uint32_t K[64] = {
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
};

#define R4(s0, s1, w, ki) do { \
    uint32x4_t kv = vld1q_u32(&K[ki]); \
    uint32x4_t t = vaddq_u32(w, kv); \
    uint32x4_t o = s0; \
    s0 = vsha256hq_u32(s0, s1, t); \
    s1 = vsha256h2q_u32(s1, o, t); \
} while (0)

#define M4(w0, w1, w2, w3) do { \
    w0 = vsha256su0q_u32(w0, w1); \
    w0 = vsha256su1q_u32(w0, w2, w3); \
} while (0)

static inline uint32_t bswap32(uint32_t x) {
    return ((x & 0xff000000u) >> 24) | ((x & 0x00ff0000u) >> 8) |
           ((x & 0x0000ff00u) << 8)  | ((x & 0x000000ffu) << 24);
}

static inline void sha256_hw(uint32_t st[8], const uint32_t blk[16]) {
    uint32x4_t s0 = vld1q_u32(&st[0]), s1 = vld1q_u32(&st[4]);
    uint32x4_t i0 = s0, i1 = s1;
    uint32x4_t w0 = vld1q_u32(&blk[0]), w1 = vld1q_u32(&blk[4]);
    uint32x4_t w2 = vld1q_u32(&blk[8]), w3 = vld1q_u32(&blk[12]);

    R4(s0, s1, w0, 0);  R4(s0, s1, w1, 4);  R4(s0, s1, w2, 8);  R4(s0, s1, w3, 12);
    M4(w0, w1, w2, w3); R4(s0, s1, w0, 16); M4(w1, w2, w3, w0); R4(s0, s1, w1, 20);
    M4(w2, w3, w0, w1); R4(s0, s1, w2, 24); M4(w3, w0, w1, w2); R4(s0, s1, w3, 28);
    M4(w0, w1, w2, w3); R4(s0, s1, w0, 32); M4(w1, w2, w3, w0); R4(s0, s1, w1, 36);
    M4(w2, w3, w0, w1); R4(s0, s1, w2, 40); M4(w3, w0, w1, w2); R4(s0, s1, w3, 44);
    M4(w0, w1, w2, w3); R4(s0, s1, w0, 48); M4(w1, w2, w3, w0); R4(s0, s1, w1, 52);
    M4(w2, w3, w0, w1); R4(s0, s1, w2, 56); M4(w3, w0, w1, w2); R4(s0, s1, w3, 60);

    vst1q_u32(&st[0], vaddq_u32(s0, i0));
    vst1q_u32(&st[4], vaddq_u32(s1, i1));
}

static inline int sha256_pass2_check(uint32x4_t w0, uint32x4_t w1, uint32x4_t c_w2, uint32x4_t c_w3, uint64_t target_hi64) {
    uint32x4_t s0 = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au};
    uint32x4_t s1 = {0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    uint32x4_t w2 = c_w2;
    uint32x4_t w3 = c_w3;

    R4(s0, s1, w0, 0);  R4(s0, s1, w1, 4);  R4(s0, s1, w2, 8);  R4(s0, s1, w3, 12);
    M4(w0, w1, w2, w3); R4(s0, s1, w0, 16); M4(w1, w2, w3, w0); R4(s0, s1, w1, 20);
    M4(w2, w3, w0, w1); R4(s0, s1, w2, 24); M4(w3, w0, w1, w2); R4(s0, s1, w3, 28);
    M4(w0, w1, w2, w3); R4(s0, s1, w0, 32); M4(w1, w2, w3, w0); R4(s0, s1, w1, 36);
    M4(w2, w3, w0, w1); R4(s0, s1, w2, 40); M4(w3, w0, w1, w2); R4(s0, s1, w3, 44);
    M4(w0, w1, w2, w3); R4(s0, s1, w0, 48); M4(w1, w2, w3, w0); R4(s0, s1, w1, 52);
    M4(w2, w3, w0, w1); R4(s0, s1, w2, 56); M4(w3, w0, w1, w2); R4(s0, s1, w3, 60);

    uint32_t hi32 = bswap32(vgetq_lane_u32(s1, 3) + 0x5be0cd19u);
    uint32_t lo32 = bswap32(vgetq_lane_u32(s1, 2) + 0x1f83d9abu);
    uint64_t h64 = ((uint64_t)hi32 << 32) | (uint64_t)lo32;
    return (h64 <= target_hi64);
}

uint32_t mine_batch(const uint8_t header76[76], uint32_t start_nonce, uint32_t count, uint64_t target_hi64, uint32_t *found_nonce) {
    uint32_t mid[8] = {
        0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
        0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u
    };
    uint32_t b1[16];
    for (int i = 0; i < 16; i++) {
        uint32_t v;
        memcpy(&v, header76 + i * 4, 4);
        b1[i] = bswap32(v);
    }
    sha256_hw(mid, b1);

    uint32_t t0 = 0, t1 = 0, t2 = 0;
    memcpy(&t0, header76 + 64, 4); t0 = bswap32(t0);
    memcpy(&t1, header76 + 68, 4); t1 = bswap32(t1);
    memcpy(&t2, header76 + 72, 4); t2 = bswap32(t2);

    uint32_t blkA[16] = {t0, t1, t2, 0, 0x80000000u, 0,0,0, 0,0,0,0, 0,0,0, 640u};
    uint32_t blkB[16] = {t0, t1, t2, 0, 0x80000000u, 0,0,0, 0,0,0,0, 0,0,0, 640u};
    uint32_t blkC[16] = {t0, t1, t2, 0, 0x80000000u, 0,0,0, 0,0,0,0, 0,0,0, 640u};
    uint32_t blkD[16] = {t0, t1, t2, 0, 0x80000000u, 0,0,0, 0,0,0,0, 0,0,0, 640u};

    const uint32x4_t c_w2 = {0x80000000u, 0u, 0u, 0u};
    const uint32x4_t c_w3 = {0u, 0u, 0u, 256u};
    const uint32x4_t m0 = vld1q_u32(&mid[0]);
    const uint32x4_t m1 = vld1q_u32(&mid[4]);

    uint32_t i = 0;
    for (; i + 4 <= count; i += 4) {
        uint32_t n0 = start_nonce + i;
        uint32_t n1 = n0 + 1u;
        uint32_t n2 = n0 + 2u;
        uint32_t n3 = n0 + 3u;

        uint32_t sA[8], sB[8], sC[8], sD[8];
        vst1q_u32(&sA[0], m0); vst1q_u32(&sA[4], m1);
        vst1q_u32(&sB[0], m0); vst1q_u32(&sB[4], m1);
        vst1q_u32(&sC[0], m0); vst1q_u32(&sC[4], m1);
        vst1q_u32(&sD[0], m0); vst1q_u32(&sD[4], m1);

        blkA[3] = bswap32(n0); blkB[3] = bswap32(n1);
        blkC[3] = bswap32(n2); blkD[3] = bswap32(n3);

        sha256_hw(sA, blkA); sha256_hw(sB, blkB);
        sha256_hw(sC, blkC); sha256_hw(sD, blkD);

        if (sha256_pass2_check(vld1q_u32(&sA[0]), vld1q_u32(&sA[4]), c_w2, c_w3, target_hi64)) { *found_nonce = n0; return i + 1; }
        if (sha256_pass2_check(vld1q_u32(&sB[0]), vld1q_u32(&sB[4]), c_w2, c_w3, target_hi64)) { *found_nonce = n1; return i + 2; }
        if (sha256_pass2_check(vld1q_u32(&sC[0]), vld1q_u32(&sC[4]), c_w2, c_w3, target_hi64)) { *found_nonce = n2; return i + 3; }
        if (sha256_pass2_check(vld1q_u32(&sD[0]), vld1q_u32(&sD[4]), c_w2, c_w3, target_hi64)) { *found_nonce = n3; return i + 4; }
    }
    for (; i < count; i++) {
        uint32_t n0 = start_nonce + i;
        uint32_t sA[8];
        vst1q_u32(&sA[0], m0); vst1q_u32(&sA[4], m1);
        blkA[3] = bswap32(n0);
        sha256_hw(sA, blkA);
        if (sha256_pass2_check(vld1q_u32(&sA[0]), vld1q_u32(&sA[4]), c_w2, c_w3, target_hi64)) { *found_nonce = n0; return i + 1; }
    }
    return 0;
}
