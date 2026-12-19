#include <arm_neon.h>

typedef unsigned char uint8_t;
typedef unsigned int uint32_t;
typedef unsigned long uint64_t;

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

static inline void sha256_transform_vec(
    uint32x4_t *state0, uint32x4_t *state1,
    uint32x4_t w0, uint32x4_t w1, uint32x4_t w2, uint32x4_t w3
) {
    uint32x4_t s0 = *state0;
    uint32x4_t s1 = *state1;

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

    *state0 = vaddq_u32(s0, *state0);
    *state1 = vaddq_u32(s1, *state1);
}

static inline uint32_t sha256_second_w7(
    uint32x4_t w0, uint32x4_t w1, uint32x4_t w2, uint32x4_t w3
) {
    uint32x4_t s0 = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au};
    uint32x4_t s1 = {0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};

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

    uint32_t w60 = vgetq_lane_u32(vsha256su1q_u32(vsha256su0q_u32(w3, w0), w1, w2), 0);
    uint32_t e = vgetq_lane_u32(s1, 0);
    uint32_t f = vgetq_lane_u32(s1, 1);
    uint32_t g = vgetq_lane_u32(s1, 2);
    uint32_t h = vgetq_lane_u32(s1, 3);
    uint32_t S1 = ((e >> 6) | (e << 26)) ^ ((e >> 11) | (e << 21)) ^ ((e >> 25) | (e << 7));
    uint32_t ch = (e & f) ^ ((~e) & g);
    uint32_t temp1 = h + S1 + ch + 0x90befffau + w60;
    return __builtin_bswap32(temp1 + 0x5be0cd19u);
}

static inline uint32_t load_be32(const uint8_t *p) {
    uint32_t v = ((uint32_t)p[0]) |
                 ((uint32_t)p[1] << 8) |
                 ((uint32_t)p[2] << 16) |
                 ((uint32_t)p[3] << 24);
    return __builtin_bswap32(v);
}

static inline int check_one_nonce(
    uint32x4_t ms0, uint32x4_t ms1,
    uint32_t t0, uint32_t t1, uint32_t t2, uint32_t nonce,
    uint32x4_t tail_w1, uint32x4_t tail_w2, uint32x4_t tail_w3,
    uint32x4_t blk2_w2, uint32x4_t blk2_w3,
    uint32_t thresh_w7
) {
    uint32x4_t st1_0 = ms0;
    uint32x4_t st1_1 = ms1;
    uint32x4_t tail_w0 = {t0, t1, t2, __builtin_bswap32(nonce)};
    sha256_transform_vec(&st1_0, &st1_1, tail_w0, tail_w1, tail_w2, tail_w3);

    uint32_t w7 = sha256_second_w7(st1_0, st1_1, blk2_w2, blk2_w3);
    return (w7 <= thresh_w7);
}

uint32_t mine_batch(const uint8_t header76[76], uint32_t start_nonce, uint32_t count, uint32_t thresh_w7, uint32_t *found_nonce) {
    uint32x4_t ms0 = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au};
    uint32x4_t ms1 = {0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};

    uint32x4_t b0 = {load_be32(header76),      load_be32(header76 + 4),  load_be32(header76 + 8),  load_be32(header76 + 12)};
    uint32x4_t b1 = {load_be32(header76 + 16), load_be32(header76 + 20), load_be32(header76 + 24), load_be32(header76 + 28)};
    uint32x4_t b2 = {load_be32(header76 + 32), load_be32(header76 + 36), load_be32(header76 + 40), load_be32(header76 + 44)};
    uint32x4_t b3 = {load_be32(header76 + 48), load_be32(header76 + 52), load_be32(header76 + 56), load_be32(header76 + 60)};
    sha256_transform_vec(&ms0, &ms1, b0, b1, b2, b3);

    uint32_t t0 = load_be32(header76 + 64);
    uint32_t t1 = load_be32(header76 + 68);
    uint32_t t2 = load_be32(header76 + 72);

    const uint32x4_t tail_w1 = {0x80000000u, 0u, 0u, 0u};
    const uint32x4_t tail_w2 = {0u, 0u, 0u, 0u};
    const uint32x4_t tail_w3 = {0u, 0u, 0u, 640u};
    const uint32x4_t blk2_w2 = {0x80000000u, 0u, 0u, 0u};
    const uint32x4_t blk2_w3 = {0u, 0u, 0u, 256u};

    uint32_t i = 0;
    for (; i + 4 <= count; i += 4) {
        uint32_t n0 = start_nonce + i;
        if (check_one_nonce(ms0, ms1, t0, t1, t2, n0,     tail_w1, tail_w2, tail_w3, blk2_w2, blk2_w3, thresh_w7)) {
            *found_nonce = n0;
            return i + 1;
        }
        if (check_one_nonce(ms0, ms1, t0, t1, t2, n0 + 1, tail_w1, tail_w2, tail_w3, blk2_w2, blk2_w3, thresh_w7)) {
            *found_nonce = n0 + 1;
            return i + 2;
        }
        if (check_one_nonce(ms0, ms1, t0, t1, t2, n0 + 2, tail_w1, tail_w2, tail_w3, blk2_w2, blk2_w3, thresh_w7)) {
            *found_nonce = n0 + 2;
            return i + 3;
        }
        if (check_one_nonce(ms0, ms1, t0, t1, t2, n0 + 3, tail_w1, tail_w2, tail_w3, blk2_w2, blk2_w3, thresh_w7)) {
            *found_nonce = n0 + 3;
            return i + 4;
        }
    }
    for (; i < count; i++) {
        uint32_t n = start_nonce + i;
        if (check_one_nonce(ms0, ms1, t0, t1, t2, n, tail_w1, tail_w2, tail_w3, blk2_w2, blk2_w3, thresh_w7)) {
            *found_nonce = n;
            return i + 1;
        }
    }
    return 0;
}
