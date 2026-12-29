#!/usr/bin/env bash
# Kullanım:
#   bash run_demo.sh prepare   -> yeni teklif/dünya için Open-RMF haritasını ve filo ayarını üretir
#   bash run_demo.sh start     -> Gazebo + Open-RMF parçalarını sırayla başlatır
#   bash run_demo.sh patrol        -> iki robota aynı anda, aynı yöne görev verir (biri N_PICK, diğeri N_PACK)
#   bash run_demo.sh patrol-karsi  -> karşılaşma testi: biri N_PICK->N_PACK, diğeri ters yönde
#   bash run_demo.sh stop      -> hepsini kapatır
# Kayıtlar ~/rmf_logs içine yazılır.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORLD="${WORLD:-/mnt/c/Users/ASUS/Downloads/tusmec_warehouse_balanced.world}"
QUOTE="${QUOTE:-$(ls -t "$ROOT"/backend/data/saved_quotes/*.json 2>/dev/null | head -1)}"
OUT="${OUT:-$HOME/rmf_depo}"
NAV_DIR="$HOME/rmf_depo_nav"
CONFIG="$OUT/tusmec_config.yaml"
NAV="$NAV_DIR/0.yaml"
LOG="$HOME/rmf_logs"
mkdir -p "$LOG"

