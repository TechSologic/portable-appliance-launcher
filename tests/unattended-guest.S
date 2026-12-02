# A disposable BIOS guest. Copy the boot sector including the test nonce to
# LBA 1, then stay alive so the harness can verify concurrent execution.
.code16
.global _start
_start:
    ljmp $0, $entry
entry:
    cli
    xor %ax, %ax
    mov %ax, %ss
    mov $0x7c00, %sp
    mov %ax, %ds
    sti
    mov $packet, %si
    mov $0x4300, %ax
    int $0x13
idle:
    cli
    hlt
    jmp idle
.balign 4
packet:
    .byte 16, 0
    .word 1, 0x7c00, 0
    .quad 1
.org 510
.word 0xaa55
