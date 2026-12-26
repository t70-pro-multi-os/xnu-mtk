# T70 Pro XNU 복구와 개발 순서

## 한 번만 준비할 것

[공개 원본 저장소](https://github.com/t70-pro-multi-os/xnu-mtk)의 `t70pro` 브랜치를 빌더의 `~/src/xnu-mtk` 한 곳에 둔다.
기존 소스가 남아 있으면 그 위치에서 계속한다. 기준 커밋은
`53bc420e5acda41c1689f6690a85841393a347cf`이고 전체 이력이 필요하다.
이전 작업 폴더의 링크도 같은 소스를 가리킨다. origin은 조직 포크이며 upstream은
[woaphone/xnu-mtk](https://github.com/woaphone/xnu-mtk)다. 새 환경에서만 다음 명령을 사용한다.

```sh
git clone --single-branch --branch t70pro https://github.com/t70-pro-multi-os/xnu-mtk.git ~/src/xnu-mtk
git -C ~/src/xnu-mtk remote add upstream https://github.com/woaphone/xnu-mtk.git
```

기존 작업 폴더에서는 `git pull --ff-only origin t70pro`로 갱신한다.
[Himax 터치 드라이버](https://github.com/t70-pro-multi-os/t70pro-himax-touch)는 별도 저장소에서 관리한다.

연동 코드는 [Mu-Silicium의 XNU 디렉터리](https://github.com/t70-pro-multi-os/Mu-Silicium/tree/t70pro/Platforms/Teclast/t70proPkg/Xnu)에 있다.
그곳의 RECOVERY.md에 적힌 도구, 순정 DTB, 원본 입력과 EFI부터 준비한다.
Ubuntu arm64에서 GCC, Clang, LLVM, QEMU, GDB, dtc와 Python 가상환경의 Unicorn을 쓴다.
모든 ABI가 같은 커널을 사용한다. `~/out/t70pro-xnu`를 비워도 Git과 고정 입력으로 재생성한다.
아래 명령은 실제 기기와 통신하지 않는다.

```sh
cd ~/teclast-t70pro
mkdir -p ~/out/t70pro-xnu/analysis
Mu-Silicium/Resources/Scripts/with-build-lock T70Pro "Kernel profile" -- \
  .venv/bin/python -B ~/src/xnu-mtk/tests/t70pro/verify-profile.py \
  --report ~/out/t70pro-xnu/analysis/profile.json
cd Mu-Silicium
pkg=Platforms/Teclast/t70proPkg
bash "$pkg/build.sh" xnuqemu
bash "$pkg/build.sh" xnuboot
bash "$pkg/build.sh" xnuboot-macos
for os in ios macos; do
  for cpu in cortex-a55 cortex-a76; do
    python3 -B "$pkg/Xnu/qemu-check.py" --os "$os" --cpu "$cpu"
  done
done
```

`ios`는 iPadOS 17 계열의 빌드 ABI다. `macos`는 macOS 14용 Darwin 23 ABI다.
두 경우 모두 4 KiB 페이지, ARMv8.2-A, 일반 arm64를 사용한다.
기본 커널 검사는 초기화 확인용이다. XNU 자체에는 Apple의 전체 사용자 공간이 들어 있지 않다.

## 이식 근거

* [Darwin on ARM](https://github.com/darwin-on-arm/xnu)은 보드별 머신 구성을 분리했다.
  T70PRO도 전용 MASTER와 헤더를 사용해 CPU 번호, 메모리와 컴파일 옵션을 선택한다.
* [UniXNU의 단계별 절차](https://unixnu.com/porting/bring-up)에 따라 EFI 인계, 커널, 디스크, 사용자 공간을 각각 검증한다.
* [Redmi Pad yunluo](https://github.com/woaphone/UniXNU-yunluo)는 같은 MT6789에 같은 XNU 커밋과 iPadOS 17.7.11을 쓴다.
  프로젝트가 보고한 설정 화면 이후 PID 1 오류, 미완성 GPU와 전원 관리를 별도 과제로 본다.
  메모리 창 크기, 패널, 터치, 저장장치 주소는 T70 Pro에서 다시 확인한다.
* [UniXNU macOS](https://unixnu.com/porting/macos)와 [arm64e 요구 조건](https://unixnu.com/porting/arm64e)상
  최신 프로필은 네이티브 포인터 인증을 요구한다. MT6789의 일반 arm64 커널과 호환된다고 볼 근거가 없다.

## 다음 확인 순서

1. QEMU에서 UEFI의 MIDR와 CNTFRQ, 13 MHz ADT, 초기화와 타이머를 대조한다.
   커널은 실행 중인 CPU가 하나이고 32비트 주파수 값이 실제 카운터와 일치해야 진행한다.
2. iPadOS 모듈이 있는 격리 빌드에서 읽기 전용 HFS+의 루트 노드, PID 1과 launchd 경로 탐색을 검사한다.
   빈 볼륨에서 ENOENT는 예상되는 실패다. 이 결과로 사용자 공간 실행을 판정하지 않는다.
3. 호환되는 원본 시스템 볼륨, dyld, 시스템 캐시와 정식 인증 입력을 확보한 뒤
   읽기 전용 볼륨에서 launchd 실행과 첫 사용자 모드 진입을 별도로 관찰한다.
4. macOS는 커널 버전, IOKit ABI, 사용자 주소 범위와 CPU 기능이 일치하는 조합부터 확인한다.
   대응하는 드라이버와 시스템 볼륨이 확인될 때까지 Neo 프로필은 참조 자료로 한정한다.
5. 실기기는 별도 승인과 복귀 절차를 갖춘 뒤 외장 매체에서 CPU 한 개와 화면 로그부터 확인한다.
   그다음 GIC와 타이머, 외장 루트, 터치, 다중 코어와 전원 관리를 단계별로 시험한다.
   내장 UFS의 주소와 전원 상태는 별도 검증한다. QEMU의 VirtIO 읽기를 실기기 결과로 쓰지 않는다.
