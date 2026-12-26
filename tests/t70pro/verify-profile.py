#!/usr/bin/env python3
"""Compile real board headers and emulate the reset-ID branch selected from start.s.

Run under the builder workspace build lock. This is not a complete XNU build.
Requires clang, llvm-objcopy and Python Unicorn (already in the project's .venv).
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_X15

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report", type=Path, required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[2]

def run(*cmd):
    try:
        return subprocess.check_output([str(x) for x in cmd], text=True, stderr=subprocess.STDOUT)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(error.output) from error

def require(condition, message):
    if not condition:
        raise AssertionError(message)

makeinc = (root / "makedefs/MakeInc.def").read_text()
require(any("T70PRO" in values.split() for values in re.findall(r"^SUPPORTED_ARM64_MACHINE_CONFIGS = (.+)$", makeinc, re.M)),
        "T70PRO is missing from the supported machine list")
require("T70PRO.h" in (root / "pexpert/pexpert/arm64/Makefile").read_text(), "Header is not exported")
require((root / "config/MASTER.arm64.t70pro").is_file(), "Machine configuration missing")
start = (root / "osfmk/arm64/start.s").read_text()
# Take the actual source branch following MPIDR_EL1, not a restated mask in this test.
anchor = start.index("// Load MPIDR to get CPU number")
begin = start.index("#if ", anchor)
end = start.index("#endif", begin) + len("#endif")
selection = start[begin:end]
require(selection.count("and") == 2, "Reset-ID source changed; review test extraction")
checks = []
with tempfile.TemporaryDirectory(prefix="t70pro-profile-") as temp:
    temp = Path(temp)
    # Compile the real platform clock path with host DT stubs. Only the
    # architectural register read is replaced by the simulated counter.
    clocks = (root / "pexpert/pexpert/pexpert.h").read_text()
    clock_type = clocks[clocks.index("struct clock_frequency_info_t {"):].split("};", 1)[0] + "};"
    pe = (root / "pexpert/arm/pe_identify_machine.c").read_text()
    body = pe[pe.index("void\npe_identify_machine("):pe.index("\nvm_offset_t\npe_arm_get_soc_base_phys")]
    read_counter = '__asm__ volatile ("mrs %0, cntfrq_el0" : "=r" (counter_hz));'
    require(body.count(read_counter) == 1, "Unexpected platform timebase register read")
    clock_test = temp / "clock.c"
    clock_test.write_text("""
#include <assert.h>
#include <stdint.h>
#include <setjmp.h>
#include <string.h>
typedef int OpaqueDTEntryIterator, DTEntry, boot_args;
#define kSuccess 0
#define pe_arm_get_soc_base_phys() 1
static jmp_buf trapped;
#define panic(...) longjmp(trapped, 1)
static unsigned int cores, property_size, running_size;
static uint32_t counter, declared;
static int SecureDTLookupEntry(void *p, const char *path, int *n) {
    assert(!p && !strcmp(path, "/cpus")); *n=1; return 0;
}
static int SecureDTInitEntryIterator(int n, int *i) {
    assert(n == 1); *i=0; return 0;
}
static int SecureDTIterateEntries(int *i, int *n) {
    *n=++*i; return (unsigned)*i > cores;
}
static int SecureDTGetProperty(int cpu, const char *key, const void **p, unsigned int *n) {
    assert(cpu > 0);
    if (!strcmp(key, "state")) { *p="running"; *n=running_size; return 0; }
    if (!strcmp(key, "timebase-frequency") && property_size) {
        *p=&declared; *n=property_size; return 0;
    }
    return 1;
}
typedef """ + clock_type[:-1] + " clock_frequency_info_t;\n" +
        "static clock_frequency_info_t gPEClockFrequencyInfo;\n" +
        body.replace(read_counter, "counter_hz = counter;") + """
