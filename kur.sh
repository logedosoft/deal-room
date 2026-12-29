#!/bin/bash
# Kullanim: bash apps/deal_room/kur.sh site-adiniz
cd "$(dirname "$0")/../.." || exit 1
SITE="${1:?Site adi verin, ornek: bash apps/deal_room/kur.sh site-adiniz}"
LOG="$PWD/logs/deal_room_kurulum.log"
: > "$LOG"
adim() {
	echo "== $1" | tee -a "$LOG"; shift
	"$@" 2>&1 | tee -a "$LOG"
	if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "DURDU. Ayrinti: $LOG" | tee -a "$LOG"; exit 1; fi
}
paket() {
	if ./env/bin/python -m pip --version >/dev/null 2>&1; then ./env/bin/python -m pip install -q --no-deps -e apps/deal_room
	else uv pip install --python env/bin/python --no-deps -e apps/deal_room; fi
}
listeye_ekle() {
	grep -qx deal_room sites/apps.txt && return 0
	[ -n "$(tail -c1 sites/apps.txt)" ] && echo >> sites/apps.txt
	echo deal_room >> sites/apps.txt
}
adim "1/6 Veritabani yedegi" bench --site "$SITE" backup
adim "2/6 Python paketi" paket
adim "3/6 Uygulama listesi" listeye_ekle
if bench --site "$SITE" list-apps 2>/dev/null | grep -q deal_room; then
	adim "4/6 Guncelleme" bench --site "$SITE" execute deal_room.install.sync
else
	adim "4/6 Kurulum" bench --site "$SITE" install-app deal_room
fi
adim "5/6 Dosyalar" bench build --app deal_room
adim "6/6 Kendi kendine test" bench --site "$SITE" execute deal_room.selftest.run
echo "BITTI. bench start'i yeniden baslatin." | tee -a "$LOG"
