/* T70 Pro (MT6789), Cortex-A55/A76 initial ARMv8 platform. */
#ifndef _PEXPERT_ARM64_T70PRO_H
#define _PEXPERT_ARM64_T70PRO_H

#define T70PRO 1

/* No Apple monitor ABI; stock PSCI SMC still requires a platform provider. */
#define NO_MONITOR 1

/* Stock CPU regs are 0x000..0x700: AFF1 distinguishes the eight cores. */
#define ARM64_RESET_MPIDR_AFF1 1

#define __ARM_ARCH__               8
#define __ARM_VMSA__               8
#define __ARM_VFP__                4
#define __ARM_COHERENT_CACHE__     1
#define __ARM_DEBUG__              7

/* Retain the native 4 KiB port's 38-bit virtual address layout. */
#define __ARM64_PMAP_SUBPAGE_L1__  1

#if defined(XNU_NATIVE_PAN) && XNU_NATIVE_PAN
#define __ARM_PAN_AVAILABLE__      1
#endif

#endif /* _PEXPERT_ARM64_T70PRO_H */
