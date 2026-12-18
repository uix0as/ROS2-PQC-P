# Raspberry Pi 5 작업 순서

노트북(Mac의 Docker)에서 한 측정을 Pi 5에서 같은 절차로 반복하기 위한 안내다.
명령은 위에서 아래로 한 줄씩 실행한다. `(Mac)`은 Mac의 터미널, `(Pi)`는 Pi에 접속한 터미널이다.

> **확인 상태.** 3번 이후의 설치·확인·측정 명령은 Pi와 같은 종류의 빈 Docker 컨테이너
> (Ubuntu 24.04, aarch64, CPU 4개, 메모리 4GB, 일반 사용자)에서 처음부터 끝까지 실행해 확인했다
> (`logs/31_setup_rehearsal/`). **실제 Pi 5에서는 아직 실행하지 않았다.** 1~2번(Ubuntu 설치,
> 첫 부팅)과 온도·전압 관련 항목은 Pi가 있어야 확인할 수 있다.

## 0. 준비물

| 물건 | 용도 |
|---|---|
| Pi 5 본체, 팬 케이스, 5.1V/5A 충전기 | |
| microSD 카드(64GB) 또는 외장 SSD | Pi의 저장 장치. Ubuntu와 프로그램이 들어간다 |
| 카드 리더기가 있는 USB-C 허브 | Mac에서 저장 장치에 Ubuntu를 써넣을 때 |
| 집 와이파이 | Pi가 프로그램을 내려받을 때 (설치 중에만 인터넷이 필요하다) |

## 1. Ubuntu 써넣기 (Mac)

1. Mac에 **Raspberry Pi Imager**를 설치한다 (raspberrypi.com/software).
2. 저장 장치를 Mac에 연결하고 Imager를 연다.
3. 장치: **Raspberry Pi 5** / 운영체제: **Other general-purpose OS → Ubuntu → Ubuntu Server 24.04 LTS (64-bit)** / 저장소: 연결한 카드(또는 SSD).
   - 저장소를 잘못 고르면 그 디스크가 지워진다. 용량을 보고 확인한다.
4. "설정을 편집"에서 다음을 직접 입력한다.
   - 호스트 이름: `pi5` (아무 이름이나 가능)
   - 사용자 이름과 암호: 직접 정한다
   - 무선 LAN: 집 와이파이 이름과 암호, 국가 `KR`
   - 서비스 탭: **SSH 사용**, 비밀번호 인증
5. 쓰기가 끝나면 저장 장치를 빼서 Pi에 꽂는다.

## 2. 첫 부팅과 접속

1. 충전기를 꽂으면 켜진다. 첫 부팅은 2~3분 걸린다.
2. (Mac) 접속한다. `사용자이름`은 위에서 정한 것으로 바꾼다.
   ```bash
   ssh 사용자이름@pi5.local
   ```
   `pi5.local`로 안 되면 공유기 관리 화면에서 Pi의 IP 주소를 찾아 그 주소로 접속한다.
3. (Pi) 기계 상태를 확인한다.
   ```bash
   cat /proc/device-tree/model; echo; uname -m; nproc; free -h | sed -n 2p
   ```
   `Raspberry Pi 5`, `aarch64`, `4`, 메모리 약 4GB가 나와야 한다.
4. (Pi) 전압 부족 기록을 확인한다.
   ```bash
   sudo dmesg | grep -i -E "volt|throttl" ; vcgencmd get_throttled
   ```
   - `throttled=0x0`이면 정상이다. 다른 값이면 충전기나 선 문제이므로 **측정을 시작하지 않는다.**
   - `vcgencmd`가 없다고 나오면 `sudo apt install -y libraspberrypi-bin`으로 설치한다 (패키지 이름은 미확인. 안 되면 `dmesg` 결과만 본다).

## 3. 설치 (Pi)

```bash
sudo apt update && sudo apt install -y git
```
```bash
git clone <이 저장소의 GitHub 주소> ROS2-PQC-P && cd ROS2-PQC-P
```
```bash
bash tools/setup_env.sh --log-dir logs/pi5_setup
```

