#!/usr/bin/env python3
"""Gazebo'da bir robotu KAPALI DÖNGÜ ile sürer: konumu okur, hedefe göre hız komutu üretir.

Açık döngü demosundan (gazebo_fleet_demo.py) farkı: robot "şu kadar saniye git" komutuyla
değil, her adımda gerçek konumuna bakılarak hedefe götürülür. Hedefe vardığı ölçülür.

Kullanım (ROS 2 ortamı yüklü terminalde):
    python3 scripts/gazebo_closed_loop_demo.py --world tusmec_warehouse_balanced.world

Ön koşullar:
  1. Gazebo çalışıyor (simülasyon oynatılıyor olmalı): gz sim -r tusmec_warehouse_balanced.world
  2. Köprü çalışıyor (ayrı terminalde, açık kalmalı; hem komut hem konum köprülenir):
     ros2 run ros_gz_bridge parameter_bridge \
       /model/tusmec_heavy_15/cmd_vel@geometry_msgs/msg/Twist@gz.msgs.Twist \
       /model/tusmec_heavy_15/odom@nav_msgs/msg/Odometry@gz.msgs.Odometry

Konum hakkında: Gazebo'nun diferansiyel sürüş eklentisi konumu robotun başlangıç noktasına
göre (0,0) verir. Bu betik başlangıç konumunu .world dosyasından okuyup ekleyerek dünya
koordinatına çevirir.

Sınırlar: Engelden kaçınma YOKTUR; varsayılan hedefler .world dosyasındaki boş alana göre
seçilmiştir. Başka hedef verirken rafların ve diğer robotların yerini kontrol edin.
Tekerlek kayması nedeniyle konum bilgisi zamanla kayabilir (odometri), bu yüzden
ulaşılan konum Gazebo'nun gerçek konumundan küçük farklı olabilir.
"""
import argparse
import csv
import math
import sys
import time
import xml.etree.ElementTree as ET
from typing import List, Optional, Tuple

ROBOT = "tusmec_heavy_15"
# Şarj alanındaki boş bölge (raflar x>=21'de başlar). Robot başlangıç noktasına geri döner.
DEFAULT_GOALS = [(18.55, 46.0), (20.0, 46.0), (20.0, 43.0), (18.55, 40.5)]

MAX_LINEAR = 0.8        # m/s
MAX_ANGULAR = 1.0       # rad/s
ROTATE_ONLY_ABOVE = 0.4  # rad: yön hatası bundan büyükse önce olduğu yerde döner
K_LINEAR = 0.8
K_ANGULAR = 1.5
GOAL_TOLERANCE = 0.15   # m
GOAL_TIMEOUT = 60.0     # sn
HZ = 20


def clamp(v: float, lim: float) -> float:
    return max(-lim, min(lim, v))


def normalize_angle(a: float) -> float:
    while a > math.pi:
        a -= 2 * math.pi
    while a < -math.pi:
        a += 2 * math.pi
    return a


def compute_cmd(pose: Tuple[float, float, float], goal: Tuple[float, float]) -> Tuple[float, float, float]:
    """(x, y, yaw) ve hedef -> (ileri hız, dönüş hızı, kalan mesafe). Saf hesap, Gazebo gerekmez."""
    x, y, yaw = pose
    dx, dy = goal[0] - x, goal[1] - y
    dist = math.hypot(dx, dy)
    err = normalize_angle(math.atan2(dy, dx) - yaw)
    w = clamp(K_ANGULAR * err, MAX_ANGULAR)
    if abs(err) > ROTATE_ONLY_ABOVE:
        return 0.0, w, dist
    v = min(MAX_LINEAR, K_LINEAR * dist) * math.cos(err)
    return max(0.0, v), w, dist


