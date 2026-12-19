from ..config import DeviceConfig
from .base import Device


def make_device(cfg: DeviceConfig, seed: int = 0) -> Device:
    if cfg.type == "fake":
        from .fake import FakeGameDevice

        return FakeGameDevice(bugs=cfg.bugs, seed=seed)
    if cfg.type == "unity":
        from .unity import UnityBridgeDevice

        return UnityBridgeDevice(port=cfg.bridge_port, app=cfg.app, bugs=cfg.bugs, fresh_data=cfg.fresh_data)
    if not cfg.package:
        raise ValueError("device.package is required for android and ios devices")
    if cfg.type == "ios":
        from .ios import IOSDevice

        return IOSDevice(bundle_id=cfg.package, wda_url=cfg.wda_url)
    from .android import AndroidDevice

    return AndroidDevice(package=cfg.package, serial=cfg.serial, apk=cfg.apk)


__all__ = ["Device", "make_device"]
