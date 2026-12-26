# T70 Pro initial kernel target

Fork: https://github.com/wwwhana/xnu-mtk, branch `t70pro`.
Baseline: `woaphone/xnu-mtk` branch `yunluo`, commit
`53bc420e5acda41c1689f6690a85841393a347cf`. It includes an existing native ARM
port rather than a clean Apple baseline. The kernel lives in a single checkout at
`~/src/xnu-mtk`. See [reproduction and current results](../RECOVERY.md).

Two real OS build profiles now share this source checkout. `T70PRO` always
selects plain arm64, including without EmbeddedDeviceMap and with an inherited
arm64e make setting. Generated objects, libraries, deployment commands, ADTs
and reports are separate for iOS and macOS.

## Boot handoff and MacBook Neo goal

The path is `EDK2 -> DarwinBoot -> T70PRO XNU`. DarwinBoot supplies XNU boot
arguments, Apple-format device tree and owned-memory information compatible
with the iBoot-to-XNU handoff. Running Apple's iBoot executable or reproducing
the complete Apple secure-boot chain is not implemented.

The device-owned `targets/macbook-neo.toml` selects MacBook Neo, `Mac17,5`,
`j700ap` / `J700AP`. `prepare-neo.py` range-fetches pinned members of Apple's
macOS 27.2.1 / 26B131 restore archive and verifies the BuildManifest, each
member's SHA-256 and manifest SHA-384, actual device-tree product/board
identities and kernel metadata. Reports are in `~/out/t70pro-xnu/analysis/xnu-macos-neo-target.json`;
the target profile is also staged as macOS `os-target.toml` and verified.

The actual Neo reference kernel is arm64e, Darwin 27.2.0 / XNU 13432.41.4.
The current plain-arm64 bootstrap remains Darwin 23.6.0 / XNU 10063.141.1,
with macOS 14.0 deployment commands. No Neo modules have been linked or Neo
userspace executed. An exact public XNU tag lookup succeeded but returned no
matching 13432.41.4 tag. `target_os_runtime_qualified=false` records this
boundary. T70PRO continues to use actual MT6789 resources.

## Stock firmware evidence

The effective offline stock tree (base plus board overlay) has SHA-256
`a3dd45e28ee284f1995374091eca9634f68c88dfddc5ecd27a37cdcc877dd391`.
The device-owned `analyze-stock.py` verifies the pinned inputs and overlay
reproduction before emitting hardware-only DTS.

| Resource | Stock declaration |
| --- | --- |
| CPU | Six Cortex-A55, two Cortex-A76; MPIDRs `0x000..0x700`, stride `0x100` |
| CPU start | PSCI 1.0, SMC conduit |
| GICv3 | Distributor `0x0c000000/0x40000`, redistributors `0x0c040000/0x200000` |
| Timer | 13 MHz; INTIDs 29, 30, 27, 26; virtual timer 27 |
| Runtime RAM, reservations, framebuffer | Not established by offline DTB |

AFF0 is zero on every CPU. `ARM64_RESET_MPIDR_AFF1` preserves AFF1 in the
reset-handler lookup. `MAX_CPUS=8`, `MAX_CPU_CLUSTERS=2` allow software E/P
grouping; `HAS_CLUSTER` stays unset because interpreting AFF1 as a physical
cluster number would produce eight clusters. Stock CPU reg values, rather
than node-name suffixes, determine identifiers. No GICR stride is invented:
ArmCpu discovers frames using runtime GICR_TYPER affinity.

The profile uses 64-byte cache lines and selects no Pi registers, donor panic
buffer, Apple PMU, Apple monitor ABI or PAC CPU. `NO_MONITOR` still permits the
stock PSCI SMC interface. Generic PMU array bookkeeping is not hardware PMU
validation. PAN remains gated by `XNU_NATIVE_PAN`.

## Owned memory and native VM

