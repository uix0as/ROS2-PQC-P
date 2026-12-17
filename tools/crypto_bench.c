/*
 * crypto_bench.c — 핸드셰이크에 쓰이는 암호 연산만 따로 떼어 시간을 잰다.
 *
 * 왜 만드나
 *   핸드셰이크 계측(T1~T8)의 "계산 구간"에는 암호 연산 말고도 여러 가지가 섞여 있다.
 *   이 프로그램은 플러그인(pqsec-dds v0.1.0)이 호출하는 것과 같은 OpenSSL 함수를
 *   같은 순서로 호출해서, 구간 안의 시간이 어디서 오는지 나눠 본다.
 *
 * 무엇을 구분하나
 *   - first : 이 프로세스에서 그 연산을 처음 했을 때 걸린 시간 (0번째 반복)
 *   - warm  : 같은 순서를 계속 반복했을 때의 중앙값 (1번째 이후 반복)
 *   - first 직전에 CPU를 쉬게 할지(--pre idle) 바쁘게 돌릴지(--pre spin) 고를 수 있다.
 *   따라서  warm = 순수 연산 비용,  first(spin) − warm = 라이브러리의 1회성 준비 비용,
 *           first(idle) − first(spin) = 쉬던 CPU가 깨어나는 효과  로 읽는다.
 *
 * 재현하는 것과 못 하는 것
 *   - 재현: 역할(개시자/응답자)별 연산 순서, 별도 라이브러리 컨텍스트(PQ), 시작할 때의
 *     자기 인증서 확인 여부, 상대 인증서를 받을 때마다 새로 읽는 점.
 *   - 못 함: DDS 메시지 조립·해석, 플러그인 내부 자료구조 처리. 이 부분은 여기서 재지 않는다.
 *   - 상대가 보내는 값(공개키, 암호문, 서명)은 미리 만들어 둔 파일을 쓴다(--gen 으로 생성).
 *     같은 프로세스에서 만들면 그 과정이 "첫 호출"을 미리 해 버리기 때문이다.
 *
 * 사용법
 *   crypto_bench --gen  <classical|pq> <인증서폴더> <작업폴더>
 *   crypto_bench --run  <classical|pq|pq_verify> <initiator|replier> <인증서폴더> <작업폴더>
 *                       <idle|spin> <사전 밀리초> <반복 횟수>
 * 출력: 연산마다 한 줄 "연산,구간,first_ns,warm_median_ns,warm_min_ns"
 */
#include <openssl/bio.h>
#include <openssl/ec.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/pem.h>
#include <openssl/provider.h>
#include <openssl/rand.h>
#include <openssl/sha.h>
#include <openssl/x509.h>
#include <openssl/x509_vfy.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define KEM_NAME "mlkem512"
#define MSG_LEN 1024   /* 서명할 자료의 크기 (실제 핸드셰이크에서는 수백~천여 바이트) */
#define MAX_ITERS 2000
#define MAX_OPS 16

/* ---------- 공통 도구 ---------- */
static void die(const char *what) {
    fprintf(stderr, "실패: %s\n", what);
    ERR_print_errors_fp(stderr);
    exit(1);
}
#define CHECK(cond, what) do { if (!(cond)) die(what); } while (0)

static int64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static unsigned char *read_file(const char *dir, const char *name, size_t *len) {
    char path[1024];
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    FILE *f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "파일을 열 수 없음: %s\n", path); exit(1); }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *buf = malloc((size_t)n + 1);
    CHECK(fread(buf, 1, (size_t)n, f) == (size_t)n, "파일 읽기");
    fclose(f);
    buf[n] = 0;
    *len = (size_t)n;
    return buf;
}

static void write_file(const char *dir, const char *name, const unsigned char *buf, size_t len) {
    char path[1024];
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    FILE *f = fopen(path, "wb");
    if (!f) { fprintf(stderr, "파일을 쓸 수 없음: %s\n", path); exit(1); }
    fwrite(buf, 1, len, f);
    fclose(f);
}

