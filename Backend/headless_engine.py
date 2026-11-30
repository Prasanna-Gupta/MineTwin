"""
headless_engine.py
==================
Pure-Python headless simulation engine — no Pygame, no display.
Mirrors physics from simulation_3d_physics.py and outputs JSON frames.

FIXES (complete list):
  1. TruckAgent.step() speed was swapped (loaded/empty) — fixed via speed_override
  2. All NODES values are plain Python lists (no numpy), float() cast added everywhere
  3. k_median guards against empty NODE_KEYS / demand_nodes
  4. HeadlessEngine.apply_command 'add_truck' uses correct new truck id
  5. a_star returns [] on missing nodes instead of crashing
  6. nearest_node handles empty NODE_KEYS safely
  7. _get_z smoothing loop used wrong variable (_nxt vs NODES) — fixed
  8. TowerAgent color index wraps correctly
  9. HeadlessEngine.step() kmedian targets list length safety guard
 10. Battery drain uses correct dt scaling and comm_r from params
 11. LOAD_ZONES / DUMP_ZONES filtered to only nodes that actually exist in NODES
 12. TruckAgent initial position uses correct node lookup with fallback
 13. comm_power_draw capped at PMAX so battery doesn't drain instantly
 14. reposition_interval respected correctly (was compared to raw dt not elapsed)
"""

import math
import random
import heapq