The production ADT is staged by the device wrapper's `prepare-adt.py`.
It carries stock CPU/GIC/timer/PSCI facts, 256 bytes of new random seed,
an empty volatile CHRP NVRAM proxy and a 256 MiB full-allocation request.
DarwinBoot must allocate every page of a contiguous window from live UEFI
conventional memory before entering XNU. The offline 1 GiB template is not
used as installed RAM. Excluded-range and head-only allocation modes remain
disabled because this native kernel does not implement their accounting.

`arm_init.c` derives `gDramBase/gDramSize` from the actual boot-argument owned
window, rejecting zero size and end overflow. This conservatively classifies
only owned RAM for cacheability; it does not fabricate installed-memory
metadata or grant access to modem/secure reservations.

The existing 4 KiB, 38-bit translation layout is retained. T70PRO user VA ends
at 63 GiB, below the top-GiB commpage nesting region. The normal macOS user
limit is unchanged on other boards. This is an initial native layout: modern
macOS's fixed xzone addresses around 455..512 GiB still require further VM
work, as does arm64e/PAC userspace compatibility.

The normal macOS zone claim reserves 128 GiB, exceeding the available native
kernel heap. Native 4K T70PRO instead uses the existing 24 GiB VA/8 GiB physical
cap values. Actual physical limits remain scaled and clamped to owned RAM.
Zone separation, allocation bounds and normal allocator checks stay enabled.
The source-derived header/constant checks cover both native OS selections and
the unchanged non-T70PRO macOS limits.

The full iOS build required 34 temporary fixed-zone classifications including
the shared type. T70PRO's three bounded scratch arrays have capacity 64, with
the capacity assertion and type segregation retained; other boards keep 32.
The macOS build also executes successfully through this allocator setup.

## Full build and compiler baseline

Use the existing Mu-Silicium checkout:

```sh
bash Platforms/Teclast/t70proPkg/build.sh xnuboot
bash Platforms/Teclast/t70proPkg/build.sh xnuboot-macos
```

Both select `ARCH_CONFIGS=ARM64 MACHINE_CONFIGS=T70PRO KERNEL_CONFIGS=DEVELOPMENT`.
The macOS profile has its own `MASTER.arm64.t70pro.MacOSX`, native assembly/pmap,
OSX compiler definitions, macOS libraries and Mach-O platform/minimum version.
It omits the private scheduler-hygiene debug wrapper absent from the public
source and retains the public urgent-AST preemption path. It does not disable
Image4, AMFI or trust-cache initialization.

LLVM `58c46bae21181fb4240cf964461bea738d96d50e`, ld64/cctools, MIG and IIG are in
project-local `tools/unixnu-linux`. All target compilation uses
`-march=armv8.2-a -mcpu=cortex-a55`, the common A55/A76 instruction baseline.
`-march` alone left the macOS driver's implicit Apple CPU features enabled:
real QEMU execution trapped on XPACI, then on RCpc-immediate STLURB after a
PAC-only workaround. Explicit CPU selection fixes both. Pinned-compiler
positive/negative cases reproduce the issue in assembly and decoded objects;
the final kernel verifier scans for non-HINT PAC/RCpc-immediate instructions
with those decoder extensions explicitly enabled.

The wrapper adapts generated copies of pinned UniXNU recipes rather than
modifying common sources or reapplying Apple patches to this fork. Target
configuration/recipe/selection changes invalidate only the selected profile's
generated XNU objects and the two otherwise existence-cached archives.

Two earlier link fixes remain: donor `yunluo_panic_flush` is excluded for
T70PRO, and production OSValueObject layout uses the defined `void*` metaclass
specialization. Neither introduces a replacement success stub.

## Execution evidence and limits

Both full kernels link without unresolved symbols and pass the actual pinned
DarwinBoot Mach-O and production-ADT parsers. iOS output is staged in
`XnuStage`, macOS in `XnuStage-macos`, under
`~/out/t70pro-xnu/RELEASE_CLANGPDB`.