/* ---------- 상태 ---------- */
static int is_pq;      /* PQ 조합인가 */
static int do_verify;  /* 인증서 체인 확인(X509_verify_cert)을 하는가: classical, pq_verify 는 1 */
static OSSL_LIB_CTX *libctx; /* PQ: 플러그인처럼 별도 컨텍스트. 고전: NULL(기본 컨텍스트) */

static X509 *own_cert, *ca_cert;
static EVP_PKEY *own_key;
static unsigned char *peer_pem; /* 상대 인증서(PEM 글자). 이 실험에서는 양쪽이 같은 인증서를 쓴다 */
static size_t peer_pem_len;
static unsigned char msg[MSG_LEN];

/* 미리 만들어 둔 "상대가 보낸 값" */
static unsigned char *fx_sig, *fx_kem_pub, *fx_kem_priv, *fx_kem_ct, *fx_ec_pub;
static size_t fx_sig_len, fx_kem_pub_len, fx_kem_priv_len, fx_kem_ct_len, fx_ec_pub_len;

/* 핸드셰이크 한 번 동안 새로 만들어지는 것 (반복할 때마다 버리고 다시 만든다) */
static X509 *peer_cert;
static EVP_PKEY *eph_key, *peer_kem_pub, *peer_ec_pub, *fx_kem_key;

/* ---------- 연산: 플러그인의 호출 방식을 그대로 따른다 ---------- */

/* 인증서 확인. src/auth_utils.c 의 verify_certificate() 와 같은 순서 */
static void verify_cert(X509 *cert) {
    X509_STORE *store = X509_STORE_new();
    CHECK(store && X509_STORE_add_cert(store, ca_cert) == 1, "X509_STORE");
    X509_STORE_CTX *ctx = is_pq ? X509_STORE_CTX_new_ex(libctx, "oqsprovider") : X509_STORE_CTX_new();
    CHECK(ctx && X509_STORE_CTX_init(ctx, store, cert, NULL) == 1, "X509_STORE_CTX");
    if (do_verify) { /* 원본 PQ 빌드는 이 부분을 건너뛴다 */
        X509_STORE_CTX_set_flags(ctx, 0);
        CHECK(X509_verify_cert(ctx) == 1, "X509_verify_cert");
    }
    X509_STORE_CTX_free(ctx);
    X509_STORE_free(store);
}

static void op_cert_parse(void) { /* 상대 인증서(PEM)를 읽어 객체로 만든다 */
    X509_free(peer_cert);
    BIO *bio = BIO_new_mem_buf(peer_pem, (int)peer_pem_len);
    peer_cert = PEM_read_bio_X509(bio, NULL, NULL, NULL);
    CHECK(peer_cert, "PEM_read_bio_X509");
    EVP_PKEY *k = X509_get_pubkey(peer_cert); /* 알고리즘 종류 확인용 (플러그인도 한다) */
    CHECK(k, "X509_get_pubkey");
    EVP_PKEY_free(k);
    BIO_free(bio);
}

static void op_cert_verify(void) { verify_cert(peer_cert); }

static void op_sig_verify(void) { /* 상대 인증서의 공개키로 서명 검증 */
    EVP_PKEY *k = X509_get_pubkey(peer_cert);
    EVP_MD_CTX *md = EVP_MD_CTX_new();
    if (is_pq) {
        CHECK(EVP_DigestVerifyInit_ex(md, NULL, NULL, libctx, NULL, k, NULL) == 1, "VerifyInit");
        CHECK(EVP_DigestVerify(md, fx_sig, fx_sig_len, msg, MSG_LEN) == 1, "ML-DSA 검증");
    } else {
        EVP_PKEY_CTX *kctx = NULL;
        CHECK(EVP_DigestVerifyInit(md, &kctx, EVP_sha256(), NULL, k) == 1, "VerifyInit");
        CHECK(EVP_DigestVerifyUpdate(md, msg, MSG_LEN) == 1, "VerifyUpdate");
        CHECK(EVP_DigestVerifyFinal(md, fx_sig, fx_sig_len) == 1, "ECDSA 검증");
    }
    EVP_MD_CTX_free(md);
    EVP_PKEY_free(k);
}

