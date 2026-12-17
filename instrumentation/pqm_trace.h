/*
 * pqm_trace.h — 핸드셰이크 단계 시각 기록 (측정용으로 추가한 코드)
 *
 * pqsec-dds v0.1.0 원본에는 없는 파일이다. 암호 연산이나 인증 판단에는 관여하지 않고,
 * 정해진 지점을 지날 때의 시각만 메모리에 적어 두었다가 프로그램이 끝날 때 파일로 쓴다.
 *
 * 환경 변수 PQM_TRACE_DIR 이 없으면 아무 일도 하지 않는다.
 */
#ifndef PQM_TRACE_H
#define PQM_TRACE_H

#include <stdint.h>

/* 한 지점에서 읽은 시각 세 가지 (단위: 나노초) */
typedef struct {
    int64_t mono_ns; /* 경과 시간. 시스템 전체가 같은 시계를 쓰므로 프로세스끼리 비교할 수 있다 */
    int64_t tcpu_ns; /* 이 스레드가 CPU를 실제로 사용한 누적 시간 */
    int64_t pcpu_ns; /* 이 프로세스 전체가 CPU를 사용한 누적 시간 */
} pqm_stamp;

void pqm_init(void);          /* 플러그인이 시작될 때 한 번 */
void pqm_now(pqm_stamp *s);   /* 지금 시각을 읽기만 한다 */
void pqm_record(const char *point, const pqm_stamp *s, int64_t handshake, const void *local_guid,
                const void *remote_guid); /* 읽어 둔 시각에 이름표를 붙여 메모리에 저장 */
void pqm_mark(const char *point, int64_t handshake, const void *local_guid,
              const void *remote_guid);   /* pqm_now + pqm_record 를 한 번에 */
void pqm_flush(void);         /* 플러그인이 끝날 때 파일로 쓴다 */

#endif /* PQM_TRACE_H */
