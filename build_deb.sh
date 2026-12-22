#!/bin/sh
# Build daylog_<version>_all.deb  (needs dpkg-deb)
set -e
cd "$(dirname "$0")"
V=${1:-1.0.0}
P=build/daylog_${V}_all
rm -rf build && mkdir -p $P/DEBIAN $P/usr/lib/daylog $P/usr/bin $P/usr/share/applications \
  $P/usr/share/icons/hicolor/256x256/apps $P/usr/share/icons/hicolor/scalable/apps
install -m755 daylog.py daylog_gui.py $P/usr/lib/daylog/
install -m644 teams_calendar.py sources.py update.py $P/usr/lib/daylog/
install -m644 daylog.png $P/usr/share/icons/hicolor/256x256/apps/daylog.png
install -m644 daylog.svg $P/usr/share/icons/hicolor/scalable/apps/daylog.svg
install -m644 packaging/daylog.desktop $P/usr/share/applications/daylog.desktop
printf '#!/bin/sh\nexec python3 /usr/lib/daylog/daylog.py "$@"\n' > $P/usr/bin/daylog
printf '#!/bin/sh\nexec python3 /usr/lib/daylog/daylog_gui.py "$@"\n' > $P/usr/bin/daylog-gui
find $P -type d -exec chmod 755 {} +
chmod 755 $P/usr/bin/daylog $P/usr/bin/daylog-gui
cat > $P/DEBIAN/control <<EOF
Package: daylog
Version: $V
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-tk, git
Maintainer: Satish Gumudavelli <satishgumudavelli@users.noreply.github.com>
Description: Daily work report (browser + Claude Code + git)
 Reads Brave/Chrome history, local Claude Code session files and git commits
 for a chosen date and shows time spent per task. Reads local files only.
EOF
dpkg-deb --root-owner-group --build $P dist/ 2>/dev/null || { mkdir -p dist; dpkg-deb --root-owner-group --build $P dist/; }
echo "built: $(ls dist/*.deb)"