static unsigned char *last_sig;
static size_t last_sig_len;
static void op_sig_sign(void) { /* 자기 개인키로 서명 생성 */
    EVP_MD_CTX *md = EVP_MD_CTX_new();
    size_t len = 0;
    free(last_sig);
    if (is_pq) {
        CHECK(EVP_DigestSignInit_ex(md, NULL, NULL, libctx, NULL, own_key, NULL) == 1, "SignInit");
        CHECK(EVP_DigestSign(md, NULL, &len, msg, MSG_LEN) == 1, "서명 길이");
        last_sig = malloc(len);
        CHECK(EVP_DigestSign(md, last_sig, &len, msg, MSG_LEN) == 1, "ML-DSA 서명");
    } else {
        EVP_PKEY_CTX *kctx = NULL;
        CHECK(EVP_DigestSignInit(md, &kctx, EVP_sha256(), NULL, own_key) == 1, "SignInit");
        CHECK(EVP_DigestSignUpdate(md, msg, MSG_LEN) == 1, "SignUpdate");
        CHECK(EVP_DigestSignFinal(md, NULL, &len) == 1, "서명 길이");
        last_sig = malloc(len);
        CHECK(EVP_DigestSignFinal(md, last_sig, &len) == 1, "ECDSA 서명");
    }
    last_sig_len = len;
    EVP_MD_CTX_free(md);
}

/* --- PQ: ML-KEM --- */
static void op_kem_keygen(void) {
    EVP_PKEY_free(eph_key);
    eph_key = NULL;
    EVP_PKEY_CTX *kctx = EVP_PKEY_CTX_new_from_name(libctx, KEM_NAME, NULL);
    CHECK(kctx && EVP_PKEY_keygen_init(kctx) > 0 && EVP_PKEY_generate(kctx, &eph_key) > 0, "KEM 키 생성");
    EVP_PKEY_CTX_free(kctx);
}

static void op_kem_pub_export(void) { /* 공개키를 바이트로 꺼낸다 (Request에 실을 값) */
    unsigned char buf[2048];
    size_t len = 0;
    CHECK(EVP_PKEY_get_raw_public_key(eph_key, NULL, &len) > 0 && len <= sizeof(buf), "공개키 길이");
    CHECK(EVP_PKEY_get_raw_public_key(eph_key, buf, &len) > 0, "공개키 꺼내기");
}

static void op_kem_pub_import(void) { /* 상대가 보낸 공개키 바이트를 키 객체로 */
    EVP_PKEY_free(peer_kem_pub);
    EVP_PKEY_CTX *pctx = EVP_PKEY_CTX_new_from_name(libctx, KEM_NAME, NULL);
    peer_kem_pub = EVP_PKEY_new_raw_public_key_ex(libctx, KEM_NAME, NULL, fx_kem_pub, fx_kem_pub_len);
    CHECK(pctx && peer_kem_pub, "KEM 공개키 읽기");
    EVP_PKEY_CTX_free(pctx);
}

static void op_kem_encaps(void) { /* 캡슐화: 상대 공개키로 암호문과 비밀값을 만든다 */
    size_t ctlen = 0, sslen = 0;
    EVP_PKEY_CTX *pctx = EVP_PKEY_CTX_new_from_pkey(NULL, peer_kem_pub, NULL);
    CHECK(pctx && EVP_PKEY_encapsulate_init(pctx, NULL) > 0 &&
          EVP_PKEY_encapsulate(pctx, NULL, &ctlen, NULL, &sslen) > 0, "캡슐화 준비");
    unsigned char *ct = OPENSSL_malloc(ctlen), *ss = OPENSSL_malloc(sslen);
    CHECK(EVP_PKEY_encapsulate(pctx, ct, &ctlen, ss, &sslen) > 0, "캡슐화");
    OPENSSL_free(ct);
    OPENSSL_free(ss);
    EVP_PKEY_CTX_free(pctx);
}

static void prep_kem_fixture_key(void) { /* (시간을 재지 않음) 미리 만든 암호문에 맞는 개인키를 올린다 */
    EVP_PKEY_free(fx_kem_key);
    fx_kem_key = EVP_PKEY_new_raw_private_key_ex(libctx, KEM_NAME, NULL, fx_kem_priv, fx_kem_priv_len);
    CHECK(fx_kem_key, "KEM 개인키 읽기");
}

