%include "exit.inc"
extern main
section .text
global _start:function
_start:
    call main
    movzx edi, byte [rel bias]
    add edi, eax
    mov eax, SYS_EXIT
    syscall

section .rodata
bias: incbin "bias.bin"
