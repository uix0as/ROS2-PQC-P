#!/usr/bin/env python3
"""1:1 핸드셰이크를 조건별로 반복 실행하고 단계 시각을 한 표로 모은다.

한 번의 실행(run)
  1. 구독자를 띄우고 잠시 기다린 뒤 발행자를 띄운다. 둘 다 매번 새 프로세스다.
  2. 두 프로세스가 끝나면 각자 남긴 기록 파일(pqm_<pid>.csv)을 읽어 T1~T8을 한 줄로 합친다.
  3. 성공이든 실패든 runs.csv 에 한 줄을 쓴다. 실패한 실행을 지우거나 다시 하지 않는다.

실행 순서
  한 회차(round)마다 모든 조건을 한 번씩, 무작위 순서로 실행한다.
  (조건을 몰아서 실행하면 시간에 따른 컴퓨터 상태 변화가 조건 차이와 섞인다.)
  무작위 순서는 --seed 값으로 정해지므로 같은 값이면 같은 순서가 나온다.

출력 (--out 폴더)
  meta.json   실행 환경, 빌드 식별값, 설정
  runs.csv    실행 한 번이 한 줄 (시각은 T1을 0으로 한 나노초)
  raw/<번호>/ 기록 파일 원본과 두 프로그램의 출력

사용 예 (OpenSSL 환경을 먼저 불러온 셸에서):
  source /opt/oqs_openssl3/setup_env.sh
  python3 run_handshakes.py --rounds 30 --out /opt/out/pilot30
외부 라이브러리를 쓰지 않는다.
"""
import argparse
import csv
import datetime
import glob
import hashlib
import json
import os
import platform
import random
import subprocess
import time

POINTS = ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"]
CPU_SEGMENTS = [("T1", "T2"), ("T3", "T4"), ("T5", "T6"), ("T7", "T8")]  # 계산 구간

# 조건 이름 → (플러그인 빌드 폴더, 설정 파일)
CONDITIONS = {
    "classical": ("classical_ecdh_p256", "config/cyclonedds/custom_auth_plugin.xml"),
    "pq": ("pq_mlkem512", "config/cyclonedds/custom_auth_plugin_mldsa44.xml"),
    "pq_verify": ("pq_mlkem512_verify", "config/cyclonedds/custom_auth_plugin_mldsa44.xml"),
}


