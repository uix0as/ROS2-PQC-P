#!/usr/bin/env python3
"""참여자 수 실험(run_multi.py)의 결과를 연구 노트 30절의 판정 기준에 따라 요약한다.

인증 한 건마다:  전체 = T8−T1,  계산 = 계산 구간 4개의 합,  대기 = 전체 − 계산
한 실행 안의 인증들은 서로 독립이 아니므로, 먼저 실행마다 중앙값을 구하고
그 값들의 중앙값(과 사분위 범위)을 조건·참여자 수별 대표값으로 쓴다.

사용법: python3 tools/summarize_multi.py logs/이름   (runs.csv 와 handshakes.csv 가 있는 폴더)
"""
import csv
import math
import statistics as st
import sys
from collections import defaultdict

POINTS = [f"T{i}" for i in range(1, 9)]
CPU_KEYS = ["cpu_T1T2_ns", "cpu_T3T4_ns", "cpu_T5T6_ns", "cpu_T7T8_ns"]


def q(values, p):
    """사분위수 (값이 적으면 가장 가까운 값)"""
    s = sorted(values)
    return s[min(len(s) - 1, max(0, round(p * (len(s) - 1))))]


def med_iqr(values):
    return f"{st.median(values):7.2f} ({q(values, 0.25):.2f}–{q(values, 0.75):.2f})"


def main(folder):
    runs = list(csv.DictReader(open(f"{folder}/runs.csv")))
    hs = list(csv.DictReader(open(f"{folder}/handshakes.csv")))
    conds = sorted({r["condition"] for r in runs}, key=["classical", "pq", "pq_verify"].index)
    ns = sorted({int(r["n"]) for r in runs})

    # 인증 한 건의 값 계산 (완전한 기록만)
    per_run = defaultdict(lambda: defaultdict(list))  # (cond, n) → run → [(전체, 계산, 대기, CPU대기)]
    for h in hs:
        if any(h[p + "_ns"] == "" for p in POINTS):
            continue
        t = [int(h[p + "_ns"]) for p in POINTS]
        compute = (t[1] - t[0]) + (t[3] - t[2]) + (t[5] - t[4]) + (t[7] - t[6])
        cpu = sum(int(h[k]) for k in CPU_KEYS) if all(h[k] != "" for k in CPU_KEYS) else None
        per_run[(h["condition"], int(h["n"]))][h["run"]].append(
            (t[7] / 1e6, compute / 1e6, (t[7] - compute) / 1e6,
             (compute - cpu) / 1e6 if cpu is not None else None))

    print(f"폴더: {folder}")
    print("\n[1] 실행 상태 (실패도 그대로 센다)")
    print(f"  {'조건':<10}{'N':>3}{'실행':>5}{'정상':>5}{'기대 건수':>8}{'완료 건수(중앙값)':>14}{'재기록된 인증':>10}{'스레드/프로세스':>10}")
    for c in conds:
        for n in ns:
            rs = [r for r in runs if r["condition"] == c and int(r["n"]) == n]
            ok = sum(1 for r in rs if r["status"] == "ok")
            done = st.median(int(r["pairs_complete"]) for r in rs)
            dups = sum(int(r["pairs_with_dups"]) for r in rs)
            tids = max(int(r["max_tids_per_proc"] or 0) for r in rs)
            print(f"  {c:<10}{n:>3}{len(rs):>5}{ok:>5}{n * (n - 1) // 2:>8}{done:>14.0f}{dups:>10}{tids:>10}")

    print("\n[2] 인증 1건당 (ms). 실행별 중앙값들의 중앙값 (사분위 범위)")
    print(f"  {'조건':<10}{'N':>3}  {'전체':<22}{'계산':<22}{'대기':<22}{'대기 비율':>7}{'계산 중 CPU 대기':>12}")
    table = {}
    for c in conds:
        for n in ns:
            groups = per_run[(c, n)]
            if not groups:
                continue
            tot = [st.median(v[0] for v in g) for g in groups.values()]
            comp = [st.median(v[1] for v in g) for g in groups.values()]
            wait = [st.median(v[2] for v in g) for g in groups.values()]
            cpuw = [st.median(v[3] for v in g if v[3] is not None) for g in groups.values()
                    if any(v[3] is not None for v in g)]
            share = st.median(w / t for w, t in zip(wait, tot))
            table[(c, n)] = (st.median(tot), st.median(comp), st.median(wait), share)
            print(f"  {c:<10}{n:>3}  {med_iqr(tot):<22}{med_iqr(comp):<22}{med_iqr(wait):<22}{share:>7.0%}"
                  f"{st.median(cpuw) if cpuw else float('nan'):>12.3f}")
        print()

    print("[3] 실행 1회의 전체 완료 시간 (ms): 가장 이른 T1부터 가장 늦은 T8까지")
    print(f"  {'조건':<10}" + "".join(f"{'N=' + str(n):>22}" for n in ns))
    for c in conds:
        cells = []
        for n in ns:
            v = [int(r["completion_ns"]) / 1e6 for r in runs
                 if r["condition"] == c and int(r["n"]) == n and r["completion_ns"]]
            cells.append(f"{med_iqr(v):>22}" if v else f"{'-':>22}")
        print(f"  {c:<10}" + "".join(cells))

    print("\n[4] 판정 (기준은 연구 노트 30절. 주된 판정은 N ≤ 8)")
    for c in conds:
        have = [n for n in ns if (c, n) in table]
        dominated = [n for n in have if table[(c, n)][2] > table[(c, n)][1]]
        main_ns = [n for n in have if n <= 8]
        line = f"  {c:<10} 기준 1(대기 > 계산인 N): {dominated if dominated else '없음'}"
        if len(main_ns) >= 2:  # 기준 2: log t 대 log(N−1) 의 기울기 (최소제곱)
            xs = [math.log(n - 1) for n in main_ns]
            ys = [math.log(table[(c, n)][0]) for n in main_ns]
            mx, my = st.mean(xs), st.mean(ys)
            k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
            reading = "영향 거의 없음" if k < 0.1 else ("증가하지만 비례 이하" if k <= 1 else "비례보다 빠른 증가")
            line += f" | 기준 2: 기울기 k = {k:.2f} (N={main_ns}) → {reading}"
        print(line)
    if "classical" in conds:
        print("\n  보조: 고전 대비 증가분에서 계산과 대기가 차지하는 몫 (인증 1건당 중앙값 기준)")
        for c in conds:
            if c == "classical":
                continue
            for n in ns:
                if (c, n) in table and ("classical", n) in table:
                    d = [table[(c, n)][i] - table[("classical", n)][i] for i in range(3)]
                    both = d[1] + d[2]  # 중앙값끼리의 차이라 전체 차이와 정확히 같지는 않다
                    print(f"    {c:<10} N={n:<3} 전체 {d[0]:+.2f} / 계산 {d[1]:+.2f} / 대기 {d[2]:+.2f}"
                          + (f"  (계산+대기 중 대기 몫 {d[2] / both:.0%})" if both > 0 else ""))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
