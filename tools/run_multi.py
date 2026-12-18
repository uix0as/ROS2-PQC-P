#!/usr/bin/env python3
"""참여자 N개를 동시에 띄워 서로 인증하게 하고, 인증 한 건마다 단계 시각을 모은다 (연구 노트 30절).

한 번의 실행(run)
  1. 참여자 프로그램(pqm_participant) N개를 띄운다. 모두 같은 시작 시각에 참여자를 만든다.
  2. 전부 끝나면 각자 남긴 기록 파일을 읽어, 두 참여자의 식별값으로 인증을 짝짓는다.
     인증 한 건 = 개시자가 남긴 T1, T2, T5, T6 + 응답자가 남긴 T3, T4, T7, T8
  3. 성공이든 실패든 그대로 적는다. 지우거나 다시 하지 않는다.

실행 순서: 회차마다 (조건, N)의 모든 조합을 한 번씩, 무작위 순서로.

출력 (--out 폴더)
  meta.json        실행 환경, 빌드 식별값, 설정
  runs.csv         실행 한 번이 한 줄 (기대 건수, 완료 건수, 전체 완료 시간 등)
  handshakes.csv   인증 한 건이 한 줄 (T2~T8은 그 인증의 T1을 0으로 한 나노초)
  raw/<번호>/      기록 파일 원본과 프로그램 출력

사용 예 (OpenSSL 환경을 먼저 불러온 셸에서):
  python3 run_multi.py --rounds 20 --out /opt/out/multi20
"""
import argparse
import csv
import datetime
import glob
import json
import os
import random
import subprocess
import time

import run_handshakes as rh  # 같은 폴더의 1:1 실행 스크립트에서 공통 기능을 가져온다

POINTS = rh.POINTS
INITIATOR_POINTS = {"T1", "T2", "T5", "T6"}


