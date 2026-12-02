# A disposable BIOS guest. Record execution at LBA 1, show a VGA test card,
# redraw with a different QR on Enter, and power down on Q.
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
    mov %dl, drive
    mov $0x13, %ax
    int $0x10
draw:
    mov drive, %dl
    mov $picture, %si
    mov $0x4200, %ax
    int $0x13
    jc idle
    push %ds
    push $0x1000
    pop %ds
    push $0xa000
    pop %es
    xor %si, %si
    xor %di, %di
    mov $32000, %cx
    cld
    rep movsw
    pop %ds
key:
    xor %ax, %ax
    int $0x16
    cmp $13, %al
    je redraw
    cmp $'q', %al
    jne key
    mov $0x604, %dx
    mov $0x2000, %ax
    out %ax, %dx
idle:
    cli
    hlt
    jmp idle
redraw:
    movw $127, picture_lba
    jmp draw
drive: .byte 0
.balign 4
marker:
    .byte 16, 0
    .word 1, 0x7c00, 0
    .quad 1
picture:
    .byte 16, 0
    .word 125, 0, 0x1000
picture_lba: .quad 2
.org 510
.word 0xaa55
