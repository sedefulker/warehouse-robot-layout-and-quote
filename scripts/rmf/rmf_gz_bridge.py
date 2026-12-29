#!/usr/bin/env python3
"""Open-RMF <-> Gazebo köprüsü: Open-RMF'in "şu noktalara git" isteğini diferansiyel sürüşlü
robotlarımızın kapalı döngü denetleyicisine çevirir.

Open-RMF'in demosunda robotu "slotcar" eklentisi sürer. Bizim robotlarımız cmd_vel/odom ile
çalıştığı için bu betik o eklentinin yerini alır:
  - `robot_path_requests` konusunu dinler (fleet_manager.py yayınlar)
  - robotu yoldaki noktalara götürür (scripts/gazebo_closed_loop_demo.py'daki denetleyici)
  - `robot_state` konusuna konum, görev numarası ve durum yayınlar (fleet_manager.py bunu okur)

Sınırlar (dürüst liste):
  - Pil simüle edilmez; battery_percent sabit 100 yayınlanır.
  - Son noktada, Open-RMF'in istediği yöne (yaw) yerinde dönülür; aradaki noktalarda yönelim hizalanmaz.
  - Robotlar arası çarpışma kaçınmasını esas olarak Open-RMF trafik yönetimi yapar. Bu betik yalnızca
    son çare bir "yakınlık freni" ekler: önde, çok yakında başka robot varsa yavaşlar/durur.
    Bu fren lidar DEĞİLDİR: duvar/raf/insan görmez, yalnızca köprünün yönettiği robotları bilir.

Ön koşullar: Gazebo çalışıyor (-r), köprü açık (cmd_vel, odom ve /clock):
  ros2 run ros_gz_bridge parameter_bridge \
    /model/tusmec_heavy_15/cmd_vel@geometry_msgs/msg/Twist@gz.msgs.Twist \
    /model/tusmec_heavy_15/odom@nav_msgs/msg/Odometry@gz.msgs.Odometry \
    /clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock
    /world/<dünya_adı>/dynamic_pose/info@tf2_msgs/msg/TFMessage[gz.msgs.Pose_V   (gerçek konum, varsayılan kaynak)

Kullanım:
  python3 scripts/rmf/rmf_gz_bridge.py --world tusmec_warehouse_balanced.world \
      --robots tusmec_heavy_15 --ros-args -p use_sim_time:=true
"""
import argparse
import math
import os
import sys
from typing import List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from gazebo_closed_loop_demo import (  # noqa: E402
    MAX_ANGULAR, clamp, compute_cmd, normalize_angle, odom_to_world, read_start_pose,
)

LEVEL = "L1"
FLEET = "tusmec"
FINAL_TOLERANCE = 0.15      # m, son nokta
MID_TOLERANCE = 0.30        # m, aradaki noktalar (dur-kalk yapmasın)
SAME_POINT = 0.15           # m, yolun ilk noktası (robotun kendisi) ise atlanır
CONTROL_HZ = 20
YAW_TOLERANCE = 0.10        # rad (~6 derece), son noktadaki yönelim toleransı
ALIGN_TIMEOUT_S = 8.0       # yönelim bu sürede tutmazsa vazgeç (görev takılmasın)
ALIGN_MIN_W = 0.2           # rad/s, çok küçük hata için bile dönebilsin
# Robotların köşegen yarıçapı (.world'deki kutulardan: ağır 1.20x0.85 -> 0.735, hafif 0.75x0.55 -> 0.465)
HEAVY_RADIUS = 0.74
LIGHT_RADIUS = 0.47
STOP_MARGIN = 0.25          # m, iki robotun yarıçapları toplamına eklenen güvenlik payı (dur)
CREEP_MARGIN = 0.08         # m, sabır süresi dolunca bu paya kadar yavaşça yaklaşılabilir
SLOW_BAND = 1.0             # m, durma mesafesinin ötesinde yavaşlama bandı
PATIENCE_S = 10.0           # s, bu kadar bekleyen robot yavaş sürünerek devam eder (kilitlenmeyi önler)
CREEP_FACTOR = 0.3
FRONT_CONE = math.radians(70)   # önde sayılan açı (iki yana)


def robot_radius(name: str) -> float:
    return HEAVY_RADIUS if "heavy" in name else LIGHT_RADIUS