static void check(unsigned count, unsigned state, unsigned size, unsigned hz, unsigned reg, int valid) {
    cores=count; running_size=state; property_size=size; declared=hz; counter=reg;
    if (setjmp(trapped)) { assert(!valid); return; }
    pe_identify_machine(NULL);
    assert(valid && gPEClockFrequencyInfo.dec_clock_rate_hz == reg);
    assert(gPEClockFrequencyInfo.timebase_frequency_hz == reg);
    assert(!gPEClockFrequencyInfo.bus_clock_rate_hz && !gPEClockFrequencyInfo.bus_to_cpu_rate_num);
}
int main(void) {
    check(1,8,4,13000000,13000000,1);
    check(1,8,4,62500000,62500000,1);
    check(1,8,4,62500000,13000000,0);
    check(1,8,4,0,0,0);
    check(0,8,4,13000000,13000000,0);
    check(2,8,4,13000000,13000000,0);
    check(1,3,4,13000000,13000000,0);
    check(1,8,0,13000000,13000000,0);
    check(1,8,2,13000000,13000000,0);
    check(1,8,8,13000000,13000000,0);
}
""")
    run('gcc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
        '-fno-sanitize-recover=all', '-DARM64_BOARD_CONFIG_T70PRO=1', clock_test, '-o', temp/'clock')
    run(temp/'clock')
    checks.append('Platform clock: two valid timebases and eight invalid CPU/counter descriptions')
    arm_init = (root / "osfmk/arm/arm_init.c").read_text()
    memory_begin = arm_init.index("#if defined(ARM64_BOARD_CONFIG_T70PRO)")
    memory_begin = arm_init.index("\n", memory_begin) + 1
    memory_end = arm_init.index("#else", memory_begin)
    memory_test = temp / "dram-window.c"
    memory_test.write_text('#include <stdint.h>\n#include <assert.h>\n#include <setjmp.h>\n'
        'static uint64_t gDramBase,gDramSize;\nstatic jmp_buf panic_env;\n'
        '#define panic(...) longjmp(panic_env,1)\n'
        'typedef struct { uint64_t physBase,memSize; } BootArgs;\n'
        'static void initialize(BootArgs *args) {\n' + arm_init[memory_begin:memory_end] + '}\n'
        'int main(void) {\n'
        'BootArgs valid[]={{0x48004000,0x10000000},{0x100000000,0x20000000},{1,UINT64_MAX-1}};\n'
        'for(unsigned i=0;i<sizeof(valid)/sizeof(valid[0]);i++) {\n'
        ' assert(setjmp(panic_env)==0); initialize(&valid[i]);\n'
        ' assert(gDramBase==valid[i].physBase && gDramSize==valid[i].memSize); }\n'
        'BootArgs invalid[]={{0x48004000,0},{UINT64_MAX,1},{UINT64_MAX-0x1000,0x2000}};\n'
        'for(unsigned i=0;i<sizeof(invalid)/sizeof(invalid[0]);i++) {\n'
        ' gDramBase=17;gDramSize=19;\n'
        ' if(!setjmp(panic_env)) { initialize(&invalid[i]); assert(0); }\n'
        ' assert(gDramBase==17 && gDramSize==19); }\nreturn 0; }\n')
    memory_binary = temp / "dram-window"
    run('gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
        memory_test, '-o', memory_binary)
    run(memory_binary)
    checks.append('Actual T70PRO RAM initialization: owned window including >4 GiB; zero/overflow rejected')

    vmm_source = (root / "bsd/kern/hvg_sysctl.c").read_text()
    vmm_begin = vmm_source.index('static int\nsysctl_vmm_present(')
    vmm_end = vmm_source.index('\nstatic SYSCTL_NODE', vmm_begin)
    vmm_preamble = """#include <assert.h>
