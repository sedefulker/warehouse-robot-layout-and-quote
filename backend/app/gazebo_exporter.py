from pathlib import Path
from typing import List
from app.schemas import LayoutVariant, WarehouseInput, ZoneBlock

FLOOR_ZONE_TYPES = {"charging", "receiving", "shipping", "picking", "conveyor"}

def _static_box_xml(
    name: str,
    x: float,
    y: float,
    z: float,
    size_x: float,
    size_y: float,
    size_z: float,
    rgba: str,
    has_collision: bool = True,
) -> str:
    """Duvar, kolon, raf, paketleme istasyonu veya zemin işaretleme bloğu üretir."""
    collision_xml = ""
    if has_collision:
        collision_xml = f"""
        <collision name="collision">
          <geometry>
            <box><size>{size_x:.3f} {size_y:.3f} {size_z:.3f}</size></box>
          </geometry>
        </collision>"""

    return f"""
    <model name="{name}">
      <static>true</static>
      <pose>{x:.3f} {y:.3f} {z:.3f} 0 0 0</pose>
      <link name="link">{collision_xml}
        <visual name="visual">
          <geometry>
            <box><size>{size_x:.3f} {size_y:.3f} {size_z:.3f}</size></box>
          </geometry>
          <material>
            <ambient>{rgba}</ambient>
            <diffuse>{rgba}</diffuse>
          </material>
        </visual>
      </link>
    </model>"""