static void op_kem_decaps(void) { /* 역캡슐화: 암호문에서 비밀값을 꺼낸다 */
    size_t sslen = 0;
    EVP_PKEY_CTX *pctx = EVP_PKEY_CTX_new_from_pkey(libctx, fx_kem_key, NULL);
    CHECK(pctx && EVP_PKEY_decapsulate_init(pctx, NULL) > 0 &&
          EVP_PKEY_decapsulate(pctx, NULL, &sslen, fx_kem_ct, fx_kem_ct_len) > 0, "역캡슐화 준비");
    unsigned char *ss = OPENSSL_malloc(sslen), hash[SHA256_DIGEST_LENGTH];
    CHECK(EVP_PKEY_decapsulate(pctx, ss, &sslen, fx_kem_ct, fx_kem_ct_len) > 0, "역캡슐화");
    SHA256(ss, sslen, hash);
    OPENSSL_free(ss);
    EVP_PKEY_CTX_free(pctx);
}

/* --- 고전: ECDH P-256 (플러그인이 쓰는 옛 방식 함수를 그대로 쓴다) --- */
static void op_ec_keygen(void) {
    EVP_PKEY *params = NULL;
    EVP_PKEY_free(eph_key);
    eph_key = NULL;
    EVP_PKEY_CTX *pctx = EVP_PKEY_CTX_new_id(EVP_PKEY_EC, NULL);
    CHECK(pctx && EVP_PKEY_paramgen_init(pctx) > 0 &&
          EVP_PKEY_CTX_set_ec_paramgen_curve_nid(pctx, NID_X9_62_prime256v1) > 0 &&
          EVP_PKEY_paramgen(pctx, &params) > 0, "EC 매개변수");
    EVP_PKEY_CTX *kctx = EVP_PKEY_CTX_new(params, NULL);
    CHECK(kctx && EVP_PKEY_keygen_init(kctx) > 0 && EVP_PKEY_keygen(kctx, &eph_key) > 0, "EC 키 생성");
    EVP_PKEY_CTX_free(kctx);
    EVP_PKEY_free(params);
    EVP_PKEY_CTX_free(pctx);
}

static size_t ec_pub_to_oct(unsigned char *buf, size_t cap) {
    EC_KEY *ec = EVP_PKEY_get1_EC_KEY(eph_key);
    CHECK(ec, "EVP_PKEY_get1_EC_KEY");
    const EC_GROUP *group = EC_KEY_get0_group(ec);
    const EC_POINT *point = EC_KEY_get0_public_key(ec);
    size_t sz = EC_POINT_point2oct(group, point, POINT_CONVERSION_UNCOMPRESSED, NULL, 0, NULL);
    CHECK(sz > 0 && sz <= cap, "EC 공개키 길이");
    sz = EC_POINT_point2oct(group, point, POINT_CONVERSION_UNCOMPRESSED, buf, sz, NULL);
    EC_KEY_free(ec);
    return sz;
}
static void op_ec_pub_export(void) {
    unsigned char buf[256];
    (void)ec_pub_to_oct(buf, sizeof(buf));
}

static void op_ec_pub_import(void) {
    EVP_PKEY_free(peer_ec_pub);
    EC_GROUP *group = EC_GROUP_new_by_curve_name(NID_X9_62_prime256v1);
    EC_POINT *point = EC_POINT_new(group);
    CHECK(EC_POINT_oct2point(group, point, fx_ec_pub, fx_ec_pub_len, NULL) == 1, "EC 공개키 읽기");
    EC_KEY *ec = EC_KEY_new();
    CHECK(EC_KEY_set_group(ec, group) == 1 && EC_KEY_set_public_key(ec, point) == 1, "EC_KEY");
    peer_ec_pub = EVP_PKEY_new();
    CHECK(EVP_PKEY_set1_EC_KEY(peer_ec_pub, ec) == 1, "EVP_PKEY_set1_EC_KEY");
    EC_KEY_free(ec);
    EC_POINT_free(point);
    EC_GROUP_free(group);
}

