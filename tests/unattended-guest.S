# Record execution at LBA 1 and show the test card from LBA 2 on guest VGA.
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
    push %dx
    mov $marker, %si
    mov $0x4300, %ax
    int $0x13
    pop %dx
    jc idle
    mov $picture, %si
    mov $0x4200, %ax
    int $0x13
    jc idle
    mov $0x13, %ax
    int $0x10
    push $0x1000
    pop %ds
    push $0xa000
    pop %es
    xor %si, %si
    xor %di, %di
    mov $32000, %cx
    cld
    rep movsw
idle:
    cli
    hlt
    jmp idle
.balign 4
marker:
    .byte 16, 0
    .word 1, 0x7c00, 0
    .quad 1
picture:
    .byte 16, 0
    .word 125, 0, 0x1000
    .quad 2
.org 510
.word 0xaa55
