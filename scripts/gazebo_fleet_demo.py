#!/usr/bin/env python3
"""Gazebo sahnesinde iki robotu (bir ağır, bir hafif) ROS 2 ile sürer.

Kullanım (ROS 2 ortamı yüklü terminalde):
    source /opt/ros/lyrical/setup.bash
    python3 scripts/gazebo_fleet_demo.py

Ön koşullar:
  1. Gazebo çalışıyor: gz sim -r depo.world
  2. Köprü çalışıyor (ayrı terminalde, açık kalmalı):
     ros2 run ros_gz_bridge parameter_bridge \
       /model/tusmec_heavy_15/cmd_vel@geometry_msgs/msg/Twist@gz.msgs.Twist \
       /model/tusmec_light_03/cmd_vel@geometry_msgs/msg/Twist@gz.msgs.Twist

Not: Hareket süreye göre planlanmıştır (açık döngü). Robotun konumu okunmaz;
robot adları ve süreler kullanılan .world dosyasına göre değiştirilebilir.
"""
import sys
import time

import rclpy
from geometry_msgs.msg import Twist

HEAVY = "tusmec_heavy_15"
LIGHT = "tusmec_light_03"

# (açıklama, ileri hız m/s, dönüş hızı rad/s, süre sn)
PLAN = [
    ("Düz ileri", 1.0, 0.0, 9.6),
    ("Sağa dön", 0.0, -0.5, 4.5),
    ("Koridorda düz ileri", 1.0, 0.0, 18.0),
    ("Dur", 0.0, 0.0, 0.5),
]
PUBLISH_HZ = 10


def main() -> int:
    rclpy.init()
    node = rclpy.create_node("tusmec_fleet_demo")
    pub_heavy = node.create_publisher(Twist, f"/model/{HEAVY}/cmd_vel", 10)
    pub_light = node.create_publisher(Twist, f"/model/{LIGHT}/cmd_vel", 10)

    try:
        for label, linear, angular, seconds in PLAN:
            node.get_logger().info(f"{label}: v={linear} m/s, w={angular} rad/s, {seconds} sn")
            msg = Twist()
            msg.linear.x = linear
            msg.angular.z = angular
            for _ in range(int(seconds * PUBLISH_HZ)):
                pub_heavy.publish(msg)
                pub_light.publish(msg)
                time.sleep(1.0 / PUBLISH_HZ)
    except KeyboardInterrupt:
        stop = Twist()
        pub_heavy.publish(stop)
        pub_light.publish(stop)
        node.get_logger().info("Durduruldu")
    finally:
        node.destroy_node()
        rclpy.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())