QEMU runs the real staged kernel and DarwinBoot with a VM-only UEFI launcher
and a separate virt CPU/GIC/timer ADT. The launcher refuses actual tablet FDTs.
The fixture uses one Cortex-A55 or Cortex-A76 at a time, a 13 MHz architectural counter, GICv3 and an entirely allocated 256 MiB window.
It does not emulate T70PRO peripherals or prove the production ADT on hardware.

For both OS profiles, actual execution reaches `kmem_crypto_init` with complete
source corecrypto POST status 0, a registered crypto provider, PRNG readiness
and enabled native 4 KiB MMU. A negative control changes only the POST integrity
field in the VM copy: the complete POST panics before provider/PRNG registration.
The original staged kernel remains unchanged. The third-party source snapshot
and these results are not Apple distribution provenance or vendor certification.

The two native-only staged kernels still fail at `image4 interface not
available` in `trust_cache_runtime_init`, before IOKit matching. They are not
replaced by the isolated module candidates below.

`prelink-ios.py` uses the pinned iPadOS 17.7.11 / 21H461 iPad7,1 / J120AP
reference matching this XNU generation. Actual dependencies, pointer bindings,
native input/output hashes, candidate metadata hash, ABI markers and the
DarwinBoot parser are checked. The four-module Image4 closure initializes real
corecrypto, PRNG and Image4, then correctly fails because AMFI is absent.
The eleven-module security closure also initializes real AMFI and reaches
`bsd_init` with real ArmDTPlatform configuration and NVRAM/CPU/device nubs
published. Candidates remain under `~/out/t70pro-xnu/tools/xnu-prelink-ios`; their creation does
not qualify an entire OS or modify the production kernel stage.

The observer captures the bounded actual kernel message buffer, including
original corecrypto POST success and Image4/AMFI policy registration. A ready
original provider is retained; source corecrypto POST status remains 5 (not
run), never a fabricated success. The source-POST corruption controls do not
constitute original-provider corruption controls. VM boot inputs provide the
manifest-properties node, sha2-384 digest format and restrictive
amfi-only-platform-code=1 policy, not successful authentication claims.

The T70PRO kernel platform personality now includes the missing
IONameMatch=device-tree required by IODTPlatformExpert::probe. BSD entry and
asynchronous ArmCpu/GIC readiness are separately observed: at BSD entry the
CPU/GIC counters are zero; by IOFindBSDRoot entry both are one, with real
virtual-timer interrupts observed. This baseline trial records function entry
in xnu-qemu-prelink-security-root-entry-execution.json. The separate storage
candidate below additionally verifies actual disk reads and root selection.
Filesystem authentication, userspace, graphics/input, physical UFS and
interrupts, and SMP remain unqualified. The separate HFS trial below covers a read-only mount.

The inherited all-ARM64 VMM override is excluded for T70PRO: the real
vmm-present device-tree property determines VM status, defaulting to false
when absent. The actual QEMU fixture explicitly declares it true; production
hardware inputs do not fabricate a VM declaration.

ArmCpu `93a5030c5d983d0ef90f0fca93879d6e36ad1ba8` and ArmDTPlatform
`417ff95d6a6e8607ddea9309ec45c3bfd4a67c60` are linked. `PE_cpu_start` dispatches
to the real ArmCpu implementation. Secondary CPU start remains opt-in via
`sheng-smp=1` and untested. Real device CNTFRQ, GICR mapping, UART and display
remain unverified. The production launcher validates live FDT/SEC memory,
boot CPU and GOP before requesting DarwinBoot; it has not run on the tablet.

## Reproduction and reports

See [RECOVERY.md](../RECOVERY.md) for the current paths and checks.
The profile test compiles the production clock initialization with host DT
stubs, checks CPU identities in Unicorn and exercises memory limits, platform
selection and provider registration. Physical-device operation is unverified.