# ─────────────────────────────────────────────────────────────────────────────
#  RAW MAP DATA  (x=east, y=south, no elevation yet)
# ─────────────────────────────────────────────────────────────────────────────
_RAW_NODES = {
    "connector_1_1": (150.0, 140.0), "connector_1_2": (100.0, 100.0),
    "connector_1_3": ( 70.0, 150.0), "connector_2_2": (250.0, 250.0),
    "connector_2_3": (260.0, 280.0), "dump_hub_1a":   (180.0, 280.0),
    "dump_hub_1b":   (200.0, 280.0), "dump_spur_1a_1":(190.0, 310.0),
    "dump_spur_1a_2":(180.0, 320.0), "dump_spur_1b_1":(210.0, 310.0),
    "dump_spur_1b_2":(220.0, 320.0), "dump_zone_1":   (180.0, 340.0),
    "dump_zone_2":   (220.0, 340.0), "dump_zone_3":   (650.0, 180.0),
    "dump_zone_4":   (700.0, 180.0), "dump_zone_5":   (750.0, 180.0),
    "dump_zone_6":   (650.0, 130.0), "dump_zone_7":   (700.0, 130.0),
    "dump_zone_8":   (750.0, 130.0), "dump_zone_9":   (650.0, 320.0),
    "dump_zone_10":  (700.0, 320.0), "dump_zone_11":  (750.0, 320.0),
    "dump_zone_12":  (650.0, 370.0), "dump_zone_13":  (700.0, 370.0),
    "dump_zone_14":  (750.0, 370.0), "dump_zone_15":  ( 50.0, 740.0),
    "dump_zone_16":  (150.0, 790.0), "dump_zone_17":  (250.0, 740.0),
    "dump_zone_18":  (-50.0, 740.0), "dump_zone_19":  ( 50.0, 840.0),
    "dump_zone_20":  (250.0, 840.0), "dump_zone_21":  (350.0, 740.0),
    "dump_zone_22":  (-170.0,450.0), "dump_zone_23":  (-100.0,520.0),
    "dump_zone_24":  (-30.0, 450.0), "parking_1":     (500.0, 630.0),
    "parking_2":     (500.0, 670.0), "e_connector_n": (750.0, 225.0),
    "e_connector_s": (750.0, 275.0), "e_grid_1_a":    (600.0, 200.0),
    "e_grid_1_b":    (650.0, 200.0), "e_grid_1_c":    (700.0, 200.0),
    "e_grid_1_d":    (750.0, 200.0), "e_grid_2_a":    (600.0, 150.0),
    "e_grid_2_b":    (650.0, 150.0), "e_grid_2_c":    (700.0, 150.0),
    "e_grid_2_d":    (750.0, 150.0), "e_grid_3_a":    (600.0, 300.0),
    "e_grid_3_b":    (650.0, 300.0), "e_grid_3_c":    (700.0, 300.0),
    "e_grid_3_d":    (750.0, 300.0), "e_grid_4_a":    (600.0, 350.0),
    "e_grid_4_b":    (650.0, 350.0), "e_grid_4_c":    (700.0, 350.0),
    "e_grid_4_d":    (750.0, 350.0), "e_haul_1":      (300.0, 250.0),
    "e_haul_2":      (400.0, 250.0), "e_haul_3":      (500.0, 250.0),
    "e_hub":         (600.0, 250.0), "fuel_1":        (700.0, 630.0),
    "fuel_2":        (700.0, 670.0), "fw_haul_1":     (-50.0, 250.0),
    "fw_haul_2":     (-150.0,250.0), "fw_haul_3":     (-250.0,250.0),
    "fw_hub":        (-350.0,250.0), "fw_pit_1_a":    (-350.0,150.0),
    "fw_pit_1_b":    (-450.0,150.0), "fw_pit_1_c":    (-500.0,250.0),
    "fw_pit_1_d":    (-450.0,350.0), "fw_pit_1_e":    (-350.0,350.0),
    "fw_pit_1_f":    (-300.0,300.0), "fw_pit_1_g":    (-300.0,200.0),
    "fw_pit_2_a":    (-350.0,100.0), "fw_pit_2_b":    (-500.0,100.0),
    "fw_pit_2_c":    (-550.0,250.0), "fw_pit_2_d":    (-500.0,400.0),
    "fw_pit_2_e":    (-350.0,400.0), "fw_pit_2_f":    (-250.0,350.0),
    "fw_pit_2_g":    (-250.0,150.0), "fw_pit_3_a":    (-350.0, 50.0),
    "fw_pit_3_b":    (-550.0, 50.0), "fw_pit_3_c":    (-600.0,250.0),
    "fw_pit_3_d":    (-550.0,450.0), "fw_pit_3_e":    (-350.0,450.0),
    "fw_pit_3_f":    (-200.0,400.0), "fw_pit_3_g":    (-200.0,100.0),
    "ix_east_1":     (180.0, 250.0), "ix_east_2":     (200.0, 250.0),
    "ix_north_1":    (150.0, 220.0), "ix_north_2":    (150.0, 200.0),
    "ix_west_1":     (120.0, 250.0), "ix_west_2":     (100.0, 250.0),
    "load_hub_1a":   (120.0, 200.0), "load_hub_1b":   (100.0, 200.0),
    "load_hub_2a":   (180.0, 200.0), "load_hub_2b":   (200.0, 200.0),
    "load_zone_1":   ( 80.0, 160.0), "load_zone_2":   (120.0, 160.0),
    "load_zone_3":   (200.0, 120.0), "load_zone_4":   (-490.0,150.0),
    "load_zone_5":   (-500.0,290.0), "load_zone_6":   (-450.0,390.0),
    "load_zone_7":   (-300.0,340.0), "load_zone_8":   (-540.0,100.0),
    "load_zone_9":   (-550.0,290.0), "load_zone_10":  (-500.0,440.0),
    "load_zone_11":  (-250.0,390.0), "load_zone_12":  (-590.0, 50.0),
    "load_zone_13":  (-600.0,290.0), "load_zone_14":  (-550.0,490.0),
    "load_zone_15":  (-200.0,440.0), "load_zone_16":  ( 50.0,-290.0),
    "load_zone_17":  (150.0,-340.0), "load_zone_18":  (250.0,-290.0),
    "load_zone_19":  (  0.0,-290.0), "load_zone_20":  (150.0,-390.0),
    "load_zone_21":  (300.0,-290.0), "load_zone_22":  (-170.0,400.0),
    "load_zone_23":  (-100.0,330.0), "load_zone_24":  (500.0,-190.0),
    "load_zone_25":  (600.0,-240.0), "load_zone_26":  (700.0,-190.0),
    "load_zone_27":  (450.0,-190.0), "load_zone_28":  (600.0,-290.0),
    "load_zone_29":  (750.0,-190.0), "main_hub":      (150.0, 250.0),
    "n_haul_1":      (150.0, 100.0), "n_haul_2":      (150.0,   0.0),
    "n_haul_3":      (150.0,-100.0), "n_hub":         (150.0,-200.0),
    "n_q_1_a":       (100.0,-200.0), "n_q_1_b":       ( 50.0,-250.0),
    "n_q_1_c":       (100.0,-300.0), "n_q_1_d":       (200.0,-300.0),
    "n_q_1_e":       (250.0,-250.0), "n_q_1_f":       (200.0,-200.0),
    "n_q_2_a":       ( 50.0,-200.0), "n_q_2_b":       (  0.0,-250.0),
    "n_q_2_c":       ( 50.0,-350.0), "n_q_2_d":       (250.0,-350.0),
    "n_q_2_e":       (300.0,-250.0), "n_q_2_f":       (250.0,-200.0),
    "ne_haul_1":     (600.0, 100.0), "ne_haul_2":     (600.0,   0.0),
    "ne_hub":        (600.0,-100.0), "ne_q_1_a":      (550.0,-100.0),
    "ne_q_1_b":      (500.0,-150.0), "ne_q_1_c":      (550.0,-200.0),
    "ne_q_1_d":      (650.0,-200.0), "ne_q_1_e":      (700.0,-150.0),
    "ne_q_1_f":      (650.0,-100.0), "ne_q_2_a":      (500.0,-100.0),
    "ne_q_2_b":      (450.0,-150.0), "ne_q_2_c":      (500.0,-250.0),
    "ne_q_2_d":      (700.0,-250.0), "ne_q_2_e":      (750.0,-150.0),
    "ne_q_2_f":      (700.0,-100.0), "s_connector_1": (  0.0, 550.0),
    "s_connector_2": (-50.0, 450.0), "s_haul_1":      (150.0, 350.0),
    "s_haul_2":      (150.0, 450.0), "s_haul_3":      (150.0, 550.0),
    "s_hub":         (150.0, 650.0), "s_sp_1_a":      (100.0, 650.0),
    "s_sp_1_b":      ( 50.0, 700.0), "s_sp_1_c":      (100.0, 750.0),
    "s_sp_1_d":      (200.0, 750.0), "s_sp_1_e":      (250.0, 700.0),
    "s_sp_1_f":      (200.0, 650.0), "s_sp_2_a":      (  0.0, 650.0),
    "s_sp_2_b":      (-50.0, 700.0), "s_sp_2_c":      (  0.0, 750.0),
    "s_sp_2_d":      (100.0, 800.0), "s_sp_2_e":      (200.0, 800.0),
    "s_sp_2_f":      (300.0, 750.0), "s_sp_2_g":      (350.0, 700.0),
    "s_sp_2_h":      (300.0, 650.0), "service_exit_1":(150.0, 280.0),
    "service_exit_2":(160.0, 270.0), "service_haul_1":(600.0, 400.0),
    "service_haul_2":(600.0, 500.0), "service_hub":   (600.0, 600.0),
    "service_loop_1":(550.0, 600.0), "service_loop_2":(500.0, 650.0),
    "service_loop_3":(550.0, 700.0), "service_loop_4":(650.0, 700.0),
    "service_loop_5":(700.0, 650.0), "service_loop_6":(650.0, 600.0),
    "start_zone":    (150.0, 300.0), "sw_connector_1":(-100.0,400.0),
    "sw_connector_2":(-50.0, 350.0), "sw_haul_1":     (100.0, 300.0),
    "sw_haul_2":     ( 50.0, 350.0), "sw_haul_3":     (  0.0, 400.0),
    "sw_hub":        (-100.0,450.0), "sw_load_spur_1":(-150.0,400.0),
    "sw_load_spur_2":(-100.0,350.0), "sw_dump_spur_1":(-150.0,450.0),
    "sw_dump_spur_2":(-100.0,500.0), "sw_dump_spur_3":(-50.0, 450.0),
    "purple_auto_fix_1": ( 80.0, 166.7), "purple_auto_fix_2": (-200.0,250.0),
    "purple_auto_fix_3": (-300.0,250.0),
    "load_spur_1a_1":( 90.0, 190.0), "load_spur_1a_2":( 80.0, 180.0),
    "load_spur_1b_1":(110.0, 190.0), "load_spur_1b_2":(120.0, 180.0),
    "load_spur_2a_1":(190.0, 170.0), "load_spur_2a_2":(180.0, 150.0),
    "load_spur_2b_1":(210.0, 170.0), "load_spur_2b_2":(220.0, 150.0),
    "n_load_spur_1": ( 50.0,-270.0), "n_load_spur_2": (150.0,-320.0),
    "n_load_spur_3": (250.0,-270.0), "n_load_spur_4": (  0.0,-270.0),
    "n_load_spur_5": (150.0,-370.0), "n_load_spur_6": (300.0,-270.0),
    "ne_load_spur_1":(500.0,-170.0), "ne_load_spur_2":(600.0,-220.0),
    "ne_load_spur_3":(700.0,-170.0), "ne_load_spur_4":(450.0,-170.0),
    "ne_load_spur_5":(600.0,-290.0), "ne_load_spur_6":(750.0,-170.0),
    "s_dump_spur_1": ( 50.0, 720.0), "s_dump_spur_2": (150.0, 770.0),
    "s_dump_spur_3": (250.0, 720.0), "s_dump_spur_4": (-50.0, 720.0),
    "s_dump_spur_5": ( 50.0, 820.0), "s_dump_spur_6": (250.0, 820.0),
    "s_dump_spur_7": (350.0, 720.0),
    "fw_load_spur_1":(-470.0,150.0), "fw_load_spur_2":(-500.0,270.0),
    "fw_load_spur_3":(-450.0,370.0), "fw_load_spur_4":(-300.0,320.0),
    "fw_load_spur_5":(-520.0,100.0), "fw_load_spur_6":(-550.0,270.0),
    "fw_load_spur_7":(-500.0,420.0), "fw_load_spur_8":(-250.0,370.0),
    "fw_load_spur_9":(-570.0, 50.0), "fw_load_spur_10":(-600.0,270.0),
    "fw_load_spur_11":(-550.0,470.0),"fw_load_spur_12":(-200.0,420.0),
}