def safety_factor(pose: Tuple[float, float, float], my_radius: float,
                  others: List[Tuple[float, float, float]], patient: bool = False) -> float:
    """Yakınlık freni: 0.0 (dur) ile 1.0 (serbest) arası hız çarpanı. Saf hesap, ROS gerekmez.

    others: (x, y, yarıçap) listesi. Durma mesafesi = iki yarıçap + STOP_MARGIN (robota göre değişir,
    sabit bir sayı değil). Yalnızca robotun önündeki (FRONT_CONE içindeki) robotlara bakar.
    patient=True (uzun süre beklemiş): pay CREEP_MARGIN'e iner ve robot CREEP_FACTOR hızıyla sürünür;
    iki gövdenin gerçekten değeceği mesafenin altına yine de inmez.
    """
    x, y, yaw = pose
    factor = 1.0
    for ox, oy, orad in others:
        d = math.hypot(ox - x, oy - y)
        touch = my_radius + orad
        stop = touch + (CREEP_MARGIN if patient else STOP_MARGIN)
        if d >= stop + SLOW_BAND:
            continue
        bearing = abs(normalize_angle(math.atan2(oy - y, ox - x) - yaw))
        if bearing > FRONT_CONE and d > touch:
            continue   # yanımızda/arkamızda ve değme mesafesinde değil
        if d <= stop:
            f = 0.0
        else:
            f = (d - stop) / SLOW_BAND
        if patient and f > 0.0:
            f = min(f, CREEP_FACTOR)
        elif patient and d > touch + 0.03:
            f = CREEP_FACTOR       # sabırlı: engel payının içinde ama değmiyor, sürün
        factor = min(factor, f)
    return factor


class RobotRunner:
    """Tek robotun yol izleme durumu. ROS gerektirmez, bu yüzden bilgisayarda test edilebilir."""

    def __init__(self, name: str):
        self.name = name
        self.task_id = ""
        self.waypoints: List[Tuple[float, float]] = []
        self.moving = False
        self.align_yaw: Optional[float] = None   # son noktada varılacak yönelim
        self.align_ticks = 0
        self.blocked_ticks = 0                   # yakınlık freniyle duran süre (tick)

    def set_path(self, task_id: str, points: List[Tuple[float, float]], pose: Tuple[float, float, float],
                 final_yaw: Optional[float] = None) -> None:
        if task_id != self.task_id:
            self.align_yaw = None
            self.align_ticks = 0
        self.task_id = task_id
        # Yolun ilk noktası robotun o anki konumudur; zaten oradaysa atla
        pts = [p for p in points if math.dist(p, pose[:2]) > SAME_POINT]
        self.waypoints = pts
        if pts and final_yaw is not None:
            self.align_yaw = final_yaw       # sadece gerçekten bir yere gidiliyorsa hizala
            self.align_ticks = 0
        self.moving = bool(pts) or self.align_yaw is not None

    def step(self, pose: Tuple[float, float, float], safety: float = 1.0) -> Tuple[float, float]:
        """Mevcut konumdan (v, w) hız komutu üretir; hedefe varılınca bir sonraki noktaya geçer.

        safety: yakınlık freni çarpanı (0..1), yalnızca ileri hızı kısar.
        """
        while self.moving and self.waypoints:
            tol = FINAL_TOLERANCE if len(self.waypoints) == 1 else MID_TOLERANCE
            v, w, dist = compute_cmd(pose, self.waypoints[0])
            if dist < tol:
                self.waypoints.pop(0)
                continue
            self.blocked_ticks = self.blocked_ticks + 1 if (safety <= CREEP_FACTOR and v > 0) else 0
            return v * safety, w
        if self.moving and self.align_yaw is not None:
            err = normalize_angle(self.align_yaw - pose[2])
            self.align_ticks += 1
            if abs(err) < YAW_TOLERANCE or self.align_ticks > ALIGN_TIMEOUT_S * CONTROL_HZ:
                self.align_yaw = None
            else:
                w = clamp(1.5 * err, MAX_ANGULAR)
                if abs(w) < ALIGN_MIN_W:
                    w = math.copysign(ALIGN_MIN_W, err)
                return 0.0, w
        self.moving = False
        return 0.0, 0.0


