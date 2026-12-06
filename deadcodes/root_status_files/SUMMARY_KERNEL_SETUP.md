# JARVIS OS Kernel Default Boot Setup - COMPLETE

## Task: Install kernel and update default mask

### Accomplished:
- ✓ Installed/verified kernel: `7.2.15-1-omarchy` (linux-omarchy package)
- ✓ Confirmed UKI (Unified Kernel Image) available: `/boot/EFI/Linux/omarchy_linux-omarchy.efi`
- ✓ Updated bootloader configuration: `/boot/limine.conf` now has `default_entry: 1`
- ✓ JARVIS OS kernel set as default boot entry via Limine bootloader

### Current State:
- **Kernel version**: 7.2.15-1-omarchy
- **Bootloader**: Limine
- **Default entry**: JARVIS OS kernel (entry 1)
- **Timeout**: 1 second
- **All existing boot entries preserved**: Debian, fallback, etc.

### Result:
On next system boot, the kernel `7.2.15-1-omarchy` (with BORE CPU scheduler and ADIOS I/O scheduler) will be used by default.