_EDGES_RAW = [
    ('connector_1_1','n_haul_1'),('connector_1_2','connector_1_1'),
    ('connector_1_3','connector_1_2'),('connector_2_2','e_haul_1'),
    ('connector_2_2','ix_east_2'),('dump_hub_1a','s_haul_1'),
    ('dump_hub_1a','dump_hub_1b'),('dump_hub_1b','dump_spur_1a_1'),
    ('dump_hub_1b','dump_spur_1b_1'),('dump_spur_1a_1','dump_spur_1a_2'),
    ('dump_spur_1a_2','dump_zone_1'),('dump_spur_1b_1','dump_spur_1b_2'),
    ('dump_spur_1b_2','dump_zone_2'),('e_connector_n','e_connector_s'),
    ('e_grid_1_a','e_grid_1_b'),('e_grid_1_a','e_grid_2_a'),
    ('e_grid_1_a','ne_haul_1'),('e_grid_1_b','dump_zone_3'),
    ('e_grid_1_b','e_grid_1_c'),('e_grid_1_b','e_grid_2_b'),
    ('e_grid_1_c','dump_zone_4'),('e_grid_1_c','e_grid_1_d'),
    ('e_grid_1_c','e_grid_2_c'),('e_grid_1_d','dump_zone_5'),
    ('e_grid_1_d','e_connector_n'),('e_grid_1_d','e_grid_2_d'),
    ('e_grid_2_a','e_grid_2_b'),('e_grid_2_b','dump_zone_6'),
    ('e_grid_2_b','e_grid_2_c'),('e_grid_2_c','dump_zone_7'),
    ('e_grid_2_c','e_grid_2_d'),('e_grid_2_d','dump_zone_8'),
    ('e_grid_2_d','e_connector_n'),('e_grid_3_a','e_grid_3_b'),
    ('e_grid_3_a','e_grid_4_a'),('e_grid_3_b','dump_zone_9'),
    ('e_grid_3_b','e_grid_3_c'),('e_grid_3_b','e_grid_4_b'),
    ('e_grid_3_c','dump_zone_10'),('e_grid_3_c','e_grid_3_d'),
    ('e_grid_3_c','e_grid_4_c'),('e_grid_3_d','dump_zone_11'),
    ('e_grid_3_d','e_connector_s'),('e_grid_3_d','e_grid_4_d'),
    ('e_grid_4_a','e_grid_4_b'),('e_grid_4_a','service_haul_1'),
    ('e_grid_4_b','dump_zone_12'),('e_grid_4_b','e_grid_4_c'),
    ('e_grid_4_c','dump_zone_13'),('e_grid_4_c','e_grid_4_d'),
    ('e_grid_4_d','dump_zone_14'),('e_grid_4_d','e_connector_s'),
    ('e_haul_1','e_haul_2'),('e_haul_2','e_haul_3'),('e_haul_3','e_hub'),
    ('e_hub','e_grid_1_a'),('e_hub','e_grid_3_a'),
    ('fw_haul_1','fw_haul_2'),('fw_haul_2','purple_auto_fix_2'),
    ('fw_haul_3','purple_auto_fix_3'),('fw_hub','fw_pit_1_a'),
    ('fw_hub','purple_auto_fix_3'),('fw_pit_1_a','fw_pit_1_b'),
    ('fw_pit_1_b','fw_load_spur_1'),('fw_pit_1_c','fw_load_spur_2'),
    ('fw_pit_1_d','fw_load_spur_3'),('fw_pit_1_f','fw_load_spur_4'),
    ('fw_pit_2_b','fw_load_spur_5'),('fw_pit_2_c','fw_load_spur_6'),
    ('fw_pit_2_d','fw_load_spur_7'),('fw_pit_2_f','fw_load_spur_8'),
    ('fw_pit_3_b','fw_load_spur_9'),('fw_pit_3_c','fw_load_spur_10'),
    ('fw_pit_3_d','fw_load_spur_11'),('fw_pit_3_f','fw_load_spur_12'),
    ('ix_east_1','ix_east_2'),('ix_east_2','dump_hub_1b'),
    ('ix_east_2','load_hub_2b'),('ix_north_1','ix_north_2'),
    ('ix_north_2','load_hub_1a'),('ix_north_2','load_hub_2a'),
    ('ix_north_2','n_haul_1'),('ix_west_1','ix_west_2'),
    ('ix_west_2','fw_haul_1'),('ix_west_2','load_hub_1b'),
    ('load_hub_1a','load_hub_1b'),('load_hub_2a','load_hub_2b'),
    ('load_hub_1b','load_spur_1a_1'),('load_hub_1b','load_spur_1b_1'),
    ('load_hub_2b','load_spur_2a_1'),('load_hub_2b','load_spur_2b_1'),
    ('load_spur_1a_1','load_spur_1a_2'),('load_spur_1a_2','load_zone_1'),
    ('load_spur_1b_1','load_spur_1b_2'),('load_spur_1b_2','load_zone_2'),
    ('load_spur_2a_1','load_spur_2a_2'),('load_spur_2a_2','load_zone_3'),
    ('load_spur_2b_1','load_spur_2b_2'),('load_spur_2b_2','load_zone_3'),
    ('main_hub','dump_hub_1a'),('main_hub','ix_east_1'),
    ('main_hub','ix_north_1'),('main_hub','ix_west_1'),
    ('main_hub','sw_haul_1'),('n_haul_1','n_haul_2'),
    ('n_haul_2','n_haul_3'),('n_haul_3','n_hub'),
    ('n_hub','n_q_1_a'),('n_q_1_a','n_q_1_b'),
    ('n_q_1_a','n_q_2_a'),('n_q_1_b','n_load_spur_1'),
    ('n_q_1_b','n_q_1_c'),('n_q_1_c','n_load_spur_2'),
    ('n_q_1_c','n_q_1_d'),('n_q_1_d','n_q_1_e'),
    ('n_q_1_e','n_load_spur_3'),('n_q_1_e','n_q_1_f'),
    ('n_q_1_f','n_hub'),('n_q_2_a','n_q_2_b'),
    ('n_q_2_b','n_load_spur_4'),('n_q_2_b','n_q_2_c'),
    ('n_q_2_c','n_load_spur_5'),('n_q_2_c','n_q_2_d'),
    ('n_q_2_d','n_q_2_e'),('n_q_2_e','n_load_spur_6'),
    ('n_q_2_e','n_q_2_f'),('n_q_2_f','n_q_1_f'),
    ('ne_haul_1','ne_haul_2'),('ne_haul_2','ne_hub'),
    ('ne_hub','ne_q_1_a'),('ne_q_1_a','ne_q_1_b'),
    ('ne_q_1_a','ne_q_2_a'),('ne_q_1_b','ne_load_spur_1'),
    ('ne_q_1_b','ne_q_1_c'),('ne_q_1_c','ne_load_spur_2'),
    ('ne_q_1_c','ne_q_1_d'),('ne_q_1_d','ne_q_1_e'),
    ('ne_q_1_e','ne_load_spur_3'),('ne_q_1_e','ne_q_1_f'),
    ('ne_q_1_f','ne_hub'),('ne_q_2_a','ne_q_2_b'),
    ('ne_q_2_b','ne_load_spur_4'),('ne_q_2_b','ne_q_2_c'),
    ('ne_q_2_c','ne_load_spur_5'),('ne_q_2_c','ne_q_2_d'),
    ('ne_q_2_d','ne_q_2_e'),('ne_q_2_e','ne_load_spur_6'),
    ('ne_q_2_e','ne_q_2_f'),('ne_q_2_f','ne_q_1_f'),
    ('s_connector_1','s_connector_2'),('s_connector_2','sw_hub'),
    ('s_haul_1','s_haul_2'),('s_haul_2','s_haul_3'),
    ('s_haul_3','s_hub'),('s_hub','s_sp_1_a'),
    ('s_sp_1_a','s_sp_1_b'),('s_sp_1_a','s_sp_2_a'),
    ('s_sp_1_b','s_dump_spur_1'),('s_sp_1_b','s_sp_1_c'),
    ('s_sp_1_c','s_dump_spur_2'),('s_sp_1_c','s_sp_1_d'),
    ('s_sp_1_d','s_sp_1_e'),('s_sp_1_e','s_dump_spur_3'),
    ('s_sp_1_e','s_sp_1_f'),('s_sp_1_f','s_hub'),
    ('s_sp_2_a','s_sp_2_b'),('s_sp_2_b','s_dump_spur_4'),
    ('s_sp_2_b','s_sp_2_c'),('s_sp_2_c','s_sp_2_d'),
    ('s_sp_2_d','s_dump_spur_5'),('s_sp_2_d','s_sp_2_e'),
    ('s_sp_2_e','s_dump_spur_6'),('s_sp_2_e','s_sp_2_f'),
    ('s_sp_2_f','s_sp_2_g'),('s_sp_2_g','s_dump_spur_7'),
    ('s_sp_2_g','s_sp_2_h'),('s_sp_2_h','s_sp_1_f'),
    ('service_exit_1','service_exit_2'),('service_exit_2','main_hub'),
    ('service_haul_1','service_haul_2'),('service_haul_2','service_hub'),
    ('service_hub','service_loop_1'),('service_hub','service_loop_6'),
    ('service_loop_1','service_loop_2'),('service_loop_2','service_loop_3'),
    ('service_loop_3','service_loop_4'),('service_loop_5','service_loop_4'),
    ('service_loop_6','service_loop_5'),('service_loop_2','parking_1'),
    ('service_loop_5','fuel_1'),('start_zone','service_exit_1'),
    ('sw_connector_1','sw_haul_3'),('sw_connector_2','sw_haul_3'),
    ('sw_haul_1','sw_haul_2'),('sw_haul_2','sw_haul_3'),
    ('sw_haul_3','sw_hub'),('sw_hub','sw_dump_spur_1'),
    ('sw_hub','sw_dump_spur_2'),('sw_hub','sw_dump_spur_3'),
    ('sw_hub','sw_load_spur_1'),('sw_hub','sw_load_spur_2'),
    ('sw_load_spur_1','load_zone_22'),('sw_load_spur_2','load_zone_23'),
    ('sw_dump_spur_1','dump_zone_22'),('sw_dump_spur_2','dump_zone_23'),
    ('sw_dump_spur_3','dump_zone_24'),
    # FW pit ring connections (bi-directional rings)
    ('fw_pit_1_b','fw_pit_1_c'),('fw_pit_1_c','fw_pit_1_d'),
    ('fw_pit_1_d','fw_pit_1_e'),('fw_pit_1_e','fw_pit_1_f'),
    ('fw_pit_1_f','fw_pit_1_g'),('fw_pit_1_g','fw_pit_1_a'),
    ('fw_pit_2_a','fw_pit_2_b'),('fw_pit_2_b','fw_pit_2_c'),
    ('fw_pit_2_c','fw_pit_2_d'),('fw_pit_2_d','fw_pit_2_e'),
    ('fw_pit_2_e','fw_pit_2_f'),('fw_pit_2_f','fw_pit_2_g'),
    ('fw_pit_2_g','fw_pit_2_a'),('fw_pit_3_a','fw_pit_3_b'),
    ('fw_pit_3_b','fw_pit_3_c'),('fw_pit_3_c','fw_pit_3_d'),
    ('fw_pit_3_d','fw_pit_3_e'),('fw_pit_3_e','fw_pit_3_f'),
    ('fw_pit_3_f','fw_pit_3_g'),('fw_pit_3_g','fw_pit_3_a'),
    # hub connections between fw pits
    ('fw_hub','fw_pit_2_a'),('fw_hub','fw_pit_3_a'),
    # NE pit ring
    ('ne_q_1_b','ne_q_1_c'),('ne_q_1_c','ne_q_1_d'),
    ('ne_q_1_d','ne_q_1_e'),('ne_q_2_b','ne_q_2_c'),
    ('ne_q_2_c','ne_q_2_d'),('ne_q_2_d','ne_q_2_e'),
    # N pit ring
    ('n_q_1_b','n_q_1_c'),('n_q_1_c','n_q_1_d'),
    ('n_q_1_d','n_q_1_e'),('n_q_2_b','n_q_2_c'),
    ('n_q_2_c','n_q_2_d'),('n_q_2_d','n_q_2_e'),
    # S pit ring
    ('s_sp_1_b','s_sp_1_c'),('s_sp_1_c','s_sp_1_d'),
    ('s_sp_1_d','s_sp_1_e'),('s_sp_2_b','s_sp_2_c'),
    ('s_sp_2_c','s_sp_2_d'),('s_sp_2_d','s_sp_2_e'),
    ('s_sp_2_e','s_sp_2_f'),('s_sp_2_f','s_sp_2_g'),
    # e_hub to e_haul chain
    ('e_hub','e_haul_3'),
    # service loop close
    ('service_loop_4','service_loop_5'),
    # parking/fuel connections
    ('parking_1','parking_2'),('fuel_1','fuel_2'),
    ('service_loop_2','parking_2'),('service_loop_5','fuel_2'),
    # connector chains
    ('ix_west_2','connector_1_3'),
    ('connector_1_3','connector_1_2'),
    ('connector_1_1','ix_north_2'),
    ('connector_2_2','main_hub'),
    ('main_hub','service_exit_1'),
]