static void op_ecdh_derive(void) { /* 자기 개인키와 상대 공개키로 공유 비밀 계산 */
    size_t len = 0;
    unsigned char secret[128], hash[SHA256_DIGEST_LENGTH];
    EVP_PKEY_CTX *ctx = EVP_PKEY_CTX_new(eph_key, NULL);
    CHECK(ctx && EVP_PKEY_derive_init(ctx) > 0 && EVP_PKEY_derive_set_peer(ctx, peer_ec_pub) > 0 &&
          EVP_PKEY_derive(ctx, NULL, &len) > 0 && len <= sizeof(secret) &&
          EVP_PKEY_derive(ctx, secret, &len) > 0, "ECDH");
    SHA256(secret, len, hash);
    EVP_PKEY_CTX_free(ctx);
}

/* ---------- 시작 단계: 플러그인이 핸드셰이크 전에 하는 주요 호출 ---------- */
static void setup(const char *certdir) {
    const char *cert = is_pq ? "mldsa/mldsa44_entity_cert.pem" : "traditional/ecdsa_p256_entity_cert.pem";
    const char *key = is_pq ? "mldsa/mldsa44_entity_key.pem" : "traditional/ecdsa_p256_entity_key.pem";
    const char *ca = is_pq ? "mldsa/mldsa44_root_cert.pem" : "traditional/ecdsa_p256_root_cert.pem";
    size_t n;

    if (is_pq) { /* init_authentication(): 별도 컨텍스트에 제공자 세 개를 올린다 */
        libctx = OSSL_LIB_CTX_new();
        CHECK(libctx && OSSL_PROVIDER_load(libctx, "default") && OSSL_PROVIDER_load(libctx, "legacy") &&
              OSSL_PROVIDER_load(libctx, "oqsprovider"), "제공자 불러오기");
    }
    for (int i = 0; i < MSG_LEN; i++)
        msg[i] = (unsigned char)i;

    /* validate_local_identity(): 자기 인증서, CA 인증서, 개인키를 읽고 자기 인증서를 확인 */
    peer_pem = read_file(certdir, cert, &peer_pem_len);
    BIO *bio = BIO_new_mem_buf(peer_pem, (int)peer_pem_len);
    own_cert = PEM_read_bio_X509(bio, NULL, NULL, NULL);
    BIO_free(bio);
    unsigned char *buf = read_file(certdir, ca, &n);
    bio = BIO_new_mem_buf(buf, (int)n);
    ca_cert = PEM_read_bio_X509(bio, NULL, NULL, NULL);
    BIO_free(bio);
    free(buf);
    buf = read_file(certdir, key, &n);
    bio = BIO_new_mem_buf(buf, (int)n);
    own_key = is_pq ? PEM_read_bio_PrivateKey_ex(bio, NULL, NULL, NULL, libctx, NULL)
                    : PEM_read_bio_PrivateKey(bio, NULL, NULL, (void *)"");
    BIO_free(bio);
    free(buf);
    CHECK(own_cert && ca_cert && own_key, "인증서·키 읽기");
    EVP_PKEY *k = X509_get_pubkey(own_cert);
    EVP_PKEY_free(k);
    verify_cert(own_cert); /* 원본 PQ 빌드는 여기서도 실제 확인을 건너뛴다 (do_verify=0) */

    /* validate_remote_identity(): 난수로 도전값을 만든다 (기본 컨텍스트의 난수 생성기를 처음 쓴다) */
    unsigned char challenge[32];
    CHECK(RAND_bytes(challenge, sizeof(challenge)) == 1, "RAND_bytes");
}

static void load_fixtures(const char *work) {
    if (is_pq) {
        fx_sig = read_file(work, "pq_sig.bin", &fx_sig_len);
        fx_kem_pub = read_file(work, "pq_kem_pub.bin", &fx_kem_pub_len);
        fx_kem_priv = read_file(work, "pq_kem_priv.bin", &fx_kem_priv_len);
        fx_kem_ct = read_file(work, "pq_kem_ct.bin", &fx_kem_ct_len);
    } else {
        fx_sig = read_file(work, "cl_sig.bin", &fx_sig_len);
        fx_ec_pub = read_file(work, "cl_ec_pub.bin", &fx_ec_pub_len);
    }
}