def one_run(args, cond, n, raw_dir):
    build, cfg = rh.CONDITIONS[cond]
    os.makedirs(raw_dir)
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join([os.path.join(args.builds, build, "lib"),
                                       os.path.join(args.cyclone, "lib"),
                                       env.get("LD_LIBRARY_PATH", "")])
    env["CYCLONEDDS_URI"] = cfg
    env["PQ_DEBUG_LEVEL"] = "0"
    env["PQM_TRACE_DIR"] = raw_dir

    run = {"load1": rh.read_text("/proc/loadavg").split(" ")[0], "temp_c": rh.temperature_c(),
           "freq_khz": rh.cpu_freq_khz(), "n": n, "expected": n * (n - 1) // 2}
    start_at = time.time() + args.lead  # 모든 참여자가 이 시각에 참여자를 만든다
    procs = []
    with open(os.path.join(raw_dir, "out.log"), "w") as log:
        for _ in range(n):
            procs.append(subprocess.Popen([args.participant, str(args.hold), f"{start_at:.6f}"],
                                          cwd=args.pqsec, env=env, stdout=log, stderr=subprocess.STDOUT))
        exits = [rh.wait_or_kill(p, args.lead + args.hold + args.timeout) for p in procs]
    run["exit_ok"] = sum(1 for e in exits if e == "0")

    # 기록을 모아 (두 참여자의 식별값)으로 짝짓는다
    pairs, traces, costs, tids = {}, 0, [], {}
    for p in procs:
        path = os.path.join(raw_dir, f"pqm_{p.pid}.csv")
        if not os.path.exists(path):
            continue
        traces += 1
        rows, cost = rh.read_trace(path)
        costs.append(cost)
        tids[p.pid] = {r["tid"] for r in rows}
        for r in rows:
            key = tuple(sorted((r["local"], r["remote"])))
            pair = pairs.setdefault(key, {"marks": {}, "dups": 0, "wrong_side": 0})
            if r["point"] in pair["marks"]:
                pair["dups"] += 1  # 같은 지점이 다시 기록됨(재전송 등). 처음 것만 쓴다
                continue
            r["pid"] = p.pid
            pair["marks"][r["point"]] = r
    run["traces"] = traces
    run["stamp_cost_ns"] = max((int(c) for c in costs if c), default="")
    run["max_tids_per_proc"] = max((len(t) for t in tids.values()), default="")

    hs_rows = []
    for key, pair in sorted(pairs.items()):
        m = pair["marks"]
        problems = []
        missing = [p for p in POINTS if p not in m]
        if missing:
            problems.append("missing_" + "+".join(missing))
        if pair["dups"]:
            problems.append(f"dup{pair['dups']}")
        # 개시자 쪽 지점은 한 프로세스에서, 응답자 쪽 지점은 다른 프로세스에서 나와야 한다
        ipids = {m[p]["pid"] for p in m if p in INITIATOR_POINTS}
        rpids = {m[p]["pid"] for p in m if p not in INITIATOR_POINTS}
        if len(ipids) > 1 or len(rpids) > 1 or (ipids & rpids):
            problems.append("mixed_roles")
        row = {"status": "ok" if not problems else "fail:" + ";".join(problems),
               "initiator_pid": next(iter(ipids), ""), "replier_pid": next(iter(rpids), "")}
        if "T1" in m:
            row["T1_abs_ns"] = m["T1"]["mono"]
            for p in POINTS:
                row[p + "_ns"] = m[p]["mono"] - m["T1"]["mono"] if p in m else ""
        for a, b in rh.CPU_SEGMENTS:
            ok = a in m and b in m and m[a]["tid"] == m[b]["tid"] and m[a]["pid"] == m[b]["pid"]
            row[f"cpu_{a}{b}_ns"] = m[b]["tcpu"] - m[a]["tcpu"] if ok else ""
        hs_rows.append(row)

    done = [r for r in hs_rows if r["status"] == "ok" or r["status"].startswith("fail:dup")]
    complete = [r for r in hs_rows if all(r.get(p + "_ns", "") != "" for p in POINTS)]
    run["pairs_seen"] = len(hs_rows)
    run["pairs_complete"] = len(complete)
    run["pairs_with_dups"] = sum(1 for r in hs_rows if "dup" in r["status"])
    run["pairs_ok"] = sum(1 for r in hs_rows if r["status"] == "ok")
    if complete:
        first = min(r["T1_abs_ns"] for r in complete)
        last = max(r["T1_abs_ns"] + r["T8_ns"] for r in complete)
        run["completion_ns"] = last - first
        for r in hs_rows:
            if "T1_abs_ns" in r:
                r["T1_from_first_ns"] = r["T1_abs_ns"] - first
    problems = []
    if run["exit_ok"] != n:
        problems.append("exit")
    if traces != n:
        problems.append("no_trace")
    if len(complete) != run["expected"]:
        problems.append("incomplete")
    if len(done) != len(hs_rows):
        problems.append("bad_pairs")
    run["status"] = "ok" if not problems else "fail:" + ";".join(problems)
    return run, hs_rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rounds", type=int, required=True)
    ap.add_argument("--out", required=True, help="결과 폴더 (없어야 한다)")
    ap.add_argument("--conditions", default="classical,pq,pq_verify")
    ap.add_argument("--n", default="2,4,8,16", help="참여자 수 목록")
    ap.add_argument("--seed", type=int, default=20261217)
    ap.add_argument("--hold", type=float, default=4.0, help="참여자를 유지하는 초")
    ap.add_argument("--lead", type=float, default=0.5, help="프로그램을 띄운 뒤 참여자를 만들기까지의 초")
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--gap", type=float, default=0.5, help="실행 사이에 쉬는 초")
    ap.add_argument("--participant", default="/opt/tools/pqm_participant")
    ap.add_argument("--pqsec", default="/opt/pqsec-dds")
    ap.add_argument("--cyclone", default="/opt/release/cyclonedds_install")
    ap.add_argument("--builds", default="/opt/builds_release_pqm")
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    conds = args.conditions.split(",")
    ns = [int(x) for x in args.n.split(",")]
    args.out = os.path.abspath(args.out)
    os.makedirs(args.out)  # 이미 있으면 오류: 이전 결과를 덮어쓰지 않는다

    meta = {"started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "settings": vars(args), "machine": rh.machine_info(),
            "pqsec_commit": subprocess.run(["git", "-C", args.pqsec, "rev-parse", "HEAD"],
                                           capture_output=True, text=True).stdout.strip(),
            "plugin_sha256": {c: rh.sha256_of(glob.glob(os.path.join(
                args.builds, rh.CONDITIONS[c][0], "lib", "libdds_pqsec.so.*.*"))[0]) for c in conds},
            "participant_sha256": rh.sha256_of(args.participant)}

    run_fields = ["run", "round", "pos", "condition", "n", "status", "expected", "pairs_seen",
                  "pairs_complete", "pairs_ok", "pairs_with_dups", "exit_ok", "traces", "completion_ns",
                  "max_tids_per_proc", "stamp_cost_ns", "load1", "temp_c", "freq_khz"]
    hs_fields = (["run", "condition", "n", "status", "initiator_pid", "replier_pid", "T1_from_first_ns"]
                 + [p + "_ns" for p in POINTS] + [f"cpu_{a}{b}_ns" for a, b in rh.CPU_SEGMENTS])
    combos = [(c, n) for c in conds for n in ns]
    rng = random.Random(args.seed)
    run_no = 0
    with open(os.path.join(args.out, "runs.csv"), "w", newline="") as fr, \
         open(os.path.join(args.out, "handshakes.csv"), "w", newline="") as fh:
        wr = csv.DictWriter(fr, fieldnames=run_fields, extrasaction="ignore")
        wh = csv.DictWriter(fh, fieldnames=hs_fields, extrasaction="ignore")
        wr.writeheader()
        wh.writeheader()
        for rnd in range(1, args.rounds + 1):
            order = combos[:]
            rng.shuffle(order)
            for pos, (cond, n) in enumerate(order, 1):
                run_no += 1
                run, hs_rows = one_run(args, cond, n, os.path.join(args.out, "raw", f"{run_no:04d}"))
                run.update(run=run_no, round=rnd, pos=pos, condition=cond)
                wr.writerow(run)
                for r in hs_rows:
                    r.update(run=run_no, condition=cond, n=n)
                    wh.writerow(r)
                fr.flush()
                fh.flush()
                time.sleep(args.gap)
            print(f"round {rnd}/{args.rounds} done", flush=True)

    meta["finished"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    meta["machine"]["loadavg_end"] = rh.read_text("/proc/loadavg")
    with open(os.path.join(args.out, "meta.json"), "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