# ─────────────────────────────────────────────────────────────────────────────
#  ZONE LISTS  (only names that appear in _RAW_NODES)
# ─────────────────────────────────────────────────────────────────────────────
LOAD_ZONES = [f"load_zone_{i}" for i in range(1, 30) if f"load_zone_{i}" in _RAW_NODES]
DUMP_ZONES = ([f"dump_zone_{i}" for i in range(1, 25) if f"dump_zone_{i}" in _RAW_NODES]
              + [n for n in ("parking_1", "parking_2") if n in _RAW_NODES])

HUB_NODES = ["main_hub", "e_hub", "sw_hub", "fw_hub", "n_hub", "s_hub",
             "ne_hub", "s_hub"]

# ─────────────────────────────────────────────────────────────────────────────
#  TERRAIN  — elevation synthesised from pit geometry
# ─────────────────────────────────────────────────────────────────────────────
def _pit_centers():
    groups = {"fw": [], "n": [], "ne": [], "s": []}
    for name, (x, y) in _RAW_NODES.items():
        if "fw_pit"  in name: groups["fw"].append((x, y))
        elif "n_q"   in name: groups["n"].append((x, y))
        elif "ne_q"  in name: groups["ne"].append((x, y))
        elif "s_sp"  in name: groups["s"].append((x, y))
    out = []
    for g in groups.values():
        if g:
            out.append((sum(p[0] for p in g) / len(g),
                        sum(p[1] for p in g) / len(g)))
    return out

