#!/usr/bin/env python3
"""참여자 수 실험의 사후 분석 (결과를 본 뒤에 추가한 것. 연구 노트 30절의 사전 기준과 구분한다).

[A] 대기 ÷ (N−1): 상대 한 명당 대기 시간. 일정하면 대기가 상대 수에 비례한다는 뜻이다.
[B] 프로세스의 인증 스레드가 계산에 쓴 시간 ÷ 실행의 전체 완료 시간 (바쁜 비율).
    높으면 대기의 대부분이 "상대가 다른 인증을 계산하는 동안 기다린 것"이라는 뜻이다.
[C] 개시자의 첫 구간(T1–T2): 그 프로세스가 처음 시작한 인증과 그 뒤 인증의 비교.

사용법: python3 tools/analyze_multi_posthoc.py logs/이름
"""
import csv
import statistics as st
import sys
from collections import defaultdict

folder = sys.argv[1]
hs = [h for h in csv.DictReader(open(f"{folder}/handshakes.csv")) if h["T8_ns"] != ""]
runs = {r["run"]: r for r in csv.DictReader(open(f"{folder}/runs.csv"))}
conds = ["classical", "pq", "pq_verify"]
ns = sorted({int(h["n"]) for h in hs})
by_run = defaultdict(list)
for h in hs:
    by_run[h["run"]].append(h)

def seg(h, a, b):
    return (int(h[f"T{b}_ns"]) - int(h[f"T{a}_ns"])) / 1e6

A, B, C1, C2 = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
for run, rows in by_run.items():
    c, n = rows[0]["condition"], int(rows[0]["n"])
    waits = [seg(h, 2, 3) + seg(h, 4, 5) + seg(h, 6, 7) for h in rows]
    A[(c, n)].append(st.median(waits) / (n - 1))
    busy = defaultdict(float)  # 프로세스별 계산 시간 합
    for h in rows:
        busy[h["initiator_pid"]] += seg(h, 1, 2) + seg(h, 5, 6)
        busy[h["replier_pid"]] += seg(h, 3, 4) + seg(h, 7, 8)
    completion = int(runs[run]["completion_ns"]) / 1e6
    B[(c, n)].append(st.median(busy.values()) / completion)
    first_t1 = {}  # 프로세스별로 가장 먼저 시작한 인증
    for h in sorted(rows, key=lambda h: int(h["T1_from_first_ns"])):
        first_t1.setdefault(h["initiator_pid"], h)
    firsts = [seg(h, 1, 2) for h in rows if first_t1[h["initiator_pid"]] is h]
    laters = [seg(h, 1, 2) for h in rows if first_t1[h["initiator_pid"]] is not h]
    C1[(c, n)].append(st.median(firsts))
    if laters:
        C2[(c, n)].append(st.median(laters))

print(f"폴더: {folder}  (사후 분석)")
print("\n[A] 상대 한 명당 대기 = 인증 1건의 대기 ÷ (N−1)  (ms, 실행별 값의 중앙값)")
print(f"  {'조건':<10}" + "".join(f"{'N=' + str(n):>9}" for n in ns))
for c in conds:
    print(f"  {c:<10}" + "".join(f"{st.median(A[(c, n)]):>9.2f}" for n in ns))
print("\n[B] 인증 스레드의 바쁜 비율 = 프로세스의 계산 시간 합 ÷ 전체 완료 시간 (프로세스 중앙값의 중앙값)")
print(f"  {'조건':<10}" + "".join(f"{'N=' + str(n):>9}" for n in ns))
for c in conds:
    print(f"  {c:<10}" + "".join(f"{st.median(B[(c, n)]):>9.0%}" for n in ns))
print("\n[C] 개시자의 T1–T2 (ms): 프로세스의 첫 인증 / 그 뒤 인증")
print(f"  {'조건':<10}" + "".join(f"{'N=' + str(n):>16}" for n in ns))
for c in conds:
    cells = []
    for n in ns:
        later = f"{st.median(C2[(c, n)]):.2f}" if C2[(c, n)] else "-"
        cells.append(f"{st.median(C1[(c, n)]):.2f} / {later}")
    print(f"  {c:<10}" + "".join(f"{x:>16}" for x in cells))