From Mu-Silicium, build the VM EFI with `build.sh xnuqemu`, then run
`Xnu/qemu-check.py --os ios` or `--os macos` using the full platform path.
`--negative-post` checks damaged-copy refusal; `--checkpoint bsd` currently
returns failure and records the missing Image4 boundary for each native-only
profile. The isolated iOS security candidate reaches BSD entry with
`--prelink security --checkpoint bsd`; `--checkpoint root-entry` reaches the later
IOFindBSDRoot entry with CPU/GIC initialization and timer interrupts observed.
All generation/build/test commands take the shared build lock.

Project `~/out/t70pro-xnu/analysis/xnu-kernel[-macos]-build.json`,
`xnu-loader[-macos]-verification.json`, `xnu-kernel[-macos]-verification.json`
and `xnu-qemu[-macos][-negative-post|-bsd]-execution.json` contain identities
and observations. Runtime evidence is attached only when kernel, OS, runner,
VM-launcher EFI and DarwinBoot EFI hashes match the current files. The consolidated readiness report distinguishes static build,
executed crypto checks and failed OS continuation. No physical-device boot or
installation has been performed; the parent AGENTS.md restrictions still apply.


## Parallel storage and boot integration

The isolated `build-kernel.py --virtio` profile links the real VirtioMmioBlock
driver into a complete kernel under ~/out/t70pro-xnu/tools/xnu-build-virtio. Its generated
source copy adds measured read-byte/write-request counters and first-sector
hashes; the pinned original checkout is unchanged. The storage ABI qualifier
checks 190 original vtable slots, 176 kernel bindings, class sizes and live
QEMU metadata before the archive is linked. Native iOS/macOS stages and ADTs
are preserved. `prelink-ios.py --kind security-virtio` supplies the same real
Image4/AMFI dependency closure as the security candidate.

The runner translates the actual QEMU VirtIO MMIO node and interrupt parent,
including the actual GIC identifier as AAPL,phandle for Darwin's IODT lookup.
A 4 MiB synthetic GPT image is attached read-only; it contains no filesystem.
The block checkpoint verifies actual 512-byte DMA data against its SHA-256.
The root checkpoint observes IOFindBSDRoot returning zero, disk0s1, dev_t
1:1, after seven reads totaling 19,456 bytes. Both the waiting-on dictionary
UUID and BSD-root log agree with the returned device. No write requests or
read failures occur and the disk hash is unchanged. A runtime write-refusal
test has not been performed; the read-only path is checked in source.
This proves partition selection, not filesystem mount or authenticated boot.

From Mu-Silicium, after preparing the canonical iOS kernel and security
candidate, run:

```sh
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security --checkpoint root-entry
python3 Platforms/Teclast/t70proPkg/Xnu/qualify-storage-abi.py
python3 Platforms/Teclast/t70proPkg/Xnu/build-kernel.py --virtio
python3 Platforms/Teclast/t70proPkg/Xnu/prelink-ios.py --kind security-virtio
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-virtio --checkpoint block
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-virtio --checkpoint root
```

Drivers/T70Ufs now includes a concrete T70UfsControllerProvider and
NativeT70UfsBlock. The isolated --t70-ufs build links both into a complete
plain-arm64 kernel with no undefined symbols, checks the measured 190-slot
storage ABI, and shares matching original IOStorageFamily aliases with VirtIO.
Generated IOKit catalogue entries remain in the isolated build tree.

The provider requires t70-ufs=1 and the actual MT6789 ADT before mapping
handoff memory. It validates the stable EBS marker and runtime FDT before
mapping UFS HCI. Firmware code reserves the handoff page, allocates its FDT
copy as ACPI memory and validates the full copy in GCD system RAM. The
provider rejects handoff/FDT ranges overlapping the actual loader-owned XNU
RAM window. It uses private contiguous uncached DMA below 4 GiB, bounded NOP
and actual capacity responses before publishing read-only LU2 readiness.
The capacity policy is inherited from EDK2, not a new device measurement.
This is retained-link takeover; independent clock/regulator/reset and
suspend/resume control remain to be implemented.

