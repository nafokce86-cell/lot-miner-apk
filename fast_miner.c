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

static inline uint64_t sha256_second_btc_hi64(
    uint32x4_t w0, uint32x4_t w1,
    uint32x4_t t2_init, uint32x4_t t3_init
) {
    uint32x4_t s0 = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au};
    uint32x4_t s1 = {0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};

    uint32x4_t w2 = {0x80000000u, 0u, 0u, 0u};
    uint32x4_t w3 = {0u, 0u, 0u, 256u};

    uint32x4_t t0 = vaddq_u32(w0, vld1q_u32(&K[0]));
    uint32x4_t s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t0);
    s1 = vsha256h2q_u32(s1, s0_o, t0);

    uint32x4_t t1 = vaddq_u32(w1, vld1q_u32(&K[4]));
    s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t1);
    s1 = vsha256h2q_u32(s1, s0_o, t1);

    s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t2_init);
    s1 = vsha256h2q_u32(s1, s0_o, t2_init);

    s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t3_init);
    s1 = vsha256h2q_u32(s1, s0_o, t3_init);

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

    uint32_t h7 = vgetq_lane_u32(s1, 3) + 0x5be0cd19u;
    uint32_t h6 = vgetq_lane_u32(s1, 2) + 0x1f83d9abu;
    uint32_t btc_hi32 = __builtin_bswap32(h7);
    uint32_t btc_lo32 = __builtin_bswap32(h6);
    return ((uint64_t)btc_hi32 << 32) | (uint64_t)btc_lo32;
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
    uint32x4_t k0, uint32x4_t t1_pre, uint32x4_t t2_pre, uint32x4_t t3_pre,
    uint32x4_t t_base, uint32x4_t tail_w1_su0,
    uint32x4_t blk2_t2, uint32x4_t blk2_t3,
    uint32_t nonce, uint64_t thresh_hi64
) {
    uint32x4_t w0 = vsetq_lane_u32(__builtin_bswap32(nonce), t_base, 3);
    uint32x4_t w1 = {0x80000000u, 0u, 0u, 0u};
    uint32x4_t w2 = {0u, 0u, 0u, 0u};
    uint32x4_t w3 = {0u, 0u, 0u, 640u};

    uint32x4_t s0 = ms0, s1 = ms1;

    uint32x4_t t0 = vaddq_u32(w0, k0);
    uint32x4_t s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t0);
    s1 = vsha256h2q_u32(s1, s0_o, t0);

    s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t1_pre);
    s1 = vsha256h2q_u32(s1, s0_o, t1_pre);

    s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t2_pre);
    s1 = vsha256h2q_u32(s1, s0_o, t2_pre);

    s0_o = s0;
    s0 = vsha256hq_u32(s0, s1, t3_pre);
    s1 = vsha256h2q_u32(s1, s0_o, t3_pre);

    SHA256_MSG_4(w0, w1, w2, w3); SHA256_ROUND_4(s0, s1, w0, 16);
    w1 = vsha256su1q_u32(tail_w1_su0, w3, w0); SHA256_ROUND_4(s0, s1, w1, 20);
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

    s0 = vaddq_u32(s0, ms0);
    s1 = vaddq_u32(s1, ms1);

    return sha256_second_btc_hi64(s0, s1, blk2_t2, blk2_t3) <= thresh_hi64;
}