def read_text(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def temperature_c():
    """CPU 온도(섭씨). 읽을 수 없는 환경(예: Docker)에서는 빈 값."""
    raw = read_text("/sys/class/thermal/thermal_zone0/temp")
    return f"{int(raw) / 1000:.1f}" if raw.isdigit() else ""


def cpu_freq_khz():
    """CPU 0의 현재 동작 주파수(kHz). 읽을 수 없는 환경(예: Docker)에서는 빈 값."""
    return read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")


def throttled():
    """Raspberry Pi의 전압 부족·속도 제한 기록(0x0이면 문제 없음). 다른 기계에서는 빈 값."""
    try:
        return subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def machine_info():
    cpufreq = "/sys/devices/system/cpu/cpu0/cpufreq/"
    return {"arch": platform.machine(), "kernel": platform.release(),
            "cpus": len(os.sched_getaffinity(0)),  # 이 프로세스가 쓸 수 있는 CPU 수
            "os": read_text("/etc/os-release").split("\n")[0:2],
            "mem_total": read_text("/proc/meminfo").split("\n")[0],
            "model": read_text("/proc/device-tree/model").strip("\x00"),
            "cpu_governor": read_text(cpufreq + "scaling_governor"),
            "cpu_freq_min_khz": read_text(cpufreq + "scaling_min_freq"),
            "cpu_freq_max_khz": read_text(cpufreq + "scaling_max_freq"),
            "temp_c_start": temperature_c(), "throttled_start": throttled(),
            "loadavg_start": read_text("/proc/loadavg")}


def read_trace(path):
    """기록 파일 하나 → (기록 목록, 시각 1회 읽기 비용)"""
    rows, cost = [], ""
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("# stamp_cost_ns="):
                cost = line.split("=")[1]
            elif line and not line.startswith("#") and not line.startswith("point,"):
                p, mono, tcpu, pcpu, tid, _hs, lguid, rguid = line.split(",")
                rows.append({"point": p, "mono": int(mono), "tcpu": int(tcpu), "tid": tid,
                             "local": lguid, "remote": rguid})
    return rows, cost


def wait_or_kill(proc, seconds):
    """끝날 때까지 기다린다. 시간 안에 안 끝나면 강제로 끝내고 'timeout'을 돌려준다."""
    try:
        return str(proc.wait(timeout=seconds))
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        return "timeout"


def one_run(args, cond, raw_dir):
    build, cfg = CONDITIONS[cond]
    os.makedirs(raw_dir)
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join([os.path.join(args.builds, build, "lib"),
                                       os.path.join(args.cyclone, "lib"),
                                       env.get("LD_LIBRARY_PATH", "")])
    env["CYCLONEDDS_URI"] = cfg
    env["PQ_DEBUG_LEVEL"] = "0"      # 로그 끔 (숫자로 줘야 한다)
    env["PQM_TRACE_DIR"] = raw_dir   # 단계 시각 기록 켬

    builtin_csv = os.path.normpath(os.path.join(args.pqsec, "../../handshake_times.csv"))
    builtin_before = len(read_text(builtin_csv).splitlines())

    out = {"load1": read_text("/proc/loadavg").split(" ")[0], "temp_c": temperature_c(),
           "freq_khz": cpu_freq_khz()}
    with open(os.path.join(raw_dir, "sub.log"), "w") as fs, \
         open(os.path.join(raw_dir, "pub.log"), "w") as fp:
        sub = subprocess.Popen([os.path.join(args.cyclone, "bin", "HelloworldSubscriber")],
                               cwd=args.pqsec, env=env, stdout=fs, stderr=subprocess.STDOUT)
        time.sleep(args.start_delay)
        pub_env = dict(env, CYCLONEDDS_URI=args.pub_config) if args.pub_config else env
        pub = subprocess.Popen([os.path.join(args.cyclone, "bin", "HelloworldPublisher")],
                               cwd=args.pqsec, env=pub_env, stdout=fp, stderr=subprocess.STDOUT)
        out["pub_exit"] = wait_or_kill(pub, args.timeout)
        out["sub_exit"] = wait_or_kill(sub, args.timeout)
    out["received"] = read_text(os.path.join(raw_dir, "sub.log")).count("Received")

    builtin_lines = read_text(builtin_csv).splitlines()[builtin_before:]
    out["builtin_ms"] = builtin_lines[0] if len(builtin_lines) == 1 else ""

    # 두 프로세스의 기록을 합친다
    marks, costs, problems = {}, [], []
    for role, proc in (("pub", pub), ("sub", sub)):
        path = os.path.join(raw_dir, f"pqm_{proc.pid}.csv")
        if not os.path.exists(path):
            problems.append(f"no_trace_{role}")
            continue
        rows, cost = read_trace(path)
        costs.append(cost)
        for r in rows:
            if r["point"] in marks:
                problems.append(f"dup_{r['point']}")
            r["role"] = role
            marks[r["point"]] = r
    missing = [p for p in POINTS if p not in marks]
    if missing:
        problems.append("missing_" + "+".join(missing))
    if out["pub_exit"] != "0" or out["sub_exit"] != "0":
        problems.append("exit")
    if out["received"] != 1:
        problems.append("not_received")
    out["status"] = "ok" if not problems else "fail:" + ";".join(sorted(set(problems)))

    out["initiator"] = marks["T1"]["role"] if "T1" in marks else ""
    out["stamp_cost_ns"] = max((int(c) for c in costs if c), default="")
    if "T1" in marks:
        t0 = marks["T1"]["mono"]
        for p in POINTS:
            out[p + "_ns"] = marks[p]["mono"] - t0 if p in marks else ""
    for a, b in CPU_SEGMENTS:  # 같은 스레드에서 찍힌 경우에만 CPU 시간 차이가 의미 있다
        ok = a in marks and b in marks and marks[a]["tid"] == marks[b]["tid"] \
            and marks[a]["role"] == marks[b]["role"]
        out[f"cpu_{a}{b}_ns"] = marks[b]["tcpu"] - marks[a]["tcpu"] if ok else ""
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rounds", type=int, required=True, help="회차 수 (조건당 반복 횟수)")
    ap.add_argument("--out", required=True, help="결과 폴더 (없어야 한다)")
    ap.add_argument("--conditions", default="classical,pq,pq_verify")
    ap.add_argument("--seed", type=int, default=20261217, help="실행 순서를 정하는 값")
    ap.add_argument("--pqsec", default="/opt/pqsec-dds", help="pqsec-dds 폴더 (실행 위치)")
    ap.add_argument("--cyclone", default="/opt/release/cyclonedds_install")
    ap.add_argument("--builds", default="/opt/builds_release_pqm")
    ap.add_argument("--start-delay", type=float, default=1.5, help="구독자를 띄운 뒤 기다리는 초")
    ap.add_argument("--timeout", type=float, default=10.0, help="프로그램 하나를 기다리는 최대 초")
    ap.add_argument("--gap", type=float, default=0.5, help="실행 사이에 쉬는 초")
    ap.add_argument("--note", default="", help="이 측정에 대한 메모")
    ap.add_argument("--pub-config", default="",
                    help="발행자만 이 설정 파일을 쓴다 (틀린 인증서로 실패 기록을 시험할 때)")
    args = ap.parse_args()

    conds = args.conditions.split(",")
    for c in conds:
        if c not in CONDITIONS:
            ap.error(f"모르는 조건: {c}")
    args.out = os.path.abspath(args.out)  # 두 프로그램은 다른 폴더에서 실행되므로 절대 경로로
    os.makedirs(args.out)  # 이미 있으면 오류: 이전 결과를 덮어쓰지 않는다

    meta = {
        "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "settings": vars(args),
        "machine": machine_info(),
        "pqsec_commit": subprocess.run(["git", "-C", args.pqsec, "rev-parse", "HEAD"],
                                       capture_output=True, text=True).stdout.strip(),
        "pqsec_source_modified": subprocess.run(["git", "-C", args.pqsec, "status", "--short"],
                                                capture_output=True, text=True).stdout.strip(),
        "plugin_sha256": {c: sha256_of(glob.glob(os.path.join(
            args.builds, CONDITIONS[c][0], "lib", "libdds_pqsec.so.*.*"))[0]) for c in conds},
    }

    fields = (["run", "round", "pos", "condition", "status", "initiator", "pub_exit", "sub_exit",
               "received"] + [p + "_ns" for p in POINTS] +
              [f"cpu_{a}{b}_ns" for a, b in CPU_SEGMENTS] +
              ["builtin_ms", "stamp_cost_ns", "load1", "temp_c", "freq_khz"])
    rng = random.Random(args.seed)
    run_no = 0
    with open(os.path.join(args.out, "runs.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for rnd in range(1, args.rounds + 1):
            order = conds[:]
            rng.shuffle(order)
            for pos, cond in enumerate(order, 1):
                run_no += 1
                row = one_run(args, cond, os.path.join(args.out, "raw", f"{run_no:04d}"))
                row.update(run=run_no, round=rnd, pos=pos, condition=cond)
                w.writerow(row)
                f.flush()
                time.sleep(args.gap)
            print(f"round {rnd}/{args.rounds} done", flush=True)

    meta["finished"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    meta["machine"]["loadavg_end"] = read_text("/proc/loadavg")
    meta["machine"]["temp_c_end"] = temperature_c()
    meta["machine"]["throttled_end"] = throttled()
    with open(os.path.join(args.out, "meta.json"), "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