TRACK_GATE_M = 0.5   # bir mesajda robot en fazla bu kadar yer değiştirmiş sayılır


def match_poses(last: dict, poses: List[Tuple[float, float, float]], gate: float = TRACK_GATE_M) -> dict:
    """Adsız konum listesini, robotların son bilinen konumuna en yakın olanla eşleştirir.

    Gazebo'nun dynamic_pose/info mesajında robot adı yok (child_frame_id boş), ama başlangıç konumu
    biliniyor ve robot bir mesajda çok az hareket ediyor. Her robot kendi son konumuna gate (m)
    içindeki en yakın konumu alır; aynı konum iki robota verilmez.
    Sınır: iki robot gate'ten yakın olursa karışabilir.
    """
    pairs = []
    for r, (lx, ly, *_rest) in last.items():
        for i, (x, y, _yaw) in enumerate(poses):
            d = math.hypot(x - lx, y - ly)
            if d <= gate:
                pairs.append((d, r, i))
    pairs.sort()
    out, used = {}, set()
    for d, r, i in pairs:
        if r in out or i in used:
            continue
        out[r] = poses[i]
        used.add(i)
    return out


def read_world_name(world_path: str) -> str:
    """.world dosyasındaki <world name="..."> değerini okur (Gazebo konu adlarında geçer)."""
    import xml.etree.ElementTree as ET
    world = ET.parse(world_path).getroot().find("world")
    if world is None or not world.get("name"):
        raise ValueError(f"{world_path} içinde <world name=...> bulunamadı.")
    return world.get("name")