static inline void check_two_nonces(
    uint32x4_t ms0, uint32x4_t ms1,
    uint32x4_t k0, uint32x4_t t1_pre, uint32x4_t t2_pre, uint32x4_t t3_pre,
    uint32x4_t t_base, uint32x4_t tail_w1_su0,
    uint32x4_t blk2_t2, uint32x4_t blk2_t3,
    uint32_t nonce_a, uint32_t nonce_b,
    uint64_t thresh_hi64,
    int *hit_a, int *hit_b
) {
    uint32x4_t wa0 = vsetq_lane_u32(__builtin_bswap32(nonce_a), t_base, 3);
    uint32x4_t wb0 = vsetq_lane_u32(__builtin_bswap32(nonce_b), t_base, 3);
    uint32x4_t wa1 = {0x80000000u, 0u, 0u, 0u}, wa2 = {0u, 0u, 0u, 0u}, wa3 = {0u, 0u, 0u, 640u};
    uint32x4_t wb1 = wa1, wb2 = wa2, wb3 = wa3;

    uint32x4_t sa0 = ms0, sa1 = ms1;
    uint32x4_t sb0 = ms0, sb1 = ms1;

    uint32x4_t ta0 = vaddq_u32(wa0, k0);
    uint32x4_t tb0 = vaddq_u32(wb0, k0);
    uint32x4_t sa0_o = sa0, sb0_o = sb0;
    sa0 = vsha256hq_u32(sa0, sa1, ta0);
    sb0 = vsha256hq_u32(sb0, sb1, tb0);
    sa1 = vsha256h2q_u32(sa1, sa0_o, ta0);
    sb1 = vsha256h2q_u32(sb1, sb0_o, tb0);

    sa0_o = sa0; sb0_o = sb0;
    sa0 = vsha256hq_u32(sa0, sa1, t1_pre);
    sb0 = vsha256hq_u32(sb0, sb1, t1_pre);
    sa1 = vsha256h2q_u32(sa1, sa0_o, t1_pre);
    sb1 = vsha256h2q_u32(sb1, sb0_o, t1_pre);

    sa0_o = sa0; sb0_o = sb0;
    sa0 = vsha256hq_u32(sa0, sa1, t2_pre);
    sb0 = vsha256hq_u32(sb0, sb1, t2_pre);
    sa1 = vsha256h2q_u32(sa1, sa0_o, t2_pre);
    sb1 = vsha256h2q_u32(sb1, sb0_o, t2_pre);

    sa0_o = sa0; sb0_o = sb0;
    sa0 = vsha256hq_u32(sa0, sa1, t3_pre);
    sb0 = vsha256hq_u32(sb0, sb1, t3_pre);
    sa1 = vsha256h2q_u32(sa1, sa0_o, t3_pre);
    sb1 = vsha256h2q_u32(sb1, sb0_o, t3_pre);

    SHA256_MSG_4(wa0, wa1, wa2, wa3); SHA256_ROUND_4(sa0, sa1, wa0, 16);
    SHA256_MSG_4(wb0, wb1, wb2, wb3); SHA256_ROUND_4(sb0, sb1, wb0, 16);
    wa1 = vsha256su1q_u32(tail_w1_su0, wa3, wa0); SHA256_ROUND_4(sa0, sa1, wa1, 20);
    wb1 = vsha256su1q_u32(tail_w1_su0, wb3, wb0); SHA256_ROUND_4(sb0, sb1, wb1, 20);
    SHA256_MSG_4(wa2, wa3, wa0, wa1); SHA256_ROUND_4(sa0, sa1, wa2, 24);
    SHA256_MSG_4(wb2, wb3, wb0, wb1); SHA256_ROUND_4(sb0, sb1, wb2, 24);
    SHA256_MSG_4(wa3, wa0, wa1, wa2); SHA256_ROUND_4(sa0, sa1, wa3, 28);
    SHA256_MSG_4(wb3, wb0, wb1, wb2); SHA256_ROUND_4(sb0, sb1, wb3, 28);

    SHA256_MSG_4(wa0, wa1, wa2, wa3); SHA256_ROUND_4(sa0, sa1, wa0, 32);
    SHA256_MSG_4(wb0, wb1, wb2, wb3); SHA256_ROUND_4(sb0, sb1, wb0, 32);
    SHA256_MSG_4(wa1, wa2, wa3, wa0); SHA256_ROUND_4(sa0, sa1, wa1, 36);
    SHA256_MSG_4(wb1, wb2, wb3, wb0); SHA256_ROUND_4(sb0, sb1, wb1, 36);
    SHA256_MSG_4(wa2, wa3, wa0, wa1); SHA256_ROUND_4(sa0, sa1, wa2, 40);
    SHA256_MSG_4(wb2, wb3, wb0, wb1); SHA256_ROUND_4(sb0, sb1, wb2, 40);
    SHA256_MSG_4(wa3, wa0, wa1, wa2); SHA256_ROUND_4(sa0, sa1, wa3, 44);
    SHA256_MSG_4(wb3, wb0, wb1, wb2); SHA256_ROUND_4(sb0, sb1, wb3, 44);

    SHA256_MSG_4(wa0, wa1, wa2, wa3); SHA256_ROUND_4(sa0, sa1, wa0, 48);
    SHA256_MSG_4(wb0, wb1, wb2, wb3); SHA256_ROUND_4(sb0, sb1, wb0, 48);
    SHA256_MSG_4(wa1, wa2, wa3, wa0); SHA256_ROUND_4(sa0, sa1, wa1, 52);
    SHA256_MSG_4(wb1, wb2, wb3, wb0); SHA256_ROUND_4(sb0, sb1, wb1, 52);
    SHA256_MSG_4(wa2, wa3, wa0, wa1); SHA256_ROUND_4(sa0, sa1, wa2, 56);
    SHA256_MSG_4(wb2, wb3, wb0, wb1); SHA256_ROUND_4(sb0, sb1, wb2, 56);
    SHA256_MSG_4(wa3, wa0, wa1, wa2); SHA256_ROUND_4(sa0, sa1, wa3, 60);
    SHA256_MSG_4(wb3, wb0, wb1, wb2); SHA256_ROUND_4(sb0, sb1, wb3, 60);

    sa0 = vaddq_u32(sa0, ms0);
    sa1 = vaddq_u32(sa1, ms1);
    sb0 = vaddq_u32(sb0, ms0);
    sb1 = vaddq_u32(sb1, ms1);

    uint64_t ha = sha256_second_btc_hi64(sa0, sa1, blk2_t2, blk2_t3);
    uint64_t hb = sha256_second_btc_hi64(sb0, sb1, blk2_t2, blk2_t3);
    *hit_a = (ha <= thresh_hi64);
    *hit_b = (hb <= thresh_hi64);
}