- `<이 저장소의 GitHub 주소>`는 이 문서가 들어 있는 저장소의 주소로 바꾼다.
- 8단계를 차례로 실행하고, 각 단계의 출력을 `logs/pi5_setup/`에 남긴다.
- 가장 오래 걸리는 것은 3단계(OpenSSL 빌드)다. Pi에서의 소요 시간은 아직 모른다 (노트북의 컨테이너에서는 3단계 185초, 전체 약 4분).
- **중간에 멈추면** 같은 명령을 다시 실행한다. 끝난 단계는 건너뛴다.
- 실패하면 마지막에 나온 로그 파일 이름을 확인하고, 그 파일의 끝부분을 본다.

## 4. 동작 확인 (Pi)

```bash
source /opt/oqs_openssl3/setup_env.sh
```
```bash
python3 tools/check_env.py --out /opt/out/pi5_check
```

여섯 시험이 모두 "일치"여야 한다. 하나라도 "불일치"면 측정하지 않는다.

| 시험 | 기대 |
|---|---|
| 맞는 인증서 / 고전, PQC 원본, PQC 검증 포함 | 성공 2회씩 |
| 틀린 인증서 / 고전 | 거부 |
| 틀린 인증서 / PQC 원본 | 통과 (원본은 인증서를 확인하지 않는다) |
| 틀린 인증서 / PQC 검증 포함 | 거부 |

같은 출력에 CPU 주파수 설정, 온도, 고정 계산 확인이 함께 나온다. 이 값은 포스터의 "실험 환경"에 쓴다.

## 5. 측정 (Pi)

측정 중에는 Pi에서 다른 작업을 하지 않는다. 케이스의 팬이 돌고 있는지 본다.

아래 소요 시간은 노트북 기준이다. 한 번 실행에 기다리는 시간이 대부분이라 Pi에서도 비슷할 것으로 예상한다(미확인).

**5-1. 예비 측정 (조건당 30회, 약 4분).** 값이 얼마나 흩어지는지 먼저 본다.
```bash
python3 tools/run_handshakes.py --rounds 30 --out /opt/out/pi5_pilot30 --note "Pi 5 pilot"
```
```bash
python3 tools/summarize_runs.py /opt/out/pi5_pilot30/runs.csv
```

**5-2. 본 측정 (조건당 200회, 약 25~30분).**
```bash
python3 tools/run_handshakes.py --rounds 200 --out /opt/out/pi5_main200 --note "Pi 5 main"
```
```bash
python3 tools/summarize_runs.py /opt/out/pi5_main200/runs.csv
```

**5-3. 암호 연산 벤치마크 (약 5분).**
```bash
python3 tools/run_crypto_bench.py --reps 40 --out /opt/out/pi5_bench40
```
```bash
python3 tools/summarize_bench.py /opt/out/pi5_bench40/bench.csv /opt/out/pi5_main200/runs.csv
```

**5-4. 참여자 수 실험 (약 20분).** 참여자 2, 4, 8, 16개를 동시에 띄운다. Pi 5는 CPU가 4개라 8개부터는 CPU가 모자란 조건이다.
```bash
python3 tools/run_multi.py --rounds 30 --hold 2.0 --out /opt/out/pi5_multi30 --note "Pi 5 multi"
```
```bash
python3 tools/summarize_multi.py /opt/out/pi5_multi30
```

실패한 실행이 나와도 지우거나 다시 돌려 덮어쓰지 않는다. `runs.csv`에 실패로 남는다.

## 6. 결과를 Mac으로 가져오기 (Mac)

저장소 폴더에서 실행한다. `사용자이름`은 바꾼다.

```bash
scp -r 사용자이름@pi5.local:/opt/out/pi5_check 사용자이름@pi5.local:/opt/out/pi5_pilot30 사용자이름@pi5.local:/opt/out/pi5_main200 사용자이름@pi5.local:/opt/out/pi5_bench40 사용자이름@pi5.local:/opt/out/pi5_multi30 logs/
```
```bash
scp -r 사용자이름@pi5.local:ROS2-PQC-P/logs/pi5_setup logs/
```

## 노트북 측정과 달라지는 점 (포스터의 한계에 적을 것)

- 노트북은 Docker 컨테이너(가상 머신) 안, Pi는 Ubuntu를 직접 실행한다.
- 노트북에서는 관리자(root), Pi에서는 일반 사용자로 실행한다.
- 인증서는 기계마다 새로 만든다. 알고리즘과 크기는 같고 키 값만 다르다.
- Pi는 CPU 주파수를 부하에 따라 바꾼다(설정값은 4번의 출력에 나온다). 이 설정을 그대로 둘지 고정할지는 연구자가 정한다.
