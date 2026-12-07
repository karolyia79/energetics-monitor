import logging
import threading
import time
from typing import Optional

from core_engine.ha_processor import process_live_telemetry
from core_engine.ha_publisher import mqtt_publish_tick, stop_mqtt_publisher

logger = logging.getLogger("energy_analyzer.sampler")

_sampler_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_INTERVAL_SECONDS = 60


def _sampler_loop() -> None:
    logger.info("Folyamatos telemetria-mintavételező elindult (%d mp ciklus).", _INTERVAL_SECONDS)
    # Induláskor 5 mp várakozás, hogy az adatbázis és a routerek biztosan készen álljanak
    if _stop_event.wait(5):
        return

    while not _stop_event.is_set():
        live_snapshot = None
        try:
            live_snapshot = process_live_telemetry(persist=True)
        except Exception as exc:
            logger.warning("Háttér-mintavételezési hiba: %s", exc)

        # MQTT visszapublikálás külön védett blokkban (soha nem akasztja meg a mintavételt)
        try:
            mqtt_publish_tick(live_snapshot)
        except Exception as exc:
            logger.warning("MQTT publikálási ciklus hiba: %s", exc)

        if _stop_event.wait(_INTERVAL_SECONDS):
            break


def start_background_sampler() -> None:
    global _sampler_thread
    if _sampler_thread is not None and _sampler_thread.is_alive():
        return
    _stop_event.clear()
    _sampler_thread = threading.Thread(
        target=_sampler_loop,
        name="ha-telemetry-sampler",
        daemon=True,
    )
    _sampler_thread.start()


def stop_background_sampler() -> None:
    _stop_event.set()
    try:
        stop_mqtt_publisher()
    except Exception:
        pass
