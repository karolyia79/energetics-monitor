from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core_engine.ha_publisher import (
    get_localized_group_meta,
    get_localized_topic_defs,
    load_mqtt_config,
    mqtt_clear_discovery,
    mqtt_get_status,
    mqtt_publish_now,
    mqtt_test_connection,
    save_mqtt_config,
)
from web_ui.i18n import get_request_lang, translate

router = APIRouter(prefix="/api/mqtt-publish", tags=["MQTT Publish"])


class MqttConfigPayload(BaseModel):
    enabled: Optional[bool] = None
    broker_host: Optional[str] = None
    broker_port: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    clear_password: Optional[bool] = False
    use_tls: Optional[bool] = None
    discovery_prefix: Optional[str] = None
    entity_prefix: Optional[str] = None
    publish_on_enable: Optional[bool] = None
    group_schedules: Optional[Dict[str, Any]] = None
    topic_schedules: Optional[Dict[str, Any]] = None


class MqttPublishNowPayload(BaseModel):
    topic_key: Optional[str] = None


@router.get("/config")
def get_mqtt_publish_config():
    cfg = load_mqtt_config(include_secret=False)
    return {
        "config": cfg,
        "groups": get_localized_group_meta(),
        "topic_defs": get_localized_topic_defs(),
    }


@router.post("/config")
def post_mqtt_publish_config(payload: MqttConfigPayload):
    try:
        saved = save_mqtt_config(payload.model_dump(exclude_none=True))
        return {"status": "ok", "config": saved}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def get_mqtt_publish_status():
    return mqtt_get_status()


@router.post("/test")
def post_mqtt_publish_test(payload: Optional[MqttConfigPayload] = None):
    override = payload.model_dump(exclude_none=True) if payload is not None else None
    return mqtt_test_connection(override_cfg=override)


@router.post("/publish-now")
def post_mqtt_publish_now(request: Request, payload: Optional[MqttPublishNowPayload] = None):
    lang = get_request_lang(request)
    topic_key = payload.topic_key if payload is not None else None
    res = mqtt_publish_now(only_topic_key=topic_key)
    if not res.get("ok"):
        raise HTTPException(
            status_code=400,
            detail=res.get("message") or translate("api.mqtt.publish_err", lang),
        )
    return res


@router.post("/clear-discovery")
def post_mqtt_clear_discovery(request: Request):
    lang = get_request_lang(request)
    res = mqtt_clear_discovery()
    if not res.get("ok"):
        raise HTTPException(
            status_code=400,
            detail=res.get("message") or translate("api.mqtt.clear_err", lang),
        )
    return res