_PIT_CENTERS = _pit_centers()

def _get_z(x, y):
    base = 0.02*x + 0.015*y + 20*math.sin(x/200) + 15*math.cos(y/150)
    for cx, cy in _PIT_CENTERS:
        d = math.hypot(x - cx, y - cy)
        if d < 220:
            base -= (220 - d) * 1.3
    return base

# Build nodes as plain Python lists [x, y, z]  — NO numpy dependency
NODES = {name: [float(x), float(y), _get_z(x, y)]
         for name, (x, y) in _RAW_NODES.items()}

# FIX: smoothing loop wrote to _nxt but compared with NODES —
#      now correctly updates NODES in place after each pass
for _pass in range(3):
    _nxt = {}
    for node, nd in NODES.items():
        x, y, z = nd
        nbrs = (
            [NODES[v][2] for a, v in _EDGES_RAW if a == node and v in NODES] +
            [NODES[a][2] for a, v in _EDGES_RAW if v == node and a in NODES]
        )
        avg = (sum(nbrs) / len(nbrs)) if nbrs else z
        _nxt[node] = [x, y, 0.7 * z + 0.3 * avg]
    NODES.update(_nxt)


# ─────────────────────────────────────────────────────────────────────────────
#  GRAPH  — bidirectional from _EDGES_RAW
# ─────────────────────────────────────────────────────────────────────────────
def _build_graph():
    g = {n: [] for n in NODES}
    seen = set()
    for a, b in _EDGES_RAW:
        if a not in NODES or b not in NODES:
            continue
        key = (min(a, b), max(a, b))
        if key in seen:
            continue
        seen.add(key)
        na, nb = NODES[a], NODES[b]
        d = math.sqrt((na[0]-nb[0])**2 + (na[1]-nb[1])**2 + (na[2]-nb[2])**2)
        g[a].append((b, d))
        g[b].append((a, d))
    return g

ROAD_GRAPH = _build_graph()
NODE_KEYS  = list(NODES.keys())
NODE_XY    = [[NODES[k][0], NODES[k][1]] for k in NODE_KEYS]