def quat_to_yaw(x: float, y: float, z: float, w: float) -> float:
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def run(args: argparse.Namespace, ros_args: List[str]) -> int:
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from tf2_msgs.msg import TFMessage
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rmf_fleet_msgs.msg import Location, PathRequest, RobotMode, RobotState

    robots = [r.strip() for r in args.robots.split(",") if r.strip()]

    class Bridge(Node):
        def __init__(self) -> None:
            super().__init__("tusmec_rmf_gz_bridge")
            self.runners = {r: RobotRunner(r) for r in robots}
            self.start = {r: read_start_pose(args.world, r) for r in robots}
            self.odom = {r: None for r in robots}
            self.truth = {r: None for r in robots}   # Gazebo'nun gerçek konumu (x, y, yaw)
            self.use_truth = args.pose_source == "gt"
            self.pubs = {}
            self.seq = {r: 0 for r in robots}
            for r in robots:
                self.pubs[r] = self.create_publisher(Twist, f"/model/{r}/cmd_vel", 10)
                self.create_subscription(Odometry, f"/model/{r}/odom", self._make_odom_cb(r), 10)
            if self.use_truth:
                topic = f"/world/{read_world_name(args.world)}/dynamic_pose/info"
                self.create_subscription(TFMessage, topic, self.on_truth, qos_profile_sensor_data)
                self.get_logger().info(f"Konum kaynağı: Gazebo gerçek konumu ({topic})")
                self.create_timer(5.0, self.warn_no_truth)
            else:
                self.get_logger().info("Konum kaynağı: odometri (kayma birikebilir)")
            self.create_subscription(PathRequest, "robot_path_requests", self.on_path, 10)
            self.state_pub = self.create_publisher(RobotState, "robot_state", 10)
            self.create_timer(1.0 / CONTROL_HZ, self.tick)
            self.get_logger().info(f"Köprü hazır. Robotlar: {robots}, filo: {args.fleet}")

        def _make_odom_cb(self, r: str):
            def cb(msg: Odometry) -> None:
                q = msg.pose.pose.orientation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                self.odom[r] = (msg.pose.pose.position.x, msg.pose.pose.position.y, yaw)
            return cb

        def on_truth(self, msg) -> None:
            poses = []
            for t in msg.transforms:
                q, p = t.transform.rotation, t.transform.translation
                poses.append((p.x, p.y, quat_to_yaw(q.x, q.y, q.z, q.w)))
            # Başlangıçta her robotun konumu .world'den bilinir; sonra en yakın eşleşmeyle izlenir
            last = {r: (self.truth[r] or self.start[r]) for r in robots}
            for r, pose in match_poses(last, poses).items():
                self.truth[r] = pose

        def warn_no_truth(self) -> None:
            missing = [r for r in robots if self.truth[r] is None]
            if missing:
                self.get_logger().warn(f"Gazebo gerçek konumu gelmedi: {missing}. "
                                       "Köprü ayarında /world/.../dynamic_pose/info var mı? (--pose-source odom ile eski yöntem)")

        def world_pose(self, r: str) -> Optional[Tuple[float, float, float]]:
            if self.use_truth:
                return self.truth[r]
            if self.odom[r] is None:
                return None
            return odom_to_world(self.start[r], self.odom[r])

        def on_path(self, msg: PathRequest) -> None:
            if msg.fleet_name != args.fleet or msg.robot_name not in self.runners:
                return
            pose = self.world_pose(msg.robot_name)
            if pose is None:
                self.get_logger().warn(f"{msg.robot_name}: konum (odom) henüz gelmedi, istek atlandı")
                return
            pts = [(loc.x, loc.y) for loc in msg.path]
            final_yaw = float(msg.path[-1].yaw) if msg.path else None
            if msg.path and math.dist((msg.path[-1].x, msg.path[-1].y), self.start[msg.robot_name][:2]) < 0.3:
                final_yaw = self.start[msg.robot_name][2]   # şarj/park noktası: başlangıçtaki yöne dön
            runner = self.runners[msg.robot_name]
            if runner.task_id != msg.task_id:
                yaw_txt = "-" if final_yaw is None else f"{final_yaw:.2f} rad"
                self.get_logger().info(
                    f"{msg.robot_name}: yeni görev {msg.task_id}, {len(pts)} nokta, son yönelim {yaw_txt}")
            runner.set_path(msg.task_id, pts, pose, final_yaw)

        def tick(self) -> None:
            for r, runner in self.runners.items():
                pose = self.world_pose(r)
                if pose is None:
                    continue
                others = [(p[0], p[1], robot_radius(o)) for o, p in
                          ((o, self.world_pose(o)) for o in self.runners if o != r) if p]
                patient = runner.blocked_ticks > PATIENCE_S * CONTROL_HZ
                v, w = runner.step(pose, safety_factor(pose, robot_radius(r), others, patient))
                if runner.blocked_ticks and runner.blocked_ticks % (5 * CONTROL_HZ) == 1:
                    self.get_logger().warn(f"{r}: önde robot var, yakınlık freniyle bekliyor")
                cmd = Twist()
                cmd.linear.x = v
                cmd.angular.z = w
                self.pubs[r].publish(cmd)
                self.publish_state(r, runner, pose)

        def publish_state(self, r: str, runner: RobotRunner, pose: Tuple[float, float, float]) -> None:
            now = self.get_clock().now().to_msg()

            def loc(x: float, y: float, yaw: float = 0.0) -> Location:
                m = Location()
                m.t = now
                m.x, m.y, m.yaw = float(x), float(y), float(yaw)
                m.level_name = LEVEL
                return m

            st = RobotState()
            st.name = r
            st.model = "tusmec_amr"
            st.task_id = runner.task_id
            self.seq[r] += 1
            st.seq = self.seq[r]
            st.mode.mode = RobotMode.MODE_MOVING if runner.moving else RobotMode.MODE_IDLE
            st.battery_percent = 100.0
            st.location = loc(pose[0], pose[1], pose[2])
            st.path = [loc(x, y) for x, y in runner.waypoints]
            self.state_pub.publish(st)

    rclpy.init(args=ros_args)
    node = Bridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        for pub in node.pubs.values():
            pub.publish(Twist())
        node.destroy_node()
        rclpy.shutdown()
    return 0


def main() -> int:
    try:
        from rclpy.utilities import remove_ros_args
        argv = remove_ros_args(sys.argv)
    except ImportError:
        argv = sys.argv
    p = argparse.ArgumentParser(description="Open-RMF <-> Gazebo köprüsü")
    p.add_argument("--world", required=True)
    p.add_argument("--robots", default="tusmec_heavy_15")
    p.add_argument("--fleet", default=FLEET)
    p.add_argument("--pose-source", choices=["gt", "odom"], default="gt",
                   help="gt: Gazebo gerçek konumu (önerilen), odom: tekerlek odometrisi (çarpınca kayar)")
    args = p.parse_args(argv[1:])
    return run(args, sys.argv)


if __name__ == "__main__":
    sys.exit(main())