/*
 * pqm_participant.c — DDS 참여자 하나를 만들고, 정해진 시간 뒤에 끝나는 프로그램.
 *
 * 참여자 수 실험(연구 노트 30절)에 쓴다. 인증(핸드셰이크)은 토픽이나 메시지와 무관하게
 * 참여자끼리 서로를 발견했을 때 일어나므로, 참여자만 만들면 된다.
 * 이 프로그램을 N개 띄우면 서로 전부 인증해서 N(N-1)/2건의 핸드셰이크가 생긴다.
 *
 * 사용법: pqm_participant <유지 시간(초)> [시작 시각(1970년 기준 초)]
 *   시작 시각을 주면 그 시각까지 기다렸다가 참여자를 만든다.
 *   여러 프로그램에 같은 시작 시각을 주면 참여자가 거의 동시에 만들어진다.
 * 보안 설정은 환경 변수 CYCLONEDDS_URI 가 가리키는 설정 파일에서 읽는다.
 */
#include "dds/dds.h"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "사용법: %s <유지 시간(초)> [시작 시각]\n", argv[0]);
        return 2;
    }
    double hold = atof(argv[1]);
    if (argc > 2) { /* 시작 시각까지 기다린다 */
        double start_at = atof(argv[2]);
        struct timespec now;
        clock_gettime(CLOCK_REALTIME, &now);
        double wait = start_at - ((double)now.tv_sec + (double)now.tv_nsec / 1e9);
        if (wait > 0) {
            struct timespec ts = {(time_t)wait, (long)((wait - (double)(time_t)wait) * 1e9)};
            nanosleep(&ts, NULL);
        }
    }
    dds_entity_t participant = dds_create_participant(DDS_DOMAIN_DEFAULT, NULL, NULL);
    if (participant < 0) {
        fprintf(stderr, "참여자를 만들지 못함: %s\n", dds_strretcode(-participant));
        return 1;
    }
    dds_sleepfor((dds_duration_t)(hold * 1e9)); /* 이 동안 다른 참여자들과 인증한다 */
    dds_delete(participant);                    /* 플러그인이 끝나면서 단계 시각 기록을 파일로 쓴다 */
    return 0;
}