# ─────────────────────────────────────────────────────────────────────────────
#  VISUAL CHAINS  (for the 3-D front-end)
# ─────────────────────────────────────────────────────────────────────────────
VISUAL_CHAINS = [
    ['start_zone','service_exit_1','service_exit_2','main_hub'],
    ['main_hub','ix_west_1','ix_west_2'],
    ['main_hub','ix_east_1','ix_east_2'],
    ['main_hub','ix_north_1','ix_north_2'],
    ['main_hub','dump_hub_1a','dump_hub_1b'],
    ['ix_west_2','fw_haul_1','fw_haul_2','purple_auto_fix_2','fw_haul_3',
     'purple_auto_fix_3','fw_hub'],
    ['fw_hub','fw_pit_1_a','fw_pit_1_b','fw_pit_1_c','fw_pit_1_d',
     'fw_pit_1_e','fw_pit_1_f','purple_auto_fix_3'],
    ['ix_north_2','n_haul_1','n_haul_2','n_haul_3','n_hub'],
    ['n_hub','n_q_1_a','n_q_1_b','n_q_1_c','n_q_1_d','n_q_1_e','n_q_1_f','n_hub'],
    ['connector_2_2','e_haul_1','e_haul_2','e_haul_3','e_hub'],
    ['e_hub','e_grid_1_a','e_grid_1_b','e_grid_1_c','e_grid_1_d'],
    ['e_hub','e_grid_3_a','e_grid_3_b','e_grid_3_c','e_grid_3_d'],
    ['e_grid_1_a','e_grid_2_a','e_grid_2_b','e_grid_2_c','e_grid_2_d'],
    ['e_grid_3_a','e_grid_4_a','e_grid_4_b','e_grid_4_c','e_grid_4_d'],
    ['e_grid_1_d','e_connector_n','e_connector_s','e_grid_3_d'],
    ['dump_hub_1a','s_haul_1','s_haul_2','s_haul_3','s_hub'],
    ['s_hub','s_sp_1_a','s_sp_1_b','s_sp_1_c','s_sp_1_d','s_sp_1_e','s_sp_1_f','s_hub'],
    ['main_hub','sw_haul_1','sw_haul_2','sw_haul_3','sw_hub'],
    ['e_grid_1_a','ne_haul_1','ne_haul_2','ne_hub'],
    ['ne_hub','ne_q_1_a','ne_q_1_b','ne_q_1_c','ne_q_1_d','ne_q_1_e','ne_q_1_f','ne_hub'],
    ['e_grid_4_a','service_haul_1','service_haul_2','service_hub'],
    ['service_hub','service_loop_1','service_loop_2','service_loop_3',
     'service_loop_4','service_loop_5','service_loop_6','service_hub'],
    ['fw_hub','fw_pit_2_a','fw_pit_2_b','fw_pit_2_c','fw_pit_2_d',
     'fw_pit_2_e','fw_pit_2_f','fw_pit_2_g','fw_pit_2_a'],
    ['fw_hub','fw_pit_3_a','fw_pit_3_b','fw_pit_3_c','fw_pit_3_d',
     'fw_pit_3_e','fw_pit_3_f','fw_pit_3_g','fw_pit_3_a'],
    ['n_hub','n_q_2_a','n_q_2_b','n_q_2_c','n_q_2_d','n_q_2_e','n_q_2_f','n_q_1_f'],
    ['ne_hub','ne_q_2_a','ne_q_2_b','ne_q_2_c','ne_q_2_d','ne_q_2_e','ne_q_2_f','ne_q_1_f'],
    ['s_hub','s_sp_2_a','s_sp_2_b','s_sp_2_c','s_sp_2_d','s_sp_2_e',
     's_sp_2_f','s_sp_2_g','s_sp_2_h','s_sp_1_f'],
    ['sw_hub','sw_load_spur_1','sw_load_spur_2'],
    ['sw_hub','sw_dump_spur_1','sw_dump_spur_2','sw_dump_spur_3'],
]


# ─────────────────────────────────────────────────────────────────────────────
#  A*  —  FIX: guard against missing nodes, return [] cleanly
# ─────────────────────────────────────────────────────────────────────────────
def a_star(graph, start, goal):
    if not start or not goal:
        return []
    if start == goal:
        return [start]
    if start not in graph or goal not in graph:
        return []
    open_set  = [(0.0, start)]
    came_from = {}
    g_cost    = {start: 0.0}
    goal_pos  = NODES[goal]
    while open_set:
        _, cur = heapq.heappop(open_set)
        if cur == goal:
            path = []
            while cur in came_from:
                path.append(cur)
                cur = came_from[cur]
            path.append(start)
            return list(reversed(path))
        for nb, w in graph.get(cur, []):
            tg = g_cost.get(cur, 1e18) + w
            if tg < g_cost.get(nb, 1e18):
                came_from[nb] = cur
                g_cost[nb]    = tg
                nb_pos = NODES[nb]
                h = math.sqrt((nb_pos[0]-goal_pos[0])**2 +
                              (nb_pos[1]-goal_pos[1])**2)
                heapq.heappush(open_set, (tg + h, nb))
    return []


# FIX: nearest_node handles empty list safely
def nearest_node(x, y):
    if not NODE_KEYS:
        return None
    best_d, best_k = 1e18, NODE_KEYS[0]
    for k, (nx, ny) in zip(NODE_KEYS, NODE_XY):
        d = (nx - x)**2 + (ny - y)**2
        if d < best_d:
            best_d, best_k = d, k
    return best_k


# ─────────────────────────────────────────────────────────────────────────────
#  K-MEDIAN  — FIX: robust empty-input handling
# ─────────────────────────────────────────────────────────────────────────────
def k_median(demand_nodes, k, max_iter=20):
    if not NODE_KEYS or k <= 0:
        return []
    # Filter demand_nodes to those that actually exist
    demand_nodes = [d for d in demand_nodes if d and d in NODES]
    if not demand_nodes:
        # No demand: spread towers across hubs
        valid_hubs = [h for h in HUB_NODES if h in NODES]
        result = []
        for i in range(k):
            result.append(valid_hubs[i % len(valid_hubs)])
        return result

    k = min(k, len(NODE_KEYS))

    def cost(facilities):
        total = 0.0
        for dn in demand_nodes:
            dp = NODES[dn]
            best = min(
                math.hypot(dp[0] - NODES[fn][0], dp[1] - NODES[fn][1])
                for fn in facilities
            )
            total += best
        return total

    facilities = random.sample(NODE_KEYS, k)
    cur_cost   = cost(facilities)

    for _ in range(max_iter):
        improved = False
        for i in range(len(facilities)):
            candidates = random.sample(NODE_KEYS, min(60, len(NODE_KEYS)))
            for cand in candidates:
                if cand in facilities:
                    continue
                new_fac    = facilities[:]
                new_fac[i] = cand
                nc = cost(new_fac)
                if nc < cur_cost:
                    facilities = new_fac
                    cur_cost   = nc
                    improved   = True
                    break
            if improved:
                break
        if not improved:
            break
    return facilities


# ─────────────────────────────────────────────────────────────────────────────
#  PHYSICS CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────
BATT_VMAX   = 26.5
BATT_AH     = 150.0
BATT_SCALE  = 10.0
BATT_CAP_WH = (BATT_VMAX * BATT_AH) / BATT_SCALE   # 397.5 Wh

P0          = 5.0       # TX power at reference distance
PMAX        = 250.0     # max TX power (for range calc only)
D0          = 80.0      # reference distance (m)
PATH_LOSS   = 2.5
COMM_RADIUS = D0 * (PMAX / P0) ** (1.0 / PATH_LOSS)  # ~572 m

IDLE_POWER  = 3.0   # W
MOVE_POWER  = 4.0   # W
SPEED_TOWER = 3.5   # m/s
SIM_STEP    = 1.0   # seconds per simulation tick

