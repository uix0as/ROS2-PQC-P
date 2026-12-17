/*
 * pqm_trace.c — 핸드셰이크 단계 시각 기록 (측정용으로 추가한 코드)
 *
 * 설계 원칙
 *  1. 측정 구간 안에서는 파일을 쓰지 않는다. 시각은 메모리 배열에만 적고,
 *     플러그인이 끝날 때(pqm_flush) 한꺼번에 파일로 쓴다.
 *  2. 참여자(프로세스)마다 자기 파일에 쓴다: <PQM_TRACE_DIR>/pqm_<프로세스 번호>.csv
 *     그래서 참여자가 여럿이어도 동작한다.
 *  3. 각 기록에 상대 참여자의 식별값(GUID)을 함께 적어, 나중에 두 참여자의 파일에서
 *     같은 핸드셰이크의 기록끼리 짝지을 수 있게 한다.
 *  4. 시각을 읽는 일 자체에 드는 시간을 재서 파일 머리에 적는다(측정 오차의 크기).
 */
#include "pqm_trace.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define PQM_MAX_RECORDS 4096 /* 한 프로세스가 담을 수 있는 기록 수 */
#define PQM_GUID_LEN 16      /* DDS 참여자 식별값의 길이(바이트) */

typedef struct {
    char point[4]; /* "T1" ~ "T8" */
    pqm_stamp t;
    int64_t handshake; /* 이 프로세스 안에서 핸드셰이크를 구분하는 번호 */
    int tid;           /* 기록한 스레드 */
    unsigned char local_guid[PQM_GUID_LEN];
    unsigned char remote_guid[PQM_GUID_LEN];
} pqm_rec;

static pqm_rec records[PQM_MAX_RECORDS];
static int n_records; /* 지금까지 요청된 기록 수 (여러 스레드가 동시에 늘릴 수 있다) */
static int n_flushed; /* 이미 파일에 쓴 기록 수 */
static int enabled;
static char out_path[512];
static __thread int my_tid; /* 스레드 번호를 한 번만 조회해 두는 자리 */

static int64_t read_clock(clockid_t id) {
    struct timespec ts;
    clock_gettime(id, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

void pqm_init(void) {
    const char *dir = getenv("PQM_TRACE_DIR");
    if (enabled || !dir || !*dir)
        return;
    snprintf(out_path, sizeof(out_path), "%s/pqm_%d.csv", dir, (int)getpid());
    enabled = 1;
}

void pqm_now(pqm_stamp *s) {
    if (!enabled) {
        memset(s, 0, sizeof(*s));
        return;
    }
    s->mono_ns = read_clock(CLOCK_MONOTONIC);
    s->tcpu_ns = read_clock(CLOCK_THREAD_CPUTIME_ID);
    s->pcpu_ns = read_clock(CLOCK_PROCESS_CPUTIME_ID);
}

void pqm_record(const char *point, const pqm_stamp *s, int64_t handshake, const void *local_guid,
                const void *remote_guid) {
    if (!enabled)
        return;
    /* 다른 스레드와 겹치지 않게 자리 번호를 하나 받는다 */
    int i = __atomic_fetch_add(&n_records, 1, __ATOMIC_SEQ_CST);
    if (i >= PQM_MAX_RECORDS)
        return; /* 넘친 기록은 버리고, 버린 개수는 파일 머리에 적는다 */
    if (my_tid == 0)
        my_tid = (int)syscall(SYS_gettid);

    pqm_rec *r = &records[i];
    strncpy(r->point, point, sizeof(r->point) - 1);
    r->point[sizeof(r->point) - 1] = '\0';
    r->t = *s;
    r->handshake = handshake;
    r->tid = my_tid;
    memcpy(r->local_guid, local_guid, PQM_GUID_LEN);
    memcpy(r->remote_guid, remote_guid, PQM_GUID_LEN);
}

void pqm_mark(const char *point, int64_t handshake, const void *local_guid,
              const void *remote_guid) {
    pqm_stamp s;
    pqm_now(&s);
    pqm_record(point, &s, handshake, local_guid, remote_guid);
}

static void write_guid(FILE *f, const unsigned char *g) {
    for (int i = 0; i < PQM_GUID_LEN; i++)
        fprintf(f, "%02x", g[i]);
}

void pqm_flush(void) {
    if (!enabled)
        return;
    int total = __atomic_load_n(&n_records, __ATOMIC_SEQ_CST);
    int stored = total > PQM_MAX_RECORDS ? PQM_MAX_RECORDS : total;

    FILE *f = fopen(out_path, "a");
    if (!f)
        return;
    if (n_flushed == 0) {
        /* 시각을 한 번 읽는 데 드는 평균 시간: 1000번 읽어 걸린 시간을 1000으로 나눈다 */
        pqm_stamp first, last;
        pqm_now(&first);
        for (int k = 0; k < 999; k++)
            pqm_now(&last);
        pqm_now(&last);
        fprintf(f, "# pid=%d\n", (int)getpid());
        fprintf(f, "# stamp_cost_ns=%lld\n", (long long)((last.mono_ns - first.mono_ns) / 1000));
        fprintf(f, "# dropped=%d\n", total - stored);
        fprintf(f, "point,mono_ns,thread_cpu_ns,proc_cpu_ns,tid,handshake,local_guid,remote_guid\n");
    }
    for (int i = n_flushed; i < stored; i++) {
        const pqm_rec *r = &records[i];
        fprintf(f, "%s,%lld,%lld,%lld,%d,%lld,", r->point, (long long)r->t.mono_ns,
                (long long)r->t.tcpu_ns, (long long)r->t.pcpu_ns, r->tid, (long long)r->handshake);
        write_guid(f, r->local_guid);
        fputc(',', f);
        write_guid(f, r->remote_guid);
        fputc('\n', f);
    }
    n_flushed = stored;
    fclose(f);
}
