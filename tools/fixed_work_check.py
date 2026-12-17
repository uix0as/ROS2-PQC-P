# 새 프로세스에서 고정된 계산(SHA-256 반복)의 시간을 잰다: 시작 직후(cold)와 0.3초 계산 후(warm)
import hashlib, time, sys
def work():
    t=time.perf_counter_ns(); c=time.thread_time_ns()
    d=b"x"*4096
    for _ in range(600): d=hashlib.sha256(d).digest()*128
    return (time.perf_counter_ns()-t)/1e6, (time.thread_time_ns()-c)/1e6
cold=work()
end=time.perf_counter()+0.3
while time.perf_counter()<end: hashlib.sha256(b"y"*4096).digest()
warm=work()
print("%.3f %.3f %.3f %.3f"%(cold[0],cold[1],warm[0],warm[1]))
