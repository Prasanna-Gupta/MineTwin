# ------------------------------------------------------------------
# Drop this into spatial_server.py's main tick loop to log real timings.
# Run once per truck count {1,10,20,30,40,50} at 20 towers, each for a
# couple of minutes at steady state, then average the logged tick_ms.
# ------------------------------------------------------------------
import asyncio, csv, time

_log_path = "tick_timings.csv"
_log_file = open(_log_path, "a", newline="")
_log_writer = csv.writer(_log_file)
# header once: truck_count,tower_count,tick_ms

async def tick_loop(engine, build_snapshot, broadcast, NETWORK_TICK_S):
    while True:
        t0 = time.perf_counter()

        frame = engine.step()              # advance physics
        payload = build_snapshot(frame)    # assemble + serialize

        t1 = time.perf_counter()
        tick_ms = (t1 - t0) * 1000.0

        _log_writer.writerow([len(engine.cars), len(engine.towers), round(tick_ms, 3)])
        _log_file.flush()

        await broadcast(payload)
        sleep_s = max(0.0, NETWORK_TICK_S - (time.perf_counter() - t0))
        await asyncio.sleep(sleep_s)

# ------------------------------------------------------------------
# For client FPS: open the browser console on each client and run
#   let f=0, t0=performance.now();
#   function tick(){ f++; if(performance.now()-t0>2000){ console.log((f/2).toFixed(1)+' fps'); f=0; t0=performance.now(); } requestAnimationFrame(tick); }
#   tick();
# Record the steady-state value for each truck count.
# ------------------------------------------------------------------

# Then, in make_scalability.py, replace:
#   TICK_MS_PLACEHOLDER = [...]   -> with the mean tick_ms per truck count
#   FPS_PLACEHOLDER      = [...]   -> with your recorded FPS values
# and set IS_PLACEHOLDER = False