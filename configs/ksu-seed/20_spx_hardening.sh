#!/system/bin/sh
# Keep /proc visibility restrictions, but never rewrite boot trust properties.
mount -o remount,hidepid=invisible,gid=3009 /proc 2>/dev/null || \
    mount -o remount,hidepid=2,gid=3009 /proc 2>/dev/null || true
