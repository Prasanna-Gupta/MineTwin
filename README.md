# MineTwin: live digital twin of an open-cut coal mine

Unreal Engine 5.8 (C++) front end driven by a Python simulation over WebSocket. The simulation
(trucks, radio towers, dispatching, K-Median tower placement, MPC truck control, Kalman estimation,
battery model) runs in `Backend/`. Unreal draws it live at 30 Hz and sends operator commands back,
so every action in Unreal changes the simulation.

| Path | What |
| --- | --- |
| `Source/MineTwin/` | C++: link (`SimLinkSubsystem`), world (`MineWorld`), trucks/towers (`MineEntity`), zone props (`MineProps`), camera, controller, dashboard (`MineHUD`) |
| `Content/` | `Maps/Mine` level, `Mine/M_VertexColor` ground material |
| `Backend/` | Python simulation, `spatial_server.py` (WebSocket), `twin_bridge.py` (Unreal commands) |

## Run
1. `cd Backend && python -m venv .venv`, activate it, `pip install -r requirements-twin.txt`, `python spatial_server.py`
2. Open `MineTwin.uproject` in UE 5.8 (build first if asked) and press Play, or run the packaged `MineTwin.exe` from Releases.

## Controls
WASD pan, Q/E rotate, right mouse orbit, wheel zoom, Home whole mine, [ ] size. Click select, C clear, F follow,
1-9 trucks, Tab towers. H hold truck, G send to cursor, T tower on/off. Space pause, +/- speed, B recharge towers,
V battery drain, L links, R radius, U dashboard, M map. All are also dashboard buttons.