/* "상대가 보낸 값"을 만들어 파일로 저장한다 (측정과는 다른 실행에서 한다) */
static void generate_fixtures(const char *work) {
    op_sig_sign();
    write_file(work, is_pq ? "pq_sig.bin" : "cl_sig.bin", last_sig, last_sig_len);
    if (is_pq) {
        unsigned char pub[2048], priv[4096];
        size_t publen = sizeof(pub), privlen = sizeof(priv), ctlen = 0, sslen = 0;
        op_kem_keygen();
        CHECK(EVP_PKEY_get_raw_public_key(eph_key, pub, &publen) > 0, "공개키 꺼내기");
        CHECK(EVP_PKEY_get_raw_private_key(eph_key, priv, &privlen) > 0, "개인키 꺼내기");
        EVP_PKEY_CTX *pctx = EVP_PKEY_CTX_new_from_pkey(libctx, eph_key, NULL);
        CHECK(pctx && EVP_PKEY_encapsulate_init(pctx, NULL) > 0 &&
              EVP_PKEY_encapsulate(pctx, NULL, &ctlen, NULL, &sslen) > 0, "캡슐화 준비");
        unsigned char *ct = malloc(ctlen), *ss = malloc(sslen);
        CHECK(EVP_PKEY_encapsulate(pctx, ct, &ctlen, ss, &sslen) > 0, "캡슐화");
        write_file(work, "pq_kem_pub.bin", pub, publen);
        write_file(work, "pq_kem_priv.bin", priv, privlen);
        write_file(work, "pq_kem_ct.bin", ct, ctlen);
        printf("만든 값: 서명 %zu B, KEM 공개키 %zu B, 개인키 %zu B, 암호문 %zu B\n", last_sig_len,
               publen, privlen, ctlen);
    } else {
        unsigned char pub[256];
        op_ec_keygen();
        size_t n = ec_pub_to_oct(pub, sizeof(pub));
        write_file(work, "cl_ec_pub.bin", pub, n);
        printf("만든 값: 서명 %zu B, EC 공개키 %zu B\n", last_sig_len, n);
    }
}

/* ---------- 역할별 연산 순서 ---------- */
typedef struct {
    const char *name;
    const char *segment; /* 핸드셰이크 계측의 어느 구간에 해당하는가. NULL이면 시간을 재지 않는 준비 단계 */
    void (*fn)(void);
} op_t;

static const op_t SEQ_PQ_INITIATOR[] = {
    {"kem_keygen", "T1-T2", op_kem_keygen},      {"kem_pub_export", "T1-T2", op_kem_pub_export},
    {"cert_parse", "T5-T6", op_cert_parse},      {"cert_verify", "T5-T6", op_cert_verify},
    {"sig_verify", "T5-T6", op_sig_verify},      {"(prep)", NULL, prep_kem_fixture_key},
    {"kem_decaps", "T5-T6", op_kem_decaps},      {"sig_sign", "T5-T6", op_sig_sign},
    {NULL, NULL, NULL}};
static const op_t SEQ_PQ_REPLIER[] = {
    {"cert_parse", "T3-T4", op_cert_parse},      {"cert_verify", "T3-T4", op_cert_verify},
    {"kem_pub_import", "T3-T4", op_kem_pub_import}, {"kem_encaps", "T3-T4", op_kem_encaps},
    {"sig_sign", "T3-T4", op_sig_sign},          {"sig_verify", "T7-T8", op_sig_verify},
    {NULL, NULL, NULL}};
static const op_t SEQ_CL_INITIATOR[] = {
    {"ec_keygen", "T1-T2", op_ec_keygen},        {"ec_pub_export", "T1-T2", op_ec_pub_export},
    {"cert_parse", "T5-T6", op_cert_parse},      {"cert_verify", "T5-T6", op_cert_verify},
    {"sig_verify", "T5-T6", op_sig_verify},      {"ec_pub_import", "T5-T6", op_ec_pub_import},
    {"sig_sign", "T5-T6", op_sig_sign},          {"ecdh_derive", "T5-T6", op_ecdh_derive},
    {NULL, NULL, NULL}};