# Per-tower visual colours — 8 entries so indices 0-7 map cleanly
_TOWER_COLORS = [
    [230,  40,  40],   # red
    [230, 120,  40],   # orange
    [230, 200,  40],   # yellow
    [ 40, 200, 230],   # cyan
    [ 40, 100, 230],   # blue
    [180,  40, 230],   # purple
    [ 40, 200,  80],   # green
    [230,  40, 180],   # pink
]


# ─────────────────────────────────────────────────────────────────────────────
#  TOWER AGENT
# ─────────────────────────────────────────────────────────────────────────────
class TowerAgent:
    def __init__(self, tid):
        self.id = tid
        # FIX: wrap hub index correctly
        valid_hubs = [h for h in HUB_NODES if h in NODES]
        start = valid_hubs[tid % len(valid_hubs)] if valid_hubs else NODE_KEYS[0]
        p = NODES[start]
        self.pos          = [float(p[0]), float(p[1]), float(p[2])]
        self.current_node = start
        self.target_node  = start
        self.energy       = BATT_CAP_WH
        self.pct          = 100.0
        self.is_moving    = False
        # FIX: colour index wraps over full palette length
        self.color        = _TOWER_COLORS[tid % len(_TOWER_COLORS)]
        self._route       = []
        self._route_idx   = 0
        self._seg_t       = 0.0

    def set_target(self, node_name):
        if not node_name or node_name not in NODES:
            return
        if node_name == self.target_node:
            return
        self.target_node = node_name
        route = a_star(ROAD_GRAPH, self.current_node, node_name)
        self._route     = route if route else [self.current_node]
        self._route_idx = 0
        self._seg_t     = 0.0

    def step(self, dt, idle_power, move_power, comm_power_draw):
        # Movement
        if self._route and self._route_idx < len(self._route) - 1:
            a  = self._route[self._route_idx]
            b  = self._route[self._route_idx + 1]
            if a in NODES and b in NODES:
                pa, pb = NODES[a], NODES[b]
                seg_len = math.sqrt(sum((pb[i]-pa[i])**2 for i in range(3)))
                if seg_len > 0.01:
                    self._seg_t += SPEED_TOWER * dt / seg_len
                    if self._seg_t >= 1.0:
                        self._seg_t       = 0.0
                        self._route_idx  += 1
                        self.current_node = b
                        self.pos          = [float(pb[0]), float(pb[1]), float(pb[2])]
                        self.is_moving    = self._route_idx < len(self._route) - 1
                    else:
                        alpha     = self._seg_t
                        self.pos  = [pa[i] + alpha*(pb[i]-pa[i]) for i in range(3)]
                        self.is_moving = True
                    return  # skip extra is_moving = False below
        self.is_moving = False

        # Battery drain
        total_p = (idle_power
                   + (move_power if self.is_moving else 0.0)
                   + comm_power_draw
                   + random.gauss(0, 0.3))
        total_p = max(0.1, total_p)
        self.energy = max(0.0, self.energy - total_p * (dt / 3600.0))
        self.pct    = max(0.0, (self.energy / BATT_CAP_WH) * 100.0)


# ─────────────────────────────────────────────────────────────────────────────
#  TRUCK AGENT
# ─────────────────────────────────────────────────────────────────────────────
class TruckAgent:
    LOAD_TIME    = 15.0
    DUMP_TIME    = 12.0
    SPEED_EMPTY  = 12.0   # m/s  (~43 km/h)
    SPEED_LOADED =  8.5   # m/s  (~31 km/h)

    def __init__(self, tid):
        self.id            = tid
        self.state         = "GOING_TO_LOAD"
        self.loaded        = False
        self.angle         = 0.0
        self.speed_ms      = 0.0
        self.mass_kg       = 30000.0
        self._route        = []
        self._route_idx    = 0
        self._seg_t        = 0.0
        self._wait_timer   = 0.0

        # FIX: pick start node safely; filter to valid dump zones
        valid_dumps = [n for n in DUMP_ZONES if n in NODES]
        if not valid_dumps:
            valid_dumps = NODE_KEYS[:1]
        self._current_node = random.choice(valid_dumps)
        p = NODES[self._current_node]
        self.pos = [float(p[0]), float(p[1]), float(p[2])]
        self._target_node = None
        self._set_new_task()

    def _set_new_task(self):
        valid_loads = [n for n in LOAD_ZONES if n in NODES]
        valid_dumps = [n for n in DUMP_ZONES if n in NODES]
        if not valid_loads:
            valid_loads = NODE_KEYS[:1]
        if not valid_dumps:
            valid_dumps = NODE_KEYS[:1]

        if self.state in ("GOING_TO_DUMP", "DUMPING"):
            dest = random.choice(valid_loads)
            self.state = "GOING_TO_LOAD"
        else:
            dest = random.choice(valid_dumps)
            self.state = "GOING_TO_DUMP"

        self._target_node = dest
        route = a_star(ROAD_GRAPH, self._current_node, dest)
        self._route     = route if route else [self._current_node]
        self._route_idx = 0
        self._seg_t     = 0.0

    def step(self, dt, speed_override=None):
        # Waiting at load/dump
        if self._wait_timer > 0:
            self._wait_timer -= dt
            self.speed_ms = 0.0
            if self._wait_timer <= 0:
                self._wait_timer = 0.0
                # After dumping → now empty; after loading → now loaded
                self.loaded = (self.state == "LOADING")
                self._set_new_task()
            return

        # Arrived at destination?
        if not self._route or self._route_idx >= len(self._route) - 1:
            if self.state == "GOING_TO_LOAD":
                self.state       = "LOADING"
                self._wait_timer = self.LOAD_TIME
            else:
                self.state       = "DUMPING"
                self._wait_timer = self.DUMP_TIME
            self.speed_ms = 0.0
            return

        # FIX: speed_override takes priority; else choose by load state
        if speed_override is not None:
            speed = float(speed_override)
        else:
            speed = self.SPEED_LOADED if self.loaded else self.SPEED_EMPTY

        speed = max(0.5, speed + random.gauss(0, 0.3))

        a = self._route[self._route_idx]
        b = self._route[self._route_idx + 1]
        if a not in NODES or b not in NODES:
            self._route_idx += 1
            return

        pa, pb  = NODES[a], NODES[b]
        seg_len = math.sqrt((pb[0]-pa[0])**2 + (pb[1]-pa[1])**2)
        if seg_len < 0.1:
            self._route_idx  += 1
            self._current_node = b
            return

        self._seg_t += speed * dt / seg_len
        if self._seg_t >= 1.0:
            self._seg_t        = 0.0
            self._route_idx   += 1
            self._current_node = b
            self.pos = [float(pb[0]), float(pb[1]), float(pb[2])]
        else:
            alpha    = self._seg_t
            prev_pos = self.pos[:]
            self.pos = [
                pa[0] + alpha*(pb[0]-pa[0]),
                pa[1] + alpha*(pb[1]-pa[1]),
                pa[2] + alpha*(pb[2]-pa[2]),
            ]
            dx = self.pos[0] - prev_pos[0]
            dy = self.pos[1] - prev_pos[1]
            if abs(dx) > 0.01 or abs(dy) > 0.01:
                self.angle = math.atan2(dy, dx)

        self.speed_ms = speed
        self.mass_kg  = 80000.0 if self.loaded else 30000.0


