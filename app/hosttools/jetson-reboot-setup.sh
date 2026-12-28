#!/bin/sh
# 讓家庭中控／資安中心的「網路監測」可以直接幫 Jetson 重新開機。在樹莓派上跑一次，會問一次 Jetson 的密碼（sudo）。
# 做兩件事，都在 Jetson 上：
#   1. /etc/sudoers.d/homehub-reboot：nan 可以不用密碼跑 /usr/sbin/reboot（只有這一個指令）
#   2. ~/.ssh/authorized_keys 加一把金鑰，綁死成「一連上就重新開機」：這把金鑰不能登入、不能跑別的指令、不能轉埠
# 要拿掉：在 Jetson 上 sudo rm /etc/sudoers.d/homehub-reboot，再把 authorized_keys 裡有 homehub-jetson-reboot 的那一行刪掉。
set -e
KEY="$HOME/.ssh/homehub_jetson"
[ -f "$KEY.pub" ] || ssh-keygen -q -t ed25519 -N "" -C homehub-jetson-reboot -f "$KEY"
PUB=$(cat "$KEY.pub")
ssh -t jetson "set -e
echo 'nan ALL=(root) NOPASSWD: /usr/sbin/reboot' | sudo tee /etc/sudoers.d/homehub-reboot >/dev/null
sudo chmod 440 /etc/sudoers.d/homehub-reboot
sudo visudo -cf /etc/sudoers.d/homehub-reboot
grep -q 'homehub-jetson-reboot' ~/.ssh/authorized_keys || echo 'command=\"sudo -n /usr/sbin/reboot\",restrict $PUB' >> ~/.ssh/authorized_keys
echo 設定好了"