uint32_t mine_batch(const uint8_t header76[76], uint32_t start_nonce, uint32_t count, uint64_t thresh_hi64, uint32_t *found_nonce) {
    uint32x4_t ms0 = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au};
    uint32x4_t ms1 = {0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};

    uint32x4_t b0 = {load_be32(header76),      load_be32(header76 + 4),  load_be32(header76 + 8),  load_be32(header76 + 12)};
    uint32x4_t b1 = {load_be32(header76 + 16), load_be32(header76 + 20), load_be32(header76 + 24), load_be32(header76 + 28)};
    uint32x4_t b2 = {load_be32(header76 + 32), load_be32(header76 + 36), load_be32(header76 + 40), load_be32(header76 + 44)};
    uint32x4_t b3 = {load_be32(header76 + 48), load_be32(header76 + 52), load_be32(header76 + 56), load_be32(header76 + 60)};
    sha256_transform_vec(&ms0, &ms1, b0, b1, b2, b3);

    uint32x4_t t_base = {load_be32(header76 + 64), load_be32(header76 + 68), load_be32(header76 + 72), 0u};
    uint32x4_t k0 = vld1q_u32(&K[0]);

    const uint32x4_t tail_w1 = {0x80000000u, 0u, 0u, 0u};
    const uint32x4_t tail_w2 = {0u, 0u, 0u, 0u};
    const uint32x4_t tail_w3 = {0u, 0u, 0u, 640u};
    uint32x4_t t1_pre = vaddq_u32(tail_w1, vld1q_u32(&K[4]));
    uint32x4_t t2_pre = vaddq_u32(tail_w2, vld1q_u32(&K[8]));
    uint32x4_t t3_pre = vaddq_u32(tail_w3, vld1q_u32(&K[12]));
    uint32x4_t tail_w1_su0 = vsha256su0q_u32(tail_w1, tail_w2);

    const uint32x4_t blk2_w2 = {0x80000000u, 0u, 0u, 0u};
    const uint32x4_t blk2_w3 = {0u, 0u, 0u, 256u};
    uint32x4_t blk2_t2 = vaddq_u32(blk2_w2, vld1q_u32(&K[8]));
    uint32x4_t blk2_t3 = vaddq_u32(blk2_w3, vld1q_u32(&K[12]));

    uint32_t i = 0;
    for (; i + 2 <= count; i += 2) {
        uint32_t n0 = start_nonce + i;
        int hit_a = 0, hit_b = 0;
        check_two_nonces(
            ms0, ms1, k0, t1_pre, t2_pre, t3_pre,
            t_base, tail_w1_su0, blk2_t2, blk2_t3,
            n0, n0 + 1, thresh_hi64, &hit_a, &hit_b
        );
        if (hit_a) {
            *found_nonce = n0;
            return i + 1;
        }
        if (hit_b) {
            *found_nonce = n0 + 1;
            return i + 2;
        }
    }
    if (i < count) {
        uint32_t n = start_nonce + i;
        if (check_one_nonce(
            ms0, ms1, k0, t1_pre, t2_pre, t3_pre,
            t_base, tail_w1_su0, blk2_t2, blk2_t3,
            n, thresh_hi64
        )) {
            *found_nonce = n;
            return i + 1;
        }
    }
    return 0;
}
