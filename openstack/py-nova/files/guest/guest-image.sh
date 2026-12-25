#!/bin/sh
# Make a small raw disk image, from the system that this runs on, for
# guest-bhyve.sh.  It boots with UEFI, needs no network, reads its config
# drive and repeats on the serial console
#	GUEST-UP boot=<kern.boot_id> uuid=<uuid in the config drive>
# usage: guest-image.sh IMAGE [KERNEL]
set -e
image=$1 kernel=${2:-$(sysctl -n kern.bootfile)}
[ -n "$image" ] || { echo "usage: guest-image.sh IMAGE [KERNEL]" >&2; exit 2; }
w=$(mktemp -d "$image.XXXXXX")
trap 'rm -rf "$w"' EXIT
r=$w/root
mkdir -p "$r/bin" "$r/boot/kernel" "$r/cd" "$r/dev" "$r/etc" "$r/sbin" "$r/tmp" "$w/esp/EFI/BOOT"
cp "$kernel" "$r/boot/kernel/kernel"
cp /boot/device.hints "$r/boot/"
cp /rescue/sh "$r/bin/sh"
for f in init sysctl sed sleep mount mount_cd9660; do ln "$r/bin/sh" "$r/sbin/$f"; done
# The loader's own scripts; the settings below come last.
cp -R /boot/lua /boot/defaults "$r/boot/"
cat > "$r/boot/loader.conf" <<EOF
autoboot_delay="0"
beastie_disable="YES"
boot_serial="YES"
console="comconsole"
vfs.root.mountfrom="ufs:/dev/ufs/guestroot"
EOF
cat > "$r/etc/rc" <<'EOF'
PATH=/sbin:/bin
until mount -t cd9660 -o ro /dev/iso9660/config-2 /cd; do sleep 1; done
uuid=$(sed -n 's/.*"uuid": *"\([^"]*\)".*/\1/p' /cd/openstack/latest/meta_data.json)
while :; do
	echo "GUEST-UP boot=$(sysctl -nx kern.boot_id | sed "s,.*0x,,") uuid=$uuid" > /dev/console
	sleep 5
done &
exit 0
EOF
: > "$r/etc/ttys"
echo "/dev/ufs/guestroot / ufs ro 1 1" > "$r/etc/fstab"
cp /boot/loader.efi "$w/esp/EFI/BOOT/BOOTX64.EFI"
makefs -t msdos -s 40m -o fat_type=16,sectors_per_cluster=4 "$w/esp.img" "$w/esp"
makefs -t ffs -s 256m -o version=2,label=guestroot "$w/root.img" "$r"
mkimg -s gpt -f raw -p "efi:=$w/esp.img" -p "freebsd-ufs:=$w/root.img" -o "$image"
