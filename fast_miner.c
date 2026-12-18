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

#define SHA256_ROUND_4(s0, s1, w, k_idx) do { \
    uint32x4_t kv = vld1q_u32(&K[k_idx]); \
    uint32x4_t t = vaddq_u32(w, kv); \
    uint32x4_t s0_orig = s0; \
    s0 = vsha256hq_u32(s0, s1, t); \
    s1 = vsha256h2q_u32(s1, s0_orig, t); \
} while (0)

#define SHA256_MSG_4(w0, w1, w2, w3) do { \
    w0 = vsha256su0q_u32(w0, w1); \
    w0 = vsha256su1q_u32(w0, w2, w3); \
} while (0)

static inline void sha256_transform_hw(uint32_t state[8], const uint32_t block[16]) {
    uint32x4_t s0 = vld1q_u32(&state[0]);
    uint32x4_t s1 = vld1q_u32(&state[4]);
    uint32x4_t s0_init = s0;
    uint32x4_t s1_init = s1;

    uint32x4_t w0 = vld1q_u32(&block[0]);
    uint32x4_t w1 = vld1q_u32(&block[4]);
    uint32x4_t w2 = vld1q_u32(&block[8]);
    uint32x4_t w3 = vld1q_u32(&block[12]);

    SHA256_ROUND_4(s0, s1, w0, 0);
    SHA256_ROUND_4(s0, s1, w1, 4);
    SHA256_ROUND_4(s0, s1, w2, 8);
    SHA256_ROUND_4(s0, s1, w3, 12);

    SHA256_MSG_4(w0, w1, w2, w3); SHA256_ROUND_4(s0, s1, w0, 16);
    SHA256_MSG_4(w1, w2, w3, w0); SHA256_ROUND_4(s0, s1, w1, 20);
    SHA256_MSG_4(w2, w3, w0, w1); SHA256_ROUND_4(s0, s1, w2, 24);
    SHA256_MSG_4(w3, w0, w1, w2); SHA256_ROUND_4(s0, s1, w3, 28);

    SHA256_MSG_4(w0, w1, w2, w3); SHA256_ROUND_4(s0, s1, w0, 32);
    SHA256_MSG_4(w1, w2, w3, w0); SHA256_ROUND_4(s0, s1, w1, 36);
    SHA256_MSG_4(w2, w3, w0, w1); SHA256_ROUND_4(s0, s1, w2, 40);
    SHA256_MSG_4(w3, w0, w1, w2); SHA256_ROUND_4(s0, s1, w3, 44);

    SHA256_MSG_4(w0, w1, w2, w3); SHA256_ROUND_4(s0, s1, w0, 48);
    SHA256_MSG_4(w1, w2, w3, w0); SHA256_ROUND_4(s0, s1, w1, 52);
    SHA256_MSG_4(w2, w3, w0, w1); SHA256_ROUND_4(s0, s1, w2, 56);
    SHA256_MSG_4(w3, w0, w1, w2); SHA256_ROUND_4(s0, s1, w3, 60);

    vst1q_u32(&state[0], vaddq_u32(s0, s0_init));
    vst1q_u32(&state[4], vaddq_u32(s1, s1_init));
}

static inline uint32_t bswap32(uint32_t x) {
    return ((x & 0xff000000u) >> 24) | ((x & 0x00ff0000u) >> 8) |
           ((x & 0x0000ff00u) << 8)  | ((x & 0x000000ffu) << 24);
}

uint32_t mine_batch(const uint8_t header76[76], uint32_t start_nonce, uint32_t count, uint32_t *found_nonce) {
    uint32_t midstate[8] = {
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    };
    uint32_t block1[16];
    for (int i = 0; i < 16; i++) {
        uint32_t v;
        memcpy(&v, header76 + i * 4, 4);
        block1[i] = bswap32(v);
    }
    sha256_transform_hw(midstate, block1);

    uint32_t tail_base[16] = {0};
    for (int i = 0; i < 3; i++) {
        uint32_t v;
        memcpy(&v, header76 + 64 + i * 4, 4);
        tail_base[i] = bswap32(v);
    }
    tail_base[4] = 0x80000000u;
    tail_base[15] = 640u;

    uint32_t blk[16];
    memcpy(blk, tail_base, 64);

    uint32_t blk2[16] = {0};
    blk2[8] = 0x80000000u;
    blk2[15] = 256u;

    for (uint32_t i = 0; i < count; i++) {
        uint32_t nonce = start_nonce + i;
        uint32_t st1[8];
        memcpy(st1, midstate, 32);

        blk[3] = bswap32(nonce);
        sha256_transform_hw(st1, blk);

        uint32_t st2[8] = {
            0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
            0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
        };
        memcpy(blk2, st1, 32);
        sha256_transform_hw(st2, blk2);

        uint32_t w7 = bswap32(st2[7]);
        if ((w7 & 0xffff0000u) == 0 && ((w7 >> 8) & 0xffu) < 16u) {
            *found_nonce = nonce;
            return i + 1;
        }
    }
    return 0;
}