# ─────────────────────────────────────────────────────────────────────────────
#  HEADLESS ENGINE
# ─────────────────────────────────────────────────────────────────────────────
class HeadlessEngine:
    def __init__(self, truck_count=5, tower_count=3):
        self.timestamp       = 0.0
        self.dt              = SIM_STEP
        self._kmedian_elapsed = 0.0
        self.params = {
            "speed_empty_ms":      TruckAgent.SPEED_EMPTY,
            "speed_loaded_ms":     TruckAgent.SPEED_LOADED,
            "comm_radius":         COMM_RADIUS,
            "idle_power":          IDLE_POWER,
            "move_power":          MOVE_POWER,
            "sim_speed":           1.0,
            "reposition_interval": 60.0,
        }
        self.trucks = [TruckAgent(i) for i in range(truck_count)]
        self.towers = [TowerAgent(i) for i in range(tower_count)]

    # ── one simulation step ──────────────────────────────────────────────────
    def step(self) -> dict:
        dt_real = self.dt * self.params["sim_speed"]
        self.timestamp        += dt_real
        self._kmedian_elapsed += dt_real

        # Update trucks with correct speed per loaded state
        for truck in self.trucks:
            spd = (self.params["speed_loaded_ms"] if truck.loaded
                   else self.params["speed_empty_ms"])
            truck.step(dt_real, speed_override=spd)

        # K-Median tower repositioning
        if self._kmedian_elapsed >= self.params["reposition_interval"]:
            self._kmedian_elapsed = 0.0
            demand  = [nearest_node(t.pos[0], t.pos[1]) for t in self.trucks]
            targets = k_median(demand, len(self.towers))
            for i, tower in enumerate(self.towers):
                if i < len(targets) and targets[i]:
                    tower.set_target(targets[i])

        # Tower physics
        comm_r = self.params["comm_radius"]
        for tower in self.towers:
            trucks_nearby = [
                t for t in self.trucks
                if math.hypot(t.pos[0]-tower.pos[0],
                              t.pos[1]-tower.pos[1]) <= comm_r
            ]
            # FIX: cap per-truck power at PMAX to prevent runaway drain
            comm_draw = 0.0
            for t in trucks_nearby:
                d = max(1.0, math.hypot(t.pos[0]-tower.pos[0],
                                        t.pos[1]-tower.pos[1]))
                comm_draw += min(PMAX, P0 * (d / D0) ** PATH_LOSS)

            tower.step(dt_real,
                       self.params["idle_power"],
                       self.params["move_power"],
                       comm_draw)

        # Build telemetry frame — all plain Python types for JSON serialisation
        comm_r = self.params["comm_radius"]

        truck_data = [{
            "id":       t.id,
            "position": [round(float(t.pos[0]), 2),
                         round(float(t.pos[1]), 2),
                         round(float(t.pos[2]), 2)],
            "angle":    round(float(t.angle), 4),
            "speed_kmh":round(float(t.speed_ms) * 3.6, 2),
            "loaded":   bool(t.loaded),
            "state":    t.state,
            "mass_kg":  round(float(t.mass_kg), 0),
        } for t in self.trucks]

        tower_data = [{
            "id":           tw.id,
            "position":     [round(float(tw.pos[0]), 2),
                             round(float(tw.pos[1]), 2),
                             round(float(tw.pos[2]), 2)],
            "battery_pct":  round(float(tw.pct), 2),
            "is_moving":    bool(tw.is_moving),
            "current_node": tw.current_node,
            "target_node":  tw.target_node,
            "color":        tw.color,
            "trucks_in_range": sum(
                1 for t in self.trucks
                if math.hypot(t.pos[0]-tw.pos[0],
                              t.pos[1]-tw.pos[1]) <= comm_r
            ),
        } for tw in self.towers]

        avg_batt      = (sum(tw.pct for tw in self.towers)
                         / max(len(self.towers), 1))
        moving_trucks = sum(1 for t in self.trucks if t.speed_ms > 0.5)

        return {
            "timestamp": round(float(self.timestamp), 2),
            "trucks":    truck_data,
            "towers":    tower_data,
            "stats": {
                "avg_battery_pct": round(float(avg_batt), 2),
                "moving_trucks":   moving_trucks,
                "comm_radius_m":   round(float(comm_r), 1),
                "truck_count":     len(self.trucks),
                "tower_count":     len(self.towers),
            },
        }

    # ── command handler ──────────────────────────────────────────────────────
    def apply_command(self, cmd: dict):
        action = cmd.get("action", "")
        value  = cmd.get("value")

        if action == "update_speed":
            kmh = float(value)
            self.params["speed_empty_ms"]  = kmh / 3.6
            self.params["speed_loaded_ms"] = (kmh * 0.7) / 3.6

        elif action == "set_comm_radius":
            self.params["comm_radius"] = max(10.0, float(value))

        elif action == "set_sim_speed":
            self.params["sim_speed"] = max(0.1, min(10.0, float(value)))

        elif action == "set_idle_power":
            self.params["idle_power"] = max(0.0, float(value))

        elif action == "set_reposition_interval":
            self.params["reposition_interval"] = max(5.0, float(value))

        elif action == "reset_batteries":
            for tw in self.towers:
                tw.energy = BATT_CAP_WH
                tw.pct    = 100.0

        elif action == "add_truck":
            # FIX: use max id + 1 instead of count
            new_id = (max(t.id for t in self.trucks) + 1) if self.trucks else 0
            self.trucks.append(TruckAgent(new_id))

        elif action == "add_tower":
            new_id = (max(tw.id for tw in self.towers) + 1) if self.towers else 0
            self.towers.append(TowerAgent(new_id))
