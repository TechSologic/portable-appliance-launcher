#!/bin/sh
# live-boot sources this after its generic block-device search function.
find_livefs() {
    medium=$(readlink -f /dev/disk/by-label/PAL_LIVE) || return 1
    [ -b "$medium" ] || return 1
    case "$(readlink -f "/sys/class/block/${medium##*/}")" in
        */usb[0-9]*/*|*/block/sr[0-9]*) ;;
        *) return 1 ;;
    esac
    [ "$(blkid -s TYPE -o value "$medium")" = iso9660 ] || return 1
    check_dev null "$medium"
}