def odom_to_world(start: Tuple[float, float, float], odom_xy_yaw: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Başlangıca göre odometriyi dünya koordinatına çevirir."""
    sx, sy, syaw = start
    ox, oy, oyaw = odom_xy_yaw
    c, s = math.cos(syaw), math.sin(syaw)
    return sx + c * ox - s * oy, sy + s * ox + c * oy, normalize_angle(syaw + oyaw)


def read_start_pose(world_path: str, robot: str) -> Tuple[float, float, float]:
    """.world dosyasından robotun başlangıç konumunu (x, y, yaw) okur."""
    root = ET.parse(world_path).getroot()
    for model in root.iter("model"):
        if model.get("name") == robot:
            pose = model.find("pose")
            if pose is None or not (pose.text or "").strip():
                break
            v = [float(p) for p in pose.text.split()]
            return v[0], v[1], v[5]
    raise ValueError(f"{world_path} içinde '{robot}' robotunun konumu bulunamadı.")


def parse_goals(text: str) -> List[Tuple[float, float]]:
    """'18.5,46;20,46' biçimindeki hedef listesini okur."""
    goals = []
    for part in text.split(";"):
        x, y = part.split(",")
        goals.append((float(x), float(y)))
    return goals


def run(args: argparse.Namespace) -> int:
    import rclpy
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry

    start = read_start_pose(args.world, args.robot)
    goals = parse_goals(args.goals) if args.goals else DEFAULT_GOALS

    rclpy.init()
    node = rclpy.create_node("tusmec_closed_loop")
    pub = node.create_publisher(Twist, f"/model/{args.robot}/cmd_vel", 10)
    state = {"odom": None}

    def on_odom(msg: "Odometry") -> None:
        q = msg.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        state["odom"] = (msg.pose.pose.position.x, msg.pose.pose.position.y, yaw)

    node.create_subscription(Odometry, f"/model/{args.robot}/odom", on_odom, 10)

    def spin(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            rclpy.spin_once(node, timeout_sec=0.01)

    def stop() -> None:
        pub.publish(Twist())

    results = []
    ok_all = False
    try:
        wait_until = time.time() + 10
        while state["odom"] is None and time.time() < wait_until:
            rclpy.spin_once(node, timeout_sec=0.1)
        if state["odom"] is None:
            print("HATA: Robotun konumu (odom) gelmiyor. Gazebo oynatılıyor mu ve köprü açık mı?")
            return 1

        print(f"Robot: {args.robot}  Başlangıç: x={start[0]:.2f} y={start[1]:.2f} yaw={start[2]:.2f}")
        ok_all = True
        for i, goal in enumerate(goals, 1):
            t0 = time.time()
            reached = False
            while time.time() - t0 < GOAL_TIMEOUT:
                rclpy.spin_once(node, timeout_sec=1.0 / HZ)
                pose = odom_to_world(start, state["odom"])
                v, w, dist = compute_cmd(pose, goal)
                if dist < GOAL_TOLERANCE:
                    reached = True
                    break
                msg = Twist()
                msg.linear.x = v
                msg.angular.z = w
                pub.publish(msg)
            stop()
            spin(0.5)
            pose = odom_to_world(start, state["odom"])
            err = math.hypot(goal[0] - pose[0], goal[1] - pose[1])
            elapsed = time.time() - t0
            results.append((i, goal[0], goal[1], pose[0], pose[1], err, elapsed, reached))
            print(f"Hedef {i}: ({goal[0]:.2f}, {goal[1]:.2f}) -> ulaşılan ({pose[0]:.2f}, {pose[1]:.2f}) "
                  f"hata {err:.2f} m, {elapsed:.1f} sn  {'TAMAM' if reached else 'ZAMAN AŞIMI'}")
            ok_all = ok_all and reached
            if not reached:
                break
    except KeyboardInterrupt:
        print("Durduruldu")
    finally:
        stop()
        node.destroy_node()
        rclpy.shutdown()

    if args.csv and results:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh)
            wr.writerow(["hedef_no", "hedef_x", "hedef_y", "ulasilan_x", "ulasilan_y", "hata_m", "sure_sn", "ulasildi"])
            wr.writerows(results)
        print(f"Sonuçlar yazıldı: {args.csv}")
    print("SONUÇ:", "tüm hedeflere ulaşıldı" if ok_all else "tamamlanamadı")
    return 0 if ok_all else 1


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Gazebo kapalı döngü robot sürüşü")
    p.add_argument("--world", default="tusmec_warehouse_balanced.world", help="robot başlangıç konumunun okunacağı .world")
    p.add_argument("--robot", default=ROBOT)
    p.add_argument("--goals", default="", help="örn: '18.55,46;20,46;20,43;18.55,40.5' (m, dünya koordinatı)")
    p.add_argument("--csv", default="closed_loop_sonuc.csv", help="sonuç tablosu (boş bırakılırsa yazılmaz)")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())