def _amr_robot_xml(
    robot_id: str,
    x: float,
    y: float,
    is_heavy: bool,
    theta: float = 0.0,
) -> str:
    """
    Modern Gazebo (gz-sim-diff-drive-system) ile ROS 2 /cmd_vel üzerinden
    sürülebilen tekerlekli diferansiyel sürüş AMR modeli üretir.
    """
    if is_heavy:
        length, width, height = 1.20, 0.85, 0.36
        wheel_r, wheel_w = 0.10, 0.06
        mass = 160.0
        rgba = "0.85 0.20 0.15 1"
    else:
        length, width, height = 0.75, 0.55, 0.26
        wheel_r, wheel_w = 0.08, 0.05
        mass = 55.0
        rgba = "0.95 0.50 0.10 1"

    wheel_sep = width + wheel_w
    wheel_y = wheel_sep / 2.0
    caster_x = (length / 2.0) - wheel_r
    chassis_z = wheel_r + (height / 2.0)

    ixx = (mass / 12.0) * (width**2 + height**2)
    iyy = (mass / 12.0) * (length**2 + height**2)
    izz = (mass / 12.0) * (length**2 + width**2)

    return f"""
    <model name="{robot_id}">
      <static>false</static>
      <pose>{x:.3f} {y:.3f} 0.005 0 0 {theta:.4f}</pose>

      <link name="base_link">
        <pose>0 0 {chassis_z:.3f} 0 0 0</pose>
        <inertial>
          <mass>{mass:.1f}</mass>
          <inertia>
            <ixx>{ixx:.3f}</ixx><ixy>0</ixy><ixz>0</ixz>
            <iyy>{iyy:.3f}</iyy><iyz>0</iyz><izz>{izz:.3f}</izz>
          </inertia>
        </inertial>
        <collision name="chassis_collision">
          <geometry><box><size>{length:.3f} {width:.3f} {height:.3f}</size></box></geometry>
        </collision>
        <visual name="chassis_visual">
          <geometry><box><size>{length:.3f} {width:.3f} {height:.3f}</size></box></geometry>
          <material><ambient>{rgba}</ambient><diffuse>{rgba}</diffuse></material>
        </visual>
        <visual name="front_indicator">
          <pose>{length * 0.42:.3f} 0 {height * 0.52:.3f} 0 0 0</pose>
          <geometry><box><size>0.12 {width * 0.6:.3f} 0.03</size></box></geometry>
          <material><ambient>0.1 0.1 0.1 1</ambient><diffuse>0.1 0.1 0.1 1</diffuse></material>
        </visual>
      </link>

      <link name="left_wheel">
        <pose>0 {wheel_y:.3f} {wheel_r:.3f} -1.570796 0 0</pose>
        <inertial>
          <mass>2.5</mass>
          <inertia><ixx>0.01</ixx><ixy>0</ixy><ixz>0</ixz><iyy>0.01</iyy><iyz>0</iyz><izz>0.01</izz></inertia>
        </inertial>
        <collision name="collision">
          <geometry><cylinder><radius>{wheel_r:.3f}</radius><length>{wheel_w:.3f}</length></cylinder></geometry>
          <surface><friction><ode><mu>1.2</mu><mu2>1.2</mu2></ode></friction></surface>
        </collision>
        <visual name="visual">
          <geometry><cylinder><radius>{wheel_r:.3f}</radius><length>{wheel_w:.3f}</length></cylinder></geometry>
          <material><ambient>0.15 0.15 0.15 1</ambient><diffuse>0.15 0.15 0.15 1</diffuse></material>
        </visual>
      </link>

      <link name="right_wheel">
        <pose>0 {-wheel_y:.3f} {wheel_r:.3f} -1.570796 0 0</pose>
        <inertial>
          <mass>2.5</mass>
          <inertia><ixx>0.01</ixx><ixy>0</ixy><ixz>0</ixz><iyy>0.01</iyy><iyz>0</iyz><izz>0.01</izz></inertia>
        </inertial>
        <collision name="collision">
          <geometry><cylinder><radius>{wheel_r:.3f}</radius><length>{wheel_w:.3f}</length></cylinder></geometry>
          <surface><friction><ode><mu>1.2</mu><mu2>1.2</mu2></ode></friction></surface>
        </collision>
        <visual name="visual">
          <geometry><cylinder><radius>{wheel_r:.3f}</radius><length>{wheel_w:.3f}</length></cylinder></geometry>
          <material><ambient>0.15 0.15 0.15 1</ambient><diffuse>0.15 0.15 0.15 1</diffuse></material>
        </visual>
      </link>

      <link name="front_caster">
        <pose>{caster_x:.3f} 0 {wheel_r * 0.5:.3f} 0 0 0</pose>
        <inertial>
          <mass>1.0</mass>
          <inertia><ixx>0.002</ixx><ixy>0</ixy><ixz>0</ixz><iyy>0.002</iyy><iyz>0</iyz><izz>0.002</izz></inertia>
        </inertial>
        <collision name="collision">
          <geometry><sphere><radius>{wheel_r * 0.5:.3f}</radius></sphere></geometry>
          <surface><friction><ode><mu>0.001</mu><mu2>0.001</mu2></ode></friction></surface>
        </collision>
      </link>

      <link name="rear_caster">
        <pose>{-caster_x:.3f} 0 {wheel_r * 0.5:.3f} 0 0 0</pose>
        <inertial>
          <mass>1.0</mass>
          <inertia><ixx>0.002</ixx><ixy>0</ixy><ixz>0</ixz><iyy>0.002</iyy><iyz>0</iyz><izz>0.002</izz></inertia>
        </inertial>
        <collision name="collision">
          <geometry><sphere><radius>{wheel_r * 0.5:.3f}</radius></sphere></geometry>
          <surface><friction><ode><mu>0.001</mu><mu2>0.001</mu2></ode></friction></surface>
        </collision>
      </link>

      <joint name="left_wheel_joint" type="revolute">
        <parent>base_link</parent>
        <child>left_wheel</child>
        <axis><xyz>0 0 1</xyz></axis>
      </joint>

      <joint name="right_wheel_joint" type="revolute">
        <parent>base_link</parent>
        <child>right_wheel</child>
        <axis><xyz>0 0 1</xyz></axis>
      </joint>

      <joint name="front_caster_joint" type="ball">
        <parent>base_link</parent>
        <child>front_caster</child>
      </joint>

      <joint name="rear_caster_joint" type="ball">
        <parent>base_link</parent>
        <child>rear_caster</child>
      </joint>

      <plugin filename="gz-sim-diff-drive-system" name="gz::sim::systems::DiffDrive">
        <left_joint>left_wheel_joint</left_joint>
        <right_joint>right_wheel_joint</right_joint>
        <wheel_separation>{wheel_sep:.3f}</wheel_separation>
        <wheel_radius>{wheel_r:.3f}</wheel_radius>
        <max_linear_acceleration>1.5</max_linear_acceleration>
        <odom_publish_frequency>20</odom_publish_frequency>
        <topic>/model/{robot_id}/cmd_vel</topic>
        <odom_topic>/model/{robot_id}/odom</odom_topic>
        <frame_id>odom</frame_id>
        <child_frame_id>base_link</child_frame_id>
      </plugin>
    </model>"""


