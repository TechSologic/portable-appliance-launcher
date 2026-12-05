// Limited recovery for a selected appliance volume after the allocation check.
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <ntfs-3g/volume.h>
#include <ntfs-3g/bootsect.h>

// For this layout NTFS stores a duplicate boot sector at the end of the
// partition. Restore only a blank duplicate with unambiguous geometry.
static int check_boot_copy(ntfs_volume *volume, int repair)
{
    unsigned char primary[4096], backup[4096], blank[4096] = {0};
    int size = volume->sector_size;
    if (size < (int)sizeof(NTFS_BOOT_SECTOR) || size > (int)sizeof(primary))
        return -1;

    s64 bytes = ntfs_device_size_get(volume->dev, 1);
    if (bytes <= size || bytes % size ||
        ntfs_pread(volume->dev, 0, size, primary) != size ||
        ntfs_pread(volume->dev, bytes - size, size, backup) != size)
        return -1;

    NTFS_BOOT_SECTOR *boot = (NTFS_BOOT_SECTOR *)primary;
    if (!ntfs_boot_sector_is_ntfs(boot) || le16_to_cpu(boot->bpb.bytes_per_sector) != size ||
        sle64_to_cpu(boot->number_of_sectors) != bytes / size - 1 ||
        le16_to_cpu(boot->end_of_sector_marker) != 0xaa55)
        return -1;
    if (!memcmp(primary, backup, size))
        return 0;
    if (memcmp(backup, blank, size))
        return -1;
    if (!repair)
        return 0;

    if (ntfs_pwrite(volume->dev, bytes - size, size, primary) != size ||
        ntfs_device_sync(volume->dev) ||
        ntfs_pread(volume->dev, bytes - size, size, backup) != size ||
        memcmp(primary, backup, size))
        return -1;
    puts("Restored the blank NTFS backup boot sector from the primary copy.");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2)
        return EXIT_FAILURE;

    ntfs_volume *volume = ntfs_mount(argv[1], NTFS_MNT_RDONLY);
    if (!volume)
        return EXIT_FAILURE;
    int eligible = volume->flags == VOLUME_IS_DIRTY && volume->major_ver == 3 &&
                   !ntfs_version_is_supported(volume) && !check_boot_copy(volume, 0);
    if (ntfs_umount(volume, FALSE) || !eligible)
        return EXIT_FAILURE;

    // No journal recovery, hibernation override or read-only fallback.
    volume = ntfs_mount(argv[1], NTFS_MNT_NONE);
    if (!volume) {
        if (errno == EPERM)
            fputs("Windows may be hibernated. Resume Windows and safely eject the drive.\n", stderr);
        else
            perror("NTFS refused a writable open");
        return EXIT_FAILURE;
    }

    int result = EXIT_FAILURE;
    if (volume->flags == VOLUME_IS_DIRTY && volume->major_ver == 3 &&
        !ntfs_version_is_supported(volume) && !check_boot_copy(volume, 1) &&
        !ntfs_volume_write_flags(volume, 0))
        result = EXIT_SUCCESS;

    if (ntfs_umount(volume, FALSE))
        result = EXIT_FAILURE;
    return result;
}