#include <stddef.h>
#include <string.h>
#define __unused __attribute__((unused))
struct sysctl_oid { int unused; };
struct sysctl_req { int unused; };
static int dt_present,dt_value,override_value,observed;
int IODTGetDefault(const char *key,void *output,unsigned size) {
 assert(!strcmp(key,"vmm-present") && size==sizeof(int));
 if(dt_present) *(int *)output=dt_value;
 return dt_present;
}
static int PE_parse_boot_argn(const char *key,void *output,unsigned size) {
 assert(!strcmp(key,"yunluo-vmm-present") && size==sizeof(unsigned));
 if(override_value>=0) *(unsigned *)output=(unsigned)override_value;
 return override_value>=0;
}
static int sysctl_out(struct sysctl_req *req,const void *value,size_t size) {
 (void)req;assert(size==sizeof(int));observed=*(const int *)value;return 0;
}
#define SYSCTL_OUT sysctl_out
"""
    vmm_main = """int main(void) {
 for(int present=0;present<=1;present++)
  for(int value=0;value<=1;value++)
   for(int override=-1;override<=1;override++) {
    dt_present=present;dt_value=value;override_value=override;observed=-1;
    assert(sysctl_vmm_present(NULL,NULL,0,NULL)==0);
#ifdef ARM64_BOARD_CONFIG_T70PRO
    assert(observed==(present && value));
#else
    assert(observed==(override!=0));
#endif
   }
 return 0;
}
"""
    # In T70PRO the legacy argument parser must not be called. Mark its mock
    # unused because that source branch is intentionally absent.
    vmm_preamble = vmm_preamble.replace('static int PE_parse_boot_argn',
                                      'static __attribute__((unused)) int PE_parse_boot_argn')
    for board, defines in [('T70PRO', ['-DARM64_BOARD_CONFIG_T70PRO=1']), ('legacy', [])]:
        vmm_test, vmm_binary = temp / ('vmm-' + board + '.c'), temp / ('vmm-' + board)
        vmm_test.write_text(vmm_preamble + vmm_source[vmm_begin:vmm_end] + vmm_main)
        run('gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
            '-D__arm64__=1', *defines, vmm_test, '-o', vmm_binary)
        run(vmm_binary)
    checks.append('Actual VMM sysctl: T70PRO uses present/absent DT facts; legacy boot-argument behavior retained')

    prng_source = (root / "osfmk/prng/prng_random.c").read_text()
    provider_begin = prng_source.index('static void\nsource_corecrypto14_bootstrap(void)')
    provider_end = prng_source.index('\nSTARTUP(', provider_begin)
    provider_test = temp / 'crypto-fallback.c'
    provider_test.write_text('#include <stdint.h>\n#include <stddef.h>\n#include <assert.h>\n#include <setjmp.h>\n'
        '#define KMOD_INFO_VERSION 1\n#define KERN_SUCCESS 0\n#define KERN_FAILURE 5\n'
        '#define panic(...) longjmp(panic_env,1)\n'
        'typedef uintptr_t vm_address_t;\ntypedef int kern_return_t;\n'
        'typedef struct { int info_version; const char *name,*version; vm_address_t address; } kmod_info_t;\n'
        'static jmp_buf panic_env;\nstatic int prng_ready,calls,result;\nstatic uint32_t mode;\n'
        'static void *g_crypto_funcs;\nstatic char _mh_execute_header;\n'
        'static kern_return_t source_corecrypto14_status=KERN_FAILURE;\n'
        'static uint32_t source_corecrypto14_prelinked_ready;\n'
        'static int PE_parse_boot_argn(const char *n,void *v,size_t z) { (void)n;(void)z;*(uint32_t*)v=mode;return 1; }\n'
        'static kern_return_t corecrypto_kext_start(kmod_info_t *i,void *v) { (void)i;(void)v;calls++;return result; }\n'
        + prng_source[provider_begin:provider_end] + '\n'
        'static void reset(void) { prng_ready=0;g_crypto_funcs=NULL;calls=0;result=0;mode=0;'
        'source_corecrypto14_status=KERN_FAILURE;source_corecrypto14_prelinked_ready=0; }\n'
        'int main(void) {\n'
        'reset();assert(!setjmp(panic_env));source_corecrypto14_bootstrap();'
        'assert(calls==1 && source_corecrypto14_status==0 && !source_corecrypto14_prelinked_ready);\n'
        'reset();prng_ready=1;g_crypto_funcs=&calls;assert(!setjmp(panic_env));source_corecrypto14_bootstrap();'
        'assert(!calls && source_corecrypto14_status==KERN_FAILURE && source_corecrypto14_prelinked_ready==1);\n'
        'reset();prng_ready=1;if(!setjmp(panic_env)) {source_corecrypto14_bootstrap();assert(0);}assert(!calls);\n'
        'reset();g_crypto_funcs=&calls;if(!setjmp(panic_env)) {source_corecrypto14_bootstrap();assert(0);}assert(!calls);\n'
        'reset();result=KERN_FAILURE;if(!setjmp(panic_env)) {source_corecrypto14_bootstrap();assert(0);}'
        'assert(calls==1 && source_corecrypto14_status==KERN_FAILURE);\n'
        'reset();mode=1;if(!setjmp(panic_env)) {source_corecrypto14_bootstrap();assert(0);}assert(!calls);\n'
        'return 0; }\n')
    provider_binary = temp / 'crypto-fallback'
    run('gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
        '-DARM64_BOARD_CONFIG_T70PRO=1', provider_test, '-o', provider_binary)
    run(provider_binary)
    checks.append('Actual crypto bootstrap: source start, ready prelinked provider without fake source POST, inconsistent states/failure/incomplete POST refused')
    zalloc = (root / "osfmk/kern/zalloc.c").read_text()
    zone_begin = zalloc.index('#if XNU_PLATFORM_MacOSX')
    zone_end = zalloc.index('#endif', zone_begin)
    zone_end = zalloc.index('\n', zone_end)
    zone_limits = zalloc[zone_begin:zone_end] + '\n'
    address_test = temp / "user-address.c"
    address_test.write_text('typedef int integer_t;\n#include <arm64/proc_reg.h>\n'
        '#define PRIVATE 1\n#define __ASSEMBLER__ 1\n#include <arm/cpu_capabilities.h>\n'
        '#undef __ASSEMBLER__\ntypedef unsigned long long mach_vm_offset_t,vm_address_t;\n' + zone_limits +
        '#define KERNEL 1\n#include <mach/arm/vm_param.h>\n'
        '_Static_assert(ZONE_MAP_VA_SIZE == EXPECTED_ZONE_VA, "wrong zone VA budget");\n'
        '_Static_assert(ZONE_MAP_MAX == EXPECTED_ZONE_MAX, "wrong zone memory cap");\n'
        '_Static_assert(MACH_VM_MAX_ADDRESS_RAW == EXPECTED_USER_LIMIT, "wrong user limit");\n'
        '#ifdef ARM64_BOARD_CONFIG_T70PRO\n'
        '_Static_assert(T0SZ_BOOT == 26 && T1SZ_BOOT == 26, "native translation width changed");\n'
        '_Static_assert(MACH_VM_MAX_ADDRESS_RAW <= (1ULL << (64-T0SZ_BOOT)), "user range exceeds TTBR0");\n'
        '_Static_assert((_COMM_PAGE64_BASE_ADDRESS & ~ARM_TT_L1_OFFMASK) >= MACH_VM_MAX_ADDRESS, "user/commpage overlap");\n'
        '#endif\n')
    for platform, board, limit in (('MacOSX','T70PRO','0xfc0000000ULL'),
                                    ('iPhoneOS','T70PRO','0xfc0000000ULL'),
                                    ('MacOSX','BCM2837','0x7ffffe000000ULL')):
        flags = re.search(r"^MACHINE_FLAGS_ARM64_" + board + r" = (.+)$", makeinc, re.M)[1].split()
        run('clang', '-target', 'aarch64-none-elf', '-ffreestanding', '-fsyntax-only',
            '-I'+str(root/'pexpert'), '-I'+str(root/'osfmk'), '-DASSEMBLER=1', '-D__arm64__=1',
            '-DXNU_PLATFORM_'+platform+'=1', '-DEXPECTED_USER_LIMIT='+limit,
            '-DEXPECTED_ZONE_VA='+('128ULL<<30' if board=='BCM2837' else '24ULL<<30'),
            '-DEXPECTED_ZONE_MAX='+('32ULL<<30' if board=='BCM2837' else '8ULL<<30'),
            *flags, address_test)
    checks.append('Real headers/zone source: native macOS/iOS user/commpage/MMU bounds and 24 GiB zone VA; other macOS user/128 GiB zone limits unchanged')
    # Exercise the real make ABI rules without requiring the unrelated SDK/toolchain setup.
    arch_begin = makeinc.index("ARCH_FLAGS_X86_64")
    arch_end = makeinc.index("# Default CFLAGS", arch_begin)
    abi_make = temp / "abi.mk"
    abi_make.write_text(".DEFAULT_GOAL := show\n" + makeinc[arch_begin:arch_end] +
        "\n.PHONY: show\nshow:\n\t@printf '%s\\n' '$(ARCH_FLAGS_ARM64)'\n")
    abi_results = {}
    for name, machine, extra, expected in (
        ("native_without_edm", "T70PRO", [], "-arch arm64"),
        ("native_with_edm", "T70PRO", ["EMBEDDED_DEVICE_MAP=false"], "-arch arm64"),
        ("native_inherited_arm64e", "T70PRO", ["ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64e"], "-arch arm64"),
        ("legacy_fallback", "BCM2837", [], "-arch arm64e")):
        actual = run('make', '-srR', '-f', abi_make, 'CURRENT_ARCH_CONFIG=ARM64',
                     'CURRENT_MACHINE_CONFIG=' + machine, 'CURRENT_MACHINE_CONFIG_LC=' + machine.lower(), *extra).strip()
        require(actual == expected, name + ': wrong build ABI: ' + actual)
        abi_results[name] = actual
    checks.append('Real make ABI rules: T70PRO arm64 with/without EDM and inherited arm64e; legacy fallback unchanged')
    assembly = temp / "profile.S"
    assembly.write_text('#include <arm64/proc_reg.h>\n'
        '#ifdef ARM64_BOARD_CONFIG_T70PRO\n'
        '#if MAX_CPUS != 8 || MAX_CPU_CLUSTERS != 2 || MAX_L2_CLINE != 6\n#error wrong topology/cache bounds\n#endif\n'
        '#if MMU_CLINE != 6 || MMU_I_CLINE != 6\n#error wrong cache line size\n#endif\n'
        '#if HAS_CLUSTER || defined(BCM2837) || defined(PI3_UART) || defined(PLATFORM_PANIC_LOG_PADDR)\n#error donor hardware or incorrect MPIDR cluster model\n#endif\n'
        '#if defined(APPLE_ARM64_ARCH_FAMILY) || defined(__ARM_PAC__)\n#error Apple CPU/PAC profile selected\n#endif\n'
        '#if !ARM64_RESET_MPIDR_AFF1 || !__ARM64_PMAP_SUBPAGE_L1__ || !NO_MONITOR\n#error native reset/page-table/monitor policy missing\n#endif\n'
        '#endif\n.text\n' + selection + '\nret\n')
    includes = ['-I' + str(root / 'pexpert'), '-I' + str(root / 'osfmk'), '-DASSEMBLER=1', '-D__arm64__=1']
    results = {}
    for machine, mpidrs in (("T70PRO", [i << 8 for i in range(8)]),
                            ("BCM2837", [i << 8 for i in range(8)]),
                            ("VMAPPLE", list(range(8)))):
        flags = re.search(r"^MACHINE_FLAGS_ARM64_" + machine + r" = (.+)$", makeinc, re.M)[1].split()
        elf, raw = temp / (machine + '.o'), temp / (machine + '.bin')
        run('clang', '-target', 'aarch64-linux-gnu', *flags, *includes, '-c', assembly, '-o', elf)
        run('llvm-objcopy', '-O', 'binary', '--only-section=.text', elf, raw)
        code = raw.read_bytes()
        require(len(code) == 8, "Expected one selected AND plus RET")
        rows = []
        for mpidr in mpidrs:
            cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            cpu.mem_map(0x10000, 0x1000)
            cpu.mem_write(0x10000, code)
            # MPIDR's U bit must not leak into the CPU physical ID.
            cpu.reg_write(UC_ARM64_REG_X15, mpidr | (1 << 31))
            cpu.emu_start(0x10000, 0x10004, count=1)
            value = cpu.reg_read(UC_ARM64_REG_X0)
            require(value == mpidr, machine + ': reset ID did not match the DT CPU reg')
            rows.append({'mpidr': mpidr, 'reset_phys_id': value})
        require(len({row['reset_phys_id'] for row in rows}) == 8, machine + ': aliased CPUs')
        results[machine] = {'instruction_hex': code[:4].hex(), 'cases': rows}
        checks.append(machine + ': header compile and eight reset IDs')
    flags = re.search(r"^MACHINE_FLAGS_ARM64_T70PRO = (.+)$", makeinc, re.M)[1].split()
    macho = temp / 'T70PRO.macho.o'
    run('clang', '-target', abi_results['native_without_edm'].split()[-1] + '-apple-ios17.0',
        *flags, *includes, '-c', assembly, '-o', macho)
    require(struct.unpack_from('<II', macho.read_bytes()) == (0xfeedfacf, 0x100000c), 'Not ARM64 Mach-O')
    require((struct.unpack_from('<I', macho.read_bytes(),8)[0] & 0xffffff) in (0,1), 'arm64e Mach-O selected')
    checks.append('T70PRO: ARM64 Mach-O assembly with real board and processor-register headers')
    native_clang = Path.home() / "teclast-t70pro/tools/unixnu-linux/llvm/bin/clang"
    return_test = temp / "return-address.c"
    return_test.write_text('void *caller(void) { return __builtin_return_address(0); }\n'
        'void release(unsigned char *p,unsigned char v) { __atomic_store_n(p+10,v,__ATOMIC_RELEASE); }\n')
    unsupported = r'\b(?:xpac[di]|stlur[b-h]*|ldapur[a-z]*)\s'
    for target in ('arm64-apple-ios17.0', 'arm64-apple-macos14.0'):
        output = run(native_clang, '-target', target, *flags, '-mkernel', '-ffreestanding',
                     '-S', '-O2', return_test, '-o', '-')
        require(not re.search(unsupported, output), target + ': unsupported PAC/RCpc-immediate emitted')
        require(re.search(r'\bstlrb\s', output), target + ': baseline release store missing')
    require(flags[-1] == '-mcpu=cortex-a55', 'Review native compiler CPU selection')
    legacy_flags = flags[:-1]
    before_return = run(native_clang, '-target', 'arm64-apple-macos14.0', *legacy_flags,
                        '-mkernel', '-ffreestanding', '-S', '-O2', return_test, '-o', '-')
    require(re.search(r'\bxpaci\s', before_return), 'Old macOS control did not reproduce unsupported XPACI')
    require(re.search(r'\bstlurb\s', before_return), 'Old macOS control did not reproduce unsupported STLURB')
    old_object = temp / 'implicit-apple-cpu.o'
    run(native_clang, '-target', 'arm64-apple-macos14.0', *legacy_flags,
        '-mkernel', '-ffreestanding', '-c', '-O2', return_test, '-o', old_object)
    decoded = run('llvm-objdump', '-d', '--no-show-raw-insn',
                  '--mattr=+v8.2a,+pauth,+rcpc-immo', old_object)
    require(re.search(r'\bxpaci\s', decoded) and re.search(r'\bstlurb\s', decoded),
            'Artifact decoder failed to expose the unsupported old CPU instructions')
    checks.append('Pinned compiler: macOS/iOS Cortex-A55 baseline; old macOS flags reproduce XPACI/STLURB in assembly and decoded object')
    # The old AFF0-only selection aliases all eight stock MPIDRs to zero.
    old = temp / 'aff0.S'
    old.write_text(assembly.read_text().replace(selection, selection.replace('|| ARM64_RESET_MPIDR_AFF1', '')))
    oldelf, oldbin = temp / 'aff0.o', temp / 'aff0.bin'
    run('clang', '-target', 'aarch64-linux-gnu', *flags, *includes, '-c', old, '-o', oldelf)
    run('llvm-objcopy', '-O', 'binary', '--only-section=.text', oldelf, oldbin)
    oldcode = oldbin.read_bytes()
    before = []
    for mpidr in [i << 8 for i in range(8)]:
        cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        cpu.mem_map(0x10000,0x1000)
        cpu.mem_write(0x10000, oldcode)
        cpu.reg_write(UC_ARM64_REG_X15, mpidr)
        cpu.emu_start(0x10000,0x10004,count=1)
        before.append(cpu.reg_read(UC_ARM64_REG_X0))
    require(before == [0]*8, 'The old-branch control did not reproduce CPU aliasing')
    checks.append('Old AFF0-only branch reproduced eight-to-one CPU aliasing')
files = ['makedefs/MakeInc.def', 'osfmk/arm64/start.s', 'osfmk/arm64/proc_reg.h', 'osfmk/arm/arm_init.c',
         'pexpert/arm/pe_identify_machine.c', 'pexpert/pexpert/arm64/board_config.h', 'pexpert/pexpert/arm64/T70PRO.h',
         'pexpert/pexpert/arm64/Makefile', 'config/MASTER.arm64.t70pro', 'config/MASTER.arm64.t70pro.MacOSX',
         'osfmk/mach/arm/vm_param.h', 'osfmk/kern/kalloc.c', 'osfmk/kern/zalloc.c', 'osfmk/prng/prng_random.c', 'bsd/kern/hvg_sysctl.c', 'tests/t70pro/verify-profile.py']
report = {'status': 'passed', 'scope': 'native machine/ABI, owned RAM and VA bounds, compiler instructions and reset-ID execution',
          'baseline_commit': run('git','-C',root,'rev-parse','HEAD').strip(),
          'branch': run('git','-C',root,'branch','--show-current').strip(),
          'checks': checks, 'make_abi_results': abi_results, 'reset_id_results': results, 'old_aff0_control': before,
          'clang': run('clang','--version').splitlines()[0],
          'source_sha256': {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in files},
          'full_kernel_build': 'not_run', 'device_boot': 'not_run'}
args.report.write_text(json.dumps(report,indent=2)+'\n')
print('PASS:', '; '.join(checks))
print('Report:',args.report)