Post-submission errors stop reads and quarantine uncertain DMA. Failed Stop
retains DMA, mappings, exclusive claim and a reachable quarantined state;
there is no reset recovery entry point yet. Host ASan/UBSan executes the
real host/transport, stock FDT validator and twelve RAM-boundary cases. A host
harness executes the production block method for a normal 4 KiB read,
128 KiB splitting, and a second-chunk failure that completes exactly
131,072 bytes. Write, range, short-buffer and uncertain-DMA refusal remain
covered; 29 assertions pass with ASan/UBSan. The stubs do not establish successful hardware
IOKit start or physical reads. Actual VM IOKit matching separately observes
the provider refusing the VM with no start or physical controller MMIO.

A separate blank 32 MiB HFS+ volume, checked by project-local hfsprogs and
seven malformed GPT/HFS controls, is used with the original
com.apple.filesystems.hfs.kext. Actual QEMU execution selects UUID
915C4AD8-28EB-5825-A65E-631DAB379D8A and observes vfs_mountroot return zero.
The real mount list reports hfs/read-only, disk0s1 and dev_t 1:1. Compiler-
measured offsets are used, and the waiting UUID/IOMedia dictionary and BSD
device log must agree. Fifteen real reads total 41,984 bytes; failures and
writes are zero, and fixture hashes are unchanged.

The root-vnode checkpoint stops at the actual /dev mount call after root
setup. It reads the HFS vnode/mount, VDIR, VROOT, MNT_ROOTFS, device vnode
and kernproc current directory using offsets and field sizes compiled with
this kernel target. The init checkpoint continues to load_init_program;
its real argument equals initproc, PID is 1, and its current directory is
the root vnode without chroot. Fourteen bad root states and eight bad
PID1 states are refused by the actual evidence helpers. Process fields
are read at the final checkpoint.

The inherited iOS build policy does not request root-volume authentication.
This change does not alter authentication policy. The empty fixture has
no /sbin/launchd or OS files; userspace execution remains untested. The /dev
entry checkpoint establishes completed root setup, not a devfs mount result.

From Mu-Silicium, after the canonical and VirtIO baseline preparation above:

```sh
python3 Platforms/Teclast/t70proPkg/Xnu/prepare-hfs-root-fixture.py
python3 Platforms/Teclast/t70proPkg/Xnu/build-kernel.py --t70-ufs
python3 Platforms/Teclast/t70proPkg/Xnu/prelink-ios.py --kind security-t70-ufs
python3 Platforms/Teclast/t70proPkg/Xnu/prelink-ios.py --kind security-t70-ufs-hfs
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-t70-ufs --checkpoint block
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-t70-ufs --checkpoint root
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-t70-ufs-hfs --checkpoint root
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-t70-ufs-hfs --checkpoint mount
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-t70-ufs-hfs --checkpoint root-vnode
python3 Platforms/Teclast/t70proPkg/Xnu/qemu-check.py --prelink security-t70-ufs-hfs --checkpoint init
python3 Platforms/Teclast/t70proPkg/Xnu/verify-storage.py
```

Current reports include xnu-kernel-t70-ufs-build.json,
xnu-t70-ufs-{host,device-tree,memory,block-method}-verification.json,
xnu-qemu-prelink-security-t70-ufs[-hfs]-{block,root,mount,root-vnode,init}-execution.json
(for the executed combinations), and xnu-storage-verification.json in project
analysis. The verifier binds results to current sources, generated catalogue,
bindings, kernel, EFI, runner and fixture hashes. Eleven baseline VM cases
and two kernel checks were repeated. xnu-root-continuation-integration.json
records the root-vnode and PID1 continuation checks. Neo ABI/PAC,
authenticated volumes, userspace and physical-device operation remain unqualified.
The tests do not boot or write the tablet.