# Robotlar: prepare, çıkışa en yakın ağır ve hafif robotu seçip robots.txt'ye yazar
ROBOTS="$(cat "$OUT/robots.txt" 2>/dev/null)"
HEAVY="${ROBOTS%%,*}"
LIGHT="${ROBOTS##*,}"
WORLD_NAME="$(grep -o '<world name="[^"]*"' "$WORLD" 2>/dev/null | head -1 | cut -d'"' -f2)"

stop_all() {
  for p in fleet_adapter fleet_manager rmf_task_dispatcher rmf_traffic_schedule \
           rmf_gz_bridge parameter_bridge "gz sim"; do
    pkill -9 -f "$p" 2>/dev/null
  done
  sleep 3
  echo "Durduruldu. Kalan süreçler (boş olmalı):"
  ps aux | grep -E "fleet_adapter|fleet_manager|rmf_task_dispatcher|rmf_traffic_schedule|rmf_gz_bridge|parameter_bridge|gz sim" | grep -v grep | grep -v run_demo || echo "  yok"
}

prepare() {
  source /opt/ros/jazzy/setup.bash
  source "$HOME/rmf_ws/install/setup.bash"
  [ -f "$WORLD" ] || { echo "HATA: dünya dosyası yok: $WORLD"; return 1; }
  [ -n "$QUOTE" ] && [ -f "$QUOTE" ] || { echo "HATA: kayıtlı teklif yok (arayüzde 'Kaydet' yapın): $ROOT/backend/data/saved_quotes"; return 1; }
  echo "Dünya : $WORLD"
  echo "Teklif: $QUOTE"
  python3 "$HERE/make_rmf_map.py" --quote "$QUOTE" --world "$WORLD" --robots auto --out "$OUT" || return 1
  for n in N_PICK N_PACK; do
    if ! grep -q "$n" "$OUT/tusmec_depo.building.yaml"; then
      echo "HATA: $n haritada yok; yol ağı sürülebilir değil."
      echo "      Büyük olasılıkla eski yerleşim: backend'i yeniden başlatın, teklifi yeniden hesaplayıp Kaydet'e basın ve Gazebo dosyasını yeniden indirin."
      return 1
    fi
  done
  rm -rf "$NAV_DIR"
  ros2 run rmf_building_map_tools building_map_generator nav "$OUT/tusmec_depo.building.yaml" "$NAV_DIR" || return 1
  ls "$NAV_DIR"
  echo "Hazır. Şimdi: bash $0 start"
}

start_all() {
  [ -f "$NAV" ] && [ -f "$CONFIG" ] && [ -n "$ROBOTS" ] || { echo "Önce: bash $0 prepare"; return 1; }
  stop_all
  source /opt/ros/jazzy/setup.bash
  source "$HOME/rmf_ws/install/setup.bash"
  SIM="--ros-args -p use_sim_time:=true"
  echo "Robotlar: $ROBOTS  (dünya: $WORLD_NAME)"

  nohup gz sim -r "$WORLD" > "$LOG/1_gazebo.log" 2>&1 &
  echo "Gazebo açılıyor, 10 sn bekleniyor..."; sleep 10

  nohup ros2 run ros_gz_bridge parameter_bridge \
    /clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock \
    "/model/$HEAVY/cmd_vel@geometry_msgs/msg/Twist]gz.msgs.Twist" \
    "/model/$HEAVY/odom@nav_msgs/msg/Odometry[gz.msgs.Odometry" \
    "/model/$LIGHT/cmd_vel@geometry_msgs/msg/Twist]gz.msgs.Twist" \
    "/model/$LIGHT/odom@nav_msgs/msg/Odometry[gz.msgs.Odometry" \
    "/world/$WORLD_NAME/dynamic_pose/info@tf2_msgs/msg/TFMessage[gz.msgs.Pose_V" \
    > "$LOG/2_gz_ros_bridge.log" 2>&1 &
  nohup ros2 run rmf_traffic_ros2 rmf_traffic_schedule $SIM > "$LOG/3_schedule.log" 2>&1 &
  sleep 4

  nohup python3 "$HERE/rmf_gz_bridge.py" --world "$WORLD" --robots "$ROBOTS" $SIM \
    > "$LOG/4_rmf_gz_bridge.log" 2>&1 &
  nohup ros2 run rmf_demos_fleet_adapter fleet_manager \
    --config_file "$CONFIG" --nav_graph "$NAV" $SIM > "$LOG/5_fleet_manager.log" 2>&1 &
  sleep 5

  nohup ros2 run rmf_demos_fleet_adapter fleet_adapter -c "$CONFIG" -n "$NAV" -sim $SIM \
    > "$LOG/6_fleet_adapter.log" 2>&1 &
  nohup ros2 run rmf_task_ros2 rmf_task_dispatcher $SIM > "$LOG/7_dispatcher.log" 2>&1 &
  sleep 8

  echo "Hazır. Kayıtlar: $LOG"
  echo "Görev göndermek için: bash $0 patrol"
}

patrol() {
  source /opt/ros/jazzy/setup.bash
  source "$HOME/rmf_ws/install/setup.bash"
  # Aynı yöne, farklı hedeflere: robotlar karşılaşmadan aynı anda yola çıkabilir
  ros2 run rmf_demos_tasks dispatch_patrol -p N_PICK -n 1 --use_sim_time > "$LOG/8_gorev_1.log" 2>&1 &
  ros2 run rmf_demos_tasks dispatch_patrol -p N_PACK -n 1 --use_sim_time > "$LOG/8_gorev_2.log" 2>&1 &
  wait
  echo "İki görev gönderildi (aynı yöne). Sonuç: $LOG/8_gorev_*.log"
}

patrol_karsi() {
  source /opt/ros/jazzy/setup.bash
  source "$HOME/rmf_ws/install/setup.bash"
  # Karşılaşma testi: biri N_PICK->N_PACK, diğeri ters yönde. Open-RMF biri diğerini bekletir ya da dolaştırır.
  ros2 run rmf_demos_tasks dispatch_patrol -p N_PICK N_PACK -n 1 --use_sim_time > "$LOG/8_gorev_1.log" 2>&1 &
  ros2 run rmf_demos_tasks dispatch_patrol -p N_PACK N_PICK -n 1 --use_sim_time > "$LOG/8_gorev_2.log" 2>&1 &
  wait
  echo "İki görev gönderildi (karşılaşma testi). Sonuç: $LOG/8_gorev_*.log"
}

case "${1:-}" in
  prepare) prepare ;;
  start)   start_all ;;
  patrol)  patrol ;;
  patrol-karsi) patrol_karsi ;;
  stop)    stop_all ;;
  *) echo "Kullanım: bash run_demo.sh prepare|start|patrol|patrol-karsi|stop" ;;
esac