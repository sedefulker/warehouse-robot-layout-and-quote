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
  - Noktadaki yönelim (yaw) hizalanmaz, yalnızca konuma gidilir.
  - Robotlar arası çarpışma kaçınmasını Open-RMF trafik yönetimi yapar, bu betik yapmaz.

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
from gazebo_closed_loop_demo import compute_cmd, odom_to_world, read_start_pose  # noqa: E402

LEVEL = "L1"
FLEET = "tusmec"
FINAL_TOLERANCE = 0.15      # m, son nokta
MID_TOLERANCE = 0.30        # m, aradaki noktalar (dur-kalk yapmasın)
SAME_POINT = 0.15           # m, yolun ilk noktası (robotun kendisi) ise atlanır
CONTROL_HZ = 20


class RobotRunner:
    """Tek robotun yol izleme durumu. ROS gerektirmez, bu yüzden bilgisayarda test edilebilir."""

    def __init__(self, name: str):
        self.name = name
        self.task_id = ""
        self.waypoints: List[Tuple[float, float]] = []
        self.moving = False

    def set_path(self, task_id: str, points: List[Tuple[float, float]], pose: Tuple[float, float, float]) -> None:
        self.task_id = task_id
        # Yolun ilk noktası robotun o anki konumudur; zaten oradaysa atla
        pts = [p for p in points if math.dist(p, pose[:2]) > SAME_POINT]
        self.waypoints = pts
        self.moving = bool(pts)

    def step(self, pose: Tuple[float, float, float]) -> Tuple[float, float]:
        """Mevcut konumdan (v, w) hız komutu üretir; hedefe varılınca bir sonraki noktaya geçer."""
        while self.moving and self.waypoints:
            tol = FINAL_TOLERANCE if len(self.waypoints) == 1 else MID_TOLERANCE
            v, w, dist = compute_cmd(pose, self.waypoints[0])
            if dist < tol:
                self.waypoints.pop(0)
                continue
            return v, w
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
            runner = self.runners[msg.robot_name]
            if runner.task_id != msg.task_id:
                self.get_logger().info(f"{msg.robot_name}: yeni görev {msg.task_id}, {len(pts)} nokta")
            runner.set_path(msg.task_id, pts, pose)

        def tick(self) -> None:
            for r, runner in self.runners.items():
                pose = self.world_pose(r)
                if pose is None:
                    continue
                v, w = runner.step(pose)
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