def _is_clear_of_columns(
    rx: float,
    ry: float,
    column_zones: List[ZoneBlock],
    clearance_m: float = 0.95,
) -> bool:
    """Spawn edilecek AMR'nin yapısal kolonlarla fiziksel olarak çakışmadığını doğrular."""
    for col in column_zones:
        cx = col.x + (col.width / 2.0)
        cy = col.y + (col.height / 2.0)
        if abs(rx - cx) < clearance_m and abs(ry - cy) < clearance_m:
            return False
    return True


def export_layout_to_gazebo_world(
    data: WarehouseInput,
    variant: LayoutVariant,
    output_path: Path,
) -> Path:
    """
    Depo yerleşim varyantını ve AMR filosunu modern Gazebo SDF 1.9 .world dosyası olarak kaydeder.
    """
    models_xml: List[str] = []

    length_m = data.length_m
    width_m = data.width_m
    height_m = data.clear_height_m
    wall_t = 0.3

    # 1. Çevre duvarları
    models_xml.append(_static_box_xml("wall_south", length_m / 2.0, -wall_t / 2.0, height_m / 2.0, length_m, wall_t, height_m, "0.75 0.75 0.78 1"))
    models_xml.append(_static_box_xml("wall_north", length_m / 2.0, width_m + wall_t / 2.0, height_m / 2.0, length_m, wall_t, height_m, "0.75 0.75 0.78 1"))
    models_xml.append(_static_box_xml("wall_west", -wall_t / 2.0, width_m / 2.0, height_m / 2.0, wall_t, width_m, height_m, "0.75 0.75 0.78 1"))
    models_xml.append(_static_box_xml("wall_east", length_m + wall_t / 2.0, width_m / 2.0, height_m / 2.0, wall_t, width_m, height_m, "0.75 0.75 0.78 1"))

    # 2. Operasyonel bölgeler ve yapısal kolonlar
    rgba_map = {
        "storage": "0.18 0.45 0.85 1",
        "picking": "0.10 0.65 0.75 1",
        "conveyor": "0.15 0.15 0.18 1",
        "packing": "0.15 0.70 0.35 1",
        "charging": "0.90 0.70 0.10 1",
        "receiving": "0.45 0.48 0.52 1",
        "shipping": "0.35 0.38 0.42 1",
        "column": "0.25 0.27 0.30 1",
    }

    column_zones: List[ZoneBlock] = []
    for idx, zone in enumerate(variant.zones):
        if zone.zone_type == "column":
            column_zones.append(zone)
        is_floor_zone = zone.zone_type in FLOOR_ZONE_TYPES
        z_h = 0.005 if is_floor_zone else max(0.20, zone.z_height)
        cx = zone.x + (zone.width / 2.0)
        cy = zone.y + (zone.height / 2.0)
        cz = z_h / 2.0
        rgba = rgba_map.get(zone.zone_type, "0.6 0.6 0.6 1")
        models_xml.append(
            _static_box_xml(
                name=f"zone_{zone.zone_type}_{idx:03d}",
                x=cx,
                y=cy,
                z=cz,
                size_x=max(0.2, zone.width),
                size_y=max(0.2, zone.height),
                size_z=z_h,
                rgba=rgba,
                has_collision=not is_floor_zone,
            )
        )

    # 3. Heterojen AMR filosu (4 GB RAM için demo sahnesinde kolonlarla çakışmayan en fazla 6 robot spawn edilir)
    all_robots = [
        r
        for r in variant.tuscore_topology.get("robots", [])
        if _is_clear_of_columns(float(r["x"]), float(r["y"]), column_zones)
    ]
    lights = [r for r in all_robots if r["robot_type"] != "heavy_amr"]
    heavies = [r for r in all_robots if r["robot_type"] == "heavy_amr"]
    n_heavy = min(len(heavies), max(3, 6 - len(lights)))
    n_light = min(len(lights), 6 - n_heavy)
    robots = lights[:n_light] + heavies[:n_heavy]
    # Demo sahnesinde robotların önü açık kalsın diye geniş aralıklı yerleşim slotları kullanılır
    demo_slots = variant.tuscore_topology.get("demo_spawn_slots", [])
    for i, rob in enumerate(robots):
        px, py = (demo_slots[i] if i < len(demo_slots) else (rob["x"], rob["y"]))
        models_xml.append(
            _amr_robot_xml(
                robot_id=rob["robot_id"],
                x=float(px),
                y=float(py),
                is_heavy=(rob["robot_type"] == "heavy_amr"),
                theta=float(rob.get("theta", 0.0)),
            )
        )

    world_xml = f"""<?xml version="1.0" ?>
<sdf version="1.9">
  <world name="tusmec_warehouse_{variant.variant_name}">
    <physics name="1ms" type="ignored">
      <max_step_size>0.002</max_step_size>
      <real_time_factor>1.0</real_time_factor>
    </physics>

    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>

    <light type="directional" name="sun">
      <cast_shadows>false</cast_shadows>
      <pose>0 0 25 0 0 0</pose>
      <diffuse>0.9 0.9 0.9 1</diffuse>
      <specular>0.2 0.2 0.2 1</specular>
      <direction>-0.4 0.3 -0.9</direction>
    </light>

    <model name="ground_plane">
      <static>true</static>
      <link name="link">
        <collision name="collision">
          <geometry><plane><normal>0 0 1</normal><size>500 500</size></plane></geometry>
        </collision>
        <visual name="visual">
          <geometry><plane><normal>0 0 1</normal><size>500 500</size></plane></geometry>
          <material><ambient>0.85 0.85 0.87 1</ambient><diffuse>0.85 0.85 0.87 1</diffuse></material>
        </visual>
      </link>
    </model>

    <gui fullscreen="0">
      <camera name="user_camera">
        <pose>{length_m / 2.0:.1f} {-width_m * 0.45:.1f} {max(length_m, width_m) * 0.75:.1f} 0 0.85 1.57</pose>
      </camera>
    </gui>
{''.join(models_xml)}
  </world>
</sdf>
"""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(world_xml, encoding="utf-8")
    return output_path


if __name__ == "__main__":
    from app.schemas import AutomationLevel
    from app.sizing_engine import calculate_sizing_and_cost
    from app.layout_engine import generate_layout_variants

    sample = WarehouseInput(
        project_name="Gazebo Demo Deposu",
        length_m=40,
        width_m=30,
        clear_height_m=7.5,
        dock_count=3,
        sku_count=4500,
        pallet_ratio=0.1,
        case_ratio=0.4,
        piece_ratio=0.5,
        total_storage_pallets=1200,
        daily_orders=1800,
        lines_per_order=2.5,
        peak_factor=1.4,
        shifts_per_day=2,
        automation_level=AutomationLevel.PARTIAL,
    )
    bom, _, _ = calculate_sizing_and_cost(sample)
    variants = generate_layout_variants(sample, bom)
    world_file = Path(__file__).resolve().parent.parent / "data" / "generated_warehouse.world"
    export_layout_to_gazebo_world(sample, variants[0], world_file)
    print(f"Modern Gazebo sahne dosyası üretildi: {world_file}")