static const op_t SEQ_CL_REPLIER[] = {
    {"cert_parse", "T3-T4", op_cert_parse},      {"cert_verify", "T3-T4", op_cert_verify},
    {"ec_pub_import", "T3-T4", op_ec_pub_import}, {"ec_keygen", "T3-T4", op_ec_keygen},
    {"ec_pub_export", "T3-T4", op_ec_pub_export}, {"sig_sign", "T3-T4", op_sig_sign},
    {"sig_verify", "T7-T8", op_sig_verify},      {"ecdh_derive", "T7-T8", op_ecdh_derive},
    {NULL, NULL, NULL}};

static int cmp_i64(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return (x > y) - (x < y);
}

static int64_t samples[MAX_OPS][MAX_ITERS + 1];

int main(int argc, char **argv) {
    if (argc == 5 && strcmp(argv[1], "--gen") == 0) {
        is_pq = strcmp(argv[2], "classical") != 0;
        do_verify = 1;
        setup(argv[3]);
        generate_fixtures(argv[4]);
        return 0;
    }
    if (argc != 9 || strcmp(argv[1], "--run") != 0) {
        fprintf(stderr, "사용법은 파일 머리의 설명을 볼 것\n");
        return 2;
    }
    const char *mode = argv[2], *role = argv[3], *pre = argv[6];
    int pre_ms = atoi(argv[7]), iters = atoi(argv[8]);
    CHECK(iters >= 1 && iters <= MAX_ITERS, "반복 횟수 범위");
    is_pq = strcmp(mode, "classical") != 0;
    do_verify = strcmp(mode, "pq") != 0; /* 원본 PQ 빌드만 인증서 확인을 건너뛴다 */
    int initiator = strcmp(role, "initiator") == 0;
    const op_t *seq = is_pq ? (initiator ? SEQ_PQ_INITIATOR : SEQ_PQ_REPLIER)
                            : (initiator ? SEQ_CL_INITIATOR : SEQ_CL_REPLIER);

    setup(argv[4]);
    load_fixtures(argv[5]);

    /* 첫 호출 직전의 CPU 상태를 정한다 */
    if (strcmp(pre, "spin") == 0) { /* 암호와 무관한 계산으로 CPU를 깨워 둔다 */
        volatile uint64_t x = 1;
        int64_t until = now_ns() + (int64_t)pre_ms * 1000000;
        while (now_ns() < until)
            for (int i = 0; i < 1000; i++)
                x = x * 6364136223846793005ULL + 1442695040888963407ULL;
    } else { /* 쉬게 둔다 (실제 핸드셰이크 직전과 비슷한 상태) */
        struct timespec ts = {pre_ms / 1000, (long)(pre_ms % 1000) * 1000000L};
        nanosleep(&ts, NULL);
    }

    /* 0번째 반복이 "첫 호출", 그 뒤가 "반복 호출" */
    for (int it = 0; it <= iters; it++) {
        for (int i = 0; seq[i].name; i++) {
            if (!seq[i].segment) { /* 준비 단계는 시간을 재지 않는다 */
                seq[i].fn();
                continue;
            }
            int64_t t0 = now_ns();
            seq[i].fn();
            samples[i][it] = now_ns() - t0;
        }
    }

    printf("# mode=%s role=%s pre=%s pre_ms=%d iters=%d\n", mode, role, pre, pre_ms, iters);
    printf("op,segment,first_ns,warm_median_ns,warm_min_ns\n");
    for (int i = 0; seq[i].name; i++) {
        if (!seq[i].segment)
            continue;
        int64_t first = samples[i][0];
        qsort(&samples[i][1], (size_t)iters, sizeof(int64_t), cmp_i64);
        printf("%s,%s,%lld,%lld,%lld\n", seq[i].name, seq[i].segment, (long long)first,
               (long long)samples[i][1 + iters / 2], (long long)samples[i][1]);
    }
    return 0;
}
