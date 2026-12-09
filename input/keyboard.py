"""Subset of pygame keyboard symbols mapped to Windows virtual-key codes."""
import pygame


def virtual_key(symbol):
    if pygame.K_a <= symbol <= pygame.K_z or pygame.K_0 <= symbol <= pygame.K_9:
        return ord(chr(symbol).upper())
    return {pygame.K_RETURN: 0x0D, pygame.K_ESCAPE: 0x1B,
            pygame.K_BACKSPACE: 0x08, pygame.K_TAB: 0x09, pygame.K_SPACE: 0x20,
            pygame.K_UP: 0x26, pygame.K_DOWN: 0x28, pygame.K_LEFT: 0x25,
            pygame.K_RIGHT: 0x27, pygame.K_DELETE: 0x2E, pygame.K_HOME: 0x24,
            pygame.K_END: 0x23, pygame.K_PAGEUP: 0x21, pygame.K_PAGEDOWN: 0x22,
            pygame.K_LSHIFT: 0xA0, pygame.K_RSHIFT: 0xA1,
            pygame.K_LCTRL: 0xA2, pygame.K_RCTRL: 0xA3,
            pygame.K_LALT: 0xA4, pygame.K_RALT: 0xA5,
            pygame.K_F1: 0x70, pygame.K_F2: 0x71, pygame.K_F3: 0x72,
            pygame.K_F4: 0x73, pygame.K_F5: 0x74, pygame.K_F6: 0x75,
            pygame.K_F7: 0x76, pygame.K_F8: 0x77, pygame.K_F9: 0x78,
            pygame.K_F10: 0x79, pygame.K_F11: 0x7A, pygame.K_F12: 0x7B}.get(